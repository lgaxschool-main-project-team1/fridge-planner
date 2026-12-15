import 'dart:async';

import 'package:flutter/foundation.dart';
import 'package:flutter/services.dart';

import '../../data/recipe_guide.dart';
import 'recipe_narration.dart';

class RecipeVoiceCommands extends ChangeNotifier {
  static const _device = MethodChannel(
    'com.oneeat.mobile/recipe_voice_commands',
  );

  int _run = 0;
  bool _preparing = false;
  bool active = false;
  bool listening = false;
  String? message;

  Future<void> start(
    RecipeNarration narration,
    List<RecipeGuideStep> steps, {
    required bool Function() visible,
  }) async {
    if (active || steps.isEmpty) return;
    final run = ++_run;
    active = true;
    _preparing = true;
    message = null;
    notifyListeners();
    try {
      await _device.invokeMethod<void>('prepare');
      if (run != _run || !visible()) return;
      _preparing = false;
      narration.suspend();
      while (run == _run && visible()) {
        notifyListeners();
        await narration.play(steps, singleStep: true);
        if (run != _run || !visible() || narration.error != null) return;
        listening = true;
        notifyListeners();
        final phrase = await _device.invokeMethod<String>('listen');
        if (run != _run || !visible()) return;
        listening = false;
        final command = phrase?.replaceAll(RegExp(r'[\s,.!?。]+'), '');
        final nextIndex = switch (command) {
          '다음' || '다음단계' => narration.index + 1,
          '이전' || '이전단계' => narration.index - 1,
          '다시' || '다시읽어줘' || '다시읽기' || '재생' => narration.index,
          _ => null,
        };
        if (nextIndex == null) {
          if (command != '멈춰' && command != '멈춤') {
            message = '음성 명령을 확인하지 못했어요. 현재 단계부터 다시 시작할 수 있어요.';
          }
          return;
        }
        if (nextIndex < 0 || nextIndex >= steps.length) {
          message = nextIndex < 0 ? '이미 첫 단계예요.' : '마지막 단계예요.';
          return;
        }
        narration.select(nextIndex, steps);
      }
    } on PlatformException catch (error) {
      if (run != _run) return;
      message = switch (error.code) {
        'microphone_denied' => '마이크를 허용하면 음성 명령을 쓸 수 있어요.',
        'unavailable' => '이 기기의 한국어 음성 인식을 사용할 수 없어요. 화면 버튼으로 조작할 수 있어요.',
        _ => '음성 명령을 시작하지 못했어요. 화면 버튼으로 조작할 수 있어요.',
      };
    } on MissingPluginException {
      if (run == _run) message = '이 기기에서는 화면 버튼으로 조작할 수 있어요.';
    } finally {
      if (run == _run) {
        _clear();
        notifyListeners();
      }
    }
  }

  void stop({bool duringPreparation = true}) {
    if (!active || (_preparing && !duringPreparation)) return;
    _cancel();
    notifyListeners();
  }

  void _clear() {
    active = false;
    listening = false;
    _preparing = false;
  }

  void _cancel() {
    _run++;
    if (active) unawaited(_cancelDevice());
    _clear();
  }

  Future<void> _cancelDevice() async {
    try {
      await _device.invokeMethod<void>('cancel');
    } on PlatformException {
      // The activity may already have stopped the recognizer.
    } on MissingPluginException {
      // Widget tests and unsupported devices have no recognizer.
    }
  }

  @override
  void dispose() {
    _cancel();
    super.dispose();
  }
}
