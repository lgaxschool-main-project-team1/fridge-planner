// 처음 설치한 부모의 온보딩 3단계: ① 약관 동의(필수 2개 + 민감정보 선택) → ② 보호자 등록(이름·알레르기)
// → ③ 아이 등록(이름·나이·알레르기·학교/기관과 급식 가져오기) → 완료 축하(폭죽). 보호자·아이는 같은 입력 틀을 쓴다.
// 진행 노드로 지금 단계와 끝낸 단계를 보여 준다. 끝나면 코치마크로 이어진다.
import 'dart:async';
import 'dart:math' as math;

import 'package:flutter/material.dart';

import '../../app/app_model.dart';
import '../../app/session.dart';
import '../../core/api.dart';
import '../../core/art.dart';
import '../../core/theme.dart';
import '../../core/widgets.dart';
import '../../data/models.dart';
import '../../data/school_meal_models.dart';
import '../jobs/job_runner.dart';
import '../lunch/lunch_screen.dart';
import '../lunch/school_meal_screens.dart';
import 'allergen_catalog.dart';
import 'allergy_editor.dart';
import 'docs.dart';

/// 온보딩 강조색(다홍)
const onboardRed = Color(0xFFFF4237);
const _navy = Color(0xFF1B2333);
const consentHeroAsset = 'assets/brand/consent_hero.png';

/// 첫 화면(우리 가족 등록하기)의 가족 얼굴 그림
const familyFacesAsset = 'assets/brand/family_faces.png';

/// 민감정보(알레르기) 동의 안내: 알릴 네 가지(목적·항목·보관 기간·거부할 권리와 불이익)
const sensitiveNotice = [
  ('목적', '추천 메뉴에서 가족 알레르기 재료를 빼고, 양념·제품 성분을 확인해요'),
  ('항목', '가족 구성원의 알레르기·주의 식품(예: 우유, 땅콩)'),
  ('보관 기간', '회원 탈퇴 또는 동의 철회 때까지(철회하면 저장된 알레르기 정보를 지워요)'),
  ('거부할 권리', '동의하지 않아도 원잇을 쓸 수 있어요. 다만 알레르기는 "모름"으로 보고, 저녁을 승인하기 전에 재료와 제품 표시를 한 번 더 확인해요.'),
];

/// 만 14세 미만 아이 정보는 법정대리인(부모) 동의로 수집한다
const guardianNotice = '만 14세 미만 아이의 정보는 법정대리인인 부모님의 동의로 수집해요.';

// ───────────────────────── 진행 노드 ─────────────────────────

/// 3단계 진행 노드. [step] 0=약관 동의, 1=보호자 등록, 2=아이 등록, 3=모두 끝남. 끝낸 노드는 체크로 바뀐다.
class OnboardingNodes extends StatelessWidget {
  const OnboardingNodes({super.key, required this.step});
  final int step;

  static const labels = ['약관 동의', '보호자 등록', '아이 등록'];

  /// 진행 중인 노드 둘레에 퍼지는 고리(아우라). 테스트에서는 끈다(test/flutter_test_config.dart).
  static bool pulse = true;

  @override
  Widget build(BuildContext context) {
    Widget node(int i) {
      final done = step > i;
      final now = step == i;
      return Semantics(
        label: '${i + 1}단계 ${labels[i]}${done ? ' 완료' : now ? ' 진행 중' : ''}',
        child: ExcludeSemantics(
          child: SizedBox(
            width: 76,
            child: Column(mainAxisSize: MainAxisSize.min, children: [
              _NodePulse(
                on: now,
                child: AnimatedContainer(
                duration: const Duration(milliseconds: 250),
                width: 30,
                height: 30,
                decoration: BoxDecoration(
                  shape: BoxShape.circle,
                  color: done ? onboardRed : Colors.white,
                  border: done ? null : Border.all(color: now ? onboardRed : C.dashed, width: now ? 2.4 : 1.5),
                  // 진행 중인 단계는 옅은 고리로 '지금 여기'를 보여 준다
                  boxShadow: now ? const [BoxShadow(color: Color(0x33FF4237), spreadRadius: 5)] : null,
                ),
                alignment: Alignment.center,
                child: done
                    ? const Ic('check', size: 16, color: Colors.white, stroke: 3)
                    : Text('${i + 1}', style: T.s(14, 18, w: FontWeight.w800, c: now ? onboardRed : C.disabled)),
              ),
              ),
              const SizedBox(height: 6),
              FittedBox(
                fit: BoxFit.scaleDown,
                child: Text(done ? '${labels[i]} 완료' : now ? '${labels[i]} 중' : labels[i],
                    style: T.s(12.5, 16, w: done || now ? FontWeight.w700 : FontWeight.w500, c: done ? onboardRed : now ? C.ink : C.disabled)),
              ),
            ]),
          ),
        ),
      );
    }

    Widget line(int i) => Expanded(
          child: Padding(
            padding: const EdgeInsets.only(top: 14),
            child: ClipRRect(
              borderRadius: BorderRadius.circular(2),
              child: LinearProgressIndicator(value: step > i ? 1 : 0, minHeight: 3, color: onboardRed, backgroundColor: C.line),
            ),
          ),
        );

    return Padding(
      padding: const EdgeInsets.symmetric(horizontal: 4),
      child: Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
        for (var i = 0; i < labels.length; i++) ...[
          if (i > 0) line(i - 1),
          node(i),
        ],
      ]),
    );
  }
}

/// 진행 중인 노드 뒤로 다홍 고리가 두 겹으로 퍼졌다 사라진다. 애니메이션 줄이기 설정이면 멈춘다.
class _NodePulse extends StatefulWidget {
  const _NodePulse({required this.on, required this.child});
  final bool on;
  final Widget child;
  @override
  State<_NodePulse> createState() => _NodePulseState();
}

class _NodePulseState extends State<_NodePulse> with SingleTickerProviderStateMixin {
  late final _c = AnimationController(vsync: this, duration: const Duration(milliseconds: 1800));

  bool get _run => widget.on && OnboardingNodes.pulse && !MediaQuery.disableAnimationsOf(context);

  void _sync() {
    if (_run) {
      if (!_c.isAnimating) unawaited(_c.repeat());
    } else if (_c.isAnimating) {
      _c.stop();
    }
  }

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    _sync();
  }

  @override
  void didUpdateWidget(_NodePulse old) {
    super.didUpdateWidget(old);
    _sync();
  }

  @override
  void dispose() {
    _c.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    if (!_run) return widget.child;
    Widget ring(double phase) => AnimatedBuilder(
          animation: _c,
          builder: (_, _) {
            final t = Curves.easeOut.transform((_c.value + phase) % 1);
            return Transform.scale(
              scale: 1 + 0.9 * t,
              child: Container(
                width: 30,
                height: 30,
                decoration: BoxDecoration(shape: BoxShape.circle, color: onboardRed.withValues(alpha: 0.18 * (1 - t))),
              ),
            );
          },
        );
    return Stack(clipBehavior: Clip.none, alignment: Alignment.center, children: [
      IgnorePointer(child: ExcludeSemantics(child: ring(0))),
      IgnorePointer(child: ExcludeSemantics(child: ring(0.5))),
      widget.child,
    ]);
  }
}

// ───────────────────────── 전체 흐름 ─────────────────────────

/// 가구가 있는 부모의 온보딩. [demo]면 서버에 저장하지 않는 미리 보기다.
class OnboardingFlow extends StatefulWidget {
  const OnboardingFlow({super.key, this.demo = false});
  final bool demo;
  @override
  State<OnboardingFlow> createState() => _OnboardingFlowState();
}

class _OnboardingFlowState extends State<OnboardingFlow> {
  late int _step;
  bool _sen = false;
  List<String> _kidNames = const [];

  /// ② 보호자 등록에서 받은 값. 저장은 ③ 아이 등록에서 아이와 함께 한 번에 한다.
  final _adult = AdultDraft();

  @override
  void dispose() {
    _adult.dispose();
    super.dispose();
  }

  @override
  void initState() {
    super.initState();
    final c = SessionScope.read(context).consents;
    // 동의를 이미 마쳤으면(앱을 닫았다 연 경우) 보호자 등록부터 이어 간다
    _step = !widget.demo && c != null && c.serviceUse ? 1 : 0;
    _sen = !widget.demo && (c?.allergySensitiveData ?? false);
  }

  /// 한 번 연 단계. 뒤로 갔다 와도 입력한 값(아이 ID 포함)이 그대로 남도록 화면을 지우지 않는다.
  final _opened = <int>{};

  void _go(int step) => setState(() => _step = step);

  @override
  Widget build(BuildContext context) {
    if (_step == 3) return OnboardingCelebration(key: const ValueKey('done'), kidNames: _kidNames, onStart: _start);
    _opened.add(_step);
    Widget page(int i, Widget Function() make) => _opened.contains(i) ? make() : const SizedBox.shrink();
    // 휴대폰 뒤로 가기도 한 단계 뒤로(약관 동의에서는 그대로)
    return PopScope(
      canPop: _step == 0,
      onPopInvokedWithResult: (didPop, _) {
        if (!didPop && _step > 0) _go(_step - 1);
      },
      child: IndexedStack(index: _step, children: [
        page(0, () => ConsentStep(key: const ValueKey('consent'), demo: widget.demo, onDone: _afterConsent)),
        page(1, () => AdultRegisterStep(
            key: const ValueKey('adult'), draft: _adult, sensitive: _sen, demo: widget.demo, onBack: () => _go(0), onDone: () => _go(2))),
        page(2, () => KidRegisterStep(
            key: const ValueKey('kids'),
            demo: widget.demo,
            sensitive: _sen,
            adult: _adult,
            onBack: () => _go(1),
            onDone: (names) => setState(() {
              _kidNames = names;
              _step = 3;
            }))),
      ]),
    );
  }

  Future<void> _afterConsent(bool sen) async {
    setState(() => _sen = sen);
    final s = SessionScope.read(context);
    // 이미 가족 구성원이 있는 가구(동의만 다시 받는 경우)는 보호자·아이 등록을 건너뛴다(기존 구성원을 덮어쓰지 않는다).
    if (!widget.demo && (s.profile?.members.isNotEmpty ?? false)) {
      await s.refreshFamily();
      s.finishOnboarding();
      return;
    }
    if (mounted) setState(() => _step = 1);
  }

  Future<void> _start() async {
    if (widget.demo) {
      Navigator.of(context).maybePop();
      showToast('시연에서는 저장하지 않아요. 실제 앱은 동의·아이 정보를 서버에 저장해요');
      return;
    }
    final s = SessionScope.read(context);
    final m = context.getInheritedWidgetOfExactType<AppScope>()?.notifier;
    try {
      await s.refreshFamily();
    } on ApiException catch (e) {
      showToast(e.userMessage);
      return;
    }
    // 온보딩 중에 만든 화면 상태는 아이가 없을 때 불러온 값이라, 도전 채소를 다시 받는다.
    m?.challenge.load();
    m?.challenge.loadRequests();
    s.finishOnboarding();
  }
}

// ───────────────────────── ① 약관 동의 ─────────────────────────

class ConsentStep extends StatefulWidget {
  const ConsentStep({super.key, required this.onDone, this.demo = false});
  /// 동의를 저장한 뒤 부른다. 인자는 민감정보(알레르기) 동의 여부.
  final Future<void> Function(bool sensitive) onDone;
  final bool demo;
  @override
  State<ConsentStep> createState() => _ConsentStepState();
}

class _ConsentStepState extends State<ConsentStep> {
  bool _tos = false, _pp = false, _sen = false;
  bool _busy = false;
  String? _err;

  /// 필수 2개만 있으면 다음으로 간다. 민감정보(알레르기)는 선택이다.
  bool get _ok => _tos && _pp;

  Future<void> _next() async {
    if (!_ok || _busy) return;
    setState(() {
      _busy = true;
      _err = null;
    });
    try {
      if (!widget.demo) {
        final s = SessionScope.read(context);
        final hid = s.householdId!;
        final cons = await s.api.consents(hid);
        // 서비스 이용(필수 2개 → service_use)과 민감정보(알레르기, 선택)를 따로 저장한다.
        s.consents = await s.api.putConsents(hid, cons.toUpdate(serviceUse: true, allergy: _sen));
      }
      await widget.onDone(_sen);
    } on ApiException catch (e) {
      if (mounted) setState(() => _err = '동의를 저장하지 못했어요. ${e.userMessage}');
    }
    if (mounted) setState(() => _busy = false);
  }

  void _doc(String key) => Navigator.of(context).push(MaterialPageRoute<void>(builder: (_) => DocScreen(docKey: key)));

  @override
  Widget build(BuildContext context) {
    final all = _tos && _pp;
    return Scaffold(
      backgroundColor: Colors.white,
      body: SafeArea(
        child: Column(children: [
          Expanded(
            child: ListView(padding: const EdgeInsets.fromLTRB(20, 20, 20, 16), children: [
              if (widget.demo) const SubTop('처음 설정 (시연)'),
              const OnboardingNodes(step: 0),
              const SizedBox(height: 24),
              Text('우리 가족 안심 식탁을 위해\n약관에 동의해 주세요', style: T.s(24, 33, w: FontWeight.w800, ls: -0.4)),
              const SizedBox(height: 12),
              Center(child: Image.asset(consentHeroAsset, width: 170, height: 170, excludeFromSemantics: true)),
              const SizedBox(height: 14),
              // 전체 동의: 필수 약관 2개. 민감정보는 법에 따라 아래에서 따로 받는다.
              Tap(
                label: '전체 동의하기',
                selected: all,
                onTap: _busy ? null : () => setState(() => _tos = _pp = !all),
                child: Container(
                  padding: const EdgeInsets.fromLTRB(16, 14, 16, 14),
                  decoration: BoxDecoration(color: C.subtle, borderRadius: BorderRadius.circular(14)),
                  child: Row(children: [
                    _Check(on: all),
                    const SizedBox(width: 10),
                    Expanded(
                      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                        Text('전체 동의하기', style: T.s(17, 24, w: FontWeight.w800)),
                        Text('민감정보(알레르기)는 법에 따라 아래에서 따로 동의해 주세요', style: T.c12m),
                      ]),
                    ),
                  ]),
                ),
              ),
              const SizedBox(height: 6),
              _row('[필수] 서비스 이용약관', _tos, () => setState(() => _tos = !_tos), 'tos'),
              _row('[필수] 개인정보 수집·이용', _pp, () => setState(() => _pp = !_pp), 'pp'),
              const SizedBox(height: 14),
              const SpeechBubble('알레르기 재료를 빼고 추천하므로 꼭 체크해 주세요!'),
              const SizedBox(height: 8),
              _sensitiveCard(),
              const SizedBox(height: 8),
              Text('동의하지 않아도 시작할 수 있어요.\n알레르기 동의는 내 가족 탭에서 언제든 바꿀 수 있어요.', style: T.c12m),
              const SizedBox(height: 6),
              Text(guardianNotice, style: T.c12m),
            ]),
          ),
          if (_err != null)
            Padding(
              padding: const EdgeInsets.fromLTRB(20, 8, 20, 0),
              child: Text(_err!, style: T.s(14, 20, c: C.redDeep)),
            ),
          Padding(
            padding: const EdgeInsets.fromLTRB(20, 8, 20, 20),
            child: Btn('다음', color: onboardRed, busy: _busy, onTap: _ok ? _next : null),
          ),
        ]),
      ),
    );
  }

  Widget _row(String label, bool on, VoidCallback f, String doc) => Row(children: [
        Expanded(
          child: Tap(
            label: label,
            selected: on,
            onTap: _busy ? null : f,
            child: ConstrainedBox(
              constraints: const BoxConstraints(minHeight: 46),
              child: Padding(
                padding: const EdgeInsets.only(left: 16),
                child: Row(children: [
                  Ic('check', size: 18, color: on ? onboardRed : C.dashed, stroke: 2.6),
                  const SizedBox(width: 10),
                  Expanded(child: Text(label, style: T.s(15, 21, w: FontWeight.w500))),
                ]),
              ),
            ),
          ),
        ),
        IconButton(
          tooltip: '$label 보기',
          onPressed: () => _doc(doc),
          icon: const Icon(Icons.chevron_right_rounded, color: C.disabled),
        ),
      ]);

  Widget _sensitiveCard() => Tap(
        label: '[선택] 민감정보(알레르기) 수집·이용',
        selected: _sen,
        onTap: _busy ? null : () => setState(() => _sen = !_sen),
        child: Container(
          padding: const EdgeInsets.fromLTRB(16, 14, 8, 14),
          decoration: BoxDecoration(
            color: Colors.white,
            borderRadius: BorderRadius.circular(14),
            border: Border.all(color: onboardRed, width: _sen ? 2 : 1.4),
          ),
          child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            Row(children: [
              _Check(on: _sen),
              const SizedBox(width: 10),
              Expanded(child: Text('[선택] 민감정보(알레르기) 수집·이용', style: T.s(15, 21, w: FontWeight.w700))),
              IconButton(
                tooltip: '민감정보 동의서 보기',
                onPressed: () => _doc('sen'),
                icon: const Icon(Icons.chevron_right_rounded, color: C.disabled),
              ),
            ]),
            const SizedBox(height: 6),
            Padding(
              padding: const EdgeInsets.only(right: 8),
              child: Column(children: [
                for (final (k, v) in sensitiveNotice)
                  Padding(
                    padding: const EdgeInsets.only(top: 4),
                    child: Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
                      SizedBox(width: 74, child: Text(k, style: T.s(13, 19, w: FontWeight.w700))),
                      Expanded(child: Text(v, style: T.s(13, 19, c: C.ink))),
                    ]),
                  ),
              ]),
            ),
          ]),
        ),
      );
}

class _Check extends StatelessWidget {
  const _Check({required this.on});
  final bool on;
  @override
  Widget build(BuildContext context) => AnimatedContainer(
        duration: const Duration(milliseconds: 150),
        width: 24,
        height: 24,
        decoration: BoxDecoration(
          color: on ? onboardRed : Colors.white,
          borderRadius: BorderRadius.circular(7),
          border: on ? null : Border.all(color: C.dashed, width: 1.5),
        ),
        child: on ? const Center(child: Ic('check', size: 15, color: Colors.white, stroke: 3)) : null,
      );
}

/// 검은 말풍선(아래 꼬리). 약관 동의의 민감정보 권유와 냉장고 탭 재료 등록 권유에 쓴다.
class SpeechBubble extends StatelessWidget {
  const SpeechBubble(this.text, {super.key, this.tailLeft = 24});
  final String text;

  /// 꼬리(아래 뾰족한 부분)의 왼쪽 위치
  final double tailLeft;
  @override
  Widget build(BuildContext context) => Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        Container(
          padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 9),
          decoration: BoxDecoration(color: C.ink2, borderRadius: BorderRadius.circular(10)),
          child: Text(text, style: T.s(13, 18, w: FontWeight.w700, c: Colors.white)),
        ),
        Padding(
          padding: EdgeInsets.only(left: tailLeft < 0 ? 0 : tailLeft),
          child: CustomPaint(size: const Size(14, 7), painter: _TailPainter()),
        ),
      ]);
}

class _TailPainter extends CustomPainter {
  @override
  void paint(Canvas canvas, Size size) {
    final p = Path()
      ..moveTo(0, 0)
      ..lineTo(size.width, 0)
      ..lineTo(size.width / 2, size.height)
      ..close();
    canvas.drawPath(p, Paint()..color = C.ink2);
  }

  @override
  bool shouldRepaint(covariant CustomPainter oldDelegate) => false;
}

// ───────────────────────── 보호자·아이 공통 입력 틀 ─────────────────────────

/// 입력 칸 모양(보호자·아이 등록이 함께 쓴다)
InputDecoration onboardInput(String hint) => InputDecoration(
      hintText: hint,
      hintStyle: T.s(15, 20, c: C.faint),
      counterText: '',
      filled: true,
      fillColor: Colors.white,
      contentPadding: const EdgeInsets.symmetric(horizontal: 16, vertical: 14),
      border: OutlineInputBorder(borderRadius: BorderRadius.circular(14), borderSide: const BorderSide(color: C.border)),
      enabledBorder: OutlineInputBorder(borderRadius: BorderRadius.circular(14), borderSide: const BorderSide(color: C.border)),
      focusedBorder: OutlineInputBorder(borderRadius: BorderRadius.circular(14), borderSide: const BorderSide(color: onboardRed, width: 1.6)),
    );

/// 고르는 칩(나이·알레르기 재료). 흰 바탕 옅은 테두리, 고르면 검은 바탕.
Widget onboardChip(String label, bool on, VoidCallback? onTap, {bool small = false}) => Tap(
      label: label,
      selected: on,
      onTap: onTap,
      child: Container(
        height: small ? 38 : 42,
        padding: EdgeInsets.symmetric(horizontal: small ? 15 : 18),
        decoration: BoxDecoration(
          color: on ? C.ink : Colors.white,
          borderRadius: BorderRadius.circular(999),
          border: Border.all(color: on ? C.ink : const Color(0xFFE3E5E8)),
        ),
        child: Center(
          widthFactor: 1,
          child: Text(label, style: T.s(small ? 14 : 15, 20, w: on ? FontWeight.w700 : FontWeight.w500, c: on ? Colors.white : C.body)),
        ),
      ),
    );

/// 설정 중 이전 단계로 돌아가기
Widget onboardBack(VoidCallback onTap) => Align(
      alignment: Alignment.centerLeft,
      child: IconButton(
        tooltip: '이전 단계',
        onPressed: onTap,
        style: IconButton.styleFrom(padding: EdgeInsets.zero, minimumSize: const Size(40, 40)),
        icon: const Icon(Icons.arrow_back_ios_new_rounded, size: 20, color: C.ink),
      ),
    );

/// 입력 칸 이름. [hint]는 이름 옆 작은 회색 글씨(예: '(다중선택)').
Widget onboardLabel(String t, {String? hint}) => Padding(
      padding: const EdgeInsets.only(bottom: 12),
      child: Text.rich(TextSpan(text: t, style: T.s(16, 22, w: FontWeight.w700), children: [
        if (hint != null) TextSpan(text: ' $hint', style: T.s(13, 18, w: FontWeight.w500, c: C.mute)),
      ])),
    );

/// 구성원 칩(나, 첫째·둘째). 지금 입력 중인 사람은 검은 바탕.
Widget memberChip(String text, bool on, VoidCallback? onTap) => Tap(
      label: text,
      selected: on,
      onTap: onTap,
      child: Container(
        height: 38,
        padding: const EdgeInsets.symmetric(horizontal: 14),
        decoration: BoxDecoration(color: on ? C.ink : C.subtle, borderRadius: BorderRadius.circular(999)),
        child: Row(mainAxisSize: MainAxisSize.min, children: [
          Text(text, style: T.s(14, 20, w: FontWeight.w700, c: on ? Colors.white : C.body)),
          if (on) ...[
            const SizedBox(width: 4),
            const Icon(Icons.edit_rounded, size: 15, color: Colors.white),
          ],
        ]),
      ),
    );

/// 민감정보에 동의하지 않았을 때: 알레르기는 받지 않고 이유와 바꾸는 곳을 알려 준다.
Widget allergyOffNote() => Container(
      width: double.infinity,
      padding: const EdgeInsets.all(14),
      decoration: BoxDecoration(color: C.subtle, borderRadius: BorderRadius.circular(12)),
      child: Text(
        '민감정보(알레르기)에 동의하지 않아 알레르기는 "모름"으로 둬요. 저녁을 승인하기 전에 재료를 한 번 더 확인해요. '
        '동의는 내 가족 탭에서 켤 수 있어요.',
        style: T.s(13.5, 20, c: C.ink),
      ),
    );

/// 알레르기 입력: 아직 몰라요·있어요·없어요 중 하나만 고른다. '있어요'일 때만 분류 탭·검색·재료 목록을 쓸 수 있다.
/// 목록은 서버가 저장하는 재료([AllergenItem.saveable])만 보인다. 분류 이름은 저장하지 않고 재료 이름을 저장한다.
/// '있어요'를 골랐지만 재료를 고르지 않았으면 '모름'으로 저장한다(모름을 없음으로 처리하지 않는다).
class MemberAllergyPicker extends StatefulWidget {
  const MemberAllergyPicker({super.key, required this.draft, this.onChanged});
  final AllergyDraft draft;
  final VoidCallback? onChanged;
  @override
  State<MemberAllergyPicker> createState() => _MemberAllergyPickerState();
}

class _MemberAllergyPickerState extends State<MemberAllergyPicker> {
  final _search = TextEditingController();

  /// 지금 고른 분류 탭(null이면 전체)
  String? _group;

  /// 이 화면을 열 때 이미 저장돼 있던 재료. '저장해 둔 재료'로 맨 위에 둔다.
  late final List<String> _saved = [...d.ingredients];

  static final _items = [for (final i in allergenItems) if (i.saveable) i];
  static final _groups = [for (final g in allergenGroups) if (_items.any((i) => i.group == g.id)) g];
  static final _byValue = {for (final i in _items) i.value: i};

  @override
  void dispose() {
    _search.dispose();
    super.dispose();
  }

  AllergyDraft get d => widget.draft;

  /// '있어요'를 골라 재료를 고르는 중인지. 재료가 하나라도 있으면 '있어요'다.
  late bool _listing = d.status == 'present';

  bool get _has => _listing || d.ingredients.isNotEmpty;

  void _change(VoidCallback f) {
    setState(() {
      d.invalid.clear();
      f();
      if (d.status != 'absent' || d.ingredients.isNotEmpty) d.status = d.ingredients.isEmpty ? 'unknown' : 'present';
    });
    widget.onChanged?.call();
  }

  void _toggle(String a) => _change(() => d.ingredients.contains(a) ? d.ingredients.remove(a) : d.ingredients.add(a));

  /// 목록에 없는 재료를 검색어 그대로 추가한다
  void _addCustom() {
    final t = _search.text.trim();
    if (t.isEmpty || !_has) return;
    if (!d.ingredients.contains(t)) _toggle(t);
    _search.clear();
    setState(() {});
  }

  bool _matches(AllergenItem i, String q) =>
      i.label.contains(q) || i.value.contains(q) || i.examples.any((e) => e.contains(q));

  /// 맨 위 세 칸 선택(검은 바탕이 고른 칸)
  Widget _segment(String label, bool on, VoidCallback onTap) => Expanded(
        child: Tap(
          label: label,
          selected: on,
          excludeChild: true,
          onTap: onTap,
          child: AnimatedContainer(
            duration: const Duration(milliseconds: 150),
            height: 52,
            alignment: Alignment.center,
            decoration: BoxDecoration(color: on ? C.ink : Colors.transparent, borderRadius: BorderRadius.circular(12)),
            child: Text(label, style: T.s(16, 22, w: FontWeight.w800, c: on ? Colors.white : C.body)),
          ),
        ),
      );

  /// 분류 탭: 고른 탭은 검은 굵은 글씨와 밑줄
  Widget _tab(String label, String? id) {
    final on = _group == id;
    return Tap(
      label: label,
      selected: on,
      excludeChild: true,
      onTap: () => setState(() => _group = id),
      child: Container(
        padding: const EdgeInsets.fromLTRB(0, 6, 0, 0),
        margin: const EdgeInsets.only(right: 22),
        child: Column(mainAxisSize: MainAxisSize.min, children: [
          Text(label, style: T.s(17, 24, w: on ? FontWeight.w800 : FontWeight.w600, c: on ? C.ink : C.sub)),
          const SizedBox(height: 10),
          Container(height: 3, width: 40, color: on ? C.ink : Colors.transparent),
        ]),
      ),
    );
  }

  Widget _section(String t) => Padding(
        padding: const EdgeInsets.only(top: 23, bottom: 11),
        child: Text(t, style: T.s(14, 20, w: FontWeight.w700, c: C.sub)),
      );

  /// 재료 한 줄: 3D 아이콘 · 이름 · 들어가는 음식 예 · 오른쪽 동그라미 체크
  Widget _row(String value, {AllergenItem? item}) {
    final on = d.ingredients.contains(value);
    final label = item?.label ?? value;
    final sub = item == null ? '직접 추가한 재료' : item.examples.join(' · ');
    return Tap(
      label: label,
      selected: on,
      excludeChild: true,
      onTap: () => _toggle(value),
      child: Padding(
        padding: const EdgeInsets.symmetric(vertical: 10.5),
        child: Row(children: [
          Container(
            width: 64,
            height: 64,
            padding: const EdgeInsets.all(6),
            decoration: BoxDecoration(color: const Color(0xFFEFF1F4), borderRadius: BorderRadius.circular(16)),
            child: Image.asset(item?.asset ?? allergenCustomAsset, fit: BoxFit.contain),
          ),
          const SizedBox(width: 16),
          Expanded(
            child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
              Text(label, style: T.s(18, 25, w: FontWeight.w700, c: C.ink)),
              const SizedBox(height: 2),
              Text(sub, maxLines: 1, overflow: TextOverflow.ellipsis, style: T.s(14, 20, c: C.sub)),
            ]),
          ),
          const SizedBox(width: 12),
          AnimatedContainer(
            duration: const Duration(milliseconds: 120),
            width: 30,
            height: 30,
            decoration: BoxDecoration(
              shape: BoxShape.circle,
              color: on ? onboardRed : Colors.white,
              border: Border.all(color: on ? onboardRed : const Color(0xFFB8BCC2), width: 2),
            ),
            child: on ? const Icon(Icons.check_rounded, size: 18, color: Colors.white) : null,
          ),
        ]),
      ),
    );
  }

  List<Widget> _list() {
    final q = _search.text.trim();
    if (q.isNotEmpty) {
      final hits = [for (final i in _items) if ((_group == null || i.group == _group) && _matches(i, q)) i];
      return [
        for (final i in hits) _row(i.value, item: i),
        if (!_items.any((i) => i.value == q))
          Tap(
            label: '$q 직접 추가',
            excludeChild: true,
            onTap: _addCustom,
            child: Padding(
              padding: const EdgeInsets.symmetric(vertical: 12),
              child: Row(children: [
                const Icon(Icons.add_circle_outline_rounded, size: 22, color: C.sub),
                const SizedBox(width: 10),
                Expanded(child: Text("'$q' 직접 추가", style: T.s(15, 21, w: FontWeight.w700, c: C.body))),
              ]),
            ),
          ),
      ];
    }
    // 저장해 둔 재료: 처음부터 있던 재료와 직접 추가한 재료(목록 아래쪽에는 다시 두지 않는다)
    final pinned = [
      ..._saved,
      for (final a in d.ingredients) if (!_saved.contains(a) && !_byValue.containsKey(a)) a,
    ];
    final groups = _group == null ? _groups : _groups.where((g) => g.id == _group);
    return [
      if (_group == null && pinned.isNotEmpty) ...[
        _section('저장해 둔 재료'),
        for (final a in pinned) _row(a, item: _byValue[a]),
      ],
      for (final g in groups) ...[
        _section(g.label),
        for (final i in _items)
          if (i.group == g.id && !(_group == null && pinned.contains(i.value))) _row(i.value, item: i),
      ],
    ];
  }

  @override
  Widget build(BuildContext context) {
    return Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
      Container(
        padding: const EdgeInsets.all(6),
        decoration: BoxDecoration(color: const Color(0xFFF2F3F5), borderRadius: BorderRadius.circular(16)),
        child: Row(children: [
          _segment('있어요', _has, () => _change(() {
                _listing = true;
                if (d.status == 'absent') d.status = 'unknown';
              })),
          _segment('없어요', d.status == 'absent', () => _change(() {
                _listing = false;
                d.ingredients.clear();
                d.status = 'absent';
              })),
          _segment('아직 몰라요', d.status == 'unknown' && !_has, () => _change(() {
                _listing = false;
                d.ingredients.clear();
                d.status = 'unknown';
              })),
        ]),
      ),
      const SizedBox(height: 19),
      // 없어요·아직 몰라요를 고르면 탭·검색은 흐리게 두고 누를 수 없으며, 재료 목록은 '있어요'일 때만 펼친다(셋 중 하나만)
      IgnorePointer(
        ignoring: !_has,
        child: AnimatedOpacity(
          duration: const Duration(milliseconds: 150),
          opacity: _has ? 1 : 0.35,
          child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            DecoratedBox(
              decoration: const BoxDecoration(border: Border(bottom: BorderSide(color: Color(0xFFEDEEF0)))),
              child: SingleChildScrollView(
                scrollDirection: Axis.horizontal,
                child: Row(crossAxisAlignment: CrossAxisAlignment.end, children: [
                  _tab('전체', null),
                  for (final g in _groups) _tab(g.label, g.id),
                ]),
              ),
            ),
            const SizedBox(height: 23),
            TextField(
              controller: _search,
              enabled: _has,
              maxLength: 30,
              textInputAction: TextInputAction.done,
              onChanged: (_) => setState(() {}),
              onSubmitted: (_) => _addCustom(),
              style: T.s(16, 22, c: C.ink),
              decoration: InputDecoration(
                counterText: '',
                hintText: '재료나 음식 이름 (예: 치즈)',
                hintStyle: T.s(16, 22, c: C.mute),
                prefixIcon: const Icon(Icons.search_rounded, size: 24, color: C.sub),
                filled: true,
                fillColor: const Color(0xFFF3F4F6),
                contentPadding: const EdgeInsets.symmetric(vertical: 16),
                border: OutlineInputBorder(borderRadius: BorderRadius.circular(14), borderSide: BorderSide.none),
              ),
            ),
            if (_has) ..._list(),
          ]),
        ),
      ),
      if (_has && d.ingredients.isEmpty) ...[
        const SizedBox(height: 8),
        Text('알레르기 재료를 골라 주세요. 고르지 않으면 "모름"으로 저장해요.', style: T.c12m),
      ],
      if (d.ingredients.isNotEmpty) ...[
        const SizedBox(height: 10),
        const Divider(height: 1, color: Color(0xFFEDEEF0)),
        const SizedBox(height: 14),
        Text.rich(
          TextSpan(text: '선택된 재료 ${d.ingredients.length}개 · ', style: T.s(15, 21, w: FontWeight.w600, c: C.body), children: [
            for (var i = 0; i < d.ingredients.length; i++)
              TextSpan(
                text: '${i > 0 ? ', ' : ''}${_byValue[d.ingredients[i]]?.label ?? d.ingredients[i]}',
                style: d.invalid.contains(i) ? const TextStyle(color: C.redDeep) : null,
              ),
          ]),
        ),
      ],
      if (d.status != 'unknown') ...[
        const SizedBox(height: 8),
        Text(
          d.status == 'absent' ? '알레르기가 없다고 저장해요.' : '고른 재료와 그 재료가 든 양념(간장→대두·밀)까지 저녁 계획에서 빼요.',
          style: T.c12m,
        ),
      ],
      if (d.invalid.isNotEmpty) ...[
        const SizedBox(height: 4),
        Text("빨간 재료는 아직 저장할 수 없어요. 빼고 저장해 주세요. 이 재료만 알레르기라면 '없어요'가 아니라 '아직 몰라요'로 두세요.", style: T.s(13, 19, c: C.redDeep)),
      ],
    ]);
  }
}

// ───────────────────────── ② 보호자 등록 ─────────────────────────

/// 보호자 연령대
const adultAgeBands = ['20대', '30대', '40대', '50대', '60대 이상'];

/// 등록 중인 보호자(나). 저장은 아이 등록에서 아이와 함께 한다.
class AdultDraft {
  final name = TextEditingController();

  /// 연령대(20대~60대 이상). 서버가 어른 나이를 아직 받지 않아(아이만 만 4~8세) 지금은 화면에만 둔다.
  String? ageBand;
  final allergy = AllergyDraft('absent', const []);
  /// 새 입력의 기본값으로 이미 저장된 보호자 알레르기를 덮지 않도록 실제 편집을 구분한다.
  bool allergyEdited = false;
  void dispose() => name.dispose();
}

/// 보호자 등록: 아이 등록과 같은 틀(구성원 칩 → 정보 입력)에 이름·나이(연령대)·알레르기를 받는다.
/// 어른은 나이 폭이 넓어 한 살 단위 대신 연령대 칩으로 고른다.
class AdultRegisterStep extends StatefulWidget {
  const AdultRegisterStep({super.key, required this.draft, required this.onDone, this.sensitive = true, this.demo = false, this.onBack});
  final AdultDraft draft;
  final VoidCallback onDone;
  final VoidCallback? onBack;
  final bool sensitive;
  final bool demo;
  @override
  State<AdultRegisterStep> createState() => _AdultRegisterStepState();
}

class _AdultRegisterStepState extends State<AdultRegisterStep> {
  @override
  Widget build(BuildContext context) {
    final d = widget.draft;
    final name = d.name.text.trim();
    return Scaffold(
      backgroundColor: Colors.white,
      body: SafeArea(
        child: Column(children: [
          Expanded(
            child: ListView(padding: const EdgeInsets.fromLTRB(20, 20, 20, 16), children: [
              if (widget.onBack != null) onboardBack(widget.onBack!),
              const OnboardingNodes(step: 1),
              const SizedBox(height: 20),
              Text('보호자 등록', style: T.s(24, 33, w: FontWeight.w800, ls: -0.4)),
              const SizedBox(height: 12),
              Align(alignment: Alignment.centerLeft, child: memberChip(name.isEmpty ? '나' : '나 $name', true, null)),
              const SizedBox(height: 18),
              Text('보호자 정보 입력', style: T.s(18, 26, w: FontWeight.w800)),
              const SizedBox(height: 12),
              onboardLabel('이름(별명)'),
              TextField(
                controller: d.name,
                maxLength: 20,
                onChanged: (_) => setState(() {}),
                decoration: onboardInput('이름 입력').copyWith(
                  suffixIcon: d.name.text.isEmpty
                      ? null
                      : IconButton(
                          tooltip: '이름 지우기',
                          onPressed: () => setState(d.name.clear),
                          icon: const Icon(Icons.close_rounded, size: 20, color: C.body),
                        ),
                ),
              ),
              const SizedBox(height: 28),
              onboardLabel('나이'),
              SingleChildScrollView(
                scrollDirection: Axis.horizontal,
                child: Row(children: [
                  for (final a in adultAgeBands) ...[
                    onboardChip(a, d.ageBand == a, () => setState(() => d.ageBand = d.ageBand == a ? null : a)),
                    const SizedBox(width: 10),
                  ],
                ]),
              ),
              const SizedBox(height: 33),
              onboardLabel('알레르기', hint: '부모만 수정할 수 있어요'),
              if (widget.sensitive)
                MemberAllergyPicker(draft: d.allergy, onChanged: () => setState(() => d.allergyEdited = true))
              else
                allergyOffNote(),
            ]),
          ),
          Padding(
            padding: const EdgeInsets.fromLTRB(20, 8, 20, 8),
            child: Btn('보호자 등록 완료', color: onboardRed, onTap: () {
              FocusManager.instance.primaryFocus?.unfocus();
              widget.onDone();
            }),
          ),
          Padding(
            padding: const EdgeInsets.only(bottom: 14),
            child: Text('다른 보호자는 나중에 내 가족에서 초대할 수 있어요', style: T.c12m),
          ),
        ]),
      ),
    );
  }
}

// ───────────────────────── ③ 아이 등록 ─────────────────────────

/// 등록 중인 아이 한 명
class KidDraft {
  KidDraft() : id = newUuidV4();
  final String id;
  final name = TextEditingController();
  int age = 7;
  final allergy = AllergyDraft('absent', const []);
  String kind = 'elementary_school';
  SchoolSummary? school;
  final institution = TextEditingController();
  final query = TextEditingController();
  List<SchoolSummary> results = const [];
  bool searched = false;
  bool sourceSaved = false;
  bool mealsFetched = false;

  bool get hasPlace => kind == 'elementary_school' ? school != null : institution.text.trim().isNotEmpty;
  String get placeName => kind == 'elementary_school' ? (school?.name ?? '') : institution.text.trim();

  void dispose() {
    name.dispose();
    institution.dispose();
    query.dispose();
  }
}

const _order = ['첫째', '둘째', '셋째', '넷째'];

class KidRegisterStep extends StatefulWidget {
  const KidRegisterStep({super.key, required this.onDone, this.demo = false, this.sensitive = true, this.inSheet = false, this.adult, this.onBack});
  final void Function(List<String> kidNames) onDone;
  final bool demo;

  /// ② 보호자 등록에서 받은 보호자(나). 아이와 함께 저장한다.
  final AdultDraft? adult;

  /// 보호자 등록으로 돌아가기(입력한 아이는 그대로 남는다)
  final VoidCallback? onBack;

  /// 내 가족 탭의 '가족 등록 → 아이' 시트. 같은 입력 화면을 쓰되 진행 노드·여러 아이 칩 없이 한 명만 받고,
  /// 기존 가족 구성원은 그대로 둔 채 이 아이만 더한다.
  final bool inSheet;

  /// 민감정보(알레르기) 동의 여부. 동의하지 않았으면 알레르기를 받지 않고 '모름'으로 둔다.
  final bool sensitive;
  @override
  State<KidRegisterStep> createState() => _KidRegisterStepState();
}

class _KidRegisterStepState extends State<KidRegisterStep> {
  final _kids = [KidDraft()];
  int _sel = 0;
  bool _busy = false;
  bool _searching = false;
  String? _err;

  /// 서버에 아이를 저장했는지(급식 출처는 저장된 아이에게만 정할 수 있다)
  bool _profileSaved = false;
  String? _parentId;

  KidDraft get _k => _kids[_sel];

  @override
  void dispose() {
    for (final k in _kids) {
      k.dispose();
    }
    super.dispose();
  }

  @override
  Widget build(BuildContext context) => widget.inSheet ? _sheet() : _page();

  /// 내 가족 탭 시트: 가입 때와 같은 입력 칸을 한 아이만
  Widget _sheet() => Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.stretch, children: [
        Flexible(
          child: SingleChildScrollView(
            child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
              Text('아이 등록', style: T.t22),
              const SizedBox(height: 16),
              ..._fields(),
            ]),
          ),
        ),
        if (_err != null) Padding(padding: const EdgeInsets.only(top: 8), child: Text(_err!, style: T.s(14, 20, c: C.redDeep))),
        const SizedBox(height: 12),
        Btn('저장하기', color: onboardRed, busy: _busy, onTap: _busy ? null : _finish),
      ]);

  /// 이름·나이·학교/기관(급식 정보 가져오기)·알레르기 입력 칸. 가입 화면과 내 가족 시트가 함께 쓴다.
  List<Widget> _fields() => [
        _label('이름(별명)'),
        _nameField(),
        const SizedBox(height: 28),
        _label('나이'),
        _ageChips(),
        const SizedBox(height: 28),
        _label('학교 / 기관 등록'),
        _place(),
        const SizedBox(height: 33),
        onboardLabel('알레르기', hint: '부모만 수정할 수 있어요'),
        if (widget.sensitive)
          MemberAllergyPicker(key: ValueKey('allergy:${_k.id}'), draft: _k.allergy, onChanged: () => setState(() {}))
        else
          allergyOffNote(),
      ];

  Widget _page() => Scaffold(
        backgroundColor: Colors.white,
        body: SafeArea(
          child: Column(children: [
            Expanded(
              child: ListView(padding: const EdgeInsets.fromLTRB(20, 20, 20, 16), children: [
                if (widget.onBack != null) onboardBack(_busy ? () {} : widget.onBack!) else if (widget.demo) const SubTop('처음 설정 (시연)'),
                const OnboardingNodes(step: 2),
                const SizedBox(height: 20),
                Text('아이 등록', style: T.s(24, 33, w: FontWeight.w800, ls: -0.4)),
                const SizedBox(height: 12),
                _kidChips(),
                const SizedBox(height: 18),
                Text('아이 정보 입력', style: T.s(18, 26, w: FontWeight.w800)),
                const SizedBox(height: 12),
                ..._fields(),
              ]),
            ),
            if (_err != null)
              Padding(
                padding: const EdgeInsets.fromLTRB(20, 8, 20, 0),
                child: Text(_err!, style: T.s(14, 20, c: C.redDeep)),
              ),
            Padding(
              padding: const EdgeInsets.fromLTRB(20, 8, 20, 8),
              child: Btn('아이 등록 완료', color: onboardRed, busy: _busy, onTap: _busy ? null : _finish),
            ),
            Padding(
              padding: const EdgeInsets.only(bottom: 14),
              child: Text('아이는 나중에 내 가족에서 추가할 수도 있어요', style: T.c12m),
            ),
          ]),
        ),
      );

  Widget _label(String t) => onboardLabel(t);

  Widget _kidChips() => SingleChildScrollView(
        scrollDirection: Axis.horizontal,
        child: Row(children: [
          for (var i = 0; i < _kids.length; i++) ...[
            memberChip(
              _kids[i].name.text.trim().isEmpty ? _order[i] : '${_order[i]} ${_kids[i].name.text.trim()}',
              i == _sel,
              () => setState(() {
                _sel = i;
                _err = null;
              }),
            ),
            const SizedBox(width: 8),
          ],
          if (_kids.length < _order.length)
            Tap(
              label: '아이 추가',
              onTap: _busy ? null : () => setState(() {
                _kids.add(KidDraft());
                _sel = _kids.length - 1;
                _err = null;
              }),
              child: Container(
                height: 38,
                padding: const EdgeInsets.symmetric(horizontal: 14),
                decoration: BoxDecoration(
                  borderRadius: BorderRadius.circular(999),
                  border: Border.all(color: C.dashed),
                ),
                child: Row(mainAxisSize: MainAxisSize.min, children: [
                  const Icon(Icons.add_rounded, size: 17, color: C.body),
                  const SizedBox(width: 2),
                  Text('아이 추가', style: T.s(14, 20, w: FontWeight.w600, c: C.body)),
                ]),
              ),
            ),
          // 아직 서버에 저장하지 않은 아이만 뺄 수 있다
          if (_kids.length > 1 && !_profileSaved)
            TextButton(
              onPressed: _busy ? null : _removeKid,
              child: Text('${_order[_sel]} 빼기', style: T.s(13, 18, c: C.mute).copyWith(decoration: TextDecoration.underline)),
            ),
        ]),
      );

  void _removeKid() => setState(() {
        _kids.removeAt(_sel).dispose();
        _sel = (_sel - 1).clamp(0, _kids.length - 1);
      });

  Widget _nameField() => TextField(
        key: ValueKey('kid-name:${_k.id}'),
        controller: _k.name,
        maxLength: 20,
        onChanged: (_) => setState(() {}),
        decoration: _input('이름 입력').copyWith(
          suffixIcon: _k.name.text.isEmpty
              ? null
              : IconButton(
                  tooltip: '이름 지우기',
                  onPressed: () => setState(_k.name.clear),
                  icon: const Icon(Icons.close_rounded, size: 20, color: C.body),
                ),
        ),
      );

  Widget _ageChips() => SingleChildScrollView(
        scrollDirection: Axis.horizontal,
        child: Row(children: [
          for (var a = 4; a <= 8; a++) ...[
            _chip('만 $a세', _k.age == a, () => setState(() => _k.age = a)),
            const SizedBox(width: 10),
          ],
        ]),
      );

  Widget _place() {
    const kinds = ['elementary_school', 'kindergarten', 'daycare'];
    final k = _k;
    return Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
      Container(
        padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 10),
        decoration: BoxDecoration(color: const Color(0xFFFFF8E1), borderRadius: BorderRadius.circular(10)),
        child: Text(
          k.kind == 'elementary_school' ? '학교를 등록하면 급식 정보를 자동으로 가져와요!' : '기관을 등록하면 식단표 사진으로 급식을 가져올 수 있어요!',
          textAlign: TextAlign.center,
          style: T.s(13, 19, w: FontWeight.w600, c: const Color(0xFF8A6100)),
        ),
      ),
      const SizedBox(height: 10),
      Seg(
        items: [for (final x in kinds) mealSourceKinds[x]!],
        index: kinds.indexOf(k.kind),
        onChanged: k.sourceSaved
            ? (_) => showToast('급식 출처는 내 가족 › 급식에서 바꿀 수 있어요')
            : (i) => setState(() {
                  k.kind = kinds[i];
                  _err = null;
                }),
      ),
      const SizedBox(height: 10),
      if (k.kind == 'elementary_school') ..._schoolSearch(k) else
        TextField(
          key: ValueKey('inst:${k.id}'),
          controller: k.institution,
          maxLength: 100,
          enabled: !k.sourceSaved,
          onChanged: (_) => setState(() {}),
          decoration: _input('${mealSourceKinds[k.kind]} 이름 (예: 우리 ${mealSourceKinds[k.kind]})'),
        ),
      if (k.hasPlace) ...[
        const SizedBox(height: 10),
        Btn(
          k.mealsFetched ? '급식 정보 가져오기 완료' : '급식 정보 가져오기',
          color: _navy,
          height: 50,
          fontSize: 16,
          radius: 14,
          busy: _busy,
          onTap: _busy ? null : () => _fetchMeals(k),
        ),
      ],
    ]);
  }

  List<Widget> _schoolSearch(KidDraft k) {
    if (k.school != null) {
      return [
        Container(
          padding: const EdgeInsets.fromLTRB(16, 4, 4, 4),
          decoration: BoxDecoration(borderRadius: BorderRadius.circular(14), border: Border.all(color: C.border)),
          child: Row(children: [
            Expanded(
              child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                Text(k.school!.name, style: T.s(16, 22, w: FontWeight.w600)),
                Text(k.school!.region, style: T.c12m),
              ]),
            ),
            if (!k.sourceSaved)
              IconButton(
                tooltip: '학교 다시 고르기',
                onPressed: () => setState(() => k.school = null),
                icon: const Icon(Icons.close_rounded, size: 20, color: C.body),
              ),
          ]),
        ),
      ];
    }
    return [
      Row(children: [
        Expanded(
          child: TextField(
            key: ValueKey('q:${k.id}'),
            controller: k.query,
            maxLength: 100,
            textInputAction: TextInputAction.search,
            onSubmitted: (_) => _search(k),
            decoration: _input('학교 이름 (예: 서울초)'),
          ),
        ),
        const SizedBox(width: 8),
        SizedBox(width: 76, child: Btn('검색', color: onboardRed, height: 50, fontSize: 15, radius: 14, busy: _searching, onTap: () => _search(k))),
      ]),
      if (k.searched && k.results.isEmpty) ...[
        const SizedBox(height: 8),
        Text('찾는 학교가 없어요. 이름을 다르게 적어 보세요.', style: T.c13m),
      ],
      if (k.results.isNotEmpty) ...[
        const SizedBox(height: 8),
        Container(
          decoration: BoxDecoration(borderRadius: BorderRadius.circular(14), border: Border.all(color: C.border)),
          child: Column(children: [
            for (var i = 0; i < k.results.length && i < 6; i++)
              Tap(
                label: '${k.results[i].name} ${k.results[i].region} 선택',
                onTap: () => setState(() {
                  k.school = k.results[i];
                  k.results = const [];
                }),
                child: Container(
                  padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 12),
                  decoration: BoxDecoration(border: i == 0 ? null : const Border(top: BorderSide(color: C.line))),
                  child: Row(children: [
                    Expanded(
                      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                        Text(k.results[i].name, style: T.t16),
                        Text(k.results[i].region, style: T.c12m),
                      ]),
                    ),
                    Text('선택', style: T.s(14, 20, w: FontWeight.w700, c: onboardRed)),
                  ]),
                ),
              ),
          ]),
        ),
      ],
    ];
  }

  Widget _chip(String label, bool on, VoidCallback onTap, {bool small = false}) => onboardChip(label, on, onTap, small: small);

  InputDecoration _input(String hint) => onboardInput(hint);

  // ── 동작 ──

  Future<void> _search(KidDraft k) async {
    final q = k.query.text.trim();
    if (q.length < 2) {
      setState(() => _err = '학교 이름을 두 글자 이상 입력해 주세요.');
      return;
    }
    FocusManager.instance.primaryFocus?.unfocus();
    setState(() {
      _searching = true;
      _err = null;
    });
    try {
      final (items, _) = await AppScope.read(context).schoolMeals.searchSchools(q);
      if (mounted) {
        setState(() {
          k.results = items;
          k.searched = true;
        });
      }
    } on ApiException catch (e) {
      if (mounted) setState(() => _err = e.code == 'SCHOOL_DIRECTORY_UNAVAILABLE' ? '학교 검색을 잠시 후 다시 시도해 주세요.' : e.userMessage);
    }
    if (mounted) setState(() => _searching = false);
  }

  /// 이름이 빈 아이가 있으면 그 아이를 고르고 false
  bool _checkNames() {
    for (var i = 0; i < _kids.length; i++) {
      if (_kids[i].name.text.trim().isEmpty) {
        setState(() {
          _sel = i;
          _err = widget.inSheet ? '이름(별명)을 입력해 주세요.' : '${_order[i]}의 이름(별명)을 입력해 주세요.';
        });
        return false;
      }
    }
    return true;
  }

  /// 가족 구성원과 알레르기를 저장한다. 목록 PATCH는 전체 교체라, 저장 직전 최신 프로필을 읽어
  /// 이미 있는 다른 구성원(다른 기기에서 먼저 등록한 보호자·아이)과 그 알레르기는 그대로 두고 이번에 입력한 아이만 더하거나 바꾼다.
  /// 보호자가 없으면 ② 보호자 등록에서 받은 이름(없으면 '보호자')으로 한 명을 만들고, 있으면 이름을 적었을 때만 바꾼다.
  /// 보호자 알레르기는 이번에 정했을 때만 바꾸고, '모름'이면 저장된 값을 그대로 둔다.
  /// 저장 뒤에도 온보딩을 끝내지 않도록 가족 정보 새로 고침(refreshFamily)은 완료 화면에서 한다.
  Future<void> _saveProfile() async {
    if (widget.inSheet) return _addToFamily();
    final s = SessionScope.read(context);
    final hid = s.householdId!;
    final prof = await s.api.profile(hid);
    final adult = prof.members.where((x) => !x.isChild).firstOrNull;
    _parentId ??= adult?.memberId ?? newUuidV4();
    final kidIds = {for (final k in _kids) k.id};
    final kids = [
      for (final k in _kids)
        ProfileMember(memberId: k.id, kind: 'child', nickname: k.name.text.trim(), age: k.age, affiliation: k.kind),
    ];
    final me = widget.adult;
    final myName = me?.name.text.trim() ?? '';
    final members = [
      if (adult == null) ProfileMember(memberId: _parentId!, kind: 'adult', nickname: myName.isEmpty ? '보호자' : myName),
      for (final x in prof.members)
        if (!kidIds.contains(x.memberId))
          x.memberId == _parentId && myName.isNotEmpty ? ProfileMember(memberId: x.memberId, kind: x.kind, nickname: myName) : x,
      ...kids,
    ];
    ProfileAllergy allergyFor(ProfileMember x) {
      for (final k in _kids) {
        if (k.id == x.memberId) return ProfileAllergy(k.id, k.allergy.status, [...k.allergy.ingredients]);
      }
      final saved = prof.allergyOf(x.memberId);
      if (x.memberId == _parentId && me != null && me.allergy.status != 'unknown' && (adult == null || me.allergyEdited)) {
        return ProfileAllergy(x.memberId, me.allergy.status, [...me.allergy.ingredients]);
      }
      return saved;
    }

    try {
      s.profile = await s.api.patchProfile(hid, {
        'expected_version': prof.version,
        'members': [for (final x in members) x.toJson()],
        // 알레르기는 민감정보 동의가 있을 때만 보낸다(없으면 서버가 '모름'으로 둔다).
        if (widget.sensitive) 'allergies': [for (final x in members) allergyFor(x).toJson()],
      });
    } on ApiException catch (e) {
      final locs = invalidAllergyLocs(e);
      if (locs.isNotEmpty) {
        // allergies[i]는 members[i]와 같은 순서
        for (final (i, j) in locs) {
          if (i < 0 || i >= members.length) continue;
          final id = members[i].memberId;
          if (id == _parentId) {
            me?.allergy.invalid.add(j);
          } else {
            for (final k in _kids) {
              if (k.id == id) k.allergy.invalid.add(j);
            }
          }
        }
        final adultBad = locs.any((l) => l.$1 >= 0 && l.$1 < members.length && members[l.$1].memberId == _parentId);
        throw ApiException(422,
            message: adultBad
                ? "보호자 알레르기에 아직 저장할 수 없는 재료가 있어요. 보호자 등록으로 돌아가 빼 주세요. 그 재료만 알레르기라면 '아직 몰라요'로 두세요."
                : "아직 저장할 수 없는 알레르기 재료가 있어요. 빨간 재료를 빼 주세요. 그 재료만 알레르기라면 '아직 몰라요'로 두세요.");
      }
      if (e.code == 'VERSION_CONFLICT') throw ApiException(409, message: '다른 곳에서 가족 정보가 먼저 바뀌었어요. 다시 눌러 주세요.');
      rethrow;
    }
    _profileSaved = true;
  }

  /// 내 가족 시트: 최신 프로필에 이 아이만 더하거나(다시 누르면 같은 ID로 교체) 바꾼다. 다른 구성원의 알레르기는 그대로 보낸다.
  Future<void> _addToFamily() async {
    final s = SessionScope.read(context);
    final hid = s.householdId!;
    final k = _kids.first;
    final prof = await s.api.profile(hid);
    final kid = ProfileMember(memberId: k.id, kind: 'child', nickname: k.name.text.trim(), age: k.age, affiliation: k.kind);
    final exists = prof.members.any((x) => x.memberId == k.id);
    final members = [for (final x in prof.members) x.memberId == k.id ? kid : x, if (!exists) kid];
    final idx = members.indexWhere((x) => x.memberId == k.id);
    try {
      s.profile = await s.api.patchProfile(hid, {
        'expected_version': prof.version,
        'members': [for (final x in members) x.toJson()],
        if (widget.sensitive)
          'allergies': [
            for (final x in members)
              x.memberId == k.id ? ProfileAllergy(k.id, k.allergy.status, [...k.allergy.ingredients]).toJson() : prof.allergyOf(x.memberId).toJson(),
          ],
      });
    } on ApiException catch (e) {
      final locs = invalidAllergyLocs(e);
      if (locs.isNotEmpty) {
        for (final (i, j) in locs) {
          if (i == idx) k.allergy.invalid.add(j);
        }
        throw ApiException(422, message: '등록할 수 없는 알레르기 재료가 있어요. 빨간 재료를 고쳐 주세요.');
      }
      if (e.code == 'VERSION_CONFLICT') throw ApiException(409, message: '다른 곳에서 가족 정보가 먼저 바뀌었어요. 다시 저장해 주세요.');
      rethrow;
    }
    _profileSaved = true;
  }

  Future<void> _saveSource(KidDraft k) async {
    if (k.sourceSaved || !k.hasPlace) return;
    final meals = AppScope.read(context).schoolMeals;
    final st = await meals.source(k.id);
    await meals.putSource(k.id,
        expectedVersion: st.version,
        kind: k.kind,
        schoolId: k.kind == 'elementary_school' ? k.school!.schoolId : null,
        institutionName: k.kind == 'elementary_school' ? null : k.institution.text.trim());
    k.sourceSaved = true;
  }

  /// '급식 정보 가져오기': 아이·급식 출처를 저장한 뒤, 초등학교는 NEIS 조회(급식 화면과 같은 등록 작업),
  /// 유치원·어린이집은 급식 화면의 식단표 사진 등록으로 이어 간다. 부모가 확인한 급식만 저장된다.
  Future<void> _fetchMeals(KidDraft k) async {
    if (widget.demo) {
      showToast(k.kind == 'elementary_school'
          ? '시연에서는 급식을 가져오지 않아요. 실제 앱은 NEIS에서 이번 달 급식을 불러와요'
          : '시연에서는 급식을 가져오지 않아요. 실제 앱은 식단표 사진으로 급식을 등록해요');
      return;
    }
    if (!_checkNames()) return;
    FocusManager.instance.primaryFocus?.unfocus();
    final m = AppScope.read(context);
    setState(() {
      _busy = true;
      _err = null;
    });
    try {
      await _saveProfile();
      await _saveSource(k);
      if (!mounted) return;
      if (k.kind == 'elementary_school') {
        final t = m.today;
        final first = DateTime(t.year, t.month, 1), last = DateTime(t.year, t.month + 1, 0);
        final jobId = await m.schoolMeals.importNeis(k.id, ymd(first), ymd(last));
        await m.session.prefs.setString(schoolMealJobKey(m.session.householdId!), jobId); // 화면이 닫혀도 이어서 확인
        if (!mounted) return;
        final done = await Navigator.of(context)
            .push<bool>(MaterialPageRoute(builder: (_) => AppScope(model: m, child: SchoolMealJobScreen(jobId: jobId, closeWhenSaved: true))));
        if (done == true && mounted) {
          setState(() => k.mealsFetched = true);
          showToast('급식 등록을 완료했어요');
        }
      } else {
        await Navigator.of(context)
            .push<void>(MaterialPageRoute(builder: (_) => AppScope(model: m, child: LunchScreen(kidId: k.id))));
        // 식단표를 실제로 등록해 부모가 확인·저장한 급식이 있을 때만 완료로 표시한다(뒤로만 돌아오면 그대로)
        final t = m.today;
        final (_, saved) = await m.schoolMeals.meals(k.id, ymd(DateTime(t.year, t.month, 1)), ymd(DateTime(t.year, t.month + 2, 0)));
        if (mounted) setState(() => k.mealsFetched = saved.isNotEmpty);
      }
    } on ApiException catch (e) {
      if (mounted) {
        setState(() => _err = switch (e.code) {
              'SCHOOL_NOT_FOUND' => '이 학교를 찾을 수 없어요. 다시 검색해 주세요.',
              'SCHOOL_DIRECTORY_UNAVAILABLE' || 'NEIS_UNAVAILABLE' => '급식 정보를 잠시 후 다시 가져와 주세요. 아이 등록은 계속할 수 있어요.',
              _ => e.userMessage,
            });
      }
    }
    if (mounted) setState(() => _busy = false);
  }

  Future<void> _finish() async {
    FocusManager.instance.primaryFocus?.unfocus();
    if (!_checkNames()) return;
    final names = [for (final k in _kids) k.name.text.trim()];
    if (widget.demo) {
      widget.onDone(names);
      return;
    }
    setState(() {
      _busy = true;
      _err = null;
    });
    try {
      await _saveProfile();
      for (final k in _kids) {
        await _saveSource(k);
      }
      if (mounted) widget.onDone(names);
    } on ApiException catch (e) {
      if (mounted) setState(() => _err = e.userMessage);
    }
    if (mounted) setState(() => _busy = false);
  }
}

// ───────────────────────── 완료 축하(폭죽) ─────────────────────────

class OnboardingCelebration extends StatelessWidget {
  const OnboardingCelebration({super.key, required this.kidNames, required this.onStart});
  final List<String> kidNames;
  final Future<void> Function() onStart;

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      backgroundColor: Colors.white,
      body: Stack(children: [
        SafeArea(
          child: Column(children: [
            const SizedBox(height: 20),
            const OnboardingNodes(step: 3),
            Expanded(
              child: Center(
                child: Padding(
                  padding: const EdgeInsets.symmetric(horizontal: 28),
                  child: Column(mainAxisSize: MainAxisSize.min, children: [
                    Container(
                      width: 96,
                      height: 96,
                      decoration: const BoxDecoration(color: Color(0xFFFFEDEB), shape: BoxShape.circle),
                      child: const Center(child: Ic('check', size: 48, color: onboardRed, stroke: 3.2)),
                    ),
                    const SizedBox(height: 24),
                    Text('준비가 끝났어요!', textAlign: TextAlign.center, style: T.s(26, 34, w: FontWeight.w800, ls: -0.4)),
                    const SizedBox(height: 10),
                    Text('우리 가족 저녁을\n원잇과 함께 정해 볼까요?', textAlign: TextAlign.center, style: T.s(16, 24, c: C.body)),
                  ]),
                ),
              ),
            ),
            Padding(
              padding: const EdgeInsets.fromLTRB(20, 8, 20, 20),
              child: _StartBtn(onStart: onStart),
            ),
          ]),
        ),
        const Positioned.fill(child: IgnorePointer(child: Confetti())),
      ]),
    );
  }
}

class _StartBtn extends StatefulWidget {
  const _StartBtn({required this.onStart});
  final Future<void> Function() onStart;
  @override
  State<_StartBtn> createState() => _StartBtnState();
}

class _StartBtnState extends State<_StartBtn> {
  bool _busy = false;
  @override
  Widget build(BuildContext context) => Btn('원잇 시작하기', color: onboardRed, busy: _busy, onTap: _busy
      ? null
      : () async {
          setState(() => _busy = true);
          await widget.onStart();
          if (mounted) setState(() => _busy = false);
        });
}

/// 한 번 터지는 폭죽: 화면 아래 양쪽에서 색종이·리본이 솟았다가 떨어진다.
/// 화면 중간쯤(높이의 약 15~35%)까지만 짧게 솟고, 1.6초 안에 끝난다.
class Confetti extends StatefulWidget {
  const Confetti({super.key, this.count = 110, this.duration = const Duration(milliseconds: 1600), this.power = 1});
  final int count;
  final Duration duration;
  /// 솟는 힘(1이면 화면 높이의 약 15~35%). 낮추면 덜 높이 솟는다.
  final double power;
  @override
  State<Confetti> createState() => _ConfettiState();
}

class _ConfettiState extends State<Confetti> with SingleTickerProviderStateMixin {
  late final AnimationController _c = AnimationController(vsync: this, duration: widget.duration)..forward();
  late final List<_Piece> _pieces;

  static const _colors = [onboardRed, Color(0xFFFFC542), Color(0xFF3DBE8B), Color(0xFF4C7DF0), Color(0xFF12B5A3), Color(0xFFFF8FB1), Color(0xFFFF9F43)];

  @override
  void initState() {
    super.initState();
    final r = math.Random(7);
    _pieces = [
      for (var i = 0; i < widget.count; i++)
        _Piece(
          left: i.isEven,
          // 위쪽 안쪽으로 비스듬히 쏜다(왼쪽 조각은 오른쪽으로, 오른쪽 조각은 왼쪽으로)
          angle: (i.isEven ? 1 : -1) * (0.25 + r.nextDouble() * 0.55),
          speed: 0.8 + r.nextDouble() * 0.45,
          spin: (r.nextDouble() - .5) * 14,
          size: 5 + r.nextDouble() * 6,
          kind: r.nextInt(3), // 0 동그라미, 1 네모, 2 리본
          color: _colors[r.nextInt(_colors.length)],
          delay: r.nextDouble() * 0.12,
        ),
    ];
  }

  @override
  void dispose() {
    _c.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) => AnimatedBuilder(
        animation: _c,
        builder: (context, _) => CustomPaint(painter: _ConfettiPainter(_pieces, _c.value, widget.power)),
      );
}

class _Piece {
  _Piece({required this.left, required this.angle, required this.speed, required this.spin, required this.size, required this.kind, required this.color, required this.delay});
  final bool left;
  final double angle, speed, spin, size, delay;
  final int kind;
  final Color color;
}

class _ConfettiPainter extends CustomPainter {
  _ConfettiPainter(this.pieces, this.t, [this.power = 1]);
  final List<_Piece> pieces;
  final double t;
  final double power;

  @override
  void paint(Canvas canvas, Size size) {
    if (t >= 1) return;
    final h = size.height;
    for (final p in pieces) {
      final lt = ((t - p.delay) / (1 - p.delay)).clamp(0.0, 1.0);
      if (lt <= 0) continue;
      final origin = Offset(p.left ? size.width * .08 : size.width * .92, h * .9);
      // 위로(-y) 쏘고 중력으로 떨어진다(화면 높이 기준)
      // 가장 높이 솟는 높이 = (v·cos)² / (2·중력) ≈ 화면 높이의 0.15~0.35
      final v = p.speed * h * power;
      final dx = math.sin(p.angle) * v * lt * 0.55;
      final dy = -math.cos(p.angle) * v * lt + 0.5 * (h * 2.2 * power) * lt * lt;
      final pos = origin + Offset(dx, dy);
      final alpha = lt > .75 ? (1 - lt) / .25 : 1.0;
      final paint = Paint()..color = p.color.withValues(alpha: alpha);
      canvas.save();
      canvas.translate(pos.dx, pos.dy);
      canvas.rotate(p.spin * lt);
      switch (p.kind) {
        case 0:
          canvas.drawCircle(Offset.zero, p.size / 2, paint);
        case 1:
          canvas.drawRect(Rect.fromCenter(center: Offset.zero, width: p.size, height: p.size * .7), paint);
        default:
          canvas.drawRRect(RRect.fromRectAndRadius(Rect.fromCenter(center: Offset.zero, width: p.size * .45, height: p.size * 2.2), const Radius.circular(2)), paint);
      }
      canvas.restore();
    }
  }

  @override
  bool shouldRepaint(_ConfettiPainter old) => old.t != t;
}
