import 'package:flutter/foundation.dart';
import 'package:flutter/material.dart';

import '../../core/api.dart';
import '../../core/theme.dart';
import '../../core/widgets.dart';
import '../../data/models.dart' show Json;
import '../../data/oneeat_api.dart';
import '../menu_more/menu_more_data.dart' show demoMoreMenus;

/// 우리 집 단골 메뉴(기획서 10쪽 1번, #110·#272).
/// 부모가 자주 해 먹는 저녁 메뉴를 칩으로 최대 20개 고른다. 고른 단골은 저녁 추천 후보 정렬에만 쓰이고,
/// 알레르기·급식 겹침 등 안전 조건은 그대로 검사한다. 처음 설정(firstRun)에서는 건너뛸 수 있고 건너뛰면 저장 요청을 보내지 않는다.
const favoriteMenuLimit = 20;

class FavMenu {
  const FavMenu(this.id, this.name, {this.available = true});
  final String id;
  final String name;
  final bool available;
}

class FavPage {
  const FavPage(this.status, this.items, this.nextOffset);
  final String status;
  final List<FavMenu> items;
  final int? nextOffset;
}

/// 화면이 쓰는 단골 메뉴 저장소. 실연동은 서버 API, 시연은 기기 안 예시 목록.
abstract class FavoriteMenuSource {
  bool get demo;

  /// 저장된 단골(버전, 메뉴 ID 순서대로)
  Future<(int, List<String>)> current();

  /// 저장된 단골 이름과 현재 목록에서 선택할 수 있는지 여부.
  Future<List<FavMenu>> saved();

  /// 고를 수 있는 메뉴 한 쪽
  Future<FavPage> page(String query, int offset);

  /// 목록을 통째로 바꾼다. 서버가 돌려준 (버전, 메뉴 ID)
  Future<(int, List<String>)> save(List<String> ids, int expectedVersion);
}

List<FavMenu> _menus(Json j) => [
      for (final m in (j['items'] as List? ?? const []))
        if (m is Map) FavMenu('${m['menu_id']}', '${m['name']}'),
    ];

(int, List<String>) _favorites(Json j) =>
    ((j['version'] as num?)?.toInt() ?? 0, [for (final id in (j['menu_ids'] as List? ?? const [])) '$id']);

class LiveFavoriteMenus implements FavoriteMenuSource {
  LiveFavoriteMenus(this.api, this.householdId);
  final OneEatApi api;
  final String householdId;
  List<String> _savedIds = const [];
  Map<String, String> _savedNames = const {};

  @override
  bool get demo => false;

  @override
  Future<(int, List<String>)> current() async {
    final j = await api.favoriteMenus(householdId, includeNames: true);
    final value = _favorites(j);
    _savedIds = value.$2;
    _savedNames = {
      if (j['menu_names'] case final Map names)
        for (final id in _savedIds)
          if (names[id] case final String name) id: name,
    };
    return value;
  }

  @override
  Future<List<FavMenu>> saved() async {
    final j = await api.favoriteMenuChoices(householdId, favoriteOnly: true);
    final available = j['status'] == 'ok' ? _menus(j) : const <FavMenu>[];
    final visible = {for (final menu in available) menu.id};
    return [
      ...available,
      for (final id in _savedIds)
        if (!visible.contains(id)) FavMenu(id, _savedNames[id] ?? '', available: false),
    ];
  }

  @override
  Future<FavPage> page(String query, int offset) async {
    final j = await api.favoriteMenuChoices(householdId, query: query, offset: offset);
    return FavPage('${j['status']}', _menus(j), (j['next_offset'] as num?)?.toInt());
  }

  @override
  Future<(int, List<String>)> save(List<String> ids, int expectedVersion) async =>
      _favorites(await api.putFavoriteMenus(householdId, ids, expectedVersion));
}

/// 시연 모드: 기존 시연 메뉴(메인)만 쓰고 기기 밖으로 보내지 않는다. 앱을 다시 열면 비워진다.
class DemoFavoriteMenus implements FavoriteMenuSource {
  static int _version = 0;
  static List<String> _ids = [];

  static void reset() {
    _version = 0;
    _ids = [];
  }

  static final List<FavMenu> _all = [
    for (final m in demoMoreMenus())
      if (m.role == 'main') FavMenu(m.id, m.name),
  ];

  @override
  bool get demo => true;

  @override
  Future<(int, List<String>)> current() async => (_version, [..._ids]);

  @override
  Future<List<FavMenu>> saved() async => [
        for (final id in _ids) ..._all.where((m) => m.id == id),
      ];

  @override
  Future<FavPage> page(String query, int offset) async {
    final q = query.trim();
    final hits = _all.where((m) => q.isEmpty || m.name.contains(q)).toList()
      ..sort((a, b) {
        final fa = _ids.contains(a.id) ? 0 : 1, fb = _ids.contains(b.id) ? 0 : 1;
        return fa != fb ? fa - fb : a.name.compareTo(b.name);
      });
    return FavPage(hits.isEmpty ? 'not_found' : 'ok', hits, null);
  }

  @override
  Future<(int, List<String>)> save(List<String> ids, int expectedVersion) async {
    await Future<void>.delayed(const Duration(milliseconds: 300));
    if (!listEquals(ids, _ids)) {
      _ids = [...ids];
      _version++;
    }
    return (_version, [..._ids]);
  }
}

String _statusText(String status) => switch (status) {
      'allergy_status_missing' => '가족 알레르기 정보를 먼저 정해 주세요. 알레르기를 확인해야 고를 수 있는 메뉴를 보여 드려요.',
      'allergy_unresolved' => '가족 알레르기 정보를 먼저 확인해 주세요.',
      'conditions_invalid' => '가족 정보를 먼저 확인해 주세요.',
      'no_menu' => '아직 고를 수 있는 검수 메뉴가 없어요.',
      'excluded' => '가족 조건에 맞는 메뉴가 없어요.',
      'not_found' => '찾는 메뉴가 없어요. 다른 이름으로 찾아 주세요.',
      _ => '메뉴를 보여 드릴 수 없어요.',
    };

class FavoriteMenusScreen extends StatefulWidget {
  const FavoriteMenusScreen({super.key, required this.source, this.firstRun = false});

  final FavoriteMenuSource source;

  /// 처음 설정 흐름: '건너뛰기'를 보여 주고, 건너뛰면 저장 요청 없이 닫는다.
  final bool firstRun;

  @override
  State<FavoriteMenusScreen> createState() => _FavoriteMenusScreenState();
}

class _FavoriteMenusScreenState extends State<FavoriteMenusScreen> {
  final _input = TextEditingController();
  final Map<String, String> _names = {};
  Set<String> _unavailable = {};
  Set<String> _blocked = {};
  List<String>? _rejectedPicked;
  String? _saveIssue;
  bool _keepPickedOnRetry = false;
  int _version = 0;
  List<String> _initial = const [];
  List<String> _picked = [];
  List<FavMenu> _items = const [];
  String _status = 'ok';
  int? _next;
  String _query = '';
  bool _loading = true;
  bool _searching = false;
  int _searchRequest = 0;
  bool _saving = false;
  String? _error;

  FavoriteMenuSource get _src => widget.source;
  bool get _dirty => !listEquals(_picked, _initial);

  @override
  void initState() {
    super.initState();
    _load();
  }

  @override
  void dispose() {
    _input.dispose();
    super.dispose();
  }

  void _remember(Iterable<FavMenu> menus) {
    for (final m in menus) {
      if (m.name.trim().isNotEmpty) _names[m.id] = m.name;
    }
  }

  /// 저장된 단골과 첫 목록을 함께 읽는다. 사용자가 고르던 내용은 [keepPicked]일 때만 남긴다.
  Future<void> _load({bool keepPicked = false}) async {
    final before = _version;
    _keepPickedOnRetry = keepPicked;
    _searchRequest++;
    setState(() {
      _loading = true;
      _searching = false;
      _error = null;
    });
    try {
      final (version, ids) = await _src.current();
      final saved = await _src.saved();
      final page = await _src.page(_query, 0);
      if (!mounted) return;
      final changed = keepPicked && version != before;
      setState(() {
        _remember(saved);
        _remember(page.items);
        _unavailable = {for (final menu in saved) if (!menu.available) menu.id};
        _version = version;
        _initial = ids;
        if (!keepPicked || changed) {
          _picked = [...ids];
          _blocked = {};
          _rejectedPicked = null;
          _saveIssue = null;
        }
        _items = page.items;
        _status = page.status;
        _next = page.nextOffset;
        _keepPickedOnRetry = false;
      });
      if (changed) showToast('다른 곳에서 단골이 먼저 바뀌었어요. 최신 목록을 확인하고 다시 저장해 주세요');
    } on ApiException catch (e) {
      if (mounted) setState(() => _error = e.userMessage);
    } finally {
      if (mounted) setState(() => _loading = false);
    }
  }

  Future<void> _fetch({bool more = false}) async {
    if (_loading || _saving || (more && (_searching || _next == null))) return;
    final query = more ? _query : _input.text.trim();
    final request = ++_searchRequest;
    FocusScope.of(context).unfocus();
    setState(() => _searching = true);
    try {
      final page = await _src.page(query, more ? (_next ?? 0) : 0);
      if (!mounted || request != _searchRequest) return;
      setState(() {
        _query = query;
        _remember(page.items);
        _items = more ? [..._items, ...page.items] : page.items;
        _status = more && _items.isNotEmpty ? 'ok' : page.status;
        _next = page.nextOffset;
      });
    } on ApiException catch (e) {
      if (mounted && request == _searchRequest) showToast(e.userMessage);
    } finally {
      if (mounted && request == _searchRequest) setState(() => _searching = false);
    }
  }

  void _toggle(String id) {
    if (_saving) return;
    if (!_picked.contains(id) && _picked.length >= favoriteMenuLimit) {
      showToast('단골은 $favoriteMenuLimit개까지 고를 수 있어요. 하나를 빼고 골라 주세요');
      return;
    }
    setState(() {
      if (_picked.contains(id)) {
        _picked.remove(id);
      } else {
        _picked.add(id);
      }
      _blocked.removeWhere((id) => !_picked.contains(id));
      if (_blocked.isEmpty && !listEquals(_picked, _rejectedPicked)) {
        _saveIssue = null;
        _rejectedPicked = null;
      }
    });
  }

  Future<void> _save() async {
    if (_saving || _blocked.any(_picked.contains) || listEquals(_picked, _rejectedPicked)) return;
    if (!_dirty) {
      Navigator.of(context).pop(false);
      return;
    }
    setState(() => _saving = true);
    final submitted = [..._picked];
    try {
      final (version, ids) = await _src.save(submitted, _version);
      if (!mounted) return;
      _version = version;
      _initial = ids;
      if (ModalRoute.isCurrentOf(context) != false) {
        showToast(ids.isEmpty ? '단골 메뉴를 모두 뺐어요' : '단골 메뉴 ${ids.length}개를 저장했어요. 저녁 추천에서 먼저 보여 드려요');
        Navigator.of(context).pop(true);
      }
    } on ApiException catch (e) {
      if (!mounted) return;
      if (e.code == 'VERSION_CONFLICT') {
        // 다른 부모가 먼저 바꿨다: 최신 단골을 다시 보여 주고 다시 고르게 한다.
        showToast('다른 곳에서 단골이 먼저 바뀌었어요. 최신 목록을 확인하고 다시 저장해 주세요');
        await _load();
        if (mounted) setState(() { _blocked = {}; _rejectedPicked = null; _saveIssue = null; });
      } else if (e.code == 'FAVORITE_MENU_UNAVAILABLE') {
        final blocked = <String>{};
        for (final field in e.fields) {
          final loc = field.loc;
          if (field.type == 'favorite_menu_unavailable' && loc.length == 3 &&
              loc[0] == 'body' && loc[1] == 'menu_ids' && loc[2] is int) {
            final index = loc[2] as int;
            if (index >= 0 && index < submitted.length) blocked.add(submitted[index]);
          }
        }
        final before = _version;
        await _load(keepPicked: true);
        // 그사이 다른 부모가 단골을 바꿨으면, 고르던 내용을 새 버전으로 저장해 덮어쓰지 않게 최신 단골을 보여 준다(#373 리뷰).
        if (mounted && _version == before) {
          setState(() {
            _blocked = blocked;
            _rejectedPicked = submitted;
            _saveIssue = blocked.isEmpty
                ? '저장할 수 없는 메뉴가 있어요. 고른 단골을 확인하고 메뉴를 빼거나 바꾼 뒤 다시 저장해 주세요.'
                : '저장할 수 없다고 표시된 메뉴를 빼고 다시 저장해 주세요.';
          });
        }
      } else {
        showToast(e.userMessage);
      }
    } finally {
      if (mounted) setState(() => _saving = false);
    }
  }

  String _name(String id) => _names[id] ?? '이름 확인 불가 단골 ${_picked.indexOf(id) + 1}';

  Widget _chip(String id) => InputChip(
        label: Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.start, children: [
          Text(_name(id)),
          if (_blocked.contains(id))
            Text('저장할 수 없어요 · 이 메뉴를 빼 주세요', style: T.s(12, 18, c: C.redText))
          else if (_unavailable.contains(id))
            Text('현재 추천 목록에 없어요', style: T.s(12, 18, c: C.mute)),
        ]),
        onDeleted: _saving ? null : () => _toggle(id),
        deleteButtonTooltipMessage: '${_name(id)} 빼기',
      );

  Widget _choice(FavMenu m) {
    return FilterChip(
      label: Text(m.name),
      selected: _picked.contains(m.id),
      onSelected: _saving ? null : (_) => _toggle(m.id),
    );
  }

  List<Widget> _body() {
    if (_loading) return const [Padding(padding: EdgeInsets.only(top: 60), child: Center(child: CircularProgressIndicator()))];
    if (_error != null) {
      return [NoticeCard(title: '단골 메뉴를 불러오지 못했어요', body: _error, action: '다시 시도',
          onAction: () => _load(keepPicked: _keepPickedOnRetry))];
    }
    return [
      Text('자주 해 먹는 저녁 메뉴를 골라 주세요', style: T.t18),
      const SizedBox(height: 6),
      Text('고른 메뉴는 저녁 추천에서 먼저 보여 드려요. 가족 알레르기와 급식 겹침 확인은 그대로 해요.', style: T.c13m),
      const SizedBox(height: 16),
      Row(children: [
        Expanded(child: Text('고른 단골', style: T.t16)),
        const SizedBox(width: 6),
        Text('${_picked.length}/$favoriteMenuLimit', style: T.c13m),
      ]),
      const SizedBox(height: 8),
      if (_picked.isEmpty)
        Text(widget.firstRun ? '아래에서 고르거나, 나중에 \'내 가족\'에서 골라도 돼요.' : '아직 고른 메뉴가 없어요.', style: T.c13m)
      else
        Wrap(spacing: 8, runSpacing: 4, children: [for (final id in _picked) _chip(id)]),
      if (_saveIssue != null) ...[
        const SizedBox(height: 12),
        NoticeCard(title: '고른 단골을 다시 확인해 주세요', body: _saveIssue, tone: ChipKind.warn),
      ],
      const SizedBox(height: 20),
      TextField(
        controller: _input,
        maxLength: 100,
        enabled: !_saving,
        textInputAction: TextInputAction.search,
        onSubmitted: (_) => _fetch(),
        decoration: InputDecoration(
          hintText: '메뉴 이름으로 찾기 (예: 카레, 두부조림)',
          counterText: '',
          suffixIcon: IconButton(tooltip: '단골 메뉴 검색', onPressed: _saving ? null : _fetch, icon: const Icon(Icons.search)),
        ),
      ),
      const SizedBox(height: 12),
      if (_searching && _items.isEmpty) const LinearProgressIndicator(),
      if (_status != 'ok' && _items.isEmpty)
        Text(_statusText(_status), style: T.c13m)
      else
        Wrap(spacing: 8, runSpacing: 4, children: [for (final m in _items) _choice(m)]),
      if (_next != null) ...[
        const SizedBox(height: 12),
        Btn('메뉴 더 불러오기', sec: true, height: 48, fontSize: 15, busy: _searching, onTap: () => _fetch(more: true)),
      ],
    ];
  }

  @override
  Widget build(BuildContext context) {
    final canSave = !_loading && _error == null && !_blocked.any(_picked.contains) &&
        !listEquals(_picked, _rejectedPicked) && (widget.firstRun ? _picked.isNotEmpty : _dirty);
    return PopScope<bool>(
      canPop: !_saving,
      child: Scaffold(
        body: SafeArea(
          bottom: false,
          child: Column(children: [
            Padding(
              padding: const EdgeInsets.symmetric(horizontal: 20, vertical: 6),
              child: Row(children: [
                IconTap(icon: 'back', label: '뒤로', onTap: () => Navigator.maybePop(context, false)),
                Expanded(child: Column(mainAxisSize: MainAxisSize.min, children: [
                  Text('우리 집 단골 메뉴', textAlign: TextAlign.center, style: T.t16),
                  if (_src.demo) const SourceBadge(SourceKind.mock),
                ])),
                const SizedBox(width: 44),
              ]),
            ),
            Expanded(child: ListView(padding: const EdgeInsets.fromLTRB(20, 8, 20, 24), children: _body())),
          ]),
        ),
        bottomNavigationBar: SafeArea(
          child: Padding(
            padding: const EdgeInsets.fromLTRB(20, 8, 20, 12),
            child: Row(children: [
              if (widget.firstRun) ...[
                Expanded(child: Btn('건너뛰기', sec: true, height: 52, fontSize: 16, onTap: _saving ? null : () => Navigator.of(context).pop(false))),
                const SizedBox(width: 10),
              ],
              Expanded(
                flex: widget.firstRun ? 2 : 1,
                child: Btn(widget.firstRun ? '단골 저장하고 시작하기' : '저장하기',
                    height: 52, fontSize: 16, busy: _saving, onTap: canSave ? _save : null),
              ),
            ]),
          ),
        ),
      ),
    );
  }
}
