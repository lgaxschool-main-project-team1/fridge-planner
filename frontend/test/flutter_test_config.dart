import 'dart:async';

import 'package:mobile/features/family/onboarding_steps.dart';

/// 모든 테스트 공통 설정: 끝없이 도는 진행 노드 고리(아우라)를 꺼서 pumpAndSettle이 끝나게 한다.
Future<void> testExecutable(FutureOr<void> Function() testMain) async {
  OnboardingNodes.pulse = false;
  await testMain();
}
