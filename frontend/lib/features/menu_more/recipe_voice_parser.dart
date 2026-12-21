// 오늘의 레시피 음성 모드: 숫자 발음과 짧은 음성 명령 해석. 화면·기기 코드와 분리한 순수 함수만 둔다.

const _ones = ['', '일', '이', '삼', '사', '오', '육', '칠', '팔', '구'];
const _native = ['첫', '두', '세', '네', '다섯', '여섯', '일곱', '여덟', '아홉', '열'];

/// 1 → 일, 11 → 십일, 20 → 이십 (1~99)
String sinoNumber(int n) {
  if (n <= 0 || n >= 100) return '$n';
  final tens = n ~/ 10;
  return '${tens == 0 ? '' : '${tens == 1 ? '' : _ones[tens]}십'}${_ones[n % 10]}';
}

/// 화면에는 '1단계'로 쓰고, 읽기 직전에 '일단계'로 바꾼다.
String spokenText(String text) {
  const counts = ['한', '두', '세', '네', '다섯', '여섯', '일곱', '여덟', '아홉', '열'];
  final measures = RegExp(
    r'(?<![\d./])(\d+½?|½|¼|¾|[123]/[234])\s*(큰술|작은술|개|알|모|쪽|마리|장|공기|대|줄기)(?!월|인분|분|시|간|입|당량)',
  );
  return text.replaceAllMapped(measures, (m) {
    final number = m[1]!, unit = m[2]!;
    if (const ['½', '1/2', '2/4'].contains(number)) return '반 $unit';
    if (const ['¼', '1/4'].contains(number)) return '사분의 일 $unit';
    if (const ['¾', '3/4'].contains(number)) return '사분의 삼 $unit';
    if (number == '1/3' || number == '2/3') return '삼분의 ${number == '1/3' ? '일' : '이'} $unit';
    final n = int.tryParse(number.replaceAll('½', ''));
    if (n == null || n < 1 || n > counts.length) return m[0]!;
    return '${counts[n - 1]} $unit${number.endsWith('½') ? ' 반' : ''}';
  }).replaceAllMapped(RegExp(r'(\d+)\s*단계'), (m) => '${sinoNumber(int.parse(m[1]!))}단계');
}

/// 읽는 문장: `1단계. {단계 내용}` (index는 0부터)
String stepSentence(int index, String text) => '${index + 1}단계. $text';

int _toNumber(String word) {
  final digits = int.tryParse(word);
  if (digits != null) return digits;
  final native = _native.indexOf(word == '한' ? '첫' : word);
  if (native >= 0) return native + 1;
  for (var n = 1; n < 100; n++) {
    if (sinoNumber(n) == word) return n;
  }
  return 0;
}

final _numberStep = RegExp(r'(\d+|[일이삼사오육칠팔구십]+|첫|한|두|세|네|다섯|여섯|일곱|여덟|아홉|열)(?:번째)?단계');

/// 띄어쓰기·문장부호를 지우고 '일 단계', '세 번째 단계'를 '1단계', '3단계'로 맞춘다.
String normalizeSpeech(String raw) => raw
    .replaceAll(RegExp(r'''[\s.,!?~"'“”‘’。]'''), '')
    .replaceAllMapped(_numberStep, (m) {
      final n = _toNumber(m[1]!);
      return n > 0 ? '$n단계' : m[0]!;
    });

enum RecipeCommandKind {
  /// 다음 단계로 넘어가서 읽기("다음", "완료")
  next,
  /// 이전 단계로 돌아가서 읽기
  prev,
  /// 넘어가지 않고 N단계만 읽기
  pick,
  /// N단계로 넘어가서 읽기("2단계로 가")
  goTo,
  /// 넘어가지 않고 다음 단계 읽기
  ahead,
  /// 넘어가지 않고 이전 단계 읽기
  behind,
  /// 현재 단계 다시 읽기
  again,
  /// 화면의 현재 단계 다시 읽기(최근에 미리 들은 단계와 구분)
  current,
  /// 읽기 멈추기
  stop,
  /// 단계를 말했지만 알아듣지 못함 → "다시 말해 주세요"
  miss,
}

class RecipeCommand {
  const RecipeCommand(this.kind, [this.step]);
  final RecipeCommandKind kind;

  /// pick·goTo의 단계 번호(1부터)
  final int? step;
}

/// 짧고 분명한 말만 명령으로 받는다. 긴 문장이나 명령이 아닌 말은 null.
RecipeCommand? parseRecipeCommand(String raw) {
  final t = normalizeSpeech(raw);
  if (t.isEmpty || t.length > 18) return null;
  final ask = RegExp('읽어|들려|알려|말해').hasMatch(t);
  final numbered = RegExp(r'(\d+)단계').firstMatch(t);
  final n = numbered == null ? null : int.parse(numbered[1]!);

  if (RegExp('^(이제)?(그만|멈춰|멈춤|정지|스톱|조용)').hasMatch(t) || RegExp('(읽기|읽는거)(그만|멈춰)').hasMatch(t)) {
    return const RecipeCommand(RecipeCommandKind.stop);
  }
  if (n != null && ask) return RecipeCommand(RecipeCommandKind.pick, n);
  if (RegExp(r'^\d+단계$').hasMatch(t)) return RecipeCommand(RecipeCommandKind.pick, n);
  if (t.contains('다음') && ask) return const RecipeCommand(RecipeCommandKind.ahead);
  if (RegExp('이전|전단계').hasMatch(t) && ask) return const RecipeCommand(RecipeCommandKind.behind);
  if (RegExp(r'^(지금|현재|이번|이단계)').hasMatch(t) && (ask || t.contains('다시'))) {
    return const RecipeCommand(RecipeCommandKind.current);
  }
  if (RegExp(r'^(지금|현재|이번|이)?(단계)?(를)?(다시|한번더)(한번)?((읽어|들려|말해).*)?$').hasMatch(t) ||
      (RegExp('지금|현재|이번').hasMatch(t) && ask) ||
      RegExp(r'^(재생|읽어(줘|주세요)?)$').hasMatch(t)) {
    return const RecipeCommand(RecipeCommandKind.again);
  }
  if (RegExp(r'^(자|그럼|이제)?다음(단계)?(으로|로)?(넘어가|가|이동)?(줘|자|요|주세요)?$').hasMatch(t) ||
      RegExp(r'^(다음거|넘겨(줘|주세요)?|완료|다했어요?|요리마치기|요리끝|끝)$').hasMatch(t)) {
    return const RecipeCommand(RecipeCommandKind.next);
  }
  if (RegExp(r'^이전(단계)?(으로|로)?(돌아가|가|이동)?(줘|자|요|주세요)?$').hasMatch(t) ||
      RegExp(r'^뒤로(가|돌아가)?(줘|자|요|주세요)?$').hasMatch(t)) {
    return const RecipeCommand(RecipeCommandKind.prev);
  }
  if (n != null && RegExp(r'^\d+단계(로)?(가|이동)(줘|자|해줘)?$').hasMatch(t)) {
    return RecipeCommand(RecipeCommandKind.goTo, n);
  }
  if (t.contains('단계') && ask) return const RecipeCommand(RecipeCommandKind.miss);
  return null;
}

/// 앱이 방금 읽은 문장([spoken], normalizeSpeech 결과)의 일부를 마이크가 들은 것이면 true.
/// 앱이 읽는 동안에는 명령처럼 생긴 말만 받는다.
bool looksLikeEcho(String heard, String spoken) {
  final t = normalizeSpeech(heard);
  return t.isEmpty || spoken.contains(t) || parseRecipeCommand(t) == null;
}

/// 앱이 읽는 동안 들은 말에서 앱이 읽은 문장([spoken], normalizeSpeech 결과)의 낱말을 뺀다.
/// 스피커 소리와 부모의 말이 한 문장으로 섞여 들어오므로("소금을 살짝 멈춰"), 남은 말("멈춰")로 명령을 판단한다.
String withoutEcho(String heard, String spoken) => heard
    .split(RegExp(r'\s+'))
    .where((word) {
      final t = normalizeSpeech(word);
      return t.isNotEmpty && !spoken.contains(t);
    })
    .join(' ');
