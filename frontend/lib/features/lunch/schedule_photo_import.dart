import 'dart:convert';

import 'package:shared_preferences/shared_preferences.dart';

import '../../core/api.dart';

/// 올렸지만 아직 급식 등록(imports)이 끝나지 않은 식단표 사진
class PendingSchedulePhoto {
  const PendingSchedulePhoto(this.institutionName, this.imageId);
  final String institutionName;
  final String imageId;
}

/// 식단표 사진 등록(그래프 C 시작): 사진 업로드 → `POST /school-meals/imports`.
/// 업로드가 성공한 뒤 imports 응답을 못 받으면(네트워크·429·503) 올린 이미지 ID와 기관명을 남겨 두고,
/// 다음 시도에서는 다시 업로드하지 않고 같은 입력(같은 요청 키)으로 imports만 보낸다.
/// 새 이미지 ID로 다시 등록하면 서버가 다른 작업을 만들 수 있기 때문이다(PR 269 리뷰).
///
/// 실연동은 [prefs]에 저장해 화면을 닫았다 열어도 이어 가고, 시연은 메모리에만 둔다(prefs null).
class SchedulePhotoImport {
  SchedulePhotoImport({this.prefs, required this.scope});
  final SharedPreferences? prefs;
  final String scope;
  PendingSchedulePhoto? _mem;
  bool _loaded = false;

  String get _key => 'schoolMealPhoto:$scope';

  PendingSchedulePhoto? get pending {
    if (!_loaded) {
      _loaded = true;
      final raw = prefs?.getString(_key);
      if (raw != null) {
        try {
          final j = jsonDecode(raw) as Map;
          _mem = PendingSchedulePhoto('${j['institution_name']}', '${j['image_id']}');
        } catch (_) {
          prefs?.remove(_key); // 형식이 깨진 값은 버리고 새 사진으로 시작한다
        }
      }
    }
    return _mem;
  }

  void _remember(PendingSchedulePhoto p) {
    _mem = p;
    _loaded = true;
    prefs?.setString(_key, jsonEncode({'institution_name': p.institutionName, 'image_id': p.imageId}));
  }

  /// 남겨 둔 사진을 버린다(등록 성공, 다시 보내도 소용없는 오류, 부모가 다른 사진을 고를 때).
  void clear() {
    _mem = null;
    _loaded = true;
    prefs?.remove(_key);
  }

  /// 등록 작업 ID를 돌려준다. [upload]가 null을 돌려주면(사진 선택 취소·업로드 거절) 등록하지 않고 null.
  /// 남겨 둔 사진이 있으면 [upload]를 부르지 않고, 그때 기관명으로 [register]만 다시 부른다.
  /// [register]의 오류는 그대로 던진다. 다시 보내야 결과를 알 수 있는 오류(`retryable`: 네트워크·429·502·503·504)만
  /// 사진을 남긴다. 출처 불일치·사진 없음처럼 결과가 확정된 오류는 버린다.
  /// 서버가 작업을 만들면 [onAccepted]로 작업 ID를 먼저 남긴 뒤 대기 사진을 정리한다(화면이 닫혀도 이어 가게).
  Future<String?> run(
    String institutionName, {
    required Future<String?> Function() upload,
    required Future<String> Function(String institutionName, String imageId) register,
    Future<void> Function(String jobId)? onAccepted,
  }) async {
    var p = pending;
    if (p == null) {
      final imageId = await upload();
      if (imageId == null) return null;
      p = PendingSchedulePhoto(institutionName, imageId);
      _remember(p);
    }
    try {
      final jobId = await register(p.institutionName, p.imageId);
      await onAccepted?.call(jobId);
      clear();
      return jobId;
    } on ApiException catch (e) {
      // 출처가 바뀜·사진 없음·입력 오류처럼 같은 요청을 다시 보내도 안 되는 경우는 새 사진으로 시작한다
      if (!e.retryable) clear();
      rethrow;
    }
  }
}
