import 'package:flutter_test/flutter_test.dart';
import 'package:mobile/core/api.dart';
import 'package:mobile/data/meal_record_models.dart';
import 'package:mobile/features/meal_views/meal_views.dart';

/// 접시 달력·주간 식품군 균형 조회(#114, R6 PR 270) 화면 연결
void main() {
  PlateDay day(String date, String status, {String? meal, String? veg, String? image}) =>
      PlateDay.fromJson({'date': date, 'status': status, 'meal_status': meal, 'vegetable': veg, 'image_id': image});

  group('접시 달력', () {
    test('서버 응답을 날짜별 칸으로 읽는다', () {
      final cal = PlateCalendar.fromJson({
        'child_id': 'c1',
        'month': '2026-12',
        'days': [
          {'date': '2026-12-01', 'status': 'tasted', 'meal_status': 'confirmed', 'vegetable': '브로콜리', 'image_id': 'img-1'},
          {'date': '2026-12-02', 'status': 'pending', 'meal_status': null, 'vegetable': null, 'image_id': null},
          {'date': '2026-12-03', 'status': 'unrecorded', 'meal_status': 'unconfirmed', 'vegetable': null, 'image_id': null},
        ],
      });
      expect(cal.month, '2026-12');
      expect(cal.day('2026-12-01')!.tasted, isTrue);
      expect(cal.day('2026-12-01')!.imageId, 'img-1');
      expect(cal.day('2026-12-02')!.pending, isTrue);
      expect(cal.day('2026-12-02')!.hasPhoto, isFalse);
      expect(cal.day('2026-12-03')!.mealStatus, 'unconfirmed');
      expect(cal.day('2026-12-04'), isNull);
    });

    test('도장은 2주(14일) 안에서 지금 채소를 맛봤다고 확인된 날만 센다', () {
      final start = DateTime(2026, 11, 25); // 11/25 ~ 12/8
      final days = [
        day('2026-11-24', 'tasted', meal: 'confirmed', veg: '브로콜리'), // 시작 전
        day('2026-11-25', 'tasted', meal: 'confirmed', veg: '브로콜리'),
        day('2026-11-30', 'tasted', meal: 'confirmed', veg: '당근'), // 이전 도전 채소
        day('2026-12-01', 'not_tasted', meal: 'confirmed', veg: '브로콜리'),
        day('2026-12-03', 'tasted', meal: 'confirmed', veg: '브로콜리'),
        day('2026-12-03', 'tasted', meal: 'confirmed', veg: '브로콜리'), // 같은 날은 한 번
        day('2026-12-08', 'tasted', meal: 'confirmed', veg: '브로콜리'), // 14일째
        day('2026-12-09', 'tasted', meal: 'confirmed', veg: '브로콜리'), // 끝난 뒤
      ];
      expect(tastedInChallenge(days, vegetable: '브로콜리', start: start), 3);
      expect(challengeMonths(start), ['2026-11', '2026-12']);
      expect(challengeMonths(DateTime(2026, 12, 1)), ['2026-12']);
    });

    test('날짜 안내는 맛보지 않은 날도 격려로 말하고, 미확인은 집계에서 뺀다고 알린다', () {
      expect(plateDayText(day('2026-12-01', 'tasted', meal: 'confirmed', veg: '브로콜리'), '당근').$2, contains('브로콜리를 알고 스스로'));
      expect(plateDayText(day('2026-12-01', 'tasted', meal: 'confirmed', veg: '양배추'), '당근').$2, contains('양배추를'));
      expect(plateDayText(day('2026-12-01', 'tasted', meal: 'confirmed', veg: '시금치'), '당근').$2, contains('시금치를'));
      expect(plateDayText(day('2026-12-01', 'tasted', meal: 'confirmed', veg: '당근'), '').$2, contains('당근을'));
      expect(plateDayText(day('2026-12-01', 'not_tasted', meal: 'confirmed'), '당근').$2, contains('다음에 또'));
      expect(plateDayText(day('2026-12-01', 'pending'), '당근').$1, contains('기다리고'));
      expect(plateDayText(day('2026-12-01', 'unrecorded', meal: 'unconfirmed'), '당근').$2, contains('빼요'));
      expect(plateDayText(day('2026-12-01', 'unrecorded', meal: 'not_eaten'), '당근').$1, contains('먹지 않은'));
      expect(plateDayText(day('2026-12-01', 'unrecorded'), '당근').$1, '기록이 없어요');
    });
  });

  group('주간 균형', () {
    test('주는 월요일부터 시작한다', () {
      expect(weekStartOf(DateTime(2026, 12, 5)), DateTime(2026, 11, 30)); // 토
      expect(weekStartOf(DateTime(2026, 12, 6)), DateTime(2026, 11, 30)); // 일
      expect(weekStartOf(DateTime(2026, 11, 30)), DateTime(2026, 11, 30)); // 월
    });

    test('급식과 저녁을 따로 읽고, 뺀 끼니를 안내한다', () {
      final b = WeeklyBalance.fromJson({
        'child_id': 'c1',
        'start_date': '2026-11-30',
        'end_date': '2026-12-06',
        'as_of': '2026-12-05',
        'basis': '기록된 끼니 기준',
        'recorded_meals': 3,
        'message': '기록된 끼니 기준으로 급식 점심의 곡류 1끼·확인된 저녁의 채소 2끼를 확인했어요.',
        'school_lunch': {
          'confirmed_meals': 1,
          'fully_mapped_meals': 0,
          'food_groups': {'곡류': 1},
          'unclassified_items': 1,
          'estimated_items': 2,
        },
        'dinner': {
          'confirmed_meals': 2,
          'unconfirmed_meals': 1,
          'not_eaten_meals': 0,
          'unrecorded_days': 2,
          'meals_with_food_groups': 2,
          'food_groups': {'유제품': 1, '채소': 2, '곡류': 1, '양념': 1, '단백질': 0},
        },
      });
      expect(b.notStarted, isFalse);
      expect(b.recordedMeals, 3);
      expect(b.schoolLunch.unclassifiedItems, 1);
      expect(b.schoolLunch.estimatedItems, 2);
      expect(b.dinner.foodGroups.containsKey('단백질'), isFalse, reason: '0끼 식품군은 그리지 않는다');
      expect([for (final e in orderedGroups(b.dinner.foodGroups)) e.key], ['곡류', '채소', '유제품', '양념']);
      expect(b.dinner.excludedText, '미확인 1끼 · 기록 없음 2일은 빼고 셌어요');
      expect(const DinnerBalance().excludedText, isNull);
    });

    test('아직 시작하지 않은 주는 as_of가 없다', () {
      final b = WeeklyBalance.fromJson({
        'child_id': 'c1',
        'start_date': '2026-12-07',
        'end_date': '2026-12-13',
        'as_of': null,
        'recorded_meals': 0,
        'message': '아직 식품군을 확인할 수 있는 끼니가 없어요.',
        'school_lunch': {},
        'dinner': {},
      });
      expect(b.notStarted, isTrue);
      expect(b.basis, '기록된 끼니 기준');
      expect(b.dinner.confirmedMeals, 0);
    });
  });

  group('조회 캐시', () {
    PlateCalendar cal(String month, String status) => PlateCalendar(
        childId: 'c1', month: month, days: [PlateDay(date: '$month-01', status: status)]);

    test('같은 달은 한 번만 받고, 탭에 다시 들어오면(invalidate) 이전 값을 보여 주며 새로 받는다', () async {
      var calls = 0;
      var status = 'pending';
      final v = MealViews(
        fetchPlate: (child, month) async {
          calls++;
          return cal(month, status);
        },
        fetchBalance: (child, ws) => throw UnimplementedError(),
      );
      v.ensurePlate('c1', '2026-12');
      expect(v.plateLoading('c1', '2026-12'), isTrue);
      await pumpEventQueue();
      v.ensurePlate('c1', '2026-12');
      await pumpEventQueue();
      expect(calls, 1);
      expect(v.plate('c1', '2026-12')!.day('2026-12-01')!.status, 'pending');

      status = 'tasted';
      v.invalidate();
      v.ensurePlate('c1', '2026-12');
      expect(v.plate('c1', '2026-12')!.day('2026-12-01')!.status, 'pending', reason: '받는 동안 이전 값 유지');
      await pumpEventQueue();
      expect(calls, 2);
      expect(v.plate('c1', '2026-12')!.day('2026-12-01')!.status, 'tasted');
    });

    test('오류는 저절로 다시 요청하지 않고, 다시 시도를 누르면 받는다', () async {
      var fail = true;
      var calls = 0;
      final v = MealViews(
        fetchPlate: (child, month) => throw UnimplementedError(),
        fetchBalance: (child, ws) async {
          calls++;
          if (fail) throw ApiException(503, code: 'MEAL_RECORD_STORE_UNAVAILABLE', message: '잠시 후 다시 시도해 주세요.');
          return WeeklyBalance.fromJson({'child_id': child, 'start_date': ws, 'end_date': ws, 'as_of': ws, 'message': 'ok'});
        },
      );
      v.ensureBalance('c1', '2026-11-30');
      await pumpEventQueue();
      expect(v.balanceError('c1', '2026-11-30')!.code, 'MEAL_RECORD_STORE_UNAVAILABLE');
      v.ensureBalance('c1', '2026-11-30'); // 화면이 다시 그려져도 반복 요청하지 않는다
      await pumpEventQueue();
      expect(calls, 1);

      fail = false;
      v.retryBalance('c1', '2026-11-30');
      await pumpEventQueue();
      expect(calls, 2);
      expect(v.balanceError('c1', '2026-11-30'), isNull);
      expect(v.balance('c1', '2026-11-30')!.message, 'ok');
    });

    test('응답 형식이 달라 읽지 못해도 오류로 남겨 다시 시도할 수 있다(PR 303 후속 리뷰)', () async {
      var calls = 0;
      var broken = true;
      final v = MealViews(
        fetchPlate: (child, month) async {
          calls++;
          if (broken) throw TypeError(); // 본문이 Map이 아니어서 형 변환 실패
          return cal(month, 'tasted');
        },
        fetchBalance: (child, ws) => throw UnimplementedError(),
      );
      v.ensurePlate('c1', '2026-12');
      await pumpEventQueue();
      expect(v.plateLoading('c1', '2026-12'), isFalse);
      expect(v.plateError('c1', '2026-12'), isNotNull);
      expect(v.plateError('c1', '2026-12')!.userMessage, contains('다시 시도'));

      broken = false;
      v.retryPlate('c1', '2026-12');
      await pumpEventQueue();
      expect(calls, 2);
      expect(v.plateError('c1', '2026-12'), isNull);
      expect(v.plate('c1', '2026-12'), isNotNull);
    });

    test('만료를 본 작업마다 한 번만 다시 받는다(PR 303 후속 리뷰)', () async {
      var calls = 0;
      final v = MealViews(
        fetchPlate: (child, month) async {
          calls++;
          return cal(month, 'tasted');
        },
        fetchBalance: (child, ws) => throw UnimplementedError(),
      );
      Future<void> look() async {
        v.ensurePlate('c1', '2026-12');
        await pumpEventQueue();
      }

      await look();
      expect(calls, 1);
      v.refreshOnExpired('b1');
      await look();
      expect(calls, 2, reason: '처음 본 만료는 다시 받는다');
      v.refreshOnExpired('b1'); // 같은 작업 카드가 다시 올라옴
      await look();
      expect(calls, 2);
      v.refreshOnExpired('b2'); // 다른 작업의 첫 만료
      await look();
      expect(calls, 3);
    });

    test('접시 사진을 올린 뒤에는 달력 칸에 사진이 보일 때까지만 몇 번 더 받는다', () async {
      var calls = 0;
      String? image;
      final v = MealViews(
        fetchPlate: (child, month) async {
          calls++;
          return PlateCalendar(childId: 'c1', month: month, days: [PlateDay(date: '$month-18', status: 'tasted', imageId: image)]);
        },
        fetchBalance: (child, ws) => throw UnimplementedError(),
      );
      addTearDown(v.dispose);
      // 달력 화면이 보이는 동안처럼, 알림이 오면 다시 ensure한다
      v.addListener(() => v.ensurePlate('c1', '2026-12'));
      v.ensurePlate('c1', '2026-12');
      await pumpEventQueue();
      expect(calls, 1);
      const tick = Duration(milliseconds: 40);
      v.refreshForPlatePhoto('c1', '2026-12-18', every: tick, times: 50);
      await Future<void>.delayed(tick * 2.5);
      expect(calls, greaterThanOrEqualTo(2), reason: '사진이 정리되기 전에는 다시 받는다');
      image = 'img-1'; // 서버의 사진 정리가 끝남
      await Future<void>.delayed(tick * 2);
      expect(v.plate('c1', '2026-12')!.day('2026-12-18')!.hasPhoto, isTrue);
      final after = calls;
      await Future<void>.delayed(tick * 6);
      expect(calls, after, reason: '사진이 보이면 그만 받는다');
    });

    test('접시 사진을 기다리는 것도 정해진 횟수가 지나면 멈춘다', () async {
      var calls = 0;
      final v = MealViews(
        fetchPlate: (child, month) async {
          calls++;
          return PlateCalendar(childId: 'c1', month: month, days: const []);
        },
        fetchBalance: (child, ws) => throw UnimplementedError(),
      );
      addTearDown(v.dispose);
      v.addListener(() => v.ensurePlate('c1', '2026-12'));
      v.ensurePlate('c1', '2026-12');
      await pumpEventQueue();
      const tick = Duration(milliseconds: 20);
      v.refreshForPlatePhoto('c1', '2026-12-18', every: tick, times: 3);
      await Future<void>.delayed(tick * 12);
      expect(calls, 1 + 3);
    });

    test('아이·주가 다르면 따로 받는다', () async {
      final asked = <String>[];
      final v = MealViews(
        fetchPlate: (child, month) => throw UnimplementedError(),
        fetchBalance: (child, ws) async {
          asked.add('$child|$ws');
          return WeeklyBalance.fromJson({'child_id': child, 'start_date': ws, 'end_date': ws, 'as_of': ws});
        },
      );
      v
        ..ensureBalance('c1', '2026-11-30')
        ..ensureBalance('c2', '2026-11-30')
        ..ensureBalance('c1', '2026-11-23');
      await pumpEventQueue();
      expect(asked, ['c1|2026-11-30', 'c2|2026-11-30', 'c1|2026-11-23']);
    });
  });
}
