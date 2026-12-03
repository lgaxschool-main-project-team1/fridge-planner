import 'package:flutter/foundation.dart';

import '../../data/demo/demo_data.dart';
import '../jobs/job_runner.dart';

/// 그날의 한 입 기록. 맛봄은 부모가 확인한 '알고 자발적으로 맛봄'만 true다.
class DayRecord {
  const DayRecord({this.tasted = false, this.sample, this.filePath});
  final bool tasted;
  final int? sample; // 시연 샘플 접시 사진 번호
  final String? filePath; // 시연 모드에서 기기에서 고른 사진(서버 업로드 없음)
  bool get hasPhoto => sample != null || filePath != null;
}

const samplePhotos = [
  ('카레라이스', ['#E59A2B', '#2FA36B', '#FFFDF8', '#F26B21']),
  ('채소볶음', ['#FCE7A2', '#F26B21', '#2E8B57', '#FFFDF7']),
  ('순두부찌개', ['#FFC649', '#FFFDF5', '#C98A3D', '#2A7B4F']),
  ('두부조림', ['#F5C754', '#9AD97B', '#D7F2C2', '#D99E2B']),
];

/// 도전 한 입: 가구 공통 채소 1개(14일) + 아이별 맛봄 기록(#199-4, 도전 정책 #125).
/// 저장·조회 API(`PUT/GET /households/{hid}/challenge`, #213)가 아직 없어 실연동에서는 저장하지 않는다.
class ChallengeStore extends ChangeNotifier {
  ChallengeStore({required this.demo}) {
    if (demo) {
      vegId = 'broccoli';
      startDate = DateTime(2026, 11, 18);
      records['jiwoo|broccoli'] = {
        '2026-11-19': const DayRecord(tasted: true, sample: 0),
        '2026-11-21': const DayRecord(tasted: true),
        '2026-11-24': const DayRecord(tasted: true, sample: 1),
        '2026-11-25': const DayRecord(sample: 3),
        '2026-11-27': const DayRecord(tasted: true, sample: 0),
        '2026-11-30': const DayRecord(tasted: true),
      };
      records['seojun|broccoli'] = {
        '2026-11-24': const DayRecord(tasted: true, sample: 2),
      };
    }
  }

  final bool demo;
  String? vegId;
  DateTime? startDate;
  /// 기록은 '아이|채소' 별로 둔다. 새 도전의 도장판·달력은 현재 채소 기록만 읽고, 이전 채소 기록은 보존한다(PR #232 리뷰).
  final Map<String, Map<String, DayRecord>> records = {};
  String _rk(String kidId) => '$kidId|${vegId ?? '-'}';
  final Set<String> draft = {};
  String query = '';
  bool showAll = false;
  int viewYear = 2026;
  int viewMonth = 11;
  String? kidId; // 기록을 보는 아이

  void selectKid(String id) {
    kidId = id;
    notifyListeners();
  }

  /// 가족 알레르기로 목록에서 빠지는 채소(시연: 서준 토마토 알레르기)
  Set<String> get hiddenByAllergy => demo ? {'tomato'} : {};

  static const goal = 8;

  int tastedCount(String kidId) => (records[_rk(kidId)] ?? {}).values.where((r) => r.tasted).length;

  DayRecord recordOf(String kidId, String key) => (records[_rk(kidId)] ?? {})[key] ?? const DayRecord();

  void setDay(String kidId, String key, DayRecord r) {
    final m = records.putIfAbsent(_rk(kidId), () => {});
    if (!r.tasted && !r.hasPhoto) {
      m.remove(key);
    } else {
      m[key] = r;
    }
    notifyListeners();
  }

  /// 홈 '저녁 후' 맛봄 결과를 오늘 칸에 반영(시연 모드). null이면 오늘 기록을 비운다.
  void setToday(bool? tasted, {String kidId = 'jiwoo'}) {
    if (!demo) return;
    final key = ymd(demoToday);
    final cur = recordOf(kidId, key);
    setDay(kidId, key, DayRecord(tasted: tasted ?? false, sample: cur.sample, filePath: cur.filePath));
  }

  void toggleDraft(String id) {
    draft.contains(id) ? draft.remove(id) : draft.add(id);
    notifyListeners();
  }

  void pick(String id) {
    draft
      ..clear()
      ..add(id);
    notifyListeners();
  }

  /// 시연에서만 저장(가구 공통 1개). 시작일은 서버가 KST 오늘로 정하는 계약(#213)을 따른다.
  void start() {
    if (!demo || draft.isEmpty) return;
    vegId = draft.first;
    startDate = demoToday;
    viewYear = 2026;
    viewMonth = 12;
    notifyListeners();
  }

  void stop() {
    vegId = null;
    startDate = null;
    draft.clear();
    notifyListeners();
  }

  void setQuery(String q) {
    query = q;
    showAll = false;
    notifyListeners();
  }

  void toggleShowAll() {
    showAll = !showAll;
    notifyListeners();
  }

  void moveMonth(int d) {
    var m = viewMonth + d, y = viewYear;
    if (m < 1) {
      m = 12;
      y--;
    } else if (m > 12) {
      m = 1;
      y++;
    }
    viewMonth = m;
    viewYear = y;
    notifyListeners();
  }

  int dayOfChallenge(DateTime today) => startDate == null ? 0 : today.difference(startDate!).inDays + 1;
}
