import 'dart:async';

import 'package:flutter/foundation.dart'
    show defaultTargetPlatform, TargetPlatform;
import 'package:flutter/material.dart';

import 'api.dart';
import 'crm_screens.dart';
import 'recording_access_client.dart';

void main() {
  WidgetsFlutterBinding.ensureInitialized();
  runApp(const CrmMobileApp());
}

class CrmMobileApp extends StatelessWidget {
  const CrmMobileApp({super.key});

  @override
  Widget build(BuildContext context) {
    const seed = Color(0xFF176B55);
    return MaterialApp(
      title: 'AI Multi-Channel CRM',
      debugShowCheckedModeBanner: false,
      theme: ThemeData(
        useMaterial3: true,
        colorScheme: ColorScheme.fromSeed(
          seedColor: seed,
          surface: const Color(0xFFF7F9F8),
        ),
        scaffoldBackgroundColor: const Color(0xFFF7F9F8),
        appBarTheme: const AppBarTheme(
          backgroundColor: Color(0xFFF7F9F8),
          surfaceTintColor: Colors.transparent,
          centerTitle: false,
        ),
        cardTheme: CardThemeData(
          color: Colors.white,
          elevation: 0,
          shape: RoundedRectangleBorder(
            borderRadius: BorderRadius.circular(18),
            side: const BorderSide(color: Color(0xFFE7ECE9)),
          ),
        ),
        inputDecorationTheme: InputDecorationTheme(
          filled: true,
          fillColor: Colors.white,
          border: OutlineInputBorder(
            borderRadius: BorderRadius.circular(14),
            borderSide: const BorderSide(color: Color(0xFFDCE4DF)),
          ),
          enabledBorder: OutlineInputBorder(
            borderRadius: BorderRadius.circular(14),
            borderSide: const BorderSide(color: Color(0xFFDCE4DF)),
          ),
        ),
      ),
      home: const SessionGate(),
    );
  }
}

class SessionGate extends StatefulWidget {
  const SessionGate({super.key});

  @override
  State<SessionGate> createState() => _SessionGateState();
}

class _SessionGateState extends State<SessionGate> {
  late Future<Map<String, dynamic>?> _session;
  bool _showRecordingFolderSetupOnEntry = false;

  @override
  void initState() {
    super.initState();
    _session = _restore();
  }

  Future<Map<String, dynamic>?> _restore() async {
    await CrmApi.restoreToken();
    final role = await CrmApi.role();
    if (role < 1) return null;
    try {
      return await CrmApi.currentUser();
    } on ApiException catch (error) {
      if (error.statusCode == 401 || error.statusCode == 403) {
        await CrmApi.clearToken();
        return null;
      }
      rethrow;
    }
  }

  void _signedIn(Map<String, dynamic> user) {
    setState(() {
      _session = Future.value(user);
      _showRecordingFolderSetupOnEntry = true;
    });
  }

  @override
  Widget build(BuildContext context) {
    return FutureBuilder<Map<String, dynamic>?>(
      future: _session,
      builder: (context, snapshot) {
        if (snapshot.connectionState != ConnectionState.done) {
          return const Scaffold(
            body: Center(child: CircularProgressIndicator()),
          );
        }
        if (snapshot.hasError) {
          return Scaffold(
            body: Center(
              child: Padding(
                padding: const EdgeInsets.all(24),
                child: Column(
                  mainAxisSize: MainAxisSize.min,
                  children: [
                    const Icon(Icons.cloud_off_outlined, size: 40),
                    const SizedBox(height: 12),
                    Text('${snapshot.error}', textAlign: TextAlign.center),
                    const SizedBox(height: 16),
                    FilledButton(
                      onPressed: () => setState(() => _session = _restore()),
                      child: const Text('Try again'),
                    ),
                    TextButton(
                      onPressed: () async {
                        await CrmApi.clearToken();
                        if (mounted) setState(() => _session = Future.value());
                      },
                      child: const Text('Sign out'),
                    ),
                  ],
                ),
              ),
            ),
          );
        }
        final user = snapshot.data;
        if (user == null) return LoginScreen(onSignedIn: _signedIn);
        final role = user['user_type_id'] is num
            ? (user['user_type_id'] as num).toInt()
            : -1;
        return CrmHome(
          user: user,
          role: role,
          showRecordingFolderSetupOnEntry: _showRecordingFolderSetupOnEntry,
        );
      },
    );
  }
}

class LoginScreen extends StatefulWidget {
  const LoginScreen({required this.onSignedIn, super.key});

  final ValueChanged<Map<String, dynamic>> onSignedIn;

  @override
  State<LoginScreen> createState() => _LoginScreenState();
}

class _LoginScreenState extends State<LoginScreen> {
  final _formKey = GlobalKey<FormState>();
  final _email = TextEditingController();
  final _password = TextEditingController();
  bool _busy = false;
  bool _hidePassword = true;
  String? _error;

  @override
  void dispose() {
    _email.dispose();
    _password.dispose();
    super.dispose();
  }

  Future<void> _submit() async {
    if (!_formKey.currentState!.validate()) return;
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      final user = await CrmApi.login(_email.text, _password.text);
      final roleId = user['user_type_id'];
      if (roleId is! num || roleId < 1 || roleId > 3) {
        await CrmApi.clearToken();
        throw const ApiException('This account has an unsupported CRM role.');
      }
      widget.onSignedIn(user);
    } on ApiException catch (error) {
      if (error.cause != null) {
        debugPrint('Sign-in ${error.kind} failure: ${error.cause}');
      }
      if (mounted) setState(() => _error = error.message);
    } catch (error, stackTrace) {
      debugPrint('Unexpected sign-in error: $error\n$stackTrace');
      if (mounted) {
        setState(
          () => _error = 'Sign-in could not be completed. Please try again.',
        );
      }
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final colors = Theme.of(context).colorScheme;
    return Scaffold(
      body: SafeArea(
        child: Center(
          child: SingleChildScrollView(
            padding: const EdgeInsets.symmetric(horizontal: 24, vertical: 32),
            child: ConstrainedBox(
              constraints: const BoxConstraints(maxWidth: 430),
              child: Form(
                key: _formKey,
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.stretch,
                  children: [
                    Container(
                      width: 58,
                      height: 58,
                      alignment: Alignment.center,
                      decoration: BoxDecoration(
                        color: colors.primary,
                        borderRadius: BorderRadius.circular(18),
                      ),
                      child: const Icon(
                        Icons.hub_outlined,
                        color: Colors.white,
                        size: 30,
                      ),
                    ),
                    const SizedBox(height: 28),
                    Text(
                      'Welcome back',
                      style: Theme.of(context).textTheme.headlineMedium
                          ?.copyWith(fontWeight: FontWeight.w700),
                    ),
                    const SizedBox(height: 8),
                    Text(
                      'Sign in to your AI Multi-Channel CRM workspace.',
                      style: TextStyle(color: colors.onSurfaceVariant),
                    ),
                    const SizedBox(height: 32),
                    TextFormField(
                      controller: _email,
                      keyboardType: TextInputType.emailAddress,
                      autofillHints: const [AutofillHints.username],
                      decoration: const InputDecoration(
                        labelText: 'Email',
                        prefixIcon: Icon(Icons.alternate_email),
                      ),
                      validator: (value) {
                        final email = value?.trim() ?? '';
                        return email.contains('@')
                            ? null
                            : 'Enter a valid email address.';
                      },
                    ),
                    const SizedBox(height: 14),
                    TextFormField(
                      controller: _password,
                      obscureText: _hidePassword,
                      autofillHints: const [AutofillHints.password],
                      onFieldSubmitted: (_) => _submit(),
                      decoration: InputDecoration(
                        labelText: 'Password',
                        prefixIcon: const Icon(Icons.lock_outline),
                        suffixIcon: IconButton(
                          onPressed: () =>
                              setState(() => _hidePassword = !_hidePassword),
                          icon: Icon(
                            _hidePassword
                                ? Icons.visibility_outlined
                                : Icons.visibility_off_outlined,
                          ),
                        ),
                      ),
                      validator: (value) => (value?.isNotEmpty ?? false)
                          ? null
                          : 'Enter your password.',
                    ),
                    if (_error != null) ...[
                      const SizedBox(height: 14),
                      Text(_error!, style: TextStyle(color: colors.error)),
                    ],
                    const SizedBox(height: 22),
                    FilledButton(
                      onPressed: _busy ? null : _submit,
                      style: FilledButton.styleFrom(
                        minimumSize: const Size.fromHeight(52),
                      ),
                      child: _busy
                          ? const SizedBox(
                              height: 20,
                              width: 20,
                              child: CircularProgressIndicator(
                                strokeWidth: 2,
                                color: Colors.white,
                              ),
                            )
                          : const Text('Sign in'),
                    ),
                    const SizedBox(height: 24),
                    Text(
                      'Your CRM role and permissions are loaded from the server.',
                      textAlign: TextAlign.center,
                      style: Theme.of(context).textTheme.bodySmall?.copyWith(
                        color: colors.onSurfaceVariant,
                      ),
                    ),
                    const SizedBox(height: 8),
                    Text(
                      'API: ${CrmApi.baseUrl}',
                      textAlign: TextAlign.center,
                      style: Theme.of(context).textTheme.labelSmall?.copyWith(
                        color: colors.onSurfaceVariant,
                      ),
                    ),
                  ],
                ),
              ),
            ),
          ),
        ),
      ),
    );
  }
}

class CrmHome extends StatefulWidget {
  const CrmHome({
    required this.user,
    required this.role,
    this.showRecordingFolderSetupOnEntry = false,
    super.key,
  });

  final Map<String, dynamic> user;
  final int role;
  final bool showRecordingFolderSetupOnEntry;

  @override
  State<CrmHome> createState() => _CrmHomeState();
}

class _CrmHomeState extends State<CrmHome> {
  int _tab = 0;
  ModuleDefinition? _selectedModule;
  bool _recordingFolderSetupDialogOpen = false;

  @override
  void initState() {
    super.initState();
    if (widget.showRecordingFolderSetupOnEntry) {
      WidgetsBinding.instance.addPostFrameCallback((_) {
        unawaited(_maybeShowRecordingFolderSetup());
      });
    }
  }

  String get _roleName => switch (widget.role) {
    1 => 'Administrator',
    2 => 'Business Manager',
    3 => 'Sales Person',
    _ => 'CRM User',
  };

  List<Widget> get _pages => [
    DashboardScreen(
      role: widget.role,
      user: widget.user,
      isActive: _selectedModule == null && _tab == 0,
    ),
    if (widget.role == 2)
      TeamScreen(role: widget.role)
    else
      LeadsScreen(
        role: widget.role,
        userId: (widget.user['user_id'] as num).toInt(),
      ),
    TasksScreen(role: widget.role),
    if (_selectedModule case final module?)
      ModuleScreen(
        key: ValueKey(module.title),
        module: module,
        role: widget.role,
        user: widget.user,
        embedded: true,
      ),
  ];

  List<NavigationDestination> get _destinations => [
    const NavigationDestination(
      icon: Icon(Icons.space_dashboard_outlined),
      selectedIcon: Icon(Icons.space_dashboard),
      label: 'Home',
    ),
    NavigationDestination(
      icon: const Icon(Icons.person_search_outlined),
      selectedIcon: const Icon(Icons.person_search),
      label: 'Leads',
    ),
    const NavigationDestination(
      icon: Icon(Icons.task_alt_outlined),
      selectedIcon: Icon(Icons.task_alt),
      label: 'Tasks',
    ),
  ];

  List<ModuleDefinition> get _availableModules => MoreScreen(
    role: widget.role,
    user: widget.user,
    onSignOut: _signOut,
  ).modules;

  List<ModuleDefinition> _modulesFor(Iterable<String> titles) {
    final included = titles.toSet();
    return _availableModules
        .where((module) => included.contains(module.title))
        .toList();
  }

  Future<void> _maybeShowRecordingFolderSetup() async {
    if (_recordingFolderSetupDialogOpen ||
        defaultTargetPlatform != TargetPlatform.android ||
        (widget.role != 1 && widget.role != 3)) {
      return;
    }
    final userId = widget.user['user_id'];
    if (userId is! num || userId < 1) return;
    final setup = RecordingFolderSetup(
      roleId: widget.role,
      userId: userId.toInt(),
    );
    _recordingFolderSetupDialogOpen = true;
    try {
      var isComplete = false;
      String? initialError;
      try {
        isComplete = await setup.isComplete();
      } catch (error) {
        initialError = '$error';
      }
      if (!mounted || isComplete) return;

      await showDialog<void>(
        context: context,
        barrierDismissible: false,
        builder: (dialogContext) {
          var busy = false;
          var error = initialError;
          return StatefulBuilder(
            builder: (context, setDialogState) => AlertDialog(
              title: const Text('Select Recording Folder'),
              content: Column(
                mainAxisSize: MainAxisSize.min,
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  const Text(
                    'Choose the folder where your phone saves call recordings. '
                    'You can do this later from Leads.',
                  ),
                  if (error != null) ...[
                    const SizedBox(height: 12),
                    Text(
                      error!,
                      style: TextStyle(
                        color: Theme.of(context).colorScheme.error,
                      ),
                    ),
                  ],
                ],
              ),
              actions: [
                TextButton(
                  onPressed: busy
                      ? null
                      : () => Navigator.of(dialogContext).pop(),
                  child: const Text('Do It Later'),
                ),
                FilledButton.icon(
                  onPressed: busy
                      ? null
                      : () async {
                          setDialogState(() {
                            busy = true;
                            error = null;
                          });
                          try {
                            final saved = await setup.selectAndSave();
                            if (!dialogContext.mounted) return;
                            if (saved) {
                              Navigator.of(dialogContext).pop();
                            } else {
                              setDialogState(() {
                                busy = false;
                                error =
                                    'Folder selection was cancelled. Select a folder or choose Do It Later.';
                              });
                            }
                          } catch (exception) {
                            if (dialogContext.mounted) {
                              setDialogState(() {
                                busy = false;
                                error = '$exception';
                              });
                            }
                          }
                        },
                  icon: busy
                      ? const SizedBox(
                          width: 18,
                          height: 18,
                          child: CircularProgressIndicator(strokeWidth: 2),
                        )
                      : const Icon(Icons.folder_open_outlined),
                  label: const Text('Select Recording Folder'),
                ),
              ],
            ),
          );
        },
      );
    } finally {
      _recordingFolderSetupDialogOpen = false;
    }
  }

  void _selectDestination(int index) {
    setState(() {
      _selectedModule = null;
      _tab = index;
    });
    if (index == 1) unawaited(_maybeShowRecordingFolderSetup());
  }

  Widget _sidebarSection(
    BuildContext context,
    String title,
    List<ModuleDefinition> modules,
  ) {
    if (modules.isEmpty) return const SizedBox.shrink();
    final colors = Theme.of(context).colorScheme;
    return Padding(
      padding: EdgeInsets.only(top: title.isEmpty ? 0 : 14),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          if (title.isNotEmpty)
            Padding(
              padding: const EdgeInsets.fromLTRB(14, 0, 12, 5),
              child: Text(
                title.toUpperCase(),
                style: Theme.of(context).textTheme.labelSmall?.copyWith(
                  color: colors.onSurfaceVariant,
                  fontWeight: FontWeight.w700,
                  letterSpacing: 0.8,
                ),
              ),
            ),
          ...modules.map((module) {
            final selected = module.title == 'Dashboard'
                ? _selectedModule == null && _tab == 0
                : _selectedModule?.title == module.title;
            return Padding(
              padding: const EdgeInsets.symmetric(vertical: 1),
              child: ListTile(
                minLeadingWidth: 22,
                minTileHeight: 46,
                contentPadding: const EdgeInsets.symmetric(horizontal: 14),
                shape: RoundedRectangleBorder(
                  borderRadius: BorderRadius.circular(12),
                ),
                selected: selected,
                selectedTileColor: const Color(0xFFE8F4EE),
                leading: Icon(
                  module.icon,
                  size: 21,
                  color: selected ? colors.primary : colors.onSurfaceVariant,
                ),
                title: Text(
                  switch (module.title) {
                    'Admin profile' => 'Admin Profile',
                    'Company reports' => 'Company Reports',
                    'Social media posts' => 'Social Media Posts',
                    'Facebook integration' => 'Facebook Integration',
                    'Instagram integration' => 'Instagram Integration',
                    'Google Business reviews' => 'Google Business Reviews',
                    'Email status' => 'Email',
                    _ => module.title,
                  },
                  style: TextStyle(
                    color: selected ? colors.primary : colors.onSurface,
                    fontSize: 14,
                    fontWeight: selected ? FontWeight.w600 : FontWeight.w500,
                  ),
                ),
                onTap: () {
                  Navigator.pop(context);
                  setState(() {
                    if (module.title == 'Dashboard') {
                      _selectedModule = null;
                      _tab = 0;
                    } else {
                      _selectedModule = module;
                    }
                  });
                },
              ),
            );
          }),
        ],
      ),
    );
  }

  Widget _dashboardSection(BuildContext context) {
    final colors = Theme.of(context).colorScheme;
    final selected = _selectedModule == null && _tab == 0;
    return Padding(
      padding: const EdgeInsets.only(top: 14),
      child: Material(
        color: selected ? const Color(0xFFE8F4EE) : Colors.transparent,
        borderRadius: BorderRadius.circular(12),
        child: InkWell(
          key: const ValueKey('sidebar-dashboard-entry'),
          borderRadius: BorderRadius.circular(12),
          onTap: () {
            Navigator.pop(context);
            setState(() {
              _selectedModule = null;
              _tab = 0;
            });
          },
          child: SizedBox(
            height: 44,
            child: Align(
              alignment: Alignment.centerLeft,
              child: Padding(
                padding: const EdgeInsets.symmetric(horizontal: 14),
                child: Text(
                  'DASHBOARD',
                  style: Theme.of(context).textTheme.labelSmall?.copyWith(
                    color: selected ? colors.primary : colors.onSurfaceVariant,
                    fontWeight: FontWeight.w700,
                    letterSpacing: 0.8,
                  ),
                ),
              ),
            ),
          ),
        ),
      ),
    );
  }

  Widget _navigationDrawer(BuildContext context, String name) {
    final colors = Theme.of(context).colorScheme;
    final isAdmin = widget.role == 1;
    final initial = name.isEmpty ? 'U' : name.characters.first.toUpperCase();
    return Drawer(
      child: SafeArea(
        child: Column(
          children: [
            Expanded(
              child: ListView(
                padding: const EdgeInsets.fromLTRB(12, 12, 12, 12),
                children: [
                  Container(
                    padding: const EdgeInsets.all(14),
                    decoration: BoxDecoration(
                      color: colors.primaryContainer.withValues(alpha: 0.55),
                      borderRadius: BorderRadius.circular(16),
                    ),
                    child: Row(
                      children: [
                        CircleAvatar(
                          radius: 24,
                          backgroundColor: colors.primary,
                          child: Text(
                            initial,
                            style: TextStyle(
                              color: colors.onPrimary,
                              fontWeight: FontWeight.w700,
                            ),
                          ),
                        ),
                        const SizedBox(width: 12),
                        Expanded(
                          child: Column(
                            crossAxisAlignment: CrossAxisAlignment.start,
                            children: [
                              Text(
                                name.isEmpty ? 'CRM account' : name,
                                maxLines: 1,
                                overflow: TextOverflow.ellipsis,
                                style: Theme.of(context).textTheme.titleSmall
                                    ?.copyWith(fontWeight: FontWeight.w700),
                              ),
                              const SizedBox(height: 3),
                              Text(
                                _roleName,
                                style: Theme.of(context).textTheme.bodySmall
                                    ?.copyWith(color: colors.onSurfaceVariant),
                              ),
                            ],
                          ),
                        ),
                      ],
                    ),
                  ),
                  _dashboardSection(context),
                  ..._sidebarSections(context, isAdmin),
                ],
              ),
            ),
            if (isAdmin)
              _sidebarSection(
                context,
                '',
                _modulesFor(const ['Admin profile']),
              ),
            const Divider(height: 1),
            Padding(
              padding: const EdgeInsets.fromLTRB(12, 6, 12, 8),
              child: ListTile(
                minLeadingWidth: 22,
                minTileHeight: 48,
                contentPadding: const EdgeInsets.symmetric(horizontal: 14),
                leading: const Icon(Icons.logout_outlined),
                title: const Text(
                  'Sign Out',
                  style: TextStyle(fontSize: 14, fontWeight: FontWeight.w500),
                ),
                onTap: _signOut,
              ),
            ),
          ],
        ),
      ),
    );
  }

  List<Widget> _sidebarSections(BuildContext context, bool isAdmin) {
    if (isAdmin) {
      return [
        _sidebarSection(
          context,
          'Administration',
          _modulesFor(const ['Sales Persons', 'Business Managers']),
        ),
        _sidebarSection(
          context,
          'Sales & Commerce',
          _modulesFor(const [
            'Sales',
            'Products',
            'Payments',
            'Company reports',
          ]),
        ),
        _sidebarSection(
          context,
          'Marketing & Communication',
          _modulesFor(const [
            'Email',
            'Social media posts',
            'Facebook integration',
            'Instagram integration',
          ]),
        ),
        _sidebarSection(
          context,
          'Business Tools',
          _modulesFor(const ['Google Business reviews']),
        ),
      ];
    }

    if (widget.role == 2) {
      return [
        _sidebarSection(
          context,
          'Business Tools',
          _modulesFor(const ['Team tasks']),
        ),
      ];
    }

    return [
      _sidebarSection(
        context,
        'Marketing & Communication',
        _modulesFor(const ['Email status', 'Email history', 'Notifications']),
      ),
    ];
  }

  Future<void> _signOut() async {
    await CrmApi.clearToken();
    if (mounted) {
      Navigator.of(context).pushAndRemoveUntil(
        MaterialPageRoute<void>(builder: (_) => const SessionGate()),
        (_) => false,
      );
    }
  }

  @override
  Widget build(BuildContext context) {
    final name =
        '${widget.user['first_name'] ?? ''} ${widget.user['last_name'] ?? ''}'
            .trim();
    return Scaffold(
      appBar: AppBar(
        title: Text(
          _selectedModule?.title ?? 'AI Multi-Channel CRM',
          style: const TextStyle(fontSize: 17, fontWeight: FontWeight.w700),
        ),
        actions: [
          Padding(
            padding: const EdgeInsets.only(right: 16),
            child: CircleAvatar(
              radius: 17,
              backgroundColor: Theme.of(context).colorScheme.primaryContainer,
              child: Text(
                name.isEmpty ? 'U' : name.characters.first.toUpperCase(),
                style: TextStyle(
                  color: Theme.of(context).colorScheme.primary,
                  fontWeight: FontWeight.w700,
                ),
              ),
            ),
          ),
        ],
      ),
      body: IndexedStack(
        index: _selectedModule == null ? _tab : 3,
        children: _pages,
      ),
      bottomNavigationBar: NavigationBar(
        selectedIndex: _tab,
        destinations: _destinations,
        onDestinationSelected: _selectDestination,
      ),
      drawer: _navigationDrawer(context, name),
    );
  }
}
