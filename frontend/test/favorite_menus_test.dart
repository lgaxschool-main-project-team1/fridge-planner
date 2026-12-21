// 우리 집 단골 메뉴(기획서 10쪽 1번, #110·#272): 칩으로 최대 20개 고르기, 저장·건너뛰기·버전 충돌.
import 'dart:async';
import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter/rendering.dart';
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
    this.savedNames = const {},
    this.excluded = const {},
    this.unavailableIndices = const [0],
    this.reloadFailures = 0,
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
  final Map<String, String> savedNames;
  final Set<String> excluded;
  final List<int> unavailableIndices;
  int reloadFailures;
  bool afterRejection = false;
  final puts = <Map<String, dynamic>>[];
  final listQueries = <Map<String, String>>[];

  Future<http.Response> handle(http.Request r) async {
    final path = r.url.path;
    if (path.endsWith('/favorite-menus') && r.method == 'GET') {
      return _json({'version': version, 'menu_ids': saved,
        if (r.url.queryParameters['include_names'] == 'true') 'menu_names': savedNames,
      });
    }
    if (path.endsWith('/favorite-menus') && r.method == 'PUT') {
      final body = jsonDecode(r.body) as Map<String, dynamic>;
      puts.add(body);
      if (saveGate case final wait?) await wait;
      if (unavailableOnce) {
        unavailableOnce = false;
        afterRejection = true;
        if (changedMeanwhile) {
          saved = ['m2'];
          version += 1;
        }
        return _json({'error': {'code': 'FAVORITE_MENU_UNAVAILABLE', 'message': '검수된 메뉴를 다시 선택해 주세요.',
          'fields': [for (final index in unavailableIndices) {'loc': ['body','menu_ids',index], 'type': 'favorite_menu_unavailable'}],
        }}, 422);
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
      if (q['favorite_only'] == 'true' && afterRejection && reloadFailures > 0) {
        reloadFailures--;
        return _json({'error':{'code':'TEMPORARY_ERROR','message':'잠시 뒤 다시 시도해 주세요.'}},503);
      }
      listQueries.add(q);
      if (searchGates[q['q']] case final wait?) await wait;
      var items = [
        for (final m in menus)
          if (!excluded.contains(m['menu_id']) && ((q['q'] ?? '').isEmpty || '${m['name']}'.contains(q['q']!))) {...m, 'favorite': saved.contains(m['menu_id'])},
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
Future<List<bool?>> _open(WidgetTester tester, FavoriteMenuSource source, {bool firstRun = false, double textScale = 1}) async {
  final popped = <bool?>[];
  await tester.pumpWidget(MaterialApp(
    builder: (context,child)=>MediaQuery(data:MediaQuery.of(context).copyWith(textScaler:TextScaler.linear(textScale)),child:child!),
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
  for (final changed in [false,true]) {
    testWidgets('422 복구 조회가 실패한 뒤 재시도: 다른 부모 변경 $changed', (tester) async {
      final server=_Server(menus:[_menu('m1','카레라이스'),_menu('m2','두부조림')],version:2,
        unavailableOnce:true,changedMeanwhile:changed,reloadFailures:1);
      await _open(tester,LiveFavoriteMenus(await _api(server),'home'));
      await tester.tap(find.widgetWithText(FilterChip,'카레라이스'));
      await tester.pump();
      await tester.tap(find.text('저장하기'));
      await tester.pumpAndSettle();
      expect(find.text('단골 메뉴를 불러오지 못했어요'),findsOneWidget);
      await tester.tap(find.text('다시 시도'));
      await tester.pumpAndSettle();
      expect(server.puts,hasLength(1),reason:'자동 재저장하지 않는다');
      expect(find.widgetWithText(InputChip,changed?'두부조림':'카레라이스'),findsOneWidget);
      if (changed) {
        expect(find.widgetWithText(InputChip,'카레라이스'),findsNothing);
        await tester.tap(find.widgetWithText(FilterChip,'카레라이스'));
      } else {
        expect(find.text('저장할 수 없어요 · 이 메뉴를 빼 주세요'),findsOneWidget);
        await tester.tap(find.byTooltip('카레라이스 빼기'));
        await tester.tap(find.widgetWithText(FilterChip,'두부조림'));
      }
      await tester.pump();
      await tester.tap(find.text('저장하기'));
      await tester.pumpAndSettle();
      expect(server.puts.last,{'expected_version':changed?3:2,'menu_ids':changed?['m2','m1']:['m2']});
      await _drain(tester);
    });
  }

  for (final size in [const Size(320,568),const Size(360,640)]) {
    for (final scale in [1.0,1.5,2.0]) {
      testWidgets('작은 화면 ${size.width}·글자 $scale: 제외 단골 이름과 삭제·저장 버튼 접근', (tester) async {
        tester.view.physicalSize=size;
        tester.view.devicePixelRatio=1;
        addTearDown(tester.view.reset);
        final server=_Server(saved:['m1'],version:2,savedNames:{'m1':'새우 채소볶음'},excluded:{'m1'});
        final popped=await _open(tester,LiveFavoriteMenus(await _api(server),'home'),textScale:scale);
        expect(tester.takeException(),isNull);
        final title=tester.renderObject<RenderParagraph>(find.text('우리 집 단골 메뉴'));
        expect(title.didExceedMaxLines,isFalse);
        final chip=find.byTooltip('새우 채소볶음 빼기');
        await tester.scrollUntilVisible(chip,150,scrollable:find.byWidgetPredicate((w)=>w is Scrollable && w.axisDirection==AxisDirection.down).first);
        await tester.pump();
        expect(find.widgetWithText(InputChip,'새우 채소볶음'),findsOneWidget);
        expect(tester.takeException(),isNull);
        await tester.tap(chip);
        await tester.pump();
        await tester.tap(find.text('저장하기'));
        await tester.pumpAndSettle();
        expect(popped,[true]);
        expect(server.puts.single['menu_ids'],isEmpty);
        await _drain(tester);
      });
    }
  }

  testWidgets('현재 가족 조건에서 빠진 단골도 이름으로 구별하고 추천 후보에는 되살리지 않는다', (tester) async {
    final server = _Server(
      menus: [_menu('m1', '새우볶음'), _menu('m2', '두부조림'), _menu('m3', '달걀말이')],
      saved: ['m1', 'm3'], version: 4,
      savedNames: {'m1':'새우볶음','m3':'달걀말이'}, excluded: {'m1','m3'},
    );
    await _open(tester, LiveFavoriteMenus(await _api(server), 'home'));
    for (final name in ['새우볶음','달걀말이']) {
      expect(find.widgetWithText(InputChip, name), findsOneWidget);
      expect(find.widgetWithText(FilterChip, name), findsNothing);
    }
    expect(find.text('현재 추천 목록에 없어요'), findsNWidgets(2));
    expect(find.text('메뉴 정보 확인 중'), findsNothing);
    await tester.tap(find.byTooltip('새우볶음 빼기'));
    await tester.pump();
    await tester.tap(find.text('저장하기'));
    await tester.pumpAndSettle();
    expect(server.puts.single, {'expected_version':4,'menu_ids':['m3']});
    await _drain(tester);
  });

  testWidgets('이름 정보를 주지 않는 구 서버에서도 알 수 없는 단골을 구별해 삭제한다', (tester) async {
    final server = _Server(saved:['old1','old2'],version:3);
    await _open(tester, LiveFavoriteMenus(await _api(server), 'home'));
    expect(find.text('이름 확인 불가 단골 1'), findsOneWidget);
    expect(find.text('이름 확인 불가 단골 2'), findsOneWidget);
    expect(find.text('메뉴 정보 확인 중'), findsNothing);
    await tester.tap(find.byTooltip('이름 확인 불가 단골 1 빼기'));
    await tester.pump();
    await tester.tap(find.text('저장하기'));
    await tester.pumpAndSettle();
    expect(server.puts.single['menu_ids'],['old2']);
    await _drain(tester);
  });

  testWidgets('구 서버의 422에 메뉴 위치가 없어도 재시도 안내를 남기고 동일 요청을 막는다', (tester) async {
    final server = _Server(menus:[_menu('m1','카레라이스'),_menu('m2','두부조림')],unavailableOnce:true,unavailableIndices:[]);
    await _open(tester, LiveFavoriteMenus(await _api(server), 'home'));
    await tester.tap(find.widgetWithText(FilterChip,'카레라이스'));
    await tester.pump();
    await tester.tap(find.text('저장하기'));
    await tester.pumpAndSettle();
    expect(find.text('고른 단골을 다시 확인해 주세요'),findsOneWidget);
    await tester.tap(find.text('저장하기'));
    await tester.pumpAndSettle();
    expect(server.puts,hasLength(1));
    await tester.tap(find.byTooltip('카레라이스 빼기'));
    await tester.tap(find.widgetWithText(FilterChip,'두부조림'));
    await tester.pump();
    await tester.tap(find.text('저장하기'));
    await tester.pumpAndSettle();
    expect(server.puts.last['menu_ids'],['m2']);
    await _drain(tester);
  });

  testWidgets('422 위치는 실제 제출 순서로 해석해 문제 메뉴만 표시한다', (tester) async {
    final server=_Server(menus:[_menu('m1','카레라이스'),_menu('m2','두부조림')],unavailableOnce:true,unavailableIndices:[1]);
    await _open(tester,LiveFavoriteMenus(await _api(server),'home'));
    for (final name in ['두부조림','카레라이스']) {
      await tester.tap(find.widgetWithText(FilterChip,name));
      await tester.pump();
    }
    await tester.tap(find.text('저장하기'));
    await tester.pumpAndSettle();
    final bad=find.widgetWithText(InputChip,'카레라이스');
    final good=find.widgetWithText(InputChip,'두부조림');
    expect(find.descendant(of:bad,matching:find.text('저장할 수 없어요 · 이 메뉴를 빼 주세요')),findsOneWidget);
    expect(find.descendant(of:good,matching:find.text('저장할 수 없어요 · 이 메뉴를 빼 주세요')),findsNothing);
    expect(server.puts.single['menu_ids'],['m2','m1']);
    await _drain(tester);
  });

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

  testWidgets('422 메뉴를 표시하고 같은 선택의 재전송을 막으며 수정 후 같은 버전으로 저장한다', (tester) async {
    final server = _Server(menus: [_menu('m1', '카레라이스'), _menu('m2', '두부조림')], version: 2, unavailableOnce: true);
    final popped = await _open(tester, LiveFavoriteMenus(await _api(server), 'home'));
    await tester.tap(find.widgetWithText(FilterChip, '카레라이스'));
    await tester.pump();
    await tester.tap(find.text('저장하기'));
    await tester.pumpAndSettle();
    expect(popped, isEmpty);
    expect(find.widgetWithText(InputChip, '카레라이스'), findsOneWidget, reason: '고르던 내용 유지');
    expect(find.text('저장할 수 없어요 · 이 메뉴를 빼 주세요'), findsOneWidget);
    await tester.tap(find.text('저장하기'));
    await tester.pumpAndSettle();
    expect(server.puts, hasLength(1), reason: '같은 422 요청을 반복하지 않는다');
    await tester.tap(find.byTooltip('카레라이스 빼기'));
    await tester.tap(find.widgetWithText(FilterChip, '두부조림'));
    await tester.pump();
    await tester.tap(find.text('저장하기'));
    await tester.pumpAndSettle();
    expect(server.puts.last, {'expected_version': 2, 'menu_ids': ['m2']});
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
