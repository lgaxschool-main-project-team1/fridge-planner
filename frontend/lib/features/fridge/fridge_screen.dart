import 'package:flutter/material.dart';

import '../../app/app_model.dart';
import '../../core/art.dart';
import '../../core/theme.dart';
import '../../core/widgets.dart';
import '../../core/api.dart';
import '../../data/ingredient_names.dart';
import '../../data/stock_check.dart';
import '../dinner/dinner_flow_screen.dart';
import '../family/allergen_catalog.dart';
import '../family/onboarding_steps.dart' show SpeechBubble;
import 'stock_screen.dart';

/// 재료가 하나도 없을 때 '재고 추가하기' 위에 띄우는 검은 말풍선
const fridgeNudge = '냉장고 재료를 등록해야 원잇을 제대로 이용할 수 있어요!';

/// 재고 추가 다홍색
const _red = Color(0xFFFF4237);

/// '재고 추가' 시트: 사진 찍어 추가 / 직접 추가하기. 재고 화면을 닫으면 목록을 다시 받는다.
Future<void> openStockAdd(BuildContext context, AppModel m) async {
  final hid = m.session.householdId;
  if (!m.isDemo && (hid == null || !m.session.isParent)) {
    showToast('재고는 부모가 관리해요');
    return;
  }
  final start = await showAppSheet<StockStart>(
    context,
    builder: (ctx) => Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.stretch, children: [
      Text('재고 추가', style: T.t22),
      const SizedBox(height: 4),
      Text('재료는 있는지만 저장해요. 신선도·소비기한은 판단하지 않아요.', style: T.c13m),
      const SizedBox(height: 16),
      _AddOption(
        icon: Icons.photo_camera_outlined,
        title: '사진 찍어 추가',
        body: showStockScan ? '냉장고 사진에서 재료를 찾아 드려요. 고른 재료만 저장해요.' : '사진 등록은 준비 중이에요. 지금은 직접 추가해 주세요.',
        enabled: showStockScan,
        onTap: () => Navigator.pop(ctx, StockStart.photo),
      ),
      const SizedBox(height: 10),
      _AddOption(
        icon: Icons.edit_note_rounded,
        title: '직접 추가하기',
        body: '재료 이름을 검색해 있어요로 저장해요.',
        onTap: () => Navigator.pop(ctx, StockStart.manual),
      ),
    ]),
  );
  if (start == null || !context.mounted) return;
  if (m.isDemo || hid == null) {
    showToast('시연에서는 재고를 저장하지 않아요. 실제 앱은 고른 재료만 저장해요');
    return;
  }
  await Navigator.of(context).push(MaterialPageRoute<void>(builder: (_) => StockScreen(api: m.session.api, householdId: hid, start: start)));
  await m.stockList?.load();
  if (m.tab == 0) await m.refreshRecommendations(stockOnly: true);
}

class _AddOption extends StatelessWidget {
  const _AddOption({required this.icon, required this.title, required this.body, required this.onTap, this.enabled = true});
  final IconData icon;
  final String title, body;
  final VoidCallback onTap;
  final bool enabled;
  @override
  Widget build(BuildContext context) => Tap(
        label: title,
        onTap: enabled ? onTap : null,
        child: Container(
          padding: const EdgeInsets.all(16),
          decoration: BoxDecoration(borderRadius: BorderRadius.circular(16), border: Border.all(color: enabled ? _red : C.border, width: enabled ? 1.4 : 1)),
          child: Row(children: [
            Container(
              width: 44,
              height: 44,
              decoration: BoxDecoration(color: enabled ? const Color(0xFFFFEDEB) : C.subtle, shape: BoxShape.circle),
              child: Icon(icon, color: enabled ? _red : C.disabled),
            ),
            const SizedBox(width: 12),
            Expanded(
              child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                Text(title, style: T.s(16, 22, w: FontWeight.w700, c: enabled ? C.ink : C.disabled)),
                Text(body, style: T.c12m),
              ]),
            ),
          ]),
        ),
      );
}


// ───────────────────────── 냉장고 탭 ─────────────────────────

/// 보관 중인 재료 한 줄
class FridgeFood {
  const FridgeFood({required this.id, required this.name, required this.start, this.version = 0});
  final String id;
  final String name;

  /// 보관 시작일(부모가 고친 날이 있으면 그 날, 아니면 서버의 마지막 확인 날)
  final DateTime start;
  final int version;
}

/// 가족 한 명의 알레르기 재료 하나
class FridgeAllergy {
  const FridgeAllergy(this.who, this.child, this.ingredient);
  final String who;
  final bool child;
  final String ingredient;
}

/// 알레르기 재료 → 이름에 이 말이 들어간 재료를 '주의'로 본다(화면 안내용. 저녁 계획의 제외 판단은 서버가 한다).
const _allergyAliases = <String, List<String>>{
  '달걀': ['계란', '달걀', '메추리알', '마요네즈'],
  '우유': ['우유', '치즈', '버터', '요거트', '요구르트', '요거톡', '크림', '분유', '연유'],
  '대두': ['대두', '두부', '두유', '간장', '된장', '콩'],
  '밀': ['밀가루', '빵', '국수', '라면', '부침가루', '튀김가루'],
  '소고기': ['소고기', '쇠고기', '사골'],
  '돼지고기': ['돼지', '삼겹살', '목살', '햄', '베이컨'],
  '닭고기': ['닭', '치킨'],
  '조개류': ['조개', '굴', '전복', '홍합', '바지락', '꼬막', '가리비'],
  '토마토': ['토마토', '케첩'],
};

/// 재료 이름에 [allergen]이 들어 있는지(보수적으로 넓게 본다)
bool fridgeMatchesAllergy(String name, String allergen) {
  final n = name.replaceAll(' ', '');
  final a = allergen.replaceAll(' ', '');
  if (a.isEmpty) return false;
  if (n.contains(a)) return true;
  return (_allergyAliases[a] ?? const []).any(n.contains);
}

/// 재료 이름 → 알레르기 화면과 같은 3D 아이콘(없으면 null)
const _iconAliases = <String, String>{
  '계란': 'egg', '달걀': 'egg', '요거트': 'milk', '요구르트': 'milk', '요거톡': 'milk', '치즈': 'milk', '두부': 'soy', '콩나물': 'soy',
  '삼겹살': 'pork', '목살': 'pork', '쇠고기': 'beef', '닭': 'chicken', '브로콜리': 'parsley', '대파': 'fennel', '양파': 'garlic', '애호박': 'pumpkin',
};

String? fridgeIconAsset(String name) {
  final n = name.replaceAll(' ', '');
  String? best;
  var bestLen = 0;
  void consider(String key, String asset) {
    if (key.length > bestLen && n.contains(key)) {
      best = asset;
      bestLen = key.length;
    }
  }

  for (final i in allergenItems) {
    consider(i.value, i.asset);
  }
  _iconAliases.forEach((k, v) => consider(k, 'assets/allergens/$v.webp'));
  return best;
}

/// 보관 며칠째(오늘 등록이면 0)
int fridgeDays(DateTime start, DateTime today) {
  final d = DateTime(today.year, today.month, today.day).difference(DateTime(start.year, start.month, start.day)).inDays;
  return d < 0 ? 0 : d;
}

const _pinkTop = Color(0xFFFFDCD5);
const _pinkBottom = Color(0xFFFFEDE8);

/// HTML fridge() — 냉장고 탭. 위: 알레르기 기준 주의 재료 요약, 아래: 보관 중인 재료 목록(누르면 펼쳐서 다 먹었어요·보관 시작일 수정).
/// 오늘 메뉴의 재료 확인 단계면 같은 확인 화면을 탭 안에 보여 준다. 소비기한·신선도는 표시하지 않는다(제외 범위, #199-5).
class FridgeScreen extends StatefulWidget {
  const FridgeScreen({super.key});
  @override
  State<FridgeScreen> createState() => _FridgeScreenState();
}

class _FridgeScreenState extends State<FridgeScreen> {
  final Set<String> _open = {};
  bool _onlyWarn = false;
  bool _newestFirst = true;
  bool _showAdd = false;

  // 시연: 저장하지 않고 이 화면에서만 바꾼다
  final Set<String> _demoGone = {};
  final Map<String, DateTime> _demoStart = {};

  static const _demo = [('두부', 1), ('고등어', 2), ('요거트', 4), ('브로콜리', 3), ('달걀', 6), ('토마토', 2), ('양파', 5), ('당근', 0)];

  String _key(String hid, String id) => 'stock_start:$hid:$id';

  List<FridgeFood> _foods(AppModel m) {
    if (m.isDemo) {
      return [
        for (final (n, d) in _demo)
          if (!_demoGone.contains(n)) FridgeFood(id: n, name: n, start: _demoStart[n] ?? m.today.subtract(Duration(days: d))),
      ];
    }
    final list = m.stockList;
    final hid = m.session.householdId;
    if (list == null || hid == null) return const [];
    return [
      for (final it in list.present)
        () {
          final id = it['ingredient_id'] as String;
          final saved = m.session.prefs.getString(_key(hid, id));
          final at = StockInfo.from(it)?.checkedAt?.toUtc().add(const Duration(hours: 9));
          return FridgeFood(
            id: id,
            name: ingredientLabelOf(it),
            start: (saved == null ? null : DateTime.tryParse(saved)) ?? at ?? m.today,
            version: it['version'] as int? ?? 0,
          );
        }(),
    ];
  }

  List<FridgeAllergy> _allergies(AppModel m) {
    if (m.isDemo) return const [FridgeAllergy('엄마', false, '우유'), FridgeAllergy('서준', true, '토마토')];
    final p = m.session.profile;
    if (p == null) return const [];
    return [
      for (final mem in p.members)
        if (p.allergyOf(mem.memberId) case final a when a.status == 'present')
          for (final i in a.ingredients) FridgeAllergy(mem.nickname, mem.isChild, i),
    ];
  }

  @override
  Widget build(BuildContext context) {
    final m = AppScope.of(context);
    final d = m.dinner;
    final s = d.snap;
    final checking = s?.status == 'needs_input' && (s!.pendingType == 'submit_fridge_image' || s.pendingType == 'confirm_ingredients');
    if (checking) {
      final top = Padding(
        padding: const EdgeInsets.fromLTRB(20, 8, 20, 0),
        child: Align(
          alignment: Alignment.centerLeft,
          child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            Text('오늘 메뉴 재료 확인 중', style: T.c12m),
            Text('냉장고', style: T.h26),
          ]),
        ),
      );
      if (!m.isDemo && !m.session.isParent) {
        // 재료 확인·사진 제출은 부모만(저녁 흐름 화면과 같은 안내)
        return Column(children: [
          top,
          const Padding(
            padding: EdgeInsets.fromLTRB(20, 8, 20, 0),
            child: NoticeCard(title: '부모 확인을 기다리고 있어요', body: '메뉴 선택·재료 확인·승인은 부모가 해요.'),
          ),
        ]);
      }
      return Column(children: [top, Expanded(child: CheckView(key: ValueKey('tab:${s.jobId}:${s.version}'), flow: d, runner: d.runner!, asTab: true))]);
    }
    final list = m.stockList;
    if (!m.isDemo && list == null) {
      return ListView(padding: const EdgeInsets.fromLTRB(20, 8, 20, 24), children: const [
        NoticeCard(title: '냉장고 재고는 부모가 관리해요', body: '부모가 등록한 재료로 저녁 재료를 먼저 확인해요.'),
      ]);
    }
    if (list == null) return _page(context, m);
    return ListenableBuilder(listenable: list, builder: (context, _) {
      if (list.items == null) {
        return list.error != null
            ? ListView(padding: const EdgeInsets.fromLTRB(20, 8, 20, 24), children: [
                NoticeCard(title: '등록 재고를 불러오지 못했어요', tone: ChipKind.warn, action: '다시 시도', onAction: list.load),
              ])
            : const Center(child: CircularProgressIndicator(color: C.ink));
      }
      return RefreshIndicator(onRefresh: list.load, child: _page(context, m));
    });
  }

  Widget _page(BuildContext context, AppModel m) {
    final today = m.today;
    final foods = _foods(m);
    final rules = _allergies(m);
    List<FridgeAllergy> warnsOf(FridgeFood f) => [for (final r in rules) if (fridgeMatchesAllergy(f.name, r.ingredient)) r];
    final warned = [for (final f in foods) if (warnsOf(f).isNotEmpty) f];
    final byDays = [...foods]..sort((a, b) => fridgeDays(b.start, today).compareTo(fridgeDays(a.start, today)));
    final shown = [for (final f in foods) if (!_onlyWarn || warnsOf(f).isNotEmpty) f]
      ..sort((a, b) => _newestFirst ? b.start.compareTo(a.start) : a.start.compareTo(b.start));
    final canAdd = m.isDemo || m.session.isParent;

    return Stack(children: [
      // 짧은 목록에서도 아래쪽은 흰 바탕
      const Positioned.fill(child: Column(children: [Expanded(child: ColoredBox(color: _pinkBottom)), Expanded(child: ColoredBox(color: Colors.white))])),
      NotificationListener<ScrollNotification>(
        onNotification: (n) {
          final show = n.metrics.axis == Axis.vertical && n.metrics.pixels > 24;
          if (show != _showAdd) setState(() => _showAdd = show);
          return false;
        },
        child: ListView(physics: const AlwaysScrollableScrollPhysics(), padding: EdgeInsets.zero, children: [
          _hero(context, m, foods, warned, byDays.take(5).toList(), rules, today),
          _sheet(context, m, foods, shown, warnsOf, today),
        ]),
      ),
      if (canAdd && foods.isNotEmpty)
        Positioned(
          left: 0,
          right: 0,
          bottom: 16,
          child: Center(
            child: AnimatedSlide(
              offset: _showAdd ? Offset.zero : const Offset(0, 2.2),
              duration: const Duration(milliseconds: 380),
              curve: _showAdd ? Curves.easeOutBack : Curves.easeIn,
              child: AnimatedOpacity(
                opacity: _showAdd ? 1 : 0,
                duration: const Duration(milliseconds: 200),
                child: IgnorePointer(
                  ignoring: !_showAdd,
                  child: Tap(
                    label: '재료 추가',
                    onTap: () => openStockAdd(context, m),
                    child: Container(
                      height: 56,
                      padding: const EdgeInsets.symmetric(horizontal: 26),
                      decoration: BoxDecoration(
                        color: const Color(0xFFF2564B),
                        borderRadius: BorderRadius.circular(999),
                      ),
                      child: Row(mainAxisSize: MainAxisSize.min, children: [
                        const Icon(Icons.add_rounded, color: Colors.white, size: 24),
                        const SizedBox(width: 6),
                        Text('재료 추가', style: T.s(18, 24, w: FontWeight.w700, c: Colors.white)),
                      ]),
                    ),
                  ),
                ),
              ),
            ),
          ),
        ),
    ]);
  }

  Widget _hero(BuildContext context, AppModel m, List<FridgeFood> foods, List<FridgeFood> warned, List<FridgeFood> top5, List<FridgeAllergy> rules, DateTime today) {
    final n = warned.length;
    final unknownAllergy = !m.isDemo && (m.session.profile == null || !m.session.profile!.allergyKnown);
    final title = foods.isEmpty
        ? Text('냉장고 재료를\n등록해 주세요', style: T.s(28, 38, w: FontWeight.w800, ls: -0.6))
        : n == 0
            ? Text('주의해야 할 재료가\n없어요', style: T.s(28, 38, w: FontWeight.w800, ls: -0.6))
            : Text.rich(
                TextSpan(text: '주의해야 할 재료는\n', style: T.s(28, 38, w: FontWeight.w800, ls: -0.6), children: [
                  TextSpan(text: '$n개', style: const TextStyle(color: Color(0xFFF2564B))),
                  const TextSpan(text: '에요'),
                ]),
              );
    return Container(
      decoration: const BoxDecoration(gradient: LinearGradient(begin: Alignment.topCenter, end: Alignment.bottomCenter, colors: [_pinkTop, _pinkBottom])),
      padding: const EdgeInsets.fromLTRB(0, 21, 0, 30),
      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        Padding(padding: const EdgeInsets.symmetric(horizontal: 22), child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Expanded(child: Padding(padding: const EdgeInsets.only(top: 6), child: title)),
          const Padding(padding: EdgeInsets.only(top: 26, right: 8), child: FridgeArt()),
        ]),
        const SizedBox(height: 4),
        if (foods.isEmpty) ...[
          const SpeechBubble(fridgeNudge),
          const SizedBox(height: 4),
          if (m.isDemo || m.session.isParent) Btn('재료 추가', color: const Color(0xFFF2564B), height: 50, fontSize: 16, radius: 14, onTap: () => openStockAdd(context, m)),
        ] else ...[
          if (n > 0)
            Tap(
              label: '알레르기 주의 재료 $n개',
              selected: _onlyWarn,
              excludeChild: true,
              onTap: () => setState(() => _onlyWarn = !_onlyWarn),
              child: Container(
                height: 44,
                padding: const EdgeInsets.symmetric(horizontal: 18),
                decoration: BoxDecoration(
                  color: _onlyWarn ? const Color(0xFFE5484D) : Colors.white.withValues(alpha: 0.6),
                  borderRadius: BorderRadius.circular(999),
                  border: Border.all(color: const Color(0xFFD9434A), width: 1.6),
                ),
                child: Center(widthFactor: 1, child: Text('알레르기 주의 재료 $n개', style: T.s(15, 20, w: FontWeight.w600, c: _onlyWarn ? Colors.white : const Color(0xFFC8323A)))),
              ),
            )
          else if (unknownAllergy || rules.isEmpty)
            Text('가족 알레르기를 등록하면 주의 재료를 알려 드려요.', style: T.s(14, 20, c: C.body))
          else
            // 이름 비교라 놓칠 수 있다: 안전 판정으로 읽히지 않게 기준을 함께 보여 준다
            Text('등록한 알레르기 이름 기준이에요. 성분은 포장 표시를 확인해 주세요.', style: T.s(14, 20, c: C.body)),
        ],
        ])),
        if (foods.isNotEmpty) ...[
          const SizedBox(height: 12),
          // 보관이 오래된 재료부터 최대 5개, 옆으로 밀어서 본다
          SingleChildScrollView(
            scrollDirection: Axis.horizontal,
            padding: const EdgeInsets.symmetric(horizontal: 22),
            child: Row(children: [
            for (final (i, f) in top5.indexed) ...[
              if (i > 0) const SizedBox(width: 10),
              Tap(
                label: '${f.name} 보관 ${fridgeDays(f.start, today)}일째',
                excludeChild: true,
                onTap: () => setState(() => _open.add(f.id)),
                child: Container(
                  height: 44,
                  padding: const EdgeInsets.only(left: 12, right: 18),
                  decoration: BoxDecoration(
                    color: Colors.white.withValues(alpha: 0.55),
                    borderRadius: BorderRadius.circular(999),
                    border: Border.all(color: const Color(0xFFF6CFC8), width: 1.4),
                  ),
                  child: Row(mainAxisSize: MainAxisSize.min, children: [
                    _FoodIcon(f.name, size: 26),
                    const SizedBox(width: 8),
                    Text('${f.name} · D+${fridgeDays(f.start, today)}', style: T.s(15, 20, w: FontWeight.w500, c: C.body)),
                  ]),
                ),
              ),
            ],
          ])),
        ],
      ]),
    );
  }

  Widget _sheet(BuildContext context, AppModel m, List<FridgeFood> foods, List<FridgeFood> shown, List<FridgeAllergy> Function(FridgeFood) warnsOf, DateTime today) {
    return Container(
      decoration: const BoxDecoration(color: Colors.white, borderRadius: BorderRadius.vertical(top: Radius.circular(28))),
      padding: const EdgeInsets.fromLTRB(22, 12, 22, 110),
      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        Center(child: Container(width: 40, height: 4, decoration: BoxDecoration(color: const Color(0xFFE2E4E8), borderRadius: BorderRadius.circular(2)))),
        const SizedBox(height: 22),
        Row(children: [
          Expanded(
            child: Text.rich(
              TextSpan(text: _onlyWarn ? '알레르기 주의 재료 ' : '보관 중인 재료 ', children: [
                TextSpan(text: '${_onlyWarn ? shown.length : foods.length}개', style: const TextStyle(color: Color(0xFFF2564B))),
              ]),
              style: T.s(24, 32, w: FontWeight.w800, ls: -0.4),
            ),
          ),
          Tap(
            label: _newestFirst ? '등록순 최신부터' : '등록순 오래된 것부터',
            excludeChild: true,
            onTap: () => setState(() => _newestFirst = !_newestFirst),
            child: Padding(
              padding: const EdgeInsets.symmetric(vertical: 8),
              child: Row(children: [
                Text('등록순', style: T.s(16, 22, c: C.mute)),
                const SizedBox(width: 2),
                Icon(_newestFirst ? Icons.arrow_downward_rounded : Icons.arrow_upward_rounded, size: 18, color: C.mute),
              ]),
            ),
          ),
        ]),
        const SizedBox(height: 10),
        if (foods.isEmpty)
          Padding(
            padding: const EdgeInsets.symmetric(vertical: 20),
            child: Text('냉장고 사진을 찍거나 직접 추가하면, 저녁을 고를 때 있는 재료를 먼저 확인해요.', style: T.c13m),
          ),
        for (final f in shown) _row(context, m, f, warnsOf(f), today),
      ]),
    );
  }

  Widget _row(BuildContext context, AppModel m, FridgeFood f, List<FridgeAllergy> warns, DateTime today) {
    final open = _open.contains(f.id);
    final days = fridgeDays(f.start, today);
    final warn = warns.isNotEmpty;
    final parent = m.isDemo || m.session.isParent;
    return Container(
      decoration: const BoxDecoration(border: Border(bottom: BorderSide(color: Color(0xFFEEEFF1)))),
      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        Tap(
          label: f.name,
          selected: open,
          excludeChild: true,
          onTap: () => setState(() => open ? _open.remove(f.id) : _open.add(f.id)),
          child: Padding(
            padding: const EdgeInsets.symmetric(vertical: 16),
            child: Row(children: [
              _FoodIcon(f.name, size: 47),
              const SizedBox(width: 16),
              Expanded(child: Text(f.name, maxLines: 1, overflow: TextOverflow.ellipsis, style: T.s(19, 26, w: FontWeight.w700))),
              const SizedBox(width: 8),
              Container(
                height: 34,
                padding: const EdgeInsets.symmetric(horizontal: 14),
                decoration: BoxDecoration(color: warn ? const Color(0xFFFDE8E6) : const Color(0xFFF2F3F5), borderRadius: BorderRadius.circular(999)),
                child: Center(
                  widthFactor: 1,
                  child: Text(warn ? 'D+$days · 알레르기 주의' : '보관 중', style: T.s(14, 19, w: FontWeight.w500, c: warn ? const Color(0xFFD9434A) : C.body)),
                ),
              ),
              const SizedBox(width: 12),
              Icon(open ? Icons.keyboard_arrow_up_rounded : Icons.keyboard_arrow_down_rounded, size: 28, color: C.body),
            ]),
          ),
        ),
        if (open)
          Padding(
            padding: const EdgeInsets.only(left: 64, bottom: 18),
            child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
              for (final w in warns) ...[
                Text('${w.child ? '👶' : '🧑'} ${w.who} 주의 (${w.ingredient} 알레르기)', style: T.s(16, 24, c: C.body)),
                const SizedBox(height: 8),
              ],
              Text('🗓️ ${f.start.month}월 ${f.start.day}일 등록 · ${days == 0 ? '오늘 보관 시작' : '보관 $days일째'}', style: T.s(16, 24, c: C.body)),
              const SizedBox(height: 16),
              if (parent)
                Row(children: [
                  Tap(
                    label: '다 먹었어요',
                    excludeChild: true,
                    onTap: () => _eaten(context, m, f),
                    child: Container(
                      height: 44,
                      padding: const EdgeInsets.symmetric(horizontal: 16),
                      decoration: BoxDecoration(borderRadius: BorderRadius.circular(12), border: Border.all(color: const Color(0xFFD5D8DC), width: 1.4)),
                      child: Center(widthFactor: 1, child: Text('다 먹었어요', style: T.s(16, 22, w: FontWeight.w600))),
                    ),
                  ),
                  const Spacer(),
                  Tap(
                    label: '보관 시작일 수정',
                    excludeChild: true,
                    onTap: () => _editStart(context, m, f),
                    child: Padding(
                      padding: const EdgeInsets.all(8),
                      child: Text('수정', style: T.s(16, 22, w: FontWeight.w500, c: C.body).copyWith(decoration: TextDecoration.underline)),
                    ),
                  ),
                ]),
            ]),
          ),
      ]),
    );
  }

  /// 다 먹었어요: 한 번 더 묻고 '없어요'로 저장해 목록에서 뺀다
  Future<void> _eaten(BuildContext context, AppModel m, FridgeFood f) async {
    final ok = await showDialog<bool>(
      context: context,
      builder: (c) => AlertDialog(
        backgroundColor: Colors.white,
        title: Text('재료를 삭제할까요?', style: T.s(19, 26, w: FontWeight.w800)),
        content: Text('${f.name}을(를) 보관 중인 재료에서 지워요.', style: T.s(15, 22, c: C.body)),
        actions: [
          TextButton(onPressed: () => Navigator.pop(c, false), child: Text('취소', style: T.s(15, 20, w: FontWeight.w600, c: C.mute))),
          TextButton(onPressed: () => Navigator.pop(c, true), child: Text('삭제', style: T.s(15, 20, w: FontWeight.w700, c: const Color(0xFFD9434A)))),
        ],
      ),
    );
    if (ok != true || !mounted) return;
    if (m.isDemo) {
      setState(() {
        _demoGone.add(f.id);
        _open.remove(f.id);
      });
      showToast('${f.name}을(를) 지웠어요 (시연은 저장하지 않아요)');
      return;
    }
    final hid = m.session.householdId!;
    try {
      await m.session.api.putStock(hid, f.id, false, f.version);
      await m.session.prefs.remove(_key(hid, f.id));
      _open.remove(f.id);
      showToast('${f.name}을(를) 지웠어요');
    } on ApiException catch (e) {
      showToast(e.code == 'VERSION_CONFLICT' ? '다른 곳에서 먼저 바뀌었어요. 다시 확인해 주세요.' : e.userMessage);
    }
    await m.stockList?.load();
  }

  /// 수정: 보관 시작일을 고른다. 서버에는 이 값을 둘 곳이 없어 이 휴대폰에만 저장한다.
  Future<void> _editStart(BuildContext context, AppModel m, FridgeFood f) async {
    final today = m.today;
    final picked = await showDatePicker(
      context: context,
      initialDate: f.start.isAfter(today) ? today : f.start,
      firstDate: today.subtract(const Duration(days: 365)),
      lastDate: today,
      helpText: '보관 시작일',
    );
    if (picked == null || !mounted) return;
    if (m.isDemo) {
      setState(() => _demoStart[f.id] = picked);
    } else {
      await m.session.prefs.setString(_key(m.session.householdId!, f.id), DateTime(picked.year, picked.month, picked.day).toIso8601String());
      setState(() {});
    }
    showToast('보관 시작일을 ${picked.month}월 ${picked.day}일로 바꿨어요');
  }
}

/// 재료 아이콘: 알레르기 화면의 3D 아이콘, 없으면 기존 재료 그림
class _FoodIcon extends StatelessWidget {
  const _FoodIcon(this.name, {this.size = 48});
  final String name;
  final double size;
  @override
  Widget build(BuildContext context) {
    final asset = fridgeIconAsset(name);
    if (asset != null) return Image.asset(asset, width: size, height: size, fit: BoxFit.contain);
    final (fb, fc) = ingredientColors(name);
    return Container(
      width: size,
      height: size,
      decoration: BoxDecoration(color: fb, borderRadius: BorderRadius.circular(size * 0.28)),
      child: Center(child: Ic(ingredientIconFor(name), color: fc, size: size * 0.55)),
    );
  }
}

/// 냉장고 그림(첨부 3D 이미지)
class FridgeArt extends StatelessWidget {
  const FridgeArt({super.key});
  @override
  // 자리(112×172)는 그대로 두고 그림만 작게(첨부 시안 비율) 그려 위쪽 글·칩 위치가 바뀌지 않게 한다
  Widget build(BuildContext context) => SizedBox(
        width: 112,
        height: 172,
        child: Stack(clipBehavior: Clip.none, children: [
          // 냉장고 뒤 아주 연한 동그란 후광(자리 크기는 그대로)
          Positioned(
            left: 71.5 - 80,
            top: 98 - 80,
            width: 160,
            height: 160,
            child: IgnorePointer(
              child: DecoratedBox(
                decoration: BoxDecoration(
                  shape: BoxShape.circle,
                  gradient: RadialGradient(colors: [Colors.white.withValues(alpha: 0.55), Colors.white.withValues(alpha: 0)]),
                ),
              ),
            ),
          ),
          Align(
            alignment: const Alignment(1, 0.5),
            child: Image.asset('assets/brand/fridge.png', width: 81, fit: BoxFit.contain, filterQuality: FilterQuality.medium),
          ),
        ]),
      );
}
