// 시연용 예시 데이터(HTML V30). 화면에는 항상 '시연용 예시'로 표시한다.
// #199 합의: 메뉴 이름은 서버 검수 메뉴(C001~C010) 이름, 추천 이유는 식품군, 소비기한은 표시하지 않는다.

class DemoKid {
  const DemoKid(this.id, this.name, this.age, this.school, this.allergyText, this.avatar);
  final String id;
  final String name;
  final String age;
  final String school;
  final String allergyText;
  final String avatar;
}

const demoKids = [
  DemoKid('jiwoo', '지우', '만 5세', '해맑은유치원', '알레르기 없음', 'kid'),
  DemoKid('seojun', '서준', '만 3세', '새싹어린이집', '토마토 알레르기', 'kid2'),
];

class DemoLunch {
  const DemoLunch(this.items, this.main, this.short, this.groups);
  final List<String> items;
  final int main;
  final String short;
  final String groups;
}

// HTML LPOOL. 식품군 표기는 5개 식품군(곡류·단백질·채소·과일·유제품)으로 바꿈(#199-8).
const _pool = {
  'jiwoo': [
    DemoLunch(['현미밥', '미역국', '제육볶음', '시금치나물', '귤'], 2, '제육', '단백질·채소·과일'),
    DemoLunch(['잡곡밥', '감자국', '닭갈비', '콩나물무침', '사과'], 2, '닭갈비', '단백질·채소·과일'),
    DemoLunch(['흑미밥', '어묵국', '고등어구이', '깍두기'], 2, '고등어', '단백질·채소'),
    DemoLunch(['카레라이스', '오이무침', '요구르트'], 0, '카레', '채소·유제품'),
    DemoLunch(['볶음밥', '맑은국', '두부조림', '배'], 2, '두부', '단백질·과일'),
    DemoLunch(['쌀밥', '순두부국', '소불고기', '배추김치', '포도'], 2, '불고기', '단백질·채소·과일'),
    DemoLunch(['보리밥', '된장국', '삼치구이', '브로콜리무침'], 2, '삼치', '단백질·채소'),
    DemoLunch(['짜장밥', '달걀국', '단무지', '바나나'], 0, '짜장', '단백질·채소·과일'),
    DemoLunch(['기장밥', '배춧국', '돼지장조림', '애호박볶음'], 2, '장조림', '단백질·채소'),
    DemoLunch(['토마토스파게티', '양송이수프', '양배추샐러드', '우유'], 0, '파스타', '채소·유제품'),
  ],
  'seojun': [
    DemoLunch(['쌀밥', '된장국', '닭불고기', '무나물', '사과'], 2, '닭고기', '단백질·채소·과일'),
    DemoLunch(['흑미밥', '북엇국', '돼지장조림', '오이무침'], 2, '장조림', '단백질·채소'),
    DemoLunch(['현미밥', '시금치국', '달걀말이', '김가루', '귤'], 2, '달걀', '단백질·채소·과일'),
    DemoLunch(['잡곡밥', '감잣국', '가자미구이', '숙주나물'], 2, '가자미', '단백질·채소'),
    DemoLunch(['주먹밥', '미소국', '두부스테이크', '바나나'], 2, '두부', '단백질·과일'),
    DemoLunch(['쌀밥', '미역국', '소고기볶음', '애호박나물', '요구르트'], 2, '소고기', '단백질·채소·유제품'),
    DemoLunch(['카레덮밥', '맑은국', '양배추무침'], 0, '카레', '채소'),
    DemoLunch(['보리밥', '콩나물국', '닭안심조림', '배'], 2, '닭안심', '단백질·채소·과일'),
    DemoLunch(['볶음밥', '계란국', '브로콜리', '사과'], 0, '볶음밥', '채소·과일'),
    DemoLunch(['기장밥', '배춧국', '연어구이', '감자채볶음'], 2, '연어', '단백질·채소'),
  ],
};

int _weekdaysSince(DateTime t) {
  var n = 0;
  for (var x = DateTime(2026, 11, 2); x.isBefore(t); x = x.add(const Duration(days: 1))) {
    if (x.weekday <= 5) n++;
  }
  return n;
}

/// 주말이면 null(급식 없음)
DemoLunch? demoLunchOf(String kidId, DateTime d) {
  if (d.weekday > 5) return null;
  final p = _pool[kidId]!;
  return p[_weekdaysSince(DateTime(d.year, d.month, d.day)) % p.length];
}

/// 시연 기준일: 2026-12-01(화)
final demoToday = DateTime(2026, 12, 1);

class DemoIngredient {
  const DemoIngredient(this.id, this.name, {this.unit = '개', this.min, this.max, this.manual = false, this.pantry = false, this.seen = true, this.zone});
  final String id;
  final String name;
  final String unit;
  final num? min;
  final num? max;
  final bool manual; // 사진 없이 확인할 재료
  final bool pantry; // 기본 양념(모두 있어요 묶음 대상)
  final bool seen; // 시연 사진에서 보이는지
  final String? zone; // uncertain일 때 확인 위치
}

class DemoMenu {
  const DemoMenu(this.id, this.name, this.childTip, this.group, this.foodGroups, this.ingredients, {this.isNew = false, this.challenge});
  final String id;
  final String name;
  final String childTip;
  final String group;
  final List<String> foodGroups;
  final List<DemoIngredient> ingredients;
  final bool isNew;
  final String? challenge;
}

// R3 #199 댓글의 검수 메뉴 이름(C001~C010)과 아이 몫 팁(— 뒤 부분)
const demoMenus = [
  DemoMenu('C005', '고등어구이', '아이 몫은 양념장 없이 소금만 약간 뿌려 주세요', '단백질', ['단백질', '채소'], [
    DemoIngredient('mackerel', '고등어', unit: '토막', min: 2, max: 2),
    DemoIngredient('radish', '무', unit: '개', min: 0.3, max: 0.3, seen: false),
    DemoIngredient('green_onion', '대파', unit: '대', min: 1, max: 1),
    DemoIngredient('soy_sauce', '간장', unit: '큰술', manual: true, pantry: true),
    DemoIngredient('oil', '식용유', unit: '큰술', manual: true, pantry: true),
  ]),
  DemoMenu('C001', '닭고기 채소볶음', '매운 양념 전에 아이 몫을 덜어 간장으로 마무리해 주세요', '단백질', ['단백질', '채소'], [
    DemoIngredient('chicken', '닭고기', unit: 'g', min: 400, max: 450),
    DemoIngredient('broccoli', '브로콜리', unit: '송이', min: 0.5, max: 0.5, seen: false, zone: 'produce_drawer'),
    DemoIngredient('carrot', '당근', unit: '개', min: 1, max: 1),
    DemoIngredient('onion', '양파', unit: '개', min: 1, max: 1),
    DemoIngredient('soy_sauce', '간장', unit: '큰술', manual: true, pantry: true),
  ], challenge: '브로콜리'),
  DemoMenu('C004', '두부조림', '고춧가루 넣기 전에 아이 몫을 간장 양념으로 덜어 주세요', '단백질', ['단백질', '채소'], [
    DemoIngredient('tofu', '두부', unit: '모', min: 1, max: 1),
    DemoIngredient('onion', '양파', unit: '개', min: 0.5, max: 0.5),
    DemoIngredient('green_onion', '대파', unit: '대', min: 1, max: 1),
    DemoIngredient('soy_sauce', '간장', unit: '큰술', manual: true, pantry: true),
    DemoIngredient('chili_powder', '고춧가루', unit: '큰술', manual: true, pantry: true),
  ], isNew: true),
];

const demoAlternative = DemoMenu('C010', '순두부찌개', '아이 몫은 하얀 순두부로 먼저 덜어 주세요', '단백질', ['단백질', '채소'], [
  DemoIngredient('soft_tofu', '순두부', unit: '봉', min: 1, max: 1),
  DemoIngredient('zucchini', '애호박', unit: '개', min: 0.5, max: 0.5),
  DemoIngredient('egg', '달걀', unit: '개', min: 2, max: 2),
  DemoIngredient('soy_sauce', '간장', unit: '큰술', manual: true, pantry: true),
], isNew: true);

/// 확정 화면 조리 단계(서버 계획에 없음 → 시연용 예시로만 표시)
const demoSteps = {
  'C005': ['고등어 물기를 닦고 소금 약간', '팬에 기름 두르고 앞뒤로 굽기', '무는 얇게 썰어 곁들이기', '어른 몫에만 양념장 올리기'],
  'C001': ['닭고기·채소 한입 크기로 썰기', '닭고기 먼저 볶기', '브로콜리·당근·양파 넣고 볶기', '어른 몫에만 매운 양념 더하기'],
  'C004': ['두부를 도톰하게 썰어 굽기', '간장 양념 붓고 졸이기', '어른 몫에 고춧가루 더하기'],
  'C010': ['애호박·양파 썰기', '물에 순두부 넣고 끓이기', '달걀 풀어 넣기', '어른 몫에만 고춧가루 더하기'],
};

/// 점심 식품군 안내(state §6 lunch_food_groups) 시연값
const demoLunchGroups = {
  'status': 'ok',
  'lunch': ['곡류', '단백질', '채소', '과일'],
  'to_add': ['유제품'],
  'partial': false,
  'estimated': false,
};
