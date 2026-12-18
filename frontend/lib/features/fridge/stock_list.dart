import 'package:flutter/foundation.dart';

import '../../core/api.dart';
import '../../data/models.dart';
import '../../data/oneeat_api.dart';

/// 냉장고 탭과 코치마크가 함께 보는 등록 재고 목록(부모만 조회할 수 있다).
class StockList extends ChangeNotifier {
  StockList(this.api, this.householdId);
  final OneEatApi api;
  final String householdId;

  List<Json>? items;
  ApiException? error;
  bool loading = false;
  bool _disposed = false;

  /// '있어요'로 등록한 재료
  List<Json> get present => [for (final i in items ?? const <Json>[]) if (i['present'] == true) i];

  Future<void> load() async {
    if (loading) return;
    loading = true;
    error = null;
    _notify();
    try {
      items = await api.stock(householdId);
    } on ApiException catch (e) {
      error = e;
    }
    loading = false;
    _notify();
  }

  void _notify() {
    if (!_disposed) notifyListeners();
  }

  @override
  void dispose() {
    _disposed = true;
    super.dispose();
  }
}
