// '추천 메뉴 더 보기' 서버 메뉴(로그인 부모): #336 메뉴 API 목록·상세·가족 확인으로 같은 화면을 채운다.
// 탭·조리법·재료·밑반찬은 서버 조건으로 보내고, 제품 표시 확인이 남은 메뉴는 부모가 직접 확인해야 이번만 담는다.
import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:mobile/core/api.dart';
import 'package:mobile/core/widgets.dart';
import 'package:mobile/data/oneeat_api.dart';
import 'package:mobile/features/menu_more/menu_more_live.dart';
import 'package:mobile/features/menu_more/menu_more_screen.dart';
import 'package:shared_preferences/shared_preferences.dart';

http.Response _json(Object body, [int status = 200]) =>
    http.Response.bytes(utf8.encode(jsonEncode(body)), status, headers: {'content-type': 'application/json'});

Map<String, Object?> _menu(String id, String name, String course,
        {String status = 'not_confirmed', String split = 'together', List<String> needs = const [], bool keep = false, String method = '조림', String? role}) =>
    {
      'menu_id': id,
      'version': 3,
      'name': name,
      'main_food_group': '단백질',
      'favorite': false,
      'cooking_confirmed': true,
      'time_measured': false,
      'child_split': split,
      'course': course,
      'role': role ?? course,
      'cooking_method': method,
      'main_ingredient': '달걀·두부',
      'keep': keep,
      'cuisine': '한식',
      'needs_confirmation': needs,
      'confirmation': {'status': status, 'version': 0, 'confirmed_menu_version': null},
    };

final _menus = [
  _menu('M1', '두부조림', 'main', status: 'confirmed'),
  _menu('M2', '닭고기 채소볶음', 'main', split: 'split', method: '볶음'),
  _menu('M3', '간장 불고기', 'main', needs: ['label_unconfirmed']),
  _menu('M4', '제육덮밥', 'main', split: 'pending', role: 'one_dish'),
  _menu('M5', '떡국', 'main', method: '국·탕', role: 'one_dish'),
  _menu('M6', '채소볶음밥', 'main', method: '볶음', role: 'one_dish'),
  _menu('S1', '시금치나물', 'side', keep: true),
  _menu('S2', '애호박볶음', 'side'),
  // 서버는 찌개를 사이드 코스·국 종류로 둔다(#339). 분류 탭에서는 국·탕·찌개·전골(#456)
  _menu('S3', '된장찌개', 'side', method: '찌개·전골', role: 'soup'),
  _menu('S4', '배추김치', 'side', method: '기타', role: 'kimchi'),
];

Map<String, Object?> _detail(String id) {
  final m = _menus.firstWhere((x) => x['menu_id'] == id);
  final label = (m['needs_confirmation'] as List).isNotEmpty;
  return {
    ...m,
    'profile_version': 7,
    'ingredients': [
      {
        'ingredient_id': 'main',
        'name': id == 'M1' ? '두부' : '닭고기',
        'unit': id == 'M1' ? '모' : 'g',
        'amount': id == 'M1' ? {'min': 1, 'max': 1} : {'min': 200, 'max': 250},
        'pantry': false,
        'allergen_ingredients': <String>[],
        'check_allergens': <String>[],
      },
      if (label)
        {
          'ingredient_id': 'sauce',
          'name': '불고기 양념',
          'unit': 'g',
          'amount': null,
          'pantry': false,
          'allergen_ingredients': null,
          'check_allergens': ['대두', '밀'],
        },
      {
        'ingredient_id': 'soy',
        'name': '간장',
        'unit': 'g',
        'amount': {'min': 10, 'max': 10},
        'display_amount': '약 2작은술',
        'pantry': true,
        'allergen_ingredients': ['대두', '밀'],
        'check_allergens': <String>[],
      },
    ],
    'product_checks': [
      if (label) {'ingredient_id': 'sauce', 'allowed': ['exclude', 'unresolved']},
    ],
    'can_confirm': !label,
    if (id == 'M1') ...{
      'cooking_confirmed': false,
      'steps': {
        'common': [
          {'no': 1, 'text': '팀이 확인한 조리 문장'},
        ],
        'adult': [],
        'child': [],
        'split': null,
      },
    },
    if (id == 'M2')
      'steps': {
        'common': [
          {'no': 2, 'text': '채소를 넣고 간장으로 볶는다'},
          {'no': 1, 'text': '닭고기를 먼저 볶는다'},
        ],
        'adult': [],
        'child': [
          {'no': 1, 'text': '간장 넣기 전에 덜어 둔다'},
        ],
        'split': null,
      },
  };
}

/// 서버 흉내. [legacy]면 분류 조건(course 등)을 모르는 이전 서버처럼 422 VALIDATION_ERROR를 돌려준다.
class _Server {
  _Server({this.legacy = false});
  final bool legacy;
  final lists = <Map<String, List<String>>>[];
  final puts = <(Map<String, dynamic>, String?)>[];
  final details = <String>[];

  /// 목록 응답의 status('ok' 밖: 알레르기 미입력 등)와 서버 오류(500) 흉내
  String listStatus = 'ok';
  bool listFails = false;

  late final api = OneEatApi(
    ApiClient(baseUrl: 'https://x/api', token: () async => 'T', onUnauthorized: (_) {}, client: MockClient(_handle)),
    IdempotencyKeys(_prefs!),
  );
  static SharedPreferences? _prefs;

  Future<http.Response> _handle(http.Request req) async {
    final path = req.url.path;
    if (req.method == 'GET' && path.endsWith('/households/H/menus')) {
      final q = req.url.queryParametersAll;
      lists.add(q);
      if (legacy && q.keys.any((k) => const ['course', 'category', 'cooking_method', 'main_ingredient', 'keep'].contains(k))) {
        return _json({
          'error': {'code': 'VALIDATION_ERROR', 'message': null},
        }, 422);
      }
      if (listFails) return _json({'error': {'code': 'INTERNAL', 'message': null}}, 500);
      if (listStatus != 'ok') return _json({'status': listStatus, 'total': 0, 'next_offset': null, 'catalog_scope': 'reviewed', 'items': []});
      final course = q['course']?.first;
      final category = q['category']?.first;
      final roles = category == 'side' ? const ['side', 'kimchi'] : [?category];
      final keep = q['keep']?.first == 'true';
      final methods = q['cooking_method'];
      final text = q['q']?.first;
      final items = [
        for (final m in _menus)
          if ((course == null || m['course'] == course) &&
              (category == null || roles.contains(m['role'])) &&
              (!keep || m['keep'] == true) &&
              (methods == null || methods.contains(m['cooking_method'])) &&
              (text == null || '${m['name']}'.contains(text)))
            m,
      ];
      return _json({'status': 'ok', 'total': items.length, 'next_offset': null, 'catalog_scope': 'reviewed', 'items': items});
    }
    final d = RegExp(r'/menus/(\w+)$').firstMatch(path);
    if (req.method == 'GET' && d != null) {
      details.add(d[1]!);
      expect(req.url.queryParameters['version'], '3');
      return _json(_detail(d[1]!));
    }
    final c = RegExp(r'/menus/(\w+)/confirmation$').firstMatch(path);
    if (req.method == 'PUT' && c != null) {
      puts.add((jsonDecode(req.body) as Map<String, dynamic>, req.headers['Idempotency-Key']));
      return _json({
        'menu_id': c[1],
        'menu_version': 3,
        'profile_version': 7,
        'confirmation': {'status': 'confirmed', 'version': 1, 'confirmed_menu_version': 3},
      });
    }
    return _json({
      'error': {'code': 'NOT_FOUND', 'message': null},
    }, 404);
  }
}

Future<void> _frames(WidgetTester tester) async {
  for (var i = 0; i < 6; i++) {
    await tester.pump(const Duration(milliseconds: 100));
  }
}

Future<(_Server, LiveMenuStore)> _pump(WidgetTester tester, {bool legacy = false}) async {
  SharedPreferences.setMockInitialValues({});
  _Server._prefs = await SharedPreferences.getInstance();
  tester.view.physicalSize = const Size(1236, 7800);
  tester.view.devicePixelRatio = 3;
  addTearDown(tester.view.reset);
  final server = _Server(legacy: legacy);
  final store = LiveMenuStore(server.api, 'H', debounce: Duration.zero);
  addTearDown(store.dispose);
  await tester.pumpWidget(
    MaterialApp(
      builder: (context, child) => ToastHost(child: child!),
      home: MenuMoreScreen(store: store),
    ),
  );
  await _frames(tester);
  return (server, store);
}

Future<void> _tap(WidgetTester tester, Finder f) async {
  await tester.ensureVisible(f);
  await tester.pump();
  await tester.tap(f);
  await _frames(tester);
}

Finder _cardBtn(String menu, String label) => find.descendant(
  of: find.ancestor(of: find.text(menu), matching: find.byType(Row)).last,
  matching: find.text(label),
);

/// 끝에 안내(토스트) 타이머가 지나가게 기다린다.
void _t(String name, Future<void> Function(WidgetTester tester) body) => testWidgets(name, (tester) async {
  await body(tester);
  await tester.pump(const Duration(seconds: 3));
});

void main() {
  testWidgets('요리 화면은 상세 API의 검수 단계와 조리 확인 상태를 표시한다', (tester) async {
    final (server, store) = await _pump(tester);
    store.basket.add('M1');
    await tester.pumpWidget(MaterialApp(home: MoreCookScreen(store: store, readAloud: true)));
    await tester.pumpAndSettle();

    expect(server.details, ['M1']);
    expect(find.text('팀이 확인한 조리 문장', findRichText: true), findsOneWidget);
    expect(find.text('조리 확인 전'), findsOneWidget);
    expect(find.text('요리 시작'), findsOneWidget);
    expect(find.textContaining('외부 서비스(Google)'), findsNothing);
  });

  // #413: 확인할 재료만 레시피 맨 위에(product_checks로 고르고 check_allergens는 성분 안내). 레시피는 그대로 보인다.
  testWidgets('제품 표시 확인 재료가 있으면 레시피 맨 위에 그 재료만 안내한다', (tester) async {
    final (_, store) = await _pump(tester);
    store.basket.add('M3');
    await tester.pumpWidget(MaterialApp(home: MoreCookScreen(store: store, readAloud: false)));
    await tester.pumpAndSettle();

    expect(find.text('먼저 확인해 주세요'), findsOneWidget);
    expect(find.text('불고기 양념: 포장에서 대두·밀 표시를 확인해 주세요'), findsOneWidget);
    // 확인 대상이 아닌 재료(닭고기·간장)는 안내에 넣지 않는다
    expect(find.textContaining('닭고기:'), findsNothing);
    expect(find.textContaining('간장:'), findsNothing);
    expect(tester.getTopLeft(find.text('먼저 확인해 주세요')).dy, lessThan(tester.getTopLeft(find.text('필요한 재료')).dy));

    // 음성 모드 준비 화면도 같은 안내를 맨 위에 둔다
    await tester.pumpWidget(const SizedBox());
    await tester.pumpWidget(MaterialApp(home: MoreCookScreen(store: store, readAloud: true)));
    await tester.pumpAndSettle();
    expect(find.text('불고기 양념: 포장에서 대두·밀 표시를 확인해 주세요'), findsOneWidget);
    expect(find.text('요리 시작'), findsOneWidget);
  });

  testWidgets('확인할 재료가 없으면 레시피 위 안내 없이 바로 보여 준다', (tester) async {
    final (_, store) = await _pump(tester);
    store.basket.add('M1');
    await tester.pumpWidget(MaterialApp(home: MoreCookScreen(store: store, readAloud: false)));
    await tester.pumpAndSettle();
    expect(find.text('먼저 확인해 주세요'), findsNothing);
    expect(find.text('필요한 재료'), findsOneWidget);
  });

  testWidgets('서버 음성 옵션을 켠 레시피는 요리 시작 전에 외부 서비스 안내를 표시한다', (tester) async {
    final (_, store) = await _pump(tester);
    store.basket.add('M1');
    await tester.pumpWidget(MaterialApp(home: MoreCookScreen(store: store, readAloud: true, serverVoice: true)));
    await tester.pumpAndSettle();

    final notice = find.text('레시피를 읽어 주는 음성은 외부 서비스(Google)로 만들어요. 조리 문장만 보내고, 아이·가족 정보는 보내지 않아요.');
    expect(notice, findsOneWidget);
    expect(tester.getBottomLeft(notice).dy, lessThan(tester.getTopLeft(find.text('요리 시작')).dy));
  });

  _t('처음엔 전체(분류 없이)로 받고, 메인 요리 탭은 category=main으로 받으며 아이 몫 판정 전 메뉴는 숨긴다(#456)', (tester) async {
    final (server, _) = await _pump(tester);
    expect(server.lists.single.containsKey('category'), isFalse);
    expect(server.lists.single.containsKey('course'), isFalse);
    expect(find.text('배추김치'), findsOneWidget);
    await _tap(tester, find.text('메인 요리').first);
    expect(server.lists.last['category'], ['main']);
    expect(find.text('서버'), findsOneWidget);
    expect(find.textContaining('확인한 메뉴'), findsOneWidget);
    expect(find.text('두부조림'), findsOneWidget);
    expect(find.text('제육덮밥'), findsNothing);
    expect(find.text('3개 메뉴'), findsOneWidget, reason: '제육덮밥은 한 끼 요리');
    expect(_cardBtn('두부조림', '담기'), findsOneWidget);
    expect(_cardBtn('간장 불고기', '검수'), findsOneWidget);

    await _tap(tester, find.text('국·탕·찌개·전골').first);
    expect(server.lists.last['category'], ['soup']);
    expect(find.text('된장찌개'), findsOneWidget);
    expect(find.text('시금치나물'), findsNothing);

    await _tap(tester, find.text('반찬').first);
    expect(server.lists.last['category'], ['side']);
    expect(find.text('시금치나물'), findsOneWidget);
    expect(find.text('배추김치'), findsOneWidget, reason: '김치는 반찬');
    expect(find.text('된장찌개'), findsNothing);
    await _tap(tester, find.text('미리 만들어 두는 반찬'));
    expect(server.lists.last['keep'], ['true']);
    expect(find.text('애호박볶음'), findsNothing);
  });

  _t('한 끼 요리 탭의 국·탕 칩은 분류를 유지하면서 조리법으로 메뉴를 거른다(#489)', (tester) async {
    final (server, store) = await _pump(tester);
    await _tap(tester, find.text('한 끼 요리').first);
    expect(find.text('떡국'), findsOneWidget);
    expect(find.text('채소볶음밥'), findsOneWidget);

    await _tap(tester, find.text('국·탕').first);
    expect(store.tab, 'one_dish');
    expect(server.lists.last['category'], ['one_dish']);
    expect(server.lists.last['cooking_method'], ['국·탕']);
    expect(find.text('떡국'), findsOneWidget);
    expect(find.text('채소볶음밥'), findsNothing);

    await _tap(tester, find.text('모든 조리법'));
    expect(server.lists.last['category'], ['one_dish']);
    expect(server.lists.last.containsKey('cooking_method'), isFalse);
    expect(find.text('채소볶음밥'), findsOneWidget);
  });

  _t('저장할 수 있는 메뉴는 재료를 보고 검수하면 서버에 가족 확인을 저장하고 담는다', (tester) async {
    final (server, store) = await _pump(tester);
    await _tap(tester, _cardBtn('닭고기 채소볶음', '검수'));
    expect(server.details, ['M2']);
    expect(find.text('200~250g'), findsOneWidget);
    expect(find.text('간장 약 2작은술'), findsOneWidget);
    // 상세 API의 검수 단계를 번호 순서대로 보여 준다(#398)
    expect(find.text('1. 닭고기를 먼저 볶는다'), findsOneWidget);
    expect(find.text('2. 채소를 넣고 간장으로 볶는다'), findsOneWidget);
    expect(find.text('3. 아이 몫 · 간장 넣기 전에 덜어 둔다'), findsOneWidget);
    expect(find.text('조리 순서는 아직 준비 중이에요. 재료와 분량을 먼저 확인해 주세요'), findsNothing);

    await _tap(tester, find.text('검수 완료 · 담기'));
    expect(server.puts, hasLength(1));
    final (body, key) = server.puts.single;
    expect(body, {'menu_version': 3, 'expected_profile_version': 7, 'expected_version': 0, 'product_answers': <Object>[]});
    expect(key, isNotEmpty);
    expect(store.basket, ['M2']);
    expect(_cardBtn('닭고기 채소볶음', '담음'), findsOneWidget);
  });

  _t('제품 표시 확인이 남은 메뉴는 부모가 직접 확인해야 이번만 담고, 서버에는 저장하지 않는다', (tester) async {
    final (server, store) = await _pump(tester);
    await _tap(tester, _cardBtn('간장 불고기', '검수'));
    expect(find.text('제품 표시에서 대두·밀 확인'), findsOneWidget);
    expect(find.textContaining('제품 표시를 확인해 주세요'), findsOneWidget);
    // 단계가 없는 메뉴는 준비 중으로 안내한다
    expect(find.text('조리 순서는 아직 준비 중이에요. 재료와 분량을 먼저 확인해 주세요'), findsOneWidget);

    await _tap(tester, find.text('이번만 확인 · 담기'));
    expect(store.basket, isEmpty, reason: '확인 전에는 담기 버튼이 꺼져 있다');
    await _tap(tester, find.text('제품 표시를 직접 확인했어요'));
    await _tap(tester, find.text('이번만 확인 · 담기'));
    expect(store.basket, ['M3']);
    expect(server.puts, isEmpty);
  });

  _t('레시피는 담은 메뉴의 재료·분량과 검수된 조리 순서를 서버에서 받는다', (tester) async {
    final (server, _) = await _pump(tester);
    await _tap(tester, _cardBtn('두부조림', '담기'));
    expect(server.details, isEmpty);
    await _tap(tester, find.bySemanticsLabel(RegExp('레시피 바구니')));
    await _tap(tester, find.text('1개 메뉴로 요리 시작하기'));
    expect(server.details, ['M1']);
    expect(find.text('두부 1모'), findsOneWidget);
    // 상세 API의 조리 단계를 그대로 보여 주고, 조리 확인 전이면 표시한다(#457)
    expect(find.textContaining('팀이 확인한 조리 문장'), findsOneWidget);
    expect(find.text('조리 순서는 아직 준비 중이에요'), findsNothing);
    expect(find.text('조리 확인 전'), findsOneWidget);
    expect(find.text('서버 연동'), findsOneWidget);
  });

  _t('분류 탭에서 조건으로만 비었으면 전체로 안내하고, 검색어·조리법을 그대로 들고 옮긴다(#456)', (tester) async {
    final (server, store) = await _pump(tester);
    await _tap(tester, find.text('반찬').first);
    await _tap(tester, find.text('볶음'));
    await tester.enterText(find.byType(TextField), '닭고기');
    await _frames(tester);
    expect(server.lists.last['category'], ['side']);
    expect(find.text('전체에서도 찾아볼 수 있어요'), findsOneWidget);
    expect(find.text('다시 불러오기'), findsNothing);

    await _tap(tester, find.text('전체에서 찾기'));
    expect(store.tab, 'all');
    expect(store.method, '볶음');
    expect(store.query, '닭고기');
    expect(server.lists.last.containsKey('category'), isFalse);
    expect(server.lists.last['cooking_method'], ['볶음']);
    expect(server.lists.last['q'], ['닭고기']);
    expect(find.text('닭고기 채소볶음'), findsOneWidget);
    expect(find.text('전체에서도 찾아볼 수 있어요'), findsNothing);
    expect(tester.widget<TextField>(find.byType(TextField)).controller!.text, '닭고기', reason: '검색칸 글자도 남는다');
  });

  _t('알레르기 미입력·서버 오류로 비었으면 전체 안내 대신 원래 안내와 다시 불러오기를 보인다(#467 리뷰)', (tester) async {
    final (server, store) = await _pump(tester);
    server.listStatus = 'allergy_status_missing';
    await _tap(tester, find.text('반찬').first);
    await _tap(tester, find.text('볶음'));
    expect(find.textContaining('알레르기 정보를 먼저 입력해 주세요'), findsOneWidget);
    expect(find.text('전체에서 찾기'), findsNothing);

    server.listStatus = 'ok';
    server.listFails = true;
    await _tap(tester, find.text('모든 조리법'));
    expect(find.text('다시 불러오기'), findsOneWidget);
    expect(find.text('전체에서 찾기'), findsNothing);
    expect(store.tab, 'side');
  });

  _t('분류 조건을 모르는 이전 서버(422)면 검색어로만 다시 받고 안내한다', (tester) async {
    final (server, store) = await _pump(tester, legacy: true);
    // 전체는 분류 조건이 없어 이전 서버도 그대로 받는다. 분류 탭을 누르면 422 → 검색어로만 다시 받는다
    await _tap(tester, find.text('반찬').first);
    expect(server.lists, hasLength(3));
    expect(server.lists.last.containsKey('category'), isFalse);
    expect(store.legacy, isTrue);
    expect(find.text('서버 업데이트 전이라 분류 없이 모든 메뉴를 보여 드려요'), findsOneWidget);
    expect(find.text('시금치나물'), findsOneWidget);
    expect(find.text('찌개·전골'), findsNothing);
  });
}
