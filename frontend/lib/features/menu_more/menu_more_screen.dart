// '추천 메뉴 더 보기' 흐름(새 화면 디자인 v12 HTML): 메뉴 담기 → 검수·사이드 시트 → 레시피 바구니 → 재료 확인 준비 → 레시피.
// 시연 모드 전용이다. 가상 데이터로 화면만 보여 주며 저녁 계획 작업(A4~A9)에 응답하지 않는다.
import 'package:flutter/material.dart';
import 'package:flutter_svg/flutter_svg.dart';

import '../../core/art.dart';
import '../../core/theme.dart';
import '../../core/widgets.dart';
import 'menu_more_data.dart';

const _recBg = Color(0xFFFFE4E0);
const _splitBg = Color(0xFFF1EBFF);
const _splitInk = Color(0xFF6B3FD1);
const _soft = Color(0xFFFFF0EE);

/// 홈 '추천 메뉴 더 보기'로 여는 화면을 띄운다.
void openMenuMore(BuildContext context) => Navigator.of(context).push(MaterialPageRoute(builder: (_) => const MenuMoreScreen()));

class MenuMoreScreen extends StatefulWidget {
  const MenuMoreScreen({super.key, this.store});

  /// 테스트에서 상태를 넣을 때만 쓴다. 없으면 시연 데이터로 새로 만든다.
  final MenuMoreStore? store;

  @override
  State<MenuMoreScreen> createState() => _MenuMoreScreenState();
}

class _MenuMoreScreenState extends State<MenuMoreScreen> {
  late final MenuMoreStore s = widget.store ?? MenuMoreStore();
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
                const SubTop(
                  '오늘 저녁 메뉴 담기',
                  trailing: SizedBox(
                    width: 44,
                    child: Center(child: SourceBadge(SourceKind.mock, text: '시연')),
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
                        child: Text(
                          '${s.shown.length}개 메뉴${s.hiddenCount > 0 ? ' · 아이 몫 분리 판정 전 ${s.hiddenCount}개는 숨겼어요' : ''}',
                          style: T.c12m,
                        ),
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

  Widget _methodChips() => SingleChildScrollView(
    scrollDirection: Axis.horizontal,
    child: Row(
      children: [
        for (final v in <String?>[null, ...moreMethods[s.tab]!]) ...[
          _pill(v ?? '전체', s.method == v, () => s.toggleMethod(v)),
          const SizedBox(width: 8),
        ],
      ],
    ),
  );

  // 필터: 쇼핑 앱식 한 줄 칩. [필터 아이콘(전체 시트)] [조건 토글 칩] [묶음 칩 ∨(그 묶음만 시트)]
  // 적용 중이면 아래 줄에 '값 ×'와 오른쪽 '초기화'를 보인다.
  Widget _filterBar() {
    final groups = moreFilterGroups[s.tab]!;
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
                    for (final g in moreFilterGroups[s.tab]!.entries)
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
    final rec = shown.where((x) => x.isRecommended).toList();
    final cand = shown.where((x) => !x.isRecommended).toList();
    return [
      if (shown.isEmpty)
        Padding(
          padding: const EdgeInsets.only(top: 48),
          child: Text(s.searching ? '조건에 맞는 메뉴가 없어요' : '메뉴가 없어요', textAlign: TextAlign.center, style: T.c13m),
        ),
      if (rec.isNotEmpty) ...[_sectionHead('추천 메뉴', '전에 검수한 메뉴 중에서 골랐어요'), for (final x in rec) _card(x, true)],
      if (cand.isNotEmpty) ...[_sectionHead('후보 메뉴', '부모님이 레시피를 확인해야 담을 수 있어요'), for (final x in cand) _card(x, false)],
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
    final sub = rec ? x.why! : x.ingredients.where((i) => !i.pantry).take(3).map((i) => i.name).join(' · ');
    final r = s.reviews[x.id];
    final meta = x.status == 'done' && r != null ? '${r.when} 검수 · 내역 보기 ›' : null;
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
                            rec ? const MoreBadge('추천', _recBg, C.redDeep) : statusBadge(x.status),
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
    if (x.isMain) {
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
                            '✅ 검수 완료 · 부모 · ${r.when}',
                            style: T.s(14, 19, w: FontWeight.w700, c: C.goodText),
                          ),
                        ],
                      ),
                    ),
                  MoreRecipe(x),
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
    showAppSheet(
      context,
      builder: (ctx) => Column(
        mainAxisSize: MainAxisSize.min,
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Text(x.name, style: T.s(20, 29, w: FontWeight.w700, ls: -0.3)),
          Flexible(child: SingleChildScrollView(child: MoreRecipe(x))),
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
                  '검수 완료 · 담기',
                  fontSize: 16,
                  onTap: () {
                    Navigator.pop(ctx);
                    s.markReviewed(x);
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
                  '${items.length}개 메뉴로 다음 단계',
                  onTap: items.isEmpty
                      ? null
                      : () => Navigator.of(context).push(MaterialPageRoute(builder: (_) => MorePrepScreen(store: store))),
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

// ───────────────── 재료 확인 준비 ─────────────────

class MorePrepScreen extends StatelessWidget {
  const MorePrepScreen({super.key, required this.store});
  final MenuMoreStore store;

  @override
  Widget build(BuildContext context) {
    final items = store.basketItems;
    final seen = <String>{};
    final food = <String>[];
    final pantry = <String>[];
    for (final x in items) {
      for (final i in x.ingredients) {
        if (!seen.add(i.name)) continue;
        (i.pantry ? pantry : food).add(i.name);
      }
    }
    return Scaffold(
      backgroundColor: C.bg,
      body: SafeArea(
        child: Column(
          children: [
            const SubTop('재료 확인 준비'),
            Expanded(
              child: ListView(
                padding: const EdgeInsets.fromLTRB(20, 8, 20, 24),
                children: [
                  Text('담은 메뉴 ${items.length}개', style: T.c13m),
                  Padding(
                    padding: const EdgeInsets.only(top: 4, bottom: 16),
                    child: Text(items.map((x) => x.name).join(' · '), style: T.s(20, 29, w: FontWeight.w700)),
                  ),
                  if (food.isNotEmpty) _box('사진으로 확인할 재료', '묶음 전체에서 최대 6개', food.take(6).toList(), C.infoChipBg, C.infoChipInk),
                  if (food.length > 6) _box('있어요/없어요로 물어볼 재료', '사진 없이 한 탭으로 확인해요', food.skip(6).toList(), C.subtle, C.ink),
                  if (pantry.isNotEmpty) _box('양념 한 번에 확인', '기본 양념은 묶어서 한 번만 물어봐요', pantry, C.beige, C.mute),
                  Text('겹치는 재료는 한 번만 확인해요. 승인 전에 바구니 전체의 알레르기와 분량을 다시 검사해요.', style: T.c12m),
                  const SizedBox(height: 6),
                  const Align(alignment: Alignment.centerLeft, child: SourceBadge(SourceKind.mock)),
                ],
              ),
            ),
            Padding(
              padding: const EdgeInsets.fromLTRB(20, 8, 20, 16),
              child: Btn(
                '요리 시작하기',
                onTap: () => Navigator.of(context).push(MaterialPageRoute(builder: (_) => MoreCookScreen(store: store))),
              ),
            ),
          ],
        ),
      ),
    );
  }

  Widget _box(String title, String sub, List<String> names, Color bg, Color fg) => Container(
    margin: const EdgeInsets.only(bottom: 12),
    padding: const EdgeInsets.all(20),
    decoration: BoxDecoration(color: Colors.white, borderRadius: BorderRadius.circular(16)),
    child: Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Text(title, style: T.s(17, 25.5, w: FontWeight.w700)),
        Text(sub, style: T.c12m),
        const SizedBox(height: 10),
        Wrap(
          spacing: 6,
          runSpacing: 6,
          children: [for (final n in names) MoreChip(n, bg: bg, fg: fg, height: 30)],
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
  const MoreCookScreen({super.key, required this.store});
  final MenuMoreStore store;
  @override
  State<MoreCookScreen> createState() => _MoreCookScreenState();
}

class _MoreCookScreenState extends State<MoreCookScreen> {
  int i = 0;

  void _go(int next) {
    final n = widget.store.basket.length;
    if (next >= 0 && next < n) setState(() => i = next);
  }

  @override
  Widget build(BuildContext context) {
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
                        onTap: () => setState(() => i = k),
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
                              Text('${x.isMain ? '메인' : '사이드'} · ${x.method} · ${i + 1}/${items.length}', style: T.c12m),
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
                          Text('재료', style: T.s(15, 22, w: FontWeight.w700)),
                          const SizedBox(height: 8),
                          Wrap(spacing: 6, runSpacing: 6, children: [for (final g in ings) MoreChip(g.name)]),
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
                    CardBox(
                      padding: const EdgeInsets.fromLTRB(20, 16, 20, 4),
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          Text('조리 순서', style: T.s(15, 22, w: FontWeight.w700)),
                          const SizedBox(height: 8),
                          for (final (k, (step, kid)) in x.cookSteps.indexed)
                            Container(
                              padding: const EdgeInsets.symmetric(vertical: 14),
                              decoration: const BoxDecoration(
                                border: Border(top: BorderSide(color: C.line)),
                              ),
                              child: Row(
                                crossAxisAlignment: CrossAxisAlignment.start,
                                children: [
                                  Container(
                                    width: 28,
                                    height: 28,
                                    alignment: Alignment.center,
                                    decoration: BoxDecoration(color: kid ? _splitBg : C.subtle, shape: BoxShape.circle),
                                    child: Text(
                                      '${k + 1}',
                                      style: T.s(14, 18, w: FontWeight.w700, c: kid ? _splitInk : C.ink),
                                    ),
                                  ),
                                  const SizedBox(width: 12),
                                  Expanded(
                                    child: Padding(
                                      padding: const EdgeInsets.only(top: 2),
                                      child: Text.rich(
                                        TextSpan(
                                          children: [
                                            if (kid)
                                              TextSpan(
                                                text: '아이 몫 · ',
                                                style: T.s(16, 24, w: FontWeight.w700, c: _splitInk),
                                              ),
                                            TextSpan(
                                              text: step,
                                              style: T.s(16, 24, c: C.ink2),
                                            ),
                                          ],
                                        ),
                                      ),
                                    ),
                                  ),
                                ],
                              ),
                            ),
                        ],
                      ),
                    ),
                    const SizedBox(height: 12),
                    const Align(alignment: Alignment.centerLeft, child: SourceBadge(SourceKind.mock)),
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
                    setState(() => i++);
                    return;
                  }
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
