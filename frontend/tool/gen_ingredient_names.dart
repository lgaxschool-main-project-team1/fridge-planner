// 재료 ID → 한국어 이름 사전(lib/data/ingredient_names_ko.g.dart)을 서버 카탈로그에서 만든다.
//
// 실행(frontend 폴더): dart run tool/gen_ingredient_names.dart
// 읽는 파일: ../backend/app/planning/data/ingredients.json(시드), foodsafety_ingredients.json·mafra_ingredients.json(변환 레시피)
// 서버 카탈로그에 재료가 추가되면 다시 실행해 생성 파일을 함께 커밋한다.
import 'dart:convert';
import 'dart:io';

void main() {
  const dir = '../backend/app/planning/data';
  final names = <String, String>{};
  for (final file in ['ingredients.json', 'foodsafety_ingredients.json', 'mafra_ingredients.json']) {
    final rows = jsonDecode(File('$dir/$file').readAsStringSync()) as List;
    for (final row in rows.cast<Map<String, dynamic>>()) {
      final id = '${row['ingredient_id']}'.trim();
      final name = '${row['name'] ?? ''}'.trim();
      if (id.isNotEmpty && name.isNotEmpty) names.putIfAbsent(id, () => name);
    }
  }
  final ids = names.keys.toList()..sort();
  final out = StringBuffer()
    ..writeln('// 생성 파일: 직접 고치지 말고 `dart run tool/gen_ingredient_names.dart`로 다시 만든다.')
    ..writeln('// 출처: backend/app/planning/data/ingredients.json, foodsafety_ingredients.json, mafra_ingredients.json (${ids.length}개)')
    ..writeln()
    ..writeln('const Map<String, String> ingredientNamesKo = {');
  for (final id in ids) {
    out.writeln("  ${jsonEncode(id)}: ${jsonEncode(names[id])},");
  }
  out.writeln('};');
  File('lib/data/ingredient_names_ko.g.dart').writeAsStringSync(out.toString());
  stdout.writeln('ingredient names: ${ids.length}');
}
