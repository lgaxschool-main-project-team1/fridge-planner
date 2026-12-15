// '추천 메뉴 더 보기' 흐름(새 화면 디자인 v12 HTML): 메뉴 담기 → 검수(사이드 시트는 기본 끔) → 레시피 바구니 → 레시피(필요한 재료·조리 순서).
// 시연 모드는 가상 데이터, 로그인 부모는 서버 메뉴 API(LiveMenuStore)를 쓴다. 저녁 계획 작업(A4~A9)에는 응답하지 않는다.
import 'package:flutter/foundation.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_svg/flutter_svg.dart';
import 'package:wakelock_plus/wakelock_plus.dart';

import '../../core/art.dart';
import '../../core/theme.dart';
import '../../core/widgets.dart';
import '../../data/recipe_guide.dart';
import 'menu_more_data.dart';
import 'menu_more_live.dart';
import 'recipe_narration.dart';
import 'recipe_voice_commands.dart';

const _recBg = Color(0xFFFFE4E0);
const _splitBg = Color(0xFFF1EBFF);
const _splitInk = Color(0xFF6B3FD1);
const _soft = Color(0xFFFFF0EE);

/// 홈 '추천 메뉴 더 보기'로 여는 화면을 띄운다. [create]가 있으면 그 저장소(서버 메뉴)를 쓴다.
void openMenuMore(BuildContext context, {MenuMoreStore Function()? create}) =>
    Navigator.of(context).push(MaterialPageRoute(builder: (_) => MenuMoreScreen(create: create)));

class MenuMoreScreen extends StatefulWidget {
  const MenuMoreScreen({super.key, this.store, this.create});

  /// 테스트에서 상태를 넣을 때만 쓴다(화면이 닫혀도 지우지 않는다).
  final MenuMoreStore? store;

  /// 화면이 만들고 닫힐 때 지우는 저장소. 둘 다 없으면 시연 데이터로 새로 만든다.
  final MenuMoreStore Function()? create;

  @override
  State<MenuMoreScreen> createState() => _MenuMoreScreenState();
}

class _MenuMoreScreenState extends State<MenuMoreScreen> {
  late final MenuMoreStore s = widget.store ?? widget.create?.call() ?? MenuMoreStore();
  final _q = TextEditingController();

  @override
  void dispose() {
    _q.dispose();
    if (widget.store == null) s.dispose();
    super.dispose();
  }

  void _setTab(String t) {
    s.setTab(t);
    _q.clear();
  }

  @override
  Widget build(BuildContext context) => Scaffold(
    backgroundColor: C.bg,
    body: SafeArea(
      child: ListenableBuilder(
        listenable: s,
        builder: (context, _) => Stack(
          children: [
            Column(
              children: [
                SubTop(
                  '오늘 저녁 메뉴 담기',
                  trailing: SizedBox(
                    width: 44,
                    child: Center(
                      child: s.live ? const SourceBadge(SourceKind.live, text: '서버') : const SourceBadge(SourceKind.mock, text: '시연'),
                    ),
                  ),
                ),
                _tabs(),
                Expanded(
                  child: ListView(
                    padding: const EdgeInsets.fromLTRB(20, 12, 20, 110),
                    children: [
                      _search(),
                      const SizedBox(height: 8),
                      _methodChips(),
                      _filterBar(),
                      Padding(
                        padding: const EdgeInsets.only(top: 4),
                        child: Text(s.countText, style: T.c12m),
                      ),
                      if (s.notice != null)
                        Padding(
                          padding: const EdgeInsets.only(top: 6),
                          child: Text(s.notice!, style: T.s(12, 17, c: C.orange)),
                        ),
                      ..._list(),
                    ],
                  ),
                ),
              ],
            ),
            Positioned(right: 20, bottom: 24, child: _fab()),
          ],
        ),
      ),
    ),
  );

  Widget _tabs() {
    final nMain = s.basketItems.where((x) => x.isMain).length;
    final nSide = s.basket.length - nMain;
    return Container(
      decoration: const BoxDecoration(
        border: Border(bottom: BorderSide(color: C.border)),
      ),
      child: Row(
        children: [
          for (final (k, t, n) in [('main', '메인', nMain), ('side', '사이드', nSide)])
            Expanded(
              child: Tap(
                label: t,
                selected: s.tab == k,
                onTap: () => _setTab(k),
                child: Container(
                  height: 48,
                  alignment: Alignment.center,
                  decoration: BoxDecoration(
                    border: Border(bottom: BorderSide(color: s.tab == k ? C.ink : Colors.transparent, width: 2)),
                  ),
                  child: Row(
                    mainAxisSize: MainAxisSize.min,
                    children: [
                      Text(
                        t,
                        style: T.s(16, 22, w: s.tab == k ? FontWeight.w700 : FontWeight.w600, c: s.tab == k ? C.ink : C.disabled),
                      ),
                      if (n > 0) ...[const SizedBox(width: 6), _countDot(n)],
                    ],
                  ),
                ),
              ),
            ),
        ],
      ),
    );
  }

  Widget _countDot(int n, {bool ring = false}) => Container(
    constraints: const BoxConstraints(minWidth: 20),
    height: ring ? 22 : 20,
    padding: const EdgeInsets.symmetric(horizontal: 6),
    alignment: Alignment.center,
    decoration: BoxDecoration(
      color: C.red,
      borderRadius: BorderRadius.circular(999),
      border: ring ? Border.all(color: Colors.white, width: 2) : null,
    ),
    child: Text(
      '$n',
      style: T.s(12, 14, w: FontWeight.w700, c: Colors.white, ls: 0),
    ),
  );

  Widget _search() {
    final tabName = s.tab == 'main' ? '메인' : '사이드';
    return Container(
      height: 48,
      padding: const EdgeInsets.only(left: 14, right: 6),
      decoration: BoxDecoration(
        color: Colors.white,
        border: Border.all(color: C.border),
        borderRadius: BorderRadius.circular(14),
      ),
      child: Row(
        children: [
          const Ic('search', size: 20, color: C.sub),
          const SizedBox(width: 8),
          Expanded(
            child: TextField(
              controller: _q,
              onChanged: s.setQuery,
              style: T.s(16, 22),
              decoration: InputDecoration(
                isCollapsed: true,
                border: InputBorder.none,
                hintText: '$tabName 메뉴·재료 검색',
                hintStyle: T.s(16, 22, c: C.disabled),
              ),
            ),
          ),
          if (_q.text.isNotEmpty)
            IconTap(
              icon: 'close',
              label: '검색어 지우기',
              size: 36,
              iconSize: 18,
              onTap: () {
                _q.clear();
                s.setQuery('');
              },
            ),
        ],
      ),
    );
  }

  Widget _pill(String text, bool on, VoidCallback onTap) => Tap(
    label: text,
    selected: on,
    excludeChild: true,
    onTap: onTap,
    child: Container(
      height: 36,
      margin: const EdgeInsets.symmetric(vertical: 4),
      padding: const EdgeInsets.symmetric(horizontal: 14),
      decoration: BoxDecoration(
        color: on ? C.ink : Colors.white,
        borderRadius: BorderRadius.circular(999),
        border: Border.all(color: on ? C.ink : C.border),
      ),
      // 폭은 글자만큼만(시트의 Wrap 안에서 한 줄을 다 차지하지 않게), 높이 안에서는 가운데
      child: Align(
        widthFactor: 1,
        child: Text(
          text,
          style: T.s(14, 20, w: on ? FontWeight.w600 : FontWeight.w500, c: on ? Colors.white : C.body2),
        ),
      ),
    ),
  );

  Widget _methodChips() => s.methods.isEmpty ? const SizedBox.shrink() : SingleChildScrollView(
    scrollDirection: Axis.horizontal,
    child: Row(
      children: [
        for (final v in <String?>[null, ...s.methods]) ...[
          _pill(v ?? '전체', s.method == v, () => s.toggleMethod(v)),
          const SizedBox(width: 8),
        ],
      ],
    ),
  );

  // 필터: 쇼핑 앱식 한 줄 칩. [필터 아이콘(전체 시트)] [조건 토글 칩] [묶음 칩 ∨(그 묶음만 시트)]
  // 적용 중이면 아래 줄에 '값 ×'와 오른쪽 '초기화'를 보인다.
  Widget _filterBar() {
    final groups = s.filterGroups;
    final n = s.filterCount;
    final tabName = s.tab == 'main' ? '메인' : '사이드';
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        SingleChildScrollView(
          scrollDirection: Axis.horizontal,
          child: Row(
            children: [
              Tap(
                label: '$tabName 필터 전체${n > 0 ? ', $n개 적용' : ''}',
                excludeChild: true,
                onTap: () => _openFilterSheet(),
                child: Padding(
                  padding: const EdgeInsets.symmetric(vertical: 2),
                  child: Stack(
                    clipBehavior: Clip.none,
                    children: [
                      Container(
                        width: 44,
                        height: 40,
                        alignment: Alignment.center,
                        decoration: BoxDecoration(
                          color: Colors.white,
                          borderRadius: BorderRadius.circular(8),
                          border: Border.all(color: n > 0 ? C.ink : C.border, width: n > 0 ? 1.5 : 1),
                        ),
                        child: const _FilterIcon(),
                      ),
                      if (n > 0)
                        Positioned(
                          top: 4,
                          right: 4,
                          child: Container(
                            width: 7,
                            height: 7,
                            decoration: const BoxDecoration(color: C.red, shape: BoxShape.circle),
                          ),
                        ),
                    ],
                  ),
                ),
              ),
              // 참고 이미지처럼 켜고 끄는 조건 칩을 먼저, 묶음 칩(∨)을 뒤에 둔다
              for (final v in groups['조건'] ?? const <String>[]) ...[
                const SizedBox(width: 8),
                _chip(v, (s.filters['조건'] ?? const []).contains(v), () => s.toggleFilter('조건', v)),
              ],
              for (final g in groups.entries)
                if (g.key != '조건') ...[
                  const SizedBox(width: 8),
                  _chip(
                    _groupLabel(g.key),
                    (s.filters[g.key] ?? const []).isNotEmpty,
                    () => _openFilterSheet(g.key),
                    drop: true,
                    semantics: '${g.key} 고르기',
                  ),
                ],
            ],
          ),
        ),
        if (n > 0)
          Row(
            children: [
              Expanded(
                child: SingleChildScrollView(
                  scrollDirection: Axis.horizontal,
                  child: Row(
                    children: [
                      for (final e in s.filters.entries)
                        for (final v in e.value)
                          Tap(
                            label: '$v 필터 빼기',
                            excludeChild: true,
                            onTap: () => s.toggleFilter(e.key, v),
                            child: SizedBox(
                              height: 44,
                              child: Padding(
                                padding: const EdgeInsets.only(right: 14),
                                child: Row(
                                  mainAxisSize: MainAxisSize.min,
                                  children: [
                                    Text(v, style: T.s(14, 20, c: C.mute)),
                                    const SizedBox(width: 2),
                                    const Ic('close', size: 14, color: C.mute, stroke: 1.8),
                                  ],
                                ),
                              ),
                            ),
                          ),
                    ],
                  ),
                ),
              ),
              Tap(
                label: '필터 초기화',
                excludeChild: true,
                onTap: s.clearFilters,
                child: SizedBox(
                  height: 44,
                  child: Padding(
                    padding: const EdgeInsets.only(left: 8),
                    child: Center(
                      child: Text(
                        '초기화',
                        style: T.s(14, 20, w: FontWeight.w500, c: C.body2).copyWith(decoration: TextDecoration.underline),
                      ),
                    ),
                  ),
                ),
              ),
            ],
          ),
      ],
    );
  }

  /// 묶음 칩 글자: 고른 값이 없으면 묶음 이름, 하나면 그 값, 여럿이면 '첫 값 외 N'
  String _groupLabel(String group) {
    final vs = s.filters[group] ?? const <String>[];
    if (vs.isEmpty) return group;
    return vs.length == 1 ? vs.first : '${vs.first} 외 ${vs.length - 1}';
  }

  /// 네모난 필터 칩(높이 40, 누르는 영역 44). 켜지면 진한 테두리와 굵은 글자.
  Widget _chip(String text, bool on, VoidCallback onTap, {bool drop = false, String? semantics}) => Tap(
    label: semantics ?? text,
    selected: drop ? null : on,
    excludeChild: true,
    onTap: onTap,
    child: Padding(
      padding: const EdgeInsets.symmetric(vertical: 2),
      child: Container(
        height: 40,
        padding: EdgeInsets.only(left: 14, right: drop ? 10 : 14),
        alignment: Alignment.center,
        decoration: BoxDecoration(
          color: Colors.white,
          borderRadius: BorderRadius.circular(8),
          border: Border.all(color: on ? C.ink : C.border, width: on ? 1.5 : 1),
        ),
        child: Row(
          mainAxisSize: MainAxisSize.min,
          children: [
            Text(
              text,
              style: T.s(14, 20, w: on ? FontWeight.w700 : FontWeight.w500, c: on ? C.ink : C.body2),
            ),
            if (drop) ...[const SizedBox(width: 4), Ic('down', size: 16, color: on ? C.ink : C.mute, stroke: 1.8)],
          ],
        ),
      ),
    ),
  );

  /// 필터 시트. [only]가 있으면 그 묶음만, 없으면 전체 묶음을 보인다. 고르는 즉시 목록에 반영된다.
  void _openFilterSheet([String? only]) {
    final tabName = s.tab == 'main' ? '메인' : '사이드';
    showAppSheet<void>(
      context,
      builder: (ctx) => ListenableBuilder(
        listenable: s,
        builder: (ctx, _) => Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            Text(only ?? '$tabName 필터', style: T.s(19, 27, w: FontWeight.w700)),
            Flexible(
              child: SingleChildScrollView(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    for (final g in s.filterGroups.entries)
                      if (only == null || g.key == only) ...[
                        if (only == null)
                          Padding(
                            padding: const EdgeInsets.only(top: 14, bottom: 2),
                            child: Text(
                              g.key,
                              style: T.s(14, 20, w: FontWeight.w700, c: C.body2),
                            ),
                          )
                        else
                          const SizedBox(height: 10),
                        Wrap(
                          spacing: 8,
                          children: [
                            for (final v in g.value)
                              _pill(v, (s.filters[g.key] ?? const []).contains(v), () => s.toggleFilter(g.key, v)),
                          ],
                        ),
                      ],
                  ],
                ),
              ),
            ),
            const SizedBox(height: 18),
            Row(
              children: [
                Expanded(
                  child: Btn('초기화', sec: true, height: 52, onTap: () => only == null ? s.clearFilters() : s.clearGroup(only)),
                ),
                const SizedBox(width: 8),
                Expanded(flex: 2, child: Btn('${s.shown.length}개 메뉴 보기', height: 52, onTap: () => Navigator.pop(ctx))),
              ],
            ),
          ],
        ),
      ),
    );
  }

  List<Widget> _list() {
    final shown = s.shown;
    final rec = shown.where(s.isTop).toList();
    final cand = shown.where((x) => !s.isTop(x)).toList();
    final (topTitle, topSub) = s.topHead;
    return [
      if (shown.isEmpty) ...[
        Padding(
          padding: const EdgeInsets.only(top: 48),
          child: s.loading
              ? const Center(child: SizedBox(width: 28, height: 28, child: CircularProgressIndicator(strokeWidth: 2.4)))
              : Text(s.emptyText, textAlign: TextAlign.center, style: T.c13m),
        ),
        if (s.live && !s.loading)
          Padding(
            padding: const EdgeInsets.only(top: 12),
            child: Center(child: _smallBtn('다시 불러오기', _Sb.outline, s.retry)),
          ),
      ],
      if (rec.isNotEmpty) ...[_sectionHead(topTitle, topSub), for (final x in rec) _card(x, true)],
      if (cand.isNotEmpty) ...[_sectionHead('후보 메뉴', '부모님이 레시피를 확인해야 담을 수 있어요'), for (final x in cand) _card(x, false)],
      if (s.canLoadMore)
        Padding(
          padding: const EdgeInsets.only(top: 6),
          child: Btn('메뉴 더 불러오기', sec: true, height: 48, onTap: s.loadMore),
        )
      else if (s.loading && shown.isNotEmpty)
        const Padding(
          padding: EdgeInsets.only(top: 12),
          child: Center(child: SizedBox(width: 24, height: 24, child: CircularProgressIndicator(strokeWidth: 2.2))),
        ),
    ];
  }

  Widget _sectionHead(String title, String sub) => Padding(
    padding: const EdgeInsets.only(top: 20, bottom: 10),
    child: Text.rich(
      TextSpan(
        children: [
          TextSpan(
            text: title,
            style: T.s(18, 26, w: FontWeight.w700),
          ),
          TextSpan(
            text: ' · $sub',
            style: T.s(13, 26, c: C.mute),
          ),
        ],
      ),
    ),
  );

  Widget _card(MoreMenu x, bool rec) {
    final sub = rec && x.why != null ? x.why! : _sub(x);
    final r = s.reviews[x.id];
    final meta = x.status == 'done' && r != null ? (r.when.isEmpty ? '검수 내역 보기 ›' : '${r.when} 검수 · 내역 보기 ›') : null;
    final badges = moreBadges(x);
    final inB = s.inBasket(x);
    return Container(
      margin: const EdgeInsets.only(bottom: 10),
      padding: const EdgeInsets.fromLTRB(16, 14, 14, 14),
      decoration: BoxDecoration(
        color: Colors.white,
        borderRadius: BorderRadius.circular(16),
        border: Border.all(color: inB ? C.red : Colors.transparent, width: 1.4),
      ),
      child: Row(
        children: [
          Expanded(
            child: Tap(
              label: '${x.name} ${x.status == 'done' ? '검수 내역 보기' : '레시피 검수'}',
              onTap: () => x.status == 'done' ? _openHistory(x) : _openReview(x),
              child: Row(
                children: [
                  Plate(paletteFor(x.name), size: 48),
                  const SizedBox(width: 12),
                  Expanded(
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Text(
                          x.name,
                          maxLines: 1,
                          overflow: TextOverflow.ellipsis,
                          style: T.s(17, 24, w: FontWeight.w600),
                        ),
                        const SizedBox(height: 3),
                        Row(
                          children: [
                            rec && !s.live ? const MoreBadge('추천', _recBg, C.redDeep) : statusBadge(x.status),
                            const SizedBox(width: 6),
                            Expanded(
                              child: Text(sub, maxLines: 1, overflow: TextOverflow.ellipsis, style: T.c12m),
                            ),
                          ],
                        ),
                        if (badges.isNotEmpty || meta != null) ...[
                          const SizedBox(height: 5),
                          Wrap(
                            spacing: 4,
                            runSpacing: 4,
                            crossAxisAlignment: WrapCrossAlignment.center,
                            children: [
                              ...badges,
                              if (meta != null) Text(meta, style: T.s(12, 16, c: C.sub)),
                            ],
                          ),
                        ],
                      ],
                    ),
                  ),
                ],
              ),
            ),
          ),
          const SizedBox(width: 10),
          x.status == 'done'
              ? _smallBtn(inB ? '담음' : '담기', inB ? _Sb.done : _Sb.primary, () => _toggle(x))
              : _smallBtn(x.status == 'ex' ? '다시 검수' : '검수', _Sb.outline, () => _openReview(x)),
        ],
      ),
    );
  }

  /// 카드 둘째 줄: 재료 세 개. 서버 목록에는 재료가 없어 조리법·주재료를 보인다.
  String _sub(MoreMenu x) {
    final ings = x.ingredients.where((i) => !i.pantry).take(3).map((i) => i.name).join(' · ');
    if (ings.isNotEmpty) return ings;
    return [x.method, x.group].where((v) => v.isNotEmpty).join(' · ');
  }

  /// 시트 본문: 시연은 조리 순서, 서버 메뉴는 상세(재료·확인할 제품 표시)를 받아 보인다.
  Widget _recipe(MoreMenu x) => s.live ? LiveRecipe(store: s as LiveMenuStore, menu: x) : MoreRecipe(x);

  Widget _fab() => Tap(
    label: '레시피 바구니, ${s.basket.length}개 담김',
    onTap: () => Navigator.of(context).push(MaterialPageRoute(builder: (_) => MoreBasketScreen(store: s))),
    child: TweenAnimationBuilder<double>(
      key: ValueKey(s.bump),
      tween: Tween(begin: s.bump == 0 ? 1 : 1.18, end: 1),
      duration: const Duration(milliseconds: 320),
      curve: Curves.easeOut,
      builder: (context, scale, child) => Transform.scale(scale: scale, child: child),
      child: SizedBox(
        width: 60,
        height: 60,
        child: Stack(
          clipBehavior: Clip.none,
          children: [
            Container(
              width: 60,
              height: 60,
              decoration: const BoxDecoration(
                color: C.ink,
                shape: BoxShape.circle,
                boxShadow: [BoxShadow(color: Color(0x33000000), blurRadius: 16, offset: Offset(0, 6))],
              ),
              child: const Center(child: Ic('basket', size: 26, color: Colors.white, stroke: 1.8)),
            ),
            if (s.basket.isNotEmpty) Positioned(right: -2, top: -2, child: _countDot(s.basket.length, ring: true)),
          ],
        ),
      ),
    ),
  );

  // ── 동작 ──

  void _toggle(MoreMenu x) {
    if (s.inBasket(x)) {
      s.remove(x.id);
      return;
    }
    if (!s.add(x)) return;
    showToast('${x.name}${moreEul(x.name)} 바구니에 담았어요');
    if (x.isMain && s.sideSheet) {
      s.resetSides();
      Future.delayed(const Duration(milliseconds: 250), () {
        if (mounted) _openSides(x);
      });
    }
  }

  void _openHistory(MoreMenu x) {
    final r = s.reviews[x.id];
    showAppSheet(
      context,
      builder: (ctx) => Column(
        mainAxisSize: MainAxisSize.min,
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Text(x.name, style: T.s(20, 29, w: FontWeight.w700, ls: -0.3)),
          Flexible(
            child: SingleChildScrollView(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  if (r != null)
                    Container(
                      margin: const EdgeInsets.only(top: 4, bottom: 8),
                      padding: const EdgeInsets.all(14),
                      decoration: BoxDecoration(color: C.goodBg2, borderRadius: BorderRadius.circular(14)),
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          Text(
                            r.when.isEmpty ? '✅ 검수 완료 · 부모' : '✅ 검수 완료 · 부모 · ${r.when}',
                            style: T.s(14, 19, w: FontWeight.w700, c: C.goodText),
                          ),
                        ],
                      ),
                    ),
                  _recipe(x),
                ],
              ),
            ),
          ),
          const SizedBox(height: 16),
          Btn('닫기', sec: true, onTap: () => Navigator.pop(ctx)),
        ],
      ),
    );
  }

  /// 레시피 검수 시트. [fromSide]가 있으면 사이드 시트에서 연 것이라 끝나면 사이드 시트로 돌아간다.
  void _openReview(MoreMenu x, {MoreMenu? fromSide}) {
    var checked = false; // 서버 메뉴: 부모가 제품 표시를 직접 확인했는지
    showAppSheet(
      context,
      builder: (ctx) => StatefulBuilder(
        builder: (ctx, setSheet) => ListenableBuilder(
          listenable: s,
          builder: (ctx, _) {
            final live = s.live ? s as LiveMenuStore : null;
            final ready = live == null || live.hasDetail(x);
            final save = live == null || live.canSave(x);
            return Column(
              mainAxisSize: MainAxisSize.min,
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                Text(x.name, style: T.s(20, 29, w: FontWeight.w700, ls: -0.3)),
                Flexible(child: SingleChildScrollView(child: _recipe(x))),
                if (live != null && ready && !save)
                  Tap(
                    label: '제품 표시를 직접 확인했어요',
                    selected: checked,
                    excludeChild: true,
                    onTap: () => setSheet(() => checked = !checked),
                    child: Padding(
                      padding: const EdgeInsets.only(top: 12),
                      child: Row(
                        children: [
                          Icon(checked ? Icons.check_box : Icons.check_box_outline_blank, color: checked ? C.ink : C.mute, size: 24),
                          const SizedBox(width: 8),
                          Expanded(child: Text('제품 표시를 직접 확인했어요', style: T.s(15, 21, w: FontWeight.w600))),
                        ],
                      ),
                    ),
                  ),
                const SizedBox(height: 16),
                Row(
                  children: [
                    Expanded(
                      flex: 13,
                      child: Tap(
                        label: '오늘은 제외하기',
                        excludeChild: true,
                        onTap: () {
                          Navigator.pop(ctx);
                          s.exclude(x);
                          showToast('오늘은 이 메뉴를 제외했어요');
                        },
                        child: Container(
                          height: 56,
                          alignment: Alignment.center,
                          decoration: BoxDecoration(
                            border: Border.all(color: C.red),
                            borderRadius: BorderRadius.circular(16),
                          ),
                          child: Text(
                            '오늘은 제외하기',
                            style: T.s(16, 22, w: FontWeight.w600, c: C.redDeep),
                          ),
                        ),
                      ),
                    ),
                    const SizedBox(width: 8),
                    Expanded(
                      flex: 20,
                      child: Btn(
                        !ready ? '재료 확인 중' : save ? '검수 완료 · 담기' : '이번만 확인 · 담기',
                        fontSize: 16,
                        onTap: !ready || (!save && !checked)
                            ? null
                            : () async {
                                Navigator.pop(ctx);
                                if (live != null && !save) {
                                  live.confirmHere(x);
                                } else {
                                  final err = await s.confirm(x);
                                  if (err != null) {
                                    showToast(err);
                                    return;
                                  }
                                }
                                if (!mounted) return;
                                if (fromSide != null) {
                                  s.add(x);
                                  showToast('${x.name}${moreEul(x.name)} 바구니에 담았어요');
                                  Future.delayed(const Duration(milliseconds: 250), () {
                                    if (mounted) _openSides(fromSide);
                                  });
                                } else {
                                  _toggle(x);
                                }
                              },
                      ),
                    ),
                  ],
                ),
              ],
            );
          },
        ),
      ),
    );
  }

  void _openSides(MoreMenu main) {
    final list = s.sidesFor(main);
    if (list.isEmpty) return;
    final page = PageController(viewportFraction: .86);
    var index = 0;
    showAppSheet(
      context,
      builder: (ctx) => ListenableBuilder(
        listenable: s,
        builder: (ctx, _) => StatefulBuilder(
          builder: (ctx, setSheet) {
            final any = list.any(s.inBasket);
            return Column(
              mainAxisSize: MainAxisSize.min,
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                Text('${main.name}${moreWa(main.name)} 어울리는 사이드', style: T.s(20, 29, w: FontWeight.w700, ls: -0.3)),
                Text('좌우로 넘겨 보고 원하는 만큼 담으세요', style: T.c12m),
                const SizedBox(height: 14),
                SizedBox(
                  height: 176,
                  child: PageView(
                    controller: page,
                    padEnds: false,
                    onPageChanged: (i) => setSheet(() => index = i),
                    children: [
                      for (final sd in list)
                        Padding(
                          padding: const EdgeInsets.only(right: 10),
                          child: _sideCard(
                            sd,
                            onReview: () {
                              Navigator.pop(ctx);
                              _openReview(sd, fromSide: main);
                            },
                          ),
                        ),
                    ],
                  ),
                ),
                const SizedBox(height: 10),
                Row(
                  mainAxisAlignment: MainAxisAlignment.center,
                  children: [
                    for (var i = 0; i < list.length; i++)
                      AnimatedContainer(
                        duration: const Duration(milliseconds: 200),
                        margin: const EdgeInsets.symmetric(horizontal: 3),
                        width: i == index ? 16 : 6,
                        height: 6,
                        decoration: BoxDecoration(color: i == index ? C.ink : C.border, borderRadius: BorderRadius.circular(3)),
                      ),
                  ],
                ),
                const SizedBox(height: 16),
                Row(
                  children: [
                    Expanded(
                      child: Btn(
                        '사이드 더 찾기',
                        sec: true,
                        height: 52,
                        fontSize: 16,
                        onTap: () {
                          Navigator.pop(ctx);
                          s.resetSides();
                          _setTab('side');
                        },
                      ),
                    ),
                    const SizedBox(width: 8),
                    Expanded(
                      child: Btn(
                        any ? '완료' : '건너뛰기',
                        height: 52,
                        fontSize: 16,
                        onTap: () {
                          Navigator.pop(ctx);
                          s.resetSides();
                        },
                      ),
                    ),
                  ],
                ),
              ],
            );
          },
        ),
      ),
    ).whenComplete(page.dispose);
  }

  Widget _sideCard(MoreMenu sd, {required VoidCallback onReview}) {
    final inB = s.inBasket(sd);
    return Container(
      padding: const EdgeInsets.all(14),
      decoration: BoxDecoration(
        borderRadius: BorderRadius.circular(16),
        border: Border.all(color: inB ? C.red : C.border, width: inB ? 1.4 : 1),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Row(
            children: [
              Plate(paletteFor(sd.name), size: 40),
              const SizedBox(width: 10),
              Expanded(
                child: Text(
                  sd.name,
                  maxLines: 1,
                  overflow: TextOverflow.ellipsis,
                  style: T.s(16, 22, w: FontWeight.w600),
                ),
              ),
            ],
          ),
          const SizedBox(height: 8),
          Expanded(
            child: Row(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                sd.status == 'done'
                    ? (sd.reviewedAt != null ? const MoreBadge('추천', _recBg, C.redDeep) : statusBadge('done'))
                    : statusBadge('before'),
                const SizedBox(width: 6),
                Expanded(child: Text(sd.why ?? '', style: T.c12m)),
              ],
            ),
          ),
          Align(
            alignment: Alignment.centerRight,
            child: sd.status == 'done'
                ? _smallBtn(inB ? '담음' : '담기', inB ? _Sb.done : _Sb.primary, () => inB ? s.remove(sd.id) : s.add(sd))
                : _smallBtn('검수', _Sb.outline, onReview),
          ),
        ],
      ),
    );
  }
}

enum _Sb { primary, outline, done }

/// HTML `.sb` — 카드 오른쪽 작은 버튼
Widget _smallBtn(String label, _Sb kind, VoidCallback onTap, {double height = 44}) {
  final (bg, fg, border) = switch (kind) {
    _Sb.primary => (C.cta, Colors.white, null),
    _Sb.outline => (Colors.white, C.ink, C.border),
    _Sb.done => (_soft, C.redDeep, _recBg),
  };
  return Tap(
    label: label,
    excludeChild: true,
    onTap: onTap,
    child: Container(
      height: height,
      constraints: const BoxConstraints(minWidth: 64),
      padding: const EdgeInsets.symmetric(horizontal: 14),
      alignment: Alignment.center,
      decoration: BoxDecoration(
        color: bg,
        borderRadius: BorderRadius.circular(12),
        border: border == null ? null : Border.all(color: border),
      ),
      child: Text(
        label,
        style: T.s(14, 20, w: FontWeight.w600, c: fg),
      ),
    ),
  );
}

/// HTML `.badge`
class MoreBadge extends StatelessWidget {
  const MoreBadge(this.text, this.bg, this.fg, {super.key});
  final String text;
  final Color bg;
  final Color fg;
  @override
  Widget build(BuildContext context) => Container(
    padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 2),
    decoration: BoxDecoration(color: bg, borderRadius: BorderRadius.circular(6)),
    child: Text(
      text,
      style: T.s(11.5, 16, w: FontWeight.w700, c: fg, ls: 0),
    ),
  );
}

Widget statusBadge(String status) => switch (status) {
  'done' => const MoreBadge('검수 완료', C.goodBg, C.good),
  'ex' => const MoreBadge('검수 제외', C.orangeBg, C.orange),
  _ => const MoreBadge('검수 전', C.subtle, C.mute),
};

List<Widget> moreBadges(MoreMenu x) => [if (x.keep) const MoreBadge('밑반찬', C.subtle, C.mute)];

/// 시트 안 조리 순서
class MoreRecipe extends StatelessWidget {
  const MoreRecipe(this.x, {super.key});
  final MoreMenu x;
  @override
  Widget build(BuildContext context) => Column(
    crossAxisAlignment: CrossAxisAlignment.start,
    children: [
      Padding(
        padding: const EdgeInsets.only(top: 8, bottom: 6),
        child: Text(
          '조리 순서',
          style: T.s(14, 20, w: FontWeight.w700, c: C.body2),
        ),
      ),
      for (final (i, (step, _)) in x.cookSteps.indexed)
        Padding(
          padding: const EdgeInsets.only(bottom: 6),
          child: Row(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              SizedBox(
                width: 20,
                child: Text(
                  '${i + 1}.',
                  style: T.s(16, 24, w: FontWeight.w700, c: C.mute),
                ),
              ),
              const SizedBox(width: 6),
              Expanded(
                child: Text(step, style: T.s(16, 24, c: C.body)),
              ),
            ],
          ),
        ),
    ],
  );
}

// ───────────────── 레시피 바구니 ─────────────────

class MoreBasketScreen extends StatelessWidget {
  const MoreBasketScreen({super.key, required this.store});
  final MenuMoreStore store;

  @override
  Widget build(BuildContext context) => Scaffold(
    backgroundColor: C.bg,
    body: SafeArea(
      child: ListenableBuilder(
        listenable: store,
        builder: (context, _) {
          final items = store.basketItems;
          final mains = items.where((x) => x.isMain).toList();
          final sides = items.where((x) => !x.isMain).toList();
          return Column(
            children: [
              const SubTop('레시피 바구니'),
              Expanded(
                child: ListView(
                  padding: const EdgeInsets.fromLTRB(20, 8, 20, 24),
                  children: [
                    if (items.isEmpty)
                      Padding(
                        padding: const EdgeInsets.only(top: 60),
                        child: Text('바구니가 비어 있어요. 메뉴를 담아 주세요.', textAlign: TextAlign.center, style: T.c13m),
                      ),
                    if (items.isNotEmpty && mains.isEmpty)
                      Container(
                        margin: const EdgeInsets.only(bottom: 12),
                        padding: const EdgeInsets.all(14),
                        decoration: BoxDecoration(color: C.orangeBg, borderRadius: BorderRadius.circular(14)),
                        child: Text('메인이 없어요. 가볍게 드시는 날이면 이대로 진행해도 괜찮아요.', style: T.s(14, 20, c: C.orange)),
                      ),
                    if (mains.isNotEmpty) _group('메인', mains),
                    if (sides.isNotEmpty) _group('사이드', sides),
                  ],
                ),
              ),
              Padding(
                padding: const EdgeInsets.fromLTRB(20, 8, 20, 16),
                child: Btn(
                  '${items.length}개 메뉴로 요리 시작하기',
                  // 재료 확인 준비 화면 없이 바로 레시피로: 메뉴마다 필요한 재료와 조리 순서를 보여 준다
                  onTap: items.isEmpty
                      ? null
                      : () => Navigator.of(context).push(MaterialPageRoute(builder: (_) => MoreCookScreen(store: store))),
                ),
              ),
            ],
          );
        },
      ),
    ),
  );

  Widget _group(String title, List<MoreMenu> list) => Container(
    margin: const EdgeInsets.only(bottom: 12),
    padding: const EdgeInsets.fromLTRB(20, 16, 16, 6),
    decoration: BoxDecoration(color: Colors.white, borderRadius: BorderRadius.circular(16)),
    child: Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        Text(
          '$title ${list.length}',
          style: T.s(15, 22.5, w: FontWeight.w700, c: C.mute),
        ),
        for (final x in list)
          Container(
            margin: const EdgeInsets.only(top: 4),
            padding: const EdgeInsets.symmetric(vertical: 8),
            decoration: const BoxDecoration(
              border: Border(top: BorderSide(color: C.line)),
            ),
            child: Row(
              children: [
                Plate(paletteFor(x.name), size: 40),
                const SizedBox(width: 12),
                Expanded(
                  child: Text(x.name, style: T.s(16, 22, w: FontWeight.w600)),
                ),
                _smallBtn('빼기', _Sb.outline, () => store.remove(x.id)),
              ],
            ),
          ),
      ],
    ),
  );
}

/// HTML `.ic` — 재료 이름 칩
class MoreChip extends StatelessWidget {
  const MoreChip(this.text, {super.key, this.bg = C.subtle, this.fg = C.ink, this.height = 28});
  final String text;
  final Color bg;
  final Color fg;
  final double height;
  @override
  Widget build(BuildContext context) => Container(
    height: height,
    padding: const EdgeInsets.symmetric(horizontal: 12),
    decoration: BoxDecoration(color: bg, borderRadius: BorderRadius.circular(999)),
    // 폭은 글자만큼만: Wrap 안에서 한 줄을 다 차지하지 않고 옆으로 이어 붙는다
    child: Align(
      widthFactor: 1,
      child: Text(
        text,
        style: T.s(13, 18, w: FontWeight.w600, c: fg),
      ),
    ),
  );
}

// ───────────────── 오늘의 레시피 ─────────────────

class MoreCookScreen extends StatefulWidget {
  const MoreCookScreen({
    super.key,
    required this.store,
    this.readAloud = const bool.fromEnvironment('ONEEAT_RECIPE_READ_ALOUD'),
    this.voiceCommands = const bool.fromEnvironment('ONEEAT_RECIPE_VOICE_COMMANDS'),
  });
  final MenuMoreStore store;
  final bool readAloud;
  final bool voiceCommands;
  @override
  State<MoreCookScreen> createState() => _MoreCookScreenState();
}

class _MoreCookScreenState extends State<MoreCookScreen> {
  int i = 0;
  RecipeNarration? _narration;
  RecipeVoiceCommands? _voice;
  AppLifecycleListener? _lifecycle;
  bool _foreground = false;
  bool _currentRoute = false;
  bool _keepAwake = false;
  Future<void> _wakeCommand = Future.value();

  @override
  void initState() {
    super.initState();
    if (widget.readAloud &&
        !kIsWeb &&
        (defaultTargetPlatform == TargetPlatform.android || defaultTargetPlatform == TargetPlatform.iOS)) {
      _narration = RecipeNarration();
      if (widget.voiceCommands && kDebugMode && defaultTargetPlatform == TargetPlatform.android) {
        _voice = RecipeVoiceCommands();
      }
      _foreground = WidgetsBinding.instance.lifecycleState == AppLifecycleState.resumed;
      _lifecycle = AppLifecycleListener(onStateChange: (state) {
        _foreground = state == AppLifecycleState.resumed;
        _updateVisibility(duringPreparation: state != AppLifecycleState.inactive);
      });
    }
  }

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    if (_narration == null) return;
    _currentRoute = ModalRoute.isCurrentOf(context) ?? true;
    _updateVisibility();
  }

  void _updateVisibility({bool duringPreparation = true}) {
    final visible = _currentRoute && _foreground;
    if (!visible) {
      _voice?.stop(duringPreparation: duringPreparation || !_currentRoute);
      _narration?.suspend();
    }
    _setScreenAwake(visible);
  }

  void _setScreenAwake(bool enable) {
    if (enable == _keepAwake) return;
    _keepAwake = enable;
    _wakeCommand = _wakeCommand.then((_) async {
      if (_keepAwake != enable) return;
      try {
        await WakelockPlus.toggle(enable: enable);
      } on PlatformException {
        // 화면 켜짐 요청을 거절해도 조리 단계는 계속 표시한다.
      } on MissingPluginException {
        // 네이티브 구현이 없는 실행 환경에서도 조리 단계를 볼 수 있다.
      }
    });
  }

  @override
  void dispose() {
    _lifecycle?.dispose();
    _voice?.dispose();
    _narration?.dispose();
    _setScreenAwake(false);
    super.dispose();
  }

  /// 서버 메뉴는 담은 메뉴의 재료(상세)를 먼저 받는다. 하나가 실패해도 나머지는 보인다.
  late final Future<void> _prep = widget.store.live
      ? Future.wait([
          for (final x in widget.store.basketItems) widget.store.ensureDetail(x).catchError((Object _) {}),
        ])
      : Future.value();

  void _go(int next) {
    final n = widget.store.basket.length;
    if (next < 0 || next >= n || next == i) return;
    _voice?.stop();
    _narration?.reset();
    setState(() => i = next);
  }

  @override
  Widget build(BuildContext context) => FutureBuilder<void>(
    future: _prep,
    builder: (context, snap) => snap.connectionState == ConnectionState.done
        ? _body(context)
        : const Scaffold(
            backgroundColor: C.bg,
            body: SafeArea(
              child: Column(
                children: [
                  SubTop('오늘의 레시피'),
                  Expanded(child: Center(child: CircularProgressIndicator(strokeWidth: 2.4))),
                ],
              ),
            ),
          ),
  );

  Widget _body(BuildContext context) {
    final items = widget.store.basketItems;
    if (items.isEmpty) {
      return const Scaffold(
        backgroundColor: C.bg,
        body: SafeArea(child: SubTop('오늘의 레시피')),
      );
    }
    final x = items[i];
    final last = i == items.length - 1;
    final ings = x.ingredients.where((g) => !g.pantry).toList();
    final pantry = x.ingredients.where((g) => g.pantry).toList();
    return Scaffold(
      backgroundColor: C.bg,
      body: SafeArea(
        child: Column(
          children: [
            const SubTop('오늘의 레시피'),
            if (_voice != null) _voiceControls(widget.store.recipeGuide(x).steps),
            Container(
              decoration: const BoxDecoration(
                border: Border(bottom: BorderSide(color: C.line)),
              ),
              child: SingleChildScrollView(
                scrollDirection: Axis.horizontal,
                padding: const EdgeInsets.fromLTRB(20, 4, 20, 12),
                child: Row(
                  children: [
                    for (final (k, m) in items.indexed) ...[
                      Tap(
                        label: '${m.isMain ? '메인' : '사이드'} ${m.name}',
                        selected: k == i,
                        excludeChild: true,
                        onTap: () => _go(k),
                        child: Container(
                          height: 48,
                          padding: const EdgeInsets.only(left: 6, right: 14),
                          decoration: BoxDecoration(
                            color: k == i ? C.ink : Colors.white,
                            borderRadius: BorderRadius.circular(999),
                            border: Border.all(color: k == i ? C.ink : C.border),
                          ),
                          child: Row(
                            children: [
                              Plate(paletteFor(m.name), size: 36),
                              const SizedBox(width: 8),
                              Column(
                                mainAxisAlignment: MainAxisAlignment.center,
                                crossAxisAlignment: CrossAxisAlignment.start,
                                children: [
                                  Text(
                                    m.isMain ? '메인' : '사이드',
                                    style: T.s(11, 16, w: FontWeight.w700, c: k == i ? C.dashed : C.disabled, ls: 0),
                                  ),
                                  Text(
                                    m.name,
                                    style: T.s(14, 16, w: FontWeight.w600, c: k == i ? Colors.white : C.body2),
                                  ),
                                ],
                              ),
                            ],
                          ),
                        ),
                      ),
                      const SizedBox(width: 8),
                    ],
                  ],
                ),
              ),
            ),
            Expanded(
              child: GestureDetector(
                // 본문을 좌우로 밀면 이전·다음 메뉴
                onHorizontalDragEnd: (d) {
                  final v = d.primaryVelocity ?? 0;
                  if (v.abs() < 200) return;
                  _go(i + (v < 0 ? 1 : -1));
                },
                child: ListView(
                  key: ValueKey(x.id),
                  padding: const EdgeInsets.fromLTRB(20, 16, 20, 24),
                  children: [
                    Row(
                      children: [
                        Plate(paletteFor(x.name), size: 64),
                        const SizedBox(width: 14),
                        Expanded(
                          child: Column(
                            crossAxisAlignment: CrossAxisAlignment.start,
                            children: [
                              Text(
                                [x.isMain ? '메인' : '사이드', if (x.method.isNotEmpty) x.method, '${i + 1}/${items.length}'].join(' · '),
                                style: T.c12m,
                              ),
                              Text(x.name, style: T.t22),
                            ],
                          ),
                        ),
                      ],
                    ),
                    const SizedBox(height: 16),
                    CardBox(
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          Text('필요한 재료', style: T.s(15, 22, w: FontWeight.w700)),
                          const SizedBox(height: 8),
                          if (ings.isEmpty && widget.store.live)
                            Text('재료를 불러오지 못했어요. 메뉴 담기 화면에서 다시 열어 주세요', style: T.s(14, 20, c: C.mute)),
                          Wrap(
                            spacing: 6,
                            runSpacing: 6,
                            children: [for (final g in ings) MoreChip(g.amount == null ? g.name : '${g.name} ${g.amount}')],
                          ),
                          if (pantry.isNotEmpty) ...[
                            const SizedBox(height: 8),
                            Text('양념', style: T.s(15, 22, w: FontWeight.w700)),
                            const SizedBox(height: 8),
                            Wrap(
                              spacing: 6,
                              runSpacing: 6,
                              children: [for (final g in pantry) MoreChip(g.name, bg: C.beige, fg: C.mute)],
                            ),
                          ],
                        ],
                      ),
                    ),
                    const SizedBox(height: 12),
                    _stepsCard(x),
                    const SizedBox(height: 12),
                    Align(
                      alignment: Alignment.centerLeft,
                      child: SourceBadge(widget.store.live ? SourceKind.live : SourceKind.mock),
                    ),
                  ],
                ),
              ),
            ),
            Padding(
              padding: const EdgeInsets.fromLTRB(20, 8, 20, 16),
              child: Btn(
                last ? '요리 마치기' : '다음 레시피 · ${items[i + 1].name}',
                onTap: () {
                  if (!last) {
                    _go(i + 1);
                    return;
                  }
                  _voice?.stop();
                  _narration?.suspend();
                  Navigator.of(context).popUntil((r) => r.isFirst);
                  showToast('맛있게 드세요! 식후 기록은 오늘 저녁 탭에서 남길 수 있어요');
                },
              ),
            ),
          ],
        ),
      ),
    );
  }

  Widget _voiceControls(List<RecipeGuideStep> steps) {
    final voice = _voice;
    final narration = _narration;
    if (voice == null || narration == null || steps.isEmpty) return const SizedBox.shrink();
    return ListenableBuilder(
      listenable: voice,
      builder: (context, _) {
        final message = voice.active
            ? voice.listening
                ? '듣는 중 · 재생, 멈춰, 다음, 이전, 다시'
                : '음성으로 조리 단계를 안내하고 있어요'
            : voice.message ?? '음성 명령은 기기 안에서 처리하고 저장하지 않아요.';
        return Padding(
          padding: const EdgeInsets.fromLTRB(20, 4, 20, 12),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              OutlinedButton.icon(
                onPressed: () {
                  if (voice.active) {
                    voice.stop();
                    narration.suspend();
                    return;
                  }
                  voice.start(narration, steps, visible: () => _foreground && _currentRoute);
                },
                icon: Icon(voice.active ? Icons.mic_off_outlined : Icons.mic_none),
                label: Text(voice.active ? '음성 명령 끄기' : '음성으로 요리 시작'),
              ),
              Semantics(liveRegion: true, child: Text(message, style: T.c13m)),
            ],
          ),
        );
      },
    );
  }

  Widget _stepsCard(MoreMenu menu) {
    final narration = _narration;
    if (narration == null) {
      return _CookingStepsCard(
        steps: [
          for (final (step, kid) in menu.cookSteps) RecipeGuideStep(step, label: kid ? '아이 몫' : null),
        ],
        empty: menu.steps.isEmpty,
      );
    }

    final recipe = widget.store.recipeGuide(menu);
    final steps = recipe.steps;
    return ListenableBuilder(
      listenable: narration,
      builder: (context, _) => _CookingStepsCard(
        steps: steps,
        empty: steps.isEmpty,
        selectedIndex: steps.isEmpty ? null : narration.index,
        cookingUnconfirmed: widget.store.live && steps.isNotEmpty && !recipe.cookingConfirmed,
        controls: steps.isEmpty
            ? null
            : Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text('${narration.index + 1} / ${steps.length}단계', style: T.c13m),
                  Wrap(
                    spacing: 4,
                    children: [
                      TextButton(
                        onPressed: narration.index > 0 ? () {
                          _voice?.stop();
                          narration.select(narration.index - 1, steps);
                        } : null,
                        child: const Text('이전 단계'),
                      ),
                      TextButton.icon(
                        onPressed: () {
                          _voice?.stop();
                          if (narration.playing) {
                            narration.pause();
                          } else {
                            narration.play(steps);
                          }
                        },
                        icon: Icon(narration.playing ? Icons.pause : Icons.play_arrow),
                        label: Text(narration.playing ? '멈춤' : '재생'),
                      ),
                      TextButton(
                        onPressed: narration.index < steps.length - 1 ? () {
                          _voice?.stop();
                          narration.select(narration.index + 1, steps);
                        } : null,
                        child: const Text('다음 단계'),
                      ),
                    ],
                  ),
                  if (narration.error case final error?) Text(error, style: T.c13m),
                ],
              ),
      ),
    );
  }
}

class _CookingStepsCard extends StatelessWidget {
  const _CookingStepsCard({
    required this.steps,
    required this.empty,
    this.selectedIndex,
    this.cookingUnconfirmed = false,
    this.controls,
  });

  final List<RecipeGuideStep> steps;
  final bool empty;
  final int? selectedIndex;
  final bool cookingUnconfirmed;
  final Widget? controls;

  @override
  Widget build(BuildContext context) => CardBox(
        padding: const EdgeInsets.fromLTRB(20, 16, 20, 4),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Wrap(
              spacing: 8,
              crossAxisAlignment: WrapCrossAlignment.center,
              children: [
                Text('조리 순서', style: T.s(15, 22, w: FontWeight.w700)),
                if (cookingUnconfirmed) const Pill('조리 확인 전', kind: ChipKind.pend, height: 24, fontSize: 11),
              ],
            ),
            const SizedBox(height: 8),
            ?controls,
            if (empty)
              Padding(
                padding: const EdgeInsets.only(bottom: 14),
                child: Text('조리 순서는 아직 준비 중이에요', style: T.s(15, 22, c: C.mute)),
              ),
            for (final (index, step) in steps.indexed) _stepRow(index, step),
          ],
        ),
      );

  Widget _stepRow(int index, RecipeGuideStep step) {
    final selected = index == selectedIndex;
    final label = step.label;
    final tagged = label != null;
    return Semantics(
      selected: selectedIndex == null ? null : selected,
      child: Container(
        padding: const EdgeInsets.symmetric(vertical: 14),
        decoration: const BoxDecoration(border: Border(top: BorderSide(color: C.line))),
        child: Row(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Container(
              width: 28,
              height: 28,
              alignment: Alignment.center,
              decoration: BoxDecoration(
                color: selected ? C.ink : tagged ? _splitBg : C.subtle,
                shape: BoxShape.circle,
              ),
              child: Text(
                '${index + 1}',
                style: T.s(14, 18, w: FontWeight.w700, c: selected ? Colors.white : tagged ? _splitInk : C.ink),
              ),
            ),
            const SizedBox(width: 12),
            Expanded(
              child: Padding(
                padding: const EdgeInsets.only(top: 2),
                child: Text.rich(TextSpan(children: [
                  if (label != null) TextSpan(text: '$label · ', style: T.s(16, 24, w: FontWeight.w700, c: _splitInk)),
                  TextSpan(text: step.text, style: T.s(16, 24, c: C.ink2)),
                ])),
              ),
            ),
          ],
        ),
      ),
    );
  }
}

/// 필터 아이콘(가로 막대 두 줄과 조절 손잡이). 공용 아이콘 모음은 건드리지 않고 이 화면에만 둔다.
class _FilterIcon extends StatelessWidget {
  const _FilterIcon();
  @override
  Widget build(BuildContext context) => SvgPicture.string(
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="#111111" stroke-width="1.8" '
    'stroke-linecap="round"><path d="M4 8h8M16 8h4M4 16h3M11 16h9"/><circle cx="14" cy="8" r="2"/><circle cx="9" cy="16" r="2"/></svg>',
    width: 20,
    height: 20,
  );
}

/// 서버 메뉴 시트 본문: 상세를 받아 재료·분량, 확인할 제품 표시, 조리 순서 준비 중 안내를 보인다.
class LiveRecipe extends StatefulWidget {
  const LiveRecipe({super.key, required this.store, required this.menu});
  final LiveMenuStore store;
  final MoreMenu menu;
  @override
  State<LiveRecipe> createState() => _LiveRecipeState();
}

class _LiveRecipeState extends State<LiveRecipe> {
  late Future<void> _f = _load();

  Future<void> _load() {
    final f = widget.store.ensureDetail(widget.menu);
    f.ignore(); // 오류는 FutureBuilder가 보여 준다
    return f;
  }

  static String _need(String code) => switch (code) {
    'label_unconfirmed' => '제품마다 알레르기 재료가 다를 수 있어요. 아래 재료는 제품 표시를 확인해 주세요',
    'allergy_unknown' => '알레르기를 \'모름\'으로 둔 가족이 있어요. 재료를 꼭 확인해 주세요',
    'allergy_status_unknown' => '알레르기 정보를 아직 입력하지 않은 가족이 있어요. 재료를 꼭 확인해 주세요',
    _ => '확인이 필요한 재료가 있어요',
  };

  @override
  Widget build(BuildContext context) => FutureBuilder<void>(
    future: _f,
    builder: (context, snap) {
      if (snap.connectionState != ConnectionState.done) {
        return const Padding(
          padding: EdgeInsets.symmetric(vertical: 28),
          child: Center(child: SizedBox(width: 26, height: 26, child: CircularProgressIndicator(strokeWidth: 2.4))),
        );
      }
      if (snap.hasError) {
        return Padding(
          padding: const EdgeInsets.symmetric(vertical: 16),
          child: Column(
            children: [
              Text('재료를 불러오지 못했어요. 잠시 뒤 다시 시도해 주세요', textAlign: TextAlign.center, style: T.c13m),
              const SizedBox(height: 10),
              Btn('다시 불러오기', sec: true, height: 44, onTap: () => setState(() => _f = _load())),
            ],
          ),
        );
      }
      final x = widget.menu;
      final needs = widget.store.needsOf(x);
      final ings = x.ingredients.where((g) => !g.pantry).toList();
      final pantry = x.ingredients.where((g) => g.pantry).toList();
      return Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          if (needs.isNotEmpty)
            Container(
              margin: const EdgeInsets.only(top: 6),
              padding: const EdgeInsets.all(12),
              decoration: BoxDecoration(color: C.orangeBg, borderRadius: BorderRadius.circular(12)),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [for (final n in needs.toSet()) Text(_need(n), style: T.s(13, 19, c: C.orange))],
              ),
            ),
          Padding(
            padding: const EdgeInsets.only(top: 10, bottom: 4),
            child: Text('필요한 재료', style: T.s(14, 20, w: FontWeight.w700, c: C.body2)),
          ),
          for (final g in ings)
            Padding(
              padding: const EdgeInsets.symmetric(vertical: 4),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Row(
                    children: [
                      Expanded(child: Text(g.name, style: T.s(16, 22, c: C.body))),
                      if (g.amount != null) Text(g.amount!, style: T.s(14, 20, c: C.mute)),
                    ],
                  ),
                  if (g.check.isNotEmpty)
                    Text('제품 표시에서 ${g.check.join('·')} 확인', style: T.s(12, 17, c: C.orange)),
                ],
              ),
            ),
          if (pantry.isNotEmpty) ...[
            Padding(
              padding: const EdgeInsets.only(top: 10, bottom: 6),
              child: Text('양념', style: T.s(14, 20, w: FontWeight.w700, c: C.body2)),
            ),
            Wrap(
              spacing: 6,
              runSpacing: 6,
              children: [for (final g in pantry) MoreChip(g.check.isEmpty ? g.name : '${g.name} · ${g.check.join('·')} 확인', bg: C.beige, fg: C.mute)],
            ),
          ],
          Padding(
            padding: const EdgeInsets.only(top: 12, bottom: 4),
            child: Text('조리 순서', style: T.s(14, 20, w: FontWeight.w700, c: C.body2)),
          ),
          Text('조리 순서는 아직 준비 중이에요. 재료와 분량을 먼저 확인해 주세요', style: T.s(14, 20, c: C.mute)),
        ],
      );
    },
  );
}
