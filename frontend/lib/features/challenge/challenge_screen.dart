import 'dart:io';
import 'dart:ui' as ui;

import 'package:flutter/material.dart';
import 'package:flutter/rendering.dart';
import 'package:gal/gal.dart';

import '../../app/app_model.dart';
import '../../core/art.dart';
import '../../core/theme.dart';
import '../../core/widgets.dart';
import '../../data/meal_record_models.dart';
import '../dinner/photo_picker.dart';
import '../jobs/job_runner.dart';
import '../today/today_screen.dart' show StampRow;
import 'challenge_share_button.dart';
import 'challenge_store.dart';
import 'veggies.dart';

const _goodBgL = Color(0xFFE6F6EE);

/// HTML 도전 달력. 가구 공통 채소 1개를 2주(14일) 관리하고 맛봄은 아이별로 기록한다(#125 도전 정책, #213).
class ChallengeScreen extends StatelessWidget {
  const ChallengeScreen({super.key});

  @override
  Widget build(BuildContext context) {
    final m = AppScope.of(context);
    final c = m.challenge;
    final views = m.mealViews;
    return ListenableBuilder(
      listenable: views == null ? c : Listenable.merge([c, views]),
      builder: (context, _) {
        final kids = m.kids;
        final kidId = c.kidId ?? (kids.isEmpty ? null : kids.first.id);
        return Column(children: [
          Padding(
            padding: const EdgeInsets.fromLTRB(16, 4, 16, 8),
            child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
              SizedBox(
                height: 42,
                child: Row(children: [
                  Text('도전 달력', style: T.s(20, 26, w: FontWeight.w700, ls: -0.3)),
                  const SizedBox(width: 8),
                  SourceBadge(m.isDemo ? SourceKind.mock : SourceKind.live),
                ]),
              ),
              const SizedBox(height: 6),
              SingleChildScrollView(
                scrollDirection: Axis.horizontal,
                child: Row(children: [
                  for (final k in kids) ...[
                    _kidChip('${k.name}${k.ageText == null ? '' : ' · ${k.ageText}'}', k.id == kidId, () => c.selectKid(k.id)),
                    const SizedBox(width: 8),
                  ],
                  _kidChip('+ 아이', false, () => m.setTab(4), dashed: true),
                ]),
              ),
            ]),
          ),
          Expanded(child: _body(c, kidId)),
        ]);
      },
    );
  }

  Widget _body(ChallengeStore c, String? kidId) {
    if (c.live && !c.isParent) {
      // 도전 설정 조회·저장은 부모만 할 수 있다(서버 403)
      return ListView(padding: const EdgeInsets.fromLTRB(16, 4, 16, 24), children: const [
        NoticeCard(title: '도전 채소는 부모가 정해요', body: '부모가 고른 채소로 저녁 메뉴를 추천하고, 맛봄은 아이마다 따로 기록해요.'),
      ]);
    }
    if (c.live && !c.loaded) {
      return ListView(padding: const EdgeInsets.fromLTRB(16, 4, 16, 24), children: [
        if (c.error == null)
          const Padding(padding: EdgeInsets.only(top: 40), child: Center(child: CircularProgressIndicator()))
        else
          NoticeCard(title: '도전 설정을 불러오지 못했어요', body: c.error!.userMessage, action: '다시 시도', onAction: c.load),
      ]);
    }
    return c.active ? _Active(store: c, kidId: kidId) : _FirstEntry(store: c);
  }

  Widget _kidChip(String t, bool on, VoidCallback f, {bool dashed = false}) => Tap(
        label: t,
        onTap: f,
        child: Container(
          height: 34,
          padding: const EdgeInsets.symmetric(horizontal: 14),
          alignment: Alignment.center,
          decoration: BoxDecoration(
            color: on ? C.ink : (dashed ? Colors.transparent : Colors.white),
            borderRadius: BorderRadius.circular(999),
            border: Border.all(color: on ? C.ink : C.border),
          ),
          child: Text(t, style: T.s(13, 18, w: on ? FontWeight.w600 : FontWeight.w500, c: on ? Colors.white : C.sub)),
        ),
      );
}

// ───────────── 첫 진입: 채소 고르기 ─────────────

/// '도전할 채소 고르기' 버튼(첫 실행 코치마크가 이 버튼을 비춰 직접 누르게 한다)
final challengePickButtonKey = GlobalKey(debugLabel: 'challenge-pick-button');

/// '○○로 2주 도전 시작하기' 버튼(채소를 고르면 코치마크가 이 버튼을 비춘다)
final challengeStartButtonKey = GlobalKey(debugLabel: 'challenge-start-button');

class _FirstEntry extends StatefulWidget {
  const _FirstEntry({required this.store});
  final ChallengeStore store;
  @override
  State<_FirstEntry> createState() => _FirstEntryState();
}

class _FirstEntryState extends State<_FirstEntry> {
  final _listKey = GlobalKey();
  final _q = TextEditingController();

  @override
  void dispose() {
    _q.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final m = AppScope.of(context);
    final c = widget.store;
    final live = c.live;
    final allergyUnknown = !m.isDemo && m.session.profile != null && !m.session.profile!.allergyKnown;
    final q = c.query.replaceAll(RegExp(r'\s+'), '').toLowerCase();
    final hidden = c.hiddenByAllergy;
    final List<Veg> matches;
    if (live) {
      // 서버가 가족 알레르기·제외 재료를 뺀 채소만, 이름 검색 결과로 준다(#233)
      matches = c.liveVeggies;
    } else {
      final all = [for (final id in vegOrder) if (!hidden.contains(id)) veggies[id]!];
      matches = q.isEmpty
          ? all
          : all.where((v) => (v.name + v.shortDesc + v.detail).replaceAll(' ', '').toLowerCase().contains(q)).toList();
    }
    final hiddenHit = live ? c.hiddenNames.isNotEmpty : q.isNotEmpty && hidden.any((id) => veggies[id]!.name.contains(q));
    final shown = live || c.showAll ? matches : matches.take(6).toList();
    final sel = c.draft.isEmpty ? null : vegOf(c, c.draft.first);
    final blocked = live ? _blockedNotice(c.optionsStatus) : null;
    // 가족 알레르기 채소가 든 조합은 추천하지 않는다(실연동은 서버가 안전하다고 준 채소로만 된 조합만)
    final safeNames = {for (final o in c.options) o.vegetable};
    final shownCombos = [
      for (final cb in combos)
        if (live ? cb.vegIds.every((id) => safeNames.contains(c.serverNameOf(id))) : !cb.vegIds.any(hidden.contains)) cb
    ];

    return Stack(children: [
      ListView(padding: const EdgeInsets.fromLTRB(16, 4, 16, 140), children: [
        if (c.picking) ...[
          NoticeCard(
            title: '다른 채소를 골라 주세요',
            body: c.challengeStatus == 'current_invalid'
                ? '지금 채소는 가족 조건이 바뀌어 저녁 메뉴에 넣기 어려워요. 새로 고른 채소로 오늘부터 2주 도전을 다시 시작해요. 지금까지의 기록은 그대로 남아요.'
                : '오늘 시작한 도전이라 채소를 바꿀 수 있어요. 새로 고른 채소로 오늘부터 2주 도전을 시작해요.',
            secondary: '지금 채소 그대로 두기',
            onSecondary: c.cancelRepick,
          ),
          const SizedBox(height: 12),
        ],
        Container(
          padding: const EdgeInsets.fromLTRB(20, 24, 20, 24),
          decoration: BoxDecoration(color: Colors.white, borderRadius: BorderRadius.circular(20)),
          child: Column(children: [
            Container(
              width: 62,
              height: 62,
              decoration: const BoxDecoration(color: _goodBgL, shape: BoxShape.circle),
              child: const Center(
                child: SvgArt(
                  '<circle cx="18" cy="20" r="9.5" stroke="#1E875A" stroke-width="1.8" fill="#FFFFFF"/><path d="M18 11V7" stroke="#1E875A" stroke-width="1.8" stroke-linecap="round"/><path d="M18 11c0-3 2.5-4.5 5-4.5 0 2.8-1.8 4.5-5 4.5Z" fill="#1E875A" fill-opacity="0.22" stroke="#1E875A" stroke-width="1.5" stroke-linejoin="round"/><path d="M18 12c0-2.4-2-3.8-4.2-3.8 0 2.2 1.4 3.8 4.2 3.8Z" fill="#1E875A" fill-opacity="0.22" stroke="#1E875A" stroke-width="1.5" stroke-linejoin="round"/>',
                  size: 30,
                  viewBox: '0 0 36 36',
                ),
              ),
            ),
            const SizedBox(height: 14),
            Text('가족이 함께 도전할 채소를 골라요', textAlign: TextAlign.center, style: T.s(19, 26, w: FontWeight.w700, ls: -0.3)),
            const SizedBox(height: 6),
            Text('고른 채소 1개를 2주 동안 저녁 메뉴에 자연스럽게 넣어 드려요. 맛봄은 아이마다 따로 기록해요.',
                textAlign: TextAlign.center, style: T.s(13, 19.5, c: C.sub)),
            const SizedBox(height: 16),
            KeyedSubtree(
              key: challengePickButtonKey,
              child: Btn('도전할 채소 고르기',
                  height: 48,
                  fontSize: 14.5,
                  radius: 999,
                  onTap: () => Scrollable.ensureVisible(_listKey.currentContext!, duration: const Duration(milliseconds: 300))),
            ),
            const SizedBox(height: 4),
            if (!c.picking)
              TextButton(
                onPressed: () {
                  // 첫 사용 '나중에': 저장하지 않고(no_current 유지) 도전 없이 저녁을 추천한다(#213)
                  showToast('도전 없이 저녁을 추천해요. 언제든 여기서 고를 수 있어요');
                  m.setTab(0);
                },
                child: Text('나중에 고를게요', style: T.s(13, 18, w: FontWeight.w600, c: C.sub).copyWith(decoration: TextDecoration.underline)),
              ),
          ]),
        ),
        if (blocked != null) ...[
          const SizedBox(height: 12),
          NoticeCard(title: blocked.$1, body: blocked.$2, tone: ChipKind.warn),
        ] else if (allergyUnknown) ...[
          const SizedBox(height: 12),
          const NoticeCard(title: '알레르기를 확인하면 도전 채소를 고를 수 있어요', body: '가족 중 알레르기가 "모름"인 사람이 있어요. 내 가족에서 확인해 주세요.', tone: ChipKind.warn),
        ],
        if (shownCombos.isNotEmpty) ...[
        const SizedBox(height: 16),
        Text('추천 야채 조합', style: T.s(15, 21, w: FontWeight.w700)),
        const SizedBox(height: 10),
        SizedBox(
          height: 112,
          child: ListView.separated(
            scrollDirection: Axis.horizontal,
            itemCount: shownCombos.length,
            separatorBuilder: (_, _) => const SizedBox(width: 10),
            itemBuilder: (_, i) {
              final cb = shownCombos[i];
              return Container(
                width: 212,
                padding: const EdgeInsets.all(16),
                decoration: BoxDecoration(
                  color: Color(cb.bg),
                  borderRadius: BorderRadius.circular(18),
                  border: Border.all(color: Color(cb.border)),
                ),
                child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                  Container(
                    padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 2),
                    decoration: BoxDecoration(color: Colors.white.withValues(alpha: .75), borderRadius: BorderRadius.circular(999)),
                    child: Text(cb.tag, style: T.s(10.5, 15, w: FontWeight.w700, c: Color(cb.badge), ls: 0)),
                  ),
                  const SizedBox(height: 10),
                  Text(cb.title, style: T.s(15, 20, w: FontWeight.w700)),
                  const SizedBox(height: 6),
                  Text(cb.items, style: T.s(12.5, 17, w: FontWeight.w500, c: Color(cb.sub))),
                ]),
              );
            },
          ),
        ),
        ],
        const SizedBox(height: 16),
        Row(key: _listKey, crossAxisAlignment: CrossAxisAlignment.end, children: [
          Text('아이 식단 권장 채소', style: T.s(15, 21, w: FontWeight.w700)),
          const Spacer(),
          Text('눌러서 성분·요리 보기', style: T.s(11.5, 16, c: C.sub)),
        ]),
        const SizedBox(height: 10),
        TextField(
          controller: _q,
          onChanged: c.setQuery,
          textInputAction: TextInputAction.search,
          style: T.s(14, 20),
          decoration: InputDecoration(
            hintText: live ? '채소 이름으로 찾아보세요 (예: 당근)' : '채소 이름이나 효능으로 찾아보세요 (예: 당근, 면역)',
            hintStyle: T.s(14, 20, c: const Color(0xFF9CA3AF)),
            prefixIcon: const Padding(padding: EdgeInsets.all(12), child: Ic('search', size: 18, color: Color(0xFF9CA3AF), stroke: 2)),
            suffixIcon: c.query.isEmpty
                ? null
                : IconButton(
                    tooltip: '검색어 지우기',
                    onPressed: () {
                      _q.clear();
                      c.setQuery('');
                    },
                    icon: const Ic('close', size: 16, color: C.mute)),
            filled: true,
            fillColor: Colors.white,
            contentPadding: const EdgeInsets.symmetric(vertical: 12),
            enabledBorder: OutlineInputBorder(borderRadius: BorderRadius.circular(14), borderSide: const BorderSide(color: Color(0xFFEEF0F3))),
            focusedBorder: OutlineInputBorder(borderRadius: BorderRadius.circular(14), borderSide: const BorderSide(color: Color(0xFFFF473D))),
          ),
        ),
        const SizedBox(height: 10),
        if (live && c.loading) ...[const LinearProgressIndicator(minHeight: 2), const SizedBox(height: 10)],
        if (live && c.error != null) ...[
          NoticeCard(title: '채소 목록을 불러오지 못했어요', body: c.error!.userMessage, action: '다시 시도', onAction: c.load),
          const SizedBox(height: 10),
        ],
        if (hiddenHit) ...[
          NoticeCard(
              title: '가족 알레르기에 해당해요',
              body: live
                  ? '${c.hiddenNames.join('·')}${josaEulReul(c.hiddenNames.last)} 가족 알레르기·제외 재료라 목록에서 뺐어요.'
                  : '등록된 가족 알레르기 재료라 목록에서 뺐어요.'),
          const SizedBox(height: 10),
        ],
        if (matches.isEmpty && !hiddenHit && blocked == null && !(live && (c.loading || c.error != null)))
          CardBox(
            child: Column(children: [
              Text(c.query.trim().isEmpty ? '지금 고를 수 있는 채소가 없어요' : "'${c.query.trim()}'에 맞는 채소가 없어요",
                  style: T.s(14, 20, w: FontWeight.w600)),
              const SizedBox(height: 4),
              Text(live ? '다른 채소 이름으로 찾아보세요' : '다른 이름이나 효능(면역, 눈, 뼈 등)으로 찾아보세요', style: T.s(12.5, 18, c: C.sub)),
              const SizedBox(height: 12),
              Btn('목록에 없는 채소 추가 요청',
                  sec: true,
                  height: 44,
                  fontSize: 14,
                  radius: 14,
                  onTap: live
                      ? () => _requestVegetableSheet(context, c, c.query.trim())
                      : () => showToast('요청을 접수하면 검수 대기로 두고, 확인 후 추가돼요(#213)')),
            ]),
          ),
        for (final v in shown) ...[_vegItem(context, v), const SizedBox(height: 10)],
        if (live && c.nextOffset != null)
          Tap(
            label: '더보기',
            onTap: c.loadingMore ? null : () => c.load(more: true),
            child: Container(
              height: 44,
              alignment: Alignment.center,
              decoration: BoxDecoration(color: Colors.white, borderRadius: BorderRadius.circular(14)),
              child: Text(c.loadingMore ? '불러오는 중…' : '더보기', style: T.s(13.5, 19, w: FontWeight.w600)),
            ),
          ),
        // 목록에 없는 채소로 접수한 검수 요청(#213). 검수 대기는 아직 고를 수 없고, 목록에 추가되면 위 목록에서 고른다.
        if (live && c.requests.isNotEmpty) ...[
          const SizedBox(height: 16),
          Text('요청한 채소', style: T.s(15, 21, w: FontWeight.w700)),
          const SizedBox(height: 8),
          for (final r in c.requests)
            Container(
              padding: const EdgeInsets.symmetric(vertical: 10),
              decoration: const BoxDecoration(border: Border(bottom: BorderSide(color: C.line))),
              child: Row(children: [
                Expanded(child: Text(r.vegetable, style: T.s(14, 20, w: FontWeight.w600))),
                Pill(r.statusText, kind: r.status == 'linked' ? ChipKind.good : ChipKind.plain, height: 26, fontSize: 12),
              ]),
            ),
        ],
        if (!live && matches.length > 6)
          Tap(
            label: c.showAll ? '접기' : '더보기',
            onTap: c.toggleShowAll,
            child: Container(
              height: 44,
              alignment: Alignment.center,
              decoration: BoxDecoration(color: Colors.white, borderRadius: BorderRadius.circular(14)),
              child: Text(c.showAll ? '접기' : '더보기 (${matches.length - 6}개)', style: T.s(13.5, 19, w: FontWeight.w600)),
            ),
          ),
      ]),
      Positioned(
        left: 0,
        right: 0,
        bottom: 0,
        child: Container(
          padding: const EdgeInsets.fromLTRB(16, 24, 16, 12),
          decoration: const BoxDecoration(gradient: LinearGradient(begin: Alignment.bottomCenter, end: Alignment.topCenter, colors: [C.bg, C.bg, Color(0x00FCFAF8)])),
          child: Btn(
            key: challengeStartButtonKey,
            sel == null ? '도전할 채소를 골라주세요' : '${sel.name}${josaRo(sel.name)} 2주 도전 시작하기',
            height: 54,
            fontSize: 15.5,
            busy: c.saving,
            onTap: sel == null || !sel.selectable || allergyUnknown || blocked != null || c.saving
                ? null
                : () async {
                    if (live) {
                      // 서버가 최신 가족 조건으로 다시 확인한 뒤 저장한다. 시작일은 서버의 KST 오늘이다.
                      final msg = await c.save(c.serverNameOf(sel.id));
                      showToast(msg ?? '${sel.name} 2주 도전을 시작했어요');
                      return;
                    }
                    c.start();
                    showToast('${sel.name} 2주 도전을 시작했어요 (시연)');
                  },
          ),
        ),
      ),
    ]);
  }

  Widget _vegItem(BuildContext context, Veg v) {
    final c = widget.store;
    final on = c.draft.contains(v.id);
    return Container(
      padding: const EdgeInsets.all(14),
      decoration: BoxDecoration(color: Colors.white, borderRadius: BorderRadius.circular(18)),
      child: Row(children: [
        Expanded(
          child: Tap(
            label: '${v.name} 자세히',
            onTap: () => showVegDetail(context, c, v.id),
            child: Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
              Opacity(
                opacity: v.selectable ? 1 : .55,
                child: Container(
                  width: 48,
                  height: 48,
                  decoration: BoxDecoration(color: Color(v.bg), borderRadius: BorderRadius.circular(14)),
                  child: Center(child: SvgArt(v.svg)),
                ),
              ),
              const SizedBox(width: 12),
              Expanded(
                child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                  Wrap(spacing: 6, crossAxisAlignment: WrapCrossAlignment.center, children: [
                    Text(v.name, style: T.s(15.5, 20, w: FontWeight.w700, c: v.selectable ? C.ink : C.disabled)),
                    if (v.source.isNotEmpty) _tag(v.source, C.subtle, const Color(0xFF6B7280)),
                    if (!v.selectable) _tag(reasonText(v.reason), C.orangeBg, C.orange),
                  ]),
                  if (v.hasContent) ...[
                    const SizedBox(height: 4),
                    Text(v.shortDesc, style: T.s(12.5, 17.5, c: v.selectable ? C.body2 : C.disabled)),
                  ],
                ]),
              ),
            ]),
          ),
        ),
        const SizedBox(width: 10),
        if (!v.selectable)
          _tag(reasonShort(v.reason), C.subtle, C.mute, h: 32)
        else
          Tap(
            label: on ? '선택됨' : '선택',
            onTap: () => on ? c.toggleDraft(v.id) : c.pick(v.id),
            child: Container(
              height: 32,
              padding: const EdgeInsets.symmetric(horizontal: 12),
              alignment: Alignment.center,
              decoration: BoxDecoration(
                color: on ? _goodBgL : C.subtle,
                borderRadius: BorderRadius.circular(999),
                border: on ? Border.all(color: C.good.withValues(alpha: .25)) : null,
              ),
              child: Text(on ? '✓ 선택됨' : '+ 선택', style: T.s(12, 16, w: FontWeight.w600, c: on ? C.good : C.ink)),
            ),
          ),
      ]),
    );
  }
}

/// 화면에 보이는 채소(실연동이면 서버의 선택 가능 여부를 반영한 값)
Veg vegOf(ChallengeStore c, String id) {
  if (c.live) {
    for (final v in c.liveVeggies) {
      if (v.id == id) return v;
    }
  }
  return vegFor(id);
}

/// 목록 자체를 보여 줄 수 없는 서버 상태(options.status) → (제목, 안내). 보여 줄 수 있으면 null.
(String, String)? _blockedNotice(String? status) => switch (status) {
      'allergy_unconfirmed' => ('알레르기를 확인하면 도전 채소를 고를 수 있어요', '가족 중 알레르기가 "모름"인 사람이 있어요. 내 가족에서 확인해 주세요.'),
      'allergy_unresolved' => ('가족 알레르기·제외 재료를 다시 확인해 주세요', '확인하지 못한 재료 이름이 있어 채소 목록을 보여 드리지 않아요. 내 가족에서 확인해 주세요.'),
      'conditions_invalid' => ('가족 정보를 확인해 주세요', '가족 조건을 읽지 못해 채소 목록을 보여 드리지 않아요. 내 가족에서 확인해 주세요.'),
      'no_child' => ('아이를 등록하면 도전 채소를 고를 수 있어요', '도전 채소는 아이의 한 입 도전을 위한 기능이에요. 내 가족에서 아이를 추가해 주세요.'),
      _ => null,
    };

Widget _tag(String t, Color bg, Color fg, {double h = 18}) => Container(
      height: h,
      padding: EdgeInsets.symmetric(horizontal: h > 20 ? 10 : 6),
      decoration: BoxDecoration(color: bg, borderRadius: BorderRadius.circular(h > 20 ? 999 : 4)),
      child: Center(widthFactor: 1, child: Text(t, style: T.s(h > 20 ? 11.5 : 10, 14, w: FontWeight.w600, c: fg, ls: 0))),
    );

/// 채소 상세 시트(HTML sheet-detail)
void showVegDetail(BuildContext context, ChallengeStore c, String id) {
  final v = vegOf(c, id);
  // 실연동에서는 서버가 안전하다고 준 채소로만 이동한다(가족 알레르기 채소를 권하지 않게)
  final pairs = [
    for (final p in v.pairs)
      if (veggies.containsKey(p) && (!c.live || c.liveVeggies.any((x) => x.id == p))) p
  ];
  showAppSheet(context, builder: (ctx) {
    final on = c.draft.contains(id) || c.vegId == id;
    return Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.stretch, children: [
      Flexible(
        child: SingleChildScrollView(
          child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
              Container(
                  width: 54, height: 54, decoration: BoxDecoration(color: Color(v.bg), borderRadius: BorderRadius.circular(18)), child: Center(child: SvgArt(v.svg))),
              const SizedBox(width: 14),
              Expanded(
                child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                  Wrap(spacing: 6, crossAxisAlignment: WrapCrossAlignment.center, children: [
                    Text(v.name, style: T.s(19, 25, w: FontWeight.w700)),
                    if (v.source.isNotEmpty) _tag('출처 ${v.source}', C.subtle, const Color(0xFF6B7280)),
                    if (!v.selectable) _tag(reasonText(v.reason), C.orangeBg, C.orange),
                  ]),
                  const SizedBox(height: 4),
                  Text(v.hasContent ? v.shortDesc : '이 채소의 영양·요리 설명 자료는 아직 준비 중이에요.', style: T.s(13, 18.5, c: C.body2)),
                ]),
              ),
            ]),
            if (v.hasContent) ...[
            const SizedBox(height: 20),
            Text('주요 영양 성분', style: T.s(12.5, 18, w: FontWeight.w700, c: C.sub)),
            const SizedBox(height: 8),
            Wrap(spacing: 6, runSpacing: 6, children: [for (final n in v.nutrients) Pill(n, height: 28, fontSize: 12.5)]),
            const SizedBox(height: 20),
            Container(
              padding: const EdgeInsets.all(16),
              decoration: BoxDecoration(color: _goodBgL.withValues(alpha: .75), borderRadius: BorderRadius.circular(16)),
              child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                Text('아이에게 어디에 좋을까요? · ${v.source} 자료', style: T.s(12.5, 18, w: FontWeight.w700, c: C.good)),
                const SizedBox(height: 4),
                Text(v.detail, style: T.s(13.5, 20)),
              ]),
            ),
            ],
            if (pairs.isNotEmpty) ...[
            const SizedBox(height: 20),
            Text('어울리는 채소 조합', style: T.s(12.5, 18, w: FontWeight.w700, c: C.sub)),
            const SizedBox(height: 8),
            Wrap(spacing: 8, children: [
              for (final pid in pairs)
                Tap(
                  label: veggies[pid]!.name,
                  onTap: () {
                    Navigator.pop(ctx);
                    showVegDetail(context, c, pid);
                  },
                  child: Container(
                    height: 34,
                    padding: const EdgeInsets.symmetric(horizontal: 14),
                    decoration: BoxDecoration(borderRadius: BorderRadius.circular(999), border: Border.all(color: C.border)),
                    child: Row(mainAxisSize: MainAxisSize.min, children: [
                      Text('${veggies[pid]!.emoji} ${veggies[pid]!.name}', style: T.s(13, 18, w: FontWeight.w500)),
                      Text('  →', style: T.s(11, 14, c: C.sub)),
                    ]),
                  ),
                ),
            ]),
            ],
            if (v.dishes.isNotEmpty) ...[
            const SizedBox(height: 20),
            Text('이 채소로 만드는 저녁', style: T.s(12.5, 18, w: FontWeight.w700, c: C.sub)),
            const SizedBox(height: 8),
            for (final d in v.dishes) ...[_dishCard(d), const SizedBox(height: 10)],
            ],
          ]),
        ),
      ),
      const SizedBox(height: 12),
      Row(children: [
        Expanded(flex: 1, child: Btn('닫기', sec: true, height: 50, fontSize: 15, onTap: () => Navigator.pop(ctx))),
        const SizedBox(width: 10),
        Expanded(
          flex: 2,
          child: Btn(
            !v.selectable
                ? (v.reason == 'menu_pending' || v.reason == 'allergy_unreviewed'
                    ? '${reasonText(v.reason)}이라 고를 수 없어요'
                    : v.reason == 'current'
                        ? '지금 도전 중인 채소예요'
                        : '지금은 고를 수 없어요')
                : c.active
                    ? '지금 도전 중인 채소예요'
                    : on
                        ? '선택 해제'
                        : '도전 채소로 고르기',
            height: 50,
            fontSize: 15,
            onTap: !v.selectable || c.active
                ? null
                : () {
                    on ? c.toggleDraft(id) : c.pick(id);
                    Navigator.pop(ctx);
                  },
          ),
        ),
      ]),
    ]);
  });
}

Widget _dishCard(VegDish d) => Container(
      width: double.infinity,
      padding: const EdgeInsets.all(14),
      decoration: BoxDecoration(color: C.subtle.withValues(alpha: .8), borderRadius: BorderRadius.circular(16), border: Border.all(color: C.line)),
      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        Text(d.title, style: T.s(14.5, 20, w: FontWeight.w700)),
        const SizedBox(height: 4),
        Text(d.benefit, style: T.s(12.5, 18, c: C.body2)),
        const SizedBox(height: 8),
        Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
          _tag('아이 몫 팁', C.goodBg, C.good),
          const SizedBox(width: 6),
          Expanded(child: Text(d.kidTip, style: T.s(12.5, 18, c: C.sub))),
        ]),
      ]),
    );

// ───────────── 진행 중: 도장판 · 오늘 한 탭 · 접시 달력 ─────────────

class _Active extends StatefulWidget {
  const _Active({required this.store, required this.kidId});
  final ChallengeStore store;
  final String? kidId;

  @override
  State<_Active> createState() => _ActiveState();
}

class _ActiveState extends State<_Active> {
  final _calendarImageKey = GlobalKey();
  final _photoUrls = <String, Future<String>>{};
  (String, String)? _photoMonth;
  // 아이·월이 바뀌어 사진 캐시를 비울 때마다 올린다. 저장 중 다른 아이·월로 갔다가 돌아와도
  // 이전 사진 준비 결과로 저장하지 않게 한다(#429 리뷰).
  var _photoGeneration = 0;
  bool _savingCalendar = false;

  Future<String> _photoUrl(String imageId) => _photoUrls.putIfAbsent(
        imageId,
        () => widget.store.api!.imageUrl(widget.store.hid!, imageId)..ignore(),
      );

  bool _isViewing(String kidId, String month) =>
      widget.kidId == kidId && monthKey(widget.store.viewYear, widget.store.viewMonth) == month;

  Future<bool> _loadPhoto(ImageProvider image) async {
    if (!mounted) return false;
    var loaded = true;
    await precacheImage(image, context, onError: (_, _) => loaded = false);
    return loaded;
  }

  Future<bool> _loadRemotePhoto(String imageId) async {
    try {
      final url = await _photoUrl(imageId);
      return await _loadPhoto(NetworkImage(url));
    } on Exception {
      return false;
    }
  }

  Future<void> _saveCalendar(String kidId, String month) async {
    if (_savingCalendar) return;
    final c = widget.store;
    final views = c.live ? AppScope.of(context).mealViews : null;
    final records = views?.freshPlate(kidId, month);
    if (views != null && records == null) return;
    final generation = _photoGeneration;
    bool viewChanged() =>
        !_isViewing(kidId, month) || records != views?.freshPlate(kidId, month) || generation != _photoGeneration;
    setState(() => _savingCalendar = true);
    try {
      final photos = await Future.wait([
        if (records != null)
          for (final day in records.days)
            if (day.imageId case final id?) _loadRemotePhoto(id),
        if (views == null)
          for (var day = 1; day <= DateTime(c.viewYear, c.viewMonth + 1, 0).day; day++)
            if (c.recordOf(kidId, '$month-${day.toString().padLeft(2, '0')}').filePath case final path?)
              _loadPhoto(FileImage(File(path))),
      ]).timeout(const Duration(seconds: 12), onTimeout: () => [false]);
      await WidgetsBinding.instance.endOfFrame;
      if (!mounted) return;
      if (viewChanged()) {
        showToast('보는 달력이 바뀌었어요. 다시 저장해 주세요');
        return;
      }
      if (photos.contains(false)) {
        _photoUrls.clear();
        showToast('접시 사진을 모두 불러오지 못했어요. 다시 저장해 주세요');
        return;
      }
      final boundary = _calendarImageKey.currentContext?.findRenderObject();
      if (boundary is! RenderRepaintBoundary || !boundary.hasSize) {
        showToast('접시 달력을 준비하지 못했어요. 다시 시도해 주세요');
        return;
      }
      final image = await boundary.toImage(pixelRatio: 3);
      try {
        final png = await image.toByteData(format: ui.ImageByteFormat.png);
        if (png == null) throw StateError('Calendar PNG encoding failed');
        if (!mounted) return;
        if (viewChanged()) {
          showToast('보는 달력이 바뀌었어요. 다시 저장해 주세요');
          return;
        }
        await Gal.putImageBytes(
          png.buffer.asUint8List(png.offsetInBytes, png.lengthInBytes),
          name: 'oneeat-plate-calendar-$month-${DateTime.now().millisecondsSinceEpoch}',
        );
      } finally {
        image.dispose();
      }
      if (mounted) showToast('접시 달력을 사진 앱에 저장했어요');
    } on GalException catch (error) {
      if (!mounted) return;
      showToast(switch (error.type) {
        GalExceptionType.permissionDenied => '사진 저장을 허용한 뒤 다시 시도해 주세요',
        GalExceptionType.notEnoughSpace => '휴대폰에 저장 공간이 부족해요',
        _ => '접시 달력을 저장하지 못했어요. 다시 시도해 주세요',
      });
    } catch (_) {
      if (mounted) showToast('접시 달력을 저장하지 못했어요. 다시 시도해 주세요');
    } finally {
      if (mounted) setState(() => _savingCalendar = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final m = AppScope.of(context);
    final c = widget.store;
    final v = vegFor(c.vegId!);
    final kid = m.kids.where((k) => k.id == widget.kidId).firstOrNull;
    if (kid == null) return const SizedBox.shrink();
    final day = c.dayOfChallenge(m.today);
    final todayKey = ymd(m.today);
    final todayRec = c.recordOf(kid.id, todayKey);
    // 실연동: 맛봄은 식후 기록(그래프 B)에서 부모가 확인한 서버 기록만 센다(#114). 기기 안 기록은 시연 전용.
    final views = c.live ? m.mealViews : null;
    final calendarMonth = monthKey(c.viewYear, c.viewMonth);
    if (_photoMonth != (kid.id, calendarMonth)) {
      _photoMonth = (kid.id, calendarMonth);
      _photoUrls.clear();
      _photoGeneration++;
    }
    final calendarReady = views == null || views.freshPlate(kid.id, calendarMonth) != null;
    final calendarFailed = views?.plateError(kid.id, calendarMonth) != null;
    // 서버 기록을 아직 받지 못했거나 첫 조회가 실패하면 null: 0으로 단정하지 않고 '–'로 보여 준다(홈 카드와 같음, PR 303 후속 리뷰).
    final int? count;
    PlateDay? todayPlate;
    if (views != null) {
      count = views.challengeTastedCount(kid.id, vegetable: c.serverNameOf(c.vegId!), start: c.startDate);
      final thisMonth = monthKey(m.today.year, m.today.month);
      views.ensurePlate(kid.id, thisMonth);
      todayPlate = views.plate(kid.id, thisMonth)?.day(todayKey);
    } else {
      count = c.tastedCount(kid.id);
    }
    final banner = c.live ? _statusBanner(context, c, v) : null;
    // 실연동: 지금 채소가 조건에 맞지 않을 때(current_invalid)와 시작한 날(정정)에 바꿀 수 있다. 14일 뒤는 제안 카드로 고른다.
    final showChange = !c.live || c.canRepick;
    final changeLabel = c.live
        ? (c.challengeStatus == 'current_invalid' ? '다른 채소 고르기' : '채소 바꾸기')
        : (day > 14 ? '다음 채소 고르기' : '채소 바꾸기');
    return ListView(padding: const EdgeInsets.fromLTRB(16, 4, 16, 24), children: [
      if (banner != null) ...[banner, const SizedBox(height: 16)],
      if (c.live && c.isParent && c.challengeId != null) ...[
        ChallengeShareButton(store: c),
        const SizedBox(height: 12),
      ],
      Container(
        padding: const EdgeInsets.all(16),
        decoration: BoxDecoration(color: Colors.white, borderRadius: BorderRadius.circular(20)),
        child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Row(children: [
            Container(
              height: 34,
              padding: const EdgeInsets.symmetric(horizontal: 12),
              alignment: Alignment.center,
              decoration: BoxDecoration(color: C.ink, borderRadius: BorderRadius.circular(999)),
              child: Text('${v.emoji} ${v.name} · 가구 공통', style: T.s(13, 18, w: FontWeight.w600, c: Colors.white)),
            ),
            const Spacer(),
            if (showChange)
              Tap(
                label: changeLabel,
                onTap: () => c.live ? c.beginRepick() : _change(context, c, day),
                child: Text(changeLabel,
                    style: T.s(12.5, 18, w: FontWeight.w600, c: C.blue).copyWith(decoration: TextDecoration.underline)),
              ),
          ]),
          const SizedBox(height: 14),
          Container(
            padding: const EdgeInsets.only(top: 12),
            decoration: const BoxDecoration(border: Border(top: BorderSide(color: C.line))),
            child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
              Row(crossAxisAlignment: CrossAxisAlignment.end, children: [
                Expanded(
                  child: Text((count ?? 0) >= ChallengeStore.goal ? '도장판을 다 채웠어요! 멋지게 도전했어요' : '${kid.name}의 한 입 도장판',
                      style: T.s(14.5, 20, w: FontWeight.w700)),
                ),
                Text.rich(TextSpan(children: [
                  TextSpan(text: count == null ? '–' : '$count', style: T.s(16, 20, w: FontWeight.w700, c: C.good)),
                  TextSpan(text: ' / ${ChallengeStore.goal}칸', style: T.s(12, 16, c: C.sub)),
                ])),
              ]),
              const SizedBox(height: 10),
              StampRow(filled: count ?? 0, size: 30),
              const SizedBox(height: 8),
              Text('2주 한 입 도전 · ${day.clamp(1, 99)}일째 · 스스로 맛본 날만 도장을 찍어요', style: T.s(12, 16, c: C.sub)),
            ]),
          ),
        ]),
      ),
      const SizedBox(height: 16),
      Container(
        padding: const EdgeInsets.all(16),
        decoration: BoxDecoration(color: Colors.white, borderRadius: BorderRadius.circular(20)),
        child: Column(children: [
          Row(children: [
            Expanded(
                child: Text('오늘 ${kid.name}${josaIGa(kid.name)} ${v.name} 한 입 맛봤나요?',
                    maxLines: 1, overflow: TextOverflow.ellipsis, style: T.s(15, 22, w: FontWeight.w700, ls: -0.4))),
            Tap(
              label: '${v.name} 영양·요리',
              onTap: () => showVegDetail(context, c, v.id),
              child: Text('${v.name} 영양·요리', style: T.s(12, 16, w: FontWeight.w600, c: C.sub).copyWith(decoration: TextDecoration.underline)),
            ),
          ]),
          const SizedBox(height: 12),
          if (views != null)
            _liveToday(m, v, todayPlate)
          else ...[
          Row(children: [
            Expanded(
              child: _pillBtn(todayRec.tasted ? '✓ 한 입 맛봤어요' : '한 입 맛봤어요', todayRec.tasted ? C.good : _goodBgL, todayRec.tasted ? Colors.white : C.good, () {
                c.setDay(kid.id, todayKey, DayRecord(tasted: true, sample: todayRec.sample, filePath: todayRec.filePath));
                showToast('오늘 ${v.name} 한 입 맛봄을 기록했어요');
              }),
            ),
            const SizedBox(width: 8),
            Expanded(
              child: _pillBtn('오늘은 안 먹었어요', C.subtle, C.sub, () {
                c.setDay(kid.id, todayKey, DayRecord(sample: todayRec.sample, filePath: todayRec.filePath));
                showToast('괜찮아요. 다음에 또 한 입 도전해 봐요');
              }),
            ),
          ]),
          const SizedBox(height: 10),
          Tap(
            label: '오늘 접시 사진',
            onTap: () => _daySheet(context, c, kid, v, m.today),
            child: Container(
              height: 38,
              alignment: Alignment.center,
              decoration: BoxDecoration(color: C.subtle.withValues(alpha: .8), borderRadius: BorderRadius.circular(12)),
              child: Text(todayRec.hasPhoto ? '📷  오늘 접시 사진 수정하기' : '📷  오늘 접시 사진 남기기', style: T.s(12.5, 18, w: FontWeight.w600, c: C.body2)),
            ),
          ),
          ],
        ]),
      ),
      const SizedBox(height: 16),
      RepaintBoundary(
        key: _calendarImageKey,
        child: ColoredBox(color: C.bg, child: _Calendar(store: c, kid: kid, veg: v, photoUrl: _photoUrl)),
      ),
      const SizedBox(height: 12),
      Semantics(
        liveRegion: true,
        child: Text(
          _savingCalendar
              ? '접시 사진 확인 및 저장 중'
              : calendarFailed
                  ? '달력의 다시 시도 버튼을 눌러 불러온 뒤 저장할 수 있어요.'
                  : '아이 별칭과 접시 사진이 담긴 이미지를 휴대폰에 저장해요. 앱에서 사진을 지우거나 탈퇴해도 저장한 이미지는 남고, 사진 앱 설정에 따라 자동 백업될 수 있어요.',
          textAlign: TextAlign.center,
          style: T.s(12, 17, c: C.sub),
        ),
      ),
      const SizedBox(height: 6),
      Btn(
        '접시 달력 저장하기',
        height: 50,
        fontSize: 15,
        busy: _savingCalendar,
        onTap: calendarReady && !_savingCalendar ? () => _saveCalendar(kid.id, calendarMonth) : null,
      ),
      const SizedBox(height: 16),
      Tap(
        label: '식단 분석 보기',
        onTap: () => m.openAnalysisFor(m.isDemo ? kid.avatar : kid.id),
        child: Container(
          padding: const EdgeInsets.all(16),
          decoration: BoxDecoration(color: Colors.white, borderRadius: BorderRadius.circular(20), border: Border.all(color: C.blue.withValues(alpha: .15))),
          child: Row(children: [
            Container(width: 42, height: 42, decoration: BoxDecoration(color: C.blueBg, borderRadius: BorderRadius.circular(14)), child: const Center(child: Ic('chart', size: 21, color: C.blue, stroke: 2))),
            const SizedBox(width: 12),
            Expanded(
              child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                Text('${kid.name}의 ${c.viewMonth}월 식단 분석 보기', style: T.s(14.5, 20, w: FontWeight.w700)),
                Text('급식·저녁 식품군과 채소 맛봄 추이를 확인해요', maxLines: 1, overflow: TextOverflow.ellipsis, style: T.s(12, 16, c: C.sub)),
              ]),
            ),
            const Ic('chev', size: 18, color: C.sub),
          ]),
        ),
      ),
      if (v.dishes.isNotEmpty) ...[
      const SizedBox(height: 16),
      Container(
        padding: const EdgeInsets.all(16),
        decoration: BoxDecoration(color: Colors.white, borderRadius: BorderRadius.circular(20)),
        child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Row(children: [
            Expanded(child: Text('${v.name} 추천 저녁 요리', style: T.s(15.5, 22, w: FontWeight.w700))),
            Tap(label: '자세히 보기', onTap: () => showVegDetail(context, c, v.id), child: Text('자세히 보기', style: T.s(12, 16, w: FontWeight.w600, c: C.blue))),
          ]),
          const SizedBox(height: 12),
          for (final d in v.dishes) ...[_dishCard(d), const SizedBox(height: 10)],
        ]),
      ),
      ],
    ]);
  }

  /// 실연동 도전 상태 안내(challenge_status, #213). keep이면 안내 없음.
  Widget? _statusBanner(BuildContext context, ChallengeStore c, Veg v) {
    if (c.error != null) {
      return NoticeCard(title: '도전 설정을 새로 불러오지 못했어요', body: c.error!.userMessage, action: '다시 시도', onAction: c.load);
    }
    final next = c.statusVegetable;
    return switch (c.challengeStatus) {
      'current_invalid' => NoticeCard(
          tone: ChipKind.warn,
          title: '지금 채소로는 저녁 메뉴를 추천하기 어려워요',
          body: '가족 조건이 바뀌어 ${v.name}${josaEulReul(v.name)} 넣은 메뉴를 고를 수 없어요. 오늘은 도전 없이 추천해요. '
              '다른 채소로 바꾸면 오늘부터 2주 도전을 새로 시작하고, 지금까지의 기록은 그대로 남아요.',
          action: '다른 채소 고르기',
          onAction: c.beginRepick,
        ),
      'suggest' when next != null => NoticeCard(
          title: '2주 도전을 마쳤어요',
          body: '다음 채소로 $next${josaEulReul(next)} 제안해요. 시작하면 오늘부터 2주 동안 저녁 메뉴에 넣어 드려요. '
              '고르지 않으면 도전 없이 저녁을 추천해요.',
          action: c.saving ? '저장하는 중…' : '$next${josaRo(next)} 2주 도전 시작하기',
          onAction: c.saving
              ? null
              : () async {
                  final msg = await c.save(next);
                  showToast(msg ?? '$next 2주 도전을 시작했어요');
                },
          secondary: '나중에 할게요',
          onSecondary: () => showToast('도전 없이 저녁을 추천해요. 언제든 여기서 시작할 수 있어요'),
        ),
      'no_option' => const NoticeCard(
          title: '2주 도전을 마쳤어요',
          body: '지금 가족 조건으로는 다음에 도전할 채소가 아직 없어요. 오늘은 도전 없이 추천하고, 지금까지의 기록은 그대로 남아요.',
        ),
      'allergy_unconfirmed' => const NoticeCard(
          tone: ChipKind.warn,
          title: '알레르기를 확인하면 도전을 이어 갈 수 있어요',
          body: '가족 중 알레르기가 "모름"인 사람이 있어 오늘은 도전 없이 추천해요. 내 가족에서 확인해 주세요.',
        ),
      'no_child' => const NoticeCard(title: '아이를 등록하면 도전을 이어 갈 수 있어요', body: '내 가족에서 아이를 추가해 주세요.'),
      'invalid_start' => const NoticeCard(title: '도전 시작일을 확인하지 못했어요', body: '오늘은 도전 없이 추천해요. 잠시 뒤 다시 확인해 주세요.'),
      _ => null,
    };
  }

  void _change(BuildContext context, ChallengeStore c, int day) {
    showAppSheet(context, builder: (ctx) => Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.stretch, children: [
          Text(day > 14 ? '2주 도전이 끝났어요' : '도전 채소를 바꿀까요?', style: T.t22),
          const SizedBox(height: 6),
          Text(day > 14 ? '다음 채소는 부모가 고를 때만 새로 시작해요. 지금까지의 기록은 그대로 남아요.' : '채소 변경은 부모만 할 수 있어요. 지금까지의 기록은 그대로 남아요.', style: T.c13m),
          const SizedBox(height: 16),
          Row(children: [
            Expanded(child: OptBtn('그대로 둘게요', onTap: () => Navigator.pop(ctx))),
            const SizedBox(width: 8),
            Expanded(
                child: OptBtn('다시 고르기', selected: true, onTap: () {
              Navigator.pop(ctx);
              c.stop();
            })),
          ]),
        ]));
  }

  /// 실연동 오늘 칸: 맛봄은 앱에서 바로 찍지 않고, 저녁 승인 뒤 식후 기록에서 부모가 확인한 것만 도장이 된다.
  Widget _liveToday(AppModel m, Veg v, PlateDay? today) {
    if (today != null && today.tasted) {
      return Container(
        height: 44,
        alignment: Alignment.center,
        decoration: BoxDecoration(color: _goodBgL, borderRadius: BorderRadius.circular(999)),
        child: Text('✓ 오늘 ${v.name} 한 입 맛봄을 확인했어요', style: T.s(13.5, 18, w: FontWeight.w600, c: C.good)),
      );
    }
    final pending = today?.pending ?? false;
    return Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
      Text(
        pending
            ? '오늘 저녁 식후 기록이 기다리고 있어요. 아이가 알고 스스로 맛봤다면 거기서 알려 주세요.'
            : '맛봄은 저녁을 먹은 뒤 식후 기록에서 부모님이 확인해요. 아이가 알고 스스로 맛본 날만 도장을 찍어요.',
        style: T.s(12.5, 18, c: C.sub),
      ),
      const SizedBox(height: 10),
      Btn(pending ? '식후 기록하러 가기' : '오늘 저녁 화면으로', sec: !pending, height: 44, fontSize: 14, radius: 999, onTap: () => m.setTab(0)),
    ]);
  }

  Widget _pillBtn(String t, Color bg, Color fg, VoidCallback f) => Tap(
        label: t,
        onTap: f,
        child: Container(height: 44, alignment: Alignment.center, decoration: BoxDecoration(color: bg, borderRadius: BorderRadius.circular(999)), child: Text(t, style: T.s(13.5, 18, w: FontWeight.w600, c: fg))),
      );
}

/// 달력 칸 배경의 흐린 접시 사진. 표시와 저장 준비가 같은 서명 URL을 쓴다.
class _PlateThumb extends StatelessWidget {
  const _PlateThumb({required this.url});
  final Future<String> url;

  @override
  Widget build(BuildContext context) => ClipOval(
        // 사진을 받기 전·실패 시에도 흰 날짜가 보이도록 회색 바탕을 깐다
        child: Container(
          width: 42,
          height: 42,
          color: const Color(0xFF8F949E),
          child: FutureBuilder<String>(
            future: url,
            builder: (_, s) => s.connectionState != ConnectionState.done || !s.hasData
                ? const SizedBox.shrink()
                : Image.network(s.data!,
                    fit: BoxFit.cover,
                    opacity: const AlwaysStoppedAnimation(.9),
                    errorBuilder: (_, _, _) => const SizedBox.shrink()),
          ),
        ),
      );
}

/// 사진 위 흰 날짜 숫자 주변의 어두운 번짐.
const _dateHalo = [Shadow(color: Color(0x99000000), blurRadius: 3), Shadow(color: Color(0x66000000), blurRadius: 6)];

/// 오늘 칸 테두리. 그림자는 적힌 순서대로 칠해지므로 파란 원 위에 흰 원을 올려야 테두리만 남는다.
const _todayRing = [BoxShadow(color: C.blue, spreadRadius: 3), BoxShadow(color: Colors.white, spreadRadius: 1)];

class _Calendar extends StatelessWidget {
  const _Calendar({required this.store, required this.kid, required this.veg, required this.photoUrl});
  final ChallengeStore store;
  final KidView kid;
  final Veg veg;
  final Future<String> Function(String imageId) photoUrl;

  @override
  Widget build(BuildContext context) {
    final c = store;
    final m = AppScope.of(context);
    final y = c.viewYear, mo = c.viewMonth;
    final lead = DateTime(y, mo, 1).weekday % 7;
    final dim = DateTime(y, mo + 1, 0).day;
    // 실연동: 아이별 접시 달력 조회(#114). 받는 동안에는 이전 값을 그대로 보여 준다.
    final views = c.live ? m.mealViews : null;
    final month = monthKey(y, mo);
    views?.ensurePlate(kid.id, month);
    final cal = views?.plate(kid.id, month);
    final err = views?.plateError(kid.id, month);
    return Container(
      padding: const EdgeInsets.all(16),
      decoration: BoxDecoration(color: Colors.white, borderRadius: BorderRadius.circular(20)),
      child: Column(children: [
        Text('${kid.name}의 접시 달력', style: T.s(16, 22, w: FontWeight.w700)),
        Text(views == null ? '날짜를 눌러 사진과 맛봄을 기록해요' : '날짜를 누르면 그날 식후 기록을 볼 수 있어요', style: T.s(12, 16, c: C.sub)),
        if (views != null && err != null) ...[
          const SizedBox(height: 12),
          NoticeCard(title: '접시 달력을 불러오지 못했어요', body: err.userMessage, action: '다시 시도', onAction: () => views.retryPlate(kid.id, month)),
        ],
        const SizedBox(height: 12),
        // 320 너비에서 '다음 달'과 겹치지 않게 월 이동 줄 위에 따로 둔다(#399 리뷰)
        Align(
          alignment: Alignment.centerRight,
          child: Tap(
            label: '오늘 날짜로',
            onTap: () => c.showMonth(m.today),
            // alignment를 주면 Container가 가로로 늘어나므로 패딩으로만 높이 32를 맞춘다
            child: Container(
              padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 7),
              decoration: BoxDecoration(color: C.subtle, borderRadius: BorderRadius.circular(999)),
              child: Text('오늘', style: T.s(12.5, 18, w: FontWeight.w600, c: C.blue)),
            ),
          ),
        ),
        const SizedBox(height: 4),
        Row(mainAxisAlignment: MainAxisAlignment.center, children: [
          _round('back', '이전 달', () => c.moveMonth(-1)),
          SizedBox(width: 116, child: Text('$y년 $mo월', textAlign: TextAlign.center, style: T.s(15.5, 22, w: FontWeight.w700))),
          _round('chev', '다음 달', () => c.moveMonth(1)),
        ]),
        const SizedBox(height: 16),
        GestureDetector(
          onHorizontalDragEnd: (d) {
            final v = d.primaryVelocity ?? 0;
            if (v.abs() > 200) c.moveMonth(v < 0 ? 1 : -1);
          },
          child: Column(children: [
            Row(children: [
              for (final w in '일월화수목금토'.split(''))
                Expanded(child: Center(child: Text(w, style: T.s(11, 14, w: FontWeight.w600, c: C.sub)))),
            ]),
            const SizedBox(height: 8),
            if (views != null && cal == null && err == null) ...[const LinearProgressIndicator(minHeight: 2), const SizedBox(height: 8)],
            GridView.count(
              crossAxisCount: 7,
              shrinkWrap: true,
              physics: const NeverScrollableScrollPhysics(),
              mainAxisSpacing: 10,
              children: [
                for (var i = 0; i < lead; i++) const SizedBox.shrink(),
                for (var d = 1; d <= dim; d++)
                  views == null ? _cell(context, m, DateTime(y, mo, d)) : _liveCell(context, m, DateTime(y, mo, d), cal?.day(ymd(DateTime(y, mo, d)))),
              ],
            ),
          ]),
        ),
        const SizedBox(height: 12),
        Container(
          padding: const EdgeInsets.only(top: 12),
          decoration: const BoxDecoration(border: Border(top: BorderSide(color: C.line))),
          child: Row(mainAxisAlignment: MainAxisAlignment.center, children: [
            _badge(15, C.good, check: true),
            Text('  맛봄 확인', style: T.s(11, 14, c: C.sub)),
            const SizedBox(width: 14),
            if (views != null) ...[
              _badge(14, C.blue),
              Text('  기록 기다림', style: T.s(11, 14, c: C.sub)),
              const SizedBox(width: 14),
            ],
            _badge(14, const Color(0xFF8F949E)),
            Text(views == null ? '  사진만 등록' : '  사진 있음', style: T.s(11, 14, c: C.sub)),
          ]),
        ),
      ]),
    );
  }

  /// 실연동 칸: 맛봄 확인(초록 체크)·식후 기록 진행 중(파란 점)·사진 있음(회색 점). 맛보지 않은 날은 따로 표시하지 않는다.
  Widget _liveCell(BuildContext context, AppModel m, DateTime day, PlateDay? p) {
    final isToday = day == m.today;
    final tasted = p?.tasted ?? false;
    final label = p == null ? '' : plateDayText(p, veg.name).$1;
    return Tap(
      label: '${day.month}월 ${day.day}일 $label',
      onTap: p == null ? null : () => _plateSheet(context, store, kid, veg, p, onPhotoGone: () => m.mealViews?.refresh()),
      child: Center(
        child: Container(
          width: 42,
          height: 42,
          decoration: BoxDecoration(
            shape: BoxShape.circle,
            color: tasted ? _goodBgL : null,
            boxShadow: isToday ? _todayRing : null,
          ),
          child: Stack(clipBehavior: Clip.none, alignment: Alignment.center, children: [
            // 사진이 있는 날은 흐린 배경으로 깔고 날짜를 그 위에 올린다. 받지 못해도 아래 표시는 남는다.
            if (p?.imageId case final id?) _PlateThumb(url: photoUrl(id)),
            Text('${day.day}',
                style: T.s(13, 16,
                        w: tasted || isToday || p?.imageId != null ? FontWeight.w700 : FontWeight.w500,
                        c: p?.imageId != null ? Colors.white : tasted ? C.good : isToday ? C.blue : C.sub)
                    // 사진 위에서는 흰 글자에 어두운 그림자를 둘러 날짜가 읽히게 한다
                    .copyWith(shadows: p?.imageId != null ? _dateHalo : null)),
            if (tasted)
              Positioned(right: -2, bottom: -2, child: _badge(17, C.good, check: true, border: true))
            else if (p?.pending ?? false)
              Positioned(right: -2, bottom: -2, child: _badge(14, C.blue, border: true))
            else if (p?.hasPhoto ?? false)
              Positioned(right: -2, bottom: -2, child: _badge(14, const Color(0xFF8F949E), border: true)),
          ]),
        ),
      ),
    );
  }

  Widget _cell(BuildContext context, AppModel m, DateTime day) {
    final key = ymd(day);
    final r = store.recordOf(kid.id, key);
    final isToday = day == m.today;
    Widget? photo;
    if (r.filePath != null) {
      photo = Image.file(File(r.filePath!), fit: BoxFit.cover, width: 42, height: 42);
    } else if (r.sample != null) {
      photo = Transform.scale(scale: 1.35, child: Plate(samplePhotos[r.sample!].$2, size: 42));
    }
    return Tap(
      label: '${day.month}월 ${day.day}일 ${r.tasted ? '맛봄 확인' : r.hasPhoto ? '사진 등록됨' : '기록하기'}',
      onTap: () => _daySheet(context, store, kid, veg, day),
      child: Center(
        child: Container(
          width: 42,
          height: 42,
          decoration: BoxDecoration(
            shape: BoxShape.circle,
            color: photo == null && r.tasted ? _goodBgL : null,
            boxShadow: isToday ? _todayRing : null,
          ),
          child: Stack(clipBehavior: Clip.none, alignment: Alignment.center, children: [
            if (photo != null) ...[
              ClipOval(child: SizedBox(width: 42, height: 42, child: photo)),
              Container(decoration: BoxDecoration(shape: BoxShape.circle, color: Colors.black.withValues(alpha: .35))),
            ],
            Text('${day.day}',
                style: T.s(13, 16,
                    w: photo != null || r.tasted || isToday ? FontWeight.w700 : FontWeight.w500,
                    c: photo != null ? Colors.white : r.tasted ? C.good : isToday ? C.blue : C.sub)),
            if (r.tasted) Positioned(right: -2, bottom: -2, child: _badge(17, C.good, check: true, border: true)),
            if (!r.tasted && r.hasPhoto) Positioned(right: -2, bottom: -2, child: _badge(14, const Color(0xFF8F949E), border: true)),
          ]),
        ),
      ),
    );
  }

  Widget _badge(double s, Color c, {bool check = false, bool border = false}) => Container(
        width: s,
        height: s,
        decoration: BoxDecoration(color: c, shape: BoxShape.circle, border: border ? Border.all(color: Colors.white, width: 2) : null),
        child: Center(
          child: check
              ? Ic('check', size: s - 7, color: Colors.white, stroke: 3)
              : Container(width: 4, height: 4, decoration: const BoxDecoration(color: Colors.white, shape: BoxShape.circle)),
        ),
      );

  Widget _round(String ic, String label, VoidCallback f) => Tap(
        label: label,
        onTap: f,
        child: Container(width: 32, height: 32, decoration: const BoxDecoration(color: C.subtle, shape: BoxShape.circle), child: Center(child: Ic(ic, size: 16, stroke: 2.2))),
      );
}

/// 목록에 없는 채소 검수 요청 시트(#213, 부모·실연동). 접수돼도 바로 도전 채소가 되지 않고 '확인 후 추가돼요'로 안내한다.
void _requestVegetableSheet(BuildContext context, ChallengeStore c, String initial) {
  final name = TextEditingController(text: initial);
  String? err;
  showAppSheet(context, builder: (ctx) => StatefulBuilder(builder: (ctx, set) {
        Future<void> submit() async {
          final msg = await c.requestVegetable(name.text);
          if (!ctx.mounted) return;
          if (msg == null) {
            Navigator.pop(ctx);
            showToast('검수 요청을 받았어요. 확인 후 목록에 추가돼요');
          } else {
            set(() => err = msg);
          }
        }

        return ListenableBuilder(
          listenable: c,
          builder: (ctx, _) => Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.stretch, children: [
            Text('목록에 없는 채소 추가 요청', style: T.s(18.5, 25, w: FontWeight.w700)),
            const SizedBox(height: 6),
            Text('요청한 채소는 가족 알레르기와 메뉴를 확인한 뒤 목록에 추가돼요. 그전에는 도전 채소로 고를 수 없어요.', style: T.s(13, 19, c: C.body2)),
            const SizedBox(height: 14),
            TextField(
              controller: name,
              autofocus: initial.isEmpty,
              maxLength: 100,
              textInputAction: TextInputAction.done,
              onSubmitted: (_) => c.requesting ? null : submit(),
              decoration: const InputDecoration(hintText: '채소 이름 (예: 비트)', counterText: ''),
            ),
            if (err != null) Padding(padding: const EdgeInsets.only(top: 8), child: Text(err!, style: T.s(13.5, 19, c: C.redDeep))),
            const SizedBox(height: 14),
            Btn('검수 요청하기', height: 50, fontSize: 15, busy: c.requesting, onTap: c.requesting ? null : submit),
          ]),
        );
      })).whenComplete(name.dispose);
}

/// 실연동 그날 기록 시트(읽기 전용). 사진은 열 때만 서명 URL을 받아 보여 주고 기기에 저장하지 않는다.
/// 부모에게만 사진 삭제를 보여 준다(#209). 지워지면 [onPhotoGone]으로 달력을 새로 받는다.
void _plateSheet(BuildContext context, ChallengeStore c, KidView kid, Veg v, PlateDay d, {required VoidCallback onPhotoGone}) {
  final (title, body) = plateDayText(d, v.name);
  final photo = d.imageId == null ? null : c.api!.imageUrl(c.hid!, d.imageId!);
  // 시트가 그려지기 전에 조회가 실패해도 처리되지 않은 오류로 올라가지 않게 한다. 오류는 아래 FutureBuilder가 그대로 받는다.
  photo?.ignore();
  final day = DateTime.parse(d.date);
  Widget photoError() => Center(child: Text('사진을 불러오지 못했어요', style: T.s(12.5, 18, c: C.sub)));
  showAppSheet(context, builder: (ctx) => Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.stretch, children: [
        Text('${day.year}년 ${day.month}월 ${day.day}일', style: T.s(12.5, 18, w: FontWeight.w600, c: C.good)),
        Text('${kid.name} · 식후 기록', style: T.s(18.5, 25, w: FontWeight.w700)),
        const SizedBox(height: 14),
        Text(title, style: T.s(15.5, 22, w: FontWeight.w700)),
        const SizedBox(height: 4),
        Text(body, style: T.s(13, 19, c: C.body2)),
        if (photo != null) ...[
          const SizedBox(height: 16),
          Text('그날 접시 사진', style: T.s(12.5, 18, w: FontWeight.w700, c: C.sub)),
          const SizedBox(height: 8),
          ClipRRect(
            borderRadius: BorderRadius.circular(16),
            child: Container(
              height: 180,
              color: C.subtle,
              child: FutureBuilder<String>(
                future: photo,
                builder: (_, s) {
                  if (s.hasError) return photoError();
                  if (!s.hasData) return const Center(child: CircularProgressIndicator());
                  return Image.network(s.data!, fit: BoxFit.cover, width: double.infinity, errorBuilder: (_, _, _) => photoError());
                },
              ),
            ),
          ),
          if (c.isParent) ...[
            const SizedBox(height: 8),
            Align(
              alignment: Alignment.centerRight,
              child: _PlatePhotoDelete(store: c, imageId: d.imageId!, sheetContext: ctx, onGone: onPhotoGone),
            ),
          ],
        ],
        const SizedBox(height: 12),
        Text('부모님이 식후 기록에서 확인한 내용이에요', style: T.s(11.5, 16, c: C.sub)),
        const SizedBox(height: 12),
        Btn('닫기', sec: true, height: 50, fontSize: 15, onTap: () => Navigator.pop(ctx)),
      ]));
}

/// 접시 사진 삭제 버튼(부모만). 확인을 받은 뒤 지우고, 지워졌으면 그날 기록 시트를 닫는다.
class _PlatePhotoDelete extends StatefulWidget {
  const _PlatePhotoDelete({required this.store, required this.imageId, required this.sheetContext, required this.onGone});
  final ChallengeStore store;
  final String imageId;
  final BuildContext sheetContext;
  final VoidCallback onGone;

  @override
  State<_PlatePhotoDelete> createState() => _PlatePhotoDeleteState();
}

class _PlatePhotoDeleteState extends State<_PlatePhotoDelete> {
  bool _busy = false;

  Future<void> _delete() async {
    final ok = await showAppSheet<bool>(context, builder: (c) => Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.stretch, children: [
              Text('접시 사진을 삭제할까요?', style: T.t22),
              const SizedBox(height: 6),
              Text('사진만 지워지고, 먹었는지·맛봤는지 기록은 그대로 남아요.', style: T.c13m),
              const SizedBox(height: 16),
              Row(children: [
                Expanded(child: OptBtn('취소', onTap: () => Navigator.pop(c, false))),
                const SizedBox(width: 8),
                Expanded(child: OptBtn('삭제하기', selected: true, onTap: () => Navigator.pop(c, true))),
              ]),
            ])) ??
        false;
    if (!ok || !mounted) return;
    setState(() => _busy = true);
    final r = await widget.store.deletePlatePhoto(widget.imageId);
    if (!mounted) return;
    setState(() => _busy = false);
    showToast(r.message);
    if (r.gone) {
      widget.onGone();
      if (widget.sheetContext.mounted) Navigator.pop(widget.sheetContext);
    }
  }

  @override
  Widget build(BuildContext context) => Tap(
        label: '접시 사진 삭제',
        onTap: _busy ? null : _delete,
        child: Padding(
          padding: const EdgeInsets.symmetric(vertical: 6, horizontal: 4),
          child: Text(_busy ? '삭제하는 중…' : '사진 삭제', style: T.s(12.5, 18, w: FontWeight.w600, c: C.sub)),
        ),
      );
}

/// 그날의 한 입 기록 시트(HTML sheet-day). 시연 모드에서만 기기 안에 저장한다.
void _daySheet(BuildContext context, ChallengeStore c, KidView kid, Veg v, DateTime day) {
  final key = ymd(day);
  var rec = c.recordOf(kid.id, key);
  showAppSheet(context, builder: (ctx) => StatefulBuilder(builder: (ctx, set) {
        Widget toggle(String t, bool on, Color onBg, VoidCallback f) => Expanded(
              child: Tap(
                label: t,
                onTap: f,
                child: Container(
                  height: 44,
                  alignment: Alignment.center,
                  decoration: BoxDecoration(color: on ? onBg : C.subtle, borderRadius: BorderRadius.circular(12)),
                  child: Text(t, style: T.s(13.5, 18, w: FontWeight.w600, c: on ? Colors.white : C.sub)),
                ),
              ),
            );
        return Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.stretch, children: [
          Flexible(
            child: SingleChildScrollView(
              child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                Text('${day.year}년 ${day.month}월 ${day.day}일', style: T.s(12.5, 18, w: FontWeight.w600, c: C.good)),
                Text('${kid.name} · ${v.name} 한 입 기록', style: T.s(18.5, 25, w: FontWeight.w700)),
                const SizedBox(height: 16),
                Text('맛봄 확인 · 아이가 알고 스스로 맛본 경우만', style: T.s(12.5, 18, w: FontWeight.w700, c: C.sub)),
                const SizedBox(height: 8),
                Row(children: [
                  toggle(rec.tasted ? '✓ 자발적 한 입 맛봤어요' : '자발적 한 입 맛봤어요', rec.tasted, C.good,
                      () => set(() => rec = DayRecord(tasted: true, sample: rec.sample, filePath: rec.filePath))),
                  const SizedBox(width: 8),
                  toggle('기록 지우기', !rec.tasted, C.ink, () => set(() => rec = DayRecord(sample: rec.sample, filePath: rec.filePath))),
                ]),
                const SizedBox(height: 16),
                Row(children: [
                  Expanded(child: Text('그날 먹은 접시 사진 (선택)', style: T.s(12.5, 18, w: FontWeight.w700, c: C.sub))),
                  if (rec.hasPhoto)
                    Tap(
                        label: '사진 삭제',
                        onTap: () => set(() => rec = DayRecord(tasted: rec.tasted)),
                        child: Text('삭제', style: T.s(12, 16, w: FontWeight.w600, c: C.sub))),
                ]),
                const SizedBox(height: 8),
                Tap(
                  label: '기기에서 사진 업로드하기',
                  onTap: () async {
                    final f = await pickPhoto(ctx, note: '아이 얼굴이 나오지 않게 접시만 찍어 주세요');
                    if (f != null) set(() => rec = DayRecord(tasted: rec.tasted, filePath: f.path));
                  },
                  child: Container(
                    height: rec.hasPhoto ? 160 : 88,
                    clipBehavior: Clip.antiAlias,
                    decoration: BoxDecoration(color: C.subtle.withValues(alpha: .6), borderRadius: BorderRadius.circular(16), border: Border.all(color: C.border, width: 1.5)),
                    child: rec.filePath != null
                        ? Image.file(File(rec.filePath!), fit: BoxFit.cover, width: double.infinity)
                        : rec.sample != null
                            ? Center(child: Plate(samplePhotos[rec.sample!].$2, size: 140))
                            : Column(mainAxisAlignment: MainAxisAlignment.center, children: [
                                const Text('📷', style: TextStyle(fontSize: 20)),
                                Text('기기에서 사진 업로드하기', style: T.s(13, 18, w: FontWeight.w600)),
                              ]),
                  ),
                ),
                const SizedBox(height: 12),
                Text('샘플 식판 사진 빠른 선택', style: T.s(11.5, 16, w: FontWeight.w600, c: C.sub)),
                const SizedBox(height: 8),
                Row(children: [
                  for (var i = 0; i < samplePhotos.length; i++) ...[
                    Expanded(
                      child: Tap(
                        label: samplePhotos[i].$1,
                        onTap: () => set(() => rec = DayRecord(tasted: rec.tasted, sample: i)),
                        child: Column(children: [
                          Container(
                            padding: const EdgeInsets.all(2),
                            decoration: BoxDecoration(
                                borderRadius: BorderRadius.circular(12),
                                border: Border.all(color: rec.sample == i ? C.good : Colors.transparent, width: 2)),
                            child: Plate(samplePhotos[i].$2, size: 60),
                          ),
                          Text(samplePhotos[i].$1,
                              maxLines: 1,
                              style: T.s(10, 14, w: rec.sample == i ? FontWeight.w700 : FontWeight.w500, c: rec.sample == i ? C.good : C.sub)),
                        ]),
                      ),
                    ),
                    if (i < samplePhotos.length - 1) const SizedBox(width: 8),
                  ],
                ]),
                const SizedBox(height: 12),
                Center(child: Text('접시 사진은 선택이에요 · 아이 얼굴이 나오지 않게 찍어주세요', style: T.s(11, 15, c: C.sub))),
              ]),
            ),
          ),
          const SizedBox(height: 12),
          Row(children: [
            Expanded(child: Btn('닫기', sec: true, height: 50, fontSize: 15, onTap: () => Navigator.pop(ctx))),
            const SizedBox(width: 10),
            Expanded(
              flex: 2,
              child: Btn('기록 저장하기', height: 50, fontSize: 15, onTap: () {
                c.setDay(kid.id, key, rec);
                Navigator.pop(ctx);
                showToast('그날의 한 입 기록을 저장했어요${c.demo ? ' (시연)' : ''}');
              }),
            ),
          ]),
        ]);
      }));
}

