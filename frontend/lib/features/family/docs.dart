import 'package:flutter/material.dart';

import '../../core/art.dart';
import '../../core/theme.dart';
import '../../core/widgets.dart';

/// 문서 블록: (종류, 내용). h=제목, p=문단, li=목록, t=표(행 목록), e=시행일
typedef DocBlock = (String, Object);

const docTitles = {
  'tos': '서비스 이용약관',
  'pp': '개인정보처리방침',
  'sen': '민감정보 수집·이용 동의',
  'store': '앱 개인정보 보호 요약',
  'oss': '오픈소스 라이선스',
  'leave': '회원 탈퇴',
};

/// HTML DOC 내용. 법무 검토 전 초안이며 화면에 '초안'으로 표시한다.
/// 처리방침 수탁자는 HTML(Supabase·Firebase)과 달리 저장소 문서로 확인되는 구성으로 바꿨다(문서 갱신 필요).
const Map<String, List<DocBlock>> docs = {
  'tos': [
    ('e', '시행일 2026년 12월 1일'),
    ('h', '제1조 (목적)'),
    ('p', '이 약관은 원잇(이하 "회사")이 제공하는 저녁 식단 추천 서비스 원잇(이하 "서비스")의 이용 조건과 절차, 회사와 회원의 권리·의무 및 책임을 정합니다.'),
    ('h', '제2조 (서비스의 제공 범위)'),
    ('li', ['아이 급식과 겹치지 않는 저녁 메뉴 추천', '냉장고 재료 확인과 알레르기 성분 확인 안내', '아이 급식 식단 불러오기', '채소 한 입 도전 달력', '가족 식단 분석 리포트', 'LG ThinQ 기기 연동(사용자가 연결한 경우)']),
    ('h', '제3조 (회원 가입과 탈퇴)'),
    ('p', '회원은 약관과 개인정보 수집·이용에 동의하고 가입합니다. 회원은 언제든지 탈퇴를 요청할 수 있습니다. 앱 안의 탈퇴 처리는 준비 중이며, 그전까지 [내 가족 › 회원 탈퇴] 화면의 안내에 따라 운영팀에 요청하면 처리합니다.'),
    ('h', '제4조 (회원의 의무)'),
    ('p', '회원은 가족 구성원과 아이의 정보를 사실대로 입력해야 하며, 아이 이름은 별칭으로 입력합니다. 계정을 다른 사람에게 빌려주거나 양도할 수 없습니다. 가족을 초대할 때는 초대받는 사람의 동의를 얻어야 합니다.'),
    ('h', '제5조 (금지 행위)'),
    ('li', ['다른 사람의 정보를 도용하거나 거짓 정보를 등록하는 행위', '자동화 프로그램으로 서비스에 비정상적으로 접근하거나 데이터를 수집하는 행위', '추천·리포트 기능을 반복 호출하는 등 서비스 운영을 방해하는 행위', '서비스를 역설계하거나 상업적으로 무단 이용하는 행위']),
    ('h', '제6조 (서비스의 변경과 중단)'),
    ('p', '회사는 운영상·기술상 필요한 경우 서비스 내용을 변경할 수 있으며, 변경 7일 전에 앱 안에서 알립니다. 회원에게 불리한 변경은 30일 전에 알립니다.'),
    ('h', '제7조 (저작권)'),
    ('p', '회원이 올린 식사 사진과 기록의 권리는 회원에게 있으며, 회사는 서비스 제공에 필요한 범위에서만 이용합니다. 아동 데이터는 판매·광고 타깃팅에 쓰지 않습니다.'),
    ('h', '제8조 (건강 정보 면책)'),
    ('p', '본 서비스가 제공하는 식단 분석 점수 및 조언은 일반적인 영양학 자료를 바탕으로 한 참고 정보이며, 전문적인 의학적 진단, 치료 또는 처방을 대체하지 않습니다. 알레르기·질환이 있는 경우 반드시 의사 또는 전문가와 상담해 주세요. 제품 성분은 실제 포장의 표시 사항을 우선으로 확인해 주세요.'),
    ('h', '제9조 (책임의 제한)'),
    ('p', '회사는 천재지변, 회원의 귀책 사유, 급식 기관이나 제조사가 제공한 정보의 오류로 생긴 손해에 대해 책임지지 않습니다. 다만 회사의 고의 또는 중대한 과실로 생긴 손해는 예외로 합니다.'),
  ],
  'pp': [
    ('e', '시행일 2026년 12월 1일'),
    ('p', '원잇은 「개인정보 보호법」에 따라 이용자의 개인정보를 보호하고 관련 고충을 원활하게 처리하기 위해 다음과 같이 처리방침을 둡니다.'),
    ('h', '1. 수집하는 개인정보 항목'),
    ('t', [
      ['구분', '항목'],
      ['필수', '카카오 계정 식별자, 가족 구성(별칭·어른/아이·나이), 아이가 다니는 기관 유형'],
      ['선택', '식사 사진(냉장고·접시·식단표), 식사 기록'],
      ['민감정보(별도 동의)', '가족 구성원의 알레르기·주의 식품'],
      ['자동 수집', '요청 기록·오류 기록(요청 ID)'],
    ]),
    ('h', '2. 수집 목적'),
    ('li', ['회원 식별과 가입·탈퇴 처리', '급식과 겹치지 않는 저녁 메뉴 추천, 알레르기 재료 확인', '식단 분석과 도전 달력 제공', '(선택 동의) 여러 가정의 도전 채소 맛봄 기록을 합쳐 저녁 추천 순서를 정하는 데 활용', '서비스 오류 개선']),
    ('h', '3. 보유·이용 기간'),
    ('p', '회원 탈퇴 시 바로 파기합니다. 단, 관계 법령에 따라 보관이 필요한 정보는 해당 기간 동안 보관합니다.'),
    ('h', '4. 제3자 제공'),
    ('p', '회사는 이용자의 개인정보를 제3자에게 제공하지 않습니다. 이용자가 LG ThinQ 연동을 켠 경우에만 기기 제어에 필요한 정보를 전달합니다.'),
    ('h', '5. 처리 위탁 (초안 · 확인 필요)'),
    ('t', [
      ['수탁자', '위탁 업무', '위치'],
      ['Amazon Web Services', '서버 운영, 데이터베이스, 비공개 사진 저장', '대한민국(서울 리전)'],
      ['카카오', '로그인 인증', '대한민국'],
    ]),
    ('h', '6. 파기 절차와 방법'),
    ('p', '보유 기간이 끝나거나 처리 목적을 이루면 지체 없이 파기합니다. 식단표 사진 원본은 확인한 급식을 저장한 뒤 지웁니다.'),
    ('h', '7. 이용자의 권리'),
    ('p', '이용자는 언제든지 개인정보 열람·정정·삭제·처리 정지와 동의 철회를 요청할 수 있으며, 앱의 [내 가족]에서 직접 할 수 있습니다.'),
    ('h', '8. 안전성 확보 조치'),
    ('p', '전송 구간 암호화(TLS), 사진의 비공개 저장(영구 공개 링크 미제공), 접근 권한 최소화를 시행합니다.'),
  ],
  'sen': [
    ('p', '알레르기와 같은 건강 상태 정보는 「개인정보 보호법」 제23조의 민감정보에 해당할 수 있어 일반 개인정보와 따로 동의를 받아요.'),
    ('t', [
      ['수집 항목', '가족 구성원의 알레르기·주의 식품(예: 우유, 토마토)'],
      ['이용 목적', '추천 메뉴에서 알레르기 재료 거르기, 양념·제품 성분 확인 안내'],
      ['보유 기간', '동의 철회 또는 회원 탈퇴 시까지(철회하면 저장된 알레르기 정보를 지워요)'],
    ]),
    ('p', '동의하지 않아도 원잇을 쓸 수 있어요. 다만 알레르기는 "모름"으로 보고, 저녁 승인 전에 제품 표시 확인을 요청해요.'),
  ],
  'store': [
    ('p', '앱스토어(앱 개인정보 보호)와 구글 플레이(데이터 보안)에 제출할 내용의 초안이에요.'),
    ('t', [
      ['데이터 종류', '목적', '계정 연결'],
      ['식별자 (카카오 계정)', '계정 관리', '예'],
      ['사용자 콘텐츠 (식사 사진·기록)', '앱 기능', '예'],
      ['건강 정보 (알레르기)', '앱 기능', '예'],
      ['진단 (오류 기록)', '앱 기능 개선', '아니요'],
    ]),
    ('t', [
      ['추적(광고 목적)', '하지 않아요'],
      ['제3자 공유', '없어요 (처리 위탁만 해요)'],
      ['전송 중 암호화', '예 (TLS)'],
    ]),
  ],
  'oss': [
    ('p', '원잇 앱은 다음 오픈소스 소프트웨어를 사용해요. 전체 고지는 아래 "전체 라이선스 보기"에서 확인할 수 있어요.'),
    ('t', [
      ['Flutter', 'BSD-3-Clause'],
      ['http · http_parser', 'BSD-3-Clause'],
      ['flutter_svg', 'MIT'],
      ['flutter_secure_storage', 'BSD-3-Clause'],
      ['shared_preferences', 'BSD-3-Clause'],
      ['image_picker', 'BSD-3-Clause (포함된 aFileChooser: Apache-2.0)'],
      ['kakao_flutter_sdk_user', 'Apache-2.0'],
    ]),
  ],
  'leave': [
    ('h', '탈퇴하면 이렇게 돼요'),
    ('p', '지금은 앱에서 바로 탈퇴되지 않아요. 아래 내용을 확인한 뒤 탈퇴를 요청하면 운영팀이 처리해요(앱 안 처리는 준비 중).'),
    ('li', ['가족 정보, 알레르기 정보, 식사 기록과 사진이 모두 지워져요', '도전 달력과 식단 분석을 다시 볼 수 없어요', '초대한 가족은 그대로 남지만 우리 가족 연결이 끊겨요', '법령에 따라 보관해야 하는 기록만 정해진 기간 동안 따로 보관해요']),
  ],
};

class DocScreen extends StatefulWidget {
  const DocScreen({super.key, required this.docKey, this.sensitiveOn, this.onToggleSensitive, this.onLeave});
  final String docKey;
  final bool? sensitiveOn;
  final Future<void> Function()? onToggleSensitive;
  final Future<void> Function()? onLeave;
  @override
  State<DocScreen> createState() => _DocScreenState();
}

class _DocScreenState extends State<DocScreen> {
  bool _lv = false;
  bool _busy = false;

  @override
  Widget build(BuildContext context) {
    final k = widget.docKey;
    return Scaffold(
      backgroundColor: Colors.white,
      body: SafeArea(
        child: Column(children: [
          SubTop(docTitles[k]!),
          Expanded(
            child: ListView(padding: const EdgeInsets.fromLTRB(20, 8, 20, 32), children: [
              if (k != 'leave') const Align(alignment: Alignment.centerLeft, child: SourceBadge(SourceKind.pending, text: '초안 · 법무 검토 전')),
              for (final b in docs[k]!) _block(b),
              if (k == 'sen' && widget.sensitiveOn != null)
                Tap(
                  label: widget.sensitiveOn! ? '동의 철회' : '동의하기',
                  onTap: _busy
                      ? null
                      : () async {
                          setState(() => _busy = true);
                          try {
                            await widget.onToggleSensitive?.call();
                          } finally {
                            // 실패해도 다시 누를 수 있게 항상 해제
                            if (mounted) setState(() => _busy = false);
                          }
                        },
                  child: Container(
                    margin: const EdgeInsets.only(top: 12),
                    height: 56,
                    padding: const EdgeInsets.symmetric(horizontal: 16),
                    decoration: BoxDecoration(color: const Color(0xFFF7F8FA), borderRadius: BorderRadius.circular(14)),
                    child: Row(children: [
                      Expanded(child: Text(widget.sensitiveOn! ? '동의했어요' : '동의하지 않았어요', style: T.c13)),
                      _busy
                          ? const SizedBox(width: 18, height: 18, child: CircularProgressIndicator(strokeWidth: 2, color: C.ink))
                          : Text(widget.sensitiveOn! ? '동의 철회' : '동의하기', style: T.s(15, 20, w: FontWeight.w700, c: C.redText)),
                    ]),
                  ),
                ),
              if (k == 'oss')
                TextButton(onPressed: () => showLicensePage(context: context, applicationName: '원잇'), child: const Text('전체 라이선스 보기')),
              if (k == 'leave')
                Tap(
                  label: '탈퇴 동의',
                  onTap: () => setState(() => _lv = !_lv),
                  child: Container(
                    margin: const EdgeInsets.only(top: 16),
                    constraints: const BoxConstraints(minHeight: 52),
                    padding: const EdgeInsets.symmetric(horizontal: 14),
                    decoration: BoxDecoration(color: const Color(0xFFF7F8FA), borderRadius: BorderRadius.circular(14)),
                    child: Row(children: [
                      CheckDot(on: _lv),
                      const SizedBox(width: 10),
                      Expanded(child: Text('안내 내용을 확인했고, 탈퇴에 동의해요', style: T.c13)),
                    ]),
                  ),
                ),
            ]),
          ),
          if (k == 'leave')
            Padding(
              padding: const EdgeInsets.fromLTRB(20, 12, 20, 24),
              child: Btn('탈퇴하기', color: _lv ? C.red : null, onTap: _lv ? () => widget.onLeave?.call() : null),
            ),
        ]),
      ),
    );
  }

  Widget _block(DocBlock b) {
    final style = T.s(15, 23, c: C.body2);
    switch (b.$1) {
      case 'e':
        return Padding(padding: const EdgeInsets.only(top: 8, bottom: 8), child: Text('${b.$2}', style: T.s(13, 19, c: C.disabled)));
      case 'h':
        return Padding(padding: const EdgeInsets.only(top: 22, bottom: 6), child: Text('${b.$2}', style: T.s(17, 25, w: FontWeight.w700)));
      case 'li':
        return Padding(
          padding: const EdgeInsets.only(bottom: 8),
          child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            for (final x in b.$2 as List) Padding(padding: const EdgeInsets.only(left: 6, top: 2), child: Text('•  $x', style: style)),
          ]),
        );
      case 't':
        final rows = (b.$2 as List).cast<List>();
        return Padding(
          padding: const EdgeInsets.symmetric(vertical: 8),
          child: Table(
            border: TableBorder.all(color: C.line),
            columnWidths: rows.first.length == 2 ? const {0: IntrinsicColumnWidth()} : null,
            children: [
              for (var i = 0; i < rows.length; i++)
                TableRow(
                  decoration: BoxDecoration(color: i == 0 && rows.first.length == 3 ? const Color(0xFFF7F8FA) : null),
                  children: [
                    for (var j = 0; j < rows[i].length; j++)
                      Padding(
                        padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 8),
                        child: Text('${rows[i][j]}', style: T.s(13, 19, w: (i == 0 && rows.first.length == 3) || (j == 0 && rows.first.length == 2) ? FontWeight.w600 : FontWeight.w400, c: C.ink)),
                      ),
                  ],
                ),
            ],
          ),
        );
      default:
        return Padding(padding: const EdgeInsets.only(bottom: 8, top: 4), child: Text('${b.$2}', style: style));
    }
  }
}

class CheckDot extends StatelessWidget {
  const CheckDot({super.key, required this.on});
  final bool on;
  @override
  Widget build(BuildContext context) => Container(
        width: 22,
        height: 22,
        decoration: BoxDecoration(
          shape: BoxShape.circle,
          color: on ? C.cta : Colors.white,
          border: on ? null : Border.all(color: C.dashed, width: 1.5),
        ),
        child: on ? const Center(child: Ic('check', size: 14, color: Colors.white, stroke: 3)) : null,
      );
}

/// HTML consent() — 전체 동의 · [필수] 2개 · [선택] 민감정보
class ConsentBlock extends StatelessWidget {
  const ConsentBlock({super.key, required this.tos, required this.pp, required this.sen, required this.onChanged});
  final bool tos, pp, sen;
  final void Function(bool tos, bool pp, bool sen) onChanged;

  @override
  Widget build(BuildContext context) {
    // 일괄 동의는 필수 2개만. 민감정보(알레르기)는 별도 행에서 직접 고른다(기획서 원칙, PR #232 리뷰).
    final all = tos && pp;
    Widget row(String label, bool on, VoidCallback f, String docKey) => Row(children: [
          Expanded(
            child: Tap(
              label: label,
              onTap: f,
              child: ConstrainedBox(
                constraints: const BoxConstraints(minHeight: 44),
                child: Row(children: [CheckDot(on: on), const SizedBox(width: 10), Expanded(child: Text(label, style: T.c13))]),
              ),
            ),
          ),
          TextButton(
            onPressed: () => Navigator.of(context).push(MaterialPageRoute(builder: (_) => DocScreen(docKey: docKey))),
            child: Text('보기', style: T.s(13, 18, c: C.disabled).copyWith(decoration: TextDecoration.underline)),
          ),
        ]);
    return Container(
      padding: const EdgeInsets.fromLTRB(16, 6, 16, 14),
      decoration: BoxDecoration(color: Colors.white, borderRadius: BorderRadius.circular(16)),
      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        Tap(
          label: '필수 항목 모두 동의',
          onTap: () => onChanged(!all, !all, sen),
          child: Container(
            height: 52,
            decoration: const BoxDecoration(border: Border(bottom: BorderSide(color: C.line))),
            child: Row(children: [CheckDot(on: all), const SizedBox(width: 10), Text('필수 항목 모두 동의', style: T.s(17, 24, w: FontWeight.w700))]),
          ),
        ),
        row('[필수] 서비스 이용약관 동의', tos, () => onChanged(!tos, pp, sen), 'tos'),
        row('[필수] 개인정보 수집·이용 동의', pp, () => onChanged(tos, !pp, sen), 'pp'),
        row('[선택] 민감정보(알레르기) 수집·이용 동의', sen, () => onChanged(tos, pp, !sen), 'sen'),
        const SizedBox(height: 6),
        Text('민감정보는 일반 개인정보와 따로 동의를 받아요. 동의하지 않아도 시작할 수 있지만, 알레르기는 "모름"으로 보고 승인 전에 확인을 요청해요.',
            style: T.s(13, 19, c: C.disabled)),
      ]),
    );
  }
}
