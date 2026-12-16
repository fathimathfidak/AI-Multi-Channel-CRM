import 'dart:async';
import 'dart:convert';
import 'dart:math';

import 'package:flutter/foundation.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';

import 'call_session_client.dart';

enum CallSessionStatus { initiated, ringing, active, ended, unknown }

class CallSession {
  const CallSession({
    required this.id,
    required this.leadId,
    required this.phoneNumber,
    required this.initiatedAt,
    required this.status,
    required this.callState,
    required this.callStatePermissionGranted,
    this.endedAt,
    this.stateNote,
    this.lastStateAt,
  });

  final String id;
  final int leadId;
  final String phoneNumber;
  final DateTime initiatedAt;
  final CallSessionStatus status;
  final String callState;
  final bool callStatePermissionGranted;
  final DateTime? endedAt;
  final String? stateNote;
  final DateTime? lastStateAt;

  CallSession copyWith({
    CallSessionStatus? status,
    String? callState,
    DateTime? endedAt,
    String? stateNote,
    DateTime? lastStateAt,
    bool clearEndedAt = false,
    bool clearStateNote = false,
  }) {
    return CallSession(
      id: id,
      leadId: leadId,
      phoneNumber: phoneNumber,
      initiatedAt: initiatedAt,
      status: status ?? this.status,
      callState: callState ?? this.callState,
      callStatePermissionGranted: callStatePermissionGranted,
      endedAt: clearEndedAt ? null : endedAt ?? this.endedAt,
      stateNote: clearStateNote ? null : stateNote ?? this.stateNote,
      lastStateAt: lastStateAt ?? this.lastStateAt,
    );
  }

  Map<String, dynamic> toJson() => {
    'id': id,
    'leadId': leadId,
    'phoneNumber': phoneNumber,
    'initiatedAt': initiatedAt.toUtc().toIso8601String(),
    'status': status.name,
    'callState': callState,
    'callStatePermissionGranted': callStatePermissionGranted,
    'endedAt': endedAt?.toUtc().toIso8601String(),
    'stateNote': stateNote,
    'lastStateAt': lastStateAt?.toUtc().toIso8601String(),
  };

  factory CallSession.fromJson(Map<String, dynamic> json) {
    final status = CallSessionStatus.values.where(
      (value) => value.name == json['status'],
    );
    final leadId = json['leadId'];
    final initiatedAt = DateTime.tryParse('${json['initiatedAt']}');
    if (json['id'] is! String ||
        leadId is! int ||
        json['phoneNumber'] is! String ||
        initiatedAt == null ||
        status.isEmpty ||
        json['callStatePermissionGranted'] is! bool) {
      throw const FormatException('Saved call session data is invalid.');
    }
    DateTime? date(String? value) =>
        value == null ? null : DateTime.tryParse(value);
    return CallSession(
      id: json['id'] as String,
      leadId: leadId,
      phoneNumber: json['phoneNumber'] as String,
      initiatedAt: initiatedAt,
      status: status.first,
      callState: json['callState'] is String
          ? json['callState'] as String
          : 'unknown',
      callStatePermissionGranted: json['callStatePermissionGranted'] as bool,
      endedAt: date(json['endedAt'] as String?),
      stateNote: json['stateNote'] as String?,
      lastStateAt: date(json['lastStateAt'] as String?),
    );
  }
}

abstract interface class CallSessionStore {
  Future<List<CallSession>> read();

  Future<void> write(List<CallSession> sessions);
}

class SecureCallSessionStore implements CallSessionStore {
  SecureCallSessionStore({this.storage = const FlutterSecureStorage()});

  static const _key = 'crm_call_sessions_v1';
  final FlutterSecureStorage storage;

  @override
  Future<List<CallSession>> read() async {
    final encoded = await storage.read(key: _key);
    if (encoded == null || encoded.isEmpty) return [];
    final decoded = jsonDecode(encoded);
    if (decoded is! List) {
      throw const FormatException('Saved call session history is invalid.');
    }
    return decoded.map((item) {
      if (item is! Map) {
        throw const FormatException('Saved call session entry is invalid.');
      }
      return CallSession.fromJson(
        item.map((key, value) => MapEntry('$key', value)),
      );
    }).toList();
  }

  @override
  Future<void> write(List<CallSession> sessions) => storage.write(
    key: _key,
    value: jsonEncode(sessions.map((session) => session.toJson()).toList()),
  );
}

class CallSessionManager extends ChangeNotifier {
  CallSessionManager({
    required this.store,
    required this.platform,
    DateTime Function()? clock,
    String Function()? idGenerator,
  }) : _clock = clock ?? DateTime.now,
       _idGenerator = idGenerator ?? _newSessionId;

  final CallSessionStore store;
  final CallSessionPlatform platform;
  final DateTime Function() _clock;
  final String Function() _idGenerator;
  final List<CallSession> _sessions = [];
  StreamSubscription<Map<String, dynamic>>? _eventSubscription;
  Future<void>? _initializing;
  Future<CallSession>? _pendingStart;
  int? _pendingLeadId;
  String? _pendingPhoneNumber;
  String? _error;

  List<CallSession> get sessions => List.unmodifiable(_sessions);
  String? get error => _error;

  Future<void> initialize() => _initializing ??= _initialize();

  Future<void> _initialize() async {
    _sessions
      ..clear()
      ..addAll(await store.read());
    _eventSubscription = platform.callStateEvents.listen((event) {
      unawaited(
        applyNativeEvent(event).catchError((Object error) {
          _setError(error);
        }),
      );
    }, onError: (Object error) => _setError(error));
    notifyListeners();
  }

  Future<CallSession> startCall({
    required int leadId,
    required String phoneNumber,
  }) async {
    final phone = phoneNumber.trim();
    if (phone.isEmpty) {
      throw ArgumentError.value(
        phoneNumber,
        'phoneNumber',
        'Must not be empty.',
      );
    }
    if (_pendingStart != null) {
      if (_pendingLeadId == leadId && _pendingPhoneNumber == phone) {
        return _pendingStart!;
      }
      throw StateError('Another call session is already being started.');
    }

    _pendingLeadId = leadId;
    _pendingPhoneNumber = phone;
    final pending = _createAndLaunch(leadId: leadId, phoneNumber: phone);
    _pendingStart = pending;
    try {
      return await pending;
    } finally {
      _pendingStart = null;
      _pendingLeadId = null;
      _pendingPhoneNumber = null;
    }
  }

  Future<CallSession> _createAndLaunch({
    required int leadId,
    required String phoneNumber,
  }) async {
    await initialize();
    final permission = await platform.requestCallStatePermission();
    final session = CallSession(
      id: _idGenerator(),
      leadId: leadId,
      phoneNumber: phoneNumber,
      initiatedAt: _clock().toUtc(),
      status: CallSessionStatus.initiated,
      callState: 'unknown',
      callStatePermissionGranted: permission.granted,
      stateNote: permission.granted
          ? null
          : permission.reason ??
                (permission.supported
                    ? 'Call-state permission was not granted.'
                    : 'Call-state tracking is not supported on this device.'),
    );
    _sessions.insert(0, session);
    try {
      await _persist();
    } catch (_) {
      _sessions.removeWhere((item) => item.id == session.id);
      rethrow;
    }
    notifyListeners();
    late final CallDialerLaunchResult launchResult;
    try {
      launchResult = await platform.launchDialer(
        sessionId: session.id,
        phoneNumber: phoneNumber,
      );
    } catch (error) {
      _sessions.removeWhere((item) => item.id == session.id);
      notifyListeners();
      await _persist();
      rethrow;
    }
    if (!launchResult.trackingAvailable &&
        launchResult.trackingReason != null) {
      _replace(session.copyWith(stateNote: launchResult.trackingReason));
      await _persist();
    }
    return _sessionById(session.id)!;
  }

  Future<void> applyNativeEvent(Map<String, dynamic> event) async {
    final sessionId = event['sessionId'];
    final statusName = event['status'];
    final timestamp = event['timestampMs'];
    if (sessionId is! String || statusName is! String || timestamp is! int) {
      throw const FormatException(
        'Android returned malformed call-state data.',
      );
    }
    final parsedStatus = CallSessionStatus.values.where(
      (value) => value.name == statusName,
    );
    if (parsedStatus.isEmpty) {
      throw FormatException(
        'Android returned unknown call state "$statusName".',
      );
    }
    final index = _sessions.indexWhere((item) => item.id == sessionId);
    if (index < 0) return;
    final current = _sessions[index];
    if (current.status == CallSessionStatus.ended) return;
    if (parsedStatus.single == CallSessionStatus.ended &&
        event['confirmed'] != true) {
      throw const FormatException('Android reported an unconfirmed call end.');
    }
    final status = event['attribution'] == 'incoming_or_unrelated'
        ? CallSessionStatus.unknown
        : parsedStatus.single;
    final eventAt = DateTime.fromMillisecondsSinceEpoch(timestamp, isUtc: true);
    if (current.lastStateAt != null && eventAt.isBefore(current.lastStateAt!)) {
      return;
    }
    _replace(
      current.copyWith(
        status: status,
        callState: event['deviceState'] is String
            ? event['deviceState'] as String
            : status.name,
        endedAt: status == CallSessionStatus.ended ? eventAt : null,
        stateNote: event['note'] as String?,
        lastStateAt: eventAt,
        clearEndedAt: status != CallSessionStatus.ended,
        clearStateNote: event['note'] == null,
      ),
    );
    await _persist();
  }

  Future<void> onAppResumed() async {
    await initialize();
    final activeSessions = _sessions
        .where((session) => session.status != CallSessionStatus.ended)
        .toList();
    for (final session in activeSessions) {
      final snapshot = await platform.getCallStateSnapshot(session.id);
      if (snapshot != null && snapshot['event'] is Map) {
        final event = (snapshot['event'] as Map).map(
          (key, value) => MapEntry('$key', value),
        );
        await applyNativeEvent(event);
      }
      final current = _sessionById(session.id);
      if (current == null || current.status == CallSessionStatus.ended) {
        continue;
      }
      if (snapshot?['trackingAvailable'] != true) {
        await _markUnknown(
          session.id,
          'Call state may have changed while tracking was unavailable.',
        );
        if (session.callStatePermissionGranted) {
          await platform.resumeCallStateTracking(session.id);
        }
      } else if (current.status == CallSessionStatus.active ||
          current.status == CallSessionStatus.ringing) {
        await _markUnknown(
          session.id,
          'Call state may have changed while the CRM was in the background.',
        );
      }
    }
  }

  Future<void> _markUnknown(String sessionId, String note) async {
    final session = _sessionById(sessionId);
    if (session == null || session.status == CallSessionStatus.ended) return;
    _replace(
      session.copyWith(status: CallSessionStatus.unknown, stateNote: note),
    );
    await _persist();
  }

  CallSession? _sessionById(String id) {
    for (final session in _sessions) {
      if (session.id == id) return session;
    }
    return null;
  }

  void _replace(CallSession session) {
    final index = _sessions.indexWhere((item) => item.id == session.id);
    if (index < 0) return;
    _sessions[index] = session;
    notifyListeners();
  }

  Future<void> _persist() => store.write(_sessions);

  void _setError(Object error) {
    _error = '$error';
    notifyListeners();
  }

  @override
  void dispose() {
    unawaited(_eventSubscription?.cancel());
    super.dispose();
  }
}

String _newSessionId() {
  final random = Random.secure();
  return List<int>.generate(
    16,
    (_) => random.nextInt(256),
  ).map((byte) => byte.toRadixString(16).padLeft(2, '0')).join();
}
