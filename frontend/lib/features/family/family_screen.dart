import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

import '../../app/app_model.dart';
import '../../app/session.dart';
import '../../core/api.dart';
import '../../core/art.dart';
import '../../core/theme.dart';
import '../../core/widgets.dart';
import '../../data/models.dart';
import '../dinner/oven_preheat_card.dart' show ovenSourceName, ovenStateText;
import '../dinner/plan_history_screen.dart';
import '../lunch/lunch_screen.dart';
import '../lunch/school_meal_screens.dart';
import 'allergy_editor.dart';
import 'docs.dart';
import 'favorite_menus_screen.dart';
import '../../app/coach_challenge_picker.dart';
import '../challenge/challenge_screen.dart' show vegOf;
import 'member_photo.dart';
import 'onboarding_steps.dart' show KidRegisterStep, MemberAllergyPicker, allergyOffNote;

/// 선택 표시는 한 덩어리로 줄바꿈하고, 좁거나 글자가 크면 동의 상태를 다음 줄에 둔다.
class _OptionalConsentRow extends StatelessWidget {
  const _OptionalConsentRow({required this.title, required this.agreed});
  final String title;
  final bool agreed;

  @override
  Widget build(BuildContext context) => Container(
        constraints: const BoxConstraints(minHeight: 52),
        padding: const EdgeInsets.symmetric(vertical: 12),
        decoration: const BoxDecoration(border: Border(top: BorderSide(color: C.line))),
        child: LayoutBuilder(builder: (context, constraints) {
          final titleLabel = Wrap(spacing: 4, runSpacing: 2, children: [
            Text(title, style: T.c13),
            Text('(선택)', style: T.c13, softWrap: false),
          ]);
          final status = Row(mainAxisSize: MainAxisSize.min, children: [
            Text(agreed ? '동의함' : '동의 안 함', softWrap: false,
                style: T.s(13, 18, w: agreed ? FontWeight.w600 : FontWeight.w400, c: agreed ? C.good : C.disabled)),
            const SizedBox(width: 8),
            const Ic('chev', size: 16, color: Color(0xFFB0B5BC)),
          ]);
          if (constraints.maxWidth < 300 || MediaQuery.textScalerOf(context).scale(13) > 18) {
            return Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
              titleLabel,
              const SizedBox(height: 8),
              Align(alignment: Alignment.centerRight, child: status),
            ]);
          }
          return Row(children: [Expanded(child: titleLabel), const SizedBox(width: 12), status]);
        }),
      );
}

/// HTML fam() — 내 가족. 실연동은 가족 프로필·동의·가구 API(#208·#214)에 연결한다.
class FamilyScreen extends StatefulWidget {
  const FamilyScreen({super.key});
  @override
  State<FamilyScreen> createState() => _FamilyScreenState();
}

class _P {
  const _P(this.id, this.avatar, this.name, this.desc, this.allergy, this.warn, {this.member});
  final String id, avatar, name, desc, allergy;
  final bool warn;
  final ProfileMember? member;
}

class _FamilyScreenState extends State<FamilyScreen> {
  HouseholdDetail? _household;
  ApiException? _err;
  bool _demoSen = true;
  bool _demoPartner = false;
  bool _demoProduct = false;
  bool _savingPartner = false;

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addPostFrameCallback((_) => _load());
  }

  Future<void> _load() async {
    if (!mounted) return; // 철회 후 갱신·첫 프레임 콜백이 화면 제거 뒤 오는 경우
    final m = AppScope.read(context);
    if (m.isDemo) return;
    final s = m.session;
    try {
      await s.refreshFamily();
      if (s.isParent) _household = await s.api.household(s.householdId!);
      _err = null;
    } on ApiException catch (e) {
      _err = e;
    }
    if (mounted) setState(() {});
  }

  List<_P> _people(AppModel m) {
    if (m.isDemo) {
      return const [
        _P('mom', 'mom', '엄마', '36세 · 보호자', '우유 알레르기', true),
        _P('dad', 'dad', '아빠', '38세 · 보호자', '알레르기 없음', false),
        _P('kid', 'kid', '지우', '만 5세 · 해맑은유치원', '알레르기 없음', false),
        _P('kid2', 'kid2', '서준', '만 3세 · 새싹어린이집', '토마토 알레르기', true),
      ];
    }
    final p = m.session.profile;
    if (p == null) return const [];
    var ai = 0, ci = 0;
    return [
      for (final mem in p.members)
        () {
          final a = p.allergyOf(mem.memberId);
          final avatar = Avatar.kindFor(child: mem.isChild, index: mem.isChild ? ci++ : ai++);
          return _P(
            mem.memberId,
            avatar,
            mem.nickname,
            mem.isChild ? '${mem.age == null ? '' : '만 ${mem.age}세 · '}${affiliations[mem.affiliation] ?? '기관 미입력'}' : '보호자',
            switch (a.status) {
              'present' => '${a.ingredients.join('·')} 알레르기',
              'absent' => '알레르기 없음',
              _ => '알레르기 모름 · 확인 필요',
            },
            a.status != 'absent',
            member: mem,
          );
        }(),
    ];
  }

  @override
  Widget build(BuildContext context) {
    final m = AppScope.of(context);
    final s = m.session;
    final people = _people(m);
    final senOn = m.isDemo ? _demoSen : (s.consents?.allergySensitiveData ?? false);
    final partnerOn = m.isDemo ? _demoPartner : (s.consents?.partnerDisplay ?? false);
    final productOn = m.isDemo ? _demoProduct : (s.consents?.productImprovement ?? false);
    final parent = m.isDemo || s.isParent;
    return RefreshIndicator(
      color: C.ink,
      onRefresh: _load,
      child: ListView(padding: const EdgeInsets.fromLTRB(20, 8, 20, 24), children: [
        Text('OUR FAMILY', style: T.s(13, 18, w: FontWeight.w700, c: C.redDeep, ls: .3)),
        Row(children: [
          Expanded(child: Text('함께 준비하는 우리 가족', style: T.h26)),
          SourceBadge(m.isDemo ? SourceKind.mock : SourceKind.live),
        ]),
        const SizedBox(height: 16),
        if (_err != null) ...[NoticeCard(title: '가족 정보를 불러오지 못했어요', body: _err!.userMessage, action: '다시 시도', onAction: _load, tone: ChipKind.warn), const SizedBox(height: 12)],
        if (!m.isDemo && !s.isParent)
          const NoticeCard(title: '가족 프로필은 부모가 관리해요', body: '구성원 계정은 식후 한 탭 기록과 접시 사진을 남길 수 있어요.')
        else
          LayoutBuilder(builder: (context, box) {
            final w = (box.maxWidth - 8) / 2;
            return Wrap(spacing: 8, runSpacing: 8, children: [
              for (final p in people) SizedBox(width: w, child: _card(context, m, p, parent)),
              if (parent)
                Tap(
                  label: '가족 등록',
                  onTap: () => m.isDemo ? showToast('시연에서는 저장하지 않아요') : _addMember(context, m),
                  child: Container(
                    height: 52,
                    decoration: BoxDecoration(borderRadius: BorderRadius.circular(16), border: Border.all(color: C.dashed, width: 1.5)),
                    child: Row(mainAxisAlignment: MainAxisAlignment.center, children: [
                      const Ic('plus', size: 20, color: C.mute),
                      const SizedBox(width: 6),
                      Text('가족 등록', style: T.s(15, 20, w: FontWeight.w600, c: C.mute)),
                    ]),
                  ),
                ),
            ]);
          }),
        if (!m.isDemo && s.profile != null && !s.profile!.allergyKnown) ...[
          const SizedBox(height: 12),
          const NoticeCard(
              title: '알레르기를 모르는 가족이 있어요',
              body: "'모름'은 '없음'이 아니에요. 저녁 승인 전에 제품 표시 확인을 요청하고, 도전 채소 고르기는 잠시 멈춰요.",
              tone: ChipKind.warn),
        ],
        const SizedBox(height: 12),
        CardBox(
          padding: const EdgeInsets.fromLTRB(20, 20, 20, 4),
          child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            Text('우리 집 식사 연결', style: T.t18),
            const SizedBox(height: 8),
            _link('cal', '지난 저녁 기록', '승인한 저녁 계획을 날짜순으로 봐요', C.subtle, C.ink,
                () => Navigator.of(context).push(MaterialPageRoute(builder: (_) => AppScope(model: m, child: const PlanHistoryScreen())))),
            _link('oven', 'LG ThinQ 연동', '눌러서 오븐 연결을 확인해요 (실제 호출·팀 Mock 구분 표시)', const Color(0xFFFDECEC), C.redDeep,
                () => _checkOven(m)),
            _link('school', '아이 급식 연결', m.isDemo ? '아이별 급식 출처 정하기 체험 (팀 Mock)' : '아이마다 다니는 초등학교·유치원·어린이집', const Color(0xFFFFF4D6), const Color(0xFFB7791F),
                () => !m.isDemo && !s.isParent ? showToast('급식 출처는 부모가 정해요') : _openMealSource(context, m)),
            _link('menu', '급식 보기·등록', 'NEIS나 식단표 사진으로 가져와 부모가 확인해요', const Color(0xFFE6F0FA), C.info,
                () => Navigator.of(context).push(MaterialPageRoute(builder: (_) => AppScope(model: m, child: const LunchScreen())))),
            _link('heart', '우리 집 단골 메뉴', '자주 해 먹는 저녁 메뉴를 골라 추천에 먼저 보여요', const Color(0xFFFDE7EF), const Color(0xFFC2185B),
                () => _openFavorites(context, m)),
            _link('fam', '가족 초대', m.isDemo ? '초대 코드로 가족을 초대해요' : '초대 코드를 만들어 가족에게 보내요', C.goodBg2, C.good,
                () => m.isDemo ? showToast('시연에서는 초대 코드를 만들지 않아요') : _invite(context, m)),
          ]),
        ),
        if (!m.isDemo && s.isParent && _household != null) ...[
          const SizedBox(height: 12),
          CardBox(
            padding: const EdgeInsets.fromLTRB(20, 20, 20, 4),
            child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
              Text('함께 쓰는 가족 계정', style: T.t18),
              const SizedBox(height: 8),
              for (final mem in _household!.members)
                Container(
                  padding: const EdgeInsets.symmetric(vertical: 14),
                  decoration: const BoxDecoration(border: Border(top: BorderSide(color: C.line))),
                  child: Row(children: [
                    Expanded(child: Text(mem.nickname ?? '이름 없는 가족', style: T.t16)),
                    Pill(mem.role == 'parent' ? '부모' : '구성원', height: 26, fontSize: 12),
                    if (mem.role == 'member') ...[
                      const SizedBox(width: 8),
                      Tap(label: '접근 철회', onTap: () => _revoke(context, m, mem), child: Text('접근 철회', style: T.s(13, 18, w: FontWeight.w600, c: C.redDeep))),
                    ],
                  ]),
                ),
            ]),
          ),
        ],
        const SizedBox(height: 12),
        CardBox(
          padding: const EdgeInsets.fromLTRB(20, 20, 20, 4),
          child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            Text('약관 및 정책', style: T.t18),
            const SizedBox(height: 4),
            for (final k in ['tos', 'pp', 'sen', 'store', 'oss'])
              Tap(
                label: docTitles[k],
                onTap: () => _openDoc(context, m, k),
                child: Container(
                  constraints: const BoxConstraints(minHeight: 52),
                  decoration: const BoxDecoration(border: Border(top: BorderSide(color: C.line))),
                  child: Row(children: [
                    Expanded(child: Text(docTitles[k]!, style: T.c13)),
                    if (k == 'sen') Text(senOn ? '동의함 ' : '동의 안 함 ', style: T.s(13, 18, w: senOn ? FontWeight.w600 : FontWeight.w400, c: senOn ? C.good : C.disabled)),
                    const Ic('chev', size: 16, color: Color(0xFFB0B5BC)),
                  ]),
                ),
              ),
            // 선택 동의: 여러 가정의 맛봄 기록을 합쳐 추천 순서에 쓰기(product_improvement, #309)
            Tap(
              label: '도전 채소 맛봄 기록을 추천에 활용하기',
              onTap: _savingPartner ? null : () => _toggleOptional(context, m, _productConsent),
              child: _OptionalConsentRow(title: '도전 채소 맛봄 기록을 추천에 활용하기', agreed: productOn),
            ),
            // 선택 동의: 제휴 상품·대체 상품 표시(partner_display). 끄면 서버가 제휴 연결·대체 상품을 보여 주지 않는다(#386)
            Tap(
              label: '제휴 상품 표시 동의',
              onTap: _savingPartner ? null : () => _toggleOptional(context, m, _partnerConsent),
              child: _OptionalConsentRow(title: '제휴 상품 표시 동의', agreed: partnerOn),
            ),
            Container(
              width: double.infinity,
              constraints: const BoxConstraints(minHeight: 52),
              padding: const EdgeInsets.symmetric(vertical: 12),
              decoration: const BoxDecoration(border: Border(top: BorderSide(color: C.line))),
              child: Wrap(alignment: WrapAlignment.spaceBetween, spacing: 12, runSpacing: 6,
                  children: [Text('앱 버전', style: T.c13), Text('0.1.0', style: T.s(13, 18, c: C.disabled))]),
            ),
            if (!m.isDemo)
              Container(
                width: double.infinity,
                constraints: const BoxConstraints(minHeight: 52),
                padding: const EdgeInsets.symmetric(vertical: 12),
                decoration: const BoxDecoration(border: Border(top: BorderSide(color: C.line))),
                child: Wrap(alignment: WrapAlignment.spaceBetween, spacing: 12, runSpacing: 6, children: [
                  Text('동의한 약관 문구 버전', style: T.c13),
                  Text(s.consents?.policyVersion ?? '기록 전', style: T.s(13, 18, c: C.disabled)),
                ]),
              ),
          ]),
        ),
        if (!m.isDemo) ...[const SizedBox(height: 12), _kakaoCard(s.me)],
        const SizedBox(height: 4),
        Row(mainAxisAlignment: MainAxisAlignment.center, children: [
          TextButton(
            onPressed: () => _openDoc(context, m, 'leave'),
            child: Text('회원 탈퇴', style: T.s(13, 18, c: C.disabled).copyWith(decoration: TextDecoration.underline)),
          ),
          TextButton(
            onPressed: s.signOut,
            child: Text(m.isDemo ? '시연 끝내기' : '로그아웃', style: T.s(13, 18, c: C.disabled).copyWith(decoration: TextDecoration.underline)),
          ),
        ]),
      ]),
    );
  }

  /// 카카오 연동 상태만 보여 준다. 이 화면에서 계정을 연결하거나 합치지 않는다(08_API명세 `GET /me`).
  Widget _kakaoCard(Me? me) {
    final linked = me?.kakaoLinked;
    final (status, sub) = switch (linked) {
      true => ('연동됨', '카카오로 로그인하는 계정이에요'),
      false => ('연동 안 됨', '아이디로 로그인하는 계정이에요'),
      null => me == null ? ('확인 중', '연동 상태를 확인하고 있어요') : ('확인 안 됨', '연동 상태를 확인하지 못했어요'),
    };
    return CardBox(
      child: MergeSemantics(
        child: Row(children: [
          Container(
              width: 40,
              height: 40,
              decoration: BoxDecoration(color: const Color(0xFFFEE500), borderRadius: BorderRadius.circular(12)),
              child: const Center(child: SvgArt(kakaoSymbol, size: 22, viewBox: '0 0 24 24'))),
          const SizedBox(width: 14),
          Expanded(
            child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
              Wrap(alignment: WrapAlignment.spaceBetween, crossAxisAlignment: WrapCrossAlignment.center, spacing: 8, children: [
                Text('카카오 연동', style: T.t16),
                Text(status, style: T.s(13, 18, w: linked == true ? FontWeight.w600 : FontWeight.w400, c: linked == true ? C.good : C.mute)),
              ]),
              Text(sub, style: T.c12m),
            ]),
          ),
        ]),
      ),
    );
  }

  Widget _card(BuildContext context, AppModel m, _P p, bool parent) => Container(
        padding: const EdgeInsets.all(14),
        decoration: BoxDecoration(color: Colors.white, borderRadius: BorderRadius.circular(16)),
        child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Row(children: [MemberFace(memberId: p.id, kind: p.avatar, size: 36), const SizedBox(width: 10), Expanded(child: Text(p.name, maxLines: 1, overflow: TextOverflow.ellipsis, style: T.s(17, 22, w: FontWeight.w700)))]),
          const SizedBox(height: 6),
          Text(p.desc, maxLines: 1, overflow: TextOverflow.ellipsis, style: T.s(13, 18, c: C.mute)),
          const SizedBox(height: 6),
          Container(
            height: 22,
            padding: const EdgeInsets.symmetric(horizontal: 8),
            decoration: BoxDecoration(color: p.warn ? C.warnBg : C.subtle, borderRadius: BorderRadius.circular(999)),
            child: Center(widthFactor: 1, child: Text(p.allergy, maxLines: 1, overflow: TextOverflow.ellipsis, style: T.s(12, 16, w: FontWeight.w600, c: p.warn ? C.redDeep : C.body))),
          ),
          const SizedBox(height: 10),
          Row(children: [
            Expanded(child: _small('정보 수정', parent ? () => m.isDemo ? showToast('시연에서는 저장하지 않아요') : _edit(context, m, p.member!, avatar: p.avatar) : null)),
            const SizedBox(width: 6),
            Expanded(child: _small('분석', () => m.openAnalysisFor(m.isDemo ? p.avatar : 'all'))),
          ]),
        ]),
      );

  Widget _small(String t, VoidCallback? f) => Tap(
        label: t,
        onTap: f,
        child: Container(
          height: 34,
          alignment: Alignment.center,
          decoration: BoxDecoration(color: C.subtle, borderRadius: BorderRadius.circular(10)),
          child: Text(t, style: T.s(13, 18, w: FontWeight.w600, c: f == null ? C.dashed : C.ink)),
        ),
      );

  Widget _link(String ic, String t, String sub, Color bg, Color fg, VoidCallback f) => Tap(
        label: t,
        onTap: f,
        child: Container(
          padding: const EdgeInsets.symmetric(vertical: 16),
          decoration: const BoxDecoration(border: Border(top: BorderSide(color: C.line))),
          child: Row(children: [
            Container(width: 40, height: 40, decoration: BoxDecoration(color: bg, borderRadius: BorderRadius.circular(12)), child: Center(child: Ic(ic, size: 22, color: fg))),
            const SizedBox(width: 14),
            Expanded(child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [Text(t, style: T.t16), Text(sub, style: T.c12m)])),
            const Ic('chev', size: 18, color: C.disabled),
          ]),
        ),
      );

  void _openDoc(BuildContext context, AppModel m, String k) {
    final s = m.session;
    Navigator.of(context).push(MaterialPageRoute(
      builder: (_) => SessionScope(
        session: s,
        child: Builder(builder: (ctx) {
          final on = m.isDemo ? _demoSen : (SessionScope.of(ctx).consents?.allergySensitiveData ?? false);
          return DocScreen(
            docKey: k,
            sensitiveOn: k == 'sen' ? on : null,
            onToggleSensitive: () => _toggleSensitive(ctx, m),
            onLeave: () async {
              Navigator.of(ctx).pop();
              if (m.isDemo) {
                await s.signOut();
                showToast('시연 데이터를 지웠어요');
              } else {
                showToast('회원 탈퇴 API는 준비 중이에요. 운영팀에 요청해 주세요.');
              }
            },
          );
        }),
      ),
    ));
  }

  /// 민감정보 동의·철회(#214). 철회하면 저장된 알레르기가 지워지고 '모름'으로 바뀐다.
  Future<void> _toggleSensitive(BuildContext ctx, AppModel m) async {
    if (m.isDemo) {
      setState(() => _demoSen = !_demoSen);
      showToast(_demoSen ? '민감정보 수집·이용에 동의했어요 (시연)' : '동의를 철회했어요 (시연)');
      return;
    }
    final s = m.session;
    if (!s.isParent) {
      showToast('동의 변경은 부모만 할 수 있어요');
      return;
    }
    final on = s.consents!.allergySensitiveData;
    if (on) {
      final ok = await showAppSheet<bool>(ctx, builder: (c) => Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.stretch, children: [
                Text('동의를 철회할까요?', style: T.t22),
                const SizedBox(height: 6),
                Text("저장된 알레르기 정보가 지워지고 '모름'으로 바뀌어요. 저녁 승인 전에 다시 확인을 받아요.", style: T.c13m),
                const SizedBox(height: 16),
                Row(children: [
                  Expanded(child: OptBtn('취소', onTap: () => Navigator.pop(c, false))),
                  const SizedBox(width: 8),
                  Expanded(child: OptBtn('철회하기', selected: true, onTap: () => Navigator.pop(c, true))),
                ]),
              ])) ??
          false;
      if (!ok) return;
    }
    try {
      s.consents = await s.api.putConsents(s.householdId!, s.consents!.toUpdate(allergy: !on));
      await s.refreshFamily();
      showToast(!on ? '민감정보 수집·이용에 동의했어요' : "동의를 철회했어요. 알레르기는 '모름'으로 바뀌었어요");
    } on ApiException catch (e) {
      if (e.code == 'VERSION_CONFLICT') {
        try {
          await s.refreshFamily();
          showToast('다른 곳에서 먼저 바뀌었어요. 최신 값을 확인하고 다시 눌러 주세요');
        } on ApiException {
          showToast('다른 곳에서 먼저 바뀌었는데 최신 값을 불러오지 못했어요. 잠시 뒤 다시 눌러 주세요');
        }
      } else {
        showToast(e.userMessage);
      }
    }
    if (mounted) setState(() {});
  }

  static const _partnerConsent = (
    product: false,
    name: '제휴 상품 표시',
    offTitle: '제휴 상품 표시를 끌까요?',
    offButton: '끄기',
    offDone: '제휴 상품 표시를 껐어요',
    onBody: '끄면 재료가 없거나 요리하기 어려울 때 제휴 상품과 대체 상품을 보여 드리지 않아요. 다른 기능은 그대로 쓸 수 있어요.',
    offBody: '동의하면 재료가 없거나 요리하기 어려울 때 제휴 상품과 대체 상품을 보여 드려요. 지금은 시연용 상품(Mock)이에요. '
        '이번 베타의 시연용 상품을 표시할 때는 제휴사에 가족 정보를 보내지 않아요. '
        '동의하지 않아도 다른 기능은 그대로 쓸 수 있고, 아이 정보는 판매·광고 타깃팅에 쓰지 않아요.',
  );
  static const _productConsent = (
    product: true,
    name: '도전 채소 맛봄 기록을 추천에 활용하기',
    offTitle: '맛봄 기록 활용 동의를 철회할까요?',
    offButton: '철회하기',
    offDone: '맛봄 기록 활용 동의를 철회했어요',
    onBody: '철회하면 다음 새 추천부터 우리 집 기록을 합치지 않아요. 우리 집 기록과 다른 기능은 그대로 쓸 수 있어요.',
    offBody: '동의하면 아이가 어떤 메뉴에서 도전 채소를 스스로 맛봤는지를 여러 가정의 기록과 합쳐, 원잇의 저녁 추천 순서를 정할 때 써요. '
        '아이 이름·사진·알레르기는 쓰지 않고, 우리 집 기록을 다른 가정에 보여 주지 않아요. '
        '동의하지 않아도 다른 기능은 그대로 쓸 수 있고, 언제든 철회할 수 있어요.',
  );

  /// 선택 동의 두 가지를 부모가 켜고 끈다. 여러 가정의 맛봄 기록을 추천에 활용하기(product_improvement, #309)와
  /// 제휴 상품 표시(partner_display). 제휴는 켜야 '요리 못 해요'·재료 없음에서 제휴·대체 상품이 보인다(#386).
  Future<void> _toggleOptional(
      BuildContext ctx, AppModel m, ({bool product, String name, String offTitle, String offButton, String offDone, String onBody, String offBody}) c0) async {
    final name = c0.name;
    final s = m.session;
    if (!m.isDemo && !s.isParent) {
      showToast('동의 변경은 부모만 할 수 있어요');
      return;
    }
    final cons = s.consents;
    if (!m.isDemo && cons == null) {
      showToast('동의 정보를 불러오지 못했어요. 화면을 당겨 다시 불러와 주세요');
      return;
    }
    final on = c0.product
        ? (m.isDemo ? _demoProduct : cons!.productImprovement)
        : (m.isDemo ? _demoPartner : cons!.partnerDisplay);
    final ok = await showAppSheet<bool>(ctx, builder: (c) => SingleChildScrollView(
          child: Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.stretch, children: [
              Text(on ? c0.offTitle : '$name에 동의할까요?', style: T.t22),
              const SizedBox(height: 6),
              Text(
                  on ? c0.onBody : c0.offBody,
                  style: T.c13m),
              const SizedBox(height: 16),
              LayoutBuilder(builder: (context, constraints) {
                final cancel = OptBtn('취소', onTap: () => Navigator.pop(c, false));
                final confirm = OptBtn(on ? c0.offButton : '동의하기', selected: true, onTap: () => Navigator.pop(c, true));
                if (constraints.maxWidth < 300 && MediaQuery.textScalerOf(context).scale(17) > 24) {
                  return Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
                    cancel, const SizedBox(height: 8), confirm,
                  ]);
                }
                return Row(children: [Expanded(child: cancel), const SizedBox(width: 8), Expanded(child: confirm)]);
              }),
            ]))) ??
        false;
    if (!ok) return;
    if (m.isDemo) {
      setState(() => c0.product ? _demoProduct = !on : _demoPartner = !on);
      showToast(!on ? '$name에 동의했어요 (시연)' : '${c0.offDone} (시연)');
      return;
    }
    if (!cons!.serviceUse) {
      // 서비스 이용 동의 없이 다른 동의를 켜면 서버가 422로 거절한다(#227)
      showToast('서비스 이용 동의가 필요해요');
      return;
    }
    setState(() => _savingPartner = true);
    try {
      s.consents = await s.api.putConsents(s.householdId!, c0.product ? cons.toUpdate(product: !on) : cons.toUpdate(partner: !on));
      showToast(!on ? '$name에 동의했어요' : c0.offDone);
      try {
        await s.refreshFamily();
      } on ApiException {
        showToast('$name 설정을 저장했어요. 가족 정보를 새로 불러오지 못했어요');
      }
    } on ApiException catch (e) {
      if (e.code == 'VERSION_CONFLICT') {
        try {
          await s.refreshFamily();
          showToast('다른 곳에서 먼저 바뀌었어요. 최신 값을 확인하고 다시 눌러 주세요');
        } on ApiException {
          showToast('다른 곳에서 먼저 바뀌었는데 최신 값을 불러오지 못했어요. 잠시 뒤 다시 눌러 주세요');
        }
      } else {
        showToast(e.userMessage);
      }
    } finally {
      if (mounted) setState(() => _savingPartner = false);
    }
  }

  /// 급식 출처는 아이마다 따로 정한다. 아이가 한 명이면 바로, 여럿이면 고른 아이의 설정으로 간다.
  Future<void> _openMealSource(BuildContext context, AppModel m) async {
    final kids = m.kids;
    if (kids.isEmpty) {
      showToast('아이를 먼저 등록하면 급식을 연결할 수 있어요');
      return;
    }
    final kid = kids.length == 1
        ? kids.first
        : await showAppSheet<KidView>(context, builder: (ctx) {
            return Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.stretch, children: [
              Text('어느 아이의 급식을 연결할까요?', style: T.t22),
              Text('아이마다 다니는 곳을 따로 정해요', style: T.c13m),
              const SizedBox(height: 10),
              for (final k in kids)
                Tap(
                  label: '${k.name} 급식 연결',
                  onTap: () => Navigator.pop(ctx, k),
                  child: Container(
                    padding: const EdgeInsets.symmetric(vertical: 14),
                    decoration: const BoxDecoration(border: Border(top: BorderSide(color: C.line))),
                    child: Row(children: [
                      Avatar(k.avatar, size: 36),
                      const SizedBox(width: 12),
                      Expanded(child: Text(k.name, style: T.t16)),
                      const Ic('chev', size: 18, color: C.disabled),
                    ]),
                  ),
                ),
            ]);
          });
    if (kid == null || !context.mounted) return;
    await Navigator.of(context)
        .push(MaterialPageRoute(builder: (_) => AppScope(model: m, child: MealSourceScreen(childId: kid.id, childName: kid.name))));
  }

  /// 우리 집 단골 메뉴(기획서 10쪽 1번). 저장은 부모만 할 수 있다.
  void _openFavorites(BuildContext context, AppModel m) {
    final s = m.session;
    if (!m.isDemo && (!s.isParent || s.householdId == null)) {
      showToast('단골 메뉴는 부모가 정해요');
      return;
    }
    final source = m.isDemo ? DemoFavoriteMenus() : LiveFavoriteMenus(s.api, s.householdId!);
    Navigator.of(context).push(MaterialPageRoute<bool>(builder: (_) => FavoriteMenusScreen(source: source)));
  }

  /// 오븐 상태만 읽어 연결을 확인한다. 예열은 오늘 저녁 계획 화면에서 부모가 요청한다.
  Future<void> _checkOven(AppModel m) async {
    final hid = m.session.householdId;
    if (m.isDemo || hid == null) return showToast('시연 모드에서는 오븐에 연결하지 않아요');
    try {
      final source = await m.session.api.ovenSource(hid);
      final state = await m.session.api.ovenState(hid);
      showToast('${ovenSourceName(source)} 연결됨 · ${ovenStateText(state)}${source == 'team_mock' ? ' (실제 LG 오븐 아님)' : ''}');
    } on ApiException catch (e) {
      showToast(e.userMessage);
    }
  }

  Future<void> _invite(BuildContext context, AppModel m) async {
    final s = m.session;
    if (!s.isParent) return showToast('가족 초대는 부모만 할 수 있어요');
    try {
      final (token, exp) = await s.api.createInvitation(s.householdId!);
      if (!context.mounted) return;
      showAppSheet(context, builder: (ctx) => Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.stretch, children: [
            Text('초대 코드를 만들었어요', style: T.t22),
            const SizedBox(height: 6),
            Text('가족에게 이 코드를 보내 주세요. 받은 사람은 첫 화면의 "초대 코드로 참여"에 붙여 넣어요.${exp == null ? '' : '\n만료: ${exp.toLocal().toString().substring(0, 16)}'}', style: T.c13m),
            const SizedBox(height: 12),
            Container(
              padding: const EdgeInsets.all(14),
              decoration: BoxDecoration(color: C.subtle, borderRadius: BorderRadius.circular(12)),
              child: SelectableText(token, style: T.s(15, 22, w: FontWeight.w600)),
            ),
            const SizedBox(height: 12),
            Btn('코드 복사하기', onTap: () async {
              try {
                await Clipboard.setData(ClipboardData(text: token));
              } catch (_) {
                showToast('복사하지 못했어요. 위 코드를 길게 눌러 직접 복사해 주세요');
                return; // 코드가 보이는 시트를 그대로 둔다
              }
              if (ctx.mounted) Navigator.pop(ctx);
              showToast('초대 코드를 복사했어요');
            }),
          ]));
    } on ApiException catch (e) {
      showToast(e.userMessage);
    }
  }

  Future<void> _revoke(BuildContext context, AppModel m, HouseholdMember mem) async {
    final ok = await showAppSheet<bool>(context, builder: (c) => Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.stretch, children: [
              Text('${mem.nickname ?? '이 가족'}의 접근을 철회할까요?', style: T.t22),
              const SizedBox(height: 6),
              Text('철회하면 우리 가족 기록을 볼 수 없어요. 다시 함께하려면 부모가 결정해야 해요.', style: T.c13m),
              const SizedBox(height: 16),
              Row(children: [
                Expanded(child: OptBtn('취소', onTap: () => Navigator.pop(c, false))),
                const SizedBox(width: 8),
                Expanded(child: OptBtn('철회하기', selected: true, onTap: () => Navigator.pop(c, true))),
              ]),
            ])) ??
        false;
    if (!ok) return;
    try {
      await m.session.api.revokeMember(m.session.householdId!, mem.memberId);
      showToast('접근을 철회했어요');
      await _load();
    } on ApiException catch (e) {
      showToast(e.userMessage);
    }
  }

  Future<void> _addMember(BuildContext context, AppModel m) async {
    final kind = await showAppSheet<String>(context, builder: (c) => Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.stretch, children: [
          Text('누구를 등록할까요?', style: T.t22),
          const SizedBox(height: 16),
          Row(children: [
            Expanded(child: OptBtn('어른', onTap: () => Navigator.pop(c, 'adult'))),
            const SizedBox(width: 8),
            Expanded(child: OptBtn('아이', onTap: () => Navigator.pop(c, 'child'))),
          ]),
        ]));
    if (kind == null || !context.mounted) return;
    if (kind == 'child') return _addChild(context, m);
    final mem = ProfileMember(memberId: newUuidV4(), kind: kind, nickname: '', age: kind == 'child' ? 5 : null, affiliation: kind == 'child' ? 'kindergarten' : null);
    await _edit(context, m, mem, isNew: true);
  }

  /// 아이 등록: 가입 때 '아이 등록' 화면과 같은 입력(이름·나이·알레르기·학교/기관 검색·급식 정보 가져오기)을 시트로 연다.
  Future<void> _addChild(BuildContext context, AppModel m) async {
    final s = m.session;
    await showAppSheet<void>(
      context,
      builder: (sheet) => AppScope(
        model: m,
        child: SessionScope(
          session: s,
          child: KidRegisterStep(
            inSheet: true,
            sensitive: s.consents?.allergySensitiveData ?? false,
            onDone: (_) async {
              try {
                await s.refreshFamily();
              } on ApiException {
                // 저장은 끝났다: 목록은 당겨서 새로 고칠 수 있다
              }
              if (sheet.mounted) Navigator.pop(sheet);
              showToast('저장했어요');
            },
          ),
        ),
      ),
    );
    if (mounted) setState(() {});
  }

  Future<void> _edit(BuildContext context, AppModel m, ProfileMember mem, {bool isNew = false, String? avatar}) async {
    final kind = avatar ?? Avatar.kindFor(child: mem.isChild, index: 0);
    await showAppSheet(
      context,
      builder: (_) => AppScope(model: m, child: SessionScope(session: m.session, child: _MemberEditor(member: mem, isNew: isNew, avatar: kind))),
    );
    if (mounted) setState(() {});
  }
}

/// 구성원 정보·알레르기 수정(부모만). 목록은 전체 교체이므로 최신 프로필을 바탕으로 한 명만 바꿔 보낸다.
/// 사진(이 휴대폰에만 저장)·학교/기관(급식 연결)·도전 채소(가족 공통)도 여기서 바꾼다. 이 셋은 '저장하기'와 따로 바로 반영된다.
class _MemberEditor extends StatefulWidget {
  const _MemberEditor({required this.member, required this.isNew, required this.avatar});
  final ProfileMember member;
  final bool isNew;
  final String avatar;
  @override
  State<_MemberEditor> createState() => _MemberEditorState();
}

class _MemberEditorState extends State<_MemberEditor> {
  late final TextEditingController _name = TextEditingController(text: widget.member.nickname);
  late int? _age = widget.member.age;
  late String? _aff = widget.member.affiliation;
  late AllergyDraft _al;
  bool _busy = false;
  String? _err;
  // 편집 창을 열 때의 알레르기(다른 부모가 그사이 바꿨는지 비교, PR #232 리뷰)
  late ProfileAllergy _opened;
  bool _alEdited = false;
  // PATCH는 성공했는데 조회만 실패한 경우: 다시 누르면 조회만 한다(구성원 중복 추가 방지)
  bool _patched = false;

  @override
  void initState() {
    super.initState();
    final p = SessionScope.read(context).profile!;
    final a = p.allergyOf(widget.member.memberId);
    _opened = ProfileAllergy(a.memberId, a.status, [...a.ingredients]);
    _al = AllergyDraft(a.status, a.ingredients);
  }

  static bool _sameAllergy(ProfileAllergy a, ProfileAllergy b) =>
      a.status == b.status && a.ingredients.length == b.ingredients.length && a.ingredients.every(b.ingredients.contains);

  @override
  void dispose() {
    _name.dispose();
    super.dispose();
  }

  Widget _row(String t, String sub, VoidCallback f) => Tap(
        label: t,
        onTap: _patched ? null : f,
        child: Container(
          padding: const EdgeInsets.all(14),
          decoration: BoxDecoration(color: C.subtle, borderRadius: BorderRadius.circular(14)),
          child: Row(children: [
            Expanded(child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [Text(t, style: T.t16), Text(sub, style: T.c12m)])),
            const Ic('chev', size: 18, color: C.disabled),
          ]),
        ),
      );

  /// 학교/기관은 아이별 급식 연결 화면에서 바꾼다(급식 탭의 연결과 같은 저장)
  Future<void> _openPlace() async {
    final m = AppScope.read(context);
    await Navigator.of(context).push(MaterialPageRoute(
      builder: (_) => AppScope(model: m, child: MealSourceScreen(childId: widget.member.memberId, childName: widget.member.nickname)),
    ));
  }

  /// 도전 채소(가족 공통 1개). 서버 규칙상 2주 도전 중에는 시작한 날·채소가 맞지 않을 때만 바꿀 수 있다.
  Widget _challenge() {
    final m = AppScope.of(context);
    final c = m.challenge;
    return ListenableBuilder(
      listenable: c,
      builder: (context, _) {
        if (c.active && c.live && !c.canRepick) {
          return Text('지금 ${vegOf(c, c.vegId!).name} 2주 도전 중이에요. 도전이 끝나면 다음 채소를 고를 수 있어요.', style: T.c13m);
        }
        return CoachChallengePicker(model: m);
      },
    );
  }

  @override
  Widget build(BuildContext context) {
    final s = SessionScope.of(context);
    final sen = s.consents?.allergySensitiveData ?? false;
    final child = widget.member.isChild;
    return Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.stretch, children: [
      Flexible(
        child: SingleChildScrollView(
          child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            Text(widget.isNew ? '가족 등록' : '정보 수정', style: T.t22),
            const SizedBox(height: 14),
            // 얼굴 사진 등록은 발표 빌드에서 숨긴다(#487 R5 결정, memberPhotoEnabled)
            if (memberPhotoEnabled) ...[
              Row(children: [
                MemberFaceEditor(memberId: widget.member.memberId, kind: widget.avatar, enabled: !_patched),
                const SizedBox(width: 14),
                Expanded(child: Text('사진을 눌러 얼굴을 등록해요.\n사진은 이 휴대폰에만 저장해요.', style: T.c13m)),
              ]),
              const SizedBox(height: 16),
            ],
            TextField(
              controller: _name,
              enabled: !_patched,
              maxLength: 20,
              decoration: InputDecoration(
                labelText: child ? '별칭 (실명 대신)' : '별칭',
                counterText: '',
                border: OutlineInputBorder(borderRadius: BorderRadius.circular(14)),
              ),
            ),
            if (child) ...[
              const SizedBox(height: 12),
              Text('나이', style: T.c12m),
              IgnorePointer(ignoring: _patched, child: Wrap(spacing: 6, children: [
                for (var a = 4; a <= 8; a++) ChoiceChip(label: Text('만 $a세'), selected: _age == a, showCheckmark: false, onSelected: (_) => setState(() => _age = a)),
              ])),
              const SizedBox(height: 8),
              Text('다니는 곳', style: T.c12m),
              IgnorePointer(ignoring: _patched, child: Wrap(spacing: 6, children: [
                for (final e in affiliations.entries)
                  ChoiceChip(label: Text(e.value), selected: _aff == e.key, showCheckmark: false, onSelected: (_) => setState(() => _aff = e.key)),
              ])),
            ],
            if (child && !widget.isNew) ...[
              const SizedBox(height: 16),
              _row('학교 / 기관', '다니는 학교·유치원·어린이집과 급식 연결을 바꿔요', _openPlace),
              const SizedBox(height: 16),
              Text('도전 채소 · 가족 공통', style: T.s(15, 22, w: FontWeight.w700)),
              const SizedBox(height: 8),
              _challenge(),
            ],
            const SizedBox(height: 21),
            Text.rich(TextSpan(text: '알레르기', style: T.s(16, 22, w: FontWeight.w700), children: [
              TextSpan(text: ' 부모만 수정할 수 있어요', style: T.s(13, 18, w: FontWeight.w500, c: C.mute)),
            ])),
            const SizedBox(height: 12),
            if (sen)
              IgnorePointer(
                ignoring: _patched || _busy,
                child: MemberAllergyPicker(draft: _al, onChanged: () => setState(() => _alEdited = true)),
              )
            else
              allergyOffNote(),
            if (_err != null) ...[const SizedBox(height: 10), Text(_err!, style: T.s(14, 20, c: C.redDeep))],
          ]),
        ),
      ),
      const SizedBox(height: 12),
      // 저장은 끝났고 조회만 실패한 상태: 입력은 잠그고 '다시 불러오기'만 한다
      Btn(_patched ? '다시 불러오기' : '저장하기', busy: _busy, onTap: _save),
    ]);
  }

  Future<void> _save() async {
    final s = SessionScope.read(context);
    if (_name.text.trim().isEmpty) return setState(() => _err = '별칭을 입력해 주세요');
    if (_al.status == 'present' && _al.ingredients.isEmpty) return setState(() => _err = '피해야 할 재료를 하나 이상 골라 주세요');
    setState(() {
      _busy = true;
      _err = null;
    });
    List<ProfileMember> sent = const [];
    try {
      if (!_patched) {
        final p = await s.api.profile(s.householdId!);
        final updated = widget.member.copyWith(nickname: _name.text.trim(), age: _age, affiliation: _aff);
        final exists = p.members.any((x) => x.memberId == updated.memberId);
        // 같은 ID가 이미 있으면 교체만 한다(새 구성원이라도 다시 추가하지 않음)
        final members = [for (final x in p.members) x.memberId == updated.memberId ? updated : x, if (!exists) updated];
        final latest = p.allergyOf(updated.memberId);
        if (_alEdited && !widget.isNew && !_sameAllergy(latest, _opened)) {
          // 편집 중에 다른 곳에서 알레르기가 바뀜: 덮어쓰지 않고 멈춘다
          await s.refreshFamily();
          if (!mounted) return;
          setState(() {
            _opened = ProfileAllergy(latest.memberId, latest.status, [...latest.ingredients]);
            _al = AllergyDraft(latest.status, latest.ingredients);
            _alEdited = false;
            _err = '편집하는 동안 다른 곳에서 알레르기가 바뀌었어요. 최신 값을 불러왔으니 확인하고 다시 저장해 주세요.';
            _busy = false;
          });
          return;
        }
        final sen = s.consents?.allergySensitiveData ?? false;
        final allergies = [
          for (final mem in members)
            // 알레르기를 고치지 않았으면 최신 값을 그대로 보낸다
            mem.memberId == updated.memberId && _alEdited ? ProfileAllergy(mem.memberId, _al.status, _al.ingredients) : p.allergyOf(mem.memberId),
        ];
        sent = members;
        await s.api.patchProfile(s.householdId!, {
          'expected_version': p.version,
          'members': [for (final x in members) x.toJson()],
          if (sen) 'allergies': [for (final a in allergies) a.toJson()],
        });
        _patched = true;
      }
      await s.refreshFamily();
      if (mounted) Navigator.pop(context);
      showToast('저장했어요');
    } on ApiException catch (e) {
      if (!mounted) return;
      if (_patched) {
        setState(() => _err = '저장은 됐는데 최신 정보를 불러오지 못했어요. 다시 누르면 불러오기만 해요.');
      } else if (e.code == 'VERSION_CONFLICT') {
        String msg = '다른 곳에서 먼저 바뀌었어요. 최신 값을 불러왔으니 다시 저장해 주세요.';
        try {
          await s.refreshFamily();
        } on ApiException {
          msg = '다른 곳에서 먼저 바뀌었는데 최신 값을 불러오지 못했어요. 잠시 뒤 다시 저장해 주세요.';
        }
        if (mounted) setState(() => _err = msg);
      } else {
        // 오류 위치는 실제로 보낸 목록 기준(allergies[i]는 sent[i])
        final idx = sent.indexWhere((x) => x.memberId == widget.member.memberId);
        final locs = invalidAllergyLocs(e);
        setState(() {
          if (locs.isNotEmpty) {
            for (final (i, j) in locs) {
              if (i == idx) _al.invalid.add(j);
            }
            _err = "아직 저장할 수 없는 재료가 있어 저장되지 않았어요. 빨간 재료를 빼고, 그 재료만 알레르기라면 '아직 몰라요'로 두세요.";
          } else if (e.code == 'ALLERGY_CONSENT_REQUIRED') {
            _err = '민감정보(알레르기) 동의가 필요해요.';
          } else {
            _err = e.userMessage;
          }
        });
      }
    }
    if (mounted) setState(() => _busy = false);
  }
}
