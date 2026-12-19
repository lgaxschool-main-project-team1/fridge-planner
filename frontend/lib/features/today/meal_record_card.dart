import 'package:flutter/material.dart';

import '../../app/app_model.dart';
import '../../core/api.dart';
import '../../core/art.dart';
import '../../core/theme.dart';
import '../../core/widgets.dart';
import '../../data/job_backend.dart';
import '../../data/meal_record_models.dart';
import '../dinner/photo_picker.dart';
import '../jobs/job_runner.dart';

/// HTML afterCard — 아이별 식후 기록(그래프 B, #212).
/// confirm_meal(먹었어요?) → submit_plate_image(선택) → confirm_taste(부모, 알고 자발적으로 맛봄)
/// B1(식후 확인) 작업이 만료됐을 때의 (제목, 안내). 작업 만료만 단정하고, 끼니 상태는 접시 달력의 그날 기록([day])으로 말한다.
/// 다른 계획으로 저장된 기록(confirmed·not_eaten)은 서버가 보존하므로 미확인이라고 하지 않는다(expire_meals, PR 303 리뷰).
(String, String) expiredMealRecordText(String name, PlateDay? day) {
  const lead = '이 식후 확인의 응답 기한(다음날 12시)이 지났어요.';
  return switch (day?.mealStatus) {
    'confirmed' => ('$name · 응답 기한이 지났어요', '$lead 이 날 저녁은 먹었다고 저장된 기록이 있어 그대로 두었어요.'),
    'not_eaten' => ('$name · 응답 기한이 지났어요', '$lead 이 날 저녁은 안 먹었다고 저장된 기록이 있어 그대로 두었어요.'),
    'unconfirmed' => ('$name · 기록 안 됨', '$lead 이 끼니는 미확인이라 집계(기록된 끼니 기준)에서 빠져요.'),
    _ => ('$name · 응답 기한이 지났어요', '$lead 이 날 끼니 기록은 도전 달력에서 확인할 수 있어요.'),
  };
}

/// 식후 기록 카드 머리말의 날짜: 계획 날짜가 오늘이면 '오늘 저녁', 어제면 '어제 저녁', 그 밖이면 'M월 d일 저녁'.
/// 홈의 '어제 저녁 기록' 카드에 '오늘 저녁'이 보이지 않게 한다(#328 R2 V1). 날짜가 없으면 '저녁'.
String dinnerDayLabel(String? mealDate, DateTime today) {
  final d = mealDate == null ? null : DateTime.tryParse(mealDate);
  if (d == null) return '저녁';
  final t = DateTime(today.year, today.month, today.day);
  final day = DateTime(d.year, d.month, d.day);
  final diff = t.difference(day).inDays;
  if (diff == 0) return '오늘 저녁';
  if (diff == 1) return '어제 저녁';
  return '${day.month}월 ${day.day}일 저녁';
}

class MealRecordCard extends StatefulWidget {
  const MealRecordCard({super.key, required this.jobId, required this.kid, this.vegetable, this.mealDate, this.planId, this.onFinished});

  /// 작업 상태를 받을 때마다 끝났는지(완료·실패·만료)와, 이 화면에서 방금 끝났는지를 알린다(식후 기록 화면의 완료 창).
  final void Function(bool finished, bool justNow)? onFinished;
  final String jobId;
  /// 이 식후 기록이 걸린 저녁 계획. 있으면 끝난 기록을 부모가 고칠 수 있다(meal-check, #212).
  final String? planId;
  final KidView kid;
  final String? vegetable;
  /// 계획의 식사 날짜(YYYY-MM-DD). 만료된 작업의 끼니 상태를 접시 달력에서 찾을 때 쓴다.
  final String? mealDate;
  @override
  State<MealRecordCard> createState() => _MealRecordCardState();
}

class _MealRecordCardState extends State<MealRecordCard> {
  JobRunner? _r;
  bool _uploading = false;
  String? _photoErr;

  /// 이 기록에 접시 사진을 보냈는지. 기록이 끝나면 달력에 사진이 붙을 때까지 몇 번 더 받는다.
  bool _photoSent = false;
  bool? _wasFinished;
  bool _correcting = false;
  String? _correctErr;

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    if (_r == null) {
      _r = JobRunner(AppScope.read(context).backend, widget.jobId)..addListener(_onJob);
      _r!.refresh();
    }
  }

  void _onJob() {
    if (!mounted) return;
    final s = _r!.snap;
    final fin = s?.finished;
    final views = AppScope.read(context).mealViews;
    // 이 화면에서 기록이 끝나면 홈 도장판·도전 달력·주간 균형이 서버 기록을 다시 받게 한다.
    // 만료는 작업마다 처음 볼 때 한 번만 다시 받아, 만료 카드가 만료 전에 받아 둔 달력 값으로 끼니를 말하지 않게 한다(PR 303 리뷰·후속 리뷰).
    if (s?.status == 'expired') {
      views?.refreshOnExpired(_r!.jobId);
    } else if (_wasFinished == false && fin == true) {
      views?.refresh();
      // 접시 사진은 서버의 사진 정리 작업이 끝나야 달력에 보인다(약 5분): 보일 때까지 잠시 더 받는다
      if (_photoSent) views?.refreshForPlatePhoto(widget.kid.id, widget.mealDate);
    }
    if (fin != null) widget.onFinished?.call(fin, _wasFinished == false && fin);
    if (fin != null) _wasFinished = fin;
    setState(() {});
  }

  @override
  void dispose() {
    _r?.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final m = AppScope.of(context);
    final r = _r!;
    final s = r.snap;
    final name = widget.kid.name;
    final veg = widget.vegetable;
    Widget head(String eyebrow, String title) => Row(children: [
          Avatar(widget.kid.avatar, size: 52),
          const SizedBox(width: 14),
          Expanded(
            child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
              Text(eyebrow, style: T.s(15, 22.5, w: FontWeight.w500, c: C.body)),
              Text(title, style: T.t18),
            ]),
          ),
        ]);

    if (s == null) {
      return CardBox(child: r.error == null ? const Center(child: CircularProgressIndicator(color: C.ink)) : Text(r.error!.userMessage, style: T.c13m));
    }
    if (s.inProgress) {
      return CardBox(child: Row(children: [const SizedBox(width: 20, height: 20, child: CircularProgressIndicator(strokeWidth: 2, color: C.ink)), const SizedBox(width: 12), Text('$name 기록을 저장하고 있어요', style: T.c13m)]));
    }
    if (s.status == 'expired') {
      // 작업이 만료돼도 같은 아이·날짜에 다른 계획으로 저장된 기록이 있으면 서버가 보존한다(expire_meals, PR 303 리뷰).
      // 작업 상태만 단정하고, 끼니 상태는 만료를 본 뒤 새로 받은 접시 달력 값으로만 말한다.
      // 다시 받는 중이거나 실패했으면(이전 값이 남아 있어도) 작업 기한만 안내한다(PR 303 리뷰).
      final views = m.mealViews;
      final date = widget.mealDate;
      if (views == null || date == null) return _expiredCard(head, name, null);
      final month = date.substring(0, 7);
      return ListenableBuilder(
        listenable: views,
        builder: (context, _) {
          views.ensurePlate(widget.kid.id, month);
          return _expiredCard(head, name, views.freshPlate(widget.kid.id, month)?.day(date));
        },
      );
    }
    if (s.status == 'completed' || s.status == 'failed') {
      final res = s.result ?? const {};
      // 서버 결과는 meal_status(confirmed·not_eaten·unconfirmed)로 먹음 여부를 준다(graph_b meal_record_result)
      final notEaten = res['meal_status'] == 'not_eaten';
      final tasted = res['tasted_knowingly'];
      final String msg;
      if (s.status == 'failed') {
        msg = '기록을 마치지 못했어요. 잠시 후 다시 확인해 주세요.';
      } else if (res['record_preserved'] == true) {
        // 기한 처리에서 이미 확인된 기록이 있으면 덮어쓰지 않는다(deadline_passed와 함께 온다)
        msg = '이미 확인된 기록을 그대로 두었어요.';
      } else if (res['deadline_passed'] == true) {
        msg = '기한이 지나 먹은 것까지만 기록했어요(맛봄은 미확인).';
      } else if (notEaten) {
        msg = '괜찮아요. 다음에 또 기회가 있어요.';
      } else if (tasted == true) {
        msg = '$name${josaIGa(name)} ${veg ?? '채소'}${josaEulReul(veg ?? '채소')} 스스로 맛봤어요. 도전 달력에 도장을 찍었어요.';
      } else if (tasted == false) {
        msg = '먹은 것만 기록했어요. 다음에 또 한 입 도전해 봐요.';
      } else {
        msg = '저녁 기록을 저장했어요.';
      }
      return CardBox(
        child: Column(children: [
          Text(s.status == 'failed' ? '기록하지 못했어요' : '기록했어요', style: T.t18),
          const SizedBox(height: 4),
          Text(msg, textAlign: TextAlign.center, style: T.c13m),
          if (r.backend.isMock) ...[const SizedBox(height: 8), const SourceBadge(SourceKind.mock)],
          ..._correction(m),
        ]),
      );
    }
    final err = r.error;
    Widget errBox() => err == null
        ? const SizedBox.shrink()
        : Padding(padding: const EdgeInsets.only(top: 10), child: Text(err.userMessage, style: T.s(14, 20, c: C.redDeep)));
    if (r.deadlinePassed) {
      // 기한은 지났고 서버 만료 처리가 아직이다. 결과(B1 만료, B2·B5 저장된 식사)는 다시 조회해서 보여 준다.
      // '새로 확인' 조회가 실패하면 그 오류도 함께 보여 준다(PR 303 리뷰).
      return CardBox(child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        head('식후 기록', '$name · 응답 기한이 지났어요'),
        const SizedBox(height: 8),
        Text('기록 결과를 정리하고 있어요. 잠시 뒤 새로 확인해 주세요.', style: T.c13m),
        if (err != null && err.code != 'DEADLINE_PASSED') errBox(),
        const SizedBox(height: 12),
        Btn('새로 확인', sec: true, height: 44, fontSize: 15, radius: 12, onTap: r.refresh),
      ]));
    }
    final p = s.pending ?? const {};

    switch (s.pendingType) {
      case 'confirm_meal':
        return CardBox(
          child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            head('${dinnerDayLabel(widget.mealDate, m.today)} · ${(p['menu'] as Map?)?['name'] ?? ''}', '$name${josaIGa(name)} 저녁을 먹었나요?'),
            const SizedBox(height: 12),
            Row(children: [
              Expanded(child: OptBtn('먹었어요', onTap: r.sending ? null : () => r.respond('confirm_meal', {'ate': true}))),
              const SizedBox(width: 8),
              Expanded(child: OptBtn('안 먹었어요', onTap: r.sending ? null : () => r.respond('confirm_meal', {'ate': false}))),
            ]),
            errBox(),
          ]),
        );
      case 'submit_plate_image':
        final issues = [for (final i in (p['issues'] as List? ?? const [])) '$i'];
        return CardBox(
          child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            head('선택 · 남은 기회 ${p['attempts_left'] ?? '-'}번', '접시 사진을 남길까요?'),
            const SizedBox(height: 8),
            Text('사진은 선택이에요. 아이 얼굴이 나오지 않게 접시만 찍어 주세요.', style: T.c13m),
            if (issues.isNotEmpty || _photoErr != null) ...[
              const SizedBox(height: 8),
              Container(
                padding: const EdgeInsets.all(12),
                decoration: BoxDecoration(color: C.warnBg, borderRadius: BorderRadius.circular(12)),
                child: Text(_photoErr ?? plateIssueText(issues), style: T.s(14, 20, c: C.redDeep)),
              ),
            ],
            const SizedBox(height: 12),
            Row(children: [
              Expanded(child: Btn('사진 올리기', icon: 'cam', height: 48, fontSize: 15, radius: 14, busy: _uploading, onTap: () => _photo(m, s.version))),
              const SizedBox(width: 8),
              Expanded(
                  child: Btn('건너뛰기',
                      sec: true, height: 48, fontSize: 15, radius: 14, onTap: r.sending ? null : () => r.respond('submit_plate_image', {'image_id': null}))),
            ]),
            errBox(),
          ]),
        );
      case 'confirm_taste':
        final v = '${p['vegetable'] ?? veg ?? '채소'}';
        final ps = p['plate_state'];
        final canAnswer = m.isDemo || m.session.isParent;
        return CardBox(
          child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            head('한 입 도전 · 부모 확인', '$name${josaIGa(name)} $v${josaEulReul(v)} 알고 스스로 맛봤나요?'),
            if (ps != null) ...[
              const SizedBox(height: 8),
              Text('참고 · ${_plateText('$ps')} (맛봄 판단에는 쓰지 않아요)', style: T.c12m),
            ],
            const SizedBox(height: 12),
            if (!canAnswer)
              Text('맛봄 확인은 부모가 해요', style: T.c13m)
            else
              Row(children: [
                Expanded(child: OptBtn('맛봤어요', onTap: r.sending ? null : () => _taste(m, true))),
                const SizedBox(width: 8),
                Expanded(child: OptBtn('안 맛봤어요', onTap: r.sending ? null : () => _taste(m, false))),
              ]),
            errBox(),
          ]),
        );
    }
    return CardBox(child: Text('확인 종류: ${s.pendingType}', style: T.c13m));
  }

  Widget _expiredCard(Widget Function(String, String) head, String name, PlateDay? day) {
    final (title, body) = expiredMealRecordText(name, day);
    return CardBox(child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
      head('식후 기록', title),
      const SizedBox(height: 8),
      Text(body, style: T.c13m),
      ..._correction(AppScope.read(context)),
    ]));
  }

  /// 끝난 기록(완료·실패·만료)을 부모가 다시 여는 버튼(#212, R6 #273). 실연동 부모이고 계획을 알 때만 보인다.
  /// 서버가 새 작업을 만들면 이 카드가 그 작업으로 이어서 묻는다. 이미 저장된 기록은 새 답을 받을 때까지 그대로다.
  List<Widget> _correction(AppModel m) {
    final backend = _r!.backend;
    if (widget.planId == null || m.isDemo || !m.session.isParent || backend is! MealCheckStart) return const [];
    return [
      const SizedBox(height: 12),
      SizedBox(
        width: double.infinity,
        child: Btn('기록 고치기', sec: true, height: 44, fontSize: 15, radius: 12, busy: _correcting, onTap: _correcting ? null : () => _correct(backend as MealCheckStart)),
      ),
      const SizedBox(height: 6),
      Text('다시 답하면 그 내용으로 바뀌어요. 내일 낮 12시까지 답해 주세요.', style: T.c12m),
      if (_correctErr != null) Padding(padding: const EdgeInsets.only(top: 8), child: Text(_correctErr!, style: T.s(14, 20, c: C.redDeep))),
    ];
  }

  Future<void> _correct(MealCheckStart backend) async {
    final old = _r!;
    setState(() {
      _correcting = true;
      _correctErr = null;
    });
    try {
      final id = await backend.startMealCheck(widget.planId!, widget.kid.id, old.jobId);
      if (!mounted) return;
      old
        ..removeListener(_onJob)
        ..dispose();
      _wasFinished = null;
      _r = JobRunner(old.backend, id)..addListener(_onJob);
      // 같은 계획을 보여 주는 다른 화면(홈 ↔ 저녁 이력)도 새 작업을 쓰게 한다(PR 333 리뷰)
      AppScope.read(context).dinner.mealJobChanged(widget.planId!, widget.kid.id, id);
      await _r!.refresh();
    } on ApiException catch (e) {
      if (mounted) setState(() => _correctErr = e.userMessage);
    } finally {
      if (mounted) setState(() => _correcting = false);
    }
  }

  Future<void> _taste(AppModel m, bool v) async {
    final ok = await _r!.respond('confirm_taste', {'tasted_knowingly': v});
    if (ok && m.isDemo) m.challenge.setToday(v, kidId: widget.kid.id);
  }

  Future<void> _photo(AppModel m, int version) async {
    final file = await pickPhoto(context, note: '아이 얼굴이 나오면 저장하지 않고 다시 찍어 달라고 안내해요');
    if (file == null || !mounted) return;
    setState(() {
      _uploading = true;
      _photoErr = null;
    });
    try {
      final id = await m.backend.uploadImage('plate_after', file, 'plate:${widget.jobId}:$version:${file.path}');
      final sent = await _r!.respond('submit_plate_image', {'image_id': id}, onlyVersion: version);
      if (sent) _photoSent = true;
      if (!sent && _r!.error == null) showToast('그사이 기록 단계가 바뀌어 이 사진은 보내지 않았어요');
    } on ApiException catch (e) {
      if (mounted) setState(() => _photoErr = photoRejectMessage(e));
    }
    if (mounted) setState(() => _uploading = false);
  }

  /// plate_state는 참고 표시만(#159·#212)
  String _plateText(String ps) => switch (ps) {
        'unchanged' => '사진에서 접시가 처음과 비슷해 보여요',
        'reduced' => '사진에서 음식이 줄어 보여요',
        'almost_none' => '사진에서 음식이 거의 남지 않아 보여요',
        _ => '사진으로 판단하기 어려워요',
      };
}
