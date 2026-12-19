"""Shared safety rules for the menu-first flow (check_combo).

``R3MenuTools`` calls ``check_combo`` in A2~A3 (rank_menus), A7
(suggest_alternatives) and A8~A9 (recheck_plan). It returns two lists:
- issues: the menu breaks a rule (allergy, exclusion, appliance, school-meal
  overlap, portion range, challenge vegetable form).
- confirmation: cannot be decided without the parent (unknown or missing allergy
  status, unresolved allergy or exclusion, unconfirmed product label, meal mapping
  failure, malformed conditions). Never auto-relaxed.

Every check runs on the reviewed menu and the latest conditions. Each entry is
``{"code", "rule", "target", "message"}``; codes are snake_case so R4 can map
them to screen text.
"""

import re
from typing import Any

from app.planning import allergens
from app.planning.catalog import Catalog
from app.planning.conditions import Conditions
from app.planning.planner import active_rows, challenge_option

HIDDEN = re.compile(
    r"다지|다져|갈아|섞어|섞는|섞은|숨겨|숨기|덮어|덮는|덮은|으깨|퓌레|퓨레|믹서|블렌더"
)
NEGATED = re.compile(r"(섞|덮|숨기|넣)지 않|닿지 않|섞지 말")
VISIBLE_PLACEMENTS = frozenset({"separate_on_plate", "on_top", "side_dish"})
# Team decision 2026-11-21: a challenge bite counts when the child knew it was that
# vegetable, not by cut size. Mixed or minced forms are allowed, but then the
# reviewed option must say how the child is told (awareness).
AWARENESS_METHODS = frozenset({"show_before_cooking", "cook_together", "tell_at_table"})

# Team decision pending (R3 기획서 8장 #2): "main_and_type" rejects only when both
# the main ingredient and cooking type match today's school lunch; "main_only"
# rejects on the main ingredient alone.
MEAL_OVERLAP_RULE = "main_and_type"


def _entry(code: str, rule: str, target: dict[str, Any], message: str) -> dict[str, Any]:
    return {"code": code, "rule": rule, "target": target, "message": message}


def is_hidden_text(text: str) -> bool:
    return bool(HIDDEN.search(NEGATED.sub("", text)))


def is_visible(option: dict[str, Any], combo: dict[str, Any]) -> bool:
    return (
        option["placement"] in VISIBLE_PLACEMENTS
        and option.get("recognizable") is True
        and not is_hidden_text(option["form"])
        and not is_hidden_text(option["prep"])
        and not is_hidden_text(option.get("serve", ""))
        and not any(is_hidden_text(s["text"]) for s in combo["finishes"]["child"])
        # A menu without a split describes the child's portion only in child_tip.
        and not is_hidden_text(combo.get("child_tip") or "")
    )


def is_child_aware(option: dict[str, Any], combo: dict[str, Any]) -> bool:
    if is_visible(option, combo):
        return True
    awareness = option.get("awareness")
    return (
        isinstance(awareness, dict)
        and awareness.get("method") in AWARENESS_METHODS
        and isinstance(awareness.get("how"), str)
        and bool(awareness["how"].strip())
    )


def meal_overlaps(meal: dict[str, Any], main_category: str, cooking_type: str) -> bool:
    if meal.get("status") not in ("ok", "cached", "partial"):
        return False
    for item in meal.get("items") or []:
        if item.get("main_category") != main_category:
            continue
        if MEAL_OVERLAP_RULE == "main_only" or item.get("cooking_type") == cooking_type:
            return True
    return False


def row_codes(catalog: Catalog, cond: Conditions, row: dict[str, Any]) -> frozenset[str]:
    """Allergens from the master, the combination row and a confirmed product label."""
    codes = set(catalog.ingredient_allergens(row["ingredient_id"]))
    codes |= allergens.normalize_all(row.get("allergens", []))
    codes |= cond.labels.get(row["ingredient_id"], frozenset())
    facts = cond.facts.get(row["ingredient_id"])
    if facts is not None:
        # Printed numbers and source flags both count (their union), even before
        # the parent checks the package: a known hit is never confirmable away.
        codes |= facts.known
    return frozenset(codes)


# Reviewed step-only ingredients (#444). Keep the source quantities and labels intact.
# F0396 lists 백일송이 but step 5 also mentions 새송이. Check both.
_STEP_EXCLUSIONS = {
    ("F1073", 1): "oil",
    ("F0386", 1): "young_radish_greens",
    ("F0585", 1): "salt",
    ("F0396", 1): "king_oyster_mushroom",
    ("F3773", 1): "gochujang",
}


def check_combo(
    combo: dict[str, Any], cond: Conditions, catalog: Catalog
) -> tuple[list[dict], list[dict]]:
    """All rules on reviewed menu ``combo`` under ``cond``. Shared by every R3MenuTools step."""
    issues: list[dict] = []
    confirm: list[dict] = []
    target = {"combination_id": combo["combo_id"], "combination_version": combo["version"]}

    # Conditions that could not be interpreted: never treated as "none".
    if cond.invalid_fields:
        confirm.append(
            _entry(
                "conditions_invalid",
                "conditions",
                {**target, "fields": list(cond.invalid_fields)},
                "형식이 잘못된 가족 조건",
            )
        )
    if cond.allergy_status == "missing":
        confirm.append(_entry("allergy_status_missing", "allergy", target, "알레르기 상태 미등록"))
    for value in cond.unresolved_allergies:
        confirm.append(
            _entry(
                "allergy_unresolved", "allergy", {**target, "value": value}, "해석 불가 알레르기"
            )
        )
    for value in cond.unresolved_exclusions:
        confirm.append(
            _entry("exclusion_unresolved", "allergy", {**target, "value": value}, "해석 불가 제외")
        )

    # Availability.
    need = combo["appliances"]
    if cond.appliances is not None and (
        not set(need.get("required", [])) <= cond.appliances
        or not all(cond.appliances & set(g) for g in need.get("required_any_of", []))
    ):
        issues.append(_entry("appliance_unavailable", "appliance", target, "필요한 가전 없음"))
    if cond.challenge_vegetable and challenge_option(combo, cond.challenge_vegetable) is None:
        issues.append(_entry("challenge_unavailable", "form", target, "도전 채소 검수 옵션 없음"))

    # A label is read for what the family avoids; a confirmed "none" household with no
    # exclusions has nothing to look for. "unknown"/"missing" still ask (never "none").
    labels_needed = not (
        cond.allergy_status == "known"
        and not cond.avoid
        and not cond.excluded_ids
        and not cond.unresolved_allergies
        and not cond.unresolved_exclusions
        and not cond.invalid_fields
    )
    step_id = _STEP_EXCLUSIONS.get((combo["combo_id"], combo["version"]))
    if step_id and step_id in cond.excluded_ids:
        issues.append(
            _entry(
                "allergen_hit",
                "allergy",
                {**target, "ingredient_id": step_id, "allergens": [], "optional": False},
                f"{catalog.ingredients[step_id]['name']}: 조리 단계에 포함된 가족 제외 재료",
            )
        )

    # 1) Allergy and exclusions, 2) product labels — per active row, before merging.
    for row in active_rows(combo, cond):
        iid = row["ingredient_id"]
        codes = row_codes(catalog, cond, row)
        found = allergens.hits(codes, cond.avoid)
        rt = {**target, "ingredient_id": iid}
        if found or iid in cond.excluded_ids:
            issues.append(
                _entry(
                    "allergen_hit",
                    "allergy",
                    {**rt, "allergens": sorted(found), "optional": bool(row.get("optional"))},
                    f"{row['name']}: 가족 알레르기·제외 재료",
                )
            )
        elif cond.allergy_status == "unknown" and codes:
            confirm.append(
                _entry(
                    "allergy_unknown",
                    "allergy",
                    {**rt, "allergens": sorted(codes)},
                    f"{row['name']}: 알레르기 '모름' 가족 확인 필요",
                )
            )
        # A product the household uses (source facts exist) needs a checked label
        # too, even if the master does not mark the ingredient as processed.
        needs_label = catalog.is_processed(iid) or row.get("processed") or iid in cond.facts
        if labels_needed and needs_label and iid not in cond.labels:
            facts = cond.facts.get(iid)
            label_target = (
                {**rt, "product_id": facts.product_id, "facts_doubts": list(facts.doubts)}
                if facts is not None
                else rt
            )
            message = f"{row['name']}: 성분표 미확인"
            if check := catalog.label_look_for(iid, cond.avoid):
                label_target = {**label_target, "check_allergens": check}
                message += f" (성분표에서 {'·'.join(check)} 확인)"
            confirm.append(_entry("label_unconfirmed", "label", label_target, message))

    if cond.allergy_status == "unknown" and not any(
        e["code"] == "allergy_unknown" for e in confirm
    ):
        confirm.append(
            _entry("allergy_status_unknown", "allergy", target, "가족 알레르기 정보 확인 필요")
        )

    # 3) Portion: fixed (per-batch) amounts are reviewed for basis ±1 people, unless the
    # menu's recipe servings let the Tool scale them to the household.
    people = cond.servings["adults"] + cond.servings["children"]
    basis = combo["servings_basis"]["adults"] + combo["servings_basis"]["children"]
    has_fixed = not combo.get("recipe_servings") and any(
        "fixed" in i["amount"] for i in combo["ingredients"]
    )
    if people < 1 or (has_fixed and abs(people - basis) > 1):
        issues.append(
            _entry(
                "portion_out_of_range",
                "portion",
                {**target, "people": people, "basis": basis},
                "검수한 인원 범위 밖",
            )
        )

    # 4) Awareness: the child must be able to know it is the challenge vegetable.
    # A visible form is enough on its own; a mixed or minced form needs a reviewed
    # way of telling the child (shown before cooking, cooked together, told at table).
    option = challenge_option(combo, cond.challenge_vegetable)
    if option is not None and not is_child_aware(option, combo):
        issues.append(
            _entry(
                "challenge_awareness_missing",
                "form",
                target,
                "도전 채소가 보이지 않는데 아이에게 알리는 방법이 없음",
            )
        )

    # 5) School meal. ``mapping_failed`` (no lunch menu in the overlap dictionary) leaves
    # nothing to compare, so no menu is dropped (#429); A4 tells the parent instead.
    if meal_overlaps(cond.school_meal, combo["main_category"], combo["cooking_type"]):
        issues.append(_entry("meal_overlap", "meal", target, "오늘 점심 급식과 겹침"))

    return issues, confirm
