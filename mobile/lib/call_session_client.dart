import 'package:flutter/services.dart';

String? normalizeDialablePhoneNumber(Object? value) {
  final phone = value?.toString().trim() ?? '';
  if (!RegExp(r'^\+?[0-9\s().-]+$').hasMatch(phone)) return null;

  final digits = phone.replaceAll(RegExp(r'[^0-9]'), '');
  if (digits.length < 3 || digits.length > 15) return null;

  return phone.replaceAll(RegExp(r'[^0-9+]'), '');
}

class CallStatePermission {
  const CallStatePermission({
    required this.supported,
    required this.granted,
    this.reason,
  });

  final bool supported;
  final bool granted;
  final String? reason;

  factory CallStatePermission.fromMap(Map<String, dynamic> value) {
    return CallStatePermission(
      supported: value['supported'] == true,
      granted: value['granted'] == true,
      reason: value['reason'] as String?,
    );
  }
}

class CallDialerLaunchResult {
  const CallDialerLaunchResult({
    required this.launched,
    required this.trackingAvailable,
    this.trackingReason,
  });

  final bool launched;
  final bool trackingAvailable;
  final String? trackingReason;

  factory CallDialerLaunchResult.fromMap(Map<String, dynamic> value) {
    return CallDialerLaunchResult(
      launched: value['launched'] == true,
      trackingAvailable: value['trackingAvailable'] == true,
      trackingReason: value['trackingReason'] as String?,
    );
  }
}

abstract interface class CallSessionPlatform {
  Stream<Map<String, dynamic>> get callStateEvents;

  Future<CallStatePermission> requestCallStatePermission();

  Future<CallDialerLaunchResult> launchDialer({
    required String sessionId,
    required String phoneNumber,
  });

  Future<Map<String, dynamic>?> getCallStateSnapshot(String sessionId);

  Future<bool> resumeCallStateTracking(String sessionId);
}

class CallSessionClient implements CallSessionPlatform {
  const CallSessionClient({
    this.methodChannel = const MethodChannel(
      'com.aimultichannelcrm/recording_access',
    ),
    this.eventChannel = const EventChannel(
      'com.aimultichannelcrm/call_state_events',
    ),
  });

  final MethodChannel methodChannel;
  final EventChannel eventChannel;

  @override
  Stream<Map<String, dynamic>> get callStateEvents =>
      eventChannel.receiveBroadcastStream().map((event) {
        if (event is Map) {
          return event.map((key, value) => MapEntry('$key', value));
        }
        throw const FormatException(
          'Android returned an invalid call-state event.',
        );
      });

  @override
  Future<CallStatePermission> requestCallStatePermission() async {
    final response = await methodChannel.invokeMapMethod<String, dynamic>(
      'requestCallStatePermission',
    );
    if (response == null) {
      throw const FormatException(
        'Android returned an empty call-state permission response.',
      );
    }
    return CallStatePermission.fromMap(response);
  }

  @override
  Future<CallDialerLaunchResult> launchDialer({
    required String sessionId,
    required String phoneNumber,
  }) async {
    final response = await methodChannel.invokeMapMethod<String, dynamic>(
      'launchLeadCall',
      {'sessionId': sessionId, 'phoneNumber': phoneNumber},
    );
    if (response == null) {
      throw const FormatException(
        'Android returned an empty dialer launch response.',
      );
    }
    final result = CallDialerLaunchResult.fromMap(response);
    if (!result.launched) {
      throw PlatformException(
        code: 'dialer_unavailable',
        message:
            result.trackingReason ?? 'The phone dialer could not be opened.',
      );
    }
    return result;
  }

  @override
  Future<Map<String, dynamic>?> getCallStateSnapshot(String sessionId) =>
      methodChannel.invokeMapMethod<String, dynamic>('getCallStateSnapshot', {
        'sessionId': sessionId,
      });

  @override
  Future<bool> resumeCallStateTracking(String sessionId) async {
    final response = await methodChannel.invokeMapMethod<String, dynamic>(
      'resumeCallStateTracking',
      {'sessionId': sessionId},
    );
    if (response == null) {
      throw const FormatException(
        'Android returned an empty call-state tracking response.',
      );
    }
    return response['trackingAvailable'] == true;
  }
}
