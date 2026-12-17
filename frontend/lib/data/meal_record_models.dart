import 'models.dart';

// ── 접시 달력·주간 식품군 균형 조회(#114, R6 PR 270) ──
// 두 API 모두 가구 구성원이 아이별(child_id = 프로필 member_id)로 읽기만 한다.
// 맛봄 기록은 저녁 승인 뒤 식후 기록(그래프 B)에서만 저장된다.

int _n(Object? v) => v is num ? v.toInt() : 0;
String? _str(Object? v) => v is String && v.isNotEmpty ? v : null;

Map<String, int> _groups(Object? v) => {
      if (v is Map)
        for (final e in v.entries)
          if (e.value is num && (e.value as num) > 0) '${e.key}': (e.value as num).toInt(),
    };

/// 'YYYY-MM' (접시 달력 month 값)
String monthKey(int year, int month) => '$year-${month.toString().padLeft(2, '0')}';

String _ymd(DateTime d) => '${d.year}-${d.month.toString().padLeft(2, '0')}-${d.day.toString().padLeft(2, '0')}';

/// 주간 균형은 월요일부터 7일로 본다(서버는 week_start부터 7일을 센다).
DateTime weekStartOf(DateTime day) {
  final d = DateTime(day.year, day.month, day.day);
  return d.subtract(Duration(days: d.weekday - DateTime.monday));
}

/// 접시 달력 한 칸.
/// status: tasted(부모가 '알고 스스로 맛봄' 확인)·not_tasted·pending(식후 기록 진행 중)·
/// taste_unknown(식사 확인은 있고 맛봄 응답이 없음, 예: B5 기한 종료)·unrecorded
/// mealStatus: confirmed·not_eaten·unconfirmed·null(식사 기록 없음)
class PlateDay {
  const PlateDay({required this.date, required this.status, this.mealStatus, this.vegetable, this.imageId});
  final String date;
  final String status;
  final String? mealStatus;
  final String? vegetable;
  /// 현재 기록에 연결되고 정리가 끝난 달력용 사진만 온다. 표시할 때 사진 조회 API로 받는다.
  final String? imageId;

  bool get tasted => status == 'tasted';
  bool get pending => status == 'pending';
  bool get hasPhoto => imageId != null;

  factory PlateDay.fromJson(Json j) => PlateDay(
        date: '${j['date']}',
        status: _str(j['status']) ?? 'unrecorded',
        mealStatus: _str(j['meal_status']),
        vegetable: _str(j['vegetable']),
        imageId: _str(j['image_id']),
      );
}

class PlateCalendar {
  PlateCalendar({required this.childId, required this.month, required this.days})
      : _byDate = {for (final d in days) d.date: d};
  final String childId;
  final String month;
  final List<PlateDay> days;
  final Map<String, PlateDay> _byDate;

  PlateDay? day(String ymd) => _byDate[ymd];

  factory PlateCalendar.fromJson(Json j) => PlateCalendar(
        childId: '${j['child_id']}',
        month: '${j['month']}',
        days: [for (final x in (j['days'] as List? ?? const [])) if (x is Map) PlateDay.fromJson(Json.from(x))],
      );
}

/// 2주 도전(시작일 포함 14일) 동안 지금 채소를 맛봤다고 확인된 날 수. 도장판 칸 수로 쓴다.
/// 다른 채소 기록은 세지 않는다(이전 도전 기록은 그대로 보존).
int tastedInChallenge(Iterable<PlateDay> days, {required String vegetable, required DateTime start}) {
  final from = _ymd(start);
  final to = _ymd(DateTime(start.year, start.month, start.day + 13));
  final seen = <String>{};
  for (final d in days) {
    if (d.tasted && d.vegetable == vegetable && d.date.compareTo(from) >= 0 && d.date.compareTo(to) <= 0) seen.add(d.date);
  }
  return seen.length;
}

/// 2주 도전 기간이 걸친 달('YYYY-MM') 목록
List<String> challengeMonths(DateTime start) {
  final end = DateTime(start.year, start.month, start.day + 13);
  final a = monthKey(start.year, start.month), b = monthKey(end.year, end.month);
  return a == b ? [a] : [a, b];
}

/// 접시 달력 날짜 시트 문구 (제목, 안내). 맛보지 않은 날도 벌점 없이 격려로 말한다.
(String, String) plateDayText(PlateDay d, String vegetableName) {
  final veg = d.vegetable ?? vegetableName;
  switch (d.status) {
    case 'tasted':
      return ('한 입 맛봤어요', '$veg${_josaEulReul(veg)} 알고 스스로 맛봤다고 부모님이 확인했어요.');
    case 'not_tasted':
      return ('이날은 맛보지 않았어요', '괜찮아요. 다음에 또 한 입 도전해 봐요.');
    case 'pending':
      return ('식후 기록을 기다리고 있어요', '저녁을 먹은 뒤 오늘 저녁 화면의 식후 기록에서 확인해 주세요.');
    case 'taste_unknown':
      // 그날 계획에 도전 채소가 없으면 서버가 맛봄을 묻지 않고 vegetable도 비운다(graph_b, #452).
      // 묻지 않은 날은 '맛봄 미확인'과 구분해 보여 준다.
      if (d.vegetable == null) {
        return ('식사 확인 · 도전 채소 없는 날', '이날 메뉴에는 도전 채소가 없어 맛봄은 묻지 않았어요. 도장은 맛봄을 확인한 날만 찍어요.');
      }
      // 08 명세: 식사 확인 기록은 있고 맛봄 응답·진행 중 작업이 없으면 "식사 확인 · 맛봄 미확인"(#212)
      return ('식사 확인 · 맛봄 미확인', '저녁을 먹었다고 확인했지만 맛봄은 확인하지 못했어요. 도장은 맛봄을 확인한 날만 찍어요.');
  }
  return switch (d.mealStatus) {
    'confirmed' => ('저녁을 먹었다고 확인했어요', '이날은 도전 채소 맛봄 확인이 없었어요.'),
    'not_eaten' => ('저녁을 먹지 않은 날이에요', '먹지 않은 저녁은 식품군 균형에 넣지 않아요.'),
    'unconfirmed' => ('확인하지 못한 끼니예요', '식후 기록에 답하지 않아 미확인으로 남았어요. 균형 집계에서는 빼요.'),
    _ => ('기록이 없어요', '이날은 식후 기록이 없어요.'),
  };
}

String _josaEulReul(String w) {
  if (w.isEmpty) return '을';
  final c = w.codeUnitAt(w.length - 1);
  if (c < 0xAC00 || c > 0xD7A3) return '을';
  return (c - 0xAC00) % 28 == 0 ? '를' : '을';
}

class SchoolLunchBalance {
  const SchoolLunchBalance({
    this.confirmedMeals = 0,
    this.fullyMappedMeals = 0,
    this.foodGroups = const {},
    this.unclassifiedItems = 0,
    this.estimatedItems = 0,
  });
  final int confirmedMeals;
  final int fullyMappedMeals;
  final Map<String, int> foodGroups;
  /// 식품군을 알 수 없어 빼고 센 메뉴 수
  final int unclassifiedItems;
  /// 메뉴 이름 규칙으로 추정한 식품군 수(확정 아님)
  final int estimatedItems;

  factory SchoolLunchBalance.fromJson(Object? v) {
    final j = v is Map ? v : const {};
    return SchoolLunchBalance(
      confirmedMeals: _n(j['confirmed_meals']),
      fullyMappedMeals: _n(j['fully_mapped_meals']),
      foodGroups: _groups(j['food_groups']),
      unclassifiedItems: _n(j['unclassified_items']),
      estimatedItems: _n(j['estimated_items']),
    );
  }
}

class DinnerBalance {
  const DinnerBalance({
    this.confirmedMeals = 0,
    this.unconfirmedMeals = 0,
    this.notEatenMeals = 0,
    this.unrecordedDays = 0,
    this.mealsWithFoodGroups = 0,
    this.foodGroups = const {},
  });
  final int confirmedMeals;
  final int unconfirmedMeals;
  final int notEatenMeals;
  final int unrecordedDays;
  final int mealsWithFoodGroups;
  final Map<String, int> foodGroups;

  /// 집계에서 뺀 끼니 안내(없으면 null)
  String? get excludedText {
    final parts = [
      if (unconfirmedMeals > 0) '미확인 $unconfirmedMeals끼',
      if (notEatenMeals > 0) '먹지 않음 $notEatenMeals끼',
      if (unrecordedDays > 0) '기록 없음 $unrecordedDays일',
    ];
    return parts.isEmpty ? null : '${parts.join(' · ')}은 빼고 셌어요';
  }

  factory DinnerBalance.fromJson(Object? v) {
    final j = v is Map ? v : const {};
    return DinnerBalance(
      confirmedMeals: _n(j['confirmed_meals']),
      unconfirmedMeals: _n(j['unconfirmed_meals']),
      notEatenMeals: _n(j['not_eaten_meals']),
      unrecordedDays: _n(j['unrecorded_days']),
      mealsWithFoodGroups: _n(j['meals_with_food_groups']),
      foodGroups: _groups(j['food_groups']),
    );
  }
}

/// 아이별 주간 식품군 균형. 급식 점심(부모 확인)과 먹었다고 확인된 저녁을 따로 센다.
/// 미확인·급식 없음·먹지 않은 저녁·미래 날짜는 빠진다('기록된 끼니 기준').
class WeeklyBalance {
  const WeeklyBalance({
    required this.childId,
    required this.startDate,
    required this.endDate,
    required this.asOf,
    required this.basis,
    required this.recordedMeals,
    required this.message,
    required this.schoolLunch,
    required this.dinner,
  });
  final String childId;
  final String startDate;
  final String endDate;
  /// 집계한 마지막 날(KST 오늘까지). 아직 시작하지 않은 주면 null
  final String? asOf;
  final String basis;
  final int recordedMeals;
  final String message;
  final SchoolLunchBalance schoolLunch;
  final DinnerBalance dinner;

  bool get notStarted => asOf == null;

  factory WeeklyBalance.fromJson(Json j) => WeeklyBalance(
        childId: '${j['child_id']}',
        startDate: '${j['start_date']}',
        endDate: '${j['end_date']}',
        asOf: _str(j['as_of']),
        basis: _str(j['basis']) ?? '기록된 끼니 기준',
        recordedMeals: _n(j['recorded_meals']),
        message: _str(j['message']) ?? '',
        schoolLunch: SchoolLunchBalance.fromJson(j['school_lunch']),
        dinner: DinnerBalance.fromJson(j['dinner']),
      );
}

/// 화면 표시 순서: 기본 5개 식품군 다음 그 밖의 이름(가나다순)
const foodGroupOrder = ['곡류', '단백질', '채소', '과일', '유제품'];

List<MapEntry<String, int>> orderedGroups(Map<String, int> groups) {
  int rank(String g) {
    final i = foodGroupOrder.indexOf(g);
    return i < 0 ? foodGroupOrder.length : i;
  }

  return groups.entries.toList()
    ..sort((a, b) {
      final r = rank(a.key).compareTo(rank(b.key));
      return r != 0 ? r : a.key.compareTo(b.key);
    });
}
