import 'dart:io';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:mobile/core/widgets.dart';
import 'package:mobile/data/job_backend.dart';
import 'package:mobile/data/models.dart';
import 'package:mobile/features/dinner/dinner_flow_screen.dart';
import 'package:mobile/features/jobs/job_runner.dart';

/// 대체 상품(A4a) 대기 하나를 돌려주는 가짜 백엔드
class _Backend implements JobBackend {
  _Backend(this.type, this.source);
  final String type;
  final String? source;
  @override
  bool get isMock => false;
  @override
  Future<JobSnapshot> job(String jobId) async => JobSnapshot(
        jobId: 'j1',
        graph: 'dinner_plan',
        status: 'needs_input',
        version: 3,
        resultStatus: null,
        result: null,
        pending: {
          'type': type,
          'product': {'product_id': 'partner-mock-001', 'name': '시연용 두부 채소 도시락', 'is_partner': true, if (source != null) 'source': source},
        },
      );
  @override
  Future<JobSnapshot> respond(JobSnapshot job, String type, Json data) => throw UnimplementedError();
  @override
  Future<String> startDinner(String mealDate) async => 'j1';
  @override
  Future<DinnerPlanDetail> plan(String planId) => throw UnimplementedError();
  @override
  Future<List<DinnerPlanItem>> plansBetween(String start, String end) async => const [];
  @override
  Future<(List<DinnerPlanItem>, String?)> planPage({String? cursor, int limit = 20}) async => (const <DinnerPlanItem>[], null);
  @override
  Future<String> uploadImage(String imageType, File? file, String action) async => 'img';
}

Future<void> _pump(WidgetTester tester, String type, String? source) async {
  final runner = JobRunner(_Backend(type, source), 'j1');
  await runner.refresh();
  await tester.pumpWidget(MaterialApp(home: Scaffold(body: SubstituteView(runner: runner))));
  await tester.pump();
}

SourceBadge _badge(WidgetTester tester) => tester.widget<SourceBadge>(find.byType(SourceBadge));

void main() {
  group('대체 상품 출처 배지(PR 297 리뷰)', () {
    test('partner_mock은 시연용 제휴 상품(Mock), team_mock은 팀 Mock', () {
      expect(substituteSourceBadge('partner_mock'), (SourceKind.mock, '시연용 제휴 상품(Mock)'));
      expect(substituteSourceBadge('team_mock'), (SourceKind.teamMock, '팀 Mock'));
    });

    test('대소문자·앞뒤 공백이 달라도 Mock으로 표시한다(PR 303 후속 리뷰)', () {
      expect(substituteSourceBadge('PARTNER_MOCK'), (SourceKind.mock, '시연용 제휴 상품(Mock)'));
      expect(substituteSourceBadge(' Team_Mock '), (SourceKind.teamMock, '팀 Mock'));
    });

    test('출처가 없거나 실제 제휴로 정해지지 않은 값은 제휴 상품이 아니라 출처 미확인(PR 303 후속 리뷰)', () {
      for (final s in [null, '', 'partner', 'unknown']) {
        expect(substituteSourceBadge(s), (SourceKind.pending, '출처 미확인'), reason: '$s');
      }
    });

    testWidgets('출처가 없는 상품 카드에는 제휴 상품 배지가 붙지 않는다', (tester) async {
      await _pump(tester, 'approve_substitute', null);
      expect(_badge(tester).kind, SourceKind.pending);
      expect(find.text('출처 미확인'), findsOneWidget);
      expect(find.text('제휴 상품'), findsNothing);
    });

    for (final type in ['choose_substitute', 'approve_substitute']) {
      testWidgets('$type: partner_mock 상품을 실제 제휴 상품으로 표시하지 않는다', (tester) async {
        await _pump(tester, type, 'partner_mock');
        expect(_badge(tester).kind, SourceKind.mock);
        expect(find.text('시연용 제휴 상품(Mock)'), findsOneWidget);
        expect(find.text('제휴 상품'), findsNothing);
      });
    }

    testWidgets('선택 화면은 급식 겹침이 아니라 상품 성분을 확인했다고 말한다', (tester) async {
      await _pump(tester, 'choose_substitute', 'partner_mock');
      expect(find.text('가족 알레르기와 상품 성분을 확인한 대체 상품 1개예요.'), findsOneWidget);
      expect(find.textContaining('급식 겹침'), findsNothing);
    });
  });
}
