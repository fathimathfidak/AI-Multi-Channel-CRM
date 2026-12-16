import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:shared_preferences/shared_preferences.dart';

import 'package:ai_multi_channel_crm/api.dart';
import 'package:ai_multi_channel_crm/crm_screens.dart';

http.Response _json(Object body, {int status = 200}) => http.Response(
  jsonEncode(body),
  status,
  headers: {'content-type': 'application/json'},
);

Map<String, dynamic> _lead({
  int id = 7,
  String name = 'Pat Lead',
  String? message = 'Interested in a product demo.',
}) => {
  'lead_id': id,
  'name': name,
  'company': 'Northwind',
  'email': 'pat@example.com',
  'phone': '+919876543210',
  'source': 'Website',
  'source_name': 'Website',
  'market_source_id': 4,
  'priority': 'High',
  'priority_name': 'High',
  'priority_id': 2,
  'message': message,
  'campaign_id': 'Campaign-7',
  'location': 'Mumbai',
  'assigned_to_salesperson_id': 12,
  'assigned_to_name': 'Alex Sales',
  'assigned_to_is_active': true,
  'created_at': '2026-12-03T08:30:00Z',
  'updated_at': '2026-12-03T09:30:00Z',
  'timestamp_metadata': {'created_at': 'utc-v1', 'updated_at': 'utc-v1'},
};

Map<String, dynamic> _options() => {
  'market_sources': [
    {'market_source_id': 4, 'name': 'Website'},
    {'market_source_id': 8, 'name': 'Referral'},
  ],
  'priorities': [
    {'priority_id': 2, 'name': 'High'},
    {'priority_id': 3, 'name': 'Normal'},
  ],
  'sales_persons': [
    {'user_id': 12, 'first_name': 'Alex', 'last_name': 'Sales'},
    {'user_id': 18, 'first_name': 'Nora', 'last_name': 'Sales'},
  ],
};

Map<String, dynamic> _listResponse(
  Uri uri, {
  List<Map<String, dynamic>>? leads,
}) {
  final page = int.tryParse(uri.queryParameters['page'] ?? '') ?? 1;
  return {
    'leads': leads ?? [_lead()],
    'current_page': page,
    'page_size': 50,
    'total_count': 51,
    'total_pages': 2,
    'has_next': page == 1,
    'has_previous': page > 1,
  };
}

void main() {
  setUp(() async {
    SharedPreferences.setMockInitialValues({});
    FlutterSecureStorage.setMockInitialValues({});
    await CrmApi.clearToken();
    await CrmApi.saveToken('test-token');
  });

  testWidgets(
    'Admin lead search is debounced and all listing filters combine, reset, and paginate',
    (tester) async {
      final queries = <Map<String, String>>[];
      final client = MockClient((request) async {
        if (request.method == 'GET' &&
            request.url.path == '/admin/lead-options') {
          return _json(_options());
        }
        if (request.method == 'GET' && request.url.path == '/admin/leads') {
          queries.add(request.url.queryParameters);
          return _json(_listResponse(request.url));
        }
        return _json({'detail': 'Unexpected request'}, status: 404);
      });

      await http.runWithClient(() async {
        addTearDown(() {
          tester.view.resetPhysicalSize();
          tester.view.resetDevicePixelRatio();
        });
        tester.view.physicalSize = const Size(1200, 2400);
        tester.view.devicePixelRatio = 1;
        await tester.pumpWidget(
          const MaterialApp(home: Scaffold(body: LeadsScreen(role: 1))),
        );
        await tester.pumpAndSettle();
        expect(
          find.byKey(const ValueKey('matching-lead-count')),
          findsOneWidget,
        );
        expect(find.text('51 matching leads'), findsOneWidget);
        await tester.tap(find.text('Filters'));
        await tester.pumpAndSettle();

        final filters = find.byType(DropdownButtonFormField<String>);
        await tester.tap(filters.at(0));
        await tester.pumpAndSettle();
        await tester.tap(find.text('Website').last);
        await tester.pumpAndSettle();
        await tester.tap(filters.at(1));
        await tester.pumpAndSettle();
        await tester.tap(find.text('High').last);
        await tester.pumpAndSettle();
        await tester.tap(filters.at(2));
        await tester.pumpAndSettle();
        await tester.tap(find.text('Nora Sales').last);
        await tester.pumpAndSettle();

        final search = find.byType(TextField).first;
        final requestsBeforeTyping = queries.length;
        await tester.enterText(search, 'p');
        await tester.pump(const Duration(milliseconds: 100));
        await tester.enterText(search, 'pat@example.com');
        await tester.pump(const Duration(milliseconds: 301));
        await tester.pumpAndSettle();

        expect(queries.length, requestsBeforeTyping + 1);
        expect(queries.last['search'], 'pat@example.com');
        expect(queries.last['market_source_id'], '4');
        expect(queries.last['priority_id'], '2');
        expect(queries.last['salesperson_id'], '18');
        expect(queries.last['page'], '1');
        expect(find.text('Search: pat@example.com'), findsOneWidget);
        expect(find.text('Assignment: Nora Sales'), findsOneWidget);
        expect(find.text('51 matching leads'), findsOneWidget);

        final nextPage = find.byTooltip('Next page');
        expect(nextPage, findsOneWidget);
        await tester.tap(nextPage);
        await tester.pumpAndSettle();
        expect(queries.last['page'], '2');
        expect(queries.last['search'], 'pat@example.com');
        expect(queries.last['market_source_id'], '4');
        expect(queries.last['priority_id'], '2');
        expect(queries.last['salesperson_id'], '18');

        final clear = find.text('Clear filters');
        await tester.ensureVisible(clear);
        await tester.tap(clear);
        await tester.pumpAndSettle();
        expect(queries.last['page'], '1');
        expect(queries.last.containsKey('search'), isFalse);
        expect(queries.last.containsKey('market_source_id'), isFalse);
        expect(queries.last.containsKey('priority_id'), isFalse);
        expect(queries.last.containsKey('salesperson_id'), isFalse);
        expect(queries.last.containsKey('assignment_status'), isFalse);
      }, () => client);
    },
  );

  testWidgets(
    'Admin assignment and date filters use backend query parameters',
    (tester) async {
      final queries = <Map<String, String>>[];
      final client = MockClient((request) async {
        if (request.method == 'GET' &&
            request.url.path == '/admin/lead-options') {
          return _json(_options());
        }
        if (request.method == 'GET' && request.url.path == '/admin/leads') {
          queries.add(request.url.queryParameters);
          return _json(_listResponse(request.url));
        }
        return _json({'detail': 'Unexpected request'}, status: 404);
      });

      await http.runWithClient(() async {
        await tester.pumpWidget(
          const MaterialApp(home: Scaffold(body: LeadsScreen(role: 1))),
        );
        await tester.pumpAndSettle();
        await tester.tap(find.text('Filters'));
        await tester.pumpAndSettle();

        final assignment = find.byType(DropdownButtonFormField<String>).at(2);
        await tester.tap(assignment);
        await tester.pumpAndSettle();
        await tester.tap(find.text('Unassigned').last);
        await tester.pumpAndSettle();
        expect(queries.last['assignment_status'], 'unassigned');
        expect(queries.last.containsKey('salesperson_id'), isFalse);

        await tester.tap(assignment);
        await tester.pumpAndSettle();
        await tester.tap(find.text('Assigned').last);
        await tester.pumpAndSettle();
        expect(queries.last['assignment_status'], 'assigned');

        final now = DateTime.now();
        final today =
            '${now.year}-${now.month.toString().padLeft(2, '0')}-'
            '${now.day.toString().padLeft(2, '0')}';
        await tester.tap(find.text('From date'));
        await tester.pumpAndSettle();
        await tester.tap(find.text('OK'));
        await tester.pumpAndSettle();
        expect(queries.last['from_date'], today);
        expect(queries.last['assignment_status'], 'assigned');

        await tester.tap(find.text('To date'));
        await tester.pumpAndSettle();
        await tester.tap(find.text('OK'));
        await tester.pumpAndSettle();
        expect(queries.last['from_date'], today);
        expect(queries.last['to_date'], today);
        expect(queries.last['assignment_status'], 'assigned');
      }, () => client);
    },
  );

  testWidgets('Admin Add Lead validates and submits all web form fields', (
    tester,
  ) async {
    Map<String, dynamic>? createBody;
    final client = MockClient((request) async {
      if (request.method == 'GET' &&
          request.url.path == '/admin/lead-options') {
        return _json(_options());
      }
      if (request.method == 'GET' && request.url.path == '/admin/leads') {
        return _json(_listResponse(request.url));
      }
      if (request.method == 'POST' && request.url.path == '/admin/leads') {
        createBody = jsonDecode(request.body) as Map<String, dynamic>;
        return _json({'lead_id': 33}, status: 201);
      }
      return _json({'detail': 'Unexpected request'}, status: 404);
    });

    await http.runWithClient(() async {
      await tester.pumpWidget(
        const MaterialApp(home: Scaffold(body: LeadsScreen(role: 1))),
      );
      await tester.pumpAndSettle();
      await tester.tap(find.byTooltip('Add lead'));
      await tester.pumpAndSettle();

      expect(find.text('Source: Manual Lead imports'), findsOneWidget);
      await tester.tap(find.text('Save lead'));
      await tester.pumpAndSettle();
      expect(find.text('Lead name is required.'), findsOneWidget);

      final fields = find.descendant(
        of: find.byType(AlertDialog),
        matching: find.byType(TextFormField),
      );
      await tester.enterText(fields.at(0), 'Jamie Customer');
      await tester.enterText(fields.at(1), 'Northwind');
      await tester.enterText(fields.at(2), 'jamie@example.com');
      await tester.enterText(fields.at(3), '+919876543210');
      await tester.tap(
        find.descendant(
          of: find.byType(AlertDialog),
          matching: find.byType(DropdownButtonFormField<int>),
        ),
      );
      await tester.pumpAndSettle();
      await tester.tap(find.text('High').last);
      await tester.pumpAndSettle();
      await tester.enterText(fields.at(4), 'Mumbai');
      await tester.enterText(fields.at(5), 'Requested a product demo.');
      await tester.tap(find.text('Save lead'));
      await tester.pumpAndSettle();

      expect(createBody, {
        'name': 'Jamie Customer',
        'company': 'Northwind',
        'email': 'jamie@example.com',
        'phone': '+919876543210',
        'message': 'Requested a product demo.',
        'location': 'Mumbai',
        'priority_id': 2,
      });
    }, () => client);
  });

  testWidgets(
    'Admin Lead Details tabs edit every supported field and reassign',
    (tester) async {
      final requests = <http.Request>[];
      final initialLead = _lead(message: 'Original request.');
      final client = MockClient((request) async {
        requests.add(request);
        if (request.method == 'GET' &&
            request.url.path == '/admin/leads/7/details') {
          return _json({
            'lead': {
              ..._lead(),
              'ai_lead_score': 82,
              'ai_lead_classification': 'High Intent',
            },
            'followups': [],
          });
        }
        if (request.method == 'GET' &&
            request.url.path == '/admin/lead-options') {
          return _json(_options());
        }
        if (request.method == 'PATCH' && request.url.path == '/admin/leads/7') {
          return _json({'updated': true, 'lead_id': 7});
        }
        if (request.method == 'PATCH' &&
            request.url.path == '/admin/leads/7/assignment') {
          return _json({'lead_id': 7, 'salesperson_id': 18});
        }
        return _json({'detail': 'Unexpected request'}, status: 404);
      });

      await http.runWithClient(() async {
        addTearDown(() {
          tester.view.resetPhysicalSize();
          tester.view.resetDevicePixelRatio();
        });
        tester.view.physicalSize = const Size(1200, 2400);
        tester.view.devicePixelRatio = 1;
        await tester.pumpWidget(
          MaterialApp(
            home: LeadDetailScreen(
              leadId: 7,
              role: 1,
              title: 'Pat Lead',
              initialTab: 0,
              initialLead: initialLead,
            ),
          ),
        );
        await tester.pumpAndSettle();

        expect(find.text('Summary'), findsOneWidget);
        expect(find.text('Follow-ups'), findsOneWidget);
        expect(find.text('Settings'), findsOneWidget);
        expect(find.textContaining('AI Lead Score'), findsOneWidget);
        expect(find.textContaining('Classification'), findsOneWidget);
        await tester.tap(find.text('Settings').first);
        await tester.pumpAndSettle();

        final fields = find.byType(TextFormField);
        await tester.enterText(fields.at(0), 'Jamie Customer');
        await tester.enterText(fields.at(1), 'Acme');
        await tester.enterText(fields.at(2), 'jamie@example.com');
        await tester.enterText(fields.at(3), '+919876543211');
        await tester.enterText(fields.at(4), 'Campaign-9');
        await tester.enterText(fields.at(5), 'Pune');
        await tester.enterText(fields.at(6), 'New demo request.');

        final dropdowns = find.byType(DropdownButtonFormField<String>);
        await tester.tap(dropdowns.at(0));
        await tester.pumpAndSettle();
        await tester.tap(find.text('Referral').last);
        await tester.pumpAndSettle();
        await tester.tap(dropdowns.at(1));
        await tester.pumpAndSettle();
        await tester.tap(find.text('Normal').last);
        await tester.pumpAndSettle();
        await tester.tap(dropdowns.at(2));
        await tester.pumpAndSettle();
        await tester.tap(find.text('Nora Sales').last);
        await tester.pumpAndSettle();
        await tester.ensureVisible(find.text('Save Changes'));
        await tester.tap(find.text('Save Changes'));
        await tester.pumpAndSettle();

        final update = requests.firstWhere(
          (request) =>
              request.method == 'PATCH' && request.url.path == '/admin/leads/7',
        );
        expect(jsonDecode(update.body), {
          'name': 'Jamie Customer',
          'company': 'Acme',
          'email': 'jamie@example.com',
          'phone': '+919876543211',
          'market_source_id': 8,
          'priority_id': 3,
          'campaign_id': 'Campaign-9',
          'location': 'Pune',
          'message': 'New demo request.',
        });
        final assignment = requests.firstWhere(
          (request) =>
              request.method == 'PATCH' &&
              request.url.path == '/admin/leads/7/assignment',
        );
        expect(jsonDecode(assignment.body), {'salesperson_id': 18});
      }, () => client);
    },
  );

  testWidgets('Business Manager team leads remain read-only and web-scoped', (
    tester,
  ) async {
    final client = MockClient((request) async {
      if (request.method == 'GET' &&
          request.url.path ==
              '/staff/business-manager/sales-persons/12/leads') {
        return _json({
          'leads': [
            {
              ..._lead(),
              'phone': '+919876543210',
              'message': 'Private message',
            },
          ],
        });
      }
      return _json({'detail': 'Unexpected request'}, status: 404);
    });

    await http.runWithClient(() async {
      await tester.pumpWidget(
        const MaterialApp(
          home: TeamMemberLeadsScreen(personId: 12, name: 'Alex Sales'),
        ),
      );
      await tester.pumpAndSettle();
      expect(find.text('Pat Lead'), findsOneWidget);
      expect(find.text('Northwind · pat@example.com'), findsOneWidget);
      expect(find.text('Website'), findsOneWidget);
      expect(find.text('+919876543210'), findsNothing);
      expect(find.text('Private message'), findsNothing);
      expect(find.byType(TextButton), findsNothing);
      expect(find.byType(IconButton), findsOneWidget);
    }, () => client);
  });
}
