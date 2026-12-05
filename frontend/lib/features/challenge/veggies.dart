// HTML V30 도전 달력의 권장 채소 8종(출처 표시 고정 콘텐츠, #199-6 제안: 효능 문구 유지 여부는 PM 확인 필요).
// selectable/reason은 #213·#218 계약(selectable:false + allergy_unreviewed | menu_pending)을 시연값으로 표시한다.

class VegDish {
  const VegDish(this.title, this.benefit, this.kidTip);
  final String title;
  final String benefit;
  final String kidTip;
}

class Veg {
  const Veg({
    required this.id,
    required this.name,
    required this.emoji,
    required this.source,
    required this.bg,
    required this.shortDesc,
    required this.detail,
    required this.nutrients,
    required this.pairs,
    required this.dishes,
    required this.svg,
    this.reason,
  });
  final String id;
  final String name;
  final String emoji;
  final String source;
  final int bg;
  final String shortDesc;
  final String detail;
  final List<String> nutrients;
  final List<String> pairs;
  final List<VegDish> dishes;
  final String svg;
  final String? reason; // null이면 선택 가능, 'menu_pending' 메뉴 준비 중, 'allergy_unreviewed' 검수 대기
  bool get selectable => reason == null;

  /// 실연동: 선택 가능 여부는 서버 값(selectable·reason)으로 덮어쓴다(#233).
  Veg withReason(String? r) => Veg(
        id: id, name: name, emoji: emoji, source: source, bg: bg, shortDesc: shortDesc, detail: detail,
        nutrients: nutrients, pairs: pairs, dishes: dishes, svg: svg, reason: r,
      );

  /// 출처 표시 콘텐츠가 있는 권장 채소인지(없으면 영양·요리 설명을 만들어 보여 주지 않는다)
  bool get hasContent => shortDesc.isNotEmpty;
}

const _plainLeafSvg =
    '<path d="M20 33V16" stroke="#1E875A" stroke-width="1.8" stroke-linecap="round"/><path d="M20 28c-6.5 0-10-4.5-10-10.5C10 11.5 14.5 8 20 8c5.5 0 10 3.5 10 9.5 0 6-3.5 10.5-10 10.5Z" fill="#9AD97B" stroke="#1E875A" stroke-width="1.6"/>';

/// 서버 채소 이름 → 앱 안의 채소 ID. 권장 채소 8종이면 그 ID, 아니면 이름을 그대로 ID로 쓴다.
String vegIdOf(String name) {
  for (final v in veggies.values) {
    if (v.name == name) return v.id;
  }
  return name;
}

/// ID로 채소 표시 정보를 찾는다. 권장 채소가 아니면(서버 목록에만 있는 채소) 이름만 있는 기본 카드로 보여 준다.
Veg vegFor(String id) =>
    veggies[id] ??
    Veg(
      id: id, name: id, emoji: '🥬', source: '', bg: 0xFFE8F6EE, shortDesc: '', detail: '',
      nutrients: const [], pairs: const [], dishes: const [], svg: _plainLeafSvg,
    );

const vegOrder = ['broccoli', 'carrot', 'pumpkin', 'zucchini', 'mushroom', 'paprika', 'spinach', 'tomato'];

const veggies = <String, Veg>{
  'broccoli': Veg(
    id: 'broccoli', name: '브로콜리', emoji: '🥦', source: '식약처', bg: 0xFFE6F6EE,
    shortDesc: '비타민 C와 식이섬유가 풍부해 아이의 장 운동과 면역력 유지에 도움을 줘요.',
    detail: '비타민 C와 식이섬유가 풍부해 아이의 장 운동을 부드럽게 돕고, 성장기 면역력 유지에 보탬이 돼요.',
    nutrients: ['비타민 C', '식이섬유', '엽산', '칼륨'], pairs: ['carrot', 'mushroom'],
    dishes: [
      VegDish('닭고기 채소볶음', '브로콜리를 다른 채소와 함께 볶아 채소 식품군을 채워요.', '매운 양념 전에 아이 몫을 덜어 간장으로 마무리해요.'),
      VegDish('카레라이스', '브로콜리를 작게 넣어 곡류·채소를 함께 챙겨요.', '꽃송이 한두 개는 다지지 않고 위에 올려 아이가 알아볼 수 있게 해요.'),
    ],
    svg: '<path d="M17 24v9a2 2 0 0 0 2 2h2a2 2 0 0 0 2-2v-9" fill="#86C596" stroke="#1E875A" stroke-width="1.6"/><circle cx="14" cy="18" r="6" fill="#2FA36B" stroke="#1E875A" stroke-width="1.6"/><circle cx="26" cy="18" r="6" fill="#2FA36B" stroke="#1E875A" stroke-width="1.6"/><circle cx="20" cy="13" r="6.5" fill="#3BB87A" stroke="#1E875A" stroke-width="1.6"/><circle cx="20" cy="20" r="5" fill="#2FA36B"/>',
  ),
  'carrot': Veg(
    id: 'carrot', name: '당근', emoji: '🥕', source: '식약처', bg: 0xFFFFF2E6,
    shortDesc: '베타카로틴이 풍부해 성장기 아이의 눈 건강과 피부·점막 보호에 좋아요.',
    detail: '체내에서 비타민 A로 바뀌는 베타카로틴이 풍부해 성장기 아이의 눈 건강과 피부·점막 보호에 좋아요.',
    nutrients: ['베타카로틴', '비타민 A', '식이섬유'], pairs: ['broccoli', 'pumpkin'],
    dishes: [
      VegDish('닭고기 채소볶음', '당근을 기름과 함께 볶아 채소를 더해요.', '간장 양념 전에 아이 몫을 먼저 덜어 순하게 내줘요.'),
      VegDish('카레라이스', '당근을 작게 썰어 곡류·채소를 함께 챙겨요.', '매운맛은 어른 몫에만 더해요.'),
    ],
    svg: '<path d="M25 11c2-3 4-4 6-4m-6 4c1-3 0-5-1-6m1 6c3-1 5 0 6 1" stroke="#1E875A" stroke-width="1.8" stroke-linecap="round"/><path d="M26 14c2.5 2.5 1.5 6.5-2 10l-9 9c-2 2-4.5 1.5-5.5.5s-1.5-3.5.5-5.5l9-9c3.5-3.5 5-7 7-5Z" fill="#FF8A3D" stroke="#C25E00" stroke-width="1.6" stroke-linejoin="round"/><path d="M18 20l2.5 2.5M14 25l2 2" stroke="#FFFFFF" stroke-width="1.4" stroke-linecap="round" opacity="0.7"/>',
  ),
  'pumpkin': Veg(
    id: 'pumpkin', name: '단호박', emoji: '🎃', source: '농진청', bg: 0xFFFFF7E0, reason: 'menu_pending',
    shortDesc: '비타민 A와 천연 당분이 들어 있어 시력 보호와 활동 에너지 보충에 좋아요.',
    detail: '비타민 A와 천연 당분이 고르게 들어 있어 아이의 시력 보호와 활동적인 하루의 에너지 보충에 좋아요.',
    nutrients: ['비타민 A', '천연 당분', '비타민 C', '식이섬유'], pairs: ['zucchini', 'carrot'],
    dishes: [VegDish('단호박 크림 스프', '검수 메뉴 준비 중이에요.', '후추를 뿌리기 전에 아이 그릇에 먼저 담아요.')],
    svg: '<path d="M20 8c0 2.5-.5 4-1 5" stroke="#1E875A" stroke-width="2" stroke-linecap="round"/><ellipse cx="14" cy="23" rx="6.5" ry="9.5" fill="#F5A623" stroke="#B87300" stroke-width="1.6"/><ellipse cx="26" cy="23" rx="6.5" ry="9.5" fill="#F5A623" stroke="#B87300" stroke-width="1.6"/><ellipse cx="20" cy="23" rx="6.5" ry="10.5" fill="#FFC043" stroke="#B87300" stroke-width="1.6"/>',
  ),
  'zucchini': Veg(
    id: 'zucchini', name: '애호박', emoji: '🥒', source: '농진청', bg: 0xFFEDF8EE,
    shortDesc: '칼륨과 수분이 풍부해 소화가 편하고 아이의 체내 수분 균형에 좋아요.',
    detail: '칼륨과 수분이 풍부하고 조직이 연해 아이 배에 부담이 적으며 체내 수분 균형을 맞추는 데 좋아요.',
    nutrients: ['칼륨', '수분', '식이섬유', '비타민 A'], pairs: ['pumpkin', 'spinach'],
    dishes: [
      VegDish('순두부찌개', '애호박을 넣어 단백질·채소를 함께 채워요.', '아이 몫은 하얀 순두부로 먼저 덜어요.'),
      VegDish('두부조림', '애호박을 곁들여 채소를 더해요.', '고춧가루 넣기 전에 아이 몫을 덜어요.'),
    ],
    svg: '<path d="M27 11l3-3" stroke="#1E875A" stroke-width="2.2" stroke-linecap="round"/><rect x="8" y="17" width="24" height="10" rx="5" transform="rotate(-35 20 22)" fill="#7ED36B" stroke="#1E875A" stroke-width="1.6"/><path d="M16 24l5-3.5" stroke="#FFFFFF" stroke-width="1.4" stroke-linecap="round" opacity="0.65"/>',
  ),
  'mushroom': Veg(
    id: 'mushroom', name: '양송이버섯', emoji: '🍄', source: '농진청', bg: 0xFFF4F0EB, reason: 'allergy_unreviewed',
    shortDesc: '비타민 D와 식물성 단백질이 들어 있어 성장기 뼈 건강과 근육 발달에 도움을 줘요.',
    detail: '비타민 D와 식물성 단백질이 들어 있어 쑥쑥 크는 아이의 뼈 건강과 근육 발달에 도움을 줘요.',
    nutrients: ['비타민 D', '식물성 단백질', '식이섬유', '칼륨'], pairs: ['broccoli', 'carrot'],
    dishes: [VegDish('양송이 크림 스프', '알레르기 검수 대기 중이에요.', '후추를 뿌리기 전에 아이 그릇에 먼저 담아요.')],
    svg: '<path d="M16.5 23v8a2.5 2.5 0 0 0 2.5 2.5h2a2.5 2.5 0 0 0 2.5-2.5v-8" fill="#EFE4D6" stroke="#8C6B4F" stroke-width="1.6"/><path d="M9 22c0-6.5 5-11.5 11-11.5s11 5 11 11.5c0 1.8-1.5 2.5-3.5 2.5h-15C10.5 24.5 9 23.8 9 22Z" fill="#DFD3C3" stroke="#8C6B4F" stroke-width="1.6"/><path d="M15 16.5c1.2-1.2 3-1.8 5-1.8" stroke="#FFFFFF" stroke-width="1.6" stroke-linecap="round"/>',
  ),
  'paprika': Veg(
    id: 'paprika', name: '파프리카', emoji: '🫑', source: '식약처', bg: 0xFFFFF0EC,
    shortDesc: '비타민 C와 항산화 성분이 풍부해 피로 회복과 철분 흡수에 도움을 줘요.',
    detail: '비타민 C와 항산화 성분이 풍부해 아이의 피로 회복을 돕고 음식 속 철분이 잘 흡수되도록 도와줘요.',
    nutrients: ['비타민 C', '항산화 성분', '베타카로틴'], pairs: ['carrot', 'broccoli'],
    dishes: [VegDish('소고기 채소 꼬치구이', '파프리카를 끼워 단백질·채소를 함께 채워요.', '아이 몫은 간장 소스로 발라 구워요.')],
    svg: '<path d="M20 8c0 2 .5 3.5 1.5 4.5" stroke="#1E875A" stroke-width="2" stroke-linecap="round"/><path d="M14 13c-3.5 0-5.5 3-5.5 8 0 6 2.5 11 6 11 1.8 0 3-.8 5.5-.8s3.7.8 5.5.8c3.5 0 6-5 6-11 0-5-2-8-5.5-8-2 0-3.5 1-6 1s-4-1-6-1Z" fill="#FF6B57" stroke="#C93A2B" stroke-width="1.6"/><path d="M20 14.5v16" stroke="#C93A2B" stroke-width="1.2" opacity="0.35"/>',
  ),
  'spinach': Veg(
    id: 'spinach', name: '시금치', emoji: '🥬', source: '식약처', bg: 0xFFE8F6EE,
    shortDesc: '엽산·철분·칼슘이 고루 들어 있어 뼈 성장과 혈액 생성에 좋아요.',
    detail: '엽산, 철분, 칼슘이 골고루 들어 있어 아이의 뼈 성장과 건강한 혈액 생성에 좋아요.',
    nutrients: ['엽산', '철분', '칼슘', '비타민 K'], pairs: ['broccoli', 'zucchini'],
    dishes: [VegDish('잔치국수', '시금치를 고명으로 올려 채소를 더해요.', '아이 몫은 맑은 국물로 먼저 덜어요.')],
    svg: '<path d="M20 33V16" stroke="#1E875A" stroke-width="1.8" stroke-linecap="round"/><path d="M20 28c-6.5 0-10-4.5-10-10.5C10 11.5 14.5 8 20 8c5.5 0 10 3.5 10 9.5 0 6-3.5 10.5-10 10.5Z" fill="#34B373" stroke="#1E875A" stroke-width="1.6"/><path d="M20 14v12m0-7l4-3m-4 5l-4-3" stroke="#E9F7F0" stroke-width="1.4" stroke-linecap="round"/>',
  ),
  'tomato': Veg(
    id: 'tomato', name: '방울토마토', emoji: '🍅', source: '식약처', bg: 0xFFFFF0F2,
    shortDesc: '라이코펜과 비타민이 풍부해 체내 세포 보호와 수분 보충에 좋아요.',
    detail: '라이코펜과 비타민, 수분이 풍부해 성장기 체내 세포 보호와 건강한 수분 보충에 좋아요.',
    nutrients: ['라이코펜', '비타민 C', '수분', '칼륨'], pairs: ['paprika', 'broccoli'],
    dishes: [VegDish('토마토 달걀볶음', '익힌 토마토를 달걀과 함께 볶아요.', '어린아이는 반이나 4등분으로 잘라 곁들여요.')],
    svg: '<circle cx="20" cy="22" r="10.5" fill="#FF5A5F" stroke="#D92D36" stroke-width="1.6"/><path d="M20 12c-1-2.5-3.5-3.5-5-3m5 3c1-2.5 3.5-3.5 5-3m-5 3V8" stroke="#1E875A" stroke-width="1.8" stroke-linecap="round"/><path d="M14.5 19c.5-2 2-3.5 4-4" stroke="#FFFFFF" stroke-width="1.5" stroke-linecap="round" opacity="0.65"/>',
  ),
};

class Combo {
  const Combo(this.tag, this.title, this.items, this.bg, this.border, this.sub, this.badge, this.vegIds);
  final String tag;
  final List<String> vegIds; // 가족 알레르기 대조용
  final String title;
  final String items;
  final int bg;
  final int border;
  final int sub;
  final int badge;
}

const combos = [
  Combo('입문 추천', '처음 시작하는 순한 조합', '단호박 · 애호박', 0xFFFEF7F4, 0xFFF3DFD3, 0xFF5C4E36, 0xFFB2582B, ['pumpkin', 'zucchini']),
  Combo('단골 메뉴', '카레·볶음 단골 조합', '브로콜리 · 당근 · 양송이', 0xFFF8FAFF, 0xFFDCE4F5, 0xFF355847, 0xFF3F63C4, ['broccoli', 'carrot', 'mushroom']),
  Combo('튼튼 성장', '비타민·칼슘 쑥쑥 조합', '시금치 · 두부 · 파프리카', 0xFFF7F4FE, 0xFFE2D9FA, 0xFF473E6B, 0xFF5B46B8, ['spinach', 'paprika']),
  Combo('알록달록', '항산화 컬러 채소 조합', '파프리카 · 방울토마토 · 브로콜리', 0xFFFDF5FC, 0xFFF1DAEC, 0xFF66424B, 0xFFA93C88, ['paprika', 'tomato', 'broccoli']),
];

String reasonText(String? r) => switch (r) {
      'menu_pending' => '메뉴 준비 중',
      'allergy_unreviewed' => '검수 대기',
      'current' => '지금 도전 중',
      null => '',
      _ => '지금 고를 수 없음',
    };

/// 목록 오른쪽의 짧은 표시
String reasonShort(String? r) => switch (r) {
      'menu_pending' => '준비 중',
      'allergy_unreviewed' => '검수 대기',
      'current' => '도전 중',
      _ => '선택 불가',
    };
