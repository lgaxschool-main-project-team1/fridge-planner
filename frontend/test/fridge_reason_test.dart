import 'package:flutter_test/flutter_test.dart';
import 'package:mobile/core/api.dart';
import 'package:mobile/data/job_backend.dart';

/// 냉장고 사진 재촬영·최종 재료 확인(#210)과 접시 사진 재요청(#212) 안내 문구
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

  group('접시 사진 재요청 사유(plateIssueText, #212)', () {
    test('얼굴이 있으면 다른 사유보다 먼저 얼굴 안내를 하고, 저장 여부는 단정하지 않는다', () {
      final t = plateIssueText(['image_blurry', 'face_detected']);
      expect(t, '얼굴이 보여 이 사진을 사용할 수 없어요. 접시만 나오게 다시 찍거나 건너뛰어도 괜찮아요.');
      expect(t.contains('저장하지 않았'), isFalse);
    });

    test('소문자 품질 코드는 업로드 거절과 같은 문구다', () {
      for (final c in ['image_blurry', 'image_lighting', 'image_too_small', 'invalid_image']) {
        expect(plateIssueText([c]), photoRejectMessage(ApiException(422, code: c.toUpperCase())), reason: c);
      }
    });

    test('검사 실패는 다시 올리거나 건너뛸 수 있다고 안내한다', () {
      expect(plateIssueText(['check_failed']), contains('건너뛰어도 괜찮아요'));
    });

    test('plate_unreadable·모르는 값·빈 목록은 기본 문구다', () {
      const base = '사진을 확인하기 어려웠어요. 밝은 곳에서 접시 전체가 보이게 다시 찍어 주세요.';
      expect(plateIssueText(['plate_unreadable']), base);
      expect(plateIssueText(['something_new']), base);
      expect(plateIssueText(const []), base);
    });

    test('섭취량·칼로리를 단정하는 말을 쓰지 않는다', () {
      for (final c in ['face_detected', 'image_blurry', 'check_failed', 'plate_unreadable']) {
        final t = plateIssueText([c]);
        for (final w in ['칼로리', '다 먹', '남겼', '섭취']) {
          expect(t.contains(w), isFalse, reason: '$c: $t');
        }
      }
    });
  });
}
