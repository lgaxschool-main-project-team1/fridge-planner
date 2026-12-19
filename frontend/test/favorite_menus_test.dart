// 우리 집 단골 메뉴(기획서 10쪽 1번, #110·#272): 칩으로 최대 20개 고르기, 저장·건너뛰기·버전 충돌.
import 'dart:async';
import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:mobile/core/api.dart';
import 'package:mobile/data/oneeat_api.dart';
import 'package:mobile/features/family/favorite_menus_screen.dart';
import 'package:shared_preferences/shared_preferences.dart';

http.Response _json(Object? body, [int status = 200]) =>
    http.Response.bytes(utf8.encode(jsonEncode(body)), status, headers: {'content-type': 'application/json'});

Map<String, Object?> _menu(String id, String name) => {'menu_id': id, 'name': name, 'version': 1};

/// 가짜 서버: 단골 조회·저장과 메뉴 목록. [menus]는 이름순, 단골은 앞으로.
class _Server {
  _Server({
    this.menus = const [],
    this.saved = const [],
    this.version = 0,
    this.conflictOnce = false,
    this.unavailableOnce = false,
    this.changedMeanwhile = false,
    this.saveGate,
    this.searchGates = const {},
  });
  final List<Map<String, Object?>> menus;
  List<String> saved;
  int version;
  bool conflictOnce;

  /// 한 번은 검수되지 않은 메뉴라며 422를 돌려준다. [changedMeanwhile]이면 그사이 다른 부모가 단골을 바꾼 것으로 한다.
  bool unavailableOnce;
  final bool changedMeanwhile;
  final Future<void>? saveGate;
  final Map<String, Future<void>> searchGates;
  final puts = <Map<String, dynamic>>[];
  final listQueries = <Map<String, String>>[];

  Future<http.Response> handle(http.Request r) async {
    final path = r.url.path;
    if (path.endsWith('/favorite-menus') && r.method == 'GET') {
      return _json({'version': version, 'menu_ids': saved});
    }
    if (path.endsWith('/favorite-menus') && r.method == 'PUT') {
      final body = jsonDecode(r.body) as Map<String, dynamic>;
      puts.add(body);
      if (saveGate case final wait?) await wait;
      if (unavailableOnce) {
        unavailableOnce = false;
        if (changedMeanwhile) {
          saved = ['m2'];
          version += 1;
        }
        return _json({'error': {'code': 'FAVORITE_MENU_UNAVAILABLE', 'message': '검수된 메뉴를 다시 선택해 주세요.'}}, 422);
      }
      if (conflictOnce) {
        conflictOnce = false;
        saved = ['m2'];
        version += 1;
        return _json({'error': {'code': 'VERSION_CONFLICT', 'message': '최신 단골 목록을 다시 조회해 주세요.'}}, 409);
      }
      saved = [for (final id in body['menu_ids'] as List) '$id'];
      version += 1;
      return _json({'version': version, 'menu_ids': saved});
    }
    if (path.endsWith('/menus')) {
      final q = r.url.queryParameters;
      listQueries.add(q);
      if (searchGates[q['q']] case final wait?) await wait;
      var items = [
        for (final m in menus)
          if ((q['q'] ?? '').isEmpty || '${m['name']}'.contains(q['q']!)) {...m, 'favorite': saved.contains(m['menu_id'])},
      ];
      if (q['favorite_only'] == 'true') items = [for (final m in items) if (m['favorite'] == true) m];
      final offset = int.parse(q['offset'] ?? '0');
      final limit = int.parse(q['limit'] ?? '20');
      final page = items.skip(offset).take(limit).toList();
      final next = offset + limit < items.length ? offset + limit : null;
      return _json({'status': items.isEmpty ? 'not_found' : 'ok', 'total': items.length, 'next_offset': next, 'items': page});
    }
    return _json({'error': {'code': 'NOT_FOUND'}}, 404);
  }
}

Future<OneEatApi> _api(_Server server) async {
  SharedPreferences.setMockInitialValues({});
  return OneEatApi(
    ApiClient(baseUrl: 'https://example.test', token: () async => 'token', onUnauthorized: (_) {}, client: MockClient(server.handle)),
    IdempotencyKeys(await SharedPreferences.getInstance()),
  );
}

/// 화면을 띄우고 닫힐 때 돌려준 값을 받는다.
Future<List<bool?>> _open(WidgetTester tester, FavoriteMenuSource source, {bool firstRun = false}) async {
  final popped = <bool?>[];
  await tester.pumpWidget(MaterialApp(
    home: Builder(
      builder: (context) => Scaffold(
        body: Center(
          child: TextButton(
            onPressed: () async => popped.add(await Navigator.of(context).push<bool>(
                MaterialPageRoute(builder: (_) => FavoriteMenusScreen(source: source, firstRun: firstRun)))),
            child: const Text('열기'),
          ),
        ),
      ),
    ),
  ));
  await tester.tap(find.text('열기'));
  await tester.pumpAndSettle();
  return popped;
}

/// 저장 후 토스트 타이머를 흘려보낸다.
Future<void> _drain(WidgetTester tester) async {
  await tester.pump(const Duration(seconds: 4));
  await tester.pumpAndSettle();
}

void main() {
  testWidgets('부모가 칩으로 단골을 고르면 고른 순서대로 저장한다', (tester) async {
    final server = _Server(menus: [_menu('m1', '카레라이스'), _menu('m2', '두부조림'), _menu('m3', '고등어구이')]);
    final popped = await _open(tester, LiveFavoriteMenus(await _api(server), 'home'));
    expect(find.text('0/20'), findsOneWidget);
    expect(server.listQueries.last['sort'], 'favorites_first');

    await tester.tap(find.widgetWithText(FilterChip, '두부조림'));
    await tester.tap(find.widgetWithText(FilterChip, '카레라이스'));
    await tester.pump();
    expect(find.text('2/20'), findsOneWidget);
    expect(find.widgetWithText(InputChip, '두부조림'), findsOneWidget);

    await tester.tap(find.text('저장하기'));
    await tester.pumpAndSettle();
    expect(server.puts.single, {'expected_version': 0, 'menu_ids': ['m2', 'm1']});
    expect(popped, [true]);
    await _drain(tester);
  });

  testWidgets('저장된 단골은 처음부터 골라져 있고, 빼면 빈 목록도 저장한다', (tester) async {
    final server = _Server(menus: [_menu('m1', '카레라이스'), _menu('m2', '두부조림')], saved: ['m2'], version: 3);
    await _open(tester, LiveFavoriteMenus(await _api(server), 'home'));
    expect(find.text('1/20'), findsOneWidget);
    expect(find.widgetWithText(InputChip, '두부조림'), findsOneWidget);

    await tester.tap(find.byTooltip('두부조림 빼기'));
    await tester.pump();
    await tester.tap(find.text('저장하기'));
    await tester.pumpAndSettle();
    expect(server.puts.single, {'expected_version': 3, 'menu_ids': <String>[]});
    await _drain(tester);
  });

  testWidgets('처음 설정에서 건너뛰면 저장 요청을 보내지 않는다', (tester) async {
    final server = _Server(menus: [_menu('m1', '카레라이스')]);
    final popped = await _open(tester, LiveFavoriteMenus(await _api(server), 'home'), firstRun: true);
    expect(find.text('건너뛰기'), findsOneWidget);
    await tester.tap(find.text('건너뛰기'));
    await tester.pumpAndSettle();
    expect(server.puts, isEmpty);
    expect(popped, [false]);
  });

  testWidgets('20개를 넘게 고를 수 없다', (tester) async {
    final menus = [for (var i = 1; i <= 21; i++) _menu('m$i', '메뉴${i.toString().padLeft(2, '0')}')];
    final server = _Server(menus: menus);
    // 칩 21개와 고른 칩이 한 화면에 들어가도록 세로를 늘린다(아래 고정 버튼에 가리지 않게).
    tester.view.physicalSize = const Size(800, 2400);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    await _open(tester, LiveFavoriteMenus(await _api(server), 'home'));
    for (var i = 1; i <= 21; i++) {
      final chip = find.widgetWithText(FilterChip, '메뉴${i.toString().padLeft(2, '0')}');
      await tester.tap(chip);
      await tester.pump();
    }
    expect(find.text('20/20'), findsOneWidget);
    expect(find.widgetWithText(InputChip, '메뉴21'), findsNothing);
    await _drain(tester);
  });

  testWidgets('다른 부모가 먼저 바꿨으면 최신 단골을 다시 보여 주고 화면을 닫지 않는다', (tester) async {
    final server = _Server(menus: [_menu('m1', '카레라이스'), _menu('m2', '두부조림')], conflictOnce: true);
    final popped = await _open(tester, LiveFavoriteMenus(await _api(server), 'home'));
    await tester.tap(find.widgetWithText(FilterChip, '카레라이스'));
    await tester.pump();
    await tester.tap(find.text('저장하기'));
    await tester.pumpAndSettle();
    expect(server.puts, hasLength(1));
    expect(popped, isEmpty);
    expect(find.widgetWithText(InputChip, '두부조림'), findsOneWidget);
    expect(find.widgetWithText(InputChip, '카레라이스'), findsNothing);
    await _drain(tester);
  });

  testWidgets('검수되지 않은 메뉴(422)면 고르던 단골을 그대로 두고 같은 버전으로 다시 저장한다', (tester) async {
    final server = _Server(menus: [_menu('m1', '카레라이스'), _menu('m2', '두부조림')], version: 2, unavailableOnce: true);
    final popped = await _open(tester, LiveFavoriteMenus(await _api(server), 'home'));
    await tester.tap(find.widgetWithText(FilterChip, '카레라이스'));
    await tester.pump();
    await tester.tap(find.text('저장하기'));
    await tester.pumpAndSettle();
    expect(popped, isEmpty);
    expect(find.widgetWithText(InputChip, '카레라이스'), findsOneWidget, reason: '고르던 내용 유지');
    await tester.tap(find.text('저장하기'));
    await tester.pumpAndSettle();
    expect(server.puts.last, {'expected_version': 2, 'menu_ids': ['m1']});
    expect(popped, [true]);
    await _drain(tester);
  });

  testWidgets('422 뒤 다시 읽을 때 다른 부모가 바꿨으면 덮어쓰지 않고 최신 단골을 보여 준다(#373 리뷰)', (tester) async {
    final server = _Server(
        menus: [_menu('m1', '카레라이스'), _menu('m2', '두부조림')], version: 2, unavailableOnce: true, changedMeanwhile: true);
    final popped = await _open(tester, LiveFavoriteMenus(await _api(server), 'home'));
    await tester.tap(find.widgetWithText(FilterChip, '카레라이스'));
    await tester.pump();
    await tester.tap(find.text('저장하기'));
    await tester.pumpAndSettle();
    expect(popped, isEmpty);
    expect(find.widgetWithText(InputChip, '두부조림'), findsOneWidget);
    expect(find.widgetWithText(InputChip, '카레라이스'), findsNothing);
    expect(server.puts, hasLength(1), reason: '최신 버전으로 몰래 다시 저장하지 않는다');
    await _drain(tester);
  });

  testWidgets('이름으로 검색하면 검색어를 서버에 보낸다', (tester) async {
    final server = _Server(menus: [_menu('m1', '카레라이스'), _menu('m2', '두부조림')]);
    await _open(tester, LiveFavoriteMenus(await _api(server), 'home'));
    await tester.enterText(find.byType(TextField), '두부');
    await tester.tap(find.byTooltip('단골 메뉴 검색'));
    await tester.pumpAndSettle();
    expect(server.listQueries.last['q'], '두부');
    expect(find.widgetWithText(FilterChip, '두부조림'), findsOneWidget);
    expect(find.widgetWithText(FilterChip, '카레라이스'), findsNothing);
  });

  testWidgets('저장 응답을 기다리는 동안 두 뒤로가기를 막고 저장이 끝나면 한 번만 닫는다', (tester) async {
    final save = Completer<void>();
    final server = _Server(menus: [_menu('m1', '카레라이스')], saveGate: save.future);
    final popped = await _open(tester, LiveFavoriteMenus(await _api(server), 'home'), firstRun: true);
    await tester.tap(find.widgetWithText(FilterChip, '카레라이스'));
    await tester.pump();
    await tester.tap(find.text('단골 저장하고 시작하기'));
    await tester.pump();

    await tester.tap(find.bySemanticsLabel('뒤로'));
    await tester.binding.handlePopRoute();
    await tester.pump(const Duration(milliseconds: 350));
    expect(popped, isEmpty);
    expect(find.text('우리 집 단골 메뉴'), findsOneWidget);
    expect(server.puts, hasLength(1));

    save.complete();
    await tester.pumpAndSettle();
    expect(popped, [true]);
    expect(find.text('열기'), findsOneWidget);
    await _drain(tester);
  });

  testWidgets('두 번째 검색 응답 뒤에 첫 응답이 와도 마지막 검색 결과를 유지한다', (tester) async {
    final first = Completer<void>();
    final second = Completer<void>();
    final server = _Server(
      menus: [_menu('m1', '카레라이스'), _menu('m2', '두부조림')],
      searchGates: {'카레': first.future, '두부': second.future},
    );
    await _open(tester, LiveFavoriteMenus(await _api(server), 'home'));
    for (final query in ['카레', '두부']) {
      await tester.enterText(find.byType(TextField), query);
      await tester.tap(find.byTooltip('단골 메뉴 검색'));
      await tester.pump();
    }
    expect(server.listQueries.skip(2).map((q) => q['q']), ['카레', '두부']);

    second.complete();
    await tester.pumpAndSettle();
    first.complete();
    await tester.pumpAndSettle();
    expect(tester.widget<TextField>(find.byType(TextField)).controller?.text, '두부');
    expect(find.widgetWithText(FilterChip, '두부조림'), findsOneWidget);
    expect(find.widgetWithText(FilterChip, '카레라이스'), findsNothing);
  });

  testWidgets('시연 모드는 기기 안 예시로 고르고 시연 배지를 보여 준다', (tester) async {
    DemoFavoriteMenus.reset();
    addTearDown(DemoFavoriteMenus.reset);
    final popped = await _open(tester, DemoFavoriteMenus());
    expect(find.text('시연용 예시'), findsOneWidget);
    await tester.tap(find.widgetWithText(FilterChip, '고등어구이'));
    await tester.pump();
    await tester.tap(find.text('저장하기'));
    await tester.pumpAndSettle();
    expect(popped, [true]);
    expect((await DemoFavoriteMenus().current()).$2, ['M01']);
    await _drain(tester);
  });
}
