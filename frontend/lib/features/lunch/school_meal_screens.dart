import 'package:flutter/material.dart';

import '../../app/app_model.dart';
import '../../core/api.dart';
import '../../core/theme.dart';
import '../../core/widgets.dart';
import '../../data/job_backend.dart';
import '../../data/models.dart';
import '../../data/school_meal_models.dart';
import '../dinner/photo_picker.dart';
import '../jobs/job_runner.dart';
import 'schedule_draft.dart';

const _wd = ['', '월', '화', '수', '목', '금', '토', '일'];

/// 진행 중인 급식 등록 작업 ID를 기억하는 키(앱을 닫았다 열어도 이어서 확인)
String schoolMealJobKey(String hid) => 'schoolMealJob:$hid';

String mdText(String ymdText) {
  final d = DateTime.tryParse(ymdText);
  return d == null ? ymdText : '${d.month}월 ${d.day}일 ${_wd[d.weekday]}요일';
}

InputDecoration _input(String hint) => InputDecoration(
      hintText: hint,
      hintStyle: T.s(15, 20, c: C.faint),
      counterText: '',
      filled: true,
      fillColor: Colors.white,
      contentPadding: const EdgeInsets.symmetric(horizontal: 16, vertical: 14),
      border: OutlineInputBorder(borderRadius: BorderRadius.circular(14), borderSide: const BorderSide(color: C.border)),
      enabledBorder: OutlineInputBorder(borderRadius: BorderRadius.circular(14), borderSide: const BorderSide(color: C.border)),
    );

Widget _chip(String label, bool on, VoidCallback onTap) => Tap(
      label: label,
      selected: on,
      onTap: onTap,
      child: Container(
        height: 40,
        padding: const EdgeInsets.symmetric(horizontal: 14),
        alignment: Alignment.center,
        decoration: BoxDecoration(
          color: on ? C.tealBg : Colors.white,
          borderRadius: BorderRadius.circular(999),
          border: Border.all(color: on ? C.teal : C.border, width: on ? 2 : 1),
        ),
        child: Text(label, style: T.s(15, 20, w: FontWeight.w600, c: on ? C.tealInk : C.ink)),
      ),
    );

// ───────────────────────── 급식 출처 설정(부모) ─────────────────────────

/// 아이 한 명의 급식 출처: 초등학교는 NEIS 학교 검색으로, 유치원·어린이집은 기관 이름으로 정한다(부모만).
/// 형제가 다른 기관에 다닐 수 있어 출처는 아이마다 따로 정한다. 저장하면 true로 닫힌다.
class MealSourceScreen extends StatefulWidget {
  const MealSourceScreen({super.key, required this.childId, required this.childName});
  final String childId;
  final String childName;
  @override
  State<MealSourceScreen> createState() => _MealSourceScreenState();
}

class _MealSourceScreenState extends State<MealSourceScreen> {
  MealSourceState? _st;
  ApiException? _loadErr;
  String _kind = 'elementary_school';
  final _q = TextEditingController();
  final _name = TextEditingController();
  List<SchoolSummary> _results = const [];
  int? _next;
  bool _searched = false;
  bool _searching = false;
  bool _saving = false;
  String? _err;

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    if (_st == null && _loadErr == null) _load();
  }

  @override
  void dispose() {
    _q.dispose();
    _name.dispose();
    super.dispose();
  }

  AppModel get _m => AppScope.read(context);

  Future<void> _load() async {
    try {
      final st = await _m.schoolMeals.source(widget.childId);
      if (!mounted) return;
      setState(() {
        _st = st;
        _loadErr = null;
        final s = st.source;
        if (s != null) {
          _kind = s.kind;
          if (s.kind != 'elementary_school') _name.text = s.institutionName;
        }
      });
    } on ApiException catch (e) {
      if (mounted) setState(() => _loadErr = e);
    }
  }

  Future<void> _search({bool more = false}) async {
    final q = _q.text.trim();
    if (q.length < 2) {
      setState(() => _err = '학교 이름을 두 글자 이상 입력해 주세요.');
      return;
    }
    FocusManager.instance.primaryFocus?.unfocus();
    setState(() {
      _searching = true;
      _err = null;
    });
    try {
      final (items, next) = await _m.schoolMeals.searchSchools(q, page: more ? (_next ?? 1) : 1);
      if (!mounted) return;
      setState(() {
        _results = more ? [..._results, ...items] : items;
        _next = next;
        _searched = true;
      });
    } on ApiException catch (e) {
      if (mounted) setState(() => _err = e.code == 'SCHOOL_DIRECTORY_UNAVAILABLE' ? '학교 검색을 잠시 후 다시 시도해 주세요.' : e.userMessage);
    }
    if (mounted) setState(() => _searching = false);
  }

  Future<void> _save({SchoolSummary? school}) async {
    final st = _st;
    if (st == null || _saving) return;
    if (school == null && _name.text.trim().isEmpty) {
      setState(() => _err = '기관 이름을 적어 주세요.');
      return;
    }
    FocusManager.instance.primaryFocus?.unfocus();
    setState(() {
      _saving = true;
      _err = null;
    });
    try {
      final saved = await _m.schoolMeals.putSource(widget.childId,
          expectedVersion: st.version, kind: _kind, schoolId: school?.schoolId, institutionName: school == null ? _name.text : null);
      if (!mounted) return;
      showToast('${widget.childName} 급식을 ${saved.source?.institutionName ?? ''}(으)로 정했어요');
      Navigator.of(context).pop(true);
      return;
    } on ApiException catch (e) {
      if (!mounted) return;
      if (e.code == 'VERSION_CONFLICT') {
        showToast(e.userMessage);
        await _load();
      } else {
        setState(() => _err = switch (e.code) {
              'SCHOOL_NOT_FOUND' => '이 학교를 찾을 수 없어요. 다시 검색해 주세요.',
              'CHILD_NOT_FOUND' => '가족 정보에서 아이를 찾을 수 없어요. 내 가족에서 다시 확인해 주세요.',
              'SCHOOL_DIRECTORY_UNAVAILABLE' => '학교 정보를 잠시 후 다시 확인해 주세요.',
              _ => e.userMessage,
            });
      }
    }
    if (mounted) setState(() => _saving = false);
  }

  @override
  Widget build(BuildContext context) {
    final st = _st;
    final cur = st?.source;
    const kinds = ['elementary_school', 'kindergarten', 'daycare'];
    return Scaffold(
      backgroundColor: C.bg,
      body: SafeArea(
        child: Column(children: [
          const SubTop('급식 출처'),
          Expanded(
            child: _loadErr != null
                ? Padding(
                    padding: const EdgeInsets.all(20),
                    child: NoticeCard(title: _loadErr!.userMessage, tone: ChipKind.warn, action: '다시 불러오기', onAction: () {
                      setState(() => _loadErr = null);
                      _load();
                    }))
                : st == null
                    ? const Center(child: CircularProgressIndicator(color: C.ink))
                    : ListView(padding: const EdgeInsets.fromLTRB(20, 8, 20, 24), children: [
                        CardBox(
                          child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                            Text('${widget.childName}의 급식', style: T.c12m),
                            const SizedBox(height: 4),
                            Text(cur == null ? '아직 정하지 않았어요' : cur.institutionName, style: T.t18),
                            if (cur != null) Text('${cur.kindName} · ${cur.isNeis ? 'NEIS 조회와 식단표 사진' : '식단표 사진'}', style: T.c13m),
                          ]),
                        ),
                        const SizedBox(height: 12),
                        const NoticeCard(
                          title: '어떤 경로든 부모가 확인한 급식만 저장해요',
                          body: '아이마다 다니는 곳을 따로 정해요. 초등학교는 NEIS에서 가져오고, 유치원·어린이집은 식단표 사진으로 등록해요. 급식 정보가 없어도 저녁 추천은 계속돼요.',
                        ),
                        const SizedBox(height: 16),
                        Seg(
                          items: [for (final k in kinds) mealSourceKinds[k]!],
                          index: kinds.indexOf(_kind),
                          onChanged: (i) => setState(() {
                            _kind = kinds[i];
                            _err = null;
                          }),
                        ),
                        const SizedBox(height: 16),
                        if (_kind == 'elementary_school') ..._schoolSearch(cur) else ..._institution(),
                        if (_err != null) ...[
                          const SizedBox(height: 12),
                          Text(_err!, style: T.s(14, 20, c: C.redDeep)),
                        ],
                      ]),
          ),
        ]),
      ),
    );
  }

  List<Widget> _schoolSearch(MealSource? cur) => [
        Row(children: [
          Expanded(
            child: TextField(
              controller: _q,
              maxLength: 100,
              textInputAction: TextInputAction.search,
              onSubmitted: (_) => _search(),
              decoration: _input('학교 이름 (예: 서울초)'),
            ),
          ),
          const SizedBox(width: 8),
          SizedBox(width: 88, child: Btn('검색', height: 50, fontSize: 15, radius: 14, busy: _searching && _results.isEmpty, onTap: _search)),
        ]),
        const SizedBox(height: 12),
        if (_searched && _results.isEmpty) Text('찾는 학교가 없어요. 이름을 다르게 적어 보세요.', style: T.c13m),
        if (_results.isNotEmpty)
          CardBox(
            padding: const EdgeInsets.fromLTRB(16, 4, 16, 4),
            child: Column(children: [
              for (var i = 0; i < _results.length; i++)
                Tap(
                  label: '${_results[i].name} ${_results[i].region} 선택',
                  onTap: _saving ? null : () => _save(school: _results[i]),
                  child: Container(
                    padding: const EdgeInsets.symmetric(vertical: 14),
                    decoration: BoxDecoration(border: i == 0 ? null : const Border(top: BorderSide(color: C.line))),
                    child: Row(children: [
                      Expanded(
                        child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                          Text(_results[i].name, style: T.t16),
                          Text(_results[i].region, style: T.c12m),
                        ]),
                      ),
                      if (cur?.sourceId == _results[i].schoolId)
                        const Pill('지금 연결됨', kind: ChipKind.good, height: 26, fontSize: 12)
                      else
                        Text('선택', style: T.s(14, 20, w: FontWeight.w600, c: C.tealInk)),
                    ]),
                  ),
                ),
            ]),
          ),
        if (_next != null) ...[
          const SizedBox(height: 8),
          Btn('학교 더 보기', sec: true, height: 46, fontSize: 15, radius: 14, busy: _searching, onTap: () => _search(more: true)),
        ],
      ];

  List<Widget> _institution() => [
        TextField(controller: _name, maxLength: 100, decoration: _input('${mealSourceKinds[_kind]} 이름 (예: 우리 유치원)')),
        const SizedBox(height: 8),
        Text('기관 이름만 저장해요. 아이 이름은 적지 않아요.', style: T.c12m),
        const SizedBox(height: 16),
        Btn('이 이름으로 저장하기', busy: _saving, onTap: () => _save()),
      ];
}

// ───────────────────────── 급식 등록 작업(그래프 C) ─────────────────────────

/// 급식 등록 작업을 따라가며 식단표 사진 재요청·칸 확인을 받는다. 끝나면 true로 닫힌다(목록 새로 고침).
class SchoolMealJobScreen extends StatefulWidget {
  const SchoolMealJobScreen({super.key, required this.jobId, this.closeWhenSaved = false});
  final String jobId;

  /// 저장에 성공하면 결과 화면('급식을 저장했어요') 없이 바로 닫는다(처음 설정의 아이 등록)
  final bool closeWhenSaved;
  @override
  State<SchoolMealJobScreen> createState() => _SchoolMealJobScreenState();
}

class _SchoolMealJobScreenState extends State<SchoolMealJobScreen> {
  JobRunner? _r;
  ScheduleDraft? _draft;
  int? _draftVersion; // 초안을 만든 작업 버전(새 질문이 오면 다시 만든다)
  bool _uploading = false;
  String? _photoErr;
  bool _closing = false;

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    if (_r == null) {
      _r = JobRunner(AppScope.read(context).schoolMeals.jobs, widget.jobId)..addListener(_onJob);
      _r!.refresh();
    }
  }

  void _onJob() {
    final s = _r?.snap;
    if (s != null && s.finished) {
      final m = AppScope.read(context);
      final hid = m.session.householdId;
      if (hid != null && m.session.prefs.getString(schoolMealJobKey(hid)) == widget.jobId) {
        m.session.prefs.remove(schoolMealJobKey(hid));
      }
    }
    if (mounted) setState(() {});
  }

  @override
  void dispose() {
    _r?.removeListener(_onJob);
    _r?.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final s = _r?.snap;
    final done = s != null && s.finished;
    return Scaffold(
      backgroundColor: C.bg,
      body: SafeArea(
        child: Column(children: [
          SubTop('급식 등록', onBack: () => Navigator.of(context).pop(done)),
          Expanded(child: _body(s)),
        ]),
      ),
    );
  }

  Widget _body(JobSnapshot? s) {
    final r = _r!;
    if (s == null) {
      return Center(
        child: r.error == null
            ? const CircularProgressIndicator(color: C.ink)
            : Padding(padding: const EdgeInsets.all(20), child: NoticeCard(title: r.error!.userMessage, tone: ChipKind.warn, action: '다시 불러오기', onAction: r.refresh)),
      );
    }
    if (s.inProgress) {
      return const Padding(
        padding: EdgeInsets.all(20),
        child: LoadingPanel(title: '급식을 불러오고 있어요', note: '식단표는 표 칸과 날짜를 읽고, 확인할 칸만 보여 드려요.'),
      );
    }
    if (s.finished) {
      final (title, body) = schoolMealResultText(s);
      final ok = s.status == 'completed' && s.result?['status'] == 'approved';
      if (ok && widget.closeWhenSaved) {
        if (!_closing) {
          _closing = true;
          WidgetsBinding.instance.addPostFrameCallback((_) {
            if (mounted) Navigator.of(context).pop(true);
          });
        }
        return const Center(child: CircularProgressIndicator(color: C.ink));
      }
      return ListView(padding: const EdgeInsets.all(20), children: [
        NoticeCard(title: title, body: body, tone: ok ? ChipKind.good : ChipKind.warn),
        const SizedBox(height: 16),
        Btn('급식 화면으로', onTap: () => Navigator.of(context).pop(true)),
      ]);
    }
    return switch (s.pendingType) {
      'submit_schedule_image' => _photoAsk(s),
      'confirm_schedule_cells' => _confirm(s),
      _ => Padding(padding: const EdgeInsets.all(20), child: Text('확인 종류: ${s.pendingType}', style: T.c13m)),
    };
  }

  // ── 식단표 사진 다시 찍기 ──
  Widget _photoAsk(JobSnapshot s) {
    final issues = [for (final i in (s.pending?['issues'] as List? ?? const [])) '$i'];
    return ListView(padding: const EdgeInsets.all(20), children: [
      CardBox(
        child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Text('식단표를 다시 찍어 주세요', style: T.t18),
          const SizedBox(height: 4),
          Text(issues.isEmpty ? '식단표 전체가 한 장에 반듯하게 보이게 찍어 주세요.' : scheduleIssueText(issues), style: T.c13m),
          const SizedBox(height: 4),
          Text('세 번까지 읽어 보고, 그래도 어려우면 저장하지 않아요.', style: T.c12m),
          if (_photoErr != null) ...[
            const SizedBox(height: 10),
            Text(_photoErr!, style: T.s(14, 20, c: C.redDeep)),
          ],
          const SizedBox(height: 16),
          Btn('식단표 사진 올리기', icon: 'cam', busy: _uploading, onTap: () => _uploadRetake(s.version)),
        ]),
      ),
    ]);
  }

  Future<void> _uploadRetake(int version) async {
    final m = AppScope.read(context);
    final file = await pickPhoto(context, note: '식단표만 나오게 찍어 주세요. 사진은 확인 뒤 지워요.');
    if (file == null || !mounted) return;
    setState(() {
      _uploading = true;
      _photoErr = null;
    });
    try {
      final id = await m.schoolMeals.jobs.uploadImage('meal_schedule', file, 'schedule:${widget.jobId}:$version:${file.path}');
      final sent = await _r!.respond('submit_schedule_image', {'image_id': id}, onlyVersion: version);
      if (!sent && _r!.error == null) showToast('그사이 단계가 바뀌어 이 사진은 보내지 않았어요');
    } on ApiException catch (e) {
      if (mounted) setState(() => _photoErr = photoRejectMessage(e));
    }
    if (mounted) setState(() => _uploading = false);
  }

  // ── 칸 확인 ──
  Widget _confirm(JobSnapshot s) {
    if (_draft == null || _draftVersion != s.version) {
      _draft = ScheduleDraft.fromPending(s.pending ?? const {});
      _draftVersion = s.version;
    }
    final d = _draft!;
    final r = _r!;
    final open = d.openCount;
    return Column(children: [
      Expanded(
        child: ListView(padding: const EdgeInsets.fromLTRB(20, 8, 20, 24), children: [
          CardBox(
            child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
              Text('급식을 확인해 주세요', style: T.t18),
              const SizedBox(height: 4),
              Text(
                  d.isPhoto
                      ? '식단표 사진에서 읽은 내용이에요. 틀린 칸은 고치고, 읽지 못한 칸은 채워 주세요.'
                      : 'NEIS에서 가져온 급식이에요(${mdText(d.start ?? '')} ~ ${mdText(d.end ?? '')}). 확인한 급식만 저장해요.',
                  style: T.c13m),
              const SizedBox(height: 10),
              open == 0 ? const Pill('모두 확인했어요', kind: ChipKind.good) : Pill('확인할 것 $open개', kind: ChipKind.warn),
            ]),
          ),
          if (d.isPhoto && !d.standardNumbers) ...[
            const SizedBox(height: 12),
            const NoticeCard(title: '알레르기 번호는 미확인으로 저장해요', body: '이 식단표의 번호가 표준 알레르기 번호(1~19)인지 확인되지 않았어요. 미확인은 "없음"이 아니에요.'),
          ],
          if (d.imageIssues.isNotEmpty) ...[
            const SizedBox(height: 12),
            NoticeCard(title: '사진에서 읽기 어려운 부분이 있었어요', body: d.imageIssues.map(scheduleImageIssueText).toSet().join(' · ')),
          ],
          if (d.needsPeriod) ...[
            const SizedBox(height: 12),
            _periodCard(d),
          ],
          for (final rg in d.ranges) ...[
            const SizedBox(height: 12),
            CardBox(
              child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                Text('식단표 일부가 잘렸어요', style: T.t16),
                const SizedBox(height: 4),
                Text('잘린 부분${rg.region == null ? '' : '(${rg.region})'}의 급식은 원본 식단표를 보고 "칸 추가"로 넣은 뒤 확인을 눌러 주세요.', style: T.c13m),
                const SizedBox(height: 10),
                OptBtn(rg.resolved ? '잘린 부분을 확인했어요 ✓' : '잘린 부분을 확인했어요', selected: rg.resolved, onTap: () => setState(() => rg.resolved = !rg.resolved)),
              ]),
            ),
          ],
          const SizedBox(height: 12),
          for (final c in d.cells) ...[_cellCard(d, c), const SizedBox(height: 8)],
          const SizedBox(height: 4),
          Btn('칸 추가', icon: 'plus', sec: true, height: 46, fontSize: 15, radius: 14, onTap: () => _addCell(d)),
          if (r.error != null) ...[
            const SizedBox(height: 12),
            NoticeCard(
                title: r.error!.isTimeoutOrNetwork ? '응답을 받지 못했어요' : r.error!.userMessage,
                body: r.error!.isTimeoutOrNetwork ? '아래 버튼을 다시 누르면 같은 요청으로 보내요(중복 저장되지 않아요).' : null,
                tone: ChipKind.warn),
          ],
        ]),
      ),
      Container(
        color: C.bg,
        padding: EdgeInsets.fromLTRB(20, 12, 20, 12 + MediaQuery.paddingOf(context).bottom),
        child: Btn(
          d.ready ? '확인한 급식 ${d.cells.length}끼 저장하기' : '확인할 것이 $open개 남았어요',
          busy: r.sending,
          onTap: d.ready ? () => r.respond('confirm_schedule_cells', d.toAnswer(), onlyVersion: s.version) : null,
        ),
      ),
    ]);
  }

  Widget _periodCard(ScheduleDraft d) {
    final now = AppScope.read(context).today;
    final y = d.year ?? now.year, mo = d.month ?? now.month;
    final set = d.year != null && d.month != null;
    return CardBox(
      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        Text('식단표가 몇 년 몇 월인가요?', style: T.t16),
        const SizedBox(height: 4),
        Text('사진에서 연·월을 읽지 못했어요. 맞는 달을 골라 주세요.', style: T.c13m),
        const SizedBox(height: 10),
        Row(children: [
          IconTap(icon: 'back', label: '이전 달', size: 40, iconSize: 18, onTap: () => setState(() => _setPeriod(d, y, mo - 1))),
          Expanded(child: Text('$y년 $mo월', textAlign: TextAlign.center, style: T.s(17, 24, w: FontWeight.w700))),
          IconTap(icon: 'chev', label: '다음 달', size: 40, iconSize: 18, onTap: () => setState(() => _setPeriod(d, y, mo + 1))),
        ]),
        const SizedBox(height: 8),
        OptBtn(set ? '$y년 $mo월이 맞아요 ✓' : '$y년 $mo월이 맞아요', selected: set, onTap: () => setState(() => _setPeriod(d, y, mo))),
      ]),
    );
  }

  void _setPeriod(ScheduleDraft d, int y, int mo) {
    final t = DateTime(y, mo);
    d.year = t.year;
    d.month = t.month;
  }

  Widget _cellCard(ScheduleDraft d, CellDraft c) {
    final missing = d.isDuplicate(c)
        ? '같은 날짜·끼니가 두 번 있어요. 한 칸만 남겨 주세요'
        : d.outOfRange(c)
            ? '가져온 기간 밖의 날짜예요'
            : c.missing ?? (c.reviewed ? null : '이 칸이 맞는지 확인해 주세요');
    final title = '${c.date == null ? '날짜 미확인' : mdText(c.date!)} · ${c.meal == null ? (c.mealLabel ?? '끼니 미확인') : mealNames[c.meal]}';
    return CardBox(
      padding: const EdgeInsets.fromLTRB(16, 14, 16, 14),
      border: missing == null ? null : Border.all(color: const Color(0xFFF3C4C4)),
      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        Row(children: [
          Expanded(child: Text(title, style: T.t16)),
          if (missing == null) const Pill('확인', kind: ChipKind.good, height: 26, fontSize: 12) else const Pill('확인 필요', kind: ChipKind.warn, height: 26, fontSize: 12),
        ]),
        const SizedBox(height: 6),
        if (c.empty)
          Text('급식 없음으로 확인', style: T.c13m)
        else if (!c.hasMenus)
          Text('메뉴를 읽지 못했어요', style: T.c13m)
        else
          for (final mn in c.menus!)
            if (mn.name.trim().isNotEmpty)
              Padding(
                padding: const EdgeInsets.only(top: 2),
                child: Text.rich(TextSpan(children: [
                  TextSpan(text: mn.name, style: T.c13),
                  TextSpan(
                      text: mn.numbersToSend == null ? '  알레르기 번호 미확인' : '  알레르기 ${mn.numbersToSend!.join('·')}',
                      style: T.s(12, 18, c: C.mute)),
                ])),
              ),
        if (missing != null) ...[
          const SizedBox(height: 6),
          Text(missing, style: T.s(13, 18, w: FontWeight.w600, c: C.redDeep)),
        ],
        const SizedBox(height: 10),
        Row(children: [
          if (!c.reviewed && c.complete) ...[
            Expanded(child: OptBtn('맞아요', onTap: () => setState(() => c.reviewed = true))),
            const SizedBox(width: 8),
          ],
          Expanded(child: OptBtn('고치기', onTap: () => _edit(d, c))),
        ]),
      ]),
    );
  }

  void _addCell(ScheduleDraft d) {
    final c = CellDraft(meal: 'lunch', menus: [], reviewed: true);
    _edit(d, c, isNew: true);
  }

  Future<void> _edit(ScheduleDraft d, CellDraft c, {bool isNew = false}) async {
    final now = AppScope.read(context).today;
    final base = DateTime.tryParse(c.date ?? '') ??
        DateTime.tryParse(d.start ?? '') ??
        DateTime(d.year ?? now.year, d.month ?? now.month);
    var vy = base.year, vm = base.month;
    String? date = c.date;
    String? meal = c.meal;
    var empty = c.empty;
    void move(int by) {
      final t = DateTime(vy, vm + by);
      vy = t.year;
      vm = t.month;
    }

    final text = TextEditingController(text: [for (final m in c.menus ?? const <MenuDraft>[]) m.name].join('\n'));
    final result = await showAppSheet<String>(context, builder: (ctx) {
      return StatefulBuilder(builder: (ctx, set) {
        final first = DateTime(vy, vm);
        final dim = DateTime(vy, vm + 1, 0).day;
        String ymdOf(int day) => ymd(DateTime(vy, vm, day));
        return SingleChildScrollView(
          child: Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.stretch, children: [
            Text(isNew ? '칸 추가' : '칸 고치기', style: T.t22),
            const SizedBox(height: 16),
            Text('날짜', style: T.c12m),
            Row(children: [
              IconTap(icon: 'back', label: '이전 달', size: 36, iconSize: 16, onTap: () => set(() => move(-1))),
              Expanded(child: Text('${first.year}년 ${first.month}월', textAlign: TextAlign.center, style: T.s(16, 22, w: FontWeight.w700))),
              IconTap(icon: 'chev', label: '다음 달', size: 36, iconSize: 16, onTap: () => set(() => move(1))),
            ]),
            const SizedBox(height: 6),
            Wrap(spacing: 6, runSpacing: 6, children: [
              for (var day = 1; day <= dim; day++)
                Tap(
                  label: '$vm월 $day일',
                  selected: date == ymdOf(day),
                  onTap: () => set(() => date = ymdOf(day)),
                  child: Container(
                    width: 38,
                    height: 38,
                    alignment: Alignment.center,
                    decoration: BoxDecoration(
                      color: date == ymdOf(day) ? C.tealBg : C.subtle,
                      borderRadius: BorderRadius.circular(10),
                      border: date == ymdOf(day) ? Border.all(color: C.teal, width: 2) : null,
                    ),
                    child: Text('$day', style: T.s(14, 18, w: FontWeight.w600, c: date == ymdOf(day) ? C.tealInk : C.ink)),
                  ),
                ),
            ]),
            const SizedBox(height: 16),
            Text('끼니${c.mealLabel == null ? '' : ' (식단표: ${c.mealLabel})'}', style: T.c12m),
            const SizedBox(height: 6),
            Wrap(spacing: 8, runSpacing: 8, children: [
              for (final e in mealNames.entries) _chip(e.value, meal == e.key, () => set(() => meal = e.key)),
            ]),
            const SizedBox(height: 16),
            Row(children: [
              Expanded(child: Text('메뉴 (한 줄에 하나씩)', style: T.c12m)),
              _chip('급식 없음', empty, () => set(() => empty = !empty)),
            ]),
            const SizedBox(height: 6),
            if (!empty)
              TextField(controller: text, minLines: 3, maxLines: 8, decoration: _input('예: 흰쌀밥\n소고기미역국')),
            const SizedBox(height: 6),
            Text('고치거나 새로 적은 메뉴의 알레르기 번호는 미확인으로 저장해요.', style: T.c12m),
            const SizedBox(height: 16),
            Btn('이대로 두기', onTap: () => Navigator.pop(ctx, 'save')),
            if (isNew || c.cellId == null) ...[
              const SizedBox(height: 8),
              Btn(isNew ? '취소' : '이 칸 지우기', sec: true, height: 48, fontSize: 15, onTap: () => Navigator.pop(ctx, isNew ? null : 'remove')),
            ],
          ]),
        );
      });
    });
    if (!mounted) return;
    if (result == 'remove') {
      setState(() => d.cells.remove(c));
    } else if (result == 'save') {
      setState(() {
        c.date = date;
        c.meal = meal;
        c.empty = empty;
        if (!empty) {
          final old = {for (final m in c.menus ?? const <MenuDraft>[]) m.original.trim(): m};
          c.menus = [
            for (final line in text.text.split('\n'))
              if (line.trim().isNotEmpty)
                // 원래 이름 그대로면 그 메뉴(알레르기 번호 유지), 아니면 새 메뉴(번호 미확인)
                old.containsKey(line.trim()) ? (old[line.trim()]!..name = line.trim()) : MenuDraft(line.trim(), null),
          ];
        }
        c.reviewed = true;
        if (isNew) d.cells.add(c);
      });
    }
    text.dispose();
  }
}
