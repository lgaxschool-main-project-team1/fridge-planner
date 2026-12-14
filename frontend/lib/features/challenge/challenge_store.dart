import 'dart:async';

import 'package:flutter/foundation.dart';

import '../../core/api.dart';
import '../../data/demo/demo_data.dart';
import '../../data/ingredient_names.dart';
import '../../data/models.dart';
import '../../data/oneeat_api.dart';
import '../jobs/job_runner.dart';
import 'veggies.dart';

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
/// 실연동은 `GET/PUT /households/{hid}/challenge`(#213, R6 #233)로 설정을 조회·저장한다(부모만).
/// 실연동 맛봄 도장·접시 달력은 서버 조회(MealViews, #114)로 그린다. 아래 기기 안 기록(records)은 시연 모드 전용이다.
class ChallengeStore extends ChangeNotifier {
  ChallengeStore({required this.demo, this.api, this.hid, this.isParent = true}) {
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
    } else {
      // 실연동 달력은 한국 날짜의 이번 달로 연다. 11월 초기값은 시연 기록용이다.
      final now = DateTime.now().toUtc().add(const Duration(hours: 9));
      viewYear = now.year;
      viewMonth = now.month;
    }
  }

  final bool demo;
  final OneEatApi? api;
  final String? hid;
  final bool isParent;
  String? vegId;
  DateTime? startDate;

  // ── 실연동 상태(#233) ──
  bool get live => !demo && api != null && hid != null;
  bool loading = false;
  bool loadingMore = false;
  bool saving = false;
  ApiException? error;
  bool loaded = false;
  int version = 0;
  String? challengeId;
  /// keep·current_invalid·suggest·no_current·no_option·allergy_unconfirmed·no_child·invalid_start
  String? challengeStatus;
  /// keep·current_invalid면 지금 채소, suggest면 서버가 제안한 다음 채소 이름
  String? statusVegetable;
  /// ok·not_found·hidden·allergy_unconfirmed·allergy_unresolved·conditions_invalid·no_child
  String? optionsStatus;
  List<ChallengeOption> options = const [];
  int? nextOffset;
  List<String> hiddenNames = const [];
  /// 지금 채소가 가족 조건에 맞지 않아(current_invalid) 부모가 다른 채소를 고르는 중
  bool picking = false;
  final Map<String, String> _serverName = {}; // 앱 채소 ID → 서버 채소 이름
  int _gen = 0;
  Timer? _debounce;
  bool _disposed = false;

  /// 도장판·달력을 보여 줄 진행 중 도전이 있는지(다시 고르는 중이면 고르기 화면)
  bool get active => vegId != null && !picking;

  /// 서버 채소 이름. 권장 채소 8종이 아니면 ID가 곧 이름이다.
  String serverNameOf(String id) => _serverName[id] ?? (veggies[id]?.name ?? ingredientLabel(id));

  /// 실연동 고르기 목록: 서버가 가족 알레르기·제외 재료를 뺀 채소만 준다. 선택 가능 여부도 서버 값을 쓴다.
  List<Veg> get liveVeggies => [
        for (final o in options)
          vegFor(vegIdOf(o.vegetable)).withReason(
            picking && o.vegetable == statusVegetable
                ? 'current' // 지금 도전 중인 채소로는 바꿀 수 없다(서버 422)
                : o.selectable
                    ? null
                    : (o.reason ?? 'unavailable'),
          ),
      ];

  /// 실연동 접시 사진 삭제(부모만, #209). [gone]이면 사진이 서버에서 지워졌거나 이미 없으니 달력을 새로 받는다.
  /// 처리 중(`409 IMAGE_PROCESSING`)·저장소 장애(`503`)는 지우지 못한 것이라 [gone]이 false이고, 잠시 뒤 다시 누르게 안내한다.
  /// 식후 기록·맛봄 기록은 그대로 두고 사진만 지운다.
  Future<({bool gone, String message})> deletePlatePhoto(String imageId) async {
    if (!live || !isParent) return (gone: false, message: '사진 삭제는 부모만 할 수 있어요.');
    try {
      await api!.deleteImage(hid!, imageId);
      return (gone: true, message: '접시 사진을 삭제했어요. 식후 기록은 그대로예요');
    } on ApiException catch (e) {
      return switch (e.code) {
        'IMAGE_NOT_FOUND' => (gone: true, message: '이미 지워진 사진이에요'),
        'IMAGE_PROCESSING' => (gone: false, message: '사진을 아직 정리하고 있어요. 잠시 뒤 다시 삭제해 주세요'),
        'IMAGE_STORE_UNAVAILABLE' => (gone: false, message: '사진 저장소가 잠시 응답하지 않아요. 잠시 뒤 다시 삭제해 주세요'),
        _ => (gone: false, message: e.userMessage),
      };
    }
  }

  /// 도전 설정과 고르기 목록을 불러온다. [more]면 다음 쪽을 이어 붙인다.
  Future<void> load({bool more = false}) async {
    if (!live || !isParent) return;
    if (more && (nextOffset == null || loadingMore)) return;
    final gen = more ? _gen : ++_gen;
    more ? loadingMore = true : loading = true;
    error = null;
    _notify();
    try {
      final r = await api!.challenge(hid!, query: query, offset: more ? nextOffset! : 0);
      if (gen != _gen || _disposed) return; // 검색어가 바뀐 뒤 늦게 온 응답은 버린다
      _apply(r, more: more);
    } on ApiException catch (e) {
      if (gen == _gen) error = e;
    } finally {
      if (gen == _gen) {
        loading = false;
        loadingMore = false;
      }
      _notify();
    }
  }

  void _apply(ChallengeOverview r, {required bool more}) {
    loaded = true;
    version = r.version;
    challengeStatus = r.challengeStatus;
    statusVegetable = r.statusVegetable;
    optionsStatus = r.optionsStatus;
    nextOffset = r.nextOffset;
    hiddenNames = r.hidden;
    options = more ? [...options, ...r.options] : r.options;
    for (final o in r.options) {
      _serverName[vegIdOf(o.vegetable)] = o.vegetable;
    }
    final cur = r.current;
    challengeId = cur?.challengeId;
    if (cur == null) {
      vegId = null;
      startDate = null;
      picking = false;
    } else {
      vegId = vegIdOf(cur.vegetable);
      _serverName[vegId!] = cur.vegetable;
      startDate = cur.startDate;
      if (!canRepick) picking = false;
    }
  }

  /// 부모가 확정한 채소를 저장한다. 성공하면 null, 실패하면 화면에 보여 줄 문구.
  /// 서버가 최신 가족 조건으로 다시 확인하므로, 목록이 오래됐으면 거절될 수 있다(그때는 목록을 새로 받는다).
  Future<String?> save(String vegetableName) async {
    if (!live) return '연동 모드에서만 저장할 수 있어요.';
    if (saving) return null;
    saving = true;
    _notify();
    try {
      final s = await api!.putChallenge(hid!, vegetableName, version);
      vegId = vegIdOf(s.vegetable);
      _serverName[vegId!] = s.vegetable;
      startDate = s.startDate;
      version = s.version;
      challengeId = s.challengeId;
      picking = false;
      draft.clear();
      final now = DateTime.now().toUtc().add(const Duration(hours: 9));
      viewYear = now.year;
      viewMonth = now.month;
      saving = false;
      await load(); // 상태(keep 등)·목록을 서버 기준으로 다시 맞춘다
      return null;
    } on ApiException catch (e) {
      saving = false;
      final msg = switch (e.code) {
        'VERSION_CONFLICT' => '다른 곳에서 도전 설정이 바뀌었어요. 최신 설정을 다시 불러왔어요.',
        'CHALLENGE_UNAVAILABLE' => '지금은 이 채소를 도전으로 고를 수 없어요. 목록에서 다시 골라 주세요.',
        'IDEMPOTENCY_CONFLICT' => '같은 요청이 다른 내용으로 처리됐어요. 최신 설정을 다시 불러왔어요.',
        _ => e.userMessage,
      };
      if (!e.retryable) await load();
      _notify();
      return msg;
    } finally {
      saving = false;
      _notify();
    }
  }

  // ── 목록에 없는 채소 검수 요청(#213, R6 challenge/requests) ──
  List<VegetableRequest> requests = const [];
  bool requesting = false;
  int _reqGen = 0; // 목록 조회·요청 접수마다 증가: 접수보다 먼저 시작한 조회 결과를 버린다(PR 333 리뷰)

  /// 부모의 검수 요청 목록을 받는다. 실패해도 고르기 화면은 그대로 쓴다(목록만 비어 보인다).
  Future<void> loadRequests() async {
    if (!live || !isParent) return;
    final gen = ++_reqGen;
    try {
      final list = await api!.vegetableRequests(hid!);
      // 그사이 다른 조회가 시작됐거나 새 요청이 접수됐으면, 이 목록은 그보다 오래된 것이라 덮어쓰지 않는다
      if (gen != _reqGen || _disposed) return;
      requests = list;
      _notify();
    } on ApiException {
      // 요청 목록은 보조 정보라 조용히 넘긴다. 다음 요청·새로고침 때 다시 받는다.
    }
  }

  /// 목록에 없는 채소를 검수 요청한다. 접수되면 null, 아니면 화면에 보여 줄 문구.
  /// 접수돼도 바로 고를 수 있는 채소가 되지 않는다. 검수 뒤 목록에 들어오면 부모가 다시 골라 확정한다.
  Future<String?> requestVegetable(String name) async {
    if (!live) return '연동 모드에서만 요청할 수 있어요.';
    if (name.trim().isEmpty) return '채소 이름을 적어 주세요.';
    if (requesting) return null;
    requesting = true;
    _notify();
    try {
      final r = await api!.requestVegetable(hid!, name);
      _reqGen++; // 접수 전에 시작한 목록 조회가 늦게 와도 방금 접수한 채소를 지우지 않게 한다
      requests = [r, for (final x in requests) if (x.vegetable != r.vegetable) x];
      return null;
    } on ApiException catch (e) {
      if (e.code == 'CHALLENGE_REQUEST_UNAVAILABLE') {
        final type = e.fields.where((f) => f.loc.isNotEmpty && f.loc.last == 'name').map((f) => f.type).firstOrNull;
        return vegetableRequestRejectText(type);
      }
      if (e.code == 'PROFILE_REQUIRED') return '가족 정보를 먼저 등록해 주세요.';
      return e.userMessage;
    } finally {
      requesting = false;
      _notify();
    }
  }

  /// 지금 채소가 가족 조건에 맞지 않을 때(current_invalid), 또는 시작한 날(KST)에 잘못 고른 채소를 바로잡을 때
  /// 다른 채소를 고를 수 있다(서버 규칙, R5 승인 2026-12-14).
  bool get canRepick => live ? (challengeStatus == 'current_invalid' || startedToday) : true;

  /// 도전을 오늘(KST) 시작했는지. 시작한 날에는 잘못 고른 채소를 바꿀 수 있다.
  bool get startedToday {
    final s = startDate;
    if (s == null) return false;
    final now = DateTime.now().toUtc().add(const Duration(hours: 9));
    return s.year == now.year && s.month == now.month && s.day == now.day;
  }

  void beginRepick() {
    if (!live) {
      stop();
      return;
    }
    if (!canRepick) return;
    picking = true;
    draft.clear();
    _notify();
  }

  void cancelRepick() {
    picking = false;
    draft.clear();
    _notify();
  }

  void _notify() {
    if (!_disposed) notifyListeners();
  }

  @override
  void dispose() {
    _disposed = true;
    _debounce?.cancel();
    super.dispose();
  }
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
    if (live) {
      // 검색어가 바뀌는 즉시 이전 세대·커서를 버린다. 아니면 300ms 안에 '더보기'를 누를 때
      // 새 검색어에 이전 목록의 offset이 붙는다(PR 267 리뷰). 새 1쪽이 올 때까지 '더보기'는 숨긴다.
      _gen++;
      nextOffset = null;
      loadingMore = false;
      // 실연동 검색은 서버가 채소 이름으로 찾는다. 입력이 멈춘 뒤 한 번만 조회한다.
      _debounce?.cancel();
      _debounce = Timer(const Duration(milliseconds: 300), load);
    }
  }

  void toggleShowAll() {
    showAll = !showAll;
    notifyListeners();
  }

  /// 달력을 [day]가 있는 달로 옮긴다.
  void showMonth(DateTime day) {
    viewYear = day.year;
    viewMonth = day.month;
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
