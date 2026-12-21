// 오늘의 레시피 음성 모드 화면(RECIPE_VOICE_SPEC.md): 요리 전 → 조리 중 → 완료.
// 읽어주기 스위치(ONEEAT_RECIPE_READ_ALOUD)를 켠 빌드에서만 MoreCookScreen이 이 화면을 쓴다.
// 읽기는 RecipeNarration, 듣기는 RecipeVoiceCommands, 명령 해석은 recipe_voice_parser.dart가 맡는다.
import 'dart:async';
import 'dart:math' as math;

import 'package:flutter/foundation.dart';
import 'package:flutter/material.dart';

import '../../core/art.dart';
import '../../core/theme.dart';
import '../../core/widgets.dart';
import '../../data/recipe_guide.dart';
import 'menu_more_data.dart';
import 'recipe_check_card.dart';
import 'recipe_narration.dart';
import 'recipe_voice_audio.dart';
import 'recipe_voice_commands.dart';
import 'recipe_voice_parser.dart';

const _red = Color(0xFFFE463B);
const _ink = Color(0xFF15171A);
const _nowInk = Color(0xFF151515);
const _sub = Color(0xFF5F6670);
const _prepBg = Color(0xFFEDF0F4);
const _soft = Color(0xFFFFF0EE);
const _stripInk = Color(0xFF8F1D15);
const _grey = Color(0xFFF3F5F7);
const _track = Color(0xFFE1E4E8);

enum _Phase { prep, cook, done }

/// 음성 모드를 켤 때(마이크 권한 요청 전) 보여 주는 안내
const micNotice = '요리 중 “다음”이나 “멈춰”를 알아듣는 데 마이크를 써요. 음성은 휴대폰에서 처리하며 저장하거나 보내지 않아요.';
const _serverVoiceNotice = '레시피를 읽어 주는 음성은 외부 서비스(Google)로 만들어요. 조리 문장만 보내고, 아이·가족 정보는 보내지 않아요.';

class RecipeVoiceCook extends StatefulWidget {
  const RecipeVoiceCook({
    super.key,
    required this.store,
    required this.menu,
    required this.narration,
    required this.visible,
    required this.serverVoice,
    this.voice,
    this.menuTabs,
    this.afterCook,
  });

  /// 요리를 마친 뒤 완료 화면 아래에 보일 내용(오늘 저녁 TOP 3에서 승인한 계획: 식후 기록 안내). 없으면 '레시피로 돌아가기'만.
  final WidgetBuilder? afterCook;

  final MenuMoreStore store;
  final MoreMenu menu;
  final RecipeNarration narration;
  final bool serverVoice;

  /// 음성 명령을 쓸 수 없는 빌드·기기면 null(음성 모드는 자동 읽기만 한다)
  final RecipeVoiceCommands? voice;

  /// 이 화면이 맨 위에 있고 앱이 앞에 있을 때 true
  final ValueListenable<bool> visible;

  /// 메뉴가 여러 개일 때 기존 메뉴 선택 탭
  final Widget? menuTabs;

  @override
  State<RecipeVoiceCook> createState() => _RecipeVoiceCookState();
}

class _RecipeVoiceCookState extends State<RecipeVoiceCook> with SingleTickerProviderStateMixin {
  _Phase _phase = _Phase.prep;
  int _step = 0;
  int? _lastRead;
  bool _voiceOn = false;
  String? _note;
  Timer? _noteTimer;
  final _keys = <GlobalKey>[];
  late final _ring = AnimationController(vsync: this, duration: const Duration(milliseconds: 600));

  RecipeNarration get _n => widget.narration;
  RecipeVoiceCommands? get _v => widget.voice;
  RecipeGuide get _recipe => widget.store.recipeGuide(widget.menu);
  List<RecipeGuideStep> get _steps => _recipe.steps;

  /// 서버 메뉴는 서버가 만든 단계 음성(Gemini)을 쓴다. 시연 메뉴는 기기 목소리로 읽는다.
  RecipeStepAudio? get _audio => widget.serverVoice ? widget.store.stepAudio(widget.menu) : null;
  bool get _unconfirmed => widget.store.live && _steps.isNotEmpty && !_recipe.cookingConfirmed;
  bool get _canListen => mounted && _voiceOn && _phase == _Phase.cook && widget.visible.value;

  @override
  void initState() {
    super.initState();
    widget.visible.addListener(_onVisible);
  }

  @override
  void didUpdateWidget(RecipeVoiceCook old) {
    super.didUpdateWidget(old);
    if (old.visible != widget.visible) {
      old.visible.removeListener(_onVisible);
      widget.visible.addListener(_onVisible);
    }
    if (old.menu.id != widget.menu.id) {
      _noteTimer?.cancel();
      _phase = _Phase.prep;
      _step = 0;
      _lastRead = null;
      _note = null;
      _keys.clear();
    }
  }

  @override
  void dispose() {
    widget.visible.removeListener(_onVisible);
    _noteTimer?.cancel();
    _ring.dispose();
    super.dispose();
  }

  /// 화면으로 돌아오면 음성 모드가 켜져 있을 때 다시 듣는다(떠날 때 멈추는 일은 MoreCookScreen이 한다).
  void _onVisible() {
    if (widget.visible.value) unawaited(_listen());
  }

  Future<void> _listen() async {
    final v = _v;
    if (v == null || !_canListen || v.mic == RecipeMic.listening || v.mic == RecipeMic.blocked) return;
    if (!await v.prepare() || !_canListen) return;
    unawaited(v.listen(visible: () => _canListen, onHeard: _onHeard));
  }

  // ───────── 누르기 ─────────

  /// 켤 때 레시피를 읽지 않는다. 마이크 권한은 처음 켤 때 요청한다.
  Future<void> _toggleVoice() async {
    _n.stop();
    _clearNote();
    if (_voiceOn) {
      setState(() => _voiceOn = false);
      _v?.stop();
      return;
    }
    setState(() => _voiceOn = true);
    if (!MediaQuery.disableAnimationsOf(context)) unawaited(_ring.forward(from: 0));
    final v = _v;
    if (v == null) return;
    v.reset();
    // 권한 요청 전에 마이크를 왜 쓰는지 알린다.
    showToast(micNotice);
    if (!await v.prepare()) {
      if (v.message case final text?) showToast(text);
      return;
    }
    await _listen();
  }

  void _start() {
    if (_steps.isEmpty) return;
    setState(() {
      _phase = _Phase.cook;
      _step = 0;
    });
    _scrollToCurrent();
    if (_voiceOn) {
      _read(0);
      unawaited(_listen());
    } else {
      _n.stop();
    }
  }

  /// 단계 이동. 음성 모드가 켜져 있을 때만 바뀐 단계를 읽는다. 마지막 다음은 완료 화면.
  void _go(int next) {
    if (next < 0) return;
    _clearNote();
    if (next >= _steps.length) {
      _n.stop();
      _v?.stop();
      setState(() => _phase = _Phase.done);
      return;
    }
    setState(() => _step = next);
    _scrollToCurrent();
    if (_voiceOn) {
      _read(next);
    } else {
      _n.stop();
    }
  }

  void _backToRecipe() {
    _n.stop();
    _v?.stop();
    _clearNote();
    setState(() {
      _phase = _Phase.prep;
      _step = 0;
    });
  }

  /// 단계를 누르면 읽는다(음성 모드와 상관없이). 읽는 중인 단계를 다시 누르면 멈춘다. 현재 단계는 그대로다.
  void _tapStep(int i) => _n.reading == i ? _n.stop() : _read(i);

  void _read(int i) {
    if (i < 0 || i >= _steps.length) return;
    _lastRead = i;
    _clearNote();
    unawaited(_n.read(i, _steps, audio: _audio));
  }

  void _tell(String note) {
    _setNote(note);
    unawaited(_n.say(note));
  }

  void _setNote(String note) {
    _noteTimer?.cancel();
    setState(() => _note = note);
    _noteTimer = Timer(const Duration(milliseconds: 2400), () {
      if (mounted) setState(() => _note = null);
    });
  }

  void _clearNote() {
    _noteTimer?.cancel();
    if (_note != null) setState(() => _note = null);
  }

  void _scrollToCurrent() {
    WidgetsBinding.instance.addPostFrameCallback((_) {
      final target = _stepKey(_step).currentContext;
      if (target == null || !target.mounted) return;
      unawaited(Scrollable.ensureVisible(target, duration: const Duration(milliseconds: 300), curve: Curves.easeOut));
    });
  }

  GlobalKey _stepKey(int i) {
    while (_keys.length <= i) {
      _keys.add(GlobalKey());
    }
    return _keys[i];
  }

  // ───────── 음성 명령 ─────────

  void _onHeard(String phrase) {
    if (!mounted || _phase != _Phase.cook) return;
    final said = _n.heardWithoutEcho(phrase);
    if (said.isEmpty) return;
    final command = parseRecipeCommand(said);
    if (command != null) _act(command);
  }

  void _act(RecipeCommand command) {
    final now = _step;
    final max = _steps.length;
    final n = command.step ?? 0;
    switch (command.kind) {
      case RecipeCommandKind.stop:
        _n.stop();
        _clearNote();
      case RecipeCommandKind.pick:
        n >= 1 && n <= max ? _read(n - 1) : _tell('$max단계까지 있어요');
      case RecipeCommandKind.goTo:
        n >= 1 && n <= max ? _go(n - 1) : _tell('$max단계까지 있어요');
      case RecipeCommandKind.ahead:
        now + 1 < max ? _read(now + 1) : _tell('마지막 단계예요');
      case RecipeCommandKind.behind:
        now > 0 ? _read(now - 1) : _tell('첫 단계예요');
      case RecipeCommandKind.again:
        _read(_lastRead ?? now);
      case RecipeCommandKind.current:
        _read(now);
      case RecipeCommandKind.next:
        _go(now + 1);
      case RecipeCommandKind.prev:
        now > 0 ? _go(now - 1) : _tell('첫 단계예요');
      case RecipeCommandKind.miss:
        _n.stop();
        _setNote('다시 말해 주세요');
    }
  }

  void _openHelp() {
    _n.stop();
    unawaited(showAppSheet<void>(
      context,
      builder: (ctx) => _HelpSheet(
        steps: _steps.length,
        serverVoice: _audio != null,
        onSay: (command) {
          Navigator.pop(ctx);
          _act(command);
        },
      ),
    ));
  }

  // ───────── 화면 ─────────

  @override
  Widget build(BuildContext context) => PopScope(
        // 조리 중·완료 화면에서 뒤로 가면 레시피(요리 전)로 돌아간다.
        canPop: _phase == _Phase.prep,
        onPopInvokedWithResult: (didPop, _) {
          if (!didPop) _backToRecipe();
        },
        child: ListenableBuilder(
          listenable: Listenable.merge([_n, ?_v]),
          builder: (context, _) => switch (_phase) {
            _Phase.prep => _prepView(),
            _Phase.cook => _cookView(),
            _Phase.done => _doneView(),
          },
        ),
      );

  Widget _prepView() {
    final menu = widget.menu;
    final steps = _steps;
    final ings = [for (final g in menu.ingredients) if (!g.pantry) g.label];
    final pantry = [for (final g in menu.ingredients) if (g.pantry) g.label];
    return Scaffold(
      backgroundColor: _prepBg,
      body: SafeArea(
        child: Column(
          children: [
            const SubTop('오늘의 레시피'),
            ?widget.menuTabs,
            Expanded(
              child: ListView(
                padding: const EdgeInsets.fromLTRB(16, 8, 16, 12),
                children: [
                  // #413: 확인할 재료만 맨 위에(기본 레시피 화면과 같은 카드)
                  if (RecipeCheckCard.needed(menu, widget.store.needsOf(menu))) ...[
                    RecipeCheckCard(menu: menu, needs: widget.store.needsOf(menu)),
                    const SizedBox(height: 12),
                  ],
                  _card(
                    padding: const EdgeInsets.fromLTRB(8, 8, 8, 22),
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.stretch,
                      children: [
                        Container(
                          height: 220,
                          alignment: Alignment.center,
                          decoration: BoxDecoration(color: const Color(0xFFCFE0EA), borderRadius: BorderRadius.circular(22)),
                          child: Plate(paletteFor(menu.name), size: 180),
                        ),
                        const SizedBox(height: 18),
                        Padding(
                          padding: const EdgeInsets.symmetric(horizontal: 14),
                          child: Column(
                            crossAxisAlignment: CrossAxisAlignment.start,
                            children: [
                              Text(menu.name, style: T.s(28, 34, w: FontWeight.w800, c: _ink, ls: -0.8)),
                              const SizedBox(height: 8),
                              if (ings.isEmpty && widget.store.live)
                                Text('재료를 불러오지 못했어요. 메뉴 담기 화면에서 다시 열어 주세요', style: T.s(14, 20, c: C.mute))
                              else
                                _kv('재료', ings.join(', ')),
                              if (pantry.isNotEmpty) ...[const SizedBox(height: 4), _kv('양념', pantry.join(', '))],
                            ],
                          ),
                        ),
                      ],
                    ),
                  ),
                  const SizedBox(height: 12),
                  _card(
                    padding: const EdgeInsets.all(22),
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        if (_unconfirmed) ...[
                          const Pill('조리 확인 전', kind: ChipKind.pend, height: 24, fontSize: 11),
                          const SizedBox(height: 12),
                        ],
                        if (steps.isEmpty)
                          Text('조리 순서는 아직 준비 중이에요', style: T.s(15, 22, c: C.mute))
                        else
                          for (final (i, step) in steps.indexed) _previewRow(i, step, last: i == steps.length - 1),
                      ],
                    ),
                  ),
                  const SizedBox(height: 12),
                  Align(
                    alignment: Alignment.centerLeft,
                    child: SourceBadge(widget.store.live ? SourceKind.live : SourceKind.mock),
                  ),
                ],
              ),
            ),
            Padding(
              padding: const EdgeInsets.fromLTRB(16, 0, 16, 20),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  if (steps.isNotEmpty && _audio != null) ...[
                    Text(_serverVoiceNotice, style: T.s(13, 18, c: _sub)),
                    const SizedBox(height: 10),
                  ],
                  _bubble(),
                  const SizedBox(height: 14),
                  Row(
                    children: [
                      _modeButton(),
                      const SizedBox(width: 10),
                      Expanded(child: _button('요리 시작', onTap: steps.isEmpty ? null : _start)),
                    ],
                  ),
                ],
              ),
            ),
          ],
        ),
      ),
    );
  }

  Widget _card({required Widget child, required EdgeInsets padding}) => Container(
        padding: padding,
        decoration: BoxDecoration(color: Colors.white, borderRadius: BorderRadius.circular(28)),
        child: child,
      );

  Widget _kv(String key, String value) => Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          SizedBox(width: 40, child: Text(key, style: T.s(17, 25, c: _sub))),
          const SizedBox(width: 16),
          Expanded(child: Text(value, style: T.s(17, 25, w: FontWeight.w600, c: _ink))),
        ],
      );

  Widget _stepText(RecipeGuideStep step, TextStyle style, {bool keepWords = false}) {
    String show(String text) => keepWords ? _keepWords(text) : text;
    return Text.rich(TextSpan(
      style: style,
      children: [
        if (step.label case final label?) TextSpan(text: '${show(label)} · ', style: const TextStyle(fontWeight: FontWeight.w700)),
        TextSpan(text: show(step.text)),
      ],
    ));
  }

  /// 한국어가 단어 중간('소/금')에서 줄바꿈되지 않게 글자 사이에 줄바꿈 금지 문자(U+2060)를 넣는다.
  static String _keepWords(String text) =>
      text.split(' ').map((word) => word.runes.map(String.fromCharCode).join('⁠')).join(' ');

  Widget _previewRow(int i, RecipeGuideStep step, {required bool last}) => IntrinsicHeight(
        child: Row(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            SizedBox(
              width: 28,
              child: Column(
                children: [
                  Container(
                    width: 28,
                    height: 28,
                    alignment: Alignment.center,
                    decoration: BoxDecoration(shape: BoxShape.circle, border: Border.all(color: const Color(0xFFAEB4BC), width: 2)),
                    child: Text('${i + 1}', style: T.s(14, 16, w: FontWeight.w700, c: _ink, ls: 0)),
                  ),
                  if (!last) Expanded(child: Container(width: 2, color: const Color(0xFFDADEE3))),
                ],
              ),
            ),
            const SizedBox(width: 12),
            Expanded(
              child: Padding(
                padding: EdgeInsets.only(top: 2, bottom: last ? 0 : 16),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    if (step.title case final title?) Text(title, style: T.s(16, 24, w: FontWeight.w700, c: _ink)),
                    _stepText(step, T.s(16, 24, c: _ink)),
                    for (final cue in step.cues) Text(cue, style: T.s(14, 20, w: FontWeight.w700, c: _ink)),
                    for (final term in step.terms) Text(term, style: T.s(14, 20, c: _sub)),
                  ],
                ),
              ),
            ),
          ],
        ),
      );

  Widget _bubble() {
    final on = _voiceOn;
    final color = on ? _ink : Colors.white;
    return Semantics(
      liveRegion: true,
      child: Stack(
        clipBehavior: Clip.none,
        children: [
          Positioned(
            left: 25,
            bottom: -5,
            child: Transform.rotate(
              angle: 0.785398,
              child: Container(
                width: 14,
                height: 14,
                decoration: BoxDecoration(color: color, borderRadius: BorderRadius.circular(3)),
              ),
            ),
          ),
          Container(
            height: 46,
            padding: EdgeInsets.only(left: on ? 12 : 18, right: 18),
            decoration: BoxDecoration(
              color: color,
              borderRadius: BorderRadius.circular(23),
              boxShadow: const [BoxShadow(color: Color(0x24182739), blurRadius: 26, offset: Offset(0, 10))],
            ),
            child: Row(
              mainAxisSize: MainAxisSize.min,
              children: [
                if (on) ...[
                  Container(
                    width: 24,
                    height: 24,
                    decoration: const BoxDecoration(color: _red, shape: BoxShape.circle),
                    child: const Icon(Icons.check_rounded, size: 16, color: Colors.white),
                  ),
                  const SizedBox(width: 8),
                ],
                Text(
                  on ? '음성 모드 켜짐' : '음성 모드',
                  style: T.s(16, 22, w: FontWeight.w600, c: on ? Colors.white : _ink),
                ),
              ],
            ),
          ),
        ],
      ),
    );
  }

  Widget _modeButton() => Semantics(
        button: true,
        toggled: _voiceOn,
        label: '음성 모드',
        excludeSemantics: true,
        child: GestureDetector(
          onTap: _toggleVoice,
          child: SizedBox(
            width: 64,
            height: 64,
            child: Stack(
              alignment: Alignment.center,
              clipBehavior: Clip.none,
              children: [
                // 켜는 순간 둘레로 원이 한 번 퍼진다.
                AnimatedBuilder(
                  animation: _ring,
                  builder: (context, _) => !_ring.isAnimating
                      ? const SizedBox.shrink()
                      : Transform.scale(
                          scale: 1 + .4 * _ring.value,
                          child: Opacity(
                            opacity: .45 * (1 - _ring.value),
                            child: Container(width: 64, height: 64, decoration: const BoxDecoration(color: _ink, shape: BoxShape.circle)),
                          ),
                        ),
                ),
                AnimatedContainer(
                  duration: const Duration(milliseconds: 250),
                  width: 64,
                  height: 64,
                  decoration: BoxDecoration(
                    color: _voiceOn ? _ink : Colors.white,
                    shape: BoxShape.circle,
                    boxShadow: const [BoxShadow(color: Color(0x29182739), blurRadius: 26, offset: Offset(0, 10))],
                  ),
                  child: Icon(Icons.volume_up_outlined, size: 30, color: _voiceOn ? Colors.white : _ink),
                ),
              ],
            ),
          ),
        ),
      );

  Widget _button(
    String label, {
    VoidCallback? onTap,
    double height = 64,
    double radius = 32,
    Color color = _red,
    Color fg = Colors.white,
    double size = 20,
  }) {
    final enabled = onTap != null;
    return Tap(
      label: label,
      excludeChild: true,
      onTap: onTap,
      child: Container(
        height: height,
        alignment: Alignment.center,
        decoration: BoxDecoration(
          color: enabled || color == _grey ? color : C.offBtn,
          borderRadius: BorderRadius.circular(radius),
        ),
        child: Text(
          label,
          style: T.s(size, size + 6, w: FontWeight.w700, c: enabled ? fg : const Color(0xFF69717B)),
        ),
      ),
    );
  }

  Widget _cookView() {
    final steps = _steps;
    final last = _step == steps.length - 1;
    return Scaffold(
      backgroundColor: Colors.white,
      body: SafeArea(
        child: Column(
          children: [
            SizedBox(
              height: 56,
              child: Padding(
                padding: const EdgeInsets.fromLTRB(8, 0, 24, 0),
                child: Row(
                  children: [
                    IconTap(icon: 'back', label: '레시피로 돌아가기', onTap: _backToRecipe),
                    const SizedBox(width: 4),
                    Expanded(
                      child: Text(
                        widget.menu.name,
                        maxLines: 1,
                        overflow: TextOverflow.ellipsis,
                        style: T.s(18, 26, w: FontWeight.w700, c: _ink),
                      ),
                    ),
                    Text('${_step + 1}/${steps.length}', style: T.s(16, 24, w: FontWeight.w600, c: _sub)),
                  ],
                ),
              ),
            ),
            Expanded(
              child: SingleChildScrollView(
                padding: const EdgeInsets.fromLTRB(24, 12, 24, 8),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    if (_unconfirmed) ...[
                      const Pill('조리 확인 전', kind: ChipKind.pend, height: 24, fontSize: 11),
                      const SizedBox(height: 12),
                    ],
                    for (final (i, step) in steps.indexed) _stepRow(i, step, count: steps.length),
                  ],
                ),
              ),
            ),
            _strip(last),
            Padding(
              padding: const EdgeInsets.fromLTRB(20, 0, 20, 20),
              child: Row(
                children: [
                  Expanded(
                    child: _button(
                      '이전',
                      onTap: _step == 0 ? null : () => _go(_step - 1),
                      height: 60,
                      radius: 18,
                      color: _grey,
                      fg: _ink,
                      size: 19,
                    ),
                  ),
                  const SizedBox(width: 8),
                  Expanded(
                    child: _button(last ? '요리 마치기' : '다음 단계', onTap: () => _go(_step + 1), height: 60, radius: 18, size: 19),
                  ),
                ],
              ),
            ),
          ],
        ),
      ),
    );
  }

  Widget _stepRow(int i, RecipeGuideStep step, {required int count}) {
    final done = i < _step;
    final now = i == _step;
    final reading = _n.reading == i;
    final last = i == count - 1;
    return KeyedSubtree(
      key: _stepKey(i),
      child: IntrinsicHeight(
        child: Row(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            SizedBox(
              width: 44,
              child: Stack(
                children: [
                  // 위 단계에서 내려오는 선과 다음 단계로 이어지는 선. 완료한 구간은 위에서 아래로 빨갛게 채운다.
                  if (i > 0) Positioned(top: 0, height: 22, left: 20, width: 4, child: _line(i - 1 < _step)),
                  if (!last) Positioned(top: 22, bottom: 0, left: 20, width: 4, child: _line(done)),
                  Positioned(top: 0, left: 0, right: 0, height: 44, child: Center(child: _node(i, done: done, now: now))),
                ],
              ),
            ),
            const SizedBox(width: 8),
            Expanded(
              child: Padding(
                padding: EdgeInsets.only(bottom: last ? 0 : 20),
                child: Tap(
                  label: '${i + 1}단계 ${reading ? '읽기 멈추기' : '읽어주기'}: ${step.spokenText}',
                  selected: now,
                  excludeChild: true,
                  onTap: () => _tapStep(i),
                  child: AnimatedContainer(
                    duration: const Duration(milliseconds: 200),
                    constraints: const BoxConstraints(minHeight: 56),
                    padding: now ? const EdgeInsets.fromLTRB(10, 8, 10, 10) : const EdgeInsets.symmetric(horizontal: 10, vertical: 6),
                    decoration: BoxDecoration(
                      color: reading ? _soft : Colors.transparent,
                      borderRadius: BorderRadius.circular(now ? 22 : 18),
                    ),
                    child: Row(
                      crossAxisAlignment: now ? CrossAxisAlignment.start : CrossAxisAlignment.center,
                      children: [
                        Expanded(
                          child: Padding(
                            padding: EdgeInsets.only(top: now ? 3 : 0),
                            child: Column(
                              mainAxisSize: MainAxisSize.min,
                              crossAxisAlignment: CrossAxisAlignment.start,
                              children: [
                                _stepText(
                                  step,
                                  now
                                      ? T.s(27, 37, w: FontWeight.w700, c: _ink, ls: -0.6)
                                      : T.s(16, 22, w: FontWeight.w500, c: done ? _sub : const Color(0xFF2E343B)),
                                  keepWords: true,
                                ),
                                if (now && step.cues.isNotEmpty) ...[
                                  const SizedBox(height: 8),
                                  Text('익힘 기준', style: T.s(13, 19, w: FontWeight.w600, c: _sub)),
                                  for (final cue in step.cues)
                                    Text(cue, style: T.s(16, 24, w: FontWeight.w600, c: _ink)),
                                ],
                              ],
                            ),
                          ),
                        ),
                        const SizedBox(width: 8),
                        _speaker(now: now, reading: reading),
                      ],
                    ),
                  ),
                ),
              ),
            ),
          ],
        ),
      ),
    );
  }

  Widget _line(bool filled) => TweenAnimationBuilder<double>(
        tween: Tween(end: filled ? 1 : 0),
        duration: const Duration(milliseconds: 450),
        curve: Curves.easeOut,
        builder: (context, value, _) => Container(
          color: _track,
          alignment: Alignment.topCenter,
          child: FractionallySizedBox(heightFactor: value, widthFactor: 1, child: const ColoredBox(color: _red)),
        ),
      );

  Widget _node(int i, {required bool done, required bool now}) {
    final size = now ? 44.0 : 32.0;
    final fill = done ? _red : now ? _nowInk : Colors.white;
    return AnimatedContainer(
      duration: const Duration(milliseconds: 300),
      width: size,
      height: size,
      alignment: Alignment.center,
      decoration: BoxDecoration(
        shape: BoxShape.circle,
        color: fill,
        border: Border.all(color: done || now ? fill : const Color(0xFFA2A9B2), width: 2),
        boxShadow: const [BoxShadow(color: Colors.white, spreadRadius: 5)],
      ),
      child: done
          ? const Icon(Icons.check_rounded, size: 18, color: Colors.white)
          : Text(
              '${i + 1}',
              style: T.s(now ? 20 : 15, now ? 24 : 18, w: FontWeight.w700, c: now ? Colors.white : const Color(0xFF3C434B), ls: 0),
            ),
    );
  }

  Widget _speaker({required bool now, required bool reading}) {
    final size = now ? 44.0 : 32.0;
    return AnimatedContainer(
      duration: const Duration(milliseconds: 200),
      width: size,
      height: size,
      decoration: BoxDecoration(color: reading ? _red : const Color(0xFFF1F3F6), shape: BoxShape.circle),
      child: Icon(Icons.volume_up_rounded, size: now ? 25 : 19, color: reading ? Colors.white : const Color(0xFF4C535C)),
    );
  }

  /// 음성 바: 상태 문구와 빠른 명령. 켜짐이면 연한 빨강, 꺼짐이면 회색.
  Widget _strip(bool last) {
    final v = _v;
    final reading = _n.reading;
    final listening = v?.mic == RecipeMic.listening;
    final status = _note ??
        _n.error ??
        (reading != null
            ? '${reading + 1}단계 읽는 중'
            : !_voiceOn
                ? '단계를 누르면 읽어드려요'
                : v == null || v.mic == RecipeMic.blocked
                    ? '마이크가 꺼져 있어요'
                    : '다음 명령을 기다리고 있어요');
    final controls = _voiceOn
        ? [
            ...[
              _chip(last ? '“완료”' : '“다음”', onTap: () => _act(const RecipeCommand(RecipeCommandKind.next))),
              _chip('“다시”', onTap: () => _act(const RecipeCommand(RecipeCommandKind.again))),
              Tap(
                label: '말할 수 있는 명령 모두 보기',
                onTap: _openHelp,
                child: SizedBox(
                  width: 36,
                  height: 44,
                  child: Center(
                    child: Container(
                      width: 32,
                      height: 32,
                      decoration: const BoxDecoration(color: Colors.white, shape: BoxShape.circle),
                      child: const Icon(Icons.more_horiz, size: 18, color: _ink),
                    ),
                  ),
                ),
              ),
            ],
            Tap(
              label: '음성 모드 끄기',
              excludeChild: true,
              onTap: _toggleVoice,
              child: SizedBox(
                width: 38,
                height: 44,
                child: Center(child: Text('끄기', style: T.s(14, 20, w: FontWeight.w500, c: _stripInk))),
              ),
            ),
          ]
        : [
            if (reading != null) _chip('멈추기', onTap: _n.stop) else _chip('음성 모드 켜기', onTap: _toggleVoice),
          ];
    return Container(
      margin: const EdgeInsets.fromLTRB(20, 0, 20, 12),
      constraints: const BoxConstraints(minHeight: 52),
      padding: const EdgeInsets.only(left: 16, right: 6),
      decoration: BoxDecoration(color: _voiceOn ? _soft : _grey, borderRadius: BorderRadius.circular(18)),
      child: Row(
        children: [
          if (_voiceOn || reading != null) ...[
            _Bars(moving: _n.speaking || listening, speaking: _n.speaking),
            const SizedBox(width: 10),
          ],
          Expanded(
            child: Semantics(
              liveRegion: true,
              child: Text(
                status,
                maxLines: 2,
                overflow: TextOverflow.ellipsis,
                style: T.s(15, 20, w: FontWeight.w600, c: _voiceOn ? _stripInk : const Color(0xFF3D444C)),
              ),
            ),
          ),
          ...controls,
        ],
      ),
    );
  }

  /// 보이는 높이 32, 눌리는 높이 44
  Widget _chip(String label, {required VoidCallback onTap}) => Tap(
        label: label,
        excludeChild: true,
        onTap: onTap,
        child: SizedBox(
          height: 44,
          child: Center(
            child: Container(
              height: 32,
              margin: const EdgeInsets.symmetric(horizontal: 2),
              padding: const EdgeInsets.symmetric(horizontal: 10),
              alignment: Alignment.center,
              decoration: BoxDecoration(color: Colors.white, borderRadius: BorderRadius.circular(16)),
              child: Text(label, style: T.s(14, 20, w: FontWeight.w600, c: _voiceOn ? _stripInk : const Color(0xFF3D444C))),
            ),
          ),
        ),
      );

  Widget _doneView() => CookDoneView(menuName: widget.menu.name, afterCook: widget.afterCook, onBack: _backToRecipe);
}

/// 요리 완료 화면: 접시가 살짝 좌우로 흔들리며 "요리 완료! 맛있게 드세요!"를 보여 준다.
/// [afterCook]이 있으면(승인한 오늘 저녁) 그 아래에 식후 기록 안내를 붙인다. 추천 메뉴 더 보기와 오늘 저녁 TOP 3가 같이 쓴다.
class CookDoneView extends StatelessWidget {
  const CookDoneView({super.key, required this.menuName, required this.onBack, this.afterCook});
  final String menuName;
  final VoidCallback onBack;
  final WidgetBuilder? afterCook;

  @override
  Widget build(BuildContext context) {
    final after = afterCook?.call(context);
    return Scaffold(
      backgroundColor: Colors.white,
      body: SafeArea(
        child: Padding(
          padding: const EdgeInsets.fromLTRB(20, 24, 20, 20),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              Expanded(
                child: ListView(
                  children: [
                    const SizedBox(height: 24),
                    Center(child: WobblePlate(child: Plate(paletteFor(menuName), size: after == null ? 220 : 180))),
                    const SizedBox(height: 24),
                    Text('요리 완료!', textAlign: TextAlign.center, style: T.s(34, 41, w: FontWeight.w800, c: _ink, ls: -1)),
                    const SizedBox(height: 8),
                    Text('맛있게 드세요!', textAlign: TextAlign.center, style: T.s(19, 26, w: FontWeight.w700, c: _ink)),
                    if (after != null) ...[const SizedBox(height: 28), after],
                  ],
                ),
              ),
              if (after == null)
                Btn('레시피로 돌아가기', onTap: onBack, height: 62, radius: 31, color: _ink, fontSize: 19)
              else
                TextButton(onPressed: onBack, child: Text('레시피로 돌아가기', style: T.s(15, 22, w: FontWeight.w600, c: C.mute))),
            ],
          ),
        ),
      ),
    );
  }
}

/// 완료한 음식 그림을 살짝 좌우로 흔든다(동작 줄이기 설정이면 멈춘다).
class WobblePlate extends StatefulWidget {
  const WobblePlate({super.key, required this.child});
  final Widget child;
  @override
  State<WobblePlate> createState() => _WobblePlateState();
}

class _WobblePlateState extends State<WobblePlate> with SingleTickerProviderStateMixin {
  late final _c = AnimationController(vsync: this, duration: const Duration(milliseconds: 1400));

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    if (MediaQuery.disableAnimationsOf(context)) {
      _c.stop();
    } else if (!_c.isAnimating) {
      unawaited(_c.repeat());
    }
  }

  @override
  void dispose() {
    _c.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) => AnimatedBuilder(
        animation: _c,
        // 한 번 흔들고(좌→우→가운데) 잠깐 쉬었다가 다시 흔든다. 최대 약 6도.
        builder: (_, child) {
          final t = _c.value;
          final a = t < .5 ? math.sin(t / .5 * 2 * math.pi) * (1 - t) : 0.0;
          return Transform.rotate(angle: a * 0.1, child: child);
        },
        child: widget.child,
      );
}

/// 음성 바 파형. 읽거나 듣는 동안 움직인다(동작 줄이기 설정이면 멈춘다).
class _Bars extends StatefulWidget {
  const _Bars({required this.moving, required this.speaking});
  final bool moving;
  final bool speaking;

  @override
  State<_Bars> createState() => _BarsState();
}

class _BarsState extends State<_Bars> with SingleTickerProviderStateMixin {
  late final _wave = AnimationController(vsync: this, duration: const Duration(milliseconds: 900));

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    _sync();
  }

  @override
  void didUpdateWidget(_Bars old) {
    super.didUpdateWidget(old);
    _sync();
  }

  void _sync() {
    final animate = widget.moving && !MediaQuery.disableAnimationsOf(context);
    if (animate && !_wave.isAnimating) {
      unawaited(_wave.repeat());
    } else if (!animate && _wave.isAnimating) {
      _wave.stop();
      _wave.value = 0;
    }
  }

  @override
  void dispose() {
    _wave.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final color = widget.speaking ? _ink : _red;
    return ExcludeSemantics(
      child: AnimatedBuilder(
        animation: _wave,
        builder: (context, _) => SizedBox(
          height: 20,
          child: Row(
            mainAxisSize: MainAxisSize.min,
            children: [
              for (final (k, speed) in const [1.0, 1.5, 0.8, 1.3].indexed) ...[
                if (k > 0) const SizedBox(width: 3),
                Container(
                  width: 4,
                  height: widget.moving ? 6 + 14 * (0.5 + 0.5 * _waveAt(speed, k)) : 6,
                  decoration: BoxDecoration(color: color, borderRadius: BorderRadius.circular(2)),
                ),
              ],
            ],
          ),
        ),
      ),
    );
  }

  double _waveAt(double speed, int k) {
    final t = (_wave.value * speed + k * .25) % 1;
    return t < .5 ? t * 2 : (1 - t) * 2;
  }
}

/// ⋯를 누르면 올라오는 '말할 수 있는 명령' 목록. 누르면 말한 것과 똑같이 움직인다.
class _HelpSheet extends StatelessWidget {
  const _HelpSheet({required this.steps, required this.serverVoice, required this.onSay});
  final int steps;
  final bool serverVoice;
  final ValueChanged<RecipeCommand> onSay;

  @override
  Widget build(BuildContext context) => SingleChildScrollView(
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            Row(
              children: [
                Expanded(child: Text('이렇게 말해 보세요', style: T.s(22, 30, w: FontWeight.w800, c: _ink, ls: -0.6))),
                IconTap(icon: 'close', label: '닫기', onTap: () => Navigator.pop(context)),
              ],
            ),
            const SizedBox(height: 8),
            if (serverVoice) ...[
              Text(_serverVoiceNotice, style: T.s(13, 18, c: _sub)),
              const SizedBox(height: 8),
            ],
            _row('“다음”', '다음 단계로 넘어가서 읽어요', const RecipeCommand(RecipeCommandKind.next)),
            _row('“이전”', '이전 단계로 돌아가서 읽어요', const RecipeCommand(RecipeCommandKind.prev)),
            _row('“다음 단계 읽어줘”', '넘어가지 않고 미리 들어요', const RecipeCommand(RecipeCommandKind.ahead)),
            _row('“다시 / 다시 읽어줘”', '마지막으로 읽은 단계를 한 번 더 읽어요', const RecipeCommand(RecipeCommandKind.again)),
            _row('“지금 단계 다시 읽어줘”', '지금 단계를 한 번 더 읽어요', const RecipeCommand(RecipeCommandKind.current)),
            Container(
              padding: const EdgeInsets.symmetric(vertical: 12),
              decoration: const BoxDecoration(border: Border(bottom: BorderSide(color: Color(0xFFECEEF1)))),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  Row(
                    children: [
                      for (var n = 1; n <= (steps < 3 ? steps : 3); n++) ...[
                        if (n > 1) const SizedBox(width: 6),
                        Expanded(
                          child: Tap(
                            label: '“$n단계 읽어줘”',
                            excludeChild: true,
                            onTap: () => onSay(RecipeCommand(RecipeCommandKind.pick, n)),
                            child: Container(
                              height: 46,
                              alignment: Alignment.center,
                              decoration: BoxDecoration(color: _grey, borderRadius: BorderRadius.circular(16)),
                              child: Text('“$n단계 읽어줘”', style: T.s(14, 20, w: FontWeight.w700, c: _ink)),
                            ),
                          ),
                        ),
                      ],
                    ],
                  ),
                  const SizedBox(height: 8),
                  Text('원하는 단계만 골라 들어요', style: T.s(15, 21, c: _sub)),
                ],
              ),
            ),
            _row('“그만”', '읽기를 멈춰요', const RecipeCommand(RecipeCommandKind.stop), border: false),
          ],
        ),
      );

  Widget _row(String say, String what, RecipeCommand command, {bool border = true}) => Tap(
        label: '$say $what',
        excludeChild: true,
        onTap: () => onSay(command),
        child: Container(
          constraints: const BoxConstraints(minHeight: 60),
          padding: const EdgeInsets.symmetric(vertical: 8),
          decoration: BoxDecoration(border: border ? const Border(bottom: BorderSide(color: Color(0xFFECEEF1))) : null),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text(say, style: T.s(18, 25, w: FontWeight.w700, c: _ink)),
              Text(what, style: T.s(15, 21, c: _sub)),
            ],
          ),
        ),
      );
}
