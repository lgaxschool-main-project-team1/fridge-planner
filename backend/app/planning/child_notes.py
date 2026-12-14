"""Person-confirmed child's-portion lines: choking prep (1B) and salt timing (2C).

PM decision on #341 (2026-12-10): a line shows only after a person matched the
recipe's own steps with the official guidance. The AI flags (``choking_ids``,
``alcohol_ids`` in ``menu_class.json``) stay a review list and are never shown.

Each record names one menu version by ``combo_id``, ``base_version`` and the hash of
the menu as converted. ``status: candidate`` is a draft (R3 drafted with AI help) and
changes nothing. ``status: confirmed`` needs ``reviewed_by`` (R1~R6),
``cross_checked_by`` (R2 or R5, not the reviewer) and ``reviewed_on``; it replaces the
menu's one-line ``child_tip``, on split versions of that base too, so the line must
already say what the split instruction says. ``evidence`` is ``{source, text}``: the
recipe step as written, or a summary of the official guidance. A record whose hash
no longer matches is ignored (changed content needs a new check).

A confirmed record also keeps ``split_seen``: the child-split state the reviewers saw
(``status`` split/together/pending and ``instruction_sha256``, null when there was no
split instruction). The line shows only where the menu's current split state is that
same one; when a split review is added or changed later, the existing rule shows
again until a person checks the line against the new split (#347 R6·R5 review).
"""

import datetime as dt
import hashlib
import json
from typing import Any

from app.planning.catalog import CROSS_CHECKER_IDS, DATA_DIR, REVIEWER_IDS, CatalogError
from app.planning.child_split import STATUSES as SPLIT_STATUSES
from app.planning.child_split import child_split_status

CHILD_NOTES = DATA_DIR / "reviews" / "child_notes.json"
KINDS = ("choking", "salt_before")
STATUSES = ("candidate", "confirmed")
PERSON_FIELDS = ("reviewed_by", "cross_checked_by", "reviewed_on")
REQUIRED = ("combo_id", "base_version", "base_content_sha256", "kind", "child_tip", "evidence")
TIP_LIMIT = 80


def split_state(combo: dict[str, Any]) -> dict[str, Any]:
    """The child-split state a reviewer sees: status and the split instruction's hash."""
    instruction = (combo.get("split") or {}).get("instruction")
    return {
        "status": child_split_status(combo),
        "instruction_sha256": "sha256:" + hashlib.sha256(instruction.encode()).hexdigest()
        if instruction
        else None,
    }


def note_applies(combo: dict[str, Any]) -> bool:
    note = combo.get("child_note")
    return bool(note) and note["split_seen"] == split_state(combo)


def _problems(record: dict[str, Any], today: dt.date) -> list[str]:
    problems = [key for key in REQUIRED if not record.get(key)]
    if record.get("kind") not in KINDS:
        problems.append("kind")
    if record.get("status") not in STATUSES:
        problems.append("status")
    if len(record.get("child_tip") or "") > TIP_LIMIT or "\n" in (record.get("child_tip") or ""):
        problems.append("child_tip")
    evidence = record.get("evidence") or []
    if not all(isinstance(e, dict) and e.get("source") and e.get("text") for e in evidence):
        problems.append("evidence")
    if record.get("status") == "candidate":
        # A draft never carries a person's name: it would read as a person's check.
        problems += [key for key in PERSON_FIELDS if key in record]
    elif record.get("status") == "confirmed":
        seen = record.get("split_seen")
        if not (
            isinstance(seen, dict)
            and seen.keys() == {"status", "instruction_sha256"}
            and seen["status"] in SPLIT_STATUSES
            and (seen["instruction_sha256"] is None) == (seen["status"] != "split")
        ):
            problems.append("split_seen")
        author, checker = record.get("reviewed_by"), record.get("cross_checked_by")
        if author not in REVIEWER_IDS:
            problems.append("reviewed_by")
        if checker not in CROSS_CHECKER_IDS or checker == author:
            problems.append("cross_checked_by")
        try:
            if dt.date.fromisoformat(record.get("reviewed_on")) > today:
                problems.append("reviewed_on_future")
        except (TypeError, ValueError):
            problems.append("reviewed_on")
    return problems


def apply_child_notes(
    combos: list[dict[str, Any]],
    records: list[dict[str, Any]],
    base_hashes: dict[tuple[str, int], str],
    *,
    today: dt.date | None = None,
) -> None:
    """Attach confirmed records in place as ``child_note``; run before child splits so
    a split version copies the note of its base. A malformed record stops loading."""
    by_key = {(c["combo_id"], c["version"]): c for c in combos}
    seen = set()
    for record in records:
        if problems := _problems(record, today or dt.date.today()):
            raise CatalogError(f"child_notes {record.get('combo_id')}: {problems}")
        key = (record["combo_id"], record["base_version"])
        if key in seen:
            raise CatalogError(f"child_notes {record['combo_id']}: two records for one version")
        seen.add(key)
        combo = by_key.get(key)
        if (
            record["status"] != "confirmed"
            or combo is None
            or base_hashes.get(key) != record["base_content_sha256"]
        ):
            continue
        combo["child_note"] = {
            key: record[key]
            for key in ("kind", "child_tip", "evidence", "split_seen", *PERSON_FIELDS)
        }


def load_records() -> list[dict[str, Any]]:
    return json.loads(CHILD_NOTES.read_text("utf-8")) if CHILD_NOTES.exists() else []
