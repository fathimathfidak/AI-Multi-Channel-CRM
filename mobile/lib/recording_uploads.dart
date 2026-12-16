import 'dart:async';
import 'dart:math' as math;

import 'package:flutter/foundation.dart';

import 'api.dart';
import 'call_sessions.dart';
import 'recording_access_client.dart';
import 'recording_associations.dart';

abstract interface class RecordingTransferClient {
  Future<Map<String, dynamic>> prepareUpload({
    required String folderUri,
    required DetectedRecording recording,
  });

  Future<Map<String, dynamic>> createDownloadTarget();

  Future<Map<String, dynamic>> saveDownload({
    required String transferId,
    required String fileName,
  });

  Future<void> release(String transferId);
}

class MethodChannelRecordingTransferClient implements RecordingTransferClient {
  const MethodChannelRecordingTransferClient({required this.accessClient});

  final RecordingAccessClient accessClient;

  @override
  Future<Map<String, dynamic>> prepareUpload({
    required String folderUri,
    required DetectedRecording recording,
  }) => accessClient.prepareRecordingUpload(
    treeUri: folderUri,
    documentUri: recording.documentUri,
    fileId: recording.id,
  );

  @override
  Future<Map<String, dynamic>> createDownloadTarget() =>
      accessClient.createRecordingDownloadTarget();

  @override
  Future<Map<String, dynamic>> saveDownload({
    required String transferId,
    required String fileName,
  }) => accessClient.saveRecordingDownload(
    transferId: transferId,
    fileName: fileName,
  );

  @override
  Future<void> release(String transferId) async {
    final result = await accessClient.releaseRecordingTransfer(transferId);
    if (result['success'] != true) {
      throw StateError('The temporary recording file could not be removed.');
    }
  }
}

abstract interface class CallRecordingBackend {
  Future<void> registerSession(CallSession session);

  Future<Map<String, dynamic>> upload({
    required int leadId,
    required CallSession session,
    required DetectedRecording recording,
    required String filePath,
    required void Function(int sentBytes, int totalBytes) onProgress,
  });
}

class ApiCallRecordingBackend implements CallRecordingBackend {
  const ApiCallRecordingBackend();

  @override
  Future<void> registerSession(CallSession session) async {
    await CrmApi.put(
      '/call-recordings/sessions/${Uri.encodeComponent(session.id)}',
      body: {
        'lead_id': session.leadId,
        'phone_number': session.phoneNumber,
        'initiated_at': session.initiatedAt.toUtc().toIso8601String(),
        'ended_at': session.endedAt?.toUtc().toIso8601String(),
        'session_status': session.status.name,
        'call_state': session.callState,
      },
    );
  }

  @override
  Future<Map<String, dynamic>> upload({
    required int leadId,
    required CallSession session,
    required DetectedRecording recording,
    required String filePath,
    required void Function(int sentBytes, int totalBytes) onProgress,
  }) => CrmApi.uploadFile(
    '/call-recordings/upload',
    fields: {
      'lead_id': '$leadId',
      'call_session_id': session.id,
      'client_recording_id': recording.id,
      if (recording.durationMs != null)
        'duration_ms': '${recording.durationMs}',
      if (recording.lastModifiedMs != null)
        'recorded_at': DateTime.fromMillisecondsSinceEpoch(
          recording.lastModifiedMs!,
          isUtc: true,
        ).toUtc().toIso8601String(),
    },
    fileField: 'recording',
    filePath: filePath,
    fileName: recording.name ?? 'call-recording',
    onProgress: onProgress,
  );
}

class CallRecordingApi {
  const CallRecordingApi({
    this.transferClient = const MethodChannelRecordingTransferClient(
      accessClient: RecordingAccessClient(),
    ),
  });

  final RecordingTransferClient transferClient;

  Future<List<Map<String, dynamic>>> listForLead(int leadId) async {
    final response = await CrmApi.get('/call-recordings/leads/$leadId');
    final raw = response['recordings'];
    if (raw is! List) {
      throw const FormatException(
        'The server returned recording data without a list.',
      );
    }
    return raw
        .map((item) {
          if (item is! Map ||
              item['recording_id'] is! String ||
              item['call_session_id'] is! String ||
              item['original_filename'] is! String ||
              item['lead_id'] is! num ||
              item['file_size_bytes'] is! num) {
            throw const FormatException(
              'The server returned invalid recording metadata.',
            );
          }
          return item.map((key, value) => MapEntry('$key', value));
        })
        .toList(growable: false);
  }

  String streamUrl(String recordingId) =>
      '${CrmApi.baseUrl}/call-recordings/'
      '${Uri.encodeComponent(recordingId)}/stream';

  Future<Map<String, dynamic>> downloadAndSave(
    Map<String, dynamic> recording, {
    required void Function(int receivedBytes, int? totalBytes) onProgress,
  }) async {
    final recordingId = recording['recording_id'];
    if (recordingId is! String || recordingId.isEmpty) {
      throw const FormatException('The recording identifier is invalid.');
    }
    final target = await transferClient.createDownloadTarget();
    final transferId = target['transferId'];
    final filePath = target['filePath'];
    if (transferId is! String || filePath is! String) {
      throw const FormatException(
        'Android returned an invalid temporary recording location.',
      );
    }
    try {
      await CrmApi.downloadFileToPath(
        '/call-recordings/${Uri.encodeComponent(recordingId)}/download',
        filePath: filePath,
        onProgress: onProgress,
      );
      return await transferClient.saveDownload(
        transferId: transferId,
        fileName: _safeDownloadName(
          recording['original_filename'] is String
              ? recording['original_filename'] as String
              : 'call-recording',
        ),
      );
    } finally {
      await transferClient.release(transferId);
    }
  }

  String _safeDownloadName(String fileName) {
    final sanitized = fileName
        .replaceAll(RegExp(r'[/\\:*?"<>|\r\n]'), '_')
        .trim();
    return sanitized.isEmpty ? 'call-recording' : sanitized;
  }
}

class RecordingUploadProgress {
  const RecordingUploadProgress({
    required this.sentBytes,
    required this.totalBytes,
  });

  final int sentBytes;
  final int totalBytes;

  double get fraction =>
      totalBytes <= 0 ? 0 : (sentBytes / totalBytes).clamp(0, 1).toDouble();
}

class RecordingUploadManager extends ChangeNotifier {
  RecordingUploadManager({
    required this.associations,
    required this.folderSelection,
    required this.transferClient,
    required this.backend,
    DateTime Function()? clock,
  }) : _clock = clock ?? DateTime.now;

  static final Set<String> _activeRecordingIds = {};

  final RecordingAssociationManager associations;
  final RecordingFolderSelection folderSelection;
  final RecordingTransferClient transferClient;
  final CallRecordingBackend backend;
  final DateTime Function() _clock;
  final Map<String, RecordingUploadProgress> _progress = {};
  Future<void>? _initializing;
  DateTime? _lastProgressNotification;
  bool _disposed = false;
  String? _error;

  String? get error => _error;

  RecordingUploadProgress? progressFor(String recordingId) =>
      _progress[recordingId];

  Future<void> initialize() => _initializing ??= _initialize();

  Future<void> _initialize() async {
    await associations.initialize();
    await associations.recoverInterruptedUploads();
  }

  Future<void> uploadEligible(List<CallSession> sessions) async {
    await initialize();
    final eligible = associations.associations.where((association) {
      if (association.status != RecordingAssociationStatus.matched ||
          association.associatedCallSessionId == null ||
          association.uploadStatus == RecordingUploadStatus.uploaded ||
          !association.sourceAvailable) {
        return false;
      }
      if (association.uploadStatus == RecordingUploadStatus.pending ||
          association.uploadStatus ==
              RecordingUploadStatus.waitingForStability) {
        return true;
      }
      if (association.uploadStatus != RecordingUploadStatus.failed) {
        return false;
      }
      return _retryDue(association);
    }).toList();
    for (final association in eligible) {
      await uploadConfirmed(association.recording.id, sessions);
    }
  }

  Future<void> retryUpload(String recordingId, List<CallSession> sessions) =>
      uploadConfirmed(recordingId, sessions, forceRetry: true);

  Future<void> uploadConfirmed(
    String recordingId,
    List<CallSession> sessions, {
    bool forceRetry = false,
  }) async {
    await initialize();
    if (!_activeRecordingIds.add(recordingId)) return;
    String? transferId;
    try {
      final association = _association(recordingId);
      if (association.status != RecordingAssociationStatus.matched ||
          association.associatedLeadId == null ||
          association.associatedCallSessionId == null ||
          association.uploadStatus == RecordingUploadStatus.uploaded ||
          !association.sourceAvailable) {
        return;
      }
      if (association.uploadStatus == RecordingUploadStatus.failed &&
          !forceRetry &&
          !_retryDue(association)) {
        return;
      }
      final session = _sessionFor(association, sessions);
      if (session == null) {
        await associations.updateUploadState(
          recordingId: recordingId,
          status: RecordingUploadStatus.waitingForSession,
          error: 'The locally stored call session is unavailable.',
        );
        return;
      }
      if (association.stableScanCount < 2 || !association.recording.readable) {
        await associations.updateUploadState(
          recordingId: recordingId,
          status: RecordingUploadStatus.waitingForStability,
          error: association.recording.readable
              ? 'Waiting for recording metadata to remain stable across scans.'
              : 'Android cannot read the recording yet. Refresh after it finishes.',
        );
        return;
      }
      await associations.updateUploadState(
        recordingId: recordingId,
        status: RecordingUploadStatus.uploading,
        recordAttempt: true,
      );
      _error = null;
      _notifyListeners();
      final folderUri = await folderSelection.readSelectedFolderUri();
      if (folderUri == null || folderUri.isEmpty) {
        throw StateError(
          'Select the authorized recording folder again before uploading.',
        );
      }
      final prepared = await transferClient.prepareUpload(
        folderUri: folderUri,
        recording: association.recording,
      );
      final filePath = prepared['filePath'];
      transferId = prepared['transferId'] as String?;
      if (filePath is! String || transferId == null) {
        throw const FormatException(
          'Android returned an invalid temporary recording file.',
        );
      }
      await backend.registerSession(session);
      _error = null;
      _notifyListeners();
      final response = await backend.upload(
        leadId: association.associatedLeadId!,
        session: session,
        recording: association.recording,
        filePath: filePath,
        onProgress: (sent, total) {
          _progress[recordingId] = RecordingUploadProgress(
            sentBytes: sent,
            totalBytes: total,
          );
          _notifyProgress();
        },
      );
      final recording = response['recording'];
      final remoteId = recording is Map ? recording['recording_id'] : null;
      if (remoteId is! String || remoteId.isEmpty) {
        throw const FormatException(
          'The server did not confirm the stored recording.',
        );
      }
      await associations.updateUploadState(
        recordingId: recordingId,
        status: RecordingUploadStatus.uploaded,
        remoteRecordingId: remoteId,
      );
      _progress.remove(recordingId);
    } catch (error) {
      _error = '$error';
      try {
        await associations.updateUploadState(
          recordingId: recordingId,
          status: RecordingUploadStatus.failed,
          error: '$error',
        );
      } catch (persistError) {
        _error =
            'Upload failed ($error); its local status could not be saved '
            '($persistError).';
      }
    } finally {
      _progress.remove(recordingId);
      if (transferId != null) {
        try {
          await transferClient.release(transferId);
        } catch (error) {
          _error = 'The temporary recording copy could not be removed: $error';
        }
      }
      _activeRecordingIds.remove(recordingId);
      _notifyListeners();
    }
  }

  bool _retryDue(RecordingAssociation association) {
    final attemptedAt = association.lastUploadAttemptAtMs;
    if (attemptedAt == null) return true;
    final exponent = math.max(
      0,
      math.min(association.uploadAttemptCount - 1, 5),
    );
    final delay = Duration(seconds: math.min(300, 15 * (1 << exponent)));
    final lastAttempt = DateTime.fromMillisecondsSinceEpoch(
      attemptedAt,
      isUtc: true,
    );
    return !_clock().toUtc().isBefore(lastAttempt.add(delay));
  }

  RecordingAssociation _association(String recordingId) {
    return associations.associations.firstWhere(
      (item) => item.recording.id == recordingId,
      orElse: () => throw StateError('The recording association was removed.'),
    );
  }

  CallSession? _sessionFor(
    RecordingAssociation association,
    List<CallSession> sessions,
  ) {
    for (final session in sessions) {
      if (session.id == association.associatedCallSessionId &&
          session.leadId == association.associatedLeadId) {
        return session;
      }
    }
    return null;
  }

  void _notifyProgress() {
    final now = _clock();
    if (_lastProgressNotification != null &&
        now.difference(_lastProgressNotification!) <
            const Duration(milliseconds: 100)) {
      return;
    }
    _lastProgressNotification = now;
    _notifyListeners();
  }

  void _notifyListeners() {
    if (!_disposed) notifyListeners();
  }

  @override
  void dispose() {
    _disposed = true;
    super.dispose();
  }
}
