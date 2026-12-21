// 온보딩 아이 등록 저장(#463 리뷰): 목록 PATCH는 전체 교체라, 다른 기기에서 먼저 등록한 보호자·아이와 그 알레르기를
// 지우지 않고 이번 아이만 더한다. 가입 때 보호자 알레르기도 정하면 가족 알레르기가 모두 정해져 도전 채소를 고를 수 있다.
// 코치마크의 도전 채소 단계는 고를 채소가 없거나 목록을 못 받으면 막지 않는다.
import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:mobile/app/app_model.dart';
import 'package:mobile/app/coach_challenge_picker.dart';
import 'package:mobile/app/session.dart';
import 'package:mobile/core/widgets.dart';
import 'package:mobile/data/models.dart';
import 'package:mobile/features/family/onboarding_screen.dart';
import 'package:mobile/features/family/onboarding_steps.dart';
import 'package:shared_preferences/shared_preferences.dart';

http.Response _json(Object body, [int status = 200]) =>
    http.Response.bytes(utf8.encode(jsonEncode(body)), status, headers: {'content-type': 'application/json'});

Map<String, Object?> _profile(int version, List<Map<String, Object?>> members, List<Map<String, Object?>> allergies) => {
      'household_id': 'H',
      'version': version,
      'members': members,
      'adult_count': members.where((m) => m['kind'] == 'adult').length,
      'child_count': members.where((m) => m['kind'] == 'child').length,
      'adult_goal': null,
      'allergies': allergies,
    };

/// 다른 기기에서 먼저 등록한 가족: 보호자 두 명과 아이 한 명, 각자 알레르기가 저장돼 있다
final _existing = _profile(3, [
  {'member_id': 'a1', 'kind': 'adult', 'nickname': '엄마'},
  {'member_id': 'a2', 'kind': 'adult', 'nickname': '아빠'},
  {'member_id': 'k0', 'kind': 'child', 'nickname': '첫째', 'age': 8, 'affiliation': 'elementary_school'},
], [
  {'member_id': 'a1', 'status': 'present', 'ingredients': ['우유']},
  {'member_id': 'a2', 'status': 'absent', 'ingredients': <String>[]},
  {'member_id': 'k0', 'status': 'present', 'ingredients': ['땅콩']},
]);

class _Server {
  _Server(this.profile, {this.challenge, this.noHousehold = false});
  Map<String, Object?> profile;
  final bool noHousehold;
  final http.Response Function()? challenge;
  final patches = <Map<String, dynamic>>[];

  Future<http.Response> call(http.Request req) async {
    final path = req.url.path;
    if (path.endsWith('/v1/me')) {
      return _json({
        'user_id': 'u',
        'households': [
          if (!noHousehold) {'household_id': 'H', 'role': 'parent'}
        ]
      });
    }
    if (path.endsWith('/profile') && req.method == 'PATCH') {
      final body = jsonDecode(req.body) as Map<String, dynamic>;
      patches.add(body);
      profile = _profile((profile['version'] as int) + 1, [
        for (final m in body['members'] as List) Map<String, Object?>.from(m as Map),
      ], [
        for (final a in (body['allergies'] as List? ?? const [])) Map<String, Object?>.from(a as Map),
      ]);
      return _json(profile);
    }
    if (path.endsWith('/profile')) return _json(profile);
    if (path.endsWith('/challenge') && challenge != null) return challenge!();
    return _json({}, 404);
  }
}

Future<(Session, AppModel)> _live(_Server server) async {
  final exp = DateTime.now().add(const Duration(minutes: 10)).millisecondsSinceEpoch;
  SharedPreferences.setMockInitialValues({'mode': 'live'});
  FlutterSecureStorage.setMockInitialValues({'oneeat_access_token': 'T1', 'oneeat_access_token_exp': '$exp'});
  final s = await Session.create(client: MockClient(server.call));
  final m = AppModel(s);
  addTearDown(m.dispose);
  return (s, m);
}

Future<void> _pumpKid(WidgetTester tester, Session s, AppModel m, void Function(List<String>) onDone, {AdultDraft? adult}) async {
  tester.view.physicalSize = const Size(412, 4000);
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.reset);
  await tester.pumpWidget(MaterialApp(
    home: SessionScope(session: s, child: AppScope(model: m, child: ToastHost(child: KidRegisterStep(onDone: onDone, adult: adult)))),
  ));
  await tester.pump();
}

Future<void> _settle(WidgetTester tester) async {
  for (var i = 0; i < 8; i++) {
    await tester.pump(const Duration(milliseconds: 50));
  }
}

void main() {
  testWidgets('첫 화면: 환영 문구·가족 그림·우리 가족 등록하기, 초대 코드는 펼쳐서 입력한다', (tester) async {
    final exp = DateTime.now().add(const Duration(minutes: 10)).millisecondsSinceEpoch;
    SharedPreferences.setMockInitialValues({'mode': 'live'});
    FlutterSecureStorage.setMockInitialValues({'oneeat_access_token': 'T1', 'oneeat_access_token_exp': '$exp'});
    final s = await Session.create(client: MockClient(_Server(_profile(1, [], []), noHousehold: true).call));
    expect(s.householdId, isNull);
    tester.view.physicalSize = const Size(412, 915);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    await tester.pumpWidget(MaterialApp(home: SessionScope(session: s, child: const OnboardingScreen())));
    await tester.pump();
    expect(find.text('환영해요!\n우리 가족만의 공간을\n만들어 볼까요?'), findsOneWidget);
    expect(find.bySemanticsLabel('함께 웃는 우리 가족 그림'), findsOneWidget);
    expect(find.text('우리 가족 등록하기'), findsOneWidget);
    expect(find.byType(TextField), findsNothing, reason: '초대 코드는 접혀 있다');
    await tester.tap(find.text('초대 코드로 참여'));
    await tester.pump();
    expect(find.byType(TextField), findsOneWidget);
    expect(find.text('참여하기'), findsOneWidget);
  });

  testWidgets('이미 등록된 보호자·아이와 그 알레르기는 그대로 두고 이번 아이만 더한다', (tester) async {
    final server = _Server(_existing);
    final (s, m) = await _live(server);
    List<String>? done;
    await _pumpKid(tester, s, m, (n) => done = n);

    await tester.enterText(find.byType(TextField).first, '하린');
    await tester.tap(find.text('없어요').first); // 아이 알레르기 없음
    await tester.pump();
    await tester.tap(find.text('아이 등록 완료'));
    await _settle(tester);

    expect(done, ['하린']);
    final body = server.patches.single;
    expect(body['expected_version'], 3, reason: '저장 직전에 읽은 최신 버전');
    final members = [for (final x in body['members'] as List) (x as Map)['member_id']];
    expect(members.take(3), ['a1', 'a2', 'k0'], reason: '다른 보호자와 기존 아이를 빼지 않는다');
    expect(members, hasLength(4));
    final allergies = {for (final a in body['allergies'] as List) (a as Map)['member_id']: a};
    expect(allergies['a1'], {'member_id': 'a1', 'status': 'present', 'ingredients': ['우유']});
    expect(allergies['a2']!['status'], 'absent');
    expect(allergies['k0'], {'member_id': 'k0', 'status': 'present', 'ingredients': ['땅콩']});
    expect(allergies[members.last]!['status'], 'absent');
  });

  testWidgets('새 가족: 보호자와 아이의 기본 없음 선택을 그대로 저장한다', (tester) async {
    final server = _Server(_profile(1, [], []));
    final (s, m) = await _live(server);
    final adult = AdultDraft();
    adult.name.text = '엄마';
    addTearDown(adult.dispose);
    await _pumpKid(tester, s, m, (_) {}, adult: adult);
    expect(find.text('보호자(나) 알레르기'), findsNothing, reason: '보호자 알레르기는 ② 보호자 등록에서 받는다');

    await tester.enterText(find.byType(TextField).first, '하린');
    await tester.pump();
    await tester.tap(find.text('아이 등록 완료'));
    await _settle(tester);

    final body = server.patches.single;
    final members = body['members'] as List;
    expect([for (final x in members) (x as Map)['kind']], ['adult', 'child']);
    expect((members.first as Map)['nickname'], '엄마', reason: '보호자 등록에서 적은 이름');
    expect([for (final a in body['allergies'] as List) (a as Map)['status']], ['absent', 'absent']);
    expect(s.profile!.allergyKnown, isTrue);
  });

  testWidgets('보호자 알레르기를 "모름"으로 두면 이미 저장된 보호자 알레르기를 덮지 않는다', (tester) async {
    final server = _Server(_existing);
    final (s, m) = await _live(server);
    await _pumpKid(tester, s, m, (_) {});
    await tester.enterText(find.byType(TextField).first, '하린');
    await tester.tap(find.text('아이 등록 완료'));
    await _settle(tester);
    final allergies = {for (final a in server.patches.single['allergies'] as List) (a as Map)['member_id']: a};
    expect(allergies['a1']!['ingredients'], ['우유']);
  });

  testWidgets('신규 기본 없음이 이미 저장된 보호자 알레르기를 덮지 않는다', (tester) async {
    final server = _Server(_existing);
    final (s, m) = await _live(server);
    final adult = AdultDraft();
    addTearDown(adult.dispose);
    await _pumpKid(tester, s, m, (_) {}, adult: adult);
    await tester.enterText(find.byType(TextField).first, '하린');
    await tester.tap(find.text('아이 등록 완료'));
    await _settle(tester);
    final allergies = {for (final a in server.patches.single['allergies'] as List) (a as Map)['member_id']: a};
    expect(allergies['a1'], {'member_id': 'a1', 'status': 'present', 'ingredients': ['우유']});
  });

  group('코치마크 도전 채소 단계는 고를 수 없으면 막지 않는다', () {
    final known = Profile.fromJson(_existing);
    Map<String, Object?> overview(List<Map<String, Object?>> items) => {
          'current': null,
          'version': 1,
          'challenge_status': {'status': 'no_current', 'vegetable': null, 'menu_id': null},
          'options': {'status': 'ok', 'total': items.length, 'items': items, 'next_offset': null, 'hidden': <String>[]},
        };

    testWidgets('고를 채소가 있으면 필수, 목록이 비면 필수가 아니다', (tester) async {
      var items = [
        {'vegetable': '브로콜리', 'selectable': true, 'reason': null},
      ];
      final (s, m) = await _live(_Server(_existing, challenge: () => _json(overview(items))));
      s.profile = known;
      await tester.runAsync(m.challenge.load);
      expect(coachChallengeCanPick(m), isTrue);

      items = [];
      await tester.runAsync(m.challenge.load);
      expect(coachChallengeCanPick(m), isFalse);
    });

    testWidgets('목록 조회에 실패하면 필수가 아니다', (tester) async {
      final (s, m) = await _live(_Server(_existing, challenge: () => _json({'error': {'code': 'STORE_UNAVAILABLE', 'message': 'x'}}, 503)));
      s.profile = known;
      await tester.runAsync(m.challenge.load);
      expect(m.challenge.error, isNotNull);
      expect(coachChallengeCanPick(m), isFalse);
    });

    testWidgets('가족 알레르기가 "모름"이면 필수가 아니다', (tester) async {
      final (s, m) = await _live(_Server(_profile(1, [
        {'member_id': 'a1', 'kind': 'adult', 'nickname': '보호자'},
      ], [])));
      s.profile = Profile.fromJson(_profile(1, [
        {'member_id': 'a1', 'kind': 'adult', 'nickname': '보호자'},
      ], []));
      expect(coachChallengeCanPick(m), isFalse);
    });
  });
}
