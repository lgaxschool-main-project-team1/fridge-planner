import 'package:flutter/material.dart';

import '../../app/app_model.dart';
import '../../core/api.dart';
import '../../core/art.dart';
import '../../core/theme.dart';
import '../../core/widgets.dart';
import '../../data/demo/demo_data.dart';
import '../../data/job_backend.dart';
import '../../data/models.dart';
import '../challenge/challenge_store.dart';
import '../challenge/veggies.dart';
import '../dinner/dinner_flow_screen.dart';
import '../dinner/plan_screen.dart';
import '../lunch/lunch_screen.dart';
import '../family/onboarding_screen.dart';
import '../family/favorite_menus_screen.dart' show DemoFavoriteMenus;
import '../jobs/job_runner.dart' show ymd;
import '../menu_more/menu_more_live.dart';
import '../menu_more/menu_more_screen.dart';
import '../recipes/recipe_search_screen.dart';
import 'home_lunch.dart';
import 'meal_record_card.dart';

const _wd = ['', '월', '화', '수', '목', '금', '토', '일'];

/// '+ 반찬 찾기' 공개 스위치(#354, 기획서 36쪽). 12/14 제출 시연에서는 숨긴다.
/// 제출 이후 격리 앱에서 부모 계정으로 확인할 때만 `--dart-define=ONEEAT_RECIPE_SEARCH=true`로 켠다.
/// 위젯 시험은 이 값을 바꿔 진입 흐름을 검사한다.
bool recipeSearchEnabled = const bool.fromEnvironment('ONEEAT_RECIPE_SEARCH');

/// 로그인 부모의 '추천 메뉴 더 보기'(서버 메뉴 API) 공개 스위치(#360 지훈님 결정). 12/14 제출 시연에서는 숨긴다.
/// 제출 이후 격리 앱에서 부모 계정으로 확인할 때만 `--dart-define=ONEEAT_MENU_MORE_LIVE=true`로 켠다.
/// 시연 모드의 '추천 메뉴 더 보기'는 이 값과 상관없이 그대로 보인다. 위젯 시험은 이 값을 바꿔 검사한다.
bool menuMoreLiveEnabled = const bool.fromEnvironment('ONEEAT_MENU_MORE_LIVE');

class TodayScreen extends StatelessWidget {
  const TodayScreen({super.key});

  @override
  Widget build(BuildContext context) {
    final m = AppScope.of(context);
    final d = m.dinner;
    final today = m.today;
    final plan = d.plan;
    final hid = m.session.householdId;
    return Column(children: [
      Padding(
        padding: const EdgeInsets.fromLTRB(20, 8, 20, 0),
        child: Row(children: [
          Expanded(
            child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
              Semantics(
                label: '원잇',
                child: Row(children: [
                  const Logo(),
                  const SizedBox(width: 8),
                  Text('원잇', style: T.s(24, 32, w: FontWeight.w800, c: C.ink2, ls: -0.8)),
                  if (m.isDemo) ...[const SizedBox(width: 8), const SourceBadge(SourceKind.mock, text: '시연 모드')],
                ]),
              ),
              const SizedBox(height: 2),
              Text('${today.month}월 ${today.day}일 ${_wd[today.weekday]}요일', style: T.c12m),
            ]),
          ),
          if (m.isDemo) IconTap(icon: 'menu', label: '시연 시나리오', onTap: () => _scenarios(context, m)),
          IconTap(icon: 'bell', label: '알림', onTap: () => showToast('알림은 홈 카드로 보여 드려요(푸시 알림은 범위 밖)')),
        ]),
      ),
      Expanded(
        child: RefreshIndicator(
          color: C.ink,
          onRefresh: () async {
            if (m.isDemo) return;
            m.homeLunch?.refresh(); // 급식 카드는 카드 안에서 오류를 보여 준다
            // 가족 조회와 저녁 상태 복원의 실패를 나눠서 알린다
            try {
              await m.session.refreshFamily();
            } on ApiException catch (e) {
              showToast('가족 정보를 새로 불러오지 못했어요. ${e.userMessage}');
            }
            m.ensureToday();
            await m.refreshHomeRecommendations();
            final err = m.dinner.error;
            if (err != null) showToast('오늘 저녁 정보를 새로 불러오지 못했어요. ${err.userMessage}');
          },
          child: ListView(
            padding: const EdgeInsets.fromLTRB(20, 8, 20, 24),
            children: [
              // 오늘 저녁은 오늘 점심과 겹치지 않게 정하므로 늘 오늘(한국 날짜) 점심을 보인다. 날이 바뀌면 그날 점심(12/11 R4 결정)
              const _LunchCarousel(),
              const SizedBox(height: 16),
              if (d.yesterdayPlan != null && d.yesterdayPlan!.mealRecordJobs.isNotEmpty) ...[
                SectionHead('어제 저녁 기록 · 오늘 12시까지', size: 17),
                for (final (childId, jobId) in d.yesterdayPlan!.mealRecordJobs) ...[
                  const SizedBox(height: 12),
                  MealRecordCard(
                      key: ValueKey(jobId),
                      jobId: jobId,
                      kid: _kidFor(m, childId),
                      vegetable: d.yesterdayPlan!.challengeVegetable,
                      mealDate: d.yesterdayPlan!.mealDate,
                      planId: d.yesterdayPlan!.planId),
                ],
                const SizedBox(height: 16),
              ],
              if (plan != null) ...[
                _PlanSummary(plan: plan),
                for (final (childId, jobId) in plan.mealRecordJobs) ...[
                  const SizedBox(height: 12),
                  MealRecordCard(
                      key: ValueKey(jobId), jobId: jobId, kid: _kidFor(m, childId), vegetable: plan.challengeVegetable, mealDate: plan.mealDate, planId: plan.planId),
                ],
              ] else ...[
                const SectionHead('우리 가족을 위한 오늘의 후보'),
                const SizedBox(height: 12),
                // #441: 알레르기 '모름' 가족은 추천을 시작하기 전에 알린다(승인 조건은 그대로)
                if (m.session.isParent && hasUnknownAllergy(m)) ...[
                  NoticeCard(
                    title: "알레르기를 '있어요' 또는 '없어요'로 정해야 저녁을 확정할 수 있어요",
                    body: "확실하지 않으면 '모름' 그대로 두셔도 돼요. 추측해서 '없어요'로 바꾸지는 말아 주세요.",
                    tone: ChipKind.warn,
                    action: '내 가족에서 정하기',
                    onAction: () => m.setTab(4),
                  ),
                  const SizedBox(height: 12),
                ],
                const _Hero(),
                if (d.snap?.pendingType == 'choose_menu') ...[const SizedBox(height: 16), const _Top3()],
              ],
              const SizedBox(height: 16),
              if (recipeSearchEnabled && !m.isDemo && m.session.isParent && hid != null) ...[
                Btn('+ 반찬 찾기',
                    sec: true, height: 48, onTap: () => Navigator.of(context).push(MaterialPageRoute<void>(
                        builder: (_) => RecipeSearchScreen(api: m.session.api, householdId: hid)))),
                const SizedBox(height: 16),
              ],
              _QuickMenu(plan: plan),
              const SizedBox(height: 16),
              SectionHead('한 입 도전', size: 17, trailing: m.challenge.vegId == null ? null : _vegTag(m.challenge)),
              const SizedBox(height: 12),
              const _ChallengeCards(),
            ],
          ),
        ),
      ),
    ]);
  }

  Widget _vegTag(ChallengeStore c) {
    final v = vegFor(c.vegId!); // 기본 8종 밖의 서버 채소(예: 미나리)도 기본 카드로 보여 준다(PR 267 리뷰)
    return Pill('${v.emoji} ${v.name} · 가구 공통', kind: ChipKind.fresh, height: 26, fontSize: 12);
  }

  KidView _kidFor(AppModel m, String childId) {
    final kids = m.kids;
    return kids.firstWhere((k) => k.id == childId,
        orElse: () => KidView(childId, '아이', 'kid'));
  }

  void _scenarios(BuildContext context, AppModel m) {
    showAppSheet(context, builder: (ctx) {
      Widget row(String t, String sub, VoidCallback f) => Tap(
            onTap: () {
              Navigator.pop(ctx);
              f();
            },
            label: t,
            child: Container(
              padding: const EdgeInsets.symmetric(vertical: 14),
              decoration: const BoxDecoration(border: Border(top: BorderSide(color: C.line))),
              child: Row(children: [
                Expanded(child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [Text(t, style: T.t16), Text(sub, style: T.c12m)])),
                const Ic('chev', size: 18, color: C.disabled),
              ]),
            ),
          );
      return Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.stretch, children: [
        Text('시나리오로 바로 가기', style: T.t22),
        Text('시연용 예시 데이터 · 2026년 12월 1일 화요일 기준', style: T.c13m),
        const SizedBox(height: 10),
        row('처음 설정', '아이 정보·알레르기·동의 입력', () => Navigator.of(context).push(MaterialPageRoute(builder: (_) => const DemoOnboardingPreview()))),
        row('저녁 전 (메뉴 정하기)', '후보 선택 → 재료 확인 → 성분 확인 → 승인', m.demoBefore),
        row('저녁 후 (맛봄 기록)', '아이별 식사·접시 사진(선택)·맛봄 확인', m.demoAfter),
        row('처음 상태로', '시연 데이터를 처음으로 되돌려요', () async {
          DemoFavoriteMenus.reset();
          await m.session.signOut();
          m.session.enterDemo();
        }),
      ]);
    });
  }
}

/// HTML .lcard — 아이별 점심 급식 캐러셀(무한 넘기기, 점 표시)
class _LunchCarousel extends StatefulWidget {
  const _LunchCarousel();
  @override
  State<_LunchCarousel> createState() => _LunchCarouselState();
}

class _LunchCarouselState extends State<_LunchCarousel> {
  final _pc = PageController(initialPage: 1000);
  int _page = 1000;

  @override
  void dispose() {
    _pc.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final hl = AppScope.of(context).homeLunch;
    return hl == null ? _card(context, null) : ListenableBuilder(listenable: hl, builder: (context, _) => _card(context, hl));
  }

  /// [hl]: 실연동 급식 조회(아이마다 자기 기관 급식). 시연은 null이고 아이별 예시 급식을 쓴다.
  Widget _card(BuildContext context, HomeLunch? hl) {
    final m = AppScope.of(context);
    final kids = m.kids;
    final day = m.today;
    final date = ymd(day);
    // 넘겨 보기 전에 모든 아이 급식을 미리 받아 둔다(아이마다 기관이 다를 수 있다)
    if (hl != null) {
      for (final k in kids) {
        hl.ensure(k.id, date);
      }
    }
    final n = kids.isEmpty ? 1 : kids.length;
    final cur = _page % n;
    return Container(
      decoration: BoxDecoration(color: Colors.white, borderRadius: BorderRadius.circular(16)),
      padding: const EdgeInsets.fromLTRB(0, 14, 0, 10),
      child: Column(children: [
        Tap(
          label: '급식 보기',
          onTap: () => _openLunch(context, kids.isEmpty ? null : kids[cur].id, day),
          child: Padding(
            padding: const EdgeInsets.symmetric(horizontal: 20),
            child: Wrap(spacing: 8, runSpacing: 6, crossAxisAlignment: WrapCrossAlignment.center, children: [
              Text('오늘 점심 급식', style: T.s(15, 22, w: FontWeight.w700)),
              SourceBadge(m.isDemo ? SourceKind.mock : SourceKind.live),
              Row(mainAxisSize: MainAxisSize.min, children: [
              Text('${cur + 1} / $n', style: T.s(13, 18, w: FontWeight.w600, c: C.disabled)),
              const SizedBox(width: 4),
              const Ic('chev', size: 18, color: C.disabled),
              ]),
            ]),
          ),
        ),
        SizedBox(
          height: 24 + MediaQuery.textScalerOf(context).scale(42),
          child: kids.isEmpty
              ? Padding(
                  padding: const EdgeInsets.fromLTRB(20, 10, 20, 0),
                  child: Text('내 가족에서 아이를 등록하면 급식을 함께 보여 드려요', style: T.c12m),
                )
              : PageView.builder(
                  controller: _pc,
                  onPageChanged: (p) => setState(() => _page = p),
                  itemBuilder: (context, i) {
                    final k = kids[i % n];
                    final l = m.isDemo ? demoLunchOf(k.id, day) : null;
                    final live = hl?.day(k.id, date);
                    return Tap(
                      label: '${k.name} 급식 보기',
                      onTap: () => _openLunch(context, k.id, day),
                      child: Padding(
                        padding: const EdgeInsets.fromLTRB(20, 8, 20, 0),
                        child: Row(children: [
                          Avatar(k.avatar, size: 32),
                          const SizedBox(width: 12),
                          Expanded(
                            child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                              Text.rich(TextSpan(children: [
                                TextSpan(text: k.name, style: T.s(15, 21, w: FontWeight.w700)),
                                // 이름과 유치원 사이: 기존 두 칸에 2px을 더 띄운다
                                const WidgetSpan(child: SizedBox(width: 2)),
                                // 이름 옆에는 유치원만 보인다(식품군 요약은 빼고). 실연동 알레르기 번호 미확인 표시는 안전 안내라 남긴다.
                                TextSpan(
                                    text: '  ${k.place ?? ''}${l == null && (live?.allergyUnknown ?? false) ? ' · 알레르기 번호 미확인' : ''}',
                                    style: T.s(12, 17, c: C.disabled)),
                              ]), maxLines: 1, overflow: TextOverflow.ellipsis),
                              if (l != null)
                                Text.rich(
                                  TextSpan(children: [
                                    // 대표 메뉴도 굵게 하지 않는다(색만 진하게)
                                    TextSpan(text: l.items[l.main], style: T.s(13, 19)),
                                    TextSpan(
                                        text: ' · ${[for (var j = 0; j < l.items.length; j++) if (j != l.main) l.items[j]].join(' · ')}',
                                        style: T.s(13, 19, c: C.mute)),
                                  ]),
                                  maxLines: 1,
                                  overflow: TextOverflow.ellipsis,
                                )
                              else if (m.isDemo)
                                Text('급식이 없는 날이에요', style: T.s(13, 19, c: C.mute))
                              else
                                _liveLine(m, hl!, k.id, date, live),
                            ]),
                          ),
                        ]),
                      ),
                    );
                  },
                ),
        ),
        const SizedBox(height: 8),
        Row(mainAxisAlignment: MainAxisAlignment.center, children: [
          for (var i = 0; i < n; i++)
            AnimatedContainer(
              duration: const Duration(milliseconds: 200),
              margin: const EdgeInsets.symmetric(horizontal: 3),
              width: i == cur ? 16 : 6,
              height: 6,
              decoration: BoxDecoration(color: i == cur ? C.teal : C.border, borderRadius: BorderRadius.circular(3)),
            ),
        ]),
      ]),
    );
  }

  /// 실연동 한 줄. 확인된 점심이 없으면 '급식 정보 없음'으로 말하고, 급식이 없다고 확인한 날과 구분한다.
  Widget _liveLine(AppModel m, HomeLunch hl, String childId, String date, HomeLunchDay? live) {
    Widget note(String t) => Text(t, style: T.s(13, 19, c: C.mute), maxLines: 1, overflow: TextOverflow.ellipsis);
    if (live == null) {
      // 처음 받는 중이거나 실패(이전 값이 있으면 받는 동안 그대로 보여 준다)
      if (hl.error(childId, date) != null) return note('급식을 불러오지 못했어요 · 아래로 당겨 다시 불러와 주세요');
      return note('급식을 불러오고 있어요');
    }
    if (!live.hasSource) {
      return note(m.session.isParent ? '급식 정보 없음 · 눌러서 급식을 연결해 주세요' : '급식 정보 없음 · 부모가 급식을 연결하면 보여요');
    }
    final lunch = live.lunch;
    if (lunch == null) return note('급식 정보 없음 · 확인된 점심 급식이 없어요');
    if (lunch.confirmedEmpty || lunch.items.isEmpty) return note('급식이 없는 날이에요');
    final rest = [for (final x in lunch.items.skip(1)) x.menu];
    return Text.rich(
      TextSpan(children: [
        TextSpan(text: lunch.items.first.menu, style: T.s(13, 19, w: FontWeight.w700)),
        if (rest.isNotEmpty) TextSpan(text: ' · ${rest.join(' · ')}', style: T.s(13, 19, c: C.mute)),
      ]),
      maxLines: 1,
      overflow: TextOverflow.ellipsis,
    );
  }

  /// 카드가 보여 준 아이·날짜 그대로 급식 탭을 연다.
  Future<void> _openLunch(BuildContext context, String? kidId, DateTime day) async {
    final m = AppScope.read(context);
    await Navigator.of(context)
        .push(MaterialPageRoute(builder: (_) => AppScope(model: m, child: LunchScreen(kidId: kidId, initialDate: day))));
    // 급식 화면에서 출처를 정하거나 급식을 확인·저장했을 수 있다
    m.homeLunch?.refresh();
  }
}

/// HTML .fz1 — 오늘 저녁 히어로. 작업 상태에 따라 시작·진행·후보·보류를 보여 준다.
class _Hero extends StatelessWidget {
  const _Hero();

  @override
  Widget build(BuildContext context) {
    final m = AppScope.of(context);
    final d = m.dinner;
    final s = d.snap;
    final err = d.error ?? d.runner?.error;

    if (s == null) {
      return _HeroShell(
        eyebrow: '오늘 저녁 추천',
        title: d.starting ? '후보를 고르고 있어요' : '오늘 저녁 뭐 먹을까요?',
        sub: '오늘 급식을 고려하고 가족 알레르기를 피한 메뉴를 최대 3개 골라 드려요',
        plate: platePalettes[0],
        cta: d.starting ? null : '오늘 저녁 추천 받기',
        busy: d.starting,
        chips: [if (_canSkipChallenge(m)) _SkipChallengeChip(on: d.skipChallenge, onTap: d.starting ? null : d.toggleSkipChallenge)],
        onCta: () {
          m.ensureToday();
          m.dinner.start(skipChallenge: _canSkipChallenge(m) && m.dinner.skipChallenge);
        },
        error: err?.userMessage,
      );
    }
    if (s.inProgress && d.menuName == null) {
      return _HeroShell(
        eyebrow: '오늘 저녁 추천',
        title: '후보를 고르고 있어요',
        sub: '급식 겹침과 가족 알레르기를 먼저 확인해요',
        plate: platePalettes[1],
        busy: true,
        error: err?.userMessage,
      );
    }
    if (s.pendingType == 'choose_menu') {
      final opts = [for (final o in (s.pending!['options'] as List? ?? const [])) Json.from(o as Map)];
      if (opts.isEmpty) {
        if (s.pending!['refresh_exhausted'] != true) return const SizedBox.shrink();
        final restored = s.pending!['refresh_restored'] == true;
        return NoticeCard(
          title: '가족 조건이 변경됐어요',
          body: restored ? '이전 메뉴를 사용할 수 없어요. 최신 조건으로 다시 추천해 주세요.' : '마지막 추천을 다시 확인할 수 없어요. 처음 추천을 다시 확인해 보세요.',
          action: restored ? '새 조건으로 추천받기' : '처음 추천 목록 보기',
          onAction: () => m.refreshRecommendations(),
        );
      }
      // 화면에 실제로 보이는 후보의 ID를 보낸다(이전 선택이 새 목록에 없으면 첫 후보).
      final idx = visibleCandidateIndex(opts, d.selectedCandidate);
      final o = opts[idx];
      final selId = '${o['candidate_id']}';
      final name = '${o['name']}';
      final lunch = s.pending!['lunch_food_groups'] as Map?;
      final lunchOk = lunch?['status'] == 'ok';
      final unchecked = needsFamilyCheck(o);
      final lunchChip = unchecked
          ? (lunchOk ? '오늘 점심 반영' : '급식 정보 없음')
          : (lunchOk ? '오늘 점심 반영 · 알레르기 확인' : '알레르기 확인 · 급식 정보 없음');
      return _HeroShell(
        eyebrow: unchecked ? '확인 필요 후보 ${idx + 1}' : '추천 ${idx + 1}순위',
        title: name,
        sub: s.pending!['refresh_exhausted'] == true
            ? (s.pending!['refresh_restored'] == true ? '새 추천을 모두 봤어요. 처음 추천 목록이에요.' : '새 추천을 모두 봤어요. 새로고침하면 처음 추천을 다시 볼 수 있어요.')
            : lunchReason(o, lunch, overlapUnchecked: s.pending!['lunch_overlap_unchecked'] == true),
        plate: paletteFor(name),
        // '확인 필요 후보'·'○○ 중심'·'조리 확인 전' 칩은 설명이 많아 큰 카드에서는 보이지 않는다.
        // 확인 필요 여부는 위 제목('확인 필요 후보 N'), TOP 3 줄의 칩, 승인 전 확인 단계로 알린다.
        chips: [
          Pill(o['is_new'] == true ? '새 메뉴' : '익숙한 메뉴', kind: ChipKind.white, height: 24, fontSize: 11),
          // 급식 비교는 확인된 점심이 있을 때만 말한다(실제·미확인 구분)
          Pill(lunchChip, kind: ChipKind.white, height: 24, fontSize: 11),
          // 냉장고 재고 요약이 있을 때만 보유 수를 짧게 보인다(냉장고에 없는 재료는 아래 TOP 3 줄에서, #459)
          if (stockSummaryOf(o) case final st?) Pill('냉장고 재료 ${st.have}/${st.total}', kind: ChipKind.white, height: 24, fontSize: 11),
        ],
        stepper: true,
        cta: s.pending!['side_selection'] == true ? '이 메뉴 고르고 반찬 담기' : '이 메뉴로 준비하기',
        busy: d.runner!.sending,
        onCta: () async {
          d.rememberMenu(name, o['child_tip'] as String?);
          final ok = await d.runner!.respond('choose_menu', {
            'candidate_id': selId,
            if (s.pending!['side_selection'] == true) 'include_sides': true,
          });
          if (ok && context.mounted) openFlow(context);
        },
        error: d.runner?.error?.userMessage,
      );
    }
    // 메뉴를 고른 뒤 진행 중이거나 다른 확인을 기다리는 중
    if (!s.finished) {
      return _HeroShell(
        eyebrow: '진행 중',
        title: _stageTitle(s),
        sub: '이어서 확인하면 오늘 저녁을 정할 수 있어요',
        plate: platePalettes[2],
        cta: '이어서 하기',
        onCta: () => openFlow(context),
      );
    }
    // 종료: 승인 결과는 계획을 불러오는 중, 그 밖은 보류·거절·만료 안내
    if (s.result?['plan_id'] != null) {
      // 승인은 끝났고 상세만 불러오는 중이거나 실패: 승인 요청은 다시 보내지 않고 같은 plan_id만 다시 조회한다
      final planId = '${s.result!['plan_id']}';
      if (d.loadingPlan || d.error == null) {
        if (!d.loadingPlan && d.plan == null) WidgetsBinding.instance.addPostFrameCallback((_) => d.plan == null && !d.loadingPlan ? d.loadPlan(planId) : null);
        return const CardBox(child: Center(child: CircularProgressIndicator(color: C.ink)));
      }
      return NoticeCard(
        title: '승인은 끝났는데 계획을 불러오지 못했어요',
        body: d.error!.userMessage,
        action: '다시 불러오기',
        onAction: () => d.loadPlan(planId),
        tone: ChipKind.warn,
      );
    }
    return NoticeCard(
      title: switch (s.status) {
        'expired' => '확인 기한이 지나 이번 계획이 끝났어요',
        'failed' => '오늘 계획을 마치지 못했어요',
        _ => s.resultStatus == 'rejected' ? '승인하지 않았어요' : '오늘 계획을 보류했어요',
      },
      body: s.status == 'completed' && s.resultStatus == 'held'
          ? holdText(s.holdReason, allergyUnknown: hasUnknownAllergy(m), nothingMissing: holdNothingMissing(s.result))
          : s.status == 'expired'
              ? '새로 시작해 주세요.'
              : s.status == 'failed'
                  ? '잠시 후 새로 시작해 주세요.'
                  : '다른 메뉴로 다시 정할 수 있어요.',
      tone: s.resultStatus == 'held' ? ChipKind.warn : ChipKind.plain,
      action: '새로 시작하기',
      onAction: () async {
        await d.reset();
        await d.start();
      },
    );
  }

  String _stageTitle(JobSnapshot s) => switch (s.pendingType) {
        'submit_fridge_image' || 'confirm_ingredients' => '재료를 확인해 주세요',
        'choose_sides' => '곁들일 반찬을 담아 보세요',
        'choose_alternative' => '없는 재료를 어떻게 할까요?',
        'resolve_ingredients' => '성분 확인이 남았어요',
        'approve_plan' => '승인만 남았어요',
        'choose_substitute' || 'approve_substitute' => '대체 상품을 확인해 주세요',
        _ => '확인하고 있어요',
      };
}

/// '오늘은 도전 쉬기'는 부모만, 이번 저녁에 실제로 도전 채소가 들어갈 때(keep)만 보여 준다(#213, R2 #235).
bool _canSkipChallenge(AppModel m) {
  final c = m.challenge;
  if (m.isDemo) return c.vegId != null;
  return m.session.isParent && c.vegId != null && c.challengeStatus == 'keep';
}

class _SkipChallengeChip extends StatelessWidget {
  const _SkipChallengeChip({required this.on, required this.onTap});
  final bool on;
  final VoidCallback? onTap;
  @override
  Widget build(BuildContext context) => Tap(
        label: on ? '오늘은 도전 쉬기 선택됨' : '오늘은 도전 쉬기',
        onTap: onTap,
        child: Container(
          height: 30,
          padding: const EdgeInsets.symmetric(horizontal: 12),
          decoration: BoxDecoration(
            color: on ? C.ink : Colors.white,
            borderRadius: BorderRadius.circular(999),
            border: Border.all(color: on ? C.ink : C.border),
          ),
          child: Row(mainAxisSize: MainAxisSize.min, children: [
            if (on) ...[const Ic('check', size: 14, color: Colors.white, stroke: 2.4), const SizedBox(width: 4)],
            Text('오늘은 도전 쉬기', style: T.s(12.5, 16, w: FontWeight.w600, c: on ? Colors.white : C.ink2)),
          ]),
        ),
      );
}

/// 추천 이유 한 줄. 점심 식품군 안내(lunch_food_groups)는 식품군 정보일 뿐 급식 겹침 검증 결과가 아니므로
/// '겹치지 않아요'를 말하지 않고, 확인된 식품군 기준으로만 안내한다(state §6, PR #232 리뷰).
/// 급식 메뉴를 하나도 분류하지 못한 날([overlapUnchecked])은 겹침을 확인하지 못했다고 먼저 알린다(#429).
String lunchReason(Json o, Map? lunch, {bool overlapUnchecked = false}) {
  final g = o['main_food_group'] as String?;
  if (overlapUnchecked) {
    return g == null ? '오늘 급식과 겹치는지 확인하지 못했어요' : '$g 식품군을 채워요 · 오늘 급식과 겹치는지는 확인하지 못했어요';
  }
  final add = [for (final x in (lunch?['to_add'] as List? ?? const [])) '$x'];
  if (lunch?['status'] != 'ok') {
    return g == null ? '급식 정보가 없어 겹침은 확인하지 못했어요' : '$g 식품군을 채워요 · 급식 정보는 없어요';
  }
  if (lunch?['partial'] == true) {
    // 식품군을 모르는 점심 메뉴가 있어 '점심에 없던'을 단정하지 않는다
    return g == null ? '점심 일부 메뉴는 식품군을 확인하지 못했어요' : '$g 식품군을 채워요 · 점심 일부 메뉴는 식품군 미확인';
  }
  if (lunch?['estimated'] == true) {
    // 점심 식품군 일부가 이름 규칙 추정(state §6)이라 '점심에 없던'을 단정하지 않고 추정 기준을 밝힌다(PR #265 리뷰)
    const basis = '점심 식품군 추정 기준';
    if (add.isNotEmpty && !(g != null && add.contains(g))) {
      return g == null ? '저녁엔 ${add.join('·')}도 더해 보세요 · $basis' : '$g 식품군을 채워요 · 저녁엔 ${add.join('·')}도 더해 보세요 · $basis';
    }
    return g == null ? '오늘 점심 식품군(추정)을 반영한 추천이에요' : '$g 식품군을 채워요 · $basis';
  }
  if (g != null && add.contains(g)) return '점심에 없던 $g${josaEulReul(g)} 채워요';
  if (add.isNotEmpty) return g == null ? '저녁엔 ${add.join('·')}도 더해 보세요' : '$g 식품군을 채워요 · 저녁엔 ${add.join('·')}도 더해 보세요';
  return g == null ? '오늘 점심 식품군을 반영한 추천이에요' : '$g 식품군을 채워요';
}

/// 이전에 고른 후보가 지금 목록에 없으면 첫 후보를 보여 준다(보이는 것과 보내는 것을 같게).
int visibleCandidateIndex(List<Json> opts, String? selected) {
  final i = opts.indexWhere((o) => o['candidate_id'] == selected);
  return i < 0 ? 0 : i;
}

/// 아이 몫 안내(child_tip)가 있는지. 분리 판단 대기 메뉴·아이 없는 가구는 null로 온다(#309).
bool _hasTip(Object? tip) => tip != null && '$tip'.trim().isNotEmpty;

/// 팀 데이터 검수만 마치고 실제 조리 확인은 아직인 후보. 서버가 `cooking_confirmed: false`로 줄 때만 표시한다.
/// 값이 없으면(배포 전부터 기다리던 작업 등) 표시하지 않는다(#375 R6·R5).
bool cookingUnconfirmed(Map o) => o['cooking_confirmed'] == false;

/// 이 가구의 확인을 마치지 않은 '확인 필요 후보'(#386). [cookingUnconfirmed]와 달리 `family_confirmed`가
/// `true`일 때만 일반 추천이고, `false`이거나 값이 없어도 확인 필요로 표시한다(API 명세).
bool needsFamilyCheck(Map o) => o['family_confirmed'] != true;

const familyCheckLabel = '확인 필요 후보';

/// 후보의 냉장고 재고 요약(#459·#464). 서버(R3)가 계산한 `stock_summary`가 있을 때만 보인다.
/// 재고를 등록하지 않았거나 모두 미확인이면 서버가 생략하므로 줄도 비운다. 앱은 다시 계산하지 않는다.
/// 미확인 재료는 '냉장고에 없는 재료'에 넣지 않고 '확인 안 한 재료'로 따로 센다.
({int have, int total, List<String> missing, int unknown})? stockSummaryOf(Map o) {
  final s = o['stock_summary'];
  if (s is! Map) return null;
  final have = s['have'], total = s['total'];
  if (have is! num || total is! num || total <= 0 || have < 0 || have > total) return null;
  final names = s['missing_names'];
  final unknown = s['unknown_count'];
  return (
    have: have.toInt(),
    total: total.toInt(),
    missing: [for (final n in names is List ? names : const []) if ('$n'.trim().isNotEmpty) '$n'.trim()],
    unknown: unknown is num && unknown > 0 ? unknown.toInt() : 0,
  );
}

/// TOP 3 후보 줄의 재고 한 줄: '냉장고 재료 3/5 · 냉장고에 없는 재료: 두부 · 확인 안 한 재료 1개'. 요약이 없으면 null.
String? stockSummaryLine(Map o) {
  final s = stockSummaryOf(o);
  if (s == null) return null;
  final buy = s.missing.length > 2 ? '${s.missing.take(2).join(', ')} 외 ${s.missing.length - 2}개' : s.missing.join(', ');
  return [
    '냉장고 재료 ${s.have}/${s.total}',
    if (s.missing.isNotEmpty) '냉장고에 없는 재료: $buy',
    if (s.unknown > 0) '확인 안 한 재료 ${s.unknown}개',
  ].join(' · ');
}

/// TOP 3에서 두 후보 이상이 같은 아이 몫 문장을 쓰면 그 문장들. 공통 기본 문구라 후보를 구분하지 못하므로
/// 그 후보 줄은 식품군 한 줄로 보이고, 문장은 메뉴를 고른 뒤 계획 화면에서 보인다(#375 R3 제안).
/// 메뉴마다 다른 분리 안내(예: 고추는 어른 그릇에만)는 겹치지 않으므로 그대로 보인다.
Set<String> repeatedChildTips(List<Map> opts) {
  final count = <String, int>{};
  for (final o in opts) {
    if (_hasTip(o['child_tip'])) count.update('${o['child_tip']}'.trim(), (n) => n + 1, ifAbsent: () => 1);
  }
  return {for (final e in count.entries) if (e.value >= 2) e.key};
}

/// TOP 3 후보 이름 아래 한 줄: (문장, 아이 몫 안내인지). 보일 것이 없으면 null(줄을 비운다).
/// - 다른 후보와 겹치지 않는 아이 몫 안내는 그대로 보인다.
/// - 안내가 없거나 겹치면 '{식품군} 식품군'. 겹쳤는데 식품군이 없으면 안내를 그대로 둔다(빈 '식품군'만 보이지 않게, #385 리뷰).
(String, bool)? top3SubLine(Map o, Set<String> repeated) {
  final tip = o['child_tip'];
  // 문자열이 아닌 값(예전에 저장된 대기 화면의 0 등)은 식품군이 없는 것으로 본다(#388 R6 리뷰).
  final g = o['main_food_group'];
  final group = g is String ? g.trim() : '';
  final hasTip = _hasTip(tip);
  if (hasTip && (!repeated.contains('$tip'.trim()) || group.isEmpty)) return ('$tip', true);
  if (group.isNotEmpty) return ('$group 식품군', false);
  return null;
}

void openFlow(BuildContext context) => Navigator.of(context)
    .push(MaterialPageRoute(builder: (_) => AppScope(model: AppScope.read(context), child: const DinnerFlowScreen())));

class _HeroShell extends StatelessWidget {
  const _HeroShell({
    required this.eyebrow,
    required this.title,
    required this.sub,
    required this.plate,
    this.chips = const [],
    this.stepper = false,
    this.cta,
    this.onCta,
    this.busy = false,
    this.error,
  });
  final String eyebrow;
  final String title;
  final String sub;
  final List<String> plate;
  final List<Widget> chips;
  final bool stepper;
  final String? cta;
  final VoidCallback? onCta;
  final bool busy;
  final String? error;

  @override
  Widget build(BuildContext context) => Container(
        decoration: BoxDecoration(color: C.heroBg, borderRadius: BorderRadius.circular(24)),
        clipBehavior: Clip.antiAlias,
        padding: const EdgeInsets.only(bottom: 12),
        child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
          if (MediaQuery.textScalerOf(context).scale(14) > 18 || MediaQuery.sizeOf(context).width < 360)
            Padding(
              padding: const EdgeInsets.fromLTRB(20, 20, 20, 14),
              child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                Text(eyebrow, style: T.s(13, 18, w: FontWeight.w700, c: C.redDeep)),
                const SizedBox(height: 5),
                Row(children: [
                  Expanded(child: Text(title, style: T.s(24, 32, w: FontWeight.w800, c: C.ink2, ls: -0.7))),
                  const SizedBox(width: 8),
                  Plate(plate, size: 64),
                ]),
                const SizedBox(height: 5),
                Text(sub, style: T.s(14, 20, c: C.heroSub)),
                if (chips.isNotEmpty) ...[const SizedBox(height: 10), Wrap(spacing: 6, runSpacing: 6, children: chips)],
              ]),
            )
          else Stack(clipBehavior: Clip.none, children: [
            Positioned(right: -14, top: 16, child: Plate(plate, size: 116)),
            Padding(
              padding: const EdgeInsets.fromLTRB(20, 20, 0, 14),
              child: FractionallySizedBox(
                widthFactor: .68,
                alignment: Alignment.centerLeft,
                child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                  Text(eyebrow, style: T.s(13, 18, w: FontWeight.w700, c: C.redDeep)),
                  const SizedBox(height: 5),
                  Text(title, style: T.s(24, 32, w: FontWeight.w800, c: C.ink2, ls: -0.7)),
                  const SizedBox(height: 5),
                  Text(sub, style: T.s(14, 20, c: C.heroSub)),
                  if (chips.isNotEmpty) ...[const SizedBox(height: 10), Wrap(spacing: 6, runSpacing: 6, children: chips)],
                ]),
              ),
            ),
          ]),
          if (stepper) const _Stepper(),
          if (error != null)
            Padding(
              padding: const EdgeInsets.fromLTRB(20, 0, 20, 8),
              child: Text(error!, style: T.s(14, 20, c: C.redDeep)),
            ),
          if (cta != null || busy)
            Padding(
              padding: const EdgeInsets.symmetric(horizontal: 10),
              child: Btn(cta ?? '', onTap: onCta, busy: busy, height: 52, wrapLabel: true),
            ),
        ]),
      );
}

/// 인원 스테퍼(HTML .ppl). 실연동은 가족 프로필 인원을 보여 주고 바꾸기는 내 가족에서 한다(#181).
class _Stepper extends StatefulWidget {
  const _Stepper();
  @override
  State<_Stepper> createState() => _StepperState();
}

class _StepperState extends State<_Stepper> {
  bool _open = false;
  int _ad = 2, _kd = 2;

  @override
  Widget build(BuildContext context) {
    final m = AppScope.of(context);
    final p = m.session.profile;
    final ad = m.isDemo ? _ad : (p?.adultCount ?? 0);
    final kd = m.isDemo ? _kd : (p?.childCount ?? 0);
    Widget row(String label, int v, int min, ValueChanged<int> set) => SizedBox(
          height: 44,
          child: Row(children: [
            Expanded(child: Text(label, style: T.s(15, 22, w: FontWeight.w600, c: C.ink2))),
            _round('−', '$label 줄이기', v <= min ? null : () => set(v - 1)),
            SizedBox(width: 32, child: Text('$v', textAlign: TextAlign.center, style: T.s(18, 24, w: FontWeight.w800, c: C.ink2))),
            _round('+', '$label 늘리기', v >= 6 ? null : () => set(v + 1)),
          ]),
        );
    return Container(
      margin: const EdgeInsets.fromLTRB(10, 2, 10, 8),
      decoration: BoxDecoration(color: Colors.white, borderRadius: BorderRadius.circular(16)),
      child: Column(children: [
        Tap(
          label: '인원 변경',
          onTap: () => m.isDemo ? setState(() => _open = !_open) : m.setTab(4),
          child: ConstrainedBox(
            constraints: const BoxConstraints(minHeight: 46),
            child: Padding(
              padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 10),
              child: Wrap(spacing: 6, runSpacing: 6, crossAxisAlignment: WrapCrossAlignment.center, children: [
                Text('${ad + kd}인분', style: T.s(14, 20, w: FontWeight.w700, c: C.ink2)),
                Text('어른 $ad · 아이 $kd', style: T.s(13, 18, w: FontWeight.w500, c: C.heroSub)),
                Text(m.isDemo ? (_open ? '접기' : '인원 변경') : '내 가족에서 변경',
                    style: T.s(13, 18, w: FontWeight.w700, c: C.redDeep)),
              ]),
            ),
          ),
        ),
        if (_open && m.isDemo)
          Container(
            padding: const EdgeInsets.fromLTRB(14, 2, 14, 8),
            decoration: const BoxDecoration(border: Border(top: BorderSide(color: C.heroLine))),
            child: Column(children: [
              row('어른', _ad, 0, (v) => setState(() => _ad = v)),
              row('아이', _kd, 1, (v) => setState(() => _kd = v)),
              Text('시연에서는 표시만 바뀌어요. 실제 분량은 가족 프로필 인원으로 서버가 계산해요.', style: T.c12m),
            ]),
          ),
      ]),
    );
  }

  Widget _round(String t, String label, VoidCallback? f) => Tap(
        onTap: f,
        label: label,
        child: Container(
          width: 36,
          height: 36,
          alignment: Alignment.center,
          decoration: BoxDecoration(color: f == null ? C.heroBtnOff : C.heroBtn, shape: BoxShape.circle),
          child: Text(t, style: T.s(20, 22, c: f == null ? C.heroBtnOffInk : C.ink2)),
        ),
      );
}

/// HTML '추천 메뉴 TOP 3' — 서버 후보(최대 3개, 1개면 1개)와 '요리 못 해요'
class _Top3 extends StatelessWidget {
  const _Top3();
  @override
  Widget build(BuildContext context) {
    final m = AppScope.of(context);
    final d = m.dinner;
    final s = d.snap!;
    final opts = [for (final o in (s.pending!['options'] as List? ?? const [])) Json.from(o as Map)];
    if (opts.isEmpty && s.pending!['refresh_exhausted'] == true) return const SizedBox.shrink();
    final sel = opts.isEmpty ? null : '${opts[visibleCandidateIndex(opts, d.selectedCandidate)]['candidate_id']}';
    final challenge = s.pending!['challenge_status'] as Map?;
    final repeated = repeatedChildTips(opts);
    // 새 화면 디자인 v12의 '추천 메뉴 더 보기'(메뉴 담기 흐름). 배지는 도전 안내 줄 오른쪽으로 옮긴다.
    // 시연은 가상 메뉴, 로그인은 서버 메뉴 API(#336, 부모만 조회 가능하므로 구성원에게는 숨긴다).
    // 로그인 부모용은 12/14 제출 시연에서 숨긴다(#360 지훈님 결정). 스위치를 켠 빌드에서만 보인다.
    final mock = m.backend.isMock;
    final more = mock || (menuMoreLiveEnabled && m.session.isParent);
    // '추천 메뉴 더 보기'를 켠 빌드에서도 같은 제목과 승인 조건 안내를 쓴다(#411).
    final title = opts.every(needsFamilyCheck)
        ? '$familyCheckLabel ${opts.length}개'
        : opts.length >= 3
            ? '추천 메뉴 TOP 3'
            : '추천 메뉴 ${opts.length}개';
    final checkHint = !opts.any(needsFamilyCheck)
        ? null
        : opts.every(needsFamilyCheck)
            ? '아직 일반 추천이 없어요. 메뉴를 고르면 승인 전에 확인할 항목을 안내해 드려요.'
            : '메뉴를 고르면 승인 전에 확인할 항목을 안내해 드려요.';
    return CardBox(
      padding: EdgeInsets.fromLTRB(20, more ? 11 : 20, 20, 8),
      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        if (more) ...[
          Wrap(spacing: 8, runSpacing: 4, crossAxisAlignment: WrapCrossAlignment.center, children: [
            Text(title, style: T.s(17, 25.5, w: FontWeight.w700)),
            Tap(
              label: '추천 메뉴 더 보기',
              excludeChild: true,
              onTap: () => openMenuMore(context,
                  create: mock ? null : () => LiveMenuStore(m.session.api, m.session.householdId!)),
              child: ConstrainedBox(
                constraints: const BoxConstraints(minHeight: 44),
                child: Row(mainAxisSize: MainAxisSize.min, children: [
                  Flexible(child: Text('추천 메뉴 더 보기', style: T.s(13, 18, w: FontWeight.w600, c: C.mute))),
                  const Ic('chev', size: 16, color: C.mute, stroke: 1.8),
                ]),
              ),
            ),
          ]),
          Row(children: [
            Expanded(
              child: Text(challenge != null ? _challengeLine(challenge) : '',
                  maxLines: 1, overflow: TextOverflow.ellipsis, style: T.c12m),
            ),
            const SizedBox(width: 6),
            SourceBadge(mock ? SourceKind.mock : SourceKind.live),
          ]),
          if (checkHint != null) Text(checkHint, style: T.c12m),
        ] else ...[
          Row(children: [
            Expanded(child: Text(title, style: T.s(17, 25.5, w: FontWeight.w700))),
            SourceBadge(m.backend.isMock ? SourceKind.mock : SourceKind.live),
          ]),
          if (challenge != null) ...[const SizedBox(height: 4), Text(_challengeLine(challenge), style: T.c12m)],
          if (checkHint != null) ...[const SizedBox(height: 4), Text(checkHint, style: T.c12m)],
        ],
        const SizedBox(height: 8),
        for (var i = 0; i < opts.length; i++)
          Tap(
            label: '${opts[i]['name']} 선택',
            onTap: () => d.select('${opts[i]['candidate_id']}'),
            child: Container(
              padding: const EdgeInsets.symmetric(vertical: 12),
              decoration: const BoxDecoration(border: Border(top: BorderSide(color: C.line))),
              child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
                if (MediaQuery.textScalerOf(context).scale(14) > 18 || MediaQuery.sizeOf(context).width < 360) ...[
                  Row(children: [
                    Text('${i + 1}', style: T.s(17, 22, w: FontWeight.w700, c: opts[i]['candidate_id'] == sel ? C.red : C.ink)),
                    const SizedBox(width: 12),
                    Plate(paletteFor('${opts[i]['name']}'), size: 44),
                    const Spacer(),
                    opts[i]['candidate_id'] == sel ? const Pill('선택', kind: ChipKind.info) : const Ic('chev', size: 18, color: C.disabled),
                  ]),
                  const SizedBox(height: 8),
                  Text('${opts[i]['name']}', style: T.s(17, 25, w: FontWeight.w600)),
                  if (needsFamilyCheck(opts[i]))
                    const Align(alignment: Alignment.centerLeft, child: Pill(familyCheckLabel, kind: ChipKind.warn, height: 22, fontSize: 11)),
                ] else
                Row(children: [
                SizedBox(
                    width: 20,
                    child: Text('${i + 1}',
                        textAlign: TextAlign.center,
                        style: T.s(17, 22, w: FontWeight.w700, c: opts[i]['candidate_id'] == sel ? C.red : C.ink))),
                const SizedBox(width: 12),
                Plate(paletteFor('${opts[i]['name']}'), size: 44),
                const SizedBox(width: 12),
                Expanded(
                  child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                    Text('${opts[i]['name']}', style: T.s(17, 25, w: FontWeight.w600)),
                    // 일반 추천과 확인 필요 후보를 목록에서도 구분한다(#386). '조리 확인 전'은 보이지 않는다.
                    if (needsFamilyCheck(opts[i]))
                      const Padding(
                        padding: EdgeInsets.only(top: 2, bottom: 4),
                        child: Pill(familyCheckLabel, kind: ChipKind.warn, height: 22, fontSize: 11),
                      ),
                  ]),
                ),
                const SizedBox(width: 8),
                opts[i]['candidate_id'] == sel ? const Pill('선택', kind: ChipKind.info) : const Ic('chev', size: 18, color: C.disabled),
                ]),
                // 긴 아이 몫 안내는 아이콘·선택 배지 아래의 전체 폭을 사용한다(#501).
                ...switch (top3SubLine(opts[i], repeated)) {
                  (final text, true) => [const SizedBox(height: 8), Text(text, style: T.c13m)],
                  (final text, false) => [Text(text, maxLines: 1, overflow: TextOverflow.ellipsis, style: T.c13m)],
                  null => const <Widget>[],
                },
                if (stockSummaryLine(opts[i]) case final line?)
                  Padding(
                    padding: const EdgeInsets.only(top: 2),
                    child: Text(line, style: T.s(13, 19, w: FontWeight.w600, c: C.body2)),
                  ),
              ]),
            ),
          ),
        if (s.pending!['cannot_cook_option'] == true)
          Tap(
            label: '오늘은 요리 못 해요',
            onTap: d.runner!.sending
                ? null
                : () async {
                    final ok = await d.runner!.respond('choose_menu', {'cannot_cook': true});
                    if (ok && context.mounted) openFlow(context);
                  },
            child: Container(
              padding: const EdgeInsets.symmetric(vertical: 14),
              decoration: const BoxDecoration(border: Border(top: BorderSide(color: C.line))),
              child: Row(children: [
                Expanded(child: Text('오늘은 요리 못 해요', style: T.s(15, 22, w: FontWeight.w600, c: C.mute))),
                Text('확인된 대체 상품 보기', style: T.c12m),
                const Ic('chev', size: 16, color: C.disabled),
              ]),
            ),
          ),
      ]),
    );
  }

  String _challengeLine(Map c) => switch (c['status']) {
        'keep' => c['vegetable'] == null ? '도전 채소를 넣을 수 있는 메뉴예요' : '도전 채소 ${c['vegetable']}${josaEulReul('${c['vegetable']}')} 넣을 수 있는 메뉴예요',
        'suggest' => '2주 도전이 끝났어요. 다음 채소는 도전 달력에서 골라 주세요',
        'current_invalid' => '가족 조건이 바뀌어 오늘은 도전 없이 추천해요. 도전 달력에서 바꿀 수 있어요',
        'no_current' => '도전 채소를 고르면 메뉴에 넣어 드려요',
        'allergy_unconfirmed' => '알레르기를 확인하면 도전 채소를 고를 수 있어요',
        // 부모가 '오늘은 도전 쉬기'로 시작한 저녁(R2 #235). 2주 도전 채소는 그대로다.
        'skipped' => '오늘은 도전을 쉬어요. 2주 도전 채소는 그대로예요',
        _ => '오늘은 도전 없이 추천해요',
      };
}

class _PlanSummary extends StatelessWidget {
  const _PlanSummary({required this.plan});
  final DinnerPlanDetail plan;
  @override
  Widget build(BuildContext context) {
    final m = AppScope.of(context);
    return Tap(
      label: '오늘 저녁 계획 보기',
      onTap: () => Navigator.of(context)
          .push(MaterialPageRoute(builder: (_) => AppScope(model: AppScope.read(context), child: PlanScreen(plan: plan)))),
      child: CardBox(
        child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
          Row(children: [
          Plate(paletteFor(plan.menuName), size: 64),
          const SizedBox(width: 14),
          Expanded(
            child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
              // 휴대전화 너비(412)에서 문구와 출처 배지가 한 줄을 넘으면 배지를 다음 줄로 보낸다(승인 화면과 같은 배치)
              Wrap(spacing: 6, runSpacing: 2, crossAxisAlignment: WrapCrossAlignment.center, children: [
                Text('오늘 저녁으로 정했어요', style: T.c13m),
                SourceBadge(m.backend.isMock ? SourceKind.mock : SourceKind.live),
              ]),
              Text(plan.menuName, style: T.t22),
            ]),
          ),
          const Ic('chev', size: 18, color: C.disabled),
          ]),
          if (_hasTip(plan.childTip)) ...[
            const SizedBox(height: 12),
            Text('아이 몫 · ${plan.childTip}', style: T.c12m),
          ],
        ]),
      ),
    );
  }
}

/// HTML .qm — 장보기 · 오븐 예열 · 급식표
class _QuickMenu extends StatelessWidget {
  const _QuickMenu({required this.plan});
  final DinnerPlanDetail? plan;
  @override
  Widget build(BuildContext context) {
    final items = [
      ('cart', '장보기', const Color(0xFFE7F4EC), C.good),
      ('oven', '오븐 예열', const Color(0xFFFDECEC), C.redDeep),
      ('menu', '급식표', C.blueBg, C.blue),
    ];
    return Container(
      padding: const EdgeInsets.symmetric(vertical: 16, horizontal: 8),
      decoration: BoxDecoration(color: Colors.white, borderRadius: BorderRadius.circular(16)),
      child: Row(children: [
        for (final it in items)
          Expanded(
            child: Tap(
              label: it.$2,
              onTap: () => _tap(context, it.$2),
              child: Column(children: [
                Container(
                  width: 48,
                  height: 48,
                  decoration: BoxDecoration(color: it.$3, shape: BoxShape.circle),
                  child: Center(child: Ic(it.$1, color: it.$4)),
                ),
                const SizedBox(height: 8),
                Text(it.$2, style: T.s(13, 19.5)),
              ]),
            ),
          ),
      ]),
    );
  }

  void _tap(BuildContext context, String what) {
    switch (what) {
      case '장보기':
        // 장보기 외부 연결(#112)은 준비 중이라 안내 화면으로 옮긴다. 사야 할 재료는 승인한 계획 화면에서 본다.
        Navigator.of(context).push(MaterialPageRoute<void>(builder: (_) => const _ShoppingComingSoon()));
      case '오븐 예열':
        final m = AppScope.read(context);
        final p = plan;
        if (m.isDemo) {
          showToast('시연 모드에서는 오븐에 요청하지 않아요. 로그인하면 쓸 수 있어요');
        } else if (p == null) {
          showToast('오늘 저녁을 정하면 예열할 수 있어요');
        } else if (!p.ovenPreheatSupported) {
          showToast('오늘 메뉴는 오븐을 쓰지 않아요');
        } else if (!m.session.isParent) {
          showToast('오븐 예열은 부모만 요청할 수 있어요');
        } else {
          // 오븐은 계획 화면의 예열 카드에서 한 번 더 눌러야 켜진다
          Navigator.of(context).push(MaterialPageRoute(builder: (_) => AppScope(model: m, child: PlanScreen(plan: p))));
        }
      default:
        Navigator.of(context)
            .push(MaterialPageRoute(builder: (_) => AppScope(model: AppScope.read(context), child: const LunchScreen())));
    }
  }
}

/// 홈 '장보기' 버튼으로 여는 준비 중 안내 화면(#112).
class _ShoppingComingSoon extends StatelessWidget {
  const _ShoppingComingSoon();
  @override
  Widget build(BuildContext context) => const Scaffold(
        backgroundColor: C.bg,
        body: SafeArea(
          child: Column(children: [
            SubTop('장보기'),
            Padding(
              padding: EdgeInsets.fromLTRB(20, 8, 20, 24),
              child: NoticeCard(title: '장보기는 준비 중이에요'),
            ),
          ]),
        ),
      );
}

/// HTML .chal2 — 아이별 한 입 도장(가구 공통 채소, 아이별 기록)
class _ChallengeCards extends StatelessWidget {
  const _ChallengeCards();
  @override
  Widget build(BuildContext context) {
    final m = AppScope.of(context);
    final c = m.challenge;
    final kids = m.kids;
    if (kids.isEmpty) {
      return const NoticeCard(title: '아이를 등록하면 한 입 도전을 시작할 수 있어요');
    }
    // 실연동 도장 수는 식후 기록(그래프 B)으로 서버에 저장된 맛봄만 센다(#114). 기기 안 기록은 시연 전용.
    final views = c.live ? m.mealViews : null;
    if (views == null) return _cards(m, c, kids, c.tastedCount);
    return ListenableBuilder(
      listenable: views,
      builder: (context, _) => _cards(
        m,
        c,
        kids,
        (id) => views.challengeTastedCount(id, vegetable: c.serverNameOf(c.vegId!), start: c.startDate),
      ),
    );
  }

  /// [countOf]가 null이면 아직 서버 기록을 받지 못한 것이라 숫자를 단정하지 않는다.
  Widget _cards(AppModel m, ChallengeStore c, List<KidView> kids, int? Function(String kidId) countOf) {
    return LayoutBuilder(builder: (context, box) {
      final w = (box.maxWidth - 12) / 2;
      return Wrap(spacing: 12, runSpacing: 12, children: [
        for (final k in kids)
          SizedBox(
            width: w,
            child: Tap(
              label: '${k.name} 도전 달력',
              onTap: () {
                c.selectKid(k.id);
                m.setTab(2);
              },
              child: CardBox(
                padding: const EdgeInsets.all(16),
                child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                  Row(children: [
                    Avatar(k.avatar, size: 24),
                    const SizedBox(width: 6),
                    Text(k.name, style: T.s(13, 18, w: FontWeight.w700, c: C.mute)),
                  ]),
                  const SizedBox(height: 8),
                  Row(children: [
                    Container(
                      width: 36,
                      height: 36,
                      decoration: BoxDecoration(
                          color: c.vegId == null ? C.blueBg : C.goodBg, borderRadius: BorderRadius.circular(10)),
                      child: Center(
                          child: c.vegId == null
                              ? const Ic('plus', size: 20, color: C.blue)
                              : Text(vegFor(c.vegId!).emoji, style: const TextStyle(fontSize: 20))),
                    ),
                    const SizedBox(width: 8),
                    Expanded(
                        child: Text(c.vegId == null ? '채소 고르기' : vegFor(c.vegId!).name,
                            maxLines: 1, overflow: TextOverflow.ellipsis, style: T.s(c.vegId == null ? 15 : 17, 24, w: FontWeight.w700))),
                  ]),
                  const SizedBox(height: 8),
                  if (c.vegId == null)
                    Text('아직 시작 전이에요', style: T.c12m)
                  else ...[
                    for (final n in [countOf(k.id)]) ...[
                      Text.rich(TextSpan(children: [
                        TextSpan(text: '한 입 도장 ', style: T.c12m),
                        TextSpan(text: n == null ? '–' : '$n', style: T.s(17, 22, w: FontWeight.w700, c: C.good)),
                        TextSpan(text: ' / ${ChallengeStore.goal}칸', style: T.c12m),
                      ])),
                      const SizedBox(height: 6),
                      StampRow(filled: n ?? 0),
                    ],
                  ],
                ]),
              ),
            ),
          ),
      ]);
    });
  }
}

/// 한 입 도장판(#199-4 제안): 맛본 날만 도장, 못 먹은 날은 표시하지 않는다.
class StampRow extends StatelessWidget {
  const StampRow({super.key, required this.filled, this.size = 14});
  final int filled;
  final double size;
  @override
  Widget build(BuildContext context) => Wrap(spacing: 3, runSpacing: 3, children: [
        for (var i = 0; i < ChallengeStore.goal; i++)
          Container(
            width: size,
            height: size,
            decoration: BoxDecoration(
              shape: BoxShape.circle,
              color: i < filled ? C.good : C.subtle,
              border: Border.all(color: i < filled ? C.good : C.border),
            ),
            child: i < filled ? Ic('check', size: size - 4, color: Colors.white, stroke: 2.6) : null,
          ),
      ]);
}

/// 시연 '처음 설정' 미리 보기(실제 저장 없음)
class DemoOnboardingPreview extends StatelessWidget {
  const DemoOnboardingPreview({super.key});
  @override
  Widget build(BuildContext context) => const OnboardingPreviewHost();
}
