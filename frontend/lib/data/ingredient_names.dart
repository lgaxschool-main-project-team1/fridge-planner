import 'ingredient_names_ko.g.dart';

/// 화면에 보일 재료 이름. 서버가 이름 없이 재료 ID(`garlic` 등)만 보내도 한국어로 보여 준다.
///
/// 1) 서버 이름이 있고 ID와 다르면 그대로 쓴다.
/// 2) 아니면 서버 카탈로그에서 만든 한국어 사전(`ingredient_names_ko.g.dart`)을 찾는다.
/// 3) 사전에도 없으면 영문 ID 대신 '이름 확인 중인 재료'로 보여 준다(한글 이름이면 그대로).
String ingredientLabel(Object? id, [Object? name]) => _resolve(id, name) ?? unknownIngredientLabel;

/// 사전에도 없는 재료의 화면 이름.
const unknownIngredientLabel = '이름 확인 중인 재료';

/// 재료 행(`{ingredient_id, name}`)의 화면 이름.
String ingredientLabelOf(Map item) => ingredientLabel(item['ingredient_id'], item['name']);

/// 알레르기·성분표를 확인하는 화면(A8)의 재료 이름. 이름을 찾지 못한 재료가 여럿이어도
/// 부모가 어느 재료를 확인하는지 구분할 수 있게 재료 코드를 함께 보인다(#376 리뷰).
String ingredientCheckLabelOf(Map item) {
  final id = item['ingredient_id'];
  final resolved = _resolve(id, item['name']);
  if (resolved != null) return resolved;
  final code = id == null ? '' : '$id'.trim();
  return code.isEmpty ? unknownIngredientLabel : '$unknownIngredientLabel(코드 $code)';
}

/// 서버 재료 사전에 남은 오타·잘못된 표기를 화면에서만 바로잡는다. 재료 ID → (서버 사전 이름, 화면 이름).
///
/// 서버는 메뉴의 재료 줄·조리문을 불러올 때 고치지만(#391 `display_fixes.TYPOS`), 사전 이름은 저장된
/// '제외 재료'를 찾는 열쇠라 바꾸지 않는다. 그래서 재료 ID만 오거나 사전 이름 그대로 오는 화면(재고·성분표 확인 등)은
/// 앱이 고쳐 보여 준다. 서버 이름이 이 표의 이름과 같을 때만 바꾸므로, 서버가 다른 이름을 주면 그대로 쓴다.
/// 서버 사전 이름이 바뀌면 시험이 알려 주며, 그때 해당 줄을 지운다. 생성 파일은 서버 사전과 같게 둔다.
const ingredientNameFixes = <String, (String, String)>{
  'fs_1bcba4482d': ('카엔페퍼', '카옌페퍼'),
  'fs_1e47ac6033': ('케찹', '케첩'),
  'fs_26a98879be': ('사과쥬스', '사과주스'),
  'fs_277bedcc9e': ('앤다이브', '엔다이브'),
  'fs_35a37ac944': ('에벤탈치즈', '에멘탈치즈'),
  'fs_3db041d016': ('딸기쨈', '딸기잼'),
  'fs_44350d19ba': ('크렌베리', '크랜베리'),
  'fs_4b84da3cde': ('카엔패퍼', '카옌페퍼'),
  'fs_530dc493af': ('홀스레디쉬', '홀스래디시'),
  'fs_5e4846d574': ('후추가루', '후춧가루'),
  'fs_968d8efe5f': ('크린베리', '크랜베리'),
  'fs_99a30e18ec': ('석박지', '섞박지'),
  'fs_ada3156ded': ('흰추후', '흰후추'),
  'fs_b8dd162899': ('레디쉬', '래디시'),
  'fs_bc065ef1ef': ('갈은 돼지고기', '간 돼지고기'),
  'fs_be42b49a86': ('갈은 소고기', '간 소고기'),
  'fs_c079d19d7c': ('브로컬리', '브로콜리'),
  'fs_c99a0e46c1': ('L.A갈비', 'LA갈비'),
  'fs_d91769ac3f': ('래디쉬', '래디시'),
  'fs_e028c5980e': ('레몬쥬스', '레몬주스'),
  'fs_fa22867ddb': ('디존 머스타드', '디종 머스타드'),
};

String? _resolve(Object? id, Object? name) {
  final key = id == null ? '' : '$id'.trim();
  final given = name == null ? '' : '$name'.trim();
  if (given.isNotEmpty && given != 'null' && given != key) return _fixed(key, given);
  final known = ingredientNamesKo[key];
  if (known != null) return _fixed(key, known);
  if (_hangul.hasMatch(key)) return key;
  return null;
}

String _fixed(String id, String name) {
  final fix = ingredientNameFixes[id];
  return fix != null && fix.$1 == name ? fix.$2 : name;
}

final _hangul = RegExp(r'[가-힣]');
