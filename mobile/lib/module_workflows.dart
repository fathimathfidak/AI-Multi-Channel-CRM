import 'dart:async';
import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:image_picker/image_picker.dart';
import 'package:intl/intl.dart';
import 'package:url_launcher/url_launcher.dart';

import 'api.dart';
import 'crm_screens.dart';

typedef _Map = Map<String, dynamic>;

String _value(dynamic value, [String empty = '—']) =>
    value == null || '$value'.trim().isEmpty ? empty : '$value';

List<_Map> _list(_Map data, String key) {
  final value = data[key];
  if (value is! List) return const [];
  return value
      .whereType<Map>()
      .map((item) => item.map((key, value) => MapEntry('$key', value)))
      .toList();
}

int? _id(dynamic value) =>
    value is num ? value.toInt() : int.tryParse('$value');

void _error(BuildContext context, Object error) {
  ScaffoldMessenger.of(context).showSnackBar(
    SnackBar(
      content: Text('$error'),
      backgroundColor: Theme.of(context).colorScheme.error,
    ),
  );
}

class CrmModuleWorkflow extends StatelessWidget {
  const CrmModuleWorkflow({
    required this.path,
    required this.role,
    required this.user,
    this.query,
    super.key,
  });

  final String path;
  final int role;
  final Map<String, dynamic> user;
  final Map<String, String>? query;

  @override
  Widget build(BuildContext context) {
    if (path == '/admin/sales' && role == 1) {
      return const SalesManagementScreen();
    }
    if (path == '/admin/payments' && role == 1) {
      return const PaymentsManagementScreen();
    }
    if (path == '/admin/products' && role == 1) {
      return const ProductManagementScreen();
    }
    if (path == '/admin/company-reports/monthly-sales' && role == 1) {
      return const CompanyReportsScreen();
    }
    if ((path == '/admin/sales-persons' ||
            path == '/admin/business-managers') &&
        role == 1) {
      return StaffManagementScreen(
        businessManagers: path.contains('business-managers'),
      );
    }
    if (path == '/sales-person/notifications' && role == 3) {
      return const NotificationsScreen();
    }
    if (path == '/email/status' || path == '/email/history') {
      return const EmailWorkspaceScreen();
    }
    if (path == '/api/google/reviews' && role == 1) {
      return const GoogleReviewsScreen();
    }
    if (path == '/admin/social-media-posts' && role == 1) {
      return const SocialPostsScreen();
    }
    if (path == '/admin/settings/integrations/facebook' && role == 1) {
      return const SocialIntegrationScreen(platform: 'Facebook');
    }
    if (path == '/admin/settings/integrations/instagram' && role == 1) {
      return const SocialIntegrationScreen(platform: 'Instagram');
    }
    if (path == '/admin/settings/profile' && role == 1) {
      return const AdminProfileScreen();
    }
    return ApiRecordsScreen(path: path, keyName: _keyFor(path), query: query);
  }

  String _keyFor(String path) {
    if (path.endsWith('/monthly-sales')) return 'sales';
    if (path.endsWith('/social-media-posts')) return 'social_media_posts';
    if (path.endsWith('/sales-persons')) return 'sales_persons';
    if (path.endsWith('/business-managers')) return 'business_managers';
    if (path.endsWith('/products')) return 'products';
    if (path.endsWith('/sales')) return 'sales';
    return '';
  }
}

class SalesManagementScreen extends StatefulWidget {
  const SalesManagementScreen({super.key});

  @override
  State<SalesManagementScreen> createState() => _SalesManagementScreenState();
}

class _SalesFilterSelection {
  const _SalesFilterSelection({
    required this.saleStatus,
    required this.paymentStatus,
    required this.paymentMethod,
    this.clear = false,
  });

  final String saleStatus;
  final String paymentStatus;
  final String paymentMethod;
  final bool clear;
}

class _SalesPipelineResult {
  const _SalesPipelineResult({this.data, this.error});

  final _Map? data;
  final Object? error;
}

class _SalesManagementScreenState extends State<SalesManagementScreen> {
  late Future<_Map> _future;
  late Future<_SalesPipelineResult> _pipelineFuture;
  _Map _options = {};
  bool _optionsLoaded = false;
  final _searchController = TextEditingController();
  final Set<int> _locallyHiddenSales = {};
  String _saleStatus = '';
  String _paymentStatus = '';
  String _paymentMethod = '';

  @override
  void initState() {
    super.initState();
    _future = _load();
    _pipelineFuture = _loadPipeline();
  }

  @override
  void dispose() {
    _searchController.dispose();
    super.dispose();
  }

  Future<_Map> _load() async {
    final results = await Future.wait([
      CrmApi.get('/admin/sales'),
      CrmApi.get('/admin/sales/options'),
    ]);
    final sales = results.first['sales'];
    if (sales is! List || sales.any((sale) => sale is! Map)) {
      throw const FormatException(
        'The Sales response did not contain a valid sales list.',
      );
    }
    for (final key in [
      'products',
      'leads',
      'sale_statuses',
      'payment_statuses',
    ]) {
      final options = results[1][key];
      if (options is! List || options.any((option) => option is! Map)) {
        throw FormatException(
          'The Sales options response did not contain a valid $key list.',
        );
      }
    }
    _options = results[1];
    _optionsLoaded = true;
    return results.first;
  }

  Future<_SalesPipelineResult> _loadPipeline() async {
    try {
      final data = await CrmApi.get('/admin/sales/pipeline');
      for (final key in [
        'total_leads',
        'draft_sales',
        'confirmed_sales',
        'completed_sales',
        'cancelled_sales',
      ]) {
        if (data[key] is! num) {
          throw FormatException(
            'The Sales pipeline response did not contain "$key".',
          );
        }
      }
      return _SalesPipelineResult(data: data);
    } catch (error) {
      return _SalesPipelineResult(error: error);
    }
  }

  Future<void> _refresh() async {
    final next = _load();
    final nextPipeline = _loadPipeline();
    setState(() {
      _future = next;
      _pipelineFuture = nextPipeline;
      _locallyHiddenSales.clear();
    });
    await next;
  }

  Future<void> _edit(_Map? sale) async {
    try {
      if (!_optionsLoaded) await _load();
      if (!mounted) return;
      final id = sale == null ? null : _id(sale['sale_id']);
      final result = await Navigator.of(context).push<_Map>(
        MaterialPageRoute(
          builder: (_) => _SaleForm(
            options: _options,
            sale: sale,
            onSave: (payload) => id == null
                ? CrmApi.post('/admin/sales', body: payload)
                : CrmApi.patch('/admin/sales/$id', body: payload),
          ),
        ),
      );
      if (result == null) return;
      await _refresh();
      if (mounted) {
        final message = id == null
            ? 'Sale created · Invoice ${_value(result['invoice_id'])}'
            : 'Sale updated.';
        ScaffoldMessenger.of(
          context,
        ).showSnackBar(SnackBar(content: Text(message)));
      }
    } catch (error) {
      if (mounted) _error(context, error);
    }
  }

  List<_Map> _filteredSales(List<_Map> sales) {
    final query = _searchController.text.trim().toLowerCase();
    return sales.where((sale) {
      if (_locallyHiddenSales.contains(_id(sale['sale_id']))) return false;
      final matchesSearch =
          query.isEmpty ||
          sale.values.any((value) => '$value'.toLowerCase().contains(query));
      return matchesSearch &&
          (_saleStatus.isEmpty || '${sale['sale_status']}' == _saleStatus) &&
          (_paymentStatus.isEmpty ||
              '${sale['payment_status']}' == _paymentStatus) &&
          (_paymentMethod.isEmpty ||
              '${sale['payment_method'] ?? ''}' == _paymentMethod);
    }).toList();
  }

  List<String> _availablePaymentMethods(List<_Map> sales) => sales
      .map((sale) => '${sale['payment_method'] ?? ''}')
      .where((method) => method.isNotEmpty)
      .toSet()
      .toList();

  Future<void> _showFilters(
    List<_Map> saleStatuses,
    List<_Map> paymentStatuses,
    List<String> paymentMethods,
  ) async {
    var saleStatus = _saleStatus;
    var paymentStatus = _paymentStatus;
    var paymentMethod = _paymentMethod;
    final result = await showModalBottomSheet<_SalesFilterSelection>(
      context: context,
      isScrollControlled: true,
      useSafeArea: true,
      builder: (context) => StatefulBuilder(
        builder: (context, setSheetState) => Padding(
          padding: EdgeInsets.fromLTRB(
            20,
            18,
            20,
            20 + MediaQuery.viewInsetsOf(context).bottom,
          ),
          child: SingleChildScrollView(
            child: Column(
              mainAxisSize: MainAxisSize.min,
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                Text(
                  'Filter sales',
                  style: Theme.of(context).textTheme.titleLarge,
                ),
                const SizedBox(height: 16),
                _filterDropdown(
                  keyName: 'sale-filter-status',
                  label: 'Sale Status',
                  value: saleStatus,
                  options: saleStatuses,
                  statusLabels: true,
                  onChanged: (value) =>
                      setSheetState(() => saleStatus = value ?? ''),
                ),
                const SizedBox(height: 12),
                _filterDropdown(
                  keyName: 'sale-filter-payment-status',
                  label: 'Payment Status',
                  value: paymentStatus,
                  options: paymentStatuses,
                  onChanged: (value) =>
                      setSheetState(() => paymentStatus = value ?? ''),
                ),
                const SizedBox(height: 12),
                DropdownButtonFormField<String>(
                  key: const ValueKey('sale-filter-payment-method'),
                  initialValue: paymentMethod,
                  decoration: const InputDecoration(
                    labelText: 'Payment Method',
                  ),
                  items: [
                    const DropdownMenuItem(
                      value: '',
                      child: Text('All methods'),
                    ),
                    ...paymentMethods.map(
                      (method) =>
                          DropdownMenuItem(value: method, child: Text(method)),
                    ),
                  ],
                  onChanged: (value) =>
                      setSheetState(() => paymentMethod = value ?? ''),
                ),
                const SizedBox(height: 16),
                Row(
                  children: [
                    TextButton(
                      onPressed: () => Navigator.pop(
                        context,
                        const _SalesFilterSelection(
                          saleStatus: '',
                          paymentStatus: '',
                          paymentMethod: '',
                          clear: true,
                        ),
                      ),
                      child: const Text('Clear Filters'),
                    ),
                    const Spacer(),
                    FilledButton(
                      onPressed: () => Navigator.pop(
                        context,
                        _SalesFilterSelection(
                          saleStatus: saleStatus,
                          paymentStatus: paymentStatus,
                          paymentMethod: paymentMethod,
                        ),
                      ),
                      child: const Text('Apply'),
                    ),
                  ],
                ),
              ],
            ),
          ),
        ),
      ),
    );
    if (result == null || !mounted) return;
    setState(() {
      if (result.clear) _searchController.clear();
      _saleStatus = result.saleStatus;
      _paymentStatus = result.paymentStatus;
      _paymentMethod = result.paymentMethod;
    });
  }

  Future<void> _delete(_Map sale) async {
    final saleId = _id(sale['sale_id']);
    if (saleId == null) return;
    final confirmed = await showDialog<bool>(
      context: context,
      builder: (context) => AlertDialog(
        title: Text('Remove sale $saleId from this view?'),
        content: const Text(
          'This only removes the sale from the current view. The existing '
          'Sales API does not provide a delete operation.',
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(context, false),
            child: const Text('Cancel'),
          ),
          FilledButton(
            onPressed: () => Navigator.pop(context, true),
            child: const Text('Remove'),
          ),
        ],
      ),
    );
    if (confirmed != true || !mounted) return;
    setState(() => _locallyHiddenSales.add(saleId));
    ScaffoldMessenger.of(context).showSnackBar(
      const SnackBar(content: Text('Sale removed from this view.')),
    );
  }

  Widget _pipelineSummary() => FutureBuilder<_SalesPipelineResult>(
    future: _pipelineFuture,
    builder: (context, snapshot) {
      if (snapshot.connectionState != ConnectionState.done &&
          !snapshot.hasData) {
        return const Card(
          child: ListTile(
            leading: SizedBox(
              width: 20,
              height: 20,
              child: CircularProgressIndicator(strokeWidth: 2),
            ),
            title: Text('Loading sales pipeline...'),
          ),
        );
      }
      if (snapshot.hasError || snapshot.data?.error != null) {
        return Card(
          child: ListTile(
            leading: const Icon(Icons.cloud_off_outlined),
            title: const Text('Sales pipeline unavailable'),
            subtitle: Text('${snapshot.error ?? snapshot.data?.error}'),
          ),
        );
      }
      return _PipelineSummary(data: snapshot.data?.data ?? {});
    },
  );

  Widget _saleCard(
    _Map sale,
    List<_Map> leads,
    List<_Map> saleStatuses,
    List<_Map> paymentStatuses,
  ) {
    final leadId = _id(sale['lead_id']);
    final lead = leads.where((item) => _id(item['id']) == leadId);
    final leadName = lead.isEmpty ? '' : '${lead.first['name'] ?? ''}';
    final leadCompany = lead.isEmpty ? '' : '${lead.first['company'] ?? ''}';
    final saleStatus = _statusText(
      sale['sale_status'],
      saleStatuses,
      sale: true,
    );
    final paymentStatus = _statusText(sale['payment_status'], paymentStatuses);
    final saleId = _value(sale['sale_id']);
    final invoiceHeader = Text(
      'Invoice ID: ${_value(sale['invoice_id'])}',
      maxLines: 2,
      overflow: TextOverflow.ellipsis,
      style: Theme.of(
        context,
      ).textTheme.titleMedium?.copyWith(fontWeight: FontWeight.w700),
    );
    final paymentBadge = Chip(
      visualDensity: VisualDensity.compact,
      padding: EdgeInsets.zero,
      label: Text(
        'Payment: $paymentStatus',
        maxLines: 1,
        overflow: TextOverflow.ellipsis,
      ),
    );
    return Card(
      clipBehavior: Clip.antiAlias,
      child: ExpansionTile(
        key: PageStorageKey<String>('sale-$saleId'),
        tilePadding: const EdgeInsets.symmetric(horizontal: 12, vertical: 6),
        childrenPadding: const EdgeInsets.fromLTRB(14, 0, 14, 12),
        title: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            LayoutBuilder(
              builder: (context, constraints) {
                if (constraints.maxWidth < 260) {
                  return Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      invoiceHeader,
                      Align(
                        alignment: Alignment.centerRight,
                        child: paymentBadge,
                      ),
                    ],
                  );
                }
                return Row(
                  children: [
                    Expanded(child: invoiceHeader),
                    const SizedBox(width: 8),
                    Flexible(child: paymentBadge),
                  ],
                );
              },
            ),
            const SizedBox(height: 6),
            Row(
              children: [
                Text(
                  'Sale amount',
                  style: Theme.of(context).textTheme.labelMedium,
                ),
                const SizedBox(width: 8),
                Expanded(
                  child: Text(
                    _saleMoney(sale['sale_price']),
                    maxLines: 1,
                    overflow: TextOverflow.ellipsis,
                    textAlign: TextAlign.end,
                    style: Theme.of(context).textTheme.titleLarge?.copyWith(
                      fontWeight: FontWeight.w700,
                      color: Theme.of(context).colorScheme.primary,
                    ),
                  ),
                ),
              ],
            ),
            const SizedBox(height: 4),
            Text(
              'Lead: ${leadName.isEmpty ? '—' : leadName}',
              maxLines: 2,
              overflow: TextOverflow.ellipsis,
            ),
            Text(
              'Product: ${_value(sale['product_name'])}',
              maxLines: 2,
              overflow: TextOverflow.ellipsis,
            ),
          ],
        ),
        children: [
          const Divider(height: 1),
          Padding(
            padding: const EdgeInsets.only(top: 12),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Wrap(
                  spacing: 12,
                  runSpacing: 10,
                  children: [
                    SizedBox(
                      width: 140,
                      child: _SaleDataPoint(label: 'Sale ID', value: saleId),
                    ),
                    SizedBox(
                      width: 140,
                      child: _SaleDataPoint(
                        label: 'Cost price',
                        value: _saleMoney(sale['cost_price']),
                      ),
                    ),
                    SizedBox(
                      width: 140,
                      child: _SaleDataPoint(
                        label: 'Paid amount',
                        value: _saleMoney(sale['sale_paid']),
                      ),
                    ),
                    SizedBox(
                      width: 140,
                      child: _SaleDataPoint(
                        label: 'Due amount',
                        value: _saleMoney(sale['sale_due']),
                      ),
                    ),
                    SizedBox(
                      width: 140,
                      child: _SaleDataPoint(
                        label: 'Sale date',
                        value: _formatSaleDate(sale),
                      ),
                    ),
                    SizedBox(
                      width: 140,
                      child: _SaleDataPoint(
                        label: 'Tax',
                        value: _saleMoney(sale['sale_tax']),
                      ),
                    ),
                    SizedBox(
                      width: 140,
                      child: _SaleDataPoint(
                        label: 'Discount',
                        value: _saleMoney(sale['sale_discount']),
                      ),
                    ),
                    SizedBox(
                      width: 140,
                      child: _SaleDataPoint(
                        label: 'Sale status',
                        value: saleStatus,
                      ),
                    ),
                    SizedBox(
                      width: 140,
                      child: _SaleDataPoint(
                        label: 'Payment method',
                        value: _value(sale['payment_method']),
                      ),
                    ),
                    SizedBox(
                      width: 140,
                      child: _SaleDataPoint(
                        label: 'Lead ID',
                        value: _value(sale['lead_id']),
                      ),
                    ),
                    SizedBox(
                      width: 140,
                      child: _SaleDataPoint(
                        label: 'Product ID',
                        value: _value(sale['product_id']),
                      ),
                    ),
                    SizedBox(
                      width: 140,
                      child: _SaleDataPoint(
                        label: 'Created by',
                        value: _value(sale['created_by']),
                      ),
                    ),
                    if (leadCompany.isNotEmpty)
                      SizedBox(
                        width: 140,
                        child: _SaleDataPoint(
                          label: 'Lead company',
                          value: leadCompany,
                        ),
                      ),
                    if ('${sale['sale_source'] ?? ''}'.isNotEmpty)
                      SizedBox(
                        width: 140,
                        child: _SaleDataPoint(
                          label: 'Sale source',
                          value: '${sale['sale_source']}',
                        ),
                      ),
                  ],
                ),
                const SizedBox(height: 10),
                Text(
                  'Description',
                  style: Theme.of(context).textTheme.bodySmall,
                ),
                Text(_value(sale['description'])),
                Align(
                  alignment: Alignment.centerRight,
                  child: PopupMenuButton<String>(
                    tooltip: 'Actions for sale $saleId',
                    onSelected: (action) {
                      if (action == 'edit') _edit(sale);
                      if (action == 'remove') _delete(sale);
                    },
                    itemBuilder: (_) => [
                      const PopupMenuItem(
                        value: 'edit',
                        child: Text('Edit sale'),
                      ),
                      const PopupMenuItem(
                        value: 'remove',
                        child: Text('Delete'),
                      ),
                    ],
                  ),
                ),
              ],
            ),
          ),
        ],
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      floatingActionButton: FloatingActionButton.extended(
        onPressed: () => _edit(null),
        icon: const Icon(Icons.add),
        label: const Text('Add Sale'),
      ),
      body: RefreshIndicator(
        onRefresh: _refresh,
        child: FutureBuilder<_Map>(
          future: _future,
          builder: (context, snapshot) {
            if (snapshot.connectionState != ConnectionState.done &&
                !snapshot.hasData) {
              return ListView(
                physics: const AlwaysScrollableScrollPhysics(),
                children: const [
                  SizedBox(height: 240),
                  Center(child: CircularProgressIndicator()),
                  SizedBox(height: 240),
                ],
              );
            }
            if (snapshot.hasError) {
              return _WorkflowError(error: snapshot.error!, retry: _refresh);
            }
            final allSales = _list(snapshot.data ?? {}, 'sales');
            final sales = _filteredSales(allSales);
            final saleStatuses = _list(_options, 'sale_statuses');
            final paymentStatuses = _list(_options, 'payment_statuses');
            final leads = _list(_options, 'leads');
            final paymentMethods = _availablePaymentMethods(allSales);
            final hasFilters =
                _searchController.text.trim().isNotEmpty ||
                _saleStatus.isNotEmpty ||
                _paymentStatus.isNotEmpty ||
                _paymentMethod.isNotEmpty;
            return ListView(
              physics: const AlwaysScrollableScrollPhysics(),
              padding: const EdgeInsets.fromLTRB(16, 12, 16, 104),
              children: [
                Row(
                  children: [
                    Expanded(
                      child: Text(
                        'Sales',
                        style: Theme.of(context).textTheme.headlineSmall
                            ?.copyWith(fontWeight: FontWeight.w700),
                      ),
                    ),
                    Text('${sales.length}'),
                  ],
                ),
                const SizedBox(height: 12),
                _pipelineSummary(),
                const SizedBox(height: 12),
                Row(
                  children: [
                    Expanded(
                      child: TextField(
                        key: const ValueKey('sales-search'),
                        controller: _searchController,
                        onChanged: (_) => setState(() {}),
                        decoration: InputDecoration(
                          labelText: 'Search sales',
                          hintText: 'Sale, invoice, product, or lead ID',
                          prefixIcon: const Icon(Icons.search),
                          suffixIcon: _searchController.text.isEmpty
                              ? null
                              : IconButton(
                                  tooltip: 'Clear sales search',
                                  onPressed: () {
                                    _searchController.clear();
                                    setState(() {});
                                  },
                                  icon: const Icon(Icons.close),
                                ),
                        ),
                      ),
                    ),
                    const SizedBox(width: 8),
                    IconButton.filledTonal(
                      key: const ValueKey('sales-filter-button'),
                      tooltip: 'Filter sales',
                      onPressed: () => _showFilters(
                        saleStatuses,
                        paymentStatuses,
                        paymentMethods,
                      ),
                      icon: const Icon(Icons.tune),
                    ),
                  ],
                ),
                if (hasFilters)
                  Align(
                    alignment: Alignment.centerLeft,
                    child: TextButton.icon(
                      onPressed: () {
                        _searchController.clear();
                        setState(() {
                          _saleStatus = '';
                          _paymentStatus = '';
                          _paymentMethod = '';
                        });
                      },
                      icon: const Icon(Icons.filter_alt_off_outlined),
                      label: const Text('Clear Filters'),
                    ),
                  ),
                const SizedBox(height: 8),
                if (sales.isEmpty && allSales.isEmpty)
                  const _EmptyWorkflow(
                    title: 'No sales yet',
                    subtitle: 'Create a sale to generate an invoice.',
                  ),
                if (sales.isEmpty && allSales.isNotEmpty)
                  const _EmptyWorkflow(
                    title: 'No sales match',
                    subtitle:
                        'Try another search or clear the selected filters.',
                  ),
                ...sales.map(
                  (sale) =>
                      _saleCard(sale, leads, saleStatuses, paymentStatuses),
                ),
              ],
            );
          },
        ),
      ),
    );
  }

  Widget _filterDropdown({
    required String keyName,
    required String label,
    required String value,
    required List<_Map> options,
    required ValueChanged<String?> onChanged,
    bool statusLabels = false,
  }) {
    return DropdownButtonFormField<String>(
      key: ValueKey(keyName),
      initialValue: value,
      decoration: InputDecoration(labelText: label),
      items: [
        const DropdownMenuItem(value: '', child: Text('All statuses')),
        ...options.map((option) {
          final id = '${option['id']}';
          return DropdownMenuItem(
            value: id,
            child: Text(
              statusLabels
                  ? _displaySaleStatus(
                      _id(option['id']) ?? 0,
                      '${option['label'] ?? ''}',
                    )
                  : _displayStatus('${option['label'] ?? ''}'),
            ),
          );
        }),
      ],
      onChanged: onChanged,
    );
  }
}

class _PipelineSummary extends StatelessWidget {
  const _PipelineSummary({required this.data});

  final _Map data;

  @override
  Widget build(BuildContext context) {
    if (data.isEmpty) return const SizedBox.shrink();
    const labels = {
      'total_leads': 'Total Leads',
      'draft_sales': 'Draft',
      'confirmed_sales': 'Confirmed',
      'completed_sales': 'Won',
      'cancelled_sales': 'Lost',
    };
    return Card(
      child: Padding(
        padding: const EdgeInsets.all(14),
        child: Wrap(
          spacing: 14,
          runSpacing: 10,
          children: labels.entries
              .where((entry) => data.containsKey(entry.key))
              .map(
                (entry) => Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(
                      entry.value,
                      style: Theme.of(context).textTheme.bodySmall,
                    ),
                    Text(
                      NumberFormat.decimalPattern().format(
                        _id(data[entry.key]) ?? 0,
                      ),
                      style: Theme.of(context).textTheme.titleMedium?.copyWith(
                        fontWeight: FontWeight.w700,
                      ),
                    ),
                  ],
                ),
              )
              .toList(),
        ),
      ),
    );
  }
}

class _SaleForm extends StatefulWidget {
  const _SaleForm({required this.options, required this.onSave, this.sale});

  final _Map options;
  final _Map? sale;
  final Future<_Map> Function(_Map payload) onSave;

  @override
  State<_SaleForm> createState() => _SaleFormState();
}

class _SaleFormState extends State<_SaleForm> {
  final _formKey = GlobalKey<FormState>();
  late final _price = TextEditingController(
    text: _value(widget.sale?['sale_price'], ''),
  );
  late final _paid = TextEditingController(
    text: _value(widget.sale?['sale_paid'], ''),
  );
  late final _due = TextEditingController(
    text: _value(widget.sale?['sale_due'], ''),
  );
  late final _tax = TextEditingController(
    text: _value(widget.sale?['sale_tax'], ''),
  );
  late final _discount = TextEditingController(
    text: _value(widget.sale?['sale_discount'], ''),
  );
  late final _description = TextEditingController(
    text: _value(widget.sale?['description'], ''),
  );
  late final String _initialDateTime = widget.sale == null
      ? ''
      : _saleDateTimeForForm(widget.sale!);
  late String _saleDateTime = widget.sale == null
      ? _currentIstDateTime()
      : _initialDateTime;
  late final _dateController = TextEditingController(
    text: _formatLocalDateTime(_saleDateTime),
  );
  late String _paymentMethod = '${widget.sale?['payment_method'] ?? ''}';
  late int? _product = _id(widget.sale?['product_id']);
  late int? _lead = _id(widget.sale?['lead_id']);
  late int? _saleStatus =
      _id(widget.sale?['sale_status']) ??
      _firstSaleOptionId(widget.options['sale_statuses']);
  late int? _paymentStatus =
      _id(widget.sale?['payment_status']) ??
      _firstSaleOptionId(widget.options['payment_statuses']);
  bool _saving = false;
  String? _error;

  List<_Map> _items(String key) => _list(widget.options, key);

  @override
  void dispose() {
    for (final controller in [
      _price,
      _paid,
      _due,
      _tax,
      _discount,
      _description,
      _dateController,
    ]) {
      controller.dispose();
    }
    super.dispose();
  }

  Future<void> _pickDateTime() async {
    final current = DateTime.tryParse(_saleDateTime) ?? DateTime.now();
    final date = await showDatePicker(
      context: context,
      initialDate: DateTime(current.year, current.month, current.day),
      firstDate: DateTime(1),
      lastDate: DateTime(9999),
    );
    if (date == null || !mounted) return;
    final time = await showTimePicker(
      context: context,
      initialTime: TimeOfDay(hour: current.hour, minute: current.minute),
    );
    if (time == null || !mounted) return;
    setState(() {
      _saleDateTime = DateFormat("yyyy-MM-dd'T'HH:mm").format(
        DateTime(date.year, date.month, date.day, time.hour, time.minute),
      );
      _dateController.text = _formatLocalDateTime(_saleDateTime);
    });
  }

  Widget _leadField(List<_Map> leads) {
    return FormField<int>(
      initialValue: _lead,
      validator: (value) => value == null ? 'Select a lead.' : null,
      builder: (field) {
        final selected = leads.where((lead) => _id(lead['id']) == field.value);
        final selectedLead = selected.isEmpty ? null : selected.first;
        return Padding(
          padding: const EdgeInsets.only(bottom: 14),
          child: InkWell(
            key: const ValueKey('sale-form-lead'),
            onTap: _saving
                ? null
                : () async {
                    final selectedId = await showModalBottomSheet<int>(
                      context: context,
                      isScrollControlled: true,
                      useSafeArea: true,
                      builder: (_) => _SaleLeadPicker(
                        leads: leads,
                        selectedId: field.value,
                      ),
                    );
                    if (selectedId != null && mounted) {
                      setState(() => _lead = selectedId);
                      field.didChange(selectedId);
                    }
                  },
            child: InputDecorator(
              decoration: InputDecoration(
                labelText: 'Lead *',
                errorText: field.errorText,
                suffixIcon: const Icon(Icons.arrow_drop_down),
              ),
              child: Text(
                selectedLead == null
                    ? 'Select a lead'
                    : _leadOptionLabel(selectedLead),
                maxLines: 2,
                overflow: TextOverflow.ellipsis,
              ),
            ),
          ),
        );
      },
    );
  }

  Widget _productField(List<_Map> products) {
    final initialProduct =
        products.any((product) => _id(product['id']) == _product)
        ? _product
        : null;
    return FormField<int>(
      initialValue: initialProduct,
      validator: (value) => value == null ? 'Select Product.' : null,
      builder: (field) {
        final selected = products.where(
          (product) => _id(product['id']) == field.value,
        );
        final selectedProduct = selected.isEmpty ? null : selected.first;
        return Padding(
          padding: const EdgeInsets.only(bottom: 14),
          child: InkWell(
            key: const ValueKey('sale-form-product'),
            onTap: _saving
                ? null
                : () async {
                    final selectedId = await showModalBottomSheet<int>(
                      context: context,
                      isScrollControlled: true,
                      useSafeArea: true,
                      builder: (_) => _SaleProductPicker(
                        products: products,
                        selectedId: field.value,
                      ),
                    );
                    if (selectedId != null && mounted) {
                      setState(() => _product = selectedId);
                      field.didChange(selectedId);
                    }
                  },
            child: InputDecorator(
              decoration: InputDecoration(
                labelText: 'Product *',
                errorText: field.errorText,
                suffixIcon: const Icon(Icons.arrow_drop_down),
              ),
              child: Text(
                selectedProduct == null
                    ? 'Select a product'
                    : _productOptionLabel(selectedProduct),
                maxLines: 2,
                overflow: TextOverflow.ellipsis,
              ),
            ),
          ),
        );
      },
    );
  }

  Widget _saleDropdown({
    required String keyName,
    required String label,
    required List<_Map> options,
    required int? value,
    required ValueChanged<int?> onChanged,
    bool saleStatus = false,
  }) {
    final selected = options.any((item) => _id(item['id']) == value)
        ? value
        : null;
    return Padding(
      padding: const EdgeInsets.only(bottom: 14),
      child: DropdownButtonFormField<int>(
        key: ValueKey(keyName),
        initialValue: selected,
        decoration: InputDecoration(labelText: '$label *'),
        validator: (current) => current == null ? 'Select $label.' : null,
        items: options
            .map(
              (item) => DropdownMenuItem<int>(
                value: _id(item['id']),
                child: Text(
                  saleStatus
                      ? _displaySaleStatus(
                          _id(item['id']) ?? 0,
                          '${item['label'] ?? ''}',
                        )
                      : _displayStatus('${item['label'] ?? ''}'),
                  overflow: TextOverflow.ellipsis,
                ),
              ),
            )
            .toList(),
        onChanged: _saving
            ? null
            : (next) {
                setState(() {
                  if (keyName == 'sale-form-sale-status') _saleStatus = next;
                  if (keyName == 'sale-form-payment-status') {
                    _paymentStatus = next;
                  }
                });
                onChanged(next);
              },
      ),
    );
  }

  Widget _amountField(
    TextEditingController controller,
    String label,
    String keyName, {
    bool required = false,
  }) {
    return Padding(
      padding: const EdgeInsets.only(bottom: 14),
      child: TextFormField(
        key: ValueKey(keyName),
        controller: controller,
        keyboardType: const TextInputType.numberWithOptions(decimal: true),
        validator: (value) => _validateSaleAmount(value, required: required),
        decoration: InputDecoration(labelText: required ? '$label *' : label),
      ),
    );
  }

  Future<void> _save() async {
    if (!_formKey.currentState!.validate()) return;
    late final String createdAt;
    try {
      createdAt = _saleDateTimeToUtcIso(_saleDateTime);
    } on FormatException catch (error) {
      setState(() => _error = error.message);
      ScaffoldMessenger.of(
        context,
      ).showSnackBar(SnackBar(content: Text(error.message)));
      return;
    }

    final payload = <String, dynamic>{
      'product_id': _product,
      'lead_id': _lead,
      'sale_price': _price.text.trim(),
      'sale_paid': _decimal(_paid.text),
      'sale_due': _decimal(_due.text),
      'sale_tax': _decimal(_tax.text),
      'sale_discount': _decimal(_discount.text),
      'sale_status': _saleStatus,
      'payment_status': _paymentStatus,
      'payment_method': _blankNull(_paymentMethod),
      'description': _blankNull(_description.text),
      if (widget.sale == null || _saleDateTime != _initialDateTime)
        'created_at': createdAt,
    };
    setState(() {
      _saving = true;
      _error = null;
    });
    try {
      final response = await widget.onSave(payload);
      if (mounted) Navigator.pop(context, response);
    } catch (error) {
      if (mounted) {
        setState(() => _error = '$error');
        ScaffoldMessenger.of(
          context,
        ).showSnackBar(SnackBar(content: Text('$error')));
      }
    } finally {
      if (mounted) setState(() => _saving = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final products = _items('products');
    final leads = _items('leads');
    final saleStatuses = _items('sale_statuses');
    final paymentStatuses = _items('payment_statuses');
    final methods = const ['Cash', 'Card', 'UPI', 'Bank Transfer'];
    return Scaffold(
      appBar: AppBar(
        title: Text(widget.sale == null ? 'Add Sale' : 'Edit Sale'),
      ),
      body: Form(
        key: _formKey,
        child: ListView(
          padding: const EdgeInsets.fromLTRB(18, 18, 18, 24),
          children: [
            if (_error != null) ...[
              Text(
                _error!,
                style: TextStyle(color: Theme.of(context).colorScheme.error),
              ),
              const SizedBox(height: 12),
            ],
            _leadField(leads),
            _productField(products),
            _amountField(
              _price,
              'Sale Price',
              'sale-form-sale-price',
              required: true,
            ),
            Padding(
              padding: const EdgeInsets.only(bottom: 14),
              child: TextFormField(
                key: const ValueKey('sale-form-date-time'),
                controller: _dateController,
                readOnly: true,
                onTap: _saving ? null : _pickDateTime,
                validator: (_) =>
                    _saleDateTime.isEmpty ? 'Select Sale Date & Time.' : null,
                decoration: const InputDecoration(
                  labelText: 'Sale Date & Time *',
                  suffixIcon: Icon(Icons.calendar_today_outlined),
                ),
              ),
            ),
            _amountField(_paid, 'Paid', 'sale-form-paid'),
            _amountField(_due, 'Due', 'sale-form-due'),
            _amountField(_tax, 'Tax', 'sale-form-tax'),
            _amountField(_discount, 'Discount', 'sale-form-discount'),
            _saleDropdown(
              keyName: 'sale-form-sale-status',
              label: 'Sale Status',
              options: saleStatuses,
              value: _saleStatus,
              saleStatus: true,
              onChanged: (value) => _saleStatus = value,
            ),
            _saleDropdown(
              keyName: 'sale-form-payment-status',
              label: 'Payment Status',
              options: paymentStatuses,
              value: _paymentStatus,
              onChanged: (value) => _paymentStatus = value,
            ),
            Padding(
              padding: const EdgeInsets.only(bottom: 14),
              child: DropdownButtonFormField<String>(
                key: const ValueKey('sale-form-payment-method'),
                initialValue: _paymentMethod,
                isExpanded: true,
                decoration: const InputDecoration(labelText: 'Payment Method'),
                items: [
                  const DropdownMenuItem(
                    value: '',
                    child: Text('Select a payment method'),
                  ),
                  ...methods.map(
                    (method) =>
                        DropdownMenuItem(value: method, child: Text(method)),
                  ),
                  if (_paymentMethod.isNotEmpty &&
                      !methods.contains(_paymentMethod))
                    DropdownMenuItem(
                      value: _paymentMethod,
                      child: Text(_paymentMethod),
                    ),
                ],
                onChanged: _saving
                    ? null
                    : (value) => setState(() => _paymentMethod = value ?? ''),
              ),
            ),
            TextFormField(
              key: const ValueKey('sale-form-description'),
              controller: _description,
              maxLines: 3,
              decoration: const InputDecoration(
                labelText: 'Description',
                hintText: 'Add a short description',
              ),
            ),
          ],
        ),
      ),
      bottomNavigationBar: SafeArea(
        child: Padding(
          padding: const EdgeInsets.fromLTRB(16, 8, 16, 12),
          child: Row(
            children: [
              TextButton(
                onPressed: _saving ? null : () => Navigator.pop(context),
                child: const Text('Cancel'),
              ),
              const SizedBox(width: 10),
              Expanded(
                child: FilledButton(
                  key: const ValueKey('sale-form-submit'),
                  onPressed: _saving ? null : _save,
                  style: FilledButton.styleFrom(
                    minimumSize: const Size.fromHeight(48),
                  ),
                  child: _saving
                      ? const SizedBox(
                          width: 18,
                          height: 18,
                          child: CircularProgressIndicator(strokeWidth: 2),
                        )
                      : Text(
                          widget.sale == null ? 'Create Sale' : 'Save Changes',
                        ),
                ),
              ),
            ],
          ),
        ),
      ),
    );
  }
}

class _SaleLeadPicker extends StatefulWidget {
  const _SaleLeadPicker({required this.leads, required this.selectedId});

  final List<_Map> leads;
  final int? selectedId;

  @override
  State<_SaleLeadPicker> createState() => _SaleLeadPickerState();
}

class _SaleLeadPickerState extends State<_SaleLeadPicker> {
  final _searchController = TextEditingController();
  Timer? _searchTimer;
  List<_Map>? _searchResults;
  String? _error;
  String _query = '';
  int _requestId = 0;
  bool _loading = false;

  @override
  void dispose() {
    _searchTimer?.cancel();
    _searchController.dispose();
    super.dispose();
  }

  void _searchChanged(String value) {
    final query = value.trim();
    final requestId = ++_requestId;
    _searchTimer?.cancel();
    setState(() {
      _query = query;
      _searchResults = null;
      _error = null;
      _loading = query.isNotEmpty;
    });
    if (query.isEmpty) return;
    _searchTimer = Timer(
      const Duration(milliseconds: 300),
      () => _loadSearchResults(query, requestId),
    );
  }

  Future<void> _loadSearchResults(String query, int requestId) async {
    if (mounted && requestId == _requestId) {
      setState(() {
        _loading = true;
        _error = null;
        _searchResults = null;
      });
    }
    try {
      final matches = <_Map>[];
      var page = 1;
      var hasNext = true;
      while (hasNext) {
        final response = await CrmApi.get(
          '/admin/leads',
          query: {'search': query, 'page': '$page', 'page_size': '50'},
        );
        final records = response['leads'];
        if (records is! List || records.any((record) => record is! Map)) {
          throw const FormatException(
            'The lead search response did not contain a valid list.',
          );
        }
        final nextPage = response['has_next'];
        if (nextPage is! bool) {
          throw const FormatException(
            'The lead search response did not contain pagination state.',
          );
        }
        matches.addAll(
          records
              .whereType<Map>()
              .map(
                (record) => record.map((key, value) => MapEntry('$key', value)),
              )
              .where((lead) {
                final name = '${lead['name'] ?? ''}'.trim().toLowerCase();
                return name.contains(query.toLowerCase());
              })
              .map(
                (lead) => {
                  'id': lead['lead_id'],
                  'name': lead['name'],
                  'company': lead['company'],
                },
              ),
        );
        hasNext = nextPage;
        page++;
      }
      if (!mounted || requestId != _requestId) return;
      setState(() {
        _searchResults = matches;
        _loading = false;
      });
    } catch (error) {
      if (!mounted || requestId != _requestId) return;
      setState(() {
        _error = '$error';
        _loading = false;
      });
    }
  }

  @override
  Widget build(BuildContext context) {
    final leads = _query.isEmpty ? widget.leads : (_searchResults ?? []);
    final maxHeight = MediaQuery.sizeOf(context).height * 0.78;
    return SafeArea(
      child: SizedBox(
        height: maxHeight,
        child: Padding(
          padding: EdgeInsets.fromLTRB(
            16,
            16,
            16,
            16 + MediaQuery.viewInsetsOf(context).bottom,
          ),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              Text(
                'Select Lead',
                style: Theme.of(context).textTheme.titleLarge,
              ),
              const SizedBox(height: 12),
              TextField(
                key: const ValueKey('sale-lead-search'),
                controller: _searchController,
                autofocus: true,
                onChanged: _searchChanged,
                decoration: const InputDecoration(
                  labelText: 'Search leads by name',
                  prefixIcon: Icon(Icons.search),
                ),
              ),
              const SizedBox(height: 10),
              Expanded(
                child: _loading
                    ? const Center(child: CircularProgressIndicator())
                    : _error != null
                    ? Center(
                        child: Column(
                          mainAxisSize: MainAxisSize.min,
                          children: [
                            const Icon(Icons.cloud_off_outlined),
                            const SizedBox(height: 8),
                            Text(_error!, textAlign: TextAlign.center),
                            TextButton(
                              onPressed: () =>
                                  _loadSearchResults(_query, _requestId),
                              child: const Text('Retry'),
                            ),
                          ],
                        ),
                      )
                    : leads.isEmpty
                    ? Center(
                        child: Text(
                          _query.isEmpty
                              ? 'No leads available.'
                              : 'No leads match that name.',
                        ),
                      )
                    : ListView.builder(
                        itemCount: leads.length,
                        itemBuilder: (context, index) {
                          final lead = leads[index];
                          final id = _id(lead['id']);
                          return ListTile(
                            key: ValueKey('sale-lead-option-$id'),
                            title: Text(_leadOptionLabel(lead)),
                            subtitle:
                                lead['name'] != null &&
                                    lead['company'] != null &&
                                    lead['name'] != lead['company']
                                ? Text('${lead['name']}')
                                : null,
                            trailing: id == widget.selectedId
                                ? const Icon(Icons.check, color: Colors.green)
                                : null,
                            onTap: id == null
                                ? null
                                : () => Navigator.pop(context, id),
                          );
                        },
                      ),
              ),
            ],
          ),
        ),
      ),
    );
  }
}

class _SaleProductPicker extends StatefulWidget {
  const _SaleProductPicker({required this.products, required this.selectedId});

  final List<_Map> products;
  final int? selectedId;

  @override
  State<_SaleProductPicker> createState() => _SaleProductPickerState();
}

class _SaleProductPickerState extends State<_SaleProductPicker> {
  final _searchController = TextEditingController();

  @override
  void dispose() {
    _searchController.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final query = _searchController.text.trim().toLowerCase();
    final products = widget.products.where((product) {
      final name = '${product['label'] ?? ''}'.trim().toLowerCase();
      return name.contains(query);
    }).toList();
    final maxHeight = MediaQuery.sizeOf(context).height * 0.78;
    return SafeArea(
      child: SizedBox(
        height: maxHeight,
        child: Padding(
          padding: EdgeInsets.fromLTRB(
            16,
            16,
            16,
            16 + MediaQuery.viewInsetsOf(context).bottom,
          ),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              Text(
                'Select Product',
                style: Theme.of(context).textTheme.titleLarge,
              ),
              const SizedBox(height: 12),
              TextField(
                key: const ValueKey('sale-product-search'),
                controller: _searchController,
                autofocus: true,
                onChanged: (_) => setState(() {}),
                decoration: const InputDecoration(
                  labelText: 'Search products by name',
                  prefixIcon: Icon(Icons.search),
                ),
              ),
              const SizedBox(height: 10),
              Expanded(
                child: products.isEmpty
                    ? Center(
                        child: Text(
                          query.isEmpty
                              ? 'No products available.'
                              : 'No products match that name.',
                        ),
                      )
                    : ListView.builder(
                        itemCount: products.length,
                        itemBuilder: (context, index) {
                          final product = products[index];
                          final id = _id(product['id']);
                          return ListTile(
                            key: ValueKey('sale-product-option-$id'),
                            title: Text(_productOptionLabel(product)),
                            trailing: id == widget.selectedId
                                ? const Icon(Icons.check, color: Colors.green)
                                : null,
                            onTap: id == null
                                ? null
                                : () => Navigator.pop(context, id),
                          );
                        },
                      ),
              ),
            ],
          ),
        ),
      ),
    );
  }
}

class PaymentsManagementScreen extends StatefulWidget {
  const PaymentsManagementScreen({super.key});

  @override
  State<PaymentsManagementScreen> createState() =>
      _PaymentsManagementScreenState();
}

class _PaymentsData {
  const _PaymentsData({
    required this.sales,
    required this.leads,
    required this.paymentStatuses,
    required this.saleStatuses,
  });

  final List<_Map> sales;
  final List<_Map> leads;
  final List<_Map> paymentStatuses;
  final List<_Map> saleStatuses;
}

class _PaymentFilterSelection {
  const _PaymentFilterSelection({
    required this.paymentStatus,
    required this.paymentMethod,
    required this.fromDate,
    required this.toDate,
    this.clear = false,
  });

  final String paymentStatus;
  final String paymentMethod;
  final String fromDate;
  final String toDate;
  final bool clear;
}

class _PaymentsManagementScreenState extends State<PaymentsManagementScreen> {
  late Future<_PaymentsData> _future;
  final _searchController = TextEditingController();
  String _paymentStatus = '';
  String _paymentMethod = '';
  String _fromDate = '';
  String _toDate = '';

  @override
  void initState() {
    super.initState();
    _future = _load();
  }

  @override
  void dispose() {
    _searchController.dispose();
    super.dispose();
  }

  Future<_PaymentsData> _load() async {
    final responses = await Future.wait([
      CrmApi.get('/admin/sales'),
      CrmApi.get('/admin/sales/options'),
    ]);
    final sales = _requiredPaymentList(responses.first, 'sales');
    final options = responses.last;
    return _PaymentsData(
      sales: sales,
      leads: _requiredPaymentList(options, 'leads'),
      paymentStatuses: _requiredPaymentList(options, 'payment_statuses'),
      saleStatuses: _requiredPaymentList(options, 'sale_statuses'),
    );
  }

  List<_Map> _requiredPaymentList(_Map response, String key) {
    final value = response[key];
    if (value is! List || value.any((item) => item is! Map)) {
      throw FormatException(
        'The Payments response did not contain a valid $key list.',
      );
    }
    return _list(response, key);
  }

  String _saleCalendarDate(_Map sale) {
    final value = '${sale['created_at'] ?? ''}';
    if (value.isEmpty) return '';
    final metadata = sale['timestamp_metadata'];
    final standardized = metadata is Map && metadata['created_at'] == 'utc-v1';
    if (!standardized) return value.length >= 10 ? value.substring(0, 10) : '';
    return DateFormat(
      'yyyy-MM-dd',
    ).format(_parseStandardizedDate(value).add(const Duration(minutes: 330)));
  }

  List<_Map> _filteredSales(_PaymentsData data) {
    final query = _searchController.text.trim().toLowerCase();
    final leadsById = {for (final lead in data.leads) '${lead['id']}': lead};
    return data.sales.where((sale) {
      final lead = leadsById['${sale['lead_id']}'];
      final matchesSearch =
          query.isEmpty ||
          [
            sale['sale_id'],
            sale['invoice_id'],
            lead?['name'],
            lead?['company'],
          ].any(
            (value) =>
                (value == null ? '' : '$value').toLowerCase().contains(query),
          );
      final createdDate = _saleCalendarDate(sale);
      return matchesSearch &&
          (_paymentStatus.isEmpty ||
              '${sale['payment_status'] ?? ''}' == _paymentStatus) &&
          (_paymentMethod.isEmpty ||
              '${sale['payment_method'] ?? ''}' == _paymentMethod) &&
          (_fromDate.isEmpty ||
              (createdDate.isNotEmpty &&
                  createdDate.compareTo(_fromDate) >= 0)) &&
          (_toDate.isEmpty ||
              (createdDate.isNotEmpty && createdDate.compareTo(_toDate) <= 0));
    }).toList();
  }

  List<String> _availablePaymentMethods(List<_Map> sales) =>
      sales
          .map((sale) => '${sale['payment_method'] ?? ''}'.trim())
          .where((method) => method.isNotEmpty)
          .toSet()
          .toList()
        ..sort((first, second) => first.compareTo(second));

  bool get _hasActiveFilters =>
      _searchController.text.trim().isNotEmpty ||
      _paymentStatus.isNotEmpty ||
      _paymentMethod.isNotEmpty ||
      _fromDate.isNotEmpty ||
      _toDate.isNotEmpty;

  Future<String?> _pickFilterDate(
    BuildContext context, {
    required bool fromDate,
    required String currentFromDate,
    required String currentToDate,
  }) async {
    final latestDate = DateTime.now().add(const Duration(days: 365 * 5));
    final firstDate = fromDate
        ? DateTime(2000)
        : DateTime.tryParse(currentFromDate) ?? DateTime(2000);
    final lastDate = fromDate
        ? DateTime.tryParse(currentToDate) ?? latestDate
        : latestDate;
    var initialDate =
        DateTime.tryParse(fromDate ? currentFromDate : currentToDate) ??
        DateTime.now();
    if (initialDate.isBefore(firstDate)) initialDate = firstDate;
    if (initialDate.isAfter(lastDate)) initialDate = lastDate;
    final date = await showDatePicker(
      context: context,
      initialDate: initialDate,
      firstDate: firstDate,
      lastDate: lastDate,
    );
    return date == null ? null : DateFormat('yyyy-MM-dd').format(date);
  }

  Future<void> _showFilters(
    List<_Map> paymentStatuses,
    List<String> paymentMethods,
  ) async {
    var paymentStatus = _paymentStatus;
    var paymentMethod = _paymentMethod;
    var fromDate = _fromDate;
    var toDate = _toDate;
    final selection = await showModalBottomSheet<_PaymentFilterSelection>(
      context: context,
      isScrollControlled: true,
      useSafeArea: true,
      builder: (context) => StatefulBuilder(
        builder: (context, setSheetState) => Padding(
          padding: EdgeInsets.fromLTRB(
            20,
            18,
            20,
            20 + MediaQuery.viewInsetsOf(context).bottom,
          ),
          child: SingleChildScrollView(
            child: Column(
              mainAxisSize: MainAxisSize.min,
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                Text(
                  'Filter payments',
                  style: Theme.of(context).textTheme.titleLarge,
                ),
                const SizedBox(height: 16),
                DropdownButtonFormField<String>(
                  key: const ValueKey('payments-filter-status'),
                  initialValue: paymentStatus,
                  decoration: const InputDecoration(
                    labelText: 'Payment Status',
                  ),
                  items: [
                    const DropdownMenuItem(
                      value: '',
                      child: Text('All statuses'),
                    ),
                    ...paymentStatuses.map(
                      (status) => DropdownMenuItem(
                        value: '${status['id']}',
                        child: Text(_displayStatus('${status['label'] ?? ''}')),
                      ),
                    ),
                  ],
                  onChanged: (value) =>
                      setSheetState(() => paymentStatus = value ?? ''),
                ),
                const SizedBox(height: 12),
                DropdownButtonFormField<String>(
                  key: const ValueKey('payments-filter-method'),
                  isExpanded: true,
                  initialValue: paymentMethod,
                  decoration: const InputDecoration(
                    labelText: 'Payment Method',
                  ),
                  items: [
                    const DropdownMenuItem(
                      value: '',
                      child: Text('All methods'),
                    ),
                    ...paymentMethods.map(
                      (method) =>
                          DropdownMenuItem(value: method, child: Text(method)),
                    ),
                  ],
                  onChanged: (value) =>
                      setSheetState(() => paymentMethod = value ?? ''),
                ),
                const SizedBox(height: 8),
                ListTile(
                  key: const ValueKey('payments-from-date'),
                  contentPadding: EdgeInsets.zero,
                  leading: const Icon(Icons.calendar_today_outlined),
                  title: const Text('From date'),
                  subtitle: Text(fromDate.isEmpty ? 'Any date' : fromDate),
                  onTap: () async {
                    final selected = await _pickFilterDate(
                      context,
                      fromDate: true,
                      currentFromDate: fromDate,
                      currentToDate: toDate,
                    );
                    if (selected != null) {
                      setSheetState(() => fromDate = selected);
                    }
                  },
                ),
                ListTile(
                  key: const ValueKey('payments-to-date'),
                  contentPadding: EdgeInsets.zero,
                  leading: const Icon(Icons.event_outlined),
                  title: const Text('To date'),
                  subtitle: Text(toDate.isEmpty ? 'Any date' : toDate),
                  onTap: () async {
                    final selected = await _pickFilterDate(
                      context,
                      fromDate: false,
                      currentFromDate: fromDate,
                      currentToDate: toDate,
                    );
                    if (selected != null) {
                      setSheetState(() => toDate = selected);
                    }
                  },
                ),
                const SizedBox(height: 8),
                Row(
                  children: [
                    TextButton(
                      onPressed: () => Navigator.pop(
                        context,
                        const _PaymentFilterSelection(
                          paymentStatus: '',
                          paymentMethod: '',
                          fromDate: '',
                          toDate: '',
                          clear: true,
                        ),
                      ),
                      child: const Text('Clear Filters'),
                    ),
                    const Spacer(),
                    FilledButton(
                      onPressed: () => Navigator.pop(
                        context,
                        _PaymentFilterSelection(
                          paymentStatus: paymentStatus,
                          paymentMethod: paymentMethod,
                          fromDate: fromDate,
                          toDate: toDate,
                        ),
                      ),
                      child: const Text('Apply'),
                    ),
                  ],
                ),
              ],
            ),
          ),
        ),
      ),
    );
    if (selection == null || !mounted) return;
    setState(() {
      if (selection.clear) _searchController.clear();
      _paymentStatus = selection.paymentStatus;
      _paymentMethod = selection.paymentMethod;
      _fromDate = selection.fromDate;
      _toDate = selection.toDate;
    });
  }

  String _statusLabel(dynamic value, List<_Map> options) {
    if (value == null || '$value'.isEmpty) return '—';
    final id = _id(value);
    if (!options.any((option) => _id(option['id']) == id)) return '—';
    return _statusText(value, options);
  }

  double _numericValue(dynamic value) {
    if (value is num) return value.toDouble();
    final parsed = double.tryParse('$value');
    return parsed == null || !parsed.isFinite ? 0 : parsed;
  }

  double _outstandingAmount(_Map sale) {
    final due = '${sale['sale_due'] ?? ''}';
    return due.isNotEmpty
        ? _numericValue(due)
        : _numericValue(sale['sale_price']) - _numericValue(sale['sale_paid']);
  }

  String _formatPaymentCurrency(double amount) => NumberFormat.currency(
    locale: 'en_IN',
    symbol: '₹',
    decimalDigits: 0,
  ).format(amount);

  void _clearFilters() {
    setState(() {
      _searchController.clear();
      _paymentStatus = '';
      _paymentMethod = '';
      _fromDate = '';
      _toDate = '';
    });
  }

  void _retry() {
    final future = _load();
    setState(() {
      _future = future;
    });
  }

  Widget _heading(BuildContext context) => Column(
    crossAxisAlignment: CrossAxisAlignment.start,
    children: [
      Text(
        'Payments',
        style: Theme.of(
          context,
        ).textTheme.headlineSmall?.copyWith(fontWeight: FontWeight.w700),
      ),
      const SizedBox(height: 4),
      Text(
        'Read-only payment summaries from existing sales records.',
        style: Theme.of(context).textTheme.bodyMedium,
      ),
    ],
  );

  Widget _metricCard(BuildContext context, String label, String value) => Card(
    margin: EdgeInsets.zero,
    child: Padding(
      padding: const EdgeInsets.all(14),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(label, style: Theme.of(context).textTheme.labelMedium),
          const SizedBox(height: 6),
          Text(
            value,
            maxLines: 2,
            overflow: TextOverflow.ellipsis,
            style: Theme.of(
              context,
            ).textTheme.titleLarge?.copyWith(fontWeight: FontWeight.w700),
          ),
        ],
      ),
    ),
  );

  Widget _metrics(BuildContext context, List<_Map> sales, List<_Map> statuses) {
    final paidAmount = sales.fold<double>(
      0,
      (total, sale) => total + _numericValue(sale['sale_paid']),
    );
    final outstandingAmount = sales.fold<double>(
      0,
      (total, sale) => total + _outstandingAmount(sale),
    );
    final paidSales = sales.where((sale) {
      final label = _statusLabel(sale['payment_status'], statuses);
      return label.toLowerCase() == 'paid';
    }).length;
    final metrics = [
      ('Sales Records', '${sales.length}'),
      ('Paid Amount', _formatPaymentCurrency(paidAmount)),
      ('Outstanding Amount', _formatPaymentCurrency(outstandingAmount)),
      ('Sales Marked Paid', '$paidSales'),
    ];
    return LayoutBuilder(
      builder: (context, constraints) {
        final width = (constraints.maxWidth - 12) / 2;
        return Wrap(
          spacing: 12,
          runSpacing: 12,
          children: [
            for (final metric in metrics)
              SizedBox(
                width: width,
                child: _metricCard(context, metric.$1, metric.$2),
              ),
          ],
        );
      },
    );
  }

  Widget _searchAndFilters(_PaymentsData data) {
    final methods = _availablePaymentMethods(data.sales);
    return Column(
      children: [
        Row(
          children: [
            Expanded(
              child: TextField(
                key: const ValueKey('payments-search'),
                controller: _searchController,
                onChanged: (_) => setState(() {}),
                textInputAction: TextInputAction.search,
                decoration: InputDecoration(
                  labelText: 'Search payments',
                  hintText: 'Invoice ID, Sale ID, lead, or company',
                  prefixIcon: const Icon(Icons.search),
                  suffixIcon: _searchController.text.isEmpty
                      ? null
                      : IconButton(
                          tooltip: 'Clear payments search',
                          onPressed: () {
                            _searchController.clear();
                            setState(() {});
                          },
                          icon: const Icon(Icons.close),
                        ),
                ),
              ),
            ),
            const SizedBox(width: 8),
            IconButton.filledTonal(
              key: const ValueKey('payments-filter-button'),
              tooltip: 'Filter payments',
              onPressed: () => _showFilters(data.paymentStatuses, methods),
              icon: const Icon(Icons.tune),
            ),
          ],
        ),
        if (_hasActiveFilters)
          Align(
            alignment: Alignment.centerLeft,
            child: TextButton.icon(
              onPressed: _clearFilters,
              icon: const Icon(Icons.filter_alt_off_outlined),
              label: const Text('Clear Filters'),
            ),
          ),
      ],
    );
  }

  Widget _ledgerCard(
    _Map sale,
    List<_Map> leads,
    List<_Map> paymentStatuses,
    List<_Map> saleStatuses,
  ) {
    final leadId = '${sale['lead_id'] ?? ''}';
    final matchingLeads = leads.where(
      (lead) => '${lead['id'] ?? ''}' == leadId,
    );
    final lead = matchingLeads.isEmpty ? null : matchingLeads.first;
    final leadName = [
      '${lead?['name'] ?? ''}'.trim(),
      '${lead?['company'] ?? ''}'.trim(),
    ].where((part) => part.isNotEmpty).join(' · ');
    final paymentStatus = _statusLabel(sale['payment_status'], paymentStatuses);
    final saleId = _value(sale['sale_id']);
    final invoiceHeader = Text(
      'Invoice ID: ${_value(sale['invoice_id'])}',
      maxLines: 2,
      overflow: TextOverflow.ellipsis,
      style: Theme.of(
        context,
      ).textTheme.titleMedium?.copyWith(fontWeight: FontWeight.w700),
    );
    final paymentBadge = Chip(
      visualDensity: VisualDensity.compact,
      padding: EdgeInsets.zero,
      label: Text(
        'Payment: $paymentStatus',
        maxLines: 1,
        overflow: TextOverflow.ellipsis,
      ),
    );
    return Card(
      key: ValueKey('payment-record-${sale['sale_id']}'),
      clipBehavior: Clip.antiAlias,
      child: ExpansionTile(
        key: PageStorageKey<String>('payment-$saleId'),
        tilePadding: const EdgeInsets.symmetric(horizontal: 12, vertical: 6),
        childrenPadding: const EdgeInsets.fromLTRB(14, 0, 14, 12),
        title: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            LayoutBuilder(
              builder: (context, constraints) {
                if (constraints.maxWidth < 260) {
                  return Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      invoiceHeader,
                      Align(
                        alignment: Alignment.centerRight,
                        child: paymentBadge,
                      ),
                    ],
                  );
                }
                return Row(
                  children: [
                    Expanded(child: invoiceHeader),
                    const SizedBox(width: 8),
                    Flexible(child: paymentBadge),
                  ],
                );
              },
            ),
            const SizedBox(height: 6),
            Row(
              children: [
                Text(
                  'Sale amount',
                  style: Theme.of(context).textTheme.labelMedium,
                ),
                const SizedBox(width: 8),
                Expanded(
                  child: Text(
                    _formatPaymentCurrency(_numericValue(sale['sale_price'])),
                    maxLines: 1,
                    overflow: TextOverflow.ellipsis,
                    textAlign: TextAlign.end,
                    style: Theme.of(context).textTheme.titleLarge?.copyWith(
                      fontWeight: FontWeight.w700,
                      color: Theme.of(context).colorScheme.primary,
                    ),
                  ),
                ),
              ],
            ),
            const SizedBox(height: 4),
            Text(
              'Lead: ${leadName.isNotEmpty ? leadName : (leadId.isEmpty ? '—' : 'Lead #$leadId')}',
              maxLines: 2,
              overflow: TextOverflow.ellipsis,
            ),
            Text(
              'Product: ${_value(sale['product_name'])}',
              maxLines: 2,
              overflow: TextOverflow.ellipsis,
            ),
            const SizedBox(height: 6),
            Row(
              children: [
                Expanded(
                  child: _SaleDataPoint(
                    label: 'Paid amount',
                    value: _formatPaymentCurrency(
                      _numericValue(sale['sale_paid']),
                    ),
                  ),
                ),
                const SizedBox(width: 12),
                Expanded(
                  child: _SaleDataPoint(
                    label: 'Due amount',
                    value: _formatPaymentCurrency(_outstandingAmount(sale)),
                  ),
                ),
              ],
            ),
          ],
        ),
        children: [
          const Divider(height: 1),
          Padding(
            key: ValueKey('payment-details-$saleId'),
            padding: const EdgeInsets.only(top: 12),
            child: Wrap(
              spacing: 12,
              runSpacing: 10,
              children: [
                _PaymentLedgerField(label: 'Sale ID', value: saleId),
                _PaymentLedgerField(
                  label: 'Sale Date',
                  value: _formatSaleDate(sale),
                ),
                _PaymentLedgerField(
                  label: 'Payment Method',
                  value: _value(sale['payment_method']),
                ),
                _PaymentLedgerField(
                  label: 'Sale Status',
                  value: _statusLabel(sale['sale_status'], saleStatuses),
                ),
              ],
            ),
          ),
        ],
      ),
    );
  }

  @override
  Widget build(BuildContext context) => Scaffold(
    body: FutureBuilder<_PaymentsData>(
      future: _future,
      builder: (context, snapshot) {
        if (snapshot.connectionState != ConnectionState.done &&
            !snapshot.hasData) {
          return ListView(
            padding: const EdgeInsets.all(16),
            children: [
              _heading(context),
              const SizedBox(height: 20),
              const LinearProgressIndicator(),
              const SizedBox(height: 12),
              const Text('Loading payment records...'),
            ],
          );
        }
        if (snapshot.hasError) {
          return ListView(
            padding: const EdgeInsets.all(16),
            children: [
              _heading(context),
              const SizedBox(height: 16),
              Card(
                child: Padding(
                  padding: const EdgeInsets.all(16),
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      const Text('Payment records could not be loaded.'),
                      const SizedBox(height: 8),
                      Text('${snapshot.error}'),
                      const SizedBox(height: 12),
                      FilledButton.icon(
                        onPressed: _retry,
                        icon: const Icon(Icons.refresh),
                        label: const Text('Retry'),
                      ),
                    ],
                  ),
                ),
              ),
            ],
          );
        }

        final data = snapshot.data!;
        final sales = _filteredSales(data);
        return ListView(
          padding: const EdgeInsets.fromLTRB(16, 12, 16, 24),
          children: [
            _heading(context),
            const SizedBox(height: 16),
            _metrics(context, sales, data.paymentStatuses),
            const SizedBox(height: 20),
            Wrap(
              alignment: WrapAlignment.spaceBetween,
              crossAxisAlignment: WrapCrossAlignment.center,
              children: [
                Text(
                  'Payment Ledger',
                  style: Theme.of(
                    context,
                  ).textTheme.titleLarge?.copyWith(fontWeight: FontWeight.w700),
                ),
                Text('${sales.length} records'),
              ],
            ),
            const SizedBox(height: 10),
            _searchAndFilters(data),
            const SizedBox(height: 8),
            if (sales.isEmpty)
              _EmptyWorkflow(
                title: data.sales.isEmpty
                    ? 'No payment records yet.'
                    : 'No sales match the selected search and filters.',
                subtitle: data.sales.isEmpty
                    ? 'Payment summaries appear here when sales exist.'
                    : 'Try another search or clear the selected filters.',
              )
            else
              ...sales.map(
                (sale) => _ledgerCard(
                  sale,
                  data.leads,
                  data.paymentStatuses,
                  data.saleStatuses,
                ),
              ),
          ],
        );
      },
    ),
  );
}

class _PaymentLedgerField extends StatelessWidget {
  const _PaymentLedgerField({required this.label, required this.value});

  final String label;
  final String value;

  @override
  Widget build(BuildContext context) => SizedBox(
    width: 140,
    child: Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Text(label, style: Theme.of(context).textTheme.bodySmall),
        Text(
          value,
          maxLines: 2,
          overflow: TextOverflow.ellipsis,
          style: Theme.of(context).textTheme.titleSmall,
        ),
      ],
    ),
  );
}

class _SaleDataPoint extends StatelessWidget {
  const _SaleDataPoint({required this.label, required this.value});

  final String label;
  final String value;

  @override
  Widget build(BuildContext context) => Column(
    crossAxisAlignment: CrossAxisAlignment.start,
    children: [
      Text(label, style: Theme.of(context).textTheme.bodySmall),
      Text(
        value,
        maxLines: 2,
        overflow: TextOverflow.ellipsis,
        style: Theme.of(context).textTheme.titleSmall,
      ),
    ],
  );
}

String _displayStatus(String value) =>
    value.replaceAllMapped(RegExp(r'\b\w'), (match) => match[0]!.toUpperCase());

String _displaySaleStatus(int id, String label) {
  if (id == 3) return 'Won';
  if (id == 4) return 'Lost';
  return _displayStatus(label);
}

String _statusText(dynamic status, List<_Map> options, {bool sale = false}) {
  final id = _id(status);
  final option = options.where((item) => _id(item['id']) == id);
  final label = option.isEmpty ? '$status' : '${option.first['label'] ?? ''}';
  return sale ? _displaySaleStatus(id ?? 0, label) : _displayStatus(label);
}

String _saleMoney(dynamic value) {
  if (value == null || '$value'.isEmpty) return '—';
  final amount = num.tryParse('$value');
  return amount == null ? '—' : NumberFormat('#,##0.00').format(amount);
}

String _leadOptionLabel(_Map lead) {
  final id = _id(lead['id']) ?? _id(lead['lead_id']);
  final label = '${lead['company'] ?? ''}'.trim().isNotEmpty
      ? '${lead['company']}'
      : '${lead['name'] ?? ''}'.trim().isNotEmpty
      ? '${lead['name']}'
      : 'Lead #${id ?? ''}';
  return label;
}

String _productOptionLabel(_Map product) {
  final id = _id(product['id']);
  final label = '${product['label'] ?? ''}'.trim();
  return label.isNotEmpty ? label : 'Product #${id ?? ''}';
}

String _currentIstDateTime() {
  final now = DateTime.now().toUtc().add(const Duration(minutes: 330));
  return DateFormat("yyyy-MM-dd'T'HH:mm").format(now);
}

String _saleDateTimeForForm(_Map sale) {
  final value = '${sale['created_at'] ?? ''}';
  if (value.isEmpty) return '';
  final metadata = sale['timestamp_metadata'];
  final standardized = metadata is Map && metadata['created_at'] == 'utc-v1';
  final parsed = standardized
      ? _parseStandardizedDate(value).add(const Duration(minutes: 330))
      : DateTime.parse(value.replaceFirst(' ', 'T')).toLocal();
  return DateFormat("yyyy-MM-dd'T'HH:mm").format(parsed);
}

String _formatLocalDateTime(String value) {
  final parsed = DateTime.tryParse(value);
  return parsed == null ? '' : DateFormat.yMMMd().add_jm().format(parsed);
}

String _formatSaleDate(_Map sale) {
  final value = '${sale['created_at'] ?? ''}';
  if (value.isEmpty) return '—';
  final metadata = sale['timestamp_metadata'];
  final standardized = metadata is Map && metadata['created_at'] == 'utc-v1';
  final parsed = standardized
      ? _parseStandardizedDate(value).add(const Duration(minutes: 330))
      : DateTime.parse(value.replaceFirst(' ', 'T')).toLocal();
  return DateFormat.yMMMd().add_jm().format(parsed);
}

DateTime _parseStandardizedDate(String value) {
  final hasZone = RegExp(
    r'(?:Z|[+-]\d{2}:\d{2})$',
    caseSensitive: false,
  ).hasMatch(value);
  return DateTime.parse(hasZone ? value : '${value}Z').toUtc();
}

int? _firstSaleOptionId(dynamic options) {
  if (options is! List || options.isEmpty || options.first is! Map) {
    return null;
  }
  return _id(options.first['id']);
}

String _saleDateTimeToUtcIso(String value) {
  final match = RegExp(
    r'^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})$',
  ).firstMatch(value);
  if (match == null) {
    throw const FormatException('Enter a valid Sale Date & Time.');
  }
  final year = int.parse(match[1]!);
  final month = int.parse(match[2]!);
  final day = int.parse(match[3]!);
  final hour = int.parse(match[4]!);
  final minute = int.parse(match[5]!);
  final istDate = DateTime.utc(year, month, day, hour, minute);
  if (istDate.year != year ||
      istDate.month != month ||
      istDate.day != day ||
      hour > 23 ||
      minute > 59) {
    throw const FormatException('Enter a valid Sale Date & Time.');
  }
  return istDate.subtract(const Duration(minutes: 330)).toIso8601String();
}

String? _validateSaleAmount(String? value, {required bool required}) {
  final amountText = value?.trim() ?? '';
  if (amountText.isEmpty) {
    return required ? 'Sale Price is required.' : null;
  }
  final amount = double.tryParse(amountText);
  if (amount == null || !amount.isFinite || amount < 0) {
    return 'Enter a valid amount of 0 or more.';
  }
  if ((amount * 100 - (amount * 100).round()).abs() > 0.000001) {
    return 'Enter no more than 2 decimal places.';
  }
  return null;
}

String? _decimal(String value) => value.trim().isEmpty ? null : value.trim();
String? _blankNull(String value) => value.trim().isEmpty ? null : value.trim();

Widget _textField(
  TextEditingController controller,
  String label, {
  int lines = 1,
  TextInputType? type,
}) {
  return Padding(
    padding: const EdgeInsets.only(bottom: 9),
    child: TextField(
      controller: controller,
      keyboardType: type,
      maxLines: lines,
      decoration: InputDecoration(labelText: label),
    ),
  );
}

class ProductManagementScreen extends StatefulWidget {
  const ProductManagementScreen({super.key});

  @override
  State<ProductManagementScreen> createState() =>
      _ProductManagementScreenState();
}

class _ProductManagementScreenState extends State<ProductManagementScreen> {
  late Future<List<_Map>> _future;
  List<_Map> _categories = const [];

  @override
  void initState() {
    super.initState();
    _future = _load();
  }

  Future<List<_Map>> _load() async {
    final values = await Future.wait([
      CrmApi.get('/admin/products'),
      CrmApi.get('/admin/product-categories'),
    ]);
    _categories = _list(values[1], 'categories');
    return _list(values[0], 'products');
  }

  Future<void> _refresh() async {
    final future = _load();
    setState(() {
      _future = future;
    });
    await future;
  }

  Future<void> _edit(_Map? product) async {
    try {
      if (_categories.isEmpty) await _load();
      _Map? currentProduct;
      final id = _id(product?['product_id']);
      if (id != null) {
        final response = await CrmApi.get('/admin/products/$id');
        final value = response['product'];
        if (value is! Map) {
          throw const FormatException('The product response was invalid.');
        }
        currentProduct = value.map((key, value) => MapEntry('$key', value));
      }
      if (!mounted) return;
      final form = await showDialog<_ProductFormValue>(
        context: context,
        builder: (_) =>
            _ProductForm(categories: _categories, product: currentProduct),
      );
      if (form == null) return;
      final response = await CrmApi.multipart(
        id == null ? '/admin/products' : '/admin/products/$id',
        fields: form.fields,
        fileField: 'image',
        fileName: form.fileName,
        fileBytes: form.fileBytes,
        put: id != null,
      );
      await _refresh();
      if (mounted && id == null) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(
            content: Text(
              'Product ${_value(response['product']?['product_name'], 'saved')}.',
            ),
          ),
        );
      }
    } catch (error) {
      if (mounted) _error(context, error);
    }
  }

  Future<void> _delete(_Map product) async {
    final id = _id(product['product_id']);
    if (id == null) return;
    final confirmed = await showDialog<bool>(
      context: context,
      builder: (context) => AlertDialog(
        title: const Text('Delete product?'),
        content: Text('Delete ${_value(product['product_name'])}?'),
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
    try {
      await CrmApi.delete('/admin/products/$id');
      await _refresh();
    } catch (error) {
      if (mounted) _error(context, error);
    }
  }

  Future<void> _publish(_Map product, String platform) async {
    final id = _id(product['product_id']);
    if (id == null) return;
    try {
      int? facebookAccountId;
      if (platform == 'Facebook') {
        if (product['status'] != 1 ||
            _value(product['image_path'], '').isEmpty) {
          _error(
            context,
            'Only active products with an image can be published to Facebook.',
          );
          return;
        }
        final response = await CrmApi.get(
          '/admin/settings/integrations/facebook',
        );
        if (!mounted) return;
        final accounts = _list(
          response,
          'accounts',
        ).where((account) => account['status'] == 1).toList();
        if (accounts.isEmpty) {
          _error(context, 'Connect an active Facebook Page before publishing.');
          return;
        }
        facebookAccountId = await _chooseFacebookAccount(accounts);
        if (!mounted) return;
        if (facebookAccountId == null) return;
        final selectedAccount = accounts.firstWhere(
          (account) => _id(account['social_account_id']) == facebookAccountId,
        );
        final confirmed = await showDialog<bool>(
          context: context,
          builder: (context) => AlertDialog(
            title: const Text('Confirm Facebook publishing'),
            content: Text(
              'Publish "${_value(product['product_name'])}" to '
              '"${_value(selectedAccount['username'], 'Facebook Page')}"? '
              'This creates a public post.',
            ),
            actions: [
              TextButton(
                onPressed: () => Navigator.pop(context, false),
                child: const Text('Cancel'),
              ),
              FilledButton(
                onPressed: () => Navigator.pop(context, true),
                child: const Text('Publish'),
              ),
            ],
          ),
        );
        if (!mounted) return;
        if (confirmed != true) return;
      }
      final response = await CrmApi.post(
        '/admin/products/$id/publish/${platform.toLowerCase()}',
        body: facebookAccountId == null
            ? null
            : {'social_account_id': facebookAccountId},
      );
      _Map? facebookMapping;
      if (platform == 'Facebook') {
        try {
          final externalPostId = _value(response['external_post_id'], '');
          if (externalPostId.isEmpty) {
            throw const FormatException(
              'The publishing response did not include a post ID.',
            );
          }
          final posts = _list(
            await CrmApi.get('/admin/social-media-posts'),
            'social_media_posts',
          );
          for (final post in posts) {
            if (_id(post['product_id']) == id &&
                post['platform'] == 'Facebook' &&
                _id(post['status']) == 1 &&
                '${post['external_post_id']}' == externalPostId) {
              facebookMapping = post;
              break;
            }
          }
          if (facebookMapping == null) {
            throw const FormatException(
              'The active Social Media Posts mapping could not be confirmed.',
            );
          }
        } catch (error) {
          if (mounted) {
            _error(context, 'The product was published, but $error');
          }
          return;
        }
      }
      if (mounted) {
        await showDialog<void>(
          context: context,
          builder: (context) => AlertDialog(
            title: Text('$platform publishing'),
            content: SingleChildScrollView(
              child: Text(
                facebookMapping == null
                    ? const JsonEncoder.withIndent('  ').convert(response)
                    : 'Active Social Media Posts mapping confirmed '
                          '(Post ID: ${facebookMapping['external_post_id']}).\n\n'
                          '${const JsonEncoder.withIndent('  ').convert(response)}',
              ),
            ),
            actions: [
              TextButton(
                onPressed: () => Navigator.pop(context),
                child: const Text('Done'),
              ),
            ],
          ),
        );
      }
    } catch (error) {
      if (mounted) _error(context, error);
    }
  }

  Future<int?> _chooseFacebookAccount(List<_Map> accounts) {
    int? selectedId;
    return showDialog<int>(
      context: context,
      builder: (context) => StatefulBuilder(
        builder: (context, setDialogState) => AlertDialog(
          title: const Text('Choose Facebook Page'),
          content: SizedBox(
            width: 440,
            child: Column(
              mainAxisSize: MainAxisSize.min,
              children: accounts.map((account) {
                final id = _id(account['social_account_id']);
                if (id == null) return const SizedBox.shrink();
                final selected = selectedId == id;
                return ListTile(
                  selected: selected,
                  leading: Icon(
                    selected
                        ? Icons.radio_button_checked
                        : Icons.radio_button_unchecked,
                  ),
                  onTap: () => setDialogState(() => selectedId = id),
                  title: Text(_value(account['username'], 'Facebook Page')),
                  subtitle: Text(
                    '${_value(account['account_type'], 'Page')} · '
                    '${_value(account['external_account_id_masked'])}',
                  ),
                );
              }).toList(),
            ),
          ),
          actions: [
            TextButton(
              onPressed: () => Navigator.pop(context),
              child: const Text('Cancel'),
            ),
            FilledButton(
              onPressed: selectedId == null
                  ? null
                  : () => Navigator.pop(context, selectedId),
              child: const Text('Publish'),
            ),
          ],
        ),
      ),
    );
  }

  Future<void> _view(_Map product) async {
    final id = _id(product['product_id']);
    if (id == null) return;
    try {
      final response = await CrmApi.get('/admin/products/$id');
      final value = response['product'];
      if (value is! Map) {
        throw const FormatException('The product response was invalid.');
      }
      final details = value.map((key, value) => MapEntry('$key', value));
      if (!mounted) return;
      await Navigator.of(context).push<void>(
        MaterialPageRoute<void>(
          builder: (_) => _ProductDetailsScreen(product: details),
        ),
      );
    } catch (error) {
      if (mounted) _error(context, error);
    }
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      floatingActionButton: FloatingActionButton.extended(
        onPressed: () => _edit(null),
        icon: const Icon(Icons.add),
        label: const Text('Add product'),
      ),
      body: RefreshIndicator(
        onRefresh: _refresh,
        child: FutureBuilder<List<_Map>>(
          future: _future,
          builder: (context, snapshot) {
            if (snapshot.connectionState != ConnectionState.done &&
                !snapshot.hasData) {
              return const Center(child: CircularProgressIndicator());
            }
            if (snapshot.hasError) {
              return _WorkflowError(error: snapshot.error!, retry: _refresh);
            }
            final products = snapshot.data ?? const [];
            return ListView(
              padding: const EdgeInsets.fromLTRB(16, 8, 16, 92),
              children: [
                Card(
                  child: ListTile(
                    leading: const Icon(Icons.category_outlined),
                    title: const Text('Product categories'),
                    subtitle: Text(
                      _categories.isEmpty
                          ? 'No active categories found'
                          : _categories.map((item) => item['title']).join(', '),
                    ),
                  ),
                ),
                if (products.isEmpty)
                  const _EmptyWorkflow(
                    title: 'No products',
                    subtitle: 'Add a product to the existing catalog.',
                  ),
                ...products.map((product) {
                  final imagePath = _value(product['image_path'], '');
                  final name = _value(product['product_name']);
                  final status = _id(product['status']);
                  final productId = _value(product['product_id']);
                  return Card(
                    key: ValueKey('product-card-${product['product_id']}'),
                    clipBehavior: Clip.antiAlias,
                    child: ExpansionTile(
                      key: PageStorageKey<String>('product-$productId'),
                      tilePadding: const EdgeInsets.symmetric(
                        horizontal: 12,
                        vertical: 6,
                      ),
                      childrenPadding: const EdgeInsets.fromLTRB(14, 0, 14, 12),
                      leading: Semantics(
                        image: true,
                        label: 'Product image for $name',
                        child: SizedBox(
                          width: 52,
                          height: 52,
                          child: imagePath.isEmpty
                              ? const DecoratedBox(
                                  decoration: BoxDecoration(
                                    color: Color(0xFFF1F3F5),
                                  ),
                                  child: Center(
                                    child: Icon(
                                      Icons.inventory_2_outlined,
                                      size: 22,
                                    ),
                                  ),
                                )
                              : Image.network(
                                  '${CrmApi.baseUrl}$imagePath',
                                  fit: BoxFit.cover,
                                  errorBuilder: (_, _, _) =>
                                      const Icon(Icons.broken_image_outlined),
                                ),
                        ),
                      ),
                      title: Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          Text(
                            name,
                            maxLines: 2,
                            overflow: TextOverflow.ellipsis,
                            style: Theme.of(context).textTheme.titleMedium
                                ?.copyWith(fontWeight: FontWeight.w700),
                          ),
                          const SizedBox(height: 2),
                          Text(
                            'Selling price',
                            style: Theme.of(context).textTheme.labelSmall,
                          ),
                          Text(
                            _productAmount(product['selling_price']),
                            style: Theme.of(context).textTheme.titleLarge
                                ?.copyWith(
                                  color: Theme.of(context).colorScheme.primary,
                                  fontWeight: FontWeight.w700,
                                ),
                          ),
                          Wrap(
                            spacing: 8,
                            runSpacing: 2,
                            crossAxisAlignment: WrapCrossAlignment.center,
                            children: [
                              Chip(
                                visualDensity: VisualDensity.compact,
                                padding: EdgeInsets.zero,
                                label: Text(
                                  'Status: ${status == 1 ? 'ACTIVE' : 'INACTIVE'}',
                                ),
                              ),
                              Text(
                                'Code: ${_value(product['product_code'])}',
                                style: Theme.of(context).textTheme.bodySmall,
                              ),
                            ],
                          ),
                          Text(
                            'Category: ${_value(product['category_title'])}',
                            maxLines: 1,
                            overflow: TextOverflow.ellipsis,
                            style: Theme.of(context).textTheme.bodySmall,
                          ),
                        ],
                      ),
                      children: [
                        const Divider(height: 1),
                        Padding(
                          padding: const EdgeInsets.only(top: 12),
                          child: Column(
                            crossAxisAlignment: CrossAxisAlignment.start,
                            children: [
                              Text(
                                'Description',
                                style: Theme.of(context).textTheme.labelMedium,
                              ),
                              SelectableText(
                                _value(product['product_description']),
                                key: PageStorageKey<String>(
                                  'product-description-$productId',
                                ),
                              ),
                              const SizedBox(height: 12),
                              Wrap(
                                spacing: 12,
                                runSpacing: 10,
                                children: [
                                  _ProductListValue(
                                    label: 'Product ID',
                                    value: productId,
                                  ),
                                  _ProductListValue(
                                    label: 'Cost Price',
                                    value: _productAmount(
                                      product['cost_price'],
                                    ),
                                  ),
                                  _ProductListValue(
                                    label: 'Tax',
                                    value: _productPercent(
                                      product['tax_percentage'],
                                    ),
                                  ),
                                  _ProductListValue(
                                    label: 'Discount',
                                    value: _productPercent(
                                      product['discount_percentage'],
                                    ),
                                  ),
                                ],
                              ),
                              const SizedBox(height: 8),
                              Wrap(
                                alignment: WrapAlignment.spaceBetween,
                                crossAxisAlignment: WrapCrossAlignment.center,
                                children: [
                                  TextButton.icon(
                                    onPressed: () => _view(product),
                                    icon: const Icon(Icons.visibility_outlined),
                                    label: const Text('View details'),
                                  ),
                                  PopupMenuButton<String>(
                                    tooltip: 'Actions for product $productId',
                                    onSelected: (action) {
                                      if (action == 'edit') _edit(product);
                                      if (action == 'delete') _delete(product);
                                      if (action == 'facebook') {
                                        _publish(product, 'Facebook');
                                      }
                                      if (action == 'instagram') {
                                        _publish(product, 'Instagram');
                                      }
                                    },
                                    itemBuilder: (_) => const [
                                      PopupMenuItem(
                                        value: 'edit',
                                        child: Text('Edit'),
                                      ),
                                      PopupMenuItem(
                                        value: 'delete',
                                        child: Text('Delete'),
                                      ),
                                      PopupMenuDivider(),
                                      PopupMenuItem(
                                        value: 'facebook',
                                        child: Text('Publish to Facebook'),
                                      ),
                                      PopupMenuItem(
                                        value: 'instagram',
                                        child: Text('Publish to Instagram'),
                                      ),
                                    ],
                                  ),
                                ],
                              ),
                            ],
                          ),
                        ),
                      ],
                    ),
                  );
                }),
              ],
            );
          },
        ),
      ),
    );
  }
}

class _ProductFormValue {
  const _ProductFormValue(this.fields, this.fileName, this.fileBytes);

  final Map<String, String> fields;
  final String? fileName;
  final List<int>? fileBytes;
}

class _ProductForm extends StatefulWidget {
  const _ProductForm({required this.categories, this.product});

  final List<_Map> categories;
  final _Map? product;

  @override
  State<_ProductForm> createState() => _ProductFormState();
}

class _ProductFormState extends State<_ProductForm> {
  final _picker = ImagePicker();
  final _formKey = GlobalKey<FormState>();
  late final _name = TextEditingController(
    text: _value(widget.product?['product_name'], ''),
  );
  late final _code = TextEditingController(
    text: _value(widget.product?['product_code'], ''),
  );
  late final _description = TextEditingController(
    text: _value(widget.product?['product_description'], ''),
  );
  late final _cost = TextEditingController(
    text: _value(widget.product?['cost_price'], ''),
  );
  late final _selling = TextEditingController(
    text: _value(widget.product?['selling_price'], ''),
  );
  late final _tax = TextEditingController(
    text: _value(widget.product?['tax_percentage'], ''),
  );
  late final _discount = TextEditingController(
    text: _value(widget.product?['discount_percentage'], ''),
  );
  late int? _category = _id(widget.product?['category_id']);
  late int _status = _id(widget.product?['status']) ?? 1;
  String? _fileName;
  List<int>? _image;
  String? _imageError;

  @override
  void dispose() {
    for (final controller in [
      _name,
      _code,
      _description,
      _cost,
      _selling,
      _tax,
      _discount,
    ]) {
      controller.dispose();
    }
    super.dispose();
  }

  Future<void> _pickImage() async {
    try {
      final image = await _picker.pickImage(source: ImageSource.gallery);
      if (image == null) return;
      final bytes = await image.readAsBytes();
      final extension = image.name.split('.').last.toLowerCase();
      if (!const {'jpg', 'jpeg', 'png', 'gif', 'webp'}.contains(extension)) {
        setState(() {
          _imageError = 'Upload a JPEG, PNG, GIF, or WebP image.';
          _fileName = null;
          _image = null;
        });
        return;
      }
      if (bytes.length > 5 * 1024 * 1024) {
        setState(() {
          _imageError = 'Image must be 5 MB or smaller.';
          _fileName = null;
          _image = null;
        });
        return;
      }
      setState(() {
        _imageError = null;
        _fileName = image.name;
        _image = bytes;
      });
    } catch (error) {
      setState(() {
        _imageError = 'Could not select the product image: $error';
      });
    }
  }

  String? _requiredText(String? value, String label) {
    if (value == null || value.trim().isEmpty) return '$label is required.';
    return null;
  }

  String? _numberValidation(String? value, String label, {double? maximum}) {
    final input = value?.trim() ?? '';
    if (input.isEmpty) return null;
    final amount = double.tryParse(input);
    if (amount == null || !amount.isFinite || amount < 0) {
      return 'Enter a valid $label greater than or equal to 0.';
    }
    if (maximum != null && amount > maximum) {
      return '$label must be between 0 and ${maximum.toInt()}.';
    }
    final decimalParts = input.split('.');
    final decimalPlaces = decimalParts.length > 1 ? decimalParts[1].length : 0;
    if (decimalPlaces > 2) {
      return '$label can have at most 2 decimal places.';
    }
    return null;
  }

  Widget _productInput(
    TextEditingController controller,
    String label, {
    String? Function(String?)? validator,
    int? maxLength,
    int lines = 1,
    bool numeric = false,
  }) {
    return Padding(
      padding: const EdgeInsets.only(bottom: 10),
      child: TextFormField(
        key: ValueKey(
          'product-field-${label.toLowerCase().replaceAll(' ', '-')}',
        ),
        controller: controller,
        validator: validator,
        maxLength: maxLength,
        maxLines: lines,
        keyboardType: numeric
            ? const TextInputType.numberWithOptions(decimal: true)
            : null,
        decoration: InputDecoration(labelText: label),
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    final isCreate = widget.product == null;
    return AlertDialog(
      title: Text(isCreate ? 'Add product' : 'Edit product'),
      content: SizedBox(
        width: 440,
        child: SingleChildScrollView(
          child: Form(
            key: _formKey,
            child: Column(
              mainAxisSize: MainAxisSize.min,
              children: [
                _productInput(
                  _name,
                  'Product Name',
                  maxLength: 255,
                  validator: (value) => _requiredText(value, 'Product Name'),
                ),
                _productInput(_code, 'Product Code', maxLength: 100),
                _productInput(_description, 'Product Description', lines: 3),
                _productInput(
                  _cost,
                  'Cost Price',
                  numeric: true,
                  validator: (value) => _numberValidation(value, 'Cost Price'),
                ),
                _productInput(
                  _selling,
                  'Selling Price',
                  numeric: true,
                  validator: (value) =>
                      _numberValidation(value, 'Selling Price'),
                ),
                _productInput(
                  _tax,
                  'Tax Percentage',
                  numeric: true,
                  validator: (value) =>
                      _numberValidation(value, 'Tax Percentage', maximum: 100),
                ),
                _productInput(
                  _discount,
                  'Discount Percentage',
                  numeric: true,
                  validator: (value) => _numberValidation(
                    value,
                    'Discount Percentage',
                    maximum: 100,
                  ),
                ),
                DropdownButtonFormField<int>(
                  initialValue: _category,
                  validator: (value) => isCreate && value == null
                      ? 'Category is required.'
                      : null,
                  decoration: const InputDecoration(labelText: 'Category *'),
                  items: [
                    ...widget.categories.map(
                      (item) => DropdownMenuItem<int>(
                        value: _id(item['category_id']),
                        child: Text(_value(item['title'])),
                      ),
                    ),
                    if (_category != null &&
                        !widget.categories.any(
                          (item) => _id(item['category_id']) == _category,
                        ))
                      DropdownMenuItem<int>(
                        value: _category,
                        enabled: false,
                        child: Text(
                          _value(
                            widget.product?['category_title'],
                            'Current inactive category',
                          ),
                        ),
                      ),
                  ],
                  onChanged: (value) => setState(() => _category = value),
                ),
                const SizedBox(height: 10),
                DropdownButtonFormField<int>(
                  initialValue: _status,
                  decoration: const InputDecoration(labelText: 'Status'),
                  items: const [
                    DropdownMenuItem(value: 1, child: Text('Active')),
                    DropdownMenuItem(value: 2, child: Text('Inactive')),
                  ],
                  onChanged: (value) => setState(() => _status = value ?? 1),
                ),
                const SizedBox(height: 12),
                Align(
                  alignment: Alignment.centerLeft,
                  child: Text(
                    'Product Image${isCreate ? ' *' : ''}',
                    style: Theme.of(context).textTheme.labelLarge,
                  ),
                ),
                if (_image != null)
                  Padding(
                    padding: const EdgeInsets.symmetric(vertical: 8),
                    child: Image.memory(
                      Uint8List.fromList(_image!),
                      height: 120,
                      fit: BoxFit.contain,
                    ),
                  )
                else if (_value(widget.product?['image_path'], '').isNotEmpty)
                  Padding(
                    padding: const EdgeInsets.symmetric(vertical: 8),
                    child: Image.network(
                      '${CrmApi.baseUrl}${widget.product!['image_path']}',
                      height: 120,
                      fit: BoxFit.contain,
                      errorBuilder: (_, _, _) => const Text(
                        'Current product image could not be loaded.',
                      ),
                    ),
                  ),
                Align(
                  alignment: Alignment.centerLeft,
                  child: OutlinedButton.icon(
                    onPressed: _pickImage,
                    icon: const Icon(Icons.image_outlined),
                    label: Text(
                      _fileName ??
                          (isCreate
                              ? 'Choose Product Image'
                              : 'Replace Product Image'),
                    ),
                  ),
                ),
                const Align(
                  alignment: Alignment.centerLeft,
                  child: Text('JPEG, PNG, GIF, or WebP. Maximum 5 MB.'),
                ),
                if (_imageError != null)
                  Align(
                    alignment: Alignment.centerLeft,
                    child: Padding(
                      padding: const EdgeInsets.only(top: 6),
                      child: Text(
                        _imageError!,
                        style: TextStyle(
                          color: Theme.of(context).colorScheme.error,
                        ),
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
          onPressed: () => Navigator.pop(context),
          child: const Text('Cancel'),
        ),
        FilledButton(
          onPressed: () {
            if (!_formKey.currentState!.validate()) return;
            if (isCreate && _image == null) {
              setState(() {
                _imageError = 'Product image is required.';
              });
              return;
            }
            Navigator.pop(
              context,
              _ProductFormValue(
                {
                  'product_name': _name.text.trim(),
                  'product_description': _description.text.trim(),
                  'product_code': _code.text.trim(),
                  'cost_price': _cost.text.trim(),
                  'selling_price': _selling.text.trim(),
                  'tax_percentage': _tax.text.trim(),
                  'discount_percentage': _discount.text.trim(),
                  'status': '$_status',
                  if (_category != null) 'category_id': '$_category',
                },
                _fileName,
                _image,
              ),
            );
          },
          child: Text(isCreate ? 'Add Product' : 'Save Changes'),
        ),
      ],
    );
  }
}

class _ProductDetailsScreen extends StatelessWidget {
  const _ProductDetailsScreen({required this.product});

  final _Map product;

  @override
  Widget build(BuildContext context) {
    final imagePath = _value(product['image_path'], '');
    final status = _id(product['status']);
    return Scaffold(
      appBar: AppBar(title: const Text('Product Details')),
      body: ListView(
        padding: const EdgeInsets.all(16),
        children: [
          Card(
            clipBehavior: Clip.antiAlias,
            child: Padding(
              padding: const EdgeInsets.all(12),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  const Text('Product Image'),
                  const SizedBox(height: 8),
                  if (imagePath.isEmpty)
                    const SizedBox(
                      height: 180,
                      child: Center(child: Text('Not available')),
                    )
                  else
                    Semantics(
                      image: true,
                      label:
                          'Product image for ${_value(product['product_name'])}',
                      child: Image.network(
                        '${CrmApi.baseUrl}$imagePath',
                        height: 240,
                        width: double.infinity,
                        fit: BoxFit.contain,
                        errorBuilder: (_, _, _) => const SizedBox(
                          height: 180,
                          child: Center(child: Text('Could not be loaded')),
                        ),
                      ),
                    ),
                ],
              ),
            ),
          ),
          Card(
            child: Padding(
              padding: const EdgeInsets.all(16),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  _ProductDetailValue(
                    label: 'Product Name',
                    value: _value(product['product_name']),
                  ),
                  _ProductDetailValue(
                    label: 'Product Code',
                    value: _value(product['product_code']),
                  ),
                  _ProductDetailValue(
                    label: 'Category',
                    value: _value(product['category_title']),
                  ),
                  _ProductDetailValue(
                    label: 'Description',
                    value: _value(product['product_description']),
                  ),
                  _ProductDetailValue(
                    label: 'Cost Price',
                    value: _productAmount(product['cost_price']),
                  ),
                  _ProductDetailValue(
                    label: 'Sale Price',
                    value: _productAmount(product['selling_price']),
                  ),
                  _ProductDetailValue(
                    label: 'Tax',
                    value: _productPercent(product['tax_percentage']),
                  ),
                  _ProductDetailValue(
                    label: 'Discount',
                    value: _productPercent(product['discount_percentage']),
                  ),
                  _ProductDetailValue(
                    label: 'Status',
                    value: status == 1 ? 'ACTIVE' : 'INACTIVE',
                  ),
                ],
              ),
            ),
          ),
        ],
      ),
    );
  }
}

class _ProductListValue extends StatelessWidget {
  const _ProductListValue({required this.label, required this.value});

  final String label;
  final String value;

  @override
  Widget build(BuildContext context) => SizedBox(
    width: 145,
    child: Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Text(label, style: Theme.of(context).textTheme.labelMedium),
        SelectableText(
          value,
          key: PageStorageKey<String>('product-value-$label-$value'),
        ),
      ],
    ),
  );
}

class _ProductDetailValue extends StatelessWidget {
  const _ProductDetailValue({required this.label, required this.value});

  final String label;
  final String value;

  @override
  Widget build(BuildContext context) => Padding(
    padding: const EdgeInsets.symmetric(vertical: 8),
    child: Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Text(label, style: Theme.of(context).textTheme.labelMedium),
        const SizedBox(height: 2),
        Text(value),
      ],
    ),
  );
}

String _productAmount(dynamic value) {
  if (value == null || '$value'.trim().isEmpty) return '—';
  final amount = double.tryParse('$value');
  return amount == null ? '$value' : amount.toStringAsFixed(2);
}

String _productPercent(dynamic value) {
  if (value == null || '$value'.trim().isEmpty) return '—';
  return '$value%';
}

class StaffManagementScreen extends StatefulWidget {
  const StaffManagementScreen({required this.businessManagers, super.key});

  final bool businessManagers;

  @override
  State<StaffManagementScreen> createState() => _StaffManagementScreenState();
}

class _StaffPageData {
  const _StaffPageData({
    required this.records,
    required this.currentPage,
    required this.pageSize,
    required this.totalCount,
    required this.hasPrevious,
    required this.hasNext,
  });

  final List<_Map> records;
  final int currentPage;
  final int pageSize;
  final int totalCount;
  final bool hasPrevious;
  final bool hasNext;
}

class _StaffFilterSelection {
  const _StaffFilterSelection({required this.status, this.clearSearch = false});

  final String status;
  final bool clearSearch;
}

class _StaffManagementScreenState extends State<StaffManagementScreen> {
  static const _pageSize = 50;

  late Future<_StaffPageData> _future;
  final _searchController = TextEditingController();
  Timer? _searchTimer;
  String _searchInput = '';
  String _search = '';
  String _status = 'all';
  bool _includeArchived = false;
  int _page = 1;
  int? _busyUserId;

  String get _path => widget.businessManagers
      ? '/admin/business-managers'
      : '/admin/sales-persons';

  String get _recordsKey =>
      widget.businessManagers ? 'business_managers' : 'sales_persons';

  String get _title =>
      widget.businessManagers ? 'Business Managers' : 'Sales Persons';

  @override
  void initState() {
    super.initState();
    _future = _load();
  }

  @override
  void dispose() {
    _searchTimer?.cancel();
    _searchController.dispose();
    super.dispose();
  }

  _StaffPageData _pageFromResponse(_Map response) {
    final value = response[_recordsKey];
    if (value is! List || value.any((item) => item is! Map)) {
      throw FormatException(
        'The $_title response did not contain a valid list.',
      );
    }
    return _StaffPageData(
      records: value
          .whereType<Map>()
          .map((item) => item.map((key, value) => MapEntry('$key', value)))
          .toList(),
      currentPage: _requiredStaffInt(response, 'current_page'),
      pageSize: _requiredStaffInt(response, 'page_size'),
      totalCount: _requiredStaffInt(response, 'total_count'),
      hasPrevious: _requiredStaffBool(response, 'has_previous'),
      hasNext: _requiredStaffBool(response, 'has_next'),
    );
  }

  Map<String, String> _queryForPage(int page, {bool includeSearch = true}) {
    final query = <String, String>{
      'page': '$page',
      'page_size': '$_pageSize',
      'status': _status,
    };
    if (widget.businessManagers) {
      query['include_archived'] = '$_includeArchived';
    }
    if (includeSearch && _search.isNotEmpty) {
      query['search'] = _search;
    }
    return query;
  }

  Future<_StaffPageData> _load() async {
    if (_search.isEmpty || !RegExp(r'^\d+$').hasMatch(_search)) {
      return _pageFromResponse(
        await CrmApi.get(_path, query: _queryForPage(_page)),
      );
    }

    final allRecords = <_Map>[];
    var requestedPage = 1;
    var hasNextPage = true;
    while (hasNextPage) {
      final response = await CrmApi.get(
        _path,
        query: _queryForPage(requestedPage, includeSearch: false),
      );
      final result = _pageFromResponse(response);
      allRecords.addAll(result.records);
      hasNextPage = result.hasNext;
      requestedPage += 1;
    }

    final digits = _search;
    final matches = allRecords.where((person) {
      final id = _id(person['user_id']);
      final phoneDigits = (person['phone'] ?? '').toString().replaceAll(
        RegExp(r'\D'),
        '',
      );
      return (id != null && '$id'.contains(digits)) ||
          phoneDigits.contains(digits);
    }).toList();
    final totalPages = (matches.length + _pageSize - 1) ~/ _pageSize;
    final start = (_page - 1) * _pageSize;
    final end = start + _pageSize < matches.length
        ? start + _pageSize
        : matches.length;
    return _StaffPageData(
      records: start >= matches.length ? const [] : matches.sublist(start, end),
      currentPage: _page,
      pageSize: _pageSize,
      totalCount: matches.length,
      hasPrevious: _page > 1,
      hasNext: _page < totalPages,
    );
  }

  Future<void> _refresh() async {
    try {
      var future = _load();
      setState(() {
        _future = future;
      });
      var result = await future;
      while (result.records.isEmpty && _page > 1) {
        setState(() {
          _page -= 1;
          future = _load();
          _future = future;
        });
        result = await future;
      }
    } catch (error) {
      if (mounted) _error(context, error);
    }
  }

  void _searchChanged(String value) {
    setState(() => _searchInput = value);
    _searchTimer?.cancel();
    _searchTimer = Timer(const Duration(milliseconds: 250), () {
      if (!mounted) return;
      final nextSearch = _searchInput.trim();
      if (nextSearch == _search) return;
      setState(() {
        _search = nextSearch;
        _page = 1;
      });
      _refresh();
    });
  }

  bool get _hasActiveFilters =>
      _searchInput.trim().isNotEmpty || _status != 'all';

  void _clearFilters() {
    _searchTimer?.cancel();
    _searchController.clear();
    setState(() {
      _searchInput = '';
      _search = '';
      _status = 'all';
      _page = 1;
    });
    _refresh();
  }

  Future<void> _showFilters() async {
    var selectedStatus = _status;
    final selection = await showModalBottomSheet<_StaffFilterSelection>(
      context: context,
      isScrollControlled: true,
      useSafeArea: true,
      builder: (context) => StatefulBuilder(
        builder: (context, setSheetState) => Padding(
          padding: EdgeInsets.fromLTRB(
            20,
            18,
            20,
            20 + MediaQuery.viewInsetsOf(context).bottom,
          ),
          child: Column(
            mainAxisSize: MainAxisSize.min,
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              Text(
                'Filter $_title',
                style: Theme.of(context).textTheme.titleLarge,
              ),
              const SizedBox(height: 18),
              DropdownButtonFormField<String>(
                initialValue: selectedStatus,
                decoration: const InputDecoration(labelText: 'Status'),
                items: const [
                  DropdownMenuItem(value: 'all', child: Text('All')),
                  DropdownMenuItem(value: 'active', child: Text('Active')),
                  DropdownMenuItem(value: 'inactive', child: Text('Inactive')),
                ],
                onChanged: (value) {
                  if (value != null) {
                    setSheetState(() => selectedStatus = value);
                  }
                },
              ),
              const SizedBox(height: 18),
              Row(
                children: [
                  TextButton(
                    onPressed: _hasActiveFilters
                        ? () => Navigator.pop(
                            context,
                            const _StaffFilterSelection(
                              status: 'all',
                              clearSearch: true,
                            ),
                          )
                        : null,
                    child: const Text('Clear Filters'),
                  ),
                  const Spacer(),
                  FilledButton(
                    onPressed: () => Navigator.pop(
                      context,
                      _StaffFilterSelection(status: selectedStatus),
                    ),
                    child: const Text('Apply'),
                  ),
                ],
              ),
            ],
          ),
        ),
      ),
    );
    if (selection == null) return;

    _searchTimer?.cancel();
    if (selection.clearSearch) _searchController.clear();
    setState(() {
      _status = selection.status;
      if (selection.clearSearch) {
        _searchInput = '';
        _search = '';
      } else {
        _search = _searchInput.trim();
      }
      _page = 1;
    });
    _refresh();
  }

  Future<void> _toggleArchived() async {
    _searchTimer?.cancel();
    setState(() {
      _includeArchived = !_includeArchived;
      _search = _searchInput.trim();
      _page = 1;
    });
    await _refresh();
  }

  Future<void> _edit(_Map? person) async {
    final userId = _id(person?['user_id']);
    if (person != null && userId == null) {
      _error(context, 'This staff record does not have a valid user ID.');
      return;
    }
    final saved = await Navigator.of(context).push<bool>(
      MaterialPageRoute<bool>(
        builder: (_) => _StaffFormScreen(
          path: _path,
          title: widget.businessManagers ? 'Business Manager' : 'Sales Person',
          businessManagers: widget.businessManagers,
          userId: userId,
          onSave: (form) async {
            if (userId == null) {
              await CrmApi.post(_path, body: form);
            } else {
              await CrmApi.patch('$_path/$userId', body: form);
            }
          },
        ),
      ),
    );
    if (saved != true || !mounted) return;
    await _refresh();
    if (mounted) {
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(
          content: Text(
            '${widget.businessManagers ? 'Business Manager' : 'Sales Person'} '
            '${userId == null ? 'added' : 'updated'} successfully.',
          ),
        ),
      );
    }
  }

  Future<void> _delete(_Map person) async {
    final id = _id(person['user_id']);
    if (id == null) return;
    final confirmed = await showDialog<bool>(
      context: context,
      builder: (context) => AlertDialog(
        title: Text(
          widget.businessManagers
              ? 'Delete Business Manager?'
              : 'Delete Sales Person?',
        ),
        content: Text(
          widget.businessManagers
              ? 'Are you sure you want to delete this Business Manager?'
              : 'Delete ${person['first_name'] ?? ''} '
                    '${person['last_name'] ?? 'this sales person'}?',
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
    try {
      setState(() => _busyUserId = id);
      await CrmApi.delete('$_path/$id');
      await _refresh();
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(
            content: Text(
              '${widget.businessManagers ? 'Business Manager' : 'Sales Person'} '
              'deleted.',
            ),
          ),
        );
      }
    } catch (error) {
      if (mounted) _error(context, error);
    } finally {
      if (mounted) setState(() => _busyUserId = null);
    }
  }

  Future<void> _restore(_Map person) async {
    final id = _id(person['user_id']);
    if (id == null) return;
    try {
      setState(() => _busyUserId = id);
      await CrmApi.patch(
        '$_path/$id',
        body: {
          'first_name': person['first_name'],
          'last_name': person['last_name'],
          'email': person['email'],
          'phone': person['phone'],
          'status': 1,
        },
      );
      await _refresh();
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          const SnackBar(content: Text('Business Manager restored.')),
        );
      }
    } catch (error) {
      if (mounted) _error(context, error);
    } finally {
      if (mounted) setState(() => _busyUserId = null);
    }
  }

  Future<void> _manageAssignments(_Map person) async {
    final id = _id(person['user_id']);
    if (id == null) return;
    await Navigator.of(context).push<void>(
      MaterialPageRoute(
        builder: (_) => _ManagerAssignmentsScreen(
          managerId: id,
          managerName: _value(person['first_name']),
        ),
      ),
    );
    if (mounted) await _refresh();
  }

  void _onAction(String action, _Map person) {
    switch (action) {
      case 'edit':
        _edit(person);
      case 'delete':
        _delete(person);
      case 'restore':
        _restore(person);
      case 'assign':
        _manageAssignments(person);
    }
  }

  Widget _searchAndFilters(BuildContext context) {
    final colors = Theme.of(context).colorScheme;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        Row(
          children: [
            Expanded(
              child: TextField(
                controller: _searchController,
                onChanged: _searchChanged,
                textInputAction: TextInputAction.search,
                decoration: InputDecoration(
                  hintText: 'Search name, email, phone, or ID',
                  prefixIcon: const Icon(Icons.search),
                  suffixIcon: _searchInput.isEmpty
                      ? null
                      : IconButton(
                          tooltip: 'Clear search',
                          onPressed: () {
                            _searchController.clear();
                            _searchChanged('');
                          },
                          icon: const Icon(Icons.close),
                        ),
                ),
              ),
            ),
            const SizedBox(width: 8),
            IconButton.filledTonal(
              tooltip: 'Filter $_title',
              onPressed: _showFilters,
              icon: const Icon(Icons.tune),
            ),
          ],
        ),
        const SizedBox(height: 8),
        Wrap(
          spacing: 8,
          runSpacing: 4,
          crossAxisAlignment: WrapCrossAlignment.center,
          children: [
            if (_status != 'all')
              Chip(
                label: Text(
                  'Status: ${_status == 'active' ? 'Active' : 'Inactive'}',
                ),
                visualDensity: VisualDensity.compact,
              ),
            if (widget.businessManagers)
              FilterChip(
                avatar: Icon(
                  _includeArchived
                      ? Icons.inventory_2_outlined
                      : Icons.archive_outlined,
                  size: 18,
                  color: colors.primary,
                ),
                label: Text(_includeArchived ? 'Active only' : 'Show archived'),
                selected: _includeArchived,
                onSelected: (_) => _toggleArchived(),
              ),
            if (_hasActiveFilters)
              TextButton.icon(
                onPressed: _clearFilters,
                icon: const Icon(Icons.filter_alt_off_outlined),
                label: const Text('Clear Filters'),
              ),
          ],
        ),
      ],
    );
  }

  Widget _staffCard(_Map person) {
    final id = _id(person['user_id']);
    final firstName = _value(person['first_name']);
    final lastName = _value(person['last_name'], '');
    final fullName = '$firstName $lastName'.trim();
    final status = _id(person['status']) ?? 0;
    final statusText = status == 1
        ? 'Active'
        : status == 0
        ? 'Archived'
        : 'Inactive';
    return Card(
      child: Padding(
        padding: const EdgeInsets.symmetric(vertical: 4),
        child: Row(
          children: [
            const SizedBox(width: 14),
            CircleAvatar(
              child: Text(
                firstName.isEmpty
                    ? 'U'
                    : firstName.characters.first.toUpperCase(),
              ),
            ),
            const SizedBox(width: 12),
            Expanded(
              child: Padding(
                padding: const EdgeInsets.symmetric(vertical: 10),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(
                      fullName,
                      maxLines: 1,
                      overflow: TextOverflow.ellipsis,
                      style: Theme.of(context).textTheme.titleSmall?.copyWith(
                        fontWeight: FontWeight.w700,
                      ),
                    ),
                    const SizedBox(height: 3),
                    Text('ID ${_value(person['user_id'])} · $statusText'),
                    const SizedBox(height: 3),
                    Text(
                      _value(person['email']),
                      maxLines: 2,
                      overflow: TextOverflow.ellipsis,
                    ),
                    if (_value(person['phone'], '').isNotEmpty) ...[
                      const SizedBox(height: 2),
                      Text('Phone: ${_value(person['phone'])}'),
                    ],
                  ],
                ),
              ),
            ),
            PopupMenuButton<String>(
              tooltip: 'Actions for $fullName',
              enabled: id != null && _busyUserId != id,
              onSelected: (action) => _onAction(action, person),
              itemBuilder: (_) => [
                const PopupMenuItem(value: 'edit', child: Text('Edit')),
                if (widget.businessManagers && status == 1)
                  const PopupMenuItem(
                    value: 'assign',
                    child: Text('Manage team assignments'),
                  ),
                if (widget.businessManagers && status == 0)
                  const PopupMenuItem(value: 'restore', child: Text('Restore'))
                else
                  const PopupMenuItem(value: 'delete', child: Text('Delete')),
              ],
            ),
            const SizedBox(width: 4),
          ],
        ),
      ),
    );
  }

  Widget _pagination(_StaffPageData? data) {
    final currentPage = data?.currentPage ?? _page;
    final pageSize = data?.pageSize ?? _pageSize;
    final totalCount = data?.totalCount ?? 0;
    final start = totalCount == 0 ? 0 : (currentPage - 1) * pageSize + 1;
    final end = currentPage * pageSize < totalCount
        ? currentPage * pageSize
        : totalCount;
    return Padding(
      padding: const EdgeInsets.symmetric(vertical: 12),
      child: Row(
        children: [
          Expanded(child: Text('$start-$end of $totalCount')),
          IconButton(
            tooltip: 'Previous page',
            onPressed: data?.hasPrevious == true
                ? () => _changePage(currentPage - 1)
                : null,
            icon: const Icon(Icons.chevron_left),
          ),
          Text('Page $currentPage'),
          IconButton(
            tooltip: 'Next page',
            onPressed: data?.hasNext == true
                ? () => _changePage(currentPage + 1)
                : null,
            icon: const Icon(Icons.chevron_right),
          ),
        ],
      ),
    );
  }

  void _changePage(int page) {
    setState(() => _page = page);
    _refresh();
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      floatingActionButton: FloatingActionButton.extended(
        onPressed: () => _edit(null),
        icon: const Icon(Icons.person_add_alt_1),
        label: Text(
          widget.businessManagers ? 'Add Business Manager' : 'Add Sales Person',
        ),
      ),
      body: RefreshIndicator(
        onRefresh: _refresh,
        child: FutureBuilder<_StaffPageData>(
          future: _future,
          builder: (context, snapshot) {
            final data = snapshot.data;
            final loading =
                snapshot.connectionState != ConnectionState.done &&
                !snapshot.hasData;
            return ListView(
              physics: const AlwaysScrollableScrollPhysics(),
              padding: const EdgeInsets.fromLTRB(16, 12, 16, 104),
              children: [
                Row(
                  children: [
                    Expanded(
                      child: Text(
                        _title,
                        style: Theme.of(context).textTheme.headlineSmall
                            ?.copyWith(fontWeight: FontWeight.w700),
                      ),
                    ),
                    if (data != null)
                      Text(
                        '${data.totalCount}',
                        style: Theme.of(context).textTheme.titleMedium
                            ?.copyWith(
                              color: Theme.of(context).colorScheme.primary,
                              fontWeight: FontWeight.w700,
                            ),
                      ),
                  ],
                ),
                const SizedBox(height: 14),
                _searchAndFilters(context),
                const SizedBox(height: 12),
                if (loading)
                  const Padding(
                    padding: EdgeInsets.symmetric(vertical: 42),
                    child: Center(child: CircularProgressIndicator()),
                  )
                else if (snapshot.hasError)
                  Padding(
                    padding: const EdgeInsets.symmetric(vertical: 28),
                    child: Column(
                      children: [
                        const Icon(Icons.cloud_off_outlined, size: 38),
                        const SizedBox(height: 10),
                        Text('${snapshot.error}', textAlign: TextAlign.center),
                        const SizedBox(height: 10),
                        OutlinedButton.icon(
                          onPressed: _refresh,
                          icon: const Icon(Icons.refresh),
                          label: const Text('Retry'),
                        ),
                      ],
                    ),
                  )
                else if (data!.records.isEmpty)
                  Padding(
                    padding: const EdgeInsets.symmetric(vertical: 32),
                    child: _EmptyWorkflow(
                      title: 'No $_title available',
                      subtitle: _search.isNotEmpty || _status != 'all'
                          ? 'Try adjusting the search or filters.'
                          : 'Create a staff account to get started.',
                    ),
                  )
                else
                  ...data.records.map(_staffCard),
                if (!loading && !snapshot.hasError) _pagination(data),
              ],
            );
          },
        ),
      ),
    );
  }
}

int _requiredStaffInt(_Map data, String key) {
  final value = data[key];
  if (value is num) return value.toInt();
  throw FormatException('The staff response is missing "$key".');
}

bool _requiredStaffBool(_Map data, String key) {
  final value = data[key];
  if (value is bool) return value;
  throw FormatException('The staff response is missing "$key".');
}

final _staffNamePattern = RegExp(r'^\p{L}+(?: +\p{L}+)*$', unicode: true);
final _staffEmailPattern = RegExp(
  r"""^[A-Za-z0-9!#$%&'*+/=?^_`{|}~-]+(?:\.[A-Za-z0-9!#$%&'*+/=?^_`{|}~-]+)*@[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)*\.[A-Za-z]{2,}$""",
);

class _StaffFormScreen extends StatefulWidget {
  const _StaffFormScreen({
    required this.path,
    required this.title,
    required this.businessManagers,
    required this.onSave,
    this.userId,
  });

  final String path;
  final String title;
  final bool businessManagers;
  final int? userId;
  final Future<void> Function(_Map form) onSave;

  @override
  State<_StaffFormScreen> createState() => _StaffFormScreenState();
}

class _StaffFormScreenState extends State<_StaffFormScreen> {
  final _formKey = GlobalKey<FormState>();
  final _first = TextEditingController();
  final _last = TextEditingController();
  final _email = TextEditingController();
  final _phone = TextEditingController();
  final _userIdController = TextEditingController();
  final _password = TextEditingController();
  final _confirm = TextEditingController();
  late int _status = 1;
  _Map? _loadedPerson;
  bool _loading = false;
  bool _saving = false;
  bool _passwordVisible = false;
  bool _confirmVisible = false;
  String? _error;

  @override
  void initState() {
    super.initState();
    if (widget.userId != null) _loadPerson();
  }

  @override
  void dispose() {
    _first.dispose();
    _last.dispose();
    _email.dispose();
    _phone.dispose();
    _userIdController.dispose();
    _password.dispose();
    _confirm.dispose();
    super.dispose();
  }

  String get _recordKey =>
      widget.businessManagers ? 'business_manager' : 'sales_person';

  Future<void> _loadPerson() async {
    setState(() {
      _loading = true;
      _error = null;
    });
    try {
      final response = await CrmApi.get('${widget.path}/${widget.userId}');
      final rawPerson = response[_recordKey];
      if (rawPerson is! Map) {
        throw FormatException('The ${widget.title} response is invalid.');
      }
      final person = rawPerson.map((key, value) => MapEntry('$key', value));
      if (!mounted) return;
      setState(() {
        _loadedPerson = person;
        _first.text = _value(person['first_name'], '');
        _last.text = _value(person['last_name'], '');
        _email.text = _value(person['email'], '');
        _phone.text = _value(person['phone'], '');
        _userIdController.text = _value(person['user_id'], '');
        _status = _id(person['status']) ?? 1;
      });
    } catch (error) {
      if (mounted) setState(() => _error = '$error');
    } finally {
      if (mounted) setState(() => _loading = false);
    }
  }

  String? _validateName(String? value, {required bool firstName}) {
    final name = value?.trim() ?? '';
    if (name.isEmpty) {
      if (firstName) return 'First name is required.';
      return null;
    }
    if (_staffNamePattern.hasMatch(name)) return null;
    if (widget.businessManagers) {
      return firstName
          ? 'Please enter a valid first name using letters only.'
          : 'Please enter a valid last name using letters only.';
    }
    return firstName
        ? 'First name must contain letters only.'
        : 'Last name must contain letters only.';
  }

  String? _validateEmail(String? value) {
    final email = value?.trim() ?? '';
    return _staffEmailPattern.hasMatch(email)
        ? null
        : 'Please enter a valid email address.';
  }

  Future<void> _openAssignments() async {
    final person = _loadedPerson;
    final userId = _id(person?['user_id']);
    if (person == null || userId == null) return;
    await Navigator.of(context).push<void>(
      MaterialPageRoute(
        builder: (_) => _ManagerAssignmentsScreen(
          managerId: userId,
          managerName: _value(person['first_name']),
        ),
      ),
    );
  }

  Future<void> _submit() async {
    if (widget.userId != null &&
        widget.businessManagers &&
        (_password.text.isNotEmpty || _confirm.text.isNotEmpty)) {
      setState(() {
        _error =
            'Business Manager password changes are not supported by the '
            'existing update API. Clear both password fields to save profile changes.';
      });
      return;
    }
    if (!_formKey.currentState!.validate()) return;
    if (_status == 0) {
      setState(() {
        _error =
            'Archived accounts cannot be updated with archived status. '
            'Choose Active or Inactive, or restore the account first.';
      });
      return;
    }
    setState(() {
      _saving = true;
      _error = null;
    });
    final form = <String, dynamic>{
      'first_name': _first.text.trim(),
      'last_name': _blankNull(_last.text),
      'email': _email.text.trim(),
      'phone': _blankNull(_phone.text),
      if (widget.userId == null && !widget.businessManagers) 'status': _status,
      if (widget.userId != null) 'status': _status,
      if (widget.userId == null) ...{
        'password': _password.text,
        'confirm_password': _confirm.text,
      },
    };
    try {
      await widget.onSave(form);
      if (mounted) Navigator.of(context).pop(true);
    } catch (error) {
      if (mounted) setState(() => _error = '$error');
    } finally {
      if (mounted) setState(() => _saving = false);
    }
  }

  Widget _textInput({
    required String label,
    required TextEditingController controller,
    required String keyName,
    String? Function(String?)? validator,
    TextInputType? keyboardType,
    TextCapitalization textCapitalization = TextCapitalization.none,
    bool obscureText = false,
    Widget? suffixIcon,
    bool readOnly = false,
  }) {
    return Padding(
      padding: const EdgeInsets.only(bottom: 14),
      child: TextFormField(
        key: ValueKey(keyName),
        controller: controller,
        validator: validator,
        keyboardType: keyboardType,
        textCapitalization: textCapitalization,
        obscureText: obscureText,
        readOnly: readOnly,
        autocorrect: !obscureText,
        enableSuggestions: !obscureText,
        decoration: InputDecoration(labelText: label, suffixIcon: suffixIcon),
      ),
    );
  }

  Widget _passwordInput({
    required String label,
    required TextEditingController controller,
    required String keyName,
    required bool visible,
    required VoidCallback onVisibilityChanged,
    String? Function(String?)? validator,
  }) {
    return _textInput(
      label: label,
      controller: controller,
      keyName: keyName,
      validator: validator,
      obscureText: !visible,
      suffixIcon: IconButton(
        tooltip: visible ? 'Hide $label' : 'Show $label',
        onPressed: onVisibilityChanged,
        icon: Icon(
          visible ? Icons.visibility_off_outlined : Icons.visibility_outlined,
        ),
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    final editing = widget.userId != null;
    final title = '${editing ? 'Edit' : 'Add'} ${widget.title}';
    final existingStatus = _id(_loadedPerson?['status']);
    return Scaffold(
      appBar: AppBar(title: Text(title)),
      body: _loading
          ? const Center(child: CircularProgressIndicator())
          : editing && _loadedPerson == null
          ? ListView(
              padding: const EdgeInsets.all(24),
              children: [
                const Icon(Icons.cloud_off_outlined, size: 42),
                const SizedBox(height: 14),
                Text(
                  _error ?? 'The ${widget.title} could not be loaded.',
                  textAlign: TextAlign.center,
                ),
                const SizedBox(height: 12),
                Center(
                  child: OutlinedButton.icon(
                    onPressed: _loadPerson,
                    icon: const Icon(Icons.refresh),
                    label: const Text('Retry'),
                  ),
                ),
              ],
            )
          : Form(
              key: _formKey,
              child: SingleChildScrollView(
                padding: const EdgeInsets.fromLTRB(18, 18, 18, 24),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.stretch,
                  children: [
                    Text(
                      editing
                          ? 'Update this ${widget.title.toLowerCase()} account.'
                          : 'Create a new ${widget.title.toLowerCase()} account.',
                      style: Theme.of(context).textTheme.bodyMedium,
                    ),
                    const SizedBox(height: 18),
                    _textInput(
                      label: 'First Name *',
                      controller: _first,
                      keyName: 'staff-first-name',
                      validator: (value) =>
                          _validateName(value, firstName: true),
                      textCapitalization: TextCapitalization.words,
                    ),
                    _textInput(
                      label: 'Last Name',
                      controller: _last,
                      keyName: 'staff-last-name',
                      validator: (value) =>
                          _validateName(value, firstName: false),
                      textCapitalization: TextCapitalization.words,
                    ),
                    _textInput(
                      label: 'Email *',
                      controller: _email,
                      keyName: 'staff-email',
                      validator: _validateEmail,
                      keyboardType: TextInputType.emailAddress,
                    ),
                    _textInput(
                      label: 'Phone',
                      controller: _phone,
                      keyName: 'staff-phone',
                      keyboardType: TextInputType.phone,
                    ),
                    if (!editing || (widget.businessManagers && editing)) ...[
                      if (editing && widget.businessManagers)
                        Padding(
                          padding: const EdgeInsets.only(bottom: 14),
                          child: Text(
                            'The existing Business Manager update API does not '
                            'save password changes. Leave these fields blank.',
                            style: Theme.of(context).textTheme.bodySmall
                                ?.copyWith(
                                  color: Theme.of(
                                    context,
                                  ).colorScheme.onSurfaceVariant,
                                ),
                          ),
                        ),
                      _passwordInput(
                        label: editing ? 'Password' : 'Password *',
                        controller: _password,
                        keyName: 'staff-password',
                        visible: _passwordVisible,
                        onVisibilityChanged: () => setState(
                          () => _passwordVisible = !_passwordVisible,
                        ),
                        validator: editing
                            ? null
                            : (value) => (value?.isNotEmpty ?? false)
                                  ? null
                                  : 'Password is required.',
                      ),
                      _passwordInput(
                        label: editing
                            ? 'Confirm Password'
                            : 'Confirm Password *',
                        controller: _confirm,
                        keyName: 'staff-confirm-password',
                        visible: _confirmVisible,
                        onVisibilityChanged: () =>
                            setState(() => _confirmVisible = !_confirmVisible),
                        validator: editing
                            ? null
                            : (value) => value == _password.text
                                  ? null
                                  : 'Passwords do not match.',
                      ),
                    ],
                    if (!widget.businessManagers || editing)
                      Padding(
                        padding: const EdgeInsets.only(bottom: 14),
                        child: DropdownButtonFormField<int>(
                          key: const ValueKey('staff-status'),
                          initialValue: _status,
                          decoration: const InputDecoration(
                            labelText: 'Status *',
                          ),
                          items: [
                            if (_status == 0)
                              const DropdownMenuItem(
                                value: 0,
                                child: Text('Archived'),
                              ),
                            const DropdownMenuItem(
                              value: 1,
                              child: Text('Active'),
                            ),
                            const DropdownMenuItem(
                              value: 2,
                              child: Text('Inactive'),
                            ),
                          ],
                          validator: (value) => value == 0
                              ? 'Choose Active or Inactive before saving.'
                              : null,
                          onChanged: (value) {
                            if (value != null) {
                              setState(() => _status = value);
                            }
                          },
                        ),
                      ),
                    if (editing && !widget.businessManagers)
                      _textInput(
                        label: 'User ID',
                        controller: _userIdController,
                        keyName: 'staff-user-id',
                        readOnly: true,
                      ),
                    if (editing &&
                        widget.businessManagers &&
                        existingStatus == 1)
                      Card(
                        child: ListTile(
                          leading: const Icon(Icons.groups_outlined),
                          title: const Text('Team Management'),
                          subtitle: const Text(
                            'Assign or unassign Sales Persons.',
                          ),
                          trailing: const Icon(Icons.chevron_right),
                          onTap: _openAssignments,
                        ),
                      ),
                    if (_error != null) ...[
                      const SizedBox(height: 8),
                      Text(
                        _error!,
                        style: TextStyle(
                          color: Theme.of(context).colorScheme.error,
                        ),
                      ),
                    ],
                  ],
                ),
              ),
            ),
      bottomNavigationBar: editing && _loadedPerson == null
          ? null
          : SafeArea(
              child: Padding(
                padding: const EdgeInsets.fromLTRB(16, 8, 16, 12),
                child: Row(
                  children: [
                    TextButton(
                      onPressed: _saving ? null : () => Navigator.pop(context),
                      child: const Text('Cancel'),
                    ),
                    const SizedBox(width: 10),
                    Expanded(
                      child: FilledButton(
                        onPressed:
                            _loading ||
                                _saving ||
                                _loadedPerson == null && editing
                            ? null
                            : _submit,
                        style: FilledButton.styleFrom(
                          minimumSize: const Size.fromHeight(48),
                        ),
                        child: _saving
                            ? const SizedBox(
                                width: 18,
                                height: 18,
                                child: CircularProgressIndicator(
                                  strokeWidth: 2,
                                ),
                              )
                            : Text(
                                _saving
                                    ? 'Saving...'
                                    : editing
                                    ? 'Save Changes'
                                    : 'Create',
                              ),
                      ),
                    ),
                  ],
                ),
              ),
            ),
    );
  }
}

class _ManagerAssignmentsScreen extends StatefulWidget {
  const _ManagerAssignmentsScreen({
    required this.managerId,
    required this.managerName,
  });

  final int managerId;
  final String managerName;

  @override
  State<_ManagerAssignmentsScreen> createState() =>
      _ManagerAssignmentsScreenState();
}

class _ManagerAssignmentsScreenState extends State<_ManagerAssignmentsScreen> {
  late Future<_Map> _future;

  String get _path =>
      '/admin/business-managers/${widget.managerId}/assignments';

  @override
  void initState() {
    super.initState();
    _future = CrmApi.get(_path);
  }

  Future<void> _refresh() async {
    final future = CrmApi.get(_path);
    setState(() {
      _future = future;
    });
    await future;
  }

  Future<void> _assign(_Map person) async {
    final id = _id(person['user_id']);
    if (id == null) return;
    try {
      await CrmApi.post(_path, body: {'sales_person_id': id, 'comments': ''});
      await _refresh();
    } catch (error) {
      if (mounted) _error(context, error);
    }
  }

  Future<void> _unassign(_Map person) async {
    final id = _id(person['user_id']);
    if (id == null) return;
    try {
      await CrmApi.delete('$_path/$id');
      await _refresh();
    } catch (error) {
      if (mounted) _error(context, error);
    }
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(title: Text('${widget.managerName} · Team')),
      body: FutureBuilder<_Map>(
        future: _future,
        builder: (context, snapshot) {
          if (snapshot.connectionState != ConnectionState.done &&
              !snapshot.hasData) {
            return const Center(child: CircularProgressIndicator());
          }
          if (snapshot.hasError) {
            return _WorkflowError(error: snapshot.error!, retry: _refresh);
          }
          final data = snapshot.data ?? {};
          final assigned = _list(data, 'assigned_sales_persons');
          final available = _list(data, 'available_sales_persons');
          return RefreshIndicator(
            onRefresh: _refresh,
            child: ListView(
              padding: const EdgeInsets.all(16),
              children: [
                Text('Assigned · ${assigned.length}'),
                ...assigned.map(
                  (person) => Card(
                    child: ListTile(
                      title: Text(
                        '${person['first_name'] ?? ''} ${person['last_name'] ?? ''}'
                            .trim(),
                      ),
                      subtitle: Text(_value(person['email'])),
                      trailing: IconButton(
                        tooltip: 'Unassign',
                        onPressed: () => _unassign(person),
                        icon: const Icon(Icons.person_remove_outlined),
                      ),
                    ),
                  ),
                ),
                const SizedBox(height: 12),
                Text('Available Sales Persons · ${available.length}'),
                ...available.map(
                  (person) => Card(
                    child: ListTile(
                      title: Text(
                        '${person['first_name'] ?? ''} ${person['last_name'] ?? ''}'
                            .trim(),
                      ),
                      subtitle: Text(_value(person['email'])),
                      trailing: IconButton(
                        tooltip: 'Assign',
                        onPressed: () => _assign(person),
                        icon: const Icon(Icons.person_add_alt_1),
                      ),
                    ),
                  ),
                ),
              ],
            ),
          );
        },
      ),
    );
  }
}

class EmailWorkspaceScreen extends StatefulWidget {
  const EmailWorkspaceScreen({super.key});

  @override
  State<EmailWorkspaceScreen> createState() => _EmailWorkspaceScreenState();
}

class _EmailWorkspaceScreenState extends State<EmailWorkspaceScreen> {
  late Future<List<_Map>> _leadsFuture;
  late Future<_Map> _statusFuture;
  late Future<_Map> _historyFuture;
  final Set<int> _selected = {};
  final _subject = TextEditingController();
  final _body = TextEditingController();
  final _recipientSearch = TextEditingController();
  bool _sending = false;

  @override
  void initState() {
    super.initState();
    _leadsFuture = CrmApi.get(
      '/email/leads',
    ).then((value) => _list(value, 'leads'));
    _statusFuture = CrmApi.get('/email/status');
    _historyFuture = CrmApi.get(
      '/email/history',
      query: {'page': '1', 'page_size': '50'},
    );
  }

  @override
  void dispose() {
    _subject.dispose();
    _body.dispose();
    _recipientSearch.dispose();
    super.dispose();
  }

  Future<void> _refresh() async {
    setState(() {
      _leadsFuture = CrmApi.get(
        '/email/leads',
      ).then((value) => _list(value, 'leads'));
      _statusFuture = CrmApi.get('/email/status');
      _historyFuture = CrmApi.get(
        '/email/history',
        query: {'page': '1', 'page_size': '50'},
      );
    });
    await Future.wait([_leadsFuture, _statusFuture, _historyFuture]);
  }

  Future<void> _send(List<_Map> leads) async {
    final selected = leads
        .where((lead) => _selected.contains(_id(lead['lead_id'])))
        .toList();
    if (selected.isEmpty ||
        _subject.text.trim().isEmpty ||
        _body.text.trim().isEmpty) {
      _error(
        context,
        'Select at least one lead and enter a subject and message.',
      );
      return;
    }
    setState(() => _sending = true);
    try {
      final result = await CrmApi.post(
        '/email/send',
        body: {
          'recipients': selected
              .map(
                (lead) => {
                  'lead_id': _id(lead['lead_id']),
                  'email': lead['email'],
                },
              )
              .toList(),
          'subject': _subject.text.trim(),
          'description': _body.text.trim(),
        },
      );
      _subject.clear();
      _body.clear();
      _selected.clear();
      await _refresh();
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(
            content: Text(
              'Email results: ${result['sent_count'] ?? 0} sent, ${result['failed_count'] ?? 0} failed.',
            ),
          ),
        );
      }
    } catch (error) {
      if (mounted) _error(context, error);
    } finally {
      if (mounted) setState(() => _sending = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    return FutureBuilder<_Map>(
      future: _statusFuture,
      builder: (context, statusSnapshot) {
        final configured = statusSnapshot.data?['configured'] == true;
        return DefaultTabController(
          length: 2,
          child: Column(
            children: [
              Card(
                margin: const EdgeInsets.fromLTRB(16, 8, 16, 4),
                child: ListTile(
                  leading: Icon(
                    configured ? Icons.mark_email_read : Icons.mail_outline,
                    color: configured
                        ? Theme.of(context).colorScheme.primary
                        : Theme.of(context).colorScheme.tertiary,
                  ),
                  title: Text(
                    configured
                        ? 'Email is configured'
                        : 'SMTP is not configured',
                  ),
                  subtitle: Text(
                    _value(statusSnapshot.data?['message'], ''),
                    maxLines: 2,
                  ),
                ),
              ),
              const TabBar(
                tabs: [
                  Tab(text: 'Compose'),
                  Tab(text: 'History'),
                ],
              ),
              Expanded(
                child: TabBarView(
                  children: [
                    FutureBuilder<List<_Map>>(
                      future: _leadsFuture,
                      builder: (context, snapshot) {
                        if (snapshot.connectionState != ConnectionState.done &&
                            !snapshot.hasData) {
                          return const Center(
                            child: CircularProgressIndicator(),
                          );
                        }
                        if (snapshot.hasError) {
                          return _WorkflowError(
                            error: snapshot.error!,
                            retry: _refresh,
                          );
                        }
                        final leads = snapshot.data ?? const [];
                        final recipientQuery = _recipientSearch.text
                            .trim()
                            .toLowerCase();
                        final matchingLeads = leads.where((lead) {
                          final name = '${lead['name'] ?? ''}'.toLowerCase();
                          final email = '${lead['email'] ?? ''}'.toLowerCase();
                          return recipientQuery.isEmpty ||
                              name.contains(recipientQuery) ||
                              email.contains(recipientQuery);
                        }).toList();
                        return ListView(
                          padding: const EdgeInsets.all(16),
                          children: [
                            _textField(_subject, 'Subject'),
                            _textField(_body, 'Message', lines: 5),
                            FilledButton.icon(
                              onPressed: _sending ? null : () => _send(leads),
                              icon: _sending
                                  ? const SizedBox(
                                      width: 18,
                                      height: 18,
                                      child: CircularProgressIndicator(
                                        strokeWidth: 2,
                                      ),
                                    )
                                  : const Icon(Icons.send_outlined),
                              label: Text(
                                'Send to ${_selected.length} selected lead(s)',
                              ),
                            ),
                            const SizedBox(height: 16),
                            Card(
                              child: Padding(
                                padding: const EdgeInsets.all(12),
                                child: Column(
                                  crossAxisAlignment:
                                      CrossAxisAlignment.stretch,
                                  children: [
                                    Text(
                                      'Recipients',
                                      style: Theme.of(
                                        context,
                                      ).textTheme.titleMedium,
                                    ),
                                    const SizedBox(height: 10),
                                    TextField(
                                      key: const ValueKey(
                                        'email-recipient-search',
                                      ),
                                      controller: _recipientSearch,
                                      onChanged: (_) => setState(() {}),
                                      decoration: InputDecoration(
                                        labelText: 'Search recipients',
                                        hintText: 'Lead name or email',
                                        prefixIcon: const Icon(Icons.search),
                                        suffixIcon:
                                            _recipientSearch.text.isEmpty
                                            ? null
                                            : IconButton(
                                                tooltip:
                                                    'Clear recipient search',
                                                onPressed: () {
                                                  _recipientSearch.clear();
                                                  setState(() {});
                                                },
                                                icon: const Icon(Icons.close),
                                              ),
                                      ),
                                    ),
                                    if (matchingLeads.isEmpty)
                                      Padding(
                                        padding: const EdgeInsets.symmetric(
                                          vertical: 20,
                                        ),
                                        child: Text(
                                          recipientQuery.isEmpty
                                              ? 'No leads available.'
                                              : 'No leads match your search.',
                                          textAlign: TextAlign.center,
                                        ),
                                      )
                                    else
                                      ...matchingLeads.map((lead) {
                                        final id = _id(lead['lead_id']);
                                        if (id == null) {
                                          return const SizedBox.shrink();
                                        }
                                        return CheckboxListTile(
                                          key: ValueKey('email-recipient-$id'),
                                          contentPadding: EdgeInsets.zero,
                                          value: _selected.contains(id),
                                          onChanged: (value) => setState(() {
                                            if (value == true) {
                                              _selected.add(id);
                                            } else {
                                              _selected.remove(id);
                                            }
                                          }),
                                          title: Text(
                                            _value(lead['name'], 'Lead $id'),
                                          ),
                                          subtitle: Text(_value(lead['email'])),
                                        );
                                      }),
                                  ],
                                ),
                              ),
                            ),
                          ],
                        );
                      },
                    ),
                    FutureBuilder<_Map>(
                      future: _historyFuture,
                      builder: (context, snapshot) {
                        if (snapshot.connectionState != ConnectionState.done &&
                            !snapshot.hasData) {
                          return const Center(
                            child: CircularProgressIndicator(),
                          );
                        }
                        if (snapshot.hasError) {
                          return _WorkflowError(
                            error: snapshot.error!,
                            retry: _refresh,
                          );
                        }
                        final history = _list(snapshot.data ?? {}, 'history');
                        return RefreshIndicator(
                          onRefresh: _refresh,
                          child: ListView(
                            padding: const EdgeInsets.all(16),
                            children: history
                                .map(
                                  (item) => Card(
                                    child: ListTile(
                                      leading: Icon(
                                        '${item['status']}'.toLowerCase() ==
                                                'sent'
                                            ? Icons.check_circle_outline
                                            : Icons.error_outline,
                                      ),
                                      title: Text(_value(item['subject'])),
                                      subtitle: Text(
                                        '${_value(item['recipient_email'])} · ${_value(item['status'])}',
                                      ),
                                    ),
                                  ),
                                )
                                .toList(),
                          ),
                        );
                      },
                    ),
                  ],
                ),
              ),
            ],
          ),
        );
      },
    );
  }
}

class NotificationsScreen extends StatefulWidget {
  const NotificationsScreen({super.key});

  @override
  State<NotificationsScreen> createState() => _NotificationsScreenState();
}

class _NotificationsScreenState extends State<NotificationsScreen> {
  late Future<_Map> _future;
  bool _unreadOnly = false;

  @override
  void initState() {
    super.initState();
    _future = _load();
  }

  Future<_Map> _load() => CrmApi.get(
    '/sales-person/notifications',
    query: {'unread_only': '$_unreadOnly', 'limit': '100'},
  );

  Future<void> _refresh() async {
    final future = _load();
    setState(() {
      _future = future;
    });
    await future;
  }

  Future<void> _toggleRead(_Map notification) async {
    final id = _id(notification['notification_id']);
    if (id == null) return;
    final read = notification['is_read'] == true;
    try {
      await CrmApi.patch(
        '/sales-person/notifications/$id/${read ? 'unread' : 'read'}',
      );
      await _refresh();
    } catch (error) {
      if (mounted) _error(context, error);
    }
  }

  @override
  Widget build(BuildContext context) => Column(
    children: [
      SwitchListTile(
        value: _unreadOnly,
        title: const Text('Unread only'),
        onChanged: (value) => setState(() {
          _unreadOnly = value;
          _future = _load();
        }),
      ),
      Expanded(
        child: FutureBuilder<_Map>(
          future: _future,
          builder: (context, snapshot) {
            if (snapshot.connectionState != ConnectionState.done &&
                !snapshot.hasData) {
              return const Center(child: CircularProgressIndicator());
            }
            if (snapshot.hasError) {
              return _WorkflowError(error: snapshot.error!, retry: _refresh);
            }
            final items = _list(snapshot.data ?? {}, 'notifications');
            return RefreshIndicator(
              onRefresh: _refresh,
              child: ListView(
                padding: const EdgeInsets.all(16),
                children: items.isEmpty
                    ? const [
                        _EmptyWorkflow(
                          title: 'No notifications',
                          subtitle: 'New lead and task updates appear here.',
                        ),
                      ]
                    : items
                          .map(
                            (item) => Card(
                              child: ListTile(
                                leading: Icon(
                                  item['is_read'] == true
                                      ? Icons.notifications_none
                                      : Icons.notifications_active_outlined,
                                ),
                                title: Text(_value(item['title'])),
                                subtitle: Text(_value(item['message'])),
                                trailing: IconButton(
                                  tooltip: item['is_read'] == true
                                      ? 'Mark unread'
                                      : 'Mark read',
                                  onPressed: () => _toggleRead(item),
                                  icon: Icon(
                                    item['is_read'] == true
                                        ? Icons.mark_email_unread_outlined
                                        : Icons.mark_email_read_outlined,
                                  ),
                                ),
                              ),
                            ),
                          )
                          .toList(),
              ),
            );
          },
        ),
      ),
    ],
  );
}

class WhatsAppLeadScreen extends StatefulWidget {
  const WhatsAppLeadScreen({
    required this.leadId,
    required this.leadName,
    super.key,
  });

  final int leadId;
  final String leadName;

  @override
  State<WhatsAppLeadScreen> createState() => _WhatsAppLeadScreenState();
}

class _WhatsAppLeadScreenState extends State<WhatsAppLeadScreen> {
  final _message = TextEditingController();
  late Future<_Map> _future;
  int? _connectionId;
  bool _sending = false;

  String get _prefix => '/staff/sales-person/leads/${widget.leadId}';

  @override
  void initState() {
    super.initState();
    _future = _load();
  }

  Future<_Map> _load() async {
    final conversations = await CrmApi.get('$_prefix/whatsapp-conversations');
    final available = _list(conversations, 'conversations');
    if (available.isEmpty) {
      throw const ApiException('No WhatsApp conversation is available.');
    }
    final selected = available.first;
    final selectedId = _id(selected['connection_id']);
    _connectionId = selectedId;
    final query = selectedId == null ? null : {'connection_id': '$selectedId'};
    final result = await Future.wait([
      CrmApi.get('$_prefix/messages', query: query),
      CrmApi.get('$_prefix/message-window', query: query),
      CrmApi.get('/whatsapp-consent/leads/${widget.leadId}/eligible-campaigns'),
    ]);
    final window = result[1];
    final templates =
        window['has_verified_inbound'] == true &&
            window['globally_opted_out'] != true
        ? (await CrmApi.get(
            '$_prefix/whatsapp-templates',
            query: query,
          ))['templates']
        : const [];
    return {
      'conversations': available,
      'messages': result[0]['messages'],
      'window': result[1],
      'templates': templates,
      'campaigns': result[2]['campaigns'],
    };
  }

  Future<void> _refresh() async {
    final next = _load();
    setState(() {
      _future = next;
    });
    await next;
  }

  Future<void> _sendText() async {
    final text = _message.text.trim();
    if (text.isEmpty || _sending) return;
    setState(() => _sending = true);
    try {
      await CrmApi.post(
        '$_prefix/messages',
        body: {
          'message': text,
          if (_connectionId != null) 'connection_id': _connectionId,
        },
      );
      _message.clear();
      await _refresh();
    } catch (error) {
      if (mounted) _error(context, error);
    } finally {
      if (mounted) setState(() => _sending = false);
    }
  }

  Future<void> _sendTemplate(_Map template) async {
    final name = template['name'];
    final language = template['language'];
    if (name is! String || language is! String) return;
    try {
      await CrmApi.post(
        '$_prefix/messages/template',
        body: {
          'template_name': name,
          'template_language': language,
          'components': const [],
          if (_connectionId != null) 'connection_id': _connectionId,
        },
      );
      await _refresh();
    } catch (error) {
      if (mounted) _error(context, error);
    }
  }

  Future<void> _requestConsent(_Map campaign) async {
    final campaignId = _id(campaign['campaign_id']);
    if (campaignId == null) return;
    try {
      final result = await CrmApi.post(
        '/whatsapp-consent/campaigns/$campaignId/requests',
        body: {'lead_id': widget.leadId},
      );
      final url = _value(result['consent_url'], '');
      if (!mounted || url.isEmpty) return;
      await showDialog<void>(
        context: context,
        builder: (context) => AlertDialog(
          title: const Text('Consent request created'),
          content: SelectableText(
            '$url\n\nThis CRM returns a manual-only consent link; it does not send the link to the customer.',
          ),
          actions: [
            TextButton(
              onPressed: () async {
                await Clipboard.setData(ClipboardData(text: url));
                if (context.mounted) Navigator.pop(context);
              },
              child: const Text('Copy link'),
            ),
            TextButton(
              onPressed: () => Navigator.pop(context),
              child: const Text('Done'),
            ),
          ],
        ),
      );
    } catch (error) {
      if (mounted) _error(context, error);
    }
  }

  @override
  void dispose() {
    _message.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(title: Text('WhatsApp · ${widget.leadName}')),
      body: FutureBuilder<_Map>(
        future: _future,
        builder: (context, snapshot) {
          if (snapshot.connectionState != ConnectionState.done &&
              !snapshot.hasData) {
            return const Center(child: CircularProgressIndicator());
          }
          if (snapshot.hasError) {
            return _WorkflowError(error: snapshot.error!, retry: _refresh);
          }
          final data = snapshot.data ?? {};
          final window = data['window'] is Map
              ? (data['window'] as Map).map(
                  (key, value) => MapEntry('$key', value),
                )
              : <String, dynamic>{};
          final messages = _list(data, 'messages');
          final templates = _list(data, 'templates');
          final campaigns = _list(data, 'campaigns');
          final hasVerifiedInbound = window['has_verified_inbound'] == true;
          final canText =
              window['service_window_open'] == true &&
              hasVerifiedInbound &&
              window['globally_opted_out'] != true;
          return Column(
            children: [
              Card(
                margin: const EdgeInsets.fromLTRB(12, 4, 12, 6),
                child: ListTile(
                  leading: Icon(
                    canText ? Icons.chat_bubble_outline : Icons.lock_outline,
                  ),
                  title: Text(
                    window['globally_opted_out'] == true
                        ? 'Customer opted out'
                        : window['service_window_open'] == true
                        ? hasVerifiedInbound
                              ? 'WhatsApp service window open'
                              : 'Verified inbound message required'
                        : 'Service window closed',
                  ),
                  subtitle: Text(
                    'Verified inbound: ${window['has_verified_inbound'] == true ? 'yes' : 'no'}',
                  ),
                ),
              ),
              if (campaigns.isNotEmpty)
                Padding(
                  padding: const EdgeInsets.symmetric(horizontal: 12),
                  child: DropdownButtonFormField<int>(
                    decoration: const InputDecoration(
                      labelText: 'Request customer consent',
                    ),
                    items: campaigns
                        .map(
                          (campaign) => DropdownMenuItem<int>(
                            value: _id(campaign['campaign_id']),
                            child: Text(
                              _value(campaign['purpose'], 'Consent campaign'),
                            ),
                          ),
                        )
                        .toList(),
                    onChanged: (id) {
                      final campaign = campaigns.firstWhere(
                        (item) => _id(item['campaign_id']) == id,
                        orElse: () => {},
                      );
                      if (campaign.isNotEmpty) _requestConsent(campaign);
                    },
                  ),
                ),
              if (!window['service_window_open']!)
                Padding(
                  padding: const EdgeInsets.symmetric(horizontal: 12),
                  child: DropdownButtonFormField<int>(
                    decoration: const InputDecoration(
                      labelText: 'Approved WhatsApp template',
                    ),
                    items: templates
                        .map(
                          (template) => DropdownMenuItem<int>(
                            value: templates.indexOf(template),
                            child: Text(
                              '${template['name']} · ${template['language']}',
                            ),
                          ),
                        )
                        .toList(),
                    onChanged: (index) {
                      if (index != null) _sendTemplate(templates[index]);
                    },
                  ),
                ),
              Expanded(
                child: RefreshIndicator(
                  onRefresh: _refresh,
                  child: ListView(
                    padding: const EdgeInsets.all(14),
                    children: messages.isEmpty
                        ? const [
                            _EmptyWorkflow(
                              title: 'No messages',
                              subtitle:
                                  'No WhatsApp message history is available.',
                            ),
                          ]
                        : messages.map((message) {
                            final outgoing = message['is_outgoing'] == true;
                            return Align(
                              alignment: outgoing
                                  ? Alignment.centerRight
                                  : Alignment.centerLeft,
                              child: Container(
                                constraints: const BoxConstraints(
                                  maxWidth: 310,
                                ),
                                margin: const EdgeInsets.symmetric(vertical: 5),
                                padding: const EdgeInsets.all(12),
                                decoration: BoxDecoration(
                                  color: outgoing
                                      ? Theme.of(
                                          context,
                                        ).colorScheme.primaryContainer
                                      : Colors.white,
                                  borderRadius: BorderRadius.circular(14),
                                ),
                                child: Column(
                                  crossAxisAlignment: CrossAxisAlignment.start,
                                  children: [
                                    Text(_value(message['message'])),
                                    const SizedBox(height: 4),
                                    Text(
                                      _value(message['message_datetime']),
                                      style: Theme.of(
                                        context,
                                      ).textTheme.labelSmall,
                                    ),
                                  ],
                                ),
                              ),
                            );
                          }).toList(),
                  ),
                ),
              ),
              SafeArea(
                top: false,
                child: Padding(
                  padding: const EdgeInsets.fromLTRB(12, 4, 12, 10),
                  child: Row(
                    children: [
                      Expanded(
                        child: TextField(
                          controller: _message,
                          enabled: canText,
                          minLines: 1,
                          maxLines: 4,
                          decoration: InputDecoration(
                            hintText: canText
                                ? 'Message the customer'
                                : window['globally_opted_out'] == true
                                ? 'Customer opted out of WhatsApp messages'
                                : window['service_window_open'] == true
                                ? 'Verified inbound message required before texting'
                                : 'Text messages require an open 24-hour window',
                          ),
                        ),
                      ),
                      const SizedBox(width: 8),
                      IconButton.filled(
                        onPressed: canText && !_sending ? _sendText : null,
                        icon: _sending
                            ? const SizedBox(
                                width: 18,
                                height: 18,
                                child: CircularProgressIndicator(
                                  strokeWidth: 2,
                                ),
                              )
                            : const Icon(Icons.send),
                      ),
                    ],
                  ),
                ),
              ),
            ],
          );
        },
      ),
    );
  }
}

class ConsentCampaignsScreen extends StatefulWidget {
  const ConsentCampaignsScreen({super.key});

  @override
  State<ConsentCampaignsScreen> createState() => _ConsentCampaignsScreenState();
}

class _ConsentCampaignsScreenState extends State<ConsentCampaignsScreen> {
  late Future<List<_Map>> _future;

  @override
  void initState() {
    super.initState();
    _future = CrmApi.get(
      '/whatsapp-consent/campaigns',
    ).then((data) => _list(data, 'campaigns'));
  }

  Future<void> _refresh() async {
    final future = CrmApi.get(
      '/whatsapp-consent/campaigns',
    ).then((data) => _list(data, 'campaigns'));
    setState(() {
      _future = future;
    });
    await future;
  }

  Future<void> _create() async {
    final form = await showDialog<_Map>(
      context: context,
      builder: (_) => const _CampaignForm(),
    );
    if (form == null) return;
    try {
      await CrmApi.post('/whatsapp-consent/campaigns', body: form);
      await _refresh();
    } catch (error) {
      if (mounted) _error(context, error);
    }
  }

  Future<void> _review(_Map campaign) async {
    final id = _id(campaign['campaign_id']);
    if (id == null) return;
    final refs = await showDialog<List<String>>(
      context: context,
      builder: (_) => const _CampaignReviewForm(),
    );
    if (refs == null) return;
    try {
      await CrmApi.post(
        '/whatsapp-consent/campaigns/$id/identity-review',
        body: {'evidence_reference': refs[0]},
      );
      await CrmApi.post(
        '/whatsapp-consent/campaigns/$id/required-materials-review',
        body: {'evidence_reference': refs[1]},
      );
      await CrmApi.post(
        '/whatsapp-consent/campaigns/$id/approve',
        body: {'approval_reference': refs[2]},
      );
      await _refresh();
    } catch (error) {
      if (mounted) _error(context, error);
    }
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      floatingActionButton: FloatingActionButton.extended(
        onPressed: _create,
        icon: const Icon(Icons.add),
        label: const Text('New campaign'),
      ),
      body: RefreshIndicator(
        onRefresh: _refresh,
        child: FutureBuilder<List<_Map>>(
          future: _future,
          builder: (context, snapshot) {
            if (snapshot.connectionState != ConnectionState.done &&
                !snapshot.hasData) {
              return const Center(child: CircularProgressIndicator());
            }
            if (snapshot.hasError) {
              return _WorkflowError(error: snapshot.error!, retry: _refresh);
            }
            final campaigns = snapshot.data ?? const [];
            return ListView(
              padding: const EdgeInsets.fromLTRB(16, 8, 16, 90),
              children: [
                const Card(
                  child: ListTile(
                    leading: Icon(Icons.verified_user_outlined),
                    title: Text('Campaign approval is evidence-based'),
                    subtitle: Text(
                      'Only record reviews and approval when independently verified. Requests generate links and are not sent automatically.',
                    ),
                  ),
                ),
                ...campaigns.map(
                  (campaign) => Card(
                    child: ListTile(
                      title: Text(_value(campaign['campaign_key'])),
                      subtitle: Text(
                        '${_value(campaign['purpose'])} · ${_value(campaign['status'])}',
                      ),
                      trailing: campaign['status'] == 'draft'
                          ? IconButton(
                              tooltip: 'Record reviews and approval',
                              onPressed: () => _review(campaign),
                              icon: const Icon(Icons.fact_check_outlined),
                            )
                          : null,
                    ),
                  ),
                ),
              ],
            );
          },
        ),
      ),
    );
  }
}

class _CampaignForm extends StatefulWidget {
  const _CampaignForm();

  @override
  State<_CampaignForm> createState() => _CampaignFormState();
}

class _CampaignFormState extends State<_CampaignForm> {
  final _controllers = List.generate(8, (_) => TextEditingController());
  static const _labels = [
    'Campaign key',
    'Purpose',
    'Business display name',
    'Consent text version',
    'Consent text',
    'Message types',
    'Frequency description',
    'Withdrawal instructions',
  ];

  @override
  void dispose() {
    for (final controller in _controllers) {
      controller.dispose();
    }
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    return AlertDialog(
      title: const Text('New consent campaign'),
      content: SizedBox(
        width: 440,
        child: SingleChildScrollView(
          child: Column(
            mainAxisSize: MainAxisSize.min,
            children: List.generate(
              _controllers.length,
              (index) => Padding(
                padding: const EdgeInsets.only(bottom: 8),
                child: TextField(
                  controller: _controllers[index],
                  maxLines: index == 4 ? 4 : 2,
                  decoration: InputDecoration(labelText: _labels[index]),
                ),
              ),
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
          onPressed: () {
            if (_controllers.any(
              (controller) => controller.text.trim().isEmpty,
            )) {
              _error(context, 'All campaign disclosure fields are required.');
              return;
            }
            Navigator.pop(context, {
              'campaign_key': _controllers[0].text.trim(),
              'purpose': _controllers[1].text.trim(),
              'business_display_name': _controllers[2].text.trim(),
              'consent_text_version': _controllers[3].text.trim(),
              'consent_text': _controllers[4].text.trim(),
              'message_types': _controllers[5].text.trim(),
              'frequency_description': _controllers[6].text.trim(),
              'withdrawal_instructions': _controllers[7].text.trim(),
            });
          },
          child: const Text('Save draft'),
        ),
      ],
    );
  }
}

class _CampaignReviewForm extends StatefulWidget {
  const _CampaignReviewForm();

  @override
  State<_CampaignReviewForm> createState() => _CampaignReviewFormState();
}

class _CampaignReviewFormState extends State<_CampaignReviewForm> {
  final _identity = TextEditingController();
  final _materials = TextEditingController();
  final _approval = TextEditingController();

  @override
  void dispose() {
    _identity.dispose();
    _materials.dispose();
    _approval.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) => AlertDialog(
    title: const Text('Campaign evidence'),
    content: SingleChildScrollView(
      child: Column(
        mainAxisSize: MainAxisSize.min,
        children: [
          const Text(
            'Do not enter placeholder references. These attestations require actual independent verification and legal approval.',
          ),
          const SizedBox(height: 12),
          _textField(_identity, 'Business identity evidence key'),
          _textField(_materials, 'Required materials evidence key'),
          _textField(_approval, 'Approval reference'),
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
          final values = [
            _identity.text.trim(),
            _materials.text.trim(),
            _approval.text.trim(),
          ];
          if (values.any((value) => value.isEmpty)) {
            _error(context, 'All evidence references are required.');
            return;
          }
          Navigator.pop(context, values);
        },
        child: const Text('Record'),
      ),
    ],
  );
}

class SocialPostsScreen extends StatefulWidget {
  const SocialPostsScreen({super.key});

  @override
  State<SocialPostsScreen> createState() => _SocialPostsScreenState();
}

class _SocialPostsScreenState extends State<SocialPostsScreen> {
  late Future<_Map> _future;
  List<_Map> _products = const [];

  @override
  void initState() {
    super.initState();
    _future = _load();
  }

  Future<_Map> _load() async {
    final result = await Future.wait([
      CrmApi.get('/admin/social-media-posts'),
      CrmApi.get('/admin/products'),
    ]);
    _products = _list(result[1], 'products');
    return result.first;
  }

  Future<void> _refresh() async {
    final future = _load();
    setState(() {
      _future = future;
    });
    await future;
  }

  Future<void> _edit(_Map? post) async {
    try {
      if (_products.isEmpty) await _load();
      if (!mounted) return;
      final form = await showDialog<_Map>(
        context: context,
        builder: (_) => _SocialPostForm(products: _products, post: post),
      );
      if (form == null) return;
      final id = _id(post?['social_post_id']);
      if (id == null) {
        await CrmApi.post('/admin/social-media-posts', body: form);
      } else {
        await CrmApi.put('/admin/social-media-posts/$id', body: form);
      }
      await _refresh();
    } catch (error) {
      if (mounted) _error(context, error);
    }
  }

  Future<void> _delete(_Map post) async {
    final id = _id(post['social_post_id']);
    if (id == null) return;
    try {
      await CrmApi.delete('/admin/social-media-posts/$id');
      await _refresh();
    } catch (error) {
      if (mounted) _error(context, error);
    }
  }

  @override
  Widget build(BuildContext context) => Scaffold(
    floatingActionButton: FloatingActionButton.extended(
      onPressed: () => _edit(null),
      icon: const Icon(Icons.add),
      label: const Text('Add post'),
    ),
    body: RefreshIndicator(
      onRefresh: _refresh,
      child: FutureBuilder<_Map>(
        future: _future,
        builder: (context, snapshot) {
          if (snapshot.connectionState != ConnectionState.done &&
              !snapshot.hasData) {
            return const Center(child: CircularProgressIndicator());
          }
          if (snapshot.hasError) {
            return _WorkflowError(error: snapshot.error!, retry: _refresh);
          }
          final posts = _list(snapshot.data ?? {}, 'social_media_posts');
          return ListView(
            padding: const EdgeInsets.fromLTRB(16, 8, 16, 90),
            children: [
              if (posts.isEmpty)
                const _EmptyWorkflow(
                  title: 'No social posts registered',
                  subtitle:
                      'Add a record to link a CRM product to a published post.',
                ),
              ...posts.map(
                (post) => Card(
                  child: ListTile(
                    leading: const Icon(Icons.share_outlined),
                    title: Text(
                      _value(
                        post['post_title'],
                        'Post ${post['external_post_id']}',
                      ),
                    ),
                    subtitle: Text(
                      '${_value(post['platform'])} · ${_value(post['product_name'])} · ${_value(post['status'])}',
                    ),
                    trailing: PopupMenuButton<String>(
                      onSelected: (action) {
                        if (action == 'edit') _edit(post);
                        if (action == 'delete') _delete(post);
                      },
                      itemBuilder: (_) => const [
                        PopupMenuItem(value: 'edit', child: Text('Edit')),
                        PopupMenuItem(value: 'delete', child: Text('Delete')),
                      ],
                    ),
                  ),
                ),
              ),
            ],
          );
        },
      ),
    ),
  );
}

class _SocialPostForm extends StatefulWidget {
  const _SocialPostForm({required this.products, this.post});

  final List<_Map> products;
  final _Map? post;

  @override
  State<_SocialPostForm> createState() => _SocialPostFormState();
}

class _SocialPostFormState extends State<_SocialPostForm> {
  late final _externalId = TextEditingController(
    text: _value(widget.post?['external_post_id'], ''),
  );
  late final _title = TextEditingController(
    text: _value(widget.post?['post_title'], ''),
  );
  late final _url = TextEditingController(
    text: _value(widget.post?['post_url'], ''),
  );
  late int? _product = _id(widget.post?['product_id']);
  late String _platform = _value(widget.post?['platform'], 'Facebook');
  late int _status = _id(widget.post?['status']) ?? 1;

  @override
  void dispose() {
    _externalId.dispose();
    _title.dispose();
    _url.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) => AlertDialog(
    title: Text(
      widget.post == null ? 'Register social post' : 'Edit social post',
    ),
    content: SingleChildScrollView(
      child: Column(
        mainAxisSize: MainAxisSize.min,
        children: [
          DropdownButtonFormField<int>(
            initialValue:
                widget.products.any(
                  (item) => _id(item['product_id']) == _product,
                )
                ? _product
                : null,
            decoration: const InputDecoration(labelText: 'Product'),
            items: widget.products
                .map(
                  (item) => DropdownMenuItem<int>(
                    value: _id(item['product_id']),
                    child: Text(_value(item['product_name'])),
                  ),
                )
                .toList(),
            onChanged: (value) => setState(() => _product = value),
          ),
          const SizedBox(height: 8),
          DropdownButtonFormField<String>(
            initialValue: _platform,
            decoration: const InputDecoration(labelText: 'Platform'),
            items: const [
              DropdownMenuItem(value: 'Facebook', child: Text('Facebook')),
              DropdownMenuItem(value: 'Instagram', child: Text('Instagram')),
              DropdownMenuItem(value: 'YouTube', child: Text('YouTube')),
            ],
            onChanged: (value) =>
                setState(() => _platform = value ?? 'Facebook'),
          ),
          const SizedBox(height: 8),
          _textField(_externalId, 'External post ID'),
          _textField(_title, 'Title'),
          _textField(_url, 'Post URL'),
          DropdownButtonFormField<int>(
            initialValue: _status,
            decoration: const InputDecoration(labelText: 'Status'),
            items: const [
              DropdownMenuItem(value: 1, child: Text('Active')),
              DropdownMenuItem(value: 2, child: Text('Inactive')),
            ],
            onChanged: (value) => setState(() => _status = value ?? 1),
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
          if (_product == null || _externalId.text.trim().isEmpty) {
            _error(context, 'Product and external post ID are required.');
            return;
          }
          Navigator.pop(context, {
            'product_id': _product,
            'platform': _platform,
            'external_post_id': _externalId.text.trim(),
            'post_title': _blankNull(_title.text),
            'post_url': _blankNull(_url.text),
            'status': _status,
          });
        },
        child: const Text('Save'),
      ),
    ],
  );
}

class SocialIntegrationScreen extends StatefulWidget {
  const SocialIntegrationScreen({required this.platform, super.key});

  final String platform;

  @override
  State<SocialIntegrationScreen> createState() =>
      _SocialIntegrationScreenState();
}

class _SocialIntegrationScreenState extends State<SocialIntegrationScreen> {
  late Future<_Map> _future;
  String get _root =>
      '/admin/settings/integrations/${widget.platform.toLowerCase()}';

  @override
  void initState() {
    super.initState();
    _future = CrmApi.get(_root);
  }

  Future<void> _refresh() async {
    final future = CrmApi.get(_root);
    setState(() {
      _future = future;
    });
    await future;
  }

  Future<void> _connect() async {
    try {
      final result = await CrmApi.get('$_root/connect');
      final url = _value(result['authorization_url'] ?? result['url'], '');
      if (url.isEmpty) {
        throw const ApiException(
          'The API did not return an authorization URL.',
        );
      }
      if (!await launchUrl(
        Uri.parse(url),
        mode: LaunchMode.externalApplication,
      )) {
        throw const ApiException(
          'Could not open the provider authorization page.',
        );
      }
    } catch (error) {
      if (mounted) _error(context, error);
    }
  }

  Future<void> _subscribe(int accountId) async {
    try {
      final path = widget.platform == 'Facebook'
          ? '$_root/$accountId/subscribe-feed'
          : '$_root/$accountId/subscribe-comments';
      await CrmApi.post(path);
      await _refresh();
    } catch (error) {
      if (mounted) _error(context, error);
    }
  }

  Future<void> _disconnect(int accountId) async {
    try {
      await CrmApi.post('$_root/$accountId/disconnect');
      await _refresh();
    } catch (error) {
      if (mounted) _error(context, error);
    }
  }

  @override
  Widget build(BuildContext context) => FutureBuilder<_Map>(
    future: _future,
    builder: (context, snapshot) {
      if (snapshot.connectionState != ConnectionState.done &&
          !snapshot.hasData) {
        return const Center(child: CircularProgressIndicator());
      }
      if (snapshot.hasError) {
        return _WorkflowError(error: snapshot.error!, retry: _refresh);
      }
      final accounts = _list(snapshot.data ?? {}, 'accounts');
      return RefreshIndicator(
        onRefresh: _refresh,
        child: ListView(
          padding: const EdgeInsets.all(16),
          children: [
            Card(
              child: ListTile(
                leading: Icon(
                  widget.platform == 'Facebook'
                      ? Icons.facebook
                      : Icons.camera_alt_outlined,
                ),
                title: Text('${widget.platform} integration'),
                subtitle: Text(
                  accounts.isEmpty
                      ? 'No connected accounts. Provider credentials and callback configuration are required.'
                      : '${accounts.length} connected account(s).',
                ),
              ),
            ),
            FilledButton.icon(
              onPressed: _connect,
              icon: const Icon(Icons.link),
              label: Text('Connect ${widget.platform} account'),
            ),
            const SizedBox(height: 10),
            if (accounts.isEmpty)
              const _EmptyWorkflow(
                title: 'Automatic comment replies',
                subtitle:
                    'When enabled in the backend, signed provider webhooks process eligible comments. This screen does not manage or override reply rules.',
              ),
            ...accounts.map((account) {
              final id = _id(account['social_account_id']);
              return Card(
                child: ListTile(
                  leading: const Icon(Icons.verified_outlined),
                  title: Text(_value(account['username'])),
                  subtitle: Text(
                    '${_value(account['account_type'])} · ${_value(account['granted_scopes'])}',
                  ),
                  trailing: PopupMenuButton<String>(
                    onSelected: (action) {
                      if (id == null) return;
                      if (action == 'subscribe') _subscribe(id);
                      if (action == 'disconnect') _disconnect(id);
                    },
                    itemBuilder: (_) => const [
                      PopupMenuItem(
                        value: 'subscribe',
                        child: Text('Subscribe webhooks'),
                      ),
                      PopupMenuItem(
                        value: 'disconnect',
                        child: Text('Disconnect'),
                      ),
                    ],
                  ),
                ),
              );
            }),
            const SizedBox(height: 8),
            const Text(
              'OAuth opens in the system browser; the configured backend callback completes the connection. Product publishing is available in Products.',
              textAlign: TextAlign.center,
            ),
          ],
        ),
      );
    },
  );
}

class GoogleReviewsScreen extends StatefulWidget {
  const GoogleReviewsScreen({super.key});

  @override
  State<GoogleReviewsScreen> createState() => _GoogleReviewsScreenState();
}

class _GoogleReviewsScreenState extends State<GoogleReviewsScreen> {
  late Future<_Map> _future;
  bool _syncing = false;

  @override
  void initState() {
    super.initState();
    _future = CrmApi.get('/api/google/mobile/reviews');
  }

  Future<void> _refresh() async {
    final future = CrmApi.get('/api/google/mobile/reviews');
    setState(() {
      _future = future;
    });
    await future;
  }

  Future<void> _sync() async {
    setState(() => _syncing = true);
    try {
      final result = await CrmApi.post('/api/google/mobile/sync-reviews');
      await _refresh();
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(
            content: Text(
              '${_value(result['status'])}: ${_value(result['message'], 'Review sync finished.')}',
            ),
          ),
        );
      }
    } catch (error) {
      if (mounted) _error(context, error);
    } finally {
      if (mounted) setState(() => _syncing = false);
    }
  }

  @override
  Widget build(BuildContext context) => Column(
    children: [
      Padding(
        padding: const EdgeInsets.all(12),
        child: FilledButton.icon(
          onPressed: _syncing ? null : _sync,
          icon: _syncing
              ? const SizedBox(
                  width: 18,
                  height: 18,
                  child: CircularProgressIndicator(strokeWidth: 2),
                )
              : const Icon(Icons.sync),
          label: const Text('Sync Google reviews'),
        ),
      ),
      Expanded(
        child: FutureBuilder<_Map>(
          future: _future,
          builder: (context, snapshot) {
            if (snapshot.connectionState != ConnectionState.done &&
                !snapshot.hasData) {
              return const Center(child: CircularProgressIndicator());
            }
            if (snapshot.hasError) {
              return _WorkflowError(error: snapshot.error!, retry: _refresh);
            }
            final reviews = _list(snapshot.data ?? {}, 'reviews');
            return RefreshIndicator(
              onRefresh: _refresh,
              child: ListView(
                padding: const EdgeInsets.all(16),
                children: reviews.isEmpty
                    ? const [
                        _EmptyWorkflow(
                          title: 'No Google reviews',
                          subtitle:
                              'Connect a Google Business account on the CRM web app, then sync reviews here.',
                        ),
                      ]
                    : reviews
                          .map(
                            (review) => Card(
                              child: ListTile(
                                leading: const Icon(Icons.star_outline),
                                title: Text(
                                  _value(
                                    review['reviewer_name'] ??
                                        review['reviewer'],
                                  ),
                                ),
                                subtitle: Text(
                                  '${_value(review['star_rating'])} · ${_value(review['comment'])}',
                                  maxLines: 5,
                                  overflow: TextOverflow.ellipsis,
                                ),
                              ),
                            ),
                          )
                          .toList(),
              ),
            );
          },
        ),
      ),
    ],
  );
}

class AdminProfileScreen extends StatefulWidget {
  const AdminProfileScreen({super.key});

  @override
  State<AdminProfileScreen> createState() => _AdminProfileScreenState();
}

class _AdminProfileScreenState extends State<AdminProfileScreen> {
  late Future<_Map> _future;

  @override
  void initState() {
    super.initState();
    _future = CrmApi.get('/admin/settings/profile');
  }

  Future<void> _edit(_Map profile) async {
    final result = await showDialog<_Map>(
      context: context,
      builder: (_) => _ProfileForm(profile: profile),
    );
    if (result == null) return;
    try {
      await CrmApi.patch('/admin/settings/profile', body: result);
      setState(() {
        _future = CrmApi.get('/admin/settings/profile');
      });
    } catch (error) {
      if (mounted) _error(context, error);
    }
  }

  @override
  Widget build(BuildContext context) => FutureBuilder<_Map>(
    future: _future,
    builder: (context, snapshot) {
      if (snapshot.connectionState != ConnectionState.done &&
          !snapshot.hasData) {
        return const Center(child: CircularProgressIndicator());
      }
      if (snapshot.hasError) {
        return _WorkflowError(
          error: snapshot.error!,
          retry: () async {
            setState(() {
              _future = CrmApi.get('/admin/settings/profile');
            });
          },
        );
      }
      final profile = snapshot.data?['profile'] is Map
          ? (snapshot.data!['profile'] as Map).map(
              (key, value) => MapEntry('$key', value),
            )
          : <String, dynamic>{};
      return ListView(
        padding: const EdgeInsets.all(16),
        children: [
          Card(
            child: Column(
              children: [
                for (final key in ['first_name', 'last_name', 'email', 'phone'])
                  ListTile(
                    title: Text(key.replaceAll('_', ' ')),
                    subtitle: Text(_value(profile[key])),
                  ),
              ],
            ),
          ),
          FilledButton(
            onPressed: () => _edit(profile),
            child: const Text('Edit profile'),
          ),
        ],
      );
    },
  );
}

class _ProfileForm extends StatefulWidget {
  const _ProfileForm({required this.profile});

  final _Map profile;

  @override
  State<_ProfileForm> createState() => _ProfileFormState();
}

class _ProfileFormState extends State<_ProfileForm> {
  late final _first = TextEditingController(
    text: _value(widget.profile['first_name'], ''),
  );
  late final _last = TextEditingController(
    text: _value(widget.profile['last_name'], ''),
  );
  late final _email = TextEditingController(
    text: _value(widget.profile['email'], ''),
  );
  late final _phone = TextEditingController(
    text: _value(widget.profile['phone'], ''),
  );

  @override
  void dispose() {
    _first.dispose();
    _last.dispose();
    _email.dispose();
    _phone.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) => AlertDialog(
    title: const Text('Edit profile'),
    content: Column(
      mainAxisSize: MainAxisSize.min,
      children: [
        _textField(_first, 'First name'),
        _textField(_last, 'Last name'),
        _textField(_email, 'Email'),
        _textField(_phone, 'Phone'),
      ],
    ),
    actions: [
      TextButton(
        onPressed: () => Navigator.pop(context),
        child: const Text('Cancel'),
      ),
      FilledButton(
        onPressed: () => Navigator.pop(context, {
          'first_name': _first.text.trim(),
          'last_name': _blankNull(_last.text),
          'email': _email.text.trim(),
          'phone': _blankNull(_phone.text),
        }),
        child: const Text('Save'),
      ),
    ],
  );
}

class _WorkflowError extends StatelessWidget {
  const _WorkflowError({required this.error, required this.retry});

  final Object error;
  final Future<void> Function() retry;

  @override
  Widget build(BuildContext context) => ListView(
    padding: const EdgeInsets.all(26),
    children: [
      const SizedBox(height: 50),
      const Icon(Icons.cloud_off_outlined, size: 42),
      const SizedBox(height: 14),
      Text('$error', textAlign: TextAlign.center),
      const SizedBox(height: 12),
      Center(
        child: OutlinedButton.icon(
          onPressed: retry,
          icon: const Icon(Icons.refresh),
          label: const Text('Retry'),
        ),
      ),
    ],
  );
}

class _EmptyWorkflow extends StatelessWidget {
  const _EmptyWorkflow({required this.title, required this.subtitle});

  final String title;
  final String subtitle;

  @override
  Widget build(BuildContext context) => Card(
    child: Padding(
      padding: const EdgeInsets.all(24),
      child: Column(
        children: [
          const Icon(Icons.inbox_outlined, size: 36),
          const SizedBox(height: 8),
          Text(title, style: Theme.of(context).textTheme.titleMedium),
          const SizedBox(height: 4),
          Text(subtitle, textAlign: TextAlign.center),
        ],
      ),
    ),
  );
}
