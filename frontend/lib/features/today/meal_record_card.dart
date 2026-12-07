import 'package:flutter/material.dart';

import '../../app/app_model.dart';
import '../../core/api.dart';
import '../../core/art.dart';
import '../../core/theme.dart';
import '../../core/widgets.dart';
import '../../data/job_backend.dart';
import '../dinner/photo_picker.dart';
import '../jobs/job_runner.dart';

/// HTML afterCard — 아이별 식후 기록(그래프 B, #212).
/// confirm_meal(먹었어요?) → submit_plate_image(선택) → confirm_taste(부모, 알고 자발적으로 맛봄)
class MealRecordCard extends StatefulWidget {
  const MealRecordCard({super.key, required this.jobId, required this.kid, this.vegetable});
  final String jobId;
  final KidView kid;
  final String? vegetable;
  @override
  State<MealRecordCard> createState() => _MealRecordCardState();
}

class _MealRecordCardState extends State<MealRecordCard> {
  JobRunner? _r;
  bool _uploading = false;
  String? _photoErr;
  bool? _wasFinished;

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
    final fin = _r!.snap?.finished;
    // 이 화면에서 기록이 끝나면 홈 도장판·도전 달력·주간 균형이 서버 기록을 다시 받게 한다
    if (_wasFinished == false && fin == true) AppScope.read(context).mealViews?.refresh();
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
      return CardBox(child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        head('식후 기록', '$name · 기록 안 됨'),
        const SizedBox(height: 8),
        Text('응답 기한(다음날 12시)이 지나 미확인으로 남았어요. 집계는 기록된 끼니 기준이라 빠져요.', style: T.c13m),
      ]));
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
        ]),
      );
    }
    if (r.deadlinePassed) {
      // 기한은 지났고 서버 만료 처리가 아직이다. 결과(B1 미확인, B2·B5 저장된 식사)는 다시 조회해서 보여 준다.
      return CardBox(child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        head('식후 기록', '$name · 응답 기한이 지났어요'),
        const SizedBox(height: 8),
        Text('기록 결과를 정리하고 있어요. 잠시 뒤 새로 확인해 주세요.', style: T.c13m),
        const SizedBox(height: 12),
        Btn('새로 확인', sec: true, height: 44, fontSize: 15, radius: 12, onTap: r.refresh),
      ]));
    }
    final p = s.pending ?? const {};
    final err = r.error;
    Widget errBox() => err == null
        ? const SizedBox.shrink()
        : Padding(padding: const EdgeInsets.only(top: 10), child: Text(err.userMessage, style: T.s(14, 20, c: C.redDeep)));

    switch (s.pendingType) {
      case 'confirm_meal':
        return CardBox(
          child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            head('오늘 저녁 · ${(p['menu'] as Map?)?['name'] ?? ''}', '$name${josaIGa(name)} 저녁을 먹었나요?'),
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
