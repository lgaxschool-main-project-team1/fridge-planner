import 'dart:io';

import '../../core/api.dart';
import '../job_backend.dart';
import '../models.dart';
import 'demo_data.dart';

/// 시연 후보의 냉장고 재고 요약(서버 `stock_summary` 형식, #464).
const _demoStock = [
  {'have': 3, 'total': 3, 'missing_names': <String>[], 'unknown_count': 0},
  {'have': 4, 'total': 5, 'missing_names': ['브로콜리'], 'unknown_count': 0},
  {'have': 2, 'total': 4, 'missing_names': ['두부'], 'unknown_count': 1},
];

/// 시연 모드 작업 시뮬레이터. 서버 계약(state §5~7)의 대기 종류·필드·버전·오류를 그대로 흉내 낸다.
/// 결과는 Mock이며 서버에 저장되지 않는다(화면에 '시연용 예시' 표시).
class DemoJobBackend implements JobBackend, ChallengeSkipStart {
  DemoJobBackend();

  final Map<String, _Job> _jobs = {};
  final Map<String, DinnerPlanDetail> _plans = {};
  int _seq = 0;

  @override
  bool get isMock => true;

  String _id(String p) => '$p-${++_seq}';

  @override
  Future<String> startDinner(String mealDate) => _startDinner(mealDate, skip: false);

  /// 서버처럼 이 저녁만 도전 없이 추천하고 choose_menu에 skipped를 싣는다(R2 #235).
  @override
  Future<String> startDinnerSkippingChallenge(String mealDate) => _startDinner(mealDate, skip: true);

  Future<String> _startDinner(String mealDate, {required bool skip}) async {
    await _lag();
    final j = _Job(_id('demo-job'), 'dinner_plan', mealDate)
      ..readyAt = DateTime.now().add(const Duration(milliseconds: 1300))
      ..skipChallenge = skip;
    _jobs[j.id] = j;
    j.next = () => j.wait('choose_menu', {
          'challenge_status': skip ? {'status': 'skipped'} : {'status': 'keep', 'vegetable': '브로콜리'},
          'options': [
            for (var i = 0; i < demoMenus.length; i++)
              {
                'candidate_id': 'cand-$i',
                'name': demoMenus[i].name,
                'is_new': demoMenus[i].isNew,
                'child_tip': demoMenus[i].childTip,
                'main_food_group': demoMenus[i].group,
                'family_confirmed': true,
                // 시연용 냉장고 재고 요약(#459): 1순위는 모두 있고, 나머지는 냉장고에 없는 재료·확인 안 한 재료를 보인다.
                if (i < _demoStock.length) 'stock_summary': _demoStock[i],
              }
          ],
          'cannot_cook_option': true,
          'lunch_food_groups': demoLunchGroups,
        });
    return j.id;
  }

  @override
  Future<JobSnapshot> job(String jobId) async {
    await _lag(120);
    final j = _jobs[jobId];
    if (j == null) throw ApiException(404, code: 'JOB_NOT_FOUND', message: '작업을 찾을 수 없어요.');
    j.tick();
    return j.snap();
  }

  @override
  Future<JobSnapshot> respond(JobSnapshot snap, String type, Json data) async {
    await _lag(350);
    final j = _jobs[snap.jobId]!;
    if (j.status != 'needs_input' || j.version != snap.version) {
      throw ApiException(409, code: 'VERSION_CONFLICT', message: '최신 상태를 다시 조회해 주세요.');
    }
    if (type != j.pending!['type']) {
      throw ApiException(422, code: 'INVALID_JOB_RESPONSE', message: '지금 받을 수 없는 응답이에요.');
    }
    final p = j.pending!;
    j.status = 'running';
    j.version++;
    j.pending = null;
    j.readyAt = DateTime.now().add(const Duration(milliseconds: 900));
    j.next = j.graph == 'meal_record' ? _mealStep(j, type, data) : _dinnerStep(j, type, data, p);
    return j.snap();
  }

  void Function() _dinnerStep(_Job j, String type, Json data, Json pending) {
    switch (type) {
      case 'choose_menu':
        if (data['cannot_cook'] == true) {
          return () => j.wait('choose_substitute', {'product': _product});
        }
        final idx = int.parse('${data['candidate_id']}'.split('-').last);
        j.menu = demoMenus[idx];
        return () => _askPhoto(j);
      case 'choose_substitute':
        if (data['accepted'] != true) return () => j.finish('rejected', {'status': 'rejected'});
        return () => j.wait('approve_substitute', {'product': _product});
      case 'approve_substitute':
        if (data['approved'] != true) return () => j.finish('rejected', {'status': 'rejected'});
        return () {
          final planId = _id('demo-plan');
          _plans[planId] = _detail(planId, j, substitute: true);
          j.finish('substitute', {'status': 'substitute', 'plan_id': planId, 'accepted': true, 'product': _product});
        };
      case 'submit_fridge_image':
        j.photoTaken = true;
        for (final ing in j.menu!.ingredients) {
          if (!ing.manual && ing.seen) j.presence[ing.id] = true;
        }
        return () => _askIngredients(j, finalAsk: false);
      case 'confirm_ingredients':
        for (final it in (data['items'] as List).cast<Map>()) {
          final id = '${it['ingredient_id']}';
          if (it['without'] == true) {
            j.without.add(id);
          } else {
            j.presence[id] = it['present'] == true;
          }
        }
        final missing = j.menu!.ingredients.where((i) => j.presence[i.id] == false || j.without.contains(i.id)).toList();
        if (missing.isNotEmpty && !j.shopping) return () => _askAlternative(j, missing);
        return () => _afterSettled(j);
      case 'choose_alternative':
        final opt = data['option_id'];
        if (opt == null) return () => j.finish('held', {'status': 'held', 'reason': 'alternative_declined'});
        if (opt == 'shop') {
          j.shopping = true;
          return () => _afterSettled(j);
        }
        j.menu = demoAlternative;
        return () {
          final unsettled = j.menu!.ingredients.where((i) => j.presence[i.id] == null).toList();
          if (unsettled.isEmpty) return _afterSettled(j);
          _askIngredients(j, finalAsk: true, only: unsettled);
        };
      case 'resolve_ingredients':
        j.resolved = true;
        final items = (data['items'] as List).cast<Map>();
        for (final it in items) {
          final shown = ((pending['items'] as List).cast<Map>())
              .firstWhere((p) => p['ingredient_id'] == it['ingredient_id'])['checks'] as List;
          final shownCheck = shown.first as Map;
          if (it['resolution'] == 'label_checked_ok' &&
              (shownCheck['product_id'] != it['product_id'] || shownCheck['label_hash'] != it['label_hash'])) {
            // 서버는 선점 전 422로 거절하지만 시연에서는 보류로 단순화
            return () => j.finish('held', {'status': 'held', 'reason': 'needs_confirmation'});
          }
        }
        if (items.any((i) => i['resolution'] == 'unresolved')) {
          return () => j.finish('held', {'status': 'held', 'reason': 'needs_confirmation'});
        }
        if (items.any((i) => i['resolution'] == 'exclude')) {
          j.excluded.addAll(items.where((i) => i['resolution'] == 'exclude').map((i) => '${i['ingredient_id']}'));
          return () => _askAlternative(j, const []);
        }
        return () => _askApprove(j);
      case 'approve_plan':
        if (data['approved'] != true) return () => j.finish('rejected', {'status': 'rejected'});
        return () {
          final planId = _id('demo-plan');
          final jobs = [for (final k in demoKids) _startMeal(planId, k.id, j.menu!, skipChallenge: j.skipChallenge)];
          final detail = _detail(planId, j, mealJobs: jobs);
          _plans[planId] = detail;
          j.finish('approved', {
            'status': 'approved',
            'plan_id': planId,
            'version': 1,
            'child_tip': j.menu!.childTip,
            'to_buy': detail.toBuy,
            'meal_record_jobs': [for (final m in jobs) {'child_id': m.$1, 'job_id': m.$2}],
          });
        };
    }
    throw ApiException(422, code: 'INVALID_JOB_RESPONSE');
  }

  void _askPhoto(_Job j) {
    j.wait('submit_fridge_image', {
      'target': 'fridge',
      'required': [
        for (final i in j.menu!.ingredients)
          if (!i.manual) {'ingredient_id': i.id, 'name': i.name}
      ],
      'retake_target': null,
      'reason': null,
      'retake_count': 0,
    });
  }

  void _askIngredients(_Job j, {required bool finalAsk, List<DemoIngredient>? only}) {
    final list = only ?? j.menu!.ingredients.where((i) => j.presence[i.id] == null && !j.without.contains(i.id)).toList();
    if (list.isEmpty) return _afterSettled(j);
    j.wait('confirm_ingredients', {
      'final': finalAsk,
      'items': [
        for (final i in list)
          {
            'ingredient_id': i.id,
            'name': i.name,
            'source': i.manual ? 'manual' : 'photo',
            'pantry': i.pantry,
            'status': i.manual ? null : (i.zone != null ? 'uncertain' : 'not_seen'),
            'retake_hint': {'fridge_zone': i.zone, 'frame_region': null},
          }
      ],
    });
  }

  void _askAlternative(_Job j, List<DemoIngredient> missing) {
    // 장보기는 '없어요'로 확인한 재료만(‘이 재료 없이’는 구매 대상이 아님), 현재 메뉴는 대체 후보에서 뺀다.
    final buy = [for (final m in missing) if (j.presence[m.id] == false && !j.without.contains(m.id)) m];
    final offerMenu = j.menu!.id != demoAlternative.id;
    if (!offerMenu && buy.isEmpty) {
      j.finish('held', {'status': 'held', 'reason': 'no_safe_menu'});
      return;
    }
    j.wait('choose_alternative', {
      'options': [
        if (offerMenu) {
          'id': 'menu:${demoAlternative.id}',
          'type': 'menu',
          'menu_id': demoAlternative.id,
          'name': demoAlternative.name,
          'is_new': true,
          'child_tip': demoAlternative.childTip,
          'main_food_group': demoAlternative.group,
          'family_confirmed': true,
          'ask_count': demoAlternative.ingredients.where((i) => j.presence[i.id] == null).length,
        },
        if (buy.isNotEmpty) {'id': 'shop', 'type': 'shopping', 'items': [for (final m in buy) m.id]},
      ],
    });
  }

  void _afterSettled(_Job j) {
    final needsLabel = j.menu!.ingredients.any((i) => i.id == 'soy_sauce') && !j.resolved && !j.excluded.contains('soy_sauce');
    if (needsLabel) {
      j.wait('resolve_ingredients', {
        'items': [
          {
            'ingredient_id': 'soy_sauce',
            'name': '간장',
            'checks': [
              {'type': 'label_unchecked', 'product_id': 'mock:soy_sauce', 'label_hash': 'demo-hash-soy-v1', 'check_allergens': ['밀']},
            ],
            'allowed': ['label_checked_ok', 'exclude', 'unresolved'],
          }
        ],
      });
      return;
    }
    _askApprove(j);
  }

  void _askApprove(_Job j) {
    j.wait('approve_plan', {
      'menu': {'menu_id': j.menu!.id, 'name': j.menu!.name, 'child_tip': j.menu!.childTip},
      'ingredients': [for (final i in _ingredients(j)) _ingJson(i)],
      'basis_servings': {'adult': 2, 'child': 2},
      'adult_goal': null,
      'servings_changed': false,
    });
  }

  List<PlanIngredient> _ingredients(_Job j) => [
        for (final i in j.menu!.ingredients)
          if (!j.excluded.contains(i.id) && !j.without.contains(i.id))
            PlanIngredient(i.id, i.name, i.unit, i.min, i.max, j.presence[i.id], j.presence[i.id] == false),
      ];

  Json _ingJson(PlanIngredient i) => {
        'ingredient_id': i.id,
        'name': i.name,
        'unit': i.unit,
        'need_min': i.needMin,
        'need_max': i.needMax,
        'to_buy': i.toBuy,
      };

  DinnerPlanDetail _detail(String planId, _Job j, {bool substitute = false, List<(String, String)> mealJobs = const []}) {
    final ings = substitute ? null : _ingredients(j);
    return DinnerPlanDetail(
      planId: planId,
      mealDate: j.mealDate,
      version: 1,
      status: substitute ? 'substitute' : 'approved',
      menuName: substitute ? '${_product['name']}' : j.menu!.name,
      approvedAt: DateTime.now().toUtc(),
      approvedBy: 'demo-parent',
      checks: substitute ? const [] : [for (final i in j.menu!.ingredients) (i.id, j.presence[i.id], j.without.contains(i.id))],
      childTip: substitute ? null : j.menu!.childTip,
      challengeVegetable: substitute || j.skipChallenge ? null : j.menu!.challenge,
      foodGroups: substitute ? const ['곡류', '채소'] : j.menu!.foodGroups,
      adults: 2,
      kids: 2,
      ingredients: ings,
      toBuy: ings == null ? null : [for (final i in ings) if (i.toBuy) i.name],
      productName: substitute ? '${_product['name']}' : null,
      mealRecordJobs: mealJobs,
    );
  }

  static const _product = {'product_id': 'mock:porridge', 'name': '순한 채소죽 (시연 상품)', 'source': 'team_mock'};

  // ── 그래프 B 식후 기록 ──
  /// 도전을 쉰 저녁이면 맛봄 질문 없이 끝난다(R2 #235).
  (String, String) _startMeal(String planId, String kidId, DemoMenu menu, {bool skipChallenge = false}) {
    final j = _Job(_id('demo-meal'), 'meal_record', '')
      ..menu = menu
      ..skipChallenge = skipChallenge
      ..kid = kidId
      ..readyAt = DateTime.now();
    _jobs[j.id] = j;
    j.next = () => j.wait('confirm_meal', {'menu': {'name': menu.name}});
    return (kidId, j.id);
  }

  /// 그래프 B 결과(graph_b meal_record_result와 같은 키): 먹음 여부는 meal_status로 준다
  Json _mealResult(String mealStatus, {Object? tasted, String? plateState}) => {
        'status': 'approved',
        'meal_status': mealStatus,
        'tasted_knowingly': tasted,
        'plate_state': plateState,
        'deadline_passed': false,
      };

  void Function() _mealStep(_Job j, String type, Json data) {
    switch (type) {
      case 'confirm_meal':
        if (data['ate'] != true) return () => j.finish('approved', _mealResult('not_eaten'));
        return () => j.wait('submit_plate_image', {'optional': true, 'issues': [], 'attempts_left': 3});
      case 'submit_plate_image':
        j.photoTaken = data['image_id'] != null;
        final plate = j.photoTaken ? 'reduced' : null;
        // 도전 채소가 없거나 도전을 쉰 저녁이면 맛봄 질문 없이 끝난다(R2 #235)
        if (j.menu!.challenge == null || j.skipChallenge) return () => j.finish('approved', _mealResult('confirmed', plateState: plate));
        return () => j.wait('confirm_taste', {'vegetable': j.menu!.challenge, 'plate_state': plate});
      case 'confirm_taste':
        final plate = j.photoTaken ? 'reduced' : null;
        return () => j.finish('approved', _mealResult('confirmed', tasted: data['tasted_knowingly'], plateState: plate));
    }
    throw ApiException(422, code: 'INVALID_JOB_RESPONSE');
  }

  /// 시연 '저녁 후' 시나리오: 오늘 승인된 계획(닭고기 채소볶음 · 도전 채소 브로콜리)을 만든다.
  /// [skipChallenge]면 '오늘은 도전 쉬기'로 승인한 저녁처럼 식후 기록에서 맛봄을 묻지 않는다.
  String seedApprovedPlan(String mealDate, {bool skipChallenge = false}) {
    final j = _Job(_id('demo-job'), 'dinner_plan', mealDate)..menu = demoMenus[1];
    for (final i in j.menu!.ingredients) {
      j.presence[i.id] = true;
    }
    final planId = _id('demo-plan');
    final jobs = [for (final k in demoKids) _startMeal(planId, k.id, j.menu!, skipChallenge: skipChallenge)];
    _plans[planId] = _detail(planId, j, mealJobs: jobs);
    return planId;
  }

  @override
  Future<DinnerPlanDetail> plan(String planId) async {
    await _lag(150);
    final p = _plans[planId];
    if (p == null) throw ApiException(404, code: 'DINNER_PLAN_NOT_FOUND', message: '계획을 찾을 수 없어요.');
    return p;
  }

  @override
  Future<List<DinnerPlanItem>> plansBetween(String start, String end) async => [
        for (final p in _plans.values)
          if (p.mealDate.compareTo(start) >= 0 && p.mealDate.compareTo(end) <= 0)
            DinnerPlanItem(p.planId, p.mealDate, p.status, p.menuName, p.approvedAt),
      ];

  @override
  Future<(List<DinnerPlanItem>, String?)> planPage({String? cursor, int limit = 20}) async {
    await _lag(200);
    final items = [
      for (final p in _plans.values) DinnerPlanItem(p.planId, p.mealDate, p.status, p.menuName, p.approvedAt),
    ]..sort((a, b) => b.mealDate.compareTo(a.mealDate) != 0 ? b.mealDate.compareTo(a.mealDate) : b.planId.compareTo(a.planId));
    // 서버와 같게: 최대 limit개, 남은 항목이 있을 때만 다음 커서(여기서는 시작 위치)
    final from = int.tryParse(cursor ?? '0') ?? 0;
    final page = items.skip(from).take(limit).toList();
    final next = from + page.length < items.length ? '${from + page.length}' : null;
    return (page, next);
  }

  @override
  Future<String> uploadImage(String imageType, File? file, String action) async {
    await _lag(700);
    return _id('demo-image');
  }

  Future<void> _lag([int ms = 250]) => Future.delayed(Duration(milliseconds: ms));
}

class _Job {
  _Job(this.id, this.graph, this.mealDate);
  final String id;
  final String graph;
  final String mealDate;
  String status = 'queued';
  int version = 1;
  Json? pending;
  String? resultStatus;
  Json? result;
  DateTime readyAt = DateTime.now();
  void Function()? next;

  DemoMenu? menu;
  String? kid;
  final Map<String, bool?> presence = {};
  final Set<String> without = {};
  final Set<String> excluded = {};
  bool photoTaken = false;
  bool skipChallenge = false; // '오늘은 도전 쉬기'로 시작한 저녁
  bool shopping = false;
  bool resolved = false;

  void tick() {
    if (status == 'queued') {
      status = 'running';
      version++;
    }
    if (next != null && DateTime.now().isAfter(readyAt)) {
      final n = next!;
      next = null;
      n();
    }
  }

  void wait(String type, Json payload) {
    status = 'needs_input';
    version++;
    pending = {'type': type, ...payload};
  }

  void finish(String rs, Json res) {
    status = 'completed';
    version++;
    resultStatus = rs;
    result = res;
  }

  JobSnapshot snap() => JobSnapshot(
      jobId: id, graph: graph, status: status, version: version, pending: pending, resultStatus: resultStatus, result: result);
}
