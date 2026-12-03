import 'package:flutter_test/flutter_test.dart';
import 'package:mobile/data/demo/demo_backend.dart';
import 'package:mobile/data/models.dart';
import 'package:mobile/features/dinner/dinner_flow_screen.dart';

void main() {
  group('#227 동의 계약', () {
    final c = Consents.fromJson({
      'household_id': 'h',
      'version': 3,
      'service_use': true,
      'allergy_sensitive_data': true,
      'product_improvement': true,
      'partner_display': false,
      'policy_version': null,
    });

    test('policy_version은 null일 수 있고 PUT에는 보내지 않는다', () {
      expect(c.policyVersion, isNull);
      expect(c.toUpdate(allergy: false).containsKey('policy_version'), isFalse);
      expect(c.toUpdate(allergy: false)['expected_version'], 3);
    });

    test('서비스 이용 동의를 끄면 네 값을 모두 false로 보낸다', () {
      final body = c.toUpdate(serviceUse: false);
      expect(body['service_use'], isFalse);
      expect(body['allergy_sensitive_data'], isFalse);
      expect(body['product_improvement'], isFalse);
      expect(body['partner_display'], isFalse);
    });
  });

  group('#230 성분표 확인 응답', () {
    final item = {
      'ingredient_id': 'soy_sauce',
      'checks': [
        {'type': 'label_unchecked', 'product_id': 'mock:soy_sauce', 'label_hash': 'H1'},
      ],
      'allowed': ['label_checked_ok', 'exclude', 'unresolved'],
    };

    test('확인함은 화면의 product_id·label_hash를 그대로 담는다', () {
      expect(resolutionAnswer(item, 'label_checked_ok'), {
        'ingredient_id': 'soy_sauce',
        'resolution': 'label_checked_ok',
        'basis': 'product_label',
        'product_id': 'mock:soy_sauce',
        'proof_id': 'mock-proof:soy_sauce',
        'label_hash': 'H1',
      });
    });

    test('해시가 없는 이전 형식은 label_hash 없이 보낸다', () {
      final old = {
        'ingredient_id': 'oil',
        'checks': [
          {'type': 'label_unchecked', 'product_id': 'mock:oil'},
        ],
      };
      expect(resolutionAnswer(old, 'label_checked_ok').containsKey('label_hash'), isFalse);
    });

    test('빼기·모르겠어요에는 제품 근거를 넣지 않는다', () {
      expect(resolutionAnswer(item, 'exclude'), {'ingredient_id': 'soy_sauce', 'resolution': 'exclude'});
      expect(resolutionAnswer(item, 'unresolved'), {'ingredient_id': 'soy_sauce', 'resolution': 'unresolved'});
    });
  });

  test('#211 계획 상세: 승인자·재료 확인 결과를 읽는다', () {
    final d = DinnerPlanDetail.fromJson({
      'plan_id': 'p',
      'meal_date': '2026-12-01',
      'version': 1,
      'status': 'approved',
      'menu': {'name': '두부조림'},
      'approved_at': '2026-12-01T09:00:00Z',
      'approved_by': 'u1',
      'child_tip': null,
      'food_groups': ['단백질'],
      'ingredient_checks': [
        {'ingredient_id': 'tofu', 'present': true},
        {'ingredient_id': 'radish', 'present': null, 'without': true},
      ],
      'meal_record_jobs': [],
    });
    expect(d.approvedBy, 'u1');
    expect(d.checks, [('tofu', true, false), ('radish', null, true)]);
    expect(d.childTip, isNull);
  });

  test('#211 시연 이력은 식사일 최신순이고 마지막 쪽은 cursor가 없다', () async {
    final (items, next) = await DemoJobBackend().planPage();
    expect(next, isNull);
    expect(items.map((e) => e.mealDate).toList(), [...items.map((e) => e.mealDate)]..sort((a, b) => b.compareTo(a)));
  });
}
