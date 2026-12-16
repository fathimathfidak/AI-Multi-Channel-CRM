import 'dart:async';

import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';

import 'package:ai_multi_channel_crm/call_session_client.dart';
import 'package:ai_multi_channel_crm/call_sessions.dart';

void main() {
  group('CallSessionManager', () {
    late _MemoryStore store;
    late _FakePlatform platform;
    late CallSessionManager manager;

    setUp(() {
      store = _MemoryStore();
      platform = _FakePlatform();
      manager = CallSessionManager(
        store: store,
        platform: platform,
        clock: () => DateTime.utc(2026, 12, 14, 6, 10),
        idGenerator: () => 'session-1',
      );
    });

    tearDown(() {
      manager.dispose();
      platform.events.close();
    });

    test(
      'creates a persisted session associated with the selected lead',
      () async {
        final session = await manager.startCall(
          leadId: 42,
          phoneNumber: ' +15551234567 ',
        );

        expect(session.id, 'session-1');
        expect(session.leadId, 42);
        expect(session.phoneNumber, '+15551234567');
        expect(session.initiatedAt, DateTime.utc(2026, 12, 14, 6, 10));
        expect(session.status, CallSessionStatus.initiated);
        expect(platform.launchedSessionId, 'session-1');
        expect(platform.launchedPhoneNumber, '+15551234567');
        expect(store.sessions.single.leadId, 42);
      },
    );

    test('denied permission still opens dialer with unknown state', () async {
      platform.permission = const CallStatePermission(
        supported: true,
        granted: false,
        reason: 'Permission denied',
      );

      final session = await manager.startCall(
        leadId: 42,
        phoneNumber: '+15551234567',
      );

      expect(platform.launchCount, 1);
      expect(session.callStatePermissionGranted, isFalse);
      expect(session.status, CallSessionStatus.initiated);
      expect(session.callState, 'unknown');
      expect(session.stateNote, 'Permission denied');
    });

    test('failed dialer launch removes the unstarted session', () async {
      platform.launchError = PlatformException(
        code: 'dialer_unavailable',
        message: 'No dialer',
      );

      await expectLater(
        manager.startCall(leadId: 42, phoneNumber: '+15551234567'),
        throwsA(isA<PlatformException>()),
      );

      expect(manager.sessions, isEmpty);
      expect(store.sessions, isEmpty);
    });

    test(
      'duplicate taps during permission request share one session',
      () async {
        final permission = Completer<CallStatePermission>();
        platform.permissionFuture = permission.future;

        final first = manager.startCall(
          leadId: 42,
          phoneNumber: '+15551234567',
        );
        final duplicate = manager.startCall(
          leadId: 42,
          phoneNumber: '+15551234567',
        );
        permission.complete(
          const CallStatePermission(supported: true, granted: true),
        );

        final sessions = await Future.wait([first, duplicate]);

        expect(sessions.map((item) => item.id).toSet(), {'session-1'});
        expect(platform.permissionRequestCount, 1);
        expect(platform.launchCount, 1);
        expect(manager.sessions, hasLength(1));
      },
    );

    test(
      'confirmed native transitions update ringing active and end time',
      () async {
        await manager.startCall(leadId: 42, phoneNumber: '+15551234567');

        await manager.applyNativeEvent(_event('ringing', 100));
        expect(manager.sessions.single.status, CallSessionStatus.ringing);

        await manager.applyNativeEvent(
          _event('active', 200, deviceState: 'offhook'),
        );
        expect(manager.sessions.single.status, CallSessionStatus.active);

        await manager.applyNativeEvent(
          _event('ended', 300, deviceState: 'idle'),
        );
        expect(manager.sessions.single.status, CallSessionStatus.ended);
        expect(
          manager.sessions.single.endedAt,
          DateTime.fromMillisecondsSinceEpoch(300, isUtc: true),
        );
      },
    );

    test(
      'incoming ringing event leaves lead call attribution unknown',
      () async {
        await manager.startCall(leadId: 42, phoneNumber: '+15551234567');

        await manager.applyNativeEvent({
          ..._event('ringing', 100, deviceState: 'ringing'),
          'attribution': 'incoming_or_unrelated',
          'note': 'Incoming call interrupted the workflow.',
        });

        expect(manager.sessions.single.status, CallSessionStatus.unknown);
        expect(manager.sessions.single.callState, 'ringing');
        expect(manager.sessions.single.endedAt, isNull);
      },
    );

    test(
      'events arriving from the native stream update the saved session',
      () async {
        await manager.startCall(leadId: 42, phoneNumber: '+15551234567');

        platform.events.add(_event('active', 200, deviceState: 'offhook'));
        await Future<void>.delayed(Duration.zero);

        expect(manager.sessions.single.status, CallSessionStatus.active);
        expect(store.sessions.single.status, CallSessionStatus.active);
      },
    );

    test(
      'app resume with unavailable tracking marks state unknown, not ended',
      () async {
        await manager.startCall(leadId: 42, phoneNumber: '+15551234567');
        platform.snapshot = {'event': null, 'trackingAvailable': false};

        await manager.onAppResumed();

        expect(manager.sessions.single.status, CallSessionStatus.unknown);
        expect(manager.sessions.single.endedAt, isNull);
        expect(platform.resumeTrackingCount, 1);
      },
    );

    test(
      'app resume does not treat an earlier active state as ended',
      () async {
        await manager.startCall(leadId: 42, phoneNumber: '+15551234567');
        await manager.applyNativeEvent(
          _event('active', 200, deviceState: 'offhook'),
        );
        platform.snapshot = {
          'event': _event('active', 200, deviceState: 'offhook'),
          'trackingAvailable': true,
        };

        await manager.onAppResumed();

        expect(manager.sessions.single.status, CallSessionStatus.unknown);
        expect(manager.sessions.single.endedAt, isNull);
      },
    );

    test('unconfirmed idle event cannot end the session', () async {
      await manager.startCall(leadId: 42, phoneNumber: '+15551234567');

      await expectLater(
        manager.applyNativeEvent(
          _event('ended', 300, deviceState: 'idle', confirmed: false),
        ),
        throwsA(isA<FormatException>()),
      );
      expect(manager.sessions.single.status, CallSessionStatus.initiated);
      expect(manager.sessions.single.endedAt, isNull);
    });
  });
}

Map<String, dynamic> _event(
  String status,
  int timestampMs, {
  String? deviceState,
  bool confirmed = true,
}) => {
  'sessionId': 'session-1',
  'status': status,
  'deviceState': deviceState ?? status,
  'timestampMs': timestampMs,
  'confirmed': confirmed,
};

class _MemoryStore implements CallSessionStore {
  List<CallSession> sessions = [];

  @override
  Future<List<CallSession>> read() async => List.of(sessions);

  @override
  Future<void> write(List<CallSession> sessions) async {
    this.sessions = List.of(sessions);
  }
}

class _FakePlatform implements CallSessionPlatform {
  final events = StreamController<Map<String, dynamic>>.broadcast();
  CallStatePermission permission = const CallStatePermission(
    supported: true,
    granted: true,
  );
  Future<CallStatePermission>? permissionFuture;
  CallDialerLaunchResult launchResult = const CallDialerLaunchResult(
    launched: true,
    trackingAvailable: true,
  );
  Object? launchError;
  Map<String, dynamic>? snapshot;
  String? launchedSessionId;
  String? launchedPhoneNumber;
  int permissionRequestCount = 0;
  int launchCount = 0;
  int resumeTrackingCount = 0;

  @override
  Stream<Map<String, dynamic>> get callStateEvents => events.stream;

  @override
  Future<Map<String, dynamic>?> getCallStateSnapshot(String sessionId) async =>
      snapshot;

  @override
  Future<CallDialerLaunchResult> launchDialer({
    required String sessionId,
    required String phoneNumber,
  }) async {
    launchCount++;
    launchedSessionId = sessionId;
    launchedPhoneNumber = phoneNumber;
    if (launchError case final error?) throw error;
    return launchResult;
  }

  @override
  Future<CallStatePermission> requestCallStatePermission() {
    permissionRequestCount++;
    return permissionFuture ?? Future.value(permission);
  }

  @override
  Future<bool> resumeCallStateTracking(String sessionId) async {
    resumeTrackingCount++;
    return true;
  }
}
