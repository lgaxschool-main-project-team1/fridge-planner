// #125 R2 요청: 실연동 홈 급식 카드가 부모가 확인·저장한 급식을 불러온다.
// 급식 출처는 아이마다 따로다(형제가 다른 기관에 다닐 수 있다): 카드도 아이별로 받는다.
import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:mobile/app/app_model.dart';
import 'package:mobile/app/session.dart';
import 'package:mobile/core/api.dart';
import 'package:mobile/data/demo/demo_data.dart';
import 'package:mobile/data/school_meal_models.dart';
import 'package:mobile/features/lunch/lunch_screen.dart';
import 'package:mobile/features/today/home_lunch.dart';
import 'package:mobile/features/today/today_screen.dart';
import 'package:shared_preferences/shared_preferences.dart';

http.Response _json(Object body, [int status = 200]) =>
    http.Response.bytes(utf8.encode(jsonEncode(body)), status, headers: {'content-type': 'application/json'});

SchoolMealDay _day(String date, String meal, {bool empty = false, List<(String, List<int>?)> items = const []}) =>
    SchoolMealDay(date: date, meal: meal, confirmedEmpty: empty, items: [for (final (n, a) in items) SchoolMealMenu(n, a)]);

Map<String, Object?> _lunch(String date, List<(String, List<int>?)> menus) => {
      'date': date,
      'meal': 'lunch',
      'confirmed_empty': false,
      'items': [
        for (final (m, a) in menus) {'menu': m, 'allergy_numbers': a}
      ],
    };

/// 실연동 세션. [meals]는 GET school-meals 응답(아이 ID와 start 날짜를 받아 본문을 만든다).
Future<Session> _liveSession({
  required Object Function(String childId, String date) meals,
  String role = 'parent',
  List<String> kids = const ['k1'],
  List<Uri>? seen,
  Map<String, Map<String, Object?>?> sources = const {},
  bool failMeals = false,
}) async {
  final exp = DateTime.now().add(const Duration(minutes: 10)).millisecondsSinceEpoch;
  SharedPreferences.setMockInitialValues({'mode': 'live'});
  FlutterSecureStorage.setMockInitialValues({'oneeat_access_token': 'T1', 'oneeat_access_token_exp': '$exp'});
  const names = {'k1': '하늘', 'k2': '바다'};
  return Session.create(
    client: MockClient((req) async {
      final path = req.url.path;
      if (path.endsWith('/v1/me')) {
        return _json({
          'user_id': 'u',
          'households': [
            {'household_id': 'H', 'role': role}
          ]
        });
      }
      if (path.endsWith('/consents')) {
        return _json({
          'household_id': 'H',
          'version': 1,
          'service_use': true,
          'allergy_sensitive_data': true,
          'product_improvement': false,
          'partner_display': false,
          'policy_version': null,
        });
      }
      if (path.endsWith('/profile')) {
        return _json({
          'household_id': 'H',
          'version': 1,
          'members': [
            for (final k in kids) {'member_id': k, 'kind': 'child', 'nickname': names[k], 'age': 7, 'affiliation': 'elementary_school'},
          ],
          'adult_count': 1,
          'child_count': kids.length,
          'adult_goal': null,
          'allergies': [],
        });
      }
      if (path.endsWith('/dinner-plans')) return _json({'items': <Object>[], 'next_cursor': null});
      if (path.endsWith('/meal-sources')) {
        return _json({
          'household_id': 'H',
          'items': [
            for (final k in kids) {'child_id': k, 'version': sources[k] == null ? 0 : 1, 'source': sources[k]},
          ],
        });
      }
      if (path.endsWith('/school-meals')) {
        seen?.add(req.url);
        if (failMeals) {
          return _json({
            'error': {'code': 'SCHOOL_MEAL_STORE_UNAVAILABLE', 'message': '잠시 후 다시 시도해 주세요.'}
          }, 503);
        }
        final q = req.url.queryParameters;
        return _json({'child_id': q['child_id'], ...meals(q['child_id']!, q['start']!) as Map<String, Object?>});
      }
      return _json({}, 404);
    }),
  );
}

Future<void> _pumpHome(WidgetTester tester, AppModel m) async {
  tester.view.physicalSize = const Size(1200, 5000);
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.reset);
  await tester.pumpWidget(MaterialApp(home: Scaffold(body: AppScope(model: m, child: const TodayScreen()))));
  await tester.pump(const Duration(milliseconds: 50));
  await tester.pump(const Duration(milliseconds: 50));
}

void main() {
  group('HomeLunch', () {
    test('아이·날짜별로 그날 점심만 고르고, 출처 없음·기록 없음을 구분한다', () async {
      final calls = <(String, String, String)>[];
      var resp = (null as String?, <SchoolMealDay>[]);
      final hl = HomeLunch((c, s, e) async {
        calls.add((c, s, e));
        return resp;
      });
      addTearDown(hl.dispose);

      hl.ensure('k1', '2026-12-08');
      await pumpEventQueue();
      expect(calls, [('k1', '2026-12-08', '2026-12-08')]);
      expect(hl.day('k1', '2026-12-08')!.hasSource, isFalse);
      expect(hl.day('k2', '2026-12-08'), isNull, reason: '다른 아이는 따로 받는다');

      // 같은 세대에서는 다시 받지 않는다
      hl.ensure('k1', '2026-12-08');
      await pumpEventQueue();
      expect(calls, hasLength(1));

      resp = ('neis:B10:1', [
        _day('2026-12-08', 'am_snack', items: [('우유', [2])]),
        _day('2026-12-08', 'lunch', items: [('잡곡밥', []), ('미역국', null)]),
      ]);
      hl.refresh();
      hl.ensure('k1', '2026-12-08');
      await pumpEventQueue();
      final d = hl.day('k1', '2026-12-08')!;
      expect(calls, hasLength(2));
      expect(d.hasSource, isTrue);
      expect(d.lunch!.items.first.menu, '잡곡밥');
      expect(d.allergyUnknown, isTrue); // 미역국 번호 누락은 '없음'이 아니다

      resp = ('neis:B10:1', [_day('2026-12-08', 'am_snack', items: [('우유', [2])])]);
      hl.refresh();
      hl.ensure('k1', '2026-12-08');
      await pumpEventQueue();
      expect(hl.day('k1', '2026-12-08')!.lunch, isNull); // 간식만 있으면 점심은 확인된 기록 없음
    });

    test('실패는 오류로 남기고, 다시 받는 동안 이전 값을 유지한다', () async {
      var fail = false;
      final hl = HomeLunch((c, s, e) async {
        if (fail) throw ApiException(503, code: 'SCHOOL_MEAL_STORE_UNAVAILABLE', message: '잠시 후 다시 시도해 주세요.');
        return ('neis:B10:1', [_day(s, 'lunch', empty: true)]);
      });
      addTearDown(hl.dispose);

      hl.ensure('k1', '2026-12-08');
      await pumpEventQueue();
      expect(hl.day('k1', '2026-12-08')!.lunch!.confirmedEmpty, isTrue);

      fail = true;
      hl.refresh();
      hl.ensure('k1', '2026-12-08');
      expect(hl.loading('k1', '2026-12-08'), isTrue);
      expect(hl.day('k1', '2026-12-08'), isNotNull);
      await pumpEventQueue();
      expect(hl.error('k1', '2026-12-08')!.code, 'SCHOOL_MEAL_STORE_UNAVAILABLE');
      expect(hl.loading('k1', '2026-12-08'), isFalse);
    });
  });

  group('홈 급식 카드(실연동)', () {
    testWidgets('부모가 확인한 오늘 점심을 보여 주고 서버 연동으로 표시한다', (tester) async {
      final seen = <Uri>[];
      final s = await _liveSession(
        seen: seen,
        meals: (child, date) => {
          'source_id': 'neis:B10:7010057',
          'items': [
            _lunch(date, [
              ('카레라이스', [5, 6]),
              ('배추김치', [9]),
            ])
          ],
        },
      );
      final m = AppModel(s);
      addTearDown(m.dispose);
      await _pumpHome(tester, m);

      expect(tester.takeException(), isNull);
      expect(seen, isNotEmpty);
      expect(seen.last.path, endsWith('/v1/households/H/school-meals'));
      expect(seen.last.queryParameters['child_id'], 'k1');
      expect(seen.last.queryParameters['start'], seen.last.queryParameters['end']);
      expect(find.textContaining('카레라이스'), findsOneWidget);
      expect(find.textContaining('배추김치'), findsOneWidget);
      expect(find.text('서버 연동'), findsOneWidget);
      expect(find.text('연동 준비 중'), findsNothing);
      expect(find.textContaining('급식 연동 준비 중이에요'), findsNothing);
      expect(find.textContaining('알레르기 번호 미확인'), findsNothing);
    });

    testWidgets('형제가 다른 기관이면 아이마다 자기 급식을 보여 준다', (tester) async {
      final seen = <Uri>[];
      final s = await _liveSession(
        kids: ['k1', 'k2'],
        seen: seen,
        meals: (child, date) => child == 'k1'
            ? {
                'source_id': 'neis:B10:7010057',
                'items': [
                  _lunch(date, [('카레라이스', [5, 6])])
                ],
              }
            : {
                'source_id': 'photo:새싹어린이집',
                'items': [
                  _lunch(date, [('된장국', [5])])
                ],
              },
      );
      final m = AppModel(s);
      addTearDown(m.dispose);
      await _pumpHome(tester, m);

      // 두 아이를 모두 미리 받는다(같은 날짜, 다른 child_id)
      expect({for (final u in seen) u.queryParameters['child_id']}, {'k1', 'k2'});
      expect(find.textContaining('카레라이스'), findsOneWidget);
      expect(find.textContaining('된장국'), findsNothing);

      await tester.drag(find.byType(PageView), const Offset(-1000, 0));
      await tester.pumpAndSettle(const Duration(milliseconds: 50));
      expect(find.textContaining('된장국'), findsOneWidget);
      expect(find.text('2 / 2'), findsOneWidget);
    });

    testWidgets('알레르기 번호가 빠진 메뉴가 있으면 미확인으로 표시한다', (tester) async {
      final s = await _liveSession(
        meals: (child, date) => {
          'source_id': 'neis:B10:7010057',
          'items': [
            _lunch(date, [('잡곡밥', null)])
          ],
        },
      );
      final m = AppModel(s);
      addTearDown(m.dispose);
      await _pumpHome(tester, m);

      expect(find.textContaining('잡곡밥'), findsOneWidget);
      expect(find.textContaining('알레르기 번호 미확인'), findsOneWidget);
    });

    testWidgets('출처가 없으면 부모에게 연결을 안내한다', (tester) async {
      final s = await _liveSession(meals: (_, _) => {'source_id': null, 'items': <Object>[]});
      final m = AppModel(s);
      addTearDown(m.dispose);
      await _pumpHome(tester, m);

      expect(find.text('급식 정보 없음 · 눌러서 급식을 연결해 주세요'), findsOneWidget);
    });

    testWidgets('기록이 없는 날과 급식이 없다고 확인한 날을 구분한다', (tester) async {
      var empty = false;
      final s = await _liveSession(
        meals: (child, date) => {
          'source_id': 'neis:B10:7010057',
          'items': [
            if (empty) {'date': date, 'meal': 'lunch', 'confirmed_empty': true, 'items': <Object>[]}
          ],
        },
      );
      final m = AppModel(s);
      addTearDown(m.dispose);
      await _pumpHome(tester, m);
      expect(find.text('급식 정보 없음 · 확인된 점심 급식이 없어요'), findsOneWidget);

      // 급식 등록 뒤 새로 고침하면 다시 받는다
      empty = true;
      m.homeLunch!.refresh();
      await tester.pump(const Duration(milliseconds: 50));
      await tester.pump(const Duration(milliseconds: 50));
      expect(find.text('급식이 없는 날이에요'), findsOneWidget);
    });
  });

  group('#320 남은 확인(V2, R2 12/11 요청)', () {
    testWidgets('급식 조회가 실패하면 "불러오지 못했어요"로 말하고 "급식 정보 없음"이라고 하지 않는다', (tester) async {
      // 급식 조회(school-meals)만 503으로 실패시킨다. 출처는 연결된 상태다.
      final s = await _liveSession(
        failMeals: true,
        sources: {
          'k1': {'kind': 'elementary_school', 'institution_name': '서울초당초등학교', 'source_id': 'neis:B10:7010057'},
        },
        meals: (_, _) => const <String, Object?>{},
      );
      final m = AppModel(s);
      addTearDown(m.dispose);
      await _pumpHome(tester, m);

      expect(find.text('급식을 불러오지 못했어요 · 아래로 당겨 다시 불러와 주세요'), findsOneWidget);
      expect(find.textContaining('급식 정보 없음'), findsNothing);
      expect(find.text('급식이 없는 날이에요'), findsNothing);
    });

    testWidgets('홈 카드와 급식 탭이 같은 아이·날짜·점심 메뉴를 보인다', (tester) async {
      // AppModel을 만들기 전에 정한다(급식 조회가 생성자에서 시작돼도 첫 응답이 비지 않게, #382 리뷰)
      final kst = DateTime.now().toUtc().add(const Duration(hours: 9));
      final today = '${kst.year}-${'${kst.month}'.padLeft(2, '0')}-${'${kst.day}'.padLeft(2, '0')}';
      final s = await _liveSession(
        sources: {
          'k1': {'kind': 'elementary_school', 'institution_name': '서울초당초등학교', 'source_id': 'neis:B10:7010057'},
        },
        meals: (child, start) => {
          'source_id': 'neis:B10:7010057',
          'items': [
            if (start.compareTo(today) <= 0)
              _lunch(today, [
                ('녹두밥', [5]),
                ('물떡어묵국', [1, 5, 6]),
                ('멜론', null),
              ]),
          ],
        },
      );
      final m = AppModel(s);
      addTearDown(m.dispose);
      await _pumpHome(tester, m);

      // 홈: 오늘 점심(저녁 확정 전)
      expect(find.text('오늘 점심 급식'), findsOneWidget);
      expect(find.textContaining('녹두밥'), findsOneWidget);
      expect(find.textContaining('물떡어묵국'), findsOneWidget);

      // 카드를 누르면 같은 아이의 급식 탭이 열리고 같은 날짜의 같은 메뉴가 보인다
      await tester.tap(find.textContaining('녹두밥'));
      await tester.pumpAndSettle();
      expect(find.byType(LunchScreen), findsOneWidget);
      Finder inTab(Finder f) => find.descendant(of: find.byType(LunchScreen), matching: f);
      expect(inTab(find.text('하늘의 급식')), findsOneWidget);
      expect(inTab(find.textContaining('녹두밥')), findsWidgets);
      expect(inTab(find.textContaining('물떡어묵국')), findsWidgets);
      expect(inTab(find.textContaining('멜론')), findsWidgets);
      expect(inTab(find.textContaining('${m.today.month}월 ${m.today.day}일')), findsWidgets, reason: '같은 날짜');
    });

    testWidgets('두 번째 아이 카드를 누르면 급식 탭도 그 아이와 그 아이 메뉴로 열린다(#382 리뷰)', (tester) async {
      final s = await _liveSession(
        kids: ['k1', 'k2'],
        sources: {
          'k1': {'kind': 'elementary_school', 'institution_name': '서울초당초등학교', 'source_id': 'neis:B10:7010057'},
          'k2': {'kind': 'daycare', 'institution_name': '새싹어린이집', 'source_id': 'photo:새싹어린이집'},
        },
        meals: (child, start) => child == 'k1'
            ? {
                'source_id': 'neis:B10:7010057',
                'items': [
                  _lunch(start, [('카레라이스', [5, 6])])
                ],
              }
            : {
                'source_id': 'photo:새싹어린이집',
                'items': [
                  _lunch(start, [('된장국', [5])])
                ],
              },
      );
      final m = AppModel(s);
      addTearDown(m.dispose);
      await _pumpHome(tester, m);

      await tester.drag(find.byType(PageView), const Offset(-1000, 0));
      await tester.pumpAndSettle(const Duration(milliseconds: 50));
      expect(find.text('2 / 2'), findsOneWidget);

      await tester.tap(find.textContaining('된장국'));
      await tester.pumpAndSettle();
      Finder inTab(Finder f) => find.descendant(of: find.byType(LunchScreen), matching: f);
      expect(inTab(find.text('바다의 급식')), findsOneWidget);
      expect(inTab(find.textContaining('된장국')), findsWidgets);
      expect(inTab(find.textContaining('카레라이스')), findsNothing);
    });

    testWidgets('오늘 저녁을 승인한 뒤에도 홈 카드는 오늘 점심을 보이고, 누르면 급식 탭도 오늘로 열린다(12/11 R4 결정)', (tester) async {
      tester.view.physicalSize = const Size(1200, 5000);
      tester.view.devicePixelRatio = 1;
      addTearDown(tester.view.reset);
      SharedPreferences.setMockInitialValues({'mode': 'demo'});
      final m = AppModel(await Session.create());
      addTearDown(m.dispose);
      await tester.pumpWidget(MaterialApp(home: Scaffold(body: AppScope(model: m, child: const TodayScreen()))));
      await tester.runAsync(m.demoAfter); // 오늘 저녁 승인된 상태
      await tester.pumpAndSettle();
      expect(m.dinner.plan, isNotNull);

      final kid = m.kids.first.id;
      final tomorrow = DateTime(demoToday.year, demoToday.month, demoToday.day + 1);
      final today = demoLunchOf(kid, demoToday)!.items.first;
      final next = demoLunchOf(kid, tomorrow)!.items.first;
      expect(next, isNot(today), reason: '오늘과 내일 메뉴가 달라야 날짜를 구분할 수 있다');
      expect(find.text('오늘 점심 급식'), findsOneWidget);
      expect(find.text('내일 점심 급식'), findsNothing);
      expect(find.textContaining(today), findsWidgets);
      expect(find.textContaining(next), findsNothing);

      await tester.tap(find.text('오늘 점심 급식'));
      await tester.pumpAndSettle();
      Finder inTab(Finder f) => find.descendant(of: find.byType(LunchScreen), matching: f);
      expect(inTab(find.textContaining('${demoToday.month}월 ${demoToday.day}일')), findsWidgets, reason: '오늘 날짜');
      expect(inTab(find.textContaining(today)), findsWidgets);
    });
  });

  group('급식 화면(실연동) 아이별 출처', () {
    testWidgets('아이를 바꾸면 그 아이의 기관과 급식을 보여 주고, 출처가 없는 아이는 연결을 안내한다', (tester) async {
      final seen = <Uri>[];
      final s = await _liveSession(
        kids: ['k1', 'k2'],
        seen: seen,
        sources: {
          'k1': {'kind': 'elementary_school', 'institution_name': '서울초등학교', 'source_id': 'neis:B10:7010057'},
          'k2': null,
        },
        meals: (child, date) => child == 'k1'
            ? {'source_id': 'neis:B10:7010057', 'items': <Object>[]}
            : {'source_id': null, 'items': <Object>[]},
      );
      final m = AppModel(s);
      addTearDown(m.dispose);
      tester.view.physicalSize = const Size(1200, 4000);
      tester.view.devicePixelRatio = 1;
      addTearDown(tester.view.reset);
      await tester.pumpWidget(MaterialApp(home: AppScope(model: m, child: const LunchScreen(kidId: 'k1'))));
      await tester.pumpAndSettle();

      expect(find.text('서울초등학교'), findsWidgets); // 출처 카드와 날짜 카드
      expect(find.text('하늘의 급식'), findsOneWidget);
      expect(find.text('NEIS에서 ${m.today.month}월 급식 가져오기'), findsOneWidget);
      expect(seen.last.queryParameters['child_id'], 'k1');

      await tester.tap(find.text('바다'));
      await tester.pumpAndSettle();

      expect(seen.last.queryParameters['child_id'], 'k2');
      expect(find.text('서울초등학교'), findsNothing);
      expect(find.text('바다의 급식을 연결해 주세요'), findsOneWidget);
      expect(find.textContaining('월 급식 가져오기'), findsNothing); // 바다는 학교 출처가 없다
    });
  });
}
