import 'package:flutter/material.dart';

import '../../core/theme.dart';
import '../../core/widgets.dart';
import '../../data/models.dart';

const _places = {'soup': '국', 'vegetable': '채소 반찬', 'kimchi': '김치'};

class SideBasket extends StatefulWidget {
  const SideBasket({
    super.key,
    required this.pending,
    required this.sending,
    required this.onContinue,
    this.error,
  });

  final Json pending;
  final bool sending;
  final ValueChanged<List<String>> onContinue;
  final String? error;

  @override
  State<SideBasket> createState() => _SideBasketState();
}

class _SideBasketState extends State<SideBasket> {
  final _selected = <String, String>{};

  @override
  Widget build(BuildContext context) {
    final options = (widget.pending['options'] as List).cast<Json>();
    return Column(
      children: [
        Expanded(
          child: ListView(
            padding: const EdgeInsets.fromLTRB(20, 8, 20, 24),
            children: [
              Text(widget.pending['menu_name'] as String, style: T.t22),
              Text('함께 준비할 반찬을 자리마다 하나씩 담을 수 있어요.', style: T.c13m),
              for (final place in _places.entries)
                if (options.any((item) => item['place'] == place.key)) ...[
                  const SizedBox(height: 16),
                  SectionHead(place.value),
                  for (final item in options.where(
                    (item) => item['place'] == place.key,
                  ))
                    CheckboxListTile(
                      title: Text(item['name'] as String),
                      value: _selected[place.key] == item['menu_id'],
                      onChanged: widget.sending
                          ? null
                          : (selected) {
                              setState(() {
                                if (selected == true) {
                                  _selected[place.key] =
                                      item['menu_id'] as String;
                                } else {
                                  _selected.remove(place.key);
                                }
                              });
                            },
                    ),
                ],
              if (widget.error case final error?)
                NoticeCard(title: error, tone: ChipKind.warn),
            ],
          ),
        ),
        Padding(
          padding: EdgeInsets.fromLTRB(
            20,
            12,
            20,
            12 + MediaQuery.paddingOf(context).bottom,
          ),
          child: Btn(
            _selected.isEmpty ? '메인만 준비하기' : '반찬 ${_selected.length}개와 계속하기',
            busy: widget.sending,
            onTap: () => widget.onContinue([
              for (final place in _places.keys) ?_selected[place],
            ]),
          ),
        ),
      ],
    );
  }
}

Iterable<Widget> sideDishLabels(Object? value) sync* {
  if (value is! List || value.isEmpty) return;
  yield const SizedBox(height: 12);
  for (final dish in value.cast<Json>()) {
    yield Text('${_places[dish['place']]} · ${dish['name']}', style: T.t16);
    if (dish['child_tip'] case final String tip) {
      yield Text('아이 몫 · $tip', style: T.c13m);
    }
  }
}
