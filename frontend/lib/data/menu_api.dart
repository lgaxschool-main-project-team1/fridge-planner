// 가족 메뉴 목록·상세·가족 확인(#336 서버 메뉴 API). 부모만 부른다(구성원은 403).
// #349의 menus()·menuRecipe()와 겹치지 않게 OneEatApi 확장으로 둔다.
import '../core/api.dart';
import 'ingredient_names.dart';
import 'models.dart';
import 'oneeat_api.dart';
import 'recipe_guide.dart';

/// 목록 조건. 같은 묶음 안 여러 값은 OR, 묶음끼리는 AND(서버 규칙).
class MenuQuery {
  const MenuQuery({
    this.q = '',
    this.course,
    this.category,
    this.cookingMethod,
    this.mainIngredients = const [],
    this.keep,
    this.offset = 0,
    this.limit = 30,
    this.legacy = false,
  });
  final String q;

  /// main | side
  final String? course;

  /// 검색 분류(#456): one_dish | main | soup | side. 전체면 null(보내지 않는다).
  final String? category;
  final String? cookingMethod;
  final List<String> mainIngredients;
  final bool? keep;
  final int offset;
  final int limit;

  /// 분류 조건(course 등)을 모르는 서버: 검색어와 쪽만 보낸다.
  final bool legacy;

  /// 같은 이름을 여러 번 보내야 해서(main_ingredient=a&main_ingredient=b) 경로에 직접 붙인다.
  String get queryString => Uri(queryParameters: <String, dynamic>{
        if (q.trim().isNotEmpty) 'q': q.trim(),
        if (!legacy && course != null) 'course': course,
        if (!legacy && category != null) 'category': category,
        if (!legacy && cookingMethod != null) 'cooking_method': [cookingMethod!],
        if (!legacy && mainIngredients.isNotEmpty) 'main_ingredient': mainIngredients,
        if (!legacy && keep != null) 'keep': '$keep',
        'offset': '$offset',
        'limit': '$limit',
      }).query;
}

class MenuConfirmation {
  const MenuConfirmation(this.status, this.version);
  factory MenuConfirmation.fromJson(Json? j) =>
      MenuConfirmation('${j?['status'] ?? 'not_confirmed'}', (j?['version'] as num?)?.toInt() ?? 0);

  /// confirmed | not_confirmed | reconfirm_required
  final String status;
  final int version;
}

/// 목록 한 줄(ReviewedMenu)
class LiveMenuItem {
  LiveMenuItem.fromJson(Json j)
      : id = '${j['menu_id']}',
        version = (j['version'] as num?)?.toInt() ?? 1,
        name = '${j['name']}',
        foodGroup = j['main_food_group'] as String?,
        childSplit = '${j['child_split'] ?? 'together'}',
        course = j['course'] as String?,
        role = j['role'] as String?,
        cookingMethod = j['cooking_method'] as String?,
        mainIngredient = j['main_ingredient'] as String?,
        keep = j['keep'] == true,
        needs = [for (final c in (j['needs_confirmation'] as List? ?? const [])) '$c'],
        confirmation = MenuConfirmation.fromJson(j['confirmation'] as Json?);

  final String id;
  final int version;
  final String name;
  final String? foodGroup;
  final String childSplit;
  final String? course;
  final String? role;
  final String? cookingMethod;
  final String? mainIngredient;
  final bool keep;
  final List<String> needs;
  final MenuConfirmation confirmation;
}

class LiveMenuList {
  LiveMenuList.fromJson(Json j)
      : status = '${j['status']}',
        total = (j['total'] as num?)?.toInt() ?? 0,
        nextOffset = (j['next_offset'] as num?)?.toInt(),
        seedOnly = j['catalog_scope'] == 'seed_only',
        items = [
          for (final x in (j['items'] as List? ?? const []))
            if (x is Map) LiveMenuItem.fromJson(Json.from(x)),
        ];

  /// ok | no_menu | excluded | not_found | allergy_status_missing | allergy_unresolved | conditions_invalid
  final String status;
  final int total;
  final int? nextOffset;

  /// 가족 제외 재료가 있어 기본(시드) 메뉴만 보여 준 목록
  final bool seedOnly;
  final List<LiveMenuItem> items;
}

class LiveIngredient {
  LiveIngredient.fromJson(Json j)
      : id = '${j['ingredient_id']}',
        name = ingredientLabel(j['ingredient_id'], j['name']),
        displayAmount = j['display_amount'] as String?,
        amount = _amount(j),
        pantry = j['pantry'] == true,
        checkAllergens = [for (final c in (j['check_allergens'] as List? ?? const [])) '$c'];

  final String id;
  final String name;
  final String? displayAmount;
  final String? amount;
  final bool pantry;

  /// 제품에 따라 들어 있을 수 있는 알레르기 재료(제품 표시에서 확인할 것)
  final List<String> checkAllergens;

  static String? _amount(Json j) {
    final a = j['amount'];
    if (a is! Map) return const {'약간', '적당량'}.contains(j['unit']) ? j['unit'] as String : null;
    String n(Object? v) {
      final d = (v as num?)?.toDouble() ?? 0;
      return d == d.roundToDouble() ? '${d.toInt()}' : '$d';
    }

    final lo = n(a['min']), hi = n(a['max']);
    return '${lo == hi ? lo : '$lo~$hi'}${j['unit'] ?? ''}';
  }
}

/// 상세(ReviewedMenuDetail): 재료·조리 단계와 확인에 필요한 버전
class LiveMenuDetail {
  LiveMenuDetail.fromJson(Json j)
      : version = (j['version'] as num?)?.toInt() ?? 1,
        profileVersion = (j['profile_version'] as num?)?.toInt() ?? 0,
        canConfirm = j['can_confirm'] == true,
        needs = [for (final c in (j['needs_confirmation'] as List? ?? const [])) '$c'],
        confirmation = MenuConfirmation.fromJson(j['confirmation'] as Json?),
        ingredients = [
          for (final x in (j['ingredients'] as List? ?? const []))
            if (x is Map) LiveIngredient.fromJson(Json.from(x)),
        ],
        recipeGuide = RecipeGuide.fromJson(j),
        productChecks = {
          for (final x in (j['product_checks'] as List? ?? const []))
            if (x is Map) '${x['ingredient_id']}',
        };

  final int version;
  final int profileVersion;
  final bool canConfirm;
  final List<String> needs;
  final MenuConfirmation confirmation;
  final List<LiveIngredient> ingredients;
  final RecipeGuide recipeGuide;

  /// 제품 표시를 확인해야 하는 재료 ID
  final Set<String> productChecks;
}

extension MenuApi on OneEatApi {
  Future<LiveMenuList> menuList(String hid, MenuQuery query) async =>
      LiveMenuList.fromJson(Json.from(await c.get('/v1/households/$hid/menus?${query.queryString}') as Map));

  Future<LiveMenuDetail> menuDetail(String hid, String menuId, int version) async =>
      LiveMenuDetail.fromJson(await menuRecipe(hid, menuId, version));

  /// 가족 확인 저장. 제품 표시 확인이 남은 메뉴는 서버가 422 MENU_CONFIRMATION_UNRESOLVED로 거절한다.
  /// 같은 확인(메뉴·버전·가족 조건 버전)의 재시도는 같은 요청 키를 쓴다.
  Future<MenuConfirmation> confirmMenu(String hid, String menuId, LiveMenuDetail d) async {
    final action = 'menu-confirm:$hid:$menuId:${d.version}:${d.profileVersion}:${d.confirmation.version}';
    final body = {
      'menu_version': d.version,
      'expected_profile_version': d.profileVersion,
      'expected_version': d.confirmation.version,
      'product_answers': const <Object>[],
    };
    try {
      final j = await c.put('/v1/households/$hid/menus/$menuId/confirmation', body: body, idem: keys.keyFor(action));
      keys.done(action);
      return MenuConfirmation.fromJson((j as Map)['confirmation'] as Json?);
    } on ApiException catch (e) {
      if (!e.retryable) keys.done(action);
      rethrow;
    }
  }
}
