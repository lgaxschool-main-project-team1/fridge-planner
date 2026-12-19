// 식후 기록(도전 채소 맛봄) 다시 묻기.
// - 오늘 저녁: 승인한 메뉴로 요리를 시작하고 2시간이 지난 뒤 앱에 들어오면(처음 켤 때·다시 앞으로 올 때) 작은 창으로 묻는다.
// - 어제 저녁: 기록 기한(다음 날 12시) 안이면 다음에 앱에 들어올 때 묻는다.
// - 기록이 이미 끝났거나(작업이 응답 대기가 아님) 부모가 '나중에'를 누르면 2시간 동안 다시 묻지 않는다.
// 휴대폰 알림(푸시)은 쓰지 않는다: 알림 권한·패키지가 새로 필요해 앱 안 팝업으로 대신한다.
import 'package:flutter/material.dart';
import 'package:shared_preferences/shared_preferences.dart';

import '../../app/app_model.dart';
import '../../core/theme.dart';
import '../../core/widgets.dart';
import '../../data/models.dart';
import '../family/onboarding_steps.dart' show Confetti;
import 'meal_record_card.dart';

/// 요리를 시작한 시각(계획별)
String cookStartedKey(String planId) => 'cook_started_at:$planId';

/// '나중에'를 누른 뒤 다시 묻지 않을 때까지(가구 공통)
const mealNudgeSnoozeKey = 'meal_nudge_snooze_until';

/// 요리를 시작한 뒤 식후 기록을 묻기까지
const mealNudgeDelay = Duration(hours: 2);

Future<void> markCookStarted(SharedPreferences prefs, String planId, DateTime now) async {
  // 처음 시작한 시각만 남긴다(요리 화면을 다시 열어도 2시간을 새로 세지 않는다)
  if (prefs.getInt(cookStartedKey(planId)) != null) return;
  await prefs.setInt(cookStartedKey(planId), now.millisecondsSinceEpoch);
}

DateTime? cookStartedAt(SharedPreferences prefs, String planId) {
  final v = prefs.getInt(cookStartedKey(planId));
  return v == null ? null : DateTime.fromMillisecondsSinceEpoch(v);
}

/// 지금 식후 기록을 물을 계획(true면 어제 저녁). 없으면 null.
/// 어제 저녁(기록 기한 안)을 먼저, 오늘 저녁은 요리를 시작하고 [mealNudgeDelay]가 지난 뒤에만 묻는다.
(DinnerPlanDetail, bool)? mealNudgePlan({
  required DinnerPlanDetail? today,
  required DinnerPlanDetail? yesterday,
  required DateTime? Function(String planId) cookStarted,
  required DateTime now,
  DateTime? snoozeUntil,
}) {
  if (snoozeUntil != null && now.isBefore(snoozeUntil)) return null;
  if (yesterday != null && yesterday.mealRecordJobs.isNotEmpty) return (yesterday, true);
  if (today != null && today.mealRecordJobs.isNotEmpty) {
    final started = cookStarted(today.planId);
    if (started != null && now.difference(started) >= mealNudgeDelay) return (today, false);
  }
  return null;
}

/// 조건이 맞고 아직 기록하지 않은 아이가 있으면 작은 창으로 식후 기록을 권한다(부모만).
Future<void> maybeShowMealNudge(BuildContext context, AppModel m, {DateTime? now}) async {
  if (!m.isDemo && !m.session.isParent) return;
  final prefs = m.session.prefs;
  final at = now ?? DateTime.now();
  final snooze = prefs.getInt(mealNudgeSnoozeKey);
  final pick = mealNudgePlan(
    today: m.dinner.plan,
    yesterday: m.dinner.yesterdayPlan,
    cookStarted: (id) => cookStartedAt(prefs, id),
    now: at,
    snoozeUntil: snooze == null ? null : DateTime.fromMillisecondsSinceEpoch(snooze),
  );
  if (pick == null) return;
  final (plan, yesterday) = pick;
  // 응답을 기다리는(아직 기록하지 않은) 아이만
  final waiting = <String>[];
  for (final (childId, jobId) in plan.mealRecordJobs) {
    try {
      final s = await m.backend.job(jobId);
      if (s.status == 'needs_input') waiting.add(childId);
    } catch (_) {
      // 조회하지 못하면 이번에는 묻지 않는다
    }
  }
  if (waiting.isEmpty || !context.mounted) return;
  final names = [for (final id in waiting) m.kids.where((k) => k.id == id).firstOrNull?.name ?? '아이'];
  // 같은 창을 연달아 띄우지 않도록 먼저 미뤄 둔다(기록하기를 누르면 기록 화면에서 이어서 한다)
  await prefs.setInt(mealNudgeSnoozeKey, at.add(mealNudgeDelay).millisecondsSinceEpoch);
  if (!context.mounted) return;
  await showModalBottomSheet<void>(
    context: context,
    backgroundColor: Colors.white,
    shape: const RoundedRectangleBorder(borderRadius: BorderRadius.vertical(top: Radius.circular(20))),
    builder: (ctx) => SafeArea(
      child: Padding(
        padding: const EdgeInsets.fromLTRB(20, 22, 20, 16),
        child: Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.stretch, children: [
          Text(yesterday ? '어제 저녁 어떠셨어요?' : '오늘 저녁 어떠셨어요?', style: T.s(20, 28, w: FontWeight.w800)),
          const SizedBox(height: 6),
          Text(mealNudgeBody(names, plan.challengeVegetable), style: T.s(15, 22, c: C.body)),
          if (yesterday) ...[const SizedBox(height: 4), Text('어제 저녁 기록은 오늘 12시까지 남길 수 있어요.', style: T.c13m)],
          const SizedBox(height: 18),
          Btn('기록하기', color: const Color(0xFFFF4237), height: 52, fontSize: 16, radius: 14, onTap: () {
            Navigator.of(ctx).pop();
            openMealRecords(context, plan);
          }),
          const SizedBox(height: 8),
          Btn('나중에', sec: true, height: 48, fontSize: 15, radius: 14, onTap: () => Navigator.of(ctx).pop()),
        ]),
      ),
    ),
  );
}

/// 팝업 본문: 아이 이름과 도전 채소로 묻는다. 맛봄은 아이가 알고 스스로 맛본 경우만 기록한다.
String mealNudgeBody(List<String> names, String? vegetable) {
  final who = names.isEmpty ? '아이' : names.join(', ');
  if (vegetable == null) return '$who${josaIGa(who)} 도전 채소를 먹었나요?';
  return '$who${josaIGa(who)} 도전 채소 $vegetable${josaEulReul(vegetable)} 먹었나요?';
}

/// 승인한 계획의 아이별 식후 기록 화면을 연다.
void openMealRecords(BuildContext context, DinnerPlanDetail plan) {
  final m = AppScope.read(context);
  Navigator.of(context).push(MaterialPageRoute<void>(builder: (_) => AppScope(model: m, child: MealRecordsScreen(plan: plan))));
}

/// 아이별 식후 기록(그래프 B: 먹었나요 → 접시 사진(선택) → 알고 스스로 맛봤나요). 홈의 카드와 같은 카드를 쓴다.
/// 이 화면에서 아이들 기록을 모두 마치면 '기록 완료' 창(폭죽)을 띄운다.
class MealRecordsScreen extends StatefulWidget {
  const MealRecordsScreen({super.key, required this.plan});
  final DinnerPlanDetail plan;

  @override
  State<MealRecordsScreen> createState() => _MealRecordsScreenState();
}

class _MealRecordsScreenState extends State<MealRecordsScreen> {
  final Map<String, bool> _finished = {};
  bool _shown = false;

  void _onFinished(String childId, bool finished, bool justNow) {
    _finished[childId] = finished;
    final all = widget.plan.mealRecordJobs.every((j) => _finished[j.$1] == true);
    // 이 화면에서 마지막 아이 기록이 방금 끝났을 때만 한 번 띄운다
    if (!justNow || !all || _shown) return;
    _shown = true;
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (mounted) showMealRecordDone(context);
    });
  }

  @override
  Widget build(BuildContext context) {
    final m = AppScope.of(context);
    final plan = widget.plan;
    return Scaffold(
      backgroundColor: C.bg,
      body: SafeArea(
        child: Column(children: [
          const SubTop('식후 기록'),
          Expanded(
            child: ListView(padding: const EdgeInsets.fromLTRB(20, 8, 20, 24), children: [
              Text('오늘 저녁 어떠셨어요?', style: T.s(20, 28, w: FontWeight.w800)),
              for (final (childId, jobId) in plan.mealRecordJobs) ...[
                const SizedBox(height: 12),
                MealRecordCard(
                  key: ValueKey('record:$childId'),
                  jobId: jobId,
                  kid: m.kids.where((k) => k.id == childId).firstOrNull ?? KidView(childId, '아이', 'kid'),
                  vegetable: plan.challengeVegetable,
                  mealDate: plan.mealDate,
                  planId: plan.planId,
                  onFinished: (fin, justNow) => _onFinished(childId, fin, justNow),
                ),
              ],
              const SizedBox(height: 16),
              Btn('홈으로', sec: true, height: 48, fontSize: 15, radius: 14, onTap: () => _home(context, m)),
            ]),
          ),
        ]),
      ),
    );
  }
}

void _home(BuildContext context, AppModel m, [int tab = 0]) {
  Navigator.of(context).popUntil((r) => r.isFirst);
  m.setTab(tab);
}

const _doneRed = Color(0xFFFF4237);

/// 식후 기록을 모두 마쳤을 때: 웃는 얼굴과 '기록 완료' 말풍선, 짧고 낮은 폭죽.
/// [기록 고치기]는 창을 닫아 카드의 '기록 고치기'로 다시 답하게 한다.
Future<void> showMealRecordDone(BuildContext context) {
  final m = AppScope.read(context);
  return showGeneralDialog<void>(
    context: context,
    barrierDismissible: true,
    barrierLabel: '기록 완료 닫기',
    barrierColor: const Color(0x99000000),
    transitionDuration: const Duration(milliseconds: 180),
    pageBuilder: (ctx, _, _) => Stack(children: [
      const Positioned.fill(
        child: IgnorePointer(child: Confetti(count: 80, power: 0.6, duration: Duration(milliseconds: 1100))),
      ),
      Center(
        child: Padding(
          padding: const EdgeInsets.symmetric(horizontal: 24),
          child: Material(
            type: MaterialType.transparency,
            child: Column(mainAxisSize: MainAxisSize.min, children: [
              Stack(clipBehavior: Clip.none, alignment: Alignment.topCenter, children: [
                Container(
                  margin: const EdgeInsets.only(top: 44),
                  padding: const EdgeInsets.fromLTRB(22, 70, 22, 22),
                  decoration: BoxDecoration(color: Colors.white, borderRadius: BorderRadius.circular(20)),
                  child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
                    Text('도전 채소를 기록했어요!', textAlign: TextAlign.center, style: T.s(24, 32, w: FontWeight.w800, ls: -0.4)),
                    const SizedBox(height: 40),
                    Btn('홈으로', color: _doneRed, height: 54, fontSize: 17, radius: 14, onTap: () {
                      Navigator.of(ctx).pop();
                      _home(context, m);
                    }),
                    const SizedBox(height: 10),
                    Tap(
                      label: '기록 고치기',
                      onTap: () => Navigator.of(ctx).pop(),
                      child: Container(
                        height: 54,
                        alignment: Alignment.center,
                        decoration: BoxDecoration(
                          borderRadius: BorderRadius.circular(14),
                          border: Border.all(color: _doneRed, width: 1.4),
                        ),
                        child: Text('기록 고치기', style: T.s(17, 22, w: FontWeight.w700, c: _doneRed)),
                      ),
                    ),
                  ]),
                ),
                const Positioned(top: -6, child: _DoneFace()),
              ]),
              const SizedBox(height: 18),
              Tap(
                label: '도전 달력 바로가기',
                onTap: () {
                  Navigator.of(ctx).pop();
                  _home(context, m, AppModel.challengeTab);
                },
                child: Text.rich(
                  TextSpan(text: '도전 달력에 도장이 찍혔는지 확인해 보세요! ', style: T.s(15, 22, c: Colors.white), children: [
                    TextSpan(
                      text: '바로가기',
                      style: T.s(15, 22, w: FontWeight.w800, c: Colors.white).copyWith(decoration: TextDecoration.underline, decorationColor: Colors.white),
                    ),
                  ]),
                  textAlign: TextAlign.center,
                ),
              ),
            ]),
          ),
        ),
      ),
    ]),
  );
}

/// '기록 완료' 말풍선과 윙크하는 빨간 얼굴
class _DoneFace extends StatelessWidget {
  const _DoneFace();

  @override
  Widget build(BuildContext context) => Column(mainAxisSize: MainAxisSize.min, children: [
        Container(
          padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 6),
          decoration: BoxDecoration(color: const Color(0xFFFF5A4E), borderRadius: BorderRadius.circular(999)),
          child: Text('기록 완료', style: T.s(14, 19, w: FontWeight.w800, c: Colors.white)),
        ),
        CustomPaint(size: const Size(14, 7), painter: _BubbleTail()),
        const SizedBox(height: 2),
        const SizedBox(width: 92, height: 76, child: CustomPaint(painter: _FacePainter())),
      ]);
}

class _BubbleTail extends CustomPainter {
  @override
  void paint(Canvas canvas, Size size) {
    final p = Path()
      ..moveTo(0, 0)
      ..lineTo(size.width, 0)
      ..lineTo(size.width / 2, size.height)
      ..close();
    canvas.drawPath(p, Paint()..color = const Color(0xFFFF5A4E));
  }

  @override
  bool shouldRepaint(_BubbleTail old) => false;
}

class _FacePainter extends CustomPainter {
  const _FacePainter();

  @override
  void paint(Canvas canvas, Size size) {
    final c = Offset(size.width / 2, size.height / 2);
    const r = 36.0;
    canvas.drawCircle(c, r, Paint()..color = const Color(0xFFFF5A4E));
    final ink = Paint()
      ..color = const Color(0xFF1A1A1A)
      ..strokeWidth = 3.2
      ..strokeCap = StrokeCap.round
      ..style = PaintingStyle.stroke;
    // 왼쪽 눈(점), 오른쪽 눈(윙크 ^), 웃는 입
    canvas.drawCircle(c + const Offset(-11, -5), 3.4, Paint()..color = const Color(0xFF1A1A1A));
    canvas.drawPath(
      Path()
        ..moveTo(c.dx + 6, c.dy - 3)
        ..lineTo(c.dx + 11, c.dy - 8)
        ..lineTo(c.dx + 16, c.dy - 3),
      ink,
    );
    canvas.drawArc(Rect.fromCenter(center: c + const Offset(0, 4), width: 20, height: 16), 0.25, 2.64, false, ink);
    // 오른쪽 위 반짝이(네 갈래 별)
    final s = c + const Offset(r - 2, -r + 8);
    const k = 9.0;
    canvas.drawPath(
      Path()
        ..moveTo(s.dx, s.dy - k)
        ..quadraticBezierTo(s.dx, s.dy, s.dx + k, s.dy)
        ..quadraticBezierTo(s.dx, s.dy, s.dx, s.dy + k)
        ..quadraticBezierTo(s.dx, s.dy, s.dx - k, s.dy)
        ..quadraticBezierTo(s.dx, s.dy, s.dx, s.dy - k)
        ..close(),
      Paint()..color = const Color(0xFF1A1A1A),
    );
  }

  @override
  bool shouldRepaint(_FacePainter old) => false;
}
