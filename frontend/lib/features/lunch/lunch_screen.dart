import 'package:flutter/material.dart';

import '../../app/app_model.dart';
import '../../core/api.dart';
import '../../core/art.dart';
import '../../core/theme.dart';
import '../../core/widgets.dart';
import '../../data/demo/demo_data.dart';
import '../../data/job_backend.dart';
import '../../data/school_meal_models.dart';
import '../dinner/photo_picker.dart';
import '../jobs/job_runner.dart';
import 'schedule_photo_import.dart';
import 'school_meal_screens.dart';

const _wd = ['', '월', '화', '수', '목', '금', '토', '일'];

/// HTML lunch() — 아이별 날짜별 급식 · 월 달력.
/// 시연: 아이별 예시 급식. 실연동: 아이마다 정한 급식 출처의 부모 확인 급식
/// (`GET /households/{hid}/school-meals?child_id=`, 그래프 C). 형제가 다른 기관에 다닐 수 있다.
/// 부모는 여기서 아이별 출처를 정하고 NEIS·식단표 사진으로 급식을 가져온다(확인한 급식만 저장).
class LunchScreen extends StatefulWidget {
  const LunchScreen({super.key, this.kidId, this.initialDate});
  final String? kidId;

  /// 처음 고를 날짜. 홈 '내일 점심' 카드에서 열면 내일이다(#382 리뷰). 없으면 오늘.
  final DateTime? initialDate;
  @override
  State<LunchScreen> createState() => _LunchScreenState();
}

class _LunchScreenState extends State<LunchScreen> {
  String? _kid;
  late DateTime _sel;
  late int _year;
  late int _month;
  bool _inited = false;

  // 실연동
  Map<String, List<SchoolMealDay>> _meals = const {};
  String? _sourceId;
  MealSource? _source; // 부모만 조회할 수 있다
  bool _loading = false;
  ApiException? _err;
  bool _starting = false;
  int _gen = 0;
  late SchedulePhotoImport _photoImport;

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    final m = AppScope.read(context);
    _kid ??= widget.kidId ?? (m.kids.isEmpty ? null : m.kids.first.id);
    if (!_inited) {
      final d = widget.initialDate ?? m.today;
      _sel = DateTime(d.year, d.month, d.day); // 달력 칸(DateTime(y, m, d))과 같게 맞춘다
      _year = _sel.year;
      _month = _sel.month;
      _photoImport = _photoImportFor(m, _kid);
      _inited = true;
      _refresh();
    }
  }

  AppModel get _m => AppScope.read(context);

  /// 올린 식단표 사진은 아이(기관)별로 남긴다. 실연동은 기기에 남겨 화면을 다시 열어도 같은 사진으로 등록을 이어 간다.
  static SchedulePhotoImport _photoImportFor(AppModel m, String? kid) => m.isDemo
      ? SchedulePhotoImport(scope: 'demo:$kid')
      : SchedulePhotoImport(prefs: m.session.prefs, scope: '${m.session.householdId!}:$kid');

  /// 다른 아이를 고르면 그 아이의 출처·급식으로 바꾼다.
  void _selectKid(String id) {
    if (id == _kid) return;
    setState(() {
      _kid = id;
      _gen++; // 이전 아이의 늦은 응답은 버린다
      _meals = const {};
      _sourceId = null;
      _source = null;
      _err = null;
      _photoImport = _photoImportFor(_m, id);
    });
    _refresh();
  }

  /// 실연동은 급식 목록·출처를, 시연은 체험용 출처만 다시 읽는다(시연 달력은 예시 급식 그대로).
  void _refresh() => _m.isDemo ? _loadDemoSource() : _load();

  Future<void> _loadDemoSource() async {
    final kid = _kid;
    if (kid == null) return;
    final st = await _m.schoolMeals.source(kid);
    if (mounted && kid == _kid) setState(() => _source = st.source);
  }
  String get _hid => _m.session.householdId!;
  String? get _savedJob => _m.session.prefs.getString(schoolMealJobKey(_hid));

  Future<void> _load() async {
    final kid = _kid;
    if (kid == null) return;
    final gen = ++_gen;
    final m = _m;
    final first = DateTime(_year, _month, 1), last = DateTime(_year, _month + 1, 0);
    setState(() {
      _loading = true;
      _err = null;
    });
    try {
      final (sourceId, items) = await m.schoolMeals.meals(kid, ymd(first), ymd(last));
      MealSource? source = _source;
      if (m.session.isParent) {
        try {
          source = (await m.schoolMeals.source(kid)).source;
        } on ApiException {
          // 출처 이름은 보조 정보라 실패해도 급식 목록은 보여 준다
        }
      }
      if (!mounted || gen != _gen) return;
      final byDate = <String, List<SchoolMealDay>>{};
      for (final d in items) {
        byDate.putIfAbsent(d.date, () => []).add(d);
      }
      setState(() {
        _meals = byDate;
        _sourceId = sourceId;
        _source = source;
      });
    } on ApiException catch (e) {
      if (mounted && gen == _gen) setState(() => _err = e);
    }
    if (mounted && gen == _gen) setState(() => _loading = false);
  }

  void _moveMonth(int by) {
    final t = DateTime(_year, _month + by);
    setState(() {
      _year = t.year;
      _month = t.month;
    });
    if (!_m.isDemo) _load();
  }

  @override
  Widget build(BuildContext context) {
    final m = AppScope.of(context);
    final kids = m.kids;
    final k = kids.where((x) => x.id == _kid).firstOrNull ?? (kids.isEmpty ? null : kids.first);
    return Scaffold(
      backgroundColor: C.bg,
      body: SafeArea(
        child: Column(children: [
          const SubTop('급식'),
          Expanded(
            child: m.isDemo
                ? ListView(padding: const EdgeInsets.fromLTRB(20, 8, 20, 24), children: [
                    _kidChips(kids, k),
                    const SizedBox(height: 12),
                    _demoImportCard(),
                    const SizedBox(height: 12),
                    if (k != null) ...[
                      _dayCard(k),
                      const SizedBox(height: 12),
                      _calendar(dayTap: (d) => demoLunchOf(k.id, d) != null, short: (d) => demoLunchOf(k.id, d)?.short, demo: true),
                      const SizedBox(height: 8),
                      const Center(child: SourceBadge(SourceKind.mock)),
                    ],
                  ])
                : RefreshIndicator(
                    onRefresh: _load,
                    child: ListView(padding: const EdgeInsets.fromLTRB(20, 8, 20, 24), children: _live(m, kids, k)),
                  ),
          ),
        ]),
      ),
    );
  }

  Widget _kidChips(List<KidView> kids, KidView? k) => Wrap(spacing: 8, runSpacing: 8, children: [
        for (final x in kids)
          Tap(
            label: x.name,
            selected: x.id == k?.id,
            onTap: () => _selectKid(x.id),
            child: Container(
              height: 44,
              padding: const EdgeInsets.fromLTRB(4, 0, 14, 0),
              decoration: BoxDecoration(
                color: x.id == k?.id ? const Color(0xFFEEFAF8) : Colors.white,
                borderRadius: BorderRadius.circular(999),
                border: Border.all(color: x.id == k?.id ? C.teal : C.border, width: x.id == k?.id ? 2 : 1),
              ),
              child: Row(mainAxisSize: MainAxisSize.min, children: [
                Avatar(x.avatar, size: 36),
                const SizedBox(width: 8),
                Text(x.name, style: T.s(15, 20, w: FontWeight.w600, c: x.id == k?.id ? C.tealInk : C.ink)),
              ]),
            ),
          ),
      ]);

  // ───────────────────────── 실연동 ─────────────────────────

  List<Widget> _live(AppModel m, List<KidView> kids, KidView? k) {
    if (k == null) {
      return const [
        NoticeCard(title: '아이를 먼저 등록해 주세요', body: '내 가족에서 아이를 등록하면 아이마다 다니는 곳의 급식을 연결할 수 있어요.'),
      ];
    }
    final parent = m.session.isParent;
    final saved = parent ? _savedJob : null;
    return [
      _kidChips(kids, k),
      const SizedBox(height: 12),
      if (saved != null) ...[
        NoticeCard(
          title: '마치지 않은 급식 등록이 있어요',
          body: '확인을 마쳐야 급식이 저장돼요.',
          action: '이어서 확인',
          onAction: () => _openJob(saved),
          tone: ChipKind.warn,
        ),
        const SizedBox(height: 12),
      ],
      _sourceCard(parent, k),
      const SizedBox(height: 12),
      if (_err != null) ...[
        NoticeCard(title: _err!.userMessage, tone: ChipKind.warn, action: '다시 불러오기', onAction: _load),
        const SizedBox(height: 12),
      ],
      if (_sourceId != null) ...[
        _liveDayCard(k),
        const SizedBox(height: 12),
        _calendar(dayTap: (d) => _meals.containsKey(ymd(d)), short: _shortOf, demo: false),
        const SizedBox(height: 8),
        Center(child: Text('부모가 확인한 급식만 보여요', style: T.c12m)),
        const SizedBox(height: 6),
        const Center(child: SourceBadge(SourceKind.live)),
      ],
    ];
  }

  Widget _sourceCard(bool parent, KidView k) {
    final src = _source;
    if (_loading && _sourceId == null && _err == null) {
      return const CardBox(child: Center(child: CircularProgressIndicator(color: C.ink)));
    }
    if (!parent) {
      return _sourceId == null
          ? NoticeCard(title: '${k.name}의 급식이 아직 연결되지 않았어요', body: '부모가 급식 출처를 정하고 확인하면 여기에 보여요. 급식 정보가 없어도 저녁 추천은 계속돼요.')
          : const SizedBox.shrink();
    }
    if (src == null) {
      return NoticeCard(
        title: '${k.name}의 급식을 연결해 주세요',
        body: '아이마다 다니는 곳을 따로 정해요. 초등학교는 NEIS에서, 유치원·어린이집은 식단표 사진으로 가져와요. 급식 정보가 없어도 저녁 추천은 "급식 정보 없음"으로 계속돼요.',
        action: '급식 출처 정하기',
        onAction: _openSource,
      );
    }
    return CardBox(
      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        Row(children: [
          Expanded(
            child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
              Text('${k.name}의 급식', style: T.c12m),
              Text(src.institutionName, style: T.t18),
              Text('${src.kindName} · ${src.isNeis ? 'NEIS 조회와 식단표 사진' : '식단표 사진'}', style: T.c13m),
            ]),
          ),
          Tap(label: '${k.name} 급식 출처 바꾸기', onTap: _openSource, child: Text('바꾸기', style: T.s(14, 20, w: FontWeight.w600, c: C.tealInk))),
        ]),
        const SizedBox(height: 14),
        if (src.isNeis) ...[
          Btn('NEIS에서 $_month월 급식 가져오기', height: 50, fontSize: 16, radius: 14, busy: _starting, onTap: _importNeis),
          const SizedBox(height: 8),
        ],
        ..._photoButton(src, '식단표 사진으로 등록'),
        const SizedBox(height: 8),
        Text('가져온 급식은 저장 전에 부모가 확인해요.', style: T.c12m),
      ]),
    );
  }

  /// 시연: 급식 등록 흐름 체험(팀 Mock). 달력은 예시 급식 그대로 두고, 등록·칸 확인 과정만 보여 준다.
  Widget _demoImportCard() {
    final src = _source;
    if (src == null) return const SizedBox.shrink();
    return CardBox(
      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        Row(children: [
          Expanded(
            child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
              Text('급식 등록 체험', style: T.c12m),
              Text(src.institutionName, style: T.t18),
              Text('${src.kindName} · ${src.isNeis ? 'NEIS 조회와 식단표 사진' : '식단표 사진'}', style: T.c13m),
            ]),
          ),
          Tap(label: '급식 출처 바꾸기', onTap: _openSource, child: Text('바꾸기', style: T.s(14, 20, w: FontWeight.w600, c: C.tealInk))),
        ]),
        const SizedBox(height: 14),
        if (src.isNeis) ...[
          Btn('NEIS에서 $_month월 급식 가져오기', height: 50, fontSize: 16, radius: 14, busy: _starting, onTap: _importNeis),
          const SizedBox(height: 8),
        ],
        ..._photoButton(src, '예시 식단표 사진으로 등록'),
        const SizedBox(height: 8),
        Text('가져온 급식은 저장 전에 부모가 확인해요. 시연 결과는 저장되지 않아요.', style: T.c12m),
        const SizedBox(height: 8),
        const SourceBadge(SourceKind.teamMock),
      ]),
    );
  }

  /// 식단표 사진 버튼. 올린 사진의 등록이 끝나지 않았으면 그 사진으로 다시 등록하는 버튼과 '다른 사진' 선택을 보여 준다.
  List<Widget> _photoButton(MealSource src, String label) {
    final waiting = _photoImport.pending != null;
    return [
      Btn(waiting ? '올린 사진으로 다시 등록' : label,
          icon: waiting ? null : 'cam', sec: src.isNeis, height: 50, fontSize: 16, radius: 14, busy: _starting && !src.isNeis, onTap: _importPhoto),
      if (waiting && !_starting) ...[
        const SizedBox(height: 6),
        Row(children: [
          Expanded(child: Text('사진은 올라갔고 등록 요청만 다시 보내요.', style: T.c12m)),
          Tap(
            label: '다른 식단표 사진 고르기',
            onTap: _discardPendingPhoto,
            child: Text('다른 사진', style: T.s(13, 18, w: FontWeight.w600, c: C.tealInk)),
          ),
        ]),
      ],
    ];
  }

  String? _shortOf(DateTime d) {
    final list = _meals[ymd(d)];
    if (list == null) return null;
    final lunch = list.where((x) => x.meal == 'lunch').firstOrNull ?? list.first;
    if (lunch.confirmedEmpty) return '없음';
    return lunch.items.isEmpty ? '' : lunch.items.first.menu;
  }

  Widget _liveDayCard(KidView k) {
    final list = _meals[ymd(_sel)] ?? const <SchoolMealDay>[];
    final isToday = _sel == _m.today;
    return CardBox(
      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        _dayHead(isToday, _source?.institutionName ?? k.name),
        const SizedBox(height: 8),
        if (list.isEmpty)
          Padding(padding: const EdgeInsets.symmetric(vertical: 12), child: Text('확인된 급식이 없어요', style: T.c13m))
        else
          for (final day in list) ...[
            const SizedBox(height: 6),
            Text(day.mealName, style: T.s(14, 20, w: FontWeight.w700, c: C.tealInk)),
            if (day.confirmedEmpty)
              Padding(padding: const EdgeInsets.symmetric(vertical: 8), child: Text('급식이 없다고 확인했어요', style: T.c13m))
            else
              for (var i = 0; i < day.items.length; i++)
                Container(
                  padding: const EdgeInsets.symmetric(vertical: 10),
                  decoration: BoxDecoration(border: i == 0 ? null : const Border(top: BorderSide(color: C.subtle))),
                  child: Row(children: [
                    Container(width: 6, height: 6, decoration: const BoxDecoration(color: C.dashed, shape: BoxShape.circle)),
                    const SizedBox(width: 10),
                    Expanded(child: Text(day.items[i].menu, style: T.s(17, 25.5))),
                    Text(
                      day.items[i].allergyNumbers == null ? '알레르기 번호 미확인' : '알레르기 ${day.items[i].allergyNumbers!.join('·')}',
                      style: T.s(12, 18, c: C.mute),
                    ),
                  ]),
                ),
          ],
      ]),
    );
  }

  Future<void> _openSource() async {
    final m = _m;
    final kid = m.kids.where((x) => x.id == _kid).firstOrNull;
    if (kid == null) return;
    final changed = await Navigator.of(context).push<bool>(
        MaterialPageRoute(builder: (_) => AppScope(model: m, child: MealSourceScreen(childId: kid.id, childName: kid.name))));
    if (changed == true && mounted && kid.id == _kid) _refresh();
  }

  /// 서버가 만든 급식 등록 작업 ID를 가구별로 먼저 남긴다. 응답을 기다리는 사이 화면을 닫아도
  /// 다시 열면 '이어서 확인'으로 그 작업을 이어 간다(PR 269 리뷰). 화면(context)에 기대지 않는다.
  static Future<void> _rememberJob(AppModel m, String jobId) async {
    final hid = m.session.householdId;
    if (m.isDemo || hid == null) return;
    await m.session.prefs.setString(schoolMealJobKey(hid), jobId);
  }

  Future<void> _openJob(String jobId) async {
    final m = _m;
    await _rememberJob(m, jobId);
    if (!mounted) return;
    await Navigator.of(context).push<bool>(MaterialPageRoute(builder: (_) => AppScope(model: m, child: SchoolMealJobScreen(jobId: jobId))));
    if (mounted) _refresh();
  }

  Future<void> _importNeis() async {
    final kid = _kid;
    if (_starting || kid == null) return;
    final m = _m;
    final first = DateTime(_year, _month, 1), last = DateTime(_year, _month + 1, 0);
    setState(() => _starting = true);
    try {
      final id = await m.schoolMeals.importNeis(kid, ymd(first), ymd(last));
      await _rememberJob(m, id); // 화면이 닫혀도 작업 ID는 남긴다
      if (mounted) await _openJob(id);
    } on ApiException catch (e) {
      if (e.code == 'NEIS_MEAL_SOURCE_REQUIRED') {
        showToast('급식 조회에 쓸 초등학교를 먼저 정해 주세요');
        if (mounted) await _openSource();
      } else {
        showToast(e.userMessage);
      }
    }
    if (mounted) setState(() => _starting = false);
  }

  /// 업로드는 됐지만 등록(imports)이 끝나지 않은 사진이 있으면, 다시 누를 때 업로드 없이 등록만 다시 보낸다(PR 269 리뷰).
  Future<void> _importPhoto() async {
    final src = _source;
    final kid = _kid;
    if (_starting || src == null || kid == null) return;
    final m = _m;
    final imp = _photoImport;
    if (imp.pending != null) setState(() => _starting = true);
    try {
      final id = await imp.run(
        src.institutionName,
        upload: () async {
          // 시연은 사진을 고르지 않고 예시 식단표로 진행한다
          final file = m.isDemo ? null : await pickPhoto(context, note: '식단표만 나오게 찍어 주세요. 확인한 뒤 사진은 지워요.');
          if ((!m.isDemo && file == null) || !mounted) return null;
          setState(() => _starting = true);
          try {
            return await m.schoolMeals.jobs.uploadImage('meal_schedule', file, 'schedule:new:${m.isDemo ? 'demo' : _hid}:${file?.path}');
          } on ApiException catch (e) {
            showToast(photoRejectMessage(e)); // 흐림·얼굴·크기 등 업로드 거절(#209)
            return null;
          }
        },
        register: (institution, imageId) => m.schoolMeals.importPhoto(kid, institution, imageId),
        // 작업 ID를 먼저 남긴 뒤 대기 사진을 정리한다(화면이 닫혀 있어도)
        onAccepted: (id) => _rememberJob(m, id),
      );
      if (id != null && mounted) await _openJob(id);
    } on ApiException catch (e) {
      showToast(switch (e.code) {
        'MEAL_SOURCE_MISMATCH' => '급식 출처가 바뀌었어요. 다시 확인해 주세요.',
        'IMAGE_NOT_FOUND' => '식단표 사진을 찾지 못했어요. 다시 올려 주세요.',
        _ when e.retryable => '등록 요청을 마치지 못했어요. 올린 사진으로 다시 등록해 주세요.',
        _ => e.userMessage,
      });
      if (e.code == 'MEAL_SOURCE_MISMATCH' && mounted) _load();
    }
    if (mounted) setState(() => _starting = false);
  }

  /// 등록을 기다리는 사진을 버리고 새 사진으로 시작한다
  void _discardPendingPhoto() => setState(_photoImport.clear);

  // ───────────────────────── 공통(시연·실연동) ─────────────────────────

  Widget _dayHead(bool isToday, String place) => Row(children: [
        Text('${_sel.month}월 ${_sel.day}일 ${_wd[_sel.weekday]}요일', style: T.s(17, 25.5, w: FontWeight.w700)),
        if (isToday) ...[
          const SizedBox(width: 8),
          Container(
            height: 24,
            padding: const EdgeInsets.symmetric(horizontal: 8),
            alignment: Alignment.center,
            decoration: BoxDecoration(color: C.tealBg, borderRadius: BorderRadius.circular(999)),
            child: Text('오늘', style: T.s(13, 16, w: FontWeight.w700, c: C.tealInk)),
          ),
        ],
        const Spacer(),
        Flexible(child: Text(place, maxLines: 1, overflow: TextOverflow.ellipsis, style: T.c13m)),
      ]);

  Widget _dayCard(KidView k) {
    final l = demoLunchOf(k.id, _sel);
    return CardBox(
      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        _dayHead(_sel == demoToday, k.place ?? ''),
        const SizedBox(height: 8),
        if (l == null)
          Padding(padding: const EdgeInsets.symmetric(vertical: 12), child: Text('급식이 없는 날이에요', style: T.c13m))
        else ...[
          for (var i = 0; i < l.items.length; i++)
            Container(
              padding: const EdgeInsets.symmetric(vertical: 10),
              decoration: BoxDecoration(border: i == 0 ? null : const Border(top: BorderSide(color: C.subtle))),
              child: Row(children: [
                Container(width: 6, height: 6, decoration: BoxDecoration(color: i == l.main ? C.teal : C.dashed, shape: BoxShape.circle)),
                const SizedBox(width: 10),
                Expanded(child: Text(l.items[i], style: T.s(17, 25.5, w: i == l.main ? FontWeight.w700 : FontWeight.w400))),
                if (i == l.main) Text('주반찬', style: T.s(13, 18, w: FontWeight.w600, c: C.tealInk)),
              ]),
            ),
          const SizedBox(height: 10),
          Text('${l.groups} · ${k.allergyText ?? ''} · 알레르기 번호 미확인', style: T.c12m),
        ],
      ]),
    );
  }

  /// 월 달력. 시연은 2026년 11~12월만, 실연동은 앞뒤 달로 자유롭게 옮긴다.
  Widget _calendar({required bool Function(DateTime) dayTap, required String? Function(DateTime) short, required bool demo}) {
    final first = DateTime(_year, _month, 1);
    final dim = DateTime(_year, _month + 1, 0).day;
    final lead = first.weekday % 7; // 일요일 시작
    final today = _m.today;
    return CardBox(
      child: Column(children: [
        Row(mainAxisAlignment: MainAxisAlignment.center, children: [
          _nav('back', '지난달', demo && _month <= 11 ? null : () => _moveMonth(-1)),
          SizedBox(width: 130, child: Text('$_year년 $_month월', textAlign: TextAlign.center, style: T.s(17, 24, w: FontWeight.w700))),
          _nav('chev', '다음 달', demo && _month >= 12 ? null : () => _moveMonth(1)),
        ]),
        const SizedBox(height: 14),
        GridView.count(
          crossAxisCount: 7,
          shrinkWrap: true,
          physics: const NeverScrollableScrollPhysics(),
          mainAxisSpacing: 4,
          crossAxisSpacing: 4,
          childAspectRatio: .82,
          children: [
            for (final w in '일월화수목금토'.split('')) Center(child: Text(w, style: T.s(13, 18, w: FontWeight.w600, c: C.disabled))),
            for (var i = 0; i < lead; i++) const SizedBox.shrink(),
            for (var d = 1; d <= dim; d++) _cell(DateTime(_year, _month, d), today, dayTap, short),
          ],
        ),
      ]),
    );
  }

  Widget _cell(DateTime day, DateTime today, bool Function(DateTime) has, String? Function(DateTime) short) {
    final sel = day == _sel;
    final isToday = day == today;
    if (!has(day)) {
      return Tap(
        label: '${day.month}월 ${day.day}일 급식 없음',
        onTap: () => setState(() => _sel = day),
        child: Container(
          decoration: BoxDecoration(borderRadius: BorderRadius.circular(12), border: sel ? Border.all(color: C.dashed, width: 1.5) : null),
          child: Center(child: Text('${day.day}', style: T.s(15, 20, w: FontWeight.w500, c: C.dashed))),
        ),
      );
    }
    final s = short(day) ?? '';
    return Tap(
      label: '${day.month}월 ${day.day}일 $s',
      onTap: () => setState(() => _sel = day),
      child: Container(
        decoration: BoxDecoration(
          color: sel ? C.tealBg : null,
          borderRadius: BorderRadius.circular(12),
          border: sel || isToday ? Border.all(color: C.teal, width: 1.5) : null,
        ),
        child: Column(mainAxisAlignment: MainAxisAlignment.center, children: [
          Text('${day.day}', style: T.s(15, 20, w: FontWeight.w600, c: sel || isToday ? C.tealInk : C.ink)),
          Text(s, maxLines: 1, overflow: TextOverflow.ellipsis, style: T.s(11, 14, w: FontWeight.w500, c: sel ? C.tealInk : C.mute)),
        ]),
      ),
    );
  }

  Widget _nav(String ic, String label, VoidCallback? f) => Opacity(
        opacity: f == null ? .35 : 1,
        child: Tap(
          label: label,
          onTap: f,
          child: Container(width: 32, height: 32, decoration: const BoxDecoration(color: C.subtle, shape: BoxShape.circle), child: Center(child: Ic(ic, size: 16))),
        ),
      );
}
