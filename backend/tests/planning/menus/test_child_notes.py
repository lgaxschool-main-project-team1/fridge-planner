"""Person-confirmed child's-portion lines (#341 PM decision: 1B choking, 2C salt)."""

import copy
import datetime as dt
import json

import pytest

from app.planning import catalog as catalog_module
from app.planning import child_notes
from app.planning.catalog import CatalogError, content_hash
from app.planning.menu_tools import _child_tip

TODAY = dt.date(2026, 12, 10)


def _menu(combo_id="F9001", version=1, tip="다 익으면 아이 몫을 먼저 덜어요"):
    return {
        "combo_id": combo_id,
        "version": version,
        "name": "국",
        "ingredients": [],
        "common_steps": [{"no": 1, "text": "끓인다"}],
        "finishes": {"adult": [], "child": []},
        "child_tip": tip,
    }


def _record(combo, **over):
    record = {
        "combo_id": combo["combo_id"],
        "base_version": combo["version"],
        "base_content_sha256": content_hash(combo),
        "kind": "salt_before",
        "status": "confirmed",
        "child_tip": "간하기 전에 아이 몫을 먼저 덜어 주세요.",
        "evidence": [{"source": "레시피 6단계", "text": "국간장으로 간을 한다"}],
        "reviewed_by": "R3",
        "cross_checked_by": "R5",
        "reviewed_on": "2026-12-10",
        "split_seen": {"status": "together", "instruction_sha256": None},
    }
    record.update(over)
    return {k: v for k, v in record.items() if v is not None}


def _apply(combo, record):
    hashes = {(combo["combo_id"], combo["version"]): content_hash(combo)}
    child_notes.apply_child_notes([combo], [record], hashes, today=TODAY)
    return combo


def test_a_confirmed_note_replaces_the_tip():
    combo = _apply(_menu(), _record(_menu()))
    assert _child_tip(combo) == "간하기 전에 아이 몫을 먼저 덜어 주세요."


def test_a_candidate_changes_nothing():
    base = _menu()
    record = _record(
        base, status="candidate", reviewed_by=None, cross_checked_by=None, reviewed_on=None
    )
    combo = _apply(_menu(), record)
    assert "child_note" not in combo and _child_tip(combo) == base["child_tip"]


def test_a_changed_menu_ignores_the_old_note():
    record = _record(_menu())
    combo = _apply(_menu(tip="바뀐 안내"), record)
    assert _child_tip(combo) == "바뀐 안내"


@pytest.mark.parametrize(
    "over, problem",
    [
        ({"status": "candidate"}, "reviewed_by"),  # a draft with a person's name
        ({"cross_checked_by": "R3"}, "cross_checked_by"),  # checked by the author
        ({"cross_checked_by": "R1"}, "cross_checked_by"),  # not a cross-checker
        ({"reviewed_by": "gpt"}, "reviewed_by"),
        ({"reviewed_on": "2026-12-11"}, "reviewed_on_future"),
        ({"kind": "alcohol"}, "kind"),  # 술 재료 is a separate agenda
        ({"child_tip": "가" * 81}, "child_tip"),
        ({"evidence": [{"source": "레시피"}]}, "evidence"),
        ({"split_seen": None}, "split_seen"),  # confirmed without the split it saw
        ({"split_seen": {"status": "split", "instruction_sha256": None}}, "split_seen"),
        ({"split_seen": {"status": "together", "instruction_sha256": "sha256:x"}}, "split_seen"),
    ],
)
def test_a_malformed_record_stops_loading(over, problem):
    with pytest.raises(CatalogError, match=problem):
        _apply(_menu(), _record(_menu(), **over))


def test_a_pending_split_still_has_no_tip(monkeypatch):
    combo = _apply(_menu(), _record(_menu()))
    monkeypatch.setattr("app.planning.menu_tools.child_split_status", lambda c: "pending")
    assert _child_tip(combo) is None


def _split_version(combo, instruction="고추는 어른만"):
    return copy.deepcopy(combo) | {"version": 2, "split": {"instruction": instruction}}


def test_a_split_added_after_the_check_shows_the_split_again():
    # Reviewed with no split; a split review came later: the old line must not hide it.
    combo = _apply(_menu(), _record(_menu()))
    assert _child_tip(_split_version(combo)) == "고추는 어른만"
    assert _child_tip(combo) == "간하기 전에 아이 몫을 먼저 덜어 주세요."


def test_a_note_checked_with_the_split_carries_to_that_split_only():
    seen = child_notes.split_state({"split": {"instruction": "고추는 어른만"}})
    combo = _apply(_menu(), _record(_menu(), split_seen=seen))
    assert _child_tip(_split_version(combo)) == "간하기 전에 아이 몫을 먼저 덜어 주세요."
    assert _child_tip(_split_version(combo, "바뀐 분리 안내")) == "바뀐 분리 안내"


def test_shipped_records_are_drafts_that_match_their_menus():
    records = json.loads(child_notes.CHILD_NOTES.read_text("utf-8"))
    raw = {
        (c["combo_id"], c["version"]): c
        for c in json.loads(catalog_module.IMPORTED[0].read_text("utf-8"))
    }
    for record in records:
        assert record["status"] == "candidate", record["combo_id"]  # no person check yet
        combo = raw[(record["combo_id"], record["base_version"])]
        assert content_hash(combo) == record["base_content_sha256"], record["combo_id"]
    shown = [
        c for c in catalog_module.load_catalog(include_imported=True).combos if c.get("child_note")
    ]
    assert shown == []
