// '추천 메뉴 더 보기' 시연 데이터와 상태(새 화면 디자인 v12 HTML의 메뉴 담기 흐름).
// 시연 모드는 이 가상 데이터를, 로그인(부모)은 서버 메뉴 API(#336)를 쓴다(menu_more_live.dart).
import 'package:flutter/foundation.dart';

import '../../data/recipe_guide.dart';
import 'recipe_voice_audio.dart';

/// 재료 한 개. [pantry]는 기본 양념(한 번에 묶어 확인).
class MoreIng {
  const MoreIng(this.name, {this.pantry = false, this.amount, this.check = const [], this.labelCheck = false});
  final String name;
  final bool pantry;

  /// 서버 분량(예: '1~2개'). 시연 데이터에는 없다.
  final String? amount;
  String get label => (amount ?? '').isEmpty ? name : '$name $amount';

  /// 제품 표시에서 확인할 알레르기 재료(서버 check_allergens)
  final List<String> check;

  /// 제품 표시를 확인해야 하는 재료(서버 product_checks). check가 비어 있어도 확인 대상이다(#413).
  final bool labelCheck;
}

class MoreMenu {
  MoreMenu({
    required this.id,
    required this.name,
    required this.role,
    required this.method,
    required this.group,
    required this.ingredients,
    this.status = 'before',
    this.split = 'together',
    this.spicy,
    this.keep = false,
    this.why,
    this.reviewedAt,
    this.steps = const [],
    String? category,
  }) : category = category ?? _demoCategory(role, method);

  final String id;
  final String name;

  /// main | side
  final String role;

  /// 검색 분류 탭(#456): one_dish | main | soup | side. 메뉴 역할(role)과 추천 자격은 바꾸지 않는다.
  final String category;
  final String method;
  final String group;

  /// 서버 메뉴는 상세를 받은 뒤 채운다(목록에는 재료가 없다).
  List<MoreIng> ingredients;

  /// before(검수 전) | done(검수 완료) | ex(검수 제외). 부모가 검수하면 바뀐다.
  String status;

  /// together | split | pending(아이 몫 분리 판정 전, 목록에서 숨김)
  final String split;
  final String? spicy;

  /// 미리 만들어 두는 반찬(밑반찬)
  final bool keep;
  final String? why;
  final String? reviewedAt;
  final List<String> steps;

  bool get isMain => role == 'main';

  /// 전에 검수한 메뉴 중 추천 이유가 있는 것
  bool get isRecommended => status == 'done' && reviewedAt != null && why != null;

  /// 조리 순서. 아이 몫을 덜어야 하면 마지막에 덜기 단계를 붙인다.
  List<(String, bool)> get cookSteps => [
        for (final s in steps) (s, false),
        if (split == 'split' && spicy != null) ('아이 몫을 먼저 덜고, 어른 몫에만 $spicy${_eul(spicy!)} 넣어요', true),
        // 서버 메뉴는 무엇을 빼는지까지는 아직 모른다: 덜어 두기만 안내한다
        if (split == 'split' && spicy == null) ('간을 세게 하기 전에 아이 몫을 먼저 덜어 두세요', true),
      ];
}

String _eul(String w) {
  final c = w.codeUnitAt(w.length - 1);
  return c < 0xAC00 || c > 0xD7A3 || (c - 0xAC00) % 28 == 0 ? '를' : '을';
}

String moreEul(String w) => _eul(w);

String moreWa(String w) {
  final c = w.codeUnitAt(w.length - 1);
  return c >= 0xAC00 && c <= 0xD7A3 && (c - 0xAC00) % 28 != 0 ? '과' : '와';
}

const _soy = MoreIng('간장', pantry: true);
const _oil = MoreIng('식용유', pantry: true);
const _ses = MoreIng('참기름', pantry: true);
const _salt = MoreIng('소금', pantry: true);
const _gar = MoreIng('다진 마늘', pantry: true);
const _chili = MoreIng('고춧가루', pantry: true);
const _dj = MoreIng('된장', pantry: true);

/// 시연 메뉴 목록(v12 HTML과 같은 순서·문구). 화면을 열 때마다 새로 만든다.
List<MoreMenu> demoMoreMenus() => [
      MoreMenu(id: 'M01', name: '고등어구이', role: 'main', method: '구이·전', group: '해산물',
          ingredients: const [MoreIng('고등어'), MoreIng('무'), MoreIng('대파'), _soy, _oil], status: 'done',
          why: '오늘 급식에 생선이 없어 단백질을 채워요', reviewedAt: '11월 28일',
          steps: const ['고등어 물기를 닦고 소금 약간', '팬에 기름 두르고 앞뒤로 굽기', '무는 얇게 썰어 곁들이기']),
      MoreMenu(id: 'M02', name: '닭고기 채소볶음', role: 'main', method: '볶음', group: '고기',
          ingredients: const [MoreIng('닭고기'), MoreIng('브로콜리'), MoreIng('당근'), MoreIng('양파'), _soy, _chili, _gar],
          split: 'split', spicy: '고춧가루', status: 'done', why: '도전 채소 브로콜리를 넣을 수 있어요', reviewedAt: '11월 25일',
          steps: const ['닭고기·채소를 한입 크기로 썰기', '닭고기 먼저 볶기', '브로콜리·당근·양파 넣고 간장으로 볶기']),
      MoreMenu(id: 'M03', name: '두부조림', role: 'main', method: '조림', group: '달걀·두부',
          ingredients: const [MoreIng('두부'), MoreIng('양파'), MoreIng('대파'), _soy, _chili],
          split: 'split', spicy: '고춧가루', status: 'done', why: '전에 아이 몫을 덜어 잘 먹은 메뉴예요', reviewedAt: '11월 21일',
          steps: const ['두부를 도톰하게 썰어 굽기', '간장 양념 붓고 졸이기']),
      MoreMenu(id: 'M04', name: '애호박 된장찌개', role: 'main', method: '찌개', group: '채소',
          ingredients: const [MoreIng('애호박'), MoreIng('두부'), MoreIng('양파'), MoreIng('감자'), _dj, _gar], status: 'done',
          why: '급식과 겹치지 않는 채소 국물 메뉴예요', reviewedAt: '11월 18일',
          steps: const ['채소와 두부를 깍둑 썰기', '물에 된장을 풀고 감자 먼저 끓이기', '애호박·양파·두부 넣고 한소끔 더 끓이기']),
      MoreMenu(id: 'M10', name: '감자 달걀국', role: 'main', method: '국', group: '달걀·두부',
          ingredients: const [MoreIng('감자'), MoreIng('달걀'), MoreIng('대파'), _salt], status: 'done',
          why: '맵지 않아 아이와 같이 먹어요', reviewedAt: '11월 14일',
          steps: const ['감자를 얇게 썰어 끓이기', '달걀을 풀어 넣기', '대파 넣고 소금으로 간하기']),
      MoreMenu(id: 'M05', name: '순두부찌개', role: 'main', method: '찌개', group: '달걀·두부',
          ingredients: const [MoreIng('순두부'), MoreIng('애호박'), MoreIng('달걀'), MoreIng('양파'), _soy, _chili],
          split: 'split', spicy: '고춧가루', steps: const ['애호박·양파 썰기', '물에 순두부 넣고 끓이기', '달걀 풀어 넣기']),
      MoreMenu(id: 'M06', name: '새우 채소덮밥', role: 'main', method: '덮밥', group: '해산물',
          ingredients: const [MoreIng('새우'), MoreIng('양배추'), MoreIng('당근'), MoreIng('밥'), _soy, _oil],
          steps: const ['새우 손질하기', '채소를 볶다가 새우 넣기', '간장으로 간해 밥 위에 올리기']),
      MoreMenu(id: 'M07', name: '소고기 미역국', role: 'main', method: '국', group: '고기',
          ingredients: const [MoreIng('소고기'), MoreIng('미역'), _soy, _ses, _gar],
          steps: const ['미역을 불려 물기 빼기', '참기름에 소고기·미역 볶기', '물 붓고 간장으로 간해 끓이기']),
      MoreMenu(id: 'M08', name: '돼지고기 장조림', role: 'main', method: '조림', group: '고기',
          ingredients: const [MoreIng('돼지고기'), MoreIng('메추리알'), MoreIng('꽈리고추'), _soy, _gar], status: 'ex',
          steps: const ['돼지고기 삶아 결대로 찢기', '간장 양념에 메추리알과 졸이기']),
      MoreMenu(id: 'M09', name: '제육덮밥', role: 'main', method: '덮밥', group: '고기',
          ingredients: const [MoreIng('돼지고기'), MoreIng('양파'), _chili, _soy], split: 'pending'),
      MoreMenu(id: 'S01', name: '시금치나물', role: 'side', method: '나물·무침', group: '채소',
          ingredients: const [MoreIng('시금치'), _ses, _salt, _gar], keep: true, status: 'done',
          why: '초록 채소를 한 가지 더해요', reviewedAt: '11월 27일',
          steps: const ['시금치를 데쳐 찬물에 헹구기', '물기 짜서 참기름·소금으로 무치기']),
      MoreMenu(id: 'S02', name: '콩나물무침', role: 'side', method: '나물·무침', group: '채소',
          ingredients: const [MoreIng('콩나물'), MoreIng('대파'), _ses, _salt], keep: true, status: 'done',
          why: '아삭한 식감이라 아이가 먼저 집어요', reviewedAt: '11월 20일',
          steps: const ['콩나물을 뚜껑 덮고 데치기', '대파·참기름·소금으로 무치기']),
      MoreMenu(id: 'S03', name: '애호박볶음', role: 'side', method: '볶음', group: '채소',
          ingredients: const [MoreIng('애호박'), MoreIng('양파'), _oil, _salt], status: 'done',
          why: '맵지 않은 채소 반찬이에요', reviewedAt: '11월 19일',
          steps: const ['애호박·양파 채 썰기', '기름 두르고 볶아 소금으로 간하기']),
      MoreMenu(id: 'S04', name: '메추리알 장조림', role: 'side', method: '조림', group: '달걀·두부',
          ingredients: const [MoreIng('메추리알'), _soy, _gar], keep: true, status: 'done',
          why: '미리 만들어 두면 사흘 반찬이 돼요', reviewedAt: '11월 12일',
          steps: const ['메추리알 삶아 껍질 까기', '간장 양념에 졸이기']),
      MoreMenu(id: 'S09', name: '달걀말이', role: 'side', method: '구이·전', group: '달걀·두부',
          ingredients: const [MoreIng('달걀'), MoreIng('당근'), MoreIng('대파'), _oil, _salt], status: 'done',
          why: '단백질을 부드럽게 더해요', reviewedAt: '11월 26일',
          steps: const ['달걀에 다진 채소 섞기', '약불에서 얇게 부쳐 말기']),
      MoreMenu(id: 'S05', name: '감자채볶음', role: 'side', method: '볶음', group: '채소',
          ingredients: const [MoreIng('감자'), MoreIng('당근'), _oil, _salt], why: '부드러워 아이와 같이 먹어요',
          steps: const ['감자·당근 채 썰어 물에 헹구기', '기름에 볶아 소금으로 간하기']),
      MoreMenu(id: 'S06', name: '어묵볶음', role: 'side', method: '볶음', group: '고기·해산물',
          ingredients: const [MoreIng('어묵'), MoreIng('양파'), _soy, _oil], why: '짭조름해 밥반찬으로 좋아요',
          steps: const ['어묵을 한입 크기로 썰기', '양파와 볶다 간장으로 마무리']),
      MoreMenu(id: 'S07', name: '연근조림', role: 'side', method: '조림', group: '채소',
          ingredients: const [MoreIng('연근'), _soy, MoreIng('물엿', pantry: true)], keep: true, why: '미리 만들어 둘 수 있는 반찬이에요',
          steps: const ['연근 껍질 벗겨 얇게 썰기', '데친 뒤 간장·물엿에 졸이기']),
      MoreMenu(id: 'S08', name: '오이무침', role: 'side', method: '나물·무침', group: '채소',
          ingredients: const [MoreIng('오이'), MoreIng('양파'), _chili, _ses], split: 'split', spicy: '고춧가루',
          why: '아이 몫은 고춧가루 없이 덜어요', steps: const ['오이를 소금에 살짝 절이기', '양파와 참기름으로 무치기']),
      MoreMenu(id: 'S10', name: '깍두기', role: 'side', method: '김치', group: '채소',
          ingredients: const [MoreIng('무'), _chili, _gar], keep: true, split: 'pending'),
    ];

/// 검색 분류 탭(#456): 전체 / 한 끼 요리 / 메인 요리 / 국·탕·찌개·전골 / 반찬(김치 포함)
const moreTabs = [
  ('all', '전체'),
  ('one_dish', '한 끼 요리'),
  ('main', '메인 요리'),
  ('soup', '국·탕·찌개·전골'),
  ('side', '반찬'),
];

String moreTabName(String tab) => moreTabs.firstWhere((t) => t.$1 == tab, orElse: () => moreTabs.first).$2;

/// 시연 메뉴의 분류: 국·찌개는 국·탕·찌개·전골, 덮밥은 한 끼 요리, 사이드는 반찬
String _demoCategory(String role, String method) => role == 'side'
    ? 'side'
    : const {'국', '찌개'}.contains(method)
        ? 'soup'
        : method == '덮밥'
            ? 'one_dish'
            : 'main';

const moreMethods = {
  'all': ['국', '찌개', '덮밥', '볶음', '조림', '구이·전', '나물·무침', '김치'],
  'one_dish': <String>[],
  'main': ['볶음', '조림', '구이·전'],
  'soup': ['국', '찌개'],
  'side': ['나물·무침', '볶음', '조림', '구이·전', '김치'],
};

const _mainFilters = {
  '주재료': ['고기', '해산물', '달걀·두부', '채소'],
  '조건': ['검수 완료만'],
};

const moreFilterGroups = {
  'all': _mainFilters,
  'one_dish': _mainFilters,
  'main': _mainFilters,
  'soup': _mainFilters,
  'side': {
    '재료': ['채소', '고기·해산물', '달걀·두부'],
    '조건': ['미리 만들어 두는 반찬', '검수 완료만'],
  },
};

/// 검수 기록(언제 검수했는지)
class MoreReview {
  const MoreReview(this.when);
  final String when;
}

/// 메뉴 담기 흐름의 상태: 탭·검색·필터·바구니·검수 기록
class MenuMoreStore extends ChangeNotifier {
  MenuMoreStore([List<MoreMenu>? menus, this.sideSheet = false]) : menus = menus ?? demoMoreMenus() {
    for (final x in this.menus) {
      if (x.reviewedAt != null) reviews[x.id] = MoreReview(x.reviewedAt!);
    }
  }

  final List<MoreMenu> menus;

  /// 서버 메뉴 API를 쓰는지(로그인 부모). 시연이면 false.
  bool get live => false;

  /// 조리법 칩과 필터 묶음(서버는 서버 분류 값을 쓴다)
  List<String> get methods => moreMethods[tab]!;
  Map<String, List<String>> get filterGroups => moreFilterGroups[tab]!;

  /// 목록 위 한 줄 안내(서버: 기본 메뉴만·분류 전 서버 등)
  String? get notice => null;
  bool get loading => false;
  bool get canLoadMore => false;
  Future<void> loadMore() async {}
  Future<void> retry() async {}

  /// 메뉴가 없을 때 문구(서버: 알레르기 미입력 등 상태별)
  String get emptyText => searching ? '조건에 맞는 메뉴가 없어요' : '메뉴가 없어요';
  String get countText => '${shown.length}개 메뉴${hiddenCount > 0 ? ' · 아이 몫 분리 판정 전 $hiddenCount개는 숨겼어요' : ''}';

  /// 위 묶음(시연: 추천 이유가 있는 검수 메뉴, 서버: 가족 확인을 마친 메뉴)
  bool isTop(MoreMenu x) => x.isRecommended;
  (String, String) get topHead => ('추천 메뉴', '전에 검수한 메뉴 중에서 골랐어요');

  /// 상세(재료) 준비. 시연 데이터는 이미 있다.
  Future<void> ensureDetail(MoreMenu x) async {}

  /// 이 메뉴의 확인 사유(서버 needs_confirmation). 시연 메뉴는 없다.
  List<String> needsOf(MoreMenu x) => const [];

  RecipeGuide recipeGuide(MoreMenu menu) => RecipeGuide(
        steps: [for (final step in menu.steps) RecipeGuideStep(step)],
      );

  /// 서버가 만든 단계 음성. 시연 메뉴는 없다(기기 목소리로 읽는다).
  RecipeStepAudio? stepAudio(MoreMenu menu) => null;

  /// 검수를 저장한다. 실패하면 안내 문구, 성공하면 null.
  Future<String?> confirm(MoreMenu x) async {
    markReviewed(x);
    return null;
  }

  /// 조건이 바뀌었다(서버는 목록을 다시 받는다)
  @protected
  void conditionsChanged() => notifyListeners();

  /// 메인을 담을 때 '어울리는 사이드' 시트를 자동으로 열지. 기본은 끔:
  /// 12/14 제출 시연에서 반찬 담기는 후속으로 둔다(#339 R5 결정 3번). 제출 뒤 #349 흐름에 맞춰 다시 켠다.
  final bool sideSheet;
  final Map<String, MoreReview> reviews = {};
  final List<String> basket = [];
  String tab = 'all';
  String? method;
  final Map<String, List<String>> filters = {};
  String query = '';

  /// 바구니에 담을 때마다 늘어 버튼을 한 번 튀게 한다
  int bump = 0;

  /// 마지막으로 사이드를 추천한 메인과 그 목록(같은 메인이면 다시 열어도 같은 목록)
  String? sideFor;
  List<String> sideList = [];

  MoreMenu byId(String id) => menus.firstWhere((x) => x.id == id);
  bool inBasket(MoreMenu x) => basket.contains(x.id);
  List<MoreMenu> get basketItems => [for (final id in basket) byId(id)];
  int get filterCount => filters.values.fold(0, (a, s) => a + s.length);

  void setTab(String t) {
    if (t == tab) return;
    tab = t;
    method = null;
    filters.clear();
    query = '';
    conditionsChanged();
  }

  void setQuery(String q) {
    query = q;
    conditionsChanged();
  }

  /// 분류 탭 결과가 없을 때 '전체'로 옮기는 안내(#456). 검색어·조리법·같은 이름의 필터는 그대로 둔다.
  /// 결과가 없는 이유가 가족 조건·오류면(모든 탭이 같음) 안내하지 않는다.
  String? get allHint {
    if (tab == 'all' || loading || shown.isNotEmpty || !searching || !emptyBySearch) return null;
    return '전체에서도 찾아볼 수 있어요';
  }

  /// 결과가 없는 이유가 검색 조건뿐인지(서버 오류·가족 조건이 아님)
  bool get emptyBySearch => true;

  /// 검색 조건을 들고 다른 탭으로 옮긴다
  void moveTab(String t) {
    if (t == tab) return;
    final keepMethod = method;
    final keep = [for (final vs in filters.values) ...vs];
    tab = t;
    method = keepMethod != null && methods.contains(keepMethod) ? keepMethod : null;
    filters.clear();
    for (final e in filterGroups.entries) {
      final vs = [for (final v in e.value) if (keep.contains(v)) v];
      if (vs.isNotEmpty) filters[e.key] = vs;
    }
    conditionsChanged();
  }

  void toggleMethod(String? v) {
    method = v != null && method == v ? null : v;
    conditionsChanged();
  }

  void toggleFilter(String group, String v) {
    final s = filters[group] ??= [];
    s.contains(v) ? s.remove(v) : s.add(v);
    conditionsChanged();
  }

  void clearFilters() {
    filters.clear();
    conditionsChanged();
  }

  /// 한 묶음(예: 주재료)만 비운다: 묶음별 필터 시트의 '초기화'
  void clearGroup(String group) {
    filters.remove(group);
    conditionsChanged();
  }

  bool _match(MoreMenu x) {
    final q = query.trim();
    if (q.isNotEmpty && !x.name.contains(q) && !x.ingredients.any((i) => i.name.contains(q))) return false;
    if (method != null && x.method != method) return false;
    for (final vs in filters.values) {
      if (vs.isEmpty) continue;
      final ok = vs.any((v) => switch (v) {
            '검수 완료만' => x.status == 'done',
            '미리 만들어 두는 반찬' => x.keep,
            _ => x.group == v,
          });
      if (!ok) return false;
    }
    return true;
  }

  List<MoreMenu> get _inTab => tab == 'all' ? [...menus] : menus.where((x) => x.category == tab).toList();
  int get hiddenCount => _inTab.where((x) => x.split == 'pending').length;
  List<MoreMenu> get shown => _inTab.where((x) => x.split != 'pending' && _match(x)).toList();
  bool get searching => query.trim().isNotEmpty || method != null || filterCount > 0;

  /// 검수 완료 메뉴만 담는다. 담았으면 true.
  bool add(MoreMenu x) {
    if (inBasket(x) || x.status != 'done') return false;
    basket.add(x.id);
    bump++;
    notifyListeners();
    return true;
  }

  void remove(String id) {
    basket.remove(id);
    notifyListeners();
  }

  /// 오늘은 제외: 바구니에서도 뺀다
  void exclude(MoreMenu x) {
    x.status = 'ex';
    basket.remove(x.id);
    notifyListeners();
  }

  void markReviewed(MoreMenu x) {
    x.status = 'done';
    reviews[x.id] = const MoreReview('방금');
    notifyListeners();
  }

  /// 메인에 어울리는 사이드(검수 완료 먼저, 최대 3개)
  List<MoreMenu> sidesFor(MoreMenu main) {
    if (sideList.isEmpty || sideFor != main.id) {
      final hasSoup = basketItems.any((x) => x.method == '국');
      final list = menus
          .where((x) => x.role == 'side' && x.split != 'pending' && x.status != 'ex' && !inBasket(x) && !(hasSoup && x.method == '국'))
          .toList();
      // 검수 완료 먼저, 같은 묶음 안에서는 원래 순서(안정 정렬)
      final ordered = [...list.where((x) => x.status == 'done'), ...list.where((x) => x.status != 'done')];
      sideList = [for (final x in ordered.take(3)) x.id];
      sideFor = main.id;
    }
    return [for (final id in sideList) byId(id)];
  }

  void resetSides() => sideList = [];

  void notify() => notifyListeners();
}
