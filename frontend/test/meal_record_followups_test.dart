// 접시 달력 PR 후속: 응답 기한 초과(이슈 210, PR 284), A8 성분표 안내(R3 PR 277), 도전 도장 수(#114)
import 'package:flutter_test/flutter_test.dart';
import 'package:mobile/core/api.dart';
import 'package:mobile/data/job_backend.dart';
import 'package:mobile/data/meal_record_models.dart';
import 'package:mobile/data/models.dart';
import 'package:mobile/features/dinner/dinner_flow_screen.dart' show checkAllergensText, resolutionAnswer;
import 'package:mobile/features/jobs/job_runner.dart';
import 'package:mobile/features/meal_views/meal_views.dart';

/// 대기 버전 [version]에 머물러 있고, 응답에는 409 DEADLINE_PASSED를 주는 작업(기한은 지났고 만료 처리 전)
class _LateBackend implements JobBackend {
  int version = 3;
  String status = 'needs_input';
  int responds = 0;
  int reads = 0;
  @override
  bool get isMock => true;
  @override
  Future<JobSnapshot> job(String jobId) async {
    reads++;
    return JobSnapshot(
      jobId: jobId,
      graph: 'meal_record',
      status: status,
      version: version,
      pending: status == 'needs_input' ? {'type': 'confirm_taste', 'vegetable': '브로콜리'} : null,
      resultStatus: status == 'completed' ? 'approved' : null,
      result: status == 'completed' ? {'meal_status': 'confirmed', 'deadline_passed': true} : null,
    );
  }

  @override
  Future<JobSnapshot> respond(JobSnapshot job, String type, Json data) async {
    responds++;
    throw ApiException(409, code: 'DEADLINE_PASSED');
  }

  @override
  dynamic noSuchMethod(Invocation invocation) => throw UnimplementedError();
}

void main() {
  group('응답 기한 초과(409 DEADLINE_PASSED)', () {
    test('공통 문구는 "응답 기한이 지났어요."이고 미확인이라고 단정하지 않는다', () {
      final msg = ApiException(409, code: 'DEADLINE_PASSED').userMessage;
      expect(msg, '응답 기한이 지났어요.');
      expect(msg, isNot(contains('미확인')));
    });

    test('최신 상태를 한 번 조회하고, 같은 대기 단계에는 응답을 다시 보내지 않는다', () async {
      final b = _LateBackend();
      final r = JobRunner(b, 'b1');
      addTearDown(r.dispose);
      await r.refresh();
      expect(r.deadlinePassed, isFalse);

      expect(await r.respond('confirm_taste', {'tasted_knowingly': true}), isFalse);
      expect(b.responds, 1);
      expect(b.reads, 2); // 거절 직후 최신 상태 조회
      expect(r.deadlinePassed, isTrue); // 서버 만료 처리 전이라 아직 같은 대기 버전

      expect(await r.respond('confirm_taste', {'tasted_knowingly': true}), isFalse);
      expect(b.responds, 1); // 다시 보내지 않았다
      expect(b.reads, 3); // 결과만 다시 확인

      // 만료 처리(B5 → 저장된 식사)가 끝나면 결과를 보여 준다
      b
        ..status = 'completed'
        ..version = 4;
      await r.refresh();
      expect(r.deadlinePassed, isFalse);
      expect(r.snap!.result!['meal_status'], 'confirmed');
    });
  });

  group('A8 성분표 안내(check_allergens)', () {
    Json item(List<Json> checks) => {'ingredient_id': 'soy_sauce', 'name': '국간장', 'checks': checks, 'allowed': ['exclude', 'unresolved']};

    test('성분표 확인 항목의 알레르기를 "들어 있을 수 있어요"로 안내한다', () {
      expect(
        checkAllergensText(item([
          {'type': 'label_unchecked', 'product_id': 'p1', 'check_allergens': ['밀']}
        ])),
        '제품에 따라 밀이 들어 있을 수 있어요. 성분표에서 찾아봐 주세요.',
      );
      expect(
        checkAllergensText(item([
          {'type': 'label_unchecked', 'product_id': 'p1', 'check_allergens': ['밀', '우유']},
          {'type': 'label_unchecked', 'product_id': 'p1', 'check_allergens': ['우유', '대두']},
        ])),
        '제품에 따라 밀·우유·대두가 들어 있을 수 있어요. 성분표에서 찾아봐 주세요.',
      );
    });

    test('필드가 없거나 성분표 확인이 아닌 항목이면 안내하지 않는다', () {
      expect(checkAllergensText(item([{'type': 'label_unchecked', 'product_id': 'p1'}])), isNull);
      expect(checkAllergensText(item([{'type': 'label_unchecked', 'product_id': 'p1', 'check_allergens': <String>[]}])), isNull);
      expect(checkAllergensText(item([{'type': 'allergy_unknown', 'allergen': 'wheat', 'check_allergens': ['밀']}])), isNull);
    });

    test('안내만 붙이고 확인 응답 형식은 그대로다', () {
      final it = item([
        {'type': 'label_unchecked', 'product_id': 'p1', 'label_hash': 'h1', 'check_allergens': ['밀']}
      ]);
      expect(resolutionAnswer(it, 'exclude'), {'ingredient_id': 'soy_sauce', 'resolution': 'exclude'});
    });
  });

  group('도전 도장 수(서버 접시 달력)', () {
    PlateCalendar cal(String month, List<PlateDay> days) => PlateCalendar(childId: 'c1', month: month, days: days);

    test('두 달에 걸친 도전은 두 달을 모두 받은 뒤에 세고, 새로 고치면 다시 받는다', () async {
      var calls = 0;
      var decTasted = false;
      final v = MealViews(
        fetchPlate: (child, month) async {
          calls++;
          return month == '2026-11'
              ? cal(month, [const PlateDay(date: '2026-11-30', status: 'tasted', vegetable: '브로콜리')])
              : cal(month, [if (decTasted) const PlateDay(date: '2026-12-03', status: 'tasted', vegetable: '브로콜리')]);
        },
        fetchBalance: (child, ws) => throw UnimplementedError(),
      );
      final start = DateTime(2026, 11, 30);
      expect(v.challengeTastedCount('c1', vegetable: '브로콜리', start: start), isNull); // 아직 받지 못함
      await pumpEventQueue();
      expect(v.challengeTastedCount('c1', vegetable: '브로콜리', start: start), 1);
      expect(calls, 2);

      decTasted = true; // 식후 기록이 끝남
      var notified = 0;
      v.addListener(() => notified++);
      v.refresh();
      expect(notified, 1);
      expect(v.challengeTastedCount('c1', vegetable: '브로콜리', start: start), 1); // 받는 동안 이전 값
      await pumpEventQueue();
      expect(v.challengeTastedCount('c1', vegetable: '브로콜리', start: start), 2);
      expect(calls, 4);
      expect(v.challengeTastedCount('c1', vegetable: '브로콜리', start: null), 0);
    });
  });
}
