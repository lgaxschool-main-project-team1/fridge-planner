"""Validation rules (검증 규칙 5종) plus plan integrity.

``validate`` returns the shape R2's graph expects:
``{"ok": bool, "issues": [...], "needs_confirmation": [...]}``.
- issues: the plan breaks a rule; the graph may re-plan (max 2).
- needs_confirmation: cannot be fixed by re-planning (unknown allergy, unconfirmed
  product label, mapping failure, unverified combination). Never auto-relaxed.

Each entry is ``{"code", "rule", "target", "message"}``. Codes are snake_case so
they match R2's tests and can be mapped to screen text by R4.
"""

import re
from typing import Any

from app.r3 import allergens
from app.r3.catalog import Catalog

HIDDEN = re.compile(r"다지|다져|갈아|섞어|섞는|섞은|숨겨|숨기|덮어|덮는|덮은|으깨")
NEGATED = re.compile(r"(섞|덮|숨기|넣)지 않|닿지 않|섞지 말")
VISIBLE_PLACEMENTS = frozenset({"separate_on_plate", "on_top", "side_dish"})

# Team decision pending (R3 기획서 8장 #2): "main_and_type" rejects only when both
# the main ingredient and cooking type match today's school lunch; "main_only"
# rejects on the main ingredient alone.
MEAL_OVERLAP_RULE = "main_and_type"


# ---- condition accessors ---------------------------------------------------


def avoid_codes(conditions: dict[str, Any]) -> frozenset[str]:
    codes = set(allergens.normalize_all(conditions.get("allergies", [])))
    for entry in conditions.get("required_exclusions", []):
        try:
            codes.add(allergens.normalize(entry))
        except allergens.UnknownAllergen:
            pass
    return frozenset(codes)


def excluded_ingredient_ids(conditions: dict[str, Any]) -> frozenset[str]:
    out = set()
    for entry in conditions.get("required_exclusions", []):
        try:
            allergens.normalize(entry)
        except allergens.UnknownAllergen:
            out.add(entry)
    return frozenset(out)


def label_of(conditions: dict[str, Any], ingredient_id: str) -> dict[str, Any] | None:
    return conditions.get("product_labels", {}).get(ingredient_id)


def ingredient_codes(
    catalog: Catalog, conditions: dict[str, Any], ingredient: dict[str, Any]
) -> frozenset[str]:
    """Allergen codes from the master, the combo row and a confirmed product label."""
    codes = set(catalog.ingredient_allergens(ingredient["ingredient_id"]))
    codes |= allergens.normalize_all(ingredient.get("allergens", []))
    label = label_of(conditions, ingredient["ingredient_id"])
    if label and label.get("status") == "confirmed":
        codes |= allergens.normalize_all(label.get("allergens", []))
    return frozenset(codes)


def meal_overlaps(conditions: dict[str, Any], main_category: str, cooking_type: str) -> bool:
    meal = conditions.get("school_meal") or {}
    if meal.get("status") not in ("ok", "cached"):
        return False
    for item in meal.get("items", []):
        same_main = item.get("main_category") == main_category
        same_type = item.get("cooking_type") == cooking_type
        if same_main and (same_type or MEAL_OVERLAP_RULE == "main_only"):
            return True
    return False


def is_hidden_text(text: str) -> bool:
    return bool(HIDDEN.search(NEGATED.sub("", text)))


# ---- validation --------------------------------------------------------------


def _entry(code: str, rule: str, target: dict[str, Any], message: str) -> dict[str, Any]:
    return {"code": code, "rule": rule, "target": target, "message": message}


def _source_texts(combo: dict[str, Any]) -> dict[str, str]:
    texts = {f"common-{s['no']}": s["text"] for s in combo["common_steps"]}
    texts["split"] = combo["split"]["instruction"]
    for who in ("adult", "child"):
        for s in combo["finishes"][who]:
            texts[f"{who}-{s['no']}"] = s["text"]
    return texts


def validate(plan: dict[str, Any], conditions: dict[str, Any], catalog: Catalog) -> dict:
    issues: list[dict] = []
    confirm: list[dict] = []
    combo_id = plan.get("combination_id")
    target = {"combination_id": combo_id, "combination_version": plan.get("combination_version")}

    combo = catalog.get(combo_id, plan.get("combination_version"))
    if combo is None:
        issues.append(_entry("unknown_combination", "integrity", target, "검수 조합에 없는 계획"))
        return {"ok": False, "issues": issues, "needs_confirmation": confirm}

    # Integrity: every step must be the reviewed text, unchanged.
    source = _source_texts(combo)
    for step in plan.get("steps", []):
        if source.get(step.get("step_id")) != step.get("text"):
            issues.append(
                _entry(
                    "step_not_reviewed",
                    "integrity",
                    {**target, "step_id": step.get("step_id")},
                    "검수 원문과 다른 단계",
                )
            )
    if combo["status"] != "verified":
        confirm.append(
            _entry("combination_not_verified", "integrity", target, "조리 검수 전 후보 조합")
        )

    combo_rows = {i["ingredient_id"]: i for i in combo["ingredients"]}
    avoid = avoid_codes(conditions)
    excluded = excluded_ingredient_ids(conditions)
    unknown_allergy = bool(conditions.get("allergy_unknown"))

    # 1) Allergy, 2) unconfirmed product label.
    for ing in plan.get("ingredients", []):
        iid = ing["ingredient_id"]
        row = combo_rows.get(iid)
        if row is None:
            issues.append(
                _entry(
                    "ingredient_not_in_combination",
                    "integrity",
                    {**target, "ingredient_id": iid},
                    "조합에 없는 재료",
                )
            )
            continue
        codes = ingredient_codes(catalog, conditions, row)
        found = allergens.hits(codes, avoid)
        if found or iid in excluded:
            issues.append(
                _entry(
                    "allergen_hit",
                    "allergy",
                    {**target, "ingredient_id": iid, "allergens": sorted(found)},
                    f"{row['name']}: 가족 알레르기·제외 재료",
                )
            )
        elif unknown_allergy and codes:
            confirm.append(
                _entry(
                    "allergy_unknown",
                    "allergy",
                    {**target, "ingredient_id": iid, "allergens": sorted(codes)},
                    f"{row['name']}: 알레르기 '모름' 가족 확인 필요",
                )
            )
        if catalog.is_processed(iid) or row.get("processed"):
            label = label_of(conditions, iid)
            if not label or label.get("status") != "confirmed":
                confirm.append(
                    _entry(
                        "label_unconfirmed",
                        "label",
                        {**target, "ingredient_id": iid},
                        f"{row['name']}: 제품 성분표 미확인",
                    )
                )

    # Integrity: required ingredients cannot be dropped to pass the allergy check.
    servings = plan.get("servings", {})
    planned = {i["ingredient_id"] for i in plan.get("ingredients", [])}
    for row in combo["ingredients"]:
        needed = not row.get("optional") and row["role"] != "challenge"
        if row["role"] == "child_finish" and servings.get("children", 0) == 0:
            needed = False
        if needed and row["ingredient_id"] not in planned:
            issues.append(
                _entry(
                    "required_ingredient_omitted",
                    "integrity",
                    {**target, "ingredient_id": row["ingredient_id"]},
                    f"{row['name']} 누락",
                )
            )

    # 3) Portion: fixed (per-batch) amounts are reviewed for basis ±1 people.
    people = servings.get("adults", 0) + servings.get("children", 0)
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

    # 4) Form: the challenge vegetable must stay recognizable.
    challenge = plan.get("challenge")
    if challenge:
        options = {o["vegetable"]: o for o in combo["challenge_slot"]["options"]}
        option = options.get(challenge.get("vegetable"))
        if option is None or option != {k: challenge.get(k) for k in option}:
            issues.append(
                _entry("challenge_not_reviewed", "form", target, "검수된 도전 채소 옵션과 다름")
            )
        elif (
            option["placement"] not in VISIBLE_PLACEMENTS
            or is_hidden_text(option["form"])
            or is_hidden_text(option["prep"])
            or any(is_hidden_text(s["text"]) for s in combo["finishes"]["child"])
        ):
            issues.append(_entry("form_hidden", "form", target, "도전 채소가 알아볼 수 없는 형태"))
        if servings.get("children", 0) == 0:
            issues.append(_entry("challenge_without_child", "form", target, "아이 없이 도전 포함"))

    # 5) School meal overlap.
    meal = conditions.get("school_meal") or {}
    if meal.get("status") == "mapping_failed":
        confirm.append(_entry("meal_mapping_failed", "meal", target, "급식 메뉴 분류 확인 필요"))
    elif meal_overlaps(conditions, combo["main_category"], combo["cooking_type"]):
        issues.append(_entry("meal_overlap", "meal", target, "오늘 점심 급식과 겹침"))

    return {"ok": not issues and not confirm, "issues": issues, "needs_confirmation": confirm}
