import 'dart:async';

import 'package:flutter/foundation.dart';

import '../../core/api.dart';
import '../../data/school_meal_models.dart';

/// 홈 급식 카드가 보여 줄 아이 한 명의 하루 점심. 급식 출처는 아이마다 따로다(docs/08_API명세.md 급식 조회).
class HomeLunchDay {
  const HomeLunchDay(this.sourceId, this.lunch);

  /// null이면 이 아이에게 급식 출처가 아직 없다.
  final String? sourceId;

  /// 부모가 확인한 그날 점심. null이면 확인된 기록이 없다('급식 없음'이 아니라 '급식 정보 없음').
  final SchoolMealDay? lunch;

  bool get hasSource => sourceId != null;

  /// 메뉴 중 알레르기 번호가 빠진 것이 있다('없음'으로 보지 않는다).
  bool get allergyUnknown => lunch?.items.any((x) => x.allergyNumbers == null) ?? false;
}

/// 실연동 홈 급식 카드 조회 캐시(#125). 아이·날짜별로 받는다. 시연 모드에서는 만들지 않는다.
/// 화면 build 안에서 [ensure]를 불러도 되게 요청은 다음 마이크로태스크에서 보낸다.
/// [refresh]하면 지금 보이는 날짜도 다시 받는다(급식 등록·당겨서 새로 고침 뒤). 받는 동안 이전 값은 그대로 보여 준다.
class HomeLunch extends ChangeNotifier {
  HomeLunch(this.fetch);

  /// GET school-meals(child_id, start, end) → (source_id, items)
  final Future<(String?, List<SchoolMealDay>)> Function(String childId, String start, String end) fetch;

  final Map<String, _Entry> _days = {};
  int _epoch = 0;
  bool _disposed = false;

  HomeLunchDay? day(String childId, String date) => _days['$childId|$date']?.data;
  bool loading(String childId, String date) => _days['$childId|$date']?.loading ?? false;
  ApiException? error(String childId, String date) => _days['$childId|$date']?.error;

  void ensure(String childId, String date) {
    final e = _days.putIfAbsent('$childId|$date', _Entry.new);
    if (e.loading || e.epoch == _epoch) return;
    e.loading = true;
    final epoch = _epoch;
    scheduleMicrotask(() async {
      try {
        final (sourceId, items) = await fetch(childId, date, date);
        final lunch = items.where((x) => x.date == date && x.meal == 'lunch').firstOrNull;
        e
          ..data = HomeLunchDay(sourceId, lunch)
          ..error = null;
      } on ApiException catch (err) {
        e.error = err;
      } catch (_) {
        // 응답 형식이 달라 읽지 못한 경우. 오류로 남겨야 '급식 정보 없음'으로 단정하지 않는다.
        e.error = ApiException(0, code: 'CLIENT_UNREADABLE', message: '급식을 읽지 못했어요. 다시 시도해 주세요.');
      } finally {
        e
          ..loading = false
          ..epoch = epoch;
        if (!_disposed) notifyListeners();
      }
    });
  }

  /// 다음 [ensure]에서 새로 받는다(홈 탭에 다시 들어올 때).
  void invalidate() => _epoch++;

  /// 지금 보이는 카드도 바로 다시 받게 한다.
  void refresh() {
    _epoch++;
    if (!_disposed) notifyListeners();
  }

  @override
  void dispose() {
    _disposed = true;
    super.dispose();
  }
}

class _Entry {
  HomeLunchDay? data;
  ApiException? error;
  bool loading = false;
  int epoch = -1;
}
