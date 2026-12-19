// 승인한 '오늘 저녁'의 레시피(#457). 승인한 메뉴의 menu_id·version으로 기존 메뉴 상세 API를 불러
// 검수된 조리 단계를 보여 주고, '요리 시작'은 추천 메뉴 더 보기와 같은 요리 화면(음성 모드 포함)을 연다.
// - 조리법은 만들지 않는다(기획서 35~36쪽). 레시피가 없는 메뉴와 대체 상품은 "레시피 정보가 없어요".
// - 승인한 버전이 바뀌었으면(VERSION_CONFLICT) 최신 검수 버전을 받는다(레시피 검색 화면과 같음).
import 'dart:async';

import 'package:flutter/material.dart';

import '../../app/app_model.dart';
import '../../core/api.dart';
import '../../core/theme.dart';
import '../../core/widgets.dart';
import '../../data/menu_api.dart';
import '../../data/models.dart';
import '../../data/oneeat_api.dart';
import '../../data/recipe_guide.dart';
import '../menu_more/menu_more_data.dart';
import '../menu_more/menu_more_screen.dart' show MoreCookScreen;
import '../menu_more/recipe_voice_audio.dart';
import '../today/meal_nudge.dart';
import 'after_cook_panel.dart';

/// 승인한 메뉴 한 개만 담은 요리 화면용 저장소
class PlanRecipeStore extends MenuMoreStore {
  PlanRecipeStore(this.api, this.hid, this.menuId, this.version, String name)
    : super([MoreMenu(id: menuId, name: name, role: 'main', method: '', group: '', ingredients: [])]) {
    basket.add(menuId);
  }

  final OneEatApi api;
  final String hid;
  final String menuId;
  final int? version;
  LiveMenuDetail? detail;
  RecipeStepAudio? _audio;

  /// 승인한 버전이 사라져 최신 검수 버전을 받았는지. 승인 때 부모가 확인한 재료·제품 표시는 승인한 버전 기준이라
  /// 최신 버전으로 요리하기 전에 재료를 다시 확인하게 한다(#466 리뷰).
  bool versionChanged = false;

  /// 최신 레시피에 새로 들어간 재료(승인한 계획의 재료에 없던 것). 양념은 계획 재료에 없을 수 있어 빼고 본다.
  List<String> addedSince(List<PlanIngredient>? approved) {
    final d = detail;
    if (d == null || approved == null) return const [];
    final had = {for (final i in approved) i.id};
    return [
      for (final g in d.ingredients)
        if (!g.pantry && !had.contains(g.id)) g.name,
    ];
  }

  @override
  bool get live => true;

  MoreMenu get menu => menus.single;

  /// 상세를 받는다. 승인한 버전이 사라졌으면 최신 검수 버전을 받는다.
  Future<LiveMenuDetail> load() async {
    Json j;
    try {
      j = await api.menuRecipe(hid, menuId, version);
    } on ApiException catch (e) {
      if (e.code != 'VERSION_CONFLICT' || version == null) rethrow;
      j = await api.menuRecipe(hid, menuId);
      versionChanged = true;
    }
    final d = LiveMenuDetail.fromJson(j);
    detail = d;
    menu.ingredients = [
      for (final g in d.ingredients) MoreIng(g.name, pantry: g.pantry, amount: g.pantry ? null : g.amount, check: g.checkAllergens),
    ];
    return d;
  }

  @override
  Future<void> ensureDetail(MoreMenu x) async {
    if (detail == null) await load();
  }

  @override
  RecipeGuide recipeGuide(MoreMenu menu) => detail?.recipeGuide ?? const RecipeGuide();

  @override
  RecipeStepAudio? stepAudio(MoreMenu menu) {
    final d = detail;
    if (d == null || d.recipeGuide.steps.isEmpty) return null;
    return _audio ??= ServerRecipeStepAudio(api.c, hid, menuId, d.version);
  }
}

/// '오늘 저녁' 화면의 레시피 카드(실제 계정)
class PlanRecipeCard extends StatefulWidget {
  const PlanRecipeCard({super.key, required this.api, required this.householdId, required this.plan});
  final OneEatApi api;
  final String householdId;
  final DinnerPlanDetail plan;

  @override
  State<PlanRecipeCard> createState() => _PlanRecipeCardState();
}

class _PlanRecipeCardState extends State<PlanRecipeCard> {
  PlanRecipeStore? _store;
  late Future<LiveMenuDetail?> _future = _load();

  Future<LiveMenuDetail?> _load() async {
    final p = widget.plan;
    final id = p.menuId;
    // 대체 상품과 메뉴 ID가 없는 이전 계획은 레시피가 없다
    if (p.status == 'substitute' || id == null || id.isEmpty) return null;
    final store = _store ??= PlanRecipeStore(widget.api, widget.householdId, id, p.menuVersion, p.menuName);
    try {
      return await store.load();
    } on ApiException catch (e) {
      if (e.status == 404) return null;
      rethrow;
    }
  }

  @override
  void dispose() {
    _store?.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) => FutureBuilder<LiveMenuDetail?>(
    future: _future,
    builder: (context, snap) {
      final Widget body;
      if (snap.connectionState != ConnectionState.done) {
        body = const Padding(
          padding: EdgeInsets.symmetric(vertical: 8),
          child: Center(child: SizedBox(width: 22, height: 22, child: CircularProgressIndicator(strokeWidth: 2.4))),
        );
      } else if (snap.hasError) {
        body = Row(
          children: [
            Expanded(child: Text('레시피를 불러오지 못했어요', style: T.c13)),
            TextButton(
              onPressed: () => setState(() {
                _future = _load();
              }),
              child: Text(
                '다시 시도',
                style: T.s(14, 20, w: FontWeight.w700, c: C.redText),
              ),
            ),
          ],
        );
      } else {
        final steps = snap.data?.recipeGuide.steps ?? const <RecipeGuideStep>[];
        body = steps.isEmpty
            ? Text('레시피 정보가 없어요', style: T.c13)
            : Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  Row(
                    children: [
                      Text('조리 순서 ${steps.length}단계', style: T.c13m),
                      if (!snap.data!.recipeGuide.cookingConfirmed) ...[
                        const SizedBox(width: 8),
                        const Pill('조리 확인 전', kind: ChipKind.pend, height: 24, fontSize: 11),
                      ],
                    ],
                  ),
                  const SizedBox(height: 6),
                  Text(
                    '1. ${steps.first.text}',
                    maxLines: 2,
                    overflow: TextOverflow.ellipsis,
                    style: T.s(15, 22, w: FontWeight.w500),
                  ),
                  if (_store?.versionChanged ?? false) ...[const SizedBox(height: 12), _changed(snap.data!)],
                  const SizedBox(height: 12),
                  Btn(
                    (_store?.versionChanged ?? false) ? '재료를 확인했어요 · 요리 시작' : '레시피 보기 · 요리 시작',
                    height: 48,
                    fontSize: 15,
                    radius: 14,
                    onTap: _open,
                  ),
                ],
              );
      }
      return CardBox(
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Row(
              children: [
                Expanded(child: Text('레시피', style: T.t18)),
                const SourceBadge(SourceKind.live),
              ],
            ),
            const SizedBox(height: 8),
            body,
          ],
        ),
      );
    },
  );

  /// 승인한 뒤 레시피가 바뀌었을 때: 다시 확인할 재료와 확인 사유를 보여 준다
  Widget _changed(LiveMenuDetail d) {
    final added = _store!.addedSince(widget.plan.ingredients);
    return Container(
      key: const ValueKey('recipe-changed'),
      padding: const EdgeInsets.all(14),
      decoration: BoxDecoration(color: const Color(0xFFFFF4E5), borderRadius: BorderRadius.circular(12)),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text('승인한 뒤 레시피가 바뀌었어요', style: T.s(15, 22, w: FontWeight.w700)),
          const SizedBox(height: 4),
          Text('승인 때 확인한 재료와 다를 수 있어요. 요리 전에 재료와 양념을 다시 확인해 주세요.', style: T.c13),
          if (added.isNotEmpty) ...[
            const SizedBox(height: 6),
            Text(
              '새로 들어간 재료: ${added.join(', ')}',
              style: T.s(13, 19, w: FontWeight.w700, c: C.redDeep),
            ),
          ],
          for (final code in d.needs) ...[const SizedBox(height: 4), Text(_need(code), style: T.c13)],
        ],
      ),
    );
  }

  static String _need(String code) => switch (code) {
    'label_unconfirmed' => '제품마다 알레르기 재료가 다를 수 있어요. 제품 표시를 확인해 주세요',
    'allergy_unknown' => '알레르기를 \'모름\'으로 둔 가족이 있어요. 재료를 꼭 확인해 주세요',
    'allergy_status_unknown' => '알레르기 정보를 아직 입력하지 않은 가족이 있어요. 재료를 꼭 확인해 주세요',
    _ => '확인이 필요한 재료가 있어요',
  };

  void _open() {
    final store = _store;
    if (store == null) return;
    final m = AppScope.read(context);
    // 요리를 시작한 시각: 2시간 뒤 앱에 들어오면 식후 기록을 묻는다(meal_nudge)
    unawaited(markCookStarted(m.session.prefs, widget.plan.planId, DateTime.now()));
    Navigator.of(context).push(MaterialPageRoute(
      builder: (_) => MoreCookScreen(
        store: store,
        // 요리를 마치면 "요리 완료!" 아래에서 아이별 식후 기록(도전 채소 맛봄)을 안내한다
        afterCook: (_) => AppScope(model: m, child: AfterCookPanel(plan: widget.plan)),
      ),
    ));
  }
}
