// 가족 구성원 사진(얼굴). 이 휴대폰에만 저장하고 서버·외부로 보내지 않는다.
// 서버에는 구성원 사진을 둘 곳이 없고(사진 유형은 냉장고·접시·식단표뿐), 아이 얼굴은 민감한 정보라
// 앱 저장 공간에만 둔다. 사진이 없으면 기존 그림(Avatar)을 보여 준다.
// - 저장 위치는 앱 캐시 폴더: Android 자동 백업(Google Drive)과 iOS iCloud 백업에 들어가지 않는다.
//   휴대폰 저장 공간이 부족하면 OS가 지울 수 있고, 그때는 기본 그림으로 돌아간다.
// - 로그아웃·세션 만료로 가구 정보를 비울 때 사진과 경로를 모두 지운다(Session → clearAll).
import 'dart:io';

import 'package:flutter/material.dart';
import 'package:image_picker/image_picker.dart';
import 'package:path_provider/path_provider.dart';
import 'package:shared_preferences/shared_preferences.dart';

import '../../core/art.dart';
import '../../core/theme.dart';
import '../../core/widgets.dart';

/// 가족 얼굴 사진 기능을 켤지. 기획서에 없는 기능이라 발표 빌드에서는 끄고 기본 그림만 쓴다(#487 R5 결정).
/// 켜려면 --dart-define=ONEEAT_MEMBER_PHOTO=true. 테스트는 이 값을 바꿔 확인한다.
bool memberPhotoEnabled = const bool.fromEnvironment('ONEEAT_MEMBER_PHOTO');

/// 구성원 ID → 이 휴대폰에 저장한 사진 파일 경로
class MemberPhotos extends ChangeNotifier {
  MemberPhotos._();
  static final instance = MemberPhotos._();

  static const _prefix = 'member_photo:';
  final Map<String, String> _paths = {};
  bool _loaded = false;

  /// 저장된 경로를 한 번 읽는다(저장소를 못 쓰면 사진 없이 그림만 보인다)
  Future<void> ensureLoaded() async {
    if (_loaded) return;
    _loaded = true;
    try {
      final p = await SharedPreferences.getInstance();
      for (final k in p.getKeys()) {
        if (!k.startsWith(_prefix)) continue;
        final path = p.getString(k);
        if (path != null && File(path).existsSync()) _paths[k.substring(_prefix.length)] = path;
      }
      notifyListeners();
    } catch (_) {
      // 테스트 등 저장소가 없는 환경
    }
  }

  String? pathOf(String memberId) => _paths[memberId];

  /// 사진 폴더: 백업에서 빠지는 앱 캐시 폴더 아래
  static Future<Directory> _dir() async => Directory('${(await getApplicationCacheDirectory()).path}/member_photos');

  /// 로그아웃·계정 전환: 이 휴대폰에 남은 가족 사진 파일과 경로를 모두 지운다
  Future<void> clearAll() async {
    _paths.clear();
    _loaded = false;
    notifyListeners();
    try {
      final p = await SharedPreferences.getInstance();
      for (final k in p.getKeys().where((k) => k.startsWith(_prefix)).toList()) {
        await p.remove(k);
      }
    } catch (_) {}
    try {
      final d = await _dir();
      if (d.existsSync()) d.deleteSync(recursive: true);
    } catch (_) {
      // 테스트 등 저장소가 없는 환경
    }
  }

  /// 고른 사진을 앱 저장 공간에 복사해 둔다. 이름에 시각을 붙여 화면 캐시가 옛 사진을 보여 주지 않게 한다.
  Future<void> save(String memberId, XFile file) async {
    final dir = await _dir();
    await dir.create(recursive: true);
    final dest = '${dir.path}/${memberId}_${DateTime.now().millisecondsSinceEpoch}.jpg';
    await File(file.path).copy(dest);
    final old = _paths[memberId];
    _paths[memberId] = dest;
    (await SharedPreferences.getInstance()).setString('$_prefix$memberId', dest);
    notifyListeners();
    if (old != null) _deleteQuietly(old);
  }

  /// 사진을 지우고 기본 그림으로 돌아간다
  Future<void> remove(String memberId) async {
    final old = _paths.remove(memberId);
    (await SharedPreferences.getInstance()).remove('$_prefix$memberId');
    notifyListeners();
    if (old != null) _deleteQuietly(old);
  }

  static void _deleteQuietly(String path) {
    try {
      File(path).deleteSync();
    } catch (_) {}
  }

  /// 테스트용: 경로를 직접 넣는다
  @visibleForTesting
  void debugSet(String memberId, String? path) {
    path == null ? _paths.remove(memberId) : _paths[memberId] = path;
    _loaded = true;
    notifyListeners();
  }
}

/// 구성원 얼굴: 등록한 사진이 있으면 동그란 사진, 없으면 기본 그림
class MemberFace extends StatelessWidget {
  const MemberFace({super.key, required this.memberId, required this.kind, this.size = 36});
  final String memberId;
  final String kind;
  final double size;

  @override
  Widget build(BuildContext context) {
    if (!memberPhotoEnabled) return Avatar(kind, size: size);
    final photos = MemberPhotos.instance..ensureLoaded();
    return ListenableBuilder(
      listenable: photos,
      builder: (context, _) {
        final path = photos.pathOf(memberId);
        if (path == null) return Avatar(kind, size: size);
        return ClipOval(
          child: Image.file(File(path), width: size, height: size, fit: BoxFit.cover, errorBuilder: (_, _, _) => Avatar(kind, size: size)),
        );
      },
    );
  }
}

/// 정보 수정 맨 위: 얼굴(사진 또는 그림)과 카메라 표시. 누르면 사진 찍기·앨범·기본 그림을 고른다.
class MemberFaceEditor extends StatelessWidget {
  const MemberFaceEditor({super.key, required this.memberId, required this.kind, this.enabled = true});
  final String memberId;
  final String kind;
  final bool enabled;

  Future<void> _choose(BuildContext context) async {
    final photos = MemberPhotos.instance;
    final has = photos.pathOf(memberId) != null;
    final pick = await showAppSheet<String>(context, builder: (c) {
      Widget opt(String label, String v) => Tap(
            label: label,
            onTap: () => Navigator.pop(c, v),
            child: Container(
              width: double.infinity,
              padding: const EdgeInsets.symmetric(vertical: 16),
              decoration: const BoxDecoration(border: Border(top: BorderSide(color: C.line))),
              child: Text(label, style: T.t16),
            ),
          );
      return Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.stretch, children: [
        Text('사진 등록', style: T.t22),
        const SizedBox(height: 4),
        Text('사진은 이 휴대폰에만 저장하고 서버로 보내지 않아요.', style: T.c13m),
        const SizedBox(height: 10),
        opt('사진 찍기', 'camera'),
        opt('앨범에서 고르기', 'gallery'),
        if (has) opt('기본 그림으로 바꾸기', 'remove'),
      ]);
    });
    if (pick == null) return;
    if (pick == 'remove') return photos.remove(memberId);
    try {
      final x = await ImagePicker().pickImage(
        source: pick == 'camera' ? ImageSource.camera : ImageSource.gallery,
        maxWidth: 512,
        maxHeight: 512,
        imageQuality: 85,
        preferredCameraDevice: CameraDevice.front,
      );
      if (x == null) return;
      await photos.save(memberId, x);
      showToast('사진을 등록했어요');
    } catch (_) {
      showToast('사진을 가져오지 못했어요. 권한을 확인해 주세요.');
    }
  }

  @override
  Widget build(BuildContext context) => Tap(
        label: '사진 등록',
        onTap: enabled ? () => _choose(context) : null,
        child: SizedBox(
          width: 76,
          height: 72,
          child: Stack(children: [
            MemberFace(memberId: memberId, kind: kind, size: 72),
            Positioned(
              right: 0,
              bottom: 0,
              child: Container(
                width: 28,
                height: 28,
                decoration: BoxDecoration(color: C.ink, shape: BoxShape.circle, border: Border.all(color: Colors.white, width: 2)),
                child: const Icon(Icons.photo_camera_rounded, size: 15, color: Colors.white),
              ),
            ),
          ]),
        ),
      );
}
