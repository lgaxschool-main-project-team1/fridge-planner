// #386 R2 지적: 베타 과제 2(재료가 없을 때 다시 정하기)의 대체 상품은 제휴 상품 표시 동의(partner_display)가
// 켜져야 보이는데, 앱에 이 동의를 바꾸는 화면이 없었다. 내 가족 › 약관 및 정책에서 부모가 켜고 끈다.
import 'dart:convert';
import 'dart:io';
import 'dart:ui' as ui;

import 'package:flutter/material.dart';
import 'package:flutter/rendering.dart';
import 'package:flutter/services.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:mobile/app/app_model.dart';
import 'package:mobile/app/session.dart';
import 'package:mobile/core/widgets.dart';
import 'package:mobile/core/theme.dart';
import 'package:mobile/features/family/family_screen.dart';
import 'package:shared_preferences/shared_preferences.dart';

http.Response _json(Object body, [int status = 200]) =>
    http.Response.bytes(utf8.encode(jsonEncode(body)), status, headers: {'content-type': 'application/json'});

/// 실연동 세션. 동의 PUT 본문을 [puts]에 모은다.
Future<Session> _session({
  String role = 'parent',
  bool partner = false,
  bool failProfileRefreshAfterSave = false,
  required List<Map<String, Object?>> puts,
}) async {
  final exp = DateTime.now().add(const Duration(minutes: 10)).millisecondsSinceEpoch;
  SharedPreferences.setMockInitialValues({'mode': 'live'});
  FlutterSecureStorage.setMockInitialValues({'oneeat_access_token': 'T1', 'oneeat_access_token_exp': '$exp'});
  var consents = <String, Object?>{
    'household_id': 'H',
    'version': 3,
    'service_use': true,
    'allergy_sensitive_data': true,
    'product_improvement': false,
    'partner_display': partner,
    'policy_version': '2026-12-01',
  };
  return Session.create(
    client: MockClient((req) async {
      final path = req.url.path;
      if (path.endsWith('/v1/me')) {
        return _json({
          'user_id': 'u',
          'households': [
            {'household_id': 'H', 'role': role}
          ]
        });
      }
      if (path.endsWith('/consents')) {
        if (req.method == 'PUT') {
          final body = Map<String, Object?>.from(jsonDecode(req.body) as Map);
          puts.add(body);
          consents = {
            ...consents,
            for (final k in ['service_use', 'allergy_sensitive_data', 'product_improvement', 'partner_display']) k: body[k],
            'version': (consents['version'] as int) + 1,
          };
        }
        return _json(consents);
      }
      if (path.endsWith('/profile')) {
        if (failProfileRefreshAfterSave && puts.isNotEmpty) {
          return _json({'detail': {'code': 'SERVICE_UNAVAILABLE'}}, 503);
        }
        return _json({
          'household_id': 'H',
          'version': 1,
          'members': [
            {'member_id': 'k1', 'kind': 'child', 'nickname': '하늘', 'age': 6, 'affiliation': 'kindergarten'},
          ],
          'adult_count': 1,
          'child_count': 1,
          'adult_goal': null,
          'allergies': [],
        });
      }
      return _json({}, 404);
    }),
  );
}

Future<void> _pumpFamily(WidgetTester tester, AppModel m, {
  Size size = const Size(1200, 6000), double textScale = 1, GlobalKey? captureKey,
}) async {
  tester.view.physicalSize = size;
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.reset);
  await tester.pumpWidget(MaterialApp(
    theme: Platform.environment['ONEEAT_LAYOUT_FONT'] == null ? buildTheme()
        : buildTheme().copyWith(textTheme: buildTheme().textTheme.apply(fontFamily: 'LayoutReview')),
    builder: (context, child) => MediaQuery(
      data: MediaQuery.of(context).copyWith(textScaler: TextScaler.linear(textScale)),
      child: ToastHost(child: child!),
    ),
    home: RepaintBoundary(key: captureKey, child: Scaffold(body: AppScope(model: m, child: const FamilyScreen()))),
  ));
  await tester.pumpAndSettle();
}

Finder _optionalRow(String title) => find.byWidgetPredicate((w) => w is Tap && w.label == title);
Finder get _row => _optionalRow('제휴 상품 표시 동의');

void main() {
  setUpAll(() async {
    final path = Platform.environment['ONEEAT_LAYOUT_FONT'];
    if (path != null) {
      await (FontLoader('LayoutReview')..addFont(Future.value(ByteData.sublistView(File(path).readAsBytesSync())))).load();
    }
  });
  for (final size in [const Size(320, 568), const Size(360, 640), const Size(393, 852)]) {
    for (final scale in [1.0, 1.5, 2.0]) {
      testWidgets('#511 선택 동의 간격 ${size.width} / 글자 $scale', (tester) async {
        final puts = <Map<String, Object?>>[];
        final m = AppModel(await _session(puts: puts));
        addTearDown(m.dispose);
        final captureKey = GlobalKey();
        await _pumpFamily(tester, m, size: size, textScale: scale, captureKey: captureKey);
        for (final title in ['도전 채소 맛봄 기록을 추천에 활용하기', '제휴 상품 표시 동의']) {
          final row = _optionalRow(title);
          await tester.scrollUntilVisible(row, 120,
              scrollable: find.byWidgetPredicate((w) => w is Scrollable && w.axisDirection == AxisDirection.down).first);
          await tester.pump();
          final marker = find.descendant(of: row, matching: find.text('(선택)'));
          final status = find.descendant(of: row, matching: find.text('동의 안 함'));
          expect(marker, findsOneWidget);
          expect(tester.widget<Text>(marker).softWrap, isFalse);
          final a = tester.getRect(marker), b = tester.getRect(status);
          expect(a.overlaps(b), isFalse);
          expect(b.top >= a.bottom + 8 || b.left >= a.right + 12, isTrue);
          expect(a.left, greaterThanOrEqualTo(20));
          expect(a.right, lessThanOrEqualTo(size.width - 20));
          expect(b.right, lessThanOrEqualTo(size.width - 20));
          expect(tester.takeException(), isNull);
        }
        final captureDir = Platform.environment['ONEEAT_CONSENT_CAPTURE'];
        if (captureDir != null) {
          await tester.runAsync(() async {
            final boundary = captureKey.currentContext!.findRenderObject()! as RenderRepaintBoundary;
            final image = await boundary.toImage(pixelRatio: 2);
            final bytes = await image.toByteData(format: ui.ImageByteFormat.png);
            Directory(captureDir).createSync(recursive: true);
            File('$captureDir/consent-${size.width.toInt()}-$scale.png').writeAsBytesSync(bytes!.buffer.asUint8List());
            image.dispose();
          });
        }
        await tester.ensureVisible(find.text('도전 채소 맛봄 기록을 추천에 활용하기'));
        await tester.pump();
        await tester.tap(find.text('도전 채소 맛봄 기록을 추천에 활용하기'));
        await tester.pumpAndSettle();
        final productScroll = find.byWidgetPredicate((w) => w is Scrollable && w.axisDirection == AxisDirection.down).last;
        await tester.scrollUntilVisible(find.text('취소'), 120, scrollable: productScroll);
        await tester.tap(find.text('취소'));
        await tester.pumpAndSettle();
        expect(puts, isEmpty);
        await tester.ensureVisible(find.text('제휴 상품 표시 동의'));
        await tester.pump();
        await tester.tap(find.text('제휴 상품 표시 동의'));
        await tester.pumpAndSettle();
        expect(find.text('제휴 상품 표시에 동의할까요?'), findsOneWidget);
        expect(puts, isEmpty, reason: '동의 내용을 여는 것만으로 저장하지 않는다');
        final sheetScroll = find.byWidgetPredicate((w) => w is Scrollable && w.axisDirection == AxisDirection.down).last;
        await tester.scrollUntilVisible(find.text('동의하기'), 120, scrollable: sheetScroll);
        await tester.pump();
        expect(find.text('동의하기').hitTestable(), findsOneWidget);
        await tester.tap(find.text('동의하기'));
        await tester.pumpAndSettle();
        expect(puts.single['partner_display'], isTrue);
        expect(puts.single['product_improvement'], isFalse);
        await tester.pump(const Duration(seconds: 4));
      });
    }
  }

  testWidgets('부모가 제휴 상품 표시에 동의하면 다른 동의는 그대로 두고 partner_display만 켜서 보낸다', (tester) async {
    final puts = <Map<String, Object?>>[];
    final m = AppModel(await _session(puts: puts));
    addTearDown(m.dispose);
    await _pumpFamily(tester, m);

    expect(find.descendant(of: _row, matching: find.text('동의 안 함')), findsOneWidget);
    await tester.tap(find.text('제휴 상품 표시 동의'));
    await tester.pumpAndSettle();
    expect(find.text('제휴 상품 표시에 동의할까요?'), findsOneWidget);
    expect(find.textContaining('시연용 상품(Mock)'), findsOneWidget);
    expect(find.textContaining('이번 베타의 시연용 상품을 표시할 때는 제휴사에 가족 정보를 보내지 않아요.'), findsOneWidget);

    await tester.tap(find.text('동의하기'));
    await tester.pumpAndSettle();

    expect(puts, hasLength(1));
    expect(puts.single, {
      'service_use': true,
      'allergy_sensitive_data': true,
      'product_improvement': false,
      'partner_display': true,
      'expected_version': 3,
    });
    expect(m.session.consents!.partnerDisplay, isTrue);
    expect(find.descendant(of: _row, matching: find.text('동의함')), findsOneWidget);
    await tester.pump(const Duration(seconds: 4)); // 토스트 정리
  });

  testWidgets('가족 정보 갱신에 실패해도 저장된 제휴 동의와 성공 안내를 유지한다', (tester) async {
    final puts = <Map<String, Object?>>[];
    final m = AppModel(await _session(puts: puts, failProfileRefreshAfterSave: true));
    addTearDown(m.dispose);
    await _pumpFamily(tester, m);

    await tester.tap(find.text('제휴 상품 표시 동의'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('동의하기'));
    await tester.pumpAndSettle();

    expect(puts, hasLength(1));
    expect(m.session.consents!.partnerDisplay, isTrue);
    expect(find.descendant(of: _row, matching: find.text('동의함')), findsOneWidget);
    expect(find.text('제휴 상품 표시 설정을 저장했어요. 가족 정보를 새로 불러오지 못했어요'), findsOneWidget);
    await tester.pump(const Duration(seconds: 4));
  });

  testWidgets('동의한 상태에서 끄면 partner_display만 끄고, 취소하면 보내지 않는다', (tester) async {
    final puts = <Map<String, Object?>>[];
    final m = AppModel(await _session(partner: true, puts: puts));
    addTearDown(m.dispose);
    await _pumpFamily(tester, m);

    expect(find.descendant(of: _row, matching: find.text('동의함')), findsOneWidget);

    await tester.tap(find.text('제휴 상품 표시 동의'));
    await tester.pumpAndSettle();
    expect(find.text('제휴 상품 표시를 끌까요?'), findsOneWidget);
    await tester.tap(find.text('취소'));
    await tester.pumpAndSettle();
    expect(puts, isEmpty);

    await tester.tap(find.text('제휴 상품 표시 동의'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('끄기'));
    await tester.pumpAndSettle();

    expect(puts.single['partner_display'], isFalse);
    expect(puts.single['allergy_sensitive_data'], isTrue, reason: '민감정보 동의는 그대로');
    expect(find.descendant(of: _row, matching: find.text('동의 안 함')), findsOneWidget);
    await tester.pump(const Duration(seconds: 4));
  });

  testWidgets('맛봄 기록 활용에 동의하면 product_improvement만 바꾸고 다시 끌 수 있다 (#309)', (tester) async {
    final puts = <Map<String, Object?>>[];
    final m = AppModel(await _session(puts: puts));
    addTearDown(m.dispose);
    await _pumpFamily(tester, m);

    await tester.tap(find.text('도전 채소 맛봄 기록을 추천에 활용하기'));
    await tester.pumpAndSettle();
    expect(find.textContaining('아이 이름·사진·알레르기는 쓰지 않고'), findsOneWidget);
    await tester.tap(find.text('동의하기'));
    await tester.pumpAndSettle();
    expect(puts.single['product_improvement'], isTrue);
    expect(puts.single['partner_display'], isFalse);
    expect(puts.single['allergy_sensitive_data'], isTrue);

    await tester.tap(find.text('도전 채소 맛봄 기록을 추천에 활용하기'));
    await tester.pumpAndSettle();
    expect(find.text('맛봄 기록 활용 동의를 철회할까요?'), findsOneWidget);
    await tester.tap(find.text('철회하기'));
    await tester.pumpAndSettle();
    expect(puts.last['product_improvement'], isFalse);
    await tester.pump(const Duration(seconds: 4));
  });

  testWidgets('구성원은 동의를 바꿀 수 없다', (tester) async {
    final puts = <Map<String, Object?>>[];
    final m = AppModel(await _session(role: 'member', puts: puts));
    addTearDown(m.dispose);
    await _pumpFamily(tester, m);

    await tester.tap(find.text('제휴 상품 표시 동의'));
    await tester.pumpAndSettle();
    expect(find.text('제휴 상품 표시에 동의할까요?'), findsNothing);
    expect(find.text('동의 변경은 부모만 할 수 있어요'), findsOneWidget);
    expect(puts, isEmpty);
    await tester.pump(const Duration(seconds: 4));
  });
}
