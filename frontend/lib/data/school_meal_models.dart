import 'models.dart';

int _i(Object? v, [int d = 0]) => v is int ? v : (v is num ? v.toInt() : d);
List<Json> _list(Object? v) => [for (final x in (v as List? ?? const [])) if (x is Map) Json.from(x)];

// ── 급식(그래프 C, docs/08_API명세.md 급식 출처·등록·조회) ──

/// 저장 끼니 코드 → 화면 이름(식단표 원문의 점심·중식 = lunch 등)
const mealNames = {
  'am_snack': '오전 간식',
  'lunch': '점심',
  'pm_snack': '오후 간식',
  'snack': '간식',
  'dinner': '저녁',
};

/// 급식 출처 종류 → 화면 이름
const mealSourceKinds = {
  'elementary_school': '초등학교',
  'kindergarten': '유치원',
  'daycare': '어린이집',
};

class SchoolSummary {
  SchoolSummary({required this.schoolId, required this.name, required this.officeCode, required this.region});
  final String schoolId; // neis:<교육청코드>:<학교코드>
  final String name;
  final String officeCode;
  final String region;
  factory SchoolSummary.fromJson(Json j) => SchoolSummary(
      schoolId: '${j['school_id']}', name: '${j['name']}', officeCode: '${j['office_code']}', region: '${j['region']}');
}

class MealSource {
  MealSource({required this.kind, required this.institutionName, required this.sourceId});
  final String kind; // elementary_school | kindergarten | daycare
  final String institutionName;
  final String sourceId;
  bool get isNeis => kind == 'elementary_school' && sourceId.startsWith('neis:');
  String get kindName => mealSourceKinds[kind] ?? kind;
  factory MealSource.fromJson(Json j) =>
      MealSource(kind: '${j['kind']}', institutionName: '${j['institution_name']}', sourceId: '${j['source_id']}');
}

/// 아이 한 명의 급식 출처(GET meal-sources 항목·PUT meal-sources/{child_id} 응답).
/// 형제가 다른 기관에 다닐 수 있어 출처와 버전은 아이마다 따로다. 처음에는 version 0, source null.
class MealSourceState {
  MealSourceState(this.version, this.source, {this.childId});
  final String? childId;
  final int version;
  final MealSource? source;
  factory MealSourceState.fromJson(Json j) => MealSourceState(
        _i(j['version']),
        j['source'] is Map ? MealSource.fromJson(Json.from(j['source'] as Map)) : null,
        childId: j['child_id'] as String?,
      );
}

class SchoolMealMenu {
  SchoolMealMenu(this.menu, this.allergyNumbers);
  final String menu;
  /// null이면 알레르기 번호 미확인('없음'이 아니다)
  final List<int>? allergyNumbers;
  factory SchoolMealMenu.fromJson(Json j) => SchoolMealMenu('${j['menu']}',
      j['allergy_numbers'] is List ? [for (final n in j['allergy_numbers'] as List) if (n is num) n.toInt()] : null);
}

/// 부모가 확인한 급식 한 끼(날짜·끼니). 급식이 없다고 확인한 끼니는 confirmedEmpty.
class SchoolMealDay {
  SchoolMealDay({required this.date, required this.meal, required this.confirmedEmpty, required this.items});
  final String date; // YYYY-MM-DD
  final String meal;
  final bool confirmedEmpty;
  final List<SchoolMealMenu> items;
  String get mealName => mealNames[meal] ?? meal;
  factory SchoolMealDay.fromJson(Json j) => SchoolMealDay(
        date: '${j['date']}',
        meal: '${j['meal']}',
        confirmedEmpty: j['confirmed_empty'] == true,
        items: [for (final x in _list(j['items'])) SchoolMealMenu.fromJson(x)],
      );
}
