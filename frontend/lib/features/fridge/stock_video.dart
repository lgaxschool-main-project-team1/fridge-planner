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
  bool _saving = false;

  List<Json> _list(String key) => ((widget.result[key] as List?) ?? const []).cast<Json>();

  @override
  void initState() {
    super.initState();
    for (final item in _list('items')) {
      final id = item['ingredient_id'] as String;
      _rows[id] = item;
      // 넣은 재료만 '있어요'를 미리 고른다. 꺼낸 재료는 남았는지 부모가 고른다.
      if (item['suggested_present'] == true) _answers[id] = true;
    }
  }

  void _add(Json ingredient) {
    final id = ingredient['ingredient_id'] as String;
    setState(() {
      _rows.putIfAbsent(id, () => {'ingredient_id': id, 'name': ingredient['name'], 'direction': null});
      _answers[id] = true;
    });
  }

  Future<void> _save() async {
    if (_saving || _answers.isEmpty) return;
    setState(() => _saving = true);
    var saved = 0;
    final skipped = <String>[];
    for (final entry in _answers.entries.toList()) {
      final id = entry.key;
      try {
        await widget.api.putStock(widget.householdId, id, entry.value, widget.registered[id]?['version'] as int? ?? 0);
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
          Text('영상으로는 넣고 꺼낸 것만 봐요. 양이나 신선도는 판단하지 않아요.', style: T.c12m),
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
                Wrap(spacing: 8, children: [
                  _choice(row['ingredient_id'] as String, true, '있어요'),
                  _choice(row['ingredient_id'] as String, false, '없어요'),
                ]),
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
          if (review.isNotEmpty) ...[
            const SizedBox(height: 16),
            const SectionHead('알아보기 어려운 장면'),
            Text('${review.length}개는 무엇을 넣거나 꺼냈는지 확실하지 않아 제외했어요. 필요하면 재고 화면에서 직접 등록해 주세요.', style: T.c12m),
          ],
          const SizedBox(height: 20),
          Btn(
            _answers.isEmpty ? '저장할 재료를 골라 주세요' : '고른 재료 ${_answers.length}개 저장',
            busy: _saving,
            onTap: _answers.isEmpty || _saving ? null : _save,
          ),
        ],
      ),
    );
  }
}
