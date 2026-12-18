import 'package:flutter/material.dart';

import '../../app/app_model.dart';
import '../../core/art.dart';
import '../../core/theme.dart';
import '../../core/widgets.dart';
import '../../data/ingredient_names.dart';
import '../../data/stock_check.dart';
import '../dinner/dinner_flow_screen.dart';
import '../family/onboarding_steps.dart' show SpeechBubble;
import 'stock_list.dart';
import 'stock_screen.dart';

/// 재료가 하나도 없을 때 '재고 추가하기' 위에 띄우는 검은 말풍선
const fridgeNudge = '냉장고 재료를 등록해야 원잇을 제대로 이용할 수 있어요!';

/// 재고 추가 다홍색
const _red = Color(0xFFFF4237);

/// '재고 추가' 시트: 사진 찍어 추가 / 직접 추가하기. 재고 화면을 닫으면 목록을 다시 받는다.
Future<void> openStockAdd(BuildContext context, AppModel m) async {
  final hid = m.session.householdId;
  if (!m.isDemo && (hid == null || !m.session.isParent)) {
    showToast('재고는 부모가 관리해요');
    return;
  }
  final start = await showAppSheet<StockStart>(
    context,
    builder: (ctx) => Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.stretch, children: [
      Text('재고 추가', style: T.t22),
      const SizedBox(height: 4),
      Text('재료는 있는지만 저장해요. 신선도·소비기한은 판단하지 않아요.', style: T.c13m),
      const SizedBox(height: 16),
      _AddOption(
        icon: Icons.photo_camera_outlined,
        title: '사진 찍어 추가',
        body: showStockScan ? '냉장고 사진에서 재료를 찾아 드려요. 고른 재료만 저장해요.' : '사진 등록은 준비 중이에요. 지금은 직접 추가해 주세요.',
        enabled: showStockScan,
        onTap: () => Navigator.pop(ctx, StockStart.photo),
      ),
      const SizedBox(height: 10),
      _AddOption(
        icon: Icons.edit_note_rounded,
        title: '직접 추가하기',
        body: '재료 이름을 검색해 있어요로 저장해요.',
        onTap: () => Navigator.pop(ctx, StockStart.manual),
      ),
    ]),
  );
  if (start == null || !context.mounted) return;
  if (m.isDemo || hid == null) {
    showToast('시연에서는 재고를 저장하지 않아요. 실제 앱은 고른 재료만 저장해요');
    return;
  }
  await Navigator.of(context).push(MaterialPageRoute<void>(builder: (_) => StockScreen(api: m.session.api, householdId: hid, start: start)));
  await m.stockList?.load();
}

class _AddOption extends StatelessWidget {
  const _AddOption({required this.icon, required this.title, required this.body, required this.onTap, this.enabled = true});
  final IconData icon;
  final String title, body;
  final VoidCallback onTap;
  final bool enabled;
  @override
  Widget build(BuildContext context) => Tap(
        label: title,
        onTap: enabled ? onTap : null,
        child: Container(
          padding: const EdgeInsets.all(16),
          decoration: BoxDecoration(borderRadius: BorderRadius.circular(16), border: Border.all(color: enabled ? _red : C.border, width: enabled ? 1.4 : 1)),
          child: Row(children: [
            Container(
              width: 44,
              height: 44,
              decoration: BoxDecoration(color: enabled ? const Color(0xFFFFEDEB) : C.subtle, shape: BoxShape.circle),
              child: Icon(icon, color: enabled ? _red : C.disabled),
            ),
            const SizedBox(width: 12),
            Expanded(
              child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                Text(title, style: T.s(16, 22, w: FontWeight.w700, c: enabled ? C.ink : C.disabled)),
                Text(body, style: T.c12m),
              ]),
            ),
          ]),
        ),
      );
}

/// HTML fridge() — 냉장고 탭: 지금 냉장고에 등록된 재료를 보여 준다. 오늘 메뉴의 재료 확인 단계면 같은 확인 화면을 탭 안에 보여 준다.
/// 소비기한·신선도는 표시하지 않는다(제외 범위, #199-5).
class FridgeScreen extends StatelessWidget {
  const FridgeScreen({super.key});

  static const _inventory = [('두부', '1모'), ('애호박', '1개'), ('고등어', '2토막'), ('브로콜리', '1송이'), ('달걀', '8개'), ('양파', '2개'), ('당근', '2개'), ('대파', '1단')];

  @override
  Widget build(BuildContext context) {
    final m = AppScope.of(context);
    final d = m.dinner;
    // 시연은 버튼 모양만 보여 주고 저장하지 않는다
    final canManageStock = m.isDemo || (m.session.isParent && m.session.householdId != null);
    final s = d.snap;
    final checking = s?.status == 'needs_input' && (s!.pendingType == 'submit_fridge_image' || s.pendingType == 'confirm_ingredients');
    final top = Padding(
      padding: const EdgeInsets.fromLTRB(20, 8, 20, 0),
      child: Row(children: [
        Expanded(
          child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            Text(checking ? '오늘 메뉴 재료 확인 중' : '재료는 있는지만 확인해요', style: T.c12m),
            Text('냉장고', style: T.h26),
          ]),
        ),
        if (canManageStock)
          // 예전 '재고 관리'처럼 글자 버튼으로 두고, 글자만 다홍색으로 한다
          TextButton(
            onPressed: () => openStockAdd(context, m),
            style: TextButton.styleFrom(foregroundColor: _red),
            child: Text('재고 추가', style: T.s(15, 21, w: FontWeight.w700, c: _red)),
          ),
      ]),
    );
    if (checking && !m.isDemo && !m.session.isParent) {
      // 재료 확인·사진 제출은 부모만(저녁 흐름 화면과 같은 안내)
      return Column(children: [
        top,
        const Padding(
          padding: EdgeInsets.fromLTRB(20, 8, 20, 0),
          child: NoticeCard(title: '부모 확인을 기다리고 있어요', body: '메뉴 선택·재료 확인·승인은 부모가 해요.'),
        ),
      ]);
    }
    if (checking) {
      return Column(children: [top, Expanded(child: CheckView(key: ValueKey('tab:${s.jobId}:${s.version}'), flow: d, runner: d.runner!, asTab: true))]);
    }
    final list = m.stockList;
    return Column(children: [
      top,
      Expanded(
        child: m.isDemo
            ? ListView(padding: const EdgeInsets.fromLTRB(20, 8, 20, 24), children: [
                _InventoryCard(
                  count: _inventory.length,
                  badge: const SourceBadge(SourceKind.mock, text: '시연 예시'),
                  children: [for (final (n, q) in _inventory) _ItemRow(name: n, note: q)],
                ),
              ])
            : list == null
                ? ListView(padding: const EdgeInsets.fromLTRB(20, 8, 20, 24), children: const [
                    NoticeCard(title: '냉장고 재고는 부모가 관리해요', body: '부모가 등록한 재료로 저녁 재료를 먼저 확인해요.'),
                  ])
                : ListenableBuilder(listenable: list, builder: (context, _) => _liveList(context, m, list)),
      ),
    ]);
  }

  Widget _liveList(BuildContext context, AppModel m, StockList list) {
    final items = list.items;
    if (items == null) {
      return list.error != null
          ? ListView(padding: const EdgeInsets.fromLTRB(20, 8, 20, 24), children: [
              NoticeCard(title: '등록 재고를 불러오지 못했어요', tone: ChipKind.warn, action: '다시 시도', onAction: list.load),
            ])
          : const Center(child: CircularProgressIndicator(color: C.ink));
    }
    final present = list.present;
    final absent = items.length - present.length;
    void manage() => Navigator.of(context)
        .push(MaterialPageRoute<void>(builder: (_) => StockScreen(api: m.session.api, householdId: m.session.householdId!)))
        .then((_) => list.load());
    return RefreshIndicator(
      onRefresh: list.load,
      child: ListView(padding: const EdgeInsets.fromLTRB(20, 8, 20, 24), children: [
        if (present.isEmpty)
          CardBox(
            child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
              Text('아직 등록한 재료가 없어요', style: T.t18),
              const SizedBox(height: 4),
              Text('냉장고 사진을 찍거나 직접 추가하면, 저녁을 고를 때 있는 재료를 먼저 확인해요.', style: T.c13m),
              const SizedBox(height: 14),
              const SpeechBubble(fridgeNudge),
              const SizedBox(height: 4),
              Btn('재고 추가하기', color: _red, height: 48, fontSize: 15, radius: 14, onTap: () => openStockAdd(context, m)),
            ]),
          )
        else
          _InventoryCard(
            count: present.length,
            children: [
              for (final it in present)
                _ItemRow(
                  name: ingredientLabelOf(it),
                  note: [
                    ?stockQuantityText(it['quantity'], it['quantity_unit']),
                    if (StockInfo.from(it)?.checkedAt case final at?) '${stockWhen(at, DateTime.now())} 확인',
                    if (it['state'] == 'stale') '다시 확인 필요',
                  ].join(' · '),
                  onTap: manage,
                ),
            ],
          ),
        const SizedBox(height: 10),
        Row(children: [
          Expanded(child: Text(absent > 0 ? '없어요로 표시한 재료 $absent개' : '재료를 누르면 있어요/없어요와 양을 바꿀 수 있어요', style: T.c12m)),
          TextButton(onPressed: manage, child: const Text('재고 관리')),
        ]),
      ]),
    );
  }
}

class _InventoryCard extends StatelessWidget {
  const _InventoryCard({required this.count, required this.children, this.badge});
  final int count;
  final List<Widget> children;
  final Widget? badge;
  @override
  Widget build(BuildContext context) => CardBox(
        padding: const EdgeInsets.fromLTRB(16, 4, 16, 6),
        child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Padding(
            padding: const EdgeInsets.fromLTRB(0, 16, 0, 4),
            child: Row(children: [
              // 좁은 화면에서 배지와 겹치면 제목을 줄인다
              Flexible(child: Text('지금 냉장고에 있는 재료', style: T.t18, maxLines: 1, overflow: TextOverflow.ellipsis)),
              const SizedBox(width: 6),
              Text('$count', style: T.s(16, 22, w: FontWeight.w800, c: _red)),
              const Spacer(),
              ?badge,
            ]),
          ),
          ...children,
        ]),
      );
}

class _ItemRow extends StatelessWidget {
  const _ItemRow({required this.name, required this.note, this.onTap});
  final String name, note;
  final VoidCallback? onTap;
  @override
  Widget build(BuildContext context) {
    final (fb, fc) = ingredientColors(name);
    return Tap(
      label: name,
      onTap: onTap,
      child: Container(
        padding: const EdgeInsets.symmetric(vertical: 12),
        decoration: const BoxDecoration(border: Border(top: BorderSide(color: C.line))),
        child: Row(children: [
          Container(width: 40, height: 40, decoration: BoxDecoration(color: fb, borderRadius: BorderRadius.circular(12)), child: Center(child: Ic(ingredientIconFor(name), color: fc))),
          const SizedBox(width: 10),
          Expanded(child: Text(name, style: T.s(17, 25.5, w: FontWeight.w600))),
          if (note.isNotEmpty) Flexible(child: Text(note, style: T.c13m, textAlign: TextAlign.right)),
        ]),
      ),
    );
  }
}
