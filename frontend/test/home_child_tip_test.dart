// 홈 TOP 3 후보 줄은 큰 카드와 같은 '추천 이유'만 보이고, 아이 몫 조리 안내(child_tip)는 보이지 않는다.
// 아이 몫 안내는 승인 후 홈 요약 카드에서 말줄임 없이 끝까지 보인다(#309 R2 확인).
import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter/rendering.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:mobile/app/app_model.dart';
import 'package:mobile/app/session.dart';
import 'package:mobile/features/today/today_screen.dart';
import 'package:shared_preferences/shared_preferences.dart';

// backend/app/planning/data/combos.json의 split.instruction(menu_tools._child_tip이 child_tip으로 보낸다)
const _c001 = '간장 양념까지 한 상태에서 아이 몫을 먼저 덜어 낸다';
const _c009 = '구운 고기에서 아이 몫(꼬치 없는 조각)을 덜어 낸다';

http.Response _json(Object body, [int status = 200]) =>
    http.Response.bytes(utf8.encode(jsonEncode(body)), status, headers: {'content-type': 'application/json'});

String _kstToday() {
  final k = DateTime.now().toUtc().add(const Duration(hours: 9));
  return '${k.year}-${k.month.toString().padLeft(2, '0')}-${k.day.toString().padLeft(2, '0')}';
}

/// 부모 실연동 세션. [savedJob]이 있으면 오늘 저녁 작업으로 복원하고, [plan]이 있으면 오늘 승인된 계획으로 보여 준다.
Future<Session> _session({
  String? savedJob,
  Map<String, Object?>? plan,
  List<Map<String, Object?>>? options,
  http.Response? Function(http.Request)? handleExtraRequest,
}) async {
  final exp = DateTime.now().add(const Duration(minutes: 10)).millisecondsSinceEpoch;
  SharedPreferences.setMockInitialValues({
    'mode': 'live',
    'dinnerJob:H:${_kstToday()}': ?savedJob,
  });
  FlutterSecureStorage.setMockInitialValues({'oneeat_access_token': 'T1', 'oneeat_access_token_exp': '$exp'});
  return Session.create(
    client: MockClient((req) async {
      final path = req.url.path;
      final extraResponse = handleExtraRequest?.call(req);
      if (extraResponse != null) return extraResponse;
      if (path.endsWith('/v1/me')) {
        return _json({
          'user_id': 'u',
          'households': [
            {'household_id': 'H', 'role': 'parent'}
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
            {'member_id': 'k1', 'kind': 'child', 'nickname': '하늘', 'age': 5, 'affiliation': 'kindergarten'},
          ],
          'adult_count': 1,
          'child_count': 1,
          'adult_goal': null,
          'allergies': [],
        });
      }
      if (path.endsWith('/jobs/a1')) {
        return _json({
          'job_id': 'a1',
          'graph': 'dinner_plan',
          'status': 'needs_input',
          'version': 2,
          'pending_input': {
            'type': 'choose_menu',
            'options': options ??
                [
                  {'candidate_id': 'c1', 'name': '닭고기 채소볶음', 'is_new': false, 'child_tip': _c001, 'main_food_group': '단백질', 'family_confirmed': true},
                  {'candidate_id': 'c2', 'name': '소고기 채소 꼬치구이', 'is_new': false, 'child_tip': _c009, 'main_food_group': '단백질', 'family_confirmed': true},
                  {'candidate_id': 'c3', 'name': '두부 채소 카레', 'is_new': true, 'child_tip': null, 'main_food_group': '채소', 'family_confirmed': true},
                ],
          },
          'result_status': null,
          'result': null,
        });
      }
      if (plan != null && path.endsWith('/dinner-plans/P1')) return _json(plan);
      if (path.endsWith('/dinner-plans')) {
        return _json({
          'items': [
            if (plan != null) {'plan_id': 'P1', 'meal_date': _kstToday(), 'status': 'approved', 'menu': plan['menu'], 'approved_at': null},
          ],
          'next_cursor': null,
        });
      }
      return _json({}, 404);
    }),
  );
}

Map<String, Object?> _plan(String? tip) => {
      'plan_id': 'P1',
      'meal_date': _kstToday(),
      'version': 1,
      'status': 'approved',
      'menu': {'menu_id': 'C001', 'name': '닭고기 채소볶음'},
      'child_tip': tip,
      'meal_record_jobs': <Object>[],
    };

/// 휴대전화 너비 412에서 홈을 그린다.
Future<void> _pumpPhone(WidgetTester tester, AppModel m) async {
  tester.view.physicalSize = const Size(412, 4000);
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.reset);
  await tester.pumpWidget(MaterialApp(home: Scaffold(body: AppScope(model: m, child: const TodayScreen()))));
  for (var i = 0; i < 4; i++) {
    await tester.pump(const Duration(milliseconds: 50));
  }
}

RenderParagraph _para(WidgetTester tester, String text) => tester.renderObject<RenderParagraph>(find.text(text));

void main() {
  testWidgets('홈 TOP 3 후보 줄은 아이 몫 조리 안내 대신 큰 카드와 같은 추천 이유를 보여 준다', (tester) async {
    final m = AppModel(await _session(savedJob: 'a1'));
    addTearDown(m.dispose);
    await _pumpPhone(tester, m);

    expect(tester.takeException(), isNull);
    expect(find.text('추천 메뉴 TOP 3'), findsOneWidget);
    expect(find.text(_c001), findsNothing);
    expect(find.text(_c009), findsNothing);
    // 큰 카드(1순위) 설명 + TOP 3 줄 두 개(단백질 후보 c1·c2)
    expect(find.text('단백질 식품군을 채워요 · 급식 정보는 없어요'), findsNWidgets(3));
    expect(find.text('채소 식품군을 채워요 · 급식 정보는 없어요'), findsOneWidget);
  });

  group('#375 TOP 3 표시(R6·R5 조리 확인 전, R3 같은 팁)', () {
    // 공통 기본 문구(팁이 따로 없는 메뉴 321개가 같은 문장, #375 R4 집계)와 메뉴별 분리 안내
    const common = '다 익으면 아이 몫을 먼저 덜어 아이 그릇에 담아요';
    const split = '고추는 어른 그릇에만 넣어요';

    /// [name] 후보 줄(TOP 3)에 '조리 확인 전'이 있는지
    bool badgeInRow(String name) => find
        .descendant(
          of: find.ancestor(of: find.text(name).last, matching: find.byType(Column)).first,
          matching: find.text('조리 확인 전'),
        )
        .evaluate()
        .isNotEmpty;

    testWidgets('오늘 저녁 탭에는 "조리 확인 전"·"○○ 중심" 칩을 보이지 않는다', (tester) async {
      final m = AppModel(await _session(savedJob: 'a1', options: [
        {'candidate_id': 'c1', 'name': '새우 두부 계란찜', 'is_new': true, 'child_tip': null, 'main_food_group': '단백질', 'cooking_confirmed': false},
        {'candidate_id': 'c2', 'name': '닭고기 채소볶음', 'is_new': false, 'child_tip': null, 'main_food_group': '단백질', 'cooking_confirmed': true},
        {'candidate_id': 'c3', 'name': '두부 채소 카레', 'is_new': true, 'child_tip': null, 'main_food_group': '채소'},
      ]));
      addTearDown(m.dispose);
      await _pumpPhone(tester, m);

      expect(tester.takeException(), isNull);
      expect(find.text('조리 확인 전'), findsNothing);
      expect(badgeInRow('새우 두부 계란찜'), isFalse);
      expect(find.textContaining(' 중심'), findsNothing);

      await tester.tap(find.text('닭고기 채소볶음').last);
      await tester.pump(const Duration(milliseconds: 50));
      expect(find.text('조리 확인 전'), findsNothing);
      expect(find.textContaining(' 중심'), findsNothing);
    });

    testWidgets('아이 몫 문장이 있거나 겹치거나 식품군이 없어도 후보 줄은 추천 이유 한 가지 방식으로 보인다', (tester) async {
      final m = AppModel(await _session(savedJob: 'a1', options: [
        {'candidate_id': 'c1', 'name': '새우 두부 계란찜', 'is_new': true, 'child_tip': common, 'main_food_group': '단백질'},
        {'candidate_id': 'c2', 'name': '호박 고구마 스프', 'is_new': true, 'child_tip': common, 'main_food_group': null},
        {'candidate_id': 'c3', 'name': '고추잡채', 'is_new': true, 'child_tip': split, 'main_food_group': '채소'},
      ]));
      addTearDown(m.dispose);
      await _pumpPhone(tester, m);

      expect(tester.takeException(), isNull);
      expect(find.textContaining(common), findsNothing);
      expect(find.text(split), findsNothing);
      expect(find.text('단백질 식품군'), findsNothing, reason: '식품군 이름만 덩그러니 보이지 않는다');
      expect(find.text('단백질 식품군을 채워요 · 급식 정보는 없어요'), findsNWidgets(2)); // 큰 카드 + c1 줄
      expect(find.text('급식 정보가 없어 겹침은 확인하지 못했어요'), findsOneWidget); // 식품군 없는 c2
      expect(find.text('채소 식품군을 채워요 · 급식 정보는 없어요'), findsOneWidget);
    });
  });

  testWidgets('기본값에서는 부모 홈에 \'+ 반찬 찾기\'를 숨긴다(#354, 12/14 제출 시연)', (tester) async {
    expect(recipeSearchEnabled, isFalse);
    final model = AppModel(await _session(savedJob: 'a1'));
    addTearDown(model.dispose);
    await _pumpPhone(tester, model);
    expect(find.text('소고기 채소 꼬치구이'), findsOneWidget);
    expect(find.text('+ 반찬 찾기'), findsNothing);
  });

  testWidgets('로그인 부모 홈의 \'추천 메뉴 더 보기\'는 스위치를 켠 빌드에서만 보인다(#360, 12/14 제출 시연)', (tester) async {
    expect(menuMoreLiveEnabled, isFalse);
    final model = AppModel(await _session(savedJob: 'a1'));
    addTearDown(model.dispose);
    await _pumpPhone(tester, model);
    expect(find.text('소고기 채소 꼬치구이'), findsOneWidget);
    expect(find.text('추천 메뉴 더 보기'), findsNothing);
  });

  testWidgets('스위치를 켜면 로그인 부모 홈에 \'추천 메뉴 더 보기\'가 보인다(제출 이후 격리 앱 확인용)', (tester) async {
    menuMoreLiveEnabled = true;
    addTearDown(() => menuMoreLiveEnabled = false);
    final model = AppModel(await _session(savedJob: 'a1'));
    addTearDown(model.dispose);
    await _pumpPhone(tester, model);
    expect(find.text('추천 메뉴 더 보기'), findsOneWidget);
  });

  for (final outcome in ['detail', 'empty', 'error']) {
    testWidgets('레시피 검색 $outcome 후에도 A4 후보 순서와 선택을 유지한다', (tester) async {
      // 제출 이후 격리 앱 확인용 스위치를 켠 경우
      recipeSearchEnabled = true;
      addTearDown(() => recipeSearchEnabled = false);
      var submissions = 0;
      final session = await _session(
        savedJob: 'a1',
        handleExtraRequest: (request) {
          final path = request.url.path;
          if (request.method == 'POST' && path.contains('/jobs/a1')) {
            submissions++;
            return _json({}, 500);
          }
          if (path.endsWith('/menus')) {
            if (outcome == 'error') {
              return _json({'error': {'code': 'SERVICE_UNAVAILABLE', 'message': '다시 시도해 주세요.'}}, 503);
            }
            return _json({
              'status': 'ok',
              'next_offset': null,
              'items': [
                if (outcome == 'detail') ...[
                  {'menu_id': 'C091', 'name': '장조림', 'version': 1, 'course': 'side'},
                  {'menu_id': 'C092', 'name': '버섯볶음', 'version': 1, 'course': 'main'},
                  {'menu_id': 'C093', 'name': '양배추찜', 'version': 1},
                ],
              ],
            });
          }
          if (path.endsWith('/menus/C091')) {
            return _json({'name': '장조림', 'ingredients': [], 'product_checks': []});
          }
          return null;
        },
      );
      final model = AppModel(session);
      addTearDown(model.dispose);
      await _pumpPhone(tester, model);
      await tester.tap(find.text('소고기 채소 꼬치구이'));
      await tester.pump();
      List<Object?> candidateIds() =>
          (model.dinner.snap!.pending!['options'] as List)
              .map((option) => option['candidate_id'] as Object?)
              .toList();
      expect(model.dinner.selectedCandidate, 'c2');
      expect(candidateIds(), ['c1', 'c2', 'c3']);

      await tester.tap(find.text('+ 반찬 찾기'));
      await tester.pumpAndSettle();
      if (outcome == 'detail') {
        final title = find.text('장조림');
        final tile = find.ancestor(of: title, matching: find.byType(ListTile));
        expect(find.descendant(of: tile, matching: find.text('사이드')), findsOneWidget);
        final mainTile = find.ancestor(of: find.text('버섯볶음'), matching: find.byType(ListTile));
        expect(find.descendant(of: mainTile, matching: find.text('메인')), findsOneWidget);
        expect(find.text('분류 확인 중'), findsOneWidget);
        await tester.tap(title);
        await tester.pumpAndSettle();
        expect(find.text('등록된 조리 단계가 없어요'), findsOneWidget);
        await tester.tap(find.bySemanticsLabel('뒤로').last);
        await tester.pumpAndSettle();
      } else if (outcome == 'empty') {
        expect(find.text('조건에 맞는 메뉴가 없어요.'), findsOneWidget);
      } else {
        expect(find.text('메뉴를 불러오지 못했어요'), findsOneWidget);
      }
      await tester.tap(find.bySemanticsLabel('뒤로').last);
      await tester.pumpAndSettle();
      expect(model.dinner.snap?.pendingType, 'choose_menu');
      expect(model.dinner.selectedCandidate, 'c2');
      expect(candidateIds(), ['c1', 'c2', 'c3']);
      expect(find.text('추천 2순위'), findsOneWidget);
      expect(submissions, 0);
    });
  }

  testWidgets('승인 후 홈 요약 카드도 아이 몫 안내를 끝까지 보여 주고, 안내가 없으면 그 줄을 숨긴다', (tester) async {
    final m = AppModel(await _session(plan: _plan(_c009)));
    addTearDown(m.dispose);
    await _pumpPhone(tester, m);

    expect(tester.takeException(), isNull);
    expect(find.text('오늘 저녁으로 정했어요'), findsOneWidget);
    final p = _para(tester, '아이 몫 · $_c009');
    expect(p.maxLines, isNull);
    expect(p.didExceedMaxLines, isFalse);
  });

  testWidgets('승인 후 요약에서 child_tip이 null이면 아이 몫 줄이 없다', (tester) async {
    final m = AppModel(await _session(plan: _plan(null)));
    addTearDown(m.dispose);
    await _pumpPhone(tester, m);

    expect(find.text('오늘 저녁으로 정했어요'), findsOneWidget);
    expect(find.textContaining('아이 몫 ·'), findsNothing);
  });
}
