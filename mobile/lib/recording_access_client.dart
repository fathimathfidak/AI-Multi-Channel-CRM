import 'package:flutter/services.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';

const recordingFolderUriStorageKey = 'crm_recording_diagnostic_tree_uri';

abstract interface class RecordingScanClient {
  Future<Map<String, dynamic>> checkFolderAccess(String uri);

  Future<Map<String, dynamic>> scanRecordings(String uri);
}

abstract interface class RecordingFolderSetupClient {
  Future<Map<String, dynamic>?> selectFolder();

  Future<Map<String, dynamic>> checkFolderAccess(String uri);
}

abstract interface class RecordingFolderSetupStore {
  Future<String?> read(String key);

  Future<void> write(String key, String value);
}

class SecureRecordingFolderSetupStore implements RecordingFolderSetupStore {
  SecureRecordingFolderSetupStore({
    this.storage = const FlutterSecureStorage(),
  });

  final FlutterSecureStorage storage;

  @override
  Future<String?> read(String key) => storage.read(key: key);

  @override
  Future<void> write(String key, String value) =>
      storage.write(key: key, value: value);
}

class RecordingFolderSetup {
  RecordingFolderSetup({
    required this.roleId,
    required this.userId,
    RecordingFolderSetupClient? client,
    RecordingFolderSetupStore? store,
  }) : client = client ?? const RecordingAccessClient(),
       store = store ?? SecureRecordingFolderSetupStore();

  final int roleId;
  final int userId;
  final RecordingFolderSetupClient client;
  final RecordingFolderSetupStore store;

  String get _statusKey => 'crm_recording_folder_setup_r${roleId}_u$userId';

  Future<bool> isComplete() async {
    if (await store.read(_statusKey) != 'saved') return false;
    final uri = await store.read(recordingFolderUriStorageKey);
    if (uri == null || uri.isEmpty) return false;
    final access = await client.checkFolderAccess(uri);
    return access['folderAccessible'] == true &&
        access['persistedReadPermission'] == true;
  }

  Future<bool> selectAndSave() async {
    final selection = await client.selectFolder();
    if (selection == null) return false;
    await saveSelection(selection);
    return true;
  }

  Future<void> saveSelection(Map<String, dynamic> selection) async {
    final uri = selection['uri'];
    if (uri is! String || uri.isEmpty) {
      throw const FormatException(
        'Android returned an invalid folder selection.',
      );
    }
    if (selection['persistedReadPermission'] != true) {
      throw StateError(
        selection['permissionError']?.toString() ??
            'Android did not save read access to the selected folder.',
      );
    }
    final access = await client.checkFolderAccess(uri);
    if (access['folderAccessible'] != true ||
        access['persistedReadPermission'] != true) {
      throw StateError(
        'The selected recording folder is not accessible with persisted read permission.',
      );
    }
    await store.write(recordingFolderUriStorageKey, uri);
    await store.write(_statusKey, 'saved');
  }
}

class RecordingAccessClient
    implements RecordingScanClient, RecordingFolderSetupClient {
  const RecordingAccessClient({
    this.methodChannel = const MethodChannel(
      'com.aimultichannelcrm/recording_access',
    ),
  });

  final MethodChannel methodChannel;

  Future<Map<String, dynamic>> getDeviceInfo() => _invokeMap('getDeviceInfo');

  @override
  Future<Map<String, dynamic>?> selectFolder() =>
      methodChannel.invokeMapMethod<String, dynamic>('selectFolder');

  @override
  Future<Map<String, dynamic>> checkFolderAccess(String uri) =>
      _invokeMap('checkFolderAccess', {'uri': uri});

  @override
  Future<Map<String, dynamic>> scanRecordings(String uri) =>
      _invokeMap('scanRecordings', {'uri': uri});

  Future<Map<String, dynamic>> refreshFolderScan(String uri) =>
      _invokeMap('refreshFolderScan', {'uri': uri});

  Future<Map<String, dynamic>> forgetFolder(String uri) =>
      _invokeMap('forgetFolder', {'uri': uri});

  Future<Map<String, dynamic>> prepareRecordingUpload({
    required String treeUri,
    required String documentUri,
    required String fileId,
  }) => _invokeMap('prepareRecordingUpload', {
    'treeUri': treeUri,
    'documentUri': documentUri,
    'fileId': fileId,
  });

  Future<Map<String, dynamic>> createRecordingDownloadTarget() =>
      _invokeMap('createRecordingDownloadTarget');

  Future<Map<String, dynamic>> saveRecordingDownload({
    required String transferId,
    required String fileName,
  }) => _invokeMap('saveRecordingDownload', {
    'transferId': transferId,
    'fileName': fileName,
  });

  Future<Map<String, dynamic>> releaseRecordingTransfer(String transferId) =>
      _invokeMap('releaseRecordingTransfer', {'transferId': transferId});

  Future<Map<String, dynamic>> _invokeMap(
    String method, [
    Map<String, dynamic>? arguments,
  ]) async {
    final response = await methodChannel.invokeMapMethod<String, dynamic>(
      method,
      arguments,
    );
    if (response == null) {
      throw FormatException('Android returned an empty response for $method.');
    }
    return response;
  }
}
