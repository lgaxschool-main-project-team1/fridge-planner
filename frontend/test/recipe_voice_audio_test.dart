import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:crypto/crypto.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:mobile/core/api.dart';
import 'package:mobile/data/recipe_guide.dart';
import 'package:mobile/features/menu_more/recipe_narration.dart';
import 'package:mobile/features/menu_more/recipe_voice_audio.dart';

final _wav = Uint8List.fromList([...'RIFF'.codeUnits, ...List.filled(60, 1)]);

ApiClient _api() => ApiClient(
      baseUrl: 'https://api.test/api',
      token: () async => 'token-1',
      onUnauthorized: (_) {},
    );

class _Clips implements RecipeClipPlayer {
  final played = <String>[];
  Completer<void>? playing;
  bool fail = false;

  @override
  Future<void> play(String path) async {
    if (fail) throw PlatformException(code: 'broken');
    played.add(path);
    await (playing = Completer<void>()).future;
  }

  @override
  Future<void> stop() async {
    if (playing case final current? when !current.isCompleted) current.complete();
  }

  @override
  Future<void> dispose() async {}
}

class _Audio implements RecipeStepAudio {
  _Audio(this.path);
  final String? path;
  final asked = <int>[];

  @override
  Future<String?> fileFor(int index, {String? cueSentence}) async {
    asked.add(index);
    return path;
  }
}

void main() {
  late Directory temp;
  setUp(() => temp = Directory.systemTemp.createTempSync('recipe_voice_test'));
  tearDown(() => temp.deleteSync(recursive: true));

  group('서버 단계 음성', () {
    test('익힘 기준을 읽은 문장 해시가 일치할 때만 새 음성을 저장한다', () async {
      const sentence = '일단계. 고기를 익혀요.\n속까지 완전히 익혀요.';
      final digest = sha256.convert(utf8.encode(sentence)).toString();
      var count = 0;
      final audio = ServerRecipeStepAudio(
        _api(),
        'h1',
        'F1',
        1,
        client: MockClient((_) async {
          count++;
          return http.Response.bytes(_wav, 200, headers: {'x-recipe-voice-sentence-sha256': digest});
        }),
        folder: () async => temp,
      );
      final old = await audio.fileFor(0);
      final withCue = await audio.fileFor(0, cueSentence: sentence);
      expect(withCue, isNotNull);
      expect(withCue, isNot(old));
      expect(await audio.fileFor(0, cueSentence: sentence), withCue);
      expect(count, 2);
    });

    test('익힘 기준 음성을 지원하지 않는 서버의 음성 대신 기기 읽기로 넘어간다', () async {
      final audio = ServerRecipeStepAudio(
        _api(),
        'h1',
        'F1',
        1,
        client: MockClient((_) async => http.Response.bytes(_wav, 200)),
        folder: () async => temp,
      );
      expect(await audio.fileFor(0, cueSentence: '일단계. 고기를 익혀요.\n속까지 익혀요.'), isNull);
    });

    test('받은 음성을 저장하고 다음에는 서버에 묻지 않는다', () async {
      final requests = <http.Request>[];
      final audio = ServerRecipeStepAudio(
        _api(),
        'h1',
        'F3065',
        3,
        client: MockClient((request) async {
          requests.add(request);
          return http.Response.bytes(_wav, 200, headers: {'content-type': 'audio/wav'});
        }),
        folder: () async => temp,
      );

      final first = await audio.fileFor(0);
      final again = await audio.fileFor(0);

      expect(first, isNotNull);
      expect(again, first);
      expect(File(first!).readAsBytesSync(), _wav);
      expect(requests, hasLength(1));
      expect(requests.single.url.toString(),
          'https://api.test/api/v1/households/h1/menus/F3065/steps/1/voice?version=3');
      expect(requests.single.headers['Authorization'], 'Bearer token-1');
    });

    test('서버 음성이 꺼져 있으면(503) 이 메뉴에서는 더 묻지 않는다', () async {
      var count = 0;
      final audio = ServerRecipeStepAudio(
        _api(),
        'h1',
        'F1',
        1,
        client: MockClient((_) async {
          count++;
          return http.Response('{"error":{"code":"RECIPE_VOICE_UNAVAILABLE"}}', 503);
        }),
        folder: () async => temp,
      );

      expect(await audio.fileFor(0), isNull);
      expect(await audio.fileFor(1), isNull);
      expect(count, 1);
    });

    test('한 단계가 실패해도 다른 단계는 받는다', () async {
      final asked = <String>[];
      final audio = ServerRecipeStepAudio(
        _api(),
        'h1',
        'F1',
        1,
        client: MockClient((request) async {
          asked.add(request.url.path);
          return request.url.path.contains('/steps/1/')
              ? http.Response('{}', 500)
              : http.Response.bytes(_wav, 200);
        }),
        folder: () async => temp,
      );

      expect(await audio.fileFor(0), isNull);
      expect(await audio.fileFor(0), isNull);
      expect(await audio.fileFor(1), isNotNull);
      expect(asked, hasLength(2));
    });

    test('네트워크 오류면 null을 돌려준다', () async {
      final audio = ServerRecipeStepAudio(
        _api(),
        'h1',
        'F1',
        1,
        client: MockClient((_) async => throw const SocketException('offline')),
        folder: () async => temp,
      );
      expect(await audio.fileFor(0), isNull);
    });
  });

  group('읽어주기', () {
    const tts = MethodChannel('flutter_tts');
    final steps = [const RecipeGuideStep('미역을 불려요.')];
    late List<String> spoken;

    setUp(() {
      spoken = [];
      TestWidgetsFlutterBinding.ensureInitialized();
      TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger.setMockMethodCallHandler(tts, (call) async {
        if (call.method == 'getVoices') {
          return [
            {'name': 'local', 'locale': 'ko-KR', 'network_required': '0'},
          ];
        }
        if (call.method == 'speak') spoken.add('${call.arguments}');
        return 1;
      });
    });
    tearDown(() =>
        TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger.setMockMethodCallHandler(tts, null));

    test('서버 음성이 있으면 그 파일을 재생하고 기기 목소리는 쓰지 않는다', () async {
      final clips = _Clips();
      final narration = RecipeNarration(player: clips);
      final reading = narration.read(0, steps, audio: _Audio('/cache/step1.wav'));
      await pumpEventQueue();

      expect(clips.played, ['/cache/step1.wav']);
      expect(narration.reading, 0);
      await clips.stop();
      await reading;

      expect(spoken, isEmpty);
      expect(narration.speaking, isFalse);
    });

    test('서버 음성을 못 받으면 기기 목소리로 읽는다', () async {
      final clips = _Clips();
      final narration = RecipeNarration(player: clips);
      await narration.read(0, steps, audio: _Audio(null));

      expect(clips.played, isEmpty);
      expect(spoken.single, contains('일단계. 미역을 불려요.'));
    });

    test('재생이 실패하면 기기 목소리로 읽는다', () async {
      final clips = _Clips()..fail = true;
      final narration = RecipeNarration(player: clips);
      await narration.read(0, steps, audio: _Audio('/cache/broken.wav'));

      expect(spoken.single, contains('일단계'));
    });

    test('멈추면 재생을 끝내고 기기 목소리로 넘어가지 않는다', () async {
      final clips = _Clips();
      final narration = RecipeNarration(player: clips);
      final reading = narration.read(0, steps, audio: _Audio('/cache/step1.wav'));
      await pumpEventQueue();

      narration.stop();
      await reading;
      await pumpEventQueue();

      expect(clips.playing!.isCompleted, isTrue);
      expect(spoken, isEmpty);
      expect(narration.speaking, isFalse);
    });
  });
}
