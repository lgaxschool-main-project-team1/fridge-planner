import 'package:flutter/material.dart';

import '../../core/api.dart';
import '../../core/widgets.dart';
import '../../data/ingredient_names.dart';
import '../../data/models.dart';
import '../../data/oneeat_api.dart';
import '../../data/stock_check.dart';

class RecipeStockUseCard extends StatefulWidget {
  const RecipeStockUseCard({
    super.key,
    required this.api,
    required this.householdId,
    required this.plan,
    this.onApplied,
  });

  final OneEatApi api;
  final String householdId;
  final DinnerPlanDetail plan;

  /// 사용량을 재고에 반영한 뒤(냉장고 탭 목록을 새로 받는다)
  final VoidCallback? onApplied;

  @override
  State<RecipeStockUseCard> createState() => _RecipeStockUseCardState();
}

class _RecipeStockUseCardState extends State<RecipeStockUseCard> {
  Json? _receipt;
  String? _error;
  bool _busy = true;
  bool _readFailed = false;

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load({bool apply = false}) async {
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      final receipt = apply
          ? await widget.api.confirmRecipeStockUse(
              widget.householdId,
              widget.plan.planId,
            )
          : await widget.api.recipeStockUse(
              widget.householdId,
              widget.plan.planId,
            );
      if (apply) widget.onApplied?.call();
      if (!mounted) return;
      setState(() {
        _receipt = receipt;
        _readFailed = false;
      });
    } on ApiException catch (error) {
      if (!mounted) return;
      setState(() {
        _error = error.userMessage;
        _readFailed = !apply;
      });
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final deductions = (_receipt?['deductions'] as List? ?? const [])
        .cast<Json>();
    if (_busy) return const LinearProgressIndicator();
    if (deductions.isNotEmpty) {
      final names = {
        for (final i in widget.plan.ingredients ?? <PlanIngredient>[])
          i.id: i.name,
      };
      return NoticeCard(
        title: '조리 사용량을 재고에 반영했어요',
        body: [
          for (final row in deductions)
            '${names[row['ingredient_id']] ?? ingredientLabel(row['ingredient_id'])} · 예상 잔량 ${stockQuantityText(row['remaining'], row['unit'])}',
        ].join('\n'),
      );
    }
    return NoticeCard(
      title: '레시피만큼 사용했나요?',
      body:
          _error ??
          (_receipt == null
              ? '미리 양을 기록해 둔 재료만 차감해요. 새로 사서 바로 쓴 재료는 남은 양만 냉장고에 기록할 수 있어요.'
              : '차감할 수 있는 재고가 없어요. 새로 사서 쓰고 남았다면 남은 양만 냉장고에 기록해 주세요.'),
      action: _readFailed
          ? '다시 조회'
          : _receipt == null
          ? '레시피대로 사용했어요'
          : null,
      onAction: _readFailed
          ? _load
          : _receipt == null
          ? () => _load(apply: true)
          : null,
    );
  }
}
