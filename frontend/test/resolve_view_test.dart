import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:mobile/core/widgets.dart';
import 'package:mobile/data/job_backend.dart';
import 'package:mobile/data/models.dart';
import 'package:mobile/features/dinner/dinner_flow_screen.dart';
import 'package:mobile/features/jobs/job_runner.dart';

Json _item(String id, String? product, String? hash, {String? otherCheck, List<String>? allergens}) => {
  'ingredient_id': id,
  'name': id,
  'allowed': ['label_checked_ok', 'exclude', 'unresolved'],
  'checks': [
    {'type': 'label_unchecked', 'product_id': product, 'label_hash': hash, 'check_allergens': ?allergens},
    if (otherCheck != null) {'type': otherCheck},
  ],
};

class _Backend implements JobBackend {
  _Backend(List<Json> items)
    : snap = JobSnapshot(
        jobId: 'j',
        graph: 'dinner_plan',
        status: 'needs_input',
        version: 4,
        pending: {'type': 'resolve_ingredients', 'items': items},
        resultStatus: null,
        result: null,
      );

  JobSnapshot snap;
  Json? sent;

  @override
  Future<JobSnapshot> job(String jobId) async => snap;

  @override
  Future<JobSnapshot> respond(JobSnapshot job, String type, Json data) async {
    sent = data;
    return snap = JobSnapshot(
      jobId: job.jobId,
      graph: job.graph,
      status: 'completed',
      version: job.version + 1,
      pending: null,
      resultStatus: null,
      result: null,
    );
  }

  @override
  dynamic noSuchMethod(Invocation invocation) => super.noSuchMethod(invocation);
}

Future<(_Backend, JobRunner)> _open(
  WidgetTester tester,
  List<Json> items,
) async {
  tester.view.physicalSize = const Size(480, 2100);
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.reset);
  final backend = _Backend(items);
  final runner = JobRunner(backend, 'j');
  addTearDown(runner.dispose);
  await runner.refresh();
  await tester.pumpWidget(
    MaterialApp(
      home: Scaffold(body: ResolveView(runner: runner)),
    ),
  );
  return (backend, runner);
}

void main() {
  testWidgets('같은 제품과 해시만 묶고 해시가 없거나 다르면 별도 카드를 유지한다', (tester) async {
    await _open(tester, [
      _item('간장', 'mock:p', 'h1'),
      _item('국간장', 'mock:p', 'h1'),
      _item('진간장', 'mock:p', 'h2'),
      _item('양조간장', 'mock:p', null),
    ]);

    expect(find.byType(CardBox), findsNWidgets(3));
    // 내부 제품 ID는 보이지 않고, 시연용 표시만 남는다(#419).
    expect(find.textContaining('mock:p'), findsNothing);
    expect(find.text('Mock 성분표'), findsNWidgets(3));
    final grouped = find.ancestor(
      of: find.text('간장'),
      matching: find.byType(CardBox),
    );
    expect(
      find.descendant(of: grouped, matching: find.text('국간장')),
      findsOneWidget,
    );
    expect(
      find.descendant(of: grouped, matching: find.text('진간장')),
      findsNothing,
    );
  });

  testWidgets('해시가 일치하는 Mock 성분표만 남으면 한 번 눌러 함께 보낸다', (tester) async {
    final (backend, _) = await _open(tester, [
      _item('간장', 'mock:p', 'h1'),
      _item('국간장', 'mock:p', 'h1'),
      _item('된장', 'mock:q', 'h2'),
    ]);

    await tester.tap(find.text('시연용 성분표 모두 확인하고 보내기'));
    await tester.pump();
    final sent = (backend.sent!['items'] as List).cast<Json>();
    expect(sent.map((item) => item['label_hash']), ['h1', 'h1', 'h2']);
    expect(
      sent.map((item) => item['resolution']),
      everyElement('label_checked_ok'),
    );
    expect(sent.map((item) => item['proof_id']), [
      'mock-proof:간장',
      'mock-proof:국간장',
      'mock-proof:된장',
    ]);
  });

  testWidgets('같은 제품의 해시가 다르면 한 번에 확인해서 보낼 수 없다', (tester) async {
    final (backend, _) = await _open(tester, [
      _item('간장', 'mock:p', 'h1'),
      _item('국간장', 'mock:p', 'h2'),
    ]);

    expect(find.text('시연용 성분표 모두 확인하고 보내기'), findsNothing);
    expect(find.text('위 시연용 성분표를 모두 확인했어요'), findsNothing);
    expect(backend.sent, isNull);
  });

  testWidgets('일괄 확인은 Mock 표시만 남은 재료에 적용하며 별도 선택을 보존한다', (tester) async {
    final (backend, _) = await _open(tester, [
      _item('간장', 'mock:p', 'h1'),
      _item('국간장', 'mock:p', 'h1'),
      _item('된장', 'mock:q', 'h2'),
      _item('고추장', 'mock:r', 'h3', otherCheck: 'allergy_unknown'),
      _item('식초', null, null),
      _item('기름', 'actual', 'h4'),
      _item('드레싱', 'mock:t', 'h5', otherCheck: 'allergen_hit'),
    ]);

    expect(find.text('시연용 성분표 모두 확인하고 보내기'), findsNothing);
    Finder card(String name) =>
        find.ancestor(of: find.text(name), matching: find.byType(CardBox));
    Finder action(String name, String text) =>
        find.descendant(of: card(name), matching: find.text(text));
    await tester.tap(action('된장', '확인 못 했어요 · 빼기'));
    await tester.pump();
    final bulk = find.text('위 시연용 성분표를 모두 확인했어요');
    final scrollable = find.byType(Scrollable);
    await tester.scrollUntilVisible(bulk, 250, scrollable: scrollable);
    await tester.tap(bulk);
    await tester.pump();

    for (final unsafe in ['고추장', '식초', '기름', '드레싱']) {
      expect(action(unsafe, '표시 확인했어요'), findsNothing);
    }
    final unresolved = find.text('남은 재료 모두 모르겠어요 (4개)');
    await tester.scrollUntilVisible(unresolved, -250, scrollable: scrollable);
    await tester.tap(unresolved);
    await tester.pump();
    expect(backend.sent, isNull);

    await tester.tap(find.text('확인 보내기'));
    await tester.pump();
    final sent = (backend.sent!['items'] as List).cast<Json>();
    expect(sent.take(2), [
      {
        'ingredient_id': '간장',
        'resolution': 'label_checked_ok',
        'basis': 'product_label',
        'product_id': 'mock:p',
        'label_hash': 'h1',
        'proof_id': 'mock-proof:간장',
      },
      {
        'ingredient_id': '국간장',
        'resolution': 'label_checked_ok',
        'basis': 'product_label',
        'product_id': 'mock:p',
        'label_hash': 'h1',
        'proof_id': 'mock-proof:국간장',
      },
    ]);
    expect(sent[2], {'ingredient_id': '된장', 'resolution': 'exclude'});
    expect(
      sent.skip(3).map((item) => item['resolution']),
      everyElement('unresolved'),
    );
  });

  testWidgets('일괄 빼기는 서버가 허용한 미응답 항목만 선택한다', (tester) async {
    final (backend, _) = await _open(tester, [
      _item('간장', 'mock:p', 'h1'),
      _item('국간장', null, null),
      _item('된장', null, null),
      {..._item('고추장', null, null), 'allowed': ['unresolved']},
    ]);
    Finder card(String name) =>
        find.ancestor(of: find.text(name), matching: find.byType(CardBox));
    Finder action(String name, String text) =>
        find.descendant(of: card(name), matching: find.text(text));

    await tester.tap(action('간장', '표시 확인했어요'));
    await tester.pump();
    await tester.tap(find.text('남은 재료 모두 빼기 (2개)'));
    await tester.pump();
    expect(backend.sent, isNull);
    expect(find.text('확인 보내기'), findsNothing);

    await tester.tap(action('고추장', '모르겠어요'));
    await tester.pump();
    await tester.tap(find.text('확인 보내기'));
    await tester.pump();

    final sent = (backend.sent!['items'] as List).cast<Json>();
    expect(sent.map((item) => item['resolution']), [
      'label_checked_ok',
      'exclude',
      'exclude',
      'unresolved',
    ]);
    expect(sent.first['label_hash'], 'h1');
  });

  // #400: 운영 제품 자료가 없는 가족 제품은 부모가 포장 표시를 보고 고르고, 묶음으로 고를 수 있다.
  testWidgets('가족 제품은 표시 확인을 재료별·묶음으로 고르고 family-proof로 보낸다', (tester) async {
    const soy = 'family:00000000-0000-4000-8000-0000000000aa:soy_sauce:p2';
    const oil = 'family:00000000-0000-4000-8000-0000000000aa:oil:p2';
    const sugar = 'family:00000000-0000-4000-8000-0000000000aa:sugar:p2';
    final (backend, _) = await _open(tester, [
      _item('soy_sauce', soy, null),
      _item('oil', oil, null),
      _item('sugar', sugar, null),
    ]);

    // 안내는 화면 위에 한 번만, 재료 카드에는 반복하지 않는다(#419).
    expect(find.textContaining('집에 있는 제품 포장의 원재료·알레르기 표시를 보고 골라 주세요.'), findsOneWidget);
    expect(find.text('부모가 직접 확인'), findsNothing);
    expect(find.textContaining('제품 표시(성분표)를 아직 확인하지 않았어요'), findsNothing);
    expect(find.textContaining('family:'), findsNothing);
    // #441: 표시를 확인할 수 있는 재료는 두 버튼만 보인다('모르겠어요' 없음).
    expect(find.text('표시 확인했어요'), findsNWidgets(3));
    expect(find.text('확인 못 했어요 · 빼기'), findsNWidgets(3));
    expect(find.text('모르겠어요'), findsNothing);
    expect(find.textContaining('남은 재료 모두 모르겠어요'), findsNothing);
    expect(find.text('남은 재료 모두 확인 못 했어요 · 빼기 (3개)'), findsOneWidget);

    // 한 재료는 먼저 '확인 못 했어요 · 빼기'로 고른다. 묶음 확인은 그 답을 바꾸지 않는다.
    await tester.tap(find.text('확인 못 했어요 · 빼기').last);
    await tester.pump();
    final bulk = find.text('남은 재료 모두 표시 확인했어요 (2개)');
    expect(bulk, findsOneWidget);
    await tester.tap(bulk);
    await tester.pump();
    expect(backend.sent, isNull);

    await tester.tap(find.text('확인 보내기'));
    await tester.pump();
    final items = {
      for (final item in backend.sent!['items'] as List)
        item['ingredient_id']: item,
    };
    expect(items['soy_sauce'], {
      'ingredient_id': 'soy_sauce',
      'resolution': 'label_checked_ok',
      'basis': 'product_label',
      'product_id': soy,
      'proof_id': 'family-proof:$soy',
    });
    expect(items['oil']['proof_id'], 'family-proof:$oil');
    expect(items['sugar'], {'ingredient_id': 'sugar', 'resolution': 'exclude'});
  });

  // #419 R5 결정: 성분표에서 찾아볼 알레르기가 있는 재료(간장 → 밀)는 묶음에서 빼고 하나씩 고른다.
  testWidgets('알레르기 성분을 찾아봐야 하는 가족 제품은 묶음 표시 확인에 들어가지 않는다', (tester) async {
    const soy = 'family:00000000-0000-4000-8000-0000000000aa:soy_sauce:p2';
    const oil = 'family:00000000-0000-4000-8000-0000000000aa:oil:p2';
    const sugar = 'family:00000000-0000-4000-8000-0000000000aa:sugar:p2';
    final wheatSoy = _item('soy_sauce', soy, null, allergens: ['밀']);
    final (backend, _) = await _open(tester, [wheatSoy, _item('oil', oil, null), _item('sugar', sugar, null)]);

    expect(find.textContaining('묶음에 넣지 않았어요. 하나씩 골라 주세요'), findsOneWidget);
    final bulk = find.text('남은 재료 모두 표시 확인했어요 (2개)');
    expect(bulk, findsOneWidget, reason: '간장은 묶음 수에서 빠진다');
    await tester.tap(bulk);
    await tester.pump();
    expect(find.text('모든 재료를 골라 주세요'), findsOneWidget, reason: '묶음으로 골라도 간장 답은 비어 있다');

    // 간장은 성분표를 보고 따로 고른다
    await tester.tap(find.text('표시 확인했어요').first);
    await tester.pump();
    await tester.tap(find.text('확인 보내기'));
    await tester.pump();
    final items = {for (final item in backend.sent!['items'] as List) item['ingredient_id']: item};
    expect(items.keys.toSet(), {'soy_sauce', 'oil', 'sugar'});
    expect(items.values.every((item) => item['resolution'] == 'label_checked_ok'), isTrue);
  });

  testWidgets('시연 Mock 묶음 확인도 알레르기 성분을 찾아봐야 하는 재료는 채우지 않는다', (tester) async {
    final wheatSoy = _item('soy_sauce', 'mock:soy_sauce', 'h1', allergens: ['밀']);
    final (backend, _) = await _open(tester, [wheatSoy, _item('oil', 'mock:oil', 'h2')]);

    final demoBulk = find.text('위 시연용 성분표를 모두 확인했어요');
    expect(demoBulk, findsOneWidget);
    await tester.tap(demoBulk);
    await tester.pump();
    expect(find.text('모든 재료를 골라 주세요'), findsOneWidget);
    expect(backend.sent, isNull);
  });

  testWidgets('아직 사지 않은 재료는 표시 확인을 고를 수 없고 묶음 확인에서도 빠진다', (tester) async {
    Json family(String id) => _item(id, 'family:00000000-0000-4000-8000-0000000000aa:$id:p2', null);
    final toBuy = {
      ...family('soy_sauce'),
      'allowed': ['exclude', 'unresolved'],
      'checks': [
        {
          'type': 'label_unchecked',
          'product_id': 'family:00000000-0000-4000-8000-0000000000aa:soy_sauce:p2',
          'to_buy': true,
        },
      ],
    };
    final (backend, _) = await _open(tester, [toBuy, family('oil'), family('sugar')]);

    expect(find.textContaining('이번 계획은 보류될 수 있어요'), findsOneWidget);
    expect(find.textContaining('제품 family:'), findsNothing);
    expect(find.textContaining('증빙 등록을 준비하고'), findsNothing);
    expect(find.text('표시 확인했어요'), findsNWidgets(2));

    await tester.tap(find.text('남은 재료 모두 표시 확인했어요 (2개)'));
    await tester.pump();
    // 살 재료가 미응답이면 보낼 수 없다.
    expect(find.text('모든 재료를 골라 주세요'), findsOneWidget);
    await tester.tap(find.text('이 재료 빼기').first);
    await tester.pump();
    await tester.tap(find.text('확인 보내기'));
    await tester.pump();
    expect(
      [for (final item in backend.sent!['items'] as List) item['resolution']],
      ['exclude', 'label_checked_ok', 'label_checked_ok'],
    );
  });

  // #438 2번: 같은 확인 문장은 한 번만 보인다(대두·밀 각각의 '모름' 확인)
  testWidgets('같은 확인 사유 문장은 재료 카드에 한 번만 보인다', (tester) async {
    final soy = {
      'ingredient_id': 'soy_sauce',
      'name': 'soy_sauce',
      'allowed': ['exclude', 'unresolved'],
      'checks': [
        {'type': 'allergy_unknown', 'member_alias': '첫째', 'allergen': '대두'},
        {'type': 'allergy_unknown', 'member_alias': '첫째', 'allergen': '밀'},
      ],
    };
    await _open(tester, [soy]);
    expect(find.textContaining("첫째의 알레르기가 '모름'"), findsOneWidget);
    // '표시 확인했어요'를 고를 수 없는 재료는 지금처럼 빼기·모르겠어요
    expect(find.text('이 재료 빼기'), findsOneWidget);
    expect(find.text('모르겠어요'), findsOneWidget);
    expect(find.text('표시 확인했어요'), findsNothing);
  });
}
