import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:shared_preferences/shared_preferences.dart';

import 'package:ai_multi_channel_crm/api.dart';
import 'package:ai_multi_channel_crm/module_workflows.dart';

Map<String, dynamic> _page(
  String key,
  List<Map<String, dynamic>> records, {
  int page = 1,
  int? totalCount,
  bool? hasNext,
}) {
  final count = totalCount ?? records.length;
  final totalPages = (count + 49) ~/ 50;
  return {
    key: records,
    'current_page': page,
    'page_size': 50,
    'total_count': count,
    'total_pages': totalPages,
    'has_next': hasNext ?? page < totalPages,
    'has_previous': page > 1,
  };
}

http.Response _json(Map<String, dynamic> body, {int status = 200}) =>
    http.Response(
      jsonEncode(body),
      status,
      headers: {'content-type': 'application/json'},
    );

void _usePhoneViewport(WidgetTester tester) {
  tester.view.physicalSize = const Size(390, 844);
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.resetPhysicalSize);
  addTearDown(tester.view.resetDevicePixelRatio);
}

const _salesPerson = <String, dynamic>{
  'user_id': 22,
  'first_name': 'Jamie',
  'last_name': 'Smith',
  'email': 'jamie.smith@example.com',
  'phone': '+1 (555) 000-0022',
  'status': 1,
};

const _businessManager = <String, dynamic>{
  'user_id': 42,
  'first_name': 'Taylor',
  'last_name': 'Manager',
  'email': 'taylor.manager@example.com',
  'phone': '+1 (555) 000-0042',
  'status': 1,
};

void main() {
  setUp(() {
    SharedPreferences.setMockInitialValues({});
    FlutterSecureStorage.setMockInitialValues({});
  });

  testWidgets(
    'Sales Persons search covers web fields, combines status, clears, and paginates',
    (tester) async {
      _usePhoneViewport(tester);
      await CrmApi.saveToken('staff-token');
      final queries = <Map<String, String>>[];
      final firstPage = List<Map<String, dynamic>>.generate(
        50,
        (index) => {
          ..._salesPerson,
          'user_id': 2000 + index,
          'first_name': 'Person$index',
          'email': 'person$index@example.com',
          'phone': '+1 (700) 000-${index.toString().padLeft(4, '0')}',
        },
      );
      firstPage[0] = _salesPerson;
      final secondPage = [
        {
          ..._salesPerson,
          'user_id': 31,
          'first_name': 'Taylor',
          'last_name': 'Agent',
          'email': 'taylor.agent@example.com',
          'phone': '+1 (700) 000-0031',
        },
      ];
      final client = MockClient((request) async {
        final query = request.url.queryParameters;
        queries.add(query);
        final search = query['search'];
        final pageNumber = int.parse(query['page'] ?? '1');
        if (search != null && search.isNotEmpty) {
          return _json(
            _page('sales_persons', [
              {
                ..._salesPerson,
                'status': query['status'] == 'inactive' ? 2 : 1,
              },
            ]),
          );
        }
        return _json(
          _page(
            'sales_persons',
            pageNumber == 1 ? firstPage : secondPage,
            page: pageNumber,
            totalCount: 51,
            hasNext: pageNumber == 1,
          ),
        );
      });

      await http.runWithClient(() async {
        await tester.pumpWidget(
          const MaterialApp(
            home: StaffManagementScreen(businessManagers: false),
          ),
        );
        await tester.pumpAndSettle();

        final search = find.byType(TextField).first;
        for (final term in [
          'Jamie',
          'Smith',
          'Jamie Smith',
          'jamie.smith@example.com',
          '555',
          '31',
        ]) {
          await tester.enterText(search, term);
          await tester.pump(const Duration(milliseconds: 300));
          await tester.pumpAndSettle();
          expect(
            find.text(term == '31' ? 'ID 31 · Active' : 'ID 22 · Active'),
            findsOneWidget,
          );
        }

        final textQueries = queries.where(
          (query) => query.containsKey('search'),
        );
        expect(
          textQueries.map((query) => query['search']),
          containsAll([
            'Jamie',
            'Smith',
            'Jamie Smith',
            'jamie.smith@example.com',
          ]),
        );
        expect(
          queries
              .where((query) => query['search'] == null)
              .any((query) => query['page'] == '2'),
          isTrue,
          reason: 'Numeric ID and phone searches scan all backend pages.',
        );

        await tester.enterText(search, 'Jamie');
        await tester.pump(const Duration(milliseconds: 300));
        await tester.pumpAndSettle();
        await tester.tap(find.byTooltip('Filter Sales Persons'));
        await tester.pumpAndSettle();
        await tester.tap(find.byType(DropdownButtonFormField<String>));
        await tester.pumpAndSettle();
        await tester.tap(find.text('Inactive').last);
        await tester.pumpAndSettle();
        await tester.tap(find.text('Apply'));
        await tester.pumpAndSettle();
        expect(queries.last['search'], 'Jamie');
        expect(queries.last['status'], 'inactive');

        await tester.tap(find.text('Clear Filters').last);
        await tester.pumpAndSettle();
        expect(tester.widget<TextField>(search).controller!.text, '');
        expect(queries.last['search'], isNull);
        expect(queries.last['status'], 'all');

        await tester.scrollUntilVisible(
          find.byTooltip('Next page'),
          400,
          scrollable: find.byType(Scrollable).first,
        );
        await tester.tap(find.byTooltip('Next page'));
        await tester.pumpAndSettle();
        expect(queries.last['page'], '2');
        await tester.scrollUntilVisible(
          find.text('Taylor Agent'),
          400,
          scrollable: find.byType(Scrollable).first,
        );
        expect(find.text('Taylor Agent'), findsOneWidget);

        final requestCount = queries.length;
        await tester.drag(find.byType(ListView).first, const Offset(0, 500));
        await tester.pump(const Duration(milliseconds: 600));
        await tester.pumpAndSettle();
        expect(queries.length, greaterThan(requestCount));
      }, () => client);
    },
  );

  testWidgets(
    'Business Managers combine status with archived scope and restore archived records',
    (tester) async {
      _usePhoneViewport(tester);
      await CrmApi.saveToken('staff-token');
      final queries = <Map<String, String>>[];
      var restored = false;
      final active = Map<String, dynamic>.from(_businessManager);
      final archived = {
        ..._businessManager,
        'user_id': 43,
        'first_name': 'Archived',
        'last_name': 'Manager',
        'email': 'archived.manager@example.com',
        'status': 0,
      };
      final client = MockClient((request) async {
        if (request.method == 'GET' &&
            request.url.path == '/admin/business-managers') {
          final query = request.url.queryParameters;
          queries.add(query);
          final includeArchived = query['include_archived'] == 'true';
          final status = query['status'] ?? 'all';
          final records = <Map<String, dynamic>>[];
          if (status != 'inactive') records.add(active);
          if (includeArchived && (status == 'all' || status == 'inactive')) {
            records.add(restored ? {...archived, 'status': 1} : archived);
          }
          return _json(_page('business_managers', records));
        }
        if (request.method == 'PATCH' &&
            request.url.path == '/admin/business-managers/43') {
          final payload = jsonDecode(request.body) as Map<String, dynamic>;
          expect(payload['status'], 1);
          restored = true;
          return _json({
            'business_manager': {...archived, 'status': 1},
          });
        }
        return _json({});
      });

      await http.runWithClient(() async {
        await tester.pumpWidget(
          const MaterialApp(
            home: StaffManagementScreen(businessManagers: true),
          ),
        );
        await tester.pumpAndSettle();
        expect(queries.last['include_archived'], 'false');

        await tester.tap(find.text('Show archived'));
        await tester.pumpAndSettle();
        expect(queries.last['include_archived'], 'true');
        expect(find.text('Archived Manager'), findsOneWidget);

        await tester.tap(find.byTooltip('Filter Business Managers'));
        await tester.pumpAndSettle();
        await tester.tap(find.byType(DropdownButtonFormField<String>));
        await tester.pumpAndSettle();
        await tester.tap(find.text('Inactive').last);
        await tester.pumpAndSettle();
        await tester.tap(find.text('Apply'));
        await tester.pumpAndSettle();
        expect(queries.last['status'], 'inactive');
        expect(queries.last['include_archived'], 'true');
        expect(find.text('Archived Manager'), findsOneWidget);

        await tester.tap(find.text('Clear Filters').last);
        await tester.pumpAndSettle();
        expect(queries.last['status'], 'all');
        expect(queries.last['include_archived'], 'true');

        await tester.scrollUntilVisible(
          find.text('Archived Manager'),
          300,
          scrollable: find.byType(Scrollable).first,
        );
        final archivedCard = find.ancestor(
          of: find.text('Archived Manager'),
          matching: find.byType(Card),
        );
        final archivedActions = find.descendant(
          of: archivedCard,
          matching: find.byType(PopupMenuButton<String>),
        );
        await tester.tap(archivedActions);
        await tester.pumpAndSettle();
        await tester.tap(find.text('Restore'));
        await tester.pumpAndSettle();
        expect(restored, isTrue);
        expect(find.text('Archived Manager'), findsOneWidget);
        expect(find.text('ID 43 · Active'), findsOneWidget);
      }, () => client);
    },
  );

  testWidgets(
    'Add Sales Person validates web rules, reports API errors, and refreshes the list',
    (tester) async {
      _usePhoneViewport(tester);
      await CrmApi.saveToken('staff-token');
      var createCount = 0;
      Map<String, dynamic>? submitted;
      Map<String, dynamic>? createdPerson;
      final client = MockClient((request) async {
        if (request.method == 'GET' &&
            request.url.path == '/admin/sales-persons') {
          return _json(
            _page(
              'sales_persons',
              createdPerson == null
                  ? []
                  : [Map<String, dynamic>.from(createdPerson!)],
            ),
          );
        }
        if (request.method == 'POST' &&
            request.url.path == '/admin/sales-persons') {
          createCount++;
          submitted = jsonDecode(request.body) as Map<String, dynamic>;
          if (createCount == 1) {
            return _json({'detail': 'Email already exists'}, status: 409);
          }
          createdPerson = {
            'user_id': 80,
            'first_name': submitted!['first_name'],
            'last_name': submitted!['last_name'],
            'email': submitted!['email'],
            'phone': submitted!['phone'],
            'status': submitted!['status'],
          };
          return _json({'sales_person': createdPerson}, status: 201);
        }
        return _json({});
      });

      await http.runWithClient(() async {
        await tester.pumpWidget(
          const MaterialApp(
            home: StaffManagementScreen(businessManagers: false),
          ),
        );
        await tester.pumpAndSettle();
        await tester.tap(find.text('Add Sales Person'));
        await tester.pumpAndSettle();

        await tester.tap(find.text('Create'));
        await tester.pumpAndSettle();
        expect(find.text('First name is required.'), findsOneWidget);

        await tester.enterText(
          find.byKey(const ValueKey('staff-first-name')),
          'Jane2',
        );
        await tester.enterText(
          find.byKey(const ValueKey('staff-last-name')),
          'Smith',
        );
        await tester.enterText(
          find.byKey(const ValueKey('staff-email')),
          'jane@example.com',
        );
        await tester.enterText(
          find.byKey(const ValueKey('staff-password')),
          'secret',
        );
        await tester.enterText(
          find.byKey(const ValueKey('staff-confirm-password')),
          'different',
        );
        await tester.tap(find.text('Create'));
        await tester.pumpAndSettle();
        expect(
          find.text('First name must contain letters only.'),
          findsOneWidget,
        );

        await tester.enterText(
          find.byKey(const ValueKey('staff-first-name')),
          'Jane',
        );
        await tester.enterText(
          find.byKey(const ValueKey('staff-email')),
          'not-an-email',
        );
        await tester.tap(find.text('Create'));
        await tester.pumpAndSettle();
        expect(
          find.text('Please enter a valid email address.'),
          findsOneWidget,
        );

        await tester.enterText(
          find.byKey(const ValueKey('staff-email')),
          'jane@example.com',
        );
        await tester.tap(find.text('Create'));
        await tester.pumpAndSettle();
        expect(find.text('Passwords do not match.'), findsOneWidget);
        await tester.enterText(
          find.byKey(const ValueKey('staff-confirm-password')),
          'secret',
        );

        final status = find.byKey(const ValueKey('staff-status'));
        await tester.ensureVisible(status);
        await tester.tap(status);
        await tester.pumpAndSettle();
        await tester.tap(find.text('Inactive').last);
        await tester.pumpAndSettle();
        await tester.tap(find.text('Create'));
        await tester.pumpAndSettle();
        expect(find.text('Email already exists'), findsOneWidget);
        expect(createCount, 1);

        await tester.enterText(
          find.byKey(const ValueKey('staff-email')),
          'jane2@example.com',
        );
        await tester.tap(find.text('Create'));
        await tester.pumpAndSettle();
        expect(createCount, 2);
        expect(submitted!['status'], 2);
        expect(submitted!['confirm_password'], 'secret');
        await tester.scrollUntilVisible(
          find.text('Jane Smith'),
          300,
          scrollable: find.byType(Scrollable).first,
        );
        expect(find.text('Jane Smith'), findsOneWidget);
      }, () => client);
    },
  );

  testWidgets(
    'Add Business Manager uses its web fields and backend default status',
    (tester) async {
      _usePhoneViewport(tester);
      await CrmApi.saveToken('staff-token');
      Map<String, dynamic>? submitted;
      final client = MockClient((request) async {
        if (request.method == 'GET' &&
            request.url.path == '/admin/business-managers') {
          return _json(
            _page(
              'business_managers',
              submitted == null
                  ? []
                  : [
                      {
                        'user_id': 90,
                        'first_name': submitted!['first_name'],
                        'last_name': submitted!['last_name'],
                        'email': submitted!['email'],
                        'phone': submitted!['phone'],
                        'status': 1,
                      },
                    ],
            ),
          );
        }
        if (request.method == 'POST' &&
            request.url.path == '/admin/business-managers') {
          submitted = jsonDecode(request.body) as Map<String, dynamic>;
          return _json({
            'business_manager': {'user_id': 90, ...submitted!, 'status': 1},
          }, status: 201);
        }
        return _json({});
      });

      await http.runWithClient(() async {
        await tester.pumpWidget(
          const MaterialApp(
            home: StaffManagementScreen(businessManagers: true),
          ),
        );
        await tester.pumpAndSettle();
        await tester.tap(find.text('Add Business Manager'));
        await tester.pumpAndSettle();
        expect(find.byKey(const ValueKey('staff-status')), findsNothing);

        await tester.tap(find.text('Create'));
        await tester.pumpAndSettle();
        expect(find.text('First name is required.'), findsOneWidget);
        await tester.enterText(
          find.byKey(const ValueKey('staff-first-name')),
          'Élodie',
        );
        await tester.enterText(
          find.byKey(const ValueKey('staff-last-name')),
          'Manager',
        );
        await tester.enterText(
          find.byKey(const ValueKey('staff-email')),
          'elodie@example.com',
        );
        await tester.enterText(
          find.byKey(const ValueKey('staff-phone')),
          '+1 555 0010',
        );
        await tester.enterText(
          find.byKey(const ValueKey('staff-password')),
          'secure-pass',
        );
        await tester.enterText(
          find.byKey(const ValueKey('staff-confirm-password')),
          'secure-pass',
        );
        await tester.tap(find.text('Create'));
        await tester.pumpAndSettle();

        expect(submitted!['first_name'], 'Élodie');
        expect(submitted!.containsKey('status'), isFalse);
        await tester.scrollUntilVisible(
          find.text('Élodie Manager'),
          300,
          scrollable: find.byType(Scrollable).first,
        );
        expect(find.text('Élodie Manager'), findsOneWidget);
      }, () => client);
    },
  );

  testWidgets(
    'Edit Business Manager loads full profile and reports unsupported password updates',
    (tester) async {
      _usePhoneViewport(tester);
      await CrmApi.saveToken('staff-token');
      final updated = Map<String, dynamic>.from(_businessManager);
      Map<String, dynamic>? updatePayload;
      final client = MockClient((request) async {
        if (request.method == 'GET' &&
            request.url.path == '/admin/business-managers') {
          return _json(_page('business_managers', [updated]));
        }
        if (request.method == 'GET' &&
            request.url.path == '/admin/business-managers/42') {
          return _json({'business_manager': updated});
        }
        if (request.method == 'GET' &&
            request.url.path == '/admin/business-managers/42/assignments') {
          return _json({
            'assigned_sales_persons': [],
            'available_sales_persons': [],
          });
        }
        if (request.method == 'PATCH' &&
            request.url.path == '/admin/business-managers/42') {
          updatePayload = jsonDecode(request.body) as Map<String, dynamic>;
          updated['first_name'] = updatePayload!['first_name'];
          return _json({'business_manager': updated});
        }
        return _json({});
      });

      await http.runWithClient(() async {
        await tester.pumpWidget(
          const MaterialApp(
            home: StaffManagementScreen(businessManagers: true),
          ),
        );
        await tester.pumpAndSettle();
        await tester.tap(find.byTooltip('Actions for Taylor Manager'));
        await tester.pumpAndSettle();
        await tester.tap(find.text('Edit'));
        await tester.pumpAndSettle();

        expect(
          tester
              .widget<TextFormField>(find.byKey(const ValueKey('staff-email')))
              .controller!
              .text,
          'taylor.manager@example.com',
        );
        expect(find.text('Team Management'), findsOneWidget);

        await tester.enterText(
          find.byKey(const ValueKey('staff-password')),
          'new-password',
        );
        await tester.tap(find.text('Save Changes'));
        await tester.pumpAndSettle();
        expect(
          find.textContaining('password changes are not supported'),
          findsOneWidget,
        );
        expect(updatePayload, isNull);

        await tester.enterText(
          find.byKey(const ValueKey('staff-password')),
          '',
        );
        await tester.enterText(
          find.byKey(const ValueKey('staff-confirm-password')),
          '',
        );
        await tester.enterText(
          find.byKey(const ValueKey('staff-first-name')),
          'Taylor Updated',
        );
        await tester.tap(find.text('Save Changes'));
        await tester.pumpAndSettle();
        expect(updatePayload!['first_name'], 'Taylor Updated');
        expect(updatePayload!.containsKey('password'), isFalse);
        await tester.scrollUntilVisible(
          find.text('Taylor Updated Manager'),
          300,
          scrollable: find.byType(Scrollable).first,
        );
        expect(find.text('Taylor Updated Manager'), findsOneWidget);
      }, () => client);
    },
  );
}
