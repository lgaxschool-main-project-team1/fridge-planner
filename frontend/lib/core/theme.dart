import 'package:flutter/material.dart';

/// HTML V30의 색 토큰. 이름은 HTML 클래스·용도를 따른다.
abstract final class C {
  static const bg = Color(0xFFFCFAF8); // .ph 배경
  static const card = Color(0xFFFFFFFF);
  static const ink = Color(0xFF111111);
  static const ink2 = Color(0xFF1A1A1A);
  static const body = Color(0xFF444444);
  static const body2 = Color(0xFF4B5058);
  static const mute = Color(0xFF5E636B);
  static const sub = Color(0xFF727780);
  static const disabled = Color(0xFF8F8F8F);
  static const faint = Color(0xFF9EA3AA);
  static const subtle = Color(0xFFF3F5F7);
  static const line = Color(0xFFEEEEEE);
  static const border = Color(0xFFDEE1E5);
  static const dashed = Color(0xFFC4C7CC);
  static const offBtn = Color(0xFFE6E8EB);
  static const beige = Color(0xFFF0ECE4);

  // 주요 버튼: #FF0D00C2 (76% 불투명), 누를 때 #FF0D00
  static const cta = Color(0xC2FF0D00);
  static const ctaPressed = Color(0xFFFF0D00);
  static const red = Color(0xFFEA1917);
  static const redDeep = Color(0xFFC8110F);
  static const redText = Color(0xFFE0281E);
  static const warnBg = Color(0xFFFFF5F8);
  static const danger = Color(0xFFD92D20);

  static const good = Color(0xFF1E875A);
  static const goodBg = Color(0xFFE6F6EE);
  static const goodBg2 = Color(0xFFE7F4EC);
  static const goodText = Color(0xFF1E6B47);

  static const blue = Color(0xFF5063FC);
  static const blueBg = Color(0xFFEEF0FF);
  static const info = Color(0xFF077ABF);
  static const infoChipBg = Color(0xFFDFE4FC);
  static const infoChipInk = Color(0xFF26308C);

  static const teal = Color(0xFF12B5A3);
  static const tealBg = Color(0xFFE3F6F3);
  static const tealInk = Color(0xFF0B7F72);

  static const orange = Color(0xFFC25E00);
  static const orangeBg = Color(0xFFFFF4E6);

  // 홈 히어로(.fz1)
  static const heroBg = Color(0xFFFFE4E0);
  static const heroInk = Color(0xFF3A1212);
  static const heroSub = Color(0xFF6B5352);
  static const heroBtn = Color(0xFFFFF0EE);
  static const heroBtnOff = Color(0xFFF7F2F1);
  static const heroBtnOffInk = Color(0xFFCDBDBB);
  static const heroLine = Color(0xFFF6E4E1);
}

/// 토스 타입 스케일(HTML 주석): 질문형 제목 26/35, 카드 제목 20/29, 본문 17/25.5, 보조 15/22.5, 최소 13/19.5
abstract final class T {
  static const _ls = -0.2;
  static TextStyle s(double size, double lh,
          {FontWeight w = FontWeight.w400, Color c = C.ink, double ls = _ls}) =>
      TextStyle(
          fontSize: size,
          height: lh / size,
          fontWeight: w,
          color: c,
          letterSpacing: ls,
          leadingDistribution: TextLeadingDistribution.even);

  static final h26 = s(26, 35, w: FontWeight.w700, ls: -0.5);
  static final t22 = s(22, 31, w: FontWeight.w700, ls: -0.4);
  static final t18 = s(20, 29, w: FontWeight.w700, ls: -0.3);
  static final t16 = s(17, 25.5, w: FontWeight.w600);
  static final body = s(17, 25.5);
  static final c13 = s(15, 22.5);
  static final c13m = s(15, 22.5, c: C.mute);
  static final c12 = s(13, 19.5);
  static final c12m = s(13, 19.5, c: C.mute);
}

ThemeData buildTheme() {
  final base = ThemeData(
    useMaterial3: true,
    brightness: Brightness.light,
    scaffoldBackgroundColor: C.bg,
    colorScheme: ColorScheme.fromSeed(seedColor: C.red, surface: C.bg),
    splashFactory: NoSplash.splashFactory,
    highlightColor: Colors.transparent,
  );
  return base.copyWith(
    textTheme: base.textTheme.apply(bodyColor: C.ink, displayColor: C.ink),
  );
}
