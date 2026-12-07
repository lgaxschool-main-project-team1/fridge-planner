import 'package:flutter/material.dart';

import '../../app/app_model.dart';
import '../../core/api.dart';
import '../../core/art.dart';
import '../../core/theme.dart';
import '../../core/widgets.dart';
import '../../data/models.dart';
import 'plan_screen.dart';

/// 승인 시각(한국 시간) 'M월 D일 HH:mm'
String approvalTimeText(DateTime t) {
  final k = t.toUtc().add(const Duration(hours: 9));
  String two(int v) => v.toString().padLeft(2, '0');
  return '${k.month}월 ${k.day}일 ${two(k.hour)}:${two(k.minute)}';
}

/// 같은 식사일에 계획이 여럿이면(다시 승인) 가장 최근 승인과 이전 승인을 구분한다(#211, R6 답변).
/// 목록은 같은 날 안에서 승인 시각 최신순이다(byLatestApproval). 하나뿐이면 null.
String? sameDayLabel(List<DinnerPlanItem> items, int i) {
  final date = items[i].mealDate;
  if (items.where((x) => x.mealDate == date).length < 2) return null;
  return items.indexWhere((x) => x.mealDate == date) == i ? '최근 승인' : '이전 승인';
}

/// 저녁 계획 이력(GET /households/{hid}/dinner-plans, #211). 식사일 최신순(같은 날은 승인 시각 최신순), 20개씩 '더 보기'.
class PlanHistoryScreen extends StatefulWidget {
  const PlanHistoryScreen({super.key});
  @override
  State<PlanHistoryScreen> createState() => _PlanHistoryScreenState();
}

class _PlanHistoryScreenState extends State<PlanHistoryScreen> {
  final List<DinnerPlanItem> _items = [];
  String? _cursor;
  bool _done = false, _loading = false, _opening = false;
  ApiException? _err;

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    if (_items.isEmpty && !_loading && !_done) _more();
  }

  Future<void> _more() async {
    if (_loading || _done) return; // 같은 커서로 두 번 조회하지 않게
    setState(() {
      _loading = true;
      _err = null;
    });
    try {
      final (items, next) = await AppScope.read(context).backend.planPage(cursor: _cursor);
      _items.addAll(items);
      _cursor = next;
      _done = next == null;
    } on ApiException catch (e) {
      _err = e;
    }
    if (mounted) setState(() => _loading = false);
  }

  Future<void> _open(DinnerPlanItem it) async {
    if (_opening) return;
    final m = AppScope.read(context);
    setState(() => _opening = true);
    try {
      final plan = await m.backend.plan(it.planId);
      if (mounted) {
        await Navigator.of(context).push(MaterialPageRoute(builder: (_) => AppScope(model: m, child: PlanScreen(plan: plan, fromHistory: true))));
      }
    } on ApiException catch (e) {
      showToast(e.status == 404 ? '이 계획을 찾을 수 없어요' : e.userMessage);
    }
    if (mounted) setState(() => _opening = false);
  }

  @override
  Widget build(BuildContext context) {
    final m = AppScope.of(context);
    return Scaffold(
      backgroundColor: C.bg,
      body: SafeArea(
        child: Column(children: [
          SubTop('지난 저녁', trailing: SizedBox(width: 44, child: Center(child: SourceBadge(m.backend.isMock ? SourceKind.mock : SourceKind.live, text: m.backend.isMock ? '시연' : '서버')))),
          Expanded(
            child: ListView(padding: const EdgeInsets.fromLTRB(20, 8, 20, 24), children: [
              if (_items.isEmpty && _done && _err == null)
                const NoticeCard(title: '아직 승인한 저녁이 없어요', body: '오늘 저녁을 승인하면 여기에 차곡차곡 쌓여요.'),
              if (_items.isNotEmpty)
                CardBox(
                  padding: const EdgeInsets.fromLTRB(20, 4, 20, 4),
                  child: Column(children: [
                    for (var i = 0; i < _items.length; i++)
                      Tap(
                        label: '${_items[i].mealDate} ${_items[i].menuName}',
                        onTap: () => _open(_items[i]),
                        child: Container(
                          padding: const EdgeInsets.symmetric(vertical: 12),
                          decoration: BoxDecoration(border: i == 0 ? null : const Border(top: BorderSide(color: C.line))),
                          child: Row(children: [
                            Plate(paletteFor(_items[i].menuName), size: 44),
                            const SizedBox(width: 12),
                            Expanded(
                              child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                                Text(_items[i].menuName, style: T.t16),
                                Text('${_items[i].mealDate}${_items[i].status == 'substitute' ? ' · 대체 상품' : ''}', style: T.c12m),
                                if (_items[i].approvedAt != null) Text('승인 ${approvalTimeText(_items[i].approvedAt!)}', style: T.c12m),
                              ]),
                            ),
                            if (sameDayLabel(_items, i) case final label?) ...[
                              Pill(label, kind: label == '최근 승인' ? ChipKind.good : ChipKind.plain, height: 26, fontSize: 12),
                              const SizedBox(width: 6),
                            ],
                            const Ic('chev', size: 18, color: C.disabled),
                          ]),
                        ),
                      ),
                  ]),
                ),
              if (_err != null) ...[
                const SizedBox(height: 12),
                NoticeCard(
                  title: '목록을 불러오지 못했어요',
                  body: _err!.code == 'DINNER_PLAN_DATA_INVALID' ? '저장된 계획을 읽을 수 없어요. 요청 ID: ${_err!.requestId ?? '-'}' : _err!.userMessage,
                  action: '다시 시도',
                  onAction: _more,
                  tone: ChipKind.warn,
                ),
              ],
              if (!_done && _err == null) ...[
                const SizedBox(height: 12),
                _loading
                    ? const Center(child: Padding(padding: EdgeInsets.all(12), child: CircularProgressIndicator(color: C.ink)))
                    : Btn('더 보기', sec: true, height: 48, fontSize: 15, radius: 14, onTap: _more),
              ],
            ]),
          ),
        ]),
      ),
    );
  }
}
