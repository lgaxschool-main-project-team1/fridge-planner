import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_localizations/flutter_localizations.dart';

import '../core/api.dart';
import '../core/art.dart';
import '../core/theme.dart';
import '../core/widgets.dart';
import '../features/analysis/analysis_screen.dart';
import '../features/challenge/challenge_screen.dart';
import '../features/family/family_screen.dart';
import '../features/family/onboarding_screen.dart';
import '../features/fridge/fridge_screen.dart';
import '../features/jobs/job_runner.dart' show DinnerFlow;
import '../features/today/meal_nudge.dart';
import '../features/today/today_screen.dart';
import '../features/family/onboarding_steps.dart' show SpeechBubble;
import 'app_model.dart';
import 'coach_challenge_picker.dart';
import 'kakao_login.dart';
import 'launch.dart';
import 'session.dart';

/// 카카오 로그인 버튼(카카오 디자인 가이드: #FEE500 배경, 검정 말풍선 심볼, 검정 85% 글자, 12 모서리)
class KakaoLoginButton extends StatelessWidget {
  const KakaoLoginButton({super.key, required this.onTap, this.busy = false});
  final VoidCallback? onTap;
  final bool busy;

  @override
  Widget build(BuildContext context) {
    final enabled = onTap != null && !busy;
    return Semantics(
      button: true,
      enabled: enabled,
      label: '카카오로 시작하기',
      child: GestureDetector(
        onTap: enabled ? onTap : null,
        child: Opacity(
          opacity: onTap == null ? .45 : 1,
          child: Container(
            height: 56,
            decoration: BoxDecoration(color: const Color(0xFFFEE500), borderRadius: BorderRadius.circular(12)),
            child: busy
                ? const Center(child: SizedBox(width: 22, height: 22, child: CircularProgressIndicator(strokeWidth: 2.4, color: Color(0xD9000000))))
                : Row(children: [
                    const SizedBox(width: 20),
                    const SvgArt(kakaoSymbol, size: 22, viewBox: '0 0 24 24'),
                    Expanded(
                      // 큰 글자 설정에서도 버튼 높이를 넘지 않게 한 줄로 줄인다
                      child: FittedBox(
                        fit: BoxFit.scaleDown,
                        child: Text('카카오로 시작하기', style: T.s(17, 24, w: FontWeight.w600, c: const Color(0xD9000000))),
                      ),
                    ),
                    const SizedBox(width: 42),
                  ]),
          ),
        ),
      ),
    );
  }
}

class OneEatApp extends StatelessWidget {
  const OneEatApp({super.key, required this.session});
  final Session session;

  @override
  Widget build(BuildContext context) => SessionScope(
        session: session,
        child: Builder(builder: (context) {
          final current = SessionScope.of(context);
          return MaterialApp(
            // Drop protected routes and any dialogs when this session ends.
            key: ValueKey((current.mode, current.householdId)),
            title: '원잇',
            debugShowCheckedModeBanner: false,
            theme: buildTheme(),
            // 고객은 한국어 사용자: 기기 언어와 상관없이 복사·붙여넣기 메뉴, 날짜 선택 등 기본 문구도 한국어로 보인다.
            locale: const Locale('ko', 'KR'),
            supportedLocales: const [Locale('ko', 'KR')],
            localizationsDelegates: GlobalMaterialLocalizations.delegates,
            builder: (context, child) => AnnotatedRegion<SystemUiOverlayStyle>(
              value: SystemUiOverlayStyle.dark.copyWith(statusBarColor: Colors.transparent),
              child: ToastHost(child: child!),
            ),
            home: const RootGate(),
          );
        }),
      );
}

/// 모드·로그인·가구 상태에 따라 첫 화면을 고른다.
class RootGate extends StatefulWidget {
  const RootGate({super.key});
  @override
  State<RootGate> createState() => _RootGateState();
}

class _RootGateState extends State<RootGate> {
  AppModel? _model;
  String? _modelKey;

  @override
  void dispose() {
    _model?.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final s = SessionScope.of(context);
    if (s.mode == AppMode.none) {
      _disposeModel();
      // 첫 화면은 로그인 화면이다. 새 사용자는 로그인·회원가입 뒤 바로 가족 등록(환영해요)으로 간다.
      return const StartScreen();
    }
    if (s.isLive && s.householdId == null && !s.onboarding) {
      return const _LoadingHousehold();
    }
    if (s.isLive && s.onboarding) {
      if (s.householdId == null) {
        _disposeModel();
        return const OnboardingScreen();
      }
      // 아이 등록 단계에서 학교 검색·급식 가져오기(급식 화면과 같은 흐름)를 쓰므로 화면 상태를 미리 만든다.
      // 온보딩이 끝나면 같은 가구의 상태를 그대로 이어 쓴다.
      return AppScope(model: _modelFor(s), child: const OnboardingScreen());
    }
    // 처음 설정을 마치고 앱에 들어가기 전에 앱 접근 권한 안내를 한 번 보여 준다(코치마크 전).
    if (!(s.prefs.getBool(permissionNoticeSeenKey) ?? false)) {
      return PermissionNoticeScreen(prefs: s.prefs, onDone: () => setState(() {}));
    }
    return AppScope(model: _modelFor(s), child: const MainShell());
  }

  AppModel _modelFor(Session s) {
    final key = '${s.mode}:${s.householdId}';
    if (_modelKey != key) {
      _disposeModel();
      _model = AppModel(s);
      _modelKey = key;
    }
    return _model!;
  }

  void _disposeModel() {
    final m = _model;
    _model = null;
    _modelKey = null;
    if (m != null) WidgetsBinding.instance.addPostFrameCallback((_) => m.dispose());
  }
}

class _LoadingHousehold extends StatefulWidget {
  const _LoadingHousehold();
  @override
  State<_LoadingHousehold> createState() => _LoadingHouseholdState();
}

class _LoadingHouseholdState extends State<_LoadingHousehold> {
  ApiException? _err;
  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    setState(() => _err = null);
    try {
      await SessionScope.read(context).loadHousehold();
    } on ApiException catch (e) {
      if (mounted) setState(() => _err = e);
    }
  }

  @override
  // 가족 정보를 불러오는 동안은 원잇 마크 로딩 화면을 보여 준다.
  Widget build(BuildContext context) => _err == null
      ? const OneEatSplash()
      : Scaffold(
        body: SafeArea(
          child: Padding(
            padding: const EdgeInsets.all(20),
            child: Center(
              child: NoticeCard(
                      title: '가족 정보를 불러오지 못했어요',
                      body: _err!.userMessage,
                      action: '다시 시도',
                      onAction: _load,
                      secondary: '로그아웃',
                      onSecondary: () => SessionScope.read(context).signOut()),
            ),
          ),
        ),
      );
}

/// 시작 화면: 카카오 로그인(실연동) 또는 시연 모드
class StartScreen extends StatefulWidget {
  const StartScreen({super.key});
  @override
  State<StartScreen> createState() => _StartScreenState();
}

class _StartScreenState extends State<StartScreen> {
  bool _busy = false;
  /// 처리 중인 요청이 아이디 로그인·가입이면 안내 문구. 카카오 로그인 중에는 null이고 카카오 버튼이 진행을 표시한다.
  String? _idBusyText;
  String? _err;

  Future<void> _login() async {
    setState(() {
      _busy = true;
      _err = null;
    });
    try {
      await SessionScope.read(context).loginWithKakao();
    } on KakaoLoginCancelled {
      // 사용자가 닫았거나 그사이 시연 모드를 골랐음: 안내 없이 그대로 둔다
    } on ApiException catch (e) {
      // 401 KAKAO_LOGIN_REJECTED: 새 challenge로 처음부터(다음 탭에서 새 nonce)
      if (!mounted) return;
      setState(() => _err = e.code == 'KAKAO_LOGIN_REJECTED' ? '로그인을 확인하지 못했어요. 다시 시도해 주세요.' : e.userMessage);
    }
    if (mounted) setState(() => _busy = false);
  }

  Future<void> _passwordAuth({required bool signup}) async {
    final session = SessionScope.read(context);
    final form = GlobalKey<FormState>();
    var username = '';
    var password = '';
    final proceed = await showAppSheet<bool>(
      context,
      builder: (sheetContext) => Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.stretch, children: [
        Flexible(
          child: SingleChildScrollView(
            child: AutofillGroup(
              child: Form(
                key: form,
                child: Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.start, children: [
                  Text(signup ? '회원가입' : '아이디로 로그인', style: T.t22),
                  const SizedBox(height: 6),
                  Text(signup ? '원잇에서 쓸 아이디와 비밀번호를 정해 주세요.' : '가입할 때 정한 아이디와 비밀번호를 입력해 주세요.', style: T.c13m),
                  const SizedBox(height: 16),
                  TextFormField(
                    decoration: _authInput('아이디', helper: signup ? '영문·숫자·밑줄 4~32자' : null),
                    autofillHints: const [AutofillHints.username],
                    autocorrect: false,
                    onChanged: (value) => username = value.trim(),
                    validator: (_) => RegExp(r'^[a-zA-Z0-9_]{4,32}$').hasMatch(username)
                        ? null : '영문·숫자·밑줄 4~32자로 입력해 주세요.',
                  ),
                  const SizedBox(height: 12),
                  TextFormField(
                    decoration: _authInput('비밀번호', helper: signup ? '8~12자' : null),
                    // 가입은 12자까지만 입력된다(로그인은 예전 규칙으로 만든 긴 비밀번호도 받는다)
                    maxLength: signup ? 12 : null,
                    maxLengthEnforcement: MaxLengthEnforcement.enforced,
                    autofillHints: [signup ? AutofillHints.newPassword : AutofillHints.password],
                    obscureText: true,
                    autocorrect: false,
                    onChanged: (value) => password = value,
                    validator: (_) => password.length >= (signup ? 8 : 1) && password.length <= (signup ? 12 : 128)
                        ? null : (signup ? '비밀번호를 8~12자로 입력해 주세요.' : '비밀번호를 확인해 주세요.'),
                  ),
                ]),
              ),
            ),
          ),
        ),
        const SizedBox(height: 16),
        Row(children: [
          Expanded(child: Btn('취소', sec: true, onTap: () => Navigator.pop(sheetContext))),
          const SizedBox(width: 8),
          Expanded(
            flex: 2,
            child: Btn(signup ? '가입하기' : '로그인', onTap: () {
              if (form.currentState!.validate()) Navigator.pop(sheetContext, true);
            }),
          ),
        ]),
      ]),
    );
    if (!mounted || proceed != true) return;
    setState(() {
      _busy = true;
      _idBusyText = signup ? '가입하고 있어요' : '로그인하고 있어요';
      _err = null;
    });
    try {
      await session.loginWithPassword(username, password, signup: signup);
    } on KakaoLoginCancelled {
      // Session changed while the request was running.
    } on ApiException catch (error) {
      if (mounted) {
        setState(() => _err = error.code == 'PASSWORD_LOGIN_REJECTED'
            ? '아이디 또는 비밀번호를 확인해 주세요.' : error.userMessage);
      }
    } finally {
      if (mounted) {
        setState(() {
          _busy = false;
          _idBusyText = null;
        });
      }
    }
  }

  /// 아이디 로그인·회원가입 입력란. 처음 설정의 입력란과 같은 모양이다.
  InputDecoration _authInput(String label, {String? helper}) => InputDecoration(
        labelText: label,
        helperText: helper,
        helperMaxLines: 2,
        errorMaxLines: 3,
        filled: true,
        fillColor: Colors.white,
        border: OutlineInputBorder(borderRadius: BorderRadius.circular(16), borderSide: const BorderSide(color: C.border)),
        enabledBorder: OutlineInputBorder(borderRadius: BorderRadius.circular(16), borderSide: const BorderSide(color: C.border)),
      );

  Widget _idLink(String label, {required bool signup}) => TextButton(
        style: TextButton.styleFrom(
          foregroundColor: C.body,
          disabledForegroundColor: C.disabled,
          minimumSize: const Size(0, 48),
          textStyle: T.s(15, 22.5, w: FontWeight.w600),
        ),
        onPressed: _busy ? null : () => _passwordAuth(signup: signup),
        child: Text(label),
      );

  @override
  Widget build(BuildContext context) {
    final s = SessionScope.of(context);
    return Scaffold(
      body: SafeArea(
        child: LayoutBuilder(builder: (context, constraints) => SingleChildScrollView(
          child: ConstrainedBox(
            constraints: BoxConstraints(minHeight: constraints.maxHeight),
            child: IntrinsicHeight(child: Padding(
              padding: const EdgeInsets.fromLTRB(22, 48, 22, 24),
              child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            Row(children: [
              // 흰 원잇 로고 타일에 옅은 테두리를 둘러 밝은 바탕에서도 모양이 보이게 한다.
              Container(
                width: 44,
                height: 44,
                decoration: BoxDecoration(
                  borderRadius: BorderRadius.circular(12),
                  border: Border.all(color: C.border),
                ),
                clipBehavior: Clip.antiAlias,
                child: Image.asset(oneEatLogoTileAsset, fit: BoxFit.cover, excludeFromSemantics: true),
              ),
              const SizedBox(width: 12),
              Text('원잇', style: T.s(30, 36, w: FontWeight.w800, c: C.red, ls: -0.8)),
            ]),
            const SizedBox(height: 40),
            Text('아이 급식을 참고해\n오늘 저녁을 같이 정해요', style: T.s(28, 38, w: FontWeight.w800, ls: -0.8)),
            if (s.sessionExpired) ...[
              const SizedBox(height: 16),
              const NoticeCard(title: '로그인이 만료됐어요', body: '안전을 위해 다시 로그인해 주세요.', tone: ChipKind.warn),
            ],
            const Spacer(),
            if (_err != null) ...[Text(_err!, style: T.s(15, 22, c: C.redDeep)), const SizedBox(height: 12)],
            KakaoLoginButton(onTap: AppConfig.kakaoReady && !_busy ? _login : null, busy: _busy && _idBusyText == null),
            if (!AppConfig.kakaoReady) ...[
              const SizedBox(height: 8),
              Text('개발 빌드에 카카오 앱 키가 없어 로그인할 수 없어요. (--dart-define=KAKAO_NATIVE_APP_KEY)', style: T.c12m),
            ],
            const SizedBox(height: 12),
            // 로그인 중에는 시연 진입을 막는다(늦게 끝난 로그인이 모드를 바꾸지 않게, Session도 세대 검사)
            Btn('시연 모드로 둘러보기', sec: true, onTap: _busy ? null : s.enterDemo),
            const SizedBox(height: 16),
            Center(
              child: _idBusyText == null
                  ? Wrap(alignment: WrapAlignment.center, crossAxisAlignment: WrapCrossAlignment.center, spacing: 4, children: [
                      _idLink('회원가입', signup: true),
                      Container(width: 1, height: 14, color: C.border),
                      _idLink('아이디로 로그인', signup: false),
                    ])
                  : ConstrainedBox(
                      constraints: const BoxConstraints(minHeight: 48),
                      child: Row(mainAxisSize: MainAxisSize.min, children: [
                        const SizedBox(width: 18, height: 18, child: CircularProgressIndicator(strokeWidth: 2.4, color: C.body)),
                        const SizedBox(width: 10),
                        Flexible(child: Text(_idBusyText!, style: T.c13m)),
                      ]),
                    ),
            ),
              ]),
            )),
          ),
        )),
      ),
    );
  }
}

/// 하단 탭 5개(HTML .tabs): 오늘 저녁 · 냉장고 · 도전 달력 · 식단 분석 · 내 가족
class MainShell extends StatefulWidget {
  const MainShell({super.key});
  @override
  State<MainShell> createState() => _MainShellState();
}

class _MainShellState extends State<MainShell> {
  late final AppLifecycleListener _life;
  final _tabKeys = List.generate(5, (_) => GlobalKey());
  late bool _coach;
  late final String _coachKey;
  late final Listenable _coachWatch;
  late final DinnerFlow _dinner;

  /// 앱을 켠 뒤 식후 기록 팝업을 한 번 확인했는지(오늘·어제 계획을 받은 뒤), 지금 확인 중인지
  bool _nudgeTried = false;
  bool _nudging = false;

  @override
  void initState() {
    super.initState();
    final model = AppScope.read(context);
    // 식후 기록 다시 묻기: 계획을 받으면 한 번, 앱이 다시 앞으로 올 때마다 확인한다(meal_nudge)
    _dinner = model.dinner..addListener(_onDinner);
    WidgetsBinding.instance.addPostFrameCallback((_) => _onDinner());
    // 코치마크 필수 단계: 재고·도전 채소가 바뀌면 끝났는지 다시 본다
    _coachWatch = Listenable.merge([model, model.challenge, ?model.stockList]);
    // 첫 실행: 핵심 기능(하단 탭) 코치마크를 한 번 보여 준다.
    // 봤는지는 가구(계정)마다 기록한다: 같은 기기에서 시연을 봤거나 다른 계정으로 쓴 적이 있어도 새로 가입한 가구에는 나온다.
    final s = SessionScope.read(context);
    _coachKey = coachSeenKey(s.isDemo ? 'demo' : s.householdId ?? 'none');
    _coach = !(s.prefs.getBool(_coachKey) ?? false);
    // 앱이 다시 앞으로 오면 날짜가 바뀌었는지 확인한다
    _life = AppLifecycleListener(onResume: () {
      final m = AppScope.read(context);
      m.ensureToday();
      m.dinner.runner?.refresh(); // 재접속 직후 즉시 조회(#231)
      // 다른 앱에 다녀온 사이 접시 사진 정리·식후 기록이 끝났을 수 있다: 보이는 달력·도장판·균형을 다시 받는다
      m.mealViews?.refresh();
      // 화면이 다시 그려진 뒤에 묻는다(돌아오자마자 창을 띄우면 화면이 멈춰 보일 수 있다)
      Future<void>.delayed(const Duration(milliseconds: 1200), _nudge);
    });
  }

  void _onDinner() {
    if (_nudgeTried || !mounted) return;
    if (_dinner.plan == null && _dinner.yesterdayPlan == null) return;
    _nudgeTried = true;
    _nudge();
  }

  /// 코치마크를 보는 중이거나 다른 화면(요리 화면 등)이 위에 있으면 묻지 않는다
  void _nudge() {
    if (!mounted || _coach || _nudging) return;
    if (!(ModalRoute.of(context)?.isCurrent ?? true)) return;
    _nudging = true;
    maybeShowMealNudge(context, AppScope.read(context)).whenComplete(() => _nudging = false);
  }

  @override
  void dispose() {
    _dinner.removeListener(_onDinner);
    _life.dispose();
    super.dispose();
  }

  static const _tabs = [('오늘 저녁', 'home'), ('냉장고', 'fridge'), ('도전 달력', 'cal'), ('식단 분석', 'meal_chart'), ('내 가족', 'fam')];

  /// 냉장고에 등록한 재료가 하나도 없으면 하단 '냉장고' 탭을 가리키는 검은 말풍선을 띄운다(냉장고 탭·코치마크 중에는 숨김).
  Widget _withFridgeNudge(AppModel m, Widget nav) {
    final list = m.stockList;
    if (list == null) return nav;
    return ListenableBuilder(
      listenable: list,
      builder: (context, _) {
        final show = !_coach && m.tab != 1 && !list.loading && list.error == null && list.items != null && list.present.isEmpty;
        if (!show) return nav;
        return Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.stretch, children: [
          LayoutBuilder(builder: (context, box) {
            // 하단 탭 5칸 중 두 번째(냉장고) 가운데를 꼬리가 가리킨다
            final tipX = 4 + (box.maxWidth - 8) * 0.3;
            return Padding(
              padding: const EdgeInsets.fromLTRB(12, 0, 12, 2),
              child: Align(
                alignment: Alignment.centerLeft,
                child: Tap(
                  label: fridgeNudge,
                  onTap: () => m.setTab(1),
                  child: SpeechBubble(fridgeNudge, tailLeft: tipX - 12 - 7),
                ),
              ),
            );
          }),
          nav,
        ]);
      },
    );
  }

  @override
  Widget build(BuildContext context) {
    final m = AppScope.of(context);
    return PopScope(
      canPop: m.tab == 0,
      onPopInvokedWithResult: (didPop, _) {
        if (!didPop) m.setTab(0); // 안드로이드 뒤로 가기: 다른 탭이면 홈으로
      },
      child: Stack(children: [
        Scaffold(
        backgroundColor: C.bg,
        body: SafeArea(
          bottom: false,
          child: IndexedStack(index: m.tab, children: const [
            TodayScreen(),
            FridgeScreen(),
            ChallengeScreen(),
            AnalysisScreen(),
            FamilyScreen(),
          ]),
        ),
        bottomNavigationBar: _withFridgeNudge(m, Container(
          decoration: const BoxDecoration(color: Colors.white, border: Border(top: BorderSide(color: C.line))),
          padding: EdgeInsets.fromLTRB(4, 8, 4, 8 + MediaQuery.paddingOf(context).bottom),
          child: Row(children: [
            for (var i = 0; i < _tabs.length; i++)
              Expanded(
                key: _tabKeys[i],
                child: Semantics(
                  selected: m.tab == i,
                  button: true,
                  label: _tabs[i].$1,
                  child: GestureDetector(
                    behavior: HitTestBehavior.opaque,
                    onTap: () => m.setTab(i),
                    child: SizedBox(
                      height: 50,
                      child: Column(mainAxisAlignment: MainAxisAlignment.center, children: [
                        Ic(_tabs[i].$2, size: 24, color: m.tab == i ? C.ink : C.disabled, stroke: m.tab == i ? 2 : 1.6),
                        const SizedBox(height: 4),
                        Text(_tabs[i].$1,
                            maxLines: 1,
                            style: T.s(11, 13, w: m.tab == i ? FontWeight.w700 : FontWeight.w500, c: m.tab == i ? C.ink : C.disabled, ls: 0)),
                      ]),
                    ),
                  ),
                ),
              ),
          ]),
        )),
      ),
        if (_coach)
          CoachMarks(
            targets: _tabKeys,
            steps: oneEatCoachSteps,
            prefs: SessionScope.read(context).prefs,
            seenKey: _coachKey,
            // 코치마크가 끝나면 첫 탭(오늘 저녁)으로 돌아온다
            onDone: () {
              m.setTab(0);
              setState(() => _coach = false);
            },
            // 각 탭을 설명할 때 그 탭으로 화면을 옮긴다
            onShow: (step) => m.setTab(step.tab),
            // 도전 채소는 도전 달력 탭의 '도전할 채소 고르기' 버튼을 비춰 직접 누르게 한다
            // 채소를 고르기 전에는 '도전할 채소 고르기', 고른 뒤에는 '○○로 2주 도전 시작하기'를 비춘다
            spot: (step) => oneEatCoachSteps.indexOf(step) != coachChallengeStep
                ? null
                : m.challenge.draft.isEmpty
                    ? (challengePickButtonKey, '아이 도전 채소를 등록하세요!')
                    : (challengeStartButtonKey, '밝게 표시된 버튼을 눌러 등록을 마쳐 주세요!'),
            watch: _coachWatch,
            isDone: (step) => switch (oneEatCoachSteps.indexOf(step)) {
              coachChallengeStep => m.challenge.active,
              _ => true,
            },
            // 도전 채소는 부모(시연 포함)만 고른다. 그 밖에는 설명만 한다(냉장고 재료는 냉장고 탭 말풍선으로 권한다).
            canAct: (step) => switch (oneEatCoachSteps.indexOf(step)) {
              // 고를 수 없으면(알레르기 '모름'·목록 없음·조회 실패) 필수로 막지 않는다(카드에 이유를 보여 준다)
              coachChallengeStep => coachChallengeCanPick(m),
              _ => false,
            },
            onAction: (step) => m.setTab(step.tab),
            // 도전 채소를 고를 수 없으면(부모가 아님·알레르기 모름·목록 없음·조회 실패) 카드에 이유를 보여 준다
            content: (step) => oneEatCoachSteps.indexOf(step) == coachChallengeStep && !coachChallengeCanPick(m) ? CoachChallengePicker(model: m) : null,
          ),
      ]),
    );
  }
}
