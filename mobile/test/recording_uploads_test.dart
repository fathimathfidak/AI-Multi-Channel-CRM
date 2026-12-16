import 'dart:async';

import 'package:ai_multi_channel_crm/call_sessions.dart';
import 'package:ai_multi_channel_crm/recording_access_client.dart';
import 'package:ai_multi_channel_crm/recording_associations.dart';
import 'package:ai_multi_channel_crm/recording_uploads.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  group('RecordingUploadManager', () {
    late _MemoryStore store;
    late _FakeScanner scanner;
    late _FakeTransferClient transfer;
    late _FakeBackend backend;
    late RecordingAssociationManager associations;
    late RecordingUploadManager uploads;
    late DateTime now;

    setUp(() {
      now = DateTime.utc(2025, 5, 1, 12);
      store = _MemoryStore();
      scanner = _FakeScanner();
      transfer = _FakeTransferClient();
      backend = _FakeBackend();
      associations = RecordingAssociationManager(
        store: store,
        scanner: scanner,
        folderSelection: const _FakeFolderSelection(),
        clock: () => now,
      );
      uploads = _manager(
        associations: associations,
        transfer: transfer,
        backend: backend,
        clock: () => now,
      );
    });

    tearDown(() {
      uploads.dispose();
      associations.dispose();
    });

    test(
      'uploads only a confirmed association with its matching session',
      () async {
        final session = _session();
        scanner.files = [_recording()];
        await associations.scanAndMatch(sessions: [session]);
        now = now.add(const Duration(seconds: 6));
        await associations.scanAndMatch(sessions: [session]);
        expect(
          associations.associations.single.status,
          RecordingAssociationStatus.matched,
        );

        await uploads.uploadEligible([session]);

        expect(backend.registeredSessions, [session.id]);
        expect(backend.uploadedLeadIds, [session.leadId]);
        expect(
          associations.associations.single.uploadStatus,
          RecordingUploadStatus.uploaded,
        );
        expect(
          associations.associations.single.remoteRecordingId,
          'server-recording',
        );
        expect(transfer.released, ['transfer-1']);
      },
    );

    test('pending confirmation is not uploaded', () async {
      final session = _session();
      scanner.files = [_recording(name: 'call-recording.m4a')];
      await associations.scanAndMatch(sessions: [session]);
      await uploads.uploadEligible([session]);

      expect(backend.uploadedLeadIds, isEmpty);
      expect(
        associations.associations.single.status,
        RecordingAssociationStatus.pendingConfirmation,
      );
    });

    test('lead-only confirmation waits for a call session', () async {
      scanner.files = [_recording(name: 'call-recording.m4a')];
      await associations.scanAndMatch(sessions: []);
      await associations.confirmAssociation(
        recordingId: 'recording-1',
        leadId: 7,
        sessions: [],
      );

      await uploads.uploadEligible([]);

      expect(backend.uploadedLeadIds, isEmpty);
      expect(
        associations.associations.single.uploadStatus,
        RecordingUploadStatus.waitingForSession,
      );
    });

    test('manual confirmation waits until the source file is stable', () async {
      final session = _session();
      scanner.files = [_recording(name: 'call-recording.m4a')];
      await associations.scanAndMatch(sessions: []);
      await associations.confirmAssociation(
        recordingId: 'recording-1',
        leadId: session.leadId,
        sessions: [session],
        callSessionId: session.id,
      );

      await uploads.uploadEligible([session]);
      expect(backend.uploadedLeadIds, isEmpty);
      expect(
        associations.associations.single.uploadStatus,
        RecordingUploadStatus.waitingForStability,
      );

      now = now.add(const Duration(seconds: 6));
      await associations.scanAndMatch(sessions: [session]);
      await uploads.uploadEligible([session]);
      expect(backend.uploadedLeadIds, [session.leadId]);
    });

    test(
      'a failed upload is retried after backoff and remains idempotent',
      () async {
        final session = _session();
        scanner.files = [_recording(name: 'call-recording.m4a')];
        await associations.scanAndMatch(sessions: []);
        now = now.add(const Duration(seconds: 6));
        await associations.scanAndMatch(sessions: []);
        await associations.confirmAssociation(
          recordingId: 'recording-1',
          leadId: session.leadId,
          sessions: [session],
          callSessionId: session.id,
        );
        backend.failNextUpload = true;

        await uploads.uploadEligible([session]);
        expect(
          associations.associations.single.uploadStatus,
          RecordingUploadStatus.failed,
        );
        expect(backend.uploadedLeadIds, [session.leadId]);

        await uploads.uploadEligible([session]);
        expect(backend.uploadedLeadIds, hasLength(1));

        now = now.add(const Duration(seconds: 16));
        await uploads.uploadEligible([session]);
        expect(backend.uploadedLeadIds, hasLength(2));
        expect(
          associations.associations.single.uploadStatus,
          RecordingUploadStatus.uploaded,
        );
      },
    );

    test(
      'reports streamed progress and rejects a duplicate in-flight upload',
      () async {
        final session = _session();
        scanner.files = [_recording(name: 'call-recording.m4a')];
        await associations.scanAndMatch(sessions: []);
        now = now.add(const Duration(seconds: 6));
        await associations.scanAndMatch(sessions: []);
        await associations.confirmAssociation(
          recordingId: 'recording-1',
          leadId: session.leadId,
          sessions: [session],
          callSessionId: session.id,
        );
        final started = Completer<void>();
        final gate = Completer<void>();
        backend.uploadStarted = started;
        backend.uploadGate = gate;

        final pending = uploads.uploadConfirmed('recording-1', [session]);
        await started.future;

        expect(uploads.progressFor('recording-1')?.fraction, 0.5);
        await uploads.uploadConfirmed('recording-1', [session]);
        expect(backend.uploadedLeadIds, [session.leadId]);

        gate.complete();
        await pending;
        expect(
          associations.associations.single.uploadStatus,
          RecordingUploadStatus.uploaded,
        );
      },
    );

    test('interrupted uploads recover to pending after restart', () async {
      final session = _session();
      scanner.files = [_recording(name: 'call-recording.m4a')];
      await associations.scanAndMatch(sessions: []);
      await associations.confirmAssociation(
        recordingId: 'recording-1',
        leadId: session.leadId,
        sessions: [session],
        callSessionId: session.id,
      );
      await associations.updateUploadState(
        recordingId: 'recording-1',
        status: RecordingUploadStatus.uploading,
        recordAttempt: true,
      );

      final restartedManager = RecordingAssociationManager(
        store: store,
        scanner: scanner,
        folderSelection: const _FakeFolderSelection(),
      );
      await restartedManager.recoverInterruptedUploads();

      expect(
        restartedManager.associations.single.uploadStatus,
        RecordingUploadStatus.pending,
      );
      expect(restartedManager.associations.single.uploadAttemptCount, 1);
      restartedManager.dispose();
    });
  });
}

RecordingUploadManager _manager({
  required RecordingAssociationManager associations,
  required _FakeTransferClient transfer,
  required _FakeBackend backend,
  required DateTime Function() clock,
}) => RecordingUploadManager(
  associations: associations,
  folderSelection: const _FakeFolderSelection(),
  transferClient: transfer,
  backend: backend,
  clock: clock,
);

DetectedRecording _recording({String name = 'call-+14155550123.m4a'}) =>
    DetectedRecording(
      id: 'recording-1',
      documentUri: 'content://provider/document/recording-1',
      name: name,
      mimeType: 'audio/mp4',
      sizeBytes: 120,
      lastModifiedMs: DateTime.utc(2025, 5, 1, 12).millisecondsSinceEpoch,
      durationMs: 2000,
      readable: true,
      isNew: true,
    );

CallSession _session() => CallSession(
  id: '0123456789abcdef0123456789abcdef',
  leadId: 7,
  phoneNumber: '+1 415 555 0123',
  initiatedAt: DateTime.utc(2025, 5, 1, 11, 59),
  endedAt: DateTime.utc(2025, 5, 1, 12, 1),
  status: CallSessionStatus.ended,
  callState: 'idle',
  callStatePermissionGranted: true,
);

class _MemoryStore implements RecordingAssociationStore {
  RecordingAssociationSnapshot snapshot = const RecordingAssociationSnapshot();

  @override
  Future<RecordingAssociationSnapshot> read() async => snapshot;

  @override
  Future<void> write(RecordingAssociationSnapshot value) async {
    snapshot = RecordingAssociationSnapshot.fromJson(value.toJson());
  }
}

class _FakeScanner implements RecordingScanClient {
  List<DetectedRecording> files = [];

  @override
  Future<Map<String, dynamic>> checkFolderAccess(String uri) async => {
    'folderAccessible': true,
    'persistedReadPermission': true,
    'permissionStatus': 'Persisted read access',
    'accessErrors': <String>[],
  };

  @override
  Future<Map<String, dynamic>> scanRecordings(String uri) async => {
    'folderAccessible': true,
    'files': files
        .map(
          (file) => {
            'fileId': file.id,
            'documentUri': file.documentUri,
            'name': file.name,
            'mimeType': file.mimeType,
            'sizeBytes': file.sizeBytes,
            'lastModifiedMs': file.lastModifiedMs,
            'durationMs': file.durationMs,
            'readable': file.readable,
            'isNew': file.isNew,
          },
        )
        .toList(),
    'accessErrors': <String>[],
  };
}

class _FakeFolderSelection implements RecordingFolderSelection {
  const _FakeFolderSelection();

  @override
  Future<String?> readSelectedFolderUri() async => 'content://folder/tree';
}

class _FakeTransferClient implements RecordingTransferClient {
  final List<String> released = [];
  int _nextId = 0;

  @override
  Future<Map<String, dynamic>> prepareUpload({
    required String folderUri,
    required DetectedRecording recording,
  }) async {
    _nextId++;
    return {'transferId': 'transfer-$_nextId', 'filePath': 'private-cache.wav'};
  }

  @override
  Future<Map<String, dynamic>> createDownloadTarget() async => {
    'transferId': 'download-1',
    'filePath': 'download.wav',
  };

  @override
  Future<Map<String, dynamic>> saveDownload({
    required String transferId,
    required String fileName,
  }) async => {'saved': true};

  @override
  Future<void> release(String transferId) async => released.add(transferId);
}

class _FakeBackend implements CallRecordingBackend {
  final List<String> registeredSessions = [];
  final List<int> uploadedLeadIds = [];
  bool failNextUpload = false;
  Completer<void>? uploadStarted;
  Completer<void>? uploadGate;

  @override
  Future<void> registerSession(CallSession session) async {
    registeredSessions.add(session.id);
  }

  @override
  Future<Map<String, dynamic>> upload({
    required int leadId,
    required CallSession session,
    required DetectedRecording recording,
    required String filePath,
    required void Function(int sentBytes, int totalBytes) onProgress,
  }) async {
    uploadedLeadIds.add(leadId);
    onProgress(60, 120);
    if (uploadStarted != null && !uploadStarted!.isCompleted) {
      uploadStarted!.complete();
    }
    await uploadGate?.future;
    if (failNextUpload) {
      failNextUpload = false;
      throw StateError('Network unavailable');
    }
    return {
      'recording': {'recording_id': 'server-recording'},
    };
  }
}
