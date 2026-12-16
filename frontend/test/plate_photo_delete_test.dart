// #209 접시 사진 삭제: 실연동 도전 달력의 그날 기록 시트에서 부모만 사진을 지운다.
// 지워지면(200 또는 이미 없는 404) 달력을 새로 받고, 처리 중(409)·저장소 장애(503)면 시트를 그대로 두고 다시 누르게 안내한다.
import 'dart:async';
import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:mobile/app/app_model.dart';
import 'package:mobile/app/session.dart';
import 'package:mobile/core/api.dart';
import 'package:mobile/core/widgets.dart';
import 'package:mobile/data/oneeat_api.dart';
import 'package:mobile/features/challenge/challenge_screen.dart';
import 'package:mobile/features/challenge/challenge_store.dart';
import 'package:shared_preferences/shared_preferences.dart';

http.Response _json(Object body, [int status = 200]) =>
    http.Response.bytes(utf8.encode(jsonEncode(body)), status, headers: {'content-type': 'application/json'});

http.Response _error(int status, String code) => _json({
  'error': {'code': code, 'message': null},
}, status);

/// 서버 흉내: 달력의 매달 3일에 사진(IMG1)이 있는 맛봄 기록. 삭제가 성공하면 이후 달력에서 사진이 빠진다.
class _Server {
  _Server({this.deleteResponse, this.secondChild = false, this.calendarFails = false, this.photoResponse});
  final http.Response Function()? deleteResponse;
  final bool secondChild;
  final bool calendarFails;
  final Future<http.Response>? photoResponse;
  final deletes = <String>[];
  var calendarCalls = 0;
  var contentCalls = 0;
  var photoGone = false;

  MockClient get client => MockClient((req) async {
    final path = req.url.path;
    if (req.method == 'DELETE' && path.endsWith('/images/IMG1')) {
      deletes.add(path);
      final r = deleteResponse?.call() ?? _json({'image_id': 'IMG1', 'status': 'deleted'});
      if (r.statusCode == 200 || r.statusCode == 404) photoGone = true;
      return r;
    }
    if (path.endsWith('/v1/me')) {
      return _json({
        'user_id': 'u',
        'households': [
          {'household_id': 'H', 'role': 'parent'},
        ],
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
          if (secondChild)
            {'member_id': 'k2', 'kind': 'child', 'nickname': '바다', 'age': 4, 'affiliation': 'kindergarten'},
        ],
        'adult_count': 1,
        'child_count': secondChild ? 2 : 1,
        'adult_goal': null,
        'allergies': [],
      });
    }
    if (path.endsWith('/challenge')) {
      return _json({
        'current': {'vegetable': '브로콜리', 'start_date': '2026-11-30', 'previous_vegetables': <String>[], 'version': 3},
        'version': 3,
        'challenge_status': {'status': 'keep', 'vegetable': '브로콜리', 'menu_id': 'C001'},
        'options': {'status': 'ok', 'total': 0, 'items': <Object>[], 'next_offset': null, 'hidden': <String>[]},
      });
    }
    if (path.endsWith('/dinner-plans')) return _json({'items': <Object>[], 'next_cursor': null});
    if (path.endsWith('/plate-calendar')) {
      calendarCalls++;
      if (calendarFails) return _error(503, 'STORAGE_UNAVAILABLE');
      final month = req.url.queryParameters['month']!;
      return _json({
        'child_id': req.url.queryParameters['child_id'],
        'month': month,
        'days': [
          {
            'date': '$month-03',
            'status': 'tasted',
            'meal_status': 'confirmed',
            'vegetable': '브로콜리',
            'image_id': photoGone ? null : 'IMG1',
          },
        ],
      });
    }
    if (path.endsWith('/content')) {
      contentCalls++;
      if (photoResponse case final response?) return response;
    }
    return _json({}, 404); // 사진 콘텐츠(서명 URL)는 받지 못한 것으로 둔다
  });
}

Future<AppModel> _pump(WidgetTester tester, _Server server) async {
  final exp = DateTime.now().add(const Duration(minutes: 10)).millisecondsSinceEpoch;
  SharedPreferences.setMockInitialValues({'mode': 'live'});
  FlutterSecureStorage.setMockInitialValues({'oneeat_access_token': 'T1', 'oneeat_access_token_exp': '$exp'});
  final s = await Session.create(client: server.client);
  final m = AppModel(s);
  addTearDown(m.dispose);
  tester.view.physicalSize = const Size(1200, 5000);
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.reset);
  await tester.pumpWidget(
    MaterialApp(
      builder: (context, child) => ToastHost(child: child!),
      home: Scaffold(
        body: AppScope(model: m, child: const ChallengeScreen()),
      ),
    ),
  );
  await tester.pump(const Duration(milliseconds: 50));
  await tester.pump(const Duration(milliseconds: 50));
  return m;
}

/// 시트 애니메이션만큼 프레임을 넘긴다. 사진 로딩 표시가 계속 돌 수 있어 pumpAndSettle은 쓰지 않는다.
Future<void> _frames(WidgetTester tester) async {
  for (var i = 0; i < 8; i++) {
    await tester.pump(const Duration(milliseconds: 100));
  }
}

/// 달력에서 그달 3일 칸을 눌러 그날 기록 시트를 연다.
Future<void> _openDay3(WidgetTester tester, AppModel m) async {
  final mo = m.challenge.viewMonth;
  final cell = find.byWidgetPredicate((w) => w is Tap && (w.label ?? '').startsWith('$mo월 3일 '));
  await tester.ensureVisible(cell);
  await tester.tap(cell);
  await _frames(tester);
  expect(find.text('그날 접시 사진'), findsOneWidget);
}

Future<void> _confirmDelete(WidgetTester tester) async {
  await tester.tap(find.text('사진 삭제'));
  await _frames(tester);
  expect(find.text('접시 사진을 삭제할까요?'), findsOneWidget);
  await tester.tap(find.text('삭제하기'));
  await _frames(tester);
}

void main() {
  testWidgets('부모가 접시 사진을 삭제하면 DELETE를 보내고, 시트를 닫고, 달력을 새로 받아 사진 표시가 빠진다', (tester) async {
    final server = _Server();
    final m = await _pump(tester, server);
    await _openDay3(tester, m);
    final before = server.calendarCalls;

    await _confirmDelete(tester);

    expect(server.deletes.single, endsWith('/v1/households/H/images/IMG1'));
    expect(find.text('접시 사진을 삭제했어요. 식후 기록은 그대로예요'), findsOneWidget);
    expect(find.text('그날 접시 사진'), findsNothing, reason: '지워지면 그날 기록 시트를 닫는다');
    expect(server.calendarCalls, greaterThan(before), reason: '달력을 새로 받는다');
    await tester.pump(const Duration(seconds: 3)); // 토스트 타이머 정리
  });

  testWidgets('다른 달을 보다가 오늘을 누르면 이번 달로 돌아온다', (tester) async {
    final m = await _pump(tester, _Server());
    expect((m.challenge.viewYear, m.challenge.viewMonth), (m.today.year, m.today.month), reason: '처음부터 이번 달을 연다');
    m.challenge.moveMonth(-2);
    await _frames(tester);
    expect(find.text('${m.today.year}년 ${m.today.month}월'), findsNothing);

    final today = find.byWidgetPredicate((w) => w is Tap && w.label == '오늘 날짜로');
    await tester.ensureVisible(today);
    await tester.tap(today);
    await _frames(tester);

    expect(m.challenge.viewYear, m.today.year);
    expect(m.challenge.viewMonth, m.today.month);
    expect(find.text('${m.today.year}년 ${m.today.month}월'), findsOneWidget);

    // 좁은 화면(320)에서도 '오늘'과 '다음 달'의 터치 영역이 겹치지 않는다(#399 리뷰)
    Finder button(String label) => find.byWidgetPredicate((w) => w is Tap && w.label == label);
    tester.view.physicalSize = const Size(320, 2400);
    tester.view.devicePixelRatio = 1;
    await _frames(tester);
    tester.takeException(); // 화면의 다른 좁은 폭 넘침은 이 검사 대상이 아니다
    expect(tester.getRect(button('오늘 날짜로')).overlaps(tester.getRect(button('다음 달'))), isFalse);
    expect(tester.getSize(button('오늘 날짜로')).width, lessThan(80), reason: '글자 크기만큼의 작은 버튼');
  });

  testWidgets('사진이 있는 날은 칸에서 사진을 받고, 받지 못해도 날짜는 남는다', (tester) async {
    final server = _Server();
    final m = await _pump(tester, server);
    await _frames(tester);
    final cell = find.byWidgetPredicate((w) => w is Tap && (w.label ?? '').startsWith('${m.challenge.viewMonth}월 3일 '));

    expect(server.contentCalls, 1, reason: '사진이 있는 3일 칸만 한 번 받는다');
    expect(find.descendant(of: cell, matching: find.text('3')), findsOneWidget);
    expect(tester.takeException(), isNull);
  });

  testWidgets('선택한 아이와 월의 접시 달력 아래에 저장 버튼을 표시한다', (tester) async {
    final m = await _pump(tester, _Server(secondChild: true));
    m.challenge.selectKid('k2');
    m.challenge.moveMonth(-1);
    await _frames(tester);

    final save = find.widgetWithText(Btn, '접시 달력 저장하기');
    final heading = find.text('바다의 접시 달력');
    final analysis = find.text('바다의 ${m.challenge.viewMonth}월 식단 분석 보기');
    final privacy = find.textContaining('사진 앱 설정에 따라 자동 백업될 수 있어요');
    expect(heading, findsOneWidget);
    expect(find.textContaining('하늘의 접시 달력'), findsNothing);
    expect(find.text('${m.challenge.viewYear}년 ${m.challenge.viewMonth}월'), findsOneWidget);
    expect(tester.widget<Btn>(save).onTap, isNotNull);
    expect(tester.getTopLeft(save).dy, greaterThan(tester.getBottomLeft(heading).dy));
    expect(tester.getBottomLeft(privacy).dy, lessThan(tester.getTopLeft(save).dy));
    expect(tester.getBottomLeft(save).dy, lessThan(tester.getTopLeft(analysis).dy));
  });

  testWidgets('접시 사진 응답을 기다리며 사진을 받지 못하면 빈 달력을 사진 앱에 쓰지 않는다', (tester) async {
    final photo = Completer<http.Response>();
    final galleryCalls = <MethodCall>[];
    const gallery = MethodChannel('gal');
    final messenger = tester.binding.defaultBinaryMessenger;
    messenger.setMockMethodCallHandler(gallery, (call) async {
      galleryCalls.add(call);
      return null;
    });
    addTearDown(() => messenger.setMockMethodCallHandler(gallery, null));
    await _pump(tester, _Server(photoResponse: photo.future));
    await _frames(tester);

    await tester.tap(find.text('접시 달력 저장하기'));
    await tester.pump();
    expect(find.text('접시 사진 확인 및 저장 중'), findsOneWidget);
    expect(galleryCalls, isEmpty);

    photo.complete(_error(404, 'NOT_FOUND'));
    await _frames(tester);
    expect(find.text('접시 사진을 모두 불러오지 못했어요. 다시 저장해 주세요'), findsOneWidget);
    expect(galleryCalls, isEmpty);
    expect(tester.widget<Btn>(find.widgetWithText(Btn, '접시 달력 저장하기')).onTap, isNotNull);
    await tester.pump(const Duration(seconds: 3));
  });

  testWidgets('저장 중 다른 아이를 봤다가 돌아오면 이전 사진 준비 결과로 저장하지 않는다', (tester) async {
    final photo = Completer<http.Response>();
    final galleryCalls = <MethodCall>[];
    const gallery = MethodChannel('gal');
    final messenger = tester.binding.defaultBinaryMessenger;
    messenger.setMockMethodCallHandler(gallery, (call) async {
      galleryCalls.add(call);
      return null;
    });
    addTearDown(() => messenger.setMockMethodCallHandler(gallery, null));
    final m = await _pump(tester, _Server(secondChild: true, photoResponse: photo.future));
    await _frames(tester);

    await tester.tap(find.text('접시 달력 저장하기'));
    await tester.pump();
    expect(find.text('접시 사진 확인 및 저장 중'), findsOneWidget);

    // 저장을 기다리는 동안 다른 아이로 갔다가 원래 아이로 돌아온다(사진 캐시가 비워진다).
    m.challenge.selectKid('k2');
    await _frames(tester);
    m.challenge.selectKid('k1');
    await _frames(tester);

    photo.complete(_error(404, 'NOT_FOUND'));
    await _frames(tester);
    expect(find.text('보는 달력이 바뀌었어요. 다시 저장해 주세요'), findsOneWidget);
    expect(galleryCalls, isEmpty);
    expect(tester.widget<Btn>(find.widgetWithText(Btn, '접시 달력 저장하기')).onTap, isNotNull);
    await tester.pump(const Duration(seconds: 3));
  });

  testWidgets('달력 조회 실패 시 저장을 막고 다시 불러오는 방법을 안내한다', (tester) async {
    await _pump(tester, _Server(calendarFails: true));
    await _frames(tester);

    expect(find.text('접시 달력을 불러오지 못했어요'), findsOneWidget);
    expect(find.text('달력의 다시 시도 버튼을 눌러 불러온 뒤 저장할 수 있어요.'), findsOneWidget);
    expect(tester.widget<Btn>(find.widgetWithText(Btn, '접시 달력 저장하기')).onTap, isNull);
  });

  testWidgets('취소하면 사진을 지우지 않는다', (tester) async {
    final server = _Server();
    final m = await _pump(tester, server);
    await _openDay3(tester, m);
    await tester.tap(find.text('사진 삭제'));
    await _frames(tester);
    await tester.tap(find.text('취소'));
    await _frames(tester);
    expect(server.deletes, isEmpty);
    expect(find.text('그날 접시 사진'), findsOneWidget);
  });

  testWidgets('처리 중(409 IMAGE_PROCESSING)이면 시트를 그대로 두고 잠시 뒤 다시 누르게 안내한다', (tester) async {
    final server = _Server(deleteResponse: () => _error(409, 'IMAGE_PROCESSING'));
    final m = await _pump(tester, server);
    await _openDay3(tester, m);
    final before = server.calendarCalls;

    await _confirmDelete(tester);

    expect(server.deletes, hasLength(1));
    expect(find.text('사진을 아직 정리하고 있어요. 잠시 뒤 다시 삭제해 주세요'), findsOneWidget);
    expect(find.text('그날 접시 사진'), findsOneWidget, reason: '지우지 못했으니 시트를 닫지 않는다');
    expect(find.text('사진 삭제'), findsOneWidget, reason: '다시 누를 수 있다');
    expect(server.calendarCalls, before);
    await tester.pump(const Duration(seconds: 3));
  });

  test('저장소 장애(503)는 지우지 못한 것, 이미 없는 사진(404)은 지워진 것으로 본다', () async {
    SharedPreferences.setMockInitialValues({});
    final prefs = await SharedPreferences.getInstance();
    Future<({bool gone, String message})> run(http.Response r, {bool parent = true}) async {
      var called = 0;
      final api = OneEatApi(
        ApiClient(
          baseUrl: 'https://x/api',
          token: () async => 'T',
          onUnauthorized: (_) {},
          client: MockClient((_) async {
            called++;
            return r;
          }),
        ),
        IdempotencyKeys(prefs),
      );
      final store = ChallengeStore(demo: false, api: api, hid: 'H', isParent: parent);
      addTearDown(store.dispose);
      final out = await store.deletePlatePhoto('IMG1');
      if (!parent) expect(called, 0, reason: '구성원은 요청을 보내지 않는다');
      return out;
    }

    final unavailable = await run(_error(503, 'IMAGE_STORE_UNAVAILABLE'));
    expect(unavailable.gone, isFalse);
    expect(unavailable.message, '사진 저장소가 잠시 응답하지 않아요. 잠시 뒤 다시 삭제해 주세요');

    final missing = await run(_error(404, 'IMAGE_NOT_FOUND'));
    expect(missing.gone, isTrue);
    expect(missing.message, '이미 지워진 사진이에요');

    final member = await run(_json({'image_id': 'IMG1', 'status': 'deleted'}), parent: false);
    expect(member.gone, isFalse);
  });
}
