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
    {'ingredient_id': 'egg', 'name': '달걀', 'direction': 'in', 'suggested_present': true, 'stock_version': 0},
    {'ingredient_id': 'tofu', 'name': '두부', 'direction': 'out', 'suggested_present': null, 'stock_version': 3},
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
  test('조리 후 잔량은 최신 영상에만 참고용으로 표시한다', () {
    final row = {'stock_version': 3, 'counted': {'in': 10, 'out': 0}};
    final stock = {'version': 3, 'state': 'estimated', 'quantity_estimated': true, 'quantity_unit': '개', 'quantity': 8};
    expect(stockVideoEstimate(row, stock), contains('약 18개'));
    expect(stockVideoEstimate(row, {...stock, 'version': 4}), isNull);
    expect(stockVideoEstimate(row, {...stock, 'quantity_unit': 'g'}), isNull);
    expect(stockVideoEstimate({...row, 'count_check': true}, stock), isNull);
  });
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

  testWidgets('영상에서 센 개수는 계산된 총 개수로 채우고 부모가 고친 값으로 저장한다', (tester) async {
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
    await tester.pumpWidget(
      MaterialApp(
        home: StockVideoReviewScreen(
          api: api,
          householdId: 'home',
          result: const {
            'status': 'ok',
            'videos': [
              {'video_id': 'v1', 'status': 'ok'},
            ],
            'items': [
              {
                'ingredient_id': 'egg',
                'name': '달걀',
                'direction': 'in',
                'suggested_present': true, 'stock_version': 4,
                'counted': {'in': 6, 'out': 0},
                'suggested_quantity': 9,
              },
              {
                'ingredient_id': 'apple',
                'name': '사과',
                'direction': 'in',
                'suggested_present': true, 'stock_version': 0,
                'counted': {'in': 2, 'out': 0},
                'suggested_quantity': null,
              },
              {
                'ingredient_id': 'tofu',
                'name': '두부',
                'direction': 'in',
                'suggested_present': true, 'stock_version': 0,
                'counted': null,
                'suggested_quantity': null,
              },
              {
                'ingredient_id': 'tofu',
                'name': '두부',
                'direction': 'in',
                'suggested_present': true, 'stock_version': 0,
                'counted': null,
                'suggested_quantity': null,
              },
              {
                'ingredient_id': 'egg_tray',
                'name': '달걀판',
                'direction': 'in',
                'suggested_present': null, 'stock_version': 0,
                'counted': {'in': 25, 'out': 0},
                'suggested_quantity': null,
                'count_check': true,
              },
            ],
            'review': [],
            'unmatched': [],
          },
          registered: const {
            'egg': {'ingredient_id': 'egg', 'version': 4, 'present': true, 'quantity': 3, 'quantity_unit': '개'},
          },
        ),
      ),
    );
    await tester.pumpAndSettle();

    expect(find.text('영상에서 센 개수: 넣은 6개'), findsOneWidget);
    expect(find.text('영상에서 센 개수: 넣은 2개'), findsOneWidget);
    // 개수를 센 재료만 개수 칸이 있다. 기존 개수를 모르면 비워 두고 직접 세게 한다.
    expect(find.byType(TextField), findsNWidgets(2));
    // 25개처럼 많이 센 개수는 있어요를 고르면 다시 세어 보라고 알린다.
    await tester.tap(find.text('있어요').last);
    await tester.pump();
    expect(find.text('저장하기 전에 지금 남은 개수를 직접 세어 주세요'), findsOneWidget);
    expect(find.text('25'), findsNothing); // 센 개수는 안내로만 보이고 칸은 비어 있다
    await tester.tap(find.text('있어요').last);
    await tester.pump();
    expect(find.text('9'), findsOneWidget);
    expect(find.text('직접 세어 적어 주세요'), findsOneWidget);

    await tester.enterText(find.byType(TextField).first, '0');
    await tester.pump();
    expect(find.text('1 이상 숫자로 적어 주세요'), findsOneWidget);
    await tester.tap(find.text('고른 재료 3개 저장'));
    await tester.pump();
    expect(puts, isEmpty);

    await tester.enterText(find.byType(TextField).first, '8');
    await tester.pump();
    await tester.tap(find.text('고른 재료 3개 저장'));
    await tester.pumpAndSettle();

    expect(puts, {
      'egg': {
        'present': true,
        'expected_version': 4,
        'quantity': {'value': 8, 'unit': '개'},
      },
      'apple': {'present': true, 'expected_version': 0},
      'tofu': {'present': true, 'expected_version': 0},
    });
    await tester.pump(const Duration(seconds: 5));
  });

  testWidgets('부모가 영상이 읽은 재료를 바꾸고 빠진 재료를 직접 더해 저장한다', (tester) async {
    final puts = <String, Object?>{};
    final api = await _api(
      MockClient((request) async {
        if (request.method == 'GET' && request.url.path.endsWith('/stock/ingredients')) {
          final q = request.url.queryParameters['q'];
          return _json([
            if (q == '순두부') {'ingredient_id': 'soft_tofu', 'name': '순두부'},
            if (q == '대파') {'ingredient_id': 'green_onion', 'name': '대파'},
          ]);
        }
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
    await tester.pumpWidget(
      MaterialApp(
        home: StockVideoReviewScreen(
          api: api,
          householdId: 'home',
          result: const {
            'status': 'ok',
            'videos': [
              {'video_id': 'v1', 'status': 'ok'},
            ],
            'items': [
              {
                'ingredient_id': 'tofu',
                'name': '두부',
                'direction': 'in',
                'suggested_present': true, 'stock_version': 0,
                'counted': null,
                'suggested_quantity': null,
              },
            ],
            'review': [],
            'unmatched': [],
          },
          registered: const {
            'soft_tofu': {'ingredient_id': 'soft_tofu', 'version': 5},
          },
        ),
      ),
    );
    await tester.pumpAndSettle();

    await tester.tap(find.text('다른 재료로 바꾸기'));
    await tester.pumpAndSettle();
    await tester.enterText(find.byType(TextField), '순두부');
    await tester.testTextInput.receiveAction(TextInputAction.search);
    await tester.pumpAndSettle();
    await tester.tap(find.widgetWithText(ListTile, '순두부'));
    await tester.pumpAndSettle();
    expect(find.text('영상에서는 ‘두부’로 보였어요'), findsOneWidget);

    await tester.tap(find.text('빠진 재료 직접 추가'));
    await tester.pumpAndSettle();
    await tester.enterText(find.byType(TextField), '대파');
    await tester.testTextInput.receiveAction(TextInputAction.search);
    await tester.pumpAndSettle();
    await tester.tap(find.widgetWithText(ListTile, '대파'));
    await tester.pumpAndSettle();

    await tester.tap(find.text('고른 재료 2개 저장'));
    await tester.pumpAndSettle();
    expect(puts, {
      'soft_tofu': {'present': true, 'expected_version': 5},
      'green_onion': {'present': true, 'expected_version': 0},
    });
    await tester.pump(const Duration(seconds: 5));
  });

  testWidgets('이미 목록에 있는 재료로 바꾸면 그 줄의 답과 개수를 그대로 둔다', (tester) async {
    final puts = <String, Object?>{};
    final api = await _api(
      MockClient((request) async {
        if (request.method == 'GET' && request.url.path.endsWith('/stock/ingredients')) {
          return _json([
            {'ingredient_id': 'egg', 'name': '달걀'},
          ]);
        }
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
    await tester.pumpWidget(
      MaterialApp(
        home: StockVideoReviewScreen(
          api: api,
          householdId: 'home',
          result: const {
            'status': 'ok',
            'videos': [
              {'video_id': 'v1', 'status': 'ok'},
            ],
            'items': [
              {
                'ingredient_id': 'egg',
                'name': '달걀',
                'direction': 'in',
                'suggested_present': true, 'stock_version': 0,
                'counted': {'in': 2, 'out': 0},
                'suggested_quantity': 5,
              },
              {
                'ingredient_id': 'tofu',
                'name': '두부',
                'direction': 'in',
                'suggested_present': true, 'stock_version': 0,
                'counted': null,
                'suggested_quantity': null,
              },
            ],
            'review': [],
            'unmatched': [],
          },
          registered: const {},
        ),
      ),
    );
    await tester.pumpAndSettle();
    await tester.enterText(find.byType(TextField), '4');
    await tester.pump();

    // 두부 줄을 이미 있는 달걀로 바꾼다.
    await tester.tap(find.text('다른 재료로 바꾸기').last);
    await tester.pumpAndSettle();
    await tester.enterText(find.byType(TextField).last, '달걀');
    await tester.testTextInput.receiveAction(TextInputAction.search);
    await tester.pumpAndSettle();
    await tester.tap(find.widgetWithText(ListTile, '달걀').last);
    await tester.pumpAndSettle();

    expect(find.text('두부'), findsNothing);
    expect(find.text('달걀'), findsOneWidget);
    await tester.tap(find.text('고른 재료 1개 저장'));
    await tester.pumpAndSettle();
    expect(puts, {
      'egg': {
        'present': true,
        'expected_version': 0,
        'quantity': {'value': 4, 'unit': '개'},
      },
    });
    await tester.pump(const Duration(seconds: 5));
  });

  testWidgets('판독 뒤 \'없어요\'로 저장한 재료는 미리 고르지 않아 일괄 저장에서 빠진다', (tester) async {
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
    await tester.pumpWidget(
      MaterialApp(
        home: StockVideoReviewScreen(
          api: api,
          householdId: 'home',
          result: const {
            'status': 'ok',
            'videos': [
              {'video_id': 'v1', 'status': 'ok'},
            ],
            'items': [
              // 판독 때 달걀 행이 없어(0) 넣은 2개를 그대로 제안했다.
              {
                'ingredient_id': 'egg',
                'name': '달걀',
                'direction': 'in',
                'suggested_present': true,
                'stock_version': 0,
                'counted': {'in': 2, 'out': 0},
                'suggested_quantity': 2,
              },
              {
                'ingredient_id': 'tofu',
                'name': '두부',
                'direction': 'in',
                'suggested_present': true,
                'stock_version': 0,
                'counted': null,
                'suggested_quantity': null,
              },
            ],
            'review': [],
            'unmatched': [],
          },
          // 그 뒤 부모가 재고 화면에서 달걀을 '없어요'로 저장했다.
          registered: const {
            'egg': {'ingredient_id': 'egg', 'version': 1, 'present': false},
          },
        ),
      ),
    );
    await tester.pumpAndSettle();

    expect(find.text('영상을 읽은 뒤 이 재료를 다시 저장했어요. 지금 상태로 골라 주세요'), findsOneWidget);
    expect(find.text('고른 재료 1개 저장'), findsOneWidget); // 두부만 미리 골라짐
    await tester.tap(find.text('고른 재료 1개 저장'));
    await tester.pumpAndSettle();
    expect(puts.keys, ['tofu']);
    await tester.pump(const Duration(seconds: 5));
  });

  testWidgets('판독 뒤 바뀐 재료를 직접 고르면 개수 칸은 비어 있다', (tester) async {
    final api = await _api(MockClient((request) async => _json({}, 404)));
    tester.view.physicalSize = const Size(800, 1800);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    await tester.pumpWidget(
      MaterialApp(
        home: StockVideoReviewScreen(
          api: api,
          householdId: 'home',
          result: const {
            'status': 'ok',
            'videos': [
              {'video_id': 'v1', 'status': 'ok'},
            ],
            'items': [
              {
                'ingredient_id': 'egg',
                'name': '달걀',
                'direction': 'in',
                'suggested_present': true,
                'stock_version': 4,
                'counted': {'in': 2, 'out': 0},
                'suggested_quantity': 12,
              },
            ],
            'review': [],
            'unmatched': [],
          },
          // 같은 수량으로 다시 저장해 버전만 올라간 경우도 옛 제안을 쓰지 않는다.
          registered: const {
            'egg': {'ingredient_id': 'egg', 'version': 5, 'present': true, 'quantity': 10, 'quantity_unit': '개'},
          },
        ),
      ),
    );
    await tester.pumpAndSettle();
    expect(find.byType(TextField), findsNothing);
    await tester.tap(find.text('있어요'));
    await tester.pumpAndSettle();
    final field = tester.widget<TextField>(find.byType(TextField));
    expect(field.controller!.text, isEmpty);
    expect(find.text('직접 세어 적어 주세요'), findsOneWidget);
    expect(find.text('영상에서 센 개수: 넣은 2개'), findsOneWidget);
  });

  test('판독 때 본 재고 버전과 같을 때만 영상 결과로 미리 채운다', () {
    expect(stockVideoCurrent({'stock_version': 4}, {'version': 4}), isTrue);
    expect(stockVideoCurrent({'stock_version': 4}, {'version': 5}), isFalse); // 그 사이 저장(같은 수량 포함)
    expect(stockVideoCurrent({'stock_version': 0}, null), isTrue); // 그때도 지금도 등록 안 됨
    expect(stockVideoCurrent({'stock_version': 0}, {'version': 1, 'present': false}), isFalse); // 판독 뒤 '없어요'
    expect(stockVideoCurrent({}, null), isFalse); // 버전을 모르는 결과
  });

  test('센 개수 안내와 입력 확인', () {
    expect(stockVideoCountText({'counted': {'in': 6, 'out': 2}}), '영상에서 센 개수: 넣은 6개 · 꺼낸 2개');
    expect(stockVideoCountText({'counted': null}), isNull);
    expect(stockVideoCountText({}), isNull);
    expect(stockVideoCountInput(' 12 '), 12);
    for (final raw in ['', '0', '1.5', '-1', 'abc']) {
      expect(stockVideoCountInput(raw), isNull);
    }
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
