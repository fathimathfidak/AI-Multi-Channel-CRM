import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';

import 'package:ai_multi_channel_crm/recording_access_client.dart';

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  const channel = MethodChannel('recording_access_client_test');
  final messenger =
      TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger;

  tearDown(() {
    messenger.setMockMethodCallHandler(channel, null);
  });

  test(
    'check access forwards the selected URI and returns structured status',
    () async {
      messenger.setMockMethodCallHandler(channel, (call) async {
        expect(call.method, 'checkFolderAccess');
        expect(call.arguments, {'uri': 'content://provider/tree/recordings'});
        return {
          'folderAccessible': true,
          'persistedReadPermission': true,
          'permissionStatus': 'Persisted read access',
          'accessErrors': <String>[],
        };
      });

      final result = await RecordingAccessClient(
        methodChannel: channel,
      ).checkFolderAccess('content://provider/tree/recordings');

      expect(result['folderAccessible'], isTrue);
      expect(result['persistedReadPermission'], isTrue);
    },
  );

  test('scan returns recording metadata and newly discovered files', () async {
    messenger.setMockMethodCallHandler(channel, (call) async {
      expect(call.method, 'scanRecordings');
      return {
        'folderAccessible': true,
        'files': [
          {
            'fileId': 'stable-id',
            'documentUri': 'content://provider/document/7',
            'name': 'call.m4a',
            'mimeType': 'audio/mp4',
            'sizeBytes': 2048,
            'lastModifiedMs': 1000,
            'durationMs': 5000,
            'readable': true,
            'isNew': true,
          },
        ],
        'newRecordings': [
          {'fileId': 'stable-id', 'isNew': true},
        ],
      };
    });

    final result = await RecordingAccessClient(
      methodChannel: channel,
    ).scanRecordings('content://provider/tree/recordings');

    expect((result['files'] as List).single['name'], 'call.m4a');
    expect((result['newRecordings'] as List).single['isNew'], isTrue);
  });

  test('revoked access is returned as an explicit structured result', () async {
    messenger.setMockMethodCallHandler(channel, (call) async {
      return {
        'folderAccessible': false,
        'persistedReadPermission': false,
        'permissionStatus': 'Unavailable or revoked',
        'accessErrors': ['Folder access was denied or revoked.'],
      };
    });

    final result = await RecordingAccessClient(
      methodChannel: channel,
    ).checkFolderAccess('content://provider/tree/recordings');

    expect(result['folderAccessible'], isFalse);
    expect(result['permissionStatus'], 'Unavailable or revoked');
    expect((result['accessErrors'] as List).single, contains('revoked'));
  });

  test(
    'forget invokes native permission release and reports success',
    () async {
      messenger.setMockMethodCallHandler(channel, (call) async {
        expect(call.method, 'forgetFolder');
        return {'success': true};
      });

      final result = await RecordingAccessClient(
        methodChannel: channel,
      ).forgetFolder('content://provider/tree/recordings');

      expect(result['success'], isTrue);
    },
  );

  test(
    'recording transfers use native SAF and temporary-cache operations',
    () async {
      final fileId = List.filled(64, 'a').join();
      messenger.setMockMethodCallHandler(channel, (call) async {
        switch (call.method) {
          case 'prepareRecordingUpload':
            expect(call.arguments, {
              'treeUri': 'content://provider/tree/recordings',
              'documentUri': 'content://provider/document/7',
              'fileId': fileId,
            });
            return {
              'transferId': 'upload-id',
              'filePath': '/private/cache/upload',
              'sizeBytes': 2048,
            };
          case 'createRecordingDownloadTarget':
            return {
              'transferId': 'download-id',
              'filePath': '/private/cache/download',
            };
          case 'saveRecordingDownload':
            expect(call.arguments, {
              'transferId': 'download-id',
              'fileName': 'call.m4a',
            });
            return {'saved': true};
          case 'releaseRecordingTransfer':
            expect(call.arguments, {'transferId': 'download-id'});
            return {'success': true, 'deleted': true};
          default:
            fail('Unexpected method ${call.method}.');
        }
      });

      final client = RecordingAccessClient(methodChannel: channel);
      final prepared = await client.prepareRecordingUpload(
        treeUri: 'content://provider/tree/recordings',
        documentUri: 'content://provider/document/7',
        fileId: fileId,
      );
      final target = await client.createRecordingDownloadTarget();
      final saved = await client.saveRecordingDownload(
        transferId: 'download-id',
        fileName: 'call.m4a',
      );
      final released = await client.releaseRecordingTransfer('download-id');

      expect(prepared['sizeBytes'], 2048);
      expect(target['filePath'], '/private/cache/download');
      expect(saved['saved'], isTrue);
      expect(released['deleted'], isTrue);
    },
  );

  test('invalid null response produces a format error', () async {
    messenger.setMockMethodCallHandler(channel, (call) async => null);

    await expectLater(
      RecordingAccessClient(methodChannel: channel).checkFolderAccess('uri'),
      throwsA(isA<FormatException>()),
    );
  });
}
