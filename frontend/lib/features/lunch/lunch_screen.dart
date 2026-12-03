import 'package:flutter/material.dart';

import '../../app/app_model.dart';
import '../../core/art.dart';
import '../../core/theme.dart';
import '../../core/widgets.dart';
import '../../data/demo/demo_data.dart';

const _wd = ['', '월', '화', '수', '목', '금', '토', '일'];

/// HTML lunch() — 아이 선택 · 날짜별 급식 · 월 달력(시연 데이터).
/// 급식 조회 API(`GET /households/{hid}/school-meals`, 그래프 C)는 아직 없어 실연동에서는 안내만 한다.
class LunchScreen extends StatefulWidget {
  const LunchScreen({super.key, this.kidId});
  final String? kidId;
  @override
  State<LunchScreen> createState() => _LunchScreenState();
}

class _LunchScreenState extends State<LunchScreen> {
  String? _kid;
  late DateTime _sel;
  late int _month;

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    final m = AppScope.read(context);
    _kid ??= widget.kidId ?? (m.kids.isEmpty ? null : m.kids.first.id);
    if (!_inited) {
      _sel = m.today;
      _month = m.today.month;
      _inited = true;
    }
  }

  bool _inited = false;

  @override
  Widget build(BuildContext context) {
    final m = AppScope.of(context);
    final kids = m.kids;
    final k = kids.where((x) => x.id == _kid).firstOrNull ?? (kids.isEmpty ? null : kids.first);
    return Scaffold(
      backgroundColor: C.bg,
      body: SafeArea(
        child: Column(children: [
          const SubTop('급식'),
          Expanded(
            child: ListView(padding: const EdgeInsets.fromLTRB(20, 8, 20, 24), children: [
              Wrap(spacing: 8, runSpacing: 8, children: [
                for (final x in kids)
                  Tap(
                    label: x.name,
                    onTap: () => setState(() => _kid = x.id),
                    child: Container(
                      height: 44,
                      padding: const EdgeInsets.fromLTRB(4, 0, 14, 0),
                      decoration: BoxDecoration(
                        color: x.id == k?.id ? const Color(0xFFEEFAF8) : Colors.white,
                        borderRadius: BorderRadius.circular(999),
                        border: Border.all(color: x.id == k?.id ? C.teal : C.border, width: x.id == k?.id ? 2 : 1),
                      ),
                      child: Row(mainAxisSize: MainAxisSize.min, children: [
                        Avatar(x.avatar, size: 36),
                        const SizedBox(width: 8),
                        Text(x.name, style: T.s(15, 20, w: FontWeight.w600, c: x.id == k?.id ? C.tealInk : C.ink)),
                      ]),
                    ),
                  ),
              ]),
              const SizedBox(height: 12),
              if (!m.isDemo)
                const NoticeCard(
                  title: '급식 정보 연동 준비 중이에요',
                  body: 'NEIS 조회나 식단표 사진을 부모가 확인해 저장하면 여기에 보여 드려요. 급식 정보가 없어도 저녁 추천은 "급식 정보 없음"으로 계속돼요.',
                )
              else if (k != null) ...[
                _dayCard(k),
                const SizedBox(height: 12),
                _calendar(k),
                const SizedBox(height: 8),
                const Center(child: SourceBadge(SourceKind.mock)),
              ],
            ]),
          ),
        ]),
      ),
    );
  }

  Widget _dayCard(KidView k) {
    final l = demoLunchOf(k.id, _sel);
    final isToday = _sel == demoToday;
    return CardBox(
      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        Row(children: [
          Text('${_sel.month}월 ${_sel.day}일 ${_wd[_sel.weekday]}요일', style: T.s(17, 25.5, w: FontWeight.w700)),
          if (isToday) ...[
            const SizedBox(width: 8),
            Container(
              height: 24,
              padding: const EdgeInsets.symmetric(horizontal: 8),
              alignment: Alignment.center,
              decoration: BoxDecoration(color: C.tealBg, borderRadius: BorderRadius.circular(999)),
              child: Text('오늘', style: T.s(13, 16, w: FontWeight.w700, c: C.tealInk)),
            ),
          ],
          const Spacer(),
          Text(k.place ?? '', style: T.c13m),
        ]),
        const SizedBox(height: 8),
        if (l == null)
          Padding(padding: const EdgeInsets.symmetric(vertical: 12), child: Text('급식이 없는 날이에요', style: T.c13m))
        else ...[
          for (var i = 0; i < l.items.length; i++)
            Container(
              padding: const EdgeInsets.symmetric(vertical: 10),
              decoration: BoxDecoration(border: i == 0 ? null : const Border(top: BorderSide(color: C.subtle))),
              child: Row(children: [
                Container(width: 6, height: 6, decoration: BoxDecoration(color: i == l.main ? C.teal : C.dashed, shape: BoxShape.circle)),
                const SizedBox(width: 10),
                Expanded(child: Text(l.items[i], style: T.s(17, 25.5, w: i == l.main ? FontWeight.w700 : FontWeight.w400))),
                if (i == l.main) Text('주반찬', style: T.s(13, 18, w: FontWeight.w600, c: C.tealInk)),
              ]),
            ),
          const SizedBox(height: 10),
          Text('${l.groups} · ${k.allergyText ?? ''} · 알레르기 번호 미확인', style: T.c12m),
        ],
      ]),
    );
  }

  Widget _calendar(KidView k) {
    final first = DateTime(2026, _month, 1);
    final dim = DateTime(2026, _month + 1, 0).day;
    final lead = first.weekday % 7; // 일요일 시작
    return CardBox(
      child: Column(children: [
        Row(mainAxisAlignment: MainAxisAlignment.center, children: [
          _nav('back', '지난달', _month <= 11 ? null : () => setState(() => _month--)),
          SizedBox(width: 130, child: Text('2026년 $_month월', textAlign: TextAlign.center, style: T.s(17, 24, w: FontWeight.w700))),
          _nav('chev', '다음 달', _month >= 12 ? null : () => setState(() => _month++)),
        ]),
        const SizedBox(height: 14),
        GridView.count(
          crossAxisCount: 7,
          shrinkWrap: true,
          physics: const NeverScrollableScrollPhysics(),
          mainAxisSpacing: 4,
          crossAxisSpacing: 4,
          childAspectRatio: .82,
          children: [
            for (final w in '일월화수목금토'.split('')) Center(child: Text(w, style: T.s(13, 18, w: FontWeight.w600, c: C.disabled))),
            for (var i = 0; i < lead; i++) const SizedBox.shrink(),
            for (var d = 1; d <= dim; d++) _cell(k, DateTime(2026, _month, d)),
          ],
        ),
      ]),
    );
  }

  Widget _cell(KidView k, DateTime day) {
    final l = demoLunchOf(k.id, day);
    if (l == null) {
      return Center(child: Text('${day.day}', style: T.s(15, 20, w: FontWeight.w500, c: C.dashed)));
    }
    final sel = day == _sel;
    final today = day == demoToday;
    return Tap(
      label: '${day.month}월 ${day.day}일 ${l.items.join(', ')}',
      onTap: () => setState(() => _sel = day),
      child: Container(
        decoration: BoxDecoration(
          color: sel ? C.tealBg : null,
          borderRadius: BorderRadius.circular(12),
          border: sel || today ? Border.all(color: C.teal, width: 1.5) : null,
        ),
        child: Column(mainAxisAlignment: MainAxisAlignment.center, children: [
          Text('${day.day}', style: T.s(15, 20, w: FontWeight.w600, c: sel || today ? C.tealInk : C.ink)),
          Text(l.short, maxLines: 1, overflow: TextOverflow.ellipsis, style: T.s(11, 14, w: FontWeight.w500, c: sel ? C.tealInk : C.mute)),
        ]),
      ),
    );
  }

  Widget _nav(String ic, String label, VoidCallback? f) => Opacity(
        opacity: f == null ? .35 : 1,
        child: Tap(
          label: label,
          onTap: f,
          child: Container(width: 32, height: 32, decoration: const BoxDecoration(color: C.subtle, shape: BoxShape.circle), child: Center(child: Ic(ic, size: 16))),
        ),
      );
}
