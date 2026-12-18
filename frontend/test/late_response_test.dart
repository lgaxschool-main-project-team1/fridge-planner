// PR #232 CodeRabbit 후속 지적: 늦게 도착한 응답·저장 대기 중 폐기에 대한 회귀 테스트
import 'dart:async';
import 'dart:convert';

import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:mobile/app/session.dart';
import 'package:mobile/core/api.dart';
import 'package:mobile/data/job_backend.dart';
import 'package:mobile/data/models.dart';
import 'package:mobile/features/jobs/job_runner.dart';
import 'package:mobile/features/today/today_screen.dart' show lunchReason;
import 'package:shared_preferences/shared_preferences.dart';
import 'package:shared_preferences_platform_interface/shared_preferences_platform_interface.dart';
import 'package:shared_preferences_platform_interface/types.dart';

http.Response _json(Object body, [int status = 200]) => http.Response.bytes(utf8.encode(jsonEncode(body)), status);

Map<String, Object?> _consents(String hid) => {
      'household_id': hid,
      'version': 1,
      'service_use': true,
      'allergy_sensitive_data': true,
      'product_improvement': false,
      'partner_display': false,
      'policy_version': null,
    };

Map<String, Object?> _profile(String hid, String kid) => {
      'household_id': hid,
      'version': 1,
      'members': [
        {'member_id': 'm-$hid', 'kind': 'child', 'nickname': kid, 'age': 5, 'affiliation': 'kindergarten'},
      ],
      'adult_count': 0,
      'child_count': 1,
      'adult_goal': null,
      'allergies': [],
    };

/// setValue를 원하는 때까지 붙잡는 저장소(저장 대기 중 폐기·초기화를 재현)
class _GatedStore extends SharedPreferencesStorePlatform {
  final Map<String, Object> data = {};
  Completer<void>? gate;
  @override
  bool get isMock => true;
  @override
  Future<bool> setValue(String valueType, String key, Object value) async {
    final g = gate;
    if (g != null) await g.future;
    data[key] = value;
    return true;
  }

  @override
  Future<bool> remove(String key) async => data.remove(key) != null;
  @override
  Future<bool> clear() async {
    data.clear();
    return true;
  }

  @override
  Future<Map<String, Object>> getAll() async => Map.of(data);
  @override
  Future<Map<String, Object>> getAllWithParameters(GetAllParameters parameters) async =>
      {for (final e in data.entries) if (e.key.startsWith(parameters.filter.prefix)) e.key: e.value};
}

class _StartBackend implements JobBackend {
  final ids = ['j1', 'j2'];
  @override
  bool get isMock => true;
  @override
  Future<String> startDinner(String mealDate) async => ids.removeAt(0);
  @override
  Future<JobSnapshot> job(String jobId) async =>
      JobSnapshot(jobId: jobId, graph: 'dinner_plan', status: 'needs_input', version: 2, pending: {'type': 'choose_menu'}, resultStatus: null, result: null);
  @override
  dynamic noSuchMethod(Invocation invocation) => throw UnimplementedError();
}

/// 저장된 작업은 첫 조회부터 404. 오늘 계획 p1이 있고, planListFails면 계획 목록 조회가 503인 백엔드(PR #265 리뷰 재현)
class _GoneBackend extends _PlanBackend {
  bool planListFails = false;
  bool noPlan = false;
  @override
  Future<JobSnapshot> job(String jobId) async => throw ApiException(404, code: 'JOB_NOT_FOUND');
  @override
  Future<List<DinnerPlanItem>> plansBetween(String start, String end) async {
    if (planListFails) throw ApiException(503, code: 'DINNER_PLAN_STORE_UNAVAILABLE');
    return noPlan ? const [] : super.plansBetween(start, end);
  }
}

/// 다른 기기에서 승인한 오늘 계획이 있고, 저장된 작업은 503 뒤 404인 백엔드
class _PlanBackend implements JobBackend {
  int calls = 0;
  @override
  bool get isMock => true;
  @override
  Future<JobSnapshot> job(String jobId) async {
    calls++;
    throw calls == 1 ? ApiException(503, code: 'JOB_STORE_UNAVAILABLE') : ApiException(404, code: 'JOB_NOT_FOUND');
  }

  @override
  Future<List<DinnerPlanItem>> plansBetween(String start, String end) async =>
      [DinnerPlanItem('p1', '2026-12-01', 'approved', '두부조림', DateTime.utc(2026, 12, 1, 9))];
  @override
  Future<DinnerPlanDetail> plan(String planId) async => DinnerPlanDetail(
        planId: planId,
        mealDate: '2026-12-01',
        version: 1,
        status: 'approved',
        menuName: '두부조림',
        approvedAt: DateTime.utc(2026, 12, 1, 9),
        childTip: null,
        challengeVegetable: null,
        foodGroups: const ['단백질'],
        adults: 1,
        kids: 1,
        ingredients: const [],
        toBuy: const [],
        productName: null,
        mealRecordJobs: const [],
      );
  @override
  dynamic noSuchMethod(Invocation invocation) => throw UnimplementedError();
}

void main() {
  group('세션: 바뀐 세션·가구에 이전 가구 응답이 반영되지 않는다', () {
    late Completer<void> gateA;
    late String meFor;
    late String gatedPath;

    Future<Session> session({Map<String, Object> prefs = const {}, Map<String, String> secure = const {}}) async {
      SharedPreferences.setMockInitialValues(Map.of(prefs));
      FlutterSecureStorage.setMockInitialValues(Map.of(secure));
      gateA = Completer<void>();
      meFor = 'A';
      return Session.create(
        client: MockClient((req) async {
          final path = req.url.path;
          if (path == gatedPath) await gateA.future; // 가구 A의 응답만 늦게 도착
          if (path.endsWith('/v1/me')) {
            final hid = meFor;
            return _json({
              'user_id': 'u',
              'households': [
                {'household_id': hid, 'role': 'parent'}
              ]
            });
          }
          if (path == '/api/v1/households/A') {
            // 토큰 만료: 가구 A 세션에서 보낸 요청이 401을 받는다
            return _json({'error': {'code': 'UNAUTHENTICATED', 'message': 'x', 'request_id': 'r'}}, 401);
          }
          final hid = path.contains('/households/A/') ? 'A' : 'B';
          if (path.endsWith('/consents')) return _json(_consents(hid));
          if (path.endsWith('/profile')) return _json(_profile(hid, hid == 'A' ? '가구A아이' : '가구B아이'));
          return _json({}, 404);
        }),
      );
    }

    test('가구 A의 동의·프로필 응답이 B로 로그인한 뒤 도착해도 B 상태를 덮지 않는다', () async {
      gatedPath = '/api/v1/households/A/consents';
      final s = await session();
      final pendingA = s.loadHousehold(); // A의 /me는 바로, 동의 조회에서 멈춤
      await Future<void>.delayed(Duration.zero);
      await s.signOut(); // 401·로그아웃으로 세션 초기화
      meFor = 'B';
      await s.loadHousehold(); // 가구 B로 로그인
      expect(s.householdId, 'B');
      gateA.complete(); // 이제 A의 응답이 늦게 도착
      await pendingA;
      expect(s.householdId, 'B');
      expect(s.consents?.householdId, 'B');
      expect(s.profile?.householdId, 'B');
      expect(s.profile?.members.single.nickname, '가구B아이');
    });

    test('가구 A의 프로필 응답이 B로 로그인한 뒤 도착해도 B 상태를 덮지 않는다', () async {
      gatedPath = '/api/v1/households/A/profile';
      final s = await session();
      final pendingA = s.loadHousehold(); // 동의는 받고 프로필 조회에서 멈춤
      await Future<void>.delayed(const Duration(milliseconds: 10));
      await s.signOut();
      meFor = 'B';
      await s.loadHousehold();
      gateA.complete();
      await pendingA;
      expect(s.householdId, 'B');
      expect(s.profile?.householdId, 'B');
      expect(s.profile?.members.single.nickname, '가구B아이');
    });

    test('401로 세션이 끊긴 뒤 다른 가구로 다시 로그인하면 이전 가구의 늦은 프로필 응답은 버린다', () async {
      gatedPath = '-';
      // 저장된 토큰으로 실연동 세션 복원(가구 A)
      final exp = DateTime.now().add(const Duration(minutes: 10)).millisecondsSinceEpoch;
      final s = await session(prefs: {'mode': 'live'}, secure: {'oneeat_access_token': 'T1', 'oneeat_access_token_exp': '$exp'});
      expect(s.isLive, isTrue);
      expect(s.householdId, 'A');
      gatedPath = '/api/v1/households/A/profile';
      final pendingA = s.refreshFamily(); // A 프로필 조회가 늦어지는 중
      await Future<void>.delayed(const Duration(milliseconds: 10));
      await expectLater(s.api.household('A'), throwsA(isA<ApiException>())); // 401 → 세션 종료
      expect(s.mode, AppMode.none);
      expect(s.householdId, isNull);
      expect(s.profile, isNull);
      meFor = 'B';
      await s.loadHousehold(); // 다시 로그인한 뒤의 가구 조회(가구 B)
      gateA.complete();
      await pendingA;
      expect(s.householdId, 'B');
      expect(s.profile?.householdId, 'B');
    });

    test('가구 A의 /me 응답이 늦게 도착해도 B 세션을 바꾸지 않는다', () async {
      gatedPath = '/api/v1/me';
      final s = await session();
      final pendingA = s.loadHousehold(); // A의 /me에서 멈춤
      await Future<void>.delayed(Duration.zero);
      await s.signOut();
      gatedPath = '-'; // B 요청은 막지 않는다
      meFor = 'B';
      await s.loadHousehold();
      meFor = 'A';
      gateA.complete();
      await pendingA;
      expect(s.householdId, 'B');
      expect(s.profile?.householdId, 'B');
    });
  });

  group('저녁 시작: 작업 ID 저장 대기 중 폐기·초기화', () {
    late _GatedStore store;
    setUp(() {
      store = _GatedStore();
      SharedPreferencesStorePlatform.instance = store;
      SharedPreferences.resetStatic();
    });

    test('저장 대기 중 폐기되면 runner를 연결하지 않고 오래된 작업 ID를 남기지 않는다', () async {
      final prefs = await SharedPreferences.getInstance();
      final b = _StartBackend();
      final f = DinnerFlow(backend: b, prefs: prefs, scope: 't', mealDate: '2026-12-01');
      store.gate = Completer<void>();
      final started = f.start();
      await Future<void>.delayed(const Duration(milliseconds: 10)); // setString 대기 중
      f.dispose();
      store.gate!.complete();
      await started;
      expect(f.runner, isNull);
      expect(prefs.getString('dinnerJob:t:2026-12-01'), isNull);
    });

    test('저장 대기 중 초기화된 뒤 새로 시작하면 새 작업 ID는 유지된다', () async {
      final prefs = await SharedPreferences.getInstance();
      final b = _StartBackend();
      final f = DinnerFlow(backend: b, prefs: prefs, scope: 't', mealDate: '2026-12-01');
      store.gate = Completer<void>();
      final first = f.start();
      await Future<void>.delayed(const Duration(milliseconds: 10));
      final cleared = f.reset(); // 저장 대기 중 초기화
      store.gate!.complete();
      store.gate = null;
      await first;
      await cleared;
      expect(f.runner, isNull, reason: '초기화 전 작업(j1)은 연결하지 않음');
      await f.start(); // 새 작업 j2
      expect(f.runner?.jobId, 'j2');
      expect(prefs.getString('dinnerJob:t:2026-12-01'), 'j2');
      f.dispose();
    });

    test('저장 대기 중에는 새 시작이 겹치지 않고, 끝난 뒤 시작한 새 작업 ID가 남는다', () async {
      final prefs = await SharedPreferences.getInstance();
      final b = _StartBackend();
      final f = DinnerFlow(backend: b, prefs: prefs, scope: 't', mealDate: '2026-12-01');
      store.gate = Completer<void>();
      final first = f.start(); // j1 저장 대기
      await Future<void>.delayed(const Duration(milliseconds: 10));
      await f.reset();
      await f.start(); // 앞 시작이 끝나기 전: 새 작업을 만들지 않는다
      expect(b.ids, ['j2'], reason: '저장이 겹치지 않게 두 번째 작업은 요청하지 않음');
      store.gate!.complete();
      store.gate = null;
      await first;
      expect(prefs.getString('dinnerJob:t:2026-12-01'), isNull);
      await f.start();
      expect(prefs.getString('dinnerJob:t:2026-12-01'), 'j2');
      expect(f.runner?.jobId, 'j2');
      f.dispose();
    });
  });

  test('다른 기기에서 승인한 계획을 불러온 뒤 저장된 작업이 404면 작업 기억만 지우고 계획은 유지한다', () async {
    SharedPreferences.setMockInitialValues({'dinnerJob:t:2026-12-01': 'gone'});
    final prefs = await SharedPreferences.getInstance();
    final f = DinnerFlow(backend: _PlanBackend(), prefs: prefs, scope: 't', mealDate: '2026-12-01');
    await f.restore(); // 첫 조회 503 → 오늘 계획 p1을 불러옴
    expect(f.plan?.planId, 'p1');
    await Future<void>.delayed(const Duration(milliseconds: 3400)); // 재조회 404
    expect(prefs.getString('dinnerJob:t:2026-12-01'), isNull);
    expect(f.runner, isNull);
    expect(f.plan?.planId, 'p1', reason: '이미 불러온 계획은 지우지 않음');
    f.dispose();
  });

  test('이미 불러온 계획이 있을 때 다시 복원하며 첫 조회가 바로 404이고 계획 재조회가 503이어도 계획은 유지한다', () async {
    SharedPreferences.setMockInitialValues({});
    final prefs = await SharedPreferences.getInstance();
    final b = _GoneBackend();
    final f = DinnerFlow(backend: b, prefs: prefs, scope: 't', mealDate: '2026-12-01');
    await f.restore(); // 저장된 작업 없음 → 오늘 계획 p1을 불러옴
    expect(f.plan?.planId, 'p1');
    await prefs.setString('dinnerJob:t:2026-12-01', 'gone');
    await prefs.setString('dinnerJob:t:2026-12-01:menu', '두부조림');
    b.planListFails = true; // 이후 계획 목록 재조회는 503
    await f.restore(); // 첫 작업 조회가 바로 404
    expect(prefs.getString('dinnerJob:t:2026-12-01'), isNull);
    expect(prefs.getString('dinnerJob:t:2026-12-01:menu'), isNull);
    expect(f.runner, isNull);
    expect(f.plan?.planId, 'p1', reason: '첫 조회 404에서도 이미 불러온 계획은 지우지 않음');
    await Future<void>.delayed(Duration.zero); // 폴링 알림 쪽 정리(microtask)가 끝나도 그대로
    expect(f.plan?.planId, 'p1');
    f.dispose();
  });

  test('첫 조회가 바로 404이고 불러온 계획이 없으면 작업 기억을 지우고 새로 시작할 수 있다', () async {
    SharedPreferences.setMockInitialValues({'dinnerJob:t:2026-12-01': 'gone'});
    final prefs = await SharedPreferences.getInstance();
    final b = _GoneBackend()..noPlan = true;
    final f = DinnerFlow(backend: b, prefs: prefs, scope: 't', mealDate: '2026-12-01');
    await f.restore();
    expect(prefs.getString('dinnerJob:t:2026-12-01'), isNull);
    expect(f.runner, isNull);
    expect(f.plan, isNull);
    expect(f.snap, isNull, reason: '홈은 시작 화면으로 돌아간다');
    f.dispose();
  });

  group('추천 이유: 점심 식품군 안내만으로 급식 겹침을 단정하지 않는다', () {
    test('점심 식품군이 추정(estimated)이면 점심에 없던을 단정하지 않고 추정 기준을 밝힌다', () {
      const est = {'status': 'ok', 'partial': false, 'estimated': true, 'to_add': ['유제품']};
      final a = lunchReason({'main_food_group': '유제품'}, est);
      expect(a, isNot(contains('점심에 없던')));
      expect(a, contains('추정'));
      expect(lunchReason({'main_food_group': '단백질'}, est), '단백질 식품군을 채워요 · 저녁엔 유제품도 더해 보세요 · 점심 식품군 추정 기준');
      expect(lunchReason({'main_food_group': null}, {'status': 'ok', 'partial': false, 'estimated': true, 'to_add': []}),
          contains('추정'));
    });
    const ok = {'status': 'ok', 'partial': false, 'to_add': ['유제품']};
    test('겹침을 말하는 문구가 없다', () {
      for (final lunch in [ok, {'status': 'ok', 'partial': false, 'to_add': []}, {'status': 'ok', 'partial': true, 'to_add': ['과일']}, null]) {
        for (final g in ['단백질', null]) {
          expect(lunchReason({'main_food_group': g}, lunch), isNot(contains('겹치지 않')));
        }
      }
    });
    test('급식 메뉴를 분류하지 못한 날은 겹침을 확인하지 못했다고 알린다(#429)', () {
      expect(lunchReason({'main_food_group': '단백질'}, ok, overlapUnchecked: true),
          '단백질 식품군을 채워요 · 오늘 급식과 겹치는지는 확인하지 못했어요');
      expect(lunchReason({'main_food_group': null}, null, overlapUnchecked: true), '오늘 급식과 겹치는지 확인하지 못했어요');
    });
    test('확인된 식품군 기준으로 안내한다', () {
      expect(lunchReason({'main_food_group': '유제품'}, ok), '점심에 없던 유제품을 채워요');
      expect(lunchReason({'main_food_group': '단백질'}, ok), '단백질 식품군을 채워요 · 저녁엔 유제품도 더해 보세요');
      expect(lunchReason({'main_food_group': null}, {'status': 'ok', 'partial': false, 'to_add': []}), '오늘 점심 식품군을 반영한 추천이에요');
      expect(lunchReason({'main_food_group': '유제품'}, {'status': 'ok', 'partial': true, 'to_add': ['유제품']}), contains('일부 메뉴는 식품군 미확인'));
    });
  });
}
