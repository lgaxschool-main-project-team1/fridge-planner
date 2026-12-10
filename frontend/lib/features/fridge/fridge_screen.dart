import 'package:flutter/material.dart';

import '../../app/app_model.dart';
import '../../core/art.dart';
import '../../core/theme.dart';
import '../../core/widgets.dart';
import '../dinner/dinner_flow_screen.dart';
import 'stock_screen.dart';

/// HTML fridge() — 냉장고 탭. 오늘 메뉴의 재료 확인 단계면 같은 확인 화면을 탭 안에 보여 준다.
/// 소비기한·신선도는 표시하지 않는다(제외 범위, #199-5). 부모는 등록 재고 화면에서 재료의 유무를 확인할 수 있다.
/// 시연 재료 목록에는 넣은 날과 포장에 표시된 소비기한(부모 입력 예시)을 날짜로만 보여 준다. 앱이 기한을 계산·판정하지 않는다.
class FridgeScreen extends StatelessWidget {
  const FridgeScreen({super.key});

  // (이름, 양, 넣은 날: 오늘 기준 며칠 전, 포장 표시 소비기한: 오늘 기준 며칠 뒤 · 표시 없는 재료는 null)
  static const _inventory = [
    ('두부', '1모', 2, 3),
    ('애호박', '1개', 1, null),
    ('고등어', '2토막', 1, 1),
    ('브로콜리', '1송이', 3, null),
    ('달걀', '8개', 7, 14),
    ('양파', '2개', 7, null),
    ('당근', '2개', 4, null),
    ('대파', '1단', 2, null),
  ];

  static String _md(DateTime d) => '${d.month}/${d.day}';

  /// 재료 이름 밑 한 줄: '넣은 날 11/29 · 소비기한 12/4 (D-3)'
  static String _dates(DateTime today, int addedAgo, int? expiresIn) => [
        '넣은 날 ${_md(today.subtract(Duration(days: addedAgo)))}',
        if (expiresIn != null) '소비기한 ${_md(today.add(Duration(days: expiresIn)))} (${expiresIn == 0 ? 'D-day' : 'D-$expiresIn'})',
      ].join(' · ');

  @override
  Widget build(BuildContext context) {
    final m = AppScope.of(context);
    final d = m.dinner;
    final hid = m.session.householdId;
    final canManageStock = !m.isDemo && m.session.isParent && hid != null;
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
          TextButton(
            onPressed: () => Navigator.of(context).push(MaterialPageRoute<void>(
                builder: (_) => StockScreen(api: m.session.api, householdId: hid))),
            child: const Text('재고 관리'),
          ),
        if (checking || !canManageStock) IconTap(
            icon: 'cam',
            label: '재료 사진',
            onTap: () => checking && !m.isDemo && !m.session.isParent
                ? showToast('재료 사진은 부모가 확인해요. 부모 확인을 기다리고 있어요')
                : checking
                    ? showToast('아래 "재료 사진 확인"으로 찍어 주세요')
                    : showToast('메뉴를 고르면 필요한 재료를 사진으로 확인해요')),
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
    return Column(children: [
      top,
      Expanded(
        child: ListView(padding: const EdgeInsets.fromLTRB(20, 8, 20, 24), children: [
          CardBox(
            child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
              Text(d.plan != null ? '오늘 저녁 재료를 모두 확인했어요' : '오늘 저녁 메뉴를 먼저 골라 주세요', style: T.t18),
              const SizedBox(height: 4),
              Text(
                d.plan != null
                    ? '${d.plan!.menuName} · 사야 할 재료 ${(d.plan!.toBuy ?? const []).length}개'
                    : m.isDemo
                        ? '메뉴를 고르면 필요한 재료만 사진으로 확인해요. 안 보이는 재료는 있어요/없어요로 물어볼게요.'
                        : '등록한 재료를 먼저 확인해요. 추가 확인이 필요하면 알려 드려요.',
                style: T.c13m,
              ),
              const SizedBox(height: 14),
              Btn(d.plan != null ? '오늘 저녁 보기' : '오늘 저녁 고르러 가기', height: 48, fontSize: 15, radius: 14, onTap: () => m.setTab(0)),
            ]),
          ),
          if (m.isDemo) ...[
            const SizedBox(height: 12),
            CardBox(
              padding: const EdgeInsets.fromLTRB(16, 4, 16, 6),
              child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                Padding(
                  padding: const EdgeInsets.fromLTRB(0, 16, 0, 4),
                  child: Row(children: [
                    Text('지금 냉장고에 있는 재료', style: T.t18),
                    const Spacer(),
                    const SourceBadge(SourceKind.mock, text: '확장 예시'),
                  ]),
                ),
                for (final (n, q, addedAgo, expiresIn) in _inventory)
                  Container(
                    padding: const EdgeInsets.symmetric(vertical: 14),
                    decoration: const BoxDecoration(border: Border(top: BorderSide(color: C.line))),
                    child: Row(children: [
                      Builder(builder: (_) {
                        final (fb, fc) = ingredientColors(n);
                        return Container(
                            width: 40, height: 40, decoration: BoxDecoration(color: fb, borderRadius: BorderRadius.circular(12)), child: Center(child: Ic(ingredientIconFor(n), color: fc)));
                      }),
                      const SizedBox(width: 10),
                      Expanded(
                        child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                          Text(n, style: T.s(17, 25.5, w: FontWeight.w600)),
                          // 이름(17)보다 4px 작게: 넣은 날과 포장 표시 소비기한
                          Text(_dates(m.today, addedAgo, expiresIn), style: T.s(13, 19.5, c: C.mute)),
                        ]),
                      ),
                      Text(q, style: T.c13m),
                    ]),
                  ),
                Padding(
                  padding: const EdgeInsets.symmetric(vertical: 10),
                  child: Text('재고 관리는 확장안이에요. 소비기한·신선도는 사진으로 판단하지 않아요.\n소비기한은 포장에 적힌 날짜를 부모가 입력한 예시예요. 포장이 없는 재료는 넣은 날만 보여 줘요.', style: T.c12m),
                ),
              ]),
            ),
          ],
        ]),
      ),
    ]);
  }
}
