import 'package:flutter/material.dart';

import '../../app/app_model.dart';
import '../../core/art.dart';
import '../../core/theme.dart';
import '../../core/widgets.dart';
import '../../data/demo/demo_data.dart';
import '../../data/ingredient_names.dart';
import '../../data/models.dart';
import '../jobs/job_runner.dart' show ymd;
import 'oven_preheat_card.dart';
import 'plan_recipe.dart';
import 'recipe_stock_use_card.dart';
import '../today/meal_record_card.dart';
import 'side_basket.dart';

/// HTML 확정 화면(flow==='done'). 서버 계획 상세(GET dinner-plans/{id}, #211)를 보여 준다.
class PlanScreen extends StatelessWidget {
  const PlanScreen({super.key, required this.plan, this.fromHistory = false});
  final DinnerPlanDetail plan;
  final bool fromHistory;

  @override
  Widget build(BuildContext context) {
    final m = AppScope.of(context);
    final householdId = m.session.householdId;
    final ings = plan.ingredients ?? const <PlanIngredient>[];
    // 대체 상품처럼 구매 목록이 적용되지 않으면(null) '재료 모두 있어요'를 말하지 않는다
    final toBuyApplies = plan.toBuy != null;
    final toBuy = plan.toBuy ?? const <String>[];
    final steps = m.isDemo ? demoSteps[_menuId(plan.menuName)] : null;
    final serv = plan.adults == null ? '' : '어른 ${plan.adults} · 아이 ${plan.kids}명 기준 · ';
    final approvedAt = plan.approvedAt;
    final approvedToday = approvedAt != null &&
        ymd(approvedAt.toUtc().add(const Duration(hours: 9))) == ymd(m.today);
    return Scaffold(
      backgroundColor: C.bg,
      body: SafeArea(
        child: Column(children: [
          SubTop(fromHistory ? '${plan.mealDate} 저녁' : '오늘 저녁',
              onBack: () => fromHistory ? Navigator.of(context).pop() : Navigator.of(context).popUntil((r) => r.isFirst)),
          Expanded(
            child: ListView(padding: const EdgeInsets.fromLTRB(20, 8, 20, 24), children: [
              CardBox(
                child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                  Row(children: [
                    Plate(paletteFor(plan.menuName), size: 64),
                    const SizedBox(width: 14),
                    Expanded(
                      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                        // 글자를 키워도 넘치지 않게 줄바꿈 가능한 배치
                        Wrap(spacing: 6, runSpacing: 2, crossAxisAlignment: WrapCrossAlignment.center, children: [
                          Text(plan.status == 'substitute' ? '대체 상품으로 정했어요' : fromHistory ? '이날 저녁으로 정했어요' : '오늘 저녁으로 정했어요', style: T.s(15, 22.5, w: FontWeight.w500, c: C.body)),
                          SourceBadge(m.backend.isMock ? SourceKind.mock : SourceKind.live),
                        ]),
                        Text(plan.menuName, style: T.t22),
                        Text('$serv${!toBuyApplies ? '재료 확인 없음' : toBuy.isEmpty ? '재료 모두 있어요' : '사야 할 재료 ${toBuy.length}개'}', style: T.c13m),
                        if (plan.approvedAt != null) Text('부모 승인 · ${_kst(plan.approvedAt!)}', style: T.c12m),
                      ]),
                    ),
                  ]),
                  ...sideDishLabels(plan.sideDishes),
                  if (ings.isNotEmpty) ...[
                    const SizedBox(height: 12),
                    Wrap(spacing: 6, runSpacing: 6, children: [
                      for (final i in ings)
                        Pill('${i.name} ${i.amountText}', kind: i.toBuy ? ChipKind.warn : ChipKind.plain, multiline: true),
                    ]),
                  ],
                  if (plan.childTip != null) ...[
                    const SizedBox(height: 12),
                    Container(
                      padding: const EdgeInsets.only(top: 12),
                      decoration: const BoxDecoration(border: Border(top: BorderSide(color: C.line))),
                      child: Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
                        Text('아이 몫', style: T.s(13, 22, w: FontWeight.w700, c: C.redText)),
                        const SizedBox(width: 10),
                        Expanded(child: Text(plan.childTip!, style: T.c13)),
                      ]),
                    ),
                  ],
                  if (plan.foodGroups.isNotEmpty || plan.challengeVegetable != null) ...[
                    const SizedBox(height: 12),
                    Wrap(spacing: 6, runSpacing: 6, children: [
                      for (final g in plan.foodGroups) Pill(g, kind: ChipKind.fresh, height: 26, fontSize: 12),
                      if (plan.challengeVegetable != null) Pill('도전 채소 ${plan.challengeVegetable}', kind: ChipKind.info, height: 26, fontSize: 12),
                    ]),
                  ],
                ]),
              ),
              // 실제 계정은 승인한 메뉴의 검수된 레시피를 보여 주고 같은 요리 화면(음성 모드)을 연다(#457)
              if (!m.isDemo && householdId != null) ...[
                const SizedBox(height: 12),
                PlanRecipeCard(
                  key: ValueKey('recipe-${plan.planId}'),
                  api: m.session.api,
                  householdId: householdId,
                  plan: plan,
                ),
              ],
              // 오븐 사용이 확인된 오늘 메뉴에서 부모만 예열을 요청한다(#124)
              if (!m.isDemo && m.session.isParent && plan.ovenPreheatSupported &&
                  plan.mealDate == ymd(m.today) && householdId != null) ...[
                const SizedBox(height: 12),
                OvenPreheatCard(
                  key: ValueKey('oven-${plan.planId}'),
                  api: m.session.api,
                  householdId: householdId,
                  planId: plan.planId,
                ),
              ],
              if (!m.isDemo && m.session.isParent && plan.stockRecipeUseSupported &&
                  plan.status == 'approved' && plan.mealDate == ymd(m.today) && approvedToday &&
                  householdId != null) ...[
                const SizedBox(height: 12),
                RecipeStockUseCard(
                  key: ValueKey(plan.planId),
                  api: m.session.api,
                  householdId: householdId,
                  plan: plan,
                  onApplied: () => m.stockList?.load(),
                ),
              ],
              if (plan.checks.isNotEmpty) ...[
                const SizedBox(height: 12),
                CardBox(
                  padding: const EdgeInsets.fromLTRB(20, 16, 20, 6),
                  child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                    Text('재료 확인 결과', style: T.t18),
                    for (final (id, present, without) in plan.checks)
                      Container(
                        padding: const EdgeInsets.symmetric(vertical: 10),
                        decoration: const BoxDecoration(border: Border(top: BorderSide(color: C.line))),
                        child: Row(children: [
                          Expanded(child: Text(_name(id), style: T.c13)),
                          Pill(without ? '이 재료 없이' : present == true ? '있어요' : present == false ? '없어요' : '미확인',
                              kind: present == true && !without ? ChipKind.good : ChipKind.plain, height: 26, fontSize: 12),
                        ]),
                      ),
                  ]),
                ),
              ],
              if (steps != null) ...[
                const SizedBox(height: 12),
                CardBox(
                  padding: const EdgeInsets.fromLTRB(16, 8, 16, 8),
                  child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                    const Padding(padding: EdgeInsets.only(top: 8, bottom: 4), child: SourceBadge(SourceKind.mock, text: '조리 순서 · 시연용 예시')),
                    for (var i = 0; i < steps.length; i++)
                      Container(
                        padding: const EdgeInsets.symmetric(vertical: 12),
                        decoration: BoxDecoration(border: i == steps.length - 1 ? null : const Border(bottom: BorderSide(color: C.line))),
                        child: Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
                          Container(
                            width: 28,
                            height: 28,
                            alignment: Alignment.center,
                            decoration: const BoxDecoration(color: C.subtle, shape: BoxShape.circle),
                            child: Text('${i + 1}', style: T.s(13, 16, w: FontWeight.w700)),
                          ),
                          const SizedBox(width: 14),
                          Expanded(child: Text(steps[i], style: T.s(17, 25.5, w: FontWeight.w600))),
                        ]),
                      ),
                  ]),
                ),
              ],
              // 지난 계획의 아이별 식후 기록(#211·#212). 끝난 기록은 부모가 여기서 고칠 수 있다(meal-check).
              if (fromHistory && !m.isDemo && plan.mealRecordJobs.isNotEmpty) ...[
                const SizedBox(height: 16),
                SectionHead('식후 기록', size: 17),
                for (final (childId, jobId) in plan.mealRecordJobs) ...[
                  const SizedBox(height: 12),
                  MealRecordCard(
                    key: ValueKey(jobId),
                    jobId: jobId,
                    kid: m.kids.where((k) => k.id == childId).firstOrNull ?? KidView(childId, '아이', 'kid'),
                    vegetable: plan.challengeVegetable,
                    mealDate: plan.mealDate,
                    planId: plan.planId,
                  ),
                ],
              ],
              if (toBuy.isNotEmpty) ...[
                const SizedBox(height: 12),
                NoticeCard(title: '사야 할 재료', body: '${toBuy.join(', ')} · 장보기 연결은 준비 중이에요(#112)'),
              ],
              const SizedBox(height: 12),
              Btn('가족에게 공유',
                  sec: true, height: 48, fontSize: 15, radius: 14, onTap: () => showToast('카카오톡 공유는 준비 중이에요. 누를 때만 보내요(#199-7)')),
            ]),
          ),
        ]),
      ),
    );
  }

  String _name(String id) =>
      (plan.ingredients ?? const <PlanIngredient>[]).where((i) => i.id == id).map((i) => i.name).firstOrNull ?? ingredientLabel(id);

  static String _kst(DateTime utc) {
    final k = utc.toUtc().add(const Duration(hours: 9));
    String two(int v) => v.toString().padLeft(2, '0');
    return '${k.month}월 ${k.day}일 ${two(k.hour)}:${two(k.minute)}';
  }

  String? _menuId(String name) {
    for (final mm in [...demoMenus, demoAlternative]) {
      if (mm.name == name) return mm.id;
    }
    return null;
  }
}
