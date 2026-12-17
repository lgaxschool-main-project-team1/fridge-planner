import 'models.dart';

class RecipeGuideStep {
  const RecipeGuideStep(this.text, {this.label});
  final String text;
  final String? label;

  String get spokenText => label == null ? text : '$label. $text';
}

/// 서버가 제공한 조리 문장만 순서대로 사용한다.
class RecipeGuide {
  const RecipeGuide({this.steps = const [], this.cookingConfirmed = false});

  factory RecipeGuide.fromJson(Json menu) {
    final data = menu['steps'];
    if (data is! Map) return const RecipeGuide();

    final common = _orderedSteps(data['common']);
    final adult = _orderedSteps(data['adult']);
    final child = _orderedSteps(data['child']);
    if (common == null || adult == null || child == null) return const RecipeGuide();

    final split = data['split'];
    final splitAfter = split is Map ? split['after_step'] : null;
    final instruction = split is Map ? split['instruction'] : null;
    if (split != null &&
        (instruction is! String || instruction.trim().isEmpty || !common.any((step) => step.$1 == splitAfter))) {
      return const RecipeGuide();
    }

    return RecipeGuide(
      cookingConfirmed: menu['cooking_confirmed'] == true,
      steps: [
        for (final (no, text) in common) ...[
          RecipeGuideStep(text),
          if (no == splitAfter && instruction is String) RecipeGuideStep(instruction, label: '아이 몫 나누기'),
        ],
        for (final (_, text) in adult) RecipeGuideStep(text, label: '어른 몫'),
        for (final (_, text) in child) RecipeGuideStep(text, label: '아이 몫'),
      ],
    );
  }

  final List<RecipeGuideStep> steps;
  final bool cookingConfirmed;

  static List<(int, String)>? _orderedSteps(Object? raw) {
    if (raw == null) return const [];
    if (raw is! List) return null;
    final steps = <(int, String)>[];
    final seen = <int>{};
    for (final entry in raw) {
      if (entry is! Map) return null;
      final no = entry['no'];
      final text = entry['text'];
      if (no is! int || !seen.add(no) || text is! String || text.trim().isEmpty) return null;
      steps.add((no, text));
    }
    return steps..sort((a, b) => a.$1.compareTo(b.$1));
  }
}
