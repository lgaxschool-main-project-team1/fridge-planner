import 'package:flutter/material.dart';

import '../../core/api.dart';
import '../../core/theme.dart';
import '../../core/widgets.dart';
import '../../data/ingredient_names.dart';
import '../../data/models.dart';
import '../../data/oneeat_api.dart';

class RecipeSearchScreen extends StatefulWidget {
  const RecipeSearchScreen({
    super.key,
    required this.api,
    required this.householdId,
  });

  final OneEatApi api;
  final String householdId;

  @override
  State<RecipeSearchScreen> createState() => _RecipeSearchScreenState();
}

class _RecipeSearchScreenState extends State<RecipeSearchScreen> {
  static const _courses = <String?>[null, 'main', 'side'];
  final _input = TextEditingController();
  String _query = '';
  String? _course;
  bool _showCourses = false;
  bool _loading = false;
  int _searchId = 0;
  int? _nextOffset;
  final _items = <Json>[];
  Object? _error;
  String? _status;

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

  Future<void> _load({bool append = false}) async {
    final offset = append ? _nextOffset : 0;
    if (offset == null || (append && _loading)) return;
    final searchId = ++_searchId;
    setState(() {
      _error = null;
      _loading = true;
      if (!append) {
        _items.clear();
        _nextOffset = null;
      }
    });
    try {
      final result = await widget.api.menus(
        widget.householdId,
        query: _query,
        offset: offset,
        course: _course,
      );
      if (!mounted || searchId != _searchId) return;
      final items = (result['items'] as List).cast<Json>();
      final nextOffset = result['next_offset'] as int?;
      final status = result['status'] as String;
      setState(() {
        _showCourses =
            _showCourses || items.any((item) => item.containsKey('course'));
        _items.addAll(items);
        _status = status;
        _nextOffset = nextOffset != null && nextOffset > offset
            ? nextOffset
            : null;
        _loading = false;
      });
    } catch (error) {
      if (!mounted || searchId != _searchId) return;
      setState(() {
        _error = error;
        _loading = false;
      });
    }
  }

  void _submit() {
    _query = _input.text.trim();
    _load();
  }

  void _open(Json menu) {
    final menuId = menu['menu_id'] as String;
    int? version = menu['version'] as int;
    showModalBottomSheet<void>(
      context: context,
      isScrollControlled: true,
      useSafeArea: true,
      clipBehavior: Clip.antiAlias,
      builder: (_) => FractionallySizedBox(
        heightFactor: 0.92,
        child: _RecipeDetailScreen(
          title: menu['name'] as String,
          load: () async {
            try {
              return await widget.api.menuRecipe(widget.householdId, menuId, version);
            } on ApiException catch (error) {
              if (error.code != 'VERSION_CONFLICT' || !mounted) rethrow;
              version = null;
              await _load();
              final latest = await widget.api.menuRecipe(widget.householdId, menuId);
              version = latest['version'] as int;
              return latest;
            }
          },
        ),
      ),
    );
  }

  String get _emptyMessage => switch (_status) {
    'allergy_status_missing' ||
    'allergy_unresolved' => '가족 알레르기 정보를 먼저 확인해 주세요.',
    'conditions_invalid' => '가족 정보를 먼저 확인해 주세요.',
    _ => '조건에 맞는 메뉴가 없어요.',
  };

  @override
  Widget build(BuildContext context) => Scaffold(
    appBar: PreferredSize(
      preferredSize: const Size.fromHeight(56),
      child: SafeArea(
        child: SubTop('반찬 찾기', onBack: () => Navigator.of(context).pop()),
      ),
    ),
    body: ListView(
      padding: const EdgeInsets.all(20),
      children: [
        TextField(
          controller: _input,
          maxLength: 100,
          textInputAction: TextInputAction.search,
          onSubmitted: (_) => _submit(),
          decoration: InputDecoration(
            hintText: '장조림, 달걀말이처럼 이름으로 찾아요',
            counterText: '',
            suffixIcon: IconButton(
              tooltip: '메뉴 검색',
              onPressed: _submit,
              icon: const Icon(Icons.search),
            ),
          ),
        ),
        if (_showCourses) ...[
          const SizedBox(height: 12),
          Seg(
            items: const ['전체', '메인', '사이드'],
            index: _courses.indexOf(_course),
            onChanged: (index) {
              _course = _courses[index];
              _submit();
            },
          ),
        ],
        const SizedBox(height: 16),
        for (final menu in _items)
          ListTile(
            title: Text(menu['name'] as String),
            subtitle: Padding(
              padding: const EdgeInsets.only(top: 4),
              child: Wrap(
                spacing: 8,
                runSpacing: 4,
                crossAxisAlignment: WrapCrossAlignment.center,
                children: [
                  Pill(
                    switch (menu['course']) {
                      'main' => '메인',
                      'side' => '사이드',
                      _ => '분류 확인 중',
                    },
                    kind: ChipKind.plain,
                    height: 24,
                    fontSize: 11,
                  ),
                  Text(_confirmation(menu)),
                ],
              ),
            ),
            trailing: const Icon(Icons.chevron_right),
            onTap: () => _open(menu),
          ),
        if (_loading) const LinearProgressIndicator(),
        if (_error case final error?)
          NoticeCard(
            title: '메뉴를 불러오지 못했어요',
            body: error is ApiException ? error.userMessage : null,
            action: '다시 시도',
            onAction: () => _load(append: _items.isNotEmpty),
          )
        else if (!_loading && _items.isEmpty)
          Text(_emptyMessage, style: T.c13m)
        else if (!_loading && _nextOffset != null)
          Btn('더 보기', sec: true, height: 48, onTap: () => _load(append: true)),
      ],
    ),
  );
}

String _confirmation(Json menu) => switch (menu['confirmation']?['status']) {
  'confirmed' => '가족 확인 완료',
  'reconfirm_required' => '가족 재확인 필요',
  _ => '가족 미확인',
};

class _RecipeDetailScreen extends StatefulWidget {
  const _RecipeDetailScreen({required this.title, required this.load});

  final String title;
  final Future<Json> Function() load;

  @override
  State<_RecipeDetailScreen> createState() => _RecipeDetailScreenState();
}

class _RecipeDetailScreenState extends State<_RecipeDetailScreen> {
  late Future<Json> _recipe;

  @override
  void initState() {
    super.initState();
    _recipe = widget.load();
  }

  String _amount(Json ingredient) {
    final display = ingredient['display_amount'] as String?;
    if (display != null && display.isNotEmpty) return display;
    final amount = ingredient['amount'] as Json?;
    if (amount == null) {
      final unit = ingredient['unit'];
      return unit == '약간' ? '약간' : unit == '적당량' ? '' : '분량 미확인';
    }
    final min = amount['min'];
    final max = amount['max'];
    final range = min == max ? '$min' : '$min–$max';
    return '$range ${ingredient['unit']}';
  }

  Widget? _ingredientNotes(Json ingredient, bool needsLabel) {
    final potential = (ingredient['check_allergens'] as List?) ?? const [];
    final known = ingredient['allergen_ingredients'] as List?;
    final notes = [
      if (ingredient['amount_basis'] == 'household_estimate') '가구 기준 추정 분량',
      if (needsLabel) ...[
        '성분표 확인 필요',
        if (potential.isNotEmpty) '제품에 따라 포함될 수 있어요 · ${potential.join(', ')}',
      ] else if (known == null)
        '알레르기 원재료 미확인'
      else if (known.isNotEmpty)
        '알레르기 원재료: ${known.join(', ')}',
    ];
    return notes.isEmpty ? null : Text(notes.join('\n'));
  }

  Iterable<Widget> _steps(String heading, List<Json> items) sync* {
    if (items.isEmpty) return;
    yield const SizedBox(height: 14);
    yield SectionHead(heading);
    for (final item in items) {
      yield ListTile(title: Text('${item['no']}. ${item['text']}'));
    }
  }

  @override
  Widget build(BuildContext context) => Scaffold(
    appBar: PreferredSize(
      preferredSize: const Size.fromHeight(56),
      child: SafeArea(
        child: FutureBuilder<Json>(
          future: _recipe,
          builder: (context, snapshot) => SubTop(
            (snapshot.data?['name'] as String?) ?? widget.title,
            onBack: () => Navigator.of(context).pop(),
          ),
        ),
      ),
    ),
    body: FutureBuilder<Json>(
      future: _recipe,
      builder: (context, snapshot) {
        if (snapshot.connectionState != ConnectionState.done) {
          return const Center(child: CircularProgressIndicator());
        }
        if (snapshot.hasError) {
          final error = snapshot.error;
          return ListView(
            padding: const EdgeInsets.all(20),
            children: [
              NoticeCard(
                title: '레시피를 불러오지 못했어요',
                body: error is ApiException ? error.userMessage : null,
                action: '다시 시도',
                onAction: () {
                  final recipe = widget.load();
                  setState(() {
                    _recipe = recipe;
                  });
                },
              ),
            ],
          );
        }

        final recipe = snapshot.requireData;
        final steps = recipe['steps'] as Json? ?? const {};
        final common = (steps['common'] as List? ?? const []).cast<Json>();
        final adult = (steps['adult'] as List? ?? const []).cast<Json>();
        final child = (steps['child'] as List? ?? const []).cast<Json>();
        final split = steps['split'] as Json?;
        final productChecks = {
          for (final check in (recipe['product_checks'] as List).cast<Json>())
            check['ingredient_id'],
        };
        final confirmations = recipe['needs_confirmation'] as List? ?? const [];
        return ListView(
          padding: const EdgeInsets.all(20),
          children: [
            Text(_confirmation(recipe), style: T.c13m),
            if (confirmations.contains('allergy_unknown') ||
                confirmations.contains('allergy_status_unknown'))
              Text('가족 알레르기 정보를 확인해 주세요.', style: T.c13m),
            if (recipe['cooking_confirmed'] != true)
              Text('실제 조리 미확인', style: T.c13m),
            if (recipe['child_split'] == 'pending')
              const NoticeCard(title: '아이 몫을 나누는 방법은 아직 확인 중이에요'),
            const SizedBox(height: 12),
            const SectionHead('재료'),
            for (final ingredient
                in (recipe['ingredients'] as List).cast<Json>())
              ListTile(
                title: Text(ingredientLabelOf(ingredient)),
                subtitle: _ingredientNotes(
                  ingredient,
                  productChecks.contains(ingredient['ingredient_id']),
                ),
                trailing: Text(_amount(ingredient)),
              ),
            ..._steps('함께 준비하기', common),
            if (split != null)
              NoticeCard(
                title: '${split['after_step']}단계 후 아이 몫 나누기',
                body: split['instruction'] as String,
              ),
            ..._steps('어른 몫', adult),
            ..._steps('아이 몫', child),
            if (common.isEmpty && adult.isEmpty && child.isEmpty)
              const ListTile(title: Text('등록된 조리 단계가 없어요')),
          ],
        );
      },
    ),
  );
}
