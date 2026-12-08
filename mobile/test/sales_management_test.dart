import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:shared_preferences/shared_preferences.dart';

import 'package:ai_multi_channel_crm/api.dart';
import 'package:ai_multi_channel_crm/module_workflows.dart';

http.Response _json(Map<String, dynamic> body, {int status = 200}) =>
    http.Response(
      jsonEncode(body),
      status,
      headers: {'content-type': 'application/json'},
    );

Map<String, dynamic> _sale({
  int id = 101,
  int leadId = 7,
  int productId = 3,
  String invoice = 'INV-101',
  String product = 'Starter Product',
  String saleStatus = '1',
  String paymentStatus = '2',
  String paymentMethod = 'UPI',
  String amount = '125.00',
}) => {
  'sale_id': id,
  'product_id': '$productId',
  'product_name': product,
  'cost_price': '80.00',
  'lead_id': '$leadId',
  'invoice_id': invoice,
  'sale_price': amount,
  'sale_paid': '25.00',
  'sale_due': '100.00',
  'sale_tax': '5.00',
  'sale_discount': '0.00',
  'sale_status': saleStatus,
  'payment_status': paymentStatus,
  'payment_method': paymentMethod,
  'description': 'Sale notes',
  'created_at': '2025-01-02T03:04:00Z',
  'created_by': 'Admin User',
  'timestamp_metadata': {'created_at': 'utc-v1'},
};

Map<String, dynamic> _options({
  List<Map<String, dynamic>>? leads,
  List<Map<String, dynamic>>? products,
}) => {
  'products':
      products ??
      [
        {'id': 3, 'label': 'Starter Product'},
      ],
  'leads':
      leads ??
      [
        {'id': 7, 'name': 'Asha Patel', 'company': 'Asha Labs'},
        {'id': 8, 'name': 'Morgan Lee', 'company': 'Morgan Co'},
      ],
  'sale_statuses': [
    {'id': 1, 'label': 'Draft'},
    {'id': 2, 'label': 'Confirmed'},
    {'id': 3, 'label': 'Completed'},
    {'id': 4, 'label': 'Cancelled'},
  ],
  'payment_statuses': [
    {'id': 1, 'label': 'Paid'},
    {'id': 2, 'label': 'Unpaid'},
    {'id': 3, 'label': 'Partially Paid'},
  ],
};

const _pipeline = {
  'total_leads': 12,
  'draft_sales': 2,
  'confirmed_sales': 3,
  'completed_sales': 5,
  'cancelled_sales': 1,
};

void _usePhoneViewport(
  WidgetTester tester, {
  Size size = const Size(390, 844),
}) {
  tester.view.physicalSize = size;
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.resetPhysicalSize);
  addTearDown(tester.view.resetDevicePixelRatio);
}

void main() {
  setUp(() {
    SharedPreferences.setMockInitialValues({});
    FlutterSecureStorage.setMockInitialValues({});
  });

  testWidgets(
    'Sales list searches, filters, resets, refreshes and removes locally',
    (tester) async {
      _usePhoneViewport(tester);
      await CrmApi.saveToken('sales-token');
      final sales = [
        _sale(),
        _sale(
          id: 102,
          leadId: 8,
          invoice: 'INV-102',
          product: 'Growth Product',
          saleStatus: '2',
          paymentStatus: '1',
          paymentMethod: 'Cash',
          amount: '300.00',
        ),
      ];
      var salesLoads = 0;
      var deleteRequests = 0;
      final client = MockClient((request) async {
        if (request.method == 'GET' && request.url.path == '/admin/sales') {
          salesLoads++;
          return _json({'sales': sales});
        }
        if (request.method == 'GET' &&
            request.url.path == '/admin/sales/options') {
          return _json(_options());
        }
        if (request.method == 'GET' &&
            request.url.path == '/admin/sales/pipeline') {
          return _json(_pipeline);
        }
        if (request.method == 'DELETE') deleteRequests++;
        return _json({});
      });

      await http.runWithClient(() async {
        await tester.pumpWidget(
          const MaterialApp(home: SalesManagementScreen()),
        );
        await tester.pumpAndSettle();

        expect(find.text('Total Leads'), findsOneWidget);
        expect(find.text('Invoice ID: INV-101'), findsOneWidget);
        expect(find.text('Invoice ID: INV-102'), findsOneWidget);
        expect(find.text('Lead: Asha Patel'), findsOneWidget);
        expect(find.text('Invoice ID: INV-101'), findsOneWidget);
        expect(find.text('Product: Starter Product'), findsOneWidget);
        expect(find.text('Payment: Unpaid'), findsOneWidget);
        expect(find.text('Paid amount'), findsNothing);
        expect(find.text('Due amount'), findsNothing);
        expect(find.text('Sale date'), findsNothing);
        expect(find.text('Payment method'), findsNothing);
        expect(find.text('Description'), findsNothing);
        expect(find.text('125.00'), findsOneWidget);

        await tester.enterText(
          find.byKey(const ValueKey('sales-search')),
          'INV-102',
        );
        await tester.pumpAndSettle();
        expect(find.text('Invoice ID: INV-102'), findsOneWidget);
        expect(find.text('Invoice ID: INV-101'), findsNothing);

        await tester.enterText(
          find.byKey(const ValueKey('sales-search')),
          'Growth Product',
        );
        await tester.pumpAndSettle();
        expect(find.text('Invoice ID: INV-102'), findsOneWidget);
        expect(find.text('Invoice ID: INV-101'), findsNothing);

        await tester.enterText(find.byKey(const ValueKey('sales-search')), '');
        await tester.pumpAndSettle();

        Future<void> applyFilter(String key, String option) async {
          await tester.tap(find.byTooltip('Filter sales'));
          await tester.pumpAndSettle();
          await tester.tap(find.byKey(ValueKey(key)));
          await tester.pumpAndSettle();
          await tester.tap(find.text(option).last);
          await tester.pumpAndSettle();
          await tester.tap(find.text('Apply'));
          await tester.pumpAndSettle();
        }

        await applyFilter('sale-filter-status', 'Confirmed');
        expect(find.text('Invoice ID: INV-102'), findsOneWidget);
        expect(find.text('Invoice ID: INV-101'), findsNothing);
        await tester.tap(find.text('Clear Filters'));
        await tester.pumpAndSettle();

        await applyFilter('sale-filter-payment-status', 'Paid');
        expect(find.text('Invoice ID: INV-102'), findsOneWidget);
        expect(find.text('Invoice ID: INV-101'), findsNothing);
        await tester.tap(find.text('Clear Filters'));
        await tester.pumpAndSettle();

        await applyFilter('sale-filter-payment-method', 'Cash');
        expect(find.text('Invoice ID: INV-102'), findsOneWidget);
        expect(find.text('Invoice ID: INV-101'), findsNothing);
        await tester.tap(find.text('Clear Filters'));
        await tester.pumpAndSettle();

        await tester.tap(find.byTooltip('Filter sales'));
        await tester.pumpAndSettle();
        await tester.tap(find.byKey(const ValueKey('sale-filter-status')));
        await tester.pumpAndSettle();
        await tester.tap(find.text('Draft').last);
        await tester.pumpAndSettle();
        await tester.tap(
          find.byKey(const ValueKey('sale-filter-payment-status')),
        );
        await tester.pumpAndSettle();
        await tester.tap(find.text('Unpaid').last);
        await tester.pumpAndSettle();
        await tester.tap(
          find.byKey(const ValueKey('sale-filter-payment-method')),
        );
        await tester.pumpAndSettle();
        await tester.tap(find.text('UPI').last);
        await tester.pumpAndSettle();
        await tester.tap(find.text('Apply'));
        await tester.pumpAndSettle();
        expect(find.text('Invoice ID: INV-101'), findsOneWidget);
        expect(find.text('Invoice ID: INV-102'), findsNothing);

        await tester.tap(find.text('Clear Filters'));
        await tester.pumpAndSettle();
        expect(find.text('Invoice ID: INV-101'), findsOneWidget);
        expect(find.text('Invoice ID: INV-102'), findsOneWidget);

        await tester.drag(find.byType(ListView).last, const Offset(0, 500));
        await tester.pump(const Duration(milliseconds: 600));
        await tester.pumpAndSettle();
        expect(salesLoads, greaterThan(1));

        await tester.tap(find.byKey(const PageStorageKey<String>('sale-101')));
        await tester.pumpAndSettle();
        expect(find.text('Payment method'), findsOneWidget);
        expect(find.text('Discount'), findsOneWidget);
        expect(find.text('Cost price'), findsOneWidget);
        expect(find.text('Tax'), findsOneWidget);
        expect(find.text('Sale status'), findsOneWidget);
        expect(find.text('Lead ID'), findsOneWidget);
        expect(find.text('Product ID'), findsOneWidget);
        expect(find.text('Created by'), findsOneWidget);
        expect(find.text('Description'), findsOneWidget);
        expect(find.text('Sale notes'), findsOneWidget);
        expect(find.text('Admin User'), findsOneWidget);
        expect(find.text('UPI'), findsOneWidget);
        final saleCard = find.byKey(const PageStorageKey<String>('sale-101'));
        for (final summaryField in [
          'Invoice ID: INV-101',
          'Sale amount',
          '125.00',
          'Lead: Asha Patel',
          'Product: Starter Product',
          'Payment: Unpaid',
        ]) {
          expect(
            find.descendant(of: saleCard, matching: find.text(summaryField)),
            findsOneWidget,
          );
        }
        expect(
          find.descendant(of: saleCard, matching: find.text('Payment status')),
          findsNothing,
        );
        await tester.ensureVisible(find.byType(PopupMenuButton<String>).last);
        await tester.pumpAndSettle();
        await tester.tap(find.byTooltip('Actions for sale 101'));
        await tester.pumpAndSettle();
        await tester.tap(find.text('Delete'));
        await tester.pumpAndSettle();
        await tester.tap(find.text('Remove'));
        await tester.pumpAndSettle();
        expect(find.text('Invoice ID: INV-101'), findsNothing);
        expect(find.text('Sale removed from this view.'), findsOneWidget);
        expect(deleteRequests, 0);
      }, () => client);
    },
  );

  testWidgets('Sales list, form, and Lead picker fit a small mobile viewport', (
    tester,
  ) async {
    _usePhoneViewport(tester, size: const Size(320, 568));
    await CrmApi.saveToken('sales-token');
    final client = MockClient((request) async {
      if (request.method == 'GET' && request.url.path == '/admin/sales') {
        return _json({
          'sales': [_sale()],
        });
      }
      if (request.method == 'GET' &&
          request.url.path == '/admin/sales/options') {
        return _json(_options());
      }
      if (request.method == 'GET' &&
          request.url.path == '/admin/sales/pipeline') {
        return _json(_pipeline);
      }
      if (request.method == 'GET' && request.url.path == '/admin/leads') {
        return _json({
          'leads': [
            {'lead_id': 7, 'name': 'Asha Patel', 'company': 'Asha Labs'},
          ],
          'has_next': false,
        });
      }
      return _json({});
    });

    await http.runWithClient(() async {
      await tester.pumpWidget(const MaterialApp(home: SalesManagementScreen()));
      await tester.pumpAndSettle();
      expect(tester.takeException(), isNull);

      await tester.tap(find.text('Add Sale'));
      await tester.pumpAndSettle();
      await tester.tap(find.byKey(const ValueKey('sale-form-lead')));
      await tester.pumpAndSettle();
      await tester.enterText(
        find.byKey(const ValueKey('sale-lead-search')),
        'Asha',
      );
      await tester.pump(const Duration(milliseconds: 350));
      await tester.pumpAndSettle();
      expect(find.byKey(const ValueKey('sale-lead-option-7')), findsOneWidget);
      expect(tester.takeException(), isNull);
      await tester.tap(find.byKey(const ValueKey('sale-lead-option-7')));
      await tester.pumpAndSettle();

      for (final key in [
        'sale-form-lead',
        'sale-form-product',
        'sale-form-sale-price',
        'sale-form-date-time',
        'sale-form-paid',
        'sale-form-due',
        'sale-form-tax',
        'sale-form-discount',
        'sale-form-sale-status',
        'sale-form-payment-status',
        'sale-form-payment-method',
        'sale-form-description',
      ]) {
        final field = find.byKey(ValueKey(key));
        await tester.scrollUntilVisible(
          field,
          100,
          scrollable: find.byType(Scrollable).first,
        );
        expect(field, findsOneWidget);
      }
      expect(tester.takeException(), isNull);
    }, () => client);
  });

  testWidgets('Add Sale searches leads by name and submits the selected Lead ID', (
    tester,
  ) async {
    _usePhoneViewport(tester);
    await CrmApi.saveToken('sales-token');
    final sales = <Map<String, dynamic>>[];
    final leadQueries = <String>[];
    final leadPages = <int>[];
    Map<String, dynamic>? submitted;
    var createCount = 0;
    final client = MockClient((request) async {
      if (request.method == 'GET' && request.url.path == '/admin/sales') {
        return _json({'sales': sales});
      }
      if (request.method == 'GET' &&
          request.url.path == '/admin/sales/options') {
        return _json(
          _options(
            leads: [
              {'id': 7, 'name': 'Asha Patel', 'company': 'Asha Labs'},
              {'id': 8, 'name': 'Morgan Lee', 'company': 'Morgan Co'},
            ],
            products: [
              {'id': 3, 'label': 'Starter Product'},
              {'id': 4, 'label': 'Growth Product'},
            ],
          ),
        );
      }
      if (request.method == 'GET' &&
          request.url.path == '/admin/sales/pipeline') {
        return _json(_pipeline);
      }
      if (request.method == 'GET' && request.url.path == '/admin/leads') {
        final query = request.url.queryParameters['search'] ?? '';
        leadQueries.add(query);
        leadPages.add(int.parse(request.url.queryParameters['page'] ?? '1'));
        if (query == 'Missing') return _json({'leads': [], 'has_next': false});
        if (query == 'Error' &&
            leadQueries.where((item) => item == query).length == 1) {
          return _json({'detail': 'Lead search is unavailable'}, status: 503);
        }
        if (query == 'Asha' && request.url.queryParameters['page'] == '1') {
          return _json({
            'leads': [
              {
                'lead_id': 8,
                'name': 'Morgan Lee',
                'company': 'Asha Labs',
                'email': 'asha@example.com',
                'phone': '555-0102',
              },
            ],
            'has_next': true,
          });
        }
        final records = query == 'Error'
            ? [
                {
                  'lead_id': 9,
                  'name': 'Error Candidate',
                  'company': 'Error Co',
                },
              ]
            : [
                {
                  'lead_id': 7,
                  'name': 'Asha Patel',
                  'company': 'Asha Labs',
                  'email': 'asha@example.com',
                  'phone': '555-0101',
                },
              ];
        return _json({'leads': records, 'has_next': false});
      }
      if (request.method == 'POST' && request.url.path == '/admin/sales') {
        createCount++;
        submitted = jsonDecode(request.body) as Map<String, dynamic>;
        if (createCount == 1) {
          return _json({
            'detail':
                'Select valid lead, product, sale status, and payment status values.',
          }, status: 422);
        }
        final created = _sale(
          id: 303,
          leadId: submitted!['lead_id'] as int,
          productId: submitted!['product_id'] as int,
          product: submitted!['product_id'] == 4
              ? 'Growth Product'
              : 'Starter Product',
          invoice: 'INV-303',
          amount: submitted!['sale_price'] as String,
        );
        sales.add(created);
        return _json({
          'sale_id': 303,
          'invoice_id': 'INV-303',
          'created_at': submitted!['created_at'],
        }, status: 201);
      }
      return _json({});
    });

    await http.runWithClient(() async {
      await tester.pumpWidget(const MaterialApp(home: SalesManagementScreen()));
      await tester.pumpAndSettle();
      await tester.tap(find.text('Add Sale'));
      await tester.pumpAndSettle();

      await tester.tap(find.byKey(const ValueKey('sale-form-submit')));
      await tester.pumpAndSettle();
      expect(find.text('Select a lead.'), findsOneWidget);
      expect(find.text('Select Product.'), findsOneWidget);
      expect(find.text('Sale Price is required.'), findsOneWidget);

      await tester.tap(find.byKey(const ValueKey('sale-form-lead')));
      await tester.pumpAndSettle();
      await tester.enterText(
        find.byKey(const ValueKey('sale-lead-search')),
        'Missing',
      );
      await tester.pump(const Duration(milliseconds: 350));
      await tester.pumpAndSettle();
      expect(find.text('No leads match that name.'), findsOneWidget);

      await tester.enterText(
        find.byKey(const ValueKey('sale-lead-search')),
        'Error',
      );
      await tester.pump(const Duration(milliseconds: 350));
      await tester.pumpAndSettle();
      expect(find.text('Lead search is unavailable'), findsOneWidget);
      await tester.tap(find.text('Retry'));
      await tester.pumpAndSettle();
      expect(find.byKey(const ValueKey('sale-lead-option-9')), findsOneWidget);

      await tester.enterText(
        find.byKey(const ValueKey('sale-lead-search')),
        'Asha',
      );
      await tester.pump(const Duration(milliseconds: 350));
      await tester.pumpAndSettle();
      expect(find.byKey(const ValueKey('sale-lead-option-7')), findsOneWidget);
      expect(find.byKey(const ValueKey('sale-lead-option-8')), findsNothing);
      await tester.tap(find.byKey(const ValueKey('sale-lead-option-7')));
      await tester.pumpAndSettle();
      expect(find.text('Asha Labs'), findsOneWidget);

      await tester.tap(find.byKey(const ValueKey('sale-form-product')));
      await tester.pumpAndSettle();
      await tester.enterText(
        find.byKey(const ValueKey('sale-product-search')),
        'unknown',
      );
      await tester.pumpAndSettle();
      expect(find.text('No products match that name.'), findsOneWidget);
      await tester.enterText(
        find.byKey(const ValueKey('sale-product-search')),
        'growth',
      );
      await tester.pumpAndSettle();
      expect(
        find.byKey(const ValueKey('sale-product-option-4')),
        findsOneWidget,
      );
      expect(find.byKey(const ValueKey('sale-product-option-3')), findsNothing);
      await tester.tap(find.byKey(const ValueKey('sale-product-option-4')));
      await tester.pumpAndSettle();
      expect(find.text('Growth Product'), findsOneWidget);
      final price = find.byKey(const ValueKey('sale-form-sale-price'));
      await tester.ensureVisible(price);
      await tester.enterText(price, '-1');
      await tester.tap(find.byKey(const ValueKey('sale-form-submit')));
      await tester.pumpAndSettle();
      expect(find.text('Enter a valid amount of 0 or more.'), findsOneWidget);

      await tester.enterText(price, '125.00');
      await tester.tap(find.byKey(const ValueKey('sale-form-payment-method')));
      await tester.pumpAndSettle();
      await tester.tap(find.text('UPI').last);
      await tester.pumpAndSettle();
      await tester.tap(find.byKey(const ValueKey('sale-form-submit')));
      await tester.pumpAndSettle();
      expect(
        find.text(
          'Select valid lead, product, sale status, and payment status values.',
        ),
        findsOneWidget,
      );
      await tester.tap(find.byKey(const ValueKey('sale-form-submit')));
      await tester.pumpAndSettle();

      expect(submitted!['lead_id'], 7);
      expect(submitted!['product_id'], 4);
      expect(submitted!['sale_status'], 1);
      expect(submitted!['payment_status'], 1);
      expect(submitted!['sale_price'], '125.00');
      expect(submitted!['payment_method'], 'UPI');
      expect(submitted!['created_at'], isA<String>());
      expect(leadQueries, contains('Asha'));
      expect(leadPages, contains(2));
      await tester.scrollUntilVisible(
        find.text('Invoice ID: INV-303'),
        300,
        scrollable: find.byType(Scrollable).first,
      );
      expect(find.text('Invoice ID: INV-303'), findsOneWidget);
    }, () => client);
  });

  testWidgets(
    'Edit Sale searches products, preserves its date and refreshes payment data',
    (tester) async {
      _usePhoneViewport(tester);
      await CrmApi.saveToken('sales-token');
      final sale = _sale();
      Map<String, dynamic>? updatePayload;
      final client = MockClient((request) async {
        if (request.method == 'GET' && request.url.path == '/admin/sales') {
          return _json({
            'sales': [sale],
          });
        }
        if (request.method == 'GET' &&
            request.url.path == '/admin/sales/options') {
          return _json(_options());
        }
        if (request.method == 'GET' &&
            request.url.path == '/admin/sales/pipeline') {
          return _json(_pipeline);
        }
        if (request.method == 'PATCH' &&
            request.url.path == '/admin/sales/101') {
          updatePayload = jsonDecode(request.body) as Map<String, dynamic>;
          sale.addAll(updatePayload!);
          return _json({'sale_id': 101});
        }
        return _json({});
      });

      await http.runWithClient(() async {
        await tester.pumpWidget(
          const MaterialApp(home: SalesManagementScreen()),
        );
        await tester.pumpAndSettle();
        await tester.tap(find.byKey(const PageStorageKey<String>('sale-101')));
        await tester.pumpAndSettle();
        await tester.ensureVisible(find.byType(PopupMenuButton<String>).last);
        await tester.pumpAndSettle();
        await tester.tap(find.byTooltip('Actions for sale 101'));
        await tester.pumpAndSettle();
        await tester.tap(find.text('Edit sale'));
        await tester.pumpAndSettle();
        expect(
          tester
              .widget<TextFormField>(
                find.byKey(const ValueKey('sale-form-sale-price')),
              )
              .controller!
              .text,
          '125.00',
        );
        expect(
          tester
              .widget<TextFormField>(
                find.byKey(const ValueKey('sale-form-date-time')),
              )
              .controller!
              .text,
          isNotEmpty,
        );
        await tester.tap(find.byKey(const ValueKey('sale-form-product')));
        await tester.pumpAndSettle();
        await tester.enterText(
          find.byKey(const ValueKey('sale-product-search')),
          'Starter',
        );
        await tester.pumpAndSettle();
        expect(
          find.byKey(const ValueKey('sale-product-option-3')),
          findsOneWidget,
        );
        await tester.tap(find.byKey(const ValueKey('sale-product-option-3')));
        await tester.pumpAndSettle();
        expect(find.text('Starter Product'), findsOneWidget);
        await tester.enterText(
          find.byKey(const ValueKey('sale-form-sale-price')),
          '250.00',
        );
        await tester.tap(find.byKey(const ValueKey('sale-form-submit')));
        await tester.pumpAndSettle();
        expect(updatePayload!['sale_price'], '250.00');
        expect(updatePayload!.containsKey('created_at'), isFalse);
        await tester.scrollUntilVisible(
          find.text('Invoice ID: INV-101'),
          300,
          scrollable: find.byType(Scrollable).first,
        );
        expect(find.text('250.00'), findsOneWidget);
        expect(find.text('Payment: Unpaid'), findsOneWidget);
      }, () => client);
    },
  );

  testWidgets('Sales errors are retryable and pipeline errors stay isolated', (
    tester,
  ) async {
    _usePhoneViewport(tester);
    await CrmApi.saveToken('sales-token');
    var salesLoads = 0;
    final client = MockClient((request) async {
      if (request.method == 'GET' && request.url.path == '/admin/sales') {
        salesLoads++;
        if (salesLoads == 1) {
          return _json({
            'detail': 'Sales are temporarily unavailable',
          }, status: 503);
        }
        return _json({
          'sales': [_sale()],
        });
      }
      if (request.method == 'GET' &&
          request.url.path == '/admin/sales/options') {
        return _json(_options());
      }
      if (request.method == 'GET' &&
          request.url.path == '/admin/sales/pipeline') {
        return _json({'detail': 'Pipeline unavailable'}, status: 503);
      }
      return _json({});
    });

    await http.runWithClient(() async {
      await tester.pumpWidget(const MaterialApp(home: SalesManagementScreen()));
      await tester.pumpAndSettle();
      expect(find.text('Sales are temporarily unavailable'), findsOneWidget);
      await tester.tap(find.text('Retry'));
      await tester.pumpAndSettle();
      expect(find.text('Invoice ID: INV-101'), findsOneWidget);
      expect(find.text('Sales pipeline unavailable'), findsOneWidget);
    }, () => client);
  });

  testWidgets('sale cards expand independently and fit phone widths', (
    tester,
  ) async {
    _usePhoneViewport(tester, size: const Size(320, 568));
    await CrmApi.saveToken('sales-card-token');
    final sales = [
      _sale(
        invoice: 'INV-101-EXTRA-LONG-INVOICE-IDENTIFIER',
        product:
            'An exceptionally long product name that should truncate cleanly',
        amount: '98765432109876543210.00',
      ),
      _sale(
        id: 102,
        leadId: 8,
        invoice: 'INV-102',
        product: 'Growth Product',
        paymentMethod: 'Cash',
        amount: '300.00',
      )..['description'] = 'Second sale notes',
    ];
    final client = MockClient((request) async {
      if (request.method == 'GET' && request.url.path == '/admin/sales') {
        return _json({'sales': sales});
      }
      if (request.method == 'GET' &&
          request.url.path == '/admin/sales/options') {
        return _json(
          _options(
            leads: [
              {
                'id': 7,
                'name':
                    'An exceptionally long customer name that should wrap safely',
                'company': 'Asha Labs',
              },
              {'id': 8, 'name': 'Morgan Lee', 'company': 'Morgan Co'},
            ],
          ),
        );
      }
      if (request.method == 'GET' &&
          request.url.path == '/admin/sales/pipeline') {
        return _json(_pipeline);
      }
      return _json({});
    });

    await http.runWithClient(() async {
      final sizes = [
        const Size(320, 568),
        const Size(360, 800),
        const Size(390, 844),
      ];
      for (final size in sizes) {
        tester.view.physicalSize = size;
        await tester.pumpWidget(
          MaterialApp(
            key: ValueKey('sales-layout-${size.width}'),
            home: const SalesManagementScreen(),
          ),
        );
        await tester.pumpAndSettle();

        expect(find.byKey(const ValueKey('sales-search')), findsOneWidget);
        expect(
          find.text('Invoice ID: INV-101-EXTRA-LONG-INVOICE-IDENTIFIER'),
          findsOneWidget,
        );
        expect(find.text('Payment: Unpaid'), findsNWidgets(2));
        expect(find.text('Sale amount'), findsNWidgets(2));
        expect(
          find.textContaining('Lead: An exceptionally long customer'),
          findsOneWidget,
        );
        expect(
          find.textContaining('Product: An exceptionally long product'),
          findsOneWidget,
        );
        expect(find.text('Paid amount'), findsNothing);
        expect(find.text('Due amount'), findsNothing);
        expect(find.text('Sale date'), findsNothing);
        expect(find.text('Payment method'), findsNothing);
        expect(find.text('Tax'), findsNothing);
        expect(find.text('Discount'), findsNothing);
        expect(find.text('Description'), findsNothing);
        expect(tester.takeException(), isNull);

        await tester.tap(find.byIcon(Icons.expand_more).first);
        await tester.pumpAndSettle();
        for (final field in [
          'Paid amount',
          'Due amount',
          'Sale date',
          'Payment method',
          'Tax',
          'Discount',
          'Sale status',
          'Description',
          'Sale ID',
          'Lead ID',
          'Product ID',
          'Created by',
        ]) {
          expect(find.text(field), findsOneWidget);
        }
        final saleCard = find.byKey(const PageStorageKey<String>('sale-101'));
        for (final summaryField in [
          'Invoice ID: INV-101-EXTRA-LONG-INVOICE-IDENTIFIER',
          'Sale amount',
          'Lead: An exceptionally long customer name that should wrap safely',
          'Product: An exceptionally long product name that should truncate cleanly',
          'Payment: Unpaid',
        ]) {
          expect(
            find.descendant(of: saleCard, matching: find.text(summaryField)),
            findsOneWidget,
          );
        }
        expect(
          find.descendant(of: saleCard, matching: find.text('Payment status')),
          findsNothing,
        );
        expect(find.text('Sale notes'), findsOneWidget);
        expect(find.text('Second sale notes'), findsNothing);
        expect(tester.takeException(), isNull);

        await tester.tap(find.byIcon(Icons.expand_more).first);
        await tester.pumpAndSettle();
        expect(find.text('Paid amount'), findsNothing);
        expect(find.text('Description'), findsNothing);
        expect(tester.takeException(), isNull);
      }

      tester.view.physicalSize = const Size(320, 568);
      sales.first['invoice_id'] = 'INV-101';
      sales.first['product_name'] = 'Starter Product';
      sales.first['sale_price'] = '125.00';
      await tester.pumpWidget(
        const MaterialApp(
          key: ValueKey('sales-independent-cards'),
          home: SalesManagementScreen(),
        ),
      );
      await tester.pumpAndSettle();
      await tester.tap(find.byKey(const PageStorageKey<String>('sale-101')));
      await tester.pumpAndSettle();
      await tester.scrollUntilVisible(
        find.byKey(const PageStorageKey<String>('sale-102')),
        150,
        scrollable: find.byType(Scrollable).first,
      );
      await tester.ensureVisible(
        find.byKey(const PageStorageKey<String>('sale-102')),
      );
      await tester.pumpAndSettle();
      expect(find.text('Second sale notes'), findsNothing);
      await tester.tap(find.byKey(const PageStorageKey<String>('sale-102')));
      await tester.pumpAndSettle();
      expect(find.text('Second sale notes'), findsOneWidget);
      await tester.drag(find.byType(Scrollable).first, const Offset(0, 1000));
      await tester.pumpAndSettle();
      expect(find.text('Sale notes'), findsOneWidget);
      expect(tester.takeException(), isNull);
    }, () => client);
  });
}
