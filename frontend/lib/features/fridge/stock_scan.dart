import 'dart:io';

import 'package:flutter/material.dart';

import '../../core/api.dart';
import '../../core/theme.dart';
import '../../core/widgets.dart';
import '../../data/ingredient_names.dart';
import '../../data/models.dart';
import '../../data/oneeat_api.dart';

/// 냉장고 사진 1장 → 서버가 보이는 재료 이름을 제안(#329) → 부모가 고른 재료만 저장.
/// 사진의 판독은 제안일 뿐이고, 등록 재고는 부모가 '저장'을 누를 때만 바뀐다.

/// 사진을 올리고 제안 작업이 끝날 때까지 기다린다. 끝나면 작업 결과(`result`)를 돌려준다.
Future<Json> scanFridgePhoto(
  OneEatApi api,
  String householdId,
  File file, {
  Duration interval = const Duration(seconds: 2),
  int maxPolls = 60,
}) async {
  final size = await file.length();
  final imageId = await api.uploadImage(
    householdId,
    type: 'fridge',
    file: file,
    action: 'stock-scan-photo:$householdId:${file.path}:$size',
  );
  final jobId = await api.startStockScan(householdId, imageId);
  return waitStockScan(api, householdId, jobId, interval: interval, maxPolls: maxPolls);
}

/// 제안 작업 결과를 기다린다. 제한 시간 안에 끝나지 않으면 작업을 버리지 않고
/// `{status: pending, job_id}`를 돌려줘, 같은 작업의 결과를 나중에 다시 볼 수 있게 한다.
Future<Json> waitStockScan(
  OneEatApi api,
  String householdId,
  String jobId, {
  Duration interval = const Duration(seconds: 2),
  int maxPolls = 60,
}) async {
  for (var i = 0; i < maxPolls; i++) {
    final job = await api.job(householdId, jobId);
    if (job.finished) {
      final result = job.result;
      if (job.status != 'completed' || result == null) {
        return {'status': 'unavailable', 'reason': 'job_failed'};
      }
      return result;
    }
    await Future<void>.delayed(interval);
  }
  return {'status': 'pending', 'job_id': jobId};
}

/// 제안 작업이 재료 목록을 주지 못했을 때의 안내.
String stockScanProblem(Json result) {
  final reason = result['reason'];
  if (result['status'] == 'pending') {
    return '사진 확인이 오래 걸리고 있어요. 잠시 뒤 ‘사진 결과 다시 보기’를 눌러 주세요.';
  }
  if (result['status'] == 'retake') {
    return switch (reason) {
      'face_detected' => '얼굴이 나오지 않게 냉장고 안만 다시 찍어 주세요.',
      'image_lighting' => '밝은 곳에서 빛 반사를 피해 다시 찍어 주세요.',
      'image_blurry' => '초점을 맞춰 다시 찍어 주세요.',
      'image_too_small' || 'image_too_large' => '다른 사진으로 다시 시도해 주세요.',
      _ => '냉장고 안이 잘 보이게 다시 찍어 주세요.',
    };
  }
  if (reason == 'vision_unavailable') {
    return '지금은 사진으로 재료를 읽을 수 없어요. 재료 이름으로 직접 등록해 주세요.';
  }
  return '사진을 읽지 못했어요. 잠시 뒤 다시 시도하거나 직접 등록해 주세요.';
}

class StockScanReviewScreen extends StatefulWidget {
  const StockScanReviewScreen({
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
  State<StockScanReviewScreen> createState() => _StockScanReviewScreenState();
}

class _StockScanReviewScreenState extends State<StockScanReviewScreen> {
  final _query = TextEditingController();
  final _rows = <String, Json>{}; // ingredient_id → {ingredient_id, name, note}
  final _picked = <String>{};
  Future<List<Json>>? _search;
  bool _saving = false;

  List<Json> get _unmatched => ((widget.result['unmatched'] as List?) ?? const []).cast<Json>();

  @override
  void initState() {
    super.initState();
    for (final item in ((widget.result['recognized'] as List?) ?? const []).cast<Json>()) {
      final id = item['ingredient_id'] as String;
      final sure = item['status'] == 'confirmed';
      _rows[id] = {'ingredient_id': id, 'name': item['name'], 'note': sure ? null : '확실하지 않아요'};
      if (sure) _picked.add(id); // 불확실한 재료는 부모가 직접 골라야 등록된다.
    }
  }

  @override
  void dispose() {
    _query.dispose();
    super.dispose();
  }

  void _add(Json ingredient, {String? note}) {
    final id = ingredient['ingredient_id'] as String;
    setState(() {
      _rows.putIfAbsent(id, () => {'ingredient_id': id, 'name': ingredient['name'], 'note': note});
      _picked.add(id);
      _search = null;
    });
    _query.clear();
  }

  void _find() {
    final q = _query.text.trim();
    FocusScope.of(context).unfocus();
    setState(() => _search = q.isEmpty ? null : widget.api.stockIngredients(widget.householdId, q));
  }

  Future<void> _save() async {
    if (_saving || _picked.isEmpty) return;
    setState(() => _saving = true);
    var saved = 0;
    final skipped = <String>[];
    for (final id in _picked.toList()) {
      final name = ingredientLabel(id, _rows[id]?['name']);
      try {
        await widget.api.putStock(widget.householdId, id, true, widget.registered[id]?['version'] as int? ?? 0);
        saved++;
      } on ApiException {
        skipped.add(name);
      }
    }
    if (!mounted) return;
    setState(() => _saving = false);
    showToast(skipped.isEmpty ? '재료 $saved개를 등록했어요.' : '재료 $saved개를 등록했어요. ${skipped.join(', ')}은(는) 저장하지 못했어요.');
    Navigator.of(context).pop(saved > 0);
  }

  @override
  Widget build(BuildContext context) {
    final unmatched = _unmatched;
    return Scaffold(
      appBar: AppBar(title: const Text('사진에서 보인 재료')),
      body: ListView(
        padding: const EdgeInsets.fromLTRB(20, 8, 20, 24),
        children: [
          Text('맞는 재료만 골라 주세요. 저장한 재료만 냉장고 재고에 등록돼요.', style: T.c13m),
          const SizedBox(height: 4),
          Text('사진으로는 있는지만 봐요. 양이나 신선도는 판단하지 않아요.', style: T.c12m),
          const SizedBox(height: 12),
          if (_rows.isEmpty) const ListTile(title: Text('사진에서 등록할 수 있는 재료를 찾지 못했어요')),
          for (final row in _rows.values)
            CheckboxListTile(
              value: _picked.contains(row['ingredient_id']),
              onChanged: _saving
                  ? null
                  : (on) => setState(
                      () => on == true
                          ? _picked.add(row['ingredient_id'] as String)
                          : _picked.remove(row['ingredient_id']),
                    ),
              title: Text(ingredientLabelOf(row)),
              subtitle: row['note'] == null ? null : Text(row['note'] as String),
              controlAffinity: ListTileControlAffinity.leading,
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
                    ? const Text('아래에서 재료 이름으로 찾아 주세요')
                    : Wrap(
                        spacing: 8,
                        children: [
                          for (final s in (item['suggestions'] as List).cast<Json>())
                            ActionChip(
                              label: Text(ingredientLabelOf(s)),
                              onPressed: _saving ? null : () => _add(s, note: '“${item['name']}”로 보였어요'),
                            ),
                        ],
                      ),
              ),
          ],
          const SizedBox(height: 16),
          const SectionHead('재료 직접 추가'),
          TextField(
            controller: _query,
            maxLength: 100,
            enabled: !_saving,
            textInputAction: TextInputAction.search,
            onSubmitted: (_) => _find(),
            decoration: InputDecoration(
              labelText: '추가할 재료 이름',
              counterText: '',
              suffixIcon: IconButton(
                tooltip: '재료 검색',
                onPressed: _saving ? null : _find,
                icon: const Icon(Icons.search),
              ),
            ),
          ),
          if (_search != null)
            FutureBuilder<List<Json>>(
              future: _search,
              builder: (context, matches) {
                if (matches.connectionState != ConnectionState.done) return const LinearProgressIndicator();
                if (matches.hasError) return const ListTile(title: Text('재료를 찾지 못했어요'));
                if (matches.requireData.isEmpty) return const ListTile(title: Text('일치하는 재료가 없어요'));
                return Column(
                  children: [
                    for (final ingredient in matches.requireData)
                      ListTile(
                        title: Text(ingredientLabelOf(ingredient)),
                        trailing: const Icon(Icons.add),
                        onTap: _saving ? null : () => _add(ingredient),
                      ),
                  ],
                );
              },
            ),
          const SizedBox(height: 20),
          Btn(
            _picked.isEmpty ? '등록할 재료를 골라 주세요' : '고른 재료 ${_picked.length}개 등록',
            busy: _saving,
            onTap: _picked.isEmpty || _saving ? null : _save,
          ),
        ],
      ),
    );
  }
}
