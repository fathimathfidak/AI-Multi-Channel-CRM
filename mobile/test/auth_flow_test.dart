import 'dart:convert';

import 'package:flutter/foundation.dart';
import 'package:flutter/material.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:shared_preferences/shared_preferences.dart';

import 'package:ai_multi_channel_crm/api.dart';
import 'package:ai_multi_channel_crm/main.dart';
import 'package:ai_multi_channel_crm/module_workflows.dart';

const _adminUser = <String, dynamic>{
  'user_id': 74,
  'first_name': 'Ada',
  'last_name': 'Admin',
  'email': 'ada@example.com',
  'phone': null,
  'user_type_id': 1,
  'status': 1,
};

const _adminDashboardResponse = <String, dynamic>{
  'period': {
    'mode': 'month',
    'year': 2026,
    'month': 12,
    'start_date': '2026-12-01T00:00:00',
    'end_date': '2027-01-01T00:00:00',
  },
  'summary': {
    'total_leads': 0,
    'total_sales': 0,
    'total_revenue': 0.0,
    'outstanding_amount': 0.0,
    'paid_amount': 0.0,
    'total_sales_persons': 0,
    'total_business_managers': 0,
    'total_products': 0,
  },
  'sales_pipeline': {
    'total_leads': 0,
    'draft_sales': 0,
    'confirmed_sales': 0,
    'completed_sales': 0,
    'cancelled_sales': 0,
  },
  'hot_lead': {'name': null, 'completed_sales_count': 0},
  'sales_trend': [],
  'leads_by_source': [],
  'lead_conversion': {
    'total_leads': 0,
    'assigned_leads': 0,
    'converted_leads': 0,
    'conversion_rate': 0.0,
  },
  'sales_by_product': [],
  'payment_status': [],
  'recent_sales': [],
  'recent_leads': [],
};

void main() {
  setUp(() {
    SharedPreferences.setMockInitialValues({});
    if (!kIsWeb) FlutterSecureStorage.setMockInitialValues({});
  });

  test(
    'Admin login stores token, parses role, and loads Admin profile',
    () async {
      await CrmApi.clearToken();
      final requestPaths = <String>[];
      final client = MockClient((request) async {
        requestPaths.add(request.url.path);
        if (request.url.path == '/auth/login') {
          expect(request.method, 'POST');
          expect(jsonDecode(request.body), {
            'email': _adminUser['email'],
            'password': 'secret',
          });
          return http.Response(
            jsonEncode({
              'access_token': 'admin-jwt',
              'token_type': 'bearer',
              'user': _adminUser,
            }),
            200,
            headers: {'content-type': 'application/json'},
          );
        }
        if (request.url.path == '/admin/me') {
          expect(request.headers['authorization'], 'Bearer admin-jwt');
          return http.Response(
            jsonEncode({'user': _adminUser}),
            200,
            headers: {'content-type': 'application/json'},
          );
        }
        return http.Response('{}', 404);
      });

      await http.runWithClient(() async {
        final user = await CrmApi.login(' ada@example.com ', 'secret');
        expect(user, _adminUser);
        expect(await CrmApi.role(), 1);

        await CrmApi.restoreToken();
        expect(await CrmApi.currentUser(), _adminUser);
        await CrmApi.clearToken();
        expect(await CrmApi.role(), -1);
      }, () => client);

      expect(requestPaths, ['/auth/login', '/admin/me']);
    },
  );

  testWidgets('successful Admin login transitions to the Admin CRM home', (
    tester,
  ) async {
    await CrmApi.clearToken();
    final requestPaths = <String>[];
    final client = MockClient((request) async {
      requestPaths.add(request.url.path);
      if (request.url.path == '/auth/login') {
        return http.Response(
          jsonEncode({
            'access_token': 'admin-jwt',
            'token_type': 'bearer',
            'user': _adminUser,
          }),
          200,
          headers: {'content-type': 'application/json'},
        );
      }
      if (request.url.path == '/admin/dashboard') {
        return http.Response(
          jsonEncode(_adminDashboardResponse),
          200,
          headers: {'content-type': 'application/json'},
        );
      }
      return http.Response(
        jsonEncode({'summary': {}}),
        200,
        headers: {'content-type': 'application/json'},
      );
    });

    await http.runWithClient(() async {
      await tester.pumpWidget(const CrmMobileApp());
      await tester.pumpAndSettle();

      await tester.enterText(
        find.byType(TextFormField).at(0),
        'ada@example.com',
      );
      await tester.enterText(find.byType(TextFormField).at(1), 'secret');
      await tester.tap(find.text('Sign in'));
      await tester.pumpAndSettle();

      expect(
        find.text('The server could not be reached. Try again.'),
        findsNothing,
        reason: 'Requests made: $requestPaths',
      );
      expect(find.text('Welcome back'), findsNothing);
      expect(find.textContaining('Good '), findsOneWidget);
      expect(requestPaths, contains('/admin/dashboard'));
      expect(requestPaths, isNot(contains('/admin/me')));
      expect(find.byType(NavigationDestination), findsNWidgets(3));
      expect(find.text('More'), findsNothing);
      expect(find.text('Leads'), findsOneWidget);
      expect(find.text('Tasks'), findsOneWidget);
      expect(find.text('Do It Later'), findsOneWidget);
      await tester.tap(find.text('Do It Later'));
      await tester.pumpAndSettle();

      final leadsDestination = find.descendant(
        of: find.byType(NavigationBar),
        matching: find.text('Leads'),
      );
      await tester.tap(leadsDestination);
      await tester.pumpAndSettle();
      expect(find.text('Do It Later'), findsOneWidget);
      await tester.tap(find.text('Do It Later'));
      await tester.pumpAndSettle();
      await tester.tap(
        find.descendant(
          of: find.byType(NavigationBar),
          matching: find.text('Home'),
        ),
      );
      await tester.pumpAndSettle();
      await tester.tap(leadsDestination);
      await tester.pumpAndSettle();
      expect(find.text('Do It Later'), findsOneWidget);
      await tester.tap(find.text('Do It Later'));
      await tester.pumpAndSettle();

      await tester.tap(find.byTooltip('Open navigation menu'));
      await tester.pumpAndSettle();
      expect(find.text('Administrator'), findsOneWidget);
      final drawer = find.byType(Drawer);
      expect(
        find.descendant(of: drawer, matching: find.text('DASHBOARD')),
        findsOneWidget,
      );
      expect(
        find.descendant(
          of: drawer,
          matching: find.text('Recording access test'),
        ),
        findsNothing,
      );
      expect(
        find.descendant(of: drawer, matching: find.text('Dashboard')),
        findsNothing,
      );
      expect(find.text('ADMINISTRATION'), findsOneWidget);
      expect(find.text('Sales Persons'), findsOneWidget);
      expect(find.text('SALES & COMMERCE'), findsOneWidget);
      final sidebarList = find.descendant(
        of: find.byType(Drawer),
        matching: find.byType(ListView),
      );
      await tester.drag(sidebarList, const Offset(0, -500));
      await tester.pumpAndSettle();
      expect(find.text('MARKETING & COMMUNICATION'), findsOneWidget);
      expect(find.text('BUSINESS TOOLS'), findsOneWidget);
      expect(find.text('Admin Profile'), findsOneWidget);
      expect(find.text('Sign Out'), findsOneWidget);
      expect(
        tester.getCenter(find.text('Admin Profile')).dy,
        lessThan(tester.getCenter(find.text('Sign Out')).dy),
      );
      final drawerBottom = tester.getRect(find.byType(Drawer)).bottom;
      expect(
        tester.getRect(find.text('Sign Out')).bottom,
        greaterThan(drawerBottom - 80),
      );
      await tester.drag(sidebarList, const Offset(0, 700));
      await tester.pumpAndSettle();
      await tester.tap(find.text('Sales Persons'));
      await tester.pumpAndSettle();
      expect(requestPaths, contains('/admin/sales-persons'));

      await tester.tap(find.byTooltip('Open navigation menu'));
      await tester.pumpAndSettle();
      final selectedSalesPersons = tester.widget<ListTile>(
        find
            .ancestor(
              of: find.text('Sales Persons').last,
              matching: find.byType(ListTile),
            )
            .first,
      );
      expect(selectedSalesPersons.selected, isTrue);
      await tester.tap(find.byKey(const ValueKey('sidebar-dashboard-entry')));
      await tester.pumpAndSettle();
      expect(
        tester.widget<NavigationBar>(find.byType(NavigationBar)).selectedIndex,
        0,
      );
      expect(find.textContaining('Good '), findsOneWidget);

      await tester.tap(
        find.descendant(
          of: find.byType(NavigationBar),
          matching: find.text('Leads'),
        ),
      );
      await tester.pumpAndSettle();
      expect(
        tester.widget<NavigationBar>(find.byType(NavigationBar)).selectedIndex,
        1,
      );
      expect(find.text('Do It Later'), findsOneWidget);
      await tester.tap(find.text('Do It Later'));
      await tester.pumpAndSettle();
      await tester.tap(find.text('Tasks').last);
      await tester.pumpAndSettle();
      expect(
        tester.widget<NavigationBar>(find.byType(NavigationBar)).selectedIndex,
        2,
      );

      await tester.tap(find.text('Home').last);
      await tester.pumpAndSettle();
      expect(
        tester.widget<NavigationBar>(find.byType(NavigationBar)).selectedIndex,
        0,
      );
    }, () => client);
  });

  testWidgets('Admin sidebar opens every existing CRM module', (tester) async {
    await CrmApi.saveToken('admin-jwt');
    final requestPaths = <String>[];
    final client = MockClient((request) async {
      requestPaths.add(request.url.path);
      if (request.url.path == '/admin/sales') {
        return http.Response(
          jsonEncode({'sales': []}),
          200,
          headers: {'content-type': 'application/json'},
        );
      }
      if (request.url.path == '/admin/sales/options') {
        return http.Response(
          jsonEncode({
            'products': [],
            'leads': [],
            'sale_statuses': [],
            'payment_statuses': [],
          }),
          200,
          headers: {'content-type': 'application/json'},
        );
      }
      return http.Response(
        jsonEncode({'configured': false}),
        200,
        headers: {'content-type': 'application/json'},
      );
    });

    const sidebarRoutes = <String, String>{
      'Sales Persons': '/admin/sales-persons',
      'Business Managers': '/admin/business-managers',
      'Sales': '/admin/sales',
      'Products': '/admin/products',
      'Payments': '/admin/payments',
      'Company Reports': '/admin/company-reports/monthly-sales',
      'Email': '/email/status',
      'Social Media Posts': '/admin/social-media-posts',
      'Facebook Integration': '/admin/settings/integrations/facebook',
      'Instagram Integration': '/admin/settings/integrations/instagram',
      'Google Business Reviews': '/api/google/mobile/reviews',
      'Admin Profile': '/admin/settings/profile',
    };

    await http.runWithClient(() async {
      tester.view.physicalSize = const Size(320, 1100);
      tester.view.devicePixelRatio = 1;
      addTearDown(() {
        tester.view.resetPhysicalSize();
        tester.view.resetDevicePixelRatio();
      });

      await tester.pumpWidget(
        const MaterialApp(home: CrmHome(user: _adminUser, role: 1)),
      );
      await tester.pumpAndSettle();

      for (final entry in sidebarRoutes.entries) {
        await tester.tap(find.byTooltip('Open navigation menu'));
        await tester.pumpAndSettle();
        final sidebarList = find.descendant(
          of: find.byType(Drawer),
          matching: find.byType(ListView),
        );
        final item = entry.key == 'Admin Profile'
            ? find.descendant(
                of: find.byType(Drawer),
                matching: find.text(entry.key),
              )
            : find.descendant(of: sidebarList, matching: find.text(entry.key));
        expect(
          item,
          findsOneWidget,
          reason: 'Missing ${entry.key} sidebar item',
        );
        await tester.ensureVisible(item);
        final requestStart = requestPaths.length;
        await tester.tap(item);
        await tester.pumpAndSettle();

        final moduleRequestPaths = requestPaths.skip(requestStart).toList();
        final expectedRequestPath = entry.key == 'Payments'
            ? '/admin/sales'
            : entry.value;
        expect(
          moduleRequestPaths,
          contains(expectedRequestPath),
          reason: '${entry.key} did not open its existing API-backed screen',
        );
        if (entry.key == 'Sales') {
          expect(find.byType(SalesManagementScreen), findsOneWidget);
          expect(find.byType(PaymentsManagementScreen), findsNothing);
        } else if (entry.key == 'Payments') {
          expect(entry.value, '/admin/payments');
          expect(find.byType(PaymentsManagementScreen), findsOneWidget);
          expect(find.byType(SalesManagementScreen), findsNothing);
          expect(moduleRequestPaths, contains('/admin/sales/options'));
        }
        expect(tester.takeException(), isNull);
      }
    }, () => client);
  });

  for (final role in [2, 3]) {
    test('login continues to parse staff role $role', () async {
      await CrmApi.clearToken();
      final staffUser = {..._adminUser, 'user_type_id': role};
      String? requestedPath;
      final client = MockClient((request) async {
        requestedPath = request.url.path;
        if (request.url.path == '/auth/login') {
          return http.Response(
            jsonEncode({
              'access_token': 'staff-jwt',
              'token_type': 'bearer',
              'user': staffUser,
            }),
            200,
            headers: {'content-type': 'application/json'},
          );
        }
        return http.Response(
          jsonEncode({'user': staffUser}),
          200,
          headers: {'content-type': 'application/json'},
        );
      });

      await http.runWithClient(() async {
        expect(await CrmApi.login('staff@example.com', 'secret'), staffUser);
        expect(await CrmApi.role(), role);
        await CrmApi.currentUser();
      }, () => client);

      expect(
        requestedPath,
        role == 2 ? '/staff/business-manager/me' : '/staff/sales-person/me',
      );
    });
  }

  test('login preserves backend authentication errors', () async {
    final client = MockClient(
      (_) async => http.Response(
        jsonEncode({'detail': 'Invalid email or password'}),
        401,
        headers: {'content-type': 'application/json'},
      ),
    );

    await expectLater(
      http.runWithClient(
        () => CrmApi.login('ada@example.com', 'wrong'),
        () => client,
      ),
      throwsA(
        isA<ApiException>()
            .having(
              (error) => error.kind,
              'kind',
              ApiFailureType.authentication,
            )
            .having(
              (error) => error.message,
              'message',
              'Invalid email or password',
            ),
      ),
    );
  });

  test('login reports network failures separately from response failures', () {
    final client = MockClient(
      (_) async => throw http.ClientException('connection refused'),
    );

    return expectLater(
      http.runWithClient(
        () => CrmApi.login('ada@example.com', 'secret'),
        () => client,
      ),
      throwsA(
        isA<ApiException>()
            .having((error) => error.kind, 'kind', ApiFailureType.network)
            .having(
              (error) => error.message,
              'message',
              contains('Could not connect'),
            ),
      ),
    );
  });

  test('login reports malformed backend JSON shape as a response error', () {
    final client = MockClient((_) async => http.Response('[]', 200));

    return expectLater(
      http.runWithClient(
        () => CrmApi.login('ada@example.com', 'secret'),
        () => client,
      ),
      throwsA(
        isA<ApiException>()
            .having((error) => error.kind, 'kind', ApiFailureType.response)
            .having(
              (error) => error.message,
              'message',
              contains('unexpected login response'),
            ),
      ),
    );
  });
}
