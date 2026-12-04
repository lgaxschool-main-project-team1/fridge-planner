import 'package:flutter_test/flutter_test.dart';
import 'package:mobile/core/api.dart';
import 'package:mobile/data/job_backend.dart';

/// 냉장고 사진 재촬영·최종 재료 확인 안내 문구(#210)
void main() {
  const limit = '(재촬영·질문은 합쳐서 최대 2번이에요)';

  group('재촬영 사유(fridgeRetakeText)', () {
    test('소문자 품질 코드는 업로드 거절과 같은 문구를 쓴다', () {
      const codes = [
        'image_too_small',
        'image_lighting',
        'image_blurry',
        'face_detected',
        'invalid_image',
        'image_too_large',
        'unsupported_image_format',
      ];
      for (final c in codes) {
        final upload = photoRejectMessage(ApiException(422, code: c.toUpperCase()));
        expect(fridgeRetakeText(c, null), startsWith(upload), reason: c);
        expect(fridgeRetakeText(c, null), endsWith(limit), reason: c);
      }
    });

    test('대소문자와 상관없이 같은 문구다', () {
      expect(fridgeRetakeText('IMAGE_BLURRY', null), fridgeRetakeText('image_blurry', null));
      expect(fridgeRetakeText('Face_Detected', null), contains('얼굴'));
      expect(fridgeRetakeText('PARTIALLY_OCCLUDED', null), fridgeRetakeText('partially_occluded', null));
    });

    test('Vision 사유는 이유와 다시 찍을 위치를 알려 준다', () {
      expect(
        fridgeRetakeText('partially_occluded', {'fridge_zone': 'produce_drawer'}),
        '다른 물건에 가려졌어요. 야채칸이 잘 보이게 다시 찍어 주세요. $limit',
      );
      expect(fridgeRetakeText('label_unreadable', {'fridge_zone': 'door_shelf'}), startsWith('포장 글씨를 읽기 어려웠어요. 문 칸이 잘 보이게'));
      expect(fridgeRetakeText('ambiguous_item', {'frame_region': 'upper_left'}), startsWith('비슷한 재료와 구별하기 어려웠어요. 사진 왼쪽 위가 잘 보이게'));
      expect(fridgeRetakeText('region_unclear', {'fridge_zone': 'freezer'}), startsWith('그 부분이 잘 안 보였어요. 냉동실이 잘 보이게'));
    });

    test('위치가 없으면 냉장고 전체를, 모르는 사유는 기본 문구를 쓴다', () {
      expect(fridgeRetakeText('unreadable', null), '사진을 읽기 어려웠어요. 냉장고 전체가 보이게 다시 찍어 주세요. $limit');
      expect(fridgeRetakeText('something_new', null), startsWith('재료가 잘 안 보였어요.'));
      expect(fridgeRetakeText(null, null), startsWith('재료가 잘 안 보였어요.'));
    });

    test('신선도·상태를 판단하는 말을 쓰지 않는다', () {
      const reasons = [
        'image_too_small', 'image_lighting', 'image_blurry', 'face_detected', 'invalid_image', 'image_too_large',
        'unsupported_image_format', 'photo_unavailable', 'vision_unavailable', 'unreadable', 'partially_occluded',
        'region_unclear', 'label_unreadable', 'ambiguous_item', 'cropped', 'blur', 'dark', 'occluded',
      ];
      for (final r in reasons) {
        final t = fridgeRetakeText(r, {'fridge_zone': 'upper_shelf'});
        for (final w in ['상했', '신선', '유통기한', '소비기한', '먹어도']) {
          expect(t.contains(w), isFalse, reason: '$r: $t');
        }
      }
    });
  });

  group('최종 재료 확인 사유(confirmReasonText)', () {
    test('vision_unavailable·photo_unavailable은 한 탭 확인을 안내한다', () {
      final v = confirmReasonText('vision_unavailable')!;
      expect(v.$1, '사진 확인을 지금 쓸 수 없어요');
      expect(v.$2, startsWith('한 탭으로 확인해 주세요.'));
      final p = confirmReasonText('PHOTO_UNAVAILABLE')!;
      expect(p.$1, '사진을 불러오지 못했어요');
      expect(p.$2, startsWith('한 탭으로 확인해 주세요.'));
    });

    test('사유가 없거나 모르는 값이면 null(기본 마지막 확인 안내)', () {
      expect(confirmReasonText(null), isNull);
      expect(confirmReasonText('image_blurry'), isNull);
      expect(confirmReasonText(3), isNull);
    });
  });
}
