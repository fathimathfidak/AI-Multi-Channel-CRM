import 'dart:async';
import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:shared_preferences/shared_preferences.dart';

import 'package:ai_multi_channel_crm/api.dart';
import 'package:ai_multi_channel_crm/module_workflows.dart';

Map<String, dynamic> _paymentOptions({bool longNames = false}) => {
  'leads': [
    {
      'id': 7,
      'name': longNames
          ? 'Asha Patel with a very long customer name for narrow screens'
          : 'Asha Patel',
      'company': 'Asha Labs',
    },
    {
      'id': 8,
      'name': longNames
          ? 'Morgan Lee with an exceptionally long customer name'
          : 'Morgan Lee',
      'company': 'Morgan Co',
    },
  ],
  'payment_statuses': [
    {'id': 1, 'label': 'Paid'},
    {'id': 2, 'label': 'Unpaid'},
    {'id': 3, 'label': 'Partially Paid'},
  ],
  'sale_statuses': [
    {'id': 1, 'label': 'Draft'},
    {'id': 2, 'label': 'Confirmed'},
    {'id': 3, 'label': 'Completed'},
    {'id': 4, 'label': 'Cancelled'},
  ],
};

String _timestampForIstDate(DateTime date) =>
    DateTime.utc(date.year, date.month, date.day, 6).toIso8601String();

Map<String, dynamic> _sale({
  required int id,
  required String invoice,
  required int leadId,
  required String product,
  required String price,
  required String paid,
  required String due,
  required String paymentStatus,
  required String paymentMethod,
  required String createdAt,
}) => {
  'sale_id': id,
  'product_name': product,
  'lead_id': '$leadId',
  'invoice_id': invoice,
  'sale_price': price,
  'sale_paid': paid,
  'sale_due': due,
  'sale_status': '3',
  'payment_status': paymentStatus,
  'payment_method': paymentMethod,
  'description': 'Read-only payment record',
  'created_at': createdAt,
  'timestamp_metadata': {'created_at': 'utc-v1'},
};

http.Response _json(Map<String, dynamic> body, {int status = 200}) =>
    http.Response(
      jsonEncode(body),
      status,
      headers: {'content-type': 'application/json'},
    );

List<Map<String, dynamic>> _sampleSales() {
  final today = DateTime.now();
  return [
    _sale(
      id: 101,
      invoice: 'INV-101',
      leadId: 7,
      product: 'Starter Product',
      price: '100',
      paid: '100',
      due: '',
      paymentStatus: '1',
      paymentMethod: 'UPI',
      createdAt: _timestampForIstDate(today),
    ),
    _sale(
      id: 102,
      invoice: 'INV-102',
      leadId: 8,
      product: 'Growth Product',
      price: '200',
      paid: '20',
      due: '180',
      paymentStatus: '2',
      paymentMethod: 'Cash',
      createdAt: _timestampForIstDate(today.add(const Duration(days: 1))),
    ),
  ];
}

Future<void> _scrollUntilVisible(WidgetTester tester, Finder target) =>
    _ensureVisibleInPage(tester, target);

Future<void> _ensureVisibleInPage(WidgetTester tester, Finder target) async {
  final scrollable = find
      .byWidgetPredicate(
        (widget) =>
            widget is Scrollable && widget.axisDirection == AxisDirection.down,
      )
      .first;
  final position = tester.state<ScrollableState>(scrollable).position;
  await position.ensureVisible(tester.renderObject(target), alignment: 0.5);
  await tester.pumpAndSettle();
}

void _usePhoneViewport(WidgetTester tester, Size size) {
  tester.view.physicalSize = size;
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.resetPhysicalSize);
  addTearDown(tester.view.resetDevicePixelRatio);
}

Future<void> _openPaymentFilters(WidgetTester tester) async {
  await tester.ensureVisible(
    find.byKey(const ValueKey('payments-filter-button')),
  );
  await tester.tap(find.byKey(const ValueKey('payments-filter-button')));
  await tester.pumpAndSettle();
}

Future<void> _selectFilterDate(
  WidgetTester tester, {
  required String key,
  required DateTime date,
}) async {
  final filter = find.byKey(ValueKey(key));
  await tester.ensureVisible(filter);
  await tester.tap(filter);
  await tester.pumpAndSettle();
  final day = find.descendant(
    of: find.byType(DatePickerDialog),
    matching: find.text('${date.day}'),
  );
  await tester.tap(day.last);
  await tester.pumpAndSettle();
  await tester.tap(find.text('OK').last);
  await tester.pumpAndSettle();
}

void main() {
  setUp(() {
    SharedPreferences.setMockInitialValues({});
    FlutterSecureStorage.setMockInitialValues({});
  });

  testWidgets(
    'collapsed payment cards keep the summary and expand independently',
    (tester) async {
      _usePhoneViewport(tester, const Size(320, 568));
      await CrmApi.saveToken('payments-token');
      final requestMethods = <String>[];
      final requestPaths = <String>[];
      final client = MockClient((request) async {
        requestMethods.add(request.method);
        requestPaths.add(request.url.path);
        if (request.url.path == '/admin/sales') {
          return _json({'sales': _sampleSales()});
        }
        if (request.url.path == '/admin/sales/options') {
          return _json(_paymentOptions());
        }
        return _json({});
      });

      await http.runWithClient(() async {
        await tester.pumpWidget(
          const MaterialApp(home: PaymentsManagementScreen()),
        );
        await tester.pumpAndSettle();

        expect(find.text('Payments'), findsOneWidget);
        expect(find.text('Payment Ledger'), findsOneWidget);
        expect(find.text('Sales Records'), findsOneWidget);
        expect(find.text('Paid Amount'), findsOneWidget);
        expect(find.text('Outstanding Amount'), findsOneWidget);
        expect(find.text('Sales Marked Paid'), findsOneWidget);
        expect(find.text('2'), findsOneWidget);
        expect(find.text('1'), findsOneWidget);
        expect(find.textContaining('₹120'), findsOneWidget);
        expect(find.textContaining('₹180'), findsOneWidget);
        await _scrollUntilVisible(tester, find.textContaining('INV-101'));
        final firstCard = find.byKey(
          const PageStorageKey<String>('payment-101'),
        );
        final secondCard = find.byKey(
          const PageStorageKey<String>('payment-102'),
        );
        expect(firstCard, findsOneWidget);
        for (final detailLabel in [
          'Sale ID',
          'Sale Date',
          'Payment Method',
          'Sale Status',
        ]) {
          expect(find.text(detailLabel), findsNothing);
        }
        expect(
          find.descendant(of: firstCard, matching: find.text('Payment: Paid')),
          findsOneWidget,
        );
        expect(
          find.descendant(of: firstCard, matching: find.text('Sale amount')),
          findsOneWidget,
        );
        expect(
          find.descendant(
            of: firstCard,
            matching: find.text('Lead: Asha Patel · Asha Labs'),
          ),
          findsOneWidget,
        );
        expect(
          find.descendant(
            of: firstCard,
            matching: find.text('Product: Starter Product'),
          ),
          findsOneWidget,
        );
        expect(
          find.descendant(of: firstCard, matching: find.text('Paid amount')),
          findsOneWidget,
        );
        expect(
          find.descendant(of: firstCard, matching: find.text('Due amount')),
          findsOneWidget,
        );

        final firstChevron = find.descendant(
          of: firstCard,
          matching: find.byIcon(Icons.expand_more),
        );
        expect(firstChevron, findsOneWidget);
        await _scrollUntilVisible(tester, firstChevron);
        await tester.tap(firstChevron);
        await tester.pumpAndSettle();
        final firstDetails = find.byKey(const ValueKey('payment-details-101'));
        expect(firstDetails, findsOneWidget);
        expect(find.byKey(const ValueKey('payment-details-102')), findsNothing);
        for (final collapsedField in [
          'Invoice ID: INV-101',
          'Payment: Paid',
          'Sale amount',
          'Lead: Asha Patel · Asha Labs',
          'Product: Starter Product',
          'Paid amount',
          'Due amount',
        ]) {
          expect(
            find.descendant(
              of: firstDetails,
              matching: find.text(collapsedField),
            ),
            findsNothing,
          );
        }
        for (final detailLabel in [
          'Sale ID',
          'Sale Date',
          'Payment Method',
          'Sale Status',
        ]) {
          expect(
            find.descendant(of: firstDetails, matching: find.text(detailLabel)),
            findsOneWidget,
          );
        }

        await tester.scrollUntilVisible(
          find.textContaining('INV-102'),
          300,
          scrollable: find
              .byWidgetPredicate(
                (widget) =>
                    widget is Scrollable &&
                    widget.axisDirection == AxisDirection.down,
              )
              .first,
        );
        await tester.pumpAndSettle();
        expect(secondCard, findsOneWidget);
        final secondChevron = find.descendant(
          of: secondCard,
          matching: find.byIcon(Icons.expand_more),
        );
        await _scrollUntilVisible(tester, secondChevron);
        await tester.tap(secondChevron);
        await tester.pumpAndSettle();
        expect(
          find.byKey(const ValueKey('payment-details-102')),
          findsOneWidget,
        );
        await tester.scrollUntilVisible(
          find.textContaining('INV-101'),
          300,
          scrollable: find
              .byWidgetPredicate(
                (widget) =>
                    widget is Scrollable &&
                    widget.axisDirection == AxisDirection.down,
              )
              .first,
        );
        await tester.pumpAndSettle();
        final firstChevronAgain = find.descendant(
          of: firstCard,
          matching: find.byIcon(Icons.expand_more),
        );
        await _scrollUntilVisible(tester, firstChevronAgain);
        await tester.tap(firstChevronAgain);
        await tester.pumpAndSettle();
        expect(firstDetails, findsNothing);
        await tester.scrollUntilVisible(
          find.textContaining('INV-102'),
          300,
          scrollable: find
              .byWidgetPredicate(
                (widget) =>
                    widget is Scrollable &&
                    widget.axisDirection == AxisDirection.down,
              )
              .first,
        );
        await tester.pumpAndSettle();
        expect(
          find.byKey(const ValueKey('payment-details-102')),
          findsOneWidget,
        );
        expect(find.text('Add Sale'), findsNothing);
        expect(find.text('Edit'), findsNothing);
        expect(find.text('Delete'), findsNothing);
        expect(requestPaths.toSet(), {'/admin/sales', '/admin/sales/options'});
        expect(requestMethods, everyElement('GET'));
        expect(tester.takeException(), isNull);
      }, () => client);
    },
  );

  testWidgets(
    'search and combined filters apply and Clear Filters resets them',
    (tester) async {
      _usePhoneViewport(tester, const Size(390, 844));
      await CrmApi.saveToken('payments-token');
      final client = MockClient((request) async {
        if (request.url.path == '/admin/sales') {
          return _json({'sales': _sampleSales()});
        }
        if (request.url.path == '/admin/sales/options') {
          return _json(_paymentOptions());
        }
        return _json({});
      });

      await http.runWithClient(() async {
        await tester.pumpWidget(
          const MaterialApp(home: PaymentsManagementScreen()),
        );
        await tester.pumpAndSettle();

        await tester.enterText(
          find.byKey(const ValueKey('payments-search')),
          'Morgan',
        );
        await tester.pumpAndSettle();
        expect(find.text('1 records'), findsOneWidget);
        await _openPaymentFilters(tester);
        await tester.tap(find.byKey(const ValueKey('payments-filter-status')));
        await tester.pumpAndSettle();
        await tester.tap(find.text('Unpaid').last);
        await tester.pumpAndSettle();
        await tester.tap(find.byKey(const ValueKey('payments-filter-method')));
        await tester.pumpAndSettle();
        await tester.tap(find.text('Cash').last);
        await tester.pumpAndSettle();
        final tomorrow = DateTime.now().add(const Duration(days: 1));
        await _selectFilterDate(
          tester,
          key: 'payments-from-date',
          date: tomorrow,
        );
        await _selectFilterDate(
          tester,
          key: 'payments-to-date',
          date: tomorrow,
        );
        await tester.tap(find.text('Apply'));
        await tester.pumpAndSettle();

        expect(find.text('1 records'), findsOneWidget);
        await _scrollUntilVisible(tester, find.textContaining('INV-102'));
        expect(find.textContaining('INV-102'), findsOneWidget);
        expect(find.textContaining('INV-101'), findsNothing);
        expect(
          find.text('No sales match the selected search and filters.'),
          findsNothing,
        );
        expect(tester.takeException(), isNull);
        await tester.ensureVisible(find.text('Clear Filters'));
        await tester.tap(find.text('Clear Filters'));
        await tester.pumpAndSettle();
        await _scrollUntilVisible(tester, find.text('2 records'));
        expect(find.text('2 records'), findsOneWidget);
        expect(find.text('Clear Filters'), findsNothing);
      }, () => client);
    },
  );

  testWidgets('date filters select the matching calendar day', (tester) async {
    _usePhoneViewport(tester, const Size(390, 844));
    await CrmApi.saveToken('payments-token');
    final client = MockClient((request) async {
      if (request.url.path == '/admin/sales') {
        return _json({'sales': _sampleSales()});
      }
      if (request.url.path == '/admin/sales/options') {
        return _json(_paymentOptions());
      }
      return _json({});
    });

    await http.runWithClient(() async {
      await tester.pumpWidget(
        const MaterialApp(home: PaymentsManagementScreen()),
      );
      await tester.pumpAndSettle();
      await _openPaymentFilters(tester);
      final today = DateTime.now();
      await _selectFilterDate(tester, key: 'payments-from-date', date: today);
      await _selectFilterDate(tester, key: 'payments-to-date', date: today);
      await tester.tap(find.text('Apply'));
      await tester.pumpAndSettle();

      expect(find.text('1 records'), findsOneWidget);
      await _scrollUntilVisible(tester, find.textContaining('INV-101'));
      expect(find.textContaining('INV-101'), findsOneWidget);
      expect(find.textContaining('INV-102'), findsNothing);
      expect(tester.takeException(), isNull);
    }, () => client);
  });

  testWidgets('payment cards fit narrow and standard phone sizes', (
    tester,
  ) async {
    await CrmApi.saveToken('payments-token');
    final sales = _sampleSales();
    sales.first['invoice_id'] = 'INV-${'LONG-INVOICE-ID-' * 5}';
    sales.first['product_name'] =
        'A very long product name that should truncate cleanly on phones';
    final client = MockClient((request) async {
      if (request.url.path == '/admin/sales') {
        return _json({'sales': sales});
      }
      if (request.url.path == '/admin/sales/options') {
        return _json(_paymentOptions(longNames: true));
      }
      return _json({});
    });

    await http.runWithClient(() async {
      for (final size in [
        const Size(320, 568),
        const Size(360, 800),
        const Size(390, 844),
      ]) {
        tester.view.physicalSize = size;
        tester.view.devicePixelRatio = 1;
        await tester.pumpWidget(
          const MaterialApp(home: PaymentsManagementScreen()),
        );
        await tester.pumpAndSettle();
        await _scrollUntilVisible(tester, find.textContaining('LONG-INVOICE'));
        expect(find.textContaining('A very long product name'), findsOneWidget);
        expect(tester.takeException(), isNull);

        final card = find.byKey(const PageStorageKey<String>('payment-101'));
        final chevron = find.descendant(
          of: card,
          matching: find.byIcon(Icons.expand_more),
        );
        await _scrollUntilVisible(tester, chevron);
        await tester.tap(chevron);
        await tester.pumpAndSettle();
        expect(
          find.byKey(const ValueKey('payment-details-101')),
          findsOneWidget,
        );
        expect(tester.takeException(), isNull);
        await tester.pumpWidget(const SizedBox.shrink());
        await tester.pumpAndSettle();
      }
    }, () => client);
    addTearDown(tester.view.resetPhysicalSize);
    addTearDown(tester.view.resetDevicePixelRatio);
  });

  testWidgets('shows an empty state when the API returns no sales', (
    tester,
  ) async {
    await CrmApi.saveToken('payments-token');
    final client = MockClient((request) async {
      if (request.url.path == '/admin/sales') return _json({'sales': []});
      if (request.url.path == '/admin/sales/options') {
        return _json(_paymentOptions());
      }
      return _json({});
    });

    await http.runWithClient(() async {
      await tester.pumpWidget(
        const MaterialApp(home: PaymentsManagementScreen()),
      );
      await tester.pumpAndSettle();

      expect(find.text('0'), findsNWidgets(2));
      await _scrollUntilVisible(tester, find.text('No payment records yet.'));
      expect(find.text('No payment records yet.'), findsOneWidget);
      expect(tester.takeException(), isNull);
    }, () => client);
  });

  testWidgets('shows loading and retries an API error', (tester) async {
    await CrmApi.saveToken('payments-token');
    final pendingSales = Completer<http.Response>();
    var salesRequests = 0;
    final client = MockClient((request) async {
      if (request.url.path == '/admin/sales') {
        salesRequests++;
        if (salesRequests == 1) return pendingSales.future;
        return _json({'sales': _sampleSales()});
      }
      if (request.url.path == '/admin/sales/options') {
        return _json(_paymentOptions());
      }
      return _json({});
    });

    await http.runWithClient(() async {
      await tester.pumpWidget(
        const MaterialApp(home: PaymentsManagementScreen()),
      );
      await tester.pump();
      expect(find.text('Loading payment records...'), findsOneWidget);

      pendingSales.complete(
        _json({'detail': 'Sales service unavailable'}, status: 503),
      );
      await tester.pumpAndSettle();
      expect(find.text('Payment records could not be loaded.'), findsOneWidget);
      expect(find.text('Sales service unavailable'), findsOneWidget);
      expect(find.text('Retry'), findsOneWidget);

      await tester.tap(find.text('Retry'));
      await tester.pumpAndSettle();
      expect(find.text('Payment Ledger'), findsOneWidget);
      await _scrollUntilVisible(tester, find.textContaining('INV-101'));
      expect(find.textContaining('INV-101'), findsOneWidget);
      expect(salesRequests, 2);
      expect(tester.takeException(), isNull);
    }, () => client);
  });
}
