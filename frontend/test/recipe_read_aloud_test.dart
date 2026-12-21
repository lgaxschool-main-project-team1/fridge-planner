import 'dart:async';

import 'package:flutter/foundation.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:mobile/core/widgets.dart';
import 'package:mobile/data/recipe_guide.dart';
import 'package:mobile/features/menu_more/menu_more_data.dart';
import 'package:mobile/features/menu_more/menu_more_screen.dart';
import 'package:mobile/features/menu_more/recipe_cook_view.dart' show WobblePlate, micNotice;
import 'package:mobile/features/menu_more/recipe_voice_commands.dart';
import 'package:mobile/features/menu_more/recipe_voice_parser.dart';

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

  /// 지금 읽는 문장을 끝까지 읽은 것으로 한다.
  Future<void> finish(WidgetTester tester) async {
    utterance!.complete(1);
    await tester.pumpAndSettle();
  }
}

/// 기기 음성 인식 흉내. listen을 부를 때마다 결과를 기다리는 자리를 하나 만든다.
class _Mic {
  _Mic(WidgetTester tester, {String? prepareError}) {
    final messenger = tester.binding.defaultBinaryMessenger;
    messenger.setMockMethodCallHandler(_voice, (call) async {
      calls.add(call.method);
      if (call.method == 'prepare' && prepareError != null) {
        throw PlatformException(code: prepareError);
      }
      if (call.method != 'listen') return null;
      final recognition = Completer<String?>();
      recognitions.add(recognition);
      return recognition.future;
    });
    addTearDown(() => messenger.setMockMethodCallHandler(_voice, null));
  }

  final calls = <String>[];
  final recognitions = <Completer<String?>>[];

  Future<void> say(WidgetTester tester, String phrase) async {
    recognitions.last.complete(phrase);
    await tester.pumpAndSettle();
  }
}

Future<void> _open(
  WidgetTester tester, {
  required bool enabled,
  bool voiceCommands = false,
  MenuMoreStore? menuStore,
}) async {
  tester.view.physicalSize = const Size(390, 1600);
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.reset);
  // 파형 애니메이션을 멈춰 pumpAndSettle이 끝나게 한다.
  tester.platformDispatcher.accessibilityFeaturesTestValue =
      const FakeAccessibilityFeatures(disableAnimations: true);
  addTearDown(tester.platformDispatcher.clearAccessibilityFeaturesTestValue);
  tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.resumed);
  final store = menuStore ?? MenuMoreStore();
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

final _first = demoMoreMenus().first;
String _sentence(int index) => spokenText(stepSentence(index, _first.steps[index]));
String _count(int index) => '${index + 1}/${_first.steps.length}';

Future<void> _tap(WidgetTester tester, Finder finder) async {
  await tester.tap(finder);
  await tester.pumpAndSettle();
}

Future<void> _toggleVoiceMode(WidgetTester tester) =>
    _tap(tester, find.byIcon(Icons.volume_up_outlined));

/// 조리 중 화면의 단계 줄(누르면 읽기). 화면 글자에는 줄바꿈 금지 문자가 들어 있어 이름표로 찾는다.
Finder _step(int index) => find.byWidgetPredicate(
      (widget) => widget is Tap && (widget.label?.startsWith('${index + 1}단계 ') ?? false),
    );

class _CueStore extends MenuMoreStore {
  @override
  RecipeGuide recipeGuide(MoreMenu menu) => const RecipeGuide(steps: [
        RecipeGuideStep('고기를 익혀요.', cues: ['속까지 완전히 익혀요.']),
        RecipeGuideStep('달걀을 익혀요.', cues: ['흰자와 노른자가 모두 굳을 때까지 익혀요.']),
      ]);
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
  });

  test('처음 요리하는 사람용 안내가 있으면 원문 대신 그 문장·제목·용어·팁을 쓴다', () {
    final recipe = RecipeGuide.fromJson({
      'steps': {
        'common': [
          {'no': 1, 'text': '오이는 어슷 썬다.'},
        ],
        'adult': [],
        'child': [
          {'no': 1, 'text': '덜어 담는다.'},
        ],
        'split': {'after_step': 1, 'instruction': '아이 몫을 먼저 덜어요'},
        'guide': {
          'steps': {
            'common': [
              {
                'no': 1,
                'title': '오이 썰기',
                'text': '오이를 비스듬히 썰어요.',
                'cues': ['고기는 속까지 완전히 익혀요.'],
                'terms': [
                  {'word': '어슷썰기', 'text': '비스듬하게 써는 것'},
                ],
              },
            ],
            'adult': [],
            'child': [
              {'no': 1, 'title': null, 'text': '그릇에 덜어 담아요.', 'terms': []},
            ],
          },
          'tip': '오이는 먹기 직전에 무쳐요.',
        },
      },
    });

    expect(recipe.steps.map((step) => step.spokenText), [
      '오이를 비스듬히 썰어요.\n고기는 속까지 완전히 익혀요.',
      '아이 몫 나누기. 아이 몫을 먼저 덜어요',
      '아이 몫. 그릇에 덜어 담아요.',
    ]);
    expect(recipe.steps.first.title, '오이 썰기');
    expect(recipe.steps.first.terms, ['어슷썰기: 비스듬하게 써는 것']);
    expect(recipe.steps.first.cues, ['고기는 속까지 완전히 익혀요.']);
    expect(recipe.steps.last.cues, isEmpty);
    expect(recipe.tip, '오이는 먹기 직전에 무쳐요.');
  });

  test('단계와 분리 지점이 맞지 않으면 안내하지 않는다', () {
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

  testWidgets('시험 기능이 꺼지면 기존 조리 순서를 보여 주고 기기 기능을 호출하지 않는다', (tester) async {
    final device = _Device()..mock(tester);
    await _open(tester, enabled: false);
    expect(find.text('조리 순서'), findsOneWidget);
    expect(find.text('음성 모드'), findsNothing);
    expect(device.commands, isEmpty);
    expect(device.wakeChanges, 0);
  });

  testWidgets('음성 모드를 켜면 모양만 바뀌고, 음성 모드로 시작하면 1단계를 일단계로 읽는다', (tester) async {
    final device = _Device()..mock(tester);
    await _open(tester, enabled: true);
    expect(find.text('오늘의 레시피'), findsOneWidget);
    expect(find.text('음성 모드'), findsOneWidget);
    expect(find.text('요리 마치기'), findsNothing);
    expect(device.wakeChanges, 1);

    await _toggleVoiceMode(tester);
    expect(find.text('음성 모드 켜짐'), findsOneWidget);
    expect(device.read, isEmpty);

    await _tap(tester, find.text('요리 시작'));
    expect(find.text(_count(0)), findsOneWidget);
    expect(device.read, [_sentence(0)]);
    expect(device.read.single, startsWith('일단계. '));
    expect(device.selectedVoices, [
      {'name': 'local', 'locale': 'ko-KR'},
    ]);
    expect(find.text('1단계 읽는 중'), findsOneWidget);

    // 음성 모드에서는 단계가 바뀌면 자동으로 읽는다.
    await _tap(tester, find.text('다음 단계'));
    expect(device.read, [_sentence(0), _sentence(1)]);
    expect(find.text(_count(1)), findsOneWidget);

    await tester.pumpWidget(const SizedBox.shrink());
    await tester.pump();
    expect(device.commands.last, 'stop');
    expect(device.wakeChanges, 2);
  });

  testWidgets('요리 중 현재 단계의 익힘 기준을 보여 주고 함께 읽는다(#488)', (tester) async {
    final device = _Device()..mock(tester);
    await _open(tester, enabled: true, menuStore: _CueStore());
    await _toggleVoiceMode(tester);
    await _tap(tester, find.text('요리 시작'));

    expect(find.text('익힘 기준'), findsOneWidget);
    expect(find.text('속까지 완전히 익혀요.'), findsOneWidget);
    expect(find.text('흰자와 노른자가 모두 굳을 때까지 익혀요.'), findsNothing);
    expect(device.read, ['일단계. 고기를 익혀요.\n속까지 완전히 익혀요.']);

    await _tap(tester, find.text('다음 단계'));
    expect(find.text('속까지 완전히 익혀요.'), findsNothing);
    expect(find.text('흰자와 노른자가 모두 굳을 때까지 익혀요.'), findsOneWidget);
    expect(device.read.last, '이단계. 달걀을 익혀요.\n흰자와 노른자가 모두 굳을 때까지 익혀요.');
  });

  testWidgets('음성 모드를 끄고 시작하면 읽지 않고, 단계를 누르면 현재 단계는 그대로 두고 읽는다', (tester) async {
    final device = _Device()..mock(tester);
    await _open(tester, enabled: true);
    await _tap(tester, find.text('요리 시작'));
    expect(device.read, isEmpty);
    expect(find.text('단계를 누르면 읽어드려요'), findsOneWidget);

    await _tap(tester, find.text('다음 단계'));
    expect(find.text(_count(1)), findsOneWidget);
    expect(device.read, isEmpty);

    await _tap(tester, _step(0));
    expect(device.read, [_sentence(0)]);
    expect(find.text(_count(1)), findsOneWidget);
    expect(find.text('1단계 읽는 중'), findsOneWidget);

    // 읽는 중인 단계를 다시 누르면 멈춘다.
    await _tap(tester, _step(0));
    expect(device.commands.last, 'stop');
    expect(find.text('단계를 누르면 읽어드려요'), findsOneWidget);
  });

  testWidgets('마지막 단계에서만 요리 마치기가 보이고, 완료 화면에서 레시피로 돌아간다', (tester) async {
    _Device().mock(tester);
    await _open(tester, enabled: true);
    await _tap(tester, find.text('요리 시작'));
    final last = _first.steps.length - 1;
    for (var k = 0; k < last; k++) {
      expect(find.text('요리 마치기'), findsNothing);
      await _tap(tester, find.text('다음 단계'));
    }
    expect(find.text(_count(last)), findsOneWidget);
    expect(find.text('요리 마치기'), findsOneWidget);

    await _tap(tester, find.text('요리 마치기'));
    expect(find.text('요리 완료!'), findsOneWidget);
    expect(find.text('맛있게 드세요!'), findsOneWidget);
    expect(find.byType(WobblePlate), findsOneWidget);

    await _tap(tester, find.text('레시피로 돌아가기'));
    expect(find.text('요리 시작'), findsOneWidget);
  });

  testWidgets('음성 명령은 Android와 iOS에서 똑같이 마이크를 확인하고 다음으로 넘어간다(#447)', (tester) async {
    final device = _Device()..mock(tester);
    final mic = _Mic(tester);
    await _open(tester, enabled: true, voiceCommands: true);

    await _toggleVoiceMode(tester);
    expect(mic.calls, ['prepare']);
    await _tap(tester, find.text('요리 시작'));
    expect(mic.calls.last, 'listen');
    expect(device.read, [_sentence(0)]);
    await device.finish(tester);

    await mic.say(tester, '다음');
    expect(find.text(_count(1)), findsOneWidget);
    expect(device.read.last, _sentence(1));
    await device.finish(tester);
    // 마이크 안내(토스트)가 사라질 때까지 기다린다.
    await tester.pump(const Duration(seconds: 6));
  }, variant: const TargetPlatformVariant({TargetPlatform.android, TargetPlatform.iOS}));

  testWidgets('읽는 도중에 말해도 멈춰·다음·이전이 바로 된다(앱 목소리와 섞여 들어와도)', (tester) async {
    final device = _Device()..mock(tester);
    final mic = _Mic(tester);
    await _open(tester, enabled: true, voiceCommands: true);
    await _toggleVoiceMode(tester);
    await _tap(tester, find.text('요리 시작'));
    expect(device.read, [_sentence(0)]);
    // 아직 1단계를 읽는 중이다(finish 전)
    final words0 = _sentence(0).split(' ');

    // 읽는 소리 + '다음' → 2단계로 넘어가 읽는다
    await mic.say(tester, '${words0.skip(1).take(2).join(' ')} 다음');
    expect(find.text(_count(1)), findsOneWidget);
    expect(device.read.last, _sentence(1));

    // 2단계를 읽는 도중 '이전' → 1단계로 돌아가 읽는다
    final words1 = _sentence(1).split(' ');
    await mic.say(tester, '${words1.skip(1).take(2).join(' ')} 이전');
    expect(find.text(_count(0)), findsOneWidget);
    expect(device.read.last, _sentence(0));

    // 읽는 도중 '멈춰' → 읽기를 멈춘다(단계는 그대로)
    final stops = device.commands.where((c) => c == 'stop').length;
    await mic.say(tester, '${words0.skip(1).take(2).join(' ')} 멈춰');
    expect(device.commands.where((c) => c == 'stop').length, greaterThan(stops));
    expect(find.text(_count(0)), findsOneWidget);

    await _tap(tester, find.text('끄기'));
    await tester.pump(const Duration(seconds: 6));
  });

  testWidgets('읽는 도중 화면의 다음 단계·이전 버튼을 누르면 읽기를 끊고 그 단계를 읽는다', (tester) async {
    final device = _Device()..mock(tester);
    await _open(tester, enabled: true);
    await _toggleVoiceMode(tester);
    await _tap(tester, find.text('요리 시작'));
    expect(device.read, [_sentence(0)]);
    await _tap(tester, find.text('다음 단계'));
    expect(find.text(_count(1)), findsOneWidget);
    expect(device.read.last, _sentence(1));
    expect(device.commands, contains('stop'));
    await _tap(tester, find.text('이전'));
    expect(find.text(_count(0)), findsOneWidget);
    expect(device.read.last, _sentence(0));
    await tester.pump(const Duration(seconds: 6));
  });

  testWidgets('음성 명령: 다음은 넘어가고, 1단계 읽어줘는 현재 단계를 두고 읽으며, 앱 목소리는 무시한다', (tester) async {
    final device = _Device()..mock(tester);
    final mic = _Mic(tester);
    await _open(tester, enabled: true, voiceCommands: true);

    await _toggleVoiceMode(tester);
    // 권한은 음성 모드를 켤 때(마이크 안내 후) 확인하고, 듣기는 요리를 시작한 뒤에만 한다.
    expect(mic.calls, ['prepare']);
    expect(device.read, isEmpty);

    await _tap(tester, find.text('요리 시작'));
    expect(mic.calls.last, 'listen');
    expect(device.read, [_sentence(0)]);

    // 앱이 읽는 소리를 마이크가 들어도 명령으로 받지 않는다.
    await mic.say(tester, _sentence(0));
    expect(device.read, [_sentence(0)]);
    expect(find.text(_count(0)), findsOneWidget);
    await device.finish(tester);
    expect(find.text('다음 명령을 기다리고 있어요'), findsOneWidget);

    await mic.say(tester, '다음');
    expect(find.text(_count(1)), findsOneWidget);
    expect(device.read.last, _sentence(1));
    await device.finish(tester);

    await mic.say(tester, '1단계 읽어줘');
    expect(device.read.last, _sentence(0));
    expect(find.text(_count(1)), findsOneWidget);
    await device.finish(tester);

    await mic.say(tester, '9단계 읽어줘');
    expect(device.read.last, spokenText('${_first.steps.length}단계까지 있어요'));

    await mic.say(tester, '그만');
    expect(device.commands.last, 'stop');
    expect(find.text(_count(1)), findsOneWidget);

    await mic.say(tester, '다시');
    expect(device.read.last, _sentence(0), reason: '미리 들은 마지막 단계를 다시 읽는다');
    await device.finish(tester);
    await mic.say(tester, '다시 읽어줘');
    expect(device.read.last, _sentence(0));
    await device.finish(tester);
    await mic.say(tester, '지금 단계 다시 읽어줘');
    expect(device.read.last, _sentence(1));
    await device.finish(tester);
    await mic.say(tester, '3단계');
    expect(device.read.last, _sentence(2));
    await device.finish(tester);
    await mic.say(tester, '멈춰');
    expect(find.text('잠시 쉬고 있어요'), findsNothing);
    expect(find.text('다음 명령을 기다리고 있어요'), findsOneWidget);
    await mic.say(tester, '2단계 읽어줘');
    expect(device.read.last, _sentence(1));

    // 끄면 듣기를 멈춘다.
    await _tap(tester, find.text('끄기'));
    expect(mic.calls.last, 'cancel');
    expect(find.text('단계를 누르면 읽어드려요'), findsOneWidget);
    await tester.pump(const Duration(seconds: 3));
  });

  testWidgets('음성 명령 플래그가 꺼지면 음성 모드를 켜고 요리를 시작해도 마이크를 요청하지 않는다(#447)', (tester) async {
    final device = _Device()..mock(tester);
    final mic = _Mic(tester);
    await _open(tester, enabled: true);

    await _toggleVoiceMode(tester);
    expect(find.text('음성 모드 켜짐'), findsOneWidget);
    expect(find.text(micNotice), findsNothing);
    await _tap(tester, find.text('요리 시작'));
    expect(device.read, [_sentence(0)]);
    await device.finish(tester);
    expect(mic.calls, isEmpty, reason: '플래그가 꺼지면 마이크 권한 요청(prepare)도 듣기(listen)도 부르지 않는다');
  });

  testWidgets('마이크 거절 안내는 iOS에서 음성 인식 권한도 함께 말한다(#453 리뷰)', (tester) async {
    _Mic(tester, prepareError: 'microphone_denied');
    final v = RecipeVoiceCommands();
    addTearDown(v.dispose);
    expect(await v.prepare(), isFalse);
    expect(
      v.message,
      defaultTargetPlatform == TargetPlatform.iOS
          ? '화면 버튼으로 계속할 수 있어요. 음성 명령을 쓰려면 휴대폰 설정에서 마이크와 음성 인식을 허용해 주세요.'
          : '화면 버튼으로 계속할 수 있어요. 음성 명령을 쓰려면 휴대폰 설정에서 마이크를 허용해 주세요.',
    );
  }, variant: const TargetPlatformVariant({TargetPlatform.android, TargetPlatform.iOS}));

  testWidgets('마이크를 거절해도 손으로 끝까지 진행할 수 있다', (tester) async {
    final device = _Device()..mock(tester);
    final mic = _Mic(tester, prepareError: 'microphone_denied');
    await _open(tester, enabled: true, voiceCommands: true);

    await _toggleVoiceMode(tester);
    expect(find.text('음성 모드 켜짐'), findsOneWidget);
    await _tap(tester, find.text('요리 시작'));
    expect(mic.calls, ['prepare']);
    expect(device.read, [_sentence(0)]);
    await device.finish(tester);
    expect(find.text('마이크가 꺼져 있어요'), findsOneWidget);

    await _tap(tester, _step(0));
    expect(device.read.last, _sentence(0));
    await device.finish(tester);
    for (var k = 0; k < _first.steps.length; k++) {
      await _tap(tester, find.text(k == _first.steps.length - 1 ? '요리 마치기' : '다음 단계'));
      if (device.utterance case final current? when !current.isCompleted) await device.finish(tester);
    }
    expect(find.text('요리 완료!'), findsOneWidget);
    expect(mic.calls, ['prepare']);
    // 마이크 거절 안내(토스트)가 사라질 때까지 기다린다.
    await tester.pump(const Duration(seconds: 3));
  });

  testWidgets('화면이 백그라운드에 가면 읽기와 듣기를 멈추고 늦은 결과를 버리며, 돌아오면 다시 듣는다', (tester) async {
    final device = _Device()..mock(tester);
    final mic = _Mic(tester);
    await _open(tester, enabled: true, voiceCommands: true);
    await _toggleVoiceMode(tester);
    await _tap(tester, find.text('요리 시작'));
    expect(device.read, [_sentence(0)]);

    for (final state in [AppLifecycleState.inactive, AppLifecycleState.hidden, AppLifecycleState.paused]) {
      tester.binding.handleAppLifecycleStateChanged(state);
    }
    await tester.pumpAndSettle();
    expect(mic.calls.last, 'cancel');
    expect(device.commands.last, 'stop');
    expect(device.wakeChanges, 2);

    final late = mic.recognitions.last;
    late.complete('다음');
    await tester.pumpAndSettle();
    expect(find.text(_count(0)), findsOneWidget);
    expect(device.read, [_sentence(0)]);

    for (final state in [AppLifecycleState.hidden, AppLifecycleState.inactive, AppLifecycleState.resumed]) {
      tester.binding.handleAppLifecycleStateChanged(state);
    }
    await tester.pumpAndSettle();
    expect(mic.calls.sublist(mic.calls.length - 2), ['prepare', 'listen']);
    expect(device.wakeChanges, 3);
    await tester.pump(const Duration(seconds: 3));
  });

  testWidgets('기기에 설치된 한국어 음성이 없으면 네트워크 음성으로 읽지 않는다', (tester) async {
    final device = _Device()..mock(tester, localVoice: false);
    await _open(tester, enabled: true);
    await _tap(tester, find.text('요리 시작'));
    await _tap(tester, _step(0));
    expect(find.text('이 기기에 한국어 음성이 없어 읽을 수 없어요'), findsOneWidget);
    expect(device.read, isEmpty);
  });
}
