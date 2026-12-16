import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

import 'package:ai_multi_channel_crm/recording_playback.dart';

void main() {
  testWidgets('waveform seeks to the tapped playback position', (tester) async {
    double? selectedPosition;
    await tester.pumpWidget(
      MaterialApp(
        home: Center(
          child: SizedBox(
            width: 200,
            child: RecordingWaveform(
              progress: 0.1,
              enabled: true,
              onSeek: (position) => selectedPosition = position,
            ),
          ),
        ),
      ),
    );

    final rect = tester.getRect(find.byType(RecordingWaveform));
    await tester.tapAt(Offset(rect.left + rect.width / 2, rect.center.dy));

    expect(selectedPosition, closeTo(0.5, 0.01));
  });

  testWidgets('speed selector offers 1x, 1.5x and 2x', (tester) async {
    double? selectedSpeed;
    await tester.pumpWidget(
      MaterialApp(
        home: Scaffold(
          body: RecordingPlaybackSpeedSelector(
            speed: 1,
            onSelected: (speed) => selectedSpeed = speed,
          ),
        ),
      ),
    );

    await tester.tap(find.text('1×'));
    await tester.pumpAndSettle();
    expect(find.text('1.5×'), findsOneWidget);
    expect(find.text('2×'), findsOneWidget);
    await tester.tap(find.text('2×').last);
    await tester.pumpAndSettle();

    expect(selectedSpeed, 2.0);
  });
}
