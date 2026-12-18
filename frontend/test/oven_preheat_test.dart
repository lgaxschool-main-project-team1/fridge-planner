// 오븐 예열: 버튼 → 원잇 서버 요청 → 오븐 상태 표시, 실패·재시도, 표시 조건(#124).
import 'dart:async';
import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:mobile/app/app_model.dart';
import 'package:mobile/app/session.dart';
import 'package:mobile/core/widgets.dart';
import 'package:mobile/data/models.dart';
import 'package:mobile/features/dinner/oven_preheat_card.dart';
import 'package:mobile/features/dinner/plan_screen.dart';
import 'package:mobile/features/family/family_screen.dart';
import 'package:mobile/features/today/today_screen.dart';
import 'package:shared_preferences/shared_preferences.dart';

http.Response _json(Object body, [int status = 200]) =>
    http.Response.bytes(utf8.encode(jsonEncode(body)), status, headers: {'content-type': 'application/json'});

http.Response _err(int status, String code, String message) => _json({
      'error': {'code': code, 'message': message, 'request_id': 'r'}
    }, status);

String _today() => DateTime.now().toUtc().add(const Duration(hours: 9)).toIso8601String().substring(0, 10);

Map<String, Object?> _plan({bool oven = true, String? day}) => {
      'plan_id': 'P1',
      'meal_date': day ?? _today(),
      'version': 1,
      'status': 'approved',
      'menu': {'menu_id': 'F0873', 'version': 1, 'name': '고등어구이'},
      'approved_at': null,
      'oven_preheat_supported': oven,
      'food_groups': <String>[],
      'meal_record_jobs': <Object>[],
    };

/// 서버 흉내. 예열 요청을 모으고, 정한 응답을 차례로 준다.
class _Server {
  _Server({this.role = 'parent', this.source = 'team_mock', Map<String, Object?>? plan}) : plan = plan ?? _plan();
  final String role;
  final String source;
  final Map<String, Object?> plan;
  String state = 'INITIAL';
  http.Response? stateError;
  final presses = <http.Request>[];
  final answers = <FutureOr<http.Response> Function()>[];

  Future<http.Response> call(http.Request req) async {
    final path = req.url.path;
    if (path.endsWith('/v1/me')) {
      return _json({
        'user_id': 'u',
        'households': [
          {'household_id': 'H', 'role': role}
        ]
      });
    }
    if (path.endsWith('/oven-preheat')) {
      presses.add(req);
      if (answers.isNotEmpty) return answers.removeAt(0)();
      state = 'PREHEATING';
      return _json({'preheat_id': 'x', 'plan_id': 'P1', 'status': 'requested', 'source': source});
    }
    if (path.endsWith('/appliances')) {
      return _json({
        'oven': {'preheat_supported': true, 'source': source}
      });
    }
    if (path.endsWith('/appliances/oven')) return stateError ?? _json({'state': state, 'source': source});
    if (path.endsWith('/dinner-plans/P1')) return _json(plan);
    if (path.endsWith('/dinner-plans')) {
      return _json({
        'items': [
          {'plan_id': 'P1', 'meal_date': plan['meal_date'], 'status': 'approved', 'menu': plan['menu'], 'approved_at': null},
        ],
        'next_cursor': null,
      });
    }
    return _json({}, 404);
  }
}

Future<void> _pump(WidgetTester tester, _Server server, Widget Function() child) async {
  final exp = DateTime.now().add(const Duration(minutes: 10)).millisecondsSinceEpoch;
  SharedPreferences.setMockInitialValues({'mode': 'live'});
  FlutterSecureStorage.setMockInitialValues({'oneeat_access_token': 'T1', 'oneeat_access_token_exp': '$exp'});
  final m = AppModel(await Session.create(client: MockClient(server.call)));
  addTearDown(m.dispose);
  tester.view.physicalSize = const Size(412, 4000);
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.reset);
  await tester.pumpWidget(MaterialApp(home: AppScope(model: m, child: ToastHost(child: Scaffold(body: child())))));
  await _settle(tester);
}

Future<void> _settle(WidgetTester tester) async {
  for (var i = 0; i < 8; i++) {
    await tester.pump(const Duration(milliseconds: 50));
  }
}

Widget _planScreen(_Server s, {bool fromHistory = false}) =>
    PlanScreen(plan: DinnerPlanDetail.fromJson(s.plan), fromHistory: fromHistory);

void main() {
  testWidgets('누르면 서버에 예열을 요청하고 오븐에서 읽은 진행 상태와 팀 Mock 표시를 보여 준다', (tester) async {
    final s = _Server();
    await _pump(tester, s, () => _planScreen(s));
    expect(s.presses, isEmpty, reason: '누르기 전에는 요청하지 않는다');
    expect(find.text('팀 Mock 오븐'), findsOneWidget);
    expect(find.textContaining('실제 LG 오븐은 켜지지 않아요'), findsOneWidget);

    await tester.tap(find.text('오븐 예열'));
    await _settle(tester);
    expect(s.presses.single.method, 'POST');
    expect(s.presses.single.url.path, endsWith('/v1/households/H/dinner-plans/P1/oven-preheat'));
    expect(s.presses.single.headers['Idempotency-Key'], isNotEmpty);
    expect(find.text('예열 중이에요'), findsOneWidget);

    s.state = 'PREHEATING_IS_DONE';
    await tester.pump(OvenPreheatCard.pollEvery);
    await _settle(tester);
    expect(find.text('예열이 끝났어요'), findsOneWidget);
  });

  testWidgets('연속으로 눌러도 요청은 한 번만 간다', (tester) async {
    final s = _Server();
    final gate = Completer<http.Response>();
    s.answers.add(() => gate.future);
    await _pump(tester, s, () => _planScreen(s));
    await tester.tap(find.text('오븐 예열'));
    await tester.tap(find.text('오븐 예열'), warnIfMissed: false);
    await tester.pump(const Duration(milliseconds: 50));
    expect(find.text('잠시만요'), findsOneWidget);
    await tester.tap(find.text('잠시만요'), warnIfMissed: false);
    gate.complete(_json({'status': 'requested'}));
    await _settle(tester);
    expect(s.presses, hasLength(1));
  });

  testWidgets('시간 초과면 실패를 보여 주고 다시 시도할 때 같은 요청 키를 쓴다', (tester) async {
    final s = _Server();
    s.answers.add(() => _err(504, 'OVEN_TIMEOUT', '오븐이 제때 응답하지 않았어요. 다시 시도해 주세요.'));
    await _pump(tester, s, () => _planScreen(s));
    await tester.tap(find.text('오븐 예열'));
    await _settle(tester);
    expect(find.text('예열을 요청하지 못했어요'), findsOneWidget);
    expect(find.textContaining('제때 응답하지 않았어요'), findsOneWidget);
    expect(find.text('팀 Mock 오븐'), findsOneWidget);

    await tester.tap(find.text('다시 시도'));
    await _settle(tester);
    expect(s.presses, hasLength(2));
    expect(s.presses[1].headers['Idempotency-Key'], s.presses[0].headers['Idempotency-Key']);
    expect(find.text('예열 중이에요'), findsOneWidget);
    await tester.pumpWidget(const SizedBox());
  });

  testWidgets('원격 제어 꺼짐 안내를 그대로 보여 준다', (tester) async {
    final s = _Server();
    s.answers.add(() => _err(409, 'OVEN_REMOTE_CONTROL_OFF', '오븐의 원격 제어가 꺼져 있어요.'));
    await _pump(tester, s, () => _planScreen(s));
    await tester.tap(find.text('오븐 예열'));
    await _settle(tester);
    expect(find.textContaining('원격 제어가 꺼져 있어요'), findsOneWidget);
  });

  testWidgets('요청은 됐지만 상태를 못 읽으면 예열 중이라고 말하지 않는다', (tester) async {
    final s = _Server();
    s.answers.add(() {
      s.stateError = _err(503, 'OVEN_UNAVAILABLE', '오븐에 연결하지 못했어요.');
      return _json({'status': 'requested'});
    });
    await _pump(tester, s, () => _planScreen(s));
    await tester.tap(find.text('오븐 예열'));
    await _settle(tester);
    expect(find.text('예열을 요청했어요'), findsOneWidget);
    expect(find.text('예열 중이에요'), findsNothing);
    expect(find.text('상태 다시 확인'), findsOneWidget);
  });

  testWidgets('LG 가상 오븐이면 팀 Mock이라고 표시하지 않는다', (tester) async {
    final s = _Server(source: 'thinq_virtual');
    await _pump(tester, s, () => _planScreen(s));
    expect(find.text('LG 가상 오븐'), findsOneWidget);
    expect(find.textContaining('팀 Mock'), findsNothing);
  });

  for (final (name, server) in [
    ('구성원', _Server(role: 'member')),
    ('오븐을 쓰지 않는 메뉴', _Server(plan: _plan(oven: false))),
    ('지난 날짜 계획', _Server(plan: _plan(day: '2026-12-01'))),
  ]) {
    testWidgets('$name에는 예열 카드를 보이지 않는다', (tester) async {
      await _pump(tester, server, () => _planScreen(server, fromHistory: true));
      expect(find.byType(OvenPreheatCard), findsNothing);
    });
  }

  testWidgets('홈 오븐 버튼은 오븐 메뉴면 예열 카드로 가고, 아니면 이유를 알려 준다', (tester) async {
    final s = _Server();
    await _pump(tester, s, () => const TodayScreen());
    await tester.tap(find.text('오븐 예열'));
    await _settle(tester);
    await tester.pump(const Duration(seconds: 1));
    expect(find.byType(OvenPreheatCard), findsOneWidget);
    expect(s.presses, isEmpty, reason: '화면만 열고 오븐은 켜지 않는다');

    final stove = _Server(plan: _plan(oven: false));
    await tester.pumpWidget(const SizedBox());
    await _pump(tester, stove, () => const TodayScreen());
    await tester.tap(find.text('오븐 예열'));
    await tester.pump();
    expect(find.text('오늘 메뉴는 오븐을 쓰지 않아요'), findsOneWidget);
    await tester.pump(const Duration(seconds: 5));
  });

  testWidgets('내 가족의 ThinQ 연동은 오븐 상태를 읽어 팀 Mock임을 알린다', (tester) async {
    final s = _Server();
    await _pump(tester, s, () => const FamilyScreen());
    await tester.tap(find.text('LG ThinQ 연동'));
    await _settle(tester);
    expect(find.text('팀 Mock 오븐 연결됨 · 대기 중 (실제 LG 오븐 아님)'), findsOneWidget);
    expect(s.presses, isEmpty);
    await tester.pump(const Duration(seconds: 5));
  });
}
