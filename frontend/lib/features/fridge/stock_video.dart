import 'dart:io';

import 'package:flutter/material.dart';
import 'package:image_picker/image_picker.dart';

import '../../core/api.dart';
import '../../core/theme.dart';
import '../../core/widgets.dart';
import '../../data/ingredient_names.dart';
import '../../data/models.dart';
import '../../data/oneeat_api.dart';
import 'stock_scan.dart';

/// 냉장고 영상 가져오기(#125 (가), R6 2026-12-15).
/// LG 냉장고 연계 제안: 냉장고에 카메라가 있으면 넣고 꺼낼 때마다 영상이 자동으로 들어와
/// 이 버튼이 필요 없다. 지금은 부모가 휴대폰 영상 여러 개를 골라 같은 흐름을 시연한다.
/// 영상 판독은 제안일 뿐이고, 등록 재고는 부모가 '저장'을 누를 때만 바뀐다.

const maxStockVideos = 5;

/// 영상을 최대 5개 고른다. 영상은 서버 업로드 전 기기 안에만 있다.
Future<List<File>> pickFridgeVideos() async {
  try {
    final files = await ImagePicker().pickMultiVideo(
      maxDuration: const Duration(seconds: 30),
      limit: maxStockVideos,
    );
    return [for (final x in files.take(maxStockVideos)) File(x.path)];
  } catch (_) {
    showToast('영상을 불러오지 못했어요. 권한을 확인해 주세요.');
    return const [];
  }
}

/// 영상을 순서대로 올리고 판독 작업이 끝날 때까지 기다린다. 끝나면 작업 결과(`result`)를 돌려준다.
Future<Json> importFridgeVideos(
  OneEatApi api,
  String householdId,
  List<File> files, {
  Duration interval = const Duration(seconds: 2),
  int maxPolls = 150,
}) async {
  final ids = <String>[];
  for (final file in files) {
    final size = await file.length();
    ids.add(await api.uploadStockVideo(
      householdId,
      file: file,
      action: 'stock-video:$householdId:${file.path}:$size',
    ));
  }
  final jobId = await api.startStockVideoScan(householdId, ids);
  return waitStockScan(api, householdId, jobId, interval: interval, maxPolls: maxPolls);
}

/// 판독 작업이 재료 목록을 주지 못했을 때의 안내.
String stockVideoProblem(Json result) {
  if (result['status'] == 'pending') {
    return '영상 확인이 오래 걸리고 있어요. 잠시 뒤 ‘영상 결과 다시 보기’를 눌러 주세요.';
  }
  if (result['reason'] == 'vision_unavailable') {
    return '지금은 영상으로 재료를 읽을 수 없어요. 재료 이름으로 직접 등록해 주세요.';
  }
  if (result['status'] == 'retake') {
    return '영상을 읽지 못했어요. 30초 안으로, 사람 얼굴이 나오지 않게 냉장고 앞을 찍어 주세요.';
  }
  return '영상을 읽지 못했어요. 잠시 뒤 다시 시도하거나 직접 등록해 주세요.';
}

/// 영상에서 깨끗하게 센 개수(`counted`) 안내. 셀 수 없었으면 null.
String? stockVideoCountText(Json item) {
  final counted = item['counted'];
  if (counted is! Map) return null;
  final parts = [
    if ((counted['in'] as num? ?? 0) > 0) '넣은 ${counted['in']}개',
    if ((counted['out'] as num? ?? 0) > 0) '꺼낸 ${counted['out']}개',
  ];
  return parts.isEmpty ? null : '영상에서 센 개수: ${parts.join(' · ')}';
}

/// 영상 결과가 지금 재고를 기준으로 만든 것인지 확인한다. 서버는 판독할 때 본 재고 버전을
/// `stock_version`(행이 없으면 0)으로 담는다. 그 뒤 부모가 같은 재료를 저장했으면(없어요, 같은 수량
/// 포함) 버전이 달라지므로, 옛 결과로 답과 개수를 미리 채우지 않는다. 버전이 없는 결과도 같다.
bool stockVideoCurrent(Json item, Json? registered) {
  final seen = item['stock_version'];
  return seen is int && seen == ((registered?['version'] as int?) ?? 0);
}

/// 조리 후 추정량은 저장 칸에 자동 입력하지 않고 부모가 확인할 참고값으로만 쓴다.
String? stockVideoEstimate(Json item, Json? registered) {
  if (registered == null || !stockVideoCurrent(item, registered) ||
      registered['quantity_estimated'] != true || registered['quantity_unit'] != '개' ||
      registered['state'] != 'estimated' || item['count_check'] == true ||
      item['suggested_quantity'] != null || item['stale'] == true) {
    return null;
  }
  final base = registered['quantity'], counted = item['counted'];
  if (base is! num || counted is! Map || base < 0 || base % 1 != 0) return null;
  final added = counted['in'], removed = counted['out'];
  if (added is! int || removed is! int || added < 0 || removed < 0) return null;
  final total = base.toInt() + added - removed;
  if (total < 0 || total > 999999) return null;
  return '조리 후 예상 ${base.toInt()}개 · 영상 반영 시 약 $total개예요. 실제 잔량을 확인해 주세요.';
}

/// 저장할 개수. 빈칸이면 개수 없이 '있어요'만 저장하고, 1 이상 정수가 아니면 저장하지 않는다.
int? stockVideoCountInput(String raw) {
  final text = raw.trim();
  if (!RegExp(r'^[0-9]{1,6}$').hasMatch(text)) return null;
  final value = int.parse(text);
  return value > 0 ? value : null;
}

class StockVideoReviewScreen extends StatefulWidget {
  const StockVideoReviewScreen({
    super.key,
    required this.api,
    required this.householdId,
    required this.result,
    required this.registered,
  });

  final OneEatApi api;
  final String householdId;
  final Json result;

  /// 이미 등록된 재고(`ingredient_id` → 항목). 저장할 때 `version`을 쓴다.
  final Map<String, Json> registered;

  @override
  State<StockVideoReviewScreen> createState() => _StockVideoReviewScreenState();
}

class _StockVideoReviewScreenState extends State<StockVideoReviewScreen> {
  final _rows = <String, Json>{}; // ingredient_id → {ingredient_id, name, direction}
  final _answers = <String, bool>{}; // ingredient_id → 있어요(true)/없어요(false)
  // 영상에서 개수를 센 재료만 개수 칸을 둔다. 서버(Tool)가 계산한 총 개수를 미리 채운다.
  final _counts = <String, TextEditingController>{};
  bool _saving = false;

  List<Json> _list(String key) => ((widget.result[key] as List?) ?? const []).cast<Json>();

  @override
  void initState() {
    super.initState();
    for (final item in _list('items')) {
      final id = item['ingredient_id'] as String;
      _rows[id] = item;
      final current = stockVideoCurrent(item, widget.registered[id]);
      if (!current) _rows[id] = {...item, 'suggested_quantity': null, 'stale': true};
      // 넣은 재료만 '있어요'를 미리 고른다. 꺼낸 재료는 남았는지 부모가 고른다.
      // 판독 뒤 재고가 바뀌었으면 아무것도 미리 고르지 않아 일괄 저장에 들어가지 않는다.
      if (current && item['suggested_present'] == true) _answers[id] = true;
      if (item['counted'] is Map) {
        final total = item['suggested_quantity'];
        _counts[id] = TextEditingController(text: current && total is num ? '${total.toInt()}' : '');
      }
    }
  }

  @override
  void dispose() {
    for (final c in _counts.values) {
      c.dispose();
    }
    super.dispose();
  }

  /// '있어요'로 저장할 개수. 칸이 없거나 비었으면 null(개수 없이 저장).
  Json? _quantity(String id) {
    final value = stockVideoCountInput(_counts[id]?.text ?? '');
    return value == null ? null : {'value': value, 'unit': '개'};
  }

  bool get _countsValid => _counts.entries
      .where((e) => _answers[e.key] == true && e.value.text.trim().isNotEmpty)
      .every((e) => stockVideoCountInput(e.value.text) != null);

  void _add(Json ingredient) {
    final id = ingredient['ingredient_id'] as String;
    setState(() {
      _rows.putIfAbsent(id, () => {'ingredient_id': id, 'name': ingredient['name'], 'direction': null});
      _answers[id] = true;
    });
  }

  Future<Json?> _pick(String title) => showDialog<Json>(
        context: context,
        builder: (_) => _IngredientSearchDialog(api: widget.api, householdId: widget.householdId, title: title),
      );

  /// 영상이 다른 재료로 읽었을 때(예: 순두부를 두부로) 부모가 맞는 재료로 바꾼다.
  /// 센 개수 안내는 남기고, 남은 개수는 바뀐 재료의 재고를 모르므로 직접 적게 한다.
  Future<void> _replace(String oldId) async {
    final old = _rows[oldId];
    if (old == null) return;
    final picked = await _pick('${ingredientLabelOf(old)} 대신 맞는 재료');
    if (!mounted || picked == null) return;
    final id = picked['ingredient_id'] as String;
    if (id == oldId) return;
    if (_rows.containsKey(id)) {
      // 이미 목록에 있는 재료는 부모가 고른 답과 개수를 그대로 두고, 바꾸려던 줄만 뺀다.
      setState(() {
        _rows.remove(oldId);
        _answers.remove(oldId);
        _counts.remove(oldId)?.dispose();
      });
      showToast('${ingredientLabelOf(picked)}은(는) 이미 목록에 있어요. 그 줄에서 확인해 주세요.');
      return;
    }
    setState(() {
      final answer = _answers.remove(oldId);
      _counts.remove(oldId)?.dispose();
      final rows = _rows.entries.toList();
      _rows.clear();
      for (final entry in rows) {
        if (entry.key == oldId) {
          _rows[id] = {
            ...old,
            'ingredient_id': id,
            'name': picked['name'],
            'suggested_quantity': null,
            'seen_as': old['seen_as'] ?? ingredientLabelOf(old),
          };
        } else {
          _rows[entry.key] = entry.value;
        }
      }
      if (answer != null) _answers[id] = answer;
      if (old['counted'] is Map) _counts[id] = TextEditingController();
    });
  }

  Future<void> _addBySearch() async {
    final picked = await _pick('빠진 재료 추가');
    if (mounted && picked != null) _add(picked);
  }

  Future<void> _save() async {
    if (_saving || _answers.isEmpty || !_countsValid) return;
    setState(() => _saving = true);
    var saved = 0;
    final skipped = <String>[];
    for (final entry in _answers.entries.toList()) {
      final id = entry.key;
      try {
        await widget.api.putStock(
          widget.householdId,
          id,
          entry.value,
          widget.registered[id]?['version'] as int? ?? 0,
          quantity: entry.value ? _quantity(id) : null,
        );
        saved++;
      } on ApiException {
        skipped.add(ingredientLabel(id, _rows[id]?['name']));
      }
    }
    if (!mounted) return;
    setState(() => _saving = false);
    showToast(skipped.isEmpty ? '재료 $saved개를 저장했어요.' : '재료 $saved개를 저장했어요. ${skipped.join(', ')}은(는) 저장하지 못했어요.');
    Navigator.of(context).pop(saved > 0);
  }

  Widget _choice(String id, bool present, String label) => ChoiceChip(
        label: Text(label),
        selected: _answers[id] == present,
        onSelected: _saving
            ? null
            : (on) => setState(() => on ? _answers[id] = present : _answers.remove(id)),
      );

  @override
  Widget build(BuildContext context) {
    final review = _list('review');
    final unmatched = _list('unmatched');
    final failed = _list('videos').where((v) => v['status'] != 'ok').length;
    return Scaffold(
      appBar: AppBar(title: const Text('영상에서 넣고 꺼낸 재료')),
      body: ListView(
        padding: const EdgeInsets.fromLTRB(20, 8, 20, 24),
        children: [
          Text('맞는지 확인해 주세요. 저장한 재료만 냉장고 재고에 반영돼요.', style: T.c13m),
          const SizedBox(height: 4),
          Text('영상에서 셀 수 있었던 개수만 채워 둬요. 무게나 신선도는 판단하지 않아요.', style: T.c12m),
          if (failed > 0) ...[
            const SizedBox(height: 8),
            Text('영상 $failed개는 읽지 못했어요.', style: T.c12m),
          ],
          const SizedBox(height: 12),
          if (_rows.isEmpty) const ListTile(title: Text('영상에서 넣거나 꺼낸 재료를 찾지 못했어요')),
          for (final row in _rows.values)
            ListTile(
              contentPadding: EdgeInsets.zero,
              title: Text(ingredientLabelOf(row)),
              subtitle: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                Text(
                  switch (row['direction']) {
                    'in' => '넣었어요',
                    'out' => '꺼냈어요 · 아직 남았는지 골라 주세요',
                    _ => '직접 추가했어요',
                  },
                  style: T.c12m,
                ),
                if (row['stale'] == true)
                  Text('영상을 읽은 뒤 이 재료를 다시 저장했어요. 지금 상태로 골라 주세요', style: T.c12m),
                if (row['seen_as'] != null) Text('영상에서는 ‘${row['seen_as']}’로 보였어요', style: T.c12m),
                if (stockVideoCountText(row) case final count?) Text(count, style: T.c12m),
                if (stockVideoEstimate(row, widget.registered[row['ingredient_id']]) case final hint?)
                  Text(hint, style: T.c12m),
                Wrap(spacing: 8, crossAxisAlignment: WrapCrossAlignment.center, children: [
                  _choice(row['ingredient_id'] as String, true, '있어요'),
                  _choice(row['ingredient_id'] as String, false, '없어요'),
                  TextButton(
                    onPressed: _saving ? null : () => _replace(row['ingredient_id'] as String),
                    child: const Text('다른 재료로 바꾸기'),
                  ),
                ]),
                if (_answers[row['ingredient_id']] == true && _counts[row['ingredient_id']] != null)
                  SizedBox(
                    width: 160,
                    child: TextField(
                      controller: _counts[row['ingredient_id']],
                      enabled: !_saving,
                      keyboardType: TextInputType.number,
                      onChanged: (_) => setState(() {}),
                      decoration: InputDecoration(
                        labelText: '지금 남은 개수',
                        helperText: row['count_check'] == true
                            ? '저장하기 전에 지금 남은 개수를 직접 세어 주세요'
                            : row['suggested_quantity'] == null
                                ? '직접 세어 적어 주세요'
                                : '맞는지 확인해 주세요',
                        helperMaxLines: 2,
                        suffixText: '개',
                        errorText: (_counts[row['ingredient_id']]!.text.trim().isEmpty ||
                                stockVideoCountInput(_counts[row['ingredient_id']]!.text) != null)
                            ? null
                            : '1 이상 숫자로 적어 주세요',
                      ),
                    ),
                  ),
              ]),
            ),
          if (unmatched.isNotEmpty) ...[
            const SizedBox(height: 16),
            const SectionHead('목록에 없는 이름'),
            const SizedBox(height: 4),
            Text('같은 재료가 있으면 눌러서 추가해 주세요.', style: T.c12m),
            for (final item in unmatched)
              ListTile(
                contentPadding: EdgeInsets.zero,
                title: Text('“${item['name']}”'),
                subtitle: ((item['suggestions'] as List?) ?? const []).isEmpty
                    ? const Text('재고 화면에서 재료 이름으로 찾아 주세요')
                    : Wrap(spacing: 8, children: [
                        for (final s in (item['suggestions'] as List).cast<Json>())
                          ActionChip(label: Text(ingredientLabelOf(s)), onPressed: _saving ? null : () => _add(s)),
                      ]),
              ),
          ],
          const SizedBox(height: 8),
          OutlinedButton.icon(
            onPressed: _saving ? null : _addBySearch,
            icon: const Icon(Icons.add),
            label: const Text('빠진 재료 직접 추가'),
          ),
          if (review.isNotEmpty) ...[
            const SizedBox(height: 16),
            const SectionHead('알아보기 어려운 장면'),
            Text('${review.length}개는 무엇을 넣거나 꺼냈는지 확실하지 않아 제외했어요. 필요하면 재고 화면에서 직접 등록해 주세요.', style: T.c12m),
          ],
          const SizedBox(height: 20),
          Btn(
            _answers.isEmpty ? '저장할 재료를 골라 주세요' : '고른 재료 ${_answers.length}개 저장',
            busy: _saving,
            onTap: _answers.isEmpty || _saving || !_countsValid ? null : _save,
          ),
        ],
      ),
    );
  }
}

/// 재료 사전에서 이름으로 찾아 하나를 고른다(재고 화면과 같은 검색 API).
class _IngredientSearchDialog extends StatefulWidget {
  const _IngredientSearchDialog({required this.api, required this.householdId, required this.title});

  final OneEatApi api;
  final String householdId;
  final String title;

  @override
  State<_IngredientSearchDialog> createState() => _IngredientSearchDialogState();
}

class _IngredientSearchDialogState extends State<_IngredientSearchDialog> {
  final _query = TextEditingController();
  Future<List<Json>>? _search;

  @override
  void dispose() {
    _query.dispose();
    super.dispose();
  }

  void _find() {
    final q = _query.text.trim();
    final search = q.isEmpty ? null : widget.api.stockIngredients(widget.householdId, q);
    setState(() {
      _search = search;
    });
  }

  @override
  Widget build(BuildContext context) => AlertDialog(
        title: Text(widget.title),
        content: SizedBox(
          width: 320,
          child: Column(mainAxisSize: MainAxisSize.min, children: [
            TextField(
              controller: _query,
              autofocus: true,
              maxLength: 100,
              textInputAction: TextInputAction.search,
              onSubmitted: (_) => _find(),
              decoration: InputDecoration(
                labelText: '재료 이름',
                counterText: '',
                suffixIcon: IconButton(tooltip: '재료 검색', onPressed: _find, icon: const Icon(Icons.search)),
              ),
            ),
            if (_search != null)
              Flexible(
                child: FutureBuilder<List<Json>>(
                  future: _search,
                  builder: (context, matches) {
                    if (matches.connectionState != ConnectionState.done) return const LinearProgressIndicator();
                    if (matches.hasError) return const ListTile(title: Text('재료를 찾지 못했어요'));
                    if (matches.requireData.isEmpty) return const ListTile(title: Text('일치하는 재료가 없어요'));
                    return ListView(shrinkWrap: true, children: [
                      for (final ingredient in matches.requireData)
                        ListTile(
                          title: Text(ingredientLabelOf(ingredient)),
                          onTap: () => Navigator.pop(context, ingredient),
                        ),
                    ]);
                  },
                ),
              ),
          ]),
        ),
        actions: [TextButton(onPressed: () => Navigator.pop(context), child: const Text('취소'))],
      );
}
