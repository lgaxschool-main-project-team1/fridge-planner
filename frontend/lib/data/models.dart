// 운영 OpenAPI(#222·#223) 스키마를 따른 모델. 알 수 없는 필드는 무시하고 빠진 선택 필드는 null로 둔다.

import 'ingredient_names.dart';

typedef Json = Map<String, dynamic>;

String? _s(Object? v) => v is String ? v : null;
int _i(Object? v, [int d = 0]) => v is int ? v : (v is num ? v.toInt() : d);
List<Json> _list(Object? v) => [for (final x in (v as List? ?? const [])) if (x is Map) Json.from(x)];

class MeHousehold {
  MeHousehold(this.householdId, this.role);
  final String householdId;
  final String role; // parent | member
  bool get isParent => role == 'parent';
}

class Me {
  Me(this.userId, this.households, {this.kakaoLinked});
  final String userId;
  final List<MeHousehold> households;
  final bool? kakaoLinked;
  factory Me.fromJson(Json j) => Me('${j['user_id']}',
      [for (final h in _list(j['households'])) MeHousehold('${h['household_id']}', '${h['role']}')],
      kakaoLinked: j['kakao_linked'] as bool?);
}

class HouseholdMember {
  HouseholdMember(this.memberId, this.nickname, this.role);
  final String memberId;
  final String? nickname; // null일 수 있음(#208)
  final String role;
}

class HouseholdDetail {
  HouseholdDetail(this.householdId, this.displayName, this.members);
  final String householdId;
  final String displayName;
  final List<HouseholdMember> members;
  factory HouseholdDetail.fromJson(Json j) => HouseholdDetail('${j['household_id']}', '${j['display_name']}', [
        for (final m in _list(j['members'])) HouseholdMember('${m['member_id']}', _s(m['nickname']), '${m['role']}')
      ]);
}

class Consents {
  Consents({
    required this.householdId,
    required this.version,
    required this.serviceUse,
    required this.allergySensitiveData,
    required this.productImprovement,
    required this.partnerDisplay,
    this.policyVersion,
  });
  final String householdId;
  final int version;
  final bool serviceUse;
  final bool allergySensitiveData;
  final bool productImprovement;
  final bool partnerDisplay;
  /// 저장된 동의 문구 버전(#227). 최초 미응답·기록 전 이력은 null. 앱은 보내지 않는다.
  final String? policyVersion;
  factory Consents.fromJson(Json j) => Consents(
        householdId: '${j['household_id']}',
        version: _i(j['version']),
        serviceUse: j['service_use'] == true,
        allergySensitiveData: j['allergy_sensitive_data'] == true,
        productImprovement: j['product_improvement'] == true,
        partnerDisplay: j['partner_display'] == true,
        policyVersion: _s(j['policy_version']),
      );
  /// 서비스 이용 동의가 꺼지면 나머지도 모두 false로 보낸다(아니면 422 SERVICE_CONSENT_REQUIRED, #227).
  Json toUpdate({bool? serviceUse, bool? allergy, bool? product, bool? partner}) {
    final service = serviceUse ?? this.serviceUse;
    return {
      'service_use': service,
      'allergy_sensitive_data': service && (allergy ?? allergySensitiveData),
      'product_improvement': service && (product ?? productImprovement),
      'partner_display': service && (partner ?? partnerDisplay),
      'expected_version': version,
    };
  }
}

const affiliations = {
  'elementary_school': '초등학교',
  'kindergarten': '유치원',
  'daycare': '어린이집',
  'none': '다니지 않음',
};

class ProfileMember {
  ProfileMember({required this.memberId, required this.kind, required this.nickname, this.age, this.affiliation});
  final String memberId;
  final String kind; // adult | child
  final String nickname;
  final int? age;
  final String? affiliation;
  bool get isChild => kind == 'child';
  factory ProfileMember.fromJson(Json j) => ProfileMember(
      memberId: '${j['member_id']}',
      kind: '${j['kind']}',
      nickname: '${j['nickname']}',
      age: j['age'] is int ? j['age'] as int : null,
      affiliation: _s(j['affiliation']));
  Json toJson() => {
        'member_id': memberId,
        'kind': kind,
        'nickname': nickname,
        if (isChild) 'age': age,
        if (isChild) 'affiliation': affiliation,
      };
  ProfileMember copyWith({String? nickname, int? age, String? affiliation}) => ProfileMember(
      memberId: memberId, kind: kind, nickname: nickname ?? this.nickname, age: age ?? this.age, affiliation: affiliation ?? this.affiliation);
}

/// 알레르기 상태: present(있음) · absent(없음) · unknown(모름). '모름'을 '없음'으로 바꾸지 않는다.
class ProfileAllergy {
  ProfileAllergy(this.memberId, this.status, this.ingredients);
  final String memberId;
  final String status;
  final List<String> ingredients;
  factory ProfileAllergy.fromJson(Json j) =>
      ProfileAllergy('${j['member_id']}', '${j['status']}', [for (final x in (j['ingredients'] as List? ?? const [])) '$x']);
  Json toJson() => {'member_id': memberId, 'status': status, 'ingredients': status == 'present' ? ingredients : <String>[]};
}

class Profile {
  Profile({
    required this.householdId,
    required this.version,
    required this.members,
    required this.adultCount,
    required this.childCount,
    required this.adultGoal,
    required this.allergies,
  });
  final String householdId;
  final int version;
  final List<ProfileMember> members;
  final int adultCount;
  final int childCount;
  final String? adultGoal;
  final List<ProfileAllergy> allergies;

  factory Profile.fromJson(Json j) => Profile(
        householdId: '${j['household_id']}',
        version: _i(j['version']),
        members: [for (final m in _list(j['members'])) ProfileMember.fromJson(m)],
        adultCount: _i(j['adult_count']),
        childCount: _i(j['child_count']),
        adultGoal: _s(j['adult_goal']),
        allergies: [for (final a in _list(j['allergies'])) ProfileAllergy.fromJson(a)],
      );

  ProfileAllergy allergyOf(String memberId) =>
      allergies.firstWhere((a) => a.memberId == memberId, orElse: () => ProfileAllergy(memberId, 'unknown', const []));

  /// 모든 구성원이 present·absent일 때만 가구가 known(#214).
  bool get allergyKnown => members.isNotEmpty && members.every((m) => allergyOf(m.memberId).status != 'unknown');
  List<ProfileMember> get children => [for (final m in members) if (m.isChild) m];
  List<ProfileMember> get adults => [for (final m in members) if (!m.isChild) m];
}

/// 작업 스냅샷(JobSnapshot). 상태: queued·running·needs_input·completed·failed·expired.
class JobSnapshot {
  JobSnapshot({
    required this.jobId,
    required this.graph,
    required this.status,
    required this.version,
    required this.pending,
    required this.resultStatus,
    required this.result,
  });
  final String jobId;
  final String graph;
  final String status;
  final int version;
  final Json? pending; // pending_input
  final String? resultStatus;
  final Json? result;

  String? get pendingType => _s(pending?['type']);
  bool get inProgress => status == 'queued' || status == 'running';
  bool get finished => status == 'completed' || status == 'failed' || status == 'expired';
  String? get holdReason => _s(result?['reason']);

  factory JobSnapshot.fromJson(Json j) => JobSnapshot(
        jobId: '${j['job_id']}',
        graph: '${j['graph']}',
        status: '${j['status']}',
        version: _i(j['version']),
        pending: j['pending_input'] is Map ? Json.from(j['pending_input'] as Map) : null,
        resultStatus: _s(j['result_status']),
        result: j['result'] is Map ? Json.from(j['result'] as Map) : null,
      );
}

class PlanIngredient {
  PlanIngredient(this.id, this.name, this.unit, this.needMin, this.needMax, this.presence, this.toBuy, {this.displayAmount});
  final String id;
  final String name;
  final String unit;
  final num? needMin;
  final num? needMax;
  final bool? presence;
  final bool toBuy;

  /// 서버가 준 부엌 표현('약 반 개 (80g)'). 없으면 숫자와 단위를 그대로 쓴다.
  final String? displayAmount;
  factory PlanIngredient.fromJson(Json j) => PlanIngredient('${j['ingredient_id']}', ingredientLabel(j['ingredient_id'], j['name']),
      '${j['unit'] ?? ''}', j['need_min'] as num?, j['need_max'] as num?, j['presence'] as bool?, j['to_buy'] == true,
      displayAmount: j['display_amount'] as String?);

  /// 수량이 null이면('약간'·'적당량') 숫자 대신 안내 문구(#211).
  String get amountText {
    if (displayAmount case final text?) return text == '적당량' ? '' : text;
    String f(num n) => n == n.roundToDouble() ? '${n.toInt()}' : '$n';
    if (needMin == null && needMax == null) return unit == '약간' ? '약간' : '';
    if (needMin != null && needMax != null && needMin != needMax) return '${f(needMin!)}~${f(needMax!)}$unit';
    final value = (needMin ?? needMax)!;
    if (unit != 'g' && unit != 'ml') {
      if (value == .25) return '1/4$unit';
      if (value == .75) return '3/4$unit';
      if (value == .5) return '반 $unit';
      if (value % 1 == .5) return '${value.toInt()}$unit 반';
    }
    return '${f(value)}$unit';
  }

  /// 이름과 양을 한 칩에. 도전 채소처럼 양 문구에 이름이 이미 있으면('데친 브로콜리 송이 2~3개') 양만 쓴다.
  String get chipText => amountText.isEmpty
      ? name // #517: to-taste seasoning, name only
      : amountText.contains(name) ? amountText : '$name $amountText';
}

class DinnerPlanItem {
  DinnerPlanItem(this.planId, this.mealDate, this.status, this.menuName, this.approvedAt);
  final String planId;
  final String mealDate;
  final String status;
  final String menuName;
  final DateTime? approvedAt;
  factory DinnerPlanItem.fromJson(Json j) => DinnerPlanItem('${j['plan_id']}', '${j['meal_date']}', '${j['status']}',
      '${(j['menu'] as Map?)?['name'] ?? ''}', DateTime.tryParse('${j['approved_at']}'));
}

class DinnerPlanDetail {
  DinnerPlanDetail({
    required this.planId,
    required this.mealDate,
    required this.version,
    required this.status,
    required this.menuName,
    this.menuId,
    this.menuVersion,
    required this.approvedAt,
    this.approvedBy,
    this.checks = const [],
    this.sideDishes = const [],
    this.stockRecipeUseSupported = false,
    this.ovenPreheatSupported = false,
    required this.childTip,
    required this.challengeVegetable,
    required this.foodGroups,
    required this.adults,
    required this.kids,
    required this.ingredients,
    required this.toBuy,
    required this.productName,
    required this.mealRecordJobs,
  });
  final String planId;
  final String mealDate;
  final int version;
  final String status; // approved | substitute
  final String menuName;
  /// 승인한 메뉴의 ID·레시피 버전. 대체 상품과 이전 계획에는 없을 수 있다(#457).
  final String? menuId;
  final int? menuVersion;
  final DateTime? approvedAt;
  final String? approvedBy;
  /// 재료 확인 결과: (재료 ID, present, without)
  final List<(String, bool?, bool)> checks;
  final List<Json> sideDishes;
  final bool stockRecipeUseSupported;
  /// 서버가 레시피로 확인한 오븐 사용 메뉴인지. 예열은 이 메뉴에서만 보인다(#124).
  final bool ovenPreheatSupported;
  final String? childTip;
  final String? challengeVegetable;
  final List<String> foodGroups;
  final int? adults;
  final int? kids;
  final List<PlanIngredient>? ingredients;
  final List<String>? toBuy;
  final String? productName;
  final List<(String childId, String jobId)> mealRecordJobs;

  factory DinnerPlanDetail.fromJson(Json j) {
    final bs = j['basis_servings'] as Map?;
    return DinnerPlanDetail(
      planId: '${j['plan_id']}',
      mealDate: '${j['meal_date']}',
      version: _i(j['version']),
      status: '${j['status']}',
      menuName: '${(j['menu'] as Map?)?['name'] ?? ''}',
      menuId: _s((j['menu'] as Map?)?['menu_id']),
      menuVersion: ((j['menu'] as Map?)?['version'] as num?)?.toInt(),
      approvedAt: DateTime.tryParse('${j['approved_at']}'),
      approvedBy: _s(j['approved_by']),
      checks: [for (final c in _list(j['ingredient_checks'])) ('${c['ingredient_id']}', c['present'] as bool?, c['without'] == true)],
      sideDishes: _list(j['side_dishes']),
      stockRecipeUseSupported: j['stock_recipe_use_supported'] == true,
      ovenPreheatSupported: j['oven_preheat_supported'] == true,
      childTip: _s(j['child_tip']),
      challengeVegetable: _s(j['challenge_vegetable']),
      foodGroups: [for (final x in (j['food_groups'] as List? ?? const [])) '$x'],
      adults: bs == null ? null : _i(bs['adult']),
      kids: bs == null ? null : _i(bs['child']),
      ingredients: j['ingredients'] is List ? [for (final x in _list(j['ingredients'])) PlanIngredient.fromJson(x)] : null,
      toBuy: j['to_buy'] is List ? [for (final x in j['to_buy'] as List) '$x'] : null,
      productName: _s((j['product'] as Map?)?['name']),
      mealRecordJobs: [for (final m in _list(j['meal_record_jobs'])) ('${m['child_id']}', '${m['job_id']}')],
    );
  }

  /// 아이의 식후 기록 작업만 바꾼 사본. 부모 정정(meal-check)을 받으면 서버 계획 상세도 새 작업을 가리킨다(08 명세, PR 333 리뷰).
  DinnerPlanDetail withMealJob(String childId, String jobId) => DinnerPlanDetail(
        planId: planId,
        mealDate: mealDate,
        version: version,
        status: status,
        menuName: menuName,
        menuId: menuId,
        menuVersion: menuVersion,
        approvedAt: approvedAt,
        approvedBy: approvedBy,
        checks: checks,
        sideDishes: sideDishes,
        stockRecipeUseSupported: stockRecipeUseSupported,
        ovenPreheatSupported: ovenPreheatSupported,
        childTip: childTip,
        challengeVegetable: challengeVegetable,
        foodGroups: foodGroups,
        adults: adults,
        kids: kids,
        ingredients: ingredients,
        toBuy: toBuy,
        productName: productName,
        mealRecordJobs: [for (final (c, j) in mealRecordJobs) c == childId ? (c, jobId) : (c, j)],
      );
}

// ── 도전 채소(#213, R6 #233) ──

/// 저장된 2주 도전 설정. 시작일은 서버가 확정 시점의 KST 날짜로 정한다.
class ChallengeSettings {
  ChallengeSettings(this.vegetable, this.startDate, this.previous, this.version, {this.challengeId});
  final String? challengeId;
  final String vegetable;
  final DateTime? startDate;
  final List<String> previous;
  final int version;
  factory ChallengeSettings.fromJson(Json j) => ChallengeSettings(
        '${j['vegetable']}',
        DateTime.tryParse('${j['start_date']}'),
        [for (final x in (j['previous_vegetables'] as List? ?? const [])) '$x'],
        _i(j['version']),
        challengeId: _s(j['challenge_id']),
      );
}

class ChallengeShareCard {
  const ChallengeShareCard(this.title, this.vegetable, this.tastedDays);

  final String title;
  final String vegetable;
  final int tastedDays;

  String get progress => '$vegetable · 한 입 맛본 날 $tastedDays일';
  String get message => '$title\n$progress';

  /// 카드를 누르면 여는 웹 페이지. 채소 이름과 맛본 날 수만 담는다(아이 이름·가구 ID 없음).
  Uri get shareLink => Uri.https('oneeat.duckdns.org', '/share/challenge', {
        'v': vegetable,
        'd': '$tastedDays',
      });

  factory ChallengeShareCard.fromJson(Json j) => ChallengeShareCard(
        j['title'] as String,
        j['vegetable'] as String,
        j['tasted_days'] as int,
      );
}

/// 고를 수 있는 채소 한 개. selectable이 false면 reason(allergy_unreviewed·menu_pending)을 보여 주고 고르지 못하게 한다.
class ChallengeOption {
  ChallengeOption(this.ingredientId, this.vegetable, this.selectable, this.reason);
  final String ingredientId;
  final String vegetable;
  final bool selectable;
  final String? reason;
  factory ChallengeOption.fromJson(Json j) =>
      ChallengeOption('${j['ingredient_id']}', '${j['vegetable']}', j['selectable'] == true, _s(j['reason']));
}

/// 목록에 없는 채소의 검수 요청(#213, R6 challenge/requests). 접수만 되고 바로 고를 수 있는 채소가 되지는 않는다.
/// status: pending_review(검수 대기)·linked(목록에 추가됨)·rejected(추가하지 않음)
class VegetableRequest {
  const VegetableRequest(this.vegetable, this.status, this.ingredientId, this.rejectionReason);
  final String vegetable;
  final String status;
  final String? ingredientId;
  final String? rejectionReason;

  String get statusText => switch (status) {
        'pending_review' => '검수 대기 · 확인 후 추가돼요',
        'linked' => '목록에 추가됨',
        'rejected' => '이번엔 추가하지 않았어요',
        _ => '확인 중',
      };

  factory VegetableRequest.fromJson(Json j) =>
      VegetableRequest('${j['vegetable']}', '${j['status']}', _s(j['ingredient_id']), _s(j['rejection_reason']));
}

/// 검수 요청 거절(422 CHALLENGE_REQUEST_UNAVAILABLE)의 error.fields[].type → 안내(R3 check_custom_vegetable).
String vegetableRequestRejectText(String? type) => switch (type) {
      'invalid_name' => '채소 이름만 적어 주세요(한글·영문, 숫자나 기호 없이).',
      'not_vegetable' => '도전 채소로 고를 수 없는 재료예요.',
      'blocked' => '가족 알레르기·제외 재료에 해당해서 요청할 수 없어요.',
      'allergy_unresolved' || 'allergy_unconfirmed' => '가족 알레르기를 먼저 확인해 주세요.',
      'conditions_invalid' => '가족 정보를 다시 확인한 뒤 요청해 주세요.',
      'ok' || 'not_ready' => '이미 목록에 있는 채소예요. 목록에서 찾아 골라 주세요.',
      _ => '이 이름으로는 검수를 요청할 수 없어요.',
    };

/// GET /households/{hid}/challenge 응답.
/// challengeStatus: keep·current_invalid·suggest·no_current·no_option·allergy_unconfirmed·no_child·invalid_start
/// optionsStatus: ok·not_found·hidden·allergy_unconfirmed·allergy_unresolved·conditions_invalid·no_child
class ChallengeOverview {
  ChallengeOverview({
    required this.current,
    required this.version,
    required this.challengeStatus,
    required this.statusVegetable,
    required this.optionsStatus,
    required this.total,
    required this.options,
    required this.nextOffset,
    required this.hidden,
  });
  final ChallengeSettings? current;
  final int version;
  final String challengeStatus;
  /// keep·current_invalid면 지금 채소, suggest면 서버가 제안한 다음 채소
  final String? statusVegetable;
  final String optionsStatus;
  final int total;
  final List<ChallengeOption> options;
  final int? nextOffset;
  /// 검색에 걸렸지만 가족 알레르기·제외 재료라 뺀 채소 이름
  final List<String> hidden;

  factory ChallengeOverview.fromJson(Json j) {
    final st = (j['challenge_status'] as Map?) ?? const {};
    final op = (j['options'] as Map?) ?? const {};
    return ChallengeOverview(
      current: j['current'] is Map ? ChallengeSettings.fromJson(Json.from(j['current'] as Map)) : null,
      version: _i(j['version']),
      challengeStatus: _s(st['status']) ?? 'unknown',
      statusVegetable: _s(st['vegetable']),
      optionsStatus: _s(op['status']) ?? 'unknown',
      total: _i(op['total']),
      options: [for (final x in _list(op['items'])) ChallengeOption.fromJson(x)],
      nextOffset: op['next_offset'] is num ? (op['next_offset'] as num).toInt() : null,
      hidden: [for (final x in (op['hidden'] as List? ?? const [])) '$x'],
    );
  }
}
