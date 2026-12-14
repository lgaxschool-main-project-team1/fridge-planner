// 등록 재고를 먼저 쓰는 재료 확인(#331, 서버 #329·#330).
// R2·R6과 합의한 형식안(#331 댓글, #329·#330 답) 기준이며 08 명세 확정 전이다.
// 필드 이름이 바뀌면 이 파일만 고친다. 서버가 새 필드를 보내지 않으면 모두 비어 있어 기존 화면과 같다.
//
// confirm_ingredients 대기의 확장 필드:
// - known[]: 최근(서버 기준) 부모가 '있음'으로 등록한 재료. 표시만 하고 응답에 넣지 않는다.
// - items[].stock: 묻는 재료의 등록 근거 {state, origin, checked_at, present?}. 오래된 확인·사진 관측·최근 '없음' 등록.
// - stock_status: ok | empty | unavailable. 조회 실패·빈 재고여도 사진 없이 진행한다.
// - photo_option: true면 사진 확인을 보조 버튼으로 연다. 응답은 {"use_photo": true} 하나만 보낸다(R2 #330).
import 'models.dart';

/// 재료 한 개의 등록 근거. 앱은 서버가 정한 [state]를 그대로 쓰고 유효 시간을 계산하지 않는다(R6 #329).
class StockInfo {
  const StockInfo({required this.state, this.origin, this.checkedAt, this.present, this.quantityText});

  /// recent | stale | observed (서버 판정)
  final String state;

  /// parent | vision
  final String? origin;
  final DateTime? checkedAt;

  /// 등록값(있음/없음). 서버가 주지 않으면 null
  final bool? present;
  final String? quantityText;

  bool get observed => state == 'observed' || origin == 'vision';

  static StockInfo? from(Object? j) {
    if (j is! Map) return null;
    final s = j['state'];
    if (s is! String || s.isEmpty) return null;
    return StockInfo(
      state: s,
      origin: j['origin'] is String ? j['origin'] as String : null,
      checkedAt: DateTime.tryParse('${j['checked_at']}'),
      present: j['present'] is bool ? j['present'] as bool : null,
      quantityText: stockQuantityText(j['quantity'], j['quantity_unit']),
    );
  }
}

/// confirm_ingredients 대기에 실린 등록 재고 정보. 필드가 없으면 [isStockFirst]가 false다.
class StockCheck {
  const StockCheck({this.known = const [], this.status, this.photoOption = false});

  final List<Json> known;
  final String? status;
  final bool photoOption;

  bool get isStockFirst => known.isNotEmpty || status != null || photoOption;

  factory StockCheck.fromPending(Json? p) {
    if (p == null) return const StockCheck();
    return StockCheck(
      known: [for (final x in (p['known'] is List ? p['known'] as List : const [])) if (x is Map) Json.from(x)],
      status: p['stock_status'] is String ? p['stock_status'] as String : null,
      photoOption: p['photo_option'] == true,
    );
  }
}

/// 사진 확인으로 바꾸는 응답(R2 #330: 이 응답에는 items를 함께 넣지 않는다)
const Json usePhotoAnswer = {'use_photo': true};

/// 확인 시점. 언제 확인했는지만 말하고 신선도·소비기한은 말하지 않는다.
String stockWhen(DateTime? at, DateTime now) {
  if (at == null) return '';
  DateTime kst(DateTime d) => d.toUtc().add(const Duration(hours: 9));
  final a = kst(at), n = kst(now);
  final days = DateTime(n.year, n.month, n.day).difference(DateTime(a.year, a.month, a.day)).inDays;
  if (days <= 0) return '오늘';
  if (days == 1) return '어제';
  return '$days일 전';
}

String? stockQuantityText(Object? quantity, Object? unit) {
  if (quantity is! num || (unit != 'g' && unit != '개')) return null;
  final value = quantity == quantity.roundToDouble() ? quantity.toInt() : quantity;
  return '$value$unit';
}

/// 표시만 하는 등록 재료(known) 줄
String stockKnownText(StockInfo? s, DateTime now) {
  final when = stockWhen(s?.checkedAt, now);
  return when.isEmpty ? '등록한 재료로 확인했어요' : '등록한 재료로 확인 · $when 확인';
}

/// 묻는 재료의 근거 줄. 있는지만 다시 묻는다.
/// 예: "3일 전 확인했어요 · 지금도 있나요?", "오늘 · 사진에서 본 적 있어요 · 지금도 있나요?", "어제 '없어요'로 등록했어요 · 지금은 있나요?"
String stockAskText(StockInfo s, DateTime now) {
  final when = stockWhen(s.checkedAt, now);
  if (s.state == 'estimated' && s.quantityText != null) {
    return '예상 잔량 ${s.quantityText} · 지금도 있나요?';
  }
  if (s.observed) return [if (when.isNotEmpty) when, '사진에서 본 적 있어요', '지금도 있나요?'].join(' · ');
  final basis = s.present == false ? "'없어요'로 등록했어요" : '확인했어요';
  return '${when.isEmpty ? basis : '$when $basis'} · ${s.present == false ? '지금은 있나요?' : '지금도 있나요?'}';
}

/// 재고 조회 상태 안내(제목, 본문). ok·없음이면 null
(String, String)? stockStatusNote(String? status) => switch (status) {
      'unavailable' => ('등록한 재료를 불러오지 못했어요', '사진 없이 아래에서 있어요/없어요로 확인해 주세요.'),
      'empty' => ('등록한 재료가 아직 없어요', '필요한 재료를 아래에서 있어요/없어요로 확인해 주세요.'),
      _ => null,
    };
