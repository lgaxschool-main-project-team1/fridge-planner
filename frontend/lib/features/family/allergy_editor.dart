import 'package:flutter/material.dart';

import '../../core/api.dart';
import '../../core/theme.dart';
import '../../core/widgets.dart';

/// MFDS 19개 표시 품목(서버 `allergens.py` 한글명·별칭)
const standardAllergens = [
  '달걀', '우유', '메밀', '땅콩', '대두', '밀', '고등어', '게', '새우', '돼지고기',
  '복숭아', '토마토', '아황산류', '호두', '닭고기', '소고기', '오징어', '조개류', '잣',
];

/// 알레르기 입력 값(편집 중)
class AllergyDraft {
  AllergyDraft(this.status, List<String> ingredients) : ingredients = [...ingredients];
  String status; // present | absent | unknown
  final List<String> ingredients;
  final Set<int> invalid = {}; // 서버가 거절한 재료 위치(#206)

  /// i번째 재료를 빼고, 그 재료의 오류 표시만 지운 뒤 뒤쪽 위치를 한 칸씩 당긴다.
  void removeAt(int i) {
    ingredients.removeAt(i);
    final shifted = {for (final x in invalid) if (x != i) x > i ? x - 1 : x};
    invalid
      ..clear()
      ..addAll(shifted);
  }
}

/// 422 UNKNOWN_ALLERGY_INGREDIENT의 `loc: ["body","allergies",i,"ingredients",j]`을 (i, j)로 바꾼다.
List<(int, int)> invalidAllergyLocs(ApiException e) => [
      for (final f in e.fields)
        if (f.loc.length >= 5 && f.loc[1] == 'allergies' && f.loc[3] == 'ingredients' && f.loc[2] is int && f.loc[4] is int)
          (f.loc[2] as int, f.loc[4] as int),
    ];

class AllergyEditor extends StatefulWidget {
  const AllergyEditor({super.key, required this.draft, required this.enabled, this.savedStatus, this.onChanged, this.locked = false});
  /// 제출 중: 터치·키보드 입력을 모두 막는다
  final bool locked;
  final AllergyDraft draft;
  final bool enabled; // 민감정보 동의가 있을 때만 입력
  final String? savedStatus;
  final VoidCallback? onChanged;
  @override
  State<AllergyEditor> createState() => _AllergyEditorState();
}

class _AllergyEditorState extends State<AllergyEditor> {
  final _input = TextEditingController();

  @override
  void dispose() {
    _input.dispose();
    super.dispose();
  }

  void _set(VoidCallback f) {
    if (widget.locked) return;
    setState(f);
    widget.onChanged?.call();
  }

  void _add(String v) {
    final t = v.trim();
    if (t.isEmpty || widget.draft.ingredients.contains(t)) return;
    // 추가해도 아직 고치지 않은 재료의 오류 표시는 그대로 둔다
    _set(() => widget.draft.ingredients.add(t));
    _input.clear();
  }

  @override
  Widget build(BuildContext context) {
    final d = widget.draft;
    if (!widget.enabled) {
      return Container(
        padding: const EdgeInsets.all(12),
        decoration: BoxDecoration(color: C.subtle, borderRadius: BorderRadius.circular(12)),
        child: Text('민감정보(알레르기) 동의가 있어야 입력할 수 있어요. 동의 전에는 "모름"으로 두고, 저녁 승인 전에 확인을 받아요.', style: T.c13m),
      );
    }
    return Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
      // '있어요/없어요'를 크게, '아직 몰라요'는 작은 보조 선택지로 둔다(#424 (가)). 저장값 'unknown'은 그대로다.
      Row(children: [
        for (final (v, t) in const [('present', '있어요'), ('absent', '없어요')]) ...[
          Expanded(child: OptBtn(t, selected: d.status == v, onTap: () => _set(() => d.status = v))),
          if (v == 'present') const SizedBox(width: 6),
        ],
      ]),
      Align(
        alignment: Alignment.centerLeft,
        child: Tap(
          label: '아직 몰라요',
          selected: d.status == 'unknown',
          excludeChild: true,
          onTap: () => _set(() => d.status = 'unknown'),
          child: Padding(
            padding: const EdgeInsets.symmetric(vertical: 8),
            child: Row(mainAxisSize: MainAxisSize.min, children: [
              Icon(d.status == 'unknown' ? Icons.radio_button_checked : Icons.radio_button_unchecked,
                  size: 18, color: d.status == 'unknown' ? C.ink : C.disabled),
              const SizedBox(width: 6),
              Text('아직 몰라요',
                  style: T.s(14, 20, w: d.status == 'unknown' ? FontWeight.w700 : FontWeight.w500, c: d.status == 'unknown' ? C.ink : C.body)),
            ]),
          ),
        ),
      ),
      Text(
        switch (d.status) {
          'unknown' => '모르면 "아직 몰라요"로 두세요. 없음으로 처리하지 않고, 저녁 승인 전에 제품 표시를 확인해 달라고 물어봐요.',
          'absent' => '알레르기가 없다고 저장해요.',
          _ => '피해야 할 재료를 골라 주세요. 양념 원재료(간장→대두·밀)까지 계획에서 빼요.',
        },
        style: T.c12m,
      ),
      if (widget.savedStatus == 'absent' && d.invalid.isNotEmpty) ...[
        const SizedBox(height: 6),
        Text("아직 '없음'으로 저장되어 있어요. 재료를 고치거나 '아직 몰라요'로 저장해 주세요.", style: T.s(13, 19, w: FontWeight.w600, c: C.redDeep)),
      ],
      if (d.status == 'present') ...[
        const SizedBox(height: 10),
        Wrap(spacing: 6, runSpacing: 6, children: [
          for (var i = 0; i < d.ingredients.length; i++)
            Tap(
              label: '${d.ingredients[i]} 빼기',
              onTap: () => _set(() => d.removeAt(i)),
              child: Container(
                height: 32,
                padding: const EdgeInsets.symmetric(horizontal: 12),
                decoration: BoxDecoration(
                  color: d.invalid.contains(i) ? C.warnBg : C.ink,
                  borderRadius: BorderRadius.circular(999),
                  border: d.invalid.contains(i) ? Border.all(color: C.redDeep) : null,
                ),
                child: Row(mainAxisSize: MainAxisSize.min, children: [
                  Text(d.ingredients[i], style: T.s(13, 18, w: FontWeight.w600, c: d.invalid.contains(i) ? C.redDeep : Colors.white)),
                  const SizedBox(width: 4),
                  Text('×', style: T.s(13, 18, c: d.invalid.contains(i) ? C.redDeep : Colors.white)),
                ]),
              ),
            ),
        ]),
        if (d.invalid.isNotEmpty) ...[
          const SizedBox(height: 6),
          Text('빨간 재료는 현재 등록할 수 없는 재료예요. 제품 표시를 직접 확인해 주세요(자유 입력 접수는 준비 중, #207).',
              style: T.s(13, 19, c: C.redDeep)),
        ],
        const SizedBox(height: 10),
        Wrap(spacing: 6, runSpacing: 6, children: [
          for (final a in standardAllergens)
            if (!d.ingredients.contains(a))
              Tap(
                label: '$a 추가',
                onTap: () => _add(a),
                child: Container(
                  height: 30,
                  padding: const EdgeInsets.symmetric(horizontal: 10),
                  decoration: BoxDecoration(color: C.subtle, borderRadius: BorderRadius.circular(999)),
                  child: Center(widthFactor: 1, child: Text('+ $a', style: T.s(12.5, 17, w: FontWeight.w600))),
                ),
              ),
        ]),
        const SizedBox(height: 10),
        TextField(
          controller: _input,
          enabled: !widget.locked,
          onSubmitted: _add,
          textInputAction: TextInputAction.done,
          decoration: InputDecoration(
            hintText: '다른 재료 직접 입력 (예: 브로콜리)',
            isDense: true,
            filled: true,
            fillColor: Colors.white,
            suffixIcon: IconButton(tooltip: '추가', onPressed: () => _add(_input.text), icon: const Text('추가')),
            border: OutlineInputBorder(borderRadius: BorderRadius.circular(12), borderSide: const BorderSide(color: C.border)),
            enabledBorder: OutlineInputBorder(borderRadius: BorderRadius.circular(12), borderSide: const BorderSide(color: C.border)),
          ),
        ),
      ],
    ]);
  }
}
