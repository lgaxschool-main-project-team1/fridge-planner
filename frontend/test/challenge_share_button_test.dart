import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:mobile/core/api.dart';
import 'package:mobile/data/oneeat_api.dart';
import 'package:mobile/features/challenge/challenge_share_button.dart';
import 'package:mobile/features/challenge/challenge_store.dart';
import 'package:shared_preferences/shared_preferences.dart';

http.Response _json(Object data, [int status = 200]) => http.Response.bytes(
  utf8.encode(jsonEncode(data)),
  status,
  headers: {'content-type': 'application/json'},
);

Future<ChallengeStore> _store(MockClient client, {bool parent = true}) async {
  SharedPreferences.setMockInitialValues({});
  final prefs = await SharedPreferences.getInstance();
  return ChallengeStore(
      demo: false,
      hid: 'h',
      isParent: parent,
      api: OneEatApi(
        ApiClient(
          baseUrl: 'https://example.test',
          token: () async => 'test',
          onUnauthorized: (_) {},
          client: client,
        ),
        IdempotencyKeys(prefs),
      ),
    )
    ..challengeId = 'existing'
    ..vegId = 'broccoli';
}

void main() {
  testWidgets('카드 미리 보기 취소 시 SDK를 호출하지 않고, 확인하면 허용 데이터만 넘긴다', (tester) async {
    final requests = <String>[];
    final sent = <String>[];
    final store = await _store(
      MockClient((request) async {
        requests.add('${request.method} ${request.url.path}');
        return _json({
          'title': '한 입 도전',
          'vegetable': '브로콜리',
          'tasted_days': 3,
          'child_name': '보내면 안 되는 별칭',
          'image_id': 'photo',
        });
      }),
    );
    addTearDown(store.dispose);
    await tester.pumpWidget(
      MaterialApp(
        home: Scaffold(
          body: ChallengeShareButton(
            store: store,
            kakaoReady: () => true,
            openShare: (text, link) async {
              sent.add('$text|$link');
              throw PlatformException(code: 'CANCELED');
            },
          ),
        ),
      ),
    );

    await tester.tap(find.text('카카오톡 공유 카드'));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 300));
    expect(find.text('한 입 도전'), findsOneWidget);
    expect(find.text('브로콜리 · 한 입 맛본 날 3일'), findsOneWidget);
    expect(find.text('보내면 안 되는 별칭'), findsNothing);
    expect(sent, isEmpty);
    await tester.tap(find.text('취소'));
    await tester.pumpAndSettle();
    expect(sent, isEmpty);

    await tester.tap(find.text('카카오톡 공유 카드'));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 300));
    await tester.tap(find.text('카카오톡 공유 열기'));
    await tester.pumpAndSettle();
    expect(sent, [
      '한 입 도전\n브로콜리 · 한 입 맛본 날 3일'
          '|https://oneeat.duckdns.org/share/challenge?v=%EB%B8%8C%EB%A1%9C%EC%BD%9C%EB%A6%AC&d=3',
    ]);
    expect(
      requests,
      List.filled(2, 'POST /v1/households/h/challenges/existing/share-card'),
    );
  });

  testWidgets('구성원에게 공유 버튼을 표시하지 않고, 앱 키가 없으면 카드도 요청하지 않는다', (tester) async {
    final client = MockClient(
      (_) async => throw StateError('공유 API가 호출되면 안 됨'),
    );
    final member = await _store(client, parent: false);
    final parent = await _store(client);
    addTearDown(member.dispose);
    addTearDown(parent.dispose);
    await tester.pumpWidget(
      MaterialApp(
        home: Scaffold(body: ChallengeShareButton(store: member)),
      ),
    );
    expect(find.text('카카오톡 공유 카드'), findsNothing);
    await tester.pumpWidget(
      MaterialApp(
        home: Scaffold(
          body: ChallengeShareButton(store: parent, kakaoReady: () => false),
        ),
      ),
    );
    await tester.tap(find.text('카카오톡 공유 카드'));
    await tester.pump(const Duration(seconds: 3));
    expect(find.text('카카오톡 공유 열기'), findsNothing);
  });

  testWidgets('현재 도전이 바뀌었으면 공유를 열지 않고 최신 도전을 조회한다', (tester) async {
    final requests = <String>[];
    final store = await _store(
      MockClient((request) async {
        requests.add(request.url.path);
        if (request.method == 'POST') {
          return _json({
            'error': {'code': 'CHALLENGE_NOT_FOUND'},
          }, 404);
        }
        return _json({
          'current': {
            'challenge_id': 'latest',
            'vegetable': '당근',
            'version': 2,
          },
          'version': 2,
          'challenge_status': {'status': 'keep'},
        });
      }),
    );
    addTearDown(store.dispose);
    await tester.pumpWidget(
      MaterialApp(
        home: Scaffold(
          body: ChallengeShareButton(store: store, kakaoReady: () => true),
        ),
      ),
    );
    await tester.tap(find.text('카카오톡 공유 카드'));
    await tester.pumpAndSettle();

    expect(requests, [
      '/v1/households/h/challenges/existing/share-card',
      '/v1/households/h/challenge',
    ]);
    expect(store.challengeId, 'latest');
    await tester.pump(const Duration(seconds: 3));
    expect(find.text('카카오톡 공유 열기'), findsNothing);
  });
}
