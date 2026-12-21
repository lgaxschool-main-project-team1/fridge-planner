// PR511: narrow screens, large text, challenge amounts, and approval access.
import 'dart:convert';
import 'dart:io';

import 'package:flutter/material.dart';
import 'package:flutter/rendering.dart';
import 'package:flutter/services.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:mobile/app/app_model.dart';
import 'package:mobile/app/session.dart';
import 'package:mobile/core/theme.dart';
import 'package:mobile/data/models.dart' show DinnerPlanDetail;
import 'package:mobile/features/dinner/plan_screen.dart';
import 'package:mobile/features/dinner/dinner_flow_screen.dart';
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
Future<void> _pumpPhone(WidgetTester tester, AppModel m, {
  Size size = const Size(412, 4000),
  double textScale = 1,
  Widget? page,
  GlobalKey? captureKey,
}) async {
  tester.view.physicalSize = size;
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.reset);
  await tester.pumpWidget(MaterialApp(
    theme: Platform.environment['ONEEAT_LAYOUT_FONT'] == null ? buildTheme() : buildTheme().copyWith(
      textTheme: buildTheme().textTheme.apply(fontFamily: 'LayoutReview'),
    ),
    builder: (context, child) => MediaQuery(
      data: MediaQuery.of(context).copyWith(textScaler: TextScaler.linear(textScale)),
      child: child!,
    ),
    home: AppScope(model: m, child: RepaintBoundary(
      key: captureKey,
      child: page ?? const Scaffold(body: TodayScreen()),
    )),
  ));
  for (var i = 0; i < 4; i++) {
    await tester.pump(const Duration(milliseconds: 50));
  }
}

void main() {
  setUpAll(() async {
    final path = Platform.environment['ONEEAT_LAYOUT_FONT'];
    if (path != null) {
      await (FontLoader('LayoutReview')..addFont(Future.value(ByteData.sublistView(File(path).readAsBytesSync())))).load();
    }
  });
  for (final size in [const Size(320, 568), const Size(360, 640), const Size(393, 852)]) {
    for (final scale in [1.0, 1.5, 2.0]) {
      for (final childCount in [1, 2]) {
        testWidgets('#511 ${size.width} / $scale / 아이 $childCount: 승인·저장 화면의 긴 분량', (tester) async {
          final amount = '${childCount == 1 ? '' : '아이 1명당 '}데친 브로콜리 송이 2~3개(한 송이 3cm 안팎)';
          final ingredients = [
            {'ingredient_id': 'broccoli', 'name': '브로콜리', 'unit': 'g', 'need_min': 10, 'need_max': 20,
             'to_buy': true, 'display_amount': amount},
            {'ingredient_id': 'pork', 'name': '돼지고기', 'unit': 'g', 'need_min': 300, 'need_max': 300, 'to_buy': false},
          ];
          final saved = {..._plan(null), 'ingredients': ingredients, 'basis_servings': {'adult': 2, 'child': childCount}};
          final model = AppModel(await _session(savedJob: 'a1', handleExtraRequest: (req) {
            if (req.url.path.endsWith('/jobs/a1')) {
              return _json({'job_id': 'a1', 'graph': 'dinner_plan', 'status': 'needs_input', 'version': 1,
                'pending_input': {'type': 'approve_plan', 'menu': saved['menu'], 'ingredients': ingredients,
                  'basis_servings': {'adult': 2, 'child': childCount}}});
            }
            return null;
          }));
          addTearDown(model.dispose);
          await _pumpPhone(tester, model, size: size, textScale: scale, page: const DinnerFlowScreen());
          final vertical = find.byWidgetPredicate((w) => w is Scrollable && w.axisDirection == AxisDirection.down).first;
          await tester.scrollUntilVisible(find.text(amount), 120, scrollable: vertical);
          await tester.pump();
          expect(tester.takeException(), isNull);
          final para = tester.renderObject<RenderParagraph>(find.text(amount));
          expect(para.didExceedMaxLines, isFalse);
          if (size.width < 380 || scale > 1.3) {
            expect(para.size.width, greaterThanOrEqualTo(size.width - 80), reason: '큰 글자에서도 분량이 좁은 열에 몰리지 않는다');
          }
          expect(tester.getRect(find.text(amount)).right, lessThanOrEqualTo(size.width - 20));
          expect(find.text('300g'), findsOneWidget);
          expect(find.text('이 계획으로 승인하기').hitTestable(), findsOneWidget);
          expect(tester.renderObject<RenderParagraph>(find.text('이 계획으로 승인하기')).didExceedMaxLines, isFalse);

          await _pumpPhone(tester, model, size: size, textScale: scale, page: PlanScreen(plan: DinnerPlanDetail.fromJson(saved)));
          await tester.pump();
          expect(find.text('브로콜리 $amount'), findsOneWidget);
          expect(tester.takeException(), isNull);
          final pillText = find.text('브로콜리 $amount');
          final pp = tester.renderObject<RenderParagraph>(pillText);
          expect(pp.didExceedMaxLines, isFalse);
          expect(tester.getRect(pillText).right, lessThanOrEqualTo(size.width - 20));
        });
      }
    }
  }
}

