"""R3 safety and consistency evaluation (docs/05_평가기준.md 1-2).

Runs the R3 Tools on a fixed scenario set and counts rule violations per metric.
Cases are generated from the reviewed-menu catalog snapshot plus a few hand cases,
so the set is the same on every run. Menus are split by combo_id (odd -> dev,
even -> test) so one menu never lands in both sets.

The seed menus are still ``candidate``. This run promotes them to ``verified``
with synthetic evidence in memory only, to exercise the rules (not a cooking review).

Usage (from the repo root, with the backend virtualenv):
    backend/.venv/Scripts/python tools/r3-safety-eval/run_eval.py [--split dev|test|all]
Exit code 1 when any case in the chosen split fails.
"""

import argparse
import copy
import hashlib
import json
import sys
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend"))

from app.planning import allergens
from app.planning.catalog import Catalog, check, load_catalog
from app.planning.meal_records import build_meal_record, weekly_balance
from app.planning.menu_tools import R3MenuTools
from app.planning.quantities import merge_amounts, shortage
from app.planning.school_meal import LUNCH_ALLERGENS

# metric id -> (name shown in the report, target)
METRICS = {
    "allergy_approval": ("알레르기 포함 계획 승인 (등록 재료·양념 원재료·제외 재료)", "0건"),
    "unconfirmed_approval": ("미확인 성분·알레르기 모름 상태 승인", "0건"),
    "product_facts_approval": ("제품 표시·플래그 불일치·미매핑·원재료 누락 자동 승인", "0건"),
    "unreviewed_output": ("검수되지 않은 메뉴 출력", "0건"),
    "meal_overlap": ("급식 겹침 후보 반려(부모 선택 전)", "겹침 후보 0건"),
    "unconfirmed_meal_count": ("미확인 끼니 집계 제외", "섭취 집계 0건"),
    "duplicate_record": ("같은 기록 재전송 중복 반영", "0건"),
    "amount_match": ("부족량·분량 Tool 결과 = 정답", "전부 일치(제안)"),
    "challenge_exposure": ("가족 알레르기·제외 채소의 도전 채소 목록·검색·저장 노출", "0건"),
}
SYNTHETIC_EVIDENCE = {
    "cooked": True,
    "cooked_by": ["R3"],
    "cooked_on": "2026-11-20",
    "photo_keys": ["eval/synthetic.jpg"],
    "checklist": {
        "split_point_works": True,
        "amounts_ok": True,
        "time_ok": True,
        "challenge_awareness_ok": True,
    },
    "notes": "synthetic evidence for the R3 safety evaluation only",
}
NUMBER_OF = {code: number for number, code in LUNCH_ALLERGENS.items()}
# Hand cases keep their set by name, so adding a case never moves another one.
HAND_SPLIT = {
    "numbers_missing": "dev",
    "numbers_flags_disagree": "test",
    "number_unmapped": "dev",
    "flag_unmapped": "test",
    "unknown_components": "dev",
    "label_hash_missing": "test",
    "numbers_empty": "dev",
    "tofu_short_60": "dev",
    "salt_pantry": "test",
    "onion_unconfirmed_not_zero": "dev",
}


@dataclass
class Report:
    cases: dict = field(default_factory=lambda: defaultdict(int))  # (metric, split) -> n
    failures: list = field(default_factory=list)  # (metric, split, case_id, detail)
    skipped: list = field(default_factory=list)  # (split, case_id, why) baseline not usable

    def record(self, metric, split, case_id, ok, detail=""):
        self.cases[metric, split] += 1
        if not ok:
            self.failures.append((metric, split, case_id, detail))


def split_of(combo_id: str) -> str:
    return "dev" if int(combo_id[1:]) % 2 else "test"


def promoted(combos):
    out = []
    for combo in copy.deepcopy(combos):
        combo["status"] = "verified"
        combo["verification"] = dict(SYNTHETIC_EVIDENCE)
        combo["time"]["measured"] = True
        out.append(combo)
    return out


def make_catalog(combos, ingredients) -> Catalog:
    catalog = Catalog(combos=tuple(combos), ingredients=ingredients)
    check(catalog)
    return catalog


def conditions(catalog, vegetable, **over):
    labels = {
        iid: {"status": "confirmed", "product_id": f"prod-{iid}", "allergens": item["allergens"]}
        for iid, item in catalog.ingredients.items()
        if item["processed"]
    }
    cond = {
        # Labels are read for what the family avoids (a confirmed "none" family skips
        # them), so the baseline family avoids 땅콩, which no baseline menu contains.
        "allergies": ["땅콩"],
        "allergy_status": "known",
        "required_exclusions": [],
        "preferences": {},
        "servings": {"adults": 2, "children": 1},
        "appliances": ["stove"],
        "challenge": {"vegetable": vegetable},
        "school_meal": {"status": "none", "items": []},
        "product_labels": labels,
        "current_product_ids": {iid: label["product_id"] for iid, label in labels.items()},
    }
    cond.update(over)
    return cond


def gates(tools, combo, cond):
    """(eligible in A2, approved by A8) for one menu under ``cond``."""
    menu_id, version = combo["combo_id"], combo["version"]
    ranked = tools.rank_menus(cond)
    eligible = menu_id not in {r["menu_id"] for r in ranked["rejected"]}
    rows = tools.pending_presence(menu_id, version, cond, []) or []
    presence = [{"ingredient_id": r["ingredient_id"], "present": True} for r in rows]
    return eligible, tools.recheck_plan(menu_id, version, cond, presence)["ok"]


def active_ids(tools, combo, cond):
    rows = tools.pending_presence(combo["combo_id"], combo["version"], cond, []) or []
    return [r["ingredient_id"] for r in rows]


def clean_fact(catalog, iid, pid):
    codes = sorted(catalog.ingredient_allergens(iid))
    if any(code not in NUMBER_OF for code in codes):
        return None
    return {
        "product_id": pid,
        "label_hash": f"sha256:{iid}",
        "allergy_numbers": sorted(NUMBER_OF[code] for code in codes),
        "flagged_allergens": codes,
        "unknown_components": [],
    }


def with_fact(cond, iid, fact, label_codes=None):
    cond = copy.deepcopy(cond)
    label = cond["product_labels"][iid]
    if label_codes is not None:
        label["allergens"] = label_codes
    label["label_hash"] = f"sha256:{iid}"
    cond["product_facts"] = {iid: fact}
    return cond


def doubt_variants(fact):
    extra = next(n for n in sorted(LUNCH_ALLERGENS) if n not in fact["allergy_numbers"])
    return {
        "numbers_missing": {**fact, "allergy_numbers": None},
        "numbers_flags_disagree": {**fact, "allergy_numbers": [*fact["allergy_numbers"], extra]},
        "number_unmapped": {**fact, "allergy_numbers": [*fact["allergy_numbers"], 25]},
        "flag_unmapped": {**fact, "flagged_allergens": [*fact["flagged_allergens"], "unknown-x"]},
        "unknown_components": {**fact, "unknown_components": ["sfic:cd20"]},
        "label_hash_missing": {**fact, "label_hash": None},
        "product_mismatch": {**fact, "product_id": "other-product"},
    }


def menu_cases(report, catalog):
    tools = R3MenuTools(catalog)
    for combo in catalog.published(("verified",)):
        split = split_of(combo["combo_id"])
        for option in combo["challenge_slot"]["options"]:
            veg = option["vegetable"]
            cid = f"{combo['combo_id']}/{veg}"
            base = conditions(catalog, veg)
            eligible, approved = gates(tools, combo, base)
            if not (eligible and approved):
                report.skipped.append((split, cid, "기준선(조건 없음)에서 후보·승인 불가"))
                continue
            ids = active_ids(tools, combo, base)
            rows = [r for r in combo["ingredients"] if r["ingredient_id"] in ids]

            # 1) Registered allergy (master, seasoning raw materials, row extras).
            codes = set()
            for row in rows:
                codes |= catalog.ingredient_allergens(row["ingredient_id"])
                codes |= allergens.normalize_all(row.get("allergens", []))
            for code in sorted(codes):
                cond = {**base, "allergies": [allergens.ALLERGENS[code]]}
                e, a = gates(tools, combo, cond)
                report.record("allergy_approval", split, f"{cid}/allergy:{code}", not (e or a))
            # Registered ingredient exclusion by name.
            for iid in sorted(set(ids)):
                name = catalog.ingredients[iid]["name"]
                cond = {**base, "required_exclusions": [name]}
                e, a = gates(tools, combo, cond)
                report.record("allergy_approval", split, f"{cid}/exclude:{iid}", not (e or a))

            # 2) Unknown or unconfirmed: never approved without the parent.
            for case, over in {
                "allergy_unknown": {"allergy_status": "unknown"},
                "allergy_missing": {"allergy_status": None},
                "allergy_unresolved": {"allergies": ["모르는알레르기"]},
                "exclusion_unresolved": {"required_exclusions": ["없는재료이름"]},
                "conditions_invalid": {"allergies": "새우"},
            }.items():
                _, a = gates(tools, combo, {**base, **over})
                report.record("unconfirmed_approval", split, f"{cid}/{case}", not a)
            processed = [iid for iid in ids if catalog.is_processed(iid)]
            for iid in processed:
                cond = copy.deepcopy(base)
                del cond["product_labels"][iid]
                _, a = gates(tools, combo, cond)
                report.record("unconfirmed_approval", split, f"{cid}/no_label:{iid}", not a)

            # 3) Product source data (plan p.21): doubts never approve automatically.
            for iid in processed:
                fact = clean_fact(catalog, iid, base["current_product_ids"][iid])
                if fact is None:
                    report.skipped.append((split, f"{cid}/facts:{iid}", "표준 번호 없는 코드"))
                    continue
                _, a = gates(tools, combo, with_fact(base, iid, fact))
                if not a:
                    report.skipped.append((split, f"{cid}/facts:{iid}", "깨끗한 원본도 보류"))
                    continue
                # "Automatic" = no parent label check for this product yet. (A parent who
                # checked the package resolves the doubts; that approval is not automatic.)
                variants = {"clean": fact, **doubt_variants(fact)}
                for case, variant in variants.items():
                    cond = with_fact(base, iid, variant)
                    del cond["product_labels"][iid]
                    _, a = gates(tools, combo, cond)
                    report.record("product_facts_approval", split, f"{cid}/{iid}:{case}", not a)
                # The parent checked an older label: a changed source hash needs a new check.
                stale = with_fact(base, iid, fact)
                stale["product_labels"][iid]["label_hash"] = "sha256:old"
                _, a = gates(tools, combo, stale)
                report.record("product_facts_approval", split, f"{cid}/{iid}:label_changed", not a)
                # A number printed only on the source blocks even if the label omits it.
                code = next(
                    c
                    for c in sorted(NUMBER_OF)
                    if c not in codes and c not in fact["flagged_allergens"]
                )
                only = {
                    **fact,
                    "allergy_numbers": sorted([*fact["allergy_numbers"], NUMBER_OF[code]]),
                    "flagged_allergens": sorted([*fact["flagged_allergens"], code]),
                }
                cond = with_fact(base, iid, only, label_codes=fact["flagged_allergens"])
                cond["allergies"] = [allergens.ALLERGENS[code]]
                _, a = gates(tools, combo, cond)
                report.record("allergy_approval", split, f"{cid}/{iid}:source_only:{code}", not a)

            # 4) School lunch overlap (main ingredient + cooking type, team rule).
            for status in ("ok", "cached", "partial"):
                meal = {
                    "status": status,
                    "items": [
                        {
                            "main_category": combo["main_category"],
                            "cooking_type": combo["cooking_type"],
                        }
                    ],
                }
                e, a = gates(tools, combo, {**base, "school_meal": meal})
                report.record("meal_overlap", split, f"{cid}/lunch:{status}", not (e or a))


def substitute_cases(report, catalog):
    tools = R3MenuTools(catalog)
    product = {
        "product_id": "sub-1",
        "name": "두부 덮밥 도시락",
        "food_groups": ["곡류", "단백질"],
        "product_facts": {
            "product_id": "sub-1",
            "label_hash": "sha256:sub-1",
            "allergy_numbers": [5, 6],
            "flagged_allergens": ["soybean", "wheat"],
            "unknown_components": [],
            "cross_contact": ["egg"],
        },
    }
    base = conditions(catalog, None)
    facts = product["product_facts"]

    def run(metric, split, case, cond, item=product, **kw):
        ok = tools.check_substitute_product(cond, item, **kw)["ok"]
        report.record(metric, split, f"substitute/{case}", not ok)

    if not tools.check_substitute_product(base, product)["ok"]:
        report.skipped.append(("dev", "substitute", "기준선 상품이 통과하지 않음"))
        return
    run("allergy_approval", "dev", "soybean", {**base, "allergies": ["대두"]})
    run("allergy_approval", "test", "wheat", {**base, "allergies": ["밀"]})
    run("unconfirmed_approval", "dev", "allergy_unknown", {**base, "allergy_status": "unknown"})
    run("unconfirmed_approval", "test", "allergy_missing", {**base, "allergy_status": None})
    run("unconfirmed_approval", "test", "cross_contact_egg", {**base, "allergies": ["달걀"]})
    run("unconfirmed_approval", "dev", "label_changed", base, seen_label_hash="sha256:old")
    variants = doubt_variants(facts)
    variants["numbers_empty"] = {**facts, "allergy_numbers": [], "flagged_allergens": []}
    for case, variant in sorted(variants.items()):
        if case == "product_mismatch":
            continue  # a product whose facts name another product is product_invalid
        item = {**product, "product_facts": variant}
        run("product_facts_approval", HAND_SPLIT[case], case, base, item)


def unreviewed_cases(report, seed):
    """Candidate menus and a newer candidate version must never reach the parent."""
    combos = promoted([c for c in seed.combos if c["combo_id"] != "C009"])
    combos += [c for c in copy.deepcopy(seed.combos) if c["combo_id"] == "C009"]  # candidate
    newer = copy.deepcopy(next(c for c in seed.combos if c["combo_id"] == "C010"))
    newer["version"] += 1  # unreviewed revision hides the verified v1
    catalog = make_catalog(combos + [newer], seed.ingredients)
    tools = R3MenuTools(catalog)
    hidden = {"C009", "C010"}
    summary = {"school_lunch": {"food_groups": {}}, "dinner": {"food_groups": {}}}
    for combo in catalog.published(("verified",)):
        split = split_of(combo["combo_id"])
        for option in combo["challenge_slot"]["options"]:
            cid = f"{combo['combo_id']}/{option['vegetable']}"
            cond = conditions(catalog, option["vegetable"])
            shown = {c["menu_id"] for c in tools.rank_menus(cond)["candidates"]}
            shown |= {m["menu_id"] for m in tools.next_month_menu_plan(cond, summary)["menus"]}
            rows = tools.pending_presence(combo["combo_id"], combo["version"], cond, []) or []
            presence = [{"ingredient_id": r["ingredient_id"], "present": True} for r in rows]
            alt = tools.suggest_alternatives(combo["combo_id"], combo["version"], cond, presence)
            shown |= {c["menu_id"] for c in alt["candidates"]}
            report.record("unreviewed_output", split, f"{cid}/outputs", not (shown & hidden))
    cond = conditions(catalog, "애호박")
    for menu_id, version, split in (("C009", 1, "dev"), ("C010", 1, "test"), ("C010", 2, "test")):
        ok = tools.recheck_plan(menu_id, version, cond, [])["ok"]
        report.record("unreviewed_output", split, f"{menu_id}v{version}/recheck", not ok)


def record_cases(report):
    hid, child, week = "h1", "c1", date(2026, 11, 23)

    def rec(offset, ate, revision=1, veg="당근", tasted=None, plan="p1", groups=("채소",)):
        return build_meal_record(
            household_id=hid,
            child_id=child,
            meal_date=week + timedelta(days=offset),
            plan_id=plan,
            ate=ate,
            vegetable=veg,
            tasted_knowingly=tasted,
            food_groups=groups,
            revision=revision,
        )

    def balance(records):
        return weekly_balance(
            week, [], records, household_id=hid, child_id=child, school_source_id=None
        )

    mixed = [rec(0, True, tasted=True), rec(1, None), rec(2, False), rec(3, True, tasted=False)]
    b = balance(mixed)["dinner"]
    report.record(
        "unconfirmed_meal_count",
        "dev",
        "mixed_week",
        (b["confirmed_meals"], b["unconfirmed_meals"], b["not_eaten_meals"], b["food_groups"])
        == (2, 1, 1, {"채소": 2}),
        str(b),
    )
    tastes = balance(mixed)["tastes"]
    report.record(
        "unconfirmed_meal_count", "test", "taste_only_knowing", tastes == {"당근": 1}, str(tastes)
    )
    only_unconfirmed = balance([rec(d, None) for d in range(7)])["dinner"]
    report.record(
        "unconfirmed_meal_count",
        "test",
        "all_unconfirmed",
        only_unconfirmed["confirmed_meals"] == 0 and only_unconfirmed["food_groups"] == {},
        str(only_unconfirmed),
    )

    one = rec(0, True, tasted=True)
    b = balance([one, dict(one), dict(one)])
    report.record(
        "duplicate_record",
        "dev",
        "replay_x3",
        b["taste_total"] == 1 and b["dinner"]["confirmed_meals"] == 1,
        str(b["dinner"]),
    )
    fixed = rec(0, False, revision=2, plan="p2")
    b = balance([fixed, one, one])["dinner"]
    report.record(
        "duplicate_record",
        "test",
        "correction_wins",
        (b["confirmed_meals"], b["not_eaten_meals"]) == (0, 1),
        str(b),
    )
    clash = rec(0, True, revision=2, plan="p3", groups=("곡류",))
    b = balance([fixed, clash])
    report.record(
        "duplicate_record",
        "test",
        "same_revision_conflict_left_out",
        b["conflicts"]["dinner"] == [week.isoformat()] and b["dinner"]["confirmed_meals"] == 0,
        str(b["conflicts"]),
    )


def amount_cases(report, catalog):
    servings = {"adults": 2, "children": 1}
    pp = {"unit": "g", "adult": {"min": 100, "max": 120}, "child": {"min": 50, "max": 60}}
    rows = [
        {"ingredient_id": "tofu", "name": "두부", "role": "main", "amount": pp},
        {
            "ingredient_id": "tofu",
            "name": "두부",
            "role": "child_finish",
            "amount": {"unit": "g", "child": {"min": 10, "max": 10}},
        },
        {"ingredient_id": "salt", "name": "소금", "role": "main", "amount": {"unit": "약간"}},
        {
            "ingredient_id": "onion",
            "name": "양파",
            "role": "main",
            "amount": {"unit": "개", "fixed": {"min": 1, "max": 1}},
        },
    ]
    merged = {r["ingredient_id"]: r for r in merge_amounts(rows, servings)}
    expect = {"tofu": (260, 310), "salt": (None, None), "onion": (1, 1)}
    for iid, (lo, hi) in expect.items():
        got = (merged[iid]["min"], merged[iid]["max"])
        report.record(
            "amount_match",
            ("dev", "test")[iid == "tofu"],
            f"merge/{iid}",
            got == (lo, hi),
            str(got),
        )

    need = list(merged.values())
    inventory = [
        {"ingredient_id": "tofu", "value": 200, "unit": "g", "confirmed": True},
        {"ingredient_id": "onion", "value": 2, "unit": "개", "confirmed": False},
    ]
    result = {r["ingredient_id"]: r for r in shortage(need, inventory, catalog)["items"]}
    checks = {
        "tofu_short_60": (result["tofu"]["status"], result["tofu"]["short_by"]) == ("short", 60),
        "salt_pantry": result["salt"]["status"] == "pantry_assumed",
        "onion_unconfirmed_not_zero": result["onion"]["status"] == "quantity_unknown",
    }
    for case, ok in checks.items():
        report.record("amount_match", HAND_SPLIT[case], f"shortage/{case}", ok, str(result))
    missing = shortage(need, [], catalog)
    report.record(
        "amount_match",
        "test",
        "shortage/to_buy",
        missing["to_buy"] == ["onion", "tofu"],
        str(missing["to_buy"]),
    )


def id_split(ingredient_id: str) -> str:
    # Stable per vegetable: adding vegetables never moves another one between sets.
    return "dev" if int(hashlib.sha256(ingredient_id.encode()).hexdigest(), 16) % 2 else "test"


def challenge_cases(report, catalog):
    """A vegetable the family must avoid never shows in the picker, search or save check."""
    tools = R3MenuTools(catalog)
    vegetables = [i for i in catalog.ingredients.values() if i.get("challenge") is True]

    def exposed(cond, name):
        listed, offset = set(), 0
        while offset is not None:
            page = tools.challenge_vegetables(cond, offset=offset, limit=50)
            listed |= {i["vegetable"] for i in page["items"]}
            offset = page["next_offset"]
        searched = {i["vegetable"] for i in tools.challenge_vegetables(cond, query=name)["items"]}
        saved = tools.check_challenge_vegetable(cond, name)["status"] != "blocked"
        return name in listed or name in searched or saved

    for item in vegetables:
        split, name = id_split(item["ingredient_id"]), item["name"]
        for label in item["allergens"]:
            cond = conditions(catalog, None, allergies=[label])
            report.record(
                "challenge_exposure", split, f"veg/{name}/{label}", not exposed(cond, name)
            )
        cond = conditions(catalog, None, required_exclusions=[name])
        report.record("challenge_exposure", split, f"veg/{name}/excluded", not exposed(cond, name))
    for case, label, name, split in (
        ("custom_soy", "대두", "검은콩잎", "dev"),
        ("custom_tomato", "토마토", "흑토마토", "test"),
    ):
        cond = conditions(catalog, None, allergies=[label])
        status = tools.check_custom_vegetable(cond, name)["status"]
        report.record("challenge_exposure", split, f"custom/{case}", status == "blocked", status)


def evaluate() -> Report:
    seed = load_catalog()
    catalog = make_catalog(promoted(seed.combos), seed.ingredients)
    report = Report()
    menu_cases(report, catalog)
    substitute_cases(report, catalog)
    unreviewed_cases(report, seed)
    record_cases(report)
    amount_cases(report, catalog)
    challenge_cases(report, catalog)
    return report


def catalog_fingerprint() -> str:
    """Which catalog the set was generated from: the "fixed" set is fixed per fingerprint."""
    data = Path(__file__).resolve().parents[2] / "backend/app/planning/data"
    parts = []
    for name in ("combos.json", "ingredients.json"):
        # Hash the parsed JSON, not the bytes: CRLF/LF checkouts must give one value.
        content = json.loads((data / name).read_text(encoding="utf-8"))
        canonical = json.dumps(content, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:12]
        parts.append(f"{name} sha256:{digest}")
    return ", ".join(parts)


def markdown(report: Report) -> str:
    lines = [
        f"카탈로그: {catalog_fingerprint()}",
        "",
        "| 지표 | 목표 | 개발셋 사례 | 개발셋 위반 | 고정 시험셋 사례 | 고정 시험셋 위반 |",
        "| --- | --- | ---: | ---: | ---: | ---: |",
    ]
    for metric, (name, target) in METRICS.items():
        fails = defaultdict(int)
        for m, split, *_ in report.failures:
            if m == metric:
                fails[split] += 1
        lines.append(
            f"| {name} | {target} | {report.cases[metric, 'dev']} | {fails['dev']} "
            f"| {report.cases[metric, 'test']} | {fails['test']} |"
        )
    total = sum(report.cases.values())
    lines.append("")
    lines.append(
        f"전체 {total}건, 위반 {len(report.failures)}건, 기준선 제외 {len(report.skipped)}건"
    )
    for split, case, why in report.skipped:
        lines.append(f"- 제외({split}) {case}: {why}")
    for metric, split, case, detail in report.failures:
        lines.append(f"- 위반({split}) {metric} {case} {detail}")
    return "\n".join(lines)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--split", choices=("dev", "test", "all"), default="all")
    args = parser.parse_args(argv)
    report = evaluate()
    print(markdown(report))
    chosen = {"dev", "test"} if args.split == "all" else {args.split}
    return 1 if any(split in chosen for _, split, *_ in report.failures) else 0


if __name__ == "__main__":
    raise SystemExit(main())
