import 'dart:async';

import 'package:flutter/material.dart';

import '../../app/app_model.dart';
import '../../core/api.dart';
import '../../core/art.dart';
import '../../core/theme.dart';
import '../../core/widgets.dart';
import '../../data/meal_record_models.dart';
import '../../data/models.dart';
import '../jobs/job_runner.dart';

class MonthlyReportsScreen extends StatefulWidget {
  const MonthlyReportsScreen({super.key, required this.model});

  final AppModel model;

  @override
  State<MonthlyReportsScreen> createState() => _MonthlyReportsScreenState();
}

class _MonthlyReportsScreenState extends State<MonthlyReportsScreen> {
  AppModel get _model => widget.model;
  late DateTime _month = _latestMonth;
  DateTime get _latestMonth =>
      DateTime(_model.today.year, _model.today.month - 1);
  String get _hid => _model.session.householdId!;
  String? _childId;
  List<Json> _reports = [];
  String? _cursor;
  Json? _detail;
  JobRunner? _runner;
  bool _starting = false;
  bool _loadingList = false;
  // 조회 중에 들어온 첫 페이지 재조회 요청(예: 리포트 완료). 지금 조회가 끝나면 한 번 더 읽는다.
  bool _reloadList = false;
  bool _loadingDetail = false;
  String? _error;
  String? _listError;

  @override
  void initState() {
    super.initState();
    if (_model.session.isParent) unawaited(_loadList());
  }

  Future<void> _loadList({bool more = false}) async {
    if (more && _cursor == null) return;
    if (_loadingList) {
      if (!more) _reloadList = true;
      return;
    }
    setState(() {
      _loadingList = true;
      _listError = null;
    });
    try {
      final page = await _model.session.api.monthlyReports(
        _hid,
        cursor: more ? _cursor : null,
      );
      if (!mounted) return;
      final items = (page['items'] as List).cast<Json>();
      setState(() {
        _reports = more ? [..._reports, ...items] : items;
        _cursor = page['next_cursor'] as String?;
      });
    } on ApiException catch (e) {
      if (mounted) setState(() => _listError = e.userMessage);
    } catch (_) {
      if (mounted) setState(() => _listError = '리포트 목록을 읽지 못했어요.');
    } finally {
      if (mounted) setState(() => _loadingList = false);
    }
    if (_reloadList && mounted) {
      _reloadList = false;
      await _loadList();
    }
  }

  Future<void> _start(String childId) async {
    if (_busy) return;
    setState(() {
      _starting = true;
      _detail = null;
      _error = null;
    });
    try {
      final id = await _model.session.api.startMonthlyReport(
        _hid,
        childId,
        ymd(_month).substring(0, 7),
      );
      if (!mounted) return;
      _detachRunner();
      final runner = JobRunner(_model.backend, id)..addListener(_jobChanged);
      _runner = runner;
      await runner.refresh();
    } on ApiException catch (e) {
      if (mounted) setState(() => _error = e.userMessage);
    } catch (_) {
      if (mounted) setState(() => _error = '리포트 작업을 읽지 못했어요.');
    } finally {
      if (mounted) setState(() => _starting = false);
    }
  }

  void _jobChanged() {
    final runner = _runner!;
    final snap = runner.snap;
    if (snap?.status == 'completed' && snap?.resultStatus == 'approved') {
      // JobRunner가 알림을 보내는 동안 폐기하지 않는다.
      scheduleMicrotask(() {
        if (!mounted || _runner != runner) return;
        _detachRunner();
        unawaited(_loadDetail(runner.jobId));
        unawaited(_loadList());
      });
      return;
    }
    setState(() {});
  }

  void _detachRunner() {
    _runner?.removeListener(_jobChanged);
    _runner?.dispose();
    _runner = null;
  }

  Future<void> _loadDetail(String id) async {
    if (_loadingDetail) return;
    setState(() {
      _loadingDetail = true;
      _detail = null;
      _error = null;
    });
    try {
      final detail = await _model.session.api.monthlyReport(_hid, id);
      if (mounted) setState(() => _detail = detail);
    } on ApiException catch (e) {
      if (mounted) setState(() => _error = e.userMessage);
    } catch (_) {
      if (mounted) setState(() => _error = '리포트 상세를 읽지 못했어요.');
    } finally {
      if (mounted) setState(() => _loadingDetail = false);
    }
  }

  bool get _busy =>
      _starting || _loadingDetail || (_runner?.snap?.inProgress ?? false);

  @override
  void dispose() {
    _detachRunner();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final kids = _model.kids;
    final child = kids.any((kid) => kid.id == _childId)
        ? _childId
        : kids.firstOrNull?.id;
    final runner = _runner;
    return Scaffold(
      body: SafeArea(
        child: Column(
          children: [
            const SubTop('월간 리포트 시연'),
            if (_model.session.isParent)
              Expanded(
                child: ListView(
                  padding: const EdgeInsets.fromLTRB(20, 12, 20, 24),
                  children: [
                    Text('가상 30일 데이터 · 기록된 끼니 기준', style: T.c13m),
                    if (child == null)
                      const NoticeCard(title: '아이를 먼저 등록해 주세요')
                    else ...[
                      const SizedBox(height: 12),
                      Text('리포트를 볼 아이', style: T.t16),
                      Wrap(
                        spacing: 8,
                        children: [
                          for (final kid in kids)
                            ChoiceChip(
                              label: Text(kid.name),
                              selected: kid.id == child,
                              onSelected: _busy
                                  ? null
                                  : (_) => setState(() => _childId = kid.id),
                            ),
                        ],
                      ),
                      Row(
                        children: [
                          IconTap(
                            icon: 'back',
                            label: '이전 달',
                            onTap:
                                _busy ||
                                    (_month.year == 1000 && _month.month == 1)
                                ? null
                                : () => setState(
                                    () => _month = DateTime(
                                      _month.year,
                                      _month.month - 1,
                                    ),
                                  ),
                          ),
                          Expanded(
                            child: Center(
                              child: Text(
                                '${_month.year}년 ${_month.month}월',
                                style: T.t16,
                              ),
                            ),
                          ),
                          IconTap(
                            icon: 'chev',
                            label: '다음 달',
                            onTap: _busy || !_month.isBefore(_latestMonth)
                                ? null
                                : () => setState(
                                    () => _month = DateTime(
                                      _month.year,
                                      _month.month + 1,
                                    ),
                                  ),
                          ),
                        ],
                      ),
                      Btn(
                        '리포트 생성',
                        busy: _starting,
                        onTap: _busy ? null : () => _start(child),
                      ),
                    ],
                    if (runner?.snap?.inProgress == true)
                      const NoticeCard(title: '리포트를 만드는 중이에요'),
                    if (runner?.error case final error?)
                      NoticeCard(
                        title: '리포트 진행 상태를 읽지 못했어요',
                        body: error.userMessage,
                        action: '다시 조회',
                        onAction: runner!.refresh,
                      ),
                    if (runner?.snap case final snap?)
                      if (!snap.inProgress &&
                          !(snap.status == 'completed' &&
                              snap.resultStatus == 'approved'))
                        NoticeCard(
                          title: '리포트를 만들지 못했어요',
                          // 서버는 기존 작업이 failed일 때만 새 작업을 만든다. 그 밖에는 같은 job_id를 돌려준다.
                          body: snap.status == 'failed'
                              ? '같은 아이와 달로 다시 생성할 수 있어요.'
                              : null,
                        ),
                    if (_loadingDetail)
                      const Center(child: CircularProgressIndicator()),
                    if (_error case final error?)
                      NoticeCard(title: error, tone: ChipKind.warn),
                    if (_detail case final detail?) ...[
                      const SizedBox(height: 16),
                      _ReportDetail(detail),
                    ],
                    const SizedBox(height: 24),
                    Text('완료된 리포트', style: T.t22),
                    if (_listError case final error?)
                      NoticeCard(
                        title: error,
                        action: '목록 다시 조회',
                        onAction: _loadList,
                      ),
                    if (_loadingList)
                      const Center(child: CircularProgressIndicator()),
                    if (_reports.isEmpty && !_loadingList && _listError == null)
                      Text('아직 완료된 리포트가 없어요.', style: T.c13m),
                    for (final report in _reports)
                      ListTile(
                        contentPadding: EdgeInsets.zero,
                        title: Text(
                          '${report['month']} · ${_childName(report['child_id'])}',
                        ),
                        subtitle: Text(
                          report['data_source'] == 'mock'
                              ? '가상 30일 데이터'
                              : '출처 미확인',
                        ),
                        trailing: const Ic('chev'),
                        onTap: _busy
                            ? null
                            : () => _loadDetail(report['report_id'] as String),
                      ),
                    if (_cursor != null)
                      Btn(
                        '더 보기',
                        sec: true,
                        busy: _loadingList,
                        onTap: _loadingList
                            ? null
                            : () => _loadList(more: true),
                      ),
                  ],
                ),
              )
            else
              const NoticeCard(title: '부모만 월간 리포트를 볼 수 있어요'),
          ],
        ),
      ),
    );
  }

  String _childName(Object? id) =>
      _model.kids.where((kid) => kid.id == id).firstOrNull?.name ?? '아이';
}

class _ReportDetail extends StatelessWidget {
  const _ReportDetail(this.detail);

  final Json detail;

  @override
  Widget build(BuildContext context) {
    final report = detail['report'] as Json;
    final lunch = SchoolLunchBalance.fromJson(report['school_lunch']);
    final dinner = DinnerBalance.fromJson(report['dinner']);
    final held = report['next_month_held'] as Map? ?? const {};
    final menus = report['next_month_menus'] as List? ?? const [];
    final tastes = report['tastes'] as Map? ?? const {};
    final note = switch (report['next_month_note']) {
      'allergy_unconfirmed' => '알레르기 정보 확인이 필요해요.',
      'no_reviewed_menu' => '조건에 맞는 검수된 메뉴가 없어요.',
      'needs_confirmation' => '성분이나 가족 조건을 더 확인해야 해요.',
      'excluded' => '가족 조건으로 제외된 메뉴가 있어요.',
      _ => null,
    };
    return CardBox(
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text('${detail['month']} 월간 리포트', style: T.t22),
          if (detail['data_source'] == 'mock')
            const SourceBadge(SourceKind.mock, text: '가상 30일 데이터'),
          Text(
            '${report['end_date']}까지 기준 · ${report['complete'] == true ? '한 달 전체 집계' : '일부 기간 집계'}',
            style: T.c13m,
          ),
          Text('기록된 끼니 기준', style: T.c13m),
          const SizedBox(height: 12),
          Text('부모가 확인한 급식 점심 ${lunch.confirmedMeals}끼', style: T.t16),
          _groups(lunch.foodGroups),
          if (lunch.estimatedItems > 0 || lunch.unclassifiedItems > 0)
            Text(
              '추정 ${lunch.estimatedItems}개 · 미분류 ${lunch.unclassifiedItems}개',
              style: T.c13m,
            ),
          const SizedBox(height: 8),
          Text('먹었다고 확인한 저녁 ${dinner.confirmedMeals}끼', style: T.t16),
          _groups(dinner.foodGroups),
          if (dinner.excludedText != null)
            Text(
              '집계 제외 · 미확인 ${dinner.unconfirmedMeals}끼 · 먹지 않음 ${dinner.notEatenMeals}끼 · 기록 없음 ${dinner.unrecordedDays}일',
              style: T.c13m,
            ),
          const SizedBox(height: 8),
          Text('자발적 맛봄 ${report['taste_total']}회', style: T.t16),
          for (final taste in tastes.entries)
            Text('${taste.key} ${taste.value}회', style: T.c13),
          const SizedBox(height: 8),
          Text('다음 달 메뉴', style: T.t16),
          for (final menu in menus) Text('${menu['name']}', style: T.c13),
          if (note != null) Text(note, style: T.c13m),
          if ((held['needs_confirmation'] ?? 0) != 0)
            Text('확인 필요 ${held['needs_confirmation']}개', style: T.c13m),
          if ((held['excluded'] ?? 0) != 0)
            Text('제외 ${held['excluded']}개', style: T.c13m),
        ],
      ),
    );
  }

  Widget _groups(Map<String, int> groups) => Text(
    groups.isEmpty
        ? '식품군 집계 없음'
        : orderedGroups(groups)
              .map((group) => '${group.key} ${group.value}끼')
              .join(' · '),
    style: T.c13,
  );
}
