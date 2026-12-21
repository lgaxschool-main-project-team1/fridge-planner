"""Child's-portion guide by age: when to take the child's portion and how to serve it.

``reviews/child_guides.json`` holds one record per menu version: ``bands`` maps an age
band (``4-5``, ``6-8``; the app asks a child's age, 4~8) to a ``tip`` for the menu card
and ``steps`` for the recipe's "아이 몫" part. A household gets the band of its youngest
child, the stricter one; with no age given, ``4-5``. On a split menu the tip follows
the split instruction and the steps follow the split's child steps.

Records are AI-written from the recipe's own steps (``method``) and match the served
step text by the same hash ``recipe_guides`` uses, so a changed recipe drops its guide.
"""

import json
from typing import Any

from app.planning.catalog import DATA_DIR
from app.planning.recipe_guides import steps_hash

CHILD_GUIDES = DATA_DIR / "reviews" / "child_guides.json"
BANDS = ("4-5", "6-8")
TIP_LIMIT = 120
STEP_LIMIT = 4


def band_for(child_ages) -> str:
    return "4-5" if not child_ages or min(child_ages) <= 5 else "6-8"


def record_problems(record: dict[str, Any]) -> list[str]:
    problems = [k for k in ("combo_id", "version", "steps_sha256", "bands") if not record.get(k)]
    bands = record.get("bands") or {}
    for band in BANDS:
        entry = bands.get(band) or {}
        tip, steps = entry.get("tip"), entry.get("steps")
        if not isinstance(tip, str) or not tip.strip() or len(tip) > TIP_LIMIT or "\n" in tip:
            problems.append(f"{band}.tip")
        if not isinstance(steps, list) or not 1 <= len(steps) <= STEP_LIMIT:
            problems.append(f"{band}.steps")
        elif not all(
            isinstance(s, dict)
            and str(s.get("title", "")).strip()
            and str(s.get("text", "")).strip()
            for s in steps
        ):
            problems.append(f"{band}.steps")
    return problems


def load_records() -> list[dict[str, Any]]:
    return json.loads(CHILD_GUIDES.read_text("utf-8")) if CHILD_GUIDES.exists() else []


def apply_child_guides(combos: list[dict[str, Any]], records: list[dict[str, Any]]) -> None:
    """Attach ``child_guide`` (the bands) to each menu version whose steps still match."""
    by_key = {(r["combo_id"], r["version"]): r for r in records if not record_problems(r)}
    for combo in combos:
        record = by_key.get((combo["combo_id"], combo["version"]))
        if record and record["steps_sha256"] == steps_hash(combo):
            combo["child_guide"] = record["bands"]


def child_steps(guide: dict[str, Any], child_ages, start: int) -> list[dict[str, Any]]:
    """The band's steps numbered from ``start``; fits both recipe steps and guide steps."""
    steps = guide[band_for(child_ages)]["steps"]
    return [
        {
            **{"no": start + i, "title": s["title"], "text": s["text"]},
            **{"minutes": 0, "cues": [], "terms": []},
        }
        for i, s in enumerate(steps)
    ]
