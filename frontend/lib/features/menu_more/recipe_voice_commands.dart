import 'dart:async';

import 'package:flutter/foundation.dart';
import 'package:flutter/services.dart';

enum RecipeMic {
  /// 듣지 않음(음성 모드 꺼짐, 화면 밖)
  off,
  /// 듣는 중
  listening,
  /// 인식 세션을 자동으로 다시 연결하며 다음 명령 대기
  waiting,
  /// 권한 거절·기기 미지원
  blocked,
}

/// 기기 안 음성 인식(Android·iOS)으로 짧은 명령을 듣는다. 녹음은 저장하지 않는다.
/// 명령 해석은 recipe_voice_parser.dart, 화면 동작은 화면 코드가 맡는다.
/// 마이크 거절 안내. iOS는 음성 인식 권한을 먼저 묻고 둘 중 하나만 거절해도 `microphone_denied`로 오므로
/// 두 권한을 함께 말한다(#453 R2 리뷰). Android는 마이크 권한만 있다.
String get _micDeniedText => defaultTargetPlatform == TargetPlatform.iOS
    ? '화면 버튼으로 계속할 수 있어요. 음성 명령을 쓰려면 휴대폰 설정에서 마이크와 음성 인식을 허용해 주세요.'
    : '화면 버튼으로 계속할 수 있어요. 음성 명령을 쓰려면 휴대폰 설정에서 마이크를 허용해 주세요.';

class RecipeVoiceCommands extends ChangeNotifier {
  static const _device = MethodChannel('com.oneeat.mobile/recipe_voice_commands');

  int _run = 0;
  Timer? _retryTimer;
  Completer<void>? _retry;
  RecipeMic mic = RecipeMic.off;
  String? message;

  /// 마이크 권한과 기기 안 한국어 인식을 확인한다. 권한은 처음 부를 때만 요청한다.
  Future<bool> prepare() async {
    try {
      await _device.invokeMethod<void>('prepare');
      if (mic == RecipeMic.blocked) mic = RecipeMic.off;
      message = null;
      notifyListeners();
      return true;
    } on PlatformException catch (error) {
      _block(switch (error.code) {
        'microphone_denied' => _micDeniedText,
        'unavailable' => '이 기기의 한국어 음성 인식을 사용할 수 없어요. 화면 버튼으로 조작할 수 있어요.',
        _ => '음성 명령을 시작하지 못했어요. 화면 버튼으로 조작할 수 있어요.',
      });
    } on MissingPluginException {
      _block('이 기기에서는 화면 버튼으로 조작할 수 있어요.');
    }
    return false;
  }

  void _block(String text) {
    mic = RecipeMic.blocked;
    message = text;
    notifyListeners();
  }

  /// [visible]이 true인 동안 반복해서 듣고, 들은 말을 [onHeard]로 넘긴다.
  Future<void> listen({required bool Function() visible, required void Function(String phrase) onHeard}) async {
    if (mic == RecipeMic.listening || mic == RecipeMic.waiting || mic == RecipeMic.blocked) return;
    final run = ++_run;
    mic = RecipeMic.listening;
    message = null;
    notifyListeners();
    var quickEmpty = 0;
    try {
      while (run == _run && visible()) {
        final started = DateTime.now();
        String? phrase;
        try {
          phrase = await _device.invokeMethod<String>('listen');
        } on PlatformException catch (error) {
          if (error.code == 'microphone_denied' || error.code == 'unavailable') rethrow;
          // Busy and temporary recognizer errors recover without a manual wake button.
        }
        if (run != _run || !visible()) return;
        if (phrase != null && phrase.trim().isNotEmpty) {
          quickEmpty = 0;
          onHeard(phrase);
          continue;
        }
        // 빠른 빈 결과에는 재시도 간격을 늘려 효과음·호출의 반복을 줄인다.
        quickEmpty = DateTime.now().difference(started) < const Duration(seconds: 1) ? quickEmpty + 1 : 0;
        mic = RecipeMic.waiting;
        notifyListeners();
        final retry = Completer<void>();
        _retry = retry;
        _retryTimer = Timer(Duration(milliseconds: 100 + quickEmpty.clamp(0, 4) * 300), () {
          if (!retry.isCompleted) retry.complete();
        });
        await retry.future;
        if (identical(_retry, retry)) {
          _retryTimer = null;
          _retry = null;
        }
        if (run != _run || !visible()) break;
        mic = RecipeMic.listening;
        notifyListeners();
      }
    } on PlatformException catch (error) {
      if (run != _run) return;
      if (error.code == 'microphone_denied' || error.code == 'unavailable') {
        _block(error.code == 'unavailable'
            ? '이 기기의 한국어 음성 인식을 사용할 수 없어요. 화면 버튼으로 조작할 수 있어요.'
            : _micDeniedText);
        return;
      }
      _block('음성 인식을 사용할 수 없어요. 화면 버튼으로 조작할 수 있어요.');
      return;
    } on MissingPluginException {
      if (run == _run) _block('이 기기에서는 화면 버튼으로 조작할 수 있어요.');
      return;
    }
    if (run == _run) {
      mic = RecipeMic.off;
      notifyListeners();
    }
  }

  void _cancelRetry() {
    _retryTimer?.cancel();
    _retryTimer = null;
    final retry = _retry;
    if (retry != null && !retry.isCompleted) retry.complete();
  }

  /// 듣기를 멈춘다. 음성 모드를 끄거나 화면을 떠날 때 부른다.
  void stop() {
    if (mic == RecipeMic.blocked) return;
    final wasListening = mic == RecipeMic.listening;
    _run++;
    _cancelRetry();
    if (mic == RecipeMic.off) return;
    mic = RecipeMic.off;
    if (wasListening) unawaited(_cancelDevice());
    notifyListeners();
  }

  /// 권한 거절 상태를 지우고 다시 시도할 수 있게 한다(음성 모드를 다시 켤 때).
  void reset() {
    stop();
    if (mic != RecipeMic.blocked) return;
    mic = RecipeMic.off;
    message = null;
    notifyListeners();
  }

  Future<void> _cancelDevice() async {
    try {
      await _device.invokeMethod<void>('cancel');
    } on PlatformException {
      // 액티비티가 이미 인식기를 멈췄을 수 있다.
    } on MissingPluginException {
      // 위젯 테스트와 미지원 기기에는 인식기가 없다.
    }
  }

  @override
  void dispose() {
    _run++;
    _cancelRetry();
    if (mic == RecipeMic.listening) unawaited(_cancelDevice());
    super.dispose();
  }
}
