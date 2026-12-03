import 'dart:io';

import '../core/api.dart';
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
    const action = 'household:create';
    final j = await c.post('/v1/households', body: {'display_name': displayName}, idem: keys.keyFor(action));
    keys.done(action);
    return '${j['household_id']}';
  }

  Future<HouseholdDetail> household(String hid) async => HouseholdDetail.fromJson(await c.get('/v1/households/$hid'));

  Future<(String token, DateTime? expiresAt)> createInvitation(String hid) async {
    final action = 'invite:$hid';
    final j = await c.post('/v1/households/$hid/invitations', body: {'role': 'member'}, idem: keys.keyFor(action));
    keys.done(action);
    return ('${j['token']}', DateTime.tryParse('${j['expires_at']}'));
  }

  Future<String> acceptInvitation(String token) async {
    final action = 'invite-accept:${token.hashCode}';
    final j = await c.post('/v1/invitations/accept', body: {'token': token}, idem: keys.keyFor(action));
    keys.done(action);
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
    final j = await c.upload('/v1/households/$hid/images',
        fields: {'image_type': type}, file: file, idem: keys.keyFor(action), contentType: ct);
    keys.done(action);
    return '${j['image_id']}';
  }

  Future<String> imageUrl(String hid, String imageId) => c.signedImageUrl('/v1/households/$hid/images/$imageId/content');
  Future<void> deleteImage(String hid, String imageId) => c.delete('/v1/households/$hid/images/$imageId');

  // ── 작업(#210) ──
  Future<JobSnapshot> job(String hid, String jobId) async => JobSnapshot.fromJson(await c.get('/v1/households/$hid/jobs/$jobId'));

  /// 같은 확인(작업·버전·종류·내용)의 재시도에는 같은 키를 쓴다. 내용이 바뀌면 새 키.
  Future<JobSnapshot> respond(String hid, JobSnapshot job, String type, Json data) async {
    final action = 'respond:${job.jobId}:${job.version}:$type:${_canon(data)}';
    try {
      final j = await c.post('/v1/households/$hid/jobs/${job.jobId}/responses',
          body: {'expected_version': job.version, 'type': type, 'data': data},
          idem: keys.keyFor(action),
          timeout: ApiClient.slowTimeout);
      keys.done(action);
      return JobSnapshot.fromJson(j);
    } on ApiException catch (e) {
      if (!e.retryable) keys.done(action);
      rethrow;
    }
  }

  // ── 저녁 계획(#211) ──
  Future<String> startDinnerPlan(String hid, String mealDate, {String? adultLunch, String? adultGoal}) async {
    final action = 'dinner:start:$hid:$mealDate';
    try {
      final j = await c.post('/v1/households/$hid/dinner-plans',
          body: {'meal_date': mealDate, 'adult_lunch': adultLunch, 'adult_goal': adultGoal},
          idem: keys.keyFor(action),
          timeout: ApiClient.slowTimeout);
      keys.done(action);
      return '${j['job_id']}';
    } on ApiException catch (e) {
      if (!e.retryable) keys.done(action);
      rethrow;
    }
  }

  Future<(List<DinnerPlanItem>, String?)> dinnerPlans(String hid, {String? start, String? end, int limit = 20, String? cursor}) async {
    final j = await c.get('/v1/households/$hid/dinner-plans',
        query: {'start_date': start, 'end_date': end, 'limit': '$limit', 'cursor': cursor});
    return ([for (final x in (j['items'] as List)) DinnerPlanItem.fromJson(Json.from(x as Map))], j['next_cursor'] as String?);
  }

  Future<DinnerPlanDetail> dinnerPlan(String hid, String planId) async =>
      DinnerPlanDetail.fromJson(await c.get('/v1/households/$hid/dinner-plans/$planId'));
}

String _canon(Object? v) {
  if (v is Map) {
    final keys = v.keys.map((e) => '$e').toList()..sort();
    return '{${keys.map((k) => '$k:${_canon(v[k])}').join(',')}}';
  }
  if (v is List) return '[${v.map(_canon).join(',')}]';
  return '$v';
}
