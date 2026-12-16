import 'dart:convert';

import 'package:flutter/foundation.dart';
import 'package:flutter/material.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:shared_preferences/shared_preferences.dart';

import 'package:ai_multi_channel_crm/api.dart';
import 'package:ai_multi_channel_crm/crm_screens.dart';
import 'package:ai_multi_channel_crm/module_workflows.dart';

Map<String, dynamic> _product({
  int id = 8,
  String name = 'CRM Product',
  int status = 1,
}) => {
  'product_id': id,
  'product_name': name,
  'product_code': 'P-$id',
  'product_description': 'Product description',
  'image_path': null,
  'cost_price': '45.50',
  'selling_price': '100.00',
  'tax_percentage': '8',
  'discount_percentage': '2.5',
  'status': status,
  'category_id': 7,
  'category_title': 'Vehicles',
};

http.Response _jsonResponse(Object body, [int status = 200]) => http.Response(
  jsonEncode(body),
  status,
  headers: {'content-type': 'application/json'},
);

Finder _emailRecipient(int id) =>
    find.byKey(ValueKey<String>('email-recipient-$id'));

Map<String, dynamic> _reportSale() => {
  'sale_id': 501,
  'product_name': 'Solar Panel',
  'sale_source': 'Website',
  'sale_price': '12000.00',
  'sale_discount': '500.00',
  'sale_paid': '4500.00',
  'created_at': '2026-11-18T10:00:00',
  'sale_status': 'Confirmed',
  'payment_status': 'Partially Paid',
};

Map<String, dynamic> _yearlyReport(int year) => {
  'year': year,
  'summary': {
    'sales_count': 2,
    'draft_sales': 0,
    'confirmed_sales': 1,
    'completed_sales': 1,
    'cancelled_sales': 0,
    'paid_sales': 1,
    'total_revenue': '20000.00',
    'paid_amount': '12000.00',
    'outstanding_amount': '8000.00',
  },
  'monthly_breakdown': List.generate(
    12,
    (index) => {
      'month': index + 1,
      'sales_count': index == 0 ? 2 : 0,
      'draft_sales': 0,
      'confirmed_sales': index == 0 ? 1 : 0,
      'completed_sales': index == 0 ? 1 : 0,
      'cancelled_sales': 0,
      'paid_sales': index == 0 ? 1 : 0,
      'total_revenue': index == 0 ? '20000.00' : '0',
      'paid_amount': index == 0 ? '12000.00' : '0',
      'outstanding_amount': index == 0 ? '8000.00' : '0',
    },
  ),
};

void main() {
  setUp(() {
    SharedPreferences.setMockInitialValues({});
    if (!kIsWeb) FlutterSecureStorage.setMockInitialValues({});
  });

  testWidgets('Admin More menu hides non-web WhatsApp admin modules', (
    tester,
  ) async {
    await tester.pumpWidget(
      MaterialApp(
        home: MoreScreen(
          role: 1,
          user: const {'first_name': 'Ada', 'last_name': 'Admin'},
          onSignOut: () {},
        ),
      ),
    );

    expect(find.text('WhatsApp connections'), findsNothing);
    expect(find.text('WhatsApp legacy status'), findsNothing);
    expect(find.text('WhatsApp consent campaigns'), findsNothing);
  });

  testWidgets('Email recipient search matches names and email addresses', (
    tester,
  ) async {
    await CrmApi.saveToken('email-search-token');
    final client = MockClient((request) async {
      if (request.method == 'GET' && request.url.path == '/email/leads') {
        return _jsonResponse({
          'leads': [
            {
              'lead_id': 11,
              'name': 'Jamie Chen',
              'email': 'jamie.chen@example.com',
            },
            {
              'lead_id': 12,
              'name': 'Riley Morgan',
              'email': 'riley@example.org',
            },
          ],
        });
      }
      if (request.method == 'GET' && request.url.path == '/email/status') {
        return _jsonResponse({'configured': true, 'message': 'Ready'});
      }
      if (request.method == 'GET' && request.url.path == '/email/history') {
        return _jsonResponse({'history': []});
      }
      return _jsonResponse({});
    });

    await http.runWithClient(() async {
      await tester.pumpWidget(
        const MaterialApp(home: Scaffold(body: EmailWorkspaceScreen())),
      );
      await tester.pumpAndSettle();
      final search = find.byKey(const ValueKey('email-recipient-search'));
      expect(_emailRecipient(11), findsOneWidget);
      expect(
        find.descendant(
          of: _emailRecipient(11),
          matching: find.text('Jamie Chen'),
        ),
        findsOneWidget,
      );
      expect(
        find.descendant(
          of: _emailRecipient(11),
          matching: find.text('jamie.chen@example.com'),
        ),
        findsOneWidget,
      );
      expect(_emailRecipient(12), findsOneWidget);
      expect(
        find.descendant(
          of: _emailRecipient(12),
          matching: find.text('riley@example.org'),
        ),
        findsOneWidget,
      );

      await tester.enterText(search, 'Jamie Chen');
      await tester.pumpAndSettle();
      expect(_emailRecipient(11), findsOneWidget);
      expect(_emailRecipient(12), findsNothing);

      await tester.enterText(search, 'Jam');
      await tester.pumpAndSettle();
      expect(_emailRecipient(11), findsOneWidget);
      expect(_emailRecipient(12), findsNothing);

      await tester.enterText(search, 'jamie.chen@example.com');
      await tester.pumpAndSettle();
      expect(_emailRecipient(11), findsOneWidget);
      expect(_emailRecipient(12), findsNothing);

      await tester.enterText(search, 'EXAMPLE.ORG');
      await tester.pumpAndSettle();
      expect(_emailRecipient(12), findsOneWidget);
      expect(_emailRecipient(11), findsNothing);

      await tester.enterText(search, 'JAMIE.CHEN@EXAMPLE.COM');
      await tester.pumpAndSettle();
      expect(_emailRecipient(11), findsOneWidget);
      expect(_emailRecipient(12), findsNothing);

      await tester.tap(find.byTooltip('Clear recipient search'));
      await tester.pumpAndSettle();
      expect(_emailRecipient(11), findsOneWidget);
      expect(_emailRecipient(12), findsOneWidget);
    }, () => client);
  });

  testWidgets(
    'Email recipient search shows empty state and preserves selection',
    (tester) async {
      await CrmApi.saveToken('email-selection-token');
      Map<String, dynamic>? sendPayload;
      final client = MockClient((request) async {
        if (request.method == 'GET' && request.url.path == '/email/leads') {
          return _jsonResponse({
            'leads': [
              {
                'lead_id': 11,
                'name': 'Jamie Chen',
                'email': 'jamie.chen@example.com',
              },
              {
                'lead_id': 12,
                'name': 'Riley Morgan',
                'email': 'riley@example.org',
              },
            ],
          });
        }
        if (request.method == 'GET' && request.url.path == '/email/status') {
          return _jsonResponse({'configured': true, 'message': 'Ready'});
        }
        if (request.method == 'GET' && request.url.path == '/email/history') {
          return _jsonResponse({'history': []});
        }
        if (request.method == 'POST' && request.url.path == '/email/send') {
          sendPayload = jsonDecode(request.body) as Map<String, dynamic>;
          return _jsonResponse({'sent_count': 1, 'failed_count': 0});
        }
        return _jsonResponse({});
      });

      await http.runWithClient(() async {
        await tester.pumpWidget(
          const MaterialApp(home: Scaffold(body: EmailWorkspaceScreen())),
        );
        await tester.pumpAndSettle();
        final search = find.byKey(const ValueKey('email-recipient-search'));

        await tester.enterText(search, 'Riley');
        await tester.pumpAndSettle();
        expect(find.text('Jamie Chen'), findsNothing);
        expect(find.text('Riley Morgan'), findsOneWidget);
        await tester.tap(find.byKey(const ValueKey('email-recipient-12')));
        await tester.pumpAndSettle();
        expect(find.text('Send to 1 selected lead(s)'), findsOneWidget);

        await tester.enterText(search, 'no matching recipient');
        await tester.pumpAndSettle();
        expect(find.text('No leads match your search.'), findsOneWidget);

        await tester.tap(find.byTooltip('Clear recipient search'));
        await tester.pumpAndSettle();
        expect(find.text('Jamie Chen'), findsOneWidget);
        expect(find.text('Riley Morgan'), findsOneWidget);
        expect(
          tester
              .widget<CheckboxListTile>(
                find.byKey(const ValueKey('email-recipient-12')),
              )
              .value,
          isTrue,
        );

        await tester.enterText(find.byType(TextField).first, 'Follow-up');
        await tester.enterText(
          find.byType(TextField).at(1),
          'Thank you for your time.',
        );
        await tester.ensureVisible(find.text('Send to 1 selected lead(s)'));
        await tester.tap(find.text('Send to 1 selected lead(s)'));
        await tester.pumpAndSettle();

        expect(sendPayload?['recipients'], [
          {'lead_id': 12, 'email': 'riley@example.org'},
        ]);
      }, () => client);
    },
  );

  testWidgets('Facebook product publishing sends the selected Page ID', (
    tester,
  ) async {
    await CrmApi.saveToken('test-token');
    final product = {
      'product_id': 8,
      'product_name': 'CRM product',
      'product_code': 'P-8',
      'product_description': 'Product description',
      'image_path': '/uploads/product.png',
      'selling_price': '100.00',
      'status': 1,
      'category_title': 'Vehicles',
    };
    Map<String, dynamic>? publishPayload;
    final client = MockClient((request) async {
      if (request.method == 'GET' && request.url.path == '/admin/products') {
        return http.Response(
          jsonEncode({
            'products': [product],
          }),
          200,
          headers: {'content-type': 'application/json'},
        );
      }
      if (request.method == 'GET' &&
          request.url.path == '/admin/product-categories') {
        return http.Response(
          jsonEncode({'categories': []}),
          200,
          headers: {'content-type': 'application/json'},
        );
      }
      if (request.method == 'GET' &&
          request.url.path == '/admin/settings/integrations/facebook') {
        return http.Response(
          jsonEncode({
            'accounts': [
              {
                'social_account_id': 41,
                'username': 'CRM Page',
                'external_account_id_masked': '***41',
                'account_type': 'Page',
                'status': 1,
              },
            ],
          }),
          200,
          headers: {'content-type': 'application/json'},
        );
      }
      if (request.method == 'POST' &&
          request.url.path == '/admin/products/8/publish/facebook') {
        publishPayload = jsonDecode(request.body) as Map<String, dynamic>;
        return http.Response(
          jsonEncode({'published': true, 'external_post_id': 'page_42_post_8'}),
          200,
          headers: {'content-type': 'application/json'},
        );
      }
      if (request.method == 'GET' &&
          request.url.path == '/admin/social-media-posts') {
        return http.Response(
          jsonEncode({
            'social_media_posts': [
              {
                'product_id': 8,
                'platform': 'Facebook',
                'external_post_id': 'page_42_post_8',
                'status': 1,
              },
            ],
          }),
          200,
          headers: {'content-type': 'application/json'},
        );
      }
      return http.Response('{}', 404);
    });

    await http.runWithClient(() async {
      await tester.pumpWidget(
        const MaterialApp(home: ProductManagementScreen()),
      );
      await tester.pumpAndSettle();

      await tester.tap(find.byType(ExpansionTile).first);
      await tester.pumpAndSettle();
      await tester.ensureVisible(find.byType(PopupMenuButton<String>).last);
      await tester.pumpAndSettle();
      await tester.tap(find.byTooltip('Actions for product 8'));
      await tester.pumpAndSettle();
      await tester.tap(find.text('Publish to Facebook'));
      await tester.pumpAndSettle();
      await tester.tap(find.text('CRM Page'));
      await tester.pumpAndSettle();
      await tester.tap(find.text('Publish').first);
      await tester.pumpAndSettle();
      await tester.tap(find.text('Publish').last);
      await tester.pumpAndSettle();

      expect(publishPayload, {'social_account_id': 41});
      expect(find.text('Facebook publishing'), findsOneWidget);
    }, () => client);
  });

  testWidgets('product details show every Web CRM product field', (
    tester,
  ) async {
    tester.view.physicalSize = const Size(390, 844);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.resetPhysicalSize);
    addTearDown(tester.view.resetDevicePixelRatio);
    await CrmApi.saveToken('product-details-token');
    final product = _product();
    final client = MockClient((request) async {
      if (request.method == 'GET' && request.url.path == '/admin/products') {
        return _jsonResponse({
          'products': [product],
        });
      }
      if (request.method == 'GET' &&
          request.url.path == '/admin/product-categories') {
        return _jsonResponse({'categories': []});
      }
      if (request.method == 'GET' && request.url.path == '/admin/products/8') {
        return _jsonResponse({'product': product});
      }
      return _jsonResponse({});
    });

    await http.runWithClient(() async {
      await tester.pumpWidget(
        const MaterialApp(home: ProductManagementScreen()),
      );
      await tester.pumpAndSettle();
      await tester.tap(find.byType(ExpansionTile).first);
      await tester.pumpAndSettle();
      await tester.ensureVisible(find.text('View details').first);
      await tester.pumpAndSettle();
      await tester.tap(find.text('View details').first);
      await tester.pumpAndSettle();

      for (final label in [
        'Product Image',
        'Product Name',
        'Product Code',
        'Category',
        'Description',
        'Cost Price',
        'Sale Price',
        'Tax',
        'Discount',
        'Status',
      ]) {
        expect(find.text(label), findsOneWidget);
      }
      expect(find.text('CRM Product'), findsOneWidget);
      expect(find.text('P-8'), findsOneWidget);
      expect(find.text('45.50'), findsOneWidget);
      expect(find.text('100.00'), findsOneWidget);
      expect(find.text('8%'), findsOneWidget);
      expect(find.text('2.5%'), findsOneWidget);
      expect(find.text('ACTIVE'), findsOneWidget);
    }, () => client);
  });

  testWidgets('product cards summarize details and expand independently', (
    tester,
  ) async {
    tester.view.physicalSize = const Size(320, 568);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.resetPhysicalSize);
    addTearDown(tester.view.resetDevicePixelRatio);
    await CrmApi.saveToken('product-card-token');
    final secondProduct = _product(id: 9, name: 'Another Product', status: 2)
      ..['product_description'] = 'Second product details';
    final client = MockClient((request) async {
      if (request.method == 'GET' && request.url.path == '/admin/products') {
        return _jsonResponse({
          'products': [_product(), secondProduct],
        });
      }
      if (request.method == 'GET' &&
          request.url.path == '/admin/product-categories') {
        return _jsonResponse({'categories': []});
      }
      return _jsonResponse({});
    });

    await http.runWithClient(() async {
      await tester.pumpWidget(
        const MaterialApp(home: ProductManagementScreen()),
      );
      await tester.pumpAndSettle();
      expect(find.text('CRM Product'), findsOneWidget);
      expect(find.text('100.00'), findsNWidgets(2));
      expect(find.text('Code: P-8'), findsOneWidget);
      expect(find.text('Status: ACTIVE'), findsOneWidget);
      expect(find.text('Category: Vehicles'), findsNWidgets(2));
      expect(find.text('Product description'), findsNothing);

      await tester.tap(find.byKey(const PageStorageKey<String>('product-8')));
      await tester.pumpAndSettle();
      expect(find.text('Product description'), findsOneWidget);
      expect(find.text('Product ID'), findsOneWidget);
      expect(find.text('Cost Price'), findsOneWidget);
      expect(find.text('Tax'), findsOneWidget);
      expect(find.text('Discount'), findsOneWidget);
      expect(find.text('Second product details'), findsNothing);
      final productCard = find.byKey(const ValueKey('product-card-8'));
      for (final summaryField in [
        'CRM Product',
        '100.00',
        'Code: P-8',
        'Status: ACTIVE',
        'Category: Vehicles',
      ]) {
        expect(
          find.descendant(of: productCard, matching: find.text(summaryField)),
          findsOneWidget,
        );
      }
      for (final repeatedField in [
        'Product Code',
        'Category',
        'Selling Price',
        'Status',
      ]) {
        expect(
          find.descendant(of: productCard, matching: find.text(repeatedField)),
          findsNothing,
        );
      }

      await tester.drag(find.byType(ListView).last, const Offset(0, -1000));
      await tester.pumpAndSettle();
      await tester.tap(find.byKey(const PageStorageKey<String>('product-9')));
      await tester.pumpAndSettle();
      expect(find.text('Product description'), findsOneWidget);
      expect(find.text('Second product details'), findsOneWidget);
      expect(find.text('Status: INACTIVE'), findsOneWidget);
      expect(tester.takeException(), isNull);

      tester.view.physicalSize = const Size(390, 844);
      await tester.pumpAndSettle();
      expect(tester.takeException(), isNull);
    }, () => client);
  });

  testWidgets('product Add and Edit forms expose Web fields and defaults', (
    tester,
  ) async {
    tester.view.physicalSize = const Size(390, 844);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.resetPhysicalSize);
    addTearDown(tester.view.resetDevicePixelRatio);
    await CrmApi.saveToken('product-form-token');
    final product = _product(status: 2);
    final client = MockClient((request) async {
      if (request.method == 'GET' && request.url.path == '/admin/products') {
        return _jsonResponse({
          'products': [product],
        });
      }
      if (request.method == 'GET' &&
          request.url.path == '/admin/product-categories') {
        return _jsonResponse({
          'categories': [
            {'category_id': 7, 'title': 'Vehicles'},
          ],
        });
      }
      if (request.method == 'GET' && request.url.path == '/admin/products/8') {
        return _jsonResponse({'product': product});
      }
      return _jsonResponse({});
    });

    await http.runWithClient(() async {
      await tester.pumpWidget(
        const MaterialApp(home: ProductManagementScreen()),
      );
      await tester.pumpAndSettle();
      await tester.tap(find.text('Add product'));
      await tester.pump(const Duration(milliseconds: 500));

      for (final label in [
        'Product Name',
        'Product Code',
        'Product Description',
        'Cost Price',
        'Selling Price',
        'Tax Percentage',
        'Discount Percentage',
        'Category *',
        'Status',
        'Product Image *',
      ]) {
        expect(
          find.descendant(
            of: find.byType(AlertDialog),
            matching: find.text(label),
          ),
          findsOneWidget,
        );
      }
      expect(
        find.descendant(
          of: find.byType(AlertDialog),
          matching: find.text('Choose Product Image'),
        ),
        findsOneWidget,
      );
      final addStatus = tester.widgetList<DropdownButtonFormField<int>>(
        find.descendant(
          of: find.byType(AlertDialog),
          matching: find.byType(DropdownButtonFormField<int>),
        ),
      );
      expect(addStatus.last.initialValue, 1);
      final addButton = find.widgetWithText(FilledButton, 'Add Product');
      tester.widget<FilledButton>(addButton).onPressed!();
      await tester.pump();
      expect(find.text('Product Name is required.'), findsOneWidget);
      expect(find.text('Category is required.'), findsOneWidget);
      await tester.tap(find.text('Cancel'));
      await tester.pump(const Duration(milliseconds: 500));

      await tester.tap(find.byType(ExpansionTile).first);
      await tester.pumpAndSettle();
      await tester.ensureVisible(find.byType(PopupMenuButton<String>).last);
      await tester.pumpAndSettle();
      await tester.tap(find.byTooltip('Actions for product 8'));
      await tester.pumpAndSettle();
      await tester.tap(find.text('Edit'));
      await tester.pump(const Duration(milliseconds: 500));

      expect(
        tester
            .widget<TextFormField>(
              find.byKey(const ValueKey('product-field-product-name')),
            )
            .controller
            ?.text,
        'CRM Product',
      );
      expect(
        find.descendant(
          of: find.byType(AlertDialog),
          matching: find.text('Replace Product Image'),
        ),
        findsOneWidget,
      );
      final editStatus = tester.widgetList<DropdownButtonFormField<int>>(
        find.descendant(
          of: find.byType(AlertDialog),
          matching: find.byType(DropdownButtonFormField<int>),
        ),
      );
      expect(editStatus.last.initialValue, 2);
      await tester.tap(find.text('Cancel'));
      await tester.pump(const Duration(milliseconds: 500));
    }, () => client);
  });

  testWidgets('product deletion confirms then refreshes the catalog', (
    tester,
  ) async {
    await CrmApi.saveToken('product-delete-token');
    final products = <Map<String, dynamic>>[_product()];
    var deleteRequested = false;
    final client = MockClient((request) async {
      if (request.method == 'GET' && request.url.path == '/admin/products') {
        return _jsonResponse({'products': products});
      }
      if (request.method == 'GET' &&
          request.url.path == '/admin/product-categories') {
        return _jsonResponse({'categories': []});
      }
      if (request.method == 'DELETE' &&
          request.url.path == '/admin/products/8') {
        deleteRequested = true;
        products.clear();
        return _jsonResponse({'product_id': 8});
      }
      return _jsonResponse({});
    });

    await http.runWithClient(() async {
      await tester.pumpWidget(
        const MaterialApp(home: ProductManagementScreen()),
      );
      await tester.pumpAndSettle();
      await tester.tap(find.byType(ExpansionTile).first);
      await tester.pumpAndSettle();
      await tester.ensureVisible(find.byType(PopupMenuButton<String>).last);
      await tester.pumpAndSettle();
      await tester.tap(find.byTooltip('Actions for product 8'));
      await tester.pumpAndSettle();
      await tester.tap(find.text('Delete'));
      await tester.pumpAndSettle();
      expect(find.text('Delete product?'), findsOneWidget);
      await tester.tap(find.widgetWithText(FilledButton, 'Delete'));
      await tester.pump(const Duration(milliseconds: 500));
      await tester.pumpAndSettle();

      expect(deleteRequested, isTrue);
      expect(products, isEmpty);
      expect(find.text('No products'), findsOneWidget);
    }, () => client);
  });

  test('product writes keep the backend multipart contract', () async {
    await CrmApi.saveToken('product-multipart-token');
    String? method;
    String? path;
    String? contentType;
    String? body;
    final client = MockClient((request) async {
      method = request.method;
      path = request.url.path;
      contentType = request.headers['content-type'];
      body = utf8.decode(request.bodyBytes, allowMalformed: true);
      return _jsonResponse({'product': _product()});
    });

    await http.runWithClient(() async {
      await CrmApi.multipart(
        '/admin/products',
        fields: const {
          'product_name': 'CRM Product',
          'product_code': 'P-8',
          'product_description': 'Product description',
          'cost_price': '45.50',
          'selling_price': '100.00',
          'tax_percentage': '8',
          'discount_percentage': '2.5',
          'category_id': '7',
          'status': '1',
        },
        fileField: 'image',
        fileName: 'product.png',
        fileBytes: const [0x89, 0x50, 0x4e, 0x47],
      );
    }, () => client);

    expect(method, 'POST');
    expect(path, '/admin/products');
    expect(contentType, startsWith('multipart/form-data; boundary='));
    for (final field in [
      'product_name',
      'product_code',
      'product_description',
      'cost_price',
      'selling_price',
      'tax_percentage',
      'discount_percentage',
      'category_id',
      'status',
      'image',
    ]) {
      expect(body, contains(field));
    }
  });

  testWidgets('product load errors are shown and retry reloads the list', (
    tester,
  ) async {
    await CrmApi.saveToken('product-error-token');
    var productRequests = 0;
    final client = MockClient((request) async {
      if (request.method == 'GET' && request.url.path == '/admin/products') {
        productRequests++;
        if (productRequests == 1) {
          return _jsonResponse({
            'detail': 'Product catalog temporarily unavailable.',
          }, 503);
        }
        return _jsonResponse({'products': []});
      }
      if (request.method == 'GET' &&
          request.url.path == '/admin/product-categories') {
        return _jsonResponse({'categories': []});
      }
      return _jsonResponse({});
    });

    await http.runWithClient(() async {
      await tester.pumpWidget(
        const MaterialApp(home: ProductManagementScreen()),
      );
      await tester.pumpAndSettle();
      expect(
        find.text('Product catalog temporarily unavailable.'),
        findsOneWidget,
      );
      await tester.tap(find.text('Retry'));
      await tester.pumpAndSettle();
      expect(productRequests, 2);
      expect(find.text('No products'), findsOneWidget);
    }, () => client);
  });

  testWidgets('editing inactive staff preserves its status', (tester) async {
    await CrmApi.saveToken('staff-token');
    final inactivePerson = <String, dynamic>{
      'user_id': 9,
      'first_name': 'Sam',
      'last_name': 'Sales',
      'email': 'sam@example.com',
      'phone': null,
      'status': 2,
    };
    Map<String, dynamic>? updatePayload;
    final client = MockClient((request) async {
      if (request.method == 'GET' &&
          request.url.path == '/admin/sales-persons') {
        return http.Response(
          jsonEncode({
            'sales_persons': [inactivePerson],
            'current_page': 1,
            'page_size': 50,
            'total_count': 1,
            'total_pages': 1,
            'has_next': false,
            'has_previous': false,
          }),
          200,
          headers: {'content-type': 'application/json'},
        );
      }
      if (request.method == 'GET' &&
          request.url.path == '/admin/sales-persons/9') {
        return http.Response(
          jsonEncode({'sales_person': inactivePerson}),
          200,
          headers: {'content-type': 'application/json'},
        );
      }
      if (request.method == 'PATCH' &&
          request.url.path == '/admin/sales-persons/9') {
        updatePayload = jsonDecode(request.body) as Map<String, dynamic>;
        inactivePerson['first_name'] = updatePayload!['first_name'];
        return http.Response(
          jsonEncode({'sales_person': inactivePerson}),
          200,
          headers: {'content-type': 'application/json'},
        );
      }
      return http.Response('{}', 404);
    });

    await http.runWithClient(() async {
      await tester.pumpWidget(
        const MaterialApp(home: StaffManagementScreen(businessManagers: false)),
      );
      await tester.pumpAndSettle();
      await tester.tap(find.byType(PopupMenuButton<String>).first);
      await tester.pumpAndSettle();
      await tester.tap(find.text('Edit'));
      await tester.pumpAndSettle();

      final statusField = tester.widget<DropdownButtonFormField<int>>(
        find.byType(DropdownButtonFormField<int>),
      );
      expect(statusField.initialValue, 2);
      expect(
        tester
            .widget<TextFormField>(
              find.byKey(const ValueKey('staff-first-name')),
            )
            .controller
            ?.text,
        'Sam',
      );
      await tester.enterText(
        find.byKey(const ValueKey('staff-first-name')),
        'Sam Updated',
      );
      await tester.tap(find.text('Save Changes'));
      await tester.pumpAndSettle();
      expect(updatePayload!['first_name'], 'Sam Updated');
      expect(updatePayload!['status'], 2);
      expect(find.text('Sam Updated Sales'), findsOneWidget);
    }, () => client);
  });

  testWidgets('follow-up edits update details and completion through the API', (
    tester,
  ) async {
    await CrmApi.saveToken('test-token');
    final followupPayload = {
      'follow_id': 21,
      'title': 'Call customer',
      'scheduled_at': '2030-05-10T10:00:00Z',
      'status': 'Pending',
      'completed': false,
      'points_to_discuss': 'Test drive',
      'summary_of_discussion': 'Initial note',
    };
    Map<String, dynamic>? updatePayload;
    final client = MockClient((request) async {
      if (request.method == 'GET' &&
          request.url.path == '/admin/leads/7/details') {
        return http.Response(
          jsonEncode({
            'lead': {'lead_id': 7, 'name': 'Pat Lead', 'ai_lead_score': null},
            'followups': [followupPayload],
          }),
          200,
          headers: {'content-type': 'application/json'},
        );
      }
      if (request.method == 'GET' &&
          request.url.path == '/admin/lead-options') {
        return http.Response(
          jsonEncode({
            'market_sources': [
              {'market_source_id': 4, 'name': 'Website'},
            ],
            'priorities': [
              {'priority_id': 2, 'name': 'High'},
            ],
            'sales_persons': [],
          }),
          200,
          headers: {'content-type': 'application/json'},
        );
      }
      if (request.method == 'PATCH' &&
          request.url.path == '/admin/leads/7/follow-ups/21') {
        updatePayload = jsonDecode(request.body) as Map<String, dynamic>;
        return http.Response(
          jsonEncode({'follow_up': followupPayload}),
          200,
          headers: {'content-type': 'application/json'},
        );
      }
      return http.Response('{}', 404);
    });

    await http.runWithClient(() async {
      await tester.pumpWidget(
        const MaterialApp(
          home: LeadDetailScreen(leadId: 7, role: 1, title: 'Pat Lead'),
        ),
      );
      await tester.pumpAndSettle();
      await tester.tap(find.text('Follow-ups').first);
      await tester.pumpAndSettle();
      await tester.tap(find.byTooltip('Edit follow-up'));
      await tester.pumpAndSettle();
      final dialog = find.byType(AlertDialog).last;
      final completed = find.descendant(
        of: dialog,
        matching: find.byType(CheckboxListTile),
      );
      await tester.ensureVisible(completed);
      await tester.tap(completed);
      final fields = find.descendant(
        of: dialog,
        matching: find.byType(TextFormField),
      );
      await tester.enterText(fields.at(2), 'Updated summary');
      await tester.tap(find.text('Save Changes'));
      await tester.pumpAndSettle();

      expect(updatePayload, isNotNull);
      expect(updatePayload!['title'], 'Call customer');
      expect(updatePayload!['points_to_discuss'], 'Test drive');
      expect(updatePayload!['summary_of_discussion'], 'Updated summary');
      expect(updatePayload!['completed'], isTrue);
    }, () => client);
  });

  testWidgets('WhatsApp free text is disabled without verified inbound', (
    tester,
  ) async {
    await CrmApi.saveToken('test-token');
    final client = MockClient((request) async {
      if (request.method == 'GET' &&
          request.url.path ==
              '/staff/sales-person/leads/5/whatsapp-conversations') {
        return http.Response(
          jsonEncode({
            'conversations': [
              {'connection_id': 3},
            ],
          }),
          200,
          headers: {'content-type': 'application/json'},
        );
      }
      if (request.method == 'GET' &&
          request.url.path == '/staff/sales-person/leads/5/messages') {
        return http.Response(
          jsonEncode({'messages': []}),
          200,
          headers: {'content-type': 'application/json'},
        );
      }
      if (request.method == 'GET' &&
          request.url.path == '/staff/sales-person/leads/5/message-window') {
        return http.Response(
          jsonEncode({
            'service_window_open': true,
            'has_verified_inbound': false,
            'globally_opted_out': false,
          }),
          200,
          headers: {'content-type': 'application/json'},
        );
      }
      if (request.method == 'GET' &&
          request.url.path == '/whatsapp-consent/leads/5/eligible-campaigns') {
        return http.Response(
          jsonEncode({'campaigns': []}),
          200,
          headers: {'content-type': 'application/json'},
        );
      }
      return http.Response('{}', 404);
    });

    await http.runWithClient(() async {
      await tester.pumpWidget(
        const MaterialApp(
          home: WhatsAppLeadScreen(leadId: 5, leadName: 'Pat Lead'),
        ),
      );
      await tester.pumpAndSettle();

      final composer = tester.widget<TextField>(find.byType(TextField));
      expect(composer.enabled, isFalse);
      expect(find.text('Verified inbound message required'), findsOneWidget);
    }, () => client);
  });

  testWidgets('Sales Person lead filters and pagination use API parameters', (
    tester,
  ) async {
    await CrmApi.saveToken('test-token');
    final leadQueries = <Map<String, String>>[];
    final client = MockClient((request) async {
      if (request.method == 'GET' &&
          request.url.path == '/staff/sales-person/lead-options') {
        return http.Response(
          jsonEncode({
            'market_sources': [
              {'market_source_id': 4, 'name': 'Website'},
            ],
            'priorities': [
              {'priority_id': 2, 'name': 'High'},
            ],
          }),
          200,
          headers: {'content-type': 'application/json'},
        );
      }
      if (request.method == 'GET' &&
          request.url.path == '/staff/sales-person/leads') {
        leadQueries.add(request.url.queryParameters);
        final page = int.parse(request.url.queryParameters['page'] ?? '1');
        return http.Response(
          jsonEncode({
            'leads': [],
            'current_page': page,
            'page_size': 50,
            'total_count': 51,
            'total_pages': 2,
            'has_next': page == 1,
            'has_previous': page > 1,
          }),
          200,
          headers: {'content-type': 'application/json'},
        );
      }
      return http.Response('{}', 404);
    });

    await http.runWithClient(() async {
      await tester.pumpWidget(
        const MaterialApp(home: Scaffold(body: LeadsScreen(role: 3))),
      );
      await tester.pumpAndSettle();
      expect(find.text('51 matching leads'), findsOneWidget);
      await tester.tap(find.text('Filters'));
      await tester.pumpAndSettle();
      await tester.tap(find.byType(DropdownButtonFormField<String>).first);
      await tester.pumpAndSettle();
      await tester.tap(find.text('Website').last);
      await tester.pumpAndSettle();

      expect(leadQueries.last['market_source_id'], '4');
      await tester.enterText(find.byType(TextField).first, 'lead@example.com');
      await tester.pumpAndSettle();
      expect(leadQueries.last['search'], 'lead@example.com');
      expect(leadQueries.last['market_source_id'], '4');
      expect(find.text('51 matching leads'), findsOneWidget);

      await tester.drag(find.byType(ListView), const Offset(0, -900));
      await tester.pumpAndSettle();
      final nextPage = find.byTooltip('Next page');
      await tester.ensureVisible(nextPage);
      await tester.tap(nextPage);
      await tester.pumpAndSettle();
      expect(leadQueries.last['page'], '2');
      expect(leadQueries.last['market_source_id'], '4');
      expect(leadQueries.last['search'], 'lead@example.com');
    }, () => client);
  });

  testWidgets('Company Reports show every monthly field in expandable cards', (
    tester,
  ) async {
    tester.view.physicalSize = const Size(390, 844);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.resetPhysicalSize);
    addTearDown(tester.view.resetDevicePixelRatio);
    await CrmApi.saveToken('company-report-monthly-token');
    final monthlyQueries = <Map<String, String>>[];
    final client = MockClient((request) async {
      if (request.method == 'GET' &&
          request.url.path == '/admin/company-reports/monthly-sales') {
        monthlyQueries.add(request.url.queryParameters);
        return _jsonResponse({
          'sales': [_reportSale()],
        });
      }
      return _jsonResponse({});
    });

    await http.runWithClient(() async {
      await tester.pumpWidget(
        const MaterialApp(
          home: Scaffold(
            body: CrmModuleWorkflow(
              path: '/admin/company-reports/monthly-sales',
              role: 1,
              user: {},
            ),
          ),
        ),
      );
      await tester.pumpAndSettle();

      expect(find.text('Product: Solar Panel'), findsOneWidget);
      expect(find.text('Sale ID: 501 · Payment: ₹4,500.00'), findsOneWidget);
      expect(find.text('Sale Source'), findsNothing);
      expect(find.text('Partially Paid'), findsNothing);
      expect(monthlyQueries.single['month'], isNotEmpty);
      expect(monthlyQueries.single['year'], isNotEmpty);

      await tester.tap(find.byType(ExpansionTile).first);
      await tester.pumpAndSettle();
      for (final field in [
        'Sale ID',
        'Product',
        'Sale Source',
        'Sale Price',
        'Discount',
        'Payment',
        'Sale Date & Time',
        'Sale Status',
        'Payment Status',
      ]) {
        expect(find.text(field), findsOneWidget);
      }
      expect(find.text('Website'), findsOneWidget);
      expect(find.text('Confirmed'), findsOneWidget);
      expect(find.text('Partially Paid'), findsOneWidget);
    }, () => client);
  });

  testWidgets(
    'Company Reports search breakdown by month name and abbreviation',
    (tester) async {
      tester.view.physicalSize = const Size(390, 844);
      tester.view.devicePixelRatio = 1;
      addTearDown(tester.view.resetPhysicalSize);
      addTearDown(tester.view.resetDevicePixelRatio);
      await CrmApi.saveToken('company-report-yearly-token');
      final yearlyQueries = <Map<String, String>>[];
      final client = MockClient((request) async {
        if (request.method == 'GET' &&
            request.url.path == '/admin/company-reports/monthly-sales') {
          return _jsonResponse({
            'sales': [_reportSale()],
          });
        }
        if (request.method == 'GET' &&
            request.url.path == '/admin/company-reports/yearly-sales') {
          yearlyQueries.add(request.url.queryParameters);
          final year = int.parse(request.url.queryParameters['year']!);
          return _jsonResponse(_yearlyReport(year));
        }
        return _jsonResponse({});
      });

      await http.runWithClient(() async {
        await tester.pumpWidget(
          const MaterialApp(
            home: Scaffold(
              body: CrmModuleWorkflow(
                path: '/admin/company-reports/monthly-sales',
                role: 1,
                user: {},
              ),
            ),
          ),
        );
        await tester.pumpAndSettle();
        await tester.tap(find.text('Yearly'));
        await tester.pumpAndSettle();

        final currentIstYear = DateTime.now()
            .toUtc()
            .add(const Duration(hours: 5, minutes: 30))
            .year;
        final selectedYear = currentIstYear - 1;
        await tester.tap(find.byType(DropdownButtonFormField<int>));
        await tester.pumpAndSettle();
        await tester.tap(find.text('$selectedYear').last);
        await tester.pumpAndSettle();
        await tester.tap(find.text('Search'));
        await tester.pumpAndSettle();

        expect(yearlyQueries.last['year'], '$selectedYear');
        expect(find.text('Total Revenue'), findsOneWidget);
        expect(find.text('₹20,000.00'), findsOneWidget);
        expect(find.text('Completed Sales'), findsOneWidget);
        expect(find.text('₹12,000.00'), findsOneWidget);

        final monthSearch = find.byKey(
          const ValueKey('company-reports-month-search'),
        );
        await tester.ensureVisible(monthSearch);
        await tester.pumpAndSettle();
        await tester.enterText(monthSearch, 'January');
        await tester.pumpAndSettle();
        final januaryCard = find.byKey(
          const PageStorageKey('company-report-month-1'),
        );
        final februaryCard = find.byKey(
          const PageStorageKey('company-report-month-2'),
        );
        expect(januaryCard, findsOneWidget);
        expect(
          find.descendant(of: januaryCard, matching: find.text('January')),
          findsOneWidget,
        );
        expect(februaryCard, findsNothing);
        expect(find.text('No matching month found'), findsNothing);

        await tester.enterText(monthSearch, 'Feb');
        await tester.pumpAndSettle();
        expect(februaryCard, findsOneWidget);
        expect(
          find.descendant(of: februaryCard, matching: find.text('February')),
          findsOneWidget,
        );
        expect(januaryCard, findsNothing);

        await tester.tap(find.byTooltip('Clear month search'));
        await tester.pumpAndSettle();
        for (var monthNumber = 1; monthNumber <= 12; monthNumber++) {
          expect(
            find.byKey(PageStorageKey('company-report-month-$monthNumber')),
            findsOneWidget,
          );
        }

        await tester.enterText(monthSearch, 'NotAMonth');
        await tester.pumpAndSettle();
        expect(find.text('No matching month found'), findsOneWidget);
        expect(januaryCard, findsNothing);
        await tester.tap(find.byTooltip('Clear month search'));
        await tester.pumpAndSettle();

        await tester.ensureVisible(januaryCard);
        await tester.pumpAndSettle();
        await tester.tap(januaryCard);
        await tester.pumpAndSettle();
        expect(
          find.descendant(
            of: januaryCard,
            matching: find.text('Outstanding Amount'),
          ),
          findsOneWidget,
        );
      }, () => client);
    },
  );

  testWidgets('Company Reports show API errors, retry, and empty states', (
    tester,
  ) async {
    await CrmApi.saveToken('company-report-error-token');
    var reportRequests = 0;
    final client = MockClient((request) async {
      if (request.method == 'GET' &&
          request.url.path == '/admin/company-reports/monthly-sales') {
        reportRequests++;
        if (reportRequests == 1) {
          return _jsonResponse({
            'detail': 'Report temporarily unavailable.',
          }, 503);
        }
        return _jsonResponse({'sales': []});
      }
      return _jsonResponse({});
    });

    await http.runWithClient(() async {
      await tester.pumpWidget(
        const MaterialApp(home: Scaffold(body: CompanyReportsScreen())),
      );
      await tester.pumpAndSettle();
      expect(find.text('Report temporarily unavailable.'), findsOneWidget);

      await tester.tap(find.text('Retry'));
      await tester.pumpAndSettle();
      expect(reportRequests, 2);
      expect(find.textContaining('No sales for '), findsOneWidget);
    }, () => client);
  });
}
