import 'models.dart';

class RecipeGuideStep {
  const RecipeGuideStep(this.text, {this.label, this.title, this.terms = const [], this.cues = const []});
  final String text;
  final String? label;

  /// 처음 요리하는 사람용 안내의 단계 제목과 용어 풀이('데치기: …')
  final String? title;
  final List<String> terms;

  /// 식약처 등 국내 자료의 익힘 기준 문장
  final List<String> cues;

  String get spokenText => [
        label == null ? text : '$label. $text',
        ...cues,
      ].join('\n');
}

/// 서버가 제공한 조리 문장만 순서대로 사용한다. 처음 요리하는 사람용 안내(`steps.guide`)가 있으면 그 문장을 쓴다.
class RecipeGuide {
  const RecipeGuide({this.steps = const [], this.cookingConfirmed = false, this.tip});

  factory RecipeGuide.fromJson(Json menu) {
    final data = menu['steps'];
    if (data is! Map) return const RecipeGuide();

    final guide = data['guide'];
    final texts = guide is Map && guide['steps'] is Map ? guide['steps'] as Map : data;
    final common = _orderedSteps(texts['common']);
    final adult = _orderedSteps(texts['adult'], label: '어른 몫');
    final child = _orderedSteps(texts['child'], label: '아이 몫');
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
      tip: guide is Map && guide['tip'] is String ? guide['tip'] as String : null,
      steps: [
        for (final (no, step) in common) ...[
          step,
          if (no == splitAfter && instruction is String) RecipeGuideStep(instruction, label: '아이 몫 나누기'),
        ],
        for (final (_, step) in adult) step,
        for (final (_, step) in child) step,
      ],
    );
  }

  final List<RecipeGuideStep> steps;
  final bool cookingConfirmed;

  /// 원문 레시피의 조리 팁. 없으면 null.
  final String? tip;

  static List<(int, RecipeGuideStep)>? _orderedSteps(Object? raw, {String? label}) {
    if (raw == null) return const [];
    if (raw is! List) return null;
    final steps = <(int, RecipeGuideStep)>[];
    final seen = <int>{};
    for (final entry in raw) {
      if (entry is! Map) return null;
      final no = entry['no'];
      final text = entry['text'];
      if (no is! int || !seen.add(no) || text is! String || text.trim().isEmpty) return null;
      final title = entry['title'];
      steps.add((
        no,
        RecipeGuideStep(
          text,
          label: label,
          title: title is String && title.trim().isNotEmpty ? title : null,
          cues: [
            if (entry['cues'] case final List cues)
              for (final cue in cues)
                if (cue is String && cue.trim().isNotEmpty) cue.trim(),
          ],
          terms: [
            if (entry['terms'] case final List terms)
              for (final term in terms)
                if (term is Map && term['word'] is String && term['text'] is String) '${term['word']}: ${term['text']}',
          ],
        ),
      ));
    }
    return steps..sort((a, b) => a.$1.compareTo(b.$1));
  }
}
