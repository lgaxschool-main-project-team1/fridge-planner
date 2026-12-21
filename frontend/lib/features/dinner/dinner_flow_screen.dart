import 'package:flutter/material.dart';

import '../../app/app_model.dart';
import '../../core/api.dart';
import '../../core/art.dart';
import '../../core/theme.dart';
import '../../core/widgets.dart';
import '../../data/ingredient_names.dart';
import '../../data/job_backend.dart';
import '../../data/models.dart';
import '../../data/stock_check.dart';
import '../jobs/job_runner.dart';
import 'photo_picker.dart';
import 'plan_screen.dart';
import 'side_basket.dart';
import '../today/today_screen.dart' show cookingUnconfirmed, familyCheckLabel, needsFamilyCheck;

/// 저녁 계획 작업(그래프 A)의 확인 화면. 서버의 대기 종류(pending_input.type)에 따라 화면을 고른다.
class DinnerFlowScreen extends StatelessWidget {
  const DinnerFlowScreen({super.key});

  @override
  Widget build(BuildContext context) {
    final m = AppScope.of(context);
    final d = m.dinner;
    final r = d.runner;
    final s = r?.snap;
    Widget body;
    String title = '재료 확인';
    if (r == null || s == null) {
      body = const LoadingPanel(title: '작업을 불러오고 있어요');
    } else if (!m.session.isParent && !m.isDemo && s.status == 'needs_input') {
      body = const _Pad(child: NoticeCard(title: '부모 확인을 기다리고 있어요', body: '메뉴 선택·재료 확인·승인은 부모가 해요.'));
    } else if (s.inProgress || (s.status == 'needs_input' && s.pending == null)) {
      body = const LoadingPanel(
        title: '재료와 알레르기를 확인하고 있어요',
        steps: ['급식과 겹치는지 확인', '가족 알레르기 확인', '냉장고 재료 확인'],
        done: 2,
      );
    } else if (s.status == 'needs_input') {
      final key = ValueKey('${s.jobId}:${s.version}');
      switch (s.pendingType) {
        case 'submit_fridge_image':
        case 'confirm_ingredients':
          body = CheckView(key: key, flow: d, runner: r);
        case 'choose_sides':
          title = '반찬 담기';
          body = SideBasket(
            key: key,
            pending: s.pending!,
            sending: r.sending,
            error: r.error?.userMessage,
            onContinue: (ids) => r.respond('choose_sides', {'menu_ids': ids}),
          );
        case 'choose_alternative':
          title = '대체 메뉴';
          body = _AlternativeView(key: key, flow: d, runner: r);
        case 'resolve_ingredients':
          title = '성분 확인';
          body = ResolveView(key: key, runner: r);
        case 'approve_plan':
          title = '부모 승인';
          body = _ApproveView(key: key, runner: r, isParent: m.session.isParent || m.isDemo);
        case 'choose_substitute':
        case 'approve_substitute':
          title = '대체 상품';
          body = SubstituteView(key: key, runner: r);
        case 'choose_menu':
          // 메뉴 선택은 홈 화면에서 한다.
          WidgetsBinding.instance.addPostFrameCallback((_) {
            if (context.mounted) Navigator.of(context).maybePop();
          });
          body = const SizedBox.shrink();
        default:
          body = _Pad(child: NoticeCard(title: '이 화면은 아직 준비 중이에요', body: '확인 종류: ${s.pendingType}'));
      }
    } else {
      title = '오늘 저녁';
      if (d.plan != null) {
        return PlanScreen(plan: d.plan!);
      }
      body = _Pad(child: _Finished(s: s, flow: d));
    }
    return Scaffold(
      backgroundColor: C.bg,
      body: SafeArea(
        child: Column(children: [
          SubTop(title, trailing: m.backend.isMock ? const SizedBox(width: 44, child: Center(child: SourceBadge(SourceKind.mock, text: '시연'))) : null),
          Expanded(child: body),
        ]),
      ),
    );
  }
}

class _Pad extends StatelessWidget {
  const _Pad({required this.child});
  final Widget child;
  @override
  Widget build(BuildContext context) => ListView(padding: const EdgeInsets.fromLTRB(20, 8, 20, 24), children: [child]);
}

class _Finished extends StatelessWidget {
  const _Finished({required this.s, required this.flow});
  final JobSnapshot s;
  final DinnerFlow flow;
  @override
  Widget build(BuildContext context) {
    final m = AppScope.of(context);
    if (s.result?['plan_id'] != null) {
      // 승인은 끝났음: 같은 plan_id 상세만 다시 조회한다(승인 요청은 다시 보내지 않음)
      final planId = '${s.result!['plan_id']}';
      if (flow.loadingPlan || flow.error == null) return const Center(child: CircularProgressIndicator(color: C.ink));
      return NoticeCard(
        title: '승인은 끝났는데 계획을 불러오지 못했어요',
        body: flow.error!.userMessage,
        action: '다시 불러오기',
        onAction: () => flow.loadPlan(planId),
        tone: ChipKind.warn,
      );
    }
    final held = s.resultStatus == 'held';
    return NoticeCard(
      tone: held ? ChipKind.warn : ChipKind.plain,
      title: s.status == 'expired'
          ? '확인 기한이 지났어요'
          : s.status == 'failed'
              ? '오늘 계획을 마치지 못했어요'
              : held
                  ? '오늘 계획을 보류했어요'
                  : '승인하지 않았어요',
      body: held
          ? holdBody(s.holdReason, s.result, isParent: m.isDemo || m.session.isParent, allergyUnknown: hasUnknownAllergy(m))
          : '새로 시작하면 다시 추천받을 수 있어요.',
      action: '새로 시작하기',
      onAction: () async {
        await flow.reset();
        await flow.start();
        if (context.mounted) Navigator.of(context).maybePop();
      },
      secondary: '홈으로',
      onSecondary: () => Navigator.of(context).maybePop(),
    );
  }
}

// ───────────────── 재료 확인(A5 사진 · A6 한 탭 확인) ─────────────────

/// HTML check() 화면. 사진 요청이면 '사진으로 한 번에 확인'이 주 버튼이고,
/// 질문(confirm_ingredients)이면 안 보인 재료만 큰 버튼 있어요/없어요로 답한다.
/// 아래 작은 '잘 모르겠어요'는 응답이 아니라 확인 위치 안내이고, 거기서 '이 재료 없이 추천받기'를 고를 수 있다
/// (#427 R5 결정: '없어요'로 기록하지 않고 장보기에도 넣지 않는다). 빈칸이 남으면 확정할 수 없다(#199-1).
/// 재료 확인 선택·진행 강조색(다홍)
const checkRed = Color(0xFFFF4237);

class CheckView extends StatefulWidget {
  const CheckView({super.key, required this.flow, required this.runner, this.asTab = false});
  final DinnerFlow flow;
  final JobRunner runner;
  final bool asTab;
  @override
  State<CheckView> createState() => _CheckViewState();
}

class _CheckViewState extends State<CheckView> {
  final Map<String, String> _ans = {}; // y(있어요) | n(없어요) | u(잘 모르겠어요=위치 안내) | w(이 재료 없이)
  bool _uploading = false;
  String? _photoError;

  JobSnapshot get s => widget.runner.snap!;
  bool get asking => s.pendingType == 'confirm_ingredients';
  List<Json> get asked => asking ? [for (final x in (s.pending!['items'] as List)) Json.from(x as Map)] : const [];

  @override
  Widget build(BuildContext context) {
    final f = widget.flow;
    final askedIds = {for (final a in asked) '${a['ingredient_id']}'};
    // 등록 재고 먼저(#331): 서버가 새 필드를 보내지 않으면 known·status가 비어 기존과 같다
    final stock = asking ? StockCheck.fromPending(s.pending) : const StockCheck();
    final known = [for (final k in stock.known) if (!askedIds.contains('${k['ingredient_id']}')) k];
    final knownIds = {for (final k in known) '${k['ingredient_id']}'};
    // 전체 목록: 사진 요청 때 받은 재료 + 등록 재료(표시만) + 지금 묻는 재료(수동 양념 포함)
    final all = <Json>[
      for (final r in f.fridgeRequired)
        if (!askedIds.contains('${r['ingredient_id']}') && !knownIds.contains('${r['ingredient_id']}')) r,
      ...known,
      ...asked,
    ];
    final photoConfirmed =
        asking ? {for (final r in f.fridgeRequired) '${r['ingredient_id']}'}.difference(askedIds).difference(knownIds) : <String>{};
    final settled =
        photoConfirmed.length + knownIds.length + asked.where((a) => const {'y', 'n', 'w'}.contains(_ans['${a['ingredient_id']}'])).length;
    final stockNote = stockStatusNote(stock.status);
    final total = all.length;
    final need = total - settled;
    final pantry = [for (final a in asked) if (a['pantry'] == true) a];
    final unanswered = [
      for (final item in asked)
        if (!_ans.containsKey('${item['ingredient_id']}'))
          '${item['ingredient_id']}',
    ];
    final reasonNote = asking ? confirmReasonText(s.pending!['reason']) : null;
    // 지금 확인할 재료: 화면 순서(일반 재료 → 기본 양념)에서 아직 답하지 않은 첫 재료
    String? current;
    if (asking) {
      for (final it in [...asked.where((a) => a['pantry'] != true), ...pantry]) {
        if (!const {'y', 'n', 'w'}.contains(_ans['${it['ingredient_id']}'])) {
          current = '${it['ingredient_id']}';
          break;
        }
      }
    }
    final currentInPantry = current != null && pantry.any((p) => '${p['ingredient_id']}' == current);
    final ready = asking && asked.isNotEmpty &&
        asked.every((a) => const {'y', 'n', 'w'}.contains(_ans['${a['ingredient_id']}']));
    final missingNames = [
      for (final item in asked)
        if (_ans['${item['ingredient_id']}'] == 'n') ingredientLabelOf(item),
    ];
    final omittedNames = [
      for (final item in asked)
        if (_ans['${item['ingredient_id']}'] == 'w') ingredientLabelOf(item),
    ];
    final continueLabel = switch ((ready, missingNames.isNotEmpty, omittedNames.isNotEmpty)) {
      (false, _, _) => '확인이 필요한 재료가 남았어요',
      (true, true, true) => '부족·제외 재료 확인하고 계속하기',
      (true, true, false) => '${missingNames.join('·')} 부족 확인하고 계속하기',
      (true, false, true) => '${omittedNames.join('·')} 없이 계속하기',
      (true, false, false) => '확인한 재료로 계속하기',
    };

    return Column(children: [
      Expanded(
        child: ListView(padding: const EdgeInsets.fromLTRB(20, 8, 20, 24), children: [
          CardBox(
            child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
              Row(children: [
                Plate(paletteFor(f.menuName ?? ''), size: 72),
                const SizedBox(width: 14),
                Expanded(
                  child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                    Text('오늘 저녁', style: T.s(13, 19.5, w: FontWeight.w700, c: C.blue)),
                    const SizedBox(height: 2),
                    Text(f.menuName ?? '고른 메뉴', style: T.t22),
                    if (f.menuTip != null) Text(f.menuTip!, style: T.s(15, 22.5, c: C.body)),
                  ]),
                ),
              ]),
              // 서버에 '처음 목록으로'(restore_initial)가 없어 새 추천으로 같은 후보 목록을 다시 받는다.
              // 이전 작업은 대기로 남았다가 기한에 만료된다(R5 승인, 12/14).
              Align(
                alignment: Alignment.centerRight,
                child: TextButton(
                  onPressed: widget.runner.sending ? null : () => _chooseAgain(context),
                  child: const Text('다른 메뉴 고르기'),
                ),
              ),
              const SizedBox(height: 4),
              ProgressBar(value: total == 0 ? 0 : settled / total, bg: C.beige),
              const SizedBox(height: 16),
              Container(
                padding: const EdgeInsets.only(top: 14),
                decoration: const BoxDecoration(border: Border(top: BorderSide(color: C.line))),
                child: Row(children: [
                  Expanded(
                    child: Text.rich(TextSpan(children: [
                      TextSpan(text: '확인된 재료 ', style: T.c13),
                      TextSpan(text: '$settled / $total', style: T.s(15, 22.5, w: FontWeight.w700)),
                    ])),
                  ),
                  const SizedBox(width: 8),
                  need > 0 ? Pill('$need개 확인 필요', kind: ChipKind.warn) : const Pill('모두 확인했어요', kind: ChipKind.good),
                ]),
              ),
            ]),
          ),
          const SizedBox(height: 12),
          if (!asking) _photoCard(AppScope.of(context)),
          if (stockNote != null) ...[
            NoticeCard(title: stockNote.$1, body: stockNote.$2),
            const SizedBox(height: 12),
          ],
          // 사진 확인을 못 한 이유가 있으면 그 이유로 안내하고(#210), 없으면 마지막 확인 안내를 쓴다
          if (reasonNote != null) ...[
            NoticeCard(title: reasonNote.$1, body: reasonNote.$2),
            const SizedBox(height: 12),
          ] else if (asking && s.pending!['final'] == true) ...[
            // 사진 판독 결과가 있는 재료가 하나도 없으면(사진 없이 확인하는 대체 메뉴 재료 등) 사진 문구를 쓰지 않는다(#328 R2 V1)
            NoticeCard(
                title: '마지막 확인이에요',
                body: asked.any((a) => a['source'] == 'photo' && a['status'] != null)
                    ? '사진으로 찾지 못한 재료를 직접 골라 주세요. 바로 확인하기 어려우면 \'잘 모르겠어요\'를 눌러 주세요.'
                    : '있어요/없어요를 눌러 주세요. 바로 확인하기 어려우면 \'잘 모르겠어요\'를 눌러 주세요.'),
            const SizedBox(height: 12),
          ],
          CardBox(
            padding: const EdgeInsets.fromLTRB(16, 4, 16, 6),
            // 지금 답할 재료가 있는 카드는 다홍 테두리로 보여 준다
            border: current != null && !currentInPantry ? Border.all(color: checkRed, width: 2) : null,
            child: Column(children: [
              Padding(
                padding: const EdgeInsets.fromLTRB(0, 16, 0, 4),
                child: Row(children: [
                  Text('필요한 재료', style: T.t18),
                  const Spacer(),
                  Text('${all.length}가지', style: T.s(13, 18, w: FontWeight.w600, c: C.disabled)),
                ]),
              ),
              if (asking && asked.any((item) => item['pantry'] != true))
                const Padding(
                  padding: EdgeInsets.symmetric(vertical: 8),
                  child: Text('재료마다 ‘있어요’ 또는 ‘없어요’를 눌러 주세요.'),
                ),
              // 전체 선택(#399): 아직 답하지 않은 재료만 '있어요'로 채운다. 이미 고른 답은 바꾸지 않고 자동 제출하지 않는다.
              if (unanswered.isNotEmpty)
                Padding(
                  padding: const EdgeInsets.only(top: 4, bottom: 8),
                  child: Btn(
                    '모두 있어요 (${unanswered.length}개)',
                    color: checkRed,
                    fontSize: 15,
                    onTap: widget.runner.sending ? null : () => setState(() {
                      for (final id in unanswered) {
                        _ans.putIfAbsent(id, () => 'y');
                      }
                    }),
                  ),
                ),
              for (final it in all)
                if (it['pantry'] != true || !asking || knownIds.contains('${it['ingredient_id']}'))
                  _row(it, asking, photoConfirmed, known: knownIds, current: current),
            ]),
          ),
          if (pantry.isNotEmpty) ...[
            const SizedBox(height: 12),
            CardBox(
              padding: const EdgeInsets.fromLTRB(20, 20, 20, 6),
              border: currentInPantry ? Border.all(color: checkRed, width: 2) : null,
              child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                Text('기본 양념', style: T.t18),
                const SizedBox(height: 8),
                // 양념이 하나면 묶음 줄이 아래 재료 줄과 같은 이름이라 숨긴다(#401).
                if (pantry.length > 1)
                Container(
                  padding: const EdgeInsets.symmetric(vertical: 14),
                  decoration: const BoxDecoration(border: Border(top: BorderSide(color: C.line))),
                  child: Row(children: [
                    Expanded(child: Text(pantry.map((p) => '${p['name']}').join(' · '), style: T.t16)),
                    _pill(
                      pantry.every((p) => _ans['${p['ingredient_id']}'] == 'y') ? '모두 있어요 ✓' : '모두 있어요',
                      pantry.every((p) => _ans['${p['ingredient_id']}'] == 'y'),
                      widget.runner.sending ? null : () => setState(() {
                        for (final p in pantry) {
                          _ans['${p['ingredient_id']}'] = 'y';
                        }
                      }),
                    ),
                  ]),
                ),
                for (final p in pantry) _row(p, true, const {}, compact: true, current: current),
              ]),
            ),
          ],
          // 사진 확인은 보조 선택지(#331). 이 응답에는 items를 넣지 않는다(R2 #330)
          if (stock.photoOption) ...[
            const SizedBox(height: 12),
            NoticeCard(
              title: '사진으로 확인하고 싶다면',
              body: '냉장고 사진을 찍으면 재료가 있는지 사진으로 확인해요.',
              secondary: '냉장고 사진으로 확인하기',
              onSecondary: widget.runner.sending ? null : () => widget.runner.respond('confirm_ingredients', usePhotoAnswer, onlyVersion: s.version),
            ),
          ],
          if (widget.runner.error != null && !widget.runner.error!.isTimeoutOrNetwork) ...[
            const SizedBox(height: 12),
            NoticeCard(title: widget.runner.error!.userMessage, tone: ChipKind.warn),
          ],
          if (widget.runner.error?.isTimeoutOrNetwork == true) ...[
            const SizedBox(height: 12),
            const NoticeCard(title: '응답을 받지 못했어요', body: '아래 버튼을 다시 누르면 같은 요청으로 다시 보내요(중복 반영되지 않아요).', tone: ChipKind.warn),
          ],
        ]),
      ),
      Container(
        color: C.bg,
        padding: EdgeInsets.fromLTRB(20, 12, 20, 12 + (widget.asTab ? 0 : MediaQuery.paddingOf(context).bottom)),
        child: asking
            ? Btn(
                continueLabel,
                busy: widget.runner.sending,
                onTap: ready ? _submit : null,
              )
            : Btn('냉장고 사진을 먼저 확인해 주세요', onTap: null, busy: _uploading),
      ),
    ]);
  }

  Widget _photoCard(AppModel m) {
    final p = s.pending!;
    final retake = (p['retake_count'] as num? ?? 0) > 0;
    return Padding(
      padding: const EdgeInsets.only(bottom: 12),
      child: CardBox(
        child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          if (retake) ...[
            Text('사진을 한 번 더 찍어 주세요', style: T.t18),
            const SizedBox(height: 4),
            Text(fridgeRetakeText(p['reason'], p['retake_target']), style: T.c13m),
          ],
          if (_photoError != null) ...[
            const SizedBox(height: 10),
            Container(
              padding: const EdgeInsets.all(12),
              decoration: BoxDecoration(color: C.warnBg, borderRadius: BorderRadius.circular(12)),
              child: Text(_photoError!, style: T.s(14, 20, c: C.redDeep)),
            ),
          ],
          if (retake || _photoError != null) const SizedBox(height: 16),
          Row(children: [
            Expanded(child: Btn('재료 사진 확인', icon: 'cam', height: 48, fontSize: 15, radius: 14, busy: _uploading, onTap: () => _photo(m, sample: false))),
            const SizedBox(width: 8),
            Expanded(
              child: m.backend.isMock
                  ? Btn('예시 인식 체험', color: C.beige, height: 48, fontSize: 15, radius: 14, onTap: _uploading ? null : () => _photo(m, sample: true))
                  : Btn('촬영 팁', color: C.beige, height: 48, fontSize: 15, radius: 14, onTap: _tips),
            ),
          ]),
        ]),
      ),
    );
  }

  void _tips() => showAppSheet(context, builder: (ctx) => Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.stretch, children: [
        Text('촬영 팁', style: T.t22),
        const SizedBox(height: 8),
        Text('· 냉장고 문을 활짝 열고 칸이 잘리지 않게 한 장에 담아 주세요\n· 야채칸은 열어서 찍으면 더 잘 보여요\n· 사진은 재료가 있는지만 확인해요. 신선도·소비기한은 판단하지 않아요\n· 사람 얼굴이 나오지 않게 찍어 주세요',
            style: T.c13),
        const SizedBox(height: 16),
        Btn('알겠어요', onTap: () => Navigator.pop(ctx)),
      ]));

  Future<void> _photo(AppModel m, {required bool sample}) async {
    final startVersion = s.version; // 사진을 고른 단계
    final file = sample ? null : await pickPhoto(context, note: '사진은 비공개로 저장되고 재료가 있는지만 확인해요');
    if (!mounted || (!sample && file == null)) return;
    setState(() {
      _uploading = true;
      _photoError = null;
    });
    try {
      final id = await m.backend.uploadImage('fridge', file, 'fridge:${s.jobId}:$startVersion:${file?.path ?? 'sample'}');
      final sent = await widget.runner.respond('submit_fridge_image', {'image_id': id}, onlyVersion: startVersion);
      if (!sent && widget.runner.error == null) {
        showToast('그사이 확인 단계가 바뀌어 이 사진은 보내지 않았어요. 화면을 확인해 주세요');
      } else if (sample && sent) {
        showToast('예시 사진으로 재료를 찾았어요');
      }
    } on ApiException catch (e) {
      if (mounted) setState(() => _photoError = photoRejectMessage(e));
    }
    if (mounted) setState(() => _uploading = false);
  }

  Future<void> _submit() async {
    final version = s.version;
    final items = <Json>[];
    for (final item in asked) {
      final id = item['ingredient_id'];
      switch (_ans['$id']) {
        case 'y':
          items.add({'ingredient_id': id, 'present': true});
        case 'n':
          items.add({'ingredient_id': id, 'present': false});
        case 'w':
          items.add({'ingredient_id': id, 'without': true});
        default:
          return;
      }
    }
    if (items.isEmpty) return;
    await widget.runner.respond('confirm_ingredients', {'items': items}, onlyVersion: version);
  }

  Future<void> _chooseAgain(BuildContext context) async {
    final ok = await showDialog<bool>(
      context: context,
      builder: (c) => AlertDialog(
        title: const Text('다른 메뉴를 고를까요?'),
        content: const Text('지금까지 확인한 재료는 저장되지 않아요. 추천 목록에서 다시 고를 수 있어요.'),
        actions: [
          TextButton(onPressed: () => Navigator.pop(c, false), child: const Text('계속 확인하기')),
          TextButton(onPressed: () => Navigator.pop(c, true), child: const Text('다시 고르기')),
        ],
      ),
    );
    if (ok != true) return;
    // '오늘은 도전 쉬기'로 시작했으면 다시 받을 때도 유지한다
    final skip = widget.flow.skipChallenge;
    await widget.flow.reset();
    await widget.flow.start(skipChallenge: skip);
    if (context.mounted) Navigator.of(context).maybePop();
  }

  Widget _row(Json it, bool asking, Set<String> photoConfirmed, {bool compact = false, Set<String> known = const {}, String? current}) {
    final id = '${it['ingredient_id']}';
    final name = ingredientLabelOf(it);
    final isAsked = asking && asked.any((a) => a['ingredient_id'] == id);
    final ans = _ans[id];
    final (fb, fc) = ingredientColors(name);
    final stock = StockInfo.from(it['stock']);
    // 부모가 이미 고른 재료는 고른 답으로 안내한다('아직 확인하지 않았어요'가 남지 않게, #328 R2 V1)
    final answered = isAsked
        ? switch (ans) {
            'y' => '있어요로 확인했어요',
            'n' => '없어요로 답했어요',
            'w' => '이 재료 없이 추천받아요',
            _ => null,
          }
        : null;
    final String status;
    if (answered != null) {
      status = answered;
    } else if (known.contains(id)) {
      status = stockKnownText(stock, DateTime.now());
    } else if (photoConfirmed.contains(id)) {
      status = '사진에서 확인했어요';
    } else if (!asking) {
      status = '사진 확인 전';
    } else if (stock != null) {
      status = stockAskText(stock, DateTime.now());
    } else if (it['source'] == 'manual') {
      status = it['pantry'] == true ? '기본 양념' : '사진 없이 확인해요';
    } else {
      status = switch (it['status']) {
        'uncertain' => '사진에서 잘 안 보여요',
        'not_seen' => '사진에서 찾지 못했어요',
        _ => '아직 확인하지 않았어요',
      };
    }
    final now = isAsked && id == current;
    return Container(
      // 지금 확인할 재료는 다홍 테두리와 옅은 바탕으로 강조한다
      margin: now ? const EdgeInsets.symmetric(vertical: 4) : EdgeInsets.zero,
      padding: EdgeInsets.symmetric(vertical: compact ? 10 : 12, horizontal: now ? 10 : 0),
      decoration: now
          ? BoxDecoration(color: const Color(0xFFFFF3F1), borderRadius: BorderRadius.circular(12), border: Border.all(color: checkRed, width: 1.6))
          : null,
      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        if (now)
          Padding(
            padding: const EdgeInsets.only(bottom: 6),
            child: Text('지금 확인할 재료', style: T.s(12.5, 17, w: FontWeight.w800, c: checkRed)),
          ),
        if (isAsked) ...[
          Row(children: [
            if (!compact) ...[
              _avatar(name, fb, fc),
              const SizedBox(width: 12),
            ],
            Expanded(
              child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                // 이름 옆 작은 '확인 필요' 표시, 아래에 근거(재고·사진·답)를 작은 회색으로
                Wrap(crossAxisAlignment: WrapCrossAlignment.center, spacing: 6, children: [
                  Text(name, style: T.s(compact ? 15 : 16, 22, w: FontWeight.w700)),
                  if (ans == null || ans == 'u') Text('확인 필요', style: T.s(12, 17, w: FontWeight.w700, c: C.redDeep)),
                ]),
                if (!compact) Text(status, style: T.s(12.5, 18, c: C.mute)),
              ]),
            ),
            const SizedBox(width: 6),
            KeyedSubtree(
              key: ValueKey('ingredient-present:$id'),
              child: _pill('있어요', ans == 'y', widget.runner.sending ? null : () => setState(() => _ans[id] = 'y')),
            ),
            const SizedBox(width: 6),
            _pill('없어요', ans == 'n', widget.runner.sending ? null : () => setState(() => _ans[id] = 'n')),
          ]),
          // 큰 버튼 아래 작은 보조 선택지: 누르면 확인 위치와 '이 재료 없이 추천받기'를 보여 준다.
          if (ans != 'u' && ans != 'w')
            Align(
              alignment: Alignment.centerRight,
              child: Tap(
                label: '$name 잘 모르겠어요',
                onTap: widget.runner.sending ? null : () => setState(() => _ans[id] = 'u'),
                child: Padding(
                  padding: const EdgeInsets.only(top: 4),
                  child: Text('잘 모르겠어요',
                      style: T.s(12, 17, c: C.mute).copyWith(decoration: TextDecoration.underline)),
                ),
              ),
            ),
        ] else
          Row(children: [
            if (!compact) ...[
              _avatar(name, fb, fc),
              const SizedBox(width: 12),
            ],
            Expanded(
              child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                Text(name, style: T.s(compact ? 15 : 16, 22, w: FontWeight.w700)),
                if (!compact) Text(status, style: T.s(12.5, 18, c: C.mute)),
              ]),
            ),
            if (photoConfirmed.contains(id) || known.contains(id))
              const Pill('있어요', kind: ChipKind.good),
          ]),
        if (isAsked && (ans == 'u' || ans == 'w'))
          Container(
            margin: const EdgeInsets.only(top: 10),
            padding: const EdgeInsets.all(12),
            decoration: BoxDecoration(color: C.blueBg, borderRadius: BorderRadius.circular(12)),
            child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
              Text(ans == 'w' ? '$name 없이 추천받을게요. \'없어요\'로 기록하지 않아요.' : whereToLook(name, it['retake_hint'] as Json?),
                  style: T.s(14, 20, c: C.infoChipInk)),
              const SizedBox(height: 8),
              Tap(
                label: ans == 'w' ? '다시 고르기' : '이 재료 없이 추천받기',
                onTap: widget.runner.sending ? null : () => setState(() => _ans[id] = ans == 'w' ? 'u' : 'w'),
                child: Text(ans == 'w' ? '다시 고르기' : '바로 확인하기 어려우면: 이 재료 없이 추천받기',
                    style: T.s(14, 20, w: FontWeight.w700, c: C.blue).copyWith(decoration: TextDecoration.underline)),
              ),
            ]),
          ),
      ]),
    );
  }

  /// 재료 그림: 옅은 색 동그라미 안 아이콘(가족 목록처럼)
  Widget _avatar(String name, Color bg, Color fg) => Container(
        width: 44,
        height: 44,
        decoration: BoxDecoration(color: bg, shape: BoxShape.circle),
        child: Center(child: Ic(ingredientIconFor(name), color: fg, size: 20)),
      );

  /// 있어요/없어요: 작은 회색 알약 버튼, 고르면 다홍
  Widget _pill(String t, bool on, VoidCallback? f) => Tap(
        onTap: f,
        label: t,
        child: Container(
          height: 34,
          padding: const EdgeInsets.symmetric(horizontal: 14),
          alignment: Alignment.center,
          decoration: BoxDecoration(
            color: on ? checkRed : const Color(0xFFEEF0F3),
            borderRadius: BorderRadius.circular(999),
          ),
          child: Text(t, style: T.s(14, 18, w: FontWeight.w700, c: on ? Colors.white : C.sub)),
        ),
      );
}

// ───────────────── A7 대체 메뉴·장보기 ─────────────────

/// 장보기 선택지 설명: 마지막 재료 이름의 받침에 맞춰 '을/를'을 붙인다(#328 R2 V1, 예: '다진 마늘을 사서 원래 메뉴로').
String alternativeBuyLine(List<String> names) =>
    names.isEmpty ? '필요한 재료를 사서 원래 메뉴로' : '${names.join(', ')}${josaEulReul(names.last)} 사서 원래 메뉴로';

class _AlternativeView extends StatefulWidget {
  const _AlternativeView({super.key, required this.flow, required this.runner});
  final DinnerFlow flow;
  final JobRunner runner;
  @override
  State<_AlternativeView> createState() => _AlternativeViewState();
}

class _AlternativeViewState extends State<_AlternativeView> {
  String? _sel;

  Future<void> _choose(List<Json> opts) async {
    final o = opts.firstWhere((x) => x['id'] == _sel);
    final ok = await widget.runner.respond('choose_alternative', {'option_id': _sel});
    if (ok && o['type'] == 'menu') widget.flow.switchMenu('${o['name']}', o['child_tip'] as String?);
  }
  @override
  Widget build(BuildContext context) {
    final s = widget.runner.snap!;
    final opts = [for (final o in (s.pending!['options'] as List)) Json.from(o as Map)];
    final names = {for (final r in widget.flow.fridgeRequired) '${r['ingredient_id']}': ingredientLabelOf(r)};
    return Column(children: [
      Expanded(
        child: ListView(padding: const EdgeInsets.fromLTRB(20, 8, 20, 24), children: [
          const Pill('확인 하나만 할게요', kind: ChipKind.warn),
          const SizedBox(height: 10),
          Text('없는 재료가 있어요\n어떻게 할까요?', style: T.t22),
          const SizedBox(height: 6),
          Text(
            opts.any((o) => o['type'] == 'menu') ? '다른 메뉴로 바꾸거나 사 올 수 있어요. 알레르기 조건은 바꾸지 않아요.' : '필요한 재료를 사 올 수 있어요. 알레르기 조건은 바꾸지 않아요.',
            style: T.c13m,
          ),
          const SizedBox(height: 16),
          for (final o in opts) ...[
            Tap(
              label: o['type'] == 'shopping' ? '사 올게요' : '${o['name']}',
              onTap: () => setState(() => _sel = '${o['id']}'),
              child: Container(
                padding: const EdgeInsets.all(16),
                decoration: BoxDecoration(
                  color: Colors.white,
                  borderRadius: BorderRadius.circular(16),
                  border: Border.all(color: _sel == o['id'] ? C.ink : Colors.transparent, width: 2),
                ),
                child: Row(children: [
                  o['type'] == 'shopping'
                      ? Container(
                          width: 44,
                          height: 44,
                          decoration: const BoxDecoration(color: C.goodBg2, shape: BoxShape.circle),
                          child: const Center(child: Ic('cart', color: C.good)))
                      : Plate(paletteFor('${o['name']}'), size: 44),
                  const SizedBox(width: 12),
                  Expanded(
                    child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                      Text(o['type'] == 'shopping' ? '사 올게요' : '${o['name']}', style: T.t16),
                      Text(
                        o['type'] == 'shopping'
                            ? alternativeBuyLine([for (final i in (o['items'] as List? ?? const [])) i is Map ? ingredientLabel(i['ingredient_id'], i['name'] ?? names[i['ingredient_id']]) : names['$i'] ?? ingredientLabel(i)])
                            : o['drops_sides'] == true
                                ? '메인을 바꾸면 담아 둔 반찬은 빠져요.'
                                : '${o['child_tip'] ?? ''}',
                        style: T.c13m,
                      ),
                      if (o['type'] == 'menu' && (needsFamilyCheck(o) || cookingUnconfirmed(o))) ...[
                        const SizedBox(height: 6),
                        Wrap(spacing: 4, runSpacing: 4, children: [
                          if (needsFamilyCheck(o)) const Pill(familyCheckLabel, kind: ChipKind.warn, height: 24, fontSize: 12),
                          if (cookingUnconfirmed(o)) const Pill('조리 확인 전', kind: ChipKind.pend, height: 24, fontSize: 12),
                        ]),
                      ],
                      if (o['type'] == 'menu' && (o['ask_count'] as num? ?? 0) > 0) ...[
                        const SizedBox(height: 6),
                        Pill('재료 ${o['ask_count']}개 더 확인해요', height: 24, fontSize: 12),
                      ],
                    ]),
                  ),
                ]),
              ),
            ),
            const SizedBox(height: 8),
          ],
          if (widget.runner.error != null) NoticeCard(title: widget.runner.error!.userMessage, tone: ChipKind.warn),
        ]),
      ),
      Padding(
        padding: EdgeInsets.fromLTRB(20, 12, 20, 12 + MediaQuery.paddingOf(context).bottom),
        child: Column(children: [
          Btn('이걸로 할게요', busy: widget.runner.sending, onTap: _sel == null ? null : () => _choose(opts)),
          const SizedBox(height: 4),
          TextButton(
            onPressed: widget.runner.sending
                ? null
                : () async {
                    final ok = await _confirm(context, '오늘 계획을 멈출까요?', '대체 메뉴를 고르지 않으면 오늘 계획은 보류돼요.');
                    if (ok) widget.runner.respond('choose_alternative', {'option_id': null});
                  },
            child: Text('오늘은 그만할게요', style: T.c13m),
          ),
        ]),
      ),
    ]);
  }
}

// ───────────────── A8 성분 확인 ─────────────────

class ResolveView extends StatefulWidget {
  const ResolveView({super.key, required this.runner});

  final JobRunner runner;

  @override
  State<ResolveView> createState() => _ResolveViewState();
}

class _ResolveViewState extends State<ResolveView> {
  final Map<String, String> _res = {};

  @override
  Widget build(BuildContext context) {
    final snapshot = widget.runner.snap;
    if (snapshot == null || snapshot.pendingType != 'resolve_ingredients') {
      return const SizedBox.shrink();
    }
    final items = [for (final x in snapshot.pending!['items'] as List) Json.from(x as Map)];
    final groups = <Object, List<Json>>{};
    for (final item in items) {
      final (product, hash) = _labelIdentity(item);
      final key = product != null && hash != null ? (product, hash) : item['ingredient_id'] as String;
      (groups[key] ??= []).add(item);
    }
    final hashesByProduct = <String, Set<String?>>{};
    for (final item in items) {
      final (product, hash) = _labelIdentity(item);
      if (product != null) (hashesByProduct[product] ??= {}).add(hash);
    }
    final bulk = items.where((item) {
      final (product, hash) = _labelIdentity(item);
      return hash != null && hashesByProduct[product]?.length == 1 &&
          _canConfirmMock(item) && !_needsOwnLabelCheck(item) && !_res.containsKey(item['ingredient_id']);
    }).toList();
    final unanswered = items.where((item) => !_res.containsKey(item['ingredient_id']));
    final bulkChoices = [
      // 부모가 집에 있는 제품 표시를 보고 고르는 확인(#400). 아직 고르지 않은 재료에만 적용하고 자동 제출하지 않는다.
      (
        'label_checked_ok',
        '남은 재료 모두 표시 확인했어요',
        unanswered
            .where((item) => _canDeclareLabel(item) && !_needsOwnLabelCheck(item))
            .map((item) => item['ingredient_id'] as String)
            .toList(),
      ),
      // #441: '표시 확인했어요'를 고를 수 있는 재료는 '확인 못 했어요 · 빼기'와 두 개만 둔다. '모르겠어요'는 그 밖의 재료만.
      for (final (value, label) in const [
        ('exclude', '남은 재료 모두 빼기'),
        ('unresolved', '남은 재료 모두 모르겠어요'),
      ])
        () {
          final ids = unanswered
              .where((item) => (item['allowed'] as List? ?? const []).contains(value) && (value != 'unresolved' || !_okOffered(item)))
              .toList();
          final allOk = ids.isNotEmpty && ids.every(_okOffered);
          return (
            value,
            value == 'exclude' && allOk ? '남은 재료 모두 확인 못 했어요 · 빼기' : label,
            ids.map((item) => item['ingredient_id'] as String).toList(),
          );
        }(),
    ].where((choice) => choice.$3.length > 1).toList();
    // 성분표에서 찾아볼 알레르기가 있는 재료는 묶음 표시 확인에서 빼고 하나씩 고른다(#419 R5 결정).
    final ownCheck = [
      for (final item in unanswered)
        if ((_canDeclareLabel(item) || _canConfirmMock(item)) && _needsOwnLabelCheck(item)) ingredientCheckLabelOf(item),
    ];
    final ready = items.isNotEmpty && items.every((item) => _res.containsKey(item['ingredient_id']));
    final canSendBulk = bulk.isNotEmpty &&
        _res.values.every((value) => value == 'label_checked_ok') &&
        items.every((item) => bulk.contains(item) || _res.containsKey(item['ingredient_id']));
    return Column(children: [
      Expanded(
        child: ListView(padding: const EdgeInsets.fromLTRB(20, 8, 20, 24), children: [
          Text('마지막으로 확인해 주세요', style: T.t22),
          const SizedBox(height: 6),
          // 제품 표시 확인 안내는 화면 위에 한 번만 둔다(#419). 재료 카드에는 재료와 찾아볼 알레르기만 남긴다.
          Text('집에 있는 제품 포장의 원재료·알레르기 표시를 보고 골라 주세요. 등록된 알레르기 재료는 여기서 해제할 수 없어요.', style: T.c13m),
          const SizedBox(height: 16),
          if (bulkChoices.isNotEmpty) ...[
            Text('아직 고르지 않은 재료에만 적용해요.', style: T.c13m),
            const SizedBox(height: 8),
            for (final (value, label, ids) in bulkChoices) ...[
              Btn(
                '$label (${ids.length}개)',
                sec: true,
                fontSize: 15,
                onTap: widget.runner.sending
                    ? null
                    : () => setState(() {
                          for (final id in ids) {
                            _res.putIfAbsent(id, () => value);
                          }
                        }),
              ),
              const SizedBox(height: 8),
            ],
          ],
          if (ownCheck.isNotEmpty && (bulkChoices.isNotEmpty || bulk.isNotEmpty)) ...[
            Text('성분표에서 찾아볼 알레르기가 있는 재료는 묶음에 넣지 않았어요. 하나씩 골라 주세요: ${ownCheck.join(' · ')}',
                style: T.s(13, 19, w: FontWeight.w600, c: C.ink2)),
            const SizedBox(height: 8),
          ],
          for (final group in groups.values) ...[_productCard(group), const SizedBox(height: 12)],
          if (bulk.isNotEmpty && !canSendBulk) ...[
            Text(
              '묶어서 확인할 재료: ${bulk.map(ingredientCheckLabelOf).join(' · ')}',
              style: T.c13m,
            ),
            const SizedBox(height: 8),
            Btn(
              '위 시연용 성분표를 모두 확인했어요',
              sec: true,
              onTap: widget.runner.sending
                  ? null
                  : () => setState(() {
                        for (final item in bulk) {
                          _res.putIfAbsent(item['ingredient_id'] as String, () => 'label_checked_ok');
                        }
                      }),
            ),
          ],
          if (widget.runner.error case final error?) NoticeCard(title: error.userMessage, tone: ChipKind.warn),
        ]),
      ),
      Padding(
        padding: EdgeInsets.fromLTRB(20, 12, 20, 12 + MediaQuery.paddingOf(context).bottom),
        child: Btn(
          canSendBulk
              ? '시연용 성분표 모두 확인하고 보내기'
              : ready ? '확인 보내기' : '모든 재료를 골라 주세요',
          fontSize: canSendBulk ? 15 : 17,
          busy: widget.runner.sending,
          onTap: canSendBulk
              ? () {
                  setState(() {
                    for (final item in bulk) {
                      _res[item['ingredient_id'] as String] = 'label_checked_ok';
                    }
                  });
                  _send(items, snapshot.version);
                }
              : ready ? () => _send(items, snapshot.version) : null,
        ),
      ),
    ]);
  }

  Widget _productCard(List<Json> items) {
    final (product, _) = _labelIdentity(items.first);
    final mock = product?.startsWith('mock:') == true;
    return CardBox(
      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        // 제품 ID(mock:oil 등)는 내부 값이라 보여 주지 않는다(#419). 가족 제품은 화면 위 안내 한 줄로 충분하다.
        if (product != null && !product.startsWith('family:')) ...[
          if (mock) const SourceBadge(SourceKind.teamMock, text: 'Mock 성분표'),
          Text(
            mock ? '시연용 가상 제품의 성분표예요.' : '실제 제품 성분표 증빙 등록을 준비하고 있어요.',
            style: T.c12m,
          ),
          const SizedBox(height: 8),
        ],
        for (final (index, item) in items.indexed) ...[
          if (index > 0) const Divider(),
          _ingredient(item),
        ],
      ]),
    );
  }

  Widget _ingredient(Json item) {
    final id = item['ingredient_id'] as String;
    final name = ingredientCheckLabelOf(item);
    final allowed = item['allowed'] as List? ?? const [];
    final (product, _) = _labelIdentity(item);
    final family = product?.startsWith('family:') == true;
    final (background, foreground) = ingredientColors(name);
    return Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
      Row(children: [
        Container(
          width: 40,
          height: 40,
          decoration: BoxDecoration(color: background, borderRadius: BorderRadius.circular(12)),
          child: Center(child: Ic(ingredientIconFor(name), color: foreground)),
        ),
        const SizedBox(width: 10),
        Expanded(child: Text(name, style: T.t16)),
      ]),
      const SizedBox(height: 8),
      // 가족 제품의 '아직 확인하지 않았어요'는 화면 위 안내와 겹쳐 빼고, 그 밖의 확인 사유는 그대로 보인다.
      // 같은 문장(예: 대두·밀 각각의 '모름' 확인)은 한 번만 보인다(#438 2번).
      for (final text in {
        for (final check in (item['checks'] as List? ?? const []))
          if (check is Map && !(family && check['type'] == 'label_unchecked')) _checkText(check),
      })
        Text('· $text', style: T.c13),
      if (checkAllergensText(item) case final hint?) ...[
        const SizedBox(height: 4),
        Text(hint, style: T.s(13, 19, w: FontWeight.w600, c: C.ink2)),
      ],
      if (labelToBuy(item)) ...[
        const SizedBox(height: 4),
        Text(
          '아직 사지 않은 재료라 제품 표시를 확인할 수 없어요. 이번 계획은 보류될 수 있어요. 재료를 산 뒤 포장을 보고 저녁 계획을 다시 시작해 주세요.',
          style: T.s(13, 19, w: FontWeight.w600, c: C.ink2),
        ),
      ] else if (product == null)
        Text('확인할 제품 표시를 특정할 수 없어요. 빼기 또는 모르겠어요를 골라 주세요.', style: T.c12m),
      const SizedBox(height: 12),
      Wrap(spacing: 8, runSpacing: 8, children: [
        // #441: 표시를 확인할 수 있는 재료는 '표시 확인했어요' / '확인 못 했어요 · 빼기' 두 개.
        // 포장을 보지 못한 분이 '확인'을 누르지 않게 빼기 쪽에 '확인 못 했어요'를 붙인다.
        // '모름' 가족·제품을 특정할 수 없는 재료는 '표시 확인했어요'가 없어 지금처럼 빼기·모르겠어요를 둔다.
        if (_okOffered(item)) ...[
          _choice(id, 'label_checked_ok', '표시 확인했어요'),
          if (allowed.contains('exclude')) _choice(id, 'exclude', '확인 못 했어요 · 빼기'),
        ] else ...[
          if (allowed.contains('exclude')) _choice(id, 'exclude', '이 재료 빼기'),
          if (allowed.contains('unresolved')) _choice(id, 'unresolved', '모르겠어요'),
        ],
      ]),
      if (_res[id] == 'unresolved') ...[
        const SizedBox(height: 8),
        Text('모르겠어요를 고르면 저녁 계획을 보류해요.', style: T.s(13, 19, c: C.redDeep)),
      ],
    ]);
  }

  String _checkText(Map check) => switch (check['type']) {
        'label_unchecked' => '제품 표시(성분표)를 아직 확인하지 않았어요',
        'allergy_unknown' => '${check['member_alias'] ?? '가족'}의 알레르기가 \'모름\'이라 확인이 필요해요',
        _ => '표시 정보가 서로 달라 확인이 필요해요${check['allergen'] != null ? ' (${check['allergen']})' : ''}',
      };

  Widget _choice(String id, String value, String label) {
    final selected = _res[id] == value;
    return Tap(
      onTap: widget.runner.sending ? null : () => setState(() => _res[id] = value),
      label: label,
      child: Container(
        height: 40,
        padding: const EdgeInsets.symmetric(horizontal: 14),
        decoration: BoxDecoration(
          color: selected ? C.ink : Colors.white,
          borderRadius: BorderRadius.circular(999),
          border: Border.all(color: selected ? C.ink : C.border),
        ),
        child: Center(
          widthFactor: 1,
          child: Text(label, style: T.s(14, 20, w: FontWeight.w600, c: selected ? Colors.white : C.ink)),
        ),
      ),
    );
  }

  void _send(List<Json> items, int version) {
    widget.runner.respond(
      'resolve_ingredients',
      {'items': [for (final item in items) resolutionAnswer(item, _res[item['ingredient_id']]!)]},
      onlyVersion: version,
    );
  }
}

/// 동일한 표시인지 비교할 서버 제품 ID와 해시. 충돌하거나 모호하면 제품을 단정하지 않는다.
(String?, String?) _labelIdentity(Json item) {
  final labels = (item['checks'] as List? ?? const []).whereType<Map>().where((c) => c['type'] == 'label_unchecked');
  final identities = <(String, String?)>{};
  for (final label in labels) {
    final product = label['product_id'];
    final hash = label['label_hash'];
    if (product is! String || product.trim().isEmpty) return (null, null);
    identities.add((product, hash is String && hash.trim().isNotEmpty ? hash : null));
  }
  return identities.length == 1 ? identities.single : (null, null);
}

/// 운영 제품 자료가 없을 때 서버가 이번 작업에만 붙이는 가족 제품(#400, `family:`).
/// 부모가 포장 표시를 보고 답하며, 표시 해시는 없다.
bool _canDeclareLabel(Json item) {
  final (product, _) = _labelIdentity(item);
  final checks = item['checks'] as List? ?? const [];
  return product?.startsWith('family:') == true &&
      (item['allowed'] as List? ?? const []).contains('label_checked_ok') &&
      checks.every((check) => check is Map && check['type'] == 'label_unchecked');
}

/// 성분표에서 찾아볼 알레르기가 있는 재료(check_allergens 있음). 제품마다 다른 성분과, 섞어 만든 제품이면
/// 등록된 가족 알레르기가 함께 온다. 묶음 확인에 넣지 않는다(#419).
bool _needsOwnLabelCheck(Json item) => checkAllergensText(item) != null;

/// 알레르기 '모름' 가족이 있는지(로그인 부모가 가족 정보를 받은 뒤만). 이 가족은 '표시 확인했어요'를 고를 수 없어 승인 전에 보류된다(#441·#438).
bool hasUnknownAllergy(AppModel m) {
  if (m.isDemo) return false;
  final p = m.session.profile;
  return p != null && p.members.isNotEmpty && !p.allergyKnown;
}

/// '표시 확인했어요'를 고를 수 있는 재료인지(#441)
bool _okOffered(Json item) => _canConfirmMock(item) || _canDeclareLabel(item);

bool _canConfirmMock(Json item) {
  final (product, _) = _labelIdentity(item);
  final checks = item['checks'] as List? ?? const [];
  return product?.startsWith('mock:') == true &&
      (item['allowed'] as List? ?? const []).contains('label_checked_ok') &&
      checks.every((check) => check is Map && check['type'] == 'label_unchecked');
}

/// 장보기로 넘어간 재료인지(#429). 서버가 '표시 확인했어요'를 허용하지 않는다.
bool labelToBuy(Json item) => (item['checks'] as List? ?? const [])
    .any((check) => check is Map && check['type'] == 'label_unchecked' && check['to_buy'] == true);

/// 성분표에서 찾아볼 알레르기 안내(R3 PR 277: label_unchecked의 check_allergens, 예: 국간장 → 밀).
/// 제품에 따라 원재료로 들어 있을 수 있다는 안내일 뿐이라 함유로 단정하거나 확인 완료로 쓰지 않는다. 없으면 null.
String? checkAllergensText(Json item) {
  final names = <String>[];
  for (final c in (item['checks'] as List? ?? const [])) {
    if (c is! Map || c['type'] != 'label_unchecked') continue;
    for (final a in (c['check_allergens'] as List? ?? const [])) {
      if (a is String && a.isNotEmpty && !names.contains(a)) names.add(a);
    }
  }
  if (names.isEmpty) return null;
  final list = names.join('·');
  return '제품마다 재료가 달라요. 성분표에 $list${josaIGa(names.last)} 있는지 찾아봐 주세요.';
}

/// A8 성분 확인 응답 한 항목(state §6). 확인함은 화면의 product_id·label_hash를 그대로 담는다(#186·#230).
/// proof_id: 가족 제품은 서버가 응답과 함께 저장하는 `family-proof:<product_id>`(#400), 시연 Mock은 `mock-proof:<재료ID>`.
Json resolutionAnswer(Json item, String resolution) {
  final (productId, labelHash) = _labelIdentity(item);
  return {
    'ingredient_id': item['ingredient_id'],
    'resolution': resolution,
    if (resolution == 'label_checked_ok') ...{
      'basis': 'product_label',
      'product_id': productId,
      'proof_id': productId != null && productId.startsWith('family:')
          ? 'family-proof:$productId'
          : 'mock-proof:${item['ingredient_id']}',
      'label_hash': ?labelHash,
    },
  };
}

// ───────────────── A9 부모 승인 ─────────────────

class _ApproveView extends StatelessWidget {
  const _ApproveView({super.key, required this.runner, required this.isParent});
  final JobRunner runner;
  final bool isParent;

  @override
  Widget build(BuildContext context) {
    final p = runner.snap!.pending!;
    final menu = Json.from(p['menu'] as Map? ?? {});
    final ings = [for (final x in (p['ingredients'] as List? ?? const [])) PlanIngredient.fromJson(Json.from(x as Map))];
    final bs = p['basis_servings'] as Map?;
    return Column(children: [
      Expanded(
        child: ListView(padding: const EdgeInsets.fromLTRB(20, 8, 20, 24), children: [
          if (p['servings_changed'] == true) ...[
            const NoticeCard(
                title: '가족 인원이 바뀌어 분량을 다시 계산했어요', body: '바뀐 분량과 사야 할 재료를 확인하고 다시 승인해 주세요.', tone: ChipKind.warn),
            const SizedBox(height: 12),
          ],
          CardBox(
            child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
              Row(children: [
                Plate(paletteFor('${menu['name']}'), size: 64),
                const SizedBox(width: 14),
                Expanded(
                  child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                    Text('부모 승인이 필요해요', style: T.c13m),
                    Text('${menu['name'] ?? '메뉴'}', style: T.t22),
                    if (bs != null) Text('어른 ${bs['adult']} · 아이 ${bs['child']}명 기준', style: T.c13m),
                  ]),
                ),
              ]),
              ...sideDishLabels(p['side_dishes']),
              if (menu['child_tip'] != null) ...[
                const SizedBox(height: 12),
                Container(
                  padding: const EdgeInsets.only(top: 12),
                  decoration: const BoxDecoration(border: Border(top: BorderSide(color: C.line))),
                  child: Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
                    Text('아이 몫', style: T.s(13, 22, w: FontWeight.w700, c: C.redText)),
                    const SizedBox(width: 10),
                    Expanded(child: Text('${menu['child_tip']}', style: T.c13)),
                  ]),
                ),
              ],
            ]),
          ),
          const SizedBox(height: 12),
          CardBox(
            padding: const EdgeInsets.fromLTRB(20, 16, 20, 6),
            child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
              Text('재료와 분량', style: T.t18),
              const SizedBox(height: 4),
              for (final i in ings)
                Container(
                  padding: const EdgeInsets.symmetric(vertical: 12),
                  decoration: const BoxDecoration(border: Border(top: BorderSide(color: C.line))),
                  child: Row(children: [
                    Expanded(child: Text(i.name, style: T.t16)),
                    if (i.toBuy) ...[const Pill('사야 해요', kind: ChipKind.warn, height: 24, fontSize: 12), const SizedBox(width: 8)],
                    Expanded(child: Text(i.amountText, style: T.c13m, textAlign: TextAlign.end)),
                  ]),
                ),
            ]),
          ),
          if (p['adult_goal'] != null) ...[
            const SizedBox(height: 12),
            NoticeCard(title: '어른 목표: ${p['adult_goal']}', body: '안내로만 쓰고 분량 계산에는 넣지 않아요.'),
          ],
          if (runner.error != null) ...[const SizedBox(height: 12), NoticeCard(title: runner.error!.userMessage, tone: ChipKind.warn)],
        ]),
      ),
      Padding(
        padding: EdgeInsets.fromLTRB(20, 12, 20, 12 + MediaQuery.paddingOf(context).bottom),
        child: Column(children: [
          if (!isParent) Text('승인은 부모만 할 수 있어요', style: T.c13m),
          Btn('이 계획으로 승인하기', busy: runner.sending, onTap: isParent ? () => runner.respond('approve_plan', {'approved': true}) : null),
          const SizedBox(height: 8),
          Btn('승인하지 않기',
              sec: true,
              onTap: !isParent || runner.sending
                  ? null
                  : () async {
                      if (await _confirm(context, '승인하지 않을까요?', '이번 계획은 거절로 끝나요. 새로 시작할 수 있어요.')) {
                        runner.respond('approve_plan', {'approved': false});
                      }
                    }),
        ]),
      ),
    ]);
  }
}

// ───────────────── A4a 대체 상품 ─────────────────

/// 서버가 실제 제휴 상품으로 정한 출처 값. 아직 실제 제휴 API가 없어 비어 있다(값 목록은 이슈 112에서 정리 예정).
const livePartnerSources = <String>{};

/// 대체 상품 출처 배지(PR 297 리뷰, PR 303 후속 리뷰). 시연용 상품을 실제 제휴 상품처럼 보이지 않게 한다.
/// team_mock은 팀 Mock, mock이 들어간 출처(partner_mock 등)는 시연용 제휴 상품(Mock),
/// [livePartnerSources]에 있는 값만 제휴 상품이고, 없거나 모르는 값은 출처 미확인으로 표시한다. 대소문자·앞뒤 공백은 무시한다.
(SourceKind, String) substituteSourceBadge(Object? source) {
  final s = '${source ?? ''}'.trim().toLowerCase();
  if (s == 'team_mock') return (SourceKind.teamMock, '팀 Mock');
  if (s.contains('mock')) return (SourceKind.mock, '시연용 제휴 상품(Mock)');
  if (livePartnerSources.contains(s)) return (SourceKind.live, '제휴 상품');
  return (SourceKind.pending, '출처 미확인');
}

class SubstituteView extends StatelessWidget {
  const SubstituteView({super.key, required this.runner});
  final JobRunner runner;
  @override
  Widget build(BuildContext context) {
    final s = runner.snap!;
    final p = Json.from(s.pending!['product'] as Map? ?? {});
    final approve = s.pendingType == 'approve_substitute';
    final badge = substituteSourceBadge(p['source']);
    return Column(children: [
      Expanded(
        child: ListView(padding: const EdgeInsets.fromLTRB(20, 8, 20, 24), children: [
          Text(approve ? '성분을 다시 확인했어요' : '오늘은 이 상품 어때요?', style: T.t22),
          const SizedBox(height: 6),
          Text(approve ? '최신 성분으로 다시 확인한 상품이에요. 승인하면 오늘 저녁으로 정해요.' : '가족 알레르기와 상품 성분을 확인한 대체 상품 1개예요.', style: T.c13m),
          const SizedBox(height: 16),
          CardBox(
            child: Row(children: [
              Container(width: 52, height: 52, decoration: BoxDecoration(color: C.subtle, borderRadius: BorderRadius.circular(14)), child: const Center(child: Ic('basket'))),
              const SizedBox(width: 12),
              Expanded(child: Text('${p['name'] ?? '상품'}', style: T.t16)),
              SourceBadge(badge.$1, text: badge.$2),
            ]),
          ),
          if (runner.error != null) ...[const SizedBox(height: 12), NoticeCard(title: runner.error!.userMessage, tone: ChipKind.warn)],
        ]),
      ),
      Padding(
        padding: EdgeInsets.fromLTRB(20, 12, 20, 12 + MediaQuery.paddingOf(context).bottom),
        child: Column(children: [
          Btn(approve ? '이 상품으로 승인하기' : '이 상품으로 할게요',
              busy: runner.sending,
              onTap: () => runner.respond(s.pendingType!, approve ? {'approved': true} : {'accepted': true})),
          const SizedBox(height: 8),
          Btn('괜찮아요', sec: true, onTap: runner.sending ? null : () => runner.respond(s.pendingType!, approve ? {'approved': false} : {'accepted': false})),
        ]),
      ),
    ]);
  }
}

Future<bool> _confirm(BuildContext context, String title, String body) async =>
    await showAppSheet<bool>(context, builder: (ctx) => Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.stretch, children: [
          Text(title, style: T.t22),
          const SizedBox(height: 6),
          Text(body, style: T.c13m),
          const SizedBox(height: 16),
          Row(children: [
            Expanded(child: OptBtn('취소', onTap: () => Navigator.pop(ctx, false))),
            const SizedBox(width: 8),
            Expanded(child: OptBtn('확인', selected: true, onTap: () => Navigator.pop(ctx, true))),
          ]),
        ])) ??
    false;
