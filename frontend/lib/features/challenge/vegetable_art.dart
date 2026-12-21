import 'package:flutter/material.dart';

import '../../core/art.dart';
import 'veggies.dart';

/// 선택 화면의 장식용 그림. 선택 가능 여부와 알레르기 판정은 서버 값을 따른다.
class VegetableArt extends StatelessWidget {
  const VegetableArt(this.vegetable, {super.key, this.size = 48});

  final Veg vegetable;
  final double size;

  static const _assets = {
    'carrot': 'carrot',
    'tomato': 'tomato',
    'pumpkin': 'pumpkin',
  };
  static const _cells = {
    'broccoli': 0,
    'zucchini': 1,
    'paprika': 2,
    'spinach': 3,
    'mushroom': 4,
    'cabbage': 5,
    '양배추': 5,
  };

  @override
  Widget build(BuildContext context) {
    final asset = _assets[vegetable.id];
    final cell = _cells[vegetable.id];
    final fallback = Center(child: SvgArt(vegetable.svg));
    return ExcludeSemantics(
      child: SizedBox.square(
        dimension: size,
        child: asset != null
            ? Image.asset('assets/allergens/$asset.webp', fit: BoxFit.contain,
                errorBuilder: (_, _, _) => fallback)
            : cell == null
                ? fallback
                : ClipRect(
                    child: OverflowBox(
                      minWidth: size * 3,
                      maxWidth: size * 3,
                      minHeight: size * 2,
                      maxHeight: size * 2,
                      alignment: Alignment((cell % 3) - 1.0, (cell ~/ 3) * 2.0 - 1),
                      child: Image.asset(
                        'assets/allergens/challenge_vegetables_3d.png',
                        width: size * 3,
                        height: size * 2,
                        fit: BoxFit.fill,
                        errorBuilder: (_, _, _) => fallback,
                      ),
                    ),
                  ),
      ),
    );
  }
}
