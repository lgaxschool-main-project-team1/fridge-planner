import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:mobile/core/api.dart';
import 'package:mobile/data/oneeat_api.dart';
import 'package:mobile/features/fridge/stock_scan.dart';
import 'package:shared_preferences/shared_preferences.dart';

http.Response _json(Object? body, [int status = 200]) =>
    http.Response.bytes(utf8.encode(jsonEncode(body)), status, headers: {'content-type': 'application/json'});

Future<OneEatApi> _api(MockClient client) async {
  SharedPreferences.setMockInitialValues({});
  return OneEatApi(
    ApiClient(baseUrl: 'https://example.test', token: () async => 'token', onUnauthorized: (_) {}, client: client),
    IdempotencyKeys(await SharedPreferences.getInstance()),
  );
}

const _result = {
  'status': 'ok',
  'basis': 'photo_suggestion',
  'recognized': [
    {'ingredient_id': 'egg', 'name': '달걀', 'seen_as': '계란', 'status': 'confirmed'},
    {'ingredient_id': 'tofu', 'name': '두부', 'seen_as': '두부', 'status': 'uncertain'},
  ],
  'unmatched': [
    {
      'name': '파',
      'status': 'confirmed',
      'suggestions': [
        {'ingredient_id': 'green_onion', 'name': '대파'},
      ],
    },
  ],
};

void main() {
  testWidgets('사진 제안 중 부모가 고른 재료만 있어요로 저장한다', (tester) async {
    final puts = <String, Object?>{};
    final api = await _api(
      MockClient((request) async {
        if (request.method == 'PUT') {
          final id = request.url.pathSegments.last;
          puts[id] = jsonDecode(request.body);
          return _json({'ingredient_id': id, 'name': id, 'present': true, 'version': 2, 'state': 'recent'});
        }
        return _json({}, 404);
      }),
    );
    tester.view.physicalSize = const Size(800, 1600);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    bool? popped;
    await tester.pumpWidget(
      MaterialApp(
        home: Builder(
          builder: (context) => TextButton(
            onPressed: () async {
              popped = await Navigator.of(context).push<bool>(
                MaterialPageRoute(
                  builder: (_) => StockScanReviewScreen(
                    api: api,
                    householdId: 'home',
                    result: _result,
                    registered: const {
                      'egg': {'ingredient_id': 'egg', 'version': 1},
                    },
                  ),
                ),
              );
            },
            child: const Text('열기'),
          ),
        ),
      ),
    );
    await tester.tap(find.text('열기'));
    await tester.pumpAndSettle();

    // 확실한 재료만 미리 골라져 있고, 불확실한 재료는 표시만 한다.
    expect(find.text('확실하지 않아요'), findsOneWidget);
    expect(find.text('고른 재료 1개 등록'), findsOneWidget);

    // 목록에 없는 이름은 제안 칩으로 추가한다.
    await tester.ensureVisible(find.widgetWithText(ActionChip, '대파'));
    await tester.tap(find.widgetWithText(ActionChip, '대파'));
    await tester.pumpAndSettle();
    await tester.ensureVisible(find.text('고른 재료 2개 등록'));

    await tester.ensureVisible(find.text('고른 재료 2개 등록'));
    await tester.tap(find.text('고른 재료 2개 등록'));
    await tester.pumpAndSettle();

    expect(puts.keys.toSet(), {'egg', 'green_onion'});
    expect(puts['egg'], {'present': true, 'expected_version': 1});
    expect(puts['green_onion'], {'present': true, 'expected_version': 0});
    expect(popped, isTrue);
    await tester.pump(const Duration(seconds: 5)); // 안내 토스트가 사라질 때까지
  });

  test('재촬영·사용 불가 안내는 신선도를 말하지 않는다', () {
    expect(stockScanProblem({'status': 'retake', 'reason': 'face_detected'}), contains('얼굴'));
    expect(stockScanProblem({'status': 'unavailable', 'reason': 'vision_unavailable'}), contains('직접 등록'));
    for (final reason in ['unreadable', 'image_blurry', 'image_lighting', 'invalid_response']) {
      final text = stockScanProblem({'status': 'retake', 'reason': reason});
      expect(text.contains('상했') || text.contains('신선'), isFalse);
    }
  });

  test('오래 걸린 인식 작업은 버리지 않고 같은 작업으로 다시 확인한다', () async {
    var running = true;
    final reads = <String>[];
    final api = await _api(
      MockClient((request) async {
        reads.add(request.url.path);
        return _json({
          'job_id': 'job-1',
          'graph': 'stock_scan',
          'status': running ? 'running' : 'completed',
          'version': 1,
          'pending_input': null,
          'result_status': running ? null : 'ok',
          'result': running ? null : _result,
        });
      }),
    );

    final first = await waitStockScan(api, 'home', 'job-1', interval: Duration.zero, maxPolls: 2);
    expect(first, {'status': 'pending', 'job_id': 'job-1'});
    expect(stockScanProblem(first), contains('사진 결과 다시 보기'));

    running = false;
    final later = await waitStockScan(api, 'home', 'job-1', interval: Duration.zero);
    expect(later['status'], 'ok');
    expect(reads.toSet(), {'/v1/households/home/jobs/job-1'});
  });
}
