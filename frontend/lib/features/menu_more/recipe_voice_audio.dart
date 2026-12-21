// 오늘의 레시피 음성 모드: 서버가 Gemini로 만든 단계 음성을 받아 기기에 저장해 다시 쓴다.
// API 키는 서버에만 있다. 앱은 단계 번호만 보내고, 읽을 문장은 서버가 검수된 조리 단계로 만든다.
// 받지 못하면 null을 돌려주고, 읽기는 기기의 한국어 목소리로 넘어간다.
import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:audioplayers/audioplayers.dart';
import 'package:crypto/crypto.dart';
import 'package:http/http.dart' as http;
import 'package:path_provider/path_provider.dart';

import '../../core/api.dart';

/// 단계 음성 파일 경로. 받을 수 없으면 null(기기 목소리로 읽는다).
abstract class RecipeStepAudio {
  Future<String?> fileFor(int index, {String? cueSentence});
}

/// `GET /v1/households/{hid}/menus/{menu_id}/steps/{n}/voice?version=`
/// 받은 음성은 앱 캐시 폴더에 메뉴·버전·단계 이름으로 저장하고, 다음부터는 서버에 묻지 않는다.
class ServerRecipeStepAudio implements RecipeStepAudio {
  ServerRecipeStepAudio(
    this.api,
    this.hid,
    this.menuId,
    this.version, {
    http.Client? client,
    Future<Directory> Function()? folder,
    this.timeout = const Duration(seconds: 25),
  })  : _http = client ?? http.Client(),
        _folder = folder ?? getApplicationCacheDirectory;

  final ApiClient api;
  final String hid;
  final String menuId;
  final int version;
  final Duration timeout;
  final http.Client _http;
  final Future<Directory> Function() _folder;

  /// 서버에 음성 기능이 없거나 꺼져 있으면 이 메뉴에서는 더 묻지 않는다.
  bool _off = false;
  final _failed = <int>{};

  @override
  Future<String?> fileFor(int index, {String? cueSentence}) async {
    if (index < 0) return null;
    try {
      final dir = Directory('${(await _folder()).path}${Platform.pathSeparator}recipe_voice');
      // 익힘 기준을 읽는 음성은 문장 해시로 구분해 이전 버전의 음성을 재사용하지 않는다.
      final cueHash = cueSentence == null ? null : sha256.convert(utf8.encode(cueSentence)).toString();
      final suffix = cueHash == null ? '' : '_cue_$cueHash';
      final file = File('${dir.path}${Platform.pathSeparator}${menuId}_v${version}_${index + 1}$suffix.wav');
      if (await file.exists() && await file.length() > 44) return file.path;
      if (_off || _failed.contains(index)) return null;

      final token = await api.token();
      final res = await _http.get(
        Uri.parse('${api.baseUrl}/v1/households/$hid/menus/$menuId/steps/${index + 1}/voice')
            .replace(queryParameters: {'version': '$version'}),
        headers: {
          'Accept': 'audio/wav',
          if (token != null) 'Authorization': 'Bearer $token',
        },
      ).timeout(timeout);

      final body = res.bodyBytes;
      final isWav = body.length > 44 && String.fromCharCodes(body.sublist(0, 4)) == 'RIFF';
      if (res.statusCode != 200 || !isWav) {
        // 404(이 서버에 음성 API가 없음)·503(서버 음성 꺼짐)은 메뉴 단위로 멈춘다. 그 밖은 이 단계만.
        if (res.statusCode == 503 || (res.statusCode == 404 && !res.body.contains('RECIPE_STEP_NOT_FOUND'))) {
          _off = true;
        } else {
          _failed.add(index);
        }
        return null;
      }
      // 익힘 기준을 아직 읽지 않는 서버나 문장이 다른 경우 기기 음성으로 같은 단계를 읽는다.
      if (cueHash != null && res.headers['x-recipe-voice-sentence-sha256'] != cueHash) {
        _failed.add(index);
        return null;
      }

      await dir.create(recursive: true);
      final part = File('${file.path}.part');
      await part.writeAsBytes(body, flush: true);
      await part.rename(file.path);
      return file.path;
    } on Exception {
      _failed.add(index);
      return null;
    }
  }
}

/// 저장한 음성 파일 한 개를 끝까지 재생한다. stop()을 부르면 바로 끝난다.
abstract class RecipeClipPlayer {
  Future<void> play(String path);
  Future<void> stop();
  Future<void> dispose();
}

class DeviceClipPlayer implements RecipeClipPlayer {
  AudioPlayer? _player;
  StreamSubscription<void>? _complete;
  Completer<void>? _done;

  @override
  Future<void> play(String path) async {
    final player = _player ??= AudioPlayer();
    _complete ??= player.onPlayerComplete.listen((_) => _finish());
    final done = _done = Completer<void>();
    await player.play(DeviceFileSource(path));
    // 끝 신호를 못 받아도 조리 화면이 멈추지 않게 한다.
    await done.future.timeout(const Duration(minutes: 2), onTimeout: () {});
  }

  void _finish() {
    final done = _done;
    _done = null;
    if (done != null && !done.isCompleted) done.complete();
  }

  @override
  Future<void> stop() async {
    _finish();
    await _player?.stop();
  }

  @override
  Future<void> dispose() async {
    _finish();
    await _complete?.cancel();
    await _player?.dispose();
  }
}
