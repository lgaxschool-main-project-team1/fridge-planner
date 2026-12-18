import 'package:flutter/widgets.dart';
import 'package:flutter_svg/flutter_svg.dart';

/// HTML V30의 인라인 SVG를 그대로 옮긴 그림 모음.
/// 아이콘은 24 viewBox 선 아이콘(stroke 1.6, round)이다.
const Map<String, String> _ic = {
  'home': '<path d="M3 11l9-7 9 7v9a1 1 0 0 1-1 1h-5v-6h-6v6H4a1 1 0 0 1-1-1z"/>',
  'fridge': '<rect x="5" y="2.5" width="14" height="19" rx="3"/><path d="M5 10h14M9 6v2M9 13v3"/>',
  'cal': '<rect x="3.5" y="5" width="17" height="15.5" rx="3"/><path d="M3.5 10h17M8 3v4M16 3v4"/>',
  'chart': '<path d="M4 20h16M7 16v-5M12 16V6M17 16v-8"/>',
  // 식단 분석 탭: 그릇 위로 막대가 올라가는 그림
  'meal_chart': '<path d="M3.5 13h17a8.5 7 0 0 1-17 0z"/><path d="M8 10.5V8.5M12 10.5V6M16 10.5V3.5"/>',
  'fam': '<circle cx="9" cy="8" r="3.2"/><circle cx="17" cy="9.5" r="2.4"/><path d="M3 20c0-3.3 2.7-6 6-6s6 2.7 6 6M15 15.2c.6-.2 1.3-.3 2-.3 2.4 0 4 1.8 4 4.6"/>',
  'bell': '<path d="M6 16V11a6 6 0 0 1 12 0v5l1.5 2h-15zM10 20.5h4"/>',
  'back': '<path d="M15 5l-7 7 7 7"/>',
  'cam': '<path d="M4 8h3l2-3h6l2 3h3v11H4z"/><circle cx="12" cy="13" r="3.5"/>',
  'cart': '<path d="M3 4h2.5l2 11h10.5l2-8H7"/><circle cx="9" cy="19.5" r="1.4"/><circle cx="17" cy="19.5" r="1.4"/>',
  'oven': '<rect x="3.5" y="4" width="17" height="16" rx="3"/><path d="M3.5 9h17"/><rect x="7" y="12" width="10" height="5" rx="1.5"/>',
  'menu': '<rect x="4" y="4" width="16" height="16" rx="3"/><path d="M8 9h8M8 13h8M8 17h5"/>',
  'chev': '<path d="M9 6l6 6-6 6"/>',
  'heart': '<path d="M12 20s-7-4.4-7-10a4 4 0 0 1 7-2.6A4 4 0 0 1 19 10c0 5.6-7 10-7 10z"/>',
  'user': '<circle cx="12" cy="8" r="4"/><path d="M4 21c0-4.4 3.6-8 8-8s8 3.6 8 8"/>',
  'plus': '<path d="M12 5v14M5 12h14"/>',
  'alert': '<circle cx="12" cy="12" r="9"/><path d="M12 7.5v5.5M12 16.5v.01"/>',
  'leaf': '<path d="M5 19c0-9 6-14 15-14 0 9-5 15-14 15"/><path d="M5 19l8-8"/>',
  'basket': '<path d="M3 10h18l-2 10H5z"/><path d="M8 10l3-6M16 10l-3-6"/>',
  'school': '<path d="M3 9l9-5 9 5-9 5z"/><path d="M7 11.5V16c0 1.5 2.2 3 5 3s5-1.5 5-3v-4.5"/>',
  'close': '<path d="M6 6l12 12M18 6L6 18"/>',
  'check': '<path d="M5 12.5l4.5 4.5L19 7.5"/>',
  'down': '<path d="M6 9l6 6 6-6"/>',
  'search': '<circle cx="11" cy="11" r="6.5"/><path d="M16 16l4 4"/>',
  'tofu': '<path d="M4 9l3-3h13v10l-3 3H4z"/><path d="M4 9h13v10M17 9l3-3"/>',
  'fish': '<path d="M3 12c3-5 9-6 13-2l5-3v10l-5-3c-4 4-10 3-13-2z"/><circle cx="8" cy="11" r=".6"/>',
  'egg': '<path d="M12 3c-4 0-6.5 6-6.5 10a6.5 6.5 0 0 0 13 0C18.5 9 16 3 12 3z"/>',
  'broccoli': '<circle cx="8" cy="9" r="3.5"/><circle cx="16" cy="9" r="3.5"/><circle cx="12" cy="6" r="3.5"/><path d="M12 11v10M9 13l3 3 3-3"/>',
  'carrot': '<path d="M15 9L5 20l-1-1L15 8zM14 7c0-2 1-4 3-4M17 10c2 0 4-1 4-3M15 8l2-2"/>',
  'zucchini': '<rect x="2.5" y="9" width="19" height="7" rx="3.5" transform="rotate(-25 12 12.5)"/><path d="M19 6l2-1"/>',
  'onion': '<path d="M12 4c0 3-7 5-7 10a7 7 0 0 0 14 0c0-5-7-7-7-10z"/><path d="M12 4v-1M9 14c0-3 1.5-5 3-6M15 14c0-3-1.5-5-3-6"/>',
  'leek': '<path d="M9 21V11M13 21V11M9 11c0-4-3-6-4-8M13 11c0-4 3-6 5-8"/><rect x="7.5" y="16" width="7" height="5" rx="2"/>',
  'radish': '<path d="M12 9c-4 0-6 3-6 6 0 4 3 6 6 6s6-2 6-6c0-3-2-6-6-6z"/><path d="M12 9V4M12 6l-3-3M12 6l3-3"/>',
  'rice': '<path d="M3 12h18a9 9 0 0 1-18 0z"/><path d="M7 12c0-3 2-5 5-5s5 2 5 5"/>',
  'sauce': '<path d="M10 3h4v4l2 3v11H8V10l2-3z"/><path d="M8 14h8"/>',
  'potato': '<path d="M5 14c-1-5 3-9 8-9s7 4 6 8-4 7-8 7-5-2-6-6z"/><circle cx="10" cy="11" r=".5"/><circle cx="14" cy="14" r=".5"/>',
  'jar': '<rect x="5" y="7" width="14" height="13" rx="3"/><path d="M7 4h10v3H7z"/>',
  'pepper': '<path d="M6 20c8 0 12-6 12-12l-2-2c-2 0-3 1-3 3 0 5-3 9-7 11z"/><path d="M16 6l2-3"/>',
};

String _hex(Color c) =>
    '#${(c.toARGB32() & 0xFFFFFF).toRadixString(16).padLeft(6, '0')}';

class Ic extends StatelessWidget {
  const Ic(this.name, {super.key, this.size = 24, this.color = const Color(0xFF111111), this.stroke = 1.6});
  final String name;
  final double size;
  final Color color;
  final double stroke;

  @override
  Widget build(BuildContext context) {
    final body = _ic[name] ?? _ic['basket']!;
    return SvgPicture.string(
      '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="${_hex(color)}" '
      'stroke-opacity="${(color.a).toStringAsFixed(2)}" stroke-width="$stroke" stroke-linecap="round" '
      'stroke-linejoin="round">$body</svg>',
      width: size,
      height: size,
    );
  }
}

/// HTML `plate(c,s)`: 접시 위 음식 그림. c = [바탕, 주재료, 곁들임, 포인트].
class Plate extends StatelessWidget {
  const Plate(this.colors, {super.key, this.size = 88});
  final List<String> colors;
  final double size;
  @override
  Widget build(BuildContext context) {
    final c = colors;
    return SvgPicture.string(
      '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 120 120"><circle cx="60" cy="64" r="50" fill="#000" opacity=".07"/>'
      '<circle cx="60" cy="60" r="50" fill="#fff"/><circle cx="60" cy="60" r="40" fill="${c[0]}"/>'
      '<ellipse cx="50" cy="56" rx="18" ry="10" fill="${c[1]}" transform="rotate(-20 50 56)"/>'
      '<ellipse cx="70" cy="66" rx="16" ry="9" fill="${c[1]}" transform="rotate(15 70 66)"/>'
      '<circle cx="44" cy="74" r="6" fill="${c[2]}"/><circle cx="74" cy="48" r="5" fill="${c[2]}"/>'
      '<circle cx="62" cy="80" r="4" fill="${c[3]}"/><circle cx="80" cy="56" r="3.5" fill="${c[3]}"/>'
      '<circle cx="40" cy="48" r="3" fill="${c[3]}"/></svg>',
      width: size,
      height: size,
    );
  }
}

/// 메뉴 이름으로 접시 색을 정한다(서버 메뉴에는 그림이 없어서 이름 해시로 고른다).
const List<List<String>> platePalettes = [
  ['#f1d7ae', '#7f93a8', '#f4efe2', '#e98a3a'],
  ['#f6e3b4', '#e8c35a', '#fff7df', '#5aa15a'],
  ['#e9d2a6', '#b5793f', '#fbf6ea', '#5aa15a'],
  ['#f3c9a0', '#f5f0e0', '#fbf6ea', '#7bb661'],
  ['#f1d7ae', '#7f93a8', '#f2e6c9', '#e98a3a'],
];
List<String> paletteFor(String name) =>
    platePalettes[name.codeUnits.fold<int>(0, (a, b) => a + b) % platePalettes.length];

const Map<String, List<String>> _avc = {
  'mom': ['#FDECEC', '#3A2A22', '#F6D3B8', '#EA1917'],
  'dad': ['#E6F0FA', '#22262B', '#EBC3A0', '#077ABF'],
  'kid': ['#FFF4D6', '#5A3A22', '#F8D9BF', '#F2A33A'],
  'kid2': ['#E3F3E6', '#2B2420', '#F3CFB0', '#3E9A57'],
};

/// HTML `avatar(k)`. k: all, mom, dad, kid, kid2. 실제 구성원은 순서대로 그림을 돌려 쓴다.
class Avatar extends StatelessWidget {
  const Avatar(this.kind, {super.key, this.size = 60});
  final String kind;
  final double size;

  static String kindFor({required bool child, required int index}) =>
      child ? (index.isEven ? 'kid' : 'kid2') : (index.isEven ? 'mom' : 'dad');

  @override
  Widget build(BuildContext context) {
    final String svg;
    if (kind == 'all') {
      svg = '<rect width="60" height="60" fill="#E7F4EC"/><circle cx="21" cy="25" r="7" fill="#F6D3B8"/>'
          '<path d="M14 23c0-6 14-7 14 0-3-3-11-3-14 0z" fill="#3A2A22"/><circle cx="39" cy="24" r="7.5" fill="#EBC3A0"/>'
          '<path d="M31.5 22c1-6 14-6 15 0-4-2-11-2-15 0z" fill="#22262B"/><circle cx="30" cy="36" r="5.5" fill="#F8D9BF"/>'
          '<path d="M24.5 35c0-5 11-5 11 0-3-2-8-2-11 0z" fill="#5A3A22"/>'
          '<path d="M8 60c1-12 8-17 13-17s9 3 10 8c1-5 5-9 8-9 6 0 12 6 13 18z" fill="#1E875A" opacity=".55"/>';
    } else {
      final v = _avc[kind] ?? _avc['kid']!;
      final hair = v[1];
      final hairP = switch (kind) {
        'mom' =>
          '<path d="M16 30c-2-14 6-20 14-20s16 6 14 20c-1 8-2 14-2 14l-3-16c-4 2-14 2-18-3l-3 19s-2-6-2-14z" fill="$hair"/>',
        'dad' => '<path d="M18 24c0-9 6-13 12-13s13 4 12 13c-3-4-8-5-12-5s-9 1-12 5z" fill="$hair"/>',
        'kid2' =>
          '<path d="M18 26c0-10 5-14 12-14s12 4 12 14c-2-4-5-6-8-5-2 1-5 2-9 1-3 0-6 1-7 4z" fill="$hair"/>',
        _ =>
          '<path d="M18 27c-1-10 5-15 12-15s13 5 12 15c-2-3-5-5-7-5-1 2-6 3-11 2-3 0-5 1-6 3z" fill="$hair"/>'
              '<circle cx="20" cy="17" r="4" fill="$hair"/><circle cx="40" cy="17" r="4" fill="$hair"/>',
      };
      svg = '<rect width="60" height="60" fill="${v[0]}"/><path d="M10 60c2-11 10-16 20-16s18 5 20 16z" fill="${v[3]}" opacity=".75"/>'
          '<rect x="26" y="36" width="8" height="9" rx="3" fill="${v[2]}"/><circle cx="30" cy="28" r="11" fill="${v[2]}"/>$hairP'
          '<circle cx="26" cy="29" r="1.2" fill="#2b2b2b"/><circle cx="34" cy="29" r="1.2" fill="#2b2b2b"/>'
          '<path d="M27 33.5c1.6 1.3 4.4 1.3 6 0" stroke="#2b2b2b" stroke-width="1.2" fill="none" stroke-linecap="round"/>';
    }
    return ClipOval(
      child: SvgPicture.string('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 60 60">$svg</svg>',
          width: size, height: size),
    );
  }
}

class Logo extends StatelessWidget {
  const Logo({super.key, this.size = 30});
  final double size;
  @override
  Widget build(BuildContext context) => SvgPicture.string(
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32"><rect width="32" height="32" rx="10" fill="#FF0D00" fill-opacity=".76"/>'
        '<path d="M7 15.5h18a9 9 0 0 1-18 0z" fill="#fff"/><path d="M16 13c0-3.2 1.8-5.4 4.6-6-.2 3-2 5.2-4.6 6z" fill="#C8F0D8"/>'
        '<path d="M16 13c0-2.4-1.3-4-3.4-4.5.1 2.3 1.4 3.9 3.4 4.5z" fill="#E6F8EE"/></svg>',
        width: size,
        height: size,
      );
}

/// 식품군 그림(HTML FI). #199-8에 따라 5개 식품군으로 묶었다.
const Map<String, List<String>> foodGroupArt = {
  '곡류': ['#FFF4D6', '<path d="M7 22h30a15 13 0 0 1-30 0z" fill="#F2C36B"/><ellipse cx="22" cy="21" rx="13" ry="5" fill="#FFF8E6"/><circle cx="17" cy="19" r="1.4" fill="#F2DDA9"/><circle cx="25" cy="18" r="1.4" fill="#F2DDA9"/>'],
  '단백질': ['#FDE7E7', '<ellipse cx="19" cy="20" rx="11" ry="9" fill="#F29A9A"/><ellipse cx="19" cy="20" rx="6" ry="4.5" fill="#FBD2D2"/><rect x="27" y="24" width="10" height="4" rx="2" transform="rotate(35 27 24)" fill="#F7E9DA"/><circle cx="36" cy="32" r="3" fill="#F7E9DA"/>'],
  '채소': ['#E3F3E6', '<circle cx="16" cy="16" r="7" fill="#7CC48A"/><circle cx="26" cy="14" r="7.5" fill="#5DB06E"/><circle cx="21" cy="10" r="6" fill="#8ED29B"/><path d="M19 20h6l-1 14h-4z" fill="#B9DFA6"/>'],
  '과일': ['#FFE9DA', '<circle cx="22" cy="24" r="11" fill="#F7A072"/><path d="M22 13c0-3 2-6 5-6" stroke="#8A6A3B" stroke-width="2" fill="none"/><ellipse cx="27" cy="9" rx="4" ry="2.2" fill="#7CC48A"/>'],
  '유제품': ['#EFEAFB', '<path d="M14 14l4-6h8l4 6v22H14z" fill="#C7B8F0"/><path d="M14 14h16v8H14z" fill="#FFFFFF"/><rect x="18" y="4" width="8" height="4" rx="1" fill="#A792E0"/>'],
};

class FoodGroupIcon extends StatelessWidget {
  const FoodGroupIcon(this.group, {super.key, this.size = 32});
  final String group;
  final double size;
  @override
  Widget build(BuildContext context) => SvgPicture.string(
      '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 44 44">${foodGroupArt[group]?[1] ?? ''}</svg>',
      width: size,
      height: size);
}

/// 카카오 말풍선 심볼(24×24). 로그인 버튼과 내 가족의 카카오 연동 표시에 쓴다.
const kakaoSymbol =
    '<path d="M12 4C7.03 4 3 7.13 3 11c0 2.5 1.68 4.69 4.2 5.93l-.86 3.13c-.08.29.25.52.5.35l3.73-2.47c.47.05.94.08 1.43.08 4.97 0 9-3.13 9-7.02S16.97 4 12 4z" fill="#000"/>';

/// 도전 달력의 채소 그림(40 viewBox).
class SvgArt extends StatelessWidget {
  const SvgArt(this.inner, {super.key, this.size = 32, this.viewBox = '0 0 40 40'});
  final String inner;
  final double size;
  final String viewBox;
  @override
  Widget build(BuildContext context) => SvgPicture.string(
      '<svg xmlns="http://www.w3.org/2000/svg" viewBox="$viewBox" fill="none">$inner</svg>',
      width: size,
      height: size);
}

/// 재료 이름 → 아이콘·색(HTML IIC·ICM·ICAT)
const Map<String, String> ingredientIcon = {
  '고등어': 'fish', '무': 'radish', '양파': 'onion', '대파': 'leek', '간장': 'sauce', '밥': 'rice',
  '달걀': 'egg', '브로콜리': 'broccoli', '당근': 'carrot', '두부': 'tofu', '애호박': 'zucchini',
  '된장': 'jar', '청양고추': 'pepper', '새우젓': 'jar', '고춧가루': 'pepper', '감자': 'potato',
  '닭고기': 'basket', '돼지고기': 'basket', '소고기': 'basket', '오징어': 'fish', '순두부': 'tofu',
  '카레': 'jar', '국수': 'rice', '쌀': 'rice',
};
const Map<String, List<int>> _icat = {
  'fish': [0xFFE6F0FA, 0xFF077ABF],
  'veg': [0xFFE7F4EC, 0xFF1E875A],
  'sauce': [0xFFF5ECE3, 0xFF8A5A2B],
  'yel': [0xFFFFF4D6, 0xFFB7791F],
  'tofu': [0xFFF0ECE4, 0xFF6B5A3A],
};
const Map<String, String> _icm = {
  '고등어': 'fish', '새우젓': 'fish', '오징어': 'fish', '무': 'veg', '양파': 'veg', '대파': 'veg',
  '브로콜리': 'veg', '당근': 'veg', '애호박': 'veg', '청양고추': 'veg', '감자': 'yel', '밥': 'yel',
  '달걀': 'yel', '국수': 'yel', '간장': 'sauce', '된장': 'sauce', '고춧가루': 'sauce', '카레': 'sauce',
  '두부': 'tofu', '순두부': 'tofu',
};
(Color, Color) ingredientColors(String name) {
  final key = _icm.entries.firstWhere((e) => name.contains(e.key), orElse: () => const MapEntry('', 'tofu')).value;
  final c = _icat[key]!;
  return (Color(c[0]), Color(c[1]));
}

String ingredientIconFor(String name) =>
    ingredientIcon.entries.firstWhere((e) => name.contains(e.key), orElse: () => const MapEntry('', 'basket')).value;
