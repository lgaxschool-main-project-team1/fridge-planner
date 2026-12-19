// 승인한 저녁을 요리 화면에서 마쳤을 때: "요리 완료! 맛있게 드세요!" 아래에 식후 기록(그래프 B: 먹었나요 → 접시 사진(선택) → 알고 스스로 맛봤나요)을 안내한다.
import 'package:flutter/material.dart';

import '../../app/app_model.dart';
import '../../core/theme.dart';
import '../../core/widgets.dart';
import '../../data/models.dart';
import '../today/meal_nudge.dart';

/// 요리 완료 화면 아래: 다 먹은 뒤 아이별로 식후 기록(도전 채소 맛봄)을 남기게 한다.
class AfterCookPanel extends StatelessWidget {
  const AfterCookPanel({super.key, required this.plan});
  final DinnerPlanDetail plan;

  @override
  Widget build(BuildContext context) {
    final m = AppScope.of(context);
    final veg = plan.challengeVegetable;
    final canRecord = plan.mealRecordJobs.isNotEmpty && (m.isDemo || m.session.isParent);
    return CardBox(
      padding: const EdgeInsets.all(18),
      child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
        Text(veg == null ? '다 먹었다면, 오늘 아이가 도전 채소를 먹었나요?' : '다 먹었다면, 오늘 아이가 도전 채소 $veg${josaEulReul(veg)} 먹었나요?', style: T.s(17, 24, w: FontWeight.w800)),
        const SizedBox(height: 14),
        if (canRecord)
          Btn('다 먹었어요', color: const Color(0xFFFF4237), height: 52, fontSize: 16, radius: 14, onTap: () => openMealRecords(context, plan))
        else
          Text('식후 기록은 오늘 저녁 탭에서 남길 수 있어요.', style: T.c13m),
        const SizedBox(height: 8),
        Btn('나중에 기록할게요', sec: true, height: 48, fontSize: 15, radius: 14, onTap: () {
          Navigator.of(context).popUntil((r) => r.isFirst);
          showToast('식후 기록은 오늘 저녁 탭에서 남길 수 있어요. 2시간 뒤 앱에 들어오면 다시 알려 드릴게요');
        }),
      ]),
    );
  }
}
