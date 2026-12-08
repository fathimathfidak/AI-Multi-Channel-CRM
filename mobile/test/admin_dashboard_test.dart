import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:shared_preferences/shared_preferences.dart';

import 'package:ai_multi_channel_crm/admin_dashboard.dart';
import 'package:ai_multi_channel_crm/api.dart';

Map<String, dynamic> _dashboardPayload({bool empty = false}) {
  return {
    'period': {
      'mode': 'month',
      'year': 2026,
      'month': 12,
      'start_date': '2026-12-01T00:00:00',
      'end_date': '2027-01-01T00:00:00',
    },
    'summary': {
      'total_leads': empty ? 0 : 1234,
      'total_sales': empty ? 0 : 48,
      'total_revenue': empty ? 0.0 : 1234567.8,
      'outstanding_amount': 1000.0,
      'paid_amount': empty ? 0.0 : 992345.2,
      'total_sales_persons': empty ? 0 : 12,
      'total_business_managers': empty ? 0 : 3,
      'total_products': empty ? 0 : 9,
    },
    'sales_pipeline': {
      'total_leads': empty ? 0 : 1234,
      'draft_sales': empty ? 0 : 10,
      'confirmed_sales': empty ? 0 : 12,
      'completed_sales': empty ? 0 : 20,
      'cancelled_sales': empty ? 0 : 6,
    },
    'hot_lead': {
      'name': empty ? null : 'Pat Lead',
      'completed_sales_count': empty ? 0 : 5,
    },
    'sales_trend': empty
        ? []
        : [
            {'month_label': '01', 'sales_count': 2, 'revenue': 1500.0},
            {'month_label': '02', 'sales_count': 3, 'revenue': 5000.0},
            {'month_label': '03', 'sales_count': 1, 'revenue': 2500.0},
          ],
    'leads_by_source': empty
        ? []
        : [
            {'source_name': 'Website', 'lead_count': 5},
            {'source_name': 'Facebook', 'lead_count': 3},
          ],
    'lead_conversion': {
      'total_leads': empty ? 0 : 1234,
      'assigned_leads': empty ? 0 : 1000,
      'converted_leads': empty ? 0 : 48,
      'conversion_rate': empty ? 0.0 : 3.89,
    },
    'sales_by_product': empty
        ? []
        : [
            {
              'product_name': 'CRM Product A',
              'sales_count': 12,
              'revenue': 765432.0,
            },
            {
              'product_name': 'CRM Product B',
              'sales_count': 7,
              'revenue': 430000.0,
            },
          ],
    'payment_status': empty
        ? []
        : [
            {'payment_label': 'Paid', 'payment_count': 30},
            {'payment_label': 'Partial', 'payment_count': 10},
            {'payment_label': 'Due', 'payment_count': 8},
          ],
    'recent_sales': empty
        ? []
        : [
            {
              'sale_id': 81,
              'product_name': 'CRM Product A',
              'sales_person': 'Sam Sales',
              'sale_amount': 45000.0,
              'payment_status': 'Paid',
              'sale_status': 'Completed',
              'created_at': '2026-12-03T08:30:00',
              'timestamp_metadata': {'created_at': 'utc-v1'},
            },
          ],
    'recent_leads': empty
        ? []
        : [
            {
              'lead_id': 91,
              'name': 'Taylor Customer',
              'phone': '+91 9876543210',
              'source_name': 'Website',
              'sales_person': 'Sam Sales',
              'lead_status': 'Assigned',
              'created_at': '2026-12-02T10:00:00',
              'timestamp_metadata': {},
            },
          ],
  };
}

Future<void> _scrollTo(WidgetTester tester, Finder target) async {
  final list = find.byKey(const ValueKey('admin-dashboard-list'));
  final topLeft = tester.getTopLeft(list);
  final size = tester.getSize(list);
  final start = topLeft + Offset(size.width - 18, size.height - 40);
  for (var attempt = 0; attempt < 20; attempt++) {
    if (target.evaluate().isNotEmpty) {
      await tester.ensureVisible(target.first);
      await tester.pumpAndSettle();
      return;
    }
    await tester.dragFrom(start, const Offset(0, -280));
    await tester.pumpAndSettle();
  }
  fail('Could not scroll to the expected dashboard widget.');
}

void main() {
  setUp(() async {
    SharedPreferences.setMockInitialValues({});
    FlutterSecureStorage.setMockInitialValues({});
    await CrmApi.clearToken();
  });

  testWidgets('renders all API-backed Admin dashboard sections and records', (
    tester,
  ) async {
    await CrmApi.saveToken('dashboard-token');
    final requests = <http.Request>[];
    final client = MockClient((request) async {
      requests.add(request);
      expect(request.url.path, '/admin/dashboard');
      expect(request.headers['authorization'], 'Bearer dashboard-token');
      return http.Response(
        jsonEncode(_dashboardPayload()),
        200,
        headers: {'content-type': 'application/json'},
      );
    });

    await http.runWithClient(() async {
      await tester.pumpWidget(
        const MaterialApp(
          home: Scaffold(body: AdminDashboardScreen(isActive: false)),
        ),
      );
      await tester.pumpAndSettle();

      expect(requests, hasLength(1));
      expect(requests.single.url.queryParameters['period'], 'month');
      expect(requests.single.url.queryParameters['month'], isNotEmpty);
      expect(requests.single.url.queryParameters['year'], isNotEmpty);
      for (final label in [
        'Total Leads',
        'Total Sales',
        'Total Revenue',
        'Hot Lead',
        'Paid Amount',
        'Sales Persons Added',
        'Business Managers Added',
        'Products Added',
        'Sales Pipeline',
        'Sales & Revenue Trend',
        'Leads by Source',
        'Lead Conversion',
        'Sales by Product',
        'Payment Status',
        'Recent Sales',
        'Recent Leads',
      ]) {
        await _scrollTo(tester, find.text(label));
        expect(find.text(label), findsWidgets);
      }

      await _scrollTo(tester, find.text('Recent Sales'));
      await _scrollTo(tester, find.text('CRM Product A').last);
      expect(find.text('CRM Product A'), findsWidgets);
      await tester.tap(find.text('CRM Product A').last);
      await tester.pumpAndSettle();
      for (final label in [
        'Sale ID',
        'Product',
        'Sales Person',
        'Sale Amount',
        'Payment',
        'Status',
        'Date',
      ]) {
        expect(find.text(label), findsWidgets);
      }

      await _scrollTo(tester, find.text('Recent Leads'));
      await tester.tap(find.text('Taylor Customer'));
      await tester.pumpAndSettle();
      for (final label in [
        'Lead ID',
        'Lead Name',
        'Phone',
        'Market Source',
        'Sales Person',
        'Lead Status',
      ]) {
        expect(find.text(label), findsWidgets);
      }
    }, () => client);
  });

  testWidgets('month and year filters reload the selected API period', (
    tester,
  ) async {
    await CrmApi.saveToken('dashboard-token');
    final queries = <Map<String, String>>[];
    final client = MockClient((request) async {
      queries.add(request.url.queryParameters);
      return http.Response(
        jsonEncode(_dashboardPayload()),
        200,
        headers: {'content-type': 'application/json'},
      );
    });

    await http.runWithClient(() async {
      await tester.pumpWidget(
        const MaterialApp(
          home: Scaffold(body: AdminDashboardScreen(isActive: false)),
        ),
      );
      await tester.pumpAndSettle();
      expect(queries, hasLength(1));

      tester
          .state<FormFieldState<int>>(
            find.byKey(const ValueKey('admin-dashboard-month-filter')),
          )
          .didChange(2);
      await tester.pumpAndSettle();
      expect(queries.last['period'], 'month');
      expect(queries.last['month'], '2');

      tester
          .state<FormFieldState<int>>(
            find.byKey(const ValueKey('admin-dashboard-year-filter')),
          )
          .didChange(2024);
      await tester.pumpAndSettle();
      expect(queries.last['year'], '2024');
      expect(queries.last['month'], '2');
    }, () => client);
  });

  testWidgets(
    'empty period shows empty chart and table states without records',
    (tester) async {
      await CrmApi.saveToken('dashboard-token');
      final client = MockClient(
        (_) async => http.Response(
          jsonEncode(_dashboardPayload(empty: true)),
          200,
          headers: {'content-type': 'application/json'},
        ),
      );

      await http.runWithClient(() async {
        await tester.pumpWidget(
          const MaterialApp(
            home: Scaffold(body: AdminDashboardScreen(isActive: false)),
          ),
        );
        await tester.pumpAndSettle();

        await _scrollTo(
          tester,
          find.text('No sales trend data for this period.'),
        );
        await _scrollTo(
          tester,
          find.text('No lead source data for this period.'),
        );
        expect(
          find.text('No lead source data for this period.'),
          findsOneWidget,
        );
        await _scrollTo(tester, find.text('No product sales for this period.'));
        expect(find.text('No product sales for this period.'), findsOneWidget);
        await _scrollTo(
          tester,
          find.text('No payment status data for this period.'),
        );
        expect(
          find.text('No payment status data for this period.'),
          findsOneWidget,
        );
        await _scrollTo(
          tester,
          find.text('No sales available for this period.'),
        );
        expect(
          find.text('No sales available for this period.'),
          findsOneWidget,
        );
        await _scrollTo(
          tester,
          find.text('No leads available for this period.'),
        );
        expect(
          find.text('No leads available for this period.'),
          findsOneWidget,
        );
        await tester.drag(
          find.byKey(const ValueKey('admin-dashboard-list')),
          const Offset(0, 2000),
        );
        await tester.pumpAndSettle();
        expect(find.text('No Hot Lead Yet'), findsOneWidget);
        expect(find.text('CRM Product A'), findsNothing);
      }, () => client);
    },
  );

  testWidgets('dashboard displays API errors and can retry', (tester) async {
    await CrmApi.saveToken('dashboard-token');
    var requestCount = 0;
    final client = MockClient((_) async {
      requestCount++;
      return http.Response(
        jsonEncode({'detail': 'Dashboard unavailable'}),
        503,
        headers: {'content-type': 'application/json'},
      );
    });

    await http.runWithClient(() async {
      await tester.pumpWidget(
        const MaterialApp(
          home: Scaffold(body: AdminDashboardScreen(isActive: false)),
        ),
      );
      await tester.pumpAndSettle();
      expect(find.text('Dashboard unavailable'), findsWidgets);
      await tester.tap(find.text('Retry'));
      await tester.pumpAndSettle();
      expect(requestCount, 2);
      expect(find.text('Dashboard unavailable'), findsWidgets);
    }, () => client);
  });

  testWidgets('dashboard charts fit phone and tablet widths', (tester) async {
    await CrmApi.saveToken('dashboard-token');
    final client = MockClient(
      (_) async => http.Response(
        jsonEncode(_dashboardPayload()),
        200,
        headers: {'content-type': 'application/json'},
      ),
    );

    await http.runWithClient(() async {
      addTearDown(() {
        tester.view.resetPhysicalSize();
        tester.view.resetDevicePixelRatio();
      });
      for (final size in [const Size(320, 900), const Size(600, 900)]) {
        tester.view.physicalSize = size;
        tester.view.devicePixelRatio = 1;
        await tester.pumpWidget(
          const MaterialApp(
            home: Scaffold(body: AdminDashboardScreen(isActive: false)),
          ),
        );
        await tester.pumpAndSettle();
        expect(tester.takeException(), isNull);
        await tester.drag(
          find.byKey(const ValueKey('admin-dashboard-list')),
          const Offset(0, 2000),
        );
        await tester.pumpAndSettle();
        expect(find.text('Total Leads'), findsOneWidget);
        await _scrollTo(tester, find.text('Sales & Revenue Trend'));
        expect(find.text('Sales & Revenue Trend'), findsOneWidget);
        await _scrollTo(tester, find.text('Payment Status'));
        expect(find.text('Payment Status'), findsOneWidget);
      }
    }, () => client);
  });

  testWidgets('pull-to-refresh reloads the current month and year', (
    tester,
  ) async {
    await CrmApi.saveToken('dashboard-token');
    final queries = <Map<String, String>>[];
    final client = MockClient((request) async {
      queries.add(request.url.queryParameters);
      return http.Response(
        jsonEncode(_dashboardPayload()),
        200,
        headers: {'content-type': 'application/json'},
      );
    });

    await http.runWithClient(() async {
      await tester.pumpWidget(
        const MaterialApp(
          home: Scaffold(body: AdminDashboardScreen(isActive: false)),
        ),
      );
      await tester.pumpAndSettle();
      expect(queries, hasLength(1));

      await tester.drag(
        find.byKey(const ValueKey('admin-dashboard-list')),
        const Offset(0, 500),
      );
      await tester.pump(const Duration(milliseconds: 600));
      await tester.pumpAndSettle();
      expect(queries, hasLength(2));
      expect(queries.last['month'], queries.first['month']);
      expect(queries.last['year'], queries.first['year']);
    }, () => client);
  });
}
