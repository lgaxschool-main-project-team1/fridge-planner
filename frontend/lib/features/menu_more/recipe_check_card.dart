// 레시피 맨 위 '먼저 확인해 주세요' 카드(#413). 기본 레시피 화면과 음성 모드 준비 화면이 같이 쓴다.
import 'package:flutter/material.dart';

import '../../core/theme.dart';
import 'menu_more_data.dart';

/// 메뉴 확인 사유(needs_confirmation) 문장
String menuNeedText(String code) => switch (code) {
      'label_unconfirmed' => '제품마다 알레르기 재료가 다를 수 있어요. 아래 재료는 제품 표시를 확인해 주세요',
      'allergy_unknown' => '알레르기를 \'모름\'으로 둔 가족이 있어요. 재료를 꼭 확인해 주세요',
      'allergy_status_unknown' => '알레르기 정보를 아직 입력하지 않은 가족이 있어요. 재료를 꼭 확인해 주세요',
      _ => '확인이 필요한 재료가 있어요',
    };

/// 레시피 맨 위 '먼저 확인해 주세요' 카드(#413, 서현님 12/16 기준)
/// - 제품 표시 확인 재료는 product_checks로 고른다. check_allergens는 찾아볼 성분 안내에만 쓴다.
/// - '모름'처럼 재료와 상관없는 사유는 needs_confirmation 문장으로 함께 안내한다.
/// - 확인 버튼은 두지 않는다. 확인과 보류는 저녁 승인 때 그대로 한다.
class RecipeCheckCard extends StatelessWidget {
  const RecipeCheckCard({super.key, required this.menu, required this.needs});
  final MoreMenu menu;
  final List<String> needs;

  static List<String> _reasons(List<String> needs) => [
        for (final n in needs.toSet())
          if (n != 'label_unconfirmed') menuNeedText(n),
      ];

  static bool needed(MoreMenu menu, List<String> needs) =>
      menu.ingredients.any((g) => g.labelCheck) || _reasons(needs).isNotEmpty || needs.contains('label_unconfirmed');

  @override
  Widget build(BuildContext context) {
    final items = menu.ingredients.where((g) => g.labelCheck).toList();
    return Container(
      padding: const EdgeInsets.all(14),
      decoration: BoxDecoration(color: C.orangeBg, borderRadius: BorderRadius.circular(16)),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text('먼저 확인해 주세요', style: T.s(15, 22, w: FontWeight.w700, c: C.orange)),
          for (final r in _reasons(needs)) ...[
            const SizedBox(height: 6),
            Text(r, style: T.s(13, 19, c: C.orange)),
          ],
          for (final g in items) ...[
            const SizedBox(height: 6),
            Text(
              g.check.isEmpty ? '${g.name}: 포장의 알레르기 표시를 확인해 주세요' : '${g.name}: 포장에서 ${g.check.join('·')} 표시를 확인해 주세요',
              style: T.s(13, 19, c: C.body),
            ),
          ],
          if (items.isEmpty && needs.contains('label_unconfirmed')) ...[
            const SizedBox(height: 6),
            Text('제품마다 알레르기 재료가 다를 수 있어요. 포장의 알레르기 표시를 확인해 주세요', style: T.s(13, 19, c: C.body)),
          ],
        ],
      ),
    );
  }
}
