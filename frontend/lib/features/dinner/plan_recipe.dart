// 승인한 '오늘 저녁'의 레시피(#457). 승인한 메뉴의 menu_id·version으로 기존 메뉴 상세 API를 불러
// 검수된 조리 단계를 보여 주고, '요리 시작'은 추천 메뉴 더 보기와 같은 요리 화면(음성 모드 포함)을 연다.
// - 조리법은 만들지 않는다(기획서 35~36쪽). 레시피가 없는 메뉴와 대체 상품은 "레시피 정보가 없어요".
// - 승인한 버전이 바뀌었으면(VERSION_CONFLICT) 최신 검수 버전을 받는다(레시피 검색 화면과 같음).
import 'package:flutter/material.dart';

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
                  const SizedBox(height: 12),
                  Btn('레시피 보기 · 요리 시작', height: 48, fontSize: 15, radius: 14, onTap: _open),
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

  void _open() {
    final store = _store;
    if (store == null) return;
    Navigator.of(context).push(MaterialPageRoute(builder: (_) => MoreCookScreen(store: store)));
  }
}
