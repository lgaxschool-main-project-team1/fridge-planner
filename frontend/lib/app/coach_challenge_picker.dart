// 코치마크 '아이 도전 채소 고르기'(필수) 단계 안에서 바로 채소를 고르고 2주 도전을 시작한다.
// 도전 달력 화면과 같은 저장(ChallengeStore.save, 시연은 start)을 쓴다. 고르면 코치마크가 다음 안내로 넘어간다.
import 'package:flutter/material.dart';

import '../core/theme.dart';
import '../core/widgets.dart';
import '../features/challenge/challenge_screen.dart' show vegOf;
import '../features/challenge/challenge_store.dart';
import '../features/challenge/veggies.dart';
import '../features/challenge/vegetable_art.dart';
import 'app_model.dart';

const _red = Color(0xFFFF4237);

/// 실연동에서 가족 알레르기가 '모름'이면 도전 채소를 고를 수 없다(도전 달력 화면과 같은 조건).
bool challengeBlockedByAllergy(AppModel m) => !m.isDemo && m.session.profile != null && !m.session.profile!.allergyKnown;

/// 코치마크에서 지금 채소를 고를 수 있는지. 고를 수 없으면(부모가 아님·알레르기 모름·목록 없음·조회 실패)
/// 필수 단계로 막지 않고 이유를 보여 준 뒤 다음으로 넘긴다. 목록을 불러오는 중에는 기다린다.
bool coachChallengeCanPick(AppModel m) {
  if (m.isDemo) return true;
  if (!m.session.isParent || challengeBlockedByAllergy(m)) return false;
  final c = m.challenge;
  if (c.loading || (!c.loaded && c.error == null)) return true;
  return c.error == null && _choicesOf(c).isNotEmpty;
}

/// 고를 수 있는 채소(실연동은 서버가 가족 알레르기·제외 재료를 뺀 목록)
List<Veg> _choicesOf(ChallengeStore c) {
  if (c.live) return [for (final v in c.liveVeggies) if (v.selectable) v].take(8).toList();
  return [for (final id in vegOrder) if (!c.hiddenByAllergy.contains(id)) veggies[id]!].take(8).toList();
}

class CoachChallengePicker extends StatefulWidget {
  const CoachChallengePicker({super.key, required this.model});
  final AppModel model;
  @override
  State<CoachChallengePicker> createState() => _CoachChallengePickerState();
}

class _CoachChallengePickerState extends State<CoachChallengePicker> {
  @override
  void initState() {
    super.initState();
    // 가입 직후에는 가족 알레르기를 막 저장했으니 목록을 새로 받는다(가입 전 목록은 '알레르기 확인 전'이라 비어 있다)
    final m = widget.model;
    if (!m.isDemo && m.session.isParent && !challengeBlockedByAllergy(m) && !m.challenge.loading) {
      WidgetsBinding.instance.addPostFrameCallback((_) {
        if (mounted) m.challenge.load();
      });
    }
  }

  @override
  Widget build(BuildContext context) => ListenableBuilder(listenable: widget.model.challenge, builder: (context, _) => _body());

  Widget _body() {
    final m = widget.model;
    final c = m.challenge;
    if (!m.isDemo && !m.session.isParent) {
      return Text('도전 채소는 부모님이 골라요.', style: T.c13m);
    }
    // 가족 알레르기가 '모름'이면 고를 수 없다(서버 allergy_unconfirmed): 이유를 보이고 다음으로 넘어간다
    if (challengeBlockedByAllergy(m)) {
      return Text('가족 알레르기를 아직 "모름"으로 둔 분이 있어 지금은 고를 수 없어요. 내 가족 탭에서 알레르기를 정한 뒤 도전 달력에서 골라 주세요.',
          style: T.c13m);
    }
    final list = _choicesOf(c);
    if (list.isEmpty) {
      final msg = c.loading || (!c.loaded && c.error == null)
          ? '채소 목록을 불러오는 중이에요'
          : c.error != null
              ? '채소 목록을 불러오지 못했어요. 다음으로 넘어가고 도전 달력에서 골라도 돼요.'
              : '지금 고를 수 있는 채소가 없어요. 도전 달력에서 나중에 골라 주세요.';
      return Row(children: [
        Expanded(child: Text(msg, style: T.c13m)),
        if (!c.loading && c.error != null) TextButton(onPressed: c.load, child: const Text('다시 불러오기')),
      ]);
    }
    final sel = c.draft.isEmpty ? null : vegOf(c, c.draft.first);
    return Column(crossAxisAlignment: CrossAxisAlignment.stretch, mainAxisSize: MainAxisSize.min, children: [
      Wrap(spacing: 6, runSpacing: 6, children: [
        for (final v in list)
          Tap(
            label: v.name,
            selected: c.draft.contains(v.id),
            onTap: c.saving ? null : () => c.pick(v.id),
            child: Container(
              height: 44,
              padding: const EdgeInsets.symmetric(horizontal: 12),
              decoration: BoxDecoration(
                color: c.draft.contains(v.id) ? _red : Colors.white,
                borderRadius: BorderRadius.circular(999),
                border: Border.all(color: c.draft.contains(v.id) ? _red : C.dashed),
              ),
              child: Row(mainAxisSize: MainAxisSize.min, children: [
                VegetableArt(v, size: 28),
                const SizedBox(width: 6),
                Text(v.name,
                    style: T.s(13.5, 19, w: FontWeight.w600, c: c.draft.contains(v.id) ? Colors.white : C.ink)),
              ]),
            ),
          ),
      ]),
      const SizedBox(height: 12),
      Btn(
        sel == null ? '도전할 채소를 골라 주세요' : '${sel.name}${josaRo(sel.name)} 2주 도전 시작',
        color: _red,
        height: 46,
        fontSize: 15,
        radius: 12,
        busy: c.saving,
        onTap: sel == null || !sel.selectable || c.saving ? null : () => _start(c, sel.id, sel.name),
      ),
    ]);
  }

  Future<void> _start(ChallengeStore c, String id, String name) async {
    if (c.live) {
      final msg = await c.save(c.serverNameOf(id));
      showToast(msg ?? '$name 2주 도전을 시작했어요');
      return;
    }
    c.start();
    showToast('$name 2주 도전을 시작했어요 (시연)');
  }
}
