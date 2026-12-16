import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';

import 'recording_access_client.dart';

class RecordingAccessDiagnosticScreen extends StatefulWidget {
  const RecordingAccessDiagnosticScreen({this.folderSetup, super.key});

  final RecordingFolderSetup? folderSetup;

  @override
  State<RecordingAccessDiagnosticScreen> createState() =>
      _RecordingAccessDiagnosticScreenState();
}

class _RecordingAccessDiagnosticScreenState
    extends State<RecordingAccessDiagnosticScreen> {
  static const _secureStorage = FlutterSecureStorage();
  static const _recordingAccess = RecordingAccessClient();

  Map<String, dynamic>? _deviceInfo;
  Map<String, dynamic>? _access;
  Map<String, dynamic>? _scan;
  String? _folderUri;
  String? _storageError;
  String? _permissionWarning;
  String? _operationError;
  bool _busy = false;

  @override
  void initState() {
    super.initState();
    _restoreSelection();
  }

  Future<void> _restoreSelection() async {
    try {
      final deviceInfo = await _recordingAccess.getDeviceInfo();
      final savedUri = await _secureStorage.read(
        key: recordingFolderUriStorageKey,
      );
      if (!mounted) return;
      setState(() {
        _deviceInfo = deviceInfo;
        _folderUri = savedUri;
      });
      if (savedUri != null) await _checkAndScan(savedUri);
    } on PlatformException catch (error) {
      if (mounted) {
        setState(() {
          _operationError = error.message ?? error.code;
        });
      }
    } on MissingPluginException {
      if (mounted) {
        setState(() {
          _operationError =
              'The Android recording-access diagnostic is unavailable on this platform.';
        });
      }
    } catch (error) {
      if (mounted) setState(() => _operationError = '$error');
    }
  }

  Future<void> _selectFolder() async {
    if (_busy) return;
    setState(() {
      _busy = true;
      _operationError = null;
      _storageError = null;
    });
    try {
      final selection = await _recordingAccess.selectFolder();
      if (selection == null) {
        if (mounted) {
          setState(() {
            _operationError = 'Folder selection was cancelled.';
          });
        }
        return;
      }

      final uri = selection['uri'];
      if (uri is! String || uri.isEmpty) {
        throw const FormatException(
          'Android returned an invalid folder selection.',
        );
      }
      if (!mounted) return;
      setState(() {
        _folderUri = uri;
        _scan = null;
        _permissionWarning = selection['permissionError'] as String?;
      });

      try {
        if (widget.folderSetup != null) {
          await widget.folderSetup!.saveSelection(selection);
        } else {
          await _secureStorage.write(
            key: recordingFolderUriStorageKey,
            value: uri,
          );
        }
      } catch (error) {
        if (mounted) {
          setState(() {
            _storageError =
                'Folder selected, but its read permission could not be saved: $error';
          });
        }
      }
      if (mounted) {
        setState(() => _busy = false);
        await _checkAndScan(uri);
      }
    } on PlatformException catch (error) {
      if (mounted) {
        setState(() {
          _operationError = error.message ?? error.code;
        });
      }
    } catch (error) {
      if (mounted) setState(() => _operationError = '$error');
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _refreshFolder() async {
    final uri = _folderUri;
    if (uri == null || _busy) return;
    await _checkAndScan(uri, refresh: true);
  }

  Future<void> _checkAndScan(String uri, {bool refresh = false}) async {
    if (_busy) return;
    setState(() {
      _busy = true;
      _operationError = null;
    });
    try {
      final access = await _recordingAccess.checkFolderAccess(uri);
      if (!mounted) return;
      setState(() {
        _access = access;
        _operationError = _accessErrors(access).isEmpty
            ? null
            : _accessErrors(access).join('\n');
      });
      if (access['folderAccessible'] != true) {
        setState(() => _scan = null);
        return;
      }

      final scan = refresh
          ? await _recordingAccess.refreshFolderScan(uri)
          : await _recordingAccess.scanRecordings(uri);
      if (!mounted) return;
      setState(() {
        _scan = scan;
        if (scan['folderAccessible'] == false) _access = scan;
        _operationError = _accessErrors(scan).isEmpty
            ? null
            : _accessErrors(scan).join('\n');
      });
    } on PlatformException catch (error) {
      if (mounted) {
        setState(() {
          _operationError = error.message ?? error.code;
          _scan = null;
        });
      }
    } on MissingPluginException {
      if (mounted) {
        setState(() {
          _operationError =
              'The Android recording-access diagnostic is unavailable on this platform.';
          _scan = null;
        });
      }
    } catch (error) {
      if (mounted) {
        setState(() {
          _operationError = '$error';
          _scan = null;
        });
      }
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _forgetFolder() async {
    final uri = _folderUri;
    if (uri == null) return;
    try {
      final result = await _recordingAccess.forgetFolder(uri);
      if (result['success'] != true) {
        throw StateError(
          result['error']?.toString() ??
              'Android could not forget this folder.',
        );
      }
      await _secureStorage.delete(key: recordingFolderUriStorageKey);
      if (!mounted) return;
      setState(() {
        _folderUri = null;
        _access = null;
        _scan = null;
        _operationError = null;
        _storageError = null;
        _permissionWarning = null;
      });
    } catch (error) {
      if (mounted) {
        setState(() {
          _storageError = 'The saved folder URI could not be removed: $error';
        });
      }
    }
  }

  List<String> _accessErrors(Map<String, dynamic>? scan) {
    final rawErrors = scan?['accessErrors'];
    if (rawErrors is! List) return const [];
    return rawErrors.map((error) => '$error').toList();
  }

  List<Map<String, dynamic>> get _audioFiles {
    final value = _scan?['files'];
    if (value is! List) return const [];
    return value
        .whereType<Map>()
        .map((file) => file.map((key, value) => MapEntry('$key', value)))
        .toList();
  }

  List<Map<String, dynamic>> get _newAudioFiles =>
      _audioFiles.where((file) => file['isNew'] == true).toList();

  String _formatSize(dynamic value) {
    if (value is! num) return 'Unavailable';
    final bytes = value.toInt();
    if (bytes < 1024) return '$bytes B';
    if (bytes < 1024 * 1024) {
      return '${(bytes / 1024).toStringAsFixed(1)} KB';
    }
    return '${(bytes / (1024 * 1024)).toStringAsFixed(1)} MB';
  }

  String _formatDate(dynamic value) {
    if (value is! num || value <= 0) return 'Unavailable';
    final date = DateTime.fromMillisecondsSinceEpoch(value.toInt()).toLocal();
    return '${date.year.toString().padLeft(4, '0')}-'
        '${date.month.toString().padLeft(2, '0')}-'
        '${date.day.toString().padLeft(2, '0')} '
        '${date.hour.toString().padLeft(2, '0')}:'
        '${date.minute.toString().padLeft(2, '0')}';
  }

  String _formatDuration(dynamic value) {
    if (value is! num || value < 0) return 'Unavailable';
    final seconds = value.toInt() ~/ 1000;
    final minutes = seconds ~/ 60;
    return '$minutes:${(seconds % 60).toString().padLeft(2, '0')}';
  }

  Widget _sectionCard({
    required String title,
    required Widget child,
    IconData? icon,
  }) {
    return Card(
      child: Padding(
        padding: const EdgeInsets.all(16),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Row(
              children: [
                if (icon != null) ...[
                  Icon(icon, size: 20),
                  const SizedBox(width: 8),
                ],
                Text(
                  title,
                  style: Theme.of(context).textTheme.titleMedium?.copyWith(
                    fontWeight: FontWeight.w700,
                  ),
                ),
              ],
            ),
            const SizedBox(height: 12),
            child,
          ],
        ),
      ),
    );
  }

  Widget _diagnosticRow(String label, String value) {
    return Padding(
      padding: const EdgeInsets.symmetric(vertical: 3),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          SizedBox(
            width: 150,
            child: Text(
              label,
              style: Theme.of(context).textTheme.bodyMedium?.copyWith(
                color: Theme.of(context).colorScheme.onSurfaceVariant,
              ),
            ),
          ),
          Expanded(child: SelectableText(value)),
        ],
      ),
    );
  }

  Widget _fileCard(Map<String, dynamic> file) {
    final name = file['name'] is String
        ? file['name'] as String
        : 'Unnamed audio file';
    final readable = file['readable'] == true;
    return Card(
      margin: const EdgeInsets.only(top: 8),
      child: Padding(
        padding: const EdgeInsets.all(12),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Row(
              children: [
                Icon(
                  readable ? Icons.audio_file_outlined : Icons.warning_amber,
                  color: readable
                      ? Theme.of(context).colorScheme.primary
                      : Theme.of(context).colorScheme.error,
                ),
                const SizedBox(width: 8),
                Expanded(
                  child: Text(
                    name,
                    style: const TextStyle(fontWeight: FontWeight.w600),
                  ),
                ),
                if (file['isNew'] == true)
                  const Chip(
                    label: Text('New'),
                    visualDensity: VisualDensity.compact,
                  ),
              ],
            ),
            const SizedBox(height: 8),
            _diagnosticRow('File ID', '${file['fileId'] ?? 'Unavailable'}'),
            _diagnosticRow(
              'Document URI',
              '${file['documentUri'] ?? 'Unavailable'}',
            ),
            _diagnosticRow('Readability', readable ? 'Readable' : 'Unreadable'),
            _diagnosticRow(
              'MIME type',
              file['mimeType'] is String
                  ? file['mimeType'] as String
                  : 'Unavailable',
            ),
            _diagnosticRow('File size', _formatSize(file['sizeBytes'])),
            _diagnosticRow(
              'Last modified',
              _formatDate(file['lastModifiedMs']),
            ),
            _diagnosticRow('Duration', _formatDuration(file['durationMs'])),
            if (file['readError'] is String)
              _diagnosticRow('Read error', file['readError'] as String),
            if (file['durationError'] is String)
              _diagnosticRow('Duration note', file['durationError'] as String),
            if (file['metadataErrors'] is List)
              for (final error in file['metadataErrors'] as List)
                _diagnosticRow('Metadata note', '$error'),
          ],
        ),
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    final errors = _accessErrors(_scan);
    final accessErrors = _accessErrors(_access);
    final readableCount = _audioFiles
        .where((file) => file['readable'] == true)
        .length;
    final deviceName = [
      _deviceInfo?['manufacturer'],
      _deviceInfo?['model'],
    ].whereType<String>().where((part) => part.isNotEmpty).join(' ');
    final apiLevel = _deviceInfo?['apiLevel'];
    final deviceVersion = [
      if (_deviceInfo?['androidVersion'] is String)
        'Android ${_deviceInfo!['androidVersion']}',
      if (apiLevel is num) 'API ${apiLevel.toInt()}',
    ].join(' · ');

    return Scaffold(
      appBar: AppBar(title: const Text('Recording Access Test')),
      body: ListView(
        padding: const EdgeInsets.all(16),
        children: [
          _sectionCard(
            title: 'Device',
            icon: Icons.phone_android_outlined,
            child: Column(
              children: [
                _diagnosticRow(
                  'Manufacturer / model',
                  deviceName.isEmpty ? 'Unavailable' : deviceName,
                ),
                _diagnosticRow(
                  'Android version / API',
                  deviceVersion.isEmpty ? 'Unavailable' : deviceVersion,
                ),
              ],
            ),
          ),
          _sectionCard(
            title: 'Recording folder',
            icon: Icons.folder_open_outlined,
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                _diagnosticRow(
                  'Selected folder',
                  _access?['folderName'] as String? ??
                      _scan?['folderName'] as String? ??
                      (_folderUri == null
                          ? 'None selected'
                          : 'Name unavailable from provider'),
                ),
                _diagnosticRow(
                  'Folder permission',
                  _access?['permissionStatus'] as String? ??
                      _scan?['permissionStatus'] as String? ??
                      (_folderUri == null ? 'Not granted' : 'Checking…'),
                ),
                if (_access?['folderAccessible'] == false)
                  const Padding(
                    padding: EdgeInsets.only(top: 8),
                    child: Text(
                      'This folder is unavailable or access was revoked. '
                      'Select the recording folder again to restore access.',
                    ),
                  ),
                if (_operationError != null)
                  Padding(
                    padding: const EdgeInsets.only(top: 8),
                    child: Text(
                      _operationError!,
                      style: TextStyle(
                        color: Theme.of(context).colorScheme.error,
                      ),
                    ),
                  ),
                if (_permissionWarning != null)
                  Padding(
                    padding: const EdgeInsets.only(top: 8),
                    child: Text(
                      _permissionWarning!,
                      style: TextStyle(
                        color: Theme.of(context).colorScheme.error,
                      ),
                    ),
                  ),
                if (_storageError != null)
                  Padding(
                    padding: const EdgeInsets.only(top: 8),
                    child: Text(
                      _storageError!,
                      style: TextStyle(
                        color: Theme.of(context).colorScheme.error,
                      ),
                    ),
                  ),
                const SizedBox(height: 12),
                FilledButton.icon(
                  onPressed: _busy ? null : _selectFolder,
                  icon: const Icon(Icons.folder_open),
                  label: Text(
                    _folderUri == null
                        ? 'Select Recording Folder'
                        : 'Reselect Recording Folder',
                  ),
                ),
                OutlinedButton.icon(
                  onPressed: _busy || _folderUri == null
                      ? null
                      : _refreshFolder,
                  icon: _busy
                      ? const SizedBox(
                          width: 18,
                          height: 18,
                          child: CircularProgressIndicator(strokeWidth: 2),
                        )
                      : const Icon(Icons.refresh),
                  label: const Text('Refresh Folder'),
                ),
                if (_folderUri != null)
                  TextButton(
                    onPressed: _busy ? null : _forgetFolder,
                    child: const Text('Forget selected folder'),
                  ),
              ],
            ),
          ),
          if (_scan != null)
            _sectionCard(
              title: 'Access results',
              icon: Icons.fact_check_outlined,
              child: Column(
                children: [
                  _diagnosticRow(
                    'Folder accessible',
                    _scan?['folderAccessible'] == true ? 'Yes' : 'No',
                  ),
                  _diagnosticRow(
                    'Visible audio files',
                    '${_audioFiles.length}',
                  ),
                  _diagnosticRow('Readable audio files', '$readableCount'),
                  _diagnosticRow(
                    'Metadata available',
                    _metadataAvailability(_audioFiles),
                  ),
                  _diagnosticRow(
                    'New recordings this scan',
                    '${_newAudioFiles.length}',
                  ),
                  if (_audioFiles.isEmpty && errors.isEmpty)
                    const Padding(
                      padding: EdgeInsets.only(top: 12),
                      child: Align(
                        alignment: Alignment.centerLeft,
                        child: Text(
                          'No supported audio files are visible in this selected folder.',
                        ),
                      ),
                    ),
                  for (final error in errors)
                    Padding(
                      padding: const EdgeInsets.only(top: 8),
                      child: Align(
                        alignment: Alignment.centerLeft,
                        child: Text(
                          error,
                          style: TextStyle(
                            color: Theme.of(context).colorScheme.error,
                          ),
                        ),
                      ),
                    ),
                ],
              ),
            ),
          if (_access != null &&
              _access?['folderAccessible'] == false &&
              accessErrors.isNotEmpty)
            _sectionCard(
              title: 'Access errors',
              icon: Icons.warning_amber_outlined,
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: accessErrors
                    .map(
                      (error) => Padding(
                        padding: const EdgeInsets.only(bottom: 6),
                        child: Text(
                          error,
                          style: TextStyle(
                            color: Theme.of(context).colorScheme.error,
                          ),
                        ),
                      ),
                    )
                    .toList(),
              ),
            ),
          if (_scan != null && _newAudioFiles.isNotEmpty)
            _sectionCard(
              title: 'Newly detected audio files',
              icon: Icons.fiber_new_outlined,
              child: Column(children: _newAudioFiles.map(_fileCard).toList()),
            ),
          if (_audioFiles.isNotEmpty)
            _sectionCard(
              title: 'Visible audio files',
              icon: Icons.library_music_outlined,
              child: Column(children: _audioFiles.map(_fileCard).toList()),
            ),
          const Padding(
            padding: EdgeInsets.symmetric(vertical: 8),
            child: Text(
              'This diagnostic only lists files inside the folder you selected. '
              'An audio file is not necessarily a call recording. No audio is '
              'copied or uploaded.',
            ),
          ),
        ],
      ),
    );
  }

  String _metadataAvailability(List<Map<String, dynamic>> files) {
    if (files.isEmpty) return 'No audio files to inspect';
    int available(String key) =>
        files.where((file) => file[key] != null).length;
    return 'Name ${available('name')}/${files.length} · '
        'MIME ${available('mimeType')}/${files.length} · '
        'size ${available('sizeBytes')}/${files.length} · '
        'modified ${available('lastModifiedMs')}/${files.length} · '
        'duration ${available('durationMs')}/${files.length}';
  }
}
