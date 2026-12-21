import 'dart:io';

import 'package:shared_preferences/shared_preferences.dart';

import '../core/api.dart';
import 'meal_record_models.dart';
import 'models.dart';
import 'school_meal_models.dart';

/// 로그인·갱신 응답. 갱신 토큰이 없는 이전 서버 응답이면 [refreshToken]은 null이다.
class AuthTokens {
  AuthTokens(this.accessToken, this.expiresIn, this.refreshToken);
  factory AuthTokens.fromJson(dynamic j) {
    final access = j is Map ? j['access_token'] : null;
    // 액세스 토큰이 없거나 문자열이 아니면 'null' 같은 값을 토큰으로 저장하지 않는다(#379 리뷰).
    if (access is! String || access.isEmpty) {
      throw ApiException(0, code: invalidTokenResponseCode, message: '로그인 응답을 확인하지 못했어요. 잠시 후 다시 시도해 주세요.');
    }
    final refresh = j['refresh_token'];
    return AuthTokens(access, (j['expires_in'] as num?)?.toInt() ?? 900, refresh is String ? refresh : null);
  }
  final String accessToken;
  final int expiresIn;
  final String? refreshToken;
}

/// 운영 OpenAPI의 업무 경로. 기본 URL은 `https://oneeat.duckdns.org/api`(Nginx가 `/api`를 떼고 FastAPI `/v1`로 전달).
class OneEatApi {
  OneEatApi(this.c, this.keys, {SharedPreferences? stockPreferences}) : _stockPreferences = stockPreferences;
  final ApiClient c;
  final IdempotencyKeys keys;
  final SharedPreferences? _stockPreferences;
  final Map<String, int> _stockRevisions = {};
  int stockRevision(String hid) => _stockRevisions[hid] ?? _stockPreferences?.getInt('stockRevision:$hid') ?? 0;

  // ── 인증(#215) ──
  Future<String> kakaoChallenge() async => '${(await c.post('/v1/auth/kakao/challenge', auth: false))['nonce']}';
  Future<AuthTokens> kakaoLogin(String idToken, String nonce) async =>
      AuthTokens.fromJson(await c.post('/v1/auth/kakao', body: {'id_token': idToken, 'nonce': nonce}, auth: false));

  Future<AuthTokens> passwordAuth(String username, String password, {required bool signup}) async {
    final action = signup ? 'signup' : 'login';
    return AuthTokens.fromJson(await c.post('/v1/auth/password/$action',
        body: {'username': username, 'password': password}, auth: false));
  }

  /// 기기의 갱신 토큰으로 새 토큰 쌍을 받는다. 갱신 토큰은 한 번 쓰면 바뀐다.
  Future<AuthTokens> refreshLogin(String refreshToken) async =>
      AuthTokens.fromJson(await c.post('/v1/auth/refresh', body: {'refresh_token': refreshToken}, auth: false));

  /// 이 기기의 로그인 유지를 서버에서 끝낸다.
  Future<void> logout(String refreshToken) async => c.post('/v1/auth/logout',
      body: {'refresh_token': refreshToken}, auth: false, timeout: const Duration(seconds: 5));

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

  Future<List<Json>> stock(String hid) async {
    final json = await c.get('/v1/households/$hid/stock') as Json;
    return (json['items'] as List).cast<Json>();
  }

  Future<List<Json>> stockIngredients(String hid, String query) async {
    final json = await c.get('/v1/households/$hid/stock/ingredients', query: {'q': query});
    return (json as List).cast<Json>();
  }

  Future<void> putStock(String hid, String ingredientId, bool present, int expectedVersion, {Json? quantity}) async {
    await c.put('/v1/households/$hid/stock/$ingredientId',
        body: {'present': present, 'expected_version': expectedVersion, 'quantity': ?quantity});
    final revision = stockRevision(hid) + 1;
    _stockRevisions[hid] = revision;
    // Local refresh tracking must not turn a successful server write into a failed save.
    try { await _stockPreferences?.setInt('stockRevision:$hid', revision); } catch (_) {}
  }

  /// 냉장고 사진 1장으로 재료 이름을 제안받는 작업을 시작한다(#329). 같은 사진의 재시도는 같은 키.
  /// 재고는 바뀌지 않고, 부모가 고른 재료만 [putStock]으로 저장한다.
  Future<String> startStockScan(String hid, String imageId) async {
    final j = await _once('stock-scan:$hid:$imageId',
        (k) => c.post('/v1/households/$hid/stock/scans', body: {'image_id': imageId}, idem: k));
    return '${j['job_id']}';
  }

  Future<Json?> recipeStockUse(String hid, String planId) async =>
      await c.get('/v1/households/$hid/stock/recipe-use/$planId') as Json?;

  Future<Json> confirmRecipeStockUse(String hid, String planId) async =>
      await c.put('/v1/households/$hid/stock/recipe-use/$planId', body: {'confirmed': true}) as Json;

  /// 오븐 출처(`team_mock`·`thinq_virtual`). 오븐은 부르지 않는다.
  Future<String> ovenSource(String hid) async => '${(await c.get('/v1/households/$hid/appliances'))['oven']['source']}';

  /// 오븐의 현재 상태(LG ThinQ `currentState` 값).
  Future<String> ovenState(String hid) async => '${(await c.get('/v1/households/$hid/appliances/oven'))['state']}';

  /// 예열 요청. 응답을 못 받았으면 같은 키로 다시 보내 오븐에 두 번 명령하지 않는다.
  Future<void> preheatOven(String hid, String planId) =>
      _once('oven-preheat:$planId', (k) => c.post('/v1/households/$hid/dinner-plans/$planId/oven-preheat', idem: k));

  Future<Json> menus(String hid, {required String query, required int offset, String? course}) async =>
      await c.get('/v1/households/$hid/menus', query: {
        'q': query,
        'offset': '$offset',
        'course': course,
      }) as Json;

  // ── 단골 메뉴(#110·#272, 기획서 10쪽 1번) ──
  /// 활성 구성원 조회. 처음 값은 `{"menu_ids":[],"version":0}`.
  Future<Json> favoriteMenus(String hid, {bool includeNames = false}) async =>
      await c.get('/v1/households/$hid/favorite-menus', query: {if (includeNames) 'include_names': 'true'}) as Json;

  /// 부모가 목록을 통째로 바꾼다(최대 20개, 중복 없음). 빈 배열은 모두 비운다. 같은 목록이면 버전을 유지한다.
  Future<Json> putFavoriteMenus(String hid, List<String> menuIds, int expectedVersion) async =>
      await c.put('/v1/households/$hid/favorite-menus', body: {'expected_version': expectedVersion, 'menu_ids': menuIds}) as Json;

  /// 단골 칩 후보: 가족 조건을 통과한 검수 메뉴를 단골 먼저 보여 준다(부모 전용).
  Future<Json> favoriteMenuChoices(String hid, {String query = '', int offset = 0, bool favoriteOnly = false}) async =>
      await c.get('/v1/households/$hid/menus', query: {
        'q': query,
        'offset': '$offset',
        'limit': '50',
        'sort': 'favorites_first',
        if (favoriteOnly) 'favorite_only': 'true',
      }) as Json;

  Future<Json> menuRecipe(String hid, String menuId, [int? version]) async =>
      await c.get('/v1/households/$hid/menus/$menuId',
          query: {if (version != null) 'version': '$version'}) as Json;

  // ── 사진(#209) ──
  Future<String> uploadImage(String hid, {required String type, required File file, required String action}) async {
    final lower = file.path.toLowerCase();
    final ct = lower.endsWith('.png') ? 'image/png' : 'image/jpeg';
    final j = await _once(action,
        (k) => c.upload('/v1/households/$hid/images', fields: {'image_type': type}, file: file, idem: k, contentType: ct));
    return '${j['image_id']}';
  }

  // ── 냉장고 영상 가져오기(#125 (가), LG 냉장고 카메라 연계 제안) ──
  /// 영상 1개를 비공개로 올린다. 원본은 판독 뒤 서버가 지운다.
  static const stockVideoConsentVersion = 'video-gemini-v1';

  Future<String> uploadStockVideo(String hid, {required File file, required String action}) async {
    final ct = file.path.toLowerCase().endsWith('.mov') ? 'video/quicktime' : 'video/mp4';
    final j = await _once(action,
        (k) => c.upload('/v1/households/$hid/stock/videos',
            fields: const {'video_consent_version': stockVideoConsentVersion}, file: file, idem: k, contentType: ct, timeout: const Duration(seconds: 180)));
    return '${j['video_id']}';
  }

  /// 올린 영상들을 올린 순서대로 읽어 넣고 꺼낸 재료를 제안하는 작업을 시작한다.
  Future<String> startStockVideoScan(String hid, List<String> videoIds) async {
    final j = await _once('stock-video-scan:$hid:${videoIds.join(',')}',
        (k) => c.post('/v1/households/$hid/stock/video-scans', body: {'video_ids': videoIds, 'video_consent_version': stockVideoConsentVersion}, idem: k));
    return '${j['job_id']}';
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

  /// 목록에 없는 채소 검수 요청(부모, #213). 접수되면 202와 pending_review. 대소문자만 다른 이름은 같은 접수다.
  /// 거절은 422 CHALLENGE_REQUEST_UNAVAILABLE이며 error.fields의 ["body","name"] type에 사유 코드가 온다.
  Future<VegetableRequest> requestVegetable(String hid, String name) async => VegetableRequest.fromJson(
      Json.from(await c.post('/v1/households/$hid/challenge/requests', body: {'name': name.trim()}) as Map));

  /// 이 가구의 검수 요청 목록(최근 접수 순, 최대 50개). 목록이 아닌 응답은 빈 목록으로 본다.
  Future<List<VegetableRequest>> vegetableRequests(String hid) async {
    final j = await c.get('/v1/households/$hid/challenge/requests');
    return [
      for (final x in j is List ? j : const [])
        if (x is Map) VegetableRequest.fromJson(Json.from(x)),
    ];
  }

  Future<ChallengeShareCard> challengeShareCard(String hid, String challengeId) async =>
      ChallengeShareCard.fromJson(await c.post('/v1/households/$hid/challenges/$challengeId/share-card'));

  // ── 접시 달력·주간 균형(#114, R6 PR 270): 가구 구성원이 아이별로 읽기만 한다 ──
  /// [month]는 'YYYY-MM'. 그달 날짜 전체를 오름차순으로 받는다.
  Future<PlateCalendar> plateCalendar(String hid, String childId, String month) async => PlateCalendar.fromJson(
      Json.from(await c.get('/v1/households/$hid/plate-calendar', query: {'child_id': childId, 'month': month}) as Map));

  /// [weekStart]('YYYY-MM-DD')부터 7일. KST 오늘까지의 기록된 끼니만 센다.
  Future<WeeklyBalance> weeklyBalance(String hid, String childId, String weekStart) async => WeeklyBalance.fromJson(
      Json.from(await c.get('/v1/households/$hid/weekly-balance', query: {'child_id': childId, 'week_start': weekStart}) as Map));

  // ── 월간 리포트 시연(#312) ──
  Future<String> startMonthlyReport(String hid, String childId, String month) async {
    final j = await c.post('/v1/households/$hid/monthly-reports',
        body: {'child_id': childId, 'month': month, 'data_source': 'demo_30d'});
    return j['job_id'] as String;
  }

  Future<Json> monthlyReports(String hid, {String? cursor}) async =>
      await c.get('/v1/households/$hid/monthly-reports', query: {'cursor': cursor});

  Future<Json> monthlyReport(String hid, String reportId) async =>
      await c.get('/v1/households/$hid/monthly-reports/$reportId');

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
    return (byLatestApproval([for (final x in (j['items'] as List)) DinnerPlanItem.fromJson(Json.from(x as Map))]), j['next_cursor'] as String?);
  }

  Future<DinnerPlanDetail> dinnerPlan(String hid, String planId) async =>
      DinnerPlanDetail.fromJson(await c.get('/v1/households/$hid/dinner-plans/$planId'));

  /// 끝난 식후 기록의 부모 정정(#212, R6 #273). 새 B 작업 ID를 돌려준다(응답 기한은 요청 다음 날 12시 KST).
  /// 같은 계획·아이·이전 작업에서 다시 누르면 같은 요청 키를 써서 작업이 하나만 생긴다.
  Future<String> startMealCheck(String hid, String planId, String childId, String fromJobId) async {
    final j = await _once('meal-check:$hid:$planId:$childId:$fromJobId',
        (k) => c.post('/v1/households/$hid/dinner-plans/$planId/meal-check', body: {'child_id': childId}, idem: k));
    return '${j['job_id']}';
  }

  // ── 급식(그래프 C) ──
  /// 초등학교 검색(로그인, q 2~100자). 다음 쪽이 없으면 nextPage null. 결과가 없으면 빈 목록이다.
  Future<(List<SchoolSummary>, int?)> searchSchools(String q, {int page = 1}) async {
    final j = await c.get('/v1/schools', query: {'q': q.trim(), 'page': '$page'});
    return ([for (final x in (j['items'] as List? ?? const [])) SchoolSummary.fromJson(Json.from(x as Map))], (j['next_page'] as num?)?.toInt());
  }

  /// 아이별 급식 출처(부모만, 구성원은 403). 프로필의 아이 순서이고, 출처가 없는 아이는 version 0·source null.
  Future<List<MealSourceState>> mealSources(String hid) async {
    final j = await c.get('/v1/households/$hid/meal-sources');
    return [for (final x in (j['items'] as List? ?? const [])) MealSourceState.fromJson(Json.from(x as Map))];
  }

  /// 아이 한 명의 급식 출처를 정한다. 초등학교는 [schoolId](neis:…)만 보내고 공식 기관명은 서버가 NEIS에서 정한다.
  /// 유치원·어린이집은 [institutionName].
  Future<MealSourceState> putMealSource(String hid, String childId,
      {required int expectedVersion, required String kind, String? schoolId, String? institutionName}) async {
    final body = <String, Object>{'expected_version': expectedVersion, 'kind': kind};
    if (kind == 'elementary_school') {
      body['school_id'] = schoolId!;
    } else {
      body['institution_name'] = institutionName!.trim();
    }
    return MealSourceState.fromJson(await c.put('/v1/households/$hid/meal-sources/$childId', body: body));
  }

  /// 그 아이 기관의 부모가 확인한 급식(활성 구성원). 출처가 없으면 sourceId null과 빈 목록.
  Future<(String?, List<SchoolMealDay>)> schoolMeals(String hid, String childId, String start, String end, {String? meal}) async {
    final j = await c.get('/v1/households/$hid/school-meals', query: {'child_id': childId, 'start': start, 'end': end, 'meal': meal});
    return (j['source_id'] as String?, [for (final x in (j['items'] as List? ?? const [])) SchoolMealDay.fromJson(Json.from(x as Map))]);
  }

  /// 아이의 초등학교 급식을 NEIS에서 가져온다(부모). 아이·날짜 범위가 바뀌면 키 이름이 달라져 새 요청 키가 된다.
  Future<String> importNeisMeals(String hid, String childId, String start, String end) async {
    final j = await _once(
        'school-meal:neis:$hid:$childId:$start:$end',
        (k) => c.post('/v1/households/$hid/school-meals/imports',
            body: {'source_type': 'neis', 'child_id': childId, 'start': start, 'end': end}, idem: k));
    return '${j['job_id']}';
  }

  /// 아이 기관의 식단표 사진으로 급식 등록(부모). 사진은 먼저 meal_schedule 유형으로 올린다.
  Future<String> importSchedulePhoto(String hid, String childId, String institutionName, String imageId) async {
    final body = {'source_type': 'photo', 'child_id': childId, 'institution_name': institutionName, 'image_id': imageId};
    final j = await _once('school-meal:photo:$hid:$childId:$imageId:${stableHash(institutionName)}',
        (k) => c.post('/v1/households/$hid/school-meals/imports', body: body, idem: k));
    return '${j['job_id']}';
  }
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

/// 저녁 계획 목록을 식사일 최신순으로 두고, 같은 식사일 안에서는 승인 시각 최신순으로 맞춘다(#211).
/// 서버는 식사일 다음에 무작위 계획 ID 순으로 정렬해서, 같은 날 다시 승인하면 첫 항목이 최신 승인이라는 보장이 없다.
List<DinnerPlanItem> byLatestApproval(List<DinnerPlanItem> items) {
  final indexed = [for (var i = 0; i < items.length; i++) (i, items[i])];
  indexed.sort((a, b) {
    final byDate = b.$2.mealDate.compareTo(a.$2.mealDate);
    if (byDate != 0) return byDate;
    final ta = a.$2.approvedAt, tb = b.$2.approvedAt;
    if (ta != null && tb != null && ta != tb) return tb.compareTo(ta);
    return a.$1.compareTo(b.$1); // 시각을 모르면 서버 순서를 유지
  });
  return [for (final e in indexed) e.$2];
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
