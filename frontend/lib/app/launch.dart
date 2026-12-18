// 앱 시작 경험: 로딩 화면(원잇 마크), 첫 설치 때 앱 접근 권한 안내, 첫 실행 때 하단 탭 코치마크.
// 권한 안내는 고지만 한다. 실제 허용 창은 지금처럼 그 기능을 처음 쓸 때 휴대폰이 묻는다(마이크는 #409 안내 뒤).
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:shared_preferences/shared_preferences.dart';

import '../core/theme.dart';
import '../core/widgets.dart';

const oneEatLogoAsset = 'assets/brand/oneeat_logo.png';

/// 빨간 배경 위에 쓰는 로고(바깥 흰 바탕을 투명하게 다듬은 타일)
const oneEatLogoTileAsset = 'assets/brand/oneeat_logo_tile.png';

/// 기기에 한 번만 보여 주는 안내의 저장 키
const permissionNoticeSeenKey = 'launch.permissionNoticeSeen';
/// 예전 코치마크 키(기기 전체에 한 번). 새 코치마크는 [coachSeenKey]로 가구마다 따로 기록한다.
const coachMarksSeenKey = 'launch.coachMarksSeen';

/// 코치마크를 봤는지 가구(계정)마다 기록하는 키. 같은 기기에서 새로 가입하거나 시연을 본 뒤에도
/// 새 가구에는 코치마크가 다시 나온다. 필수 단계가 생긴 새 코치마크라 v2로 구분한다.
String coachSeenKey(String scope) => 'launch.coachMarksSeen.v2.$scope';

/// 로딩 화면 바탕색(안드로이드 시스템 시작 화면과 같은 색)
const oneEatSplashRed = Color(0xFFFF4237);

/// 로딩 화면 문구(발표 문구와 같게)
const oneEatSplashTagline = '가족에겐 입맛에 맞는 저녁,\n아이에겐 새로운 맛 한 입';

/// 빨간 바탕의 로딩 화면: 발표 문구 아래 원잇 마크·이름
class OneEatSplash extends StatelessWidget {
  const OneEatSplash({super.key});
  @override
  Widget build(BuildContext context) => AnnotatedRegion<SystemUiOverlayStyle>(
    // 빨간 배경 위 상태 표시줄 아이콘은 흰색으로 보이게 한다.
    value: SystemUiOverlayStyle.light.copyWith(statusBarColor: Colors.transparent),
    child: Scaffold(
      backgroundColor: oneEatSplashRed,
      body: SafeArea(
        child: Column(
          children: [
            Expanded(
              child: Padding(
                padding: const EdgeInsets.symmetric(horizontal: 24, vertical: 16),
                // 작은 화면·큰 글자 설정에서도 문구와 로고가 넘치지 않게 통째로 줄인다.
                child: Center(
                  child: FittedBox(
                    fit: BoxFit.scaleDown,
                    child: Column(
                  mainAxisSize: MainAxisSize.min,
                  children: [
                    Text(
                      oneEatSplashTagline,
                      textAlign: TextAlign.center,
                      style: T.s(20, 28, w: FontWeight.w600, c: Colors.white, ls: -0.3),
                    ),
                    const SizedBox(height: 20),
                    Row(
                      mainAxisSize: MainAxisSize.min,
                      children: [
                        // 흰 로고 타일이 빨간 바탕에서 떠 보이도록 옅은 그림자를 준다.
                        DecoratedBox(
                          decoration: BoxDecoration(
                            borderRadius: BorderRadius.circular(25),
                            boxShadow: const [
                              BoxShadow(color: Color(0x33000000), blurRadius: 18, offset: Offset(0, 6)),
                            ],
                          ),
                          child: Image.asset(oneEatLogoTileAsset, width: 88, height: 88, excludeFromSemantics: true),
                        ),
                        const SizedBox(width: 20),
                        Text('원잇', style: T.s(64, 72, w: FontWeight.w900, c: Colors.white, ls: -1)),
                      ],
                    ),
                  ],
                ),
                  ),
                ),
              ),
            ),
            const SizedBox(
              width: 26,
              height: 26,
              child: CircularProgressIndicator(strokeWidth: 2.5, color: Colors.white),
            ),
            const SizedBox(height: 56),
          ],
        ),
      ),
    ),
  );
}

/// 앱이 세션을 준비하는 동안 띄우는 로딩 앱(main에서만 쓴다)
class SplashApp extends StatelessWidget {
  const SplashApp({super.key});
  @override
  Widget build(BuildContext context) => const MaterialApp(
    title: '원잇',
    debugShowCheckedModeBanner: false,
    home: OneEatSplash(),
  );
}

/// 첫 설치 때 로그인 전에 한 번 보여 주는 앱 접근 권한 안내
class PermissionNoticeScreen extends StatelessWidget {
  const PermissionNoticeScreen({
    super.key,
    required this.prefs,
    required this.onDone,
  });
  final SharedPreferences prefs;
  final VoidCallback onDone;

  static const _items = [
    (Icons.photo_camera_outlined, '카메라', '냉장고 재료, 접시, 식단표 사진을 찍을 때'),
    (Icons.photo_library_outlined, '사진', '앨범의 사진·영상을 고르거나 접시 달력을 사진 앱에 저장할 때'),
    (Icons.mic_none_rounded, '마이크', '요리 중 \'다음\'·\'멈춰\' 음성 명령을 켤 때만 써요. 음성은 휴대폰 안에서 인식하고 저장하거나 보내지 않아요. 마이크를 허용하지 않거나 음성 인식을 쓸 수 없어도 화면 버튼으로 조리 단계를 넘길 수 있어요.'),
  ];

  Future<void> _confirm() async {
    await prefs.setBool(permissionNoticeSeenKey, true);
    onDone();
  }

  @override
  Widget build(BuildContext context) => Scaffold(
    // 로고 이미지 바탕이 흰색이라 화면도 흰색으로 맞춘다.
    backgroundColor: Colors.white,
    body: SafeArea(
      child: Column(
        children: [
          Expanded(
            child: ListView(
              padding: const EdgeInsets.fromLTRB(20, 32, 20, 24),
              children: [
                Image.asset(
                  oneEatLogoAsset,
                  width: 64,
                  height: 64,
                  alignment: Alignment.centerLeft,
                ),
                const SizedBox(height: 16),
                Text('원잇 이용을 위한\n앱 접근 권한 안내', style: T.t22),
                const SizedBox(height: 8),
                Text('필요한 기능을 쓸 때만 권한을 물어봐요.', style: T.c13m),
                const SizedBox(height: 24),
                Text('필수 권한', style: T.s(15, 22, w: FontWeight.w700)),
                const SizedBox(height: 8),
                Text('없음', style: T.c13m),
                const SizedBox(height: 24),
                Text('선택 권한', style: T.s(15, 22, w: FontWeight.w700)),
                const SizedBox(height: 4),
                for (final (icon, name, use) in _items)
                  Padding(
                    padding: const EdgeInsets.only(top: 12),
                    child: Row(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Container(
                          width: 40,
                          height: 40,
                          decoration: const BoxDecoration(
                            color: C.subtle,
                            shape: BoxShape.circle,
                          ),
                          child: Icon(icon, size: 20, color: C.ink),
                        ),
                        const SizedBox(width: 12),
                        Expanded(
                          child: Column(
                            crossAxisAlignment: CrossAxisAlignment.start,
                            children: [
                              Text(
                                '$name (선택)',
                                style: T.s(15, 22, w: FontWeight.w600),
                              ),
                              Text(use, style: T.c12m),
                            ],
                          ),
                        ),
                      ],
                    ),
                  ),
                const SizedBox(height: 24),
                Text(
                  '선택 권한은 허용하지 않아도 원잇을 쓸 수 있어요. 해당 기능을 처음 쓸 때 다시 물어보고, '
                  '휴대폰 설정에서 원잇의 권한을 바꿀 수 있어요.',
                  style: T.c12m,
                ),
              ],
            ),
          ),
          Padding(
            padding: const EdgeInsets.fromLTRB(20, 8, 20, 20),
            child: Btn('확인', onTap: _confirm),
          ),
        ],
      ),
    ),
  );
}

/// 하단 탭 코치마크 한 단계
class CoachStep {
  const CoachStep(this.tab, this.title, this.body, {this.action, this.hint, this.required = false, this.later});

  /// 밝게 비출 하단 탭 번호(0 오늘 저녁, 1 냉장고, 2 도전 달력, 3 식단 분석, 4 내 가족)
  final int tab;
  final String title;
  final String body;

  /// 꼭 해야 하는 행동의 버튼 이름(예: 냉장고 사진 찍기). 있으면 그 행동을 끝내야 다음으로 넘어간다.
  final String? action;

  /// 행동하는 동안 위쪽 띠에 보여 줄 안내
  final String? hint;

  /// 코치마크 안에서 바로 끝내는 단계(예: 도전 채소 고르기). 끝내기 전에는 다음·건너뛰기가 없다.
  final bool required;

  /// 필수 단계를 미루는 버튼 이름(예: '나중에 고를게요'). 있으면 끝내지 않고도 다음으로 넘어가고,
  /// [laterNote]를 알린다(#463 지훈님 결정: 도전 채소는 첫 안내에서 '나중에'를 허용).
  final String? later;
}

/// 도전 채소를 미뤘을 때 알리는 말
const coachChallengeLaterNote = '도전 채소는 도전 달력 탭에서 언제든 고를 수 있어요';

/// 도전 채소 단계 번호(oneEatCoachSteps)
const coachChallengeStep = 2;

/// 첫 실행 코치마크: 하단 탭 순서(오늘 저녁 → 냉장고 → 도전 달력 → 식단 분석)로 보여 준다. 내 가족 탭은 안내하지 않는다.
/// 도전 달력에서는 도전 채소를 고르는 필수 단계가 먼저 나온다: '도전 채소 고르러 가기'를 누르면 도전 달력 탭에서 직접 고른다.
/// 냉장고 재료 등록은 필수로 막지 않고, 재고가 없으면 냉장고 탭 위 말풍선으로 권한다.
/// 도전 채소는 '나중에 고를게요'로 미룰 수 있다(#463·#477 지훈님 결정). 끝까지 보면 다시 보이지 않는다.
const oneEatCoachSteps = [
  CoachStep(0, '오늘 저녁 추천', '아이 급식과 가족 알레르기, 냉장고 재료, 도전 채소를 참고해 저녁 후보를 최대 3개 추천해요. 마지막 확정은 부모님이 해요.'),
  CoachStep(1, '냉장고 재료 등록', '원잇은 냉장고에 있는 재료를 알아야 저녁을 잘 추천해요. 냉장고 탭 오른쪽 위 \'재고 추가\'에서 재료를 등록해 주세요.'),
  // 도전 채소: 고를 수 있으면 도전 달력 탭의 실제 버튼을 비춰 직접 고르게 하고, '나중에 고를게요'로 미룰 수 있다(#463·#477 지훈님 결정).
  // 고를 수 없으면(목록 없음·알레르기 모름) 카드에 이유를 보이고 넘어간다.
  CoachStep(2, '아이 도전 채소 고르기', '아이가 도전할 채소를 골라 주세요. 2주 동안 저녁 추천에 선택한 채소를 넣어드려요! 지금 정하기 어려우면 나중에 도전 달력에서 골라도 돼요.',
      action: '도전 채소 고르러 가기', hint: '아래 목록에서 채소를 하나 골라 주세요(검색도 돼요)', required: true, later: '나중에 고를게요'),
  CoachStep(2, '도전 달력 기록', '달력은 사진으로 저장하거나 카톡으로 지인과 공유할 수 있어요.'),
  CoachStep(3, '식단 분석', '아이별로 이번 주 식품군 균형을 보여 드려요. 급식과 확인된 저녁, 기록된 끼니 기준이에요.'),
];

class CoachMarks extends StatefulWidget {
  const CoachMarks({
    super.key,
    required this.targets,
    required this.steps,
    required this.prefs,
    required this.onDone,
    this.seenKey = coachMarksSeenKey,
    this.watch,
    this.isDone,
    this.canAct,
    this.onAction,
    this.content,
    this.onShow,
    this.spot,
  });

  /// 필수 단계에서 하단 탭 대신 비출 화면 안 버튼과 그 버튼 안내(예: 도전 달력의 '도전할 채소 고르기').
  /// 비춘 버튼만 눌러지고, 누르면 화면을 가리지 않는 안내 띠로 바뀐다.
  /// 비출 버튼이 바뀌면(채소를 고름 → '도전 시작하기') 다시 그 버튼을 비춘다.
  final (GlobalKey, String)? Function(CoachStep step)? spot;
  final List<GlobalKey> targets;

  /// 단계를 보여 줄 때마다 부른다(그 단계의 탭으로 화면을 옮긴다)
  final void Function(CoachStep step)? onShow;
  final List<CoachStep> steps;
  final SharedPreferences prefs;
  final VoidCallback onDone;

  /// 끝까지 보면 true로 저장할 키(가구마다 [coachSeenKey])
  final String seenKey;

  /// 필수 행동이 끝났는지 다시 볼 신호(재고·도전 채소가 바뀔 때)
  final Listenable? watch;
  final bool Function(CoachStep step)? isDone;

  /// 이 기기·역할에서 필수 행동을 할 수 있는지(시연·구성원은 설명만)
  final bool Function(CoachStep step)? canAct;
  final void Function(CoachStep step)? onAction;

  /// 단계 카드 안에 넣을 내용(예: 도전 채소 고르기). 끝낸 단계에는 넣지 않는다.
  final Widget? Function(CoachStep step)? content;
  @override
  State<CoachMarks> createState() => _CoachMarksState();
}

class _CoachMarksState extends State<CoachMarks> {
  var _index = 0;
  Rect? _hole;

  /// 필수 행동을 하는 중: 화면을 가리지 않고 위쪽 띠만 보여 준다
  var _acting = false;

  /// 지금 화면 안 버튼을 비추고 있는지(그 버튼을 직접 누른다)
  var _spotted = false;

  /// 안내 띠로 바꿀 때 비추던 버튼(그 뒤 비출 버튼이 바뀌면 다시 비춘다)
  GlobalKey? _actingKey;

  /// 비출 버튼이 아직 그려지지 않았을 때(목록을 불러오는 중) 기다린 프레임 수
  var _spotWait = 0;

  /// 단계를 보여 줄 때 이미 끝나 있었는지(탭을 옮기며 다시 불러온 신호로 그 단계를 건너뛰지 않게)
  var _doneAtShow = false;

  void _show() {
    final step = widget.steps[_index];
    _doneAtShow = _done(step);
    _spotWait = 0;
    _actingKey = null;
    widget.onShow?.call(step);
  }

  @override
  void initState() {
    super.initState();
    widget.watch?.addListener(_onWatch);
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (mounted) _show();
      _measure();
    });
  }

  @override
  void dispose() {
    widget.watch?.removeListener(_onWatch);
    super.dispose();
  }

  bool _required(CoachStep s) =>
      (s.required || (s.action != null && widget.onAction != null)) && (widget.canAct?.call(s) ?? true);
  bool _done(CoachStep s) => widget.isDone?.call(s) ?? false;

  void _onWatch() {
    if (!mounted) return;
    final step = widget.steps[_index];
    if ((_acting || step.required) && !_doneAtShow && _done(step)) {
      // 행동을 끝냈다(코치마크 안에서 고른 경우 포함): 다음 안내로
      setState(() => _acting = false);
      _next();
    } else {
      // 비출 버튼이 바뀌었다(채소를 골랐다): 안내 띠를 접고 새 버튼('도전 시작하기')을 비춘다
      final key = widget.spot?.call(step)?.$1;
      setState(() {
        if (_acting && _actingKey != null && key != null && key != _actingKey) _acting = false;
      });
      // 비출 버튼이 늦게 나타날 수 있다(목록을 불러온 뒤): 다시 잰다
      if (!_acting) WidgetsBinding.instance.addPostFrameCallback((_) => _measure());
    }
  }

  /// 필수 단계를 미룬다: 어디서 다시 할 수 있는지 알리고 다음으로
  void _later() {
    showToast(coachChallengeLaterNote);
    _next();
  }

  void _act(CoachStep step) {
    setState(() {
      _acting = true;
      _actingKey = widget.spot?.call(step)?.$1;
    });
    widget.onAction!(step);
  }

  /// 비춘 버튼을 눌렀다: 그 화면에서 이어서 하도록 안내 띠로 바꾼다
  void _spotTapped() {
    final step = widget.steps[_index];
    setState(() {
      _acting = true;
      _actingKey = widget.spot?.call(step)?.$1;
    });
  }

  void _measure() {
    if (!mounted) return;
    final step = widget.steps[_index];
    final self = context.findRenderObject();
    // 필수 단계는 화면 안 버튼이 보이면 그 버튼을, 아니면 하단 탭을 비춘다
    if (self is RenderBox && self.hasSize && _required(step) && !_done(step) && widget.spot?.call(step) != null) {
      final b = widget.spot!.call(step)!.$1.currentContext?.findRenderObject();
      if (b is RenderBox && b.hasSize && b.attached) {
        final r = self.globalToLocal(b.localToGlobal(Offset.zero)) & b.size;
        if (r.top >= 0 && r.bottom <= self.size.height) {
          setState(() {
            _spotted = true;
            _hole = r.inflate(6);
          });
          return;
        }
      }
      // 버튼이 아직 없다(탭을 옮긴 직후·목록을 불러오는 중): 약 3초까지 기다린 뒤에야 하단 탭을 비춘다
      if (_spotWait++ < 180) {
        if (_hole != null && !_spotted) setState(() => _hole = null);
        WidgetsBinding.instance.addPostFrameCallback((_) => _measure());
        return;
      }
    }
    final target = widget.targets[step.tab].currentContext?.findRenderObject();
    if (target is! RenderBox || !target.hasSize || self is! RenderBox) {
      WidgetsBinding.instance.addPostFrameCallback((_) => _measure());
      return;
    }
    final topLeft = self.globalToLocal(target.localToGlobal(Offset.zero));
    setState(() {
      _spotted = false;
      _hole = (topLeft & target.size).inflate(4);
    });
  }

  Future<void> _finish() async {
    await widget.prefs.setBool(widget.seenKey, true);
    widget.onDone();
  }

  void _next() {
    if (_index == widget.steps.length - 1) {
      _finish();
      return;
    }
    setState(() {
      _index++;
      _hole = null;
    });
    _show();
    WidgetsBinding.instance.addPostFrameCallback((_) => _measure());
  }

  /// 비춘 곳(hole)을 뺀 화면 네 조각(위·아래·왼쪽·오른쪽)
  static List<Rect> _around(Rect h, Size s) => [
        Rect.fromLTRB(0, 0, s.width, h.top),
        Rect.fromLTRB(0, h.bottom, s.width, s.height),
        Rect.fromLTRB(0, h.top, h.left, h.bottom),
        Rect.fromLTRB(h.right, h.top, s.width, h.bottom),
      ];

  /// 필수 행동 중 위쪽 안내 띠(뒤 화면을 그대로 쓸 수 있다)
  Widget _actingBar(CoachStep step) => Positioned(
        left: 12,
        right: 12,
        top: MediaQuery.paddingOf(context).top + 8,
        child: Material(
          color: C.ink2,
          borderRadius: BorderRadius.circular(14),
          elevation: 6,
          child: Padding(
            padding: const EdgeInsets.fromLTRB(16, 10, 6, 10),
            child: Row(children: [
              Expanded(
                child: Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.start, children: [
                  Text(step.title, style: T.s(14, 20, w: FontWeight.w700, c: Colors.white)),
                  if (step.hint != null) Text(step.hint!, style: T.s(12.5, 18, c: const Color(0xFFD5D8DE))),
                ]),
              ),
              TextButton(
                onPressed: () {
                  setState(() => _acting = false);
                  WidgetsBinding.instance.addPostFrameCallback((_) => _measure());
                },
                child: Text('안내 보기', style: T.s(13, 18, w: FontWeight.w700, c: Colors.white)),
              ),
            ]),
          ),
        ),
      );

  @override
  Widget build(BuildContext context) {
    final step = widget.steps[_index];
    final last = _index == widget.steps.length - 1;
    final hole = _hole;
    final mustAct = _required(step) && !_done(step);
    final extra = _done(step) ? null : widget.content?.call(step);
    if (_acting) return _actingBar(step);
    // 화면 안 버튼을 비추는 중이면 그 버튼과 안내 문구
    final spotInfo = _spotted && mustAct ? widget.spot?.call(step) : null;
    return Positioned.fill(
      child: Stack(
        children: [
          Positioned.fill(child: IgnorePointer(child: CustomPaint(painter: _DimPainter(hole)))),
          // 밝게 비춘 곳 밖을 눌러도 뒤 화면이 반응하지 않게 막는다.
          // 화면 안 버튼을 비출 때는 그 버튼만 눌러지고, 누르면 안내 띠로 바뀌어 그 화면에서 이어서 고른다.
          if (_spotted && hole != null && mustAct) ...[
            for (final r in _around(hole, MediaQuery.sizeOf(context)))
              Positioned.fromRect(rect: r, child: GestureDetector(behavior: HitTestBehavior.opaque, onTap: () {})),
            Positioned.fromRect(
              rect: hole,
              child: Listener(
                behavior: HitTestBehavior.translucent,
                onPointerUp: (_) {
                  final at = _index;
                  WidgetsBinding.instance.addPostFrameCallback((_) {
                    // 버튼을 눌러 단계가 끝났으면(도전 시작) 이미 다음 안내다: 띠로 바꾸지 않는다
                    if (mounted && _index == at && !_done(widget.steps[at])) _spotTapped();
                  });
                },
              ),
            ),
          ] else
            Positioned.fill(child: GestureDetector(behavior: HitTestBehavior.opaque, onTap: () {})),
          if (hole != null)
            Positioned(
              left: 20,
              right: 20,
              // 비춘 곳이 화면 위쪽이면 카드를 그 아래에 둔다
              top: hole.center.dy < MediaQuery.sizeOf(context).height / 2 ? hole.bottom + 12 : null,
              bottom: hole.center.dy < MediaQuery.sizeOf(context).height / 2 ? null : MediaQuery.sizeOf(context).height - hole.top + 12,
              child: Material(
                color: Colors.white,
                borderRadius: BorderRadius.circular(16),
                child: Padding(
                  padding: const EdgeInsets.fromLTRB(20, 18, 20, 16),
                  child: Column(
                    mainAxisSize: MainAxisSize.min,
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Text(
                        '${_index + 1} / ${widget.steps.length}',
                        style: T.c12m,
                      ),
                      const SizedBox(height: 4),
                      Text(step.title, style: T.t16),
                      const SizedBox(height: 6),
                      Text(step.body, style: T.c13m),
                      if (spotInfo != null) ...[
                        const SizedBox(height: 8),
                        Text(spotInfo.$2, style: T.s(14.5, 20, w: FontWeight.w800, c: const Color(0xFFFF4237))),
                        // 앞 버튼을 누른 뒤 새 버튼을 비출 때(채소를 고른 뒤 '도전 시작하기'): 고른 것을 바꾸러 목록으로 돌아갈 수 있다
                        if (_actingKey != null && _actingKey != spotInfo.$1)
                          Align(
                            alignment: Alignment.centerRight,
                            child: TextButton(onPressed: _spotTapped, child: Text('다른 채소 고르기', style: T.s(14, 20, w: FontWeight.w600, c: C.mute))),
                          ),
                      ],
                      if (extra != null) ...[
                        const SizedBox(height: 12),
                        extra,
                      ],
                      // 코치마크 안에서 끝내는 필수 단계는 끝낼 때까지 버튼을 두지 않는다('나중에'가 있으면 그것만)
                      if (!(mustAct && (step.action == null || _spotted) && step.later == null)) ...[
                      const SizedBox(height: 16),
                      Row(
                        mainAxisAlignment: last || mustAct ? MainAxisAlignment.end : MainAxisAlignment.spaceBetween,
                        children: [
                          if (mustAct && step.later != null)
                            Flexible(
                              child: TextButton(
                                onPressed: _later,
                                child: FittedBox(
                                  fit: BoxFit.scaleDown,
                                  child: Text(step.later!, style: T.s(15, 22, w: FontWeight.w600, c: C.mute)),
                                ),
                              ),
                            ),
                          // 작은 화면·큰 글자에서도 버튼 줄이 넘치지 않게 '건너뛰기'를 줄인다.
                          // 미룰 수 없는 필수 단계가 남아 있으면 건너뛸 수 없다.
                          if (!last && !mustAct && !widget.steps.skip(_index + 1).any((s) => _required(s) && !_done(s) && s.later == null))
                            Flexible(
                              child: TextButton(
                                onPressed: _finish,
                                child: FittedBox(
                                  fit: BoxFit.scaleDown,
                                  child: Text(
                                    '건너뛰기',
                                    style: T.s(15, 22, c: C.mute),
                                  ),
                                ),
                              ),
                            ),
                          if (!(mustAct && (step.action == null || _spotted)))
                          SizedBox(
                            width: mustAct ? 170 : 120,
                            child: Btn(
                              mustAct ? step.action! : last ? '시작하기' : '다음',
                              color: mustAct ? const Color(0xFFFF4237) : null,
                              onTap: mustAct ? () => _act(step) : _next,
                              height: 44,
                              fontSize: 15,
                              radius: 12,
                            ),
                          ),
                        ],
                      ),
                      ],
                    ],
                  ),
                ),
              ),
            ),
        ],
      ),
    );
  }
}

class _DimPainter extends CustomPainter {
  _DimPainter(this.hole);
  final Rect? hole;
  @override
  void paint(Canvas canvas, Size size) {
    final dim = Path()..addRect(Offset.zero & size);
    final path = hole == null
        ? dim
        : Path.combine(
            PathOperation.difference,
            dim,
            Path()..addRRect(
              RRect.fromRectAndRadius(hole!, const Radius.circular(12)),
            ),
          );
    canvas.drawPath(path, Paint()..color = const Color(0xB3000000));
  }

  @override
  bool shouldRepaint(_DimPainter old) => old.hole != hole;
}
