import 'dart:convert';

import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:mobile/core/api.dart';
import 'package:mobile/data/models.dart';
import 'package:mobile/data/oneeat_api.dart';
import 'package:mobile/features/lunch/schedule_draft.dart';
import 'package:shared_preferences/shared_preferences.dart';

/// 급식(그래프 C) 연결: 학교 검색·출처·조회·등록 API와 칸 확인 응답
void main() {
  late SharedPreferences prefs;
  setUp(() async {
    SharedPreferences.setMockInitialValues({});
    prefs = await SharedPreferences.getInstance();
  });

  OneEatApi apiWith(MockClient client) => OneEatApi(
      ApiClient(baseUrl: 'https://example.test/api', token: () async => 'tkn', onUnauthorized: (_) {}, client: client), IdempotencyKeys(prefs));

  group('API', () {
    test('학교 검색은 q·page를 보내고 다음 쪽을 돌려준다', () async {
      late Uri seen;
      final api = apiWith(MockClient((req) async {
        seen = req.url;
        return http.Response(
            jsonEncode({
              'items': [
                {'school_id': 'neis:B10:7010057', 'name': '서울초등학교', 'office_code': 'B10', 'region': '서울특별시'}
              ],
              'next_page': 2
            }),
            200,
            headers: {'content-type': 'application/json; charset=utf-8'});
      }));
      final (items, next) = await api.searchSchools(' 서울초 ');
      expect(seen.path, '/api/v1/schools');
      expect(seen.queryParameters, {'q': '서울초', 'page': '1'});
      expect(items.single.schoolId, 'neis:B10:7010057');
      expect(items.single.region, '서울특별시');
      expect(next, 2);
    });

    test('초등학교 출처는 school_id만, 유치원은 기관 이름만 보낸다', () async {
      final bodies = <Map>[];
      final api = apiWith(MockClient((req) async {
        expect(req.method, 'PUT');
        bodies.add(jsonDecode(req.body) as Map);
        return http.Response(
            jsonEncode({
              'household_id': '00000000-0000-0000-0000-000000000001',
              'version': 3,
              'source': {'kind': 'elementary_school', 'institution_name': '서울초등학교', 'source_id': 'neis:B10:7010057'}
            }),
            200,
            headers: {'content-type': 'application/json; charset=utf-8'});
      }));
      final st = await api.putMealSource('hid', expectedVersion: 2, kind: 'elementary_school', schoolId: 'neis:B10:7010057');
      await api.putMealSource('hid', expectedVersion: 3, kind: 'kindergarten', institutionName: ' 우리 유치원 ');
      expect(bodies[0], {'expected_version': 2, 'kind': 'elementary_school', 'school_id': 'neis:B10:7010057'});
      expect(bodies[1], {'expected_version': 3, 'kind': 'kindergarten', 'institution_name': '우리 유치원'});
      expect(st.version, 3);
      expect(st.source!.isNeis, isTrue);
      expect(st.source!.kindName, '초등학교');
    });

    test('처음 출처는 version 0, source null이다', () async {
      final api = apiWith(MockClient((req) async => http.Response(jsonEncode({'household_id': 'h', 'version': 0, 'source': null}), 200)));
      final st = await api.mealSource('hid');
      expect(st.version, 0);
      expect(st.source, isNull);
    });

    test('급식 조회: 알레르기 번호가 없으면 미확인(null), 급식 없음 확인은 confirmed_empty', () async {
      late Uri seen;
      final api = apiWith(MockClient((req) async {
        seen = req.url;
        return http.Response(
            jsonEncode({
              'source_id': 'neis:B10:7010057',
              'items': [
                {
                  'source_id': 'neis:B10:7010057',
                  'date': '2026-12-03',
                  'meal': 'lunch',
                  'confirmed': true,
                  'confirmed_empty': false,
                  'items': [
                    {'menu': '흰쌀밥', 'allergy_numbers': null},
                    {'menu': '소고기미역국', 'allergy_numbers': [5, 6, 16]},
                  ]
                },
                {'source_id': 'neis:B10:7010057', 'date': '2026-12-04', 'meal': 'lunch', 'confirmed': true, 'confirmed_empty': true, 'items': []},
              ]
            }),
            200,
            headers: {'content-type': 'application/json; charset=utf-8'});
      }));
      final (sourceId, days) = await api.schoolMeals('hid', '2026-12-01', '2026-12-31');
      expect(seen.queryParameters, {'start': '2026-12-01', 'end': '2026-12-31'});
      expect(sourceId, 'neis:B10:7010057');
      expect(days[0].items[0].allergyNumbers, isNull);
      expect(days[0].items[1].allergyNumbers, [5, 6, 16]);
      expect(days[0].mealName, '점심');
      expect(days[1].confirmedEmpty, isTrue);
    });

    test('출처가 없으면 source_id null과 빈 목록', () async {
      final api = apiWith(MockClient((req) async => http.Response(jsonEncode({'source_id': null, 'items': []}), 200)));
      final (sourceId, days) = await api.schoolMeals('hid', '2026-12-01', '2026-12-31');
      expect(sourceId, isNull);
      expect(days, isEmpty);
    });

    test('NEIS 가져오기는 같은 범위 재시도에 같은 키, 다른 범위는 새 키를 쓴다', () async {
      final keys = <String>[];
      final bodies = <Map>[];
      var calls = 0;
      final api = apiWith(MockClient((req) async {
        keys.add(req.headers['Idempotency-Key']!);
        bodies.add(jsonDecode(req.body) as Map);
        calls++;
        if (calls == 1) throw http.ClientException('offline');
        return http.Response(jsonEncode({'job_id': 'job-$calls', 'status': 'queued'}), 202);
      }));
      await expectLater(api.importNeisMeals('hid', '2026-12-01', '2026-12-31'), throwsA(isA<ApiException>()));
      final id = await api.importNeisMeals('hid', '2026-12-01', '2026-12-31');
      await api.importNeisMeals('hid', '2027-01-01', '2027-01-31');
      expect(id, 'job-2');
      expect(keys[0], keys[1]);
      expect(keys[2], isNot(keys[1]));
      expect(bodies[0], {'source_type': 'neis', 'start': '2026-12-01', 'end': '2026-12-31'});
    });

    test('식단표 사진 등록은 기관 이름과 사진 ID를 보낸다', () async {
      late Map body;
      final api = apiWith(MockClient((req) async {
        body = jsonDecode(req.body) as Map;
        expect(req.headers['Idempotency-Key'], isNotNull);
        return http.Response(jsonEncode({'job_id': 'job-9', 'status': 'queued'}), 202);
      }));
      expect(await api.importSchedulePhoto('hid', '우리 유치원', 'img-1'), 'job-9');
      expect(body, {'source_type': 'photo', 'institution_name': '우리 유치원', 'image_id': 'img-1'});
    });
  });

  group('칸 확인(confirm_schedule_cells)', () {
    Json neisPending() => {
          'type': 'confirm_schedule_cells',
          'source_type': 'neis',
          'source_id': 'neis:B10:7010057',
          'start': '2026-12-01',
          'end': '2026-12-31',
          'period': {'year': 2026, 'month': 12},
          'standard_numbers_confirmed': true,
          'image_issues': [],
          'cells': [
            {
              'cell_id': 'cell-1',
              'date': '2026-12-03',
              'meal': 'lunch',
              'meal_label': 'lunch',
              'menus': [
                {'name': '흰쌀밥', 'allergy_numbers': null, 'allergy_marking_raw': '흰쌀밥'},
                {'name': '소고기미역국', 'allergy_numbers': [5, 6, 16], 'allergy_marking_raw': '소고기미역국 (5.6.16)'},
              ],
              'needs_review': false,
              'reason_codes': [],
            },
            {'cell_id': 'cell-2', 'date': '2026-12-04', 'meal': 'lunch', 'meal_label': 'lunch', 'menus': null, 'needs_review': true, 'reason_codes': []},
          ],
        };

    test('읽은 칸은 원래 번호를 유지하고, 읽지 못한 칸은 확인 전까지 저장할 수 없다', () {
      final d = ScheduleDraft.fromPending(neisPending());
      expect(d.ready, isFalse);
      expect(d.openCount, 1);
      final c2 = d.cells[1];
      expect(c2.missing, contains('메뉴'));
      c2.empty = true;
      expect(c2.complete, isTrue);
      expect(c2.settled, isFalse, reason: '확인이 필요한 칸은 부모가 직접 확인해야 한다');
      c2.reviewed = true;
      expect(d.ready, isTrue);
      final a = d.toAnswer();
      expect(a['ranges'], isEmpty);
      final cells = a['cells'] as List;
      expect(cells[0], {
        'cell_id': 'cell-1',
        'date': '2026-12-03',
        'meal': 'lunch',
        'menus': [
          {'name': '흰쌀밥', 'allergy_numbers': null},
          {'name': '소고기미역국', 'allergy_numbers': [5, 6, 16]},
        ],
      });
      expect(cells[1], {'cell_id': 'cell-2', 'date': '2026-12-04', 'meal': 'lunch', 'menus': [], 'confirmed_empty': true});
    });

    test('메뉴 이름을 고치면 그 메뉴의 알레르기 번호는 미확인(null)이 된다', () {
      final d = ScheduleDraft.fromPending(neisPending());
      d.cells[0].menus![1].name = '미역국';
      final menus = (d.toAnswer()['cells'] as List)[0]['menus'] as List;
      expect(menus[1], {'name': '미역국', 'allergy_numbers': null});
    });

    test('새로 더한 칸은 cell_id 없이 보내고, 같은 날짜·끼니가 겹치면 막는다', () {
      final d = ScheduleDraft.fromPending(neisPending());
      d.cells[1]
        ..empty = true
        ..reviewed = true;
      d.cells.add(CellDraft(date: '2026-12-03', meal: 'lunch', menus: [MenuDraft('카레', null)], reviewed: true));
      expect(d.isDuplicate(d.cells.last), isTrue);
      expect(d.ready, isFalse);
      d.cells.last.date = '2026-12-05';
      expect(d.ready, isTrue);
      final added = (d.toAnswer()['cells'] as List).last as Map;
      expect(added.containsKey('cell_id'), isFalse);
      expect(added['menus'], [
        {'name': '카레', 'allergy_numbers': null}
      ]);
    });

    test('NEIS 조회 기간 밖 날짜는 저장할 수 없다', () {
      final d = ScheduleDraft.fromPending(neisPending());
      d.cells[1]
        ..empty = true
        ..reviewed = true
        ..date = '2027-01-02';
      expect(d.outOfRange(d.cells[1]), isTrue);
      expect(d.ready, isFalse);
    });

    test('사진: 연·월을 모르면 부모가 정하고, 잘린 범위는 확인해야 저장된다', () {
      final d = ScheduleDraft.fromPending({
        'source_type': 'photo',
        'source_id': 'photo:우리 유치원',
        'period': {'year': null, 'month': null},
        'standard_numbers_confirmed': false,
        'image_issues': [
          {'reason_code': 'cropped', 'region': 'bottom', 'issue_id': 'range-1'},
          {'reason_code': 'glare', 'region': 'top'},
        ],
        'cells': [
          {'cell_id': 'cell-1', 'date': null, 'meal': 'lunch', 'meal_label': '중식', 'menus': [{'name': '카레라이스', 'allergy_numbers': null}], 'needs_review': true, 'reason_codes': []},
        ],
      });
      expect(d.needsPeriod, isTrue);
      expect(d.imageIssues, ['glare']);
      expect(d.ranges.single.issueId, 'range-1');
      expect(d.openCount, 3); // 연·월, 잘린 범위, 날짜 없는 칸
      d
        ..year = 2026
        ..month = 12;
      d.ranges.single.resolved = true;
      d.cells.single
        ..date = '2026-12-02'
        ..reviewed = true;
      expect(d.ready, isTrue);
      final a = d.toAnswer();
      expect(a['period'], {'year': 2026, 'month': 12});
      expect(a['ranges'], [
        {'issue_id': 'range-1', 'resolved': true}
      ]);
    });
  });

  group('안내 문구', () {
    JobSnapshot snap(String status, Json? result) =>
        JobSnapshot(jobId: 'j', graph: 'school_meal', status: status, version: 1, pending: null, resultStatus: null, result: result);

    test('NEIS 결과(없음·조회 불가·저장값 대체·저장)', () {
      expect(schoolMealResultText(snap('completed', {'status': 'approved', 'lookup_status': 'no_data'})).$1, '이 기간 급식 정보가 없어요');
      expect(schoolMealResultText(snap('completed', {'status': 'approved', 'lookup_status': 'unavailable'})).$1, 'NEIS 조회를 지금 할 수 없어요');
      expect(schoolMealResultText(snap('completed', {'status': 'approved', 'lookup_status': 'cached'})).$2, contains('부모가 확인했던'));
      expect(schoolMealResultText(snap('completed', {'status': 'approved', 'saved_count': 20})).$2, contains('20끼'));
    });

    test('보류 사유와 실패·만료', () {
      expect(schoolMealResultText(snap('completed', {'status': 'held', 'reason': 'needs_confirmation'})).$1, contains('저장하지 않았어요'));
      expect(schoolMealResultText(snap('completed', {'status': 'held', 'reason': 'schedule_unreadable'})).$1, '식단표를 읽지 못했어요');
      expect(schoolMealResultText(snap('failed', null)).$2, contains('저녁 추천은 계속돼요'));
      expect(schoolMealResultText(snap('expired', null)).$1, '확인 기한이 지났어요');
    });

    test('식단표 사진 재요청 사유', () {
      expect(scheduleIssueText(['face_detected']), contains('얼굴'));
      expect(scheduleIssueText(['not_target']), contains('식단표가 아닌'));
      expect(scheduleIssueText(['IMAGE_BLURRY']), contains('흐려요'));
      expect(scheduleIssueText(['schedule_unreadable']), contains('반듯하게'));
    });
  });
}
