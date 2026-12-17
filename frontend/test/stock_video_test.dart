import 'dart:convert';
import 'dart:io';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:mobile/core/api.dart';
import 'package:mobile/data/oneeat_api.dart';
import 'package:mobile/features/fridge/stock_video.dart';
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
  'basis': 'video_suggestion',
  'videos': [
    {'video_id': 'v1', 'status': 'ok'},
    {'video_id': 'v2', 'status': 'too_long'},
  ],
  'items': [
    {'ingredient_id': 'egg', 'name': '달걀', 'direction': 'in', 'suggested_present': true},
    {'ingredient_id': 'tofu', 'name': '두부', 'direction': 'out', 'suggested_present': null},
  ],
  'review': [
    {'name': null, 'reason': 'direction_uncertain', 'video_index': 0},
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
  test('영상을 순서대로 올리고 한 작업으로 읽어 결과를 돌려준다', () async {
    final dir = await Directory.systemTemp.createTemp('oneeat-video');
    addTearDown(() => dir.delete(recursive: true));
    final files = [for (final name in ['a.mp4', 'b.mov']) File('${dir.path}/$name')..writeAsBytesSync([0, 0, 0, 24, 102, 116, 121, 112])];
    final uploads = <String>[];
    Object? scanBody;
    final api = await _api(
      MockClient((request) async {
        final path = request.url.path;
        if (path.endsWith('/stock/videos')) {
          uploads.add(request.headers['content-type'] ?? '');
          return _json({'video_id': 'v${uploads.length}', 'status': 'stored'}, 201);
        }
        if (path.endsWith('/stock/video-scans')) {
          scanBody = jsonDecode(request.body);
          return _json({'job_id': 'job-1', 'status': 'queued'}, 202);
        }
        if (path.endsWith('/jobs/job-1')) {
          return _json({
            'job_id': 'job-1',
            'graph': 'stock_video',
            'status': 'completed',
            'version': 2,
            'result_status': 'ok',
            'result': _result,
          });
        }
        return _json({}, 404);
      }),
    );

    final result = await importFridgeVideos(api, 'home', files, interval: Duration.zero);

    expect(uploads.length, 2);
    expect(uploads.every((type) => type.startsWith('multipart/form-data')), isTrue);
    expect(scanBody, {
      'video_ids': ['v1', 'v2'],
      'video_consent_version': 'video-gemini-v1',
    });
    expect(result['basis'], 'video_suggestion');
  });

  testWidgets('넣은 재료만 있어요로 미리 고르고 꺼낸 재료는 부모가 고른 답만 저장한다', (tester) async {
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
    tester.view.physicalSize = const Size(800, 1800);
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
                  builder: (_) => StockVideoReviewScreen(
                    api: api,
                    householdId: 'home',
                    result: _result,
                    registered: const {
                      'tofu': {'ingredient_id': 'tofu', 'version': 3},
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

    expect(find.text('넣었어요'), findsOneWidget);
    expect(find.text('꺼냈어요 · 아직 남았는지 골라 주세요'), findsOneWidget);
    expect(find.text('영상 1개는 읽지 못했어요.'), findsOneWidget);
    expect(find.textContaining('1개는 무엇을 넣거나 꺼냈는지'), findsOneWidget);
    expect(find.text('고른 재료 1개 저장'), findsOneWidget);

    // 꺼낸 두부: 남지 않았다고 고른다.
    await tester.tap(find.text('없어요').at(1));
    await tester.pump();
    await tester.tap(find.text('고른 재료 2개 저장'));
    await tester.pumpAndSettle();

    expect(puts, {
      'egg': {'present': true, 'expected_version': 0},
      'tofu': {'present': false, 'expected_version': 3},
    });
    expect(popped, isTrue);
    await tester.pump(const Duration(seconds: 5)); // 안내 토스트가 사라질 때까지
  });

  test('영상 안내는 신선도·양을 말하지 않는다', () {
    for (final result in [
      {'status': 'retake', 'reason': 'unreadable'},
      {'status': 'unavailable', 'reason': 'vision_unavailable'},
      {'status': 'pending', 'job_id': 'j'},
    ]) {
      final text = stockVideoProblem(result);
      expect(text.contains('상했') || text.contains('신선'), isFalse);
    }
  });
}
