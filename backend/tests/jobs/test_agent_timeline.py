"""Time-ordered print of ``agent_messages`` for the #328 rehearsal record."""

import json

from app.graphs import agent_log
from app.jobs import agent_timeline

MESSAGES = [
    agent_log.message("A3", "planner", "order", "두부 조림 > 달걀국"),
    agent_log.message("A4", "parent", "choose", "두부 조림", source="parent"),
    agent_log.message("A6", "supervisor", "decide", "retake:upper/left", round=0),
    agent_log.message(
        "A7",
        "supervisor",
        "route",
        "plan_and_shop",
        reason="두부는 흔한 재료예요",
        source="ai",
        elapsed_ms=1234,
    ),
    agent_log.message(
        "A7",
        "planner",
        "pick",
        "애호박전",
        reason="이번 주 채소가 적어요",
        source="ai",
        elapsed_ms=900,
    ),
    agent_log.message(
        "A7",
        "shopping",
        "opinion",
        "recommend_buy",
        reason="두부가 신선하지 않을 수 있어요",
        source="ai",
    ),
    agent_log.message(
        "A7",
        "supervisor",
        "integrate",
        "장보기 > 애호박전",
        reason="원래 메뉴를 살릴 수 있어요",
        source="ai",
        recommended="shop",
        alternative="menu_2",
    ),
    agent_log.message("A7", "parent", "choose", "shop", source="parent"),
    agent_log.message("A8", "verifier", "recheck", "ok", source="code", issues=[]),
    agent_log.message("A9", "parent", "approve", "approved", source="parent"),
    agent_log.message("A9", "verifier", "final_recheck", "held:needs_confirmation", source="code"),
]


def test_demo_view_reads_as_one_korean_flow():
    text = agent_timeline.format_timeline(MESSAGES, demo=True)

    lines = [line for line in text.splitlines() if not line.startswith("      ")]
    assert lines[0] == " 1. [A3] 계획 · 후보 순서 (규칙) → 두부 조림 > 달걀국"
    assert lines[2] == " 3. [A6] 감독 · 다음 행동 (규칙) → 재촬영 요청"
    assert lines[3] == " 4. [A7] 감독 · 의견 받을 에이전트 (AI, 1.2초) → 계획·장보기"
    assert lines[6] == " 7. [A7] 감독 · 의견 통합 (AI, 0.0초) → 장보기 > 애호박전"
    assert lines[7] == " 8. [A7] 부모 · 선택 (부모) → 장보기"
    assert lines[10] == "11. [A9] 검증 · 최종 재검사 (코드) → 보류"
    assert lines[-1] == "요약: AI 판단 4번, 규칙 복귀 0번"
    assert "      이유: 원래 메뉴를 살릴 수 있어요" in text


def test_demo_view_hides_internal_refs_and_blocked_words():
    text = agent_timeline.format_timeline(MESSAGES, demo=True)

    assert "menu_2" not in text
    assert "retake:" not in text
    assert "신선" not in text
    assert "      이유: (표시 생략)" in text


def test_demo_reason_is_cut_to_the_limit():
    long_reason = "가" * 120

    assert len(agent_timeline.demo_reason(long_reason)) == agent_timeline.DEMO_REASON_LIMIT
    assert agent_timeline.demo_reason("   ") is None


def test_dev_view_keeps_every_field():
    text = agent_timeline.format_timeline(MESSAGES)

    assert "A7 supervisor.integrate source=ai choice='장보기 > 애호박전'" in text
    assert '"alternative": "menu_2"' in text
    assert "reason: 두부가 신선하지 않을 수 있어요" in text


def test_empty_record():
    assert agent_timeline.format_timeline([], demo=True) == "기록 없음"


def test_main_reads_a_json_file(tmp_path, capsys):
    path = tmp_path / "state.json"
    path.write_text(json.dumps({"agent_messages": MESSAGES}, ensure_ascii=False), "utf-8")

    assert agent_timeline.main(["--file", str(path), "--demo"]) == 0

    assert "[A9] 부모 · 승인 (부모) → 승인" in capsys.readouterr().out


def test_main_reports_a_bad_file(tmp_path, capsys):
    path = tmp_path / "bad.json"
    path.write_text('{"other": 1}', "utf-8")

    assert agent_timeline.main(["--file", str(path)]) == 1
    assert "error:" in capsys.readouterr().err
