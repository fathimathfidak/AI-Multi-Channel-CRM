import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';

import 'package:ai_multi_channel_crm/call_session_client.dart';

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  const methodChannel = MethodChannel('call_session_client_test');
  const eventChannel = EventChannel('call_session_events_test');
  final messenger =
      TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger;

  tearDown(() {
    messenger.setMockMethodCallHandler(methodChannel, null);
    messenger.setMockStreamHandler(eventChannel, null);
  });

  test(
    'phone normalization rejects missing, malformed, and overlong numbers',
    () {
      expect(
        normalizeDialablePhoneNumber(' +1 (555) 123-4567 '),
        '+15551234567',
      );
      expect(normalizeDialablePhoneNumber(null), isNull);
      expect(normalizeDialablePhoneNumber('—'), isNull);
      expect(normalizeDialablePhoneNumber('12'), isNull);
      expect(normalizeDialablePhoneNumber('555-CALL-NOW'), isNull);
      expect(normalizeDialablePhoneNumber('+1234567890123456'), isNull);
    },
  );

  test('permission response reports denial and its reason', () async {
    messenger.setMockMethodCallHandler(methodChannel, (call) async {
      expect(call.method, 'requestCallStatePermission');
      return {
        'supported': true,
        'granted': false,
        'reason': 'Permission denied',
      };
    });

    final result = await CallSessionClient(
      methodChannel: methodChannel,
      eventChannel: eventChannel,
    ).requestCallStatePermission();

    expect(result.supported, isTrue);
    expect(result.granted, isFalse);
    expect(result.reason, 'Permission denied');
  });

  test('dialer request forwards session and lead number', () async {
    messenger.setMockMethodCallHandler(methodChannel, (call) async {
      expect(call.method, 'launchLeadCall');
      expect(call.arguments, {
        'sessionId': 'session-1',
        'phoneNumber': '+15551234567',
      });
      return {'launched': true, 'trackingAvailable': true};
    });

    final result = await CallSessionClient(
      methodChannel: methodChannel,
      eventChannel: eventChannel,
    ).launchDialer(sessionId: 'session-1', phoneNumber: '+15551234567');

    expect(result.launched, isTrue);
    expect(result.trackingAvailable, isTrue);
  });

  test('native call-state events are decoded for Flutter listeners', () async {
    messenger.setMockStreamHandler(
      eventChannel,
      MockStreamHandler.inline(
        onListen: (_, events) => events.success({
          'sessionId': 'session-1',
          'status': 'active',
          'deviceState': 'offhook',
          'timestampMs': 123,
          'confirmed': true,
        }),
      ),
    );

    await expectLater(
      CallSessionClient(
        methodChannel: methodChannel,
        eventChannel: eventChannel,
      ).callStateEvents,
      emits(containsPair('sessionId', 'session-1')),
    );
  });
}
