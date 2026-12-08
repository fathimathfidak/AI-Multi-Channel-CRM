import 'dart:async';
import 'dart:math' as math;
import 'dart:ui' as ui;

import 'package:flutter/material.dart';
import 'package:intl/intl.dart';

import 'api.dart';

typedef _DashboardMap = Map<String, dynamic>;

const _dashboardGreen = Color(0xFF2C7A5B);
const _dashboardGold = Color(0xFFD7A65A);
const _dashboardMuted = Color(0xFF728078);
const _dashboardBorder = Color(0xFFE2E9E5);
const _dashboardColors = [
  _dashboardGreen,
  Color(0xFF7ABF9A),
  _dashboardGold,
  Color(0xFF8AB4D8),
  Color(0xFF7F8CC2),
  Color(0xFFAB7D65),
  Color(0xFF4DA39B),
  Color(0xFFE9B55A),
  Color(0xFF4F8BA8),
  Color(0xFF6AA465),
];

final _dashboardIntegerFormat = NumberFormat.decimalPattern('en_IN');
final _dashboardCurrencyFormat = NumberFormat.currency(
  locale: 'en_IN',
  symbol: '₹',
  decimalDigits: 0,
);
final _dashboardCompactCurrencyFormat = NumberFormat.compactCurrency(
  locale: 'en_IN',
  symbol: '₹',
  decimalDigits: 0,
);
final _dashboardDateFormat = DateFormat('dd/MM/yyyy');

_DashboardMap _requiredMap(dynamic value, String field) {
  if (value is Map) {
    return value.map((key, value) => MapEntry('$key', value));
  }
  throw FormatException('Dashboard field "$field" was not an object.');
}

List<dynamic> _requiredList(dynamic value, String field) {
  if (value is List) return value;
  throw FormatException('Dashboard field "$field" was not a list.');
}

int _requiredInt(_DashboardMap data, String field) {
  final value = data[field];
  if (value is num && value.isFinite) return value.toInt();
  throw FormatException('Dashboard field "$field" was not a number.');
}

double _requiredDouble(_DashboardMap data, String field) {
  final value = data[field];
  if (value is num && value.isFinite) return value.toDouble();
  throw FormatException('Dashboard field "$field" was not a number.');
}

String _requiredString(_DashboardMap data, String field) {
  final value = data[field];
  if (value is String) return value;
  throw FormatException('Dashboard field "$field" was not text.');
}

String _nullableString(_DashboardMap data, String field) {
  final value = data[field];
  if (value == null) return '';
  if (value is String) return value;
  throw FormatException('Dashboard field "$field" was not text.');
}

class _DashboardSummary {
  const _DashboardSummary({
    required this.totalLeads,
    required this.totalSales,
    required this.totalRevenue,
    required this.paidAmount,
    required this.totalSalesPersons,
    required this.totalBusinessManagers,
    required this.totalProducts,
  });

  final int totalLeads;
  final int totalSales;
  final double totalRevenue;
  final double paidAmount;
  final int totalSalesPersons;
  final int totalBusinessManagers;
  final int totalProducts;

  factory _DashboardSummary.fromJson(dynamic value) {
    final map = _requiredMap(value, 'summary');
    return _DashboardSummary(
      totalLeads: _requiredInt(map, 'total_leads'),
      totalSales: _requiredInt(map, 'total_sales'),
      totalRevenue: _requiredDouble(map, 'total_revenue'),
      paidAmount: _requiredDouble(map, 'paid_amount'),
      totalSalesPersons: _requiredInt(map, 'total_sales_persons'),
      totalBusinessManagers: _requiredInt(map, 'total_business_managers'),
      totalProducts: _requiredInt(map, 'total_products'),
    );
  }
}

class _PipelineStats {
  const _PipelineStats({
    required this.newLeads,
    required this.draft,
    required this.confirmed,
    required this.won,
    required this.lost,
  });

  final int newLeads;
  final int draft;
  final int confirmed;
  final int won;
  final int lost;

  factory _PipelineStats.fromJson(dynamic value) {
    final map = _requiredMap(value, 'sales_pipeline');
    return _PipelineStats(
      newLeads: _requiredInt(map, 'total_leads'),
      draft: _requiredInt(map, 'draft_sales'),
      confirmed: _requiredInt(map, 'confirmed_sales'),
      won: _requiredInt(map, 'completed_sales'),
      lost: _requiredInt(map, 'cancelled_sales'),
    );
  }
}

class _TrendPoint {
  const _TrendPoint({
    required this.label,
    required this.salesCount,
    required this.revenue,
  });

  final String label;
  final int salesCount;
  final double revenue;

  factory _TrendPoint.fromJson(dynamic value) {
    final map = _requiredMap(value, 'sales_trend item');
    return _TrendPoint(
      label: _requiredString(map, 'month_label'),
      salesCount: _requiredInt(map, 'sales_count'),
      revenue: _requiredDouble(map, 'revenue'),
    );
  }
}

class _LeadSource {
  const _LeadSource({required this.name, required this.count});

  final String name;
  final int count;

  factory _LeadSource.fromJson(dynamic value) {
    final map = _requiredMap(value, 'leads_by_source item');
    return _LeadSource(
      name: _requiredString(map, 'source_name'),
      count: _requiredInt(map, 'lead_count'),
    );
  }
}

class _ProductSales {
  const _ProductSales({
    required this.name,
    required this.salesCount,
    required this.revenue,
  });

  final String name;
  final int salesCount;
  final double revenue;

  factory _ProductSales.fromJson(dynamic value) {
    final map = _requiredMap(value, 'sales_by_product item');
    return _ProductSales(
      name: _requiredString(map, 'product_name'),
      salesCount: _requiredInt(map, 'sales_count'),
      revenue: _requiredDouble(map, 'revenue'),
    );
  }
}

class _PaymentStatus {
  const _PaymentStatus({required this.label, required this.count});

  final String label;
  final int count;

  factory _PaymentStatus.fromJson(dynamic value) {
    final map = _requiredMap(value, 'payment_status item');
    return _PaymentStatus(
      label: _requiredString(map, 'payment_label'),
      count: _requiredInt(map, 'payment_count'),
    );
  }
}

class _RecentSale {
  const _RecentSale({
    required this.id,
    required this.product,
    required this.salesPerson,
    required this.amount,
    required this.paymentStatus,
    required this.saleStatus,
    required this.createdAt,
    required this.timestampMetadata,
  });

  final int id;
  final String product;
  final String salesPerson;
  final double amount;
  final String paymentStatus;
  final String saleStatus;
  final String createdAt;
  final _DashboardMap timestampMetadata;

  factory _RecentSale.fromJson(dynamic value) {
    final map = _requiredMap(value, 'recent_sales item');
    final metadata = map['timestamp_metadata'] == null
        ? <String, dynamic>{}
        : _requiredMap(map['timestamp_metadata'], 'timestamp_metadata');
    return _RecentSale(
      id: _requiredInt(map, 'sale_id'),
      product: _requiredString(map, 'product_name'),
      salesPerson: _requiredString(map, 'sales_person'),
      amount: _requiredDouble(map, 'sale_amount'),
      paymentStatus: _requiredString(map, 'payment_status'),
      saleStatus: _requiredString(map, 'sale_status'),
      createdAt: _nullableString(map, 'created_at'),
      timestampMetadata: metadata,
    );
  }
}

class _RecentLead {
  const _RecentLead({
    required this.id,
    required this.name,
    required this.phone,
    required this.source,
    required this.salesPerson,
    required this.status,
    required this.createdAt,
    required this.timestampMetadata,
  });

  final int id;
  final String name;
  final String phone;
  final String source;
  final String salesPerson;
  final String status;
  final String createdAt;
  final _DashboardMap timestampMetadata;

  factory _RecentLead.fromJson(dynamic value) {
    final map = _requiredMap(value, 'recent_leads item');
    final metadata = map['timestamp_metadata'] == null
        ? <String, dynamic>{}
        : _requiredMap(map['timestamp_metadata'], 'timestamp_metadata');
    return _RecentLead(
      id: _requiredInt(map, 'lead_id'),
      name: _requiredString(map, 'name'),
      phone: _requiredString(map, 'phone'),
      source: _requiredString(map, 'source_name'),
      salesPerson: _requiredString(map, 'sales_person'),
      status: _requiredString(map, 'lead_status'),
      createdAt: _nullableString(map, 'created_at'),
      timestampMetadata: metadata,
    );
  }
}

class _AdminDashboardData {
  const _AdminDashboardData({
    required this.summary,
    required this.pipeline,
    required this.hotLeadName,
    required this.hotLeadCompletedSales,
    required this.trend,
    required this.leadSources,
    required this.totalLeads,
    required this.assignedLeads,
    required this.convertedLeads,
    required this.conversionRate,
    required this.products,
    required this.paymentStatuses,
    required this.recentSales,
    required this.recentLeads,
  });

  final _DashboardSummary summary;
  final _PipelineStats pipeline;
  final String? hotLeadName;
  final int hotLeadCompletedSales;
  final List<_TrendPoint> trend;
  final List<_LeadSource> leadSources;
  final int totalLeads;
  final int assignedLeads;
  final int convertedLeads;
  final double conversionRate;
  final List<_ProductSales> products;
  final List<_PaymentStatus> paymentStatuses;
  final List<_RecentSale> recentSales;
  final List<_RecentLead> recentLeads;

  factory _AdminDashboardData.fromJson(_DashboardMap value) {
    _requiredMap(value['period'], 'period');
    final hotLead = _requiredMap(value['hot_lead'], 'hot_lead');
    final rawHotName = hotLead['name'];
    final hotLeadName = rawHotName is String && rawHotName.trim().isNotEmpty
        ? rawHotName.trim()
        : null;
    final rawHotSales = hotLead['completed_sales_count'];
    final hotLeadCompletedSales =
        rawHotSales is num && rawHotSales.isFinite && rawHotSales >= 0
        ? rawHotSales.toInt()
        : 0;
    final conversion = _requiredMap(
      value['lead_conversion'],
      'lead_conversion',
    );
    final trend = _requiredList(
      value['sales_trend'],
      'sales_trend',
    ).map(_TrendPoint.fromJson).toList(growable: false);
    final sources = _requiredList(
      value['leads_by_source'],
      'leads_by_source',
    ).map(_LeadSource.fromJson).toList(growable: false);
    final products = _requiredList(
      value['sales_by_product'],
      'sales_by_product',
    ).map(_ProductSales.fromJson).toList(growable: false);
    final payments = _requiredList(
      value['payment_status'],
      'payment_status',
    ).map(_PaymentStatus.fromJson).toList(growable: false);
    final recentSales = _requiredList(
      value['recent_sales'],
      'recent_sales',
    ).map(_RecentSale.fromJson).toList(growable: false);
    final recentLeads = _requiredList(
      value['recent_leads'],
      'recent_leads',
    ).map(_RecentLead.fromJson).toList(growable: false);
    return _AdminDashboardData(
      summary: _DashboardSummary.fromJson(value['summary']),
      pipeline: _PipelineStats.fromJson(value['sales_pipeline']),
      hotLeadName: hotLeadName,
      hotLeadCompletedSales: hotLeadCompletedSales,
      trend: trend,
      leadSources: sources,
      totalLeads: _requiredInt(conversion, 'total_leads'),
      assignedLeads: _requiredInt(conversion, 'assigned_leads'),
      convertedLeads: _requiredInt(conversion, 'converted_leads'),
      conversionRate: _requiredDouble(conversion, 'conversion_rate'),
      products: products,
      paymentStatuses: payments,
      recentSales: recentSales,
      recentLeads: recentLeads,
    );
  }
}

class AdminDashboardScreen extends StatefulWidget {
  const AdminDashboardScreen({required this.isActive, super.key});

  final bool isActive;

  @override
  State<AdminDashboardScreen> createState() => _AdminDashboardScreenState();
}

class _AdminDashboardScreenState extends State<AdminDashboardScreen>
    with WidgetsBindingObserver {
  late int _selectedMonth;
  late int _selectedYear;
  _AdminDashboardData? _dashboard;
  bool _isLoading = true;
  bool _isRefreshing = false;
  bool _appIsResumed = true;
  String? _error;
  Timer? _refreshTimer;
  int _requestVersion = 0;

  DateTime get _istNow =>
      DateTime.now().toUtc().add(const Duration(hours: 5, minutes: 30));

  @override
  void initState() {
    super.initState();
    final now = _istNow;
    _selectedMonth = now.month;
    _selectedYear = now.year;
    WidgetsBinding.instance.addObserver(this);
    _syncRefreshTimer();
    unawaited(_loadDashboard());
  }

  @override
  void didUpdateWidget(covariant AdminDashboardScreen oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (widget.isActive != oldWidget.isActive) _syncRefreshTimer();
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    _appIsResumed = state == AppLifecycleState.resumed;
    _syncRefreshTimer();
  }

  void _syncRefreshTimer() {
    _refreshTimer?.cancel();
    _refreshTimer = null;
    if (widget.isActive && _appIsResumed) {
      _refreshTimer = Timer.periodic(const Duration(seconds: 5), (_) {
        if (!_isLoading && !_isRefreshing) unawaited(_loadDashboard());
      });
    }
  }

  Future<void> _loadDashboard() async {
    final requestVersion = ++_requestVersion;
    setState(() {
      _isLoading = _dashboard == null;
      _isRefreshing = _dashboard != null;
      _error = null;
    });
    try {
      final response = await CrmApi.get(
        '/admin/dashboard',
        query: {
          'period': 'month',
          'month': '$_selectedMonth',
          'year': '$_selectedYear',
        },
      );
      final dashboard = _AdminDashboardData.fromJson(response);
      if (!mounted || requestVersion != _requestVersion) return;
      setState(() => _dashboard = dashboard);
    } catch (error) {
      if (!mounted || requestVersion != _requestVersion) return;
      setState(() => _error = '$error');
    } finally {
      if (mounted && requestVersion == _requestVersion) {
        setState(() {
          _isLoading = false;
          _isRefreshing = false;
        });
      }
    }
  }

  Future<void> _refresh() => _loadDashboard();

  void _selectMonth(int? month) {
    if (month == null || month == _selectedMonth) return;
    setState(() => _selectedMonth = month);
    unawaited(_loadDashboard());
  }

  void _selectYear(int? year) {
    if (year == null || year == _selectedYear) return;
    setState(() => _selectedYear = year);
    unawaited(_loadDashboard());
  }

  @override
  void dispose() {
    _refreshTimer?.cancel();
    _requestVersion++;
    WidgetsBinding.instance.removeObserver(this);
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    return RefreshIndicator(
      onRefresh: _refresh,
      child: LayoutBuilder(
        builder: (context, constraints) {
          final contentWidth = constraints.maxWidth;
          return ListView(
            key: const ValueKey('admin-dashboard-list'),
            physics: const AlwaysScrollableScrollPhysics(),
            padding: const EdgeInsets.fromLTRB(16, 12, 16, 28),
            children: [
              _buildHeader(context),
              if (_isRefreshing) ...[
                const SizedBox(height: 8),
                const LinearProgressIndicator(
                  key: ValueKey('admin-dashboard-refresh-progress'),
                  minHeight: 2,
                ),
              ],
              if (_dashboard != null && _error != null) ...[
                const SizedBox(height: 12),
                _DashboardError(message: _error!, onRetry: _refresh),
              ],
              if (_dashboard == null && _isLoading)
                const _DashboardLoading()
              else if (_dashboard == null)
                _DashboardEmptyError(
                  message: _error ?? 'No CRM data is available.',
                  onRetry: _refresh,
                )
              else
                ..._buildDashboard(context, _dashboard!, contentWidth),
            ],
          );
        },
      ),
    );
  }

  Widget _buildHeader(BuildContext context) {
    final years = List<int>.generate(
      math.max(_istNow.year - 1999, 1),
      (index) => _istNow.year - index,
    );
    final hour = _istNow.hour;
    final greeting = hour >= 5 && hour < 12
        ? 'Good Morning'
        : hour >= 12 && hour < 17
        ? 'Good Afternoon'
        : hour >= 17 && hour < 21
        ? 'Good Evening'
        : 'Good Night';
    final monthField = DropdownButtonFormField<int>(
      key: const ValueKey('admin-dashboard-month-filter'),
      isExpanded: true,
      initialValue: _selectedMonth,
      decoration: const InputDecoration(
        labelText: 'Month',
        border: OutlineInputBorder(),
        contentPadding: EdgeInsets.symmetric(horizontal: 12, vertical: 10),
      ),
      items: List.generate(
        12,
        (index) => DropdownMenuItem(
          value: index + 1,
          child: Text(DateFormat.MMMM().format(DateTime(2020, index + 1))),
        ),
      ),
      onChanged: _selectMonth,
    );
    final yearField = DropdownButtonFormField<int>(
      key: const ValueKey('admin-dashboard-year-filter'),
      isExpanded: true,
      initialValue: _selectedYear,
      decoration: const InputDecoration(
        labelText: 'Year',
        border: OutlineInputBorder(),
        contentPadding: EdgeInsets.symmetric(horizontal: 12, vertical: 10),
      ),
      items: years
          .map((year) => DropdownMenuItem(value: year, child: Text('$year')))
          .toList(growable: false),
      onChanged: _selectYear,
    );
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Text(
          greeting.toUpperCase(),
          style: const TextStyle(
            color: _dashboardMuted,
            fontSize: 11,
            fontWeight: FontWeight.w700,
            letterSpacing: 1.1,
          ),
        ),
        const SizedBox(height: 3),
        Text(
          '$greeting, Admin',
          style: Theme.of(context).textTheme.headlineSmall?.copyWith(
            color: const Color(0xFF23352F),
            fontWeight: FontWeight.w700,
          ),
        ),
        const SizedBox(height: 4),
        Text(
          "Here's what's happening with your business today.",
          style: Theme.of(
            context,
          ).textTheme.bodyMedium?.copyWith(color: _dashboardMuted),
        ),
        const SizedBox(height: 14),
        LayoutBuilder(
          builder: (context, constraints) {
            if (constraints.maxWidth < 380) {
              return Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [monthField, const SizedBox(height: 10), yearField],
              );
            }
            return Row(
              children: [
                Expanded(flex: 3, child: monthField),
                const SizedBox(width: 10),
                Expanded(flex: 2, child: yearField),
              ],
            );
          },
        ),
      ],
    );
  }

  List<Widget> _buildDashboard(
    BuildContext context,
    _AdminDashboardData data,
    double width,
  ) {
    final kpiColumns = width < 380
        ? 1
        : width >= 900
        ? 4
        : 2;
    final chartWidth = width >= 760 ? (width - 10) / 2 : width;
    final products = [...data.products]
      ..sort((first, second) => second.revenue.compareTo(first.revenue));
    return [
      const SizedBox(height: 18),
      GridView.count(
        key: const ValueKey('admin-dashboard-kpis'),
        crossAxisCount: kpiColumns,
        crossAxisSpacing: 10,
        mainAxisSpacing: 10,
        childAspectRatio: width < 380
            ? 2.2
            : width < 600
            ? 1.55
            : 2.15,
        shrinkWrap: true,
        physics: const NeverScrollableScrollPhysics(),
        children: [
          _KpiCard(
            label: 'Total Leads',
            value: _dashboardIntegerFormat.format(data.summary.totalLeads),
            icon: Icons.people_alt_outlined,
            color: _dashboardGreen,
          ),
          _KpiCard(
            label: 'Total Sales',
            value: _dashboardIntegerFormat.format(data.summary.totalSales),
            icon: Icons.bar_chart,
            color: const Color(0xFF4F67B8),
          ),
          _KpiCard(
            label: 'Total Revenue',
            value: _money(data.summary.totalRevenue),
            icon: Icons.currency_rupee,
            color: const Color(0xFF6F5AB1),
          ),
          _KpiCard(
            label: 'Hot Lead',
            value: data.hotLeadName ?? 'No Hot Lead Yet',
            detail: data.hotLeadName == null
                ? null
                : '${_dashboardIntegerFormat.format(data.hotLeadCompletedSales)} completed sales',
            icon: Icons.local_fire_department_outlined,
            color: const Color(0xFFB77E2C),
          ),
          _KpiCard(
            label: 'Paid Amount',
            value: _money(data.summary.paidAmount),
            icon: Icons.payments_outlined,
            color: const Color(0xFF177E6D),
          ),
          _KpiCard(
            label: 'Sales Persons Added',
            value: _dashboardIntegerFormat.format(
              data.summary.totalSalesPersons,
            ),
            icon: Icons.groups_outlined,
            color: const Color(0xFF7B63C1),
          ),
          _KpiCard(
            label: 'Business Managers Added',
            value: _dashboardIntegerFormat.format(
              data.summary.totalBusinessManagers,
            ),
            icon: Icons.supervisor_account_outlined,
            color: const Color(0xFF6F5AB1),
          ),
          _KpiCard(
            label: 'Products Added',
            value: _dashboardIntegerFormat.format(data.summary.totalProducts),
            icon: Icons.inventory_2_outlined,
            color: const Color(0xFFB98A2A),
          ),
        ],
      ),
      const SizedBox(height: 14),
      _PipelinePanel(stats: data.pipeline),
      const SizedBox(height: 10),
      _TrendPanel(data: data),
      const SizedBox(height: 10),
      Wrap(
        spacing: 10,
        runSpacing: 10,
        children: [
          SizedBox(
            width: chartWidth,
            child: _LeadSourcesPanel(sources: data.leadSources),
          ),
          SizedBox(
            width: chartWidth,
            child: _LeadConversionPanel(data: data),
          ),
          SizedBox(
            width: width,
            child: _ProductSalesPanel(products: products),
          ),
          SizedBox(
            width: chartWidth,
            child: _PaymentStatusPanel(
              statuses: data.paymentStatuses,
              totalSales: data.summary.totalSales,
            ),
          ),
        ],
      ),
      const SizedBox(height: 10),
      _RecentSalesPanel(sales: data.recentSales),
      const SizedBox(height: 10),
      _RecentLeadsPanel(leads: data.recentLeads),
    ];
  }
}

String _money(num value) => _dashboardCurrencyFormat.format(value);

String _formatDashboardDate(String value, _DashboardMap timestampMetadata) {
  if (value.isEmpty) return '-';
  final standardized = timestampMetadata['created_at'] == 'utc-v1';
  if (!standardized) {
    final date = DateTime.tryParse(value.split('T').first);
    return date == null ? '-' : _dashboardDateFormat.format(date);
  }
  final parsed = DateTime.tryParse(value);
  if (parsed == null) return '-';
  final utc = parsed.isUtc
      ? parsed
      : DateTime.utc(
          parsed.year,
          parsed.month,
          parsed.day,
          parsed.hour,
          parsed.minute,
          parsed.second,
          parsed.millisecond,
          parsed.microsecond,
        );
  return _dashboardDateFormat.format(
    utc.add(const Duration(hours: 5, minutes: 30)),
  );
}

class _DashboardLoading extends StatelessWidget {
  const _DashboardLoading();

  @override
  Widget build(BuildContext context) => const Padding(
    padding: EdgeInsets.symmetric(vertical: 42),
    child: Center(
      child: Column(
        mainAxisSize: MainAxisSize.min,
        children: [
          CircularProgressIndicator(),
          SizedBox(height: 12),
          Text('Loading dashboard data...'),
        ],
      ),
    ),
  );
}

class _DashboardEmptyError extends StatelessWidget {
  const _DashboardEmptyError({required this.message, required this.onRetry});

  final String message;
  final VoidCallback onRetry;

  @override
  Widget build(BuildContext context) => Padding(
    padding: const EdgeInsets.symmetric(vertical: 40),
    child: Column(
      children: [
        const Icon(Icons.cloud_off_outlined, size: 38),
        const SizedBox(height: 12),
        const Text(
          'Admin Dashboard',
          style: TextStyle(fontWeight: FontWeight.w700, fontSize: 18),
        ),
        const SizedBox(height: 8),
        Text(message, textAlign: TextAlign.center),
        const SizedBox(height: 12),
        FilledButton.icon(
          onPressed: onRetry,
          icon: const Icon(Icons.refresh),
          label: const Text('Retry'),
        ),
      ],
    ),
  );
}

class _DashboardError extends StatelessWidget {
  const _DashboardError({required this.message, required this.onRetry});

  final String message;
  final VoidCallback onRetry;

  @override
  Widget build(BuildContext context) => Card(
    color: Theme.of(context).colorScheme.errorContainer,
    child: ListTile(
      leading: Icon(
        Icons.error_outline,
        color: Theme.of(context).colorScheme.onErrorContainer,
      ),
      title: Text(
        'Dashboard could not refresh',
        style: TextStyle(color: Theme.of(context).colorScheme.onErrorContainer),
      ),
      subtitle: Text(
        message,
        style: TextStyle(color: Theme.of(context).colorScheme.onErrorContainer),
      ),
      trailing: IconButton(
        tooltip: 'Retry dashboard refresh',
        onPressed: onRetry,
        icon: const Icon(Icons.refresh),
      ),
    ),
  );
}

class _KpiCard extends StatelessWidget {
  const _KpiCard({
    required this.label,
    required this.value,
    required this.icon,
    required this.color,
    this.detail,
  });

  final String label;
  final String value;
  final String? detail;
  final IconData icon;
  final Color color;

  @override
  Widget build(BuildContext context) => Card(
    elevation: 0,
    shape: RoundedRectangleBorder(
      side: const BorderSide(color: _dashboardBorder),
      borderRadius: BorderRadius.circular(16),
    ),
    child: Padding(
      padding: const EdgeInsets.all(12),
      child: Row(
        children: [
          Container(
            width: 38,
            height: 38,
            decoration: BoxDecoration(
              color: color.withValues(alpha: 0.12),
              borderRadius: BorderRadius.circular(12),
            ),
            child: Icon(icon, size: 20, color: color),
          ),
          const SizedBox(width: 10),
          Expanded(
            child: Column(
              mainAxisAlignment: MainAxisAlignment.center,
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                  label,
                  maxLines: 2,
                  overflow: TextOverflow.ellipsis,
                  style: const TextStyle(
                    color: _dashboardMuted,
                    fontSize: 11,
                    fontWeight: FontWeight.w600,
                  ),
                ),
                const SizedBox(height: 4),
                Text(
                  value,
                  maxLines: label == 'Hot Lead' ? 2 : 1,
                  overflow: TextOverflow.ellipsis,
                  style: const TextStyle(
                    color: Color(0xFF23352F),
                    fontSize: 16,
                    fontWeight: FontWeight.w700,
                  ),
                ),
                if (detail != null) ...[
                  const SizedBox(height: 2),
                  Text(
                    detail!,
                    maxLines: 1,
                    overflow: TextOverflow.ellipsis,
                    style: const TextStyle(
                      color: _dashboardMuted,
                      fontSize: 10,
                    ),
                  ),
                ],
              ],
            ),
          ),
        ],
      ),
    ),
  );
}

class _DashboardPanel extends StatelessWidget {
  const _DashboardPanel({
    required this.title,
    required this.child,
    this.eyebrow,
  });

  final String title;
  final String? eyebrow;
  final Widget child;

  @override
  Widget build(BuildContext context) => Card(
    elevation: 0,
    shape: RoundedRectangleBorder(
      side: const BorderSide(color: _dashboardBorder),
      borderRadius: BorderRadius.circular(18),
    ),
    child: Padding(
      padding: const EdgeInsets.all(14),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    if (eyebrow case final eyebrowText?) ...[
                      Text(
                        eyebrowText.toUpperCase(),
                        style: const TextStyle(
                          color: _dashboardGreen,
                          fontSize: 10,
                          fontWeight: FontWeight.w700,
                          letterSpacing: 1.2,
                        ),
                      ),
                      const SizedBox(height: 3),
                    ],
                    Text(
                      title,
                      style: Theme.of(context).textTheme.titleMedium?.copyWith(
                        color: const Color(0xFF23352F),
                        fontWeight: FontWeight.w700,
                      ),
                    ),
                  ],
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

class _PipelinePanel extends StatelessWidget {
  const _PipelinePanel({required this.stats});

  final _PipelineStats stats;

  @override
  Widget build(BuildContext context) {
    final stages = [
      ('New Leads', stats.newLeads, _dashboardGreen),
      ('Draft', stats.draft, const Color(0xFF849080)),
      ('Confirmed', stats.confirmed, const Color(0xFFB48B3A)),
      ('Won', stats.won, const Color(0xFF42865D)),
      ('Lost', stats.lost, const Color(0xFFB46C62)),
    ];
    return _DashboardPanel(
      eyebrow: 'Sales',
      title: 'Sales Pipeline',
      child: SizedBox(
        height: 76,
        child: Stack(
          children: [
            const Positioned(
              top: 20,
              left: 21,
              right: 21,
              child: Divider(height: 2, color: _dashboardBorder),
            ),
            Row(
              children: stages
                  .map(
                    (stage) => Expanded(
                      child: Semantics(
                        label:
                            '${stage.$1}: ${_dashboardIntegerFormat.format(stage.$2)}',
                        child: Column(
                          children: [
                            Container(
                              width: 42,
                              height: 42,
                              alignment: Alignment.center,
                              decoration: BoxDecoration(
                                shape: BoxShape.circle,
                                border: Border.all(color: stage.$3, width: 2),
                                color: Theme.of(context).cardColor,
                              ),
                              child: FittedBox(
                                fit: BoxFit.scaleDown,
                                child: Padding(
                                  padding: const EdgeInsets.all(4),
                                  child: Text(
                                    _dashboardIntegerFormat.format(stage.$2),
                                    style: TextStyle(
                                      color: stage.$3,
                                      fontWeight: FontWeight.w700,
                                    ),
                                  ),
                                ),
                              ),
                            ),
                            const SizedBox(height: 6),
                            Text(
                              stage.$1,
                              maxLines: 2,
                              textAlign: TextAlign.center,
                              overflow: TextOverflow.ellipsis,
                              style: const TextStyle(
                                color: _dashboardMuted,
                                fontSize: 10,
                                fontWeight: FontWeight.w600,
                              ),
                            ),
                          ],
                        ),
                      ),
                    ),
                  )
                  .toList(growable: false),
            ),
          ],
        ),
      ),
    );
  }
}

class _TrendPanel extends StatelessWidget {
  const _TrendPanel({required this.data});

  final _AdminDashboardData data;

  @override
  Widget build(BuildContext context) => _DashboardPanel(
    eyebrow: 'Performance',
    title: 'Sales & Revenue Trend',
    child: Column(
      children: [
        _RevenueTrendChart(points: data.trend),
        const SizedBox(height: 12),
        Row(
          children: [
            Expanded(
              child: _TrendMetric(
                label: 'Total sales',
                value: _dashboardIntegerFormat.format(data.summary.totalSales),
              ),
            ),
            Expanded(
              child: _TrendMetric(
                label: 'Revenue',
                value: _money(data.summary.totalRevenue),
              ),
            ),
          ],
        ),
      ],
    ),
  );
}

class _TrendMetric extends StatelessWidget {
  const _TrendMetric({required this.label, required this.value});

  final String label;
  final String value;

  @override
  Widget build(BuildContext context) => Column(
    crossAxisAlignment: CrossAxisAlignment.start,
    children: [
      Text(label, style: const TextStyle(color: _dashboardMuted, fontSize: 12)),
      const SizedBox(height: 3),
      Text(
        value,
        style: const TextStyle(fontWeight: FontWeight.w700, fontSize: 16),
      ),
    ],
  );
}

class _RevenueTrendChart extends StatefulWidget {
  const _RevenueTrendChart({required this.points});

  final List<_TrendPoint> points;

  @override
  State<_RevenueTrendChart> createState() => _RevenueTrendChartState();
}

class _RevenueTrendChartState extends State<_RevenueTrendChart> {
  int? _selectedIndex;

  @override
  void didUpdateWidget(covariant _RevenueTrendChart oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (!identical(oldWidget.points, widget.points)) _selectedIndex = null;
  }

  List<int> get _labelIndexes {
    final count = widget.points.length;
    if (count <= 5) return List.generate(count, (index) => index);
    final indexes = <int>{0, count - 1};
    for (var index = 6; index < count - 1; index += 7) {
      indexes.add(index);
    }
    return indexes.toList()..sort();
  }

  void _selectAt(Offset position, double width) {
    if (widget.points.isEmpty) return;
    const leftInset = 60.0;
    const rightInset = 12.0;
    final plotWidth = width - leftInset - rightInset;
    final fraction = ((position.dx - leftInset) / plotWidth).clamp(0.0, 1.0);
    final index = (fraction * (widget.points.length - 1)).round();
    setState(() => _selectedIndex = index);
  }

  @override
  Widget build(BuildContext context) {
    if (widget.points.isEmpty) {
      return const Padding(
        padding: EdgeInsets.symmetric(vertical: 30),
        child: Center(child: Text('No sales trend data for this period.')),
      );
    }
    final labelIndexes = _labelIndexes;
    final selected = _selectedIndex;
    return Column(
      children: [
        LayoutBuilder(
          builder: (context, constraints) => GestureDetector(
            key: const ValueKey('admin-dashboard-trend-plot'),
            behavior: HitTestBehavior.opaque,
            onTapUp: (details) =>
                _selectAt(details.localPosition, constraints.maxWidth),
            child: Semantics(
              label:
                  'Daily sales revenue trend, ${widget.points.length} data points. Tap a point to inspect sales and revenue.',
              child: SizedBox(
                height: 190,
                width: double.infinity,
                child: CustomPaint(
                  painter: _RevenueTrendPainter(
                    points: widget.points,
                    selectedIndex: selected,
                  ),
                ),
              ),
            ),
          ),
        ),
        Row(
          children: labelIndexes
              .map(
                (index) => Expanded(
                  child: Text(
                    widget.points[index].label,
                    textAlign: index == 0
                        ? TextAlign.left
                        : index == labelIndexes.last
                        ? TextAlign.right
                        : TextAlign.center,
                    style: const TextStyle(
                      color: _dashboardMuted,
                      fontSize: 10,
                    ),
                  ),
                ),
              )
              .toList(growable: false),
        ),
        if (selected != null && selected < widget.points.length) ...[
          const SizedBox(height: 8),
          Container(
            width: double.infinity,
            padding: const EdgeInsets.all(10),
            decoration: BoxDecoration(
              color: const Color(0xFFF2F7F4),
              borderRadius: BorderRadius.circular(10),
            ),
            child: Text(
              'Day ${widget.points[selected].label} · '
              '${_dashboardIntegerFormat.format(widget.points[selected].salesCount)} sales · '
              '${_money(widget.points[selected].revenue)} revenue',
              key: const ValueKey('admin-dashboard-trend-selection'),
              style: const TextStyle(fontSize: 12, fontWeight: FontWeight.w600),
            ),
          ),
        ],
      ],
    );
  }
}

class _RevenueTrendPainter extends CustomPainter {
  const _RevenueTrendPainter({
    required this.points,
    required this.selectedIndex,
  });

  final List<_TrendPoint> points;
  final int? selectedIndex;

  @override
  void paint(Canvas canvas, Size size) {
    const left = 60.0;
    const right = 12.0;
    const top = 14.0;
    const bottom = 10.0;
    final chartRect = Rect.fromLTRB(
      left,
      top,
      size.width - right,
      size.height - bottom,
    );
    final maxRevenue = math.max(
      points.fold<double>(
        0,
        (maximum, point) => math.max(maximum, point.revenue),
      ),
      1,
    );
    final gridPaint = Paint()
      ..color = const Color(0xFFE7EEEA)
      ..strokeWidth = 1;
    final axisTextStyle = const TextStyle(color: _dashboardMuted, fontSize: 9);
    for (var tick = 0; tick <= 3; tick++) {
      final fraction = tick / 3;
      final y = chartRect.bottom - chartRect.height * fraction;
      canvas.drawLine(Offset(left, y), Offset(chartRect.right, y), gridPaint);
      final label = _dashboardCompactCurrencyFormat.format(
        maxRevenue * fraction,
      );
      final painter = TextPainter(
        text: TextSpan(text: label, style: axisTextStyle),
        textDirection: ui.TextDirection.ltr,
        maxLines: 1,
      )..layout(maxWidth: left - 6);
      painter.paint(canvas, Offset(0, y - painter.height / 2));
    }
    if (points.isEmpty) return;

    final positions = List<Offset>.generate(points.length, (index) {
      final xFraction = points.length == 1 ? 0.5 : index / (points.length - 1);
      final yFraction = points[index].revenue / maxRevenue;
      return Offset(
        chartRect.left + chartRect.width * xFraction,
        chartRect.bottom - chartRect.height * yFraction,
      );
    });
    final line = Path()..moveTo(positions.first.dx, positions.first.dy);
    for (final point in positions.skip(1)) {
      line.lineTo(point.dx, point.dy);
    }
    final area = Path.from(line)
      ..lineTo(positions.last.dx, chartRect.bottom)
      ..lineTo(positions.first.dx, chartRect.bottom)
      ..close();
    canvas.drawPath(
      area,
      Paint()
        ..shader = const LinearGradient(
          begin: Alignment.topCenter,
          end: Alignment.bottomCenter,
          colors: [Color(0x332C7A5B), Color(0x082C7A5B)],
        ).createShader(chartRect),
    );
    canvas.drawPath(
      line,
      Paint()
        ..color = _dashboardGreen
        ..style = PaintingStyle.stroke
        ..strokeWidth = 2.5
        ..strokeJoin = StrokeJoin.round
        ..strokeCap = StrokeCap.round,
    );
    if (selectedIndex != null && selectedIndex! < positions.length) {
      final point = positions[selectedIndex!];
      canvas.drawCircle(point, 6, Paint()..color = _dashboardGreen);
      canvas.drawCircle(point, 3, Paint()..color = Colors.white);
    }
  }

  @override
  bool shouldRepaint(covariant _RevenueTrendPainter oldDelegate) =>
      oldDelegate.points != points ||
      oldDelegate.selectedIndex != selectedIndex;
}

class _DonutEntry {
  const _DonutEntry({
    required this.label,
    required this.value,
    required this.color,
    this.displayValue,
  });

  final String label;
  final int value;
  final int? displayValue;
  final Color color;

  int get legendValue => displayValue ?? value;
}

class _DonutPanel extends StatefulWidget {
  const _DonutPanel({
    required this.eyebrow,
    required this.title,
    required this.entries,
    required this.centerValue,
    required this.centerLabel,
    required this.emptyMessage,
  });

  final String eyebrow;
  final String title;
  final List<_DonutEntry> entries;
  final String centerValue;
  final String centerLabel;
  final String emptyMessage;

  @override
  State<_DonutPanel> createState() => _DonutPanelState();
}

class _DonutPanelState extends State<_DonutPanel> {
  int? _selectedIndex;

  int get _total => widget.entries.fold(0, (sum, entry) => sum + entry.value);

  @override
  void didUpdateWidget(covariant _DonutPanel oldWidget) {
    super.didUpdateWidget(oldWidget);
    final entriesChanged =
        oldWidget.entries.length != widget.entries.length ||
        List.generate(widget.entries.length, (index) {
          final oldEntry = oldWidget.entries[index];
          final newEntry = widget.entries[index];
          return oldEntry.label != newEntry.label ||
              oldEntry.value != newEntry.value ||
              oldEntry.displayValue != newEntry.displayValue ||
              oldEntry.color != newEntry.color;
        }).any((changed) => changed);
    if (entriesChanged) _selectedIndex = null;
  }

  void _selectAt(Offset position, double size) {
    if (_total == 0) return;
    final center = Offset(size / 2, size / 2);
    final delta = position - center;
    final radius = size * 0.36;
    if (delta.distance < radius * 0.55 || delta.distance > radius * 1.5) {
      return;
    }
    var angle = (math.atan2(delta.dy, delta.dx) + math.pi / 2) % (2 * math.pi);
    if (angle < 0) angle += 2 * math.pi;
    final progress = angle / (2 * math.pi) * _total;
    var accumulated = 0;
    for (var index = 0; index < widget.entries.length; index++) {
      accumulated += widget.entries[index].value;
      if (progress <= accumulated) {
        setState(() => _selectedIndex = index);
        return;
      }
    }
  }

  @override
  Widget build(BuildContext context) {
    final selected = _selectedIndex;
    final centerValue = selected != null && selected < widget.entries.length
        ? _dashboardIntegerFormat.format(widget.entries[selected].legendValue)
        : widget.centerValue;
    final centerLabel = selected != null && selected < widget.entries.length
        ? widget.entries[selected].label
        : widget.centerLabel;
    return _DashboardPanel(
      eyebrow: widget.eyebrow,
      title: widget.title,
      child: Column(
        children: [
          Center(
            child: SizedBox(
              width: 176,
              height: 176,
              child: GestureDetector(
                key: ValueKey('dashboard-donut-${widget.title}'),
                onTapUp: (details) => _selectAt(details.localPosition, 176),
                child: Stack(
                  alignment: Alignment.center,
                  children: [
                    Semantics(
                      label:
                          '${widget.title} chart with ${widget.entries.length} categories',
                      child: CustomPaint(
                        size: const Size.square(176),
                        painter: _DonutPainter(
                          entries: widget.entries,
                          selectedIndex: selected,
                        ),
                      ),
                    ),
                    IgnorePointer(
                      child: Column(
                        mainAxisSize: MainAxisSize.min,
                        children: [
                          Text(
                            centerValue,
                            maxLines: 1,
                            overflow: TextOverflow.ellipsis,
                            style: const TextStyle(
                              color: Color(0xFF23352F),
                              fontSize: 18,
                              fontWeight: FontWeight.w700,
                            ),
                          ),
                          Text(
                            centerLabel,
                            maxLines: 2,
                            textAlign: TextAlign.center,
                            style: const TextStyle(
                              color: _dashboardMuted,
                              fontSize: 11,
                              fontWeight: FontWeight.w600,
                            ),
                          ),
                        ],
                      ),
                    ),
                  ],
                ),
              ),
            ),
          ),
          if (_total == 0)
            Padding(
              padding: const EdgeInsets.only(top: 8),
              child: Text(
                widget.emptyMessage,
                textAlign: TextAlign.center,
                style: const TextStyle(color: _dashboardMuted, fontSize: 12),
              ),
            ),
          if (widget.entries.isNotEmpty) ...[
            const SizedBox(height: 12),
            ...List.generate(widget.entries.length, (index) {
              final entry = widget.entries[index];
              return Semantics(
                button: true,
                label:
                    '${entry.label}: ${_dashboardIntegerFormat.format(entry.legendValue)}',
                child: InkWell(
                  onTap: () => setState(() => _selectedIndex = index),
                  borderRadius: BorderRadius.circular(8),
                  child: Padding(
                    padding: const EdgeInsets.symmetric(vertical: 5),
                    child: Row(
                      children: [
                        Container(
                          width: 10,
                          height: 10,
                          decoration: BoxDecoration(
                            color: entry.color,
                            shape: BoxShape.circle,
                          ),
                        ),
                        const SizedBox(width: 8),
                        Expanded(
                          child: Text(
                            entry.label,
                            style: const TextStyle(fontSize: 12),
                          ),
                        ),
                        Text(
                          _dashboardIntegerFormat.format(entry.legendValue),
                          style: const TextStyle(
                            fontSize: 12,
                            fontWeight: FontWeight.w700,
                          ),
                        ),
                      ],
                    ),
                  ),
                ),
              );
            }),
          ],
        ],
      ),
    );
  }
}

class _DonutPainter extends CustomPainter {
  const _DonutPainter({required this.entries, required this.selectedIndex});

  final List<_DonutEntry> entries;
  final int? selectedIndex;

  @override
  void paint(Canvas canvas, Size size) {
    final total = entries.fold<int>(0, (sum, entry) => sum + entry.value);
    final center = Offset(size.width / 2, size.height / 2);
    const strokeWidth = 26.0;
    final radius = (size.shortestSide - strokeWidth) / 2;
    final basePaint = Paint()
      ..color = const Color(0xFFE9EFEC)
      ..style = PaintingStyle.stroke
      ..strokeWidth = strokeWidth;
    canvas.drawCircle(center, radius, basePaint);
    if (total <= 0) return;
    var startAngle = -math.pi / 2;
    for (var index = 0; index < entries.length; index++) {
      final entry = entries[index];
      if (entry.value <= 0) continue;
      final sweep = entry.value / total * 2 * math.pi;
      final isSelected = selectedIndex == index;
      final paint = Paint()
        ..color = entry.color
        ..style = PaintingStyle.stroke
        ..strokeWidth = isSelected ? strokeWidth + 4 : strokeWidth
        ..strokeCap = StrokeCap.butt;
      canvas.drawArc(
        Rect.fromCircle(center: center, radius: radius),
        startAngle,
        sweep,
        false,
        paint,
      );
      startAngle += sweep;
    }
  }

  @override
  bool shouldRepaint(covariant _DonutPainter oldDelegate) =>
      oldDelegate.entries != entries ||
      oldDelegate.selectedIndex != selectedIndex;
}

class _LeadSourcesPanel extends StatelessWidget {
  const _LeadSourcesPanel({required this.sources});

  final List<_LeadSource> sources;

  @override
  Widget build(BuildContext context) => _DonutPanel(
    eyebrow: 'Acquisition',
    title: 'Leads by Source',
    centerValue: _dashboardIntegerFormat.format(
      sources.fold<int>(0, (sum, source) => sum + source.count),
    ),
    centerLabel: 'Leads',
    emptyMessage: 'No lead source data for this period.',
    entries: List.generate(
      sources.length,
      (index) => _DonutEntry(
        label: sources[index].name,
        value: sources[index].count,
        color: _dashboardColors[index % _dashboardColors.length],
      ),
    ),
  );
}

class _LeadConversionPanel extends StatelessWidget {
  const _LeadConversionPanel({required this.data});

  final _AdminDashboardData data;

  @override
  Widget build(BuildContext context) => _DonutPanel(
    eyebrow: 'Conversion',
    title: 'Lead Conversion',
    centerValue: '${data.conversionRate.toStringAsFixed(1)}%',
    centerLabel: 'Rate',
    emptyMessage: 'No lead conversion data for this period.',
    entries:
        [
              const _DonutEntry(
                label: 'Assigned',
                value: 0,
                color: _dashboardGreen,
              ),
              const _DonutEntry(
                label: 'Converted',
                value: 0,
                color: _dashboardGold,
              ),
              const _DonutEntry(
                label: 'Total',
                value: 0,
                color: Color(0xFFDFE5DF),
              ),
            ]
            .map((entry) {
              if (entry.label == 'Assigned') {
                return _DonutEntry(
                  label: entry.label,
                  value: data.assignedLeads,
                  color: entry.color,
                );
              }
              if (entry.label == 'Converted') {
                return _DonutEntry(
                  label: entry.label,
                  value: data.convertedLeads,
                  color: entry.color,
                );
              }
              return _DonutEntry(
                label: entry.label,
                value: math.max(data.totalLeads - data.assignedLeads, 0),
                displayValue: data.totalLeads,
                color: entry.color,
              );
            })
            .toList(growable: false),
  );
}

class _ProductSalesPanel extends StatelessWidget {
  const _ProductSalesPanel({required this.products});

  final List<_ProductSales> products;

  @override
  Widget build(BuildContext context) {
    if (products.isEmpty) {
      return const _DashboardPanel(
        eyebrow: 'Product mix',
        title: 'Sales by Product',
        child: Padding(
          padding: EdgeInsets.symmetric(vertical: 24),
          child: Center(child: Text('No product sales for this period.')),
        ),
      );
    }
    final maxRevenue = products.fold<double>(
      0,
      (maximum, product) => math.max(maximum, product.revenue),
    );
    return _DashboardPanel(
      eyebrow: 'Product mix',
      title: 'Sales by Product',
      child: Column(
        children: [
          Row(
            mainAxisAlignment: MainAxisAlignment.spaceBetween,
            children: [
              const Text(
                'Revenue',
                style: TextStyle(color: _dashboardMuted, fontSize: 11),
              ),
              Text(
                _money(maxRevenue),
                style: const TextStyle(color: _dashboardMuted, fontSize: 11),
              ),
            ],
          ),
          const SizedBox(height: 8),
          ...products.map((product) {
            final progress = maxRevenue <= 0
                ? 0.0
                : product.revenue / maxRevenue;
            return Tooltip(
              message:
                  '${product.name}: ${_money(product.revenue)} · '
                  '${_dashboardIntegerFormat.format(product.salesCount)} sales',
              child: Semantics(
                label:
                    '${product.name}, ${_money(product.revenue)}, '
                    '${_dashboardIntegerFormat.format(product.salesCount)} sales',
                child: Padding(
                  padding: const EdgeInsets.symmetric(vertical: 7),
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Row(
                        children: [
                          Expanded(
                            child: Text(
                              product.name,
                              maxLines: 2,
                              overflow: TextOverflow.ellipsis,
                              style: const TextStyle(
                                fontSize: 12,
                                fontWeight: FontWeight.w600,
                              ),
                            ),
                          ),
                          const SizedBox(width: 8),
                          Text(
                            _money(product.revenue),
                            style: const TextStyle(
                              fontSize: 12,
                              fontWeight: FontWeight.w700,
                            ),
                          ),
                        ],
                      ),
                      const SizedBox(height: 5),
                      ClipRRect(
                        borderRadius: BorderRadius.circular(6),
                        child: LinearProgressIndicator(
                          value: progress,
                          minHeight: 12,
                          backgroundColor: const Color(0xFFE9EFEC),
                          color: _dashboardGreen,
                        ),
                      ),
                      const SizedBox(height: 2),
                      Text(
                        '${_dashboardIntegerFormat.format(product.salesCount)} sales',
                        style: const TextStyle(
                          color: _dashboardMuted,
                          fontSize: 10,
                        ),
                      ),
                    ],
                  ),
                ),
              ),
            );
          }),
          const Divider(height: 14),
          const Row(
            mainAxisAlignment: MainAxisAlignment.spaceBetween,
            children: [
              Text(
                '₹0',
                style: TextStyle(color: _dashboardMuted, fontSize: 10),
              ),
              Text(
                'Relative revenue scale',
                style: TextStyle(color: _dashboardMuted, fontSize: 10),
              ),
            ],
          ),
        ],
      ),
    );
  }
}

class _PaymentStatusPanel extends StatelessWidget {
  const _PaymentStatusPanel({required this.statuses, required this.totalSales});

  final List<_PaymentStatus> statuses;
  final int totalSales;

  @override
  Widget build(BuildContext context) => _DonutPanel(
    eyebrow: 'Payments',
    title: 'Payment Status',
    centerValue: _dashboardIntegerFormat.format(totalSales),
    centerLabel: 'Sales',
    emptyMessage: 'No payment status data for this period.',
    entries: List.generate(
      statuses.length,
      (index) => _DonutEntry(
        label: statuses[index].label,
        value: statuses[index].count,
        color: _dashboardColors[index % _dashboardColors.length],
      ),
    ),
  );
}

class _RecentSalesPanel extends StatelessWidget {
  const _RecentSalesPanel({required this.sales});

  final List<_RecentSale> sales;

  @override
  Widget build(BuildContext context) => _DashboardPanel(
    eyebrow: 'Transactions',
    title: 'Recent Sales',
    child: sales.isEmpty
        ? const Padding(
            padding: EdgeInsets.symmetric(vertical: 18),
            child: Center(child: Text('No sales available for this period.')),
          )
        : Column(
            children: sales
                .map(
                  (sale) => Card(
                    margin: const EdgeInsets.only(bottom: 8),
                    color: const Color(0xFFF8FAF9),
                    child: ExpansionTile(
                      leading: CircleAvatar(
                        backgroundColor: const Color(0xFFE5F0E9),
                        foregroundColor: _dashboardGreen,
                        child: Text(
                          '#${sale.id}',
                          style: const TextStyle(fontSize: 10),
                        ),
                      ),
                      title: Text(
                        sale.product,
                        maxLines: 2,
                        overflow: TextOverflow.ellipsis,
                        style: const TextStyle(fontWeight: FontWeight.w700),
                      ),
                      subtitle: Text(
                        '${_money(sale.amount)} · ${sale.paymentStatus}',
                      ),
                      childrenPadding: const EdgeInsets.fromLTRB(16, 0, 16, 14),
                      children: [
                        _DashboardRecordField(
                          label: 'Sale ID',
                          value: '#${sale.id}',
                        ),
                        _DashboardRecordField(
                          label: 'Product',
                          value: sale.product,
                        ),
                        _DashboardRecordField(
                          label: 'Sales Person',
                          value: sale.salesPerson,
                        ),
                        _DashboardRecordField(
                          label: 'Sale Amount',
                          value: _money(sale.amount),
                        ),
                        _DashboardRecordField(
                          label: 'Payment',
                          value: sale.paymentStatus,
                        ),
                        _DashboardRecordField(
                          label: 'Status',
                          value: sale.saleStatus,
                        ),
                        _DashboardRecordField(
                          label: 'Date',
                          value: _formatDashboardDate(
                            sale.createdAt,
                            sale.timestampMetadata,
                          ),
                        ),
                      ],
                    ),
                  ),
                )
                .toList(growable: false),
          ),
  );
}

class _RecentLeadsPanel extends StatelessWidget {
  const _RecentLeadsPanel({required this.leads});

  final List<_RecentLead> leads;

  @override
  Widget build(BuildContext context) => _DashboardPanel(
    eyebrow: 'Lead flow',
    title: 'Recent Leads',
    child: leads.isEmpty
        ? const Padding(
            padding: EdgeInsets.symmetric(vertical: 18),
            child: Center(child: Text('No leads available for this period.')),
          )
        : Column(
            children: leads
                .map(
                  (lead) => Card(
                    margin: const EdgeInsets.only(bottom: 8),
                    color: const Color(0xFFF8FAF9),
                    child: ExpansionTile(
                      leading: CircleAvatar(
                        backgroundColor: const Color(0xFFE5F0E9),
                        foregroundColor: _dashboardGreen,
                        child: Text(
                          '#${lead.id}',
                          style: const TextStyle(fontSize: 10),
                        ),
                      ),
                      title: Text(
                        lead.name,
                        maxLines: 2,
                        overflow: TextOverflow.ellipsis,
                        style: const TextStyle(fontWeight: FontWeight.w700),
                      ),
                      subtitle: Text('${lead.phone} · ${lead.status}'),
                      childrenPadding: const EdgeInsets.fromLTRB(16, 0, 16, 14),
                      children: [
                        _DashboardRecordField(
                          label: 'Lead ID',
                          value: '#${lead.id}',
                        ),
                        _DashboardRecordField(
                          label: 'Lead Name',
                          value: lead.name,
                        ),
                        _DashboardRecordField(
                          label: 'Phone',
                          value: lead.phone,
                        ),
                        _DashboardRecordField(
                          label: 'Market Source',
                          value: lead.source,
                        ),
                        _DashboardRecordField(
                          label: 'Sales Person',
                          value: lead.salesPerson,
                        ),
                        _DashboardRecordField(
                          label: 'Lead Status',
                          value: lead.status,
                        ),
                        _DashboardRecordField(
                          label: 'Date',
                          value: _formatDashboardDate(
                            lead.createdAt,
                            lead.timestampMetadata,
                          ),
                        ),
                      ],
                    ),
                  ),
                )
                .toList(growable: false),
          ),
  );
}

class _DashboardRecordField extends StatelessWidget {
  const _DashboardRecordField({required this.label, required this.value});

  final String label;
  final String value;

  @override
  Widget build(BuildContext context) => Padding(
    padding: const EdgeInsets.symmetric(vertical: 3),
    child: Row(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        SizedBox(
          width: 105,
          child: Text(
            label,
            style: const TextStyle(
              color: _dashboardMuted,
              fontSize: 11,
              fontWeight: FontWeight.w600,
            ),
          ),
        ),
        const SizedBox(width: 8),
        Expanded(
          child: Text(
            value,
            softWrap: true,
            style: const TextStyle(fontSize: 12),
          ),
        ),
      ],
    ),
  );
}
