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

String? _resolve(Object? id, Object? name) {
  final key = id == null ? '' : '$id'.trim();
  final given = name == null ? '' : '$name'.trim();
  if (given.isNotEmpty && given != 'null' && given != key) return given;
  final known = ingredientNamesKo[key];
  if (known != null) return known;
  if (_hangul.hasMatch(key)) return key;
  return null;
}

final _hangul = RegExp(r'[가-힣]');
