import 'package:flutter/material.dart';

import '../../core/api.dart';
import '../../core/theme.dart';
import '../../core/widgets.dart';
import '../../data/ingredient_names.dart';
import '../../data/models.dart';
import '../../data/oneeat_api.dart';
import '../../data/stock_check.dart';
import '../dinner/photo_picker.dart';
import '../family/allergen_catalog.dart';
import 'stock_scan.dart';
import 'stock_video.dart';

/// '냉장고 사진으로 등록'(A0, #370) 노출 여부. 12/14 제출 시연에서는 끈다(#352, #338 38쪽).
/// 격리 확인 때만 `--dart-define=ONEEAT_STOCK_SCAN=true`로 켜고 서버도 `ONEEAT_STOCK_SCAN=on`이어야 한다.
/// 테스트에서는 이 값을 바꿔 확인한다.
bool showStockScan = const bool.fromEnvironment('ONEEAT_STOCK_SCAN');

/// '냉장고 영상 가져오기'(#125 (가)) 노출 여부. 서버도 `ONEEAT_STOCK_VIDEO=on`이어야 한다.
/// 격리 확인 때 `--dart-define=ONEEAT_STOCK_VIDEO=true`로 켠다. 테스트에서는 이 값을 바꿔 확인한다.
bool showStockVideo = const bool.fromEnvironment('ONEEAT_STOCK_VIDEO');

/// 재고 화면을 열 때 바로 시작할 일: 사진 등록(냉장고 사진 찍기) 또는 직접 추가(재료 이름 입력)
enum StockStart { none, photo, manual }

class StockScreen extends StatefulWidget {
  const StockScreen({
    super.key,
    required this.api,
    required this.householdId,
    this.start = StockStart.none,
  });

  final OneEatApi api;
  final String householdId;
  final StockStart start;

  @override
  State<StockScreen> createState() => _StockScreenState();
}

class _StockScreenState extends State<StockScreen> {
  final _query = TextEditingController();
  late Future<List<Json>> _stock;
  Future<List<Json>>? _search;
  bool _saving = false;
  bool _scanning = false;
  String? _pendingScanJob; // 제한 시간 안에 끝나지 않은 사진 인식 작업
  bool _importing = false;
  String? _pendingVideoJob; // 제한 시간 안에 끝나지 않은 영상 판독 작업
  bool _autoStarted = false; // 사진 등록은 처음 한 번만 자동으로 연다

  @override
  void initState() {
    super.initState();
    _stock = widget.api.stock(widget.householdId);
  }

  @override
  void dispose() {
    _query.dispose();
    super.dispose();
  }

  void _reload() {
    final stock = widget.api.stock(widget.householdId);
    setState(() {
      _stock = stock;
    });
  }

  void _findIngredients() {
    final query = _query.text.trim();
    FocusScope.of(context).unfocus();
    setState(() {
      _search = query.isEmpty
          ? null
          : widget.api.stockIngredients(widget.householdId, query);
    });
  }

  Future<void> _mark(Json ingredient, bool present, {Json? quantity}) async {
    if (_saving) return;
    final id = ingredient['ingredient_id'] as String;
    final name = ingredientLabelOf(ingredient);
    setState(() => _saving = true);
    try {
      await widget.api.putStock(
        widget.householdId,
        id,
        present,
        ingredient['version'] as int? ?? 0,
        quantity: quantity,
      );
      if (!mounted) return;
      _query.clear();
      setState(() => _search = null);
      _reload();
      _notify('$name 재고를 저장했어요.');
    } on ApiException catch (error) {
      if (!mounted) return;
      if (error.code == 'VERSION_CONFLICT') {
        _reload();
        _notify('다른 곳에서 먼저 바뀌었어요. 다시 확인해 주세요.');
      } else {
        _notify(error.userMessage);
      }
    } finally {
      if (mounted) setState(() => _saving = false);
    }
  }

  Future<void> _editQuantity(Json ingredient) async {
    final quantity = await showDialog<Json>(
      context: context,
      builder: (_) => _QuantityDialog(ingredient: ingredient),
    );
    if (mounted && quantity != null) {
      await _mark(ingredient, true, quantity: quantity);
    }
  }

  Widget _actions(Json ingredient) {
    final name = ingredientLabelOf(ingredient);
    final estimatedEmpty =
        ingredient['state'] == 'estimated' && ingredient['quantity'] == 0;
    return Column(
      mainAxisSize: MainAxisSize.min,
      crossAxisAlignment: CrossAxisAlignment.end,
      children: [
        Row(
          mainAxisSize: MainAxisSize.min,
          children: [
            for (final (present, label) in [(true, '있어요'), (false, '없어요')])
              Padding(
                padding: EdgeInsets.only(left: present ? 0 : 6),
                child: Tooltip(
                  message: '$name $label',
                  child: ChoiceChip(
                    label: Text(label),
                    showCheckmark: false,
                    backgroundColor: const Color(0xFFEEF0F3),
                    selectedColor: const Color(0xFFFF4237),
                    labelStyle: T
                        .s(
                          14,
                          18,
                          w: FontWeight.w700,
                          c: !estimatedEmpty && ingredient['present'] == present
                              ? Colors.white
                              : C.sub,
                        )
                        .copyWith(
                          fontFamily: Theme.of(context)
                              .textTheme
                              .bodyMedium
                              ?.fontFamily,
                        ),
                    shape: const StadiumBorder(),
                    side: BorderSide.none,
                    padding: const EdgeInsets.symmetric(
                      horizontal: 8,
                      vertical: 6,
                    ),
                    selected:
                        !estimatedEmpty && ingredient['present'] == present,
                    onSelected: _saving
                        ? null
                        : (_) => estimatedEmpty && present
                              ? _editQuantity(ingredient)
                              : _mark(ingredient, present),
                  ),
                ),
              ),
          ],
        ),
        TextButton(
          style: TextButton.styleFrom(
            foregroundColor: C.mute,
            textStyle: T.s(12, 17, w: FontWeight.w700).copyWith(
              fontFamily: Theme.of(context).textTheme.bodyMedium?.fontFamily,
            ),
            padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 6),
          ),
          onPressed: _saving ? null : () => _editQuantity(ingredient),
          child: const Text('양 기록'),
        ),
      ],
    );
  }

  /// 장식용 그림만 고른다. 재료 ID·알레르기·재고 상태 판정에는 사용하지 않는다.
  Widget _ingredientIcon(String name) {
    final normalized = name.replaceAll(' ', '');
    const aliases = {
      '달걀': 'egg',
      '계란': 'egg',
      '두부': 'soy',
      '콩나물': 'soy',
      '쇠고기': 'beef',
      '삼겹살': 'pork',
      '목살': 'pork',
      '양파': 'garlic',
      '대파': 'fennel',
      '애호박': 'pumpkin',
      '브로콜리': 'parsley',
    };
    String? asset;
    var length = 0;
    for (final item in allergenItems) {
      final key = item.value.replaceAll(' ', '');
      if (key.isNotEmpty && key.length > length && normalized.contains(key)) {
        asset = item.asset;
        length = key.length;
      }
    }
    for (final entry in aliases.entries) {
      if (entry.key.length > length && normalized.contains(entry.key)) {
        asset = 'assets/allergens/${entry.value}.webp';
        length = entry.key.length;
      }
    }
    const fallback = Icon(Icons.kitchen_outlined, color: C.mute, size: 30);
    return ExcludeSemantics(
      child: SizedBox.square(
        dimension: 36,
        child: asset == null
            ? fallback
            : Image.asset(
                asset,
                fit: BoxFit.contain,
                errorBuilder: (_, _, _) => fallback,
              ),
      ),
    );
  }

  Widget _ingredientCard({
    required String name,
    required Json ingredient,
    Widget? details,
  }) => Padding(
    padding: const EdgeInsets.only(top: 10),
    child: Material(
      color: Colors.white,
      shape: RoundedRectangleBorder(
        borderRadius: BorderRadius.circular(20),
        side: const BorderSide(color: Color(0xFFEEEFF1)),
      ),
      child: Padding(
        padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 16),
        child: LayoutBuilder(
          builder: (context, constraints) {
            final info = Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Row(
                  children: [
                    _ingredientIcon(name),
                    const SizedBox(width: 8),
                    Expanded(
                      child: Text(name, style: T.s(16, 22, w: FontWeight.w700)),
                    ),
                  ],
                ),
                if (details != null) ...[const SizedBox(height: 8), details],
              ],
            );
            if (constraints.maxWidth < 280 ||
                MediaQuery.textScalerOf(context).scale(14) > 19) {
              return Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  info,
                  const SizedBox(height: 8),
                  Align(
                    alignment: Alignment.centerRight,
                    child: _actions(ingredient),
                  ),
                ],
              );
            }
            return Row(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Expanded(child: info),
                const SizedBox(width: 8),
                _actions(ingredient),
              ],
            );
          },
        ),
      ),
    ),
  );

  /// 냉장고 사진 1장 → 재료 제안 → 부모가 고른 재료만 등록(#329).
  Future<void> _scan(Map<String, Json> registered) async {
    if (_saving || _scanning) return;
    final file = await pickPhoto(
      context,
      note: '냉장고 안이 잘 보이게 찍어 주세요. 사람 얼굴은 나오지 않게 해 주세요.',
    );
    if (file == null || !mounted) return;
    await _runScan(
      registered,
      () => scanFridgePhoto(widget.api, widget.householdId, file),
    );
  }

  /// 오래 걸린 사진 인식 작업의 결과를 같은 작업으로 다시 확인한다(새 Vision 호출 없음).
  Future<void> _resumeScan(Map<String, Json> registered) async {
    final jobId = _pendingScanJob;
    if (jobId == null || _saving || _scanning) return;
    await _runScan(
      registered,
      () => waitStockScan(widget.api, widget.householdId, jobId),
    );
  }

  Future<void> _runScan(
    Map<String, Json> registered,
    Future<Json> Function() scan,
  ) async {
    setState(() => _scanning = true);
    Json result;
    try {
      result = await scan();
    } on ApiException catch (error) {
      if (mounted) {
        setState(() => _scanning = false);
        _notify(error.userMessage);
      }
      return;
    }
    if (!mounted) return;
    setState(() {
      _scanning = false;
      _pendingScanJob = result['status'] == 'pending'
          ? result['job_id'] as String?
          : null;
    });
    if (result['status'] != 'ok') {
      _notify(stockScanProblem(result));
      return;
    }
    final saved = await Navigator.of(context).push<bool>(
      MaterialPageRoute(
        builder: (_) => StockScanReviewScreen(
          api: widget.api,
          householdId: widget.householdId,
          result: result,
          registered: registered,
        ),
      ),
    );
    if (mounted && saved == true) _reload();
  }

  /// 냉장고 영상 여러 개 → 넣고 꺼낸 재료 제안 → 부모가 고른 재료만 저장(#125 (가)).
  Future<void> _importVideos(Map<String, Json> registered) async {
    if (_busy) return;
    final files = await pickFridgeVideos();
    if (files.isEmpty || !mounted) return;
    final approved = await showDialog<bool>(
      context: context,
      builder: (context) => AlertDialog(
        scrollable: true,
        title: const Text('냉장고 영상 분석에 동의하시나요?'),
        content: const Text(
          '선택한 영상 원본은 비공개 저장소에 올려요. 소리와 얼굴이 감지된 장면을 제외한 영상은 '
          '재료의 반입·반출 판독을 위해 Google Gemini에 전송해요. '
          '이때 영상에 나오지 않은 재료를 포함해 재고에 등록된 재료 이름도 함께 보내요. 양은 보내지 않아요. '
          '부모가 저장한 항목만 재고에 반영돼요. 원본은 분석 후 삭제를 시도하고, '
          '남은 원본에는 업로드 후 1일 만료 정책이 적용돼요.',
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(context, false),
            child: const Text('취소'),
          ),
          FilledButton(
            onPressed: () => Navigator.pop(context, true),
            child: const Text('동의하고 분석하기'),
          ),
        ],
      ),
    );
    if (!mounted || approved != true) return;
    await _runVideos(
      registered,
      () => importFridgeVideos(widget.api, widget.householdId, files),
    );
  }

  Future<void> _resumeVideos(Map<String, Json> registered) async {
    final jobId = _pendingVideoJob;
    if (jobId == null || _busy) return;
    await _runVideos(
      registered,
      () => waitStockScan(widget.api, widget.householdId, jobId, maxPolls: 150),
    );
  }

  Future<void> _runVideos(
    Map<String, Json> registered,
    Future<Json> Function() read,
  ) async {
    setState(() => _importing = true);
    Json result;
    try {
      result = await read();
    } on ApiException catch (error) {
      if (mounted) {
        setState(() => _importing = false);
        _notify(error.userMessage);
      }
      return;
    }
    if (!mounted) return;
    setState(() {
      _importing = false;
      _pendingVideoJob = result['status'] == 'pending'
          ? result['job_id'] as String?
          : null;
    });
    if (result['status'] != 'ok') {
      _notify(stockVideoProblem(result));
      return;
    }
    final saved = await Navigator.of(context).push<bool>(
      MaterialPageRoute(
        builder: (_) => StockVideoReviewScreen(
          api: widget.api,
          householdId: widget.householdId,
          result: result,
          registered: registered,
        ),
      ),
    );
    if (mounted && saved == true) _reload();
  }

  bool get _busy => _saving || _scanning || _importing;

  void _notify(String message) {
    ScaffoldMessenger.of(context)
      ..removeCurrentSnackBar()
      ..showSnackBar(SnackBar(content: Text(message)));
  }

  @override
  Widget build(BuildContext context) => Scaffold(
    backgroundColor: const Color(0xFFFAF8F6),
    appBar: AppBar(
      title: Text('냉장고 재고', style: T.s(20, 28, w: FontWeight.w700)),
      centerTitle: true,
      backgroundColor: const Color(0xFFFAF8F6),
      surfaceTintColor: Colors.transparent,
      scrolledUnderElevation: 0,
    ),
    body: FutureBuilder<List<Json>>(
      future: _stock,
      builder: (context, snapshot) {
        if (snapshot.connectionState != ConnectionState.done) {
          return const Center(child: CircularProgressIndicator());
        }
        if (snapshot.hasError) {
          return ListView(
            padding: const EdgeInsets.all(20),
            children: [
              NoticeCard(
                title: '등록 재고를 불러오지 못했어요',
                action: '다시 시도',
                onAction: _reload,
              ),
            ],
          );
        }
        final items = snapshot.requireData;
        final registered = {
          for (final item in items) item['ingredient_id'] as String: item,
        };
        if (widget.start == StockStart.photo &&
            showStockScan &&
            !_autoStarted) {
          _autoStarted = true;
          WidgetsBinding.instance.addPostFrameCallback((_) {
            if (mounted) _scan(registered);
          });
        }
        return ListView(
          padding: const EdgeInsets.all(20),
          children: [
            if (showStockVideo) ...[
              CardBox(
                color: const Color(0xFFFFE9E3),
                radius: 24,
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Row(
                      children: [
                        Expanded(child: Text('냉장고 영상 가져오기', style: T.t18)),
                        const SourceBadge(SourceKind.pending, text: 'LG 연계 제안'),
                      ],
                    ),
                    const SizedBox(height: 4),
                    Text(
                      '냉장고에 넣고 꺼내는 영상을 골라 주세요(최대 5개, 30초 이내). 넣은 재료와 꺼낸 재료를 찾아 드려요.',
                      style: T.c13m,
                    ),
                    const SizedBox(height: 4),
                    Text(
                      '냉장고에 카메라가 있다면 영상이 자동으로 들어와 이 버튼은 필요 없어요. 지금은 휴대폰 영상으로 보여 드려요.',
                      style: T.c12m,
                    ),
                    const SizedBox(height: 12),
                    Btn(
                      _importing ? '영상에서 재료를 찾고 있어요' : '냉장고 영상 가져오기',
                      busy: _importing,
                      height: 48,
                      fontSize: 15,
                      radius: 14,
                      color: const Color(0xFFF2564B),
                      onTap: _busy ? null : () => _importVideos(registered),
                    ),
                    if (_pendingVideoJob != null && !_importing)
                      TextButton.icon(
                        onPressed: _busy
                            ? null
                            : () => _resumeVideos(registered),
                        icon: const Icon(Icons.refresh),
                        label: const Text('영상 결과 다시 보기'),
                      ),
                  ],
                ),
              ),
              const SizedBox(height: 12),
            ],
            if (showStockScan) ...[
              OutlinedButton.icon(
                style: OutlinedButton.styleFrom(
                  foregroundColor: const Color(0xFFAD554B),
                  backgroundColor: Colors.white,
                  minimumSize: const Size.fromHeight(46),
                  side: const BorderSide(color: Color(0xFFE4C8C1)),
                  shape: RoundedRectangleBorder(
                    borderRadius: BorderRadius.circular(14),
                  ),
                ),
                onPressed: _busy ? null : () => _scan(registered),
                icon: _scanning
                    ? const SizedBox(
                        width: 18,
                        height: 18,
                        child: CircularProgressIndicator(strokeWidth: 2),
                      )
                    : const Icon(Icons.photo_camera_outlined),
                label: Text(_scanning ? '사진에서 재료를 찾고 있어요' : '냉장고 사진으로 등록'),
              ),
              if (_pendingScanJob != null && !_scanning)
                TextButton.icon(
                  onPressed: _busy ? null : () => _resumeScan(registered),
                  icon: const Icon(Icons.refresh),
                  label: const Text('사진 결과 다시 보기'),
                ),
              const SizedBox(height: 4),
              Text('필요할 때 사진으로 재료를 추가할 수 있어요. 고른 재료만 저장돼요.', style: T.c12m),
              const SizedBox(height: 12),
            ],
            TextField(
              controller: _query,
              maxLength: 100,
              enabled: !_saving,
              autofocus: widget.start == StockStart.manual,
              textInputAction: TextInputAction.search,
              onSubmitted: (_) => _findIngredients(),
              decoration: InputDecoration(
                labelText: '등록할 재료 이름',
                counterText: '',
                filled: true,
                fillColor: Colors.white,
                contentPadding: const EdgeInsets.symmetric(
                  horizontal: 16,
                  vertical: 16,
                ),
                border: OutlineInputBorder(
                  borderRadius: BorderRadius.circular(16),
                  borderSide: const BorderSide(color: Color(0xFFE8E6E3)),
                ),
                enabledBorder: OutlineInputBorder(
                  borderRadius: BorderRadius.circular(16),
                  borderSide: const BorderSide(color: Color(0xFFE8E6E3)),
                ),
                focusedBorder: OutlineInputBorder(
                  borderRadius: BorderRadius.circular(16),
                  borderSide: const BorderSide(
                    color: Color(0xFFF2564B),
                    width: 1.5,
                  ),
                ),
                suffixIcon: IconButton(
                  tooltip: '재료 검색',
                  onPressed: _saving ? null : _findIngredients,
                  icon: const Icon(Icons.search),
                ),
              ),
            ),
            if (_search != null)
              FutureBuilder<List<Json>>(
                future: _search,
                builder: (context, matches) {
                  if (matches.connectionState != ConnectionState.done) {
                    return const LinearProgressIndicator();
                  }
                  if (matches.hasError) {
                    return NoticeCard(
                      title: '재료를 찾지 못했어요',
                      action: '다시 시도',
                      onAction: _findIngredients,
                    );
                  }
                  if (matches.requireData.isEmpty) {
                    return const ListTile(title: Text('일치하는 재료가 없어요'));
                  }
                  return Column(
                    children: [
                      for (final ingredient in matches.requireData)
                        _ingredientCard(
                          name: ingredientLabelOf(ingredient),
                          ingredient:
                              registered[ingredient['ingredient_id']] ??
                              ingredient,
                        ),
                    ],
                  );
                },
              ),
            const SizedBox(height: 20),
            const SectionHead('등록한 재료'),
            if (_saving) const LinearProgressIndicator(),
            if (items.isEmpty) const ListTile(title: Text('등록한 재료가 없어요')),
            for (final item in items)
              _ingredientCard(
                name: ingredientLabelOf(item),
                ingredient: item,
                details: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(
                      [
                        if (StockInfo.from(item)?.checkedAt
                            case final checkedAt?)
                          '${stockWhen(checkedAt, DateTime.now())} 확인',
                        if (item['state'] == 'stale') '다시 확인 필요',
                      ].join(' · '),
                      style: T.c13m,
                    ),
                    if (stockQuantityText(
                          item['quantity'],
                          item['quantity_unit'],
                        )
                        case final amount?)
                      Text(
                        item['quantity_estimated'] == true ||
                                item['state'] == 'estimated'
                            ? '예상 잔량 $amount'
                            : '등록 수량 $amount',
                        style: T.c13m,
                      ),
                    if (item['state'] == 'estimated' && item['quantity'] == 0)
                      const Text('다 썼나요? 남아 있다면 수량을 다시 적어 주세요.'),
                  ],
                ),
              ),
          ],
        );
      },
    ),
  );
}

class _QuantityDialog extends StatefulWidget {
  const _QuantityDialog({required this.ingredient});
  final Json ingredient;

  @override
  State<_QuantityDialog> createState() => _QuantityDialogState();
}

class _QuantityDialogState extends State<_QuantityDialog> {
  final _input = TextEditingController();
  late String _unit;

  @override
  void initState() {
    super.initState();
    _unit = widget.ingredient['quantity_unit'] == '개' ? '개' : 'g';
  }

  @override
  void dispose() {
    _input.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final raw = _input.text.trim();
    final value = num.tryParse(raw);
    final pattern = _unit == '개'
        ? r'^[0-9]{1,10}$'
        : r'^[0-9]{1,10}(\.[0-9]{1,2})?$';
    final valid = value != null && value > 0 && RegExp(pattern).hasMatch(raw);
    return AlertDialog(
      title: Text('${ingredientLabelOf(widget.ingredient)} 남은 양'),
      content: Column(
        mainAxisSize: MainAxisSize.min,
        children: [
          TextField(
            controller: _input,
            keyboardType: const TextInputType.numberWithOptions(decimal: true),
            onChanged: (_) => setState(() {}),
            decoration: const InputDecoration(labelText: '직접 확인한 양'),
          ),
          const SizedBox(height: 12),
          SegmentedButton<String>(
            segments: const [
              ButtonSegment(value: 'g', label: Text('그램')),
              ButtonSegment(value: '개', label: Text('개수')),
            ],
            selected: {_unit},
            onSelectionChanged: (selection) =>
                setState(() => _unit = selection.single),
          ),
        ],
      ),
      actions: [
        TextButton(
          onPressed: () => Navigator.pop(context),
          child: const Text('취소'),
        ),
        FilledButton(
          onPressed: valid
              ? () => Navigator.pop(context, {'unit': _unit, 'value': value})
              : null,
          child: const Text('남은 양 저장'),
        ),
      ],
    );
  }
}
