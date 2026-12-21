import 'dart:async';

import 'package:flutter/material.dart';

import 'art.dart';
import 'theme.dart';

/// HTML `.btn` — 56 높이, 16 모서리, 빨간 주요 버튼. [sec]은 흰 보조 버튼, [onTap]이 null이면 비활성(.off).
class Btn extends StatefulWidget {
  const Btn(this.label,
      {super.key, this.onTap, this.sec = false, this.height = 56, this.radius = 16, this.icon, this.busy = false,
      this.color, this.fontSize = 17, this.shadow = false, this.wrapLabel = false});
  final String label;
  final VoidCallback? onTap;
  final bool sec;
  final double height;
  final double radius;
  final String? icon;
  final bool busy;
  final Color? color;
  final double fontSize;
  final bool shadow;
  final bool wrapLabel;

  @override
  State<Btn> createState() => _BtnState();
}

class _BtnState extends State<Btn> {
  bool _down = false;
  @override
  Widget build(BuildContext context) {
    final enabled = widget.onTap != null && !widget.busy;
    final Color bg;
    final Color fg;
    if (!enabled && !widget.busy) {
      bg = C.offBtn;
      fg = C.disabled;
    } else if (widget.sec) {
      bg = _down ? C.subtle : Colors.white;
      fg = C.ink;
    } else {
      bg = widget.color ?? (_down ? C.ctaPressed : C.cta);
      fg = widget.color == C.beige ? C.ink : Colors.white;
    }
    return Semantics(
      button: true,
      enabled: enabled,
      label: widget.label,
      child: GestureDetector(
        onTapDown: enabled ? (_) => setState(() => _down = true) : null,
        onTapCancel: () => setState(() => _down = false),
        onTapUp: (_) => setState(() => _down = false),
        onTap: enabled ? widget.onTap : null,
        child: AnimatedContainer(
          duration: const Duration(milliseconds: 150),
          height: widget.wrapLabel ? null : widget.height,
          constraints: widget.wrapLabel ? BoxConstraints(minHeight: widget.height) : null,
          padding: widget.wrapLabel ? const EdgeInsets.symmetric(horizontal: 12, vertical: 12) : null,
          alignment: Alignment.center,
          decoration: BoxDecoration(
            color: bg,
            borderRadius: BorderRadius.circular(widget.radius),
            border: widget.sec ? Border.all(color: C.border) : null,
            boxShadow: widget.shadow && enabled && !widget.sec
                ? const [BoxShadow(color: Color(0x99FF0D00), blurRadius: 22, offset: Offset(0, 10), spreadRadius: -10)]
                : null,
          ),
          child: widget.busy
              ? SizedBox(
                  width: 22, height: 22, child: CircularProgressIndicator(strokeWidth: 2.4, color: fg))
              : Row(mainAxisSize: MainAxisSize.min, children: [
                  if (widget.icon != null) ...[Ic(widget.icon!, size: 18, color: fg), const SizedBox(width: 6)],
                  Flexible(
                    child: Text(widget.label,
                        textAlign: TextAlign.center,
                        maxLines: widget.wrapLabel ? null : 1,
                        overflow: widget.wrapLabel ? TextOverflow.visible : TextOverflow.ellipsis,
                        style: T.s(widget.fontSize, widget.fontSize * 1.4, w: FontWeight.w600, c: fg)),
                  ),
                ]),
        ),
      ),
    );
  }
}

/// HTML `.card`
class CardBox extends StatelessWidget {
  const CardBox({super.key, required this.child, this.padding = const EdgeInsets.all(20), this.color = Colors.white, this.radius = 16, this.border});
  final Widget child;
  final EdgeInsetsGeometry padding;
  final Color color;
  final double radius;
  final BoxBorder? border;
  @override
  Widget build(BuildContext context) => Container(
        width: double.infinity,
        padding: padding,
        decoration: BoxDecoration(color: color, borderRadius: BorderRadius.circular(radius), border: border),
        child: child,
      );
}

enum ChipKind { plain, good, info, warn, fresh, pend, white }

/// HTML `.chip`
class Pill extends StatelessWidget {
  const Pill(this.text, {super.key, this.kind = ChipKind.plain, this.height = 30, this.fontSize = 13});
  final String text;
  final ChipKind kind;
  final double height;
  final double fontSize;
  @override
  Widget build(BuildContext context) {
    final (bg, fg) = switch (kind) {
      ChipKind.info => (C.infoChipBg, C.infoChipInk),
      ChipKind.warn => (C.warnBg, C.redDeep),
      ChipKind.fresh => (C.goodBg2, C.goodText),
      ChipKind.pend => (C.beige, C.mute),
      ChipKind.white => (Colors.white, C.ink),
      _ => (C.subtle, C.ink),
    };
    return Container(
      constraints: BoxConstraints(minHeight: height),
      padding: EdgeInsets.symmetric(horizontal: height < 28 ? 9 : 12, vertical: (height - fontSize * 1.3).clamp(0, height) / 2),
      decoration: BoxDecoration(color: bg, borderRadius: BorderRadius.circular(999)),
      child: Row(mainAxisSize: MainAxisSize.min, children: [
        if (kind == ChipKind.good) ...[
          Container(width: 7, height: 7, decoration: const BoxDecoration(color: C.good, shape: BoxShape.circle)),
          const SizedBox(width: 6),
        ],
        Flexible(child: Text(text, style: T.s(fontSize, fontSize * 1.3, w: FontWeight.w600, c: fg))),
      ]),
    );
  }
}

/// 실제 호출·Mock·준비 중 구분 배지(원칙: LG 연계·Mock 구분 표시).
enum SourceKind { live, mock, pending, teamMock }

class SourceBadge extends StatelessWidget {
  const SourceBadge(this.kind, {super.key, this.text});
  final SourceKind kind;
  final String? text;
  @override
  Widget build(BuildContext context) {
    final (label, bg, fg) = switch (kind) {
      SourceKind.live => ('서버 연동', C.goodBg, C.good),
      SourceKind.mock => ('시연용 예시', C.orangeBg, C.orange),
      SourceKind.pending => ('연동 준비 중', C.subtle, C.mute),
      SourceKind.teamMock => ('팀 Mock', C.blueBg, C.blue),
    };
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 2),
      decoration: BoxDecoration(color: bg, borderRadius: BorderRadius.circular(6)),
      child: Text(text ?? label, style: T.s(11.5, 16, w: FontWeight.w700, c: fg, ls: 0)),
    );
  }
}

/// HTML `.top` — 뒤로 버튼 + 가운데 제목
class SubTop extends StatelessWidget {
  const SubTop(this.title, {super.key, this.onBack, this.trailing});
  final String title;
  final VoidCallback? onBack;
  final Widget? trailing;
  @override
  Widget build(BuildContext context) => SizedBox(
        height: 56,
        child: Padding(
          padding: const EdgeInsets.symmetric(horizontal: 20),
          child: Row(children: [
            IconTap(icon: 'back', label: '뒤로', onTap: onBack ?? () => Navigator.of(context).maybePop()),
            Expanded(child: Text(title, textAlign: TextAlign.center, style: T.t16)),
            trailing ?? const SizedBox(width: 44),
          ]),
        ),
      );
}

class IconTap extends StatelessWidget {
  const IconTap({super.key, required this.icon, required this.label, this.onTap, this.size = 44, this.iconSize = 24, this.color = C.ink});
  final String icon;
  final String label;
  final VoidCallback? onTap;
  final double size;
  final double iconSize;
  final Color color;
  @override
  Widget build(BuildContext context) => Semantics(
        button: true,
        label: label,
        child: InkResponse(
          onTap: onTap,
          radius: size / 2,
          child: SizedBox(width: size, height: size, child: Center(child: Ic(icon, size: iconSize, color: color))),
        ),
      );
}

/// 탭 가능한 영역(잉크 없이)
class Tap extends StatelessWidget {
  const Tap({super.key, required this.child, this.onTap, this.label, this.selected, this.excludeChild = false});
  final Widget child;
  final VoidCallback? onTap;
  final String? label;
  /// 선택형 항목이면 현재 선택 여부를 화면 읽기 프로그램에 전달한다
  final bool? selected;
  /// 이름(label)과 안의 글자가 같으면 중복해서 읽지 않게 안의 의미 정보를 뺀다
  final bool excludeChild;
  @override
  Widget build(BuildContext context) => Semantics(
        button: onTap != null,
        label: label,
        selected: selected,
        excludeSemantics: excludeChild,
        child: GestureDetector(behavior: HitTestBehavior.opaque, onTap: onTap, child: child),
      );
}

// ───────── 토스트(HTML .toast) ─────────
final ValueNotifier<String?> _toastMsg = ValueNotifier(null);
final ValueNotifier<double> _toastBottom = ValueNotifier(100);
Timer? _toastTimer;

void showToast(String msg, {double bottom = 100}) {
  _toastTimer?.cancel();
  _toastBottom.value = bottom;
  _toastMsg.value = msg;
  _toastTimer = Timer(const Duration(milliseconds: 2600), () => _toastMsg.value = null);
}

class ToastHost extends StatelessWidget {
  const ToastHost({super.key, required this.child});
  final Widget child;
  @override
  Widget build(BuildContext context) => Stack(children: [
        child,
        ValueListenableBuilder<String?>(
          valueListenable: _toastMsg,
          builder: (context, msg, _) => AnimatedPositioned(
            duration: const Duration(milliseconds: 250),
            curve: Curves.easeOut,
            left: 12,
            right: 12,
            bottom: msg == null ? _toastBottom.value - 10 : _toastBottom.value + MediaQuery.paddingOf(context).bottom,
            child: IgnorePointer(
              child: AnimatedOpacity(
                opacity: msg == null ? 0 : 1,
                duration: const Duration(milliseconds: 200),
                child: Semantics(
                  liveRegion: true,
                  child: Material(
                    color: Colors.transparent,
                    child: Container(
                      padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 14),
                      decoration: BoxDecoration(color: C.ink, borderRadius: BorderRadius.circular(16)),
                      child: Text(msg ?? '', style: T.s(15, 22.5, c: Colors.white)),
                    ),
                  ),
                ),
              ),
            ),
          ),
        ),
      ]);
}

/// HTML `.sheet` — 아래에서 올라오는 시트(손잡이, 28 모서리, 좌우 8 여백)
Future<R?> showAppSheet<R>(BuildContext context, {required WidgetBuilder builder, bool dismissible = true}) =>
    showModalBottomSheet<R>(
      context: context,
      isScrollControlled: true,
      isDismissible: dismissible,
      enableDrag: dismissible,
      backgroundColor: Colors.transparent,
      barrierColor: const Color(0x66000000),
      builder: (ctx) => SafeArea(
        child: Padding(
          padding: EdgeInsets.only(left: 8, right: 8, bottom: 8 + MediaQuery.viewInsetsOf(ctx).bottom),
          child: Container(
            constraints: BoxConstraints(maxHeight: MediaQuery.sizeOf(ctx).height * .86),
            decoration: BoxDecoration(color: Colors.white, borderRadius: BorderRadius.circular(28)),
            padding: const EdgeInsets.fromLTRB(24, 12, 24, 24),
            child: Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.stretch, children: [
              Center(
                  child: Container(
                      width: 40, height: 4, decoration: BoxDecoration(color: C.border, borderRadius: BorderRadius.circular(4)))),
              const SizedBox(height: 14),
              Flexible(child: builder(ctx)),
            ]),
          ),
        ),
      ),
    );

/// HTML `.opt` — 시트 안 두 칸 선택 버튼
class OptBtn extends StatelessWidget {
  const OptBtn(this.label, {super.key, this.onTap, this.selected = false});
  final String label;
  final VoidCallback? onTap;
  final bool selected;
  @override
  Widget build(BuildContext context) => Tap(
        onTap: onTap,
        label: label,
        selected: selected,
        excludeChild: true,
        child: Container(
          height: 56,
          alignment: Alignment.center,
          decoration: BoxDecoration(
            color: selected ? C.ink : Colors.white,
            borderRadius: BorderRadius.circular(16),
            border: Border.all(color: selected ? C.ink : C.border),
          ),
          child: Text(label, style: T.s(17, 24, w: FontWeight.w600, c: selected ? Colors.white : (onTap == null ? C.dashed : C.ink))),
        ),
      );
}

/// 로딩·안내 레이어(HTML .load)
class LoadingPanel extends StatelessWidget {
  const LoadingPanel({super.key, required this.title, this.steps = const [], this.done = 0, this.note});
  final String title;
  final List<String> steps;
  final int done;
  final String? note;
  @override
  Widget build(BuildContext context) => Container(
        color: Colors.white,
        padding: const EdgeInsets.all(30),
        alignment: Alignment.center,
        child: Column(mainAxisSize: MainAxisSize.min, children: [
          const SizedBox(
              width: 56, height: 56, child: CircularProgressIndicator(strokeWidth: 4, color: C.ink, backgroundColor: C.line)),
          const SizedBox(height: 20),
          Text(title, style: T.t18, textAlign: TextAlign.center),
          if (note != null) ...[const SizedBox(height: 6), Text(note!, style: T.c13m, textAlign: TextAlign.center)],
          const SizedBox(height: 20),
          ConstrainedBox(
            constraints: const BoxConstraints(maxWidth: 260),
            child: Column(
              children: [
                for (var i = 0; i < steps.length; i++)
                  Padding(
                    padding: const EdgeInsets.only(bottom: 12),
                    child: Row(children: [
                      Container(
                        width: 16,
                        height: 16,
                        decoration: BoxDecoration(
                          shape: BoxShape.circle,
                          color: i < done ? C.ink : null,
                          border: Border.all(color: i < done ? C.ink : const Color(0xFFCBD0D5), width: 2),
                        ),
                      ),
                      const SizedBox(width: 12),
                      Expanded(child: Text(steps[i], style: T.s(17, 25.5, c: i < done ? C.ink : C.disabled))),
                    ]),
                  ),
              ],
            ),
          ),
        ]),
      );
}

/// 오류·빈 상태 안내 카드(재시도 버튼 포함)
class NoticeCard extends StatelessWidget {
  const NoticeCard({super.key, required this.title, this.body, this.action, this.onAction, this.tone = ChipKind.plain, this.secondary, this.onSecondary});
  final String title;
  final String? body;
  final String? action;
  final VoidCallback? onAction;
  final String? secondary;
  final VoidCallback? onSecondary;
  final ChipKind tone;
  @override
  Widget build(BuildContext context) => CardBox(
        color: tone == ChipKind.warn ? C.warnBg : Colors.white,
        child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
            if (tone == ChipKind.warn) ...[const Ic('alert', size: 20, color: C.redDeep), const SizedBox(width: 8)],
            Expanded(child: Text(title, style: T.t16)),
          ]),
          if (body != null) ...[const SizedBox(height: 6), Text(body!, style: T.c13m)],
          if (action != null) ...[const SizedBox(height: 14), Btn(action!, onTap: onAction, height: 48, fontSize: 15, radius: 14)],
          if (secondary != null) ...[const SizedBox(height: 8), Btn(secondary!, sec: true, onTap: onSecondary, height: 48, fontSize: 15, radius: 14)],
        ]),
      );
}

/// HTML `.seg`
class Seg extends StatelessWidget {
  const Seg({super.key, required this.items, required this.index, required this.onChanged, this.height = 40, this.fontSize = 15});
  final List<String> items;
  final int index;
  final ValueChanged<int> onChanged;
  final double height;
  final double fontSize;
  @override
  Widget build(BuildContext context) => Container(
        padding: const EdgeInsets.all(3),
        decoration: BoxDecoration(color: const Color(0xFFE6E8EB), borderRadius: BorderRadius.circular(12)),
        child: Row(children: [
          for (var i = 0; i < items.length; i++)
            Expanded(
              child: Tap(
                onTap: () => onChanged(i),
                label: items[i],
                selected: i == index,
                excludeChild: true,
                child: Container(
                  height: height,
                  alignment: Alignment.center,
                  decoration: BoxDecoration(
                    color: i == index ? Colors.white : Colors.transparent,
                    borderRadius: BorderRadius.circular(10),
                    boxShadow: i == index ? const [BoxShadow(color: Color(0x14000000), blurRadius: 3, offset: Offset(0, 1))] : null,
                  ),
                  child: Text(items[i], style: T.s(fontSize, fontSize * 1.4, w: FontWeight.w600, c: i == index ? C.ink : C.mute)),
                ),
              ),
            ),
        ]),
      );
}

/// HTML `.sg3` — 있어요/없어요/모름 같은 작은 3칸 선택
class Seg3 extends StatelessWidget {
  const Seg3({super.key, required this.items, required this.selected, required this.onTap, required this.label});
  final List<(String id, String text, Color color)> items;
  final String? selected;
  final ValueChanged<String> onTap;
  final String label;
  @override
  Widget build(BuildContext context) => Semantics(
        label: label,
        child: Container(
          padding: const EdgeInsets.all(3),
          decoration: BoxDecoration(color: C.subtle, borderRadius: BorderRadius.circular(10)),
          child: Row(mainAxisSize: MainAxisSize.min, children: [
            for (final it in items)
              Tap(
                onTap: () => onTap(it.$1),
                label: it.$2,
                selected: selected == it.$1,
                excludeChild: true,
                child: Container(
                  height: 34,
                  padding: const EdgeInsets.symmetric(horizontal: 7),
                  alignment: Alignment.center,
                  decoration: BoxDecoration(
                    color: selected == it.$1 ? Colors.white : Colors.transparent,
                    borderRadius: BorderRadius.circular(8),
                    boxShadow: selected == it.$1 ? const [BoxShadow(color: Color(0x1A000000), blurRadius: 3, offset: Offset(0, 1))] : null,
                  ),
                  child: Text(it.$2,
                      style: T.s(12.5, 17, w: FontWeight.w600, c: selected == it.$1 ? it.$3 : C.disabled)),
                ),
              ),
          ]),
        ),
      );
}

/// 섹션 제목(HTML .sech)
class SectionHead extends StatelessWidget {
  const SectionHead(this.text, {super.key, this.size = 20, this.trailing});
  final String text;
  final double size;
  final Widget? trailing;
  @override
  Widget build(BuildContext context) => Padding(
        padding: const EdgeInsets.fromLTRB(2, 8, 2, 0),
        child: Row(children: [
          Expanded(child: Text(text, style: T.s(size, size * 1.45, w: FontWeight.w700, ls: -0.3))),
          ?trailing,
        ]),
      );
}

/// 진행 막대(HTML .prog / .pg2)
class ProgressBar extends StatelessWidget {
  const ProgressBar({super.key, required this.value, this.color = C.good, this.bg = C.line, this.height = 8});
  final double value;
  final Color color;
  final Color bg;
  final double height;
  @override
  Widget build(BuildContext context) => ClipRRect(
        borderRadius: BorderRadius.circular(height),
        child: SizedBox(
          height: height,
          child: Stack(children: [
            Container(color: bg),
            FractionallySizedBox(
              widthFactor: value.clamp(0, 1).toDouble(),
              child: Container(decoration: BoxDecoration(color: color, borderRadius: BorderRadius.circular(height))),
            ),
          ]),
        ),
      );
}

String josaEulReul(String word) {
  if (word.isEmpty) return '를';
  final c = word.codeUnitAt(word.length - 1);
  if (c < 0xAC00 || c > 0xD7A3) return '를';
  return (c - 0xAC00) % 28 == 0 ? '를' : '을';
}

String josaIGa(String word) {
  if (word.isEmpty) return '가';
  final c = word.codeUnitAt(word.length - 1);
  if (c < 0xAC00 || c > 0xD7A3) return '가';
  return (c - 0xAC00) % 28 == 0 ? '가' : '이';
}

/// '로/으로': 받침이 없거나 ㄹ 받침이면 '로'
String josaRo(String word) {
  if (word.isEmpty) return '로';
  final c = word.codeUnitAt(word.length - 1);
  if (c < 0xAC00 || c > 0xD7A3) return '로';
  final j = (c - 0xAC00) % 28;
  return j == 0 || j == 8 ? '로' : '으로';
}
