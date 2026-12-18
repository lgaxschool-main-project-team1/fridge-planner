// 처음 설치한 부모의 온보딩 2단계: ① 약관 동의(필수 2개 + 민감정보 선택) → ② 아이 등록(학교·기관과 급식 가져오기) → 완료 축하(폭죽).
// 진행 노드로 지금 단계와 끝낸 단계를 보여 준다. 끝나면 코치마크로 이어진다.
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
import 'allergy_editor.dart';
import 'docs.dart';

/// 온보딩 강조색(다홍)
const onboardRed = Color(0xFFFF4237);
const _navy = Color(0xFF1B2333);
const consentHeroAsset = 'assets/brand/consent_hero.png';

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

/// 2단계 진행 노드. [step] 0=약관 동의, 1=아이 등록, 2=모두 끝남. 끝낸 노드는 체크로 바뀐다.
class OnboardingNodes extends StatelessWidget {
  const OnboardingNodes({super.key, required this.step});
  final int step;

  static const labels = ['약관 동의', '아이 등록'];

  @override
  Widget build(BuildContext context) {
    Widget node(int i) {
      final done = step > i;
      final now = step == i;
      return Semantics(
        label: '${i + 1}단계 ${labels[i]}${done ? ' 완료' : now ? ' 진행 중' : ''}',
        child: ExcludeSemantics(
          child: Column(mainAxisSize: MainAxisSize.min, children: [
            AnimatedContainer(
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
            const SizedBox(height: 6),
            Text(done ? '${labels[i]} 완료' : now ? '${labels[i]} 중' : labels[i],
                style: T.s(12.5, 16, w: done || now ? FontWeight.w700 : FontWeight.w500, c: done ? onboardRed : now ? C.ink : C.disabled)),
          ]),
        ),
      );
    }

    return Padding(
      padding: const EdgeInsets.symmetric(horizontal: 36),
      child: Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
        node(0),
        Expanded(
          child: Padding(
            padding: const EdgeInsets.only(top: 14, left: 6, right: 6),
            child: ClipRRect(
              borderRadius: BorderRadius.circular(2),
              child: LinearProgressIndicator(
                value: step >= 1 ? 1 : 0,
                minHeight: 3,
                color: onboardRed,
                backgroundColor: C.line,
              ),
            ),
          ),
        ),
        node(1),
      ]),
    );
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

  @override
  void initState() {
    super.initState();
    final c = SessionScope.read(context).consents;
    // 동의를 이미 마쳤으면(앱을 닫았다 연 경우) 아이 등록부터 이어 간다
    _step = !widget.demo && c != null && c.serviceUse ? 1 : 0;
    _sen = !widget.demo && (c?.allergySensitiveData ?? false);
  }

  @override
  Widget build(BuildContext context) => AnimatedSwitcher(
        duration: const Duration(milliseconds: 280),
        child: switch (_step) {
          0 => ConsentStep(key: const ValueKey('consent'), demo: widget.demo, onDone: _afterConsent),
          1 => KidRegisterStep(key: const ValueKey('kids'), demo: widget.demo, sensitive: _sen, onDone: (names) => setState(() {
                _kidNames = names;
                _step = 2;
              })),
          _ => OnboardingCelebration(key: const ValueKey('done'), kidNames: _kidNames, onStart: _start),
        },
      );

  Future<void> _afterConsent(bool sen) async {
    _sen = sen;
    final s = SessionScope.read(context);
    // 이미 가족 구성원이 있는 가구(동의만 다시 받는 경우)는 아이 등록을 건너뛴다(기존 구성원을 덮어쓰지 않는다).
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
              Text('동의하지 않아도 시작할 수 있어요. 알레르기 동의는 내 가족 탭에서 언제든 바꿀 수 있어요.', style: T.c12m),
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

// ───────────────────────── ② 아이 등록 ─────────────────────────

/// 등록 중인 아이 한 명
class KidDraft {
  KidDraft() : id = newUuidV4();
  final String id;
  final name = TextEditingController();
  int age = 7;
  final allergy = AllergyDraft('unknown', const []);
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
  const KidRegisterStep({super.key, required this.onDone, this.demo = false, this.sensitive = true, this.inSheet = false});
  final void Function(List<String> kidNames) onDone;
  final bool demo;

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
  final _custom = TextEditingController();

  /// 보호자(나) 알레르기. 도전 채소는 가족 모두의 알레르기가 정해져야 고를 수 있다(서버 allergy_unconfirmed).
  final _parentAllergy = AllergyDraft('unknown', const []);
  final _parentCustom = TextEditingController();

  /// 서버에 아이를 저장했는지(급식 출처는 저장된 아이에게만 정할 수 있다)
  bool _profileSaved = false;
  String? _parentId;

  KidDraft get _k => _kids[_sel];

  @override
  void dispose() {
    for (final k in _kids) {
      k.dispose();
    }
    _custom.dispose();
    _parentCustom.dispose();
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

  /// 이름·나이·알레르기·학교/기관(급식 정보 가져오기) 입력 칸. 가입 화면과 내 가족 시트가 함께 쓴다.
  List<Widget> _fields() => [
        _label('이름(별명)'),
        _nameField(),
        const SizedBox(height: 16),
        _label('나이'),
        _ageChips(),
        const SizedBox(height: 16),
        _label('알레르기'),
        if (widget.sensitive) ...[
          Text('피해야 할 재료를 골라 주세요', style: T.c12m),
          const SizedBox(height: 8),
          _allergyChips(_k.allergy, _custom),
        ] else
          _allergyOff(),
        const SizedBox(height: 20),
        _label('학교 / 기관 등록'),
        _place(),
      ];

  Widget _page() => Scaffold(
        backgroundColor: Colors.white,
        body: SafeArea(
          child: Column(children: [
            Expanded(
              child: ListView(padding: const EdgeInsets.fromLTRB(20, 20, 20, 16), children: [
                if (widget.demo) const SubTop('처음 설정 (시연)'),
                const OnboardingNodes(step: 1),
                const SizedBox(height: 20),
                Text('아이 등록', style: T.s(24, 33, w: FontWeight.w800, ls: -0.4)),
                const SizedBox(height: 12),
                _kidChips(),
                const SizedBox(height: 18),
                Text('아이 정보 입력', style: T.s(18, 26, w: FontWeight.w800)),
                const SizedBox(height: 12),
                ..._fields(),
                if (widget.sensitive) ...[
                  const SizedBox(height: 24),
                  const Divider(height: 1, color: C.line),
                  const SizedBox(height: 20),
                  Text('보호자(나) 알레르기', style: T.s(18, 26, w: FontWeight.w800)),
                  const SizedBox(height: 4),
                  Text('도전 채소는 가족 모두의 알레르기를 정해야 고를 수 있어요. 아직 모르면 "모름"으로 두고 내 가족에서 바꿀 수 있어요.',
                      style: T.c12m),
                  const SizedBox(height: 10),
                  _allergyChips(_parentAllergy, _parentCustom),
                ],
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

  Widget _label(String t) => Padding(padding: const EdgeInsets.only(bottom: 8), child: Text(t, style: T.s(14, 20, w: FontWeight.w700)));

  Widget _kidChips() => SingleChildScrollView(
        scrollDirection: Axis.horizontal,
        child: Row(children: [
          for (var i = 0; i < _kids.length; i++) ...[
            Tap(
              label: '${_order[i]} ${_kids[i].name.text.trim()}',
              selected: i == _sel,
              onTap: () => setState(() {
                _sel = i;
                _err = null;
              }),
              child: Container(
                height: 38,
                padding: const EdgeInsets.symmetric(horizontal: 14),
                decoration: BoxDecoration(
                  color: i == _sel ? onboardRed : C.subtle,
                  borderRadius: BorderRadius.circular(999),
                ),
                child: Row(mainAxisSize: MainAxisSize.min, children: [
                  Text(
                    _kids[i].name.text.trim().isEmpty ? _order[i] : '${_order[i]} ${_kids[i].name.text.trim()}',
                    style: T.s(14, 20, w: FontWeight.w700, c: i == _sel ? Colors.white : C.body),
                  ),
                  if (i == _sel) ...[
                    const SizedBox(width: 4),
                    const Icon(Icons.edit_rounded, size: 15, color: Colors.white),
                  ],
                ]),
              ),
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
        decoration: _input('실명 대신 별명으로 적어 주세요 (예: 서연)').copyWith(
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
            const SizedBox(width: 8),
          ],
        ]),
      );

  /// 민감정보에 동의하지 않았을 때: 알레르기는 받지 않고 이유와 바꾸는 곳을 알려 준다.
  Widget _allergyOff() => Container(
        width: double.infinity,
        padding: const EdgeInsets.all(14),
        decoration: BoxDecoration(color: C.subtle, borderRadius: BorderRadius.circular(12)),
        child: Text(
          '민감정보(알레르기)에 동의하지 않아 알레르기는 "모름"으로 둬요. 저녁을 승인하기 전에 재료를 한 번 더 확인해요. '
          '동의는 내 가족 탭에서 켤 수 있어요.',
          style: T.s(13.5, 20, c: C.ink),
        ),
      );

  Widget _allergyChips(AllergyDraft d, TextEditingController customField) {
    void toggle(String a) => setState(() {
          d.invalid.clear();
          if (d.ingredients.contains(a)) {
            d.ingredients.remove(a);
          } else {
            d.ingredients.add(a);
          }
          d.status = d.ingredients.isEmpty ? 'unknown' : 'present';
        });
    void addCustom() {
      final t = customField.text.trim();
      if (t.isEmpty) return;
      if (!d.ingredients.contains(t)) toggle(t);
      customField.clear();
    }

    final custom = [for (final x in d.ingredients) if (!standardAllergens.contains(x)) x];
    return Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
      Wrap(spacing: 6, runSpacing: 8, children: [
        // 아직 모르면 '모름'을 고른다(기본값). 모름은 저녁 승인 전에 한 번 더 확인한다.
        _chip('모름', d.status == 'unknown', () => setState(() {
              d.ingredients.clear();
              d.invalid.clear();
              d.status = 'unknown';
            }), small: true),
        _chip('없어요', d.status == 'absent', () => setState(() {
              d.ingredients.clear();
              d.invalid.clear();
              d.status = d.status == 'absent' ? 'unknown' : 'absent';
            }), small: true),
        for (final a in [...standardAllergens, ...custom]) _chip(a, d.ingredients.contains(a), () => toggle(a), small: true),
      ]),
      const SizedBox(height: 10),
      TextField(
        controller: customField,
        maxLength: 30,
        textInputAction: TextInputAction.done,
        onSubmitted: (_) => addCustom(),
        decoration: _input('다른 재료 직접 입력 (예: 브로콜리)').copyWith(
          suffixIcon: TextButton(onPressed: addCustom, child: Text('추가', style: T.s(14, 20, w: FontWeight.w700))),
        ),
      ),
      const SizedBox(height: 6),
      Text(
        switch (d.status) {
          'absent' => '알레르기가 없다고 저장해요.',
          'present' => '고른 재료와 그 재료가 든 양념(간장→대두·밀)까지 저녁 계획에서 빼요.',
          _ => '아직 모르면 "모름"으로 저장하고, 저녁 승인 전에 한 번 더 확인해요.',
        },
        style: T.c12m,
      ),
      if (d.invalid.isNotEmpty) ...[
        const SizedBox(height: 4),
        Text('등록할 수 없는 재료가 있어요. 빨간 재료를 빼고 다시 저장해 주세요.', style: T.s(13, 19, c: C.redDeep)),
      ],
    ]);
  }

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
          k.mealsFetched ? '급식 정보 가져오기 완료 ✓' : '급식 정보 가져오기',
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

  Widget _chip(String label, bool on, VoidCallback onTap, {bool small = false}) => Tap(
        label: label,
        selected: on,
        onTap: onTap,
        child: Container(
          height: small ? 34 : 38,
          padding: EdgeInsets.symmetric(horizontal: small ? 12 : 16),
          decoration: BoxDecoration(
            color: on ? onboardRed : Colors.white,
            borderRadius: BorderRadius.circular(999),
            border: Border.all(color: on ? onboardRed : C.border),
          ),
          child: Center(widthFactor: 1, child: Text(label, style: T.s(small ? 13.5 : 14.5, 19, w: FontWeight.w600, c: on ? Colors.white : C.ink))),
        ),
      );

  InputDecoration _input(String hint) => InputDecoration(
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
  /// 보호자가 없으면 '보호자' 한 명을 만든다. 보호자 알레르기는 이번에 정했을 때만 바꾸고, '모름'이면 저장된 값을 그대로 둔다.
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
    final members = [
      if (adult == null) ProfileMember(memberId: _parentId!, kind: 'adult', nickname: '보호자'),
      for (final x in prof.members)
        if (!kidIds.contains(x.memberId)) x,
      ...kids,
    ];
    ProfileAllergy allergyFor(ProfileMember x) {
      for (final k in _kids) {
        if (k.id == x.memberId) return ProfileAllergy(k.id, k.allergy.status, [...k.allergy.ingredients]);
      }
      final saved = prof.allergyOf(x.memberId);
      if (x.memberId == _parentId && _parentAllergy.status != 'unknown') {
        return ProfileAllergy(x.memberId, _parentAllergy.status, [..._parentAllergy.ingredients]);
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
            _parentAllergy.invalid.add(j);
          } else {
            for (final k in _kids) {
              if (k.id == id) k.allergy.invalid.add(j);
            }
          }
        }
        throw ApiException(422, message: '등록할 수 없는 알레르기 재료가 있어요. 빨간 재료를 고쳐 주세요.');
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
            .push<bool>(MaterialPageRoute(builder: (_) => AppScope(model: m, child: SchoolMealJobScreen(jobId: jobId))));
        if (done == true && mounted) setState(() => k.mealsFetched = true);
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
    final who = kidNames.isEmpty ? '우리 아이' : kidNames.join('·');
    return Scaffold(
      backgroundColor: Colors.white,
      body: Stack(children: [
        SafeArea(
          child: Column(children: [
            const SizedBox(height: 20),
            const OnboardingNodes(step: 2),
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
                    Text('$who의 저녁을\n원잇과 함께 정해 볼까요?', textAlign: TextAlign.center, style: T.s(16, 24, c: C.body)),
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
class Confetti extends StatefulWidget {
  const Confetti({super.key, this.count = 110, this.duration = const Duration(milliseconds: 2600)});
  final int count;
  final Duration duration;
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
          speed: 0.95 + r.nextDouble() * 0.75,
          spin: (r.nextDouble() - .5) * 14,
          size: 5 + r.nextDouble() * 6,
          kind: r.nextInt(3), // 0 동그라미, 1 네모, 2 리본
          color: _colors[r.nextInt(_colors.length)],
          delay: r.nextDouble() * 0.18,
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
        builder: (context, _) => CustomPaint(painter: _ConfettiPainter(_pieces, _c.value)),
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
  _ConfettiPainter(this.pieces, this.t);
  final List<_Piece> pieces;
  final double t;

  @override
  void paint(Canvas canvas, Size size) {
    if (t >= 1) return;
    final h = size.height;
    for (final p in pieces) {
      final lt = ((t - p.delay) / (1 - p.delay)).clamp(0.0, 1.0);
      if (lt <= 0) continue;
      final origin = Offset(p.left ? size.width * .08 : size.width * .92, h * .9);
      // 위로(-y) 쏘고 중력으로 떨어진다(화면 높이 기준)
      final v = p.speed * h * 1.25;
      final dx = math.sin(p.angle) * v * lt * 0.55;
      final dy = -math.cos(p.angle) * v * lt + 0.5 * (h * 1.9) * lt * lt;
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
