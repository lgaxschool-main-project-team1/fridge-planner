import 'dart:async';

import 'package:flutter/material.dart';

import '../../core/api.dart';
import '../../core/theme.dart';
import '../../core/widgets.dart';
import '../../data/oneeat_api.dart';

/// 실제 호출과 팀 Mock을 구분하는 이름. 서버가 준 `source`를 그대로 따른다.
String ovenSourceName(String source) => source == 'thinq_virtual' ? 'LG 가상 오븐' : '팀 Mock 오븐';

/// LG ThinQ 오븐 상태(`runState.currentState`)를 화면 말로 바꾼다.
String ovenStateText(String state) => switch (state) {
      'INITIAL' => '대기 중',
      'PREHEATING' => '예열 중',
      'PREHEATING_IS_DONE' => '예열 완료',
      'COOKING_IN_PROGRESS' => '조리 중',
      'ERROR' => '오류',
      _ => '다른 작업 중',
    };

/// 오늘 승인한 오븐 메뉴의 예열(A11). 누를 때만 앱 → 원잇 서버 → 오븐(팀 Mock 또는 LG 가상 오븐)으로 요청한다.
/// '예열 중'·'예열 완료'는 요청을 보냈다는 뜻이 아니라 오븐에서 읽은 상태일 때만 보여 준다.
class OvenPreheatCard extends StatefulWidget {
  const OvenPreheatCard({super.key, required this.api, required this.householdId, required this.planId});
  final OneEatApi api;
  final String householdId;
  final String planId;

  static const pollEvery = Duration(seconds: 5);

  @override
  State<OvenPreheatCard> createState() => _OvenPreheatCardState();
}

class _OvenPreheatCardState extends State<OvenPreheatCard> {
  String? _source;
  String? _state;
  String? _error;
  bool _busy = false;
  bool _requested = false;
  bool _requestFailed = false;
  Timer? _poll;

  @override
  void initState() {
    super.initState();
    _refresh();
  }

  @override
  void dispose() {
    _poll?.cancel();
    super.dispose();
  }

  /// 오븐을 켜지 않고 출처와 현재 상태만 읽는다.
  Future<void> _refresh() async {
    _poll?.cancel();
    setState(() => _busy = true);
    try {
      _source ??= await widget.api.ovenSource(widget.householdId);
      final state = await widget.api.ovenState(widget.householdId);
      if (!mounted) return;
      _state = state;
      _error = null;
      _requestFailed = false;
      if (state == 'PREHEATING') _poll = Timer(OvenPreheatCard.pollEvery, _refresh);
    } on ApiException catch (e) {
      _error = e.userMessage;
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _preheat() async {
    if (_busy) return;
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      await widget.api.preheatOven(widget.householdId, widget.planId);
      if (!mounted) return;
      _requested = true;
      _state = null;
      await _refresh();
    } on ApiException catch (e) {
      if (!mounted) return;
      setState(() {
        _busy = false;
        _requestFailed = true;
        _error = e.userMessage;
      });
    }
  }

  @override
  Widget build(BuildContext context) {
    final source = _source;
    final (String title, String body, String? action, VoidCallback? onAction) = switch (_state) {
      _ when _requestFailed => ('예열을 요청하지 못했어요', _error ?? '', '다시 시도', _preheat),
      _ when _error != null => (
          _requested ? '예열을 요청했어요' : '오븐 상태를 확인하지 못했어요',
          _requested ? '오븐이 요청을 받았지만 지금 상태는 확인하지 못했어요. $_error' : _error!,
          '상태 다시 확인',
          _refresh,
        ),
      'PREHEATING' => ('예열 중이에요', '끝나면 여기에 알려 드려요.', null, null),
      'PREHEATING_IS_DONE' => ('예열이 끝났어요', '오븐이 뜨거우니 어른이 열어 주세요.', null, null),
      'INITIAL' => ('오븐을 예열할까요?', '누르면 오븐에 예열을 요청해요. 온도는 레시피를 보고 오븐에서 맞춰 주세요.', '오븐 예열', _preheat),
      null => (_requested ? '예열을 요청했어요' : '오븐 예열', '오븐 상태를 확인하고 있어요.', null, null),
      final other => ('지금은 예열할 수 없어요', '오븐 상태: ${ovenStateText(other)}', '상태 다시 확인', _refresh),
    };
    return CardBox(
      color: _error != null ? C.warnBg : Colors.white,
      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        Wrap(spacing: 8, runSpacing: 4, crossAxisAlignment: WrapCrossAlignment.center, children: [
          Semantics(liveRegion: true, child: Text(title, style: T.t16)),
          if (source != null)
            SourceBadge(source == 'thinq_virtual' ? SourceKind.live : SourceKind.teamMock, text: ovenSourceName(source)),
        ]),
        const SizedBox(height: 6),
        Text(body, style: T.c13m),
        if (source == 'team_mock') ...[
          const SizedBox(height: 4),
          Text('시연용 팀 Mock이에요. 실제 LG 오븐은 켜지지 않아요.', style: T.c12m),
        ],
        if (action != null) ...[
          const SizedBox(height: 14),
          Btn(_busy ? '잠시만요' : action, icon: 'oven', sec: true, height: 48, fontSize: 15, radius: 14, onTap: _busy ? null : onAction),
        ],
      ]),
    );
  }
}
