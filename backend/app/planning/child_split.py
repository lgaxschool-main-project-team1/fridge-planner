"""Whether a child can eat a menu with the family, or needs a split before spicy seasoning.

Three statuses (#309 PM decision, 2026-12-08):
- ``together``: no strong or medium spicy seasoning reaches the child's portion, or a
  child split review judged the amount fine for a child.
- ``split``: the menu has a split point (team seed, or an agreeing child split review).
- ``pending``: a spicy seasoning reaches the child's portion and no agreeing review
  says how to split it. Households with children do not get it recommended.

The candidate net is ``reviews/ingredient_heat.json`` (AI estimate, strength groups,
not menu levels): its ingredients in the child's rows, or a strong-group name in the steps
the child's portion goes through. Unlisted ingredients count as not spicy.

Child split reviews (``reviews/child_split.json``) are AI dual reviews (#254 method).
They are recorded as models, never as a person's review, and apply only to the exact
content they reviewed, by the same hash ``ai_review.json`` uses.
"""

import copy
import json
import re
from functools import cache
from pathlib import Path
from typing import Any

from app.planning.catalog import AI_REVIEW_METHOD, DATA_DIR, CatalogError

HEAT = DATA_DIR / "reviews" / "ingredient_heat.json"
CHILD_SPLIT_REVIEWS = DATA_DIR / "reviews" / "child_split.json"
STATUSES = ("together", "split", "pending")
REVIEW_LABEL = "분리 안내 데이터 검수 통과·실제 조리 미확인"
# Names that contain a spicy name but are not spicy, removed before the step-text scan.
NOT_SPICY_NAMES = ("오이고추", "아삭이고추", "파프리카", "백김치")
# Words right after a spicy name that keep it out of the child's portion
# ("겨자 양념을 붓지 않고", "와사비 없이", "고춧가루를 넣기 전").
KEEP_OUT = ("않", "없", "뺀", "빼", "제외", "말고", "넣기 전")
KEEP_OUT_WINDOW = 12
# Person fields stay off AI records so a model is never shown as a person's review.
PERSON_FIELDS = frozenset({"reviewed_by", "cross_checked_by"})
REQUIRED = (
    "combo_id",
    "base_version",
    "base_content_sha256",
    "method",
    "criteria_version",
    "models",
    "outcome",
    "reason",
    "evidence",
)
SPLIT_REQUIRED = ("target_version", "after_step", "instruction", "common_steps", "finishes")


@cache
def _net(path: Path = HEAT) -> tuple[frozenset[str], tuple[str, ...]]:
    items = json.loads(path.read_text("utf-8"))["ingredients"]
    # null (unknown) rows are in the net too: unknown heat is not "not spicy". Step text
    # is scanned for the strong group only; medium names (김치, 고추) match too much prose.
    strong = tuple(i["name"] for i in items if i["heat"] == 2)
    return frozenset(i["ingredient_id"] for i in items), strong


def _child_text(combo: dict[str, Any]) -> str:
    steps = combo["common_steps"] + combo["finishes"]["child"]
    text = " ".join(step["text"] for step in steps)
    for name in NOT_SPICY_NAMES:
        text = text.replace(name, "")
    return text


def spicy_added_in_text(combo: dict[str, Any]) -> list[str]:
    """Strong spicy names the child's steps still tell the cook to add (no keep-out word
    in the same sentence right after the name)."""
    _, names = _net()
    text = _child_text(combo)
    added = []
    for name in names:
        for match in re.finditer(re.escape(name), text):
            after = re.split(r"[.!?]", text[match.end() : match.end() + KEEP_OUT_WINDOW])[0]
            if not any(word in after for word in KEEP_OUT):
                added.append(name)
                break
    return added


def in_spicy_net(combo: dict[str, Any]) -> bool:
    """A spicy-group seasoning reaches the child's portion (rows or step text)."""
    ids, names = _net()
    rows = (i for i in combo["ingredients"] if i["role"] in ("common", "child_finish"))
    if any(row["ingredient_id"] in ids for row in rows):
        return True
    text = _child_text(combo)
    return any(name in text for name in names)


def child_split_status(combo: dict[str, Any]) -> str:
    if combo.get("split"):
        return "split"
    if (combo.get("child_split_review") or {}).get("outcome") == "together":
        return "together"
    return "pending" if in_spicy_net(combo) else "together"


def _problems(record: dict[str, Any]) -> list[str]:
    problems = [key for key in REQUIRED if not record.get(key)]
    problems += sorted(PERSON_FIELDS & record.keys())
    if record.get("method") != AI_REVIEW_METHOD:
        problems.append("method")
    models = record.get("models") or []
    if len(models) < 2 or any(
        not (m.get("model") and m.get("date") and m.get("verdict") == record.get("outcome"))
        for m in models
    ):
        problems.append("models_disagree")
    if len({m.get("model") for m in models}) < len(models):
        # Two copies of one model's verdict are not a cross review.
        problems.append("models_not_distinct")
    if record.get("outcome") not in ("together", "split"):
        problems.append("outcome")
    if record.get("outcome") == "split":
        problems += [key for key in SPLIT_REQUIRED if not record.get(key)]
        finishes = record.get("finishes") or {}
        if not (finishes.get("adult") and finishes.get("child")):
            problems.append("finishes")
        steps = record.get("common_steps") or []
        if not steps or steps[-1].get("no") != record.get("after_step"):
            problems.append("after_step")
        if not record.get("target_version", 0) > record.get("base_version", 0):
            problems.append("target_version")
    return problems


def apply_child_splits(
    combos: list[dict[str, Any]],
    records: list[dict[str, Any]],
    base_hashes: dict[tuple[str, int], str],
) -> None:
    """Apply agreeing reviews in place: ``together`` marks the menu, ``split`` adds a
    new menu version with the split point, the adult finish and its ingredient roles.

    ``base_hashes`` are ``content_hash`` values taken before any review was attached.
    A record whose hash no longer matches is ignored (changed content needs a new
    review); an incomplete record or one with a person field stops loading.
    """
    by_key = {(c["combo_id"], c["version"]): c for c in combos}
    for record in records:
        if problems := _problems(record):
            raise CatalogError(f"child_split {record.get('combo_id')}: {problems}")
        key = (record["combo_id"], record["base_version"])
        combo = by_key.get(key)
        if combo is None or base_hashes.get(key) != record["base_content_sha256"]:
            continue
        review = {
            "label": REVIEW_LABEL,
            "outcome": record["outcome"],
            "split_type": record.get("split_type"),
            "method": record["method"],
            "criteria_version": record["criteria_version"],
            "models": record["models"],
            "reason": record["reason"],
            "evidence": record["evidence"],
        }
        if record["outcome"] == "together":
            combo["child_split_review"] = review
            continue
        if (record["combo_id"], record["target_version"]) in by_key:
            raise CatalogError(f"child_split {record['combo_id']}: target_version exists")
        split = copy.deepcopy(combo)
        moved = set(record.get("adult_finish_ingredient_ids", ()))
        rows = split["ingredients"]
        if not moved <= {row["ingredient_id"] for row in rows if row["role"] == "common"}:
            raise CatalogError(f"child_split {record['combo_id']}: unknown common ingredient")
        # Every row of a moved ingredient: 고추장 may be listed for the marinade and the dip.
        for row in rows:
            if row["ingredient_id"] in moved and row["role"] == "common":
                row["role"] = "adult_finish"
        # A split must leave no spicy-net row in the child's portion.
        ids, _ = _net()
        if any(r["role"] in ("common", "child_finish") and r["ingredient_id"] in ids for r in rows):
            raise CatalogError(f"child_split {record['combo_id']}: spicy row left for the child")
        split.pop("child_tip", None)
        split.update(
            version=record["target_version"],
            split={
                "after_step": record["after_step"],
                "instruction": record["instruction"],
                "reason": record["reason"],
            },
            common_steps=record["common_steps"],
            finishes=record["finishes"],
            child_split_review=review,
        )
        if added := spicy_added_in_text(split):
            raise CatalogError(f"child_split {record['combo_id']}: child steps still add {added}")
        combos.append(split)
        by_key[(split["combo_id"], split["version"])] = split
