import 'dart:async';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:mobile/features/menu_more/recipe_voice_commands.dart';

const channel = MethodChannel('com.oneeat.mobile/recipe_voice_commands');

void main() {
  for (final transientError in [false, true]) {
    testWidgets('무음/일시 오류($transientError) 뒤 자동 재연결하고 다음 명령을 받는다', (tester) async {
      final voice = RecipeVoiceCommands();
      final pending = Completer<String?>();
      final heard = <String>[];
      var calls = 0;
      tester.binding.defaultBinaryMessenger.setMockMethodCallHandler(channel, (call) async {
        if (call.method == 'cancel') {
          if (!pending.isCompleted) pending.complete(null);
          return null;
        }
        if (call.method != 'listen') return null;
        calls++;
        if (calls <= 3) {
          if (transientError) throw PlatformException(code: 'recognition_failed');
          return null;
        }
        if (calls == 4) return '3단계';
        return pending.future;
      });
      final listening = voice.listen(visible: () => true, onHeard: heard.add);
      for (var i = 0; i < 4; i++) {
        await tester.pump(const Duration(seconds: 2));
      }
      expect(calls, greaterThanOrEqualTo(4));
      expect(heard, ['3단계']);
      expect(voice.mic, RecipeMic.listening);
      voice.stop();
      await tester.pump();
      await listening;
      voice.dispose();
      tester.binding.defaultBinaryMessenger.setMockMethodCallHandler(channel, null);
    });
  }

  testWidgets('재연결 대기 중 음성 모드를 끄면 예약도 취소한다', (tester) async {
    final voice = RecipeVoiceCommands();
    var calls = 0;
    tester.binding.defaultBinaryMessenger.setMockMethodCallHandler(channel, (call) async {
      if (call.method == 'listen') calls++;
      return null;
    });
    final listening = voice.listen(visible: () => true, onHeard: (_) {});
    await tester.pump();
    expect(voice.mic, RecipeMic.waiting);
    voice.stop();
    await tester.pump(const Duration(seconds: 3));
    await listening;
    expect(calls, 1);
    expect(voice.mic, RecipeMic.off);
    voice.dispose();
    tester.binding.defaultBinaryMessenger.setMockMethodCallHandler(channel, null);
  });
}
