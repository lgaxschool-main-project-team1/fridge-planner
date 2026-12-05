import 'dart:io';

import '../core/api.dart';
import 'meal_record_models.dart';
import 'models.dart';

/// 운영 OpenAPI의 업무 경로. 기본 URL은 `https://oneeat.duckdns.org/api`(Nginx가 `/api`를 떼고 FastAPI `/v1`로 전달).
class OneEatApi {
  OneEatApi(this.c, this.keys);
  final ApiClient c;
  final IdempotencyKeys keys;

  // ── 인증(#215) ──
  Future<String> kakaoChallenge() async => '${(await c.post('/v1/auth/kakao/challenge', auth: false))['nonce']}';
  Future<(String token, int expiresIn)> kakaoLogin(String idToken, String nonce) async {
    final j = await c.post('/v1/auth/kakao', body: {'id_token': idToken, 'nonce': nonce}, auth: false);
    return ('${j['access_token']}', (j['expires_in'] as num?)?.toInt() ?? 900);
  }

  Future<Me> me() async => Me.fromJson(await c.get('/v1/me'));

  // ── 가구(#208) ──
  /// 같은 동작 재시도는 같은 키(새 키면 가구가 하나 더 생긴다).
  Future<String> createHousehold(String displayName) async {
    final j = await _once('household:create:${stableHash(displayName)}',
        (k) => c.post('/v1/households', body: {'display_name': displayName}, idem: k));
    return '${j['household_id']}';
  }

  Future<HouseholdDetail> household(String hid) async => HouseholdDetail.fromJson(await c.get('/v1/households/$hid'));

  Future<(String token, DateTime? expiresAt)> createInvitation(String hid) async {
    final j = await _once('invite:$hid:member', (k) => c.post('/v1/households/$hid/invitations', body: {'role': 'member'}, idem: k));
    return ('${j['token']}', DateTime.tryParse('${j['expires_at']}'));
  }

  Future<String> acceptInvitation(String token) async {
    // 초대 토큰은 기기에 저장하지 않고 해시만 키 이름에 쓴다.
    final j = await _once('invite-accept:${stableHash(token)}', (k) => c.post('/v1/invitations/accept', body: {'token': token}, idem: k));
    return '${j['household_id']}';
  }

  Future<void> revokeMember(String hid, String memberId) => c.delete('/v1/households/$hid/members/$memberId');

  // ── 동의·프로필(#214) ──
  Future<Consents> consents(String hid) async => Consents.fromJson(await c.get('/v1/households/$hid/consents'));
  Future<Consents> putConsents(String hid, Json body) async =>
      Consents.fromJson(await c.put('/v1/households/$hid/consents', body: body));
  Future<Profile> profile(String hid) async => Profile.fromJson(await c.get('/v1/households/$hid/profile'));
  Future<Profile> patchProfile(String hid, Json body) async =>
      Profile.fromJson(await c.patch('/v1/households/$hid/profile', body: body));

  // ── 사진(#209) ──
  Future<String> uploadImage(String hid, {required String type, required File file, required String action}) async {
    final lower = file.path.toLowerCase();
    final ct = lower.endsWith('.png') ? 'image/png' : 'image/jpeg';
    final j = await _once(action,
        (k) => c.upload('/v1/households/$hid/images', fields: {'image_type': type}, file: file, idem: k, contentType: ct));
    return '${j['image_id']}';
  }

  Future<String> imageUrl(String hid, String imageId) => c.signedImageUrl('/v1/households/$hid/images/$imageId/content');
  Future<void> deleteImage(String hid, String imageId) => c.delete('/v1/households/$hid/images/$imageId');

  // ── 작업(#210) ──
  Future<JobSnapshot> job(String hid, String jobId) async => JobSnapshot.fromJson(await c.get('/v1/households/$hid/jobs/$jobId'));

  /// 같은 확인(작업·버전·종류·내용)의 재시도에는 같은 키를 쓴다. 내용이 바뀌면 새 키.
  Future<JobSnapshot> respond(String hid, JobSnapshot job, String type, Json data) async {
    final j = await _once(
        'respond:${job.jobId}:${job.version}:$type:${stableHash(_canon(data))}',
        (k) => c.post('/v1/households/$hid/jobs/${job.jobId}/responses',
            body: {'expected_version': job.version, 'type': type, 'data': data}, idem: k, timeout: ApiClient.slowTimeout));
    return JobSnapshot.fromJson(j);
  }

  // ── 도전 채소(#213, R6 #233) ──
  /// 부모만 조회한다. 검색은 채소 이름 기준이며 더 보기는 options.next_offset으로 이어 받는다.
  Future<ChallengeOverview> challenge(String hid, {String? query, int offset = 0, int limit = 20}) async =>
      ChallengeOverview.fromJson(await c.get('/v1/households/$hid/challenge', query: {
        'query': (query == null || query.trim().isEmpty) ? null : query.trim(),
        'offset': '$offset',
        'limit': '$limit',
      }));

  /// 첫 선택·교체 확정 때만 보낸다('나중에'·거절은 보내지 않음). 같은 확정의 재시도는 같은 키를 쓴다.
  Future<ChallengeSettings> putChallenge(String hid, String vegetable, int expectedVersion) async {
    final j = await _once('challenge:put:$hid:$expectedVersion:${stableHash(vegetable)}',
        (k) => c.put('/v1/households/$hid/challenge', body: {'vegetable': vegetable, 'expected_version': expectedVersion}, idem: k));
    return ChallengeSettings.fromJson(Json.from(j as Map));
  }

  // ── 접시 달력·주간 균형(#114, R6 PR 270): 가구 구성원이 아이별로 읽기만 한다 ──
  /// [month]는 'YYYY-MM'. 그달 날짜 전체를 오름차순으로 받는다.
  Future<PlateCalendar> plateCalendar(String hid, String childId, String month) async => PlateCalendar.fromJson(
      Json.from(await c.get('/v1/households/$hid/plate-calendar', query: {'child_id': childId, 'month': month}) as Map));

  /// [weekStart]('YYYY-MM-DD')부터 7일. KST 오늘까지의 기록된 끼니만 센다.
  Future<WeeklyBalance> weeklyBalance(String hid, String childId, String weekStart) async => WeeklyBalance.fromJson(
      Json.from(await c.get('/v1/households/$hid/weekly-balance', query: {'child_id': childId, 'week_start': weekStart}) as Map));

  // ── 저녁 계획(#211) ──
  /// [skipChallenge]는 부모의 '오늘은 도전 쉬기'(#213). true일 때만 본문에 넣어, 평소 요청은 이전과 같은 본문을 유지한다.
  Future<String> startDinnerPlan(String hid, String mealDate, {String? adultLunch, String? adultGoal, bool skipChallenge = false}) async {
    final body = {
      'meal_date': mealDate,
      'adult_lunch': adultLunch,
      'adult_goal': adultGoal,
      if (skipChallenge) 'skip_challenge_today': true,
    };
    final j = await _once('dinner:start:$hid:${stableHash(_canon(body))}',
        (k) => c.post('/v1/households/$hid/dinner-plans', body: body, idem: k, timeout: ApiClient.slowTimeout));
    return '${j['job_id']}';
  }

  Future<(List<DinnerPlanItem>, String?)> dinnerPlans(String hid, {String? start, String? end, int limit = 20, String? cursor}) async {
    final j = await c.get('/v1/households/$hid/dinner-plans',
        query: {'start_date': start, 'end_date': end, 'limit': '$limit', 'cursor': cursor});
    return ([for (final x in (j['items'] as List)) DinnerPlanItem.fromJson(Json.from(x as Map))], j['next_cursor'] as String?);
  }

  Future<DinnerPlanDetail> dinnerPlan(String hid, String planId) async =>
      DinnerPlanDetail.fromJson(await c.get('/v1/households/$hid/dinner-plans/$planId'));
}

extension on OneEatApi {
  /// 버튼 동작 하나에 요청 키 하나. 응답을 못 받았거나(네트워크) 서버가 잠시 못 받으면(429·503·처리 중) 키를 남겨
  /// 같은 요청을 같은 키로 다시 보낸다. 성공하거나 다시 보내도 결과가 같은 오류(409·422 등)면 키를 지운다.
  /// 키 이름에 입력값의 해시를 넣어, 입력을 바꾸면 새 키가 된다(같은 키·다른 입력 409 방지).
  Future<dynamic> _once(String action, Future<dynamic> Function(String key) call) async {
    try {
      final r = await call(keys.keyFor(action));
      keys.done(action);
      return r;
    } on ApiException catch (e) {
      if (!e.retryable) keys.done(action);
      rethrow;
    }
  }
}

/// 실행마다 같은 값이 나오는 32비트 FNV-1a 해시(String.hashCode는 실행 간 같다는 보장이 없음)
String stableHash(String s) {
  var h = 0x811c9dc5;
  for (final b in s.codeUnits) {
    h ^= b;
    h = (h * 0x01000193) & 0xffffffff;
  }
  return h.toRadixString(16).padLeft(8, '0');
}

String _canon(Object? v) {
  if (v is Map) {
    final keys = v.keys.map((e) => '$e').toList()..sort();
    return '{${keys.map((k) => '$k:${_canon(v[k])}').join(',')}}';
  }
  if (v is List) return '[${v.map(_canon).join(',')}]';
  return '$v';
}
