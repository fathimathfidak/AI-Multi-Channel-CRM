import 'dart:async';
import 'dart:convert';

import 'package:flutter/foundation.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';

import 'call_sessions.dart';
import 'recording_access_client.dart';

enum RecordingAssociationStatus {
  matched,
  pendingConfirmation,
  unmatched,
  duplicate,
  unavailable,
}

enum RecordingUploadStatus {
  waitingForAssociation,
  waitingForSession,
  waitingForStability,
  pending,
  uploading,
  uploaded,
  failed,
}

extension RecordingUploadStatusLabel on RecordingUploadStatus {
  String get label => switch (this) {
    RecordingUploadStatus.waitingForAssociation => 'Not uploaded',
    RecordingUploadStatus.waitingForSession => 'No call session selected',
    RecordingUploadStatus.waitingForStability =>
      'Waiting for recording to finish',
    RecordingUploadStatus.pending => 'Ready to upload',
    RecordingUploadStatus.uploading => 'Uploading',
    RecordingUploadStatus.uploaded => 'Uploaded',
    RecordingUploadStatus.failed => 'Upload failed',
  };
}

extension RecordingAssociationStatusLabel on RecordingAssociationStatus {
  String get label => switch (this) {
    RecordingAssociationStatus.matched => 'Matched',
    RecordingAssociationStatus.pendingConfirmation => 'Pending confirmation',
    RecordingAssociationStatus.unmatched => 'Unmatched',
    RecordingAssociationStatus.duplicate => 'Duplicate',
    RecordingAssociationStatus.unavailable => 'Unavailable',
  };
}

class DetectedRecording {
  const DetectedRecording({
    required this.id,
    required this.documentUri,
    required this.name,
    required this.mimeType,
    required this.sizeBytes,
    required this.lastModifiedMs,
    required this.durationMs,
    required this.readable,
    required this.isNew,
  });

  final String id;
  final String documentUri;
  final String? name;
  final String? mimeType;
  final int? sizeBytes;
  final int? lastModifiedMs;
  final int? durationMs;
  final bool readable;
  final bool isNew;

  String get stabilitySignature =>
      jsonEncode([sizeBytes, lastModifiedMs, durationMs, readable]);

  factory DetectedRecording.fromMap(Map<String, dynamic> map) {
    final id = map['fileId'];
    final documentUri = map['documentUri'];
    if (id is! String ||
        id.isEmpty ||
        documentUri is! String ||
        documentUri.isEmpty) {
      throw const FormatException(
        'Android returned recording metadata without a stable ID or URI.',
      );
    }
    final name = _optionalString(map['name'], 'name');
    final mimeType = _optionalString(map['mimeType'], 'mime type');
    final sizeBytes = _metadataInt(map['sizeBytes'], 'file size');
    final lastModifiedMs = _metadataInt(
      map['lastModifiedMs'],
      'modification time',
    );
    final durationMs = _metadataInt(map['durationMs'], 'duration');
    if (map['readable'] != null && map['readable'] is! bool) {
      throw const FormatException(
        'Android returned an invalid readability value.',
      );
    }
    if (map['isNew'] != null && map['isNew'] is! bool) {
      throw const FormatException('Android returned an invalid new-file flag.');
    }
    return DetectedRecording(
      id: id,
      documentUri: documentUri,
      name: name,
      mimeType: mimeType,
      sizeBytes: sizeBytes,
      lastModifiedMs: lastModifiedMs == 0 ? null : lastModifiedMs,
      durationMs: durationMs,
      readable: map['readable'] == true,
      isNew: map['isNew'] == true,
    );
  }

  Map<String, dynamic> toJson() => {
    'id': id,
    'documentUri': documentUri,
    'name': name,
    'mimeType': mimeType,
    'sizeBytes': sizeBytes,
    'lastModifiedMs': lastModifiedMs,
    'durationMs': durationMs,
    'readable': readable,
    'isNew': isNew,
  };

  factory DetectedRecording.fromJson(Map<String, dynamic> json) =>
      DetectedRecording.fromMap({...json, 'fileId': json['id']});
}

class RecordingAssociation {
  const RecordingAssociation({
    required this.recording,
    required this.sourceFolderUri,
    required this.status,
    required this.sourceAvailable,
    required this.firstSeenAtMs,
    required this.stableScanCount,
    required this.stabilitySignature,
    required this.stabilityObservedAtMs,
    this.statusBeforeUnavailable,
    this.associatedCallSessionId,
    this.associatedLeadId,
    this.matchingMethod,
    this.confidence,
    this.evidence = const [],
    this.candidateSessionIds = const [],
    this.availabilityNote,
    this.duplicateOfRecordingId,
    this.uploadStatus = RecordingUploadStatus.waitingForAssociation,
    this.remoteRecordingId,
    this.uploadError,
    this.uploadAttemptCount = 0,
    this.lastUploadAttemptAtMs,
  });

  final DetectedRecording recording;
  final String sourceFolderUri;
  final RecordingAssociationStatus status;
  final RecordingAssociationStatus? statusBeforeUnavailable;
  final bool sourceAvailable;
  final String? associatedCallSessionId;
  final int? associatedLeadId;
  final String? matchingMethod;
  final String? confidence;
  final List<String> evidence;
  final List<String> candidateSessionIds;
  final String? availabilityNote;
  final String? duplicateOfRecordingId;
  final RecordingUploadStatus uploadStatus;
  final String? remoteRecordingId;
  final String? uploadError;
  final int uploadAttemptCount;
  final int? lastUploadAttemptAtMs;
  final int firstSeenAtMs;
  final int stableScanCount;
  final String stabilitySignature;
  final int stabilityObservedAtMs;

  RecordingAssociation copyWith({
    DetectedRecording? recording,
    RecordingAssociationStatus? status,
    RecordingAssociationStatus? statusBeforeUnavailable,
    bool clearStatusBeforeUnavailable = false,
    bool? sourceAvailable,
    String? associatedCallSessionId,
    int? associatedLeadId,
    bool clearAssociation = false,
    String? matchingMethod,
    String? confidence,
    List<String>? evidence,
    List<String>? candidateSessionIds,
    String? availabilityNote,
    bool clearAvailabilityNote = false,
    String? duplicateOfRecordingId,
    bool clearDuplicateOfRecordingId = false,
    RecordingUploadStatus? uploadStatus,
    String? remoteRecordingId,
    bool clearRemoteRecordingId = false,
    String? uploadError,
    bool clearUploadError = false,
    int? uploadAttemptCount,
    int? lastUploadAttemptAtMs,
    int? stableScanCount,
    String? stabilitySignature,
    int? stabilityObservedAtMs,
  }) {
    return RecordingAssociation(
      recording: recording ?? this.recording,
      sourceFolderUri: sourceFolderUri,
      status: status ?? this.status,
      statusBeforeUnavailable: clearStatusBeforeUnavailable
          ? null
          : statusBeforeUnavailable ?? this.statusBeforeUnavailable,
      sourceAvailable: sourceAvailable ?? this.sourceAvailable,
      associatedCallSessionId: clearAssociation
          ? null
          : associatedCallSessionId ?? this.associatedCallSessionId,
      associatedLeadId: clearAssociation
          ? null
          : associatedLeadId ?? this.associatedLeadId,
      matchingMethod:
          matchingMethod ?? (clearAssociation ? null : this.matchingMethod),
      confidence: confidence ?? (clearAssociation ? null : this.confidence),
      evidence: evidence ?? this.evidence,
      candidateSessionIds: candidateSessionIds ?? this.candidateSessionIds,
      availabilityNote: clearAvailabilityNote
          ? null
          : availabilityNote ?? this.availabilityNote,
      duplicateOfRecordingId: clearDuplicateOfRecordingId
          ? null
          : duplicateOfRecordingId ?? this.duplicateOfRecordingId,
      uploadStatus: uploadStatus ?? this.uploadStatus,
      remoteRecordingId: clearRemoteRecordingId
          ? null
          : remoteRecordingId ?? this.remoteRecordingId,
      uploadError: clearUploadError ? null : uploadError ?? this.uploadError,
      uploadAttemptCount: uploadAttemptCount ?? this.uploadAttemptCount,
      lastUploadAttemptAtMs:
          lastUploadAttemptAtMs ?? this.lastUploadAttemptAtMs,
      firstSeenAtMs: firstSeenAtMs,
      stableScanCount: stableScanCount ?? this.stableScanCount,
      stabilitySignature: stabilitySignature ?? this.stabilitySignature,
      stabilityObservedAtMs:
          stabilityObservedAtMs ?? this.stabilityObservedAtMs,
    );
  }

  Map<String, dynamic> toJson() => {
    'recording': recording.toJson(),
    'sourceFolderUri': sourceFolderUri,
    'status': status.name,
    'statusBeforeUnavailable': statusBeforeUnavailable?.name,
    'sourceAvailable': sourceAvailable,
    'associatedCallSessionId': associatedCallSessionId,
    'associatedLeadId': associatedLeadId,
    'matchingMethod': matchingMethod,
    'confidence': confidence,
    'evidence': evidence,
    'candidateSessionIds': candidateSessionIds,
    'availabilityNote': availabilityNote,
    'duplicateOfRecordingId': duplicateOfRecordingId,
    'uploadStatus': uploadStatus.name,
    'remoteRecordingId': remoteRecordingId,
    'uploadError': uploadError,
    'uploadAttemptCount': uploadAttemptCount,
    'lastUploadAttemptAtMs': lastUploadAttemptAtMs,
    'firstSeenAtMs': firstSeenAtMs,
    'stableScanCount': stableScanCount,
    'stabilitySignature': stabilitySignature,
    'stabilityObservedAtMs': stabilityObservedAtMs,
  };

  factory RecordingAssociation.fromJson(Map<String, dynamic> json) {
    final rawRecording = json['recording'];
    final status = _associationStatus(json['status']);
    final previousStatus = json['statusBeforeUnavailable'] == null
        ? null
        : _associationStatus(json['statusBeforeUnavailable']);
    final uploadStatus =
        _recordingUploadStatus(json['uploadStatus']) ??
        (status == RecordingAssociationStatus.matched
            ? json['associatedCallSessionId'] is String
                  ? RecordingUploadStatus.pending
                  : RecordingUploadStatus.waitingForSession
            : RecordingUploadStatus.waitingForAssociation);
    if (rawRecording is! Map ||
        status == null ||
        json['sourceFolderUri'] is! String ||
        json['firstSeenAtMs'] is! int) {
      throw const FormatException('Saved recording association is invalid.');
    }
    final rawEvidence = json['evidence'];
    final rawCandidates = json['candidateSessionIds'];
    return RecordingAssociation(
      recording: DetectedRecording.fromJson(
        rawRecording.map((key, value) => MapEntry('$key', value)),
      ),
      sourceFolderUri: json['sourceFolderUri'] as String,
      status: status,
      statusBeforeUnavailable: previousStatus,
      sourceAvailable: json['sourceAvailable'] == true,
      associatedCallSessionId: json['associatedCallSessionId'] as String?,
      associatedLeadId: json['associatedLeadId'] as int?,
      matchingMethod: json['matchingMethod'] as String?,
      confidence: json['confidence'] as String?,
      evidence: rawEvidence is List
          ? rawEvidence.map((item) => '$item').toList()
          : const [],
      candidateSessionIds: rawCandidates is List
          ? rawCandidates.map((item) => '$item').toList()
          : const [],
      availabilityNote: json['availabilityNote'] as String?,
      duplicateOfRecordingId: json['duplicateOfRecordingId'] as String?,
      uploadStatus: uploadStatus,
      remoteRecordingId: json['remoteRecordingId'] as String?,
      uploadError: json['uploadError'] as String?,
      uploadAttemptCount: _nonNegativeInt(json['uploadAttemptCount']) ?? 0,
      lastUploadAttemptAtMs: _nonNegativeInt(json['lastUploadAttemptAtMs']),
      firstSeenAtMs: json['firstSeenAtMs'] as int,
      stableScanCount: _nonNegativeInt(json['stableScanCount']) ?? 1,
      stabilitySignature: json['stabilitySignature'] as String? ?? '',
      stabilityObservedAtMs:
          _nonNegativeInt(json['stabilityObservedAtMs']) ??
          (json['firstSeenAtMs'] as int),
    );
  }
}

class RecordingAssociationSnapshot {
  const RecordingAssociationSnapshot({
    this.folderUri,
    this.observedFileIds = const {},
    this.associations = const [],
  });

  final String? folderUri;
  final Set<String> observedFileIds;
  final List<RecordingAssociation> associations;

  Map<String, dynamic> toJson() => {
    'folderUri': folderUri,
    'observedFileIds': observedFileIds.toList(),
    'associations': associations.map((item) => item.toJson()).toList(),
  };

  factory RecordingAssociationSnapshot.fromJson(Map<String, dynamic> json) {
    final rawIds = json['observedFileIds'];
    final rawAssociations = json['associations'];
    if ((rawIds != null && rawIds is! List) ||
        (rawAssociations != null && rawAssociations is! List)) {
      throw const FormatException(
        'Saved recording detection history is invalid.',
      );
    }
    return RecordingAssociationSnapshot(
      folderUri: json['folderUri'] as String?,
      observedFileIds: rawIds is List
          ? rawIds.whereType<String>().toSet()
          : const {},
      associations: rawAssociations is List
          ? rawAssociations.map((item) {
              if (item is! Map) {
                throw const FormatException(
                  'Saved recording association entry is invalid.',
                );
              }
              return RecordingAssociation.fromJson(
                item.map((key, value) => MapEntry('$key', value)),
              );
            }).toList()
          : const [],
    );
  }
}

abstract interface class RecordingAssociationStore {
  Future<RecordingAssociationSnapshot> read();

  Future<void> write(RecordingAssociationSnapshot snapshot);
}

class SecureRecordingAssociationStore implements RecordingAssociationStore {
  SecureRecordingAssociationStore({
    this.storage = const FlutterSecureStorage(),
  });

  static const _key = 'crm_recording_associations_v1';
  final FlutterSecureStorage storage;

  @override
  Future<RecordingAssociationSnapshot> read() async {
    final encoded = await storage.read(key: _key);
    if (encoded == null || encoded.isEmpty) {
      return const RecordingAssociationSnapshot();
    }
    final decoded = jsonDecode(encoded);
    if (decoded is! Map) {
      throw const FormatException(
        'Saved recording association history is invalid.',
      );
    }
    return RecordingAssociationSnapshot.fromJson(
      decoded.map((key, value) => MapEntry('$key', value)),
    );
  }

  @override
  Future<void> write(RecordingAssociationSnapshot snapshot) =>
      storage.write(key: _key, value: jsonEncode(snapshot.toJson()));
}

abstract interface class RecordingFolderSelection {
  Future<String?> readSelectedFolderUri();
}

class SecureRecordingFolderSelection implements RecordingFolderSelection {
  SecureRecordingFolderSelection({this.storage = const FlutterSecureStorage()});

  final FlutterSecureStorage storage;

  @override
  Future<String?> readSelectedFolderUri() =>
      storage.read(key: recordingFolderUriStorageKey);
}

class RecordingScanSummary {
  const RecordingScanSummary({
    required this.folderAccessible,
    required this.newRecordings,
    required this.pendingConfirmations,
    required this.shouldRetry,
    required this.message,
    this.accessErrors = const [],
  });

  final bool folderAccessible;
  final int newRecordings;
  final int pendingConfirmations;
  final bool shouldRetry;
  final String message;
  final List<String> accessErrors;
}

class RecordingAssociationManager extends ChangeNotifier {
  RecordingAssociationManager({
    required this.store,
    required this.scanner,
    required this.folderSelection,
    DateTime Function()? clock,
    this.stabilityDelay = const Duration(seconds: 5),
  }) : _clock = clock ?? DateTime.now;

  final RecordingAssociationStore store;
  final RecordingScanClient scanner;
  final RecordingFolderSelection folderSelection;
  final DateTime Function() _clock;
  final Duration stabilityDelay;
  RecordingAssociationSnapshot _snapshot = const RecordingAssociationSnapshot();
  Future<void>? _initializing;
  Future<RecordingScanSummary>? _activeScan;
  String? _error;
  String? _folderStatus;
  bool? _folderAccessible;
  bool _isScanning = false;
  bool _disposed = false;

  List<RecordingAssociation> get associations =>
      List.unmodifiable(_snapshot.associations);
  String? get error => _error;
  String? get folderStatus => _folderStatus;
  bool? get folderAccessible => _folderAccessible;
  bool get isScanning => _isScanning;

  Future<void> initialize() => _initializing ??= _initialize();

  Future<void> _initialize() async {
    _snapshot = await store.read();
    _notifyListeners();
  }

  Future<RecordingScanSummary> scanAndMatch({
    required List<CallSession> sessions,
  }) async {
    final currentScan = _activeScan;
    if (currentScan != null) return currentScan;
    final pending = _scanAndMatch(sessions);
    _activeScan = pending;
    try {
      return await pending;
    } finally {
      if (identical(_activeScan, pending)) _activeScan = null;
    }
  }

  Future<RecordingScanSummary> _scanAndMatch(List<CallSession> sessions) async {
    await initialize();
    _isScanning = true;
    _error = null;
    _notifyListeners();
    try {
      final folderUri = await folderSelection.readSelectedFolderUri();
      if (folderUri == null || folderUri.isEmpty) {
        return await _markFolderUnavailable(
          'No recording folder selected. Select one in Recording Access Test.',
          const [],
        );
      }

      final access = await scanner.checkFolderAccess(folderUri);
      if (access['folderAccessible'] != true) {
        final errors = _asStrings(access['accessErrors']);
        return await _markFolderUnavailable(
          access['permissionStatus']?.toString() ??
              'The selected recording folder is unavailable.',
          errors,
        );
      }

      final result = await scanner.scanRecordings(folderUri);
      if (result['folderAccessible'] != true) {
        final errors = _asStrings(result['accessErrors']);
        return await _markFolderUnavailable(
          result['permissionStatus']?.toString() ??
              'Access to the selected recording folder was lost.',
          errors,
        );
      }

      final rawFiles = result['files'];
      if (rawFiles is! List) {
        throw const FormatException(
          'Android returned recording scan data without a file list.',
        );
      }
      final accessErrors = _asStrings(result['accessErrors']);
      final currentFiles = <DetectedRecording>[];
      final invalidFiles = <String>[];
      for (final rawFile in rawFiles) {
        if (rawFile is! Map) {
          invalidFiles.add('Android returned malformed recording metadata.');
          continue;
        }
        try {
          currentFiles.add(
            DetectedRecording.fromMap(
              rawFile.map((key, value) => MapEntry('$key', value)),
            ),
          );
        } on FormatException catch (error) {
          invalidFiles.add(error.message);
        }
      }

      final now = _clock().toUtc();
      final nowMs = now.millisecondsSinceEpoch;
      final sameFolder = _snapshot.folderUri == folderUri;
      final observedIds = sameFolder
          ? Set<String>.of(_snapshot.observedFileIds)
          : <String>{};
      final seenInCurrentScan = <String>{};
      final updated = List<RecordingAssociation>.of(_snapshot.associations);
      var newRecordings = 0;
      final fullScan = accessErrors.isEmpty && invalidFiles.isEmpty;

      for (final file in currentFiles) {
        if (!seenInCurrentScan.add(file.id)) continue;
        final index = updated.indexWhere(
          (association) => association.recording.id == file.id,
        );
        if (index >= 0) {
          final existing = updated[index];
          final restoredStatus =
              existing.status == RecordingAssociationStatus.unavailable
              ? existing.statusBeforeUnavailable ??
                    RecordingAssociationStatus.unmatched
              : existing.status;
          final stable = _updateStability(existing, file, nowMs);
          var next = existing.copyWith(
            recording: file,
            status: restoredStatus,
            clearStatusBeforeUnavailable:
                existing.status == RecordingAssociationStatus.unavailable,
            sourceAvailable: true,
            clearAvailabilityNote: true,
            stableScanCount: stable.count,
            stabilitySignature: stable.signature,
            stabilityObservedAtMs: stable.observedAtMs,
          );
          if (restoredStatus != RecordingAssociationStatus.matched &&
              restoredStatus != RecordingAssociationStatus.duplicate) {
            next = _applyAssessment(
              next,
              sessions,
              now,
              reservedSessionIds: _reservedSessionIds(updated, file.id),
            );
          }
          updated[index] = next;
        } else {
          final timeCandidates = _timeCandidates(file, sessions);
          final shouldIngest = file.isNew || timeCandidates.isNotEmpty;
          if (shouldIngest) {
            final association = RecordingAssociation(
              recording: file,
              sourceFolderUri: folderUri,
              status: RecordingAssociationStatus.unmatched,
              sourceAvailable: true,
              firstSeenAtMs: nowMs,
              stableScanCount: 1,
              stabilitySignature: file.stabilitySignature,
              stabilityObservedAtMs: nowMs,
            );
            updated.add(
              _applyAssessment(
                association,
                sessions,
                now,
                reservedSessionIds: _reservedSessionIds(updated, file.id),
              ),
            );
            newRecordings++;
          }
        }
        observedIds.add(file.id);
      }

      if (fullScan) {
        for (var index = 0; index < updated.length; index++) {
          final association = updated[index];
          if (association.sourceFolderUri == folderUri &&
              !seenInCurrentScan.contains(association.recording.id)) {
            updated[index] = _makeUnavailable(
              association,
              'The recording is no longer present in the selected folder.',
            );
          } else if (association.sourceFolderUri != folderUri &&
              association.sourceAvailable) {
            updated[index] = _makeUnavailable(
              association,
              'A different recording folder is currently selected.',
            );
          }
        }
      }

      _snapshot = RecordingAssociationSnapshot(
        folderUri: folderUri,
        observedFileIds: observedIds,
        associations: updated,
      );
      await _persist();
      _folderAccessible = true;
      _folderStatus = 'Folder access available';
      final pendingCount = updated
          .where(
            (association) =>
                association.status ==
                RecordingAssociationStatus.pendingConfirmation,
          )
          .length;
      final shouldRetry =
          updated.any(
            (association) =>
                association.sourceAvailable && association.stableScanCount < 2,
          ) ||
          _hasRecentUnresolvedSession(sessions, now);
      _notifyListeners();
      return RecordingScanSummary(
        folderAccessible: true,
        newRecordings: newRecordings,
        pendingConfirmations: pendingCount,
        shouldRetry: shouldRetry,
        message: 'Scanned ${currentFiles.length} audio file(s).',
        accessErrors: [...accessErrors, ...invalidFiles],
      );
    } catch (error) {
      _error = '$error';
      _notifyListeners();
      rethrow;
    } finally {
      _isScanning = false;
      _notifyListeners();
    }
  }

  Future<RecordingScanSummary> _markFolderUnavailable(
    String message,
    List<String> accessErrors,
  ) async {
    _folderAccessible = false;
    _folderStatus = message;
    final updated = _snapshot.associations
        .map((item) => _makeUnavailable(item, message))
        .toList();
    _snapshot = RecordingAssociationSnapshot(
      folderUri: _snapshot.folderUri,
      observedFileIds: _snapshot.observedFileIds,
      associations: updated,
    );
    await _persist();
    _notifyListeners();
    return RecordingScanSummary(
      folderAccessible: false,
      newRecordings: 0,
      pendingConfirmations: updated
          .where(
            (association) =>
                association.status ==
                RecordingAssociationStatus.pendingConfirmation,
          )
          .length,
      shouldRetry: false,
      message: message,
      accessErrors: accessErrors,
    );
  }

  Future<RecordingAssociationStatus> confirmAssociation({
    required String recordingId,
    required int leadId,
    required List<CallSession> sessions,
    String? callSessionId,
  }) async {
    await initialize();
    final index = _snapshot.associations.indexWhere(
      (item) => item.recording.id == recordingId,
    );
    if (index < 0) {
      throw StateError('This recording is no longer in the local review list.');
    }
    final association = _snapshot.associations[index];
    if (!association.sourceAvailable ||
        association.status == RecordingAssociationStatus.unavailable) {
      throw StateError(
        'The recording source is unavailable. Restore folder access and scan again.',
      );
    }
    if (callSessionId != null &&
        !sessions.any(
          (session) => session.id == callSessionId && session.leadId == leadId,
        )) {
      throw ArgumentError(
        'The selected call session does not belong to this lead.',
      );
    }
    if (association.status == RecordingAssociationStatus.matched) {
      if (association.associatedLeadId == leadId &&
          association.associatedCallSessionId == callSessionId) {
        return RecordingAssociationStatus.duplicate;
      }
      final attachingSessionToLeadOnlyMatch =
          association.associatedLeadId == leadId &&
          association.associatedCallSessionId == null &&
          callSessionId != null;
      if (!attachingSessionToLeadOnlyMatch) {
        throw StateError(
          'This recording is already associated. Its existing match was preserved.',
        );
      }
    }
    final updated = List<RecordingAssociation>.of(_snapshot.associations);
    updated[index] = association.copyWith(
      status: RecordingAssociationStatus.matched,
      uploadStatus: callSessionId == null
          ? RecordingUploadStatus.waitingForSession
          : RecordingUploadStatus.pending,
      associatedLeadId: leadId,
      associatedCallSessionId: callSessionId,
      matchingMethod: 'manual_confirmation',
      confidence: 'user_confirmed',
      evidence: [
        if (callSessionId == null)
          'Salesperson confirmed this lead without selecting a call session.'
        else
          'Salesperson selected call session $callSessionId.',
      ],
      candidateSessionIds: callSessionId == null ? const [] : [callSessionId],
      clearAssociation: false,
      clearStatusBeforeUnavailable: true,
      clearDuplicateOfRecordingId: true,
    );
    _snapshot = RecordingAssociationSnapshot(
      folderUri: _snapshot.folderUri,
      observedFileIds: _snapshot.observedFileIds,
      associations: updated,
    );
    await _persist();
    _notifyListeners();
    return RecordingAssociationStatus.matched;
  }

  List<RecordingAssociation> forLead(int leadId) => associations
      .where((association) => association.associatedLeadId == leadId)
      .toList(growable: false);

  List<RecordingAssociation> get needingReview => associations
      .where(
        (association) =>
            association.associatedLeadId == null &&
            (association.status ==
                    RecordingAssociationStatus.pendingConfirmation ||
                association.status == RecordingAssociationStatus.unmatched ||
                association.status == RecordingAssociationStatus.unavailable),
      )
      .toList(growable: false);

  _Stability _updateStability(
    RecordingAssociation existing,
    DetectedRecording recording,
    int nowMs,
  ) {
    final signature = recording.stabilitySignature;
    if (existing.stabilitySignature != signature) {
      return _Stability(count: 1, signature: signature, observedAtMs: nowMs);
    }
    if (existing.stableScanCount >= 2 ||
        nowMs - existing.stabilityObservedAtMs <
            stabilityDelay.inMilliseconds) {
      return _Stability(
        count: existing.stableScanCount,
        signature: signature,
        observedAtMs: existing.stabilityObservedAtMs,
      );
    }
    return _Stability(
      count: existing.stableScanCount + 1,
      signature: signature,
      observedAtMs: nowMs,
    );
  }

  RecordingAssociation _applyAssessment(
    RecordingAssociation association,
    List<CallSession> sessions,
    DateTime now, {
    required Set<String> reservedSessionIds,
  }) {
    final recording = association.recording;
    final timeCandidates = _timeCandidates(recording, sessions);
    if (recording.lastModifiedMs == null) {
      return association.copyWith(
        status: RecordingAssociationStatus.unmatched,
        clearAssociation: true,
        matchingMethod: 'none',
        confidence: 'low',
        evidence: const ['Recording modification time is unavailable.'],
        candidateSessionIds: const [],
      );
    }
    if (timeCandidates.isEmpty) {
      return association.copyWith(
        status: RecordingAssociationStatus.unmatched,
        clearAssociation: true,
        matchingMethod: 'none',
        confidence: 'low',
        evidence: const [
          'No locally stored call session falls within the timestamp window.',
        ],
        candidateSessionIds: const [],
      );
    }

    final filenamePhone = _phoneNumberFromName(recording.name);
    if (filenamePhone == null) {
      return association.copyWith(
        status: RecordingAssociationStatus.pendingConfirmation,
        clearAssociation: true,
        matchingMethod: 'timestamp_window',
        confidence: timeCandidates.length == 1 ? 'medium' : 'low',
        evidence: [
          'Recording time overlaps ${timeCandidates.length} call session(s).',
          'No unambiguous international phone number was found in the filename.',
          if (association.stableScanCount < 2)
            'Waiting for an unchanged scan before treating the file as complete.',
        ],
        candidateSessionIds: timeCandidates
            .map((session) => session.id)
            .toList(),
      );
    }

    final phoneCandidates = timeCandidates
        .where(
          (session) => _normalizePhone(session.phoneNumber) == filenamePhone,
        )
        .toList();
    if (phoneCandidates.length == 1) {
      final session = phoneCandidates.single;
      final ready =
          association.stableScanCount >= 2 &&
          recording.readable &&
          (recording.durationMs ?? 0) > 0;
      final canAutoMatch =
          ready &&
          session.status == CallSessionStatus.ended &&
          session.callState == 'idle' &&
          session.stateNote == null &&
          !reservedSessionIds.contains(session.id);
      if (canAutoMatch) {
        return association.copyWith(
          status: RecordingAssociationStatus.matched,
          uploadStatus: RecordingUploadStatus.pending,
          associatedCallSessionId: session.id,
          associatedLeadId: session.leadId,
          matchingMethod: 'exact_filename_phone_and_timestamp',
          confidence: 'high',
          evidence: [
            'An explicit international phone number in the filename exactly matches the lead number.',
            'The file modification time is within the call-session window.',
            'The readable audio duration is non-zero and file metadata was unchanged across scans.',
            'This is a unique session candidate; device call state alone was not used as proof.',
          ],
          candidateSessionIds: [session.id],
        );
      }

      return association.copyWith(
        status: RecordingAssociationStatus.pendingConfirmation,
        clearAssociation: true,
        matchingMethod: reservedSessionIds.contains(session.id)
            ? 'timestamp_and_phone_session_already_has_recording'
            : 'exact_filename_phone_and_timestamp',
        confidence: ready ? 'high' : 'medium',
        evidence: [
          'An explicit international phone number in the filename matches one time-compatible lead session.',
          if (!ready)
            'The file is unreadable, has no positive duration, or has not yet been stable across scans.',
          if (session.status != CallSessionStatus.ended ||
              session.callState != 'idle' ||
              session.stateNote != null)
            'The call session has no sufficiently complete state evidence for automatic association.',
          if (reservedSessionIds.contains(session.id))
            'A recording is already associated with this call session.',
        ],
        candidateSessionIds: [session.id],
      );
    }

    return association.copyWith(
      status: RecordingAssociationStatus.pendingConfirmation,
      clearAssociation: true,
      matchingMethod: 'timestamp_window_phone_conflict_or_ambiguity',
      confidence: 'low',
      evidence: [
        if (phoneCandidates.length > 1)
          'The filename phone number matches multiple time-compatible sessions.'
        else
          'The filename phone number did not uniquely match a time-compatible session.',
        'No lead was associated automatically.',
      ],
      candidateSessionIds: timeCandidates.map((session) => session.id).toList(),
    );
  }

  List<CallSession> _timeCandidates(
    DetectedRecording recording,
    List<CallSession> sessions,
  ) {
    final modifiedMs = recording.lastModifiedMs;
    if (modifiedMs == null) return const [];
    final modified = DateTime.fromMillisecondsSinceEpoch(
      modifiedMs,
      isUtc: true,
    );
    return sessions
        .where((session) {
          if (session.stateNote?.contains('incoming or unrelated') == true) {
            return false;
          }
          final start = session.initiatedAt.toUtc().subtract(
            const Duration(minutes: 2),
          );
          final endAnchor =
              session.endedAt?.toUtc() ??
              session.initiatedAt.toUtc().add(const Duration(hours: 1));
          final end = endAnchor.add(const Duration(minutes: 15));
          return !modified.isBefore(start) && !modified.isAfter(end);
        })
        .toList(growable: false);
  }

  Set<String> _reservedSessionIds(
    List<RecordingAssociation> associations,
    String excludingRecordingId,
  ) => associations
      .where(
        (association) =>
            association.recording.id != excludingRecordingId &&
            association.status == RecordingAssociationStatus.matched &&
            association.associatedCallSessionId != null,
      )
      .map((association) => association.associatedCallSessionId!)
      .toSet();

  bool _hasRecentUnresolvedSession(List<CallSession> sessions, DateTime now) {
    final recentCutoff = now.subtract(const Duration(minutes: 10));
    return sessions.any((session) {
      final anchor = session.endedAt ?? session.initiatedAt;
      final recentlyUnresolved =
          session.status != CallSessionStatus.ended &&
          !anchor.toUtc().isBefore(recentCutoff);
      final recentlyEnded =
          session.endedAt != null &&
          !session.endedAt!.toUtc().isBefore(recentCutoff);
      return recentlyUnresolved || recentlyEnded;
    });
  }

  RecordingAssociation _makeUnavailable(
    RecordingAssociation association,
    String reason,
  ) {
    if (association.status == RecordingAssociationStatus.unavailable) {
      return association.copyWith(
        sourceAvailable: false,
        availabilityNote: reason,
      );
    }
    return association.copyWith(
      statusBeforeUnavailable: association.status,
      status: RecordingAssociationStatus.unavailable,
      sourceAvailable: false,
      availabilityNote: reason,
    );
  }

  Future<void> _persist() => store.write(_snapshot);

  Future<void> updateUploadState({
    required String recordingId,
    required RecordingUploadStatus status,
    String? remoteRecordingId,
    String? error,
    bool recordAttempt = false,
  }) async {
    await initialize();
    final index = _snapshot.associations.indexWhere(
      (item) => item.recording.id == recordingId,
    );
    if (index < 0) {
      throw StateError('The recording association is no longer available.');
    }
    final association = _snapshot.associations[index];
    if (association.status != RecordingAssociationStatus.matched) {
      throw StateError(
        'Only confirmed recording associations can be uploaded.',
      );
    }
    final cleanError = error?.trim();
    final updated = List<RecordingAssociation>.of(_snapshot.associations);
    updated[index] = association.copyWith(
      uploadStatus: status,
      remoteRecordingId: remoteRecordingId,
      uploadError: cleanError == null || cleanError.isEmpty
          ? null
          : cleanError.substring(
              0,
              cleanError.length > 500 ? 500 : cleanError.length,
            ),
      clearUploadError: error == null,
      uploadAttemptCount:
          association.uploadAttemptCount + (recordAttempt ? 1 : 0),
      lastUploadAttemptAtMs: recordAttempt
          ? _clock().toUtc().millisecondsSinceEpoch
          : association.lastUploadAttemptAtMs,
    );
    _snapshot = RecordingAssociationSnapshot(
      folderUri: _snapshot.folderUri,
      observedFileIds: _snapshot.observedFileIds,
      associations: updated,
    );
    await _persist();
    _notifyListeners();
  }

  Future<void> recoverInterruptedUploads() async {
    await initialize();
    var changed = false;
    final updated = _snapshot.associations.map((association) {
      if (association.uploadStatus != RecordingUploadStatus.uploading) {
        return association;
      }
      changed = true;
      return association.copyWith(
        uploadStatus: RecordingUploadStatus.pending,
        uploadError: 'Upload interrupted. It will be retried safely.',
      );
    }).toList();
    if (!changed) return;
    _snapshot = RecordingAssociationSnapshot(
      folderUri: _snapshot.folderUri,
      observedFileIds: _snapshot.observedFileIds,
      associations: updated,
    );
    await _persist();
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

class _Stability {
  const _Stability({
    required this.count,
    required this.signature,
    required this.observedAtMs,
  });

  final int count;
  final String signature;
  final int observedAtMs;
}

RecordingAssociationStatus? _associationStatus(dynamic value) {
  for (final status in RecordingAssociationStatus.values) {
    if (status.name == value) return status;
  }
  return null;
}

RecordingUploadStatus? _recordingUploadStatus(dynamic value) {
  for (final status in RecordingUploadStatus.values) {
    if (status.name == value) return status;
  }
  return null;
}

int? _nonNegativeInt(dynamic value) =>
    value is num && value >= 0 ? value.toInt() : null;

String? _optionalString(dynamic value, String label) {
  if (value == null) return null;
  if (value is! String) {
    throw FormatException('Android returned an invalid recording $label.');
  }
  return value;
}

int? _metadataInt(dynamic value, String label) {
  if (value == null) return null;
  if (value is! num || !value.isFinite || value < 0) {
    throw FormatException('Android returned an invalid recording $label.');
  }
  return value.toInt();
}

String? _phoneNumberFromName(String? name) {
  if (name == null) return null;
  final matches = RegExp(r'(?:\+\d{8,15}|00\d{8,15})').allMatches(name);
  final numbers = <String>{};
  for (final match in matches) {
    final value = match.group(0)!;
    final before = match.start > 0 ? name[match.start - 1] : '';
    final after = match.end < name.length ? name[match.end] : '';
    if (RegExp(r'\d').hasMatch(before) || RegExp(r'\d').hasMatch(after)) {
      continue;
    }
    final normalized = _normalizePhone(value);
    if (normalized != null) numbers.add(normalized);
  }
  return numbers.length == 1 ? numbers.single : null;
}

String? _normalizePhone(String value) {
  var digits = value.replaceAll(RegExp(r'\D'), '');
  if (digits.startsWith('00')) digits = digits.substring(2);
  if (digits.length < 8 || digits.length > 15) return null;
  return digits;
}

List<String> _asStrings(dynamic value) =>
    value is List ? value.map((item) => '$item').toList() : const [];
