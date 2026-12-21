// '추천 메뉴 더 보기'의 서버 메뉴 저장소(로그인 부모). 화면은 시연과 같고 메뉴만 #336 메뉴 API에서 받는다.
// - 탭·조리법·재료·밑반찬 조건은 서버가 거른다. '검수 완료만'은 받은 목록 안에서 거른다(서버 조건 없음).
// - 검수 = 가족 확인. 서버가 저장할 수 있으면(can_confirm) 저장하고, 제품 표시 확인이 남은 메뉴는
//   부모가 화면에서 직접 확인했다고 눌러야 이번만 담는다(저장되지 않음). 기획서 21·22쪽: 미확인은 부모 확인 후.
// - 분류 조건을 모르는 이전 서버(422 VALIDATION_ERROR)는 메인·사이드 구분 없이 검색어만 보낸다.
//   운영 서버가 #336 메뉴 분류 필터를 포함한 develop 배포본(main)으로 바뀌면 이 대응 경로(_legacy)를 지운다(#360 리뷰, #110).
// - 요리 화면은 재료·분량과 같은 상세 응답에서 검수된 조리 단계를 읽는다.
import 'dart:async';

import '../../core/api.dart';
import '../../data/menu_api.dart';
import '../../data/oneeat_api.dart';
import '../../data/recipe_guide.dart';
import 'menu_more_data.dart';
import 'recipe_voice_audio.dart';

// 분류별 조리법 칩: 서버 메뉴 데이터에서 그 분류에 실제로 있는 조리법만 둔다('기타' 제외, #456).
const _liveMethods = {
  'all': ['국·탕', '찌개·전골', '볶음', '조림', '구이·전', '무침·나물', '찜'],
  'one_dish': ['볶음', '구이·전', '찜', '무침·나물', '국·탕'],
  'main': ['구이·전', '찜', '볶음', '조림', '무침·나물'],
  'soup': ['국·탕', '찌개·전골'],
  'side': ['무침·나물', '볶음', '구이·전', '찜', '조림'],
};

const _liveMain = {
  '주재료': ['고기', '해산물', '달걀·두부', '채소'],
  '조건': ['검수 완료만'],
};

const _liveFilters = {
  'all': _liveMain,
  'one_dish': _liveMain,
  'main': _liveMain,
  'soup': _liveMain,
  'side': {
    '재료': ['채소', '고기', '해산물', '달걀·두부'],
    '조건': ['미리 만들어 두는 반찬', '검수 완료만'],
  },
};

/// 서버 메뉴 한 개의 확인용 정보
class _Meta {
  _Meta(this.item);
  final LiveMenuItem item;
  LiveMenuDetail? detail;
  Future<void>? loading;
}

class LiveMenuStore extends MenuMoreStore {
  LiveMenuStore(this.api, this.hid, {this.debounce = const Duration(milliseconds: 300)}) : super(<MoreMenu>[]) {
    _fetch();
  }

  final OneEatApi api;
  final String hid;
  final Duration debounce;

  /// 지금까지 받은 메뉴(탭을 바꿔도 바구니의 메뉴를 찾을 수 있게 남긴다)
  final Map<String, MoreMenu> _known = {};
  final Map<String, _Meta> _meta = {};

  bool _loading = false;
  bool _legacy = false;
  String? _status;
  String? _error;
  int _total = 0;
  int? _next;
  bool _seedOnly = false;
  int _gen = 0;
  Timer? _timer;
  bool _dead = false;

  @override
  bool get live => true;

  /// 분류 조건을 모르는 이전 서버인지(테스트·안내용)
  bool get legacy => _legacy;

  @override
  List<String> get methods => _legacy ? const [] : _liveMethods[tab]!;

  @override
  Map<String, List<String>> get filterGroups => _legacy ? const {'조건': ['검수 완료만']} : _liveFilters[tab]!;

  @override
  bool get loading => _loading;

  @override
  bool get canLoadMore => !_loading && _error == null && _next != null;

  @override
  String? get notice {
    if (_legacy) return '서버 업데이트 전이라 분류 없이 모든 메뉴를 보여 드려요';
    if (_seedOnly) return '가족 제외 재료가 있어 팀이 검수한 기본 메뉴만 보여 드려요';
    return null;
  }

  @override
  bool get emptyBySearch =>
      _error == null && !const {'allergy_status_missing', 'allergy_unresolved', 'conditions_invalid'}.contains(_status);

  @override
  String get emptyText {
    if (_loading) return '메뉴를 불러오고 있어요';
    if (_error != null) return _error!;
    return switch (_status) {
      'allergy_status_missing' => '알레르기 정보를 먼저 입력해 주세요. 입력 전에는 메뉴를 보여 드리지 않아요',
      'allergy_unresolved' => '확인이 필요한 알레르기 재료가 있어요. 프로필에서 먼저 확인해 주세요',
      'conditions_invalid' => '가족 조건을 다시 확인해 주세요',
      'excluded' => '가족 조건(알레르기·제외 재료)에 맞는 메뉴가 없어요',
      'no_menu' => '아직 보여 드릴 메뉴가 없어요',
      _ => searching ? '조건에 맞는 메뉴가 없어요' : '메뉴가 없어요',
    };
  }

  bool get _checkedOnly => filters.values.any((v) => v.contains('검수 완료만'));

  @override
  String get countText {
    if (_loading && menus.isEmpty) return '메뉴를 불러오고 있어요';
    final n = _checkedOnly ? '불러온 메뉴 중 ${shown.length}개' : '$_total개 메뉴';
    return '$n${hiddenCount > 0 ? ' · 아이 몫 분리 판정 전 $hiddenCount개는 숨겼어요' : ''}';
  }

  @override
  bool isTop(MoreMenu x) => x.status == 'done';

  @override
  (String, String) get topHead => ('확인한 메뉴', '가족 확인을 마쳐 바로 담을 수 있어요');

  @override
  MoreMenu byId(String id) => _known[id]!;

  // 서버가 분류(category)로 거른 목록이다. 이전 서버는 분류 없이 모두 보인다.
  @override
  List<MoreMenu> get shown => [
        for (final x in menus)
          if (x.split != 'pending' && (!_checkedOnly || x.status == 'done')) x,
      ];

  @override
  int get hiddenCount => menus.where((x) => x.split == 'pending').length;

  /// 이 메뉴의 확인 사유(needs_confirmation)
  @override
  List<String> needsOf(MoreMenu x) => _meta[x.id]?.detail?.needs ?? _meta[x.id]?.item.needs ?? const [];

  /// 상세(재료)를 받았는지
  bool hasDetail(MoreMenu x) => _meta[x.id]?.detail != null;

  @override
  RecipeGuide recipeGuide(MoreMenu menu) => _meta[menu.id]?.detail?.recipeGuide ?? const RecipeGuide();

  final Map<String, RecipeStepAudio> _stepAudio = {};

  /// 서버가 Gemini로 만든 단계 음성(상세를 받은 메뉴만). 같은 메뉴·버전은 한 번 만든 것을 다시 쓴다.
  @override
  RecipeStepAudio? stepAudio(MoreMenu menu) {
    final detail = _meta[menu.id]?.detail;
    if (detail == null || detail.recipeGuide.steps.isEmpty) return null;
    return _stepAudio.putIfAbsent(
      '${menu.id}@${detail.version}',
      () => ServerRecipeStepAudio(api.c, hid, menu.id, detail.version),
    );
  }

  /// 서버에 가족 확인을 저장할 수 있는지(상세를 받은 뒤에만 안다)
  bool canSave(MoreMenu x) => _meta[x.id]?.detail?.canConfirm ?? false;

  @override
  void conditionsChanged() {
    notifyListeners();
    _timer?.cancel();
    _timer = Timer(debounce, _fetch);
  }

  @override
  Future<void> retry() => _fetch();

  @override
  Future<void> loadMore() => _fetch(more: true);

  MenuQuery _query({required int offset}) {
    final ing = [for (final e in filters.entries) if (e.key != '조건') ...e.value];
    return MenuQuery(
      q: query,
      category: tab == 'all' ? null : tab,
      cookingMethod: method,
      mainIngredients: ing,
      keep: (filters['조건'] ?? const []).contains('미리 만들어 두는 반찬') ? true : null,
      offset: offset,
      legacy: _legacy,
    );
  }

  Future<void> _fetch({bool more = false}) async {
    _timer?.cancel();
    final gen = ++_gen;
    _loading = true;
    _error = null;
    if (!more) {
      menus.clear();
      _total = 0;
      _next = null;
    }
    notifyListeners();
    try {
      final r = await api.menuList(hid, _query(offset: more ? (_next ?? 0) : 0));
      if (gen != _gen) return;
      _status = r.status;
      _total = r.total;
      _next = r.nextOffset;
      _seedOnly = r.seedOnly;
      menus.addAll([for (final it in r.items) _adopt(it)]);
    } on ApiException catch (e) {
      if (gen != _gen) return;
      if (!_legacy && e.status == 422 && e.code == 'VALIDATION_ERROR') {
        // 분류 조건을 모르는 서버: 조건을 비우고 검색어로만 다시 받는다
        _legacy = true;
        method = null;
        filters.removeWhere((k, _) => k != '조건');
        return _fetch(more: false);
      }
      _error = e.status == 403 ? '메뉴는 부모만 볼 수 있어요' : e.userMessage;
    } finally {
      if (gen == _gen) {
        _loading = false;
        notifyListeners();
      }
    }
  }

  MoreMenu _adopt(LiveMenuItem it) {
    final old = _known[it.id];
    final oldMeta = _meta[it.id];
    final sameVersion = oldMeta != null && oldMeta.item.version == it.version;
    final role = it.course ?? (it.role == 'side' || it.role == 'kimchi' ? 'side' : 'main');
    final x = MoreMenu(
      id: it.id,
      name: it.name,
      role: role,
      // 분류 탭(#456): 서버 메뉴 종류. 김치는 반찬, 모르면 시연과 같은 규칙으로 나눈다
      category: switch (it.role) {
        'one_dish' || 'main' || 'soup' || 'side' => it.role,
        'kimchi' => 'side',
        _ => null,
      },
      method: it.cookingMethod ?? '',
      group: it.mainIngredient ?? it.foodGroup ?? '',
      ingredients: sameVersion ? old!.ingredients : const [],
      // 오늘은 제외·이번만 확인은 이 화면을 여는 동안 유지한다
      status: old != null && sameVersion && (old.status == 'ex' || old.status == 'done')
          ? old.status
          : it.confirmation.status == 'confirmed'
              ? 'done'
              : 'before',
      split: it.childSplit,
      keep: it.keep,
    );
    if (x.status == 'done' && !reviews.containsKey(x.id)) reviews[x.id] = const MoreReview('');
    _known[it.id] = x;
    final m = _meta[it.id] = _Meta(it);
    if (sameVersion) m.detail = oldMeta.detail;
    // 바구니의 같은 메뉴도 새 객체로 바뀐다(byId가 _known을 본다)
    return x;
  }

  @override
  Future<void> ensureDetail(MoreMenu x) {
    final m = _meta[x.id];
    if (m == null || m.detail != null) return Future.value();
    return m.loading ??= _loadDetail(x, m);
  }

  Future<void> _loadDetail(MoreMenu x, _Meta m) async {
    try {
      final d = await api.menuDetail(hid, x.id, m.item.version);
      if (_dead) return;
      m.detail = d;
      x.ingredients = [
        for (final g in d.ingredients)
          MoreIng(
            g.name,
            pantry: g.pantry,
            amount: g.displayAmount ?? g.amount,
            check: g.checkAllergens,
            labelCheck: d.productChecks.contains(g.id),
          ),
      ];
      notifyListeners();
    } finally {
      m.loading = null;
    }
  }

  /// 서버에 저장할 수 있으면 저장한다. 제품 표시 확인이 남은 메뉴는 화면이 부모 확인을 받은 뒤
  /// [confirmHere]로 이번만 담는다.
  @override
  Future<String?> confirm(MoreMenu x) async {
    try {
      await ensureDetail(x);
    } on ApiException catch (e) {
      return e.status == 409 ? '메뉴 정보가 바뀌었어요. 목록을 새로 불러올게요' : e.userMessage;
    }
    final m = _meta[x.id]!;
    final d = m.detail!;
    if (!d.canConfirm) return '제품 표시 확인이 남아 있어 가족 메뉴로 저장할 수 없어요';
    try {
      final c = await api.confirmMenu(hid, x.id, d);
      if (c.status == 'confirmed') {
        markReviewed(x);
        return null;
      }
      return '가족 확인을 저장하지 못했어요. 다시 시도해 주세요';
    } on ApiException catch (e) {
      if (e.code == 'VERSION_CONFLICT') {
        unawaited(_fetch());
        return '메뉴나 가족 조건이 바뀌었어요. 목록을 새로 불러올게요';
      }
      if (e.code == 'MENU_CONFIRMATION_UNRESOLVED') return '제품 표시 확인이 남아 있어 가족 메뉴로 저장할 수 없어요';
      return e.userMessage;
    }
  }

  /// 부모가 화면에서 제품 표시를 확인했다: 이번에만 담을 수 있게 한다(서버에는 저장하지 않는다).
  void confirmHere(MoreMenu x) {
    x.status = 'done';
    reviews[x.id] = const MoreReview('이번만');
    notifyListeners();
  }

  @override
  void dispose() {
    _timer?.cancel();
    _gen++;
    _dead = true;
    super.dispose();
  }
}
