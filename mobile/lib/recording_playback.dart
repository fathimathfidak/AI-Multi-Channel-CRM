import 'dart:async';

import 'package:flutter/material.dart';
import 'package:just_audio/just_audio.dart';

import 'api.dart';

const recordingPlaybackSpeeds = [1.0, 1.5, 2.0];

String _playbackSpeedLabel(double speed) =>
    '${speed == speed.roundToDouble() ? speed.toInt() : speed}×';

class RecordingPlaybackSpeedSelector extends StatelessWidget {
  const RecordingPlaybackSpeedSelector({
    required this.speed,
    required this.onSelected,
    super.key,
  });

  final double speed;
  final ValueChanged<double> onSelected;

  @override
  Widget build(BuildContext context) {
    return PopupMenuButton<double>(
      tooltip: 'Playback speed',
      initialValue: speed,
      onSelected: onSelected,
      itemBuilder: (context) => recordingPlaybackSpeeds
          .map(
            (value) => PopupMenuItem<double>(
              value: value,
              child: Text(_playbackSpeedLabel(value)),
            ),
          )
          .toList(),
      child: Padding(
        padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 6),
        child: Text(
          _playbackSpeedLabel(speed),
          style: TextStyle(
            color: Theme.of(context).colorScheme.onSurfaceVariant,
            fontSize: 12,
            fontWeight: FontWeight.w600,
          ),
        ),
      ),
    );
  }
}

class RecordingPlaybackControls extends StatefulWidget {
  const RecordingPlaybackControls({required this.streamUrl, super.key});

  final String streamUrl;

  @override
  State<RecordingPlaybackControls> createState() =>
      _RecordingPlaybackControlsState();
}

class _RecordingPlaybackControlsState extends State<RecordingPlaybackControls> {
  final AudioPlayer _player = AudioPlayer();
  StreamSubscription<PlayerState>? _stateSubscription;
  StreamSubscription<Duration?>? _durationSubscription;
  StreamSubscription<Duration>? _positionSubscription;
  StreamSubscription<ProcessingState>? _processingSubscription;
  StreamSubscription<PlayerException>? _errorSubscription;
  bool _isPlaying = false;
  bool _isLoading = false;
  bool _sourceLoaded = false;
  double _speed = 1;
  Duration? _duration;
  Duration _position = Duration.zero;
  String? _error;

  @override
  void initState() {
    super.initState();
    _stateSubscription = _player.playerStateStream.listen((state) {
      if (mounted) setState(() => _isPlaying = state.playing);
    });
    _durationSubscription = _player.durationStream.listen((duration) {
      if (mounted) setState(() => _duration = duration);
    });
    _positionSubscription = _player.positionStream.listen((position) {
      if (mounted) setState(() => _position = position);
    });
    _processingSubscription = _player.processingStateStream.listen((state) {
      if (!mounted) return;
      setState(() {
        _isLoading =
            state == ProcessingState.loading ||
            state == ProcessingState.buffering;
        if (state == ProcessingState.completed) {
          _position = _duration ?? Duration.zero;
        }
      });
    });
    _errorSubscription = _player.errorStream.listen((error) {
      if (mounted) setState(() => _error = error.message);
    });
  }

  @override
  void didUpdateWidget(covariant RecordingPlaybackControls oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (oldWidget.streamUrl != widget.streamUrl) {
      unawaited(_player.stop());
      setState(() {
        _isPlaying = false;
        _isLoading = false;
        _sourceLoaded = false;
        _duration = null;
        _position = Duration.zero;
        _error = null;
      });
    }
  }

  @override
  void dispose() {
    unawaited(_stateSubscription?.cancel());
    unawaited(_durationSubscription?.cancel());
    unawaited(_positionSubscription?.cancel());
    unawaited(_processingSubscription?.cancel());
    unawaited(_errorSubscription?.cancel());
    unawaited(_player.dispose());
    super.dispose();
  }

  Future<void> _togglePlayback() async {
    try {
      setState(() => _error = null);
      if (_isPlaying) {
        await _player.pause();
        return;
      }
      if (!_sourceLoaded) {
        final headers = await CrmApi.authenticatedHeaders();
        await _player.setUrl(widget.streamUrl, headers: headers);
        _sourceLoaded = true;
      } else if (_player.processingState == ProcessingState.completed) {
        await _player.seek(Duration.zero);
      }
      unawaited(_player.play());
    } catch (error) {
      if (mounted) setState(() => _error = '$error');
    }
  }

  Future<void> _seek(double value) =>
      _player.seek(Duration(milliseconds: value.round()));

  Future<void> _setPlaybackSpeed(double speed) async {
    try {
      await _player.setSpeed(speed);
      if (mounted) setState(() => _speed = speed);
    } catch (error) {
      if (mounted) setState(() => _error = '$error');
    }
  }

  @override
  Widget build(BuildContext context) {
    final durationMs = _duration?.inMilliseconds ?? 0;
    final positionMs = _position.inMilliseconds
        .clamp(0, durationMs > 0 ? durationMs : 0)
        .toInt();
    final progress = durationMs > 0 ? positionMs / durationMs : 0.0;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Row(
          children: [
            IconButton(
              tooltip: _isPlaying ? 'Pause recording' : 'Play recording',
              onPressed: _togglePlayback,
              style: IconButton.styleFrom(
                padding: EdgeInsets.zero,
                minimumSize: const Size(32, 32),
                tapTargetSize: MaterialTapTargetSize.shrinkWrap,
              ),
              icon: _isLoading
                  ? const SizedBox(
                      width: 18,
                      height: 18,
                      child: CircularProgressIndicator(strokeWidth: 2),
                    )
                  : Icon(_isPlaying ? Icons.pause : Icons.play_arrow, size: 28),
            ),
            const SizedBox(width: 8),
            Expanded(
              child: Column(
                children: [
                  RecordingWaveform(
                    progress: progress.toDouble(),
                    enabled: durationMs > 0,
                    onSeek: (fraction) =>
                        _seek((durationMs * fraction).roundToDouble()),
                  ),
                  Row(
                    mainAxisAlignment: MainAxisAlignment.spaceBetween,
                    children: [
                      Text(
                        _formatDuration(Duration(milliseconds: positionMs)),
                        style: Theme.of(context).textTheme.labelSmall,
                      ),
                      Text(
                        _duration == null
                            ? '--:--'
                            : _formatDuration(_duration!),
                        style: Theme.of(context).textTheme.labelSmall,
                      ),
                    ],
                  ),
                ],
              ),
            ),
            RecordingPlaybackSpeedSelector(
              speed: _speed,
              onSelected: (speed) => unawaited(_setPlaybackSpeed(speed)),
            ),
          ],
        ),
        if (_error != null)
          Padding(
            padding: const EdgeInsets.symmetric(horizontal: 12),
            child: Text(
              _error!,
              style: TextStyle(color: Theme.of(context).colorScheme.error),
            ),
          ),
      ],
    );
  }

  String _formatDuration(Duration duration) {
    final seconds = duration.inSeconds;
    final minutesText = (seconds ~/ 60).toString().padLeft(2, '0');
    final secondsText = (seconds % 60).toString().padLeft(2, '0');
    final hours = seconds ~/ 3600;
    if (hours > 0) {
      return '$hours:${((seconds ~/ 60) % 60).toString().padLeft(2, '0')}:'
          '$secondsText';
    }
    return '$minutesText:$secondsText';
  }
}

class RecordingWaveform extends StatelessWidget {
  const RecordingWaveform({
    required this.progress,
    required this.enabled,
    required this.onSeek,
    super.key,
  });

  final double progress;
  final bool enabled;
  final ValueChanged<double> onSeek;

  @override
  Widget build(BuildContext context) {
    return LayoutBuilder(
      builder: (context, constraints) {
        void seekAt(double dx) {
          if (!enabled || constraints.maxWidth <= 0) return;
          onSeek((dx / constraints.maxWidth).clamp(0.0, 1.0).toDouble());
        }

        return Semantics(
          label: 'Recording progress',
          slider: true,
          value: '${(progress.clamp(0.0, 1.0) * 100).round()}%',
          child: GestureDetector(
            behavior: HitTestBehavior.opaque,
            onTapDown: enabled
                ? (details) => seekAt(details.localPosition.dx)
                : null,
            onHorizontalDragUpdate: enabled
                ? (details) => seekAt(details.localPosition.dx)
                : null,
            child: SizedBox(
              height: 38,
              width: constraints.maxWidth,
              child: CustomPaint(
                painter: _RecordingWaveformPainter(
                  progress: progress.clamp(0.0, 1.0).toDouble(),
                  playedColor: Theme.of(context).colorScheme.primary,
                  remainingColor: Theme.of(
                    context,
                  ).colorScheme.onSurfaceVariant.withValues(alpha: 0.28),
                ),
              ),
            ),
          ),
        );
      },
    );
  }
}

class _RecordingWaveformPainter extends CustomPainter {
  const _RecordingWaveformPainter({
    required this.progress,
    required this.playedColor,
    required this.remainingColor,
  });

  static const _amplitudes = [
    0.32,
    0.52,
    0.40,
    0.78,
    0.58,
    0.36,
    0.66,
    0.92,
    0.55,
    0.42,
    0.72,
    0.48,
    0.34,
    0.84,
    0.62,
    0.45,
    0.76,
    0.56,
    0.90,
    0.43,
    0.61,
    0.36,
    0.80,
    0.52,
    0.68,
    0.38,
    0.94,
    0.58,
    0.44,
    0.72,
    0.50,
    0.86,
    0.60,
    0.34,
    0.76,
    0.48,
    0.66,
    0.40,
    0.88,
    0.56,
  ];

  final double progress;
  final Color playedColor;
  final Color remainingColor;

  @override
  void paint(Canvas canvas, Size size) {
    final step = size.width / _amplitudes.length;
    final barWidth = step * 0.52;
    final playedUntil = size.width * progress;
    for (var index = 0; index < _amplitudes.length; index++) {
      final height = (size.height * _amplitudes[index])
          .clamp(5.0, size.height)
          .toDouble();
      final left = index * step + (step - barWidth) / 2;
      final top = (size.height - height) / 2;
      final paint = Paint()
        ..color = left + barWidth <= playedUntil ? playedColor : remainingColor;
      canvas.drawRRect(
        RRect.fromRectAndRadius(
          Rect.fromLTWH(left, top, barWidth, height),
          Radius.circular(barWidth / 2),
        ),
        paint,
      );
    }
  }

  @override
  bool shouldRepaint(covariant _RecordingWaveformPainter oldDelegate) =>
      oldDelegate.progress != progress ||
      oldDelegate.playedColor != playedColor ||
      oldDelegate.remainingColor != remainingColor;
}
