import 'dart:async';

import 'package:flutter/foundation.dart';

import '../../core/api.dart';
import '../../data/meal_record_models.dart';
import '../../data/oneeat_api.dart';

class _Entry<T> {
  T? data;
  ApiException? error;
  bool loading = false;
  int epoch = -1; // 받아 온 세대. 지금 세대와 다르면 다시 받는다(받는 동안 이전 값은 그대로 보여 준다).
}

/// 실연동 접시 달력·주간 균형 조회 캐시(#114, R6 PR 270). 시연 모드에서는 만들지 않는다.
/// 화면 build 안에서 ensure*를 불러도 되게, 요청은 다음 마이크로태스크에서 보낸다.
/// 탭에 들어올 때 [invalidate]하면 다음 ensure*에서 새로 받는다(식후 기록이 끝난 뒤 반영되게).
class MealViews extends ChangeNotifier {
  MealViews({required this.fetchPlate, required this.fetchBalance});

  factory MealViews.live(OneEatApi api, String hid) => MealViews(
        fetchPlate: (child, month) => api.plateCalendar(hid, child, month),
        fetchBalance: (child, weekStart) => api.weeklyBalance(hid, child, weekStart),
      );

  final Future<PlateCalendar> Function(String childId, String month) fetchPlate;
  final Future<WeeklyBalance> Function(String childId, String weekStart) fetchBalance;

  final Map<String, _Entry<PlateCalendar>> _plates = {};
  final Map<String, _Entry<WeeklyBalance>> _balances = {};
  int _epoch = 0;
  bool _disposed = false;

  PlateCalendar? plate(String childId, String month) => _plates['$childId|$month']?.data;

  /// 지금 세대에서 오류 없이 새로 받은 달력만. 다시 받는 중이거나 마지막 조회가 실패했으면 null이다.
  /// 이전 값을 보여 줘도 되는 화면(달력·도장판)은 [plate]를, 지금 상태를 단정해야 하는 곳(만료 카드)은 이것을 쓴다(PR 303 리뷰).
  PlateCalendar? freshPlate(String childId, String month) {
    final e = _plates['$childId|$month'];
    if (e == null || e.loading || e.error != null || e.epoch != _epoch) return null;
    return e.data;
  }
  bool plateLoading(String childId, String month) => _plates['$childId|$month']?.loading ?? false;
  ApiException? plateError(String childId, String month) => _plates['$childId|$month']?.error;

  WeeklyBalance? balance(String childId, String weekStart) => _balances['$childId|$weekStart']?.data;
  bool balanceLoading(String childId, String weekStart) => _balances['$childId|$weekStart']?.loading ?? false;
  ApiException? balanceError(String childId, String weekStart) => _balances['$childId|$weekStart']?.error;

  void ensurePlate(String childId, String month) => _ensure(_plates, '$childId|$month', () => fetchPlate(childId, month));
  void ensureBalance(String childId, String weekStart) =>
      _ensure(_balances, '$childId|$weekStart', () => fetchBalance(childId, weekStart));

  /// 오류 뒤 '다시 시도'
  void retryPlate(String childId, String month) {
    _plates['$childId|$month']?.epoch = -1;
    ensurePlate(childId, month);
    notifyListeners();
  }

  void retryBalance(String childId, String weekStart) {
    _balances['$childId|$weekStart']?.epoch = -1;
    ensureBalance(childId, weekStart);
    notifyListeners();
  }

  /// 다음 ensure*에서 모두 새로 받는다. 받는 동안 이전 값은 그대로 보여 준다.
  void invalidate() => _epoch++;

  /// 지금 보이는 화면도 바로 다시 받게 한다(식후 기록이 끝난 직후 홈 도장판 등).
  void refresh() {
    _epoch++;
    if (!_disposed) notifyListeners();
  }

  final Set<String> _expiredJobs = {};

  Timer? _photoTimer;

  /// 식후 기록에 접시 사진을 올린 뒤: 서버는 달력용 사진을 따로 정리하는 작업(약 5분마다, 실패하면 10분 뒤 재시도)이
  /// 끝나야 달력에 사진을 보낸다. 기록이 끝난 순간에는 아직 사진이 없으므로, 그 날 칸에 사진이 보일 때까지
  /// [every]마다 [times]번 더 받는다. [mealDate]를 모르면 정해진 횟수만 받는다.
  void refreshForPlatePhoto(String childId, String? mealDate,
      {Duration every = const Duration(minutes: 1), int times = 15}) {
    _photoTimer?.cancel();
    var left = times;
    _photoTimer = Timer.periodic(every, (t) {
      final day = mealDate == null || mealDate.length < 7 ? null : plate(childId, mealDate.substring(0, 7))?.day(mealDate);
      if (_disposed || (day?.hasPhoto ?? false) || left-- <= 0) {
        t.cancel();
        return;
      }
      refresh();
    });
  }

  /// 식후 기록 작업의 만료를 처음 봤을 때 한 번만 [refresh]한다. 카드가 다시 올라와도 같은 작업으로는 다시 받지 않는다(PR 303 후속 리뷰).
  /// 처음 본 만료는 다시 받아야 만료 전에 받아 둔 달력 값으로 끼니를 말하지 않는다(PR 303 리뷰).
  void refreshOnExpired(String jobId) {
    if (_expiredJobs.add(jobId)) refresh();
  }

  /// 도전 기간(시작일부터 14일)의 서버 맛봄 수. 기간에 걸친 달을 조회 예약한다(build 안에서 불러도 된다).
  /// 아직 한 번도 받지 못한 달이 있으면 null(화면은 0으로 단정하지 않는다).
  int? challengeTastedCount(String childId, {required String vegetable, required DateTime? start}) {
    if (start == null) return 0;
    final months = challengeMonths(start);
    for (final mo in months) {
      ensurePlate(childId, mo);
    }
    final cals = [for (final mo in months) plate(childId, mo)];
    if (cals.any((c) => c == null)) return null;
    return tastedInChallenge([for (final c in cals) ...c!.days], vegetable: vegetable, start: start);
  }

  void _ensure<T>(Map<String, _Entry<T>> map, String key, Future<T> Function() fetch) {
    final e = map.putIfAbsent(key, _Entry<T>.new);
    if (e.loading || e.epoch == _epoch) return;
    e.loading = true;
    final epoch = _epoch;
    scheduleMicrotask(() async {
      try {
        final v = await fetch();
        e
          ..data = v
          ..error = null;
      } on ApiException catch (err) {
        e.error = err;
      } catch (_) {
        // 응답 형식이 달라 읽지 못한 경우 등. 오류로 남겨야 카드가 '다시 시도'를 보여 준다(PR 303 후속 리뷰).
        e.error = ApiException(0, code: 'CLIENT_UNREADABLE', message: '기록을 읽지 못했어요. 다시 시도해 주세요.');
      } finally {
        e
          ..loading = false
          ..epoch = epoch;
        if (!_disposed) notifyListeners();
      }
    });
  }

  @override
  void dispose() {
    _disposed = true;
    _photoTimer?.cancel();
    super.dispose();
  }
}
