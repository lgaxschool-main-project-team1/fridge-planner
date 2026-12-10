import 'dart:io';

import 'package:flutter_test/flutter_test.dart';
import 'package:mobile/core/api.dart';
import 'package:mobile/data/job_backend.dart';
import 'package:mobile/data/models.dart';
import 'package:mobile/features/jobs/job_runner.dart';

// #210: 응답이 시간 초과·네트워크 오류로 끝나면 바로 작업을 한 번 조회한다.

JobSnapshot _snap(int version, String status) => JobSnapshot(
      jobId: 'j1',
      graph: 'dinner_plan',
      status: status,
      version: version,
      resultStatus: null,
      result: null,
      pending: status == 'needs_input' ? {'type': 'confirm_meal'} : null,
    );

/// 응답은 늘 시간 초과로 끝난다. [acceptedOnServer]면 서버는 실제로 받아 다음 버전으로 넘어가 있다.
class _TimeoutBackend implements JobBackend {
  _TimeoutBackend({required this.acceptedOnServer});
  final bool acceptedOnServer;
  int jobCalls = 0;
  bool responded = false;

  @override
  bool get isMock => false;
  @override
  Future<JobSnapshot> job(String jobId) async {
    jobCalls++;
    return responded && acceptedOnServer ? _snap(6, 'needs_input') : _snap(5, 'needs_input');
  }

  @override
  Future<JobSnapshot> respond(JobSnapshot job, String type, Json data) async {
    responded = true;
    throw ApiException(0, network: true);
  }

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

void main() {
  test('시간 초과 뒤 조회해 단계가 넘어갔으면 보낸 것으로 보고 안내를 지운다', () async {
    final backend = _TimeoutBackend(acceptedOnServer: true);
    final runner = JobRunner(backend, 'j1');
    await runner.refresh();
    expect(backend.jobCalls, 1);

    final sent = await runner.respond('confirm_meal', {'ate': true});

    expect(backend.jobCalls, 2, reason: '시간 초과 직후 바로 한 번 조회');
    expect(sent, isTrue);
    expect(runner.snap!.version, 6);
    expect(runner.error, isNull);
    expect(runner.sending, isFalse);
    runner.dispose();
  });

  test('조회해도 같은 단계면 시간 초과 안내를 남겨 같은 요청으로 다시 보내게 한다', () async {
    final backend = _TimeoutBackend(acceptedOnServer: false);
    final runner = JobRunner(backend, 'j1');
    await runner.refresh();

    final sent = await runner.respond('confirm_meal', {'ate': true});

    expect(backend.jobCalls, 2, reason: '시간 초과 직후 바로 한 번 조회');
    expect(sent, isFalse);
    expect(runner.snap!.version, 5);
    expect(runner.error?.isTimeoutOrNetwork, isTrue, reason: "'응답을 받지 못했어요' 안내 유지");
    expect(runner.sending, isFalse);
    runner.dispose();
  });
}
