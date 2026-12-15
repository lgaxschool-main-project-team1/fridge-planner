// #309 R2 확인: 홈 화면에서 아이 몫 안내(child_tip)가 말줄임으로 잘리지 않고 승인 화면과 같은 문장으로 끝까지 보인다.
// 휴대전화 너비(412 논리 픽셀)에서 C001·C009의 분리 안내를 확인한다. 안내가 없으면(null) 홈 후보 줄은 식품군을 한 줄로 보여 준다.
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
const _familyNotice = '아직 가족 확인을 마친 메뉴가 없어요. 메뉴를 고르면 승인 전에 필요한 항목을 확인해요.';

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
  String pendingType = 'choose_menu',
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
            'type': pendingType,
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

Finder _confirmationBadgeFor(String name) => find.descendant(
      of: find.ancestor(of: find.text(name).last, matching: find.byType(Column)).first,
      matching: find.text('확인 필요'),
    );

void main() {
  testWidgets('홈 TOP 3 후보 줄은 C001·C009 아이 몫 안내를 자르지 않고, 안내가 없으면 식품군을 한 줄로 보여 준다', (tester) async {
    final m = AppModel(await _session(savedJob: 'a1'));
    addTearDown(m.dispose);
    await _pumpPhone(tester, m);

    expect(tester.takeException(), isNull);
    expect(find.text('추천 메뉴 TOP 3'), findsOneWidget);
    final fallback = _para(tester, '채소 식품군');
    expect(fallback.maxLines, 1); // 안내가 없을 때는 기존처럼 한 줄
    for (final tip in [_c001, _c009]) {
      final p = _para(tester, tip);
      expect(p.maxLines, isNull, reason: '$tip: 줄 수 제한 없이 끝까지 보여야 한다');
      expect(p.didExceedMaxLines, isFalse, reason: '$tip: 말줄임 없음');
      // 같은 글꼴의 한 줄 표시보다 높다 = 이 너비에서 실제로 줄바꿈됐다(전에는 이 자리에서 잘렸다)
      expect(p.size.height, greaterThan(fallback.size.height), reason: '$tip: 412 너비에서 두 줄 이상');
    }
  });

  group('#392 가족 확인 후보', () {
    testWidgets('A4에 일반 추천과 확인 필요 후보가 섞이면 false와 누락을 표시한다', (tester) async {
      final model = AppModel(await _session(savedJob: 'a1', options: [
        {'candidate_id': 'c1', 'name': '닭고기 채소볶음', 'family_confirmed': true},
        {'candidate_id': 'c2', 'name': '두부 채소 카레', 'family_confirmed': false, 'cooking_confirmed': true},
        {'candidate_id': 'c3', 'name': '감자조림', 'cooking_confirmed': false},
      ]));
      addTearDown(model.dispose);
      await _pumpPhone(tester, model);

      expect(find.text('저녁 후보 TOP 3'), findsOneWidget);
      expect(find.text(_familyNotice), findsNothing);
      expect(find.text('추천 1순위'), findsOneWidget);
      expect(_confirmationBadgeFor('닭고기 채소볶음'), findsNothing);
      expect(_confirmationBadgeFor('두부 채소 카레'), findsOneWidget);
      expect(_confirmationBadgeFor('감자조림'), findsOneWidget);
      expect(find.text('조리 확인 전'), findsOneWidget);

      await tester.tap(find.text('두부 채소 카레'));
      await tester.pump();
      expect(model.dinner.selectedCandidate, 'c2');
      expect(find.text('후보 2순위'), findsOneWidget);
      expect(find.text('추천 2순위'), findsNothing);
      expect(find.text('확인 필요'), findsNWidgets(3)); // 선택 카드와 두 후보 줄
    });

    testWidgets('A4 후보가 모두 false·null이면 고르기 버튼 위에 안내를 한 번만 표시한다', (tester) async {
      final model = AppModel(await _session(savedJob: 'a1', options: [
        {'candidate_id': 'c1', 'name': '두부 채소 카레', 'family_confirmed': false},
        {'candidate_id': 'c2', 'name': '감자조림', 'family_confirmed': null},
      ]));
      addTearDown(model.dispose);
      await _pumpPhone(tester, model);

      final notice = find.text(_familyNotice);
      final choose = find.text('이 메뉴로 준비하기');
      expect(notice, findsOneWidget);
      expect(tester.getTopLeft(notice).dy, lessThan(tester.getTopLeft(choose).dy));
      expect(find.text('확인 필요'), findsNothing);
      expect(find.text('저녁 후보 2개'), findsOneWidget);
    });

    for (final hasMenu in [true, false]) {
      testWidgets('A7에서 확인 필요 메뉴 유무($hasMenu)를 장보기와 구별한다', (tester) async {
        final model = AppModel(await _session(savedJob: 'a1', pendingType: 'choose_alternative', options: [
          if (hasMenu) {'id': 'menu-1', 'type': 'menu', 'name': '두부 채소 카레'},
          {'id': 'buy-1', 'type': 'shopping', 'items': []},
        ]));
        addTearDown(model.dispose);
        await _pumpPhone(tester, model);
        await tester.tap(find.text('이어서 하기'));
        await tester.pumpAndSettle();

        expect(find.text(_familyNotice), hasMenu ? findsOneWidget : findsNothing);
        expect(find.text('확인 필요'), findsNothing);
        expect(find.text('사 올게요'), findsOneWidget);
      });
    }

    testWidgets('A7에서 확인 필요 대체 메뉴를 골라도 성분 확인과 부모 승인을 차례대로 보낸다', (tester) async {
      final responses = <Object?>[];
      Map<String, Object?>? nextInput;
      const candidate = '두부 채소 카레';
      final model = AppModel(await _session(
        savedJob: 'a1',
        pendingType: 'choose_alternative',
        options: [
          {'id': 'menu-1', 'type': 'menu', 'name': '닭고기 채소볶음', 'family_confirmed': true},
          {'id': 'menu-2', 'type': 'menu', 'name': candidate, 'family_confirmed': false},
          {'id': 'buy-1', 'type': 'shopping', 'items': []},
        ],
        handleExtraRequest: (request) {
          final path = request.url.path;
          if (request.method == 'POST' && path.endsWith('/jobs/a1/responses')) {
            final response = jsonDecode(request.body) as Map<String, dynamic>;
            responses.add(response['data']);
            nextInput = switch (response['type']) {
              'choose_alternative' => {
                  'type': 'resolve_ingredients',
                  'items': [
                    {'ingredient_id': 'onion', 'name': '양파', 'allowed': ['exclude']},
                  ],
                },
              'resolve_ingredients' => {'type': 'approve_plan', 'menu': {'name': candidate}},
              'approve_plan' => null,
              _ => throw StateError('예상하지 않은 응답: ${response['type']}'),
            };
          } else if (!path.endsWith('/jobs/a1') || responses.isEmpty) {
            return null;
          }
          return _json({
            'job_id': 'a1',
            'graph': 'dinner_plan',
            'status': nextInput == null ? 'completed' : 'needs_input',
            'version': 2 + responses.length,
            'pending_input': nextInput,
            if (nextInput == null) 'result_status': 'approved',
          });
        },
      ));
      addTearDown(model.dispose);
      await _pumpPhone(tester, model);
      await tester.tap(find.text('이어서 하기'));
      await tester.pumpAndSettle();
      expect(find.text(_familyNotice), findsNothing);
      expect(find.text('확인 필요'), findsOneWidget);
      expect(_confirmationBadgeFor(candidate), findsOneWidget);
      expect(_confirmationBadgeFor('사 올게요'), findsNothing);

      await tester.tap(find.text(candidate));
      await tester.pump();
      await tester.tap(find.text('이걸로 할게요'));
      await tester.pumpAndSettle();
      expect(find.text('마지막으로 확인해 주세요'), findsOneWidget);
      expect(find.text('이 계획으로 승인하기'), findsNothing);
      expect(responses, [{'option_id': 'menu-2'}]);

      await tester.tap(find.text('이 재료 빼기'));
      await tester.pump();
      await tester.tap(find.text('확인 보내기'));
      await tester.pumpAndSettle();
      expect(find.text('부모 승인이 필요해요'), findsOneWidget);
      expect(responses, [
        {'option_id': 'menu-2'},
        {'items': [{'ingredient_id': 'onion', 'resolution': 'exclude'}]},
      ]);

      await tester.tap(find.text('이 계획으로 승인하기'));
      await tester.pumpAndSettle();
      expect(responses.last, {'approved': true});
      expect(model.dinner.snap?.status, 'completed');
    });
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

    testWidgets('cooking_confirmed가 false인 후보에만 "조리 확인 전"을 붙이고, 값이 없거나 true면 붙이지 않는다', (tester) async {
      final m = AppModel(await _session(savedJob: 'a1', options: [
        {'candidate_id': 'c1', 'name': '새우 두부 계란찜', 'is_new': true, 'child_tip': null, 'main_food_group': '단백질', 'cooking_confirmed': false},
        {'candidate_id': 'c2', 'name': '닭고기 채소볶음', 'is_new': false, 'child_tip': null, 'main_food_group': '단백질', 'cooking_confirmed': true},
        {'candidate_id': 'c3', 'name': '두부 채소 카레', 'is_new': true, 'child_tip': null, 'main_food_group': '채소'},
      ]));
      addTearDown(m.dispose);
      await _pumpPhone(tester, m);

      expect(tester.takeException(), isNull);
      // 1순위(선택된 후보)라 큰 카드와 TOP 3 줄에 하나씩
      expect(find.text('조리 확인 전'), findsNWidgets(2));
      expect(badgeInRow('새우 두부 계란찜'), isTrue);
      expect(badgeInRow('닭고기 채소볶음'), isFalse, reason: 'true면 표시하지 않는다');
      expect(badgeInRow('두부 채소 카레'), isFalse, reason: '값이 없으면 표시하지 않는다');

      // 조리 확인된 후보를 고르면 큰 카드의 표시는 사라지고 TOP 3 줄의 표시만 남는다
      await tester.tap(find.text('닭고기 채소볶음').last);
      await tester.pump(const Duration(milliseconds: 50));
      expect(find.text('조리 확인 전'), findsOneWidget);
      expect(badgeInRow('새우 두부 계란찜'), isTrue);
    });

    testWidgets('같은 아이 몫 문장이 두 후보 이상이면 그 줄은 식품군으로 바꾸고, 메뉴별 분리 안내는 그대로 보인다', (tester) async {
      final m = AppModel(await _session(savedJob: 'a1', options: [
        {'candidate_id': 'c1', 'name': '새우 두부 계란찜', 'is_new': true, 'child_tip': common, 'main_food_group': '단백질'},
        {'candidate_id': 'c2', 'name': '호박 고구마 스프', 'is_new': true, 'child_tip': '$common ', 'main_food_group': '채소'},
        {'candidate_id': 'c3', 'name': '고추잡채', 'is_new': true, 'child_tip': split, 'main_food_group': '채소'},
      ]));
      addTearDown(m.dispose);
      await _pumpPhone(tester, m);

      expect(tester.takeException(), isNull);
      expect(find.textContaining(common), findsNothing, reason: '같은 문장(앞뒤 공백 무시)이 두 번이면 TOP 3에서 숨긴다');
      expect(find.text('단백질 식품군'), findsOneWidget);
      expect(find.text('채소 식품군'), findsOneWidget);
      expect(find.text(split), findsOneWidget, reason: '분리 안내는 한 번뿐이라 그대로');
    });

    test('repeatedChildTips는 두 번 이상 나온 문장만 고른다', () {
      expect(
          repeatedChildTips([
            {'child_tip': common},
            {'child_tip': split},
            {'child_tip': null},
          ]),
          isEmpty);
      expect(
          repeatedChildTips([
            {'child_tip': common},
            {'child_tip': ' $common'},
            {'child_tip': ''},
            {'child_tip': ''},
          ]),
          {common});
    });

    test('top3SubLine: 겹친 팁이라도 식품군이 없으면 팁을 두고, 팁도 식품군도 없으면 줄을 비운다(#385 리뷰)', () {
      final rep = {common};
      expect(top3SubLine({'child_tip': split, 'main_food_group': '채소'}, rep), (split, true));
      expect(top3SubLine({'child_tip': common, 'main_food_group': '단백질'}, rep), ('단백질 식품군', false));
      expect(top3SubLine({'child_tip': common, 'main_food_group': null}, rep), (common, true));
      expect(top3SubLine({'child_tip': common, 'main_food_group': ' '}, rep), (common, true));
      expect(top3SubLine({'child_tip': null, 'main_food_group': '채소'}, rep), ('채소 식품군', false));
      expect(top3SubLine({'child_tip': null, 'main_food_group': null}, rep), isNull);
      expect(top3SubLine({'child_tip': '', 'main_food_group': ''}, rep), isNull);
      expect(top3SubLine({'child_tip': null, 'main_food_group': 0}, rep), isNull);
      expect(top3SubLine({'child_tip': common, 'main_food_group': 0}, rep), (common, true));
    });

    testWidgets('식품군이 없는 후보 줄에 빈 "식품군"만 보이지 않는다(#385 리뷰)', (tester) async {
      final m = AppModel(await _session(savedJob: 'a1', options: [
        {'candidate_id': 'c1', 'name': '새우 두부 계란찜', 'is_new': true, 'child_tip': common, 'main_food_group': '단백질'},
        {'candidate_id': 'c2', 'name': '호박 고구마 스프', 'is_new': true, 'child_tip': common, 'main_food_group': null},
        {'candidate_id': 'c3', 'name': '두부 채소 카레', 'is_new': true, 'child_tip': null},
      ]));
      addTearDown(m.dispose);
      await _pumpPhone(tester, m);

      expect(tester.takeException(), isNull);
      expect(find.text(' 식품군'), findsNothing);
      expect(find.text('식품군'), findsNothing);
      expect(find.text('단백질 식품군'), findsOneWidget); // 겹친 팁 → 식품군
      expect(find.text(common), findsOneWidget, reason: '식품군이 없는 c2는 겹친 팁이라도 그대로 둔다');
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
