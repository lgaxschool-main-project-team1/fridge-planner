import 'dart:math' as math;

import 'package:flutter/material.dart';

import '../../app/app_model.dart';
import '../../core/art.dart';
import '../../core/theme.dart';
import '../../core/widgets.dart';
import '../../data/meal_record_models.dart';
import '../jobs/job_runner.dart' show ymd;
import 'monthly_reports_screen.dart';

/// HTML ana() — 식단 분석. 실연동은 아이별 주간 식품군 균형(#114)을 서버 집계로 보여 주고,
/// 월간 리포트는 부모가 가상 데이터로 생성·조회하는 시연 경로를 제공한다.
/// #199-8: 식품군은 R3 집계와 같은 5개, 식사 방식·가공도는 근거 데이터가 없어 '준비 중'.
/// 미확인 끼니는 집계에서 빼고 '기록된 끼니 기준'을 표시한다. 칼로리·섭취량은 말하지 않는다.
class AnalysisScreen extends StatefulWidget {
  const AnalysisScreen({super.key});
  @override
  State<AnalysisScreen> createState() => _AnalysisScreenState();
}

class _D {
  const _D(this.n, this.prev, this.ing, this.veg, this.vegN, this.un, this.sch, this.wk, this.good, this.sum, this.act, this.tr);
  final int n, prev, ing, veg, vegN, un, sch;
  final List<int> wk;
  final bool good;
  final String sum, act;
  final List<(bool up, String text, String group)> tr;
}

const _ad = {
  'all': _D(82, 74, 23, 82, 67, 5, 9, [13, 11, 14, 10, 12, 12, 10], true, '채소가 들어간 식사가 늘었어요!', '지금처럼 유지해 보세요',
      [(true, '채소 식사 +6%p', '채소'), (true, '확인된 끼니 +8회', '곡류')]),
  'mom': _D(58, 55, 21, 79, 46, 3, 0, [9, 8, 10, 7, 8, 9, 7], false, '단백질은 꾸준했지만 과일이 조금 적었어요.', '과일 한 조각을 더해 보세요',
      [(true, '단백질 식사 62%', '단백질'), (false, '과일 −2회', '과일')]),
  'dad': _D(49, 51, 19, 71, 35, 4, 0, [7, 6, 8, 6, 7, 8, 7], false, '확인된 끼니가 조금 줄었어요.', '저녁 기록을 함께 해 보세요',
      [(false, '기록 −2회', '단백질'), (true, '채소 71%', '채소')]),
  'kid': _D(71, 63, 22, 85, 60, 2, 9, [11, 10, 12, 9, 10, 10, 9], true, '급식 덕분에 채소를 꾸준히 먹었어요. 브로콜리는 5번 맛봤어요!', '이대로 이어가 보세요',
      [(true, '채소 식사 +8%p', '채소'), (true, '브로콜리 5회', '과일')]),
  'kid2': _D(66, 63, 22, 85, 60, 2, 9, [11, 10, 12, 9, 10, 10, 9], false, '어린이집 급식으로 채소는 꾸준했지만 과일이 조금 적었어요.', '과일 한 조각을 더해 보세요',
      [(true, '채소 식사 +8%p', '채소'), (true, '브로콜리 1회', '과일')]),
};

const _groupColor = {
  '곡류': (Color(0xFFFFF4D6), Color(0xFF8A5A00)),
  '단백질': (Color(0xFFFDECEC), Color(0xFFB4231F)),
  '채소': (Color(0xFFE7F4EC), Color(0xFF1E6B47)),
  '과일': (Color(0xFFFFF1E0), Color(0xFF9A4A0B)),
  '유제품': (Color(0xFFF1EDFA), Color(0xFF5B3FA0)),
};

// (식품군, 비율, 횟수, left, top, width, height) — 조미료를 빼고 5개 식품군으로 합친 시연값
const _tm = [
  ('채소', 33, 104, 0.0, 0.0, 40.0, 100.0),
  ('곡류', 24, 74, 40.0, 0.0, 30.0, 62.0),
  ('단백질', 25, 74, 70.0, 0.0, 30.0, 62.0),
  ('유제품', 10, 31, 40.0, 62.0, 33.0, 38.0),
  ('과일', 8, 23, 73.0, 62.0, 27.0, 38.0),
];

const _det = {
  '채소': [('브로콜리', 22), ('양파', 18), ('당근', 16), ('애호박', 14), ('무', 12), ('시금치', 10)],
  '곡류': [('쌀밥', 38), ('잡곡밥', 16), ('감자', 10), ('국수', 6), ('빵', 4)],
  '단백질': [('달걀', 16), ('소고기', 14), ('돼지고기', 12), ('두부', 9), ('닭고기', 9), ('고등어', 6)],
  '유제품': [('우유', 14), ('치즈', 10), ('요구르트', 7)],
  '과일': [('귤', 9), ('사과', 8), ('배', 6)],
};

class _AnalysisScreenState extends State<AnalysisScreen> {
  bool _preview = false;
  int _tab = 0, _stat = 0, _ingTab = 0;
  bool _week = false, _school = true;
  final Set<int> _checked = {};

  @override
  Widget build(BuildContext context) {
    final m = AppScope.of(context);
    final who = m.analysisWho;
    final showData = m.isDemo || _preview;
    return Column(children: [
      Padding(
        padding: const EdgeInsets.fromLTRB(20, 8, 12, 0),
        child: Row(children: [
          Text('식단 분석', style: T.h26),
          const Spacer(),
          if (m.isDemo) ...[
            IconTap(icon: 'back', label: '이전 달', size: 32, iconSize: 18, onTap: () => showToast('시연 데이터는 11월만 있어요')),
            Text('2026년 11월', style: T.s(15, 22, w: FontWeight.w600)),
            const IconTap(icon: 'chev', label: '다음 달', size: 32, iconSize: 18, color: C.dashed),
          ],
        ]),
      ),
      Expanded(
        child: ListView(padding: const EdgeInsets.fromLTRB(20, 8, 20, 24), children: [
          if (!m.isDemo) ...[
            // 실연동: 아이별 주간 식품군 균형과 부모용 월간 리포트 시연.
            const LiveWeeklyBalance(),
            const SizedBox(height: 16),
            if (m.session.isParent)
              NoticeCard(
                title: '월간 리포트 시연',
                body: '가상 30일 데이터로 아이별 월간 리포트를 만들어요.',
                action: '월간 리포트 열기',
                onAction: () => Navigator.of(context).push(MaterialPageRoute<void>(
                  builder: (_) => MonthlyReportsScreen(model: m),
                )),
              ),
            const SizedBox(height: 12),
            NoticeCard(
              title: '월간 리포트는 구독 옵션으로 준비 중이에요',
              body: '한 달 기록을 모아 보는 리포트예요. 지금은 시연 데이터로만 미리 볼 수 있어요. 집계는 기록된 끼니 기준이고 미확인 끼니는 빼요.',
              action: _preview ? '예시 화면 닫기' : '시연 데이터로 미리 보기',
              onAction: () => setState(() => _preview = !_preview),
            ),
            const SizedBox(height: 16),
          ],
          if (showData) ..._content(m, who),
        ]),
      ),
    ]);
  }

  List<Widget> _content(AppModel m, String who) {
    final d0 = _ad[who] ?? _ad['all']!;
    final kidish = who != 'mom' && who != 'dad';
    final ex = kidish && !_school;
    // 기간·급식 필터를 먼저 적용한 같은 분자·분모로 횟수와 비율을 함께 계산한다.
    // 확인한 미확인 식사는 현재 기간 목록에 있는 것만 세고, 확인된 식사 수에 더한다(미확인은 집계 제외).
    final baseN = ex ? d0.n - d0.sch : d0.n;
    final baseVeg = ex ? d0.vegN - 7 : d0.vegN;
    final uncTotal = _week ? 1 : d0.un;
    final checkedNow = _checked.where((i) => i < uncTotal).length;
    final n = (_week ? (baseN / 4).round() : baseN) + checkedNow;
    final vegN = _week ? (baseVeg / 4).round() : baseVeg;
    final veg = n == 0 ? 0 : (vegN / n * 100).round();
    final un = uncTotal - checkedNow;
    final mem = [('all', '가족 전체'), ('mom', '엄마'), ('dad', '아빠'), ('kid', '지우'), ('kid2', '서준')];
    return [
      SizedBox(
        height: 92,
        child: ListView(scrollDirection: Axis.horizontal, children: [
          for (final (k, label) in mem)
            Tap(
              label: label,
              onTap: () => setState(() {
                m.analysisWho = k;
                _checked.clear();
              }),
              child: SizedBox(
                width: 72,
                child: Column(children: [
                  Container(
                    margin: const EdgeInsets.only(top: 4),
                    decoration: BoxDecoration(
                      shape: BoxShape.circle,
                      boxShadow: who == k ? const [BoxShadow(color: C.subtle, spreadRadius: 2), BoxShadow(color: C.ink, spreadRadius: 4)] : null,
                    ),
                    child: Avatar(k, size: 60),
                  ),
                  const SizedBox(height: 6),
                  Text(label, style: T.s(13, 18, w: who == k ? FontWeight.w700 : FontWeight.w600, c: who == k ? C.ink : C.mute)),
                ]),
              ),
            ),
          Tap(
            label: '가족 추가',
            onTap: () => m.setTab(4),
            child: SizedBox(
              width: 72,
              child: Column(children: [
                Container(
                  margin: const EdgeInsets.only(top: 4),
                  width: 60,
                  height: 60,
                  decoration: BoxDecoration(color: Colors.white, shape: BoxShape.circle, border: Border.all(color: C.dashed, width: 1.5)),
                  child: const Center(child: Ic('plus', size: 22, color: C.disabled)),
                ),
                const SizedBox(height: 6),
                Text('추가', style: T.s(13, 18, w: FontWeight.w600, c: C.mute)),
              ]),
            ),
          ),
        ]),
      ),
      const SizedBox(height: 12),
      Container(
        padding: const EdgeInsets.fromLTRB(14, 14, 14, 18),
        decoration: BoxDecoration(
          gradient: const LinearGradient(colors: [Color(0xFFFFF5F8), Colors.white], stops: [0, .7]),
          borderRadius: BorderRadius.circular(16),
          border: Border.all(color: const Color(0xFFFBE1E6)),
        ),
        child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Row(children: [
            Text('11월 리포트 한 줄 요약', style: T.s(20, 28, w: FontWeight.w700, ls: -0.6)),
            const Spacer(),
            if (!d0.good)
              Container(
                height: 24,
                padding: const EdgeInsets.symmetric(horizontal: 8),
                alignment: Alignment.center,
                decoration: BoxDecoration(color: C.orangeBg, borderRadius: BorderRadius.circular(999)),
                child: Text('관리가 더 필요해요', style: T.s(11, 14, w: FontWeight.w800, c: C.orange, ls: -0.5)),
              ),
          ]),
          const SizedBox(height: 14),
          Text.rich(TextSpan(children: [
            TextSpan(text: '${d0.sum} ', style: T.s(17, 25, w: FontWeight.w700, ls: -0.3)),
            TextSpan(text: d0.act, style: T.s(17, 25, w: FontWeight.w700, c: C.ink, ls: -0.3)),
          ])),
          const SizedBox(height: 12),
          Wrap(spacing: 6, runSpacing: 6, children: [
            for (final t in d0.tr)
              Container(
                height: 24,
                padding: const EdgeInsets.symmetric(horizontal: 8),
                decoration: BoxDecoration(color: _groupColor[t.$3]!.$1, borderRadius: BorderRadius.circular(999)),
                child: Center(widthFactor: 1, child: Text('${t.$1 ? '▲' : '▼'} ${t.$2}', style: T.s(11, 14, w: FontWeight.w700, c: _groupColor[t.$3]!.$2, ls: 0))),
              ),
            const SourceBadge(SourceKind.mock),
          ]),
        ]),
      ),
      const SizedBox(height: 16),
      Container(
        decoration: const BoxDecoration(border: Border(bottom: BorderSide(color: C.border))),
        child: Row(children: [
          for (final (i, t) in [(0, '요약'), (1, '식재료')])
            Expanded(
              child: Tap(
                label: t,
                onTap: () => setState(() => _tab = i),
                child: Container(
                  height: 48,
                  alignment: Alignment.center,
                  decoration: BoxDecoration(border: Border(bottom: BorderSide(color: _tab == i ? C.ink : Colors.transparent, width: 2))),
                  child: Text(t, style: T.s(16, 22, w: _tab == i ? FontWeight.w700 : FontWeight.w600, c: _tab == i ? C.ink : C.disabled)),
                ),
              ),
            ),
        ]),
      ),
      const SizedBox(height: 16),
      if (_tab == 0) ..._summary(d0, kidish, n, veg, vegN, un) else _ingredients(),
      const SizedBox(height: 16),
      Text('본 서비스가 제공하는 식단 분석 점수 및 조언은 일반적인 영양학 자료를 바탕으로 한 참고 정보이며, 전문적인 의학적 진단, 치료 또는 처방을 대체하지 않습니다.',
          style: T.s(12, 18, c: C.faint)),
      const SizedBox(height: 8),
      Center(child: Text('시연용 예시 데이터예요 · 기록된 끼니 기준', style: T.c12m)),
    ];
  }

  List<Widget> _summary(_D d0, bool kidish, int n, int veg, int vegN, int un) {
    final stats = [
      ('확인된 식사 기록', '$n', '회', '구성원별 확인된 끼니 합계'),
      ('등장한 식재료', '${_week ? (d0.ing * .6).round() : d0.ing}', '종', '기록에서 확인된 재료 종류'),
      ('채소가 포함된 식사', '$veg', '%', '$vegN회 / 확인된 식사 $n회'),
      ('아직 확인되지 않은 식사', '$un', '회', '미확인은 분석에서 제외'),
    ];
    return [
      Row(children: [
        SizedBox(width: 132, child: Seg(items: const ['주간', '월간'], index: _week ? 0 : 1, height: 32, fontSize: 13, onChanged: (i) => setState(() => _week = i == 0))),
        const Spacer(),
        if (kidish)
          Tap(
            label: '급식 포함',
            onTap: () => setState(() => _school = !_school),
            child: Row(children: [
              Text('급식 포함', style: T.s(15, 20, w: FontWeight.w600)),
              const SizedBox(width: 8),
              AnimatedContainer(
                duration: const Duration(milliseconds: 150),
                width: 44,
                height: 26,
                padding: const EdgeInsets.all(3),
                alignment: _school ? Alignment.centerRight : Alignment.centerLeft,
                decoration: BoxDecoration(color: _school ? C.good : C.dashed, borderRadius: BorderRadius.circular(13)),
                child: Container(width: 20, height: 20, decoration: const BoxDecoration(color: Colors.white, shape: BoxShape.circle)),
              ),
            ]),
          ),
      ]),
      const SizedBox(height: 12),
      GridView.count(
        crossAxisCount: 2,
        shrinkWrap: true,
        physics: const NeverScrollableScrollPhysics(),
        mainAxisSpacing: 8,
        crossAxisSpacing: 8,
        childAspectRatio: 1.45,
        children: [
          for (var i = 0; i < stats.length; i++)
            Tap(
              label: stats[i].$1,
              onTap: () => setState(() => _stat = i),
              child: Container(
                padding: const EdgeInsets.all(14),
                decoration: BoxDecoration(
                  color: i == _stat ? C.orangeBg : Colors.white,
                  borderRadius: BorderRadius.circular(16),
                  border: i == _stat ? Border.all(color: const Color(0xFFF0A25E), width: 2) : null,
                ),
                child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                  Text(stats[i].$1, style: T.s(13, 17, w: FontWeight.w600, c: C.mute)),
                  const Spacer(),
                  Text.rich(TextSpan(children: [
                    TextSpan(text: stats[i].$2, style: T.s(26, 34, w: FontWeight.w700)),
                    TextSpan(text: ' ${stats[i].$3}', style: T.s(14, 20, w: FontWeight.w500, c: C.mute)),
                  ])),
                  Text(stats[i].$4, maxLines: 1, overflow: TextOverflow.ellipsis, style: T.s(12, 17, c: C.disabled)),
                ]),
              ),
            ),
        ],
      ),
      const SizedBox(height: 12),
      _detail(d0, veg),
    ];
  }

  Widget _detail(_D d0, int veg) {
    switch (_stat) {
      case 0:
        final pts = _week ? [3, 2, 4, 2, 3, 2, 1] : [3, 5, 3, 4, 5, 2, 4, 3, 5, 3, 2, 4, 5, 3, 4, 3, 5, 4, 2, 3, 4, 5, 3, 4, 2, 3, 3, 1, 1, 0];
        final avg = pts.reduce((a, b) => a + b) / pts.length;
        return CardBox(
          child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            Text('차곡차곡 쌓이는 식사 기록', style: T.s(17, 25.5, w: FontWeight.w700)),
            Text('${_week ? '이번 주' : '11월'} 날짜별 확인된 끼니예요', style: T.c13m),
            const SizedBox(height: 12),
            SizedBox(height: 120, width: double.infinity, child: CustomPaint(painter: _LinePainter(pts))),
            Row(children: [Text(_week ? '월' : '1일', style: T.s(12, 16, c: C.disabled)), const Spacer(), Text(_week ? '일' : '30일', style: T.s(12, 16, c: C.disabled))]),
            const SizedBox(height: 14),
            Row(children: [
              _mini('하루 평균', '${avg.toStringAsFixed(1)}끼'),
              const SizedBox(width: 8),
              _mini(_week ? '지난주보다' : '지난달보다', '+${_week ? 2 : d0.n - d0.prev}회', up: true),
              const SizedBox(width: 8),
              _mini('가장 많은 날', _week ? '수요일' : '월·금'),
            ]),
          ]),
        );
      case 1:
        const top = [('양파', 18), ('당근', 16), ('두부', 14), ('달걀', 13), ('브로콜리', 12), ('애호박', 10), ('감자', 9), ('고등어', 6)];
        return CardBox(
          child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            Text('자주 나온 식재료', style: T.s(17, 25.5, w: FontWeight.w700)),
            Text('${_week ? '이번 주' : '이번 달'} 식사에 나온 횟수예요', style: T.c13m),
            for (final (n, v) in top) _bar(n, v / 18, '${_week ? math.max(1, (v / 4).round()) : v}회', const Color(0xFFE8833A)),
          ]),
        );
      case 2:
        return CardBox(
          child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            Text('채소가 포함된 식사', style: T.s(17, 25.5, w: FontWeight.w700)),
            Text('확인된 식사 중 채소가 들어간 비율이에요', style: T.c13m),
            const SizedBox(height: 16),
            Center(
              child: SizedBox(
                width: 112,
                height: 112,
                child: CustomPaint(
                  painter: _RingPainter(veg / 100),
                  child: Center(child: Text('$veg%', style: T.s(24, 30, w: FontWeight.w700))),
                ),
              ),
            ),
            const SizedBox(height: 8),
            Text('주차별 비율', style: T.s(15, 22, w: FontWeight.w700)),
            for (final (w, v) in const [('1주', 68), ('2주', 74), ('3주', 71), ('4주', 79)]) _bar(w, v / 100, '$v%', C.good),
          ]),
        );
      default:
        const unc = [('11.25', '참치 주먹밥', '저녁 · 지우'), ('11.21', '떡볶이', '저녁 · 아빠'), ('11.18', '토스트', '아침 · 엄마'), ('11.12', '김밥', '점심 · 아빠'), ('11.03', '볶음우동', '저녁 · 엄마')];
        final list = unc.take(_week ? 1 : d0.un).toList();
        final left = [for (var i = 0; i < list.length; i++) if (!_checked.contains(i)) i];
        return CardBox(
          child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            Text('아직 확인되지 않은 식사', style: T.s(17, 25.5, w: FontWeight.w700)),
            Text('확인하면 분석에 바로 더해져요', style: T.c13m),
            const SizedBox(height: 8),
            if (left.isEmpty)
              Padding(padding: const EdgeInsets.symmetric(vertical: 16), child: Text('모두 확인했어요', style: T.c13m))
            else
              for (final i in left)
                Container(
                  padding: const EdgeInsets.symmetric(vertical: 12),
                  decoration: const BoxDecoration(border: Border(top: BorderSide(color: C.line))),
                  child: Row(children: [
                    Expanded(
                      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                        Text(list[i].$2, style: T.t16),
                        Text('${list[i].$1} · ${list[i].$3}', style: T.c12m),
                      ]),
                    ),
                    Tap(
                      label: '확인하기',
                      onTap: () {
                        setState(() => _checked.add(i));
                        showToast('확인했어요. 분석에 더했어요 (시연)');
                      },
                      child: Container(
                        height: 36,
                        padding: const EdgeInsets.symmetric(horizontal: 14),
                        alignment: Alignment.center,
                        decoration: BoxDecoration(borderRadius: BorderRadius.circular(999), border: Border.all(color: C.border)),
                        child: Text('확인하기', style: T.s(15, 20, w: FontWeight.w600)),
                      ),
                    ),
                  ]),
                ),
          ]),
        );
    }
  }

  Widget _ingredients() => CardBox(
        child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Text('무엇으로 채운 식탁일까요?', style: T.s(17, 25.5, w: FontWeight.w700)),
          Text('식품군이 식사에 나온 횟수 기준이에요', style: T.c13m),
          const SizedBox(height: 14),
          Seg(items: const ['식품군', '가공도', '식사방식'], index: _ingTab, fontSize: 13, onChanged: (i) => setState(() => _ingTab = i)),
          const SizedBox(height: 14),
          if (_ingTab == 0) ...[
            Text('이번 달은 채소가 33%로 가장 많았어요. 지금처럼 골고루 드셔 보세요', style: T.s(15, 22.5, w: FontWeight.w600)),
            const SizedBox(height: 16),
            LayoutBuilder(builder: (context, box) {
              final w = box.maxWidth;
              const h = 280.0;
              return SizedBox(
                height: h,
                child: Stack(children: [
                  for (final t in _tm)
                    Positioned(
                      left: w * t.$4 / 100,
                      top: h * t.$5 / 100,
                      width: w * t.$6 / 100,
                      height: h * t.$7 / 100,
                      child: Padding(
                        padding: const EdgeInsets.all(2),
                        child: Tap(
                          label: '${t.$1} ${t.$2}%, 자세히 보기',
                          onTap: () => _groupSheet(t.$1, t.$2, t.$3),
                          child: Container(
                            padding: const EdgeInsets.all(10),
                            decoration: BoxDecoration(color: foodGroupArt[t.$1] == null ? C.subtle : Color(int.parse('FF${foodGroupArt[t.$1]![0].substring(1)}', radix: 16)), borderRadius: BorderRadius.circular(12)),
                            child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                              FoodGroupIcon(t.$1),
                              const Spacer(),
                              Text(t.$1, style: T.s(13, 17, w: FontWeight.w600, c: const Color(0xFF333333))),
                              Text('${t.$2}%', style: T.s(t.$2 < 12 ? 17 : 20, 26, w: FontWeight.w700)),
                              if (t.$2 >= 12) Text('${t.$3}회', style: T.s(13, 17, c: C.mute)),
                            ]),
                          ),
                        ),
                      ),
                    ),
                ]),
              );
            }),
            const SizedBox(height: 8),
            Text('블록을 누르면 재료별 횟수를 볼 수 있어요', style: T.c12m),
          ] else
            NoticeCard(
              title: _ingTab == 1 ? '가공도 분석은 준비 중이에요' : '식사 방식 분석은 준비 중이에요',
              body: _ingTab == 1
                  ? '제품 가공도 데이터와 집계 기준이 아직 없어요(확인 필요).'
                  : '집밥·배달·외식 기록은 현재 기획 범위와 기록 계약에 없어요(PM 결정 필요, #199-8).',
            ),
        ]),
      );

  void _groupSheet(String g, int pct, int cnt) {
    final rows = _det[g]!;
    final mx = rows.map((r) => r.$2).reduce(math.max);
    final (bg, fg) = _groupColor[g]!;
    showAppSheet(context, builder: (ctx) => Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.stretch, children: [
          Row(children: [
            Container(width: 44, height: 44, decoration: BoxDecoration(color: bg, borderRadius: BorderRadius.circular(12)), child: Center(child: FoodGroupIcon(g))),
            const SizedBox(width: 10),
            Text('$g ', style: T.t22),
            Text('$pct%', style: T.s(22, 31, w: FontWeight.w600, c: C.mute)),
          ]),
          Text('이번 달 $cnt회 나왔어요', style: T.c13m),
          const SizedBox(height: 8),
          for (final (n, v) in rows) _bar(n, v / mx, '$v회', fg),
          const SizedBox(height: 16),
          Btn('닫기', sec: true, onTap: () => Navigator.pop(ctx)),
        ]));
  }

  Widget _mini(String l, String v, {bool up = false}) => Expanded(
        child: Container(
          padding: const EdgeInsets.all(10),
          decoration: BoxDecoration(color: C.subtle, borderRadius: BorderRadius.circular(12)),
          child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            Text(l, style: T.s(12, 16, c: C.mute)),
            Text(v, style: T.s(17, 22, w: FontWeight.w700, c: up ? C.good : C.ink)),
          ]),
        ),
      );

  Widget _bar(String label, double v, String tail, Color c) => Padding(
        padding: const EdgeInsets.only(top: 12),
        child: Row(children: [
          SizedBox(width: 64, child: Text(label, maxLines: 1, style: T.s(15, 20))),
          const SizedBox(width: 10),
          Expanded(child: ProgressBar(value: v, color: c, bg: C.subtle)),
          const SizedBox(width: 10),
          SizedBox(width: 44, child: Text(tail, textAlign: TextAlign.right, style: T.s(15, 20, w: FontWeight.w700))),
        ]),
      );
}

/// 실연동 주간 식품군 균형(#114, R6 PR 270). 급식 점심(부모 확인)과 먹었다고 확인된 저녁을 따로 보여 준다.
/// 미확인·급식 없음·먹지 않은 저녁·미래 날짜는 서버가 빼고 센다('기록된 끼니 기준'). 칼로리·섭취량은 말하지 않는다.
class LiveWeeklyBalance extends StatefulWidget {
  const LiveWeeklyBalance({super.key});
  @override
  State<LiveWeeklyBalance> createState() => _LiveWeeklyBalanceState();
}

class _LiveWeeklyBalanceState extends State<LiveWeeklyBalance> {
  DateTime? _week; // null이면 이번 주

  @override
  Widget build(BuildContext context) {
    final m = AppScope.of(context);
    final views = m.mealViews;
    if (views == null) return const SizedBox.shrink();
    final kids = m.kids;
    if (kids.isEmpty) {
      return NoticeCard(
          title: '아이를 등록하면 주간 식품군 균형을 볼 수 있어요', body: '내 가족에서 아이를 추가해 주세요.', action: '내 가족으로', onAction: () => m.setTab(4));
    }
    final childId = kids.any((k) => k.id == m.balanceChildId) ? m.balanceChildId! : kids.first.id;
    final thisWeek = weekStartOf(m.today);
    final week = _week ?? thisWeek;
    final ws = ymd(week);
    return ListenableBuilder(
      listenable: views,
      builder: (context, _) {
        views.ensureBalance(childId, ws);
        final b = views.balance(childId, ws);
        final err = views.balanceError(childId, ws);
        return CardBox(
          child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            Row(children: [
              Text('주간 식품군 균형', style: T.s(17, 25.5, w: FontWeight.w700)),
              const Spacer(),
              const SourceBadge(SourceKind.live),
            ]),
            if (kids.length > 1) ...[
              const SizedBox(height: 10),
              Wrap(spacing: 8, runSpacing: 8, children: [
                for (final k in kids) _kidChip(k.name, k.id == childId, () => setState(() => m.balanceChildId = k.id)),
              ]),
            ],
            const SizedBox(height: 10),
            Row(mainAxisAlignment: MainAxisAlignment.center, children: [
              IconTap(
                  icon: 'back', label: '이전 주', size: 32, iconSize: 18, onTap: () => setState(() => _week = week.subtract(const Duration(days: 7)))),
              SizedBox(
                width: 150,
                child: Text('${_md(week)} ~ ${_md(week.add(const Duration(days: 6)))}',
                    textAlign: TextAlign.center, style: T.s(14.5, 20, w: FontWeight.w600)),
              ),
              IconTap(
                icon: 'chev',
                label: '다음 주',
                size: 32,
                iconSize: 18,
                color: week.isBefore(thisWeek) ? C.ink : C.dashed,
                onTap: week.isBefore(thisWeek) ? () => setState(() => _week = week.add(const Duration(days: 7))) : null,
              ),
            ]),
            const SizedBox(height: 12),
            if (err != null)
              NoticeCard(title: '주간 균형을 불러오지 못했어요', body: err.userMessage, action: '다시 시도', onAction: () => views.retryBalance(childId, ws))
            else if (b == null)
              const LinearProgressIndicator(minHeight: 2)
            else
              ..._body(b),
          ]),
        );
      },
    );
  }

  List<Widget> _body(WeeklyBalance b) {
    final l = b.schoolLunch, d = b.dinner;
    final until = b.asOf != null && b.asOf != b.endDate ? ' · ${_md(DateTime.parse(b.asOf!))}까지' : '';
    return [
      Container(
        width: double.infinity,
        padding: const EdgeInsets.all(14),
        decoration: BoxDecoration(color: C.subtle, borderRadius: BorderRadius.circular(14)),
        child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Text(b.notStarted ? '아직 시작하지 않은 주예요' : b.message, style: T.s(15, 22, w: FontWeight.w600)),
          const SizedBox(height: 4),
          Text(b.notStarted ? b.basis : '${b.basis} · ${b.recordedMeals}끼$until', style: T.s(12, 17, c: C.mute)),
        ]),
      ),
      if (!b.notStarted) ...[
        const SizedBox(height: 16),
        _block(
          '급식 점심',
          '부모님이 확인한 급식 ${l.confirmedMeals}끼',
          l.foodGroups,
          l.confirmedMeals,
          empty: '부모님이 확인한 급식이 아직 없어요. 급식은 급식 화면에서 확인한 것만 세요.',
          notes: [
            if (l.estimatedItems > 0) '메뉴 이름으로 추정한 식품군 ${l.estimatedItems}개가 들어 있어요(추정)',
            if (l.unclassifiedItems > 0) '식품군을 알 수 없는 메뉴 ${l.unclassifiedItems}개는 빼고 셌어요',
          ],
        ),
        const SizedBox(height: 16),
        _block(
          '확인된 저녁',
          '먹었다고 확인한 저녁 ${d.confirmedMeals}끼',
          d.foodGroups,
          d.confirmedMeals,
          empty: '먹었다고 확인한 저녁이 아직 없어요. 저녁 뒤 식후 기록에서 확인하면 더해져요.',
          notes: [if (d.excludedText != null) d.excludedText!],
        ),
      ],
      const SizedBox(height: 12),
      Text('한 끼에서 같은 식품군은 한 번만 세요. 칼로리·섭취량이 아닌 식품군 균형 참고 정보예요.', style: T.s(11.5, 16.5, c: C.faint)),
    ];
  }

  Widget _block(String title, String sub, Map<String, int> groups, int meals, {required String empty, List<String> notes = const []}) =>
      Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        Row(crossAxisAlignment: CrossAxisAlignment.end, children: [
          Text(title, style: T.s(15, 21, w: FontWeight.w700)),
          const SizedBox(width: 8),
          Expanded(child: Text(sub, maxLines: 1, overflow: TextOverflow.ellipsis, style: T.s(12, 17, c: C.mute))),
        ]),
        if (meals == 0 || groups.isEmpty)
          Padding(padding: const EdgeInsets.only(top: 8), child: Text(empty, style: T.s(12.5, 18, c: C.sub)))
        else
          for (final g in orderedGroups(groups))
            Padding(
              padding: const EdgeInsets.only(top: 10),
              child: Row(children: [
                SizedBox(width: 56, child: Text(g.key, maxLines: 1, style: T.s(14, 19))),
                const SizedBox(width: 8),
                Expanded(child: ProgressBar(value: g.value / math.max(meals, 1), color: _groupColor[g.key]?.$2 ?? C.good, bg: C.subtle)),
                const SizedBox(width: 8),
                SizedBox(width: 40, child: Text('${g.value}끼', textAlign: TextAlign.right, style: T.s(14, 19, w: FontWeight.w700))),
              ]),
            ),
        for (final n in notes) Padding(padding: const EdgeInsets.only(top: 8), child: Text(n, style: T.s(12, 17, c: C.sub))),
      ]);

  Widget _kidChip(String t, bool on, VoidCallback f) => Tap(
        label: t,
        onTap: f,
        child: Container(
          height: 32,
          padding: const EdgeInsets.symmetric(horizontal: 14),
          alignment: Alignment.center,
          decoration: BoxDecoration(
            color: on ? C.ink : Colors.white,
            borderRadius: BorderRadius.circular(999),
            border: Border.all(color: on ? C.ink : C.border),
          ),
          child: Text(t, style: T.s(13, 18, w: on ? FontWeight.w600 : FontWeight.w500, c: on ? Colors.white : C.sub)),
        ),
      );
}

String _md(DateTime d) => '${d.month}월 ${d.day}일';

class _LinePainter extends CustomPainter {
  _LinePainter(this.pts);
  final List<int> pts;
  @override
  void paint(Canvas canvas, Size s) {
    const pm = 5.0;
    final grid = Paint()..color = C.line;
    for (var v = 0; v <= 5; v++) {
      final y = s.height - 12 - v / pm * (s.height - 28);
      canvas.drawLine(Offset(10, y), Offset(s.width - 10, y), grid);
    }
    final xy = [
      for (var i = 0; i < pts.length; i++) Offset(10 + i * (s.width - 20) / (pts.length - 1), s.height - 12 - pts[i] / pm * (s.height - 28))
    ];
    final area = Path()..moveTo(xy.first.dx, xy.first.dy);
    for (final p in xy.skip(1)) {
      area.lineTo(p.dx, p.dy);
    }
    final line = Path.from(area);
    area
      ..lineTo(s.width - 10, s.height - 12)
      ..lineTo(10, s.height - 12)
      ..close();
    canvas.drawPath(area, Paint()..color = const Color(0x1AE8833A));
    canvas.drawPath(line, Paint()
      ..color = const Color(0xFFE8833A)
      ..style = PaintingStyle.stroke
      ..strokeWidth = 2
      ..strokeJoin = StrokeJoin.round);
    for (final p in xy) {
      canvas.drawCircle(p, 3, Paint()..color = Colors.white);
      canvas.drawCircle(p, 3, Paint()
        ..color = const Color(0xFFE8833A)
        ..style = PaintingStyle.stroke
        ..strokeWidth = 1.5);
    }
  }

  @override
  bool shouldRepaint(_LinePainter o) => o.pts != pts;
}

class _RingPainter extends CustomPainter {
  _RingPainter(this.v);
  final double v;
  @override
  void paint(Canvas canvas, Size s) {
    final r = Rect.fromCircle(center: s.center(Offset.zero), radius: s.width / 2 - 7);
    canvas.drawArc(r, 0, math.pi * 2, false, Paint()
      ..color = C.goodBg
      ..style = PaintingStyle.stroke
      ..strokeWidth = 13);
    canvas.drawArc(r, -math.pi / 2, math.pi * 2 * v, false, Paint()
      ..color = C.good
      ..style = PaintingStyle.stroke
      ..strokeWidth = 13
      ..strokeCap = StrokeCap.round);
  }

  @override
  bool shouldRepaint(_RingPainter o) => o.v != v;
}
