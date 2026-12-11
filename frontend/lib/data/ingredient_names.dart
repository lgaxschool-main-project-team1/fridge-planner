import 'ingredient_names_ko.g.dart';

/// 화면에 보일 재료 이름. 서버가 이름 없이 재료 ID(`garlic` 등)만 보내도 한국어로 보여 준다.
///
/// 1) 서버 이름이 있고 ID와 다르면 그대로 쓴다.
/// 2) 아니면 서버 카탈로그에서 만든 한국어 사전(`ingredient_names_ko.g.dart`)을 찾는다.
/// 3) 사전에도 없으면 영문 ID 대신 '이름 확인 중인 재료'로 보여 준다(한글 이름이면 그대로).
String ingredientLabel(Object? id, [Object? name]) {
  final key = id == null ? '' : '$id'.trim();
  final given = name == null ? '' : '$name'.trim();
  if (given.isNotEmpty && given != 'null' && given != key) return given;
  final known = ingredientNamesKo[key];
  if (known != null) return known;
  if (_hangul.hasMatch(key)) return key;
  return '이름 확인 중인 재료';
}

/// 재료 행(`{ingredient_id, name}`)의 화면 이름.
String ingredientLabelOf(Map item) => ingredientLabel(item['ingredient_id'], item['name']);

final _hangul = RegExp(r'[가-힣]');
