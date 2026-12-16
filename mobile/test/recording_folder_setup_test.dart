import 'package:flutter_test/flutter_test.dart';

import 'package:ai_multi_channel_crm/recording_access_client.dart';

class _MemoryStore implements RecordingFolderSetupStore {
  final Map<String, String> values = {};

  @override
  Future<String?> read(String key) async => values[key];

  @override
  Future<void> write(String key, String value) async {
    values[key] = value;
  }
}

class _FakeFolderClient implements RecordingFolderSetupClient {
  Map<String, dynamic>? selection;
  Map<String, dynamic> access = {
    'folderAccessible': true,
    'persistedReadPermission': true,
  };
  String? checkedUri;

  @override
  Future<Map<String, dynamic>> checkFolderAccess(String uri) async {
    checkedUri = uri;
    return access;
  }

  @override
  Future<Map<String, dynamic>?> selectFolder() async => selection;
}

void main() {
  test('setup state is separate by role and user', () async {
    final store = _MemoryStore();
    final client = _FakeFolderClient()
      ..selection = {
        'uri': 'content://provider/tree/admin',
        'persistedReadPermission': true,
      };
    final admin = RecordingFolderSetup(
      roleId: 1,
      userId: 12,
      client: client,
      store: store,
    );
    final salesperson = RecordingFolderSetup(
      roleId: 3,
      userId: 12,
      client: client,
      store: store,
    );

    expect(await admin.selectAndSave(), isTrue);
    expect(await admin.isComplete(), isTrue);
    expect(await salesperson.isComplete(), isFalse);

    client.selection = {
      'uri': 'content://provider/tree/sales',
      'persistedReadPermission': true,
    };
    expect(await salesperson.selectAndSave(), isTrue);
    expect(await salesperson.isComplete(), isTrue);
    expect(await admin.isComplete(), isTrue);
    expect(client.checkedUri, 'content://provider/tree/sales');
  });

  test('folder setup is not completed without persisted read access', () async {
    final store = _MemoryStore();
    final client = _FakeFolderClient()
      ..selection = {
        'uri': 'content://provider/tree/recordings',
        'persistedReadPermission': false,
        'permissionError': 'Read access was not persisted.',
      };
    final setup = RecordingFolderSetup(
      roleId: 3,
      userId: 9,
      client: client,
      store: store,
    );

    await expectLater(setup.selectAndSave(), throwsStateError);
    expect(await setup.isComplete(), isFalse);
    expect(store.values, isEmpty);
  });

  test('cancelled folder selection leaves setup pending', () async {
    final setup = RecordingFolderSetup(
      roleId: 1,
      userId: 2,
      client: _FakeFolderClient(),
      store: _MemoryStore(),
    );

    expect(await setup.selectAndSave(), isFalse);
    expect(await setup.isComplete(), isFalse);
  });
}
