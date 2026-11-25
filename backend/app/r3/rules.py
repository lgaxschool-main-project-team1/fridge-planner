"""Validation rules (검증 규칙 5종) plus plan integrity.

``validate`` returns the shape R2's graph expects:
``{"ok": bool, "issues": [...], "needs_confirmation": [...], "tried": [...]}``.
- issues: the plan breaks a rule; the graph may re-plan (max 2).
- needs_confirmation: cannot be fixed by re-planning (unknown or missing allergy
  status, unresolved exclusion, unconfirmed product label, meal mapping failure,
  unverified combination). Never auto-relaxed.
- tried: combinations already composed in this job, so re-planning does not loop.

Every check runs on the canonical plan rebuilt from the reviewed combination and
the latest conditions (planner.py), never on what the submitted plan claims.
Each entry is ``{"code", "rule", "target", "message"}``; codes are snake_case so
R4 can map them to screen text.
"""

import re
from typing import Any

from app.r3 import allergens
from app.r3.catalog import Catalog
from app.r3.conditions import Conditions, parse
from app.r3.planner import COMPARED_FIELDS, active_rows, build_core, challenge_option
from app.r3.quantities import shortage

MAX_SHOPPING_ITEMS = 2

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
    return frozenset(codes)


def check_combo(
    combo: dict[str, Any], cond: Conditions, catalog: Catalog
) -> tuple[list[dict], list[dict]]:
    """All rules on the canonical plan of ``combo``. Shared by search and validate."""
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
        if (catalog.is_processed(iid) or row.get("processed")) and iid not in cond.labels:
            confirm.append(
                _entry("label_unconfirmed", "label", rt, f"{row['name']}: 성분표 미확인")
            )

    if cond.allergy_status == "unknown" and not any(
        e["code"] == "allergy_unknown" for e in confirm
    ):
        confirm.append(
            _entry("allergy_status_unknown", "allergy", target, "가족 알레르기 정보 확인 필요")
        )

    # 3) Portion: fixed (per-batch) amounts are reviewed for basis ±1 people.
    people = cond.servings["adults"] + cond.servings["children"]
    basis = combo["servings_basis"]["adults"] + combo["servings_basis"]["children"]
    has_fixed = any("fixed" in i["amount"] for i in combo["ingredients"])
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

    # 5) School meal.
    if cond.school_meal.get("status") == "mapping_failed":
        confirm.append(_entry("meal_mapping_failed", "meal", target, "급식 메뉴 분류 확인 필요"))
    elif meal_overlaps(cond.school_meal, combo["main_category"], combo["cooking_type"]):
        issues.append(_entry("meal_overlap", "meal", target, "오늘 점심 급식과 겹침"))

    return issues, confirm


def check_inventory(amounts: dict[str, Any], cond: Conditions) -> tuple[list[dict], list[dict]]:
    issues, confirm = [], []
    limit = MAX_SHOPPING_ITEMS if cond.preferences.get("allow_shopping") else 0
    if len(amounts["to_buy"]) > limit:
        issues.append(
            _entry(
                "shopping_limit_exceeded", "inventory", {"limit": limit}, "구매 허용 재료 수 초과"
            )
        )
    for row in amounts["items"]:
        if row["status"] == "quantity_unknown":
            confirm.append(
                _entry(
                    "inventory_quantity_unknown",
                    "inventory",
                    {"ingredient_id": row["ingredient_id"]},
                    "필수 재료 수량 확인 필요",
                )
            )
    return issues, confirm


def validate(
    plan: Any,
    raw_conditions: dict[str, Any],
    catalog: Catalog,
    inventory: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    plan = plan if isinstance(plan, dict) else {}
    combo_id, version = plan.get("combination_id"), plan.get("combination_version")
    tried = [t for t in (plan.get("tried") or []) if isinstance(t, str)]
    target = {"combination_id": combo_id, "combination_version": version}

    def result(issues: list[dict], confirm: list[dict]) -> dict[str, Any]:
        return {
            "ok": not issues and not confirm,
            "issues": issues,
            "needs_confirmation": confirm,
            "tried": tried,
        }

    combo = catalog.get(combo_id, version)
    if combo is None:
        return result([_entry("unknown_combination", "integrity", target, "검수 조합에 없음")], [])

    issues: list[dict] = []
    confirm: list[dict] = []
    if version != catalog.latest_version(combo_id):
        issues.append(_entry("combination_outdated", "integrity", target, "최신 검수 버전 아님"))
    if combo["status"] == "retired":
        issues.append(_entry("combination_retired", "integrity", target, "폐기된 조합"))
    elif combo["status"] != "verified":
        confirm.append(
            _entry("combination_not_verified", "integrity", target, "조리 검수 전 후보 조합")
        )

    cond = parse(raw_conditions or {}, catalog)
    expected = build_core(combo, cond)
    changed = [k for k in COMPARED_FIELDS if plan.get(k) != expected[k]]
    if changed:
        issues.append(
            _entry(
                "plan_mismatch",
                "integrity",
                {**target, "fields": changed},
                "검수 원문·최신 조건으로 다시 만든 준비표와 다름",
            )
        )

    more_issues, more_confirm = check_combo(combo, cond, catalog)
    issues.extend(more_issues)
    confirm.extend(more_confirm)
    if inventory is None:
        confirm.append(_entry("inventory_missing", "inventory", target, "최신 재고 확인 필요"))
    else:
        amounts = shortage(expected["ingredients"], inventory, catalog)
        inventory_issues, inventory_confirm = check_inventory(amounts, cond)
        issues.extend(inventory_issues)
        confirm.extend(inventory_confirm)
        if plan.get("shortage") != amounts:
            confirm.append(
                _entry("inventory_changed", "inventory", target, "최신 재고로 준비표 재생성 필요")
            )
    return result(issues, confirm)
