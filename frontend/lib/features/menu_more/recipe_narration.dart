import 'dart:async';

import 'package:flutter/foundation.dart';
import 'package:flutter_tts/flutter_tts.dart';

import '../../data/recipe_guide.dart';
import 'recipe_voice_audio.dart';
import 'recipe_voice_parser.dart';

/// 조리 화면이 보이는 동안 고른 조리 단계 한 개(또는 짧은 안내)를 읽는다.
/// 서버 음성(Gemini)이 있으면 그 파일을 재생하고, 없으면 기기의 한국어 목소리로 읽는다.
/// 새로 읽기 시작하면 이전 읽기는 멈춘다.
class RecipeNarration extends ChangeNotifier {
  RecipeNarration({RecipeClipPlayer? player}) : _clips = player;

  final _tts = FlutterTts();
  RecipeClipPlayer? _clips;
  bool _hasClip = false;
  Future<bool>? _prepared;
  Future<void> _control = Future.value();
  int _run = 0;
  bool _hasUtterance = false;
  String _echo = '';
  DateTime _echoUntil = DateTime(0);

  /// 읽는 중인 단계(0부터). 안내 문장을 읽거나 다음 명령을 기다리면 null.
  int? reading;

  /// 단계나 안내 문장을 읽는 중
  bool speaking = false;
  String? error;

  /// [index] 단계를 `1단계. 내용`으로 읽는다. 현재 단계는 화면이 따로 관리한다.
  /// [audio]가 있으면 서버 음성을 먼저 쓰고, 받지 못하면 기기 목소리로 읽는다.
  Future<void> read(int index, List<RecipeGuideStep> steps, {RecipeStepAudio? audio}) async {
    if (index < 0 || index >= steps.length) return;
    final step = steps[index];
    final text = stepSentence(index, step.spokenText);
    await say(
      text,
      step: index,
      recorded: audio == null
          ? null
          : () => audio.fileFor(index, cueSentence: step.cues.isEmpty ? null : spokenText(text)),
    );
  }

  /// [text]를 읽는다. '1단계'는 '일단계'로 바꿔 읽는다.
  Future<void> say(String text, {int? step, Future<String?> Function()? recorded}) async {
    _interrupt();
    final run = _run;
    final spoken = spokenText(text);
    reading = step;
    speaking = true;
    error = null;
    _echo = normalizeSpeech(spoken);
    _echoUntil = DateTime.now().add(const Duration(minutes: 1));
    notifyListeners();
    try {
      await _control;
      if (run != _run) return;
      if (recorded != null) {
        String? path;
        try {
          path = await recorded().timeout(const Duration(seconds: 30));
        } on Exception {
          path = null;
        }
        if (run != _run) return;
        if (path != null && await _playClip(path, run)) return;
        if (run != _run) return;
      }
      final ready = await (_prepared ??= _prepare().timeout(const Duration(seconds: 5), onTimeout: () => false));
      if (!ready) _prepared = null;
      if (run != _run) return;
      if (!ready) {
        error = '이 기기에 한국어 음성이 없어 읽을 수 없어요';
        return;
      }
      _hasUtterance = true;
      final result = await _tts.speak(spoken);
      if (run != _run) return;
      _hasUtterance = false;
      if (result != 1) error = '읽어주기를 마치지 못했어요. 다시 시도해 주세요.';
    } on Exception {
      _prepared = null;
      if (run == _run) error = '읽어주기를 실행하지 못했어요. 다시 시도해 주세요.';
    } finally {
      if (run == _run) _finish();
    }
  }

  /// 마이크가 들은 말에서 앱 목소리를 뺀 부분. 앱이 읽는 중(또는 막 끝난 직후)에는 읽은 문장의 낱말을 빼고,
  /// 남은 말이 명령처럼 생기지 않았으면 ''(명령으로 받지 않는다). 읽는 도중에도 '멈춰'·'다음'을 받는다.
  String heardWithoutEcho(String heard) {
    if (!DateTime.now().isBefore(_echoUntil)) return heard;
    final rest = withoutEcho(heard, _echo);
    return looksLikeEcho(rest, _echo) ? '' : rest;
  }

  /// 읽기를 멈춘다. 화면을 떠나거나 앱이 백그라운드로 갈 때도 부른다.
  void stop() {
    if (!speaking && !_hasUtterance && !_hasClip) return;
    _interrupt();
    _finish();
  }

  void _finish() {
    reading = null;
    speaking = false;
    _hasUtterance = false;
    // 스피커 소리가 마이크에 늦게 들어올 수 있어 잠시 더 거른다.
    _echoUntil = DateTime.now().add(const Duration(milliseconds: 1400));
    notifyListeners();
  }

  Future<bool> _playClip(String path, int run) async {
    final clips = _clips ??= DeviceClipPlayer();
    _hasClip = true;
    try {
      await clips.play(path);
      return true;
    } on Exception {
      return false;
    } finally {
      if (run == _run) _hasClip = false;
    }
  }

  void _interrupt() {
    ++_run;
    if (_hasClip) {
      _hasClip = false;
      final clips = _clips;
      _control = _control.then((_) async {
        try {
          await clips?.stop();
        } on Exception {
          // 재생기가 이미 닫혀도 다음 명령을 받을 수 있게 한다.
        }
      });
    }
    if (!_hasUtterance) return;
    _hasUtterance = false;
    // 빠르게 눌러도 이전 발화 정리가 끝난 뒤 다음 문장을 읽는다.
    _control = _control.then((_) async {
      try {
        await _tts.stop();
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
    unawaited(_clips?.dispose());
    super.dispose();
  }
}
