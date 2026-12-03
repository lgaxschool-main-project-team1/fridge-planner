import 'package:flutter_test/flutter_test.dart';
import 'package:mobile/data/demo/demo_backend.dart';
import 'package:mobile/features/challenge/challenge_store.dart';
import 'package:mobile/features/family/allergy_editor.dart';
import 'package:mobile/features/today/today_screen.dart' show visibleCandidateIndex;

// PR #232 CodeRabbit 리뷰 회귀 테스트
void main() {
  test('알레르기 재료 하나를 지워도 남은 재료의 오류 표시는 유지되고 위치가 당겨진다', () {
    final d = AllergyDraft('present', ['브로콜리', '우유', '가지'])..invalid.addAll({0, 2});
    d.removeAt(0);
    expect(d.ingredients, ['우유', '가지']);
    expect(d.invalid, {1}, reason: '가지(원래 2)는 1로 당겨지고 오류 표시 유지');
  });

  test('이전에 고른 후보가 새 목록에 없으면 첫 후보를 보이고 보낸다', () {
    final opts = [
      {'candidate_id': 'a'},
      {'candidate_id': 'b'},
    ];
    expect(visibleCandidateIndex(opts, 'b'), 1);
    expect(visibleCandidateIndex(opts, 'old'), 0);
    expect(visibleCandidateIndex(opts, null), 0);
  });

  test('도전 채소를 바꾸면 새 도장판은 이전 채소 기록을 세지 않는다', () {
    final c = ChallengeStore(demo: true);
    expect(c.tastedCount('jiwoo'), greaterThan(0));
    c
      ..stop()
      ..pick('carrot')
      ..start();
    expect(c.tastedCount('jiwoo'), 0);
    c
      ..stop()
      ..pick('broccoli')
      ..start();
    expect(c.tastedCount('jiwoo'), greaterThan(0), reason: '이전 기록은 보존');
  });

  test('시연 이력도 limit만큼 주고 남으면 다음 커서를 준다', () async {
    final b = DemoJobBackend();
    b.seedApprovedPlan('2026-11-30');
    b.seedApprovedPlan('2026-12-01');
    final (p1, next) = await b.planPage(limit: 1);
    expect(p1.map((e) => e.mealDate), ['2026-12-01']);
    expect(next, isNotNull);
    final (p2, last) = await b.planPage(limit: 1, cursor: next);
    expect(p2.map((e) => e.mealDate), ['2026-11-30']);
    expect(last, isNull);
  });
}
