import 'dart:async';

import 'package:flutter/foundation.dart';
import 'package:flutter/material.dart';
import 'package:intl/intl.dart';

import 'admin_dashboard.dart';
import 'api.dart';
import 'call_session_client.dart';
import 'call_sessions.dart';
import 'module_workflows.dart';
import 'recording_access_client.dart';
import 'recording_access_diagnostic_screen.dart';
import 'recording_associations.dart';
import 'recording_playback.dart';
import 'recording_uploads.dart';

typedef JsonMap = Map<String, dynamic>;

String _text(dynamic value, {String fallback = '—'}) {
  if (value == null || '$value'.trim().isEmpty) return fallback;
  if (value is Map || value is List) return value.toString();
  return '$value';
}

List<JsonMap> _records(JsonMap response, String key) {
  final value = response[key];
  if (value is! List) return const [];
  return value
      .whereType<Map>()
      .map((item) => item.map((key, value) => MapEntry('$key', value)))
      .toList();
}

String _humanize(String key) {
  return key
      .replaceAll('_', ' ')
      .split(' ')
      .where((word) => word.isNotEmpty)
      .map((word) => '${word[0].toUpperCase()}${word.substring(1)}')
      .join(' ');
}

String _formatCrmDate(dynamic value, dynamic metadata, String field) {
  if (value == null || '$value'.trim().isEmpty) return '—';
  final raw = '$value';
  final isStandardized = metadata is Map && metadata[field] == 'utc-v1';
  final hasZone = RegExp(r'(?:Z|[+-]\d{2}:\d{2})$').hasMatch(raw);
  final parsed = DateTime.tryParse(
    isStandardized && !hasZone ? '${raw}Z' : raw,
  );
  if (parsed == null) return raw;
  final displayDate = isStandardized
      ? DateTime.utc(
          parsed.toUtc().year,
          parsed.toUtc().month,
          parsed.toUtc().day,
          parsed.toUtc().hour,
          parsed.toUtc().minute,
          parsed.toUtc().second,
        ).add(const Duration(hours: 5, minutes: 30))
      : parsed.toLocal();
  const months = [
    'Jan',
    'Feb',
    'Mar',
    'Apr',
    'May',
    'Jun',
    'Jul',
    'Aug',
    'Sep',
    'Oct',
    'Nov',
    'Dec',
  ];
  final hour = displayDate.hour % 12 == 0 ? 12 : displayDate.hour % 12;
  final minute = displayDate.minute.toString().padLeft(2, '0');
  final period = displayDate.hour < 12 ? 'am' : 'pm';
  return '${displayDate.day} ${months[displayDate.month - 1]} '
      '${displayDate.year}, $hour:$minute $period';
}

String _formatFollowupSchedule(DateTime value) {
  const weekdays = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'];
  const months = [
    'Jan',
    'Feb',
    'Mar',
    'Apr',
    'May',
    'Jun',
    'Jul',
    'Aug',
    'Sep',
    'Oct',
    'Nov',
    'Dec',
  ];
  final hour = value.hour % 12 == 0 ? 12 : value.hour % 12;
  final minute = value.minute.toString().padLeft(2, '0');
  final period = value.hour < 12 ? 'am' : 'pm';
  return '${weekdays[value.weekday - 1]}, ${value.day} '
      '${months[value.month - 1]} ${value.year} · $hour:$minute $period';
}

void _showError(BuildContext context, Object error) {
  ScaffoldMessenger.of(context).showSnackBar(
    SnackBar(
      content: Text('$error'),
      backgroundColor: Theme.of(context).colorScheme.error,
    ),
  );
}

class DashboardScreen extends StatefulWidget {
  const DashboardScreen({
    required this.role,
    required this.user,
    this.isActive = true,
    super.key,
  });

  final int role;
  final JsonMap user;
  final bool isActive;

  @override
  State<DashboardScreen> createState() => _DashboardScreenState();
}

class _DashboardScreenState extends State<DashboardScreen> {
  late Future<JsonMap> _future;

  String get _path => switch (widget.role) {
    1 => '/admin/dashboard',
    2 => '/business-manager/dashboard',
    _ => '/sales-person/dashboard',
  };

  @override
  void initState() {
    super.initState();
    _future = widget.role == 1
        ? Future.value(const <String, dynamic>{})
        : _load();
  }

  Future<JsonMap> _load() => CrmApi.get(
    _path,
    query: {'period': widget.role == 1 ? 'year' : 'this_month'},
  );

  Future<void> _refresh() async {
    final next = _load();
    setState(() {
      _future = next;
    });
    await next;
  }

  Map<String, dynamic> _summary(JsonMap data) {
    final value = data['summary'];
    if (value is Map) return value.map((key, value) => MapEntry('$key', value));
    return const {};
  }

  @override
  Widget build(BuildContext context) {
    if (widget.role == 1) {
      return AdminDashboardScreen(isActive: widget.isActive);
    }
    final name = _text(widget.user['first_name'], fallback: 'there');
    final greetingHour = DateTime.now().hour;
    final greeting = greetingHour < 12
        ? 'Good morning'
        : greetingHour < 17
        ? 'Good afternoon'
        : 'Good evening';
    return RefreshIndicator(
      onRefresh: _refresh,
      child: FutureBuilder<JsonMap>(
        future: _future,
        builder: (context, snapshot) {
          if (snapshot.connectionState != ConnectionState.done &&
              !snapshot.hasData) {
            return const Center(child: CircularProgressIndicator());
          }
          if (snapshot.hasError) {
            return _ErrorPanel(message: '${snapshot.error}', onRetry: _refresh);
          }
          final data = snapshot.data ?? {};
          final summary = _summary(data);
          final metricEntries = summary.entries.toList();
          final metrics = metricEntries.take(4).toList();
          return ListView(
            padding: const EdgeInsets.fromLTRB(18, 8, 18, 26),
            children: [
              Text(
                '$greeting, $name',
                style: Theme.of(context).textTheme.headlineSmall?.copyWith(
                  fontWeight: FontWeight.w700,
                ),
              ),
              const SizedBox(height: 4),
              Text(
                'Here is your CRM overview.',
                style: TextStyle(
                  color: Theme.of(context).colorScheme.onSurfaceVariant,
                ),
              ),
              const SizedBox(height: 20),
              if (metrics.isEmpty)
                _OverviewCard(data: data)
              else
                GridView.builder(
                  shrinkWrap: true,
                  physics: const NeverScrollableScrollPhysics(),
                  itemCount: metrics.length,
                  gridDelegate: const SliverGridDelegateWithFixedCrossAxisCount(
                    crossAxisCount: 2,
                    mainAxisSpacing: 10,
                    crossAxisSpacing: 10,
                    childAspectRatio: 1.55,
                  ),
                  itemBuilder: (context, index) {
                    final metric = metrics[index];
                    return _MetricCard(
                      title: _humanize(metric.key),
                      value: _text(metric.value, fallback: '0'),
                      icon: _metricIcon(metric.key),
                    );
                  },
                ),
              const SizedBox(height: 18),
              if (data['sales_pipeline'] is Map)
                _DataSection(
                  title: 'Sales pipeline',
                  data: (data['sales_pipeline'] as Map).map(
                    (key, value) => MapEntry('$key', value),
                  ),
                ),
              if (data['pipeline'] is List)
                _DataSection(
                  title: 'Team pipeline',
                  records: _records(data, 'pipeline'),
                ),
              if (data['followups'] is Map)
                _DataSection(
                  title: 'Follow-ups',
                  data: (data['followups'] as Map).map(
                    (key, value) => MapEntry('$key', value),
                  ),
                ),
              if (data['salespersons'] is List)
                _DataSection(
                  title: 'Team activity',
                  records: _records(data, 'salespersons'),
                ),
              if (data['recent_activities'] is List)
                _DataSection(
                  title: 'Recent activity',
                  records: _records(data, 'recent_activities'),
                ),
              if (data['recent_leads'] is List)
                _DataSection(
                  title: 'Recent leads',
                  records: _records(data, 'recent_leads'),
                ),
              if (data['recent_sales'] is List)
                _DataSection(
                  title: 'Recent sales',
                  records: _records(data, 'recent_sales'),
                ),
              if (data['trend'] is List)
                _DataSection(title: 'Trend', records: _records(data, 'trend')),
            ],
          );
        },
      ),
    );
  }
}

IconData _metricIcon(String key) {
  if (key.contains('lead')) return Icons.person_search_outlined;
  if (key.contains('revenue') || key.contains('paid')) {
    return Icons.currency_rupee;
  }
  if (key.contains('task') || key.contains('follow')) {
    return Icons.task_alt_outlined;
  }
  if (key.contains('sales')) return Icons.trending_up;
  if (key.contains('product')) return Icons.inventory_2_outlined;
  return Icons.insights_outlined;
}

class _MetricCard extends StatelessWidget {
  const _MetricCard({
    required this.title,
    required this.value,
    required this.icon,
  });

  final String title;
  final String value;
  final IconData icon;

  @override
  Widget build(BuildContext context) {
    final color = Theme.of(context).colorScheme.primary;
    return Card(
      child: Padding(
        padding: const EdgeInsets.all(14),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          mainAxisAlignment: MainAxisAlignment.spaceBetween,
          children: [
            Icon(icon, color: color, size: 20),
            Text(
              value,
              maxLines: 1,
              overflow: TextOverflow.ellipsis,
              style: Theme.of(
                context,
              ).textTheme.titleLarge?.copyWith(fontWeight: FontWeight.w700),
            ),
            Text(
              title,
              maxLines: 1,
              overflow: TextOverflow.ellipsis,
              style: Theme.of(context).textTheme.bodySmall,
            ),
          ],
        ),
      ),
    );
  }
}

class _OverviewCard extends StatelessWidget {
  const _OverviewCard({required this.data});

  final JsonMap data;

  @override
  Widget build(BuildContext context) {
    return Card(
      child: Padding(
        padding: const EdgeInsets.all(16),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: data.entries
              .where((entry) => entry.value is! List && entry.value is! Map)
              .take(6)
              .map(
                (entry) => Padding(
                  padding: const EdgeInsets.symmetric(vertical: 5),
                  child: Text('${_humanize(entry.key)}: ${entry.value}'),
                ),
              )
              .toList(),
        ),
      ),
    );
  }
}

class _DataSection extends StatelessWidget {
  const _DataSection({required this.title, this.data, this.records});

  final String title;
  final JsonMap? data;
  final List<JsonMap>? records;

  @override
  Widget build(BuildContext context) {
    final fields =
        data?.entries.toList() ?? const <MapEntry<String, dynamic>>[];
    final rows = records ?? const <JsonMap>[];
    return Padding(
      padding: const EdgeInsets.only(top: 14),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(
            title,
            style: Theme.of(
              context,
            ).textTheme.titleMedium?.copyWith(fontWeight: FontWeight.w700),
          ),
          const SizedBox(height: 8),
          if (fields.isNotEmpty)
            Card(
              child: Column(
                children: fields
                    .where((entry) => entry.value is! List)
                    .map(
                      (entry) => ListTile(
                        dense: true,
                        title: Text(_humanize(entry.key)),
                        trailing: Text(
                          _text(entry.value, fallback: '0'),
                          style: const TextStyle(fontWeight: FontWeight.w600),
                        ),
                      ),
                    )
                    .toList(),
              ),
            ),
          ...rows.take(6).map((row) => _RecordCard(record: row)),
          if (fields.isEmpty && rows.isEmpty)
            const Card(
              child: ListTile(title: Text('No activity to show yet.')),
            ),
        ],
      ),
    );
  }
}

class _RecordCard extends StatelessWidget {
  const _RecordCard({required this.record});

  final JsonMap record;

  @override
  Widget build(BuildContext context) {
    final entries = record.entries
        .where((entry) => entry.value != null && entry.value is! Map)
        .take(4)
        .toList();
    final heading = _text(
      record['name'] ??
          record['title'] ??
          record['label'] ??
          record['product_name'] ??
          record['sales_person'] ??
          record['lead_id'] ??
          record['task_id'],
      fallback: 'CRM record',
    );
    return Card(
      child: Padding(
        padding: const EdgeInsets.all(14),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text(heading, style: const TextStyle(fontWeight: FontWeight.w700)),
            if (entries.isNotEmpty) ...[
              const SizedBox(height: 6),
              ...entries.map(
                (entry) => Padding(
                  padding: const EdgeInsets.only(top: 3),
                  child: Text(
                    '${_humanize(entry.key)}: ${_text(entry.value)}',
                    maxLines: 2,
                    overflow: TextOverflow.ellipsis,
                    style: Theme.of(context).textTheme.bodySmall,
                  ),
                ),
              ),
            ],
          ],
        ),
      ),
    );
  }
}

class LeadsScreen extends StatefulWidget {
  const LeadsScreen({required this.role, this.userId = 0, super.key});

  final int role;
  final int userId;

  @override
  State<LeadsScreen> createState() => _LeadsScreenState();
}

class _LeadsScreenState extends State<LeadsScreen> {
  final _search = TextEditingController();
  late Future<JsonMap> _future;
  Timer? _searchDebounce;
  String _term = '';
  bool _searchPending = false;
  int _page = 1;
  int _pageRecordCount = 0;
  String _marketSourceId = '';
  String _priorityId = '';
  String _fromDate = '';
  String _toDate = '';
  String _assignmentFilter = 'all';
  List<JsonMap> _marketSources = const [];
  List<JsonMap> _priorities = const [];
  List<JsonMap> _salesPersons = const [];
  final Set<int> _deletingLeadIds = {};
  String? _optionsError;

  String get _path =>
      widget.role == 1 ? '/admin/leads' : '/staff/sales-person/leads';

  @override
  void initState() {
    super.initState();
    _future = _load();
    _search.addListener(_searchChanged);
    _loadFilterOptions();
  }

  @override
  void dispose() {
    _searchDebounce?.cancel();
    _search
      ..removeListener(_searchChanged)
      ..dispose();
    super.dispose();
  }

  void _searchChanged() {
    final term = _search.text.trim();
    _searchDebounce?.cancel();
    if (term == _term) {
      if (_searchPending) setState(() => _searchPending = false);
      return;
    }
    if (!_searchPending) setState(() => _searchPending = true);
    _searchDebounce = Timer(const Duration(milliseconds: 300), () {
      if (!mounted || term == _term) return;
      setState(() {
        _term = term;
        _searchPending = false;
        _page = 1;
        _future = _load();
      });
    });
  }

  Future<JsonMap> _load() {
    final query = <String, String>{
      'page': '$_page',
      'page_size': '50',
      if (_term.isNotEmpty) 'search': _term,
      if (_marketSourceId.isNotEmpty) 'market_source_id': _marketSourceId,
      if (_priorityId.isNotEmpty) 'priority_id': _priorityId,
      if (_fromDate.isNotEmpty) 'from_date': _fromDate,
      if (_toDate.isNotEmpty) 'to_date': _toDate,
    };
    if (widget.role == 1) {
      if (_assignmentFilter == 'assigned' ||
          _assignmentFilter == 'unassigned') {
        query['assignment_status'] = _assignmentFilter;
      } else if (_assignmentFilter.startsWith('salesperson:')) {
        query['salesperson_id'] = _assignmentFilter.substring(
          'salesperson:'.length,
        );
      }
    }
    return CrmApi.get(_path, query: query);
  }

  void _reload() {
    setState(() {
      _future = _load();
    });
  }

  Future<void> _refreshLeads() async {
    final next = _load();
    setState(() {
      _future = next;
    });
    try {
      await next;
    } catch (error) {
      if (mounted) _showError(context, error);
    }
  }

  Future<void> _loadFilterOptions() async {
    try {
      final path = widget.role == 1
          ? '/admin/lead-options'
          : '/staff/sales-person/lead-options';
      final options = await CrmApi.get(path);
      if (!mounted) return;
      setState(() {
        _marketSources = _records(options, 'market_sources');
        _priorities = _records(options, 'priorities');
        _salesPersons = _records(options, 'sales_persons');
        _optionsError = null;
      });
    } catch (error) {
      if (!mounted) return;
      setState(() => _optionsError = '$error');
    }
  }

  void _updateFilters(VoidCallback update) {
    setState(() {
      update();
      _page = 1;
      _future = _load();
    });
  }

  Future<void> _chooseDate({required bool fromDate}) async {
    final value = fromDate ? _fromDate : _toDate;
    final latestDate = DateTime.now().add(const Duration(days: 365 * 5));
    final firstDate = fromDate
        ? DateTime(2000)
        : DateTime.tryParse(_fromDate) ?? DateTime(2000);
    final lastDate = fromDate
        ? DateTime.tryParse(_toDate) ?? latestDate
        : latestDate;
    var initial = DateTime.tryParse(value) ?? DateTime.now();
    if (initial.isBefore(firstDate)) initial = firstDate;
    if (initial.isAfter(lastDate)) initial = lastDate;
    final date = await showDatePicker(
      context: context,
      initialDate: initial,
      firstDate: firstDate,
      lastDate: lastDate,
    );
    if (date == null || !mounted) return;
    final formatted = DateFormat('yyyy-MM-dd').format(date);
    _updateFilters(() {
      if (fromDate) {
        _fromDate = formatted;
      } else {
        _toDate = formatted;
      }
    });
  }

  void _clearFilters() {
    _searchDebounce?.cancel();
    _term = '';
    _searchPending = false;
    _search.clear();
    _updateFilters(() {
      _marketSourceId = '';
      _priorityId = '';
      _fromDate = '';
      _toDate = '';
      _assignmentFilter = 'all';
    });
  }

  Widget _filterPanel() {
    final activeFilters = [
      _term,
      _marketSourceId,
      _priorityId,
      _fromDate,
      _toDate,
      if (widget.role == 1 && _assignmentFilter != 'all') _assignmentFilter,
    ].where((value) => value.isNotEmpty).length;
    return ExpansionTile(
      leading: const Icon(Icons.filter_list),
      title: Text(
        activeFilters == 0 ? 'Filters' : 'Filters · $activeFilters active',
      ),
      children: [
        if (_optionsError != null)
          ListTile(
            leading: const Icon(Icons.error_outline),
            title: const Text('Filter options unavailable'),
            subtitle: Text(_optionsError!),
            trailing: IconButton(
              tooltip: 'Retry filter options',
              onPressed: _loadFilterOptions,
              icon: const Icon(Icons.refresh),
            ),
          ),
        Padding(
          padding: const EdgeInsets.symmetric(horizontal: 16),
          child: DropdownButtonFormField<String>(
            initialValue: _marketSourceId,
            decoration: const InputDecoration(labelText: 'Lead source'),
            items: [
              const DropdownMenuItem(value: '', child: Text('All sources')),
              ..._marketSources.map((source) {
                final id = _intValue(source['market_source_id']);
                return DropdownMenuItem(
                  value: id == null ? '' : '$id',
                  child: Text(_text(source['name'], fallback: 'Source')),
                );
              }),
            ],
            onChanged: (value) =>
                _updateFilters(() => _marketSourceId = value ?? ''),
          ),
        ),
        Padding(
          padding: const EdgeInsets.symmetric(horizontal: 16),
          child: DropdownButtonFormField<String>(
            initialValue: _priorityId,
            decoration: const InputDecoration(labelText: 'Priority'),
            items: [
              const DropdownMenuItem(value: '', child: Text('All priorities')),
              ..._priorities.map((priority) {
                final id = _intValue(priority['priority_id']);
                return DropdownMenuItem(
                  value: id == null ? '' : '$id',
                  child: Text(_text(priority['name'], fallback: 'Priority')),
                );
              }),
            ],
            onChanged: (value) =>
                _updateFilters(() => _priorityId = value ?? ''),
          ),
        ),
        if (widget.role == 1)
          Padding(
            padding: const EdgeInsets.symmetric(horizontal: 16),
            child: DropdownButtonFormField<String>(
              initialValue: _assignmentFilter,
              decoration: const InputDecoration(labelText: 'Assignment'),
              items: [
                const DropdownMenuItem(
                  value: 'all',
                  child: Text('All assignments'),
                ),
                const DropdownMenuItem(
                  value: 'assigned',
                  child: Text('Assigned'),
                ),
                const DropdownMenuItem(
                  value: 'unassigned',
                  child: Text('Unassigned'),
                ),
                ..._salesPersons.map((person) {
                  final id = _intValue(person['user_id']);
                  return DropdownMenuItem(
                    value: id == null ? 'all' : 'salesperson:$id',
                    child: Text(
                      '${person['first_name'] ?? ''} '
                              '${person['last_name'] ?? ''}'
                          .trim(),
                    ),
                  );
                }),
              ],
              onChanged: (value) =>
                  _updateFilters(() => _assignmentFilter = value ?? 'all'),
            ),
          ),
        ListTile(
          leading: const Icon(Icons.calendar_today_outlined),
          title: const Text('From date'),
          subtitle: Text(_fromDate.isEmpty ? 'Any date' : _fromDate),
          onTap: () => _chooseDate(fromDate: true),
        ),
        ListTile(
          leading: const Icon(Icons.event_outlined),
          title: const Text('To date'),
          subtitle: Text(_toDate.isEmpty ? 'Any date' : _toDate),
          onTap: () => _chooseDate(fromDate: false),
        ),
        Padding(
          padding: const EdgeInsets.fromLTRB(16, 0, 16, 12),
          child: Align(
            alignment: Alignment.centerRight,
            child: TextButton.icon(
              onPressed: activeFilters == 0 ? null : _clearFilters,
              icon: const Icon(Icons.filter_alt_off),
              label: const Text('Clear filters'),
            ),
          ),
        ),
      ],
    );
  }

  Widget _appliedFilterChip(String label, VoidCallback onDeleted) {
    return InputChip(
      label: Text(label),
      onDeleted: onDeleted,
      visualDensity: VisualDensity.compact,
    );
  }

  String _assignmentLabel() {
    if (_assignmentFilter == 'assigned') return 'Assigned';
    if (_assignmentFilter == 'unassigned') return 'Unassigned';
    for (final person in _salesPersons) {
      if ('salesperson:${person['user_id']}' == _assignmentFilter) {
        return '${person['first_name'] ?? ''} ${person['last_name'] ?? ''}'
            .trim();
      }
    }
    return 'Salesperson';
  }

  Widget _appliedFilters() {
    final chips = <Widget>[];
    if (_term.isNotEmpty) {
      chips.add(
        _appliedFilterChip('Search: $_term', () {
          _searchDebounce?.cancel();
          _term = '';
          _search.clear();
          _updateFilters(() {});
        }),
      );
    }
    if (_marketSourceId.isNotEmpty) {
      final source = _marketSources.where(
        (item) => '${item['market_source_id']}' == _marketSourceId,
      );
      final label = source.isEmpty
          ? _marketSourceId
          : _text(source.first['name'], fallback: _marketSourceId);
      chips.add(
        _appliedFilterChip('Source: $label', () {
          _updateFilters(() => _marketSourceId = '');
        }),
      );
    }
    if (_priorityId.isNotEmpty) {
      final priority = _priorities.where(
        (item) => '${item['priority_id']}' == _priorityId,
      );
      final label = priority.isEmpty
          ? _priorityId
          : _text(priority.first['name'], fallback: _priorityId);
      chips.add(
        _appliedFilterChip('Priority: $label', () {
          _updateFilters(() => _priorityId = '');
        }),
      );
    }
    if (_fromDate.isNotEmpty) {
      chips.add(
        _appliedFilterChip('From: $_fromDate', () {
          _updateFilters(() => _fromDate = '');
        }),
      );
    }
    if (_toDate.isNotEmpty) {
      chips.add(
        _appliedFilterChip('To: $_toDate', () {
          _updateFilters(() => _toDate = '');
        }),
      );
    }
    if (widget.role == 1 && _assignmentFilter != 'all') {
      final label = _assignmentLabel();
      chips.add(
        _appliedFilterChip('Assignment: $label', () {
          _updateFilters(() => _assignmentFilter = 'all');
        }),
      );
    }
    if (chips.isEmpty) return const SizedBox.shrink();
    return Padding(
      padding: const EdgeInsets.fromLTRB(16, 0, 16, 8),
      child: Wrap(spacing: 6, runSpacing: 0, children: chips),
    );
  }

  Widget _pagination(JsonMap response) {
    final currentPage = _intValue(response['current_page']) ?? _page;
    final totalPages = _intValue(response['total_pages']) ?? 1;
    final totalCount = _intValue(response['total_count']) ?? 0;
    return Padding(
      padding: const EdgeInsets.symmetric(vertical: 14),
      child: Row(
        children: [
          Expanded(
            child: Text(
              '$totalCount leads · Page $currentPage of '
              '${totalPages == 0 ? 1 : totalPages}',
              style: Theme.of(context).textTheme.bodySmall,
            ),
          ),
          IconButton(
            tooltip: 'Previous page',
            onPressed: response['has_previous'] == true
                ? () {
                    setState(() {
                      _page = currentPage - 1;
                      _future = _load();
                    });
                  }
                : null,
            icon: const Icon(Icons.chevron_left),
          ),
          IconButton(
            tooltip: 'Next page',
            onPressed: response['has_next'] == true
                ? () {
                    setState(() {
                      _page = currentPage + 1;
                      _future = _load();
                    });
                  }
                : null,
            icon: const Icon(Icons.chevron_right),
          ),
        ],
      ),
    );
  }

  Future<void> _createLead() async {
    final created = await showDialog<bool>(
      context: context,
      builder: (_) => _LeadCreateDialog(priorities: _priorities),
    );
    if (created != true) return;
    try {
      _reload();
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          const SnackBar(content: Text('Lead created and assigned.')),
        );
      }
    } catch (error) {
      if (mounted) _showError(context, error);
    }
  }

  Future<void> _openLead(JsonMap lead, {bool openSettings = false}) async {
    final id = lead['lead_id'];
    if (id is! num) return;
    await Navigator.of(context).push(
      MaterialPageRoute<void>(
        builder: (_) => LeadDetailScreen(
          leadId: id.toInt(),
          role: widget.role,
          userId: widget.userId,
          title: _text(lead['name'], fallback: 'Lead #$id'),
          initialTab: openSettings ? 2 : 0,
          initialLead: lead,
        ),
      ),
    );
    _reload();
  }

  Future<void> _viewMessage(JsonMap lead) async {
    await showDialog<void>(
      context: context,
      builder: (context) => AlertDialog(
        title: Text('Lead message · ID ${lead['lead_id'] ?? '—'}'),
        content: SingleChildScrollView(
          child: SelectableText(
            _text(lead['message'], fallback: 'No message available.'),
          ),
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(context),
            child: const Text('Close'),
          ),
        ],
      ),
    );
  }

  Future<void> _deleteLead(JsonMap lead) async {
    final id = _intValue(lead['lead_id']);
    if (id == null || _deletingLeadIds.contains(id)) return;
    final confirmed = await showDialog<bool>(
      context: context,
      builder: (context) => AlertDialog(
        title: const Text('Delete lead?'),
        content: Text(
          'Delete ${_text(lead['name'], fallback: 'this lead')}? '
          'This cannot be undone.',
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(context, false),
            child: const Text('Cancel'),
          ),
          FilledButton(
            onPressed: () => Navigator.pop(context, true),
            child: const Text('Delete'),
          ),
        ],
      ),
    );
    if (confirmed != true) return;
    setState(() => _deletingLeadIds.add(id));
    try {
      await CrmApi.delete('/admin/leads/$id');
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(content: Text('Lead deleted successfully.')),
      );
      if (_page > 1 && _pageRecordCount <= 1) _page--;
      _reload();
    } catch (error) {
      if (mounted) _showError(context, error);
    } finally {
      if (mounted) setState(() => _deletingLeadIds.remove(id));
    }
  }

  @override
  Widget build(BuildContext context) {
    return Column(
      children: [
        Padding(
          padding: const EdgeInsets.fromLTRB(16, 0, 16, 0),
          child: Row(
            children: [
              Expanded(
                child: TextField(
                  controller: _search,
                  decoration: InputDecoration(
                    hintText: 'Name, phone, email, or company',
                    prefixIcon: const Icon(Icons.search),
                    suffixIcon: _search.text.isEmpty
                        ? null
                        : IconButton(
                            onPressed: _search.clear,
                            icon: const Icon(Icons.close),
                          ),
                  ),
                ),
              ),
              if (widget.role == 1) ...[
                const SizedBox(width: 8),
                IconButton.filled(
                  tooltip: 'Add lead',
                  onPressed: _createLead,
                  icon: const Icon(Icons.add),
                ),
              ],
            ],
          ),
        ),
        Padding(
          padding: const EdgeInsets.fromLTRB(16, 0, 16, 6),
          child: Row(
            children: [
              Text(
                'Leads',
                style: Theme.of(
                  context,
                ).textTheme.titleMedium?.copyWith(fontWeight: FontWeight.w700),
              ),
              const Spacer(),
              FutureBuilder<JsonMap>(
                future: _future,
                builder: (context, snapshot) {
                  final totalCount = _intValue(snapshot.data?['total_count']);
                  final label =
                      _searchPending ||
                          snapshot.connectionState != ConnectionState.done
                      ? 'Updating count…'
                      : snapshot.hasError || totalCount == null
                      ? 'Count unavailable'
                      : '$totalCount matching '
                            '${totalCount == 1 ? 'lead' : 'leads'}';
                  return Text(
                    label,
                    key: const ValueKey('matching-lead-count'),
                    style: Theme.of(context).textTheme.bodySmall,
                    textAlign: TextAlign.end,
                  );
                },
              ),
            ],
          ),
        ),
        _filterPanel(),
        _appliedFilters(),
        Expanded(
          child: RefreshIndicator(
            onRefresh: _refreshLeads,
            child: FutureBuilder<JsonMap>(
              future: _future,
              builder: (context, snapshot) {
                if (snapshot.connectionState != ConnectionState.done &&
                    !snapshot.hasData) {
                  return const Center(child: CircularProgressIndicator());
                }
                if (snapshot.hasError) {
                  return _ErrorPanel(
                    message: '${snapshot.error}',
                    onRetry: _reload,
                  );
                }
                final leads = _records(snapshot.data ?? {}, 'leads');
                _pageRecordCount = leads.length;
                return ListView(
                  padding: const EdgeInsets.fromLTRB(16, 2, 16, 20),
                  children: [
                    if (leads.isEmpty)
                      const _EmptyPanel(
                        icon: Icons.person_search_outlined,
                        title: 'No leads found',
                        subtitle: 'Try another search or clear the filters.',
                      ),
                    ...leads.map((lead) {
                      final leadId = _intValue(lead['lead_id']);
                      final assignedId = _intValue(
                        lead['assigned_to_salesperson_id'],
                      );
                      final assignedName = assignedId == null
                          ? 'Unassigned'
                          : _text(
                                  lead['assigned_to_name'],
                                  fallback: 'Unknown',
                                ) +
                                (lead['assigned_to_is_active'] == false
                                    ? ' (Inactive)'
                                    : '');
                      return Card(
                        clipBehavior: Clip.antiAlias,
                        child: Padding(
                          padding: const EdgeInsets.fromLTRB(8, 8, 8, 10),
                          child: Column(
                            crossAxisAlignment: CrossAxisAlignment.start,
                            children: [
                              ListTile(
                                contentPadding: const EdgeInsets.symmetric(
                                  horizontal: 8,
                                ),
                                onTap: () => _openLead(lead),
                                leading: CircleAvatar(
                                  backgroundColor: Theme.of(
                                    context,
                                  ).colorScheme.primaryContainer,
                                  child: Text(
                                    _text(
                                      lead['name'],
                                      fallback: 'L',
                                    ).substring(0, 1).toUpperCase(),
                                  ),
                                ),
                                title: Text(
                                  _text(lead['name'], fallback: 'Unnamed lead'),
                                  maxLines: 1,
                                  overflow: TextOverflow.ellipsis,
                                  style: const TextStyle(
                                    fontWeight: FontWeight.w700,
                                  ),
                                ),
                                subtitle: Text(
                                  'ID ${leadId ?? '—'}'
                                  '${_text(lead['company'], fallback: '').isEmpty ? '' : ' · ${lead['company']}'}',
                                ),
                                trailing: const Icon(Icons.chevron_right),
                              ),
                              Padding(
                                padding: const EdgeInsets.symmetric(
                                  horizontal: 12,
                                ),
                                child: Column(
                                  crossAxisAlignment: CrossAxisAlignment.start,
                                  children: [
                                    _DetailLine(
                                      icon: Icons.phone_outlined,
                                      label: 'Phone',
                                      value: lead['phone'],
                                    ),
                                    _DetailLine(
                                      icon: Icons.email_outlined,
                                      label: 'Email',
                                      value: lead['email'],
                                    ),
                                    _DetailLine(
                                      icon: Icons.location_on_outlined,
                                      label: 'Location',
                                      value: lead['location'],
                                    ),
                                    _DetailLine(
                                      icon: Icons.campaign_outlined,
                                      label: 'Source',
                                      value:
                                          lead['source'] ?? lead['source_name'],
                                    ),
                                    _DetailLine(
                                      icon: Icons.flag_outlined,
                                      label: 'Priority',
                                      value:
                                          lead['priority'] ??
                                          lead['priority_name'],
                                    ),
                                    if (widget.role == 1)
                                      _DetailLine(
                                        icon: Icons.person_outline,
                                        label: 'Assigned To',
                                        value: assignedName,
                                      ),
                                    _DetailLine(
                                      icon: Icons.calendar_today_outlined,
                                      label: 'Created',
                                      value: _formatCrmDate(
                                        lead['created_at'],
                                        lead['timestamp_metadata'],
                                        'created_at',
                                      ),
                                    ),
                                  ],
                                ),
                              ),
                              const SizedBox(height: 4),
                              Padding(
                                padding: const EdgeInsets.symmetric(
                                  horizontal: 8,
                                ),
                                child: Wrap(
                                  spacing: 4,
                                  runSpacing: 4,
                                  children: [
                                    if (widget.role == 1 ||
                                        _text(
                                          lead['message'],
                                          fallback: '',
                                        ).isNotEmpty)
                                      TextButton.icon(
                                        onPressed: () => _viewMessage(lead),
                                        icon: const Icon(
                                          Icons.message_outlined,
                                          size: 18,
                                        ),
                                        label: const Text('View message'),
                                      )
                                    else
                                      const Padding(
                                        padding: EdgeInsets.symmetric(
                                          horizontal: 12,
                                          vertical: 8,
                                        ),
                                        child: Text('No message available'),
                                      ),
                                    TextButton.icon(
                                      onPressed: () =>
                                          _openLead(lead, openSettings: true),
                                      icon: const Icon(
                                        Icons.edit_outlined,
                                        size: 18,
                                      ),
                                      label: const Text('Edit'),
                                    ),
                                    if (widget.role == 1)
                                      TextButton.icon(
                                        onPressed:
                                            leadId == null ||
                                                _deletingLeadIds.contains(
                                                  leadId,
                                                )
                                            ? null
                                            : () => _deleteLead(lead),
                                        icon: _deletingLeadIds.contains(leadId)
                                            ? const SizedBox(
                                                width: 18,
                                                height: 18,
                                                child:
                                                    CircularProgressIndicator(
                                                      strokeWidth: 2,
                                                    ),
                                              )
                                            : const Icon(
                                                Icons.delete_outline,
                                                size: 18,
                                              ),
                                        label: const Text('Delete'),
                                      ),
                                  ],
                                ),
                              ),
                            ],
                          ),
                        ),
                      );
                    }),
                    _pagination(snapshot.data ?? {}),
                  ],
                );
              },
            ),
          ),
        ),
      ],
    );
  }
}

class _LeadCreateDialog extends StatefulWidget {
  const _LeadCreateDialog({required this.priorities});

  final List<JsonMap> priorities;

  @override
  State<_LeadCreateDialog> createState() => _LeadCreateDialogState();
}

class _LeadCreateDialogState extends State<_LeadCreateDialog> {
  final _formKey = GlobalKey<FormState>();
  final _name = TextEditingController();
  final _company = TextEditingController();
  final _phone = TextEditingController();
  final _email = TextEditingController();
  final _location = TextEditingController();
  final _message = TextEditingController();
  int? _priorityId;
  bool _saving = false;
  String? _error;

  static final _leadNamePattern = RegExp(
    r'^\p{L}+(?: +\p{L}+)*$',
    unicode: true,
  );
  static final _emailPattern = RegExp(r'^[^@\s]+@[^@\s]+\.[^@\s]+$');

  @override
  void dispose() {
    _name.dispose();
    _company.dispose();
    _phone.dispose();
    _email.dispose();
    _location.dispose();
    _message.dispose();
    super.dispose();
  }

  String? _optionalEmailError(String? value) {
    final email = value?.trim() ?? '';
    if (email.isNotEmpty && !_emailPattern.hasMatch(email)) {
      return 'Please enter a valid email address.';
    }
    return null;
  }

  Future<void> _submit() async {
    if (!_formKey.currentState!.validate() || _saving) return;
    setState(() {
      _saving = true;
      _error = null;
    });
    try {
      await CrmApi.post(
        '/admin/leads',
        body: {
          'name': _name.text.trim(),
          'company': _company.text.trim().isEmpty ? null : _company.text.trim(),
          'email': _email.text.trim().isEmpty ? null : _email.text.trim(),
          'phone': _phone.text.trim().isEmpty ? null : _phone.text.trim(),
          'message': _message.text.trim().isEmpty ? null : _message.text.trim(),
          'location': _location.text.trim().isEmpty
              ? null
              : _location.text.trim(),
          'priority_id': _priorityId,
        },
      );
      if (mounted) Navigator.pop(context, true);
    } catch (error) {
      if (mounted) {
        setState(() {
          _error = '$error';
          _saving = false;
        });
      }
    }
  }

  @override
  Widget build(BuildContext context) {
    return PopScope(
      canPop: !_saving,
      child: AlertDialog(
        title: const Text('Add a lead'),
        content: SizedBox(
          width: 440,
          child: SingleChildScrollView(
            child: Form(
              key: _formKey,
              child: Column(
                mainAxisSize: MainAxisSize.min,
                children: [
                  TextFormField(
                    controller: _name,
                    textCapitalization: TextCapitalization.words,
                    maxLength: 200,
                    decoration: const InputDecoration(labelText: 'Name *'),
                    validator: (value) {
                      final name = value?.trim() ?? '';
                      if (name.isEmpty) return 'Lead name is required.';
                      if (!_leadNamePattern.hasMatch(name)) {
                        return 'Please enter a valid lead name using letters only.';
                      }
                      return null;
                    },
                  ),
                  TextFormField(
                    controller: _company,
                    maxLength: 255,
                    decoration: const InputDecoration(labelText: 'Company'),
                  ),
                  TextFormField(
                    controller: _email,
                    keyboardType: TextInputType.emailAddress,
                    maxLength: 320,
                    decoration: const InputDecoration(labelText: 'Email'),
                    validator: _optionalEmailError,
                  ),
                  TextFormField(
                    controller: _phone,
                    keyboardType: TextInputType.phone,
                    maxLength: 100,
                    decoration: const InputDecoration(
                      labelText: 'Phone',
                      helperText: 'Use an international phone number.',
                    ),
                  ),
                  DropdownButtonFormField<int>(
                    initialValue: _priorityId,
                    decoration: const InputDecoration(labelText: 'Priority'),
                    items: [
                      const DropdownMenuItem<int>(
                        value: null,
                        child: Text('No priority'),
                      ),
                      ...widget.priorities.map((priority) {
                        final id = _intValue(priority['priority_id']);
                        return DropdownMenuItem<int>(
                          value: id,
                          child: Text(
                            _text(priority['name'], fallback: 'Priority'),
                          ),
                        );
                      }),
                    ],
                    onChanged: _saving
                        ? null
                        : (value) => setState(() => _priorityId = value),
                  ),
                  TextFormField(
                    controller: _location,
                    maxLength: 255,
                    decoration: const InputDecoration(labelText: 'Location'),
                  ),
                  TextFormField(
                    controller: _message,
                    maxLength: 10000,
                    minLines: 3,
                    maxLines: 5,
                    decoration: const InputDecoration(labelText: 'Message'),
                  ),
                  const Align(
                    alignment: Alignment.centerLeft,
                    child: Padding(
                      padding: EdgeInsets.only(top: 8),
                      child: Text(
                        'Source: Manual Lead imports',
                        style: TextStyle(fontWeight: FontWeight.w600),
                      ),
                    ),
                  ),
                  if (_error != null)
                    Padding(
                      padding: const EdgeInsets.only(top: 12),
                      child: Text(
                        _error!,
                        style: TextStyle(
                          color: Theme.of(context).colorScheme.error,
                        ),
                      ),
                    ),
                ],
              ),
            ),
          ),
        ),
        actions: [
          TextButton(
            onPressed: _saving ? null : () => Navigator.pop(context, false),
            child: const Text('Cancel'),
          ),
          FilledButton(
            onPressed: _saving ? null : _submit,
            child: Text(_saving ? 'Saving…' : 'Save lead'),
          ),
        ],
      ),
    );
  }
}

class LeadDetailScreen extends StatefulWidget {
  const LeadDetailScreen({
    required this.leadId,
    required this.role,
    this.userId = 0,
    required this.title,
    this.initialTab = 0,
    this.initialLead,
    super.key,
  });

  final int leadId;
  final int role;
  final int userId;
  final String title;
  final int initialTab;
  final JsonMap? initialLead;

  @override
  State<LeadDetailScreen> createState() => _LeadDetailScreenState();
}

class _LeadDetailScreenState extends State<LeadDetailScreen>
    with WidgetsBindingObserver {
  late Future<JsonMap> _future;
  late Future<JsonMap> _optionsFuture;
  final _callSessionClient = const CallSessionClient();
  late final CallSessionManager _callSessions = CallSessionManager(
    store: SecureCallSessionStore(),
    platform: _callSessionClient,
  );
  late final RecordingAssociationManager _recordingAssociations =
      RecordingAssociationManager(
        store: SecureRecordingAssociationStore(),
        scanner: const RecordingAccessClient(),
        folderSelection: SecureRecordingFolderSelection(),
      );
  late final CallRecordingApi _callRecordingApi = const CallRecordingApi();
  late final RecordingUploadManager _recordingUploads = RecordingUploadManager(
    associations: _recordingAssociations,
    folderSelection: _recordingAssociations.folderSelection,
    transferClient: _callRecordingApi.transferClient,
    backend: const ApiCallRecordingBackend(),
  );
  final List<JsonMap> _remoteCallRecordings = [];
  final Set<String> _downloadingRecordings = {};
  final Map<String, RecordingUploadProgress> _downloadProgress = {};
  String? _remoteRecordingError;
  bool _loadingRemoteRecordings = false;
  String? _editedMessage;
  String? _callSessionError;
  String? _recordingError;
  Timer? _recordingRetryTimer;
  int _recordingRetryCount = 0;
  bool _savingFollowup = false;
  bool _startingCall = false;

  String get _base => widget.role == 1
      ? '/admin/leads/${widget.leadId}'
      : '/staff/sales-person/leads/${widget.leadId}';
  String get _optionsPath => widget.role == 1
      ? '/admin/lead-options'
      : '/staff/sales-person/lead-options';

  @override
  void initState() {
    super.initState();
    _future = _load();
    _optionsFuture = _loadOptions();
    _callSessions.addListener(_onCallSessionsChanged);
    _recordingAssociations.addListener(_onRecordingAssociationsChanged);
    _recordingUploads.addListener(_onRecordingUploadsChanged);
    WidgetsBinding.instance.addObserver(this);
    if (widget.role == 3 && defaultTargetPlatform == TargetPlatform.android) {
      unawaited(_initializeCallSessions());
    } else if (widget.role == 1) {
      unawaited(_loadRemoteCallRecordings());
    }
  }

  @override
  void dispose() {
    WidgetsBinding.instance.removeObserver(this);
    _recordingRetryTimer?.cancel();
    _recordingUploads
      ..removeListener(_onRecordingUploadsChanged)
      ..dispose();
    _callSessions
      ..removeListener(_onCallSessionsChanged)
      ..dispose();
    _recordingAssociations
      ..removeListener(_onRecordingAssociationsChanged)
      ..dispose();
    super.dispose();
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    if (state == AppLifecycleState.resumed &&
        widget.role == 3 &&
        defaultTargetPlatform == TargetPlatform.android) {
      unawaited(_reconcileCallSessions());
    } else if (state != AppLifecycleState.resumed) {
      _recordingRetryTimer?.cancel();
      _recordingRetryTimer = null;
    }
  }

  void _onCallSessionsChanged() {
    if (mounted) setState(() {});
  }

  void _onRecordingAssociationsChanged() {
    if (mounted) setState(() {});
  }

  void _onRecordingUploadsChanged() {
    if (mounted) setState(() {});
  }

  Future<void> _loadRemoteCallRecordings() async {
    if (mounted) setState(() => _loadingRemoteRecordings = true);
    try {
      final recordings = await _callRecordingApi.listForLead(widget.leadId);
      if (!mounted) return;
      setState(() {
        _remoteCallRecordings
          ..clear()
          ..addAll(recordings);
        _remoteRecordingError = null;
      });
    } catch (error) {
      if (mounted) setState(() => _remoteRecordingError = '$error');
    } finally {
      if (mounted) setState(() => _loadingRemoteRecordings = false);
    }
  }

  Future<void> _uploadEligibleRecordings() async {
    try {
      await _recordingUploads.uploadEligible(_callSessions.sessions);
      if (mounted) await _loadRemoteCallRecordings();
    } catch (error) {
      if (mounted) setState(() => _recordingError = '$error');
    }
  }

  void _startRecordingUpload(String recordingId) {
    unawaited(() async {
      try {
        await _recordingUploads.uploadConfirmed(
          recordingId,
          _callSessions.sessions,
        );
        if (mounted) await _loadRemoteCallRecordings();
      } catch (error) {
        if (mounted) setState(() => _recordingError = '$error');
      }
    }());
  }

  void _retryRecordingUpload(String recordingId) {
    unawaited(() async {
      try {
        await _recordingUploads.retryUpload(
          recordingId,
          _callSessions.sessions,
        );
        if (mounted) await _loadRemoteCallRecordings();
      } catch (error) {
        if (mounted) setState(() => _recordingError = '$error');
      }
    }());
  }

  Future<void> _downloadCallRecording(JsonMap recording) async {
    final id = recording['recording_id'];
    if (id is! String || !_downloadingRecordings.add(id)) return;
    setState(() {
      _downloadProgress[id] = const RecordingUploadProgress(
        sentBytes: 0,
        totalBytes: 0,
      );
    });
    try {
      final result = await _callRecordingApi.downloadAndSave(
        recording,
        onProgress: (receivedBytes, totalBytes) {
          if (!mounted) return;
          setState(() {
            _downloadProgress[id] = RecordingUploadProgress(
              sentBytes: receivedBytes,
              totalBytes: totalBytes ?? 0,
            );
          });
        },
      );
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(
          content: Text(
            result['saved'] == true
                ? 'Recording saved to the selected location.'
                : 'Recording download cancelled.',
          ),
        ),
      );
    } catch (error) {
      if (mounted) _showError(context, error);
    } finally {
      _downloadingRecordings.remove(id);
      _downloadProgress.remove(id);
      if (mounted) setState(() {});
    }
  }

  Future<void> _initializeCallSessions() async {
    try {
      await _callSessions.initialize();
      await _callSessions.onAppResumed();
      await _recordingAssociations.initialize();
      await _recordingUploads.initialize();
      await _loadRemoteCallRecordings();
      await _refreshRecordingAssociations(scheduleRetries: true);
    } catch (error) {
      if (mounted) setState(() => _callSessionError = '$error');
    }
  }

  Future<void> _reconcileCallSessions() async {
    try {
      await _callSessions.onAppResumed();
      await _refreshRecordingAssociations(scheduleRetries: true);
    } catch (error) {
      if (mounted) setState(() => _callSessionError = '$error');
    }
  }

  Future<RecordingScanSummary?> _refreshRecordingAssociations({
    bool scheduleRetries = false,
  }) async {
    try {
      final result = await _recordingAssociations.scanAndMatch(
        sessions: _callSessions.sessions,
      );
      if (mounted) {
        setState(() => _recordingError = null);
      }
      if (scheduleRetries && result.shouldRetry) {
        _startRecordingRetries();
      }
      unawaited(_uploadEligibleRecordings());
      return result;
    } catch (error) {
      if (mounted) setState(() => _recordingError = '$error');
      return null;
    }
  }

  void _startRecordingRetries() {
    _recordingRetryTimer?.cancel();
    _recordingRetryCount = 0;
    _scheduleRecordingRetry();
  }

  void _scheduleRecordingRetry() {
    if (_recordingRetryCount >= 8) return;
    _recordingRetryTimer = Timer(const Duration(seconds: 15), () async {
      if (!mounted ||
          WidgetsBinding.instance.lifecycleState != AppLifecycleState.resumed) {
        _recordingRetryTimer = null;
        return;
      }
      _recordingRetryCount++;
      final result = await _refreshRecordingAssociations();
      if (result?.shouldRetry == true) {
        _scheduleRecordingRetry();
      } else {
        _recordingRetryTimer = null;
      }
    });
  }

  Future<void> _openRecordingAccessDiagnostic() async {
    await Navigator.of(context).push(
      MaterialPageRoute<void>(
        builder: (_) => RecordingAccessDiagnosticScreen(
          folderSetup: RecordingFolderSetup(
            roleId: widget.role,
            userId: widget.userId,
          ),
        ),
      ),
    );
    if (mounted) {
      await _refreshRecordingAssociations(scheduleRetries: true);
    }
  }

  Future<void> _startLeadCall(JsonMap lead) async {
    if (_startingCall) return;
    final phone = normalizeDialablePhoneNumber(lead['phone']);
    if (phone == null) {
      _showError(context, 'This lead does not have a valid phone number.');
      return;
    }
    setState(() => _startingCall = true);
    try {
      final session = await _callSessions.startCall(
        leadId: widget.leadId,
        phoneNumber: phone,
      );
      if (!mounted) return;
      final message = session.callStatePermissionGranted
          ? 'Dialer opened. Place the call manually; call-state tracking is best-effort.'
          : 'Dialer opened. ${session.stateNote ?? 'Call-state tracking is unavailable, so the session may remain unknown.'}';
      ScaffoldMessenger.of(
        context,
      ).showSnackBar(SnackBar(content: Text(message)));
    } catch (error) {
      if (mounted) _showError(context, error);
    } finally {
      if (mounted) setState(() => _startingCall = false);
    }
  }

  Future<JsonMap> _load() => CrmApi.get('$_base/details');

  Future<JsonMap> _loadOptions() async {
    try {
      return await CrmApi.get(_optionsPath);
    } catch (error) {
      return {'_options_error': '$error'};
    }
  }

  Future<void> _retryOptions() async {
    setState(() {
      _optionsFuture = _loadOptions();
    });
  }

  Future<void> _refresh() async {
    final next = _load();
    setState(() {
      _future = next;
    });
    await next;
  }

  Future<void> _saveLead(JsonMap lead, JsonMap changes) async {
    final payload = Map<String, dynamic>.from(changes);
    final salespersonId = _intValue(payload.remove('salesperson_id'));
    final currentSalespersonId = _intValue(lead['assigned_to_salesperson_id']);
    final path = widget.role == 1 ? _base : '$_base/details';
    await CrmApi.patch(path, body: payload);
    if (widget.role == 1 && payload.containsKey('message')) {
      setState(() {
        _editedMessage = payload['message'] as String?;
      });
    }
    if (widget.role == 1 && salespersonId != currentSalespersonId) {
      if (salespersonId == null) {
        throw const ApiException(
          'Lead information was saved, but reassignment requires an active Sales Person.',
        );
      }
      try {
        await CrmApi.patch(
          '/admin/leads/${widget.leadId}/assignment',
          body: {'salesperson_id': salespersonId},
        );
      } catch (error) {
        throw ApiException(
          'Lead information was saved, but salesperson reassignment failed: '
          '$error',
          cause: error,
        );
      }
    }
  }

  Future<void> _addFollowup() async {
    if (_savingFollowup) return;
    final result = await showDialog<JsonMap>(
      context: context,
      builder: (_) => const _FollowupDialog(),
    );
    if (result == null) return;
    final path = widget.role == 1
        ? '/admin/leads/${widget.leadId}/follow-ups'
        : '/staff/sales-person/leads/${widget.leadId}/follow-ups';
    setState(() => _savingFollowup = true);
    try {
      await CrmApi.post(path, body: result);
      await _refresh();
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          const SnackBar(content: Text('Follow-up saved successfully.')),
        );
      }
    } catch (error) {
      if (mounted) _showError(context, error);
    } finally {
      if (mounted) setState(() => _savingFollowup = false);
    }
  }

  Future<void> _editFollowup(JsonMap followup) async {
    if (_savingFollowup) return;
    final id = _intValue(followup['follow_id']);
    if (id == null) return;
    final result = await showDialog<JsonMap>(
      context: context,
      builder: (_) => _FollowupDialog(followup: followup),
    );
    if (result == null) return;
    final path = widget.role == 1
        ? '/admin/leads/${widget.leadId}/follow-ups/$id'
        : '/staff/sales-person/leads/${widget.leadId}/follow-ups/$id';
    setState(() => _savingFollowup = true);
    try {
      await CrmApi.patch(path, body: result);
      await _refresh();
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          const SnackBar(content: Text('Follow-up updated successfully.')),
        );
      }
    } catch (error) {
      if (mounted) _showError(context, error);
    } finally {
      if (mounted) setState(() => _savingFollowup = false);
    }
  }

  Future<void> _setFollowupCompleted(JsonMap followup, bool completed) async {
    if (_savingFollowup) return;
    final id = _intValue(followup['follow_id']);
    if (id == null) return;
    final path = widget.role == 1
        ? '/admin/leads/${widget.leadId}/follow-ups/$id'
        : '/staff/sales-person/leads/${widget.leadId}/follow-ups/$id';
    setState(() => _savingFollowup = true);
    try {
      await CrmApi.patch(path, body: {'completed': completed});
      await _refresh();
    } catch (error) {
      if (mounted) _showError(context, error);
    } finally {
      if (mounted) setState(() => _savingFollowup = false);
    }
  }

  Future<void> _editScoringInputs() async {
    final result = await showDialog<JsonMap>(
      context: context,
      builder: (_) => const _ScoringInputsDialog(),
    );
    if (result == null) return;
    final path = widget.role == 1
        ? '/admin/leads/${widget.leadId}/scoring-inputs'
        : '/staff/sales-person/leads/${widget.leadId}/scoring-inputs';
    try {
      await CrmApi.put(path, body: result);
      await _refresh();
    } catch (error) {
      if (mounted) _showError(context, error);
    }
  }

  @override
  Widget build(BuildContext context) {
    final canEdit = widget.role == 1 || widget.role == 3;
    final initialTab = widget.initialTab < 0
        ? 0
        : widget.initialTab > 2
        ? 2
        : widget.initialTab;
    return DefaultTabController(
      length: 3,
      initialIndex: initialTab,
      child: Builder(
        builder: (context) {
          final controller = DefaultTabController.of(context);
          return Scaffold(
            appBar: AppBar(
              title: FutureBuilder<JsonMap>(
                future: _future,
                builder: (context, snapshot) {
                  final rawLead = snapshot.data?['lead'];
                  final lead = rawLead is Map
                      ? rawLead.map((key, value) => MapEntry('$key', value))
                      : widget.initialLead ?? <String, dynamic>{};
                  final dialablePhone = normalizeDialablePhoneNumber(
                    lead['phone'],
                  );
                  final canShowCallAction =
                      widget.role == 3 &&
                      defaultTargetPlatform == TargetPlatform.android;
                  return Row(
                    children: [
                      Expanded(
                        child: Text(
                          widget.title,
                          maxLines: 1,
                          overflow: TextOverflow.ellipsis,
                        ),
                      ),
                      if (canShowCallAction)
                        IconButton(
                          tooltip: dialablePhone == null
                              ? 'Phone number unavailable or invalid'
                              : 'Call lead',
                          onPressed: _startingCall || dialablePhone == null
                              ? null
                              : () => _startLeadCall(lead),
                          icon: _startingCall
                              ? const SizedBox(
                                  width: 20,
                                  height: 20,
                                  child: CircularProgressIndicator(
                                    strokeWidth: 2,
                                  ),
                                )
                              : const Icon(Icons.call_outlined),
                        ),
                    ],
                  );
                },
              ),
              actions: [
                IconButton(
                  tooltip: 'Refresh lead',
                  onPressed: _refresh,
                  icon: const Icon(Icons.refresh),
                ),
              ],
              bottom: TabBar(
                controller: controller,
                tabs: const [
                  Tab(text: 'Summary'),
                  Tab(text: 'Follow-ups'),
                  Tab(text: 'Settings'),
                ],
              ),
            ),
            body: FutureBuilder<JsonMap>(
              future: _future,
              builder: (context, snapshot) {
                if (snapshot.connectionState != ConnectionState.done) {
                  return const Center(child: CircularProgressIndicator());
                }
                if (snapshot.hasError) {
                  return _ErrorPanel(
                    message: '${snapshot.error}',
                    onRetry: () {
                      setState(() {
                        _future = _load();
                      });
                    },
                  );
                }
                final response = snapshot.data ?? {};
                final leadValue = response['lead'];
                if (leadValue is! Map) {
                  return _ErrorPanel(
                    message: 'The server returned an invalid lead record.',
                    onRetry: () {
                      setState(() {
                        _future = _load();
                      });
                    },
                  );
                }
                final lead = leadValue.map(
                  (key, value) => MapEntry('$key', value),
                );
                if (widget.role == 1) {
                  lead['message'] =
                      _editedMessage ??
                      widget.initialLead?['message'] ??
                      lead['message'];
                }
                final followups = _records({
                  'items': response['followups'],
                }, 'items');
                return TabBarView(
                  controller: controller,
                  children: [
                    _summaryTab(lead, canEdit),
                    _followupsTab(followups, canEdit, lead),
                    FutureBuilder<JsonMap>(
                      future: _optionsFuture,
                      builder: (context, optionsSnapshot) {
                        final options = optionsSnapshot.data ?? const {};
                        return _LeadSettingsForm(
                          key: ValueKey(
                            '${widget.leadId}:${lead['updated_at'] ?? ''}',
                          ),
                          lead: lead,
                          role: widget.role,
                          options: options,
                          optionsError: options['_options_error']?.toString(),
                          onRetryOptions: _retryOptions,
                          onSave: (changes) => _saveLead(lead, changes),
                          onSaved: () {
                            unawaited(_refresh());
                          },
                        );
                      },
                    ),
                  ],
                );
              },
            ),
          );
        },
      ),
    );
  }

  Widget _summaryTab(JsonMap lead, bool canEdit) {
    final metadata = lead['timestamp_metadata'];
    return RefreshIndicator(
      onRefresh: _refresh,
      child: ListView(
        physics: const AlwaysScrollableScrollPhysics(),
        padding: const EdgeInsets.all(16),
        children: [
          Card(
            child: Padding(
              padding: const EdgeInsets.all(18),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(
                    _text(lead['name'], fallback: widget.title),
                    style: Theme.of(context).textTheme.titleLarge?.copyWith(
                      fontWeight: FontWeight.w700,
                    ),
                  ),
                  const SizedBox(height: 10),
                  _DetailLine(
                    icon: Icons.business_outlined,
                    label: 'Company',
                    value: lead['company'],
                  ),
                  _DetailLine(
                    icon: Icons.email_outlined,
                    label: 'Email',
                    value: lead['email'],
                  ),
                  _DetailLine(
                    icon: Icons.phone_outlined,
                    label: 'Phone',
                    value: lead['phone'],
                  ),
                  _DetailLine(
                    icon: Icons.campaign_outlined,
                    label: 'Source',
                    value: lead['source'],
                  ),
                  _DetailLine(
                    icon: Icons.location_on_outlined,
                    label: 'Location',
                    value: lead['location'],
                  ),
                  _DetailLine(
                    icon: Icons.flag_outlined,
                    label: 'Priority',
                    value: lead['priority'],
                  ),
                  if (widget.role == 1)
                    _DetailLine(
                      icon: Icons.person_outline,
                      label: 'Assigned To',
                      value: lead['assigned_to_name'],
                    ),
                  _DetailLine(
                    icon: Icons.calendar_today_outlined,
                    label: 'Created At',
                    value: _formatCrmDate(
                      lead['created_at'],
                      metadata,
                      'created_at',
                    ),
                  ),
                  _DetailLine(
                    icon: Icons.update_outlined,
                    label: 'Updated At',
                    value: _formatCrmDate(
                      lead['updated_at'],
                      metadata,
                      'updated_at',
                    ),
                  ),
                  _DetailLine(
                    icon: Icons.insights_outlined,
                    label: 'AI Lead Score',
                    value: lead['ai_lead_score'] == null
                        ? null
                        : '${lead['ai_lead_score']}/100',
                  ),
                  _DetailLine(
                    icon: Icons.category_outlined,
                    label: 'Classification',
                    value: lead['ai_lead_classification'],
                  ),
                  if (widget.role == 3)
                    Padding(
                      padding: const EdgeInsets.only(top: 14),
                      child: OutlinedButton.icon(
                        onPressed: () => Navigator.of(context).push(
                          MaterialPageRoute<void>(
                            builder: (_) => WhatsAppLeadScreen(
                              leadId: widget.leadId,
                              leadName: widget.title,
                            ),
                          ),
                        ),
                        icon: const Icon(Icons.chat_outlined),
                        label: const Text('WhatsApp conversation'),
                      ),
                    ),
                  if (canEdit)
                    Padding(
                      padding: const EdgeInsets.only(top: 8),
                      child: OutlinedButton.icon(
                        onPressed: _editScoringInputs,
                        icon: const Icon(Icons.insights_outlined),
                        label: const Text('Update scoring inputs'),
                      ),
                    ),
                ],
              ),
            ),
          ),
        ],
      ),
    );
  }

  Widget _followupsTab(List<JsonMap> followups, bool canEdit, JsonMap lead) {
    final phone = normalizeDialablePhoneNumber(lead['phone']);
    final canCall =
        widget.role == 3 &&
        defaultTargetPlatform == TargetPlatform.android &&
        phone != null;
    return RefreshIndicator(
      onRefresh: _refresh,
      child: ListView(
        physics: const AlwaysScrollableScrollPhysics(),
        padding: const EdgeInsets.all(16),
        children: [
          Row(
            children: [
              Expanded(
                child: Text(
                  'Follow-ups',
                  style: Theme.of(context).textTheme.titleMedium?.copyWith(
                    fontWeight: FontWeight.w700,
                  ),
                ),
              ),
              if (canEdit)
                FilledButton.tonalIcon(
                  onPressed: _savingFollowup ? null : _addFollowup,
                  icon: const Icon(Icons.add, size: 18),
                  label: const Text('Add Follow-up'),
                ),
            ],
          ),
          if (widget.role == 3)
            SizedBox(
              width: double.infinity,
              child: OutlinedButton.icon(
                onPressed: canCall && !_startingCall
                    ? () => _startLeadCall(lead)
                    : null,
                icon: _startingCall
                    ? const SizedBox(
                        width: 16,
                        height: 16,
                        child: CircularProgressIndicator(strokeWidth: 2),
                      )
                    : const Icon(Icons.call_outlined),
                label: const Text('Call Lead'),
              ),
            ),
          if (widget.role == 3 && canCall)
            Padding(
              padding: const EdgeInsets.only(top: 4),
              child: Text(
                'Android may ask for Phone permission for best-effort call-state '
                'tracking. It does not read call history or audio, and the '
                'dialer can still open if you decline.',
                style: Theme.of(context).textTheme.bodySmall,
              ),
            ),
          const SizedBox(height: 8),
          if (_callSessionError != null || _callSessions.error != null)
            _ErrorPanel(
              message:
                  _callSessionError ??
                  _callSessions.error ??
                  'Call tracking failed.',
              onRetry: _reconcileCallSessions,
            ),
          _callSessionsSection(),
          if (widget.role == 3) _recordingAssociationsSection(),
          if (widget.role == 1) _adminRecordingSection(),
          if (followups.isEmpty)
            const _EmptyPanel(
              icon: Icons.event_note_outlined,
              title: 'No follow-ups',
              subtitle: 'Plan the next conversation with this lead.',
            ),
          ...followups.map((item) {
            final completed = item['completed'] == true;
            return Card(
              child: Padding(
                padding: const EdgeInsets.symmetric(vertical: 8),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    ListTile(
                      leading: const Icon(Icons.event_available_outlined),
                      title: Text(_text(item['title'], fallback: 'Follow-up')),
                      subtitle: Text(
                        '${_formatCrmDate(item['scheduled_at'], item['timestamp_metadata'], 'scheduled_at')} · ${_text(item['status'])}',
                      ),
                      trailing: canEdit
                          ? IconButton(
                              tooltip: 'Edit follow-up',
                              onPressed: _savingFollowup
                                  ? null
                                  : () => _editFollowup(item),
                              icon: const Icon(Icons.edit_outlined),
                            )
                          : null,
                    ),
                    Padding(
                      padding: const EdgeInsets.fromLTRB(16, 0, 16, 8),
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          _DetailLine(
                            icon: Icons.notes_outlined,
                            label: 'Points to Discuss',
                            value: item['points_to_discuss'],
                          ),
                          _DetailLine(
                            icon: Icons.summarize_outlined,
                            label: 'Summary of Discussion',
                            value: item['summary_of_discussion'],
                          ),
                          if (canEdit)
                            CheckboxListTile(
                              contentPadding: EdgeInsets.zero,
                              value: completed,
                              title: const Text('Completed'),
                              controlAffinity: ListTileControlAffinity.leading,
                              onChanged: _savingFollowup
                                  ? null
                                  : (value) => _setFollowupCompleted(
                                      item,
                                      value ?? false,
                                    ),
                            ),
                        ],
                      ),
                    ),
                  ],
                ),
              ),
            );
          }),
        ],
      ),
    );
  }

  Widget _callSessionsSection() {
    final sessions = _callSessions.sessions
        .where((session) => session.leadId == widget.leadId)
        .toList();
    if (sessions.isEmpty) return const SizedBox.shrink();
    return Card(
      child: Padding(
        padding: const EdgeInsets.symmetric(vertical: 8),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            const Padding(
              padding: EdgeInsets.symmetric(horizontal: 16, vertical: 8),
              child: Text(
                'Call sessions',
                style: TextStyle(fontWeight: FontWeight.w700),
              ),
            ),
            ...sessions.map(
              (session) => ListTile(
                leading: const Icon(Icons.call_outlined),
                title: Text(
                  '${session.status.name[0].toUpperCase()}'
                  '${session.status.name.substring(1)}',
                ),
                subtitle: Text(
                  [
                    '${session.phoneNumber} · '
                        '${DateFormat('EEE d MMM, h:mm a').format(session.initiatedAt.toLocal())}',
                    if (session.endedAt != null)
                      'Ended ${DateFormat('EEE d MMM, h:mm a').format(session.endedAt!.toLocal())}',
                    if (session.callState != 'unknown')
                      'Device state: ${session.callState}',
                    if (session.stateNote != null) session.stateNote!,
                  ].join('\n'),
                ),
                isThreeLine:
                    session.stateNote != null ||
                    session.endedAt != null ||
                    session.callState != 'unknown',
              ),
            ),
          ],
        ),
      ),
    );
  }

  Widget _recordingAssociationsSection() {
    final uploadedRecordingIds = _remoteCallRecordings
        .map((item) => item['recording_id'])
        .whereType<String>()
        .toSet();
    final associations =
        _recordingAssociations.associations.where((item) {
          if (item.uploadStatus == RecordingUploadStatus.uploaded &&
              item.remoteRecordingId != null &&
              uploadedRecordingIds.contains(item.remoteRecordingId)) {
            return false;
          }
          final previouslyMatched =
              item.status == RecordingAssociationStatus.unavailable &&
              item.statusBeforeUnavailable ==
                  RecordingAssociationStatus.matched;
          final belongsToLead =
              item.associatedLeadId == widget.leadId &&
              (item.status == RecordingAssociationStatus.matched ||
                  previouslyMatched);
          final needsReview =
              item.status == RecordingAssociationStatus.pendingConfirmation ||
              item.status == RecordingAssociationStatus.unmatched ||
              item.status == RecordingAssociationStatus.duplicate ||
              item.status == RecordingAssociationStatus.unavailable;
          return belongsToLead ||
              (needsReview && item.associatedLeadId == null);
        }).toList()..sort((left, right) {
          final leftTime = left.recording.lastModifiedMs ?? left.firstSeenAtMs;
          final rightTime =
              right.recording.lastModifiedMs ?? right.firstSeenAtMs;
          return rightTime.compareTo(leftTime);
        });

    return Card(
      child: Padding(
        padding: const EdgeInsets.symmetric(vertical: 8),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            ListTile(
              leading: const Icon(Icons.audio_file_outlined),
              title: const Text(
                'Call Recording',
                style: TextStyle(fontWeight: FontWeight.w700),
              ),
              subtitle: Text(
                _recordingAssociations.folderStatus ??
                    'Recording folder access has not been checked.',
              ),
              trailing: IconButton(
                tooltip: 'Refresh recordings',
                onPressed: _recordingAssociations.isScanning
                    ? null
                    : () =>
                          _refreshRecordingAssociations(scheduleRetries: true),
                icon: _recordingAssociations.isScanning
                    ? const SizedBox(
                        width: 20,
                        height: 20,
                        child: CircularProgressIndicator(strokeWidth: 2),
                      )
                    : const Icon(Icons.refresh),
              ),
            ),
            if (_recordingError != null ||
                _recordingAssociations.error != null ||
                _recordingUploads.error != null)
              Padding(
                padding: const EdgeInsets.symmetric(horizontal: 16),
                child: Text(
                  _recordingError ??
                      _recordingAssociations.error ??
                      _recordingUploads.error ??
                      'Recording scan failed.',
                  style: TextStyle(color: Theme.of(context).colorScheme.error),
                ),
              ),
            if (_remoteRecordingError != null)
              Padding(
                padding: const EdgeInsets.symmetric(horizontal: 16),
                child: Text(
                  _remoteRecordingError!,
                  style: TextStyle(color: Theme.of(context).colorScheme.error),
                ),
              ),
            if (_loadingRemoteRecordings && _remoteCallRecordings.isEmpty)
              const LinearProgressIndicator(),
            if (_recordingAssociations.folderAccessible != true)
              Padding(
                padding: const EdgeInsets.fromLTRB(16, 0, 16, 8),
                child: OutlinedButton.icon(
                  onPressed: _openRecordingAccessDiagnostic,
                  icon: const Icon(Icons.folder_open_outlined),
                  label: const Text('Select recording folder'),
                ),
              ),
            if (associations.isEmpty && _remoteCallRecordings.isEmpty)
              const Padding(
                padding: EdgeInsets.fromLTRB(16, 0, 16, 12),
                child: Text(
                  'No recordings are associated with this lead yet. '
                  'Detection runs while the app is open; use refresh to scan.',
                ),
              ),
            ..._remoteCallRecordings.map(_uploadedRecordingTile),
            ...associations.map(_recordingAssociationTile),
          ],
        ),
      ),
    );
  }

  Widget _adminRecordingSection() {
    return Card(
      child: Padding(
        padding: const EdgeInsets.symmetric(vertical: 8),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            const ListTile(
              leading: Icon(Icons.audio_file_outlined),
              title: Text(
                'Call Recording',
                style: TextStyle(fontWeight: FontWeight.w700),
              ),
            ),
            if (_remoteRecordingError != null)
              Padding(
                padding: const EdgeInsets.symmetric(horizontal: 16),
                child: Text(
                  _remoteRecordingError!,
                  style: TextStyle(color: Theme.of(context).colorScheme.error),
                ),
              ),
            if (_loadingRemoteRecordings && _remoteCallRecordings.isEmpty)
              const LinearProgressIndicator(),
            if (_remoteCallRecordings.isEmpty &&
                !_loadingRemoteRecordings &&
                _remoteRecordingError == null)
              const Padding(
                padding: EdgeInsets.fromLTRB(16, 0, 16, 12),
                child: Text('No recordings are associated with this lead yet.'),
              ),
            ..._remoteCallRecordings.map(_uploadedRecordingTile),
          ],
        ),
      ),
    );
  }

  Widget _recordingAssociationTile(RecordingAssociation association) {
    final recording = association.recording;
    final modifiedAt = recording.lastModifiedMs == null
        ? null
        : DateTime.fromMillisecondsSinceEpoch(
            recording.lastModifiedMs!,
          ).toLocal();
    final metadata = <String>[
      if (modifiedAt != null)
        DateFormat('EEE d MMM, h:mm a').format(modifiedAt),
      if (recording.durationMs != null)
        _formatRecordingDuration(recording.durationMs!),
      association.status.label,
      if (association.status == RecordingAssociationStatus.matched)
        association.uploadStatus.label,
      if (association.confidence != null) association.confidence!,
      if (association.availabilityNote != null) association.availabilityNote!,
    ].where((value) => value.isNotEmpty).join(' · ');
    final canAttachSession =
        association.status == RecordingAssociationStatus.matched &&
        association.associatedLeadId == widget.leadId &&
        association.associatedCallSessionId == null;
    final canConfirm =
        association.sourceAvailable &&
        (canAttachSession ||
            (association.status != RecordingAssociationStatus.matched &&
                association.status != RecordingAssociationStatus.duplicate &&
                association.status != RecordingAssociationStatus.unavailable));

    return Column(
      children: [
        ListTile(
          leading: Icon(
            association.status == RecordingAssociationStatus.matched
                ? Icons.check_circle_outline
                : association.status == RecordingAssociationStatus.unavailable
                ? Icons.warning_amber_outlined
                : Icons.help_outline,
          ),
          title: Text(recording.name ?? 'Audio recording'),
          subtitle: Text(
            [
              if (metadata.isNotEmpty) metadata,
              if (association.evidence.isNotEmpty)
                association.evidence.join('; '),
            ].join('\n'),
          ),
          isThreeLine: association.evidence.isNotEmpty,
        ),
        if (canConfirm)
          Align(
            alignment: Alignment.centerRight,
            child: TextButton.icon(
              onPressed: () => _confirmRecordingAssociation(association),
              icon: const Icon(Icons.link),
              label: Text(
                canAttachSession
                    ? 'Select call session'
                    : 'Associate with ${widget.title}',
              ),
            ),
          ),
        if (association.uploadStatus == RecordingUploadStatus.uploading)
          Padding(
            padding: const EdgeInsets.fromLTRB(16, 0, 16, 8),
            child: LinearProgressIndicator(
              value: _recordingUploads.progressFor(recording.id)?.fraction,
            ),
          ),
        if (association.uploadStatus == RecordingUploadStatus.failed)
          Padding(
            padding: const EdgeInsets.fromLTRB(16, 0, 16, 8),
            child: Row(
              children: [
                Expanded(
                  child: Text(
                    association.uploadError ?? 'The recording upload failed.',
                    style: TextStyle(
                      color: Theme.of(context).colorScheme.error,
                    ),
                  ),
                ),
                TextButton(
                  onPressed: () => _retryRecordingUpload(recording.id),
                  child: const Text('Retry'),
                ),
              ],
            ),
          ),
        if (association.status == RecordingAssociationStatus.matched &&
            association.uploadStatus == RecordingUploadStatus.waitingForSession)
          const Padding(
            padding: EdgeInsets.fromLTRB(16, 0, 16, 8),
            child: Text('Choose a call session to enable secure upload.'),
          ),
        const Divider(height: 1),
      ],
    );
  }

  Widget _uploadedRecordingTile(JsonMap recording) {
    final recordingId = recording['recording_id'] as String;
    final name = _text(
      recording['original_filename'],
      fallback: 'Call recording',
    );
    final recordedAt = DateTime.tryParse(
      '${recording['recorded_at'] ?? recording['uploaded_at'] ?? ''}',
    );
    final durationMs = _intValue(recording['duration_ms']);
    final fileSize = _intValue(recording['file_size_bytes']);
    final metadata = <String>[
      if (recordedAt != null)
        DateFormat('EEE d MMM, h:mm a').format(recordedAt.toLocal()),
      if (durationMs != null) _formatRecordingDuration(durationMs),
      if (fileSize != null)
        '${(fileSize / (1024 * 1024)).toStringAsFixed(1)} MB',
      'Uploaded',
    ].join(' · ');
    final downloading = _downloadingRecordings.contains(recordingId);
    final progress = _downloadProgress[recordingId];
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        ListTile(
          leading: const Icon(Icons.cloud_done_outlined),
          title: Text(name),
          subtitle: Text(metadata),
        ),
        RecordingPlaybackControls(
          streamUrl: _callRecordingApi.streamUrl(recordingId),
        ),
        if (downloading && progress != null)
          Padding(
            padding: const EdgeInsets.symmetric(horizontal: 16),
            child: LinearProgressIndicator(
              value: progress.totalBytes > 0 ? progress.fraction : null,
            ),
          ),
        Align(
          alignment: Alignment.centerRight,
          child: TextButton.icon(
            onPressed: downloading
                ? null
                : () => _downloadCallRecording(recording),
            icon: const Icon(Icons.download_outlined),
            label: Text(downloading ? 'Downloading…' : 'Download'),
          ),
        ),
        const Divider(height: 1),
      ],
    );
  }

  Future<void> _confirmRecordingAssociation(
    RecordingAssociation association,
  ) async {
    const leadOnly = '__lead_only__';
    final sessions = _callSessions.sessions
        .where((session) => session.leadId == widget.leadId)
        .toList();
    final selectingSession =
        association.status == RecordingAssociationStatus.matched &&
        association.associatedLeadId == widget.leadId &&
        association.associatedCallSessionId == null;
    String? selected = selectingSession
        ? sessions.isEmpty
              ? null
              : sessions.first.id
        : leadOnly;
    final choice = await showDialog<String>(
      context: context,
      builder: (context) => StatefulBuilder(
        builder: (context, setDialogState) => AlertDialog(
          title: Text(
            selectingSession
                ? 'Select call session'
                : 'Confirm recording association',
          ),
          content: SingleChildScrollView(
            child: Column(
              mainAxisSize: MainAxisSize.min,
              children: [
                RadioGroup<String>(
                  groupValue: selected,
                  onChanged: (value) => setDialogState(() => selected = value),
                  child: Column(
                    children: [
                      if (!selectingSession)
                        RadioListTile<String>(
                          contentPadding: EdgeInsets.zero,
                          value: leadOnly,
                          title: Text('${widget.title} (no call session)'),
                        ),
                      if (selectingSession && sessions.isEmpty)
                        const Padding(
                          padding: EdgeInsets.all(12),
                          child: Text(
                            'No local call sessions are available for this lead.',
                          ),
                        ),
                      ...sessions.map(
                        (session) => RadioListTile<String>(
                          contentPadding: EdgeInsets.zero,
                          value: session.id,
                          title: Text(
                            '${session.status.name} · '
                            '${DateFormat('EEE d MMM, h:mm a').format(session.initiatedAt.toLocal())}',
                          ),
                          subtitle: Text(session.phoneNumber),
                        ),
                      ),
                    ],
                  ),
                ),
              ],
            ),
          ),
          actions: [
            TextButton(
              onPressed: () => Navigator.pop(context),
              child: const Text('Cancel'),
            ),
            FilledButton(
              onPressed: selected == null
                  ? null
                  : () => Navigator.pop(context, selected),
              child: Text(selectingSession ? 'Select' : 'Confirm'),
            ),
          ],
        ),
      ),
    );
    if (choice == null || !mounted) return;
    try {
      final updated = await _recordingAssociations.confirmAssociation(
        recordingId: association.recording.id,
        leadId: widget.leadId,
        sessions: _callSessions.sessions,
        callSessionId: choice == leadOnly ? null : choice,
      );
      if (!mounted) return;
      if (updated == RecordingAssociationStatus.duplicate) {
        _showError(context, 'This recording is already associated.');
      } else {
        ScaffoldMessenger.of(context).showSnackBar(
          const SnackBar(content: Text('Recording association saved locally.')),
        );
        if (choice != leadOnly) {
          _startRecordingUpload(association.recording.id);
        }
      }
    } catch (error) {
      if (mounted) _showError(context, error);
    }
  }
}

String _formatRecordingDuration(int durationMs) {
  final totalSeconds = durationMs ~/ 1000;
  final seconds = (totalSeconds % 60).toString().padLeft(2, '0');
  final minutes = ((totalSeconds ~/ 60) % 60).toString().padLeft(2, '0');
  final hours = totalSeconds ~/ 3600;
  return hours > 0 ? '$hours:$minutes:$seconds' : '$minutes:$seconds';
}

class _LeadSettingsForm extends StatefulWidget {
  const _LeadSettingsForm({
    required this.lead,
    required this.role,
    required this.options,
    required this.onSave,
    required this.onSaved,
    this.optionsError,
    this.onRetryOptions,
    super.key,
  });

  final JsonMap lead;
  final int role;
  final JsonMap options;
  final String? optionsError;
  final Future<void> Function()? onRetryOptions;
  final Future<void> Function(JsonMap changes) onSave;
  final VoidCallback onSaved;

  @override
  State<_LeadSettingsForm> createState() => _LeadSettingsFormState();
}

class _LeadSettingsFormState extends State<_LeadSettingsForm> {
  final _formKey = GlobalKey<FormState>();
  late final _name = TextEditingController(
    text: _text(widget.lead['name'], fallback: ''),
  );
  late final _phone = TextEditingController(
    text: _text(widget.lead['phone'], fallback: ''),
  );
  late final _email = TextEditingController(
    text: _text(widget.lead['email'], fallback: ''),
  );
  late final _company = TextEditingController(
    text: _text(widget.lead['company'], fallback: ''),
  );
  late final _campaignId = TextEditingController(
    text: _text(widget.lead['campaign_id'], fallback: ''),
  );
  late final _location = TextEditingController(
    text: _text(widget.lead['location'], fallback: ''),
  );
  late final _message = TextEditingController(
    text: _text(widget.lead['message'], fallback: ''),
  );
  late String _marketSourceId = '${widget.lead['market_source_id'] ?? ''}';
  late String _priorityId = '${widget.lead['priority_id'] ?? ''}';
  late String _salespersonId =
      '${widget.lead['assigned_to_salesperson_id'] ?? ''}';
  bool _saving = false;
  String? _error;
  String? _saved;

  @override
  void dispose() {
    _name.dispose();
    _phone.dispose();
    _email.dispose();
    _company.dispose();
    _campaignId.dispose();
    _location.dispose();
    _message.dispose();
    super.dispose();
  }

  void _restoreValues() {
    _name.text = _text(widget.lead['name'], fallback: '');
    _phone.text = _text(widget.lead['phone'], fallback: '');
    _email.text = _text(widget.lead['email'], fallback: '');
    _company.text = _text(widget.lead['company'], fallback: '');
    _campaignId.text = _text(widget.lead['campaign_id'], fallback: '');
    _location.text = _text(widget.lead['location'], fallback: '');
    _message.text = _text(widget.lead['message'], fallback: '');
    _marketSourceId = '${widget.lead['market_source_id'] ?? ''}';
    _priorityId = '${widget.lead['priority_id'] ?? ''}';
    _salespersonId = '${widget.lead['assigned_to_salesperson_id'] ?? ''}';
    _error = null;
    _saved = null;
  }

  List<JsonMap> _optionsFor(String key) => _records(widget.options, key);

  List<DropdownMenuItem<String>> _sourceItems() {
    final options = _optionsFor('market_sources');
    final items = <DropdownMenuItem<String>>[
      const DropdownMenuItem(value: '', child: Text('No source')),
    ];
    final ids = <String>{''};
    for (final option in options) {
      final id = _intValue(option['market_source_id']);
      if (id == null) continue;
      ids.add('$id');
      items.add(
        DropdownMenuItem(
          value: '$id',
          child: Text(_text(option['name'], fallback: 'Source $id')),
        ),
      );
    }
    if (_marketSourceId.isNotEmpty && !ids.contains(_marketSourceId)) {
      items.add(
        DropdownMenuItem(
          value: _marketSourceId,
          enabled: false,
          child: Text('Current source ($_marketSourceId)'),
        ),
      );
    }
    return items;
  }

  List<DropdownMenuItem<String>> _priorityItems() {
    final options = _optionsFor('priorities');
    final items = <DropdownMenuItem<String>>[
      const DropdownMenuItem(value: '', child: Text('No priority')),
    ];
    final ids = <String>{''};
    for (final option in options) {
      final id = _intValue(option['priority_id']);
      if (id == null) continue;
      ids.add('$id');
      items.add(
        DropdownMenuItem(
          value: '$id',
          child: Text(_text(option['name'], fallback: 'Priority $id')),
        ),
      );
    }
    if (_priorityId.isNotEmpty && !ids.contains(_priorityId)) {
      items.add(
        DropdownMenuItem(
          value: _priorityId,
          enabled: false,
          child: Text('Current priority ($_priorityId)'),
        ),
      );
    }
    return items;
  }

  List<DropdownMenuItem<String>> _salespersonItems() {
    final people = _optionsFor('sales_persons');
    final items = <DropdownMenuItem<String>>[];
    final ids = <String>{};
    if (_salespersonId.isEmpty) {
      items.add(
        const DropdownMenuItem(
          value: '',
          enabled: false,
          child: Text('Unassigned'),
        ),
      );
    }
    for (final person in people) {
      final id = _intValue(person['user_id']);
      if (id == null) continue;
      ids.add('$id');
      items.add(
        DropdownMenuItem(
          value: '$id',
          child: Text(
            '${person['first_name'] ?? ''} ${person['last_name'] ?? ''}'.trim(),
          ),
        ),
      );
    }
    if (_salespersonId.isNotEmpty && !ids.contains(_salespersonId)) {
      items.add(
        DropdownMenuItem(
          value: _salespersonId,
          enabled: false,
          child: Text(
            '${_text(widget.lead['assigned_to_name'], fallback: 'Current Sales Person')} (Inactive)',
          ),
        ),
      );
    }
    return items;
  }

  Future<void> _submit() async {
    if (!_formKey.currentState!.validate() || _saving) return;
    setState(() {
      _saving = true;
      _error = null;
      _saved = null;
    });
    final changes = <String, dynamic>{
      'name': _name.text.trim().isEmpty ? null : _name.text.trim(),
      'company': _company.text.trim().isEmpty ? null : _company.text.trim(),
      'email': _email.text.trim().isEmpty ? null : _email.text.trim(),
      'phone': _phone.text.trim().isEmpty ? null : _phone.text.trim(),
      'market_source_id': int.tryParse(_marketSourceId),
      'priority_id': int.tryParse(_priorityId),
      'campaign_id': _campaignId.text.trim().isEmpty
          ? null
          : _campaignId.text.trim(),
      'location': _location.text.trim().isEmpty ? null : _location.text.trim(),
      if (widget.role == 1) ...{
        'message': _message.text.trim().isEmpty ? null : _message.text.trim(),
        'salesperson_id': int.tryParse(_salespersonId),
      },
    };
    try {
      await widget.onSave(changes);
      if (!mounted) return;
      setState(() {
        _saved = 'Changes saved successfully.';
        _saving = false;
      });
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(content: Text('Changes saved successfully.')),
      );
      widget.onSaved();
    } catch (error) {
      if (mounted) {
        setState(() {
          _error = '$error';
          _saving = false;
        });
      }
    }
  }

  @override
  Widget build(BuildContext context) {
    return Form(
      key: _formKey,
      child: ListView(
        keyboardDismissBehavior: ScrollViewKeyboardDismissBehavior.onDrag,
        padding: const EdgeInsets.all(16),
        children: [
          if (widget.optionsError != null)
            Card(
              child: ListTile(
                leading: const Icon(Icons.error_outline),
                title: const Text('Lead options could not be loaded.'),
                subtitle: Text(widget.optionsError!),
                trailing: IconButton(
                  tooltip: 'Retry options',
                  onPressed: _saving ? null : widget.onRetryOptions,
                  icon: const Icon(Icons.refresh),
                ),
              ),
            ),
          TextFormField(
            controller: _name,
            textCapitalization: TextCapitalization.words,
            decoration: const InputDecoration(labelText: 'Name'),
          ),
          const SizedBox(height: 12),
          TextFormField(
            controller: _company,
            decoration: const InputDecoration(labelText: 'Company'),
          ),
          const SizedBox(height: 12),
          TextFormField(
            controller: _email,
            keyboardType: TextInputType.emailAddress,
            decoration: const InputDecoration(labelText: 'Email'),
          ),
          const SizedBox(height: 12),
          TextFormField(
            controller: _phone,
            keyboardType: TextInputType.phone,
            decoration: const InputDecoration(labelText: 'Phone'),
          ),
          const SizedBox(height: 12),
          DropdownButtonFormField<String>(
            initialValue: _marketSourceId,
            decoration: const InputDecoration(labelText: 'Source'),
            items: _sourceItems(),
            onChanged: _saving || widget.optionsError != null
                ? null
                : (value) => setState(() => _marketSourceId = value ?? ''),
          ),
          const SizedBox(height: 12),
          DropdownButtonFormField<String>(
            initialValue: _priorityId,
            decoration: const InputDecoration(labelText: 'Priority'),
            items: _priorityItems(),
            onChanged: _saving || widget.optionsError != null
                ? null
                : (value) => setState(() => _priorityId = value ?? ''),
          ),
          const SizedBox(height: 12),
          TextFormField(
            controller: _campaignId,
            decoration: const InputDecoration(labelText: 'Campaign ID'),
          ),
          const SizedBox(height: 12),
          TextFormField(
            controller: _location,
            decoration: const InputDecoration(labelText: 'Location'),
          ),
          if (widget.role == 1) ...[
            const SizedBox(height: 12),
            TextFormField(
              controller: _message,
              minLines: 3,
              maxLines: 6,
              decoration: const InputDecoration(labelText: 'Message'),
            ),
            const SizedBox(height: 12),
            DropdownButtonFormField<String>(
              initialValue: _salespersonId,
              decoration: const InputDecoration(
                labelText: 'Reassign Salesperson',
              ),
              items: _salespersonItems(),
              onChanged: _saving || widget.optionsError != null
                  ? null
                  : (value) => setState(() => _salespersonId = value ?? ''),
            ),
          ],
          if (_error != null)
            Padding(
              padding: const EdgeInsets.only(top: 12),
              child: Text(
                _error!,
                style: TextStyle(color: Theme.of(context).colorScheme.error),
              ),
            ),
          if (_saved != null)
            Padding(
              padding: const EdgeInsets.only(top: 12),
              child: Text(
                _saved!,
                style: TextStyle(color: Theme.of(context).colorScheme.primary),
              ),
            ),
          const SizedBox(height: 14),
          Wrap(
            spacing: 8,
            runSpacing: 8,
            alignment: WrapAlignment.end,
            children: [
              OutlinedButton(
                onPressed: _saving ? null : () => setState(_restoreValues),
                child: const Text('Cancel'),
              ),
              FilledButton(
                onPressed: _saving ? null : _submit,
                child: Text(_saving ? 'Saving…' : 'Save Changes'),
              ),
            ],
          ),
        ],
      ),
    );
  }
}

class _FollowupDialog extends StatefulWidget {
  const _FollowupDialog({this.followup});

  final JsonMap? followup;

  @override
  State<_FollowupDialog> createState() => _FollowupDialogState();
}

class _FollowupDialogState extends State<_FollowupDialog> {
  final _formKey = GlobalKey<FormState>();
  late final _title = TextEditingController(
    text: _text(widget.followup?['title'], fallback: ''),
  );
  late final _points = TextEditingController(
    text: _text(widget.followup?['points_to_discuss'], fallback: ''),
  );
  late final _summary = TextEditingController(
    text: _text(widget.followup?['summary_of_discussion'], fallback: ''),
  );
  late DateTime? _scheduled = _initialSchedule();
  late bool _completed = widget.followup?['completed'] == true;
  String? _scheduleError;

  DateTime _currentIstWallTime() {
    final now = DateTime.now().toUtc().add(
      const Duration(hours: 5, minutes: 30),
    );
    return DateTime(now.year, now.month, now.day, now.hour, now.minute);
  }

  DateTime? _initialSchedule() {
    final raw = _text(widget.followup?['scheduled_at'], fallback: '');
    if (raw.isEmpty) return null;
    final metadata = widget.followup?['timestamp_metadata'];
    final standardized =
        metadata is Map && metadata['scheduled_at'] == 'utc-v1';
    final hasZone = RegExp(r'(?:Z|[+-]\d{2}:\d{2})$').hasMatch(raw);
    final parsed = DateTime.tryParse(
      standardized && !hasZone ? '${raw}Z' : raw,
    );
    if (parsed == null) return null;
    if (!standardized) return parsed.toLocal();
    final utc = parsed.toUtc();
    final ist = DateTime.utc(
      utc.year,
      utc.month,
      utc.day,
      utc.hour,
      utc.minute,
      utc.second,
    ).add(const Duration(hours: 5, minutes: 30));
    return DateTime(ist.year, ist.month, ist.day, ist.hour, ist.minute);
  }

  @override
  void dispose() {
    _title.dispose();
    _points.dispose();
    _summary.dispose();
    super.dispose();
  }

  Future<void> _chooseDateTime() async {
    final nowIst = _currentIstWallTime();
    final selected = _scheduled ?? nowIst.add(const Duration(hours: 1));
    final date = await showDatePicker(
      context: context,
      initialDate: selected,
      firstDate: DateTime(2000),
      lastDate: DateTime(nowIst.year + 5, nowIst.month, nowIst.day),
    );
    if (date == null || !mounted) return;
    final time = await showTimePicker(
      context: context,
      initialTime: TimeOfDay.fromDateTime(selected),
    );
    if (time == null) return;
    setState(() {
      _scheduled = DateTime(
        date.year,
        date.month,
        date.day,
        time.hour,
        time.minute,
      );
      _scheduleError = null;
    });
  }

  String? _scheduledUtcIso() {
    final value = _scheduled;
    if (value == null) return null;
    return DateTime.utc(
      value.year,
      value.month,
      value.day,
      value.hour,
      value.minute,
    ).subtract(const Duration(hours: 5, minutes: 30)).toIso8601String();
  }

  void _submit() {
    if (!_formKey.currentState!.validate()) return;
    final scheduledAt = _scheduledUtcIso();
    if (scheduledAt == null) {
      setState(() => _scheduleError = 'Choose a scheduled date and time.');
      return;
    }
    Navigator.pop(context, {
      'title': _title.text.trim(),
      'scheduled_at': scheduledAt,
      'points_to_discuss': _points.text.trim(),
      'summary_of_discussion': _summary.text.trim(),
      if (widget.followup != null) 'completed': _completed,
    });
  }

  @override
  Widget build(BuildContext context) {
    return AlertDialog(
      title: Text(
        widget.followup == null ? 'Schedule follow-up' : 'Edit follow-up',
      ),
      content: SizedBox(
        width: 440,
        child: SingleChildScrollView(
          child: Form(
            key: _formKey,
            child: Column(
              mainAxisSize: MainAxisSize.min,
              children: [
                TextFormField(
                  controller: _title,
                  maxLength: 255,
                  decoration: const InputDecoration(
                    labelText: 'Follow-up Type / Title',
                  ),
                  validator: (value) => (value?.trim().isNotEmpty ?? false)
                      ? null
                      : 'Enter a follow-up type or title.',
                ),
                ListTile(
                  contentPadding: EdgeInsets.zero,
                  leading: const Icon(Icons.calendar_month_outlined),
                  title: const Text('Scheduled Date and Time'),
                  subtitle: Text(
                    _scheduled == null
                        ? 'Choose a date and time'
                        : _formatFollowupSchedule(_scheduled!),
                  ),
                  onTap: _chooseDateTime,
                ),
                if (_scheduleError != null)
                  Align(
                    alignment: Alignment.centerLeft,
                    child: Text(
                      _scheduleError!,
                      style: TextStyle(
                        color: Theme.of(context).colorScheme.error,
                      ),
                    ),
                  ),
                TextFormField(
                  controller: _points,
                  maxLength: 10000,
                  minLines: 2,
                  maxLines: 4,
                  decoration: const InputDecoration(
                    labelText: 'Points to Discuss',
                  ),
                ),
                TextFormField(
                  controller: _summary,
                  maxLength: 10000,
                  minLines: 2,
                  maxLines: 4,
                  decoration: const InputDecoration(
                    labelText: 'Summary of Discussion',
                  ),
                ),
                if (widget.followup != null)
                  CheckboxListTile(
                    contentPadding: EdgeInsets.zero,
                    value: _completed,
                    title: const Text('Completed'),
                    onChanged: (value) =>
                        setState(() => _completed = value ?? false),
                  ),
              ],
            ),
          ),
        ),
      ),
      actions: [
        TextButton(
          onPressed: () => Navigator.pop(context),
          child: const Text('Cancel'),
        ),
        FilledButton(
          onPressed: _submit,
          child: Text(
            widget.followup == null ? 'Save Follow-up' : 'Save Changes',
          ),
        ),
      ],
    );
  }
}

class _ScoringInputsDialog extends StatefulWidget {
  const _ScoringInputsDialog();

  @override
  State<_ScoringInputsDialog> createState() => _ScoringInputsDialogState();
}

class _ScoringInputsDialogState extends State<_ScoringInputsDialog> {
  String? _interest;
  String? _enquiry;
  bool? _price;
  bool? _discount;
  bool? _testDrive;

  @override
  Widget build(BuildContext context) {
    const interests = [
      'SUV',
      'Sedan',
      'Hatchback',
      'Electric Vehicle',
      'Motorcycle',
      'Other',
    ];
    const enquiries = [
      'product_information',
      'price_quote',
      'discount_offer',
      'test_drive',
      'financing',
      'availability',
    ];
    return AlertDialog(
      title: const Text('Lead scoring inputs'),
      content: SingleChildScrollView(
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            DropdownButtonFormField<String>(
              initialValue: _interest,
              decoration: const InputDecoration(labelText: 'Product interest'),
              items: interests
                  .map(
                    (item) => DropdownMenuItem(value: item, child: Text(item)),
                  )
                  .toList(),
              onChanged: (value) => setState(() => _interest = value),
            ),
            const SizedBox(height: 8),
            DropdownButtonFormField<String>(
              initialValue: _enquiry,
              decoration: const InputDecoration(labelText: 'Enquiry type'),
              items: enquiries
                  .map(
                    (item) => DropdownMenuItem(
                      value: item,
                      child: Text(item.replaceAll('_', ' ')),
                    ),
                  )
                  .toList(),
              onChanged: (value) => setState(() => _enquiry = value),
            ),
            const SizedBox(height: 8),
            _scoringBool(
              'Price enquiry',
              _price,
              (value) => setState(() => _price = value),
            ),
            _scoringBool(
              'Discount enquiry',
              _discount,
              (value) => setState(() => _discount = value),
            ),
            _scoringBool(
              'Test drive interest',
              _testDrive,
              (value) => setState(() => _testDrive = value),
            ),
            const SizedBox(height: 8),
            const Text(
              'The backend score is experimental and trained on synthetic data; it is not a calibrated purchase prediction.',
            ),
          ],
        ),
      ),
      actions: [
        TextButton(
          onPressed: () => Navigator.pop(context),
          child: const Text('Cancel'),
        ),
        FilledButton(
          onPressed: () {
            final body = <String, dynamic>{
              if (_interest != null) 'product_interest': _interest,
              if (_enquiry != null) 'enquiry_type': _enquiry,
              if (_price != null) 'price_enquiry': _price,
              if (_discount != null) 'discount_enquiry': _discount,
              if (_testDrive != null) 'test_drive_interest': _testDrive,
            };
            if (body.isEmpty) {
              _showError(context, 'Select at least one scoring input.');
              return;
            }
            Navigator.pop(context, body);
          },
          child: const Text('Save inputs'),
        ),
      ],
    );
  }
}

Widget _scoringBool(String label, bool? value, ValueChanged<bool?> onChanged) {
  return DropdownButtonFormField<bool?>(
    initialValue: value,
    decoration: InputDecoration(labelText: label),
    items: const [
      DropdownMenuItem<bool?>(value: null, child: Text('Not captured')),
      DropdownMenuItem<bool?>(value: true, child: Text('Yes')),
      DropdownMenuItem<bool?>(value: false, child: Text('No')),
    ],
    onChanged: onChanged,
  );
}

class _DetailLine extends StatelessWidget {
  const _DetailLine({
    required this.icon,
    required this.label,
    required this.value,
  });

  final IconData icon;
  final String label;
  final dynamic value;

  @override
  Widget build(BuildContext context) {
    if (value == null || '$value'.isEmpty) return const SizedBox.shrink();
    return Padding(
      padding: const EdgeInsets.only(top: 11),
      child: Row(
        children: [
          Icon(icon, size: 18, color: Theme.of(context).colorScheme.primary),
          const SizedBox(width: 10),
          Text('$label: ', style: const TextStyle(fontWeight: FontWeight.w600)),
          Expanded(child: Text(_text(value))),
        ],
      ),
    );
  }
}

class TasksScreen extends StatefulWidget {
  const TasksScreen({required this.role, super.key});

  final int role;

  @override
  State<TasksScreen> createState() => _TasksScreenState();
}

class _TasksScreenState extends State<TasksScreen> {
  late Future<JsonMap> _future;

  String get _path => switch (widget.role) {
    1 => '/admin/tasks',
    2 => '/business-manager/tasks',
    _ => '/sales-person/tasks',
  };

  @override
  void initState() {
    super.initState();
    _future = CrmApi.get(_path);
  }

  Future<void> _reload() async {
    final future = CrmApi.get(_path);
    setState(() {
      _future = future;
    });
    await future;
  }

  Future<void> _createTask() async {
    try {
      final optionsPath = widget.role == 1
          ? '/admin/tasks/options'
          : '/business-manager/tasks/options';
      final options = await CrmApi.get(optionsPath);
      if (!mounted) return;
      final payload = await showDialog<JsonMap>(
        context: context,
        builder: (_) => _TaskCreateDialog(options: options),
      );
      if (payload == null) return;
      await CrmApi.post(_path, body: payload);
      await _reload();
    } catch (error) {
      if (mounted) _showError(context, error);
    }
  }

  Future<void> _toggleTask(JsonMap task) async {
    final id = task['task_id'];
    if (id is! num) return;
    final status = task['status'] == 1 ? 0 : 1;
    try {
      await CrmApi.patch(
        '/sales-person/tasks/${id.toInt()}',
        body: {'status': status},
      );
      await _reload();
    } catch (error) {
      if (mounted) _showError(context, error);
    }
  }

  @override
  Widget build(BuildContext context) {
    final canCreate = widget.role == 1 || widget.role == 2;
    return Column(
      children: [
        Padding(
          padding: const EdgeInsets.fromLTRB(16, 5, 16, 8),
          child: Row(
            children: [
              const Expanded(
                child: Text(
                  'Your CRM tasks',
                  style: TextStyle(fontWeight: FontWeight.w700, fontSize: 18),
                ),
              ),
              if (canCreate)
                FilledButton.tonalIcon(
                  onPressed: _createTask,
                  icon: const Icon(Icons.add, size: 18),
                  label: const Text('New task'),
                ),
            ],
          ),
        ),
        Expanded(
          child: RefreshIndicator(
            onRefresh: _reload,
            child: FutureBuilder<JsonMap>(
              future: _future,
              builder: (context, snapshot) {
                if (snapshot.connectionState != ConnectionState.done &&
                    !snapshot.hasData) {
                  return const Center(child: CircularProgressIndicator());
                }
                if (snapshot.hasError) {
                  return _ErrorPanel(
                    message: '${snapshot.error}',
                    onRetry: _reload,
                  );
                }
                final tasks = _records(snapshot.data ?? {}, 'tasks');
                if (tasks.isEmpty) {
                  return const _EmptyPanel(
                    icon: Icons.task_alt_outlined,
                    title: 'No tasks yet',
                    subtitle: 'Assigned tasks will appear here.',
                  );
                }
                return ListView.separated(
                  padding: const EdgeInsets.fromLTRB(16, 2, 16, 20),
                  itemCount: tasks.length,
                  separatorBuilder: (_, _) => const SizedBox(height: 8),
                  itemBuilder: (context, index) {
                    final task = tasks[index];
                    final done = task['status'] == 1;
                    return Card(
                      child: ListTile(
                        leading: Icon(
                          done
                              ? Icons.check_circle
                              : Icons.radio_button_unchecked,
                          color: done
                              ? Theme.of(context).colorScheme.primary
                              : Theme.of(context).colorScheme.outline,
                        ),
                        title: Text(
                          _text(task['title'], fallback: 'Task'),
                          style: TextStyle(
                            fontWeight: FontWeight.w700,
                            decoration: done
                                ? TextDecoration.lineThrough
                                : null,
                          ),
                        ),
                        subtitle: Text(
                          [
                            _text(task['priority_name']),
                            _text(task['task_type_name']),
                            _text(task['assigned_to_name']),
                          ].where((value) => value != '—').join(' · '),
                          maxLines: 2,
                          overflow: TextOverflow.ellipsis,
                        ),
                        trailing: widget.role == 3
                            ? TextButton(
                                onPressed: () => _toggleTask(task),
                                child: Text(done ? 'Reopen' : 'Complete'),
                              )
                            : null,
                        onTap: () => showModalBottomSheet<void>(
                          context: context,
                          showDragHandle: true,
                          builder: (_) => _TaskDetails(task: task),
                        ),
                      ),
                    );
                  },
                );
              },
            ),
          ),
        ),
      ],
    );
  }
}

class _TaskCreateDialog extends StatefulWidget {
  const _TaskCreateDialog({required this.options});

  final JsonMap options;

  @override
  State<_TaskCreateDialog> createState() => _TaskCreateDialogState();
}

class _TaskCreateDialogState extends State<_TaskCreateDialog> {
  final _title = TextEditingController();
  final _description = TextEditingController();
  int? _person;
  int? _taskType;
  int? _priority;

  List<JsonMap> _options(String key) => _records(widget.options, key);

  @override
  void dispose() {
    _title.dispose();
    _description.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final people = _options('sales_persons');
    final types = _options('task_types');
    final priorities = _options('priorities');
    if (people.isEmpty || types.isEmpty || priorities.isEmpty) {
      return AlertDialog(
        title: const Text('Create task'),
        content: const Text(
          'Task options are unavailable. Check that the CRM has active team members and task types configured.',
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(context),
            child: const Text('Close'),
          ),
        ],
      );
    }
    final firstPerson = _intValue(people.first['user_id']);
    final firstType = _intValue(types.first['task_type_id']);
    final firstPriority = _intValue(priorities.first['priority_id']);
    return AlertDialog(
      title: const Text('Create task'),
      content: SingleChildScrollView(
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            TextField(
              controller: _title,
              decoration: const InputDecoration(labelText: 'Title *'),
            ),
            const SizedBox(height: 10),
            TextField(
              controller: _description,
              maxLines: 3,
              decoration: const InputDecoration(labelText: 'Description'),
            ),
            const SizedBox(height: 10),
            DropdownButtonFormField<int>(
              initialValue: _person ?? firstPerson,
              decoration: const InputDecoration(labelText: 'Assign to'),
              items: people
                  .map(
                    (item) => DropdownMenuItem(
                      value: _intValue(item['user_id']),
                      child: Text(
                        '${item['first_name'] ?? ''} ${item['last_name'] ?? ''}'
                            .trim(),
                      ),
                    ),
                  )
                  .toList(),
              onChanged: (value) => setState(() => _person = value),
            ),
            const SizedBox(height: 10),
            DropdownButtonFormField<int>(
              initialValue: _taskType ?? firstType,
              decoration: const InputDecoration(labelText: 'Task type'),
              items: types
                  .map(
                    (item) => DropdownMenuItem(
                      value: _intValue(item['task_type_id']),
                      child: Text(_text(item['name'])),
                    ),
                  )
                  .toList(),
              onChanged: (value) => setState(() => _taskType = value),
            ),
            const SizedBox(height: 10),
            DropdownButtonFormField<int>(
              initialValue: _priority ?? firstPriority,
              decoration: const InputDecoration(labelText: 'Priority'),
              items: priorities
                  .map(
                    (item) => DropdownMenuItem(
                      value: _intValue(item['priority_id']),
                      child: Text(_text(item['name'])),
                    ),
                  )
                  .toList(),
              onChanged: (value) => setState(() => _priority = value),
            ),
          ],
        ),
      ),
      actions: [
        TextButton(
          onPressed: () => Navigator.pop(context),
          child: const Text('Cancel'),
        ),
        FilledButton(
          onPressed: () {
            if (_title.text.trim().isEmpty) return;
            Navigator.pop(context, {
              'assigned_to': [_person ?? firstPerson],
              'title': _title.text.trim(),
              'description': _description.text.trim(),
              'task_type': _taskType ?? firstType,
              'priority': _priority ?? firstPriority,
              'status': 0,
            });
          },
          child: const Text('Create'),
        ),
      ],
    );
  }
}

int? _intValue(dynamic value) {
  if (value is num) return value.toInt();
  return int.tryParse('$value');
}

class _TaskDetails extends StatelessWidget {
  const _TaskDetails({required this.task});

  final JsonMap task;

  @override
  Widget build(BuildContext context) {
    final description = _text(task['description'], fallback: '');
    return SafeArea(
      child: Padding(
        padding: const EdgeInsets.fromLTRB(20, 8, 20, 24),
        child: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text(
              _text(task['title'], fallback: 'Task'),
              style: Theme.of(context).textTheme.titleLarge,
            ),
            const SizedBox(height: 14),
            Text(
              description.isEmpty ? 'No description provided.' : description,
            ),
            const SizedBox(height: 12),
            Text('Status: ${task['status'] == 1 ? 'Completed' : 'Pending'}'),
            Text('Priority: ${_text(task['priority_name'])}'),
            Text('Assigned to: ${_text(task['assigned_to_name'])}'),
          ],
        ),
      ),
    );
  }
}

class TeamScreen extends StatefulWidget {
  const TeamScreen({required this.role, super.key});

  final int role;

  @override
  State<TeamScreen> createState() => _TeamScreenState();
}

class _TeamScreenState extends State<TeamScreen> {
  late Future<JsonMap> _future;

  @override
  void initState() {
    super.initState();
    _future = CrmApi.get('/staff/business-manager/sales-persons');
  }

  Future<void> _reload() async {
    final future = CrmApi.get('/staff/business-manager/sales-persons');
    setState(() {
      _future = future;
    });
    await future;
  }

  @override
  Widget build(BuildContext context) {
    return FutureBuilder<JsonMap>(
      future: _future,
      builder: (context, snapshot) {
        if (snapshot.connectionState != ConnectionState.done &&
            !snapshot.hasData) {
          return const Center(child: CircularProgressIndicator());
        }
        if (snapshot.hasError) {
          return _ErrorPanel(message: '${snapshot.error}', onRetry: _reload);
        }
        final team = _records(snapshot.data ?? {}, 'sales_persons');
        if (team.isEmpty) {
          return const _EmptyPanel(
            icon: Icons.groups_outlined,
            title: 'No active team members',
            subtitle: 'Your assigned Sales Persons will appear here.',
          );
        }
        return RefreshIndicator(
          onRefresh: _reload,
          child: ListView.separated(
            padding: const EdgeInsets.all(16),
            itemCount: team.length,
            separatorBuilder: (_, _) => const SizedBox(height: 8),
            itemBuilder: (context, index) {
              final person = team[index];
              return Card(
                child: ListTile(
                  leading: CircleAvatar(
                    child: Text(
                      _text(
                        person['first_name'],
                        fallback: 'S',
                      ).substring(0, 1).toUpperCase(),
                    ),
                  ),
                  title: Text(
                    '${person['first_name'] ?? ''} ${person['last_name'] ?? ''}'
                        .trim(),
                  ),
                  subtitle: Text(
                    '${_text(person['email'])} · ${_text(person['lead_count'], fallback: '0')} leads',
                  ),
                  trailing: const Icon(Icons.chevron_right),
                  onTap: () async {
                    final id = person['user_id'];
                    if (id is! num) return;
                    await Navigator.push<void>(
                      context,
                      MaterialPageRoute(
                        builder: (_) => TeamMemberLeadsScreen(
                          personId: id.toInt(),
                          name:
                              '${person['first_name'] ?? ''} ${person['last_name'] ?? ''}'
                                  .trim(),
                        ),
                      ),
                    );
                  },
                ),
              );
            },
          ),
        );
      },
    );
  }
}

class TeamMemberLeadsScreen extends StatefulWidget {
  const TeamMemberLeadsScreen({
    required this.personId,
    required this.name,
    super.key,
  });

  final int personId;
  final String name;

  @override
  State<TeamMemberLeadsScreen> createState() => _TeamMemberLeadsScreenState();
}

class _TeamMemberLeadsScreenState extends State<TeamMemberLeadsScreen> {
  late Future<JsonMap> _future;

  String get _path =>
      '/staff/business-manager/sales-persons/${widget.personId}/leads';

  @override
  void initState() {
    super.initState();
    _future = CrmApi.get(_path);
  }

  Future<void> _refresh() async {
    final next = CrmApi.get(_path);
    setState(() {
      _future = next;
    });
    await next;
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(
        title: Text('${widget.name} · Leads'),
        actions: [
          IconButton(
            tooltip: 'Refresh leads',
            onPressed: _refresh,
            icon: const Icon(Icons.refresh),
          ),
        ],
      ),
      body: FutureBuilder<JsonMap>(
        future: _future,
        builder: (context, snapshot) {
          if (snapshot.connectionState != ConnectionState.done &&
              !snapshot.hasData) {
            return const Center(child: CircularProgressIndicator());
          }
          if (snapshot.hasError) {
            return _ErrorPanel(message: '${snapshot.error}', onRetry: _refresh);
          }
          final leads = _records(snapshot.data ?? {}, 'leads');
          if (leads.isEmpty) {
            return const _EmptyPanel(
              icon: Icons.person_search_outlined,
              title: 'No active leads assigned.',
              subtitle: 'This Sales Person has no active assigned leads.',
            );
          }
          return RefreshIndicator(
            onRefresh: _refresh,
            child: ListView.builder(
              physics: const AlwaysScrollableScrollPhysics(),
              padding: const EdgeInsets.all(16),
              itemCount: leads.length,
              itemBuilder: (context, index) {
                final lead = leads[index];
                final company = _text(lead['company'], fallback: 'No company');
                final email = _text(lead['email'], fallback: 'No email');
                return Card(
                  child: ListTile(
                    title: Text(
                      _text(lead['name'], fallback: 'Unnamed lead'),
                      maxLines: 1,
                      overflow: TextOverflow.ellipsis,
                    ),
                    subtitle: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Text('$company · $email'),
                        Text(_text(lead['source'], fallback: 'Unknown source')),
                      ],
                    ),
                  ),
                );
              },
            ),
          );
        },
      ),
    );
  }
}

typedef RecordTap = void Function(JsonMap record);

enum _ReportPeriod { monthly, yearly }

class CompanyReportsScreen extends StatefulWidget {
  const CompanyReportsScreen({super.key});

  @override
  State<CompanyReportsScreen> createState() => _CompanyReportsScreenState();
}

class _CompanyReportsScreenState extends State<CompanyReportsScreen> {
  static const _months = [
    'January',
    'February',
    'March',
    'April',
    'May',
    'June',
    'July',
    'August',
    'September',
    'October',
    'November',
    'December',
  ];

  static final _currencyFormat = NumberFormat.currency(
    locale: 'en_IN',
    symbol: '₹',
    decimalDigits: 2,
  );

  final _monthSearchController = TextEditingController();
  late int _month;
  late int _year;
  late _ReportPeriod _period;
  bool _isLoading = true;
  String? _error;
  List<JsonMap> _sales = const [];
  JsonMap? _yearlyReport;
  int _requestVersion = 0;

  @override
  void initState() {
    super.initState();
    final istNow = DateTime.now().toUtc().add(
      const Duration(hours: 5, minutes: 30),
    );
    _month = istNow.month;
    _year = istNow.year;
    _period = _ReportPeriod.monthly;
    _load();
  }

  @override
  void dispose() {
    _monthSearchController.dispose();
    super.dispose();
  }

  Future<void> _load() async {
    final requestVersion = ++_requestVersion;
    setState(() {
      _isLoading = true;
      _error = null;
    });
    try {
      final monthly = _period == _ReportPeriod.monthly;
      final response = await CrmApi.get(
        monthly
            ? '/admin/company-reports/monthly-sales'
            : '/admin/company-reports/yearly-sales',
        query: {'year': '$_year', if (monthly) 'month': '$_month'},
      );
      final sales = monthly ? _reportList(response['sales'], 'sales') : null;
      final yearlyReport = monthly ? null : _reportMap(response);
      if (!mounted || requestVersion != _requestVersion) return;
      setState(() {
        _sales = sales ?? const [];
        _yearlyReport = yearlyReport;
      });
    } catch (error) {
      if (!mounted || requestVersion != _requestVersion) return;
      setState(() {
        _error = '$error';
        _sales = const [];
        _yearlyReport = null;
      });
    } finally {
      if (mounted && requestVersion == _requestVersion) {
        setState(() => _isLoading = false);
      }
    }
  }

  List<JsonMap> _reportList(dynamic value, String field) {
    if (value is! List) {
      throw FormatException('The server returned an invalid $field report.');
    }
    return value.map((item) {
      if (item is! Map) {
        throw FormatException('The server returned an invalid $field record.');
      }
      return item.map((key, value) => MapEntry('$key', value));
    }).toList();
  }

  JsonMap _reportMap(dynamic value) {
    if (value is! Map ||
        value['summary'] is! Map ||
        value['monthly_breakdown'] is! List) {
      throw const FormatException(
        'The server returned an invalid yearly report.',
      );
    }
    final summary = value['summary'] as Map;
    final monthlyBreakdown = _reportList(
      value['monthly_breakdown'],
      'monthly breakdown',
    );
    return {
      'year': value['year'],
      'summary': summary.map((key, item) => MapEntry('$key', item)),
      'monthly_breakdown': monthlyBreakdown,
    };
  }

  int _reportCount(dynamic value) {
    if (value is num) return value.toInt();
    final parsed = int.tryParse('$value');
    if (parsed == null) {
      throw FormatException('The report contains an invalid count: $value');
    }
    return parsed;
  }

  String _reportMoney(dynamic value) {
    final amount = value is num ? value.toDouble() : double.tryParse('$value');
    if (amount == null) {
      throw FormatException('The report contains an invalid amount: $value');
    }
    return _currencyFormat.format(amount);
  }

  @override
  Widget build(BuildContext context) {
    return RefreshIndicator(
      onRefresh: _load,
      child: ListView(
        physics: const AlwaysScrollableScrollPhysics(),
        padding: const EdgeInsets.all(16),
        children: [
          Text(
            'Company Reports',
            style: Theme.of(
              context,
            ).textTheme.headlineSmall?.copyWith(fontWeight: FontWeight.w700),
          ),
          const SizedBox(height: 16),
          SegmentedButton<_ReportPeriod>(
            segments: const [
              ButtonSegment(
                value: _ReportPeriod.monthly,
                label: Text('Monthly'),
              ),
              ButtonSegment(value: _ReportPeriod.yearly, label: Text('Yearly')),
            ],
            selected: {_period},
            onSelectionChanged: (selection) {
              final period = selection.first;
              if (period == _period) return;
              setState(() => _period = period);
              _load();
            },
          ),
          const SizedBox(height: 14),
          Row(
            children: [
              if (_period == _ReportPeriod.monthly) ...[
                Expanded(
                  child: DropdownButtonFormField<int>(
                    initialValue: _month,
                    isExpanded: true,
                    decoration: const InputDecoration(
                      labelText: 'Month',
                      border: OutlineInputBorder(),
                    ),
                    items: List.generate(
                      _months.length,
                      (index) => DropdownMenuItem(
                        value: index + 1,
                        child: Text(_months[index]),
                      ),
                    ),
                    onChanged: (value) {
                      if (value != null) setState(() => _month = value);
                    },
                  ),
                ),
                const SizedBox(width: 10),
              ],
              Expanded(
                child: DropdownButtonFormField<int>(
                  initialValue: _year,
                  isExpanded: true,
                  decoration: const InputDecoration(
                    labelText: 'Year',
                    border: OutlineInputBorder(),
                  ),
                  items: List.generate(11, (index) => _yearOption(index)),
                  onChanged: (value) {
                    if (value != null) setState(() => _year = value);
                  },
                ),
              ),
            ],
          ),
          const SizedBox(height: 12),
          Align(
            alignment: Alignment.centerRight,
            child: FilledButton.icon(
              onPressed: _isLoading ? null : _load,
              icon: const Icon(Icons.search),
              label: const Text('Search'),
            ),
          ),
          const SizedBox(height: 12),
          if (_isLoading)
            const Padding(
              padding: EdgeInsets.all(28),
              child: Center(child: CircularProgressIndicator()),
            )
          else if (_error != null)
            _reportError()
          else if (_period == _ReportPeriod.monthly)
            _monthlyContent()
          else
            _yearlyContent(),
        ],
      ),
    );
  }

  DropdownMenuItem<int> _yearOption(int index) {
    final currentYear = DateTime.now()
        .toUtc()
        .add(const Duration(hours: 5, minutes: 30))
        .year;
    final year = currentYear - index;
    return DropdownMenuItem(value: year, child: Text('$year'));
  }

  Widget _reportError() {
    return Card(
      child: Padding(
        padding: const EdgeInsets.all(18),
        child: Column(
          children: [
            Icon(
              Icons.cloud_off_outlined,
              color: Theme.of(context).colorScheme.error,
              size: 36,
            ),
            const SizedBox(height: 10),
            Text(
              _error!,
              textAlign: TextAlign.center,
              style: TextStyle(color: Theme.of(context).colorScheme.error),
            ),
            const SizedBox(height: 10),
            OutlinedButton.icon(
              onPressed: _load,
              icon: const Icon(Icons.refresh),
              label: const Text('Retry'),
            ),
          ],
        ),
      ),
    );
  }

  Widget _monthlyContent() {
    if (_sales.isEmpty) {
      return Padding(
        padding: const EdgeInsets.all(28),
        child: Column(
          children: [
            const Icon(Icons.inbox_outlined, size: 40),
            const SizedBox(height: 10),
            Text('No sales for ${_months[_month - 1]} $_year.'),
          ],
        ),
      );
    }
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Text(
          '${_months[_month - 1]} $_year · ${_sales.length} sales',
          style: Theme.of(
            context,
          ).textTheme.titleMedium?.copyWith(fontWeight: FontWeight.w700),
        ),
        const SizedBox(height: 8),
        ..._sales.map(_saleCard),
      ],
    );
  }

  Widget _saleCard(JsonMap sale) {
    final saleId = _reportCount(sale['sale_id']);
    final product = _text(sale['product_name'], fallback: 'Unknown product');
    final paid = _reportMoney(sale['sale_paid']);
    return Card(
      margin: const EdgeInsets.only(bottom: 8),
      child: ExpansionTile(
        key: PageStorageKey('company-report-sale-$saleId'),
        tilePadding: const EdgeInsets.symmetric(horizontal: 14, vertical: 3),
        childrenPadding: const EdgeInsets.fromLTRB(14, 0, 14, 14),
        title: Text(
          'Product: $product',
          maxLines: 2,
          overflow: TextOverflow.ellipsis,
          style: const TextStyle(fontWeight: FontWeight.w700),
        ),
        subtitle: Text('Sale ID: $saleId · Payment: $paid'),
        children: [
          _reportField('Sale ID', '$saleId'),
          _reportField('Product', product),
          _reportField('Sale Source', _text(sale['sale_source'])),
          _reportField('Sale Price', _reportMoney(sale['sale_price'])),
          _reportField('Discount', _reportMoney(sale['sale_discount'])),
          _reportField('Payment', paid),
          _reportField(
            'Sale Date & Time',
            _formatCrmDate(
              sale['created_at'],
              sale['timestamp_metadata'],
              'created_at',
            ),
          ),
          _reportField('Sale Status', _text(sale['sale_status'])),
          _reportField('Payment Status', _text(sale['payment_status'])),
        ],
      ),
    );
  }

  Widget _yearlyContent() {
    final report = _yearlyReport!;
    final summary = report['summary'] as JsonMap;
    final months = report['monthly_breakdown'] as List<JsonMap>;
    final salesCount = _reportCount(summary['sales_count']);
    final metrics = [
      ('Total Revenue', _reportMoney(summary['total_revenue'])),
      ('Sales Count', '$salesCount'),
      ('Draft Sales', '${_reportCount(summary['draft_sales'])}'),
      ('Confirmed Sales', '${_reportCount(summary['confirmed_sales'])}'),
      ('Completed Sales', '${_reportCount(summary['completed_sales'])}'),
      ('Cancelled Sales', '${_reportCount(summary['cancelled_sales'])}'),
      ('Paid Sales', '${_reportCount(summary['paid_sales'])}'),
      ('Paid Amount', _reportMoney(summary['paid_amount'])),
      ('Outstanding Amount', _reportMoney(summary['outstanding_amount'])),
    ];
    final maxRevenue = months
        .map((month) => double.parse('${month['total_revenue']}'))
        .fold<double>(0, (maximum, value) => value > maximum ? value : maximum);
    final filteredMonths = _matchingMonths(months);
    final year = _reportCount(report['year']);

    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Text(
          '$year Annual Summary',
          style: Theme.of(
            context,
          ).textTheme.titleMedium?.copyWith(fontWeight: FontWeight.w700),
        ),
        const SizedBox(height: 8),
        LayoutBuilder(
          builder: (context, constraints) {
            final width = (constraints.maxWidth - 10) / 2;
            return Wrap(
              spacing: 10,
              runSpacing: 10,
              children: metrics
                  .map(
                    (metric) => SizedBox(
                      width: width,
                      child: _metricCard(metric.$1, metric.$2),
                    ),
                  )
                  .toList(),
            );
          },
        ),
        const Padding(
          padding: EdgeInsets.symmetric(vertical: 10),
          child: Text(
            'Total Revenue uses the existing CRM dashboard definition: sale '
            'prices summed across all sale statuses.',
            style: TextStyle(fontSize: 12),
          ),
        ),
        if (salesCount == 0)
          Padding(
            padding: const EdgeInsets.symmetric(vertical: 20),
            child: Center(child: Text('No sales for $year.')),
          )
        else ...[
          Text(
            'Monthly breakdown',
            style: Theme.of(
              context,
            ).textTheme.titleMedium?.copyWith(fontWeight: FontWeight.w700),
          ),
          const SizedBox(height: 8),
          TextField(
            key: const ValueKey('company-reports-month-search'),
            controller: _monthSearchController,
            onChanged: (_) => setState(() {}),
            decoration: InputDecoration(
              hintText: 'Search month...',
              prefixIcon: const Icon(Icons.search),
              isDense: true,
              suffixIcon: _monthSearchController.text.isEmpty
                  ? null
                  : IconButton(
                      tooltip: 'Clear month search',
                      onPressed: () {
                        _monthSearchController.clear();
                        setState(() {});
                      },
                      icon: const Icon(Icons.close),
                    ),
            ),
          ),
          const SizedBox(height: 8),
          if (filteredMonths.isEmpty)
            const Padding(
              padding: EdgeInsets.symmetric(vertical: 20),
              child: Center(child: Text('No matching month found')),
            )
          else
            ...filteredMonths.map((month) => _monthCard(month, maxRevenue)),
        ],
      ],
    );
  }

  List<JsonMap> _matchingMonths(List<JsonMap> months) {
    final query = _monthSearchController.text.trim().toLowerCase();
    if (query.isEmpty) return months;
    return months.where((month) {
      final name = _monthName(_reportCount(month['month'])).toLowerCase();
      return name.contains(query) || name.substring(0, 3).contains(query);
    }).toList();
  }

  Widget _metricCard(String label, String value) {
    return Card(
      margin: EdgeInsets.zero,
      child: Padding(
        padding: const EdgeInsets.all(12),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text(label, style: Theme.of(context).textTheme.bodySmall),
            const SizedBox(height: 5),
            Text(
              value,
              maxLines: 2,
              overflow: TextOverflow.ellipsis,
              style: Theme.of(
                context,
              ).textTheme.titleSmall?.copyWith(fontWeight: FontWeight.w700),
            ),
          ],
        ),
      ),
    );
  }

  Widget _monthCard(JsonMap month, double maxRevenue) {
    final monthNumber = _reportCount(month['month']);
    final monthName = _monthName(monthNumber);
    final revenue = double.parse('${month['total_revenue']}');
    final progress = maxRevenue <= 0 ? 0.0 : revenue / maxRevenue;
    return Card(
      margin: const EdgeInsets.only(bottom: 8),
      child: Column(
        children: [
          ExpansionTile(
            key: PageStorageKey('company-report-month-$monthNumber'),
            tilePadding: const EdgeInsets.symmetric(horizontal: 14),
            title: Text(
              monthName,
              style: const TextStyle(fontWeight: FontWeight.w700),
            ),
            subtitle: Text(
              'Sales: ${_reportCount(month['sales_count'])} · '
              'Revenue: ${_reportMoney(month['total_revenue'])}',
            ),
            childrenPadding: const EdgeInsets.fromLTRB(14, 0, 14, 12),
            children: [
              _reportField(
                'Sales Count',
                '${_reportCount(month['sales_count'])}',
              ),
              _reportField(
                'Draft Sales',
                '${_reportCount(month['draft_sales'])}',
              ),
              _reportField(
                'Confirmed Sales',
                '${_reportCount(month['confirmed_sales'])}',
              ),
              _reportField(
                'Completed Sales',
                '${_reportCount(month['completed_sales'])}',
              ),
              _reportField(
                'Cancelled Sales',
                '${_reportCount(month['cancelled_sales'])}',
              ),
              _reportField(
                'Paid Sales',
                '${_reportCount(month['paid_sales'])}',
              ),
              _reportField(
                'Total Revenue',
                _reportMoney(month['total_revenue']),
              ),
              _reportField('Paid Amount', _reportMoney(month['paid_amount'])),
              _reportField(
                'Outstanding Amount',
                _reportMoney(month['outstanding_amount']),
              ),
            ],
          ),
          Padding(
            padding: const EdgeInsets.fromLTRB(14, 0, 14, 12),
            child: Semantics(
              label: 'Revenue relative to the highest month',
              child: LinearProgressIndicator(value: progress),
            ),
          ),
        ],
      ),
    );
  }

  String _monthName(int monthNumber) {
    final monthIndex = monthNumber - 1;
    if (monthIndex < 0 || monthIndex >= _months.length) {
      throw FormatException(
        'The report contains an invalid month: $monthNumber',
      );
    }
    return _months[monthIndex];
  }

  Widget _reportField(String label, String value) {
    return Padding(
      padding: const EdgeInsets.only(top: 7),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Expanded(
            flex: 2,
            child: Text(
              label,
              style: const TextStyle(fontWeight: FontWeight.w600),
            ),
          ),
          const SizedBox(width: 8),
          Expanded(flex: 3, child: Text(value, textAlign: TextAlign.end)),
        ],
      ),
    );
  }
}

class ApiRecordsScreen extends StatefulWidget {
  const ApiRecordsScreen({
    required this.path,
    required this.keyName,
    this.query,
    this.onOpenRecord,
    super.key,
  });

  final String path;
  final String keyName;
  final Map<String, String>? query;
  final RecordTap? onOpenRecord;

  @override
  State<ApiRecordsScreen> createState() => _ApiRecordsScreenState();
}

class _ApiRecordsScreenState extends State<ApiRecordsScreen> {
  late Future<JsonMap> _future;

  @override
  void initState() {
    super.initState();
    _future = CrmApi.get(widget.path, query: widget.query);
  }

  Future<void> _reload() async {
    final future = CrmApi.get(widget.path, query: widget.query);
    setState(() {
      _future = future;
    });
    await future;
  }

  @override
  Widget build(BuildContext context) {
    return FutureBuilder<JsonMap>(
      future: _future,
      builder: (context, snapshot) {
        if (snapshot.connectionState != ConnectionState.done &&
            !snapshot.hasData) {
          return const Center(child: CircularProgressIndicator());
        }
        if (snapshot.hasError) {
          return _ErrorPanel(message: '${snapshot.error}', onRetry: _reload);
        }
        final response = snapshot.data ?? {};
        final value = response[widget.keyName];
        final records = value is Map
            ? [value.map((key, item) => MapEntry('$key', item))]
            : _records(response, widget.keyName);
        if (widget.keyName.isEmpty) {
          return _ApiResponseView(data: response);
        }
        final status = response['configured'];
        if (status is bool) {
          return ListView(
            padding: const EdgeInsets.all(18),
            children: [
              Card(
                child: ListTile(
                  leading: Icon(
                    status ? Icons.check_circle_outline : Icons.info_outline,
                    color: status
                        ? Theme.of(context).colorScheme.primary
                        : Theme.of(context).colorScheme.tertiary,
                  ),
                  title: Text(status ? 'Provider ready' : 'Provider not ready'),
                  subtitle: Text(_text(response['message'], fallback: '')),
                ),
              ),
              ...response.entries
                  .where((entry) => entry.key != 'message')
                  .map(
                    (entry) => _RecordCard(record: {entry.key: entry.value}),
                  ),
            ],
          );
        }
        if (records.isEmpty) {
          return _EmptyPanel(
            icon: Icons.inbox_outlined,
            title: 'No ${_humanize(widget.keyName).toLowerCase()} to show',
            subtitle: 'There are no records available from the CRM API.',
          );
        }
        return RefreshIndicator(
          onRefresh: _reload,
          child: ListView.separated(
            padding: const EdgeInsets.all(16),
            itemCount: records.length,
            separatorBuilder: (_, _) => const SizedBox(height: 8),
            itemBuilder: (context, index) => InkWell(
              borderRadius: BorderRadius.circular(18),
              onTap: widget.onOpenRecord == null
                  ? null
                  : () => widget.onOpenRecord!(records[index]),
              child: _RecordCard(record: records[index]),
            ),
          ),
        );
      },
    );
  }
}

class ModuleDefinition {
  const ModuleDefinition({
    required this.title,
    required this.subtitle,
    required this.icon,
    required this.path,
    required this.keyName,
    this.query,
  });

  final String title;
  final String subtitle;
  final IconData icon;
  final String path;
  final String keyName;
  final Map<String, String>? query;
}

class MoreScreen extends StatelessWidget {
  const MoreScreen({
    required this.role,
    required this.user,
    required this.onSignOut,
    super.key,
  });

  final int role;
  final JsonMap user;
  final VoidCallback onSignOut;

  List<ModuleDefinition> get modules {
    if (role == 1) {
      return [
        ModuleDefinition(
          title: 'Sales',
          subtitle: 'Invoices and sales pipeline',
          icon: Icons.trending_up,
          path: '/admin/sales',
          keyName: 'sales',
        ),
        ModuleDefinition(
          title: 'Products',
          subtitle: 'Product catalog',
          icon: Icons.inventory_2_outlined,
          path: '/admin/products',
          keyName: 'products',
        ),
        ModuleDefinition(
          title: 'Social media posts',
          subtitle: 'Published post registry',
          icon: Icons.share_outlined,
          path: '/admin/social-media-posts',
          keyName: 'social_media_posts',
        ),
        ModuleDefinition(
          title: 'Sales Persons',
          subtitle: 'Sales team administration',
          icon: Icons.groups_outlined,
          path: '/admin/sales-persons',
          keyName: 'sales_persons',
        ),
        ModuleDefinition(
          title: 'Business Managers',
          subtitle: 'Manager administration',
          icon: Icons.supervisor_account_outlined,
          path: '/admin/business-managers',
          keyName: 'business_managers',
        ),
        ModuleDefinition(
          title: 'Company reports',
          subtitle: 'Monthly and yearly sales reports',
          icon: Icons.analytics_outlined,
          path: '/admin/company-reports/monthly-sales',
          keyName: 'sales',
        ),
        const ModuleDefinition(
          title: 'Payments',
          subtitle: 'Sales and payment records',
          icon: Icons.currency_rupee,
          path: '/admin/payments',
          keyName: 'payments',
        ),
        ModuleDefinition(
          title: 'Email',
          subtitle: 'Provider readiness',
          icon: Icons.email_outlined,
          path: '/email/status',
          keyName: '',
        ),
        ModuleDefinition(
          title: 'Facebook integration',
          subtitle: 'Connected Pages and publishing',
          icon: Icons.facebook,
          path: '/admin/settings/integrations/facebook',
          keyName: 'accounts',
        ),
        ModuleDefinition(
          title: 'Instagram integration',
          subtitle: 'Connected accounts and media',
          icon: Icons.camera_alt_outlined,
          path: '/admin/settings/integrations/instagram',
          keyName: 'accounts',
        ),
        ModuleDefinition(
          title: 'Google Business reviews',
          subtitle: 'View and sync connected business reviews',
          icon: Icons.star_outline,
          path: '/api/google/reviews',
          keyName: 'reviews',
        ),
        ModuleDefinition(
          title: 'Admin profile',
          subtitle: 'Profile and contact details',
          icon: Icons.manage_accounts_outlined,
          path: '/admin/settings/profile',
          keyName: 'profile',
        ),
      ];
    }
    if (role == 2) {
      return const [
        ModuleDefinition(
          title: 'Team tasks',
          subtitle: 'Assigned team work',
          icon: Icons.task_alt_outlined,
          path: '/business-manager/tasks',
          keyName: 'tasks',
        ),
      ];
    }
    return const [
      ModuleDefinition(
        title: 'Email status',
        subtitle: 'Check email delivery readiness',
        icon: Icons.email_outlined,
        path: '/email/status',
        keyName: '',
      ),
      ModuleDefinition(
        title: 'Email history',
        subtitle: 'Previously sent lead email',
        icon: Icons.mark_email_read_outlined,
        path: '/email/history',
        keyName: 'history',
      ),
      ModuleDefinition(
        title: 'Notifications',
        subtitle: 'Lead assignment and task updates',
        icon: Icons.notifications_outlined,
        path: '/sales-person/notifications',
        keyName: 'notifications',
        query: {'unread_only': 'false', 'limit': '100'},
      ),
    ];
  }

  @override
  Widget build(BuildContext context) {
    final name = '${user['first_name'] ?? ''} ${user['last_name'] ?? ''}'
        .trim();
    return ListView(
      padding: const EdgeInsets.fromLTRB(16, 4, 16, 24),
      children: [
        Card(
          child: ListTile(
            leading: CircleAvatar(
              child: Text(name.isEmpty ? 'U' : name.substring(0, 1)),
            ),
            title: Text(name.isEmpty ? 'CRM account' : name),
            subtitle: Text(switch (role) {
              1 => 'Administrator',
              2 => 'Business Manager',
              _ => 'Sales Person',
            }),
          ),
        ),
        const Padding(
          padding: EdgeInsets.fromLTRB(4, 18, 0, 10),
          child: Text(
            'CRM modules',
            style: TextStyle(fontSize: 18, fontWeight: FontWeight.w700),
          ),
        ),
        ...modules.map(
          (module) => Card(
            child: ListTile(
              leading: Icon(
                module.icon,
                color: Theme.of(context).colorScheme.primary,
              ),
              title: Text(module.title),
              subtitle: Text(module.subtitle),
              trailing: const Icon(Icons.chevron_right),
              onTap: () => Navigator.of(context).push(
                MaterialPageRoute<void>(
                  builder: (_) =>
                      ModuleScreen(module: module, role: role, user: user),
                ),
              ),
            ),
          ),
        ),
        const SizedBox(height: 12),
        OutlinedButton.icon(
          onPressed: onSignOut,
          icon: const Icon(Icons.logout),
          label: const Text('Sign out'),
          style: OutlinedButton.styleFrom(
            foregroundColor: Theme.of(context).colorScheme.error,
          ),
        ),
        const SizedBox(height: 12),
        Text(
          'Connected API · ${CrmApi.baseUrl}',
          textAlign: TextAlign.center,
          style: Theme.of(context).textTheme.labelSmall,
        ),
      ],
    );
  }
}

class ModuleScreen extends StatelessWidget {
  const ModuleScreen({
    required this.module,
    required this.role,
    required this.user,
    this.embedded = false,
    super.key,
  });

  final ModuleDefinition module;
  final int role;
  final JsonMap user;
  final bool embedded;

  @override
  Widget build(BuildContext context) {
    final workflow = CrmModuleWorkflow(
      path: module.path,
      role: role,
      user: user,
      query: module.query,
    );
    if (embedded) return workflow;
    return Scaffold(
      appBar: AppBar(title: Text(module.title)),
      body: workflow,
    );
  }
}

class _ApiResponseView extends StatelessWidget {
  const _ApiResponseView({required this.data});

  final JsonMap data;

  @override
  Widget build(BuildContext context) {
    final entries = data.entries.toList();
    return ListView(
      padding: const EdgeInsets.all(16),
      children: [
        if (entries.isEmpty)
          const _EmptyPanel(
            icon: Icons.inbox_outlined,
            title: 'No status information',
            subtitle: 'The API returned no data for this view.',
          ),
        ...entries.map((entry) {
          final value = entry.value;
          if (value is Map) {
            return Padding(
              padding: const EdgeInsets.only(bottom: 8),
              child: _RecordCard(
                record: value.map(
                  (key, item) => MapEntry('${entry.key} · $key', item),
                ),
              ),
            );
          }
          if (value is List) {
            return _DataSection(
              title: _humanize(entry.key),
              records: value
                  .whereType<Map>()
                  .map(
                    (item) => item.map(
                      (key, itemValue) => MapEntry('$key', itemValue),
                    ),
                  )
                  .toList(),
            );
          }
          return Card(
            child: ListTile(
              title: Text(_humanize(entry.key)),
              subtitle: Text(_text(value)),
            ),
          );
        }),
      ],
    );
  }
}

class _ErrorPanel extends StatelessWidget {
  const _ErrorPanel({required this.message, required this.onRetry});

  final String message;
  final VoidCallback onRetry;

  @override
  Widget build(BuildContext context) {
    return ListView(
      padding: const EdgeInsets.all(28),
      children: [
        const SizedBox(height: 48),
        Icon(
          Icons.cloud_off_outlined,
          size: 40,
          color: Theme.of(context).colorScheme.error,
        ),
        const SizedBox(height: 14),
        Text(
          message,
          textAlign: TextAlign.center,
          style: TextStyle(color: Theme.of(context).colorScheme.error),
        ),
        const SizedBox(height: 14),
        Center(
          child: OutlinedButton.icon(
            onPressed: onRetry,
            icon: const Icon(Icons.refresh),
            label: const Text('Retry'),
          ),
        ),
      ],
    );
  }
}

class _EmptyPanel extends StatelessWidget {
  const _EmptyPanel({
    required this.icon,
    required this.title,
    required this.subtitle,
  });

  final IconData icon;
  final String title;
  final String subtitle;

  @override
  Widget build(BuildContext context) {
    return Center(
      child: Padding(
        padding: const EdgeInsets.all(30),
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            Icon(icon, size: 42, color: Theme.of(context).colorScheme.outline),
            const SizedBox(height: 12),
            Text(title, style: Theme.of(context).textTheme.titleMedium),
            const SizedBox(height: 5),
            Text(
              subtitle,
              textAlign: TextAlign.center,
              style: Theme.of(context).textTheme.bodySmall,
            ),
          ],
        ),
      ),
    );
  }
}
