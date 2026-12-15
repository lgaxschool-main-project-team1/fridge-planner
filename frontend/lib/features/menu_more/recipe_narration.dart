import 'dart:async';

import 'package:flutter/foundation.dart';
import 'package:flutter_tts/flutter_tts.dart';

import '../../data/recipe_guide.dart';

/// 조리 화면이 보이는 동안에만 선택한 조리 단계를 읽는다.
class RecipeNarration extends ChangeNotifier {
  final _tts = FlutterTts();
  Future<bool>? _prepared;
  Future<void> _control = Future.value();
  int _run = 0;
  bool _hasUtterance = false;

  int index = 0;
  bool playing = false;
  String? error;

  Future<void> play(List<RecipeGuideStep> steps, {bool singleStep = false}) async {
    if (playing || steps.isEmpty) return;
    final run = ++_run;
    playing = true;
    error = null;
    notifyListeners();
    try {
      await _control;
      if (run != _run) return;
      final ready = await (_prepared ??= _prepare().timeout(const Duration(seconds: 5), onTimeout: () => false));
      if (!ready) _prepared = null;
      if (run != _run) return;
      if (!ready) {
        error = '기기의 한국어 음성을 사용할 수 없어요. 조리 단계는 화면에서 확인할 수 있어요.';
        return;
      }
      while (run == _run) {
        _hasUtterance = true;
        final result = await _tts.speak(steps[index].spokenText);
        if (run != _run) return;
        _hasUtterance = false;
        if (result != 1) {
          error = '읽어주기를 마치지 못했어요. 다시 시도해 주세요.';
          return;
        }
        if (singleStep || index == steps.length - 1) break;
        index++;
        notifyListeners();
      }
    } on Exception {
      _prepared = null;
      if (run == _run) error = '읽어주기를 실행하지 못했어요. 다시 시도해 주세요.';
    } finally {
      if (run == _run) {
        playing = false;
        _hasUtterance = false;
        notifyListeners();
      }
    }
  }

  void pause() {
    _interrupt(resume: true);
    notifyListeners();
  }

  void select(int next, List<RecipeGuideStep> steps) {
    if (next < 0 || next >= steps.length) return;
    final wasPlaying = playing;
    _interrupt();
    index = next;
    error = null;
    if (wasPlaying) {
      unawaited(play(steps));
    } else {
      notifyListeners();
    }
  }

  void reset() {
    _interrupt();
    index = 0;
    error = null;
    notifyListeners();
  }

  void suspend() {
    if (!playing && !_hasUtterance) return;
    _interrupt();
    notifyListeners();
  }

  void _interrupt({bool resume = false}) {
    ++_run;
    playing = false;
    if (!_hasUtterance) return;
    if (!resume) _hasUtterance = false;
    // 빠르게 멈춤·이동·재생을 눌러도 이전 발화 정리가 끝난 뒤 시작한다.
    _control = _control.then((_) async {
      try {
        if (!resume || await _tts.pause() != 1) await _tts.stop();
      } on Exception {
        // 기기 엔진이 닫힌 경우에도 다음 명령을 받을 수 있게 한다.
      }
    });
  }

  Future<bool> _prepare() async {
    if (defaultTargetPlatform == TargetPlatform.android) {
      final voices = await _tts.getVoices;
      if (voices is! List) return false;
      final local = voices.whereType<Map>().where((voice) {
        final locale = voice['locale'];
        return voice['name'] is String &&
            locale is String &&
            locale.toLowerCase().split('-').first == 'ko' &&
            voice['network_required'] == '0' &&
            !(voice['features'] as String? ?? '').split('\t').contains('notInstalled');
      }).firstOrNull;
      if (local == null) return false;
      if (await _tts.setVoice({'name': local['name'] as String, 'locale': local['locale'] as String}) != 1) {
        return false;
      }
    } else if (await _tts.setLanguage('ko-KR') != 1) {
      return false;
    }

    await _tts.awaitSpeakCompletion(true);
    return true;
  }

  @override
  void dispose() {
    _interrupt();
    super.dispose();
  }
}
