import 'package:flutter/material.dart';

import '../../app/session.dart';
import '../../core/api.dart';
import '../../core/art.dart';
import '../../core/theme.dart';
import '../../core/widgets.dart';
import '../../data/models.dart';
import 'allergy_editor.dart';
import 'docs.dart';
import 'favorite_menus_screen.dart';
import 'onboarding_steps.dart';

/// 실연동 처음 설정(HTML onboard). 가구가 없으면 새로 만들거나 초대 코드로 참여한다.
class OnboardingScreen extends StatelessWidget {
  const OnboardingScreen({super.key});
  @override
  Widget build(BuildContext context) {
    final s = SessionScope.of(context);
    // 가구가 생기면 2단계 온보딩(약관 동의 → 아이 등록)으로 간다. 예전 한 화면 설정(OnboardingForm)은 남겨 둔다.
    return s.householdId == null ? const _HouseholdStep() : const OnboardingFlow();
  }
}

/// 시연 '처음 설정' 미리 보기(서버 저장 없음)
class OnboardingPreviewHost extends StatelessWidget {
  const OnboardingPreviewHost({super.key});
  @override
  Widget build(BuildContext context) => const OnboardingFlow(demo: true);
}

class _HouseholdStep extends StatefulWidget {
  const _HouseholdStep();
  @override
  State<_HouseholdStep> createState() => _HouseholdStepState();
}

class _HouseholdStepState extends State<_HouseholdStep> {
  final _code = TextEditingController();
  bool _busy = false;
  String? _err;

  @override
  void dispose() {
    _code.dispose();
    super.dispose();
  }

  /// 이미 만든 가구 ID. 생성은 성공했는데 조회만 실패했을 때 다시 눌러도 가구를 또 만들지 않는다(PR #232 리뷰).
  String? _createdHid;

  Future<void> _run(Future<void> Function() f) async {
    final session = SessionScope.read(context);
    setState(() {
      _busy = true;
      _err = null;
    });
    try {
      try {
        await f();
      } on ApiException catch (e) {
        if (e.code != 'ALREADY_MEMBER') rethrow;
        await session.loadHousehold(); // 이미 참여한 가족: 다시 불러온다
      }
    } on ApiException catch (e) {
      if (mounted) {
        setState(() => _err = switch (e.code) {
              'MEMBERSHIP_REVOKED' => '이 가족에서 접근이 철회된 계정이에요. 다시 함께하려면 부모에게 확인해 주세요.',
              'IDEMPOTENCY_CONFLICT' => '같은 요청이 다른 내용으로 처리됐어요. 코드를 다시 확인해 주세요.',
              'INVITATION_NOT_FOUND' => '초대 코드를 찾을 수 없거나 만료됐어요. 새 코드를 받아 주세요.',
              _ => _createdHid != null ? '가족은 만들었는데 정보를 불러오지 못했어요. 다시 누르면 불러오기만 해요.' : e.userMessage,
            });
      }
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  /// '초대 코드로 참여'를 펼쳤는지
  bool _invite = false;

  @override
  Widget build(BuildContext context) {
    final s = SessionScope.of(context);
    return Scaffold(
      backgroundColor: C.bg,
      body: SafeArea(
        child: LayoutBuilder(
          builder: (context, box) => SingleChildScrollView(
            padding: const EdgeInsets.fromLTRB(20, 28, 20, 16),
            child: ConstrainedBox(
              constraints: BoxConstraints(minHeight: box.maxHeight - 44),
              child: IntrinsicHeight(
                child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
                  Row(children: [const Logo(size: 36), const SizedBox(width: 10), Text('원잇', style: T.s(24, 32, w: FontWeight.w800))]),
                  const SizedBox(height: 32),
                  Text('환영해요!\n우리 가족만의 공간을\n만들어 볼까요?', style: T.s(26, 36, w: FontWeight.w800, ls: -0.4)),
                  Expanded(
                    child: Padding(
                      padding: const EdgeInsets.symmetric(vertical: 24),
                      child: Center(
                        child: Image.asset(familyFacesAsset, width: 250, semanticLabel: '함께 웃는 우리 가족 그림'),
                      ),
                    ),
                  ),
                  // 한 줄로 보이게 글자를 줄이고, 좁은 화면에서는 더 줄인다
                  FittedBox(
                    fit: BoxFit.scaleDown,
                    child: Text('부모가 가족 공간을 만들고, 다른 가족은 초대 코드로 참여해요.', maxLines: 1, style: T.c13m.copyWith(fontSize: 12)),
                  ),
                  const SizedBox(height: 14),
                  Btn('우리 가족 등록하기', color: onboardRed, busy: _busy && !_invite, onTap: _busy
                      ? null
                      : () => _run(() async {
                            _createdHid ??= await s.api.createHousehold('우리 가족');
                            await s.loadHousehold();
                          })),
                  const SizedBox(height: 6),
                  Center(
                    child: TextButton(
                      onPressed: () => setState(() => _invite = !_invite),
                      child: Row(mainAxisSize: MainAxisSize.min, children: [
                        Text('초대 코드로 참여', style: T.s(15, 21, w: FontWeight.w700, c: C.ink)),
                        const SizedBox(width: 4),
                        Icon(_invite ? Icons.keyboard_arrow_up_rounded : Icons.keyboard_arrow_down_rounded, size: 20, color: C.ink),
                      ]),
                    ),
                  ),
                  if (_invite) ...[
                    const SizedBox(height: 4),
                    TextField(
                      controller: _code,
                      decoration: InputDecoration(
                        hintText: '받은 초대 코드를 붙여 넣어 주세요',
                        filled: true,
                        fillColor: Colors.white,
                        border: OutlineInputBorder(borderRadius: BorderRadius.circular(16), borderSide: const BorderSide(color: C.border)),
                        enabledBorder: OutlineInputBorder(borderRadius: BorderRadius.circular(16), borderSide: const BorderSide(color: C.border)),
                      ),
                    ),
                    const SizedBox(height: 8),
                    Btn('참여하기', sec: true, busy: _busy && _invite, onTap: _busy
                        ? null
                        : () => _run(() async {
                              final t = _code.text.trim();
                              if (t.isEmpty) throw ApiException(0, message: '초대 코드를 입력해 주세요.');
                              await s.api.acceptInvitation(t);
                              await s.loadHousehold();
                            })),
                  ],
                  // 잘못 가입한 계정에서 나갈 수 있게 '초대 코드로 참여'를 펼치지 않아도 보인다
                  Center(child: TextButton(onPressed: s.signOut, child: Text('다른 계정으로 로그인', style: T.c13m))),
                  if (_err != null) ...[const SizedBox(height: 8), Text(_err!, textAlign: TextAlign.center, style: T.s(15, 22, c: C.redDeep))],
                ]),
              ),
            ),
          ),
        ),
      ),
    );
  }
}

class OnboardingForm extends StatefulWidget {
  const OnboardingForm({super.key, required this.demo});
  final bool demo;
  @override
  State<OnboardingForm> createState() => _OnboardingFormState();
}

class _OnboardingFormState extends State<OnboardingForm> {
  final _kid = TextEditingController(text: '');
  final _parent = TextEditingController(text: '');
  int _age = 5;
  String _aff = 'kindergarten';
  bool _tos = false, _pp = false, _sen = false;
  final _kidAllergy = AllergyDraft('unknown', const []);
  final _parentAllergy = AllergyDraft('unknown', const []);
  bool _busy = false;
  String? _err;
  bool _kidNameErr = false;

  @override
  void initState() {
    super.initState();
    if (widget.demo) {
      _kid.text = '지우';
      _parent.text = '엄마';
      _parentAllergy
        ..status = 'present'
        ..ingredients.add('우유');
      _kidAllergy.status = 'absent';
    }
  }

  @override
  void dispose() {
    _kid.dispose();
    _parent.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final ok = _tos && _pp;
    return Scaffold(
      backgroundColor: C.bg,
      body: SafeArea(
        child: Column(children: [
          if (widget.demo) const SubTop('처음 설정 (시연)'),
          Expanded(
            child: ListView(padding: EdgeInsets.fromLTRB(20, widget.demo ? 8 : 28, 20, 24), children: [
              Text('아이 정보만 알려 주세요\n나머지는 원잇이 맞춰요', style: T.s(26, 34, w: FontWeight.w700, ls: -0.4)),
              const SizedBox(height: 14),
              _field('아이 별칭 · 실명 대신 별칭으로 적어 주세요', _kid, error: _kidNameErr ? '별칭을 입력해 주세요' : null),
              const SizedBox(height: 10),
              _card('아이 나이', Wrap(spacing: 6, children: [
                for (var a = 4; a <= 8; a++)
                  ChoiceChip(label: Text('만 $a세'), selected: _age == a, onSelected: (_) => setState(() => _age = a), showCheckmark: false),
              ])),
              const SizedBox(height: 10),
              _card('다니는 곳 · 급식을 불러올 때 써요', Wrap(spacing: 6, children: [
                for (final e in affiliations.entries)
                  ChoiceChip(label: Text(e.value), selected: _aff == e.key, onSelected: (_) => setState(() => _aff = e.key), showCheckmark: false),
              ])),
              const SizedBox(height: 10),
              _field('보호자 별칭 (예: 엄마)', _parent),
              const SizedBox(height: 10),
              _card('피해야 할 재료 · 아이', _lock(AllergyEditor(draft: _kidAllergy, enabled: _sen, locked: _busy, onChanged: () => setState(() {})))),
              const SizedBox(height: 10),
              _card('피해야 할 재료 · 보호자', _lock(AllergyEditor(draft: _parentAllergy, enabled: _sen, locked: _busy, onChanged: () => setState(() {})))),
              const SizedBox(height: 10),
              Text("가족 정보를 저장하면 단골 메뉴를 고를 수 있어요. 나중에 '내 가족'에서도 바꿀 수 있어요.", style: T.c13m),
              const SizedBox(height: 8),
              _lock(ConsentBlock(tos: _tos, pp: _pp, sen: _sen, onChanged: (a, b, c) => setState(() {
                    _tos = a;
                    _pp = b;
                    _sen = c;
                  }))),
              if (_err != null) ...[const SizedBox(height: 12), Text(_err!, style: T.s(15, 22, c: C.redDeep))],
            ]),
          ),
          Padding(
            padding: const EdgeInsets.fromLTRB(20, 12, 20, 24),
            child: Btn('시작하기', busy: _busy, onTap: ok ? _start : null),
          ),
        ]),
      ),
    );
  }

  /// 제출 중에는 동의·알레르기 입력을 잠근다.
  Widget _lock(Widget child) => IgnorePointer(ignoring: _busy, child: Opacity(opacity: _busy ? .6 : 1, child: child));

  Widget _card(String label, Widget child) => Container(
        width: double.infinity,
        padding: const EdgeInsets.fromLTRB(18, 14, 18, 14),
        decoration: BoxDecoration(color: Colors.white, borderRadius: BorderRadius.circular(16), border: Border.all(color: C.border)),
        child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [Text(label, style: T.c12m), const SizedBox(height: 8), child]),
      );

  Widget _field(String label, TextEditingController c, {String? error}) => TextField(
        controller: c,
        maxLength: 20,
        decoration: InputDecoration(
          labelText: label,
          errorText: error,
          counterText: '',
          filled: true,
          fillColor: Colors.white,
          border: OutlineInputBorder(borderRadius: BorderRadius.circular(16), borderSide: const BorderSide(color: C.border)),
          enabledBorder: OutlineInputBorder(borderRadius: BorderRadius.circular(16), borderSide: const BorderSide(color: C.border)),
        ),
      );

  Future<void> _start() async {
    // 입력란 포커스를 풀어 키보드 '완료'로 초안이 바뀌지 않게 한다
    FocusManager.instance.primaryFocus?.unfocus();
    if (_kid.text.trim().isEmpty) {
      setState(() => _kidNameErr = true);
      return;
    }
    setState(() {
      _kidNameErr = false;
      _busy = true;
      _err = null;
    });
    if (widget.demo) {
      await Future.delayed(const Duration(milliseconds: 400));
      if (!mounted) return;
      Navigator.of(context).pop();
      showToast('시연에서는 저장하지 않아요. 실제 앱은 동의·프로필을 서버에 저장해요');
      return;
    }
    final s = SessionScope.read(context);
    final hid = s.householdId!;
    // 제출 시작 시점의 값을 한 번만 읽어 동의 PUT과 프로필 PATCH가 같은 값을 쓰게 한다(제출 중에는 입력도 잠금).
    final sen = _sen;
    final kidAl = ProfileAllergy('', _kidAllergy.status, [..._kidAllergy.ingredients]);
    final parentAl = ProfileAllergy('', _parentAllergy.status, [..._parentAllergy.ingredients]);
    var consentSaved = false;
    try {
      // 1) 동의: 서비스 이용(필수 2개 → service_use)과 민감정보(알레르기)를 따로 저장
      var cons = await s.api.consents(hid);
      cons = await s.api.putConsents(hid, cons.toUpdate(serviceUse: true, allergy: sen));
      consentSaved = true;
      // 2) 프로필: 별칭만 입력, 알레르기는 동의했을 때만 보낸다(아니면 '모름' 유지)
      final prof = await s.api.profile(hid);
      if (prof.members.isNotEmpty) {
        // 이미 등록된 구성원은 덮어쓰지 않는다(목록 PATCH는 전체 교체).
        await s.refreshFamily();
        s.finishOnboarding();
        return;
      }
      final kid = ProfileMember(memberId: newUuidV4(), kind: 'child', nickname: _kid.text.trim(), age: _age, affiliation: _aff);
      final parent = ProfileMember(memberId: newUuidV4(), kind: 'adult', nickname: _parent.text.trim().isEmpty ? '보호자' : _parent.text.trim());
      await s.api.patchProfile(hid, {
        'expected_version': prof.version,
        'members': [parent.toJson(), kid.toJson()],
        if (sen)
          'allergies': [
            ProfileAllergy(parent.memberId, parentAl.status, parentAl.ingredients).toJson(),
            ProfileAllergy(kid.memberId, kidAl.status, kidAl.ingredients).toJson(),
          ],
      });
      await s.refreshFamily();
      // 처음 한 번: 단골 메뉴 고르기(기획서 10쪽 1번). 건너뛰면 저장 요청 없이 홈으로 간다.
      if (!mounted) return;
      await Navigator.of(context).push(MaterialPageRoute<bool>(
          builder: (_) => FavoriteMenusScreen(source: LiveFavoriteMenus(s.api, hid), firstRun: true)));
      s.finishOnboarding();
    } on ApiException catch (e) {
      if (!mounted) return;
      final locs = invalidAllergyLocs(e);
      final saved = consentSaved ? ' 동의 설정은 저장됐고, 가족 정보는 아직 저장되지 않았어요.' : ' 아직 저장되지 않았어요.';
      setState(() {
        if (locs.isNotEmpty) {
          for (final (i, j) in locs) {
            (i == 0 ? _parentAllergy : _kidAllergy).invalid.add(j);
          }
          _err = "아직 저장할 수 없는 재료가 있어요. 빨간 재료를 빼고, 그 재료만 알레르기라면 '아직 몰라요'로 두세요.$saved";
        } else if (e.code == 'ALLERGY_CONSENT_REQUIRED') {
          _err = '민감정보 동의가 있어야 알레르기를 저장할 수 있어요.$saved';
        } else {
          _err = '${e.userMessage}$saved';
        }
      });
    }
    if (mounted) setState(() => _busy = false);
  }
}
