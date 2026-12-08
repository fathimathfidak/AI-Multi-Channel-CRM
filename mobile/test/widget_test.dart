import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

import 'package:ai_multi_channel_crm/main.dart';

void main() {
  testWidgets('login screen exposes authenticated CRM sign-in', (tester) async {
    await tester.pumpWidget(MaterialApp(home: LoginScreen(onSignedIn: (_) {})));

    expect(find.text('Welcome back'), findsOneWidget);
    expect(find.text('Email'), findsOneWidget);
    expect(find.text('Password'), findsOneWidget);
    expect(find.text('Sign in'), findsOneWidget);
    expect(find.textContaining('Your CRM role'), findsOneWidget);
  });
}
