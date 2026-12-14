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
import '../features/today/today_screen.dart';
import 'app_model.dart';
import 'kakao_login.dart';
import 'session.dart';

/// 카카오 로그인 버튼(카카오 디자인 가이드: #FEE500 배경, 검정 말풍선 심볼, 검정 85% 글자, 12 모서리)
class KakaoLoginButton extends StatelessWidget {
  const KakaoLoginButton({super.key, required this.onTap, this.busy = false});
  final VoidCallback? onTap;
  final bool busy;
  static const _symbol =
      '<path d="M12 4C7.03 4 3 7.13 3 11c0 2.5 1.68 4.69 4.2 5.93l-.86 3.13c-.08.29.25.52.5.35l3.73-2.47c.47.05.94.08 1.43.08 4.97 0 9-3.13 9-7.02S16.97 4 12 4z" fill="#000"/>';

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
                    const SvgArt(_symbol, size: 22, viewBox: '0 0 24 24'),
                    Expanded(
                      child: Text('카카오로 시작하기',
                          textAlign: TextAlign.center, style: T.s(17, 24, w: FontWeight.w600, c: const Color(0xD9000000))),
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
      return const StartScreen();
    }
    if (s.isLive && s.householdId == null && !s.onboarding) {
      return const _LoadingHousehold();
    }
    if (s.isLive && s.onboarding) {
      _disposeModel();
      return const OnboardingScreen();
    }
    final key = '${s.mode}:${s.householdId}';
    if (_modelKey != key) {
      _disposeModel();
      _model = AppModel(s);
      _modelKey = key;
    }
    return AppScope(model: _model!, child: const MainShell());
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
  Widget build(BuildContext context) => Scaffold(
        body: SafeArea(
          child: Padding(
            padding: const EdgeInsets.all(20),
            child: Center(
              child: _err == null
                  ? const CircularProgressIndicator(color: C.ink)
                  : NoticeCard(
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
    final proceed = await showDialog<bool>(
      context: context,
      builder: (dialogContext) => AlertDialog(
        title: Text(signup ? '아이디로 회원가입' : '아이디로 로그인'),
        content: SingleChildScrollView(
          child: AutofillGroup(
            child: Form(
              key: form,
              child: Column(mainAxisSize: MainAxisSize.min, children: [
                TextFormField(
                  decoration: const InputDecoration(labelText: '아이디'),
                  autofillHints: const [AutofillHints.username],
                  autocorrect: false,
                  onChanged: (value) => username = value.trim(),
                  validator: (_) => RegExp(r'^[a-zA-Z0-9_]{4,32}$').hasMatch(username)
                      ? null : '영문·숫자·밑줄 4~32자로 입력해 주세요.',
                ),
                TextFormField(
                  decoration: const InputDecoration(labelText: '비밀번호'),
                  autofillHints: [signup ? AutofillHints.newPassword : AutofillHints.password],
                  obscureText: true,
                  autocorrect: false,
                  onChanged: (value) => password = value,
                  validator: (_) => password.length >= (signup ? 12 : 1) && password.length <= 128
                      ? null : (signup ? '비밀번호를 12~128자로 입력해 주세요.' : '비밀번호를 확인해 주세요.'),
                ),
              ]),
            ),
          ),
        ),
        actions: [
          TextButton(onPressed: () => Navigator.pop(dialogContext), child: const Text('취소')),
          FilledButton(
            onPressed: () {
              if (form.currentState!.validate()) Navigator.pop(dialogContext, true);
            },
            child: Text(signup ? '가입하기' : '로그인'),
          ),
        ],
      ),
    );
    if (!mounted || proceed != true) return;
    setState(() {
      _busy = true;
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
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final s = SessionScope.of(context);
    return Scaffold(
      body: SafeArea(
        child: LayoutBuilder(builder: (context, constraints) => SingleChildScrollView(
          child: ConstrainedBox(
            constraints: BoxConstraints(minHeight: constraints.maxHeight),
            child: IntrinsicHeight(child: Padding(
              padding: const EdgeInsets.fromLTRB(20, 40, 20, 24),
              child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            Row(children: [const Logo(size: 40), const SizedBox(width: 10), Text('원잇', style: T.s(28, 36, w: FontWeight.w800, ls: -0.8))]),
            const SizedBox(height: 28),
            Text('급식과 겹치지 않는\n오늘 저녁, 같이 정해요', style: T.h26),
            const SizedBox(height: 10),
            Text('냉장고 재료와 가족 알레르기를 확인해 저녁 메뉴를 고르고, 아이의 채소 한 입 도전을 함께 기록해요.', style: T.c13m),
            if (s.sessionExpired) ...[
              const SizedBox(height: 16),
              const NoticeCard(title: '로그인이 만료됐어요', body: '안전을 위해 다시 로그인해 주세요.', tone: ChipKind.warn),
            ],
            const Spacer(),
            if (_err != null) ...[Text(_err!, style: T.s(15, 22, c: C.redDeep)), const SizedBox(height: 12)],
            KakaoLoginButton(onTap: AppConfig.kakaoReady && !_busy ? _login : null, busy: _busy),
            if (!AppConfig.kakaoReady) ...[
              const SizedBox(height: 8),
              Text('개발 빌드에 카카오 앱 키가 없어 로그인할 수 없어요. (--dart-define=KAKAO_NATIVE_APP_KEY)', style: T.c12m),
            ],
            const SizedBox(height: 10),
            Wrap(spacing: 8, children: [
              TextButton(onPressed: _busy ? null : () => _passwordAuth(signup: false), child: const Text('아이디로 로그인')),
              TextButton(onPressed: _busy ? null : () => _passwordAuth(signup: true), child: const Text('아이디로 회원가입')),
            ]),
            // 로그인 중에는 시연 진입을 막는다(늦게 끝난 로그인이 모드를 바꾸지 않게, Session도 세대 검사)
            Btn('시연 모드로 둘러보기', sec: true, onTap: _busy ? null : s.enterDemo),
            const SizedBox(height: 8),
            Center(child: Text('시연 모드는 예시 데이터로만 움직이고 서버에 저장하지 않아요', style: T.c12m)),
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

  @override
  void initState() {
    super.initState();
    // 앱이 다시 앞으로 오면 날짜가 바뀌었는지 확인한다
    _life = AppLifecycleListener(onResume: () {
      final m = AppScope.read(context);
      m.ensureToday();
      m.dinner.runner?.refresh(); // 재접속 직후 즉시 조회(#231)
    });
  }

  @override
  void dispose() {
    _life.dispose();
    super.dispose();
  }

  static const _tabs = [('오늘 저녁', 'home'), ('냉장고', 'fridge'), ('도전 달력', 'cal'), ('식단 분석', 'chart'), ('내 가족', 'fam')];

  @override
  Widget build(BuildContext context) {
    final m = AppScope.of(context);
    return PopScope(
      canPop: m.tab == 0,
      onPopInvokedWithResult: (didPop, _) {
        if (!didPop) m.setTab(0); // 안드로이드 뒤로 가기: 다른 탭이면 홈으로
      },
      child: Scaffold(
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
        bottomNavigationBar: Container(
          decoration: const BoxDecoration(color: Colors.white, border: Border(top: BorderSide(color: C.line))),
          padding: EdgeInsets.fromLTRB(4, 8, 4, 8 + MediaQuery.paddingOf(context).bottom),
          child: Row(children: [
            for (var i = 0; i < _tabs.length; i++)
              Expanded(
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
        ),
      ),
    );
  }
}
