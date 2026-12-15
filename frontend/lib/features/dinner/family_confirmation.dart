import '../../data/models.dart';

const familyConfirmationNotice =
    '아직 가족 확인을 마친 메뉴가 없어요. 메뉴를 고르면 승인 전에 필요한 항목을 확인해요.';

// 필드 추가 전에 시작한 작업도 가족 확인이 필요한 후보로 표시한다.
bool needsFamilyConfirmation(Json option) => option['family_confirmed'] != true;
