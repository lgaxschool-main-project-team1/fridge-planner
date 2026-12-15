import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:mobile/data/recipe_guide.dart';
import 'package:mobile/features/menu_more/menu_more_data.dart';
import 'package:mobile/features/menu_more/menu_more_screen.dart';

const _tts = MethodChannel('flutter_tts');
const _voice = MethodChannel('com.oneeat.mobile/recipe_voice_commands');
const _screenLock =
    'dev.flutter.pigeon.wakelock_plus_platform_interface.WakelockPlusApi.toggle';

class _Device {
  final read = <String>[];
  final commands = <String>[];
  final selectedVoices = <Object?>[];
  int wakeChanges = 0;
  Completer<int>? utterance;

  void mock(WidgetTester tester, {bool localVoice = true}) {
    final messenger = tester.binding.defaultBinaryMessenger;
    messenger.setMockMessageHandler(_screenLock, (_) async {
      wakeChanges++;
      return const StandardMessageCodec().encodeMessage([null]);
    });
    messenger.setMockMethodCallHandler(_tts, (call) {
      commands.add(call.method);
      switch (call.method) {
        case 'getVoices':
          return Future.value([
            {'name': 'network', 'locale': 'ko-KR', 'network_required': '1'},
            if (localVoice)
              {'name': 'local', 'locale': 'ko-KR', 'network_required': '0'},
          ]);
        case 'setVoice':
          selectedVoices.add(call.arguments);
        case 'speak':
          final args = call.arguments;
          read.add(args is Map ? args['text'] as String : args as String);
          return (utterance = Completer<int>()).future;
        case 'pause':
        case 'stop':
          if (utterance case final current? when !current.isCompleted) {
            current.complete(0);
          }
      }
      return Future.value(1);
    });
    addTearDown(() {
      messenger.setMockMessageHandler(_screenLock, null);
      messenger.setMockMethodCallHandler(_tts, null);
    });
  }
}

Future<void> _open(
  WidgetTester tester, {
  required bool enabled,
  bool voiceCommands = false,
}) async {
  tester.view.physicalSize = const Size(360, 1500);
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.reset);
  tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.resumed);
  final store = MenuMoreStore();
  store.basket.addAll(store.menus.take(2).map((menu) => menu.id));
  addTearDown(store.dispose);
  await tester.pumpWidget(
    MaterialApp(
      home: MoreCookScreen(
        store: store,
        readAloud: enabled,
        voiceCommands: voiceCommands,
      ),
    ),
  );
  await tester.pumpAndSettle();
}

void main() {
  test('검수 단계의 번호 순서와 아이 몫 분리 지점을 유지한다', () {
    final recipe = RecipeGuide.fromJson({
      'cooking_confirmed': false,
      'steps': {
        'common': [
          {'no': 2, 'text': '재료를 익혀요'},
          {'no': 1, 'text': '재료를 손질해요'},
        ],
        'split': {'after_step': 2, 'instruction': '아이 몫을 먼저 덜어요'},
        'adult': [
          {'no': 3, 'text': '어른 몫에 양념을 넣어요'},
        ],
        'child': [
          {'no': 3, 'text': '아이 몫을 그릇에 담아요'},
        ],
      },
    });

    expect(recipe.cookingConfirmed, isFalse);
    expect(recipe.steps.map((step) => step.spokenText), [
      '재료를 손질해요',
      '재료를 익혀요',
      '아이 몫 나누기. 아이 몫을 먼저 덜어요',
      '어른 몫. 어른 몫에 양념을 넣어요',
      '아이 몫. 아이 몫을 그릇에 담아요',
    ]);

    expect(RecipeGuide.fromJson({}).steps, isEmpty);
    expect(
      RecipeGuide.fromJson({
        'steps': {
          'split': {'after_step': 2, 'instruction': '아이 몫을 먼저 덜어요'},
          'common': [
            {'no': 1, 'text': '재료를 손질해요'},
          ],
        },
      }).steps,
      isEmpty,
    );
  });

  testWidgets('시험 기능이 꺼지면 조리 순서를 보여 주고 기기 기능을 호출하지 않는다', (tester) async {
    final device = _Device()..mock(tester);
    await _open(tester, enabled: false);
    expect(find.text('조리 순서'), findsOneWidget);
    expect(find.text('재생'), findsNothing);
    expect(device.commands, isEmpty);
    expect(device.wakeChanges, 0);
  });

  testWidgets('한 단계 읽은 뒤에만 지정된 다섯 가지 음성 명령을 받는다', (tester) async {
    final device = _Device()..mock(tester);
    final calls = <String>[];
    final recognitions = <Completer<String?>>[];
    final messenger = tester.binding.defaultBinaryMessenger;
    messenger.setMockMethodCallHandler(_voice, (call) async {
      calls.add(call.method);
      if (call.method != 'listen') return null;
      final recognition = Completer<String?>();
      recognitions.add(recognition);
      return recognition.future;
    });
    addTearDown(() => messenger.setMockMethodCallHandler(_voice, null));

    await _open(tester, enabled: true, voiceCommands: true);
    final start = find.text('음성으로 요리 시작');
    expect(
      tester.getTopLeft(start).dy,
      lessThan(tester.getTopLeft(find.text('필요한 재료')).dy),
    );
    await tester.tap(start);
    await tester.pumpAndSettle();
    final first = demoMoreMenus().first.steps;
    expect(calls, ['prepare']);
    expect(device.read, [first[0]]);

    final spoken = [first[0]];
    for (final (command, index) in [('다음 단계', 1), ('이전', 0), ('다시', 0), ('재생', 0)]) {
      device.utterance!.complete(1);
      await tester.pumpAndSettle();
      expect(calls.last, 'listen');
      recognitions.last.complete(command);
      await tester.pumpAndSettle();
      spoken.add(first[index]);
      expect(device.read, spoken);
      expect(find.text('${index + 1} / ${first.length}단계'), findsOneWidget);
    }

    device.utterance!.complete(1);
    await tester.pumpAndSettle();
    recognitions.last.complete('멈춰');
    await tester.pumpAndSettle();
    expect(recognitions, hasLength(5));
    expect(device.read, spoken);
    expect(find.text('음성으로 요리 시작'), findsOneWidget);
  });

  testWidgets('조리 화면이 백그라운드에 가면 음성 명령을 취소하고 늦은 결과를 버린다', (tester) async {
    final device = _Device()..mock(tester);
    final calls = <String>[];
    final recognition = Completer<String?>();
    final messenger = tester.binding.defaultBinaryMessenger;
    messenger.setMockMethodCallHandler(_voice, (call) async {
      calls.add(call.method);
      return call.method == 'listen' ? recognition.future : null;
    });
    addTearDown(() => messenger.setMockMethodCallHandler(_voice, null));

    await _open(tester, enabled: true, voiceCommands: true);
    await tester.tap(find.text('음성으로 요리 시작'));
    await tester.pumpAndSettle();
    device.utterance!.complete(1);
    await tester.pumpAndSettle();
    for (final state in [AppLifecycleState.inactive, AppLifecycleState.hidden, AppLifecycleState.paused]) {
      tester.binding.handleAppLifecycleStateChanged(state);
    }
    await tester.pumpAndSettle();
    recognition.complete('다음');
    await tester.pumpAndSettle();
    expect(calls, ['prepare', 'listen', 'cancel']);
    expect(device.read, [demoMoreMenus().first.steps.first]);
  });

  testWidgets('이동·재생·멈춤과 재생 중 다음 단계 선택은 현재 조리 순서를 따른다', (tester) async {
    final device = _Device()..mock(tester);
    await _open(tester, enabled: true);
    expect(find.text('음성으로 요리 시작'), findsNothing);
    final first = demoMoreMenus().first.steps;
    expect(find.text('1 / ${first.length}단계'), findsOneWidget);
    expect(device.wakeChanges, 1);

    await tester.tap(find.text('다음 단계'));
    await tester.pumpAndSettle();
    expect(find.text('2 / ${first.length}단계'), findsOneWidget);
    await tester.tap(find.text('재생'));
    await tester.pumpAndSettle();
    expect(device.read, [first[1]]);
    expect(device.selectedVoices, [
      {'name': 'local', 'locale': 'ko-KR'},
    ]);

    await tester.tap(find.text('멈춤'));
    await tester.pumpAndSettle();
    expect(device.commands.last, 'pause');
    expect(find.text('2 / ${first.length}단계'), findsOneWidget);
    await tester.tap(find.text('재생'));
    await tester.pumpAndSettle();
    expect(device.read, [first[1], first[1]]);

    await tester.tap(find.text('이전 단계'));
    await tester.pumpAndSettle();
    expect(device.read, [first[1], first[1], first[0]]);
    expect(find.text('1 / ${first.length}단계'), findsOneWidget);

    device.utterance!.complete(1);
    await tester.pumpAndSettle();
    expect(device.read.last, first[1]);

    for (final state in [
      AppLifecycleState.inactive,
      AppLifecycleState.hidden,
      AppLifecycleState.paused,
    ]) {
      tester.binding.handleAppLifecycleStateChanged(state);
    }
    await tester.pumpAndSettle();
    expect(device.commands.last, 'stop');
    expect(device.wakeChanges, 2);
    for (final state in [
      AppLifecycleState.hidden,
      AppLifecycleState.inactive,
      AppLifecycleState.resumed,
    ]) {
      tester.binding.handleAppLifecycleStateChanged(state);
    }
    await tester.pumpAndSettle();
    expect(device.wakeChanges, 3);
    expect(find.text('재생'), findsOneWidget);

    await tester.tap(find.text('재생'));
    await tester.pumpAndSettle();
    await tester.tap(find.textContaining('다음 레시피'));
    await tester.pumpAndSettle();
    expect(device.commands.last, 'stop');
    expect(
      find.text('1 / ${demoMoreMenus()[1].steps.length}단계'),
      findsOneWidget,
    );

    await tester.pumpWidget(const SizedBox.shrink());
    await tester.pump();
    expect(device.wakeChanges, 4);
  });

  testWidgets('기기에 설치된 한국어 음성이 없으면 네트워크 음성으로 읽지 않는다', (tester) async {
    final device = _Device()..mock(tester, localVoice: false);
    await _open(tester, enabled: true);
    await tester.tap(find.text('재생'));
    await tester.pumpAndSettle();
    expect(find.textContaining('기기의 한국어 음성을 사용할 수 없어요'), findsOneWidget);
    expect(device.read, isEmpty);
  });
}
