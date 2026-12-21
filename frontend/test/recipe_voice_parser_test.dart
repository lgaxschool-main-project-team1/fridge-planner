import 'package:flutter_test/flutter_test.dart';
import 'package:mobile/features/menu_more/recipe_voice_parser.dart';

RecipeCommandKind? _kind(String said) => parseRecipeCommand(said)?.kind;

void main() {
  test('생활 단위와 분수를 자연스럽게 읽는다', () {
    expect(spokenText('설탕 2큰술 반, 간장 1½작은술, 양파 1/4개, 두부 ½모, 달걀 2개'),
        '설탕 두 큰술 반, 간장 한 작은술 반, 양파 사분의 일 개, 두부 반 모, 달걀 두 개');
    expect(spokenText('12개월, 1.5개, 100g'), '12개월, 1.5개, 100g');
  });
  test('화면의 숫자 단계는 한자어 숫자로 읽는다', () {
    expect([for (final n in [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 20, 21]) sinoNumber(n)],
        ['일', '이', '삼', '사', '오', '육', '칠', '팔', '구', '십', '십일', '이십', '이십일']);
    expect(spokenText(stepSentence(0, '고등어 물기를 닦아요')), '일단계. 고등어 물기를 닦아요');
    expect(spokenText('3단계까지 있어요'), '삼단계까지 있어요');
  });

  test('일 단계·이단계·세 번째 단계를 숫자 단계로 알아듣는다', () {
    for (final (said, step) in [('1단계 읽어줘', 1), ('일 단계 읽어줘', 1), ('이단계 읽어줘', 2), ('세 번째 단계 읽어줘', 3), ('십일단계 들려줘', 11)]) {
      final command = parseRecipeCommand(said);
      expect(command?.kind, RecipeCommandKind.pick, reason: said);
      expect(command?.step, step, reason: said);
    }
  });

  test('지시서의 명령표대로 동작을 고른다', () {
    expect(_kind('다음'), RecipeCommandKind.next);
    expect(_kind('다음 단계로 넘어가 줘'), RecipeCommandKind.next);
    expect(_kind('완료'), RecipeCommandKind.next);
    expect(_kind('이전'), RecipeCommandKind.prev);
    expect(_kind('다음 단계 읽어줘'), RecipeCommandKind.ahead);
    expect(_kind('지금 단계 다시 읽어줘'), RecipeCommandKind.current);
    expect(_kind('다시'), RecipeCommandKind.again);
    expect(_kind('다시 읽어줘'), RecipeCommandKind.again);
    expect(_kind('3단계'), RecipeCommandKind.pick);
    expect(parseRecipeCommand('삼 단계')?.step, 3);
    expect(looksLikeEcho('3단계', normalizeSpeech('일단계 재료를 준비해요')), isFalse);
    expect(_kind('재생'), RecipeCommandKind.again);
    expect(_kind('그만'), RecipeCommandKind.stop);
    expect(_kind('멈춰'), RecipeCommandKind.stop);
    expect(parseRecipeCommand('2단계로 가')?.kind, RecipeCommandKind.goTo);
    expect(_kind('몇 단계인지 알려줘'), RecipeCommandKind.miss);
  });

  test('부모가 자연스럽게 하는 말도 같은 명령으로 받는다(#409 리뷰)', () {
    for (final next in ['넘겨', '넘겨줘', '다음 거']) {
      expect(_kind(next), RecipeCommandKind.next, reason: next);
    }
    expect(_kind('뒤로'), RecipeCommandKind.prev);
    expect(_kind('뒤로 가 줘'), RecipeCommandKind.prev);
    expect(_kind('멈춰줘'), RecipeCommandKind.stop);
    expect(looksLikeEcho('넘겨줘', normalizeSpeech('일단계 고등어를 씻어요')), isFalse);
    expect(looksLikeEcho('뒤로', normalizeSpeech('일단계 고등어를 씻어요')), isFalse);
  });

  test('긴 문장과 명령이 아닌 말은 무시한다', () {
    expect(parseRecipeCommand('다음으로 보여드릴 기능은 음성 모드입니다'), isNull);
    expect(parseRecipeCommand('고등어가 맛있겠다'), isNull);
    expect(parseRecipeCommand(''), isNull);
  });

  test('앱이 읽는 문장의 일부는 명령으로 받지 않는다', () {
    final spoken = normalizeSpeech(spokenText(stepSentence(1, '팬에 기름을 두르고 다음 재료를 넣어요')));
    expect(looksLikeEcho('팬에 기름을 두르고', spoken), isTrue);
    expect(looksLikeEcho('다음 재료를 넣어요', spoken), isTrue);
    expect(looksLikeEcho('고등어', spoken), isTrue);
    expect(looksLikeEcho('그만', spoken), isFalse);
    expect(looksLikeEcho('1단계 읽어줘', spoken), isFalse);
  });

  test('읽는 도중 스피커 소리와 섞여 들어온 말에서 앱이 읽은 낱말을 빼고 명령만 남긴다', () {
    final spoken = normalizeSpeech(spokenText(stepSentence(0, '고등어 물기를 닦고 소금을 살짝 뿌려요')));
    expect(withoutEcho('물기를 닦고 소금을 멈춰', spoken), '멈춰');
    expect(parseRecipeCommand(withoutEcho('물기를 닦고 소금을 멈춰', spoken))!.kind, RecipeCommandKind.stop);
    expect(parseRecipeCommand(withoutEcho('고등어 물기를 그만', spoken))!.kind, RecipeCommandKind.stop);
    expect(parseRecipeCommand(withoutEcho('소금을 살짝 다음', spoken))!.kind, RecipeCommandKind.next);
    expect(parseRecipeCommand(withoutEcho('닦고 이전', spoken))!.kind, RecipeCommandKind.prev);
    expect(withoutEcho('고등어 물기를 닦고', spoken), '', reason: '앱 목소리만 들리면 남는 말이 없다');
  });
}
