// 보류 결과의 세부 사유 표시(#210, R6 #231): 부모는 details.issues 문구, 사유가 없는 구성원은 부모 확인 안내.
import 'package:flutter_test/flutter_test.dart';
import 'package:mobile/data/job_backend.dart';

void main() {
  test('부모는 보류 사유 아래에 세부 사유를 한 번씩 본다', () {
    final result = {
      'status': 'held',
      'reason': 'validation_failed',
      'details': {
        'issues': [
          {'code': 'allergen_hit', 'message': '브로콜리: 가족 알레르기 재료', 'target': {'ingredient_id': 'ing_b'}},
          {'code': 'meal_overlap', 'message': '오늘 점심 급식과 겹쳐요.'},
          {'code': 'meal_overlap', 'message': '오늘 점심 급식과 겹쳐요.'},
          {'code': 'broken'},
        ],
      },
    };
    expect(holdIssueTexts(result), ['브로콜리: 가족 알레르기 재료', '오늘 점심 급식과 겹쳐요.']);
    final body = holdBody('validation_failed', result, isParent: true);
    expect(body, startsWith(holdText('validation_failed')));
    expect(body, contains('· 브로콜리: 가족 알레르기 재료'));
    expect(body, isNot(contains('부모 확인이 필요해요')));
  });

  test('세부 사유가 없으면 부모는 기본 안내만, 구성원은 부모 확인이 필요하다고 본다', () {
    final result = {
      'status': 'held',
      'reason': 'needs_confirmation',
      'details': {'issues': <Object>[]},
    };
    expect(holdBody('needs_confirmation', result, isParent: true), holdText('needs_confirmation'));
    expect(holdBody('needs_confirmation', result, isParent: false), endsWith('자세한 내용은 부모 확인이 필요해요.'));
    expect(holdBody('no_candidate', null, isParent: false), contains('부모 확인이 필요해요'));
  });

  test('구성원이 받은 공개 사유는 그대로 보여 준다', () {
    final result = {
      'details': {
        'issues': [
          {'code': 'appliance_unavailable', 'message': '필요한 가전이 없어요.'}
        ]
      }
    };
    expect(holdBody('validation_failed', result, isParent: false), contains('· 필요한 가전이 없어요.'));
  });

  // #438 1번: 알레르기 '모름' 가족이 있어 보류되면, 표시 확인이 아니라 알레르기를 정하도록 안내한다
  test("'모름' 가족 보류는 내 가족에서 알레르기를 정하도록 안내한다", () {
    expect(holdText('needs_confirmation', allergyUnknown: true), contains('내 가족에서 알레르기를'));
    expect(holdText('needs_confirmation', allergyUnknown: true), isNot(contains('제품 표시를 확인한 뒤')));
    expect(holdText('needs_confirmation'), contains('제품 표시를 확인한 뒤'));
    final body = holdBody('needs_confirmation', {'details': {'issues': <Object>[]}}, isParent: true, allergyUnknown: true);
    expect(body, contains('내 가족에서 알레르기를'));
  });

  // #438 4번: 재료는 모두 있는데 뺀 재료 때문에 메뉴가 없으면 장보기 대신 다른 메뉴를 고르도록 안내한다
  test('뺀 재료 때문에 메뉴가 없으면 다른 메뉴를 고르도록 안내한다', () {
    final excluded = {
      'details': {'presence': {'ing_a': true, 'ing_b': true}},
    };
    final missing = {
      'details': {'presence': {'ing_a': true, 'ing_b': false}},
    };
    expect(holdNothingMissing(excluded), isTrue);
    expect(holdNothingMissing(missing), isFalse);
    expect(holdNothingMissing(null), isFalse);
    expect(holdBody('no_safe_menu', excluded, isParent: true), contains('다른 메뉴를 골라 주세요'));
    expect(holdBody('no_safe_menu', missing, isParent: true), isNot(contains('다른 메뉴를 골라 주세요')));
  });
}
