import 'package:ai_multi_channel_crm/call_sessions.dart';
import 'package:ai_multi_channel_crm/recording_access_client.dart';
import 'package:ai_multi_channel_crm/recording_associations.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  group('RecordingAssociationManager', () {
    late _MemoryStore store;
    late _FakeScanner scanner;
    late _FakeFolderSelection folderSelection;
    late DateTime now;
    late RecordingAssociationManager manager;

    setUp(() {
      now = DateTime.utc(2025, 5, 1, 12);
      store = _MemoryStore();
      scanner = _FakeScanner();
      folderSelection = _FakeFolderSelection();
      manager = _manager(
        store: store,
        scanner: scanner,
        folderSelection: folderSelection,
        clock: () => now,
      );
    });

    tearDown(() => manager.dispose());

    test(
      'matches a stable, readable recording with exact phone and time',
      () async {
        scanner.files = [_file()];
        final session = _session();

        final firstScan = await manager.scanAndMatch(sessions: [session]);
        expect(firstScan.newRecordings, 1);
        expect(
          manager.associations.single.status,
          RecordingAssociationStatus.pendingConfirmation,
        );

        now = now.add(const Duration(seconds: 6));
        await manager.scanAndMatch(sessions: [session]);

        final association = manager.associations.single;
        expect(association.status, RecordingAssociationStatus.matched);
        expect(association.associatedLeadId, session.leadId);
        expect(association.associatedCallSessionId, session.id);
        expect(
          association.matchingMethod,
          'exact_filename_phone_and_timestamp',
        );
      },
    );

    test('keeps same-lead overlapping calls pending confirmation', () async {
      scanner.files = [_file()];
      final session = _session();
      final otherSession = _session(id: 'call-2');

      await manager.scanAndMatch(sessions: [session, otherSession]);
      now = now.add(const Duration(seconds: 6));
      await manager.scanAndMatch(sessions: [session, otherSession]);

      expect(
        manager.associations.single.status,
        RecordingAssociationStatus.pendingConfirmation,
      );
      expect(
        manager.associations.single.candidateSessionIds,
        unorderedEquals([session.id, otherSession.id]),
      );
    });

    test(
      'uses close timestamps and exact phone to choose the correct lead',
      () async {
        scanner.files = [_file()];
        final matchingLead = _session();
        final otherLead = _session(
          id: 'other-lead-call',
          leadId: 77,
          phoneNumber: '+1 415 555 0199',
        );

        await manager.scanAndMatch(sessions: [matchingLead, otherLead]);
        now = now.add(const Duration(seconds: 6));
        await manager.scanAndMatch(sessions: [matchingLead, otherLead]);

        expect(
          manager.associations.single.status,
          RecordingAssociationStatus.matched,
        );
        expect(
          manager.associations.single.associatedLeadId,
          matchingLead.leadId,
        );
        expect(
          manager.associations.single.associatedCallSessionId,
          matchingLead.id,
        );
      },
    );

    test(
      'repeated scans of the same stable file do not create duplicates',
      () async {
        scanner.files = [_file()];
        final session = _session();

        await manager.scanAndMatch(sessions: [session]);
        now = now.add(const Duration(seconds: 6));
        final summary = await manager.scanAndMatch(sessions: [session]);

        expect(manager.associations, hasLength(1));
        expect(summary.newRecordings, 0);
      },
    );

    test(
      'reconsiders previously observed audio when a call session becomes available',
      () async {
        scanner.files = [_file(name: 'call.m4a', isNew: false)];

        await manager.scanAndMatch(sessions: []);
        expect(manager.associations, isEmpty);

        await manager.scanAndMatch(sessions: [_session()]);

        expect(manager.associations, hasLength(1));
        expect(
          manager.associations.single.status,
          RecordingAssociationStatus.pendingConfirmation,
        );
      },
    );

    test(
      'does not auto-match when filename phone is missing or conflicts',
      () async {
        final session = _session();
        scanner.files = [_file(name: 'call-recording.m4a')];
        await manager.scanAndMatch(sessions: [session]);
        now = now.add(const Duration(seconds: 6));
        await manager.scanAndMatch(sessions: [session]);
        expect(
          manager.associations.single.status,
          RecordingAssociationStatus.pendingConfirmation,
        );

        manager.dispose();
        manager = _manager(
          store: _MemoryStore(),
          scanner: _FakeScanner()
            ..files = [_file(name: 'call-+447700900111.m4a')],
          folderSelection: _FakeFolderSelection(),
          clock: () => now,
        );
        await manager.scanAndMatch(sessions: [session]);
        now = now.add(const Duration(seconds: 6));
        await manager.scanAndMatch(sessions: [session]);
        expect(
          manager.associations.single.status,
          RecordingAssociationStatus.pendingConfirmation,
        );
        expect(manager.associations.single.associatedLeadId, isNull);
      },
    );

    test(
      'keeps uncertain and incoming-or-unrelated sessions unassociated',
      () async {
        scanner.files = [_file()];
        final uncertain = _session(
          status: CallSessionStatus.unknown,
          callState: 'offhook',
        );
        await manager.scanAndMatch(sessions: [uncertain]);
        now = now.add(const Duration(seconds: 6));
        await manager.scanAndMatch(sessions: [uncertain]);
        expect(
          manager.associations.single.status,
          RecordingAssociationStatus.pendingConfirmation,
        );

        manager.dispose();
        manager = _manager(
          store: _MemoryStore(),
          scanner: _FakeScanner()..files = [_file()],
          folderSelection: _FakeFolderSelection(),
          clock: () => now,
        );
        final incoming = _session(
          stateNote: 'incoming or unrelated phone call',
        );
        await manager.scanAndMatch(sessions: [incoming]);
        expect(
          manager.associations.single.status,
          RecordingAssociationStatus.unmatched,
        );
      },
    );

    test(
      'requires confirmation when ended call direction is unverified',
      () async {
        scanner.files = [_file()];
        final session = _session(
          stateNote:
              'Telephony returned to idle after call activity; call direction is unverified.',
        );

        await manager.scanAndMatch(sessions: [session]);
        now = now.add(const Duration(seconds: 6));
        await manager.scanAndMatch(sessions: [session]);

        final association = manager.associations.single;
        expect(
          association.status,
          RecordingAssociationStatus.pendingConfirmation,
        );
        expect(association.associatedCallSessionId, isNull);
        expect(association.associatedLeadId, isNull);
      },
    );

    test('does not match an unreadable recording automatically', () async {
      scanner.files = [_file(readable: false, durationMs: null)];
      final session = _session();

      await manager.scanAndMatch(sessions: [session]);
      now = now.add(const Duration(seconds: 6));
      await manager.scanAndMatch(sessions: [session]);

      expect(
        manager.associations.single.status,
        RecordingAssociationStatus.pendingConfirmation,
      );
      expect(manager.associations.single.associatedCallSessionId, isNull);
    });

    test('retains a new file without timestamp as unmatched', () async {
      scanner.files = [_file(modifiedMs: null)];

      await manager.scanAndMatch(sessions: [_session()]);

      expect(
        manager.associations.single.status,
        RecordingAssociationStatus.unmatched,
      );
      expect(
        manager.associations.single.evidence.single,
        contains('modification time is unavailable'),
      );
    });

    test(
      'flags one call session as reserved instead of duplicate-matching',
      () async {
        scanner.files = [_file(id: 'first')];
        final session = _session();
        await manager.scanAndMatch(sessions: [session]);
        now = now.add(const Duration(seconds: 6));
        await manager.scanAndMatch(sessions: [session]);
        expect(
          manager.associations.first.status,
          RecordingAssociationStatus.matched,
        );

        scanner.files = [
          _file(id: 'first'),
          _file(id: 'second', modifiedMs: now.millisecondsSinceEpoch),
        ];
        now = now.add(const Duration(seconds: 6));
        await manager.scanAndMatch(sessions: [session]);
        final second = manager.associations.singleWhere(
          (item) => item.recording.id == 'second',
        );
        expect(second.status, RecordingAssociationStatus.pendingConfirmation);
        expect(second.matchingMethod, contains('already_has_recording'));
      },
    );

    test(
      'manual confirmation is persisted and validates session ownership',
      () async {
        scanner.files = [_file(name: 'call.m4a')];
        final session = _session();
        await manager.scanAndMatch(sessions: [session]);
        final association = manager.associations.single;

        await expectLater(
          manager.confirmAssociation(
            recordingId: association.recording.id,
            leadId: 99,
            sessions: [session],
            callSessionId: session.id,
          ),
          throwsArgumentError,
        );

        final result = await manager.confirmAssociation(
          recordingId: association.recording.id,
          leadId: session.leadId,
          sessions: [session],
          callSessionId: session.id,
        );
        expect(result, RecordingAssociationStatus.matched);
        final reloaded = _manager(
          store: store,
          scanner: scanner,
          folderSelection: folderSelection,
          clock: () => now,
        );
        addTearDown(reloaded.dispose);
        await reloaded.initialize();
        expect(
          reloaded.forLead(session.leadId).single.associatedCallSessionId,
          session.id,
        );
      },
    );

    test(
      'a lead-only confirmation can later be linked to its call session',
      () async {
        scanner.files = [_file(name: 'call.m4a')];
        final session = _session();
        await manager.scanAndMatch(sessions: []);
        await manager.confirmAssociation(
          recordingId: manager.associations.single.recording.id,
          leadId: session.leadId,
          sessions: [],
        );
        expect(
          manager.associations.single.uploadStatus,
          RecordingUploadStatus.waitingForSession,
        );

        final result = await manager.confirmAssociation(
          recordingId: manager.associations.single.recording.id,
          leadId: session.leadId,
          sessions: [session],
          callSessionId: session.id,
        );

        expect(result, RecordingAssociationStatus.matched);
        expect(manager.associations.single.associatedCallSessionId, session.id);
        expect(
          manager.associations.single.uploadStatus,
          RecordingUploadStatus.pending,
        );
      },
    );

    test('revoked permission marks saved recordings unavailable', () async {
      scanner.files = [_file(name: 'call.m4a')];
      final session = _session();
      await manager.scanAndMatch(sessions: [session]);
      scanner.folderAccessible = false;

      final summary = await manager.scanAndMatch(sessions: [session]);

      expect(summary.folderAccessible, isFalse);
      expect(
        manager.associations.single.status,
        RecordingAssociationStatus.unavailable,
      );
      expect(manager.associations.single.sourceAvailable, isFalse);
    });

    test('a deleted source file is marked unavailable', () async {
      scanner.files = [_file(name: 'call.m4a')];
      await manager.scanAndMatch(sessions: []);
      scanner.files = [];

      await manager.scanAndMatch(sessions: []);

      expect(
        manager.associations.single.status,
        RecordingAssociationStatus.unavailable,
      );
      expect(
        manager.associations.single.availabilityNote,
        contains('no longer present'),
      );
    });

    test('an empty folder does not create associations', () async {
      final summary = await manager.scanAndMatch(sessions: []);

      expect(summary.folderAccessible, isTrue);
      expect(summary.newRecordings, 0);
      expect(manager.associations, isEmpty);
    });

    test(
      'skips malformed metadata and reports it without implying a full scan',
      () async {
        scanner.files = [
          {..._file(), 'sizeBytes': 'not-a-size'},
        ];

        final summary = await manager.scanAndMatch(sessions: []);

        expect(manager.associations, isEmpty);
        expect(summary.accessErrors, isNotEmpty);
        expect(summary.shouldRetry, isFalse);
      },
    );

    test('missing selected folder is an explicit unavailable result', () async {
      folderSelection.uri = null;

      final summary = await manager.scanAndMatch(sessions: []);

      expect(summary.folderAccessible, isFalse);
      expect(summary.message, contains('No recording folder selected'));
      expect(scanner.checkCount, 0);
    });
  });
}

RecordingAssociationManager _manager({
  required _MemoryStore store,
  required _FakeScanner scanner,
  required _FakeFolderSelection folderSelection,
  required DateTime Function() clock,
}) => RecordingAssociationManager(
  store: store,
  scanner: scanner,
  folderSelection: folderSelection,
  clock: clock,
  stabilityDelay: Duration.zero,
);

CallSession _session({
  String id = 'call-1',
  int leadId = 42,
  String phoneNumber = '+1 202 555 0142',
  CallSessionStatus status = CallSessionStatus.ended,
  String callState = 'idle',
  String? stateNote,
}) => CallSession(
  id: id,
  leadId: leadId,
  phoneNumber: phoneNumber,
  initiatedAt: DateTime.utc(2025, 5, 1, 11, 59),
  status: status,
  callState: callState,
  callStatePermissionGranted: true,
  endedAt: DateTime.utc(2025, 5, 1, 12),
  stateNote: stateNote,
);

Map<String, dynamic> _file({
  String id = 'recording-1',
  String name = 'call-+12025550142.m4a',
  int? modifiedMs = 1746100800000,
  int? durationMs = 30000,
  bool readable = true,
  bool isNew = true,
}) => {
  'fileId': id,
  'documentUri': 'content://recordings/$id',
  'name': name,
  'mimeType': 'audio/mp4',
  'sizeBytes': 4096,
  'lastModifiedMs': modifiedMs,
  'durationMs': durationMs,
  'readable': readable,
  'isNew': isNew,
};

class _MemoryStore implements RecordingAssociationStore {
  RecordingAssociationSnapshot snapshot = const RecordingAssociationSnapshot();

  @override
  Future<RecordingAssociationSnapshot> read() async => snapshot;

  @override
  Future<void> write(RecordingAssociationSnapshot value) async {
    snapshot = RecordingAssociationSnapshot.fromJson(value.toJson());
  }
}

class _FakeFolderSelection implements RecordingFolderSelection {
  String? uri = 'content://recordings/tree';

  @override
  Future<String?> readSelectedFolderUri() async => uri;
}

class _FakeScanner implements RecordingScanClient {
  bool folderAccessible = true;
  int checkCount = 0;
  List<Map<String, dynamic>> files = [];

  @override
  Future<Map<String, dynamic>> checkFolderAccess(String uri) async {
    checkCount++;
    return {
      'folderAccessible': folderAccessible,
      'permissionStatus': folderAccessible ? 'available' : 'revoked',
      'accessErrors': folderAccessible ? <String>[] : ['permission revoked'],
    };
  }

  @override
  Future<Map<String, dynamic>> scanRecordings(String uri) async => {
    'folderAccessible': folderAccessible,
    'files': files,
    'accessErrors': <String>[],
  };
}
