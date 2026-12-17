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
const coachMarksSeenKey = 'launch.coachMarksSeen';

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
  const CoachStep(this.tab, this.title, this.body);

  /// 밝게 비출 하단 탭 번호(0 오늘 저녁, 1 냉장고, 2 도전 달력, 3 식단 분석, 4 내 가족)
  final int tab;
  final String title;
  final String body;
}

/// 핵심 기능 코치마크: 원잇의 하루 흐름 5단계를 해당 하단 탭을 비추며 설명한다. 끝내거나 건너뛰면 다시 보이지 않는다.
const oneEatCoachSteps = [
  CoachStep(2, '급식 확인·도전 채소 설정', '급식을 확인하고, 검수된 목록에서 아이의 도전 채소를 골라요. 검수 전 채소는 잠겨 있어요.'),
  CoachStep(0, '오늘 저녁 추천', '아이 급식과 가족 알레르기, 도전 채소를 참고해 저녁 후보를 최대 3개 추천해요.'),
  CoachStep(1, 'Vision AI 재료 확인·부모 승인', '재료 사진은 AI가 확인하고, 흐린 사진은 다시 찍어 달라고 해요. 마지막 확정은 부모님이 해요.'),
  CoachStep(3, '식후 자발적 한 입 확인', '아이가 어떤 채소인지 알고 스스로 맛봤는지 확인해요. 식품군 균형은 기록된 끼니 기준으로 보여 드려요.'),
  CoachStep(2, '도전 달력 기록', '아이가 어떤 채소인지 알고 스스로 맛본 날을 부모님이 확인해 아이별로 기록해요.'),
];

class CoachMarks extends StatefulWidget {
  const CoachMarks({
    super.key,
    required this.targets,
    required this.steps,
    required this.prefs,
    required this.onDone,
  });
  final List<GlobalKey> targets;
  final List<CoachStep> steps;
  final SharedPreferences prefs;
  final VoidCallback onDone;
  @override
  State<CoachMarks> createState() => _CoachMarksState();
}

class _CoachMarksState extends State<CoachMarks> {
  var _index = 0;
  Rect? _hole;

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addPostFrameCallback((_) => _measure());
  }

  void _measure() {
    if (!mounted) return;
    final target = widget.targets[widget.steps[_index].tab].currentContext?.findRenderObject();
    final self = context.findRenderObject();
    if (target is! RenderBox || !target.hasSize || self is! RenderBox) {
      WidgetsBinding.instance.addPostFrameCallback((_) => _measure());
      return;
    }
    final topLeft = self.globalToLocal(target.localToGlobal(Offset.zero));
    setState(() => _hole = (topLeft & target.size).inflate(4));
  }

  Future<void> _finish() async {
    await widget.prefs.setBool(coachMarksSeenKey, true);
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
    WidgetsBinding.instance.addPostFrameCallback((_) => _measure());
  }

  @override
  Widget build(BuildContext context) {
    final step = widget.steps[_index];
    final last = _index == widget.steps.length - 1;
    final hole = _hole;
    return Positioned.fill(
      child: Stack(
        children: [
          // 밝게 비춘 탭 밖을 눌러도 뒤 화면이 반응하지 않게 막는다.
          Positioned.fill(
            child: GestureDetector(
              behavior: HitTestBehavior.opaque,
              onTap: () {},
              child: CustomPaint(painter: _DimPainter(hole)),
            ),
          ),
          if (hole != null)
            Positioned(
              left: 20,
              right: 20,
              bottom: MediaQuery.sizeOf(context).height - hole.top + 12,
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
                      const SizedBox(height: 16),
                      Row(
                        mainAxisAlignment: last ? MainAxisAlignment.end : MainAxisAlignment.spaceBetween,
                        children: [
                          // 작은 화면·큰 글자에서도 버튼 줄이 넘치지 않게 '건너뛰기'를 줄인다.
                          if (!last)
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
                          SizedBox(
                            width: 120,
                            child: Btn(
                              last ? '시작하기' : '다음',
                              onTap: _next,
                              height: 44,
                              fontSize: 15,
                              radius: 12,
                            ),
                          ),
                        ],
                      ),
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
