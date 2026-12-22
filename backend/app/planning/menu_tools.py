"""R3 menu tools for the menu-first dinner flow."""

import re
from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import replace
from datetime import date, timedelta
from fractions import Fraction
from itertools import groupby
from typing import Any

from app.planning import allergens, child_guides, child_notes
from app.planning.catalog import (
    PANTRY,
    PART_OF,
    Catalog,
    dinner_reviewed_menus_enabled,
    is_data_reviewed,
    is_offerable,
    load_catalog,
    offerable_menus,
    same_food,
)
from app.planning.child_split import STATUSES as CHILD_SPLIT_STATUSES
from app.planning.child_split import child_split_status
from app.planning.conditions import ProductFacts, _product_facts, parse
from app.planning.display_fixes import HIDDEN
from app.planning.measures import household_reading
from app.planning.menu_class import (
    COOK_METHODS,
    COURSES,
    CUISINES,
    MAIN_INGREDIENTS,
    ROLES,
    SIDE_PART,
    ingredient_kinds,
    is_staple_soup,
    vegetable_forms,
)
from app.planning.planner import active_rows
from app.planning.quantities import merge_amounts
from app.planning.rules import _STEP_EXCLUSIONS, _entry, check_combo, row_codes

PHOTO_LIMIT = 6
VEGETABLE_NAME = re.compile(r"[가-힣A-Za-z ]{1,20}")
CANDIDATE_LIMIT = 3
# Meal places a side fills, in the order recommend_sides offers them (#316 basis).
SIDE_PLACES = ("soup", "vegetable", "kimchi")
SIDE_OPTION_LIMIT = 5
# How a side goes with the main, most important first (sources in recommend_sides).
SIDE_MATCHES = (
    "challenge_vegetable",
    "other_main_ingredient",
    "other_cooking_method",
)
# Same shape as a rules.py issue, so rejected-menu consumers need no change.
CHILD_SPLIT_PENDING = {
    "code": "child_split_pending",
    "rule": "child_split",
    "target": {},
    "message": "아이 몫 분리 방법 검수 전",
}
A8_CONFIRMATIONS = frozenset({"allergy_unknown", "allergy_status_unknown", "label_unconfirmed"})
PRESENCE_REASONS = {
    None: {
        None,
        "uncertain",
        "no_visible_evidence",
        "partially_occluded",
        "region_unclear",
        "label_unreadable",
        "ambiguous_item",
    },
    True: {None, "parent_yes", "label_readable", "appearance_distinct", "stock_recent"},
    False: {None, "parent_no"},
}
LABEL_RESOLUTIONS = ["label_checked_ok", "exclude", "unresolved"]
UNKNOWN_ALLERGY_RESOLUTIONS = ["exclude", "unresolved"]

# Use the same food group names as the reviewed school menu mappings.
MAIN_FOOD_GROUPS = {
    "닭고기": "단백질",
    "돼지고기": "단백질",
    "쇠고기": "단백질",
    "두부": "단백질",
    "생선": "단백질",
    "해산물": "단백질",
    "달걀": "단백질",
    "쌀": "곡류",
    "면": "곡류",
    "채소": "채소",
}
FOOD_GROUP_ORDER = ("곡류", "단백질", "채소", "과일", "유제품")

# #247 score ranking (기획서 13·33쪽). Weights are an untested hypothesis: tune them on
# the dev set and bump SCORE_VERSION whenever they change. Ties break on menu_id.
SCORE_VERSION = "2026-12-19.v2"
SCORE_WEIGHTS = {
    "favorite": 2,  # parent's favorite chip (not a popularity count)
    "recent": (-4, -3, -2, -1),  # nearest confirmed dinner first; older ones -1
    "confirmation": -1,  # an A8 question remains before approval
    "food_group_week": 2,  # scaled by how far the group is below the week's most served
    "lunch_main": -2,  # same main ingredient as today's confirmed lunch
    "protein_repeat": -1,  # same protein main ingredient as the last dinner
    "cooking_repeat": -1,  # same cooking family as the last dinner
    "vegetable": 1,  # a served non-pantry row is a 채소 ingredient (incl. the challenge one)
    # scaled by the share of all households' recorded challenge tastes for this menu
    # (positive only: a low or missing rate is 0, never a penalty)
    "challenge_success": 1,
}
# Cooking types that count as one family for repetition (variety only, not salt or fat).
COOKING_FAMILIES = {"국": "broth", "찌개": "broth", "조림": "broth", "튀김": "fried", "전": "fried"}
LUNCH_CONFIRMED = frozenset({"ok", "cached", "partial"})
CHALLENGE_GUIDE_KEYS = ("form", "prep", "serve")


def _served(combo, cond) -> dict[str, Any]:
    """Name, challenge vegetable and food groups this menu actually serves.

    The challenge vegetable is set only when that vegetable's challenge row is
    part of the menu, so a taste is never recorded for a vegetable the child did
    not get. Food groups come from the reviewed main category, plus 채소 for that
    challenge vegetable; anything not reviewed is left out instead of guessed.
    """
    served = any(row["role"] == "challenge" for row in active_rows(combo, cond))
    vegetable = cond.challenge_vegetable if served else None
    groups = {MAIN_FOOD_GROUPS.get(combo["main_category"])}
    option = next(
        (
            o
            for o in combo["challenge_slot"]["options"]
            if vegetable and o["vegetable"] == vegetable
        ),
        {},
    )
    # How to shape, prepare and serve the piece, so the parent sees more than a name (#375).
    guide = {
        key: option[key].strip()
        for key in CHALLENGE_GUIDE_KEYS
        if isinstance(option.get(key), str) and option[key].strip()
    }
    if vegetable:
        groups.add("채소")
    groups.discard(None)
    return {
        "name": combo["name"],
        "challenge_vegetable": vegetable,
        "challenge_guide": guide or None,
        "food_groups": [group for group in FOOD_GROUP_ORDER if group in groups],
    }


def _unavailable_in(combo, cond, unavailable) -> list[str]:
    """Tonight-missing ingredients this menu uses, steps included (#448)."""
    if not unavailable:
        return []
    used = {row["ingredient_id"] for row in active_rows(combo, cond)}
    if step_id := _STEP_EXCLUSIONS.get((combo["combo_id"], combo["version"])):
        used.add(step_id)
    return sorted(used & unavailable)


def _presence_index(rows):
    present = {}
    for row in rows:
        ingredient_id, value = row["ingredient_id"], row["present"]
        if ingredient_id in present:
            raise ValueError("duplicate ingredient presence")
        if value is not None and type(value) is not bool:
            raise ValueError("present must be true, false or null")
        reason = row.get("presence_reason")
        if reason not in PRESENCE_REASONS[value]:
            raise ValueError("presence reason is incompatible with present")
        present[ingredient_id] = (value, reason)
    return present


ALMOST_GAP = 2  # #348: "재료 1~2개만 사거나 확인하면 되는 메뉴"
# #351 R5: "bonus" (P2, default) reorders the same candidates by confirmed stock;
# "ready_only" keeps only menus whose ingredients are all confirmed (comparison arm).
STOCK_MODES = ("bonus", "ready_only")


def _stock_of(fridge, ingredient_id):
    """The parent's own answer for this ID, else the answer for the same food."""
    value = fridge.get(ingredient_id)
    if value is not None:
        return value
    food = same_food(ingredient_id)
    answers = {v for i, v in fridge.items() if same_food(i) == food} - {None}
    if answers:
        return max(answers)
    # A registered cut (돼지고기 앞다리살) is the plain ingredient (돼지고기), one way only.
    parts = {v for i, v in fridge.items() if i in PART_OF and same_food(PART_OF[i]) == food}
    return True if True in parts else None


def _stock_index(rows):
    """ingredient_id → True (in the fridge) / False (not there) / None (unknown)."""
    stock = {}
    for row in rows:
        ingredient_id, value = row["ingredient_id"], row.get("present")
        if ingredient_id in stock:
            raise ValueError("duplicate ingredient stock")
        if value is not None and type(value) is not bool:
            raise ValueError("present must be true, false or null")
        stock[ingredient_id] = value
    return stock


def _confirmed_stock_index(rows):
    fridge = None if rows is None else _stock_index(rows)
    return fridge if fridge and any(value is not None for value in fridge.values()) else None


def _stock_summary(stock, ingredients):
    return {
        "have": len(stock["have"]),
        "total": sum(map(len, stock.values())),
        "missing_names": [ingredients[iid]["name"] for iid in stock["missing"]],
        "unknown_count": len(stock["unknown"]),
    }


def _stock_split(combo, cond, fridge):
    """Seasoning and optional garnish rows are left out; the challenge row counts."""
    split = {"have": [], "missing": [], "unknown": []}
    seen = set()
    for row in active_rows(combo, cond):
        if row["ingredient_id"] in PANTRY or (
            row.get("optional") and row["name"] != cond.challenge_vegetable
        ):
            continue
        # One food counts once: 제육볶음's 다진파·다진파·대파 is one 대파, not 3 of 6.
        if same_food(row["ingredient_id"]) in seen:
            continue
        seen.add(same_food(row["ingredient_id"]))
        value = _stock_of(fridge, row["ingredient_id"])
        split["unknown" if value is None else "have" if value else "missing"].append(
            row["ingredient_id"]
        )
    return split


def _stock_share(item):
    """P2: the share of the menu's counted ingredients the parent confirmed in the
    fridge. Missing and unknown rows add nothing and take nothing away."""
    stock = item["stock"]
    total = len(stock["have"]) + len(stock["missing"]) + len(stock["unknown"])
    # Nothing to count (seasoning only) is ready, so it ranks as fully stocked (#351 R6).
    return Fraction(len(stock["have"]), total) if total else Fraction(1)


def _slot_order(eligible, recent):
    """Reserve room for a new menu, then fill remaining places with repeats."""
    not_recent = [item for item in eligible if item["menu_id"] not in recent]
    repeats = [item for item in eligible if item["menu_id"] in recent]
    favorites_not_recent = [item for item in not_recent if not item["is_new"]]
    fresh = [item for item in not_recent if item["is_new"]]
    if fresh:
        selected = (
            favorites_not_recent[: CANDIDATE_LIMIT - 1]
            + fresh
            + favorites_not_recent[CANDIDATE_LIMIT - 1 :]
        )
    else:
        selected = not_recent
    selected += repeats
    return selected


# Rice, flour, noodles and seasoning are kept outside the fridge, so a photo cannot show
# them; 감자·고구마 are in the same kind but sit in the vegetable drawer.
_DRY_KINDS = frozenset({"곡류·면·떡", "양념·기름"})
_DRAWER = frozenset({"potato", "fs_383ba0d564"})  # 감자, 고구마
_DISH_WORDS = frozenset({"김밥", "국수", "만두", "냉면", "주먹", "비빔"})
_PROTEIN = frozenset({"육류", "가공육", "생선", "해산물", "어묵", "달걀", "두부·콩"})
_MEAT = frozenset({"육류", "가공육", "생선", "해산물"})


def _core_ingredient(combo, main):
    """The ingredient that makes the dish, for "주재료가 냉장고에 없으면 뒤로" (#501).

    ``main`` is the heaviest row (menu_class). When that is rice, flour or noodles, the
    dish is judged by the row its name carries (쇠고기덮밥 → 쇠고기, 참치죽 → 참치통조림,
    감자수제비 → 감자), else by its protein, else by ``main`` itself.
    """
    kinds = ingredient_kinds()
    if main is None or kinds.get(main) not in _DRY_KINDS or same_food(main) in _DRAWER:
        return main
    rows = [
        row
        for row in combo["ingredients"]
        if row["ingredient_id"] not in PANTRY
        and not row.get("optional")
        and (
            same_food(row["ingredient_id"]) in _DRAWER
            or kinds.get(row["ingredient_id"]) not in _DRY_KINDS | {"물·육수"}
        )
    ]
    protein = [row for row in rows if kinds.get(row["ingredient_id"]) in _PROTEIN]
    # A named protein first, then the earliest named row. One letter only for a protein
    # (닭), and never the dish word: 새싹참치김밥 is 참치, not 새싹채소, 김 or 김밥용김.
    # Only the dish part (토마토를 곁들인 마늘밥 → 마늘밥), and not a sauce (참치두부쌈장).
    dish = "".join(SIDE_PART.split(combo["name"])[-1].split())
    named = sorted(
        (
            row
            for row in rows
            if (len(row["name"].replace(" ", "")) >= 2 or row in protein)
            and row["name"][:2] not in _DISH_WORDS
            and row["name"][:2] in dish
            and not re.search(re.escape(row["name"][:2]) + r"[가-힣]{0,4}(소스|드레싱|쌈장)", dish)
        ),
        key=lambda row: (row not in protein, dish.index(row["name"][:2])),
    )
    return (named or protein or [{"ingredient_id": main}])[0]["ingredient_id"]


def _stock_priority(item, cores=None, meat=False):
    """A menu whose core ingredient (``_core_ingredient``) is not confirmed in the
    fridge, or that matches nothing in it, goes after the others (#501 R2: 새우죽
    without 새우 won at 2/3). Then menus whose ingredients are all there and everyday
    home dishes come first: a rare dish with few ingredients must not win on a partial
    match, but one that uses at least three fridge ingredients and half of its own
    (단호박닭꼬치 3/6) is not pushed behind a home dish that uses one. When the fridge
    has meat or fish (``meat``), menus built on it come before the rest, so 계란말이 2/2
    does not top a fridge with 돼지고기."""
    stock, share = item["stock"], _stock_share(item)
    core = (cores or {}).get(item["menu_id"])
    off = {same_food(i) for i in [*stock["missing"], *stock["unknown"]]}
    main_off = share == 0 or (core is not None and same_food(core) in off)
    first = (
        share == 1
        or (share > 0 and not _not_home(item))
        or (share >= Fraction(1, 2) and len(stock["have"]) >= 3)
    )
    lag = meat and ingredient_kinds().get(core) not in _MEAT
    return main_off, lag, not first, -share, len(stock["missing"]), len(stock["unknown"])


def _varied(ordered, cores, limit):
    """At most two of the shown menus share a core ingredient (계란말이·시금치계란말이·
    계란찜 → the third is the next other dish). Only the repeat is skipped, and the menu
    taking its place must be as good on the first stock keys (core in the fridge, a full
    or home-dish match) and family check; otherwise the repeat stays (달걀만)."""
    shown, skipped, count = [], [], Counter()
    for item in ordered:
        if len(shown) == limit:
            break
        core = (cores or {}).get(item["menu_id"])
        key = core and same_food(core)
        if key is not None and count[key] >= 2:
            skipped.append(item)
            continue
        if skipped and (
            _stock_priority(item, cores)[:3] != (False, False, False)
            or item["family_confirmed"] < skipped[0]["family_confirmed"]
        ):
            break
        shown.append(item)
        count[key] += key is not None
    picked = {id(item) for item in shown}
    for item in ordered:  # places left: the skipped repeats, in order
        if len(picked) >= limit:
            break
        picked.add(id(item))
    top = [item for item in ordered if id(item) in picked]
    return top + [item for item in ordered if id(item) not in picked]


def _stock_order(eligible, recent, ingredients, yesterday=frozenset(), cores=None, meat=False):
    """Apply preference slots only within equal family and stock groups (#459).

    Yesterday's dinner (#464) comes after every other menu whatever its stock, and its
    ``stock_tier`` is above all the others'. The graph keeps it last by sorting on
    yesterday first (R2 #475), since its family re-sort would otherwise lift it.

    ``meat`` (#506): when the fridge has meat or fish, the best menu built on it takes
    first place; the other places keep the stock order, so a menu with everything in the
    fridge (계란말이 2/2) still shows beside it (R2 review).
    """
    priorities = sorted({_stock_priority(item, cores) for item in eligible})
    tiers = {priority: i for i, priority in enumerate(priorities)}
    for item in eligible:
        item["stock_tier"] = tiers[_stock_priority(item, cores)] + (
            len(priorities) if item["menu_id"] in yesterday else 0
        )

    def key(item):
        return item["menu_id"] in yesterday, not item["family_confirmed"], item["stock_tier"]

    eligible.sort(key=key)
    selected = []
    for _, group in groupby(eligible, key):
        selected.extend(_slot_order(list(group), recent))
    # Yesterday's dinner stays last (#464): only today's menus are varied.
    today = [item for item in selected if item["menu_id"] not in yesterday]
    if meat and today:
        lead = next(
            (
                item
                for item in today
                if item["family_confirmed"] == today[0]["family_confirmed"]
                and _stock_priority(item, cores, meat)[:2] == (False, False)
            ),
            None,
        )
        if lead is not None and lead is not today[0]:
            today.remove(lead)
            lead["stock_tier"] = today[0]["stock_tier"]  # the graph re-sorts on the tier
            today.insert(0, lead)
    selected = _varied(today, cores, CANDIDATE_LIMIT) + selected[len(today) :]
    for item in selected[:CANDIDATE_LIMIT]:
        item["stock_summary"] = _stock_summary(item["stock"], ingredients)
    return selected


def _stock_gap(item):
    """Ingredients not confirmed in the fridge: missing ones plus unknown ones."""
    return len(item["stock"]["missing"]) + len(item["stock"]["unknown"])


# Same food, different spelling only; wider synonyms would merge different menus (#417).
_SEARCH_SPELLINGS = (("계란", "달걀"), ("쇠고기", "소고기"))
# Seasonings and water/stock sit in most menus, so they would flood an ingredient search.
_SEARCH_SKIP_KINDS = frozenset({"양념·기름", "물·육수"})


def _search_key(text: str) -> str:
    """Menu search ignores spaces and spelling variants of the same food (#417)."""
    key = re.sub(r"\s+", "", text).casefold()
    for variant, canonical in _SEARCH_SPELLINGS:
        key = key.replace(variant, canonical)
    return key


class R3MenuTools:
    def __init__(
        self,
        catalog: Catalog | None = None,
        *,
        list_catalog: Catalog | None = None,
        reviewed_menus: bool | None = None,
    ):
        self.catalog = catalog if catalog is not None else load_catalog()
        # menu_list may read a wider catalog than recommendations: reviewed recipe menus
        # (#261 PM) join the family pre-check list, while rank_menus keeps ``catalog``.
        self.list_catalog = list_catalog
        # Dinner pool switch (ONEEAT_DINNER_REVIEWED_MENUS, default off): see catalog.py.
        self.reviewed_menus = (
            dinner_reviewed_menus_enabled() if reviewed_menus is None else reviewed_menus
        )

    def _offerable(self) -> list[dict[str, Any]]:
        """Family exclusions are checked per recipe by check_combo."""
        return offerable_menus(self.catalog, reviewed=self.reviewed_menus)

    def _conditions(self, conditions, excluded_ingredient_ids):
        parsed = parse(conditions, self.catalog)
        if not isinstance(conditions, dict):
            return parsed
        exclusions = frozenset(excluded_ingredient_ids)
        if exclusions - self.catalog.ingredients.keys():
            raise ValueError("unknown ingredient exclusion")
        saved = conditions.get("product_labels")
        current = conditions.get("current_product_ids", {})
        if not isinstance(current, Mapping):
            parsed = replace(parsed, invalid_fields=(*parsed.invalid_fields, "current_product_ids"))
            current = {}
        # Source facts count only for the product the household uses now. Facts
        # for another product mean the input is out of step (R6 rule, planning_tools
        # 2절): trust neither them nor a saved check, and ask the parent again.
        facts = {}
        mismatched = set()
        for ingredient_id, fact in parsed.facts.items():
            if fact.product_id == current.get(ingredient_id):
                facts[ingredient_id] = fact
            else:
                mismatched.add(ingredient_id)
                facts[ingredient_id] = ProductFacts(
                    product_id=current.get(ingredient_id) or fact.product_id,
                    label_hash=None,
                    known=frozenset(),
                    doubts=("facts_product_mismatch",),
                )

        def label_still_valid(ingredient_id):
            # When source facts exist, the saved confirmation also needs a matching hash.
            label = saved[ingredient_id]
            if ingredient_id in mismatched or label["product_id"] != current.get(ingredient_id):
                return False
            fact = facts.get(ingredient_id)
            return fact is None or (
                fact.label_hash is not None and label.get("label_hash") == fact.label_hash
            )

        labels = {
            ingredient_id: codes
            for ingredient_id, codes in parsed.labels.items()
            if label_still_valid(ingredient_id)
        }
        return replace(
            parsed,
            excluded_ids=parsed.excluded_ids | exclusions,
            labels=labels,
            facts=facts,
        )

    def rank_menus(
        self,
        conditions: dict[str, Any],
        *,
        favorite_menu_ids: Iterable[str] = (),
        recent_menu_ids: Iterable[str] = (),
        excluded_ingredient_ids: Iterable[str] = (),
        tried_menu_ids: Iterable[str] = (),
        food_group_counts: Mapping[str, int] | None = None,
        require_resolved_labels: bool = False,
        shown_menu_ids: Iterable[str] = (),
        score_version: str | None = None,
        stock: Iterable[Mapping[str, Any]] | None = None,
        stock_mode: str = "bonus",
        unavailable_ingredient_ids: Iterable[str] = (),
        yesterday_menu_ids: Iterable[str] = (),
        challenge_success: Iterable[Mapping[str, Any]] | None = None,
    ) -> dict[str, Any]:
        """Return latest reviewed menu candidates before asking for photos.

        Filters first, then the order. Without ``score_version`` the order is the one
        the current demo contract uses (#239: recent count, confirmation, less-served
        food group, new menu) and ``scoring`` is ``None``. With ``score_version`` equal
        to ``SCORE_VERSION`` the #247 weighted score orders the menus (``SCORE_WEIGHTS``);
        the caller keeps that version in the job so a refresh uses the same rule. Any
        other version raises ``ValueError``.

        ``recent_menu_ids`` is ordered most recent dinner first. ``shown_menu_ids``
        are menus already shown in this job (parent refresh); ``exhausted`` is true
        when menus pass the filters but every one of them was already shown.

        ``family_confirmed`` is ``False`` ("확인 필요 후보") only when a candidate has an
        open check; those go after the others among favorites and among new menus.

        ``stock`` (#348·#351, off until the graph passes it) is the fridge as the
        parent confirmed it: rows ``{ingredient_id, present}`` with ``present`` true,
        false or null. The caller drops stale confirmations. When given, each
        candidate gets ``stock`` (``have``/``missing``/``unknown`` ingredient IDs;
        seasoning and optional garnish excluded, the challenge vegetable included)
        and ``stock_ready`` (every counted ingredient confirmed: "필요 재료 확인됨").
        ``stock_mode`` (``STOCK_MODES``):

        - ``bonus`` (default): family confirmation, higher confirmed share, fewer missing
          then fewer unknown ingredients. Apply preference slots within ties only.
          Return a request-local stock_tier and a stock_summary for each candidate.
        - ``ready_only`` (comparison arm): only ``stock_ready`` menus are candidates;
          when none is, ``almost`` lists up to ``CANDIDATE_LIMIT`` menus short by
          1~``ALMOST_GAP`` ingredients, fewest first.

        In both modes the filters, the favorite/new-menu slots and the limit stay.
        With no row confirmed true or false the stock is ignored and the result is
        the one without ``stock``. An ingredient not listed is unknown, never missing.

        ``unavailable_ingredient_ids`` (#448) are ingredients missing only tonight
        (A7: "없어요", "이 재료 없이", or not on hand after the question budget). A menu
        using one is rejected (``ingredient_unavailable``), but unlike
        ``excluded_ingredient_ids`` they are not family exclusions, so they alone never
        make product labels necessary.

        ``yesterday_menu_ids`` (#464, R5 2026-12-18: the day before only) are the menus
        of yesterday's confirmed dinner. Whatever their stock or preference, they only
        fill places the other candidates leave empty; with ``stock`` they get a
        ``stock_tier`` above every other candidate's.

        ``challenge_success`` (#309) is
        ``meal_records.challenge_success_rates`` (all households). When given, each
        candidate gets ``challenge_success`` (``tasted``/``recorded``/``rate``, or
        ``None`` with no shared record). It only orders, never filters: the score adds
        it, and the legacy order puts a higher rate first among menus equal on recent
        dinners, confirmation questions and food group.
        """
        if score_version is not None and score_version != SCORE_VERSION:
            raise ValueError(f"unsupported score_version {score_version!r}")
        if stock_mode not in STOCK_MODES:
            raise ValueError(f"unknown stock_mode {stock_mode!r}")
        scored = score_version is not None
        cond = self._conditions(conditions, excluded_ingredient_ids)
        unavailable = frozenset(unavailable_ingredient_ids)
        if unavailable - self.catalog.ingredients.keys():
            raise ValueError("unknown unavailable ingredient")
        fridge = _confirmed_stock_index(stock)
        recent_list = list(recent_menu_ids)
        yesterday = frozenset(yesterday_menu_ids)
        favorites, recent, tried, shown = (
            set(favorite_menu_ids),
            set(recent_list),
            set(tried_menu_ids),
            set(shown_menu_ids),
        )
        eligible, rejected = [], []
        allowed = () if require_resolved_labels else A8_CONFIRMATIONS
        scoring = {"version": SCORE_VERSION, "inputs": []} if scored else None
        if require_resolved_labels and cond.allergy_status != "known":
            return {"candidates": [], "rejected": [], "exhausted": False, "scoring": scoring}
        passed = 0
        counts = dict(food_group_counts or {})
        success_rows = None if challenge_success is None else list(challenge_success)
        last = self._latest(recent_list[0]) if scored and recent_list else None
        for combo in self._offerable():
            menu_id = combo["combo_id"]
            if menu_id in tried:
                continue
            if lacking := _unavailable_in(combo, cond, unavailable):
                target = {
                    "combination_id": menu_id,
                    "combination_version": combo["version"],
                    "ingredient_ids": lacking,
                }
                issue = _entry("ingredient_unavailable", "stock", target, "오늘 없는 재료")
                rejected.append({"menu_id": menu_id, "issues": [issue], "needs_confirmation": []})
                continue
            issues, confirm = self._eligibility(combo, cond)
            if issues or any(item["code"] not in allowed for item in confirm):
                rejected.append(
                    {"menu_id": menu_id, "issues": issues, "needs_confirmation": confirm}
                )
                continue
            if (combo.get("menu_class") or {}).get("dinner") is False:
                continue  # #339 snack·baby-food hold, after allergy checks so rejections stay
            passed += 1
            if menu_id in shown:
                continue
            item = {
                "candidate_id": menu_id,
                "menu_id": menu_id,
                "version": combo["version"],
                "name": combo["name"],
                "is_new": menu_id not in favorites and menu_id not in recent,
                "main_food_group": MAIN_FOOD_GROUPS.get(combo["main_category"]),
                **self._condition_fields(combo, cond, confirm),
            }
            if fridge is not None:
                item["stock"] = _stock_split(combo, cond, fridge)
                item["stock_ready"] = not _stock_gap(item)
            if success_rows is not None:
                item["challenge_success"] = _challenge_success(
                    success_rows, menu_id, cond.challenge_vegetable
                )
            if scored:
                item["score"] = self._score(
                    combo,
                    cond,
                    confirm,
                    favorites,
                    recent_list,
                    counts,
                    last,
                    item.get("challenge_success"),
                )
            eligible.append(item)
        if scored:
            eligible.sort(
                key=lambda item: (
                    -item["score"].pop("_total"),
                    _not_home(item),
                    item["menu_id"],
                )
            )
            scoring["inputs"] = sorted(
                name
                for name, present in (
                    ("favorite_menu_ids", favorites),
                    ("recent_menu_ids", recent_list),
                    ("food_group_counts", counts),
                    ("school_meal", cond.school_meal.get("status") in LUNCH_CONFIRMED),
                    ("challenge", cond.challenge_vegetable),
                    ("stock", fridge),
                    ("challenge_success", success_rows),
                )
                if present
            )
        else:
            eligible.sort(key=_legacy_order(Counter(recent_list), counts))
        any_eligible = bool(eligible)
        almost = []
        if fridge is not None and stock_mode == "ready_only":
            # Comparison arm: unconfirmed rows keep a menu out of the candidates.
            almost = sorted(
                (item for item in eligible if 0 < _stock_gap(item) <= ALMOST_GAP),
                key=_stock_gap,
            )
            eligible = [item for item in eligible if not _stock_gap(item)]
        if fridge is not None and stock_mode == "bonus":
            cores = {
                item["menu_id"]: _core_ingredient(
                    self._latest(item["menu_id"]),
                    (self._latest(item["menu_id"]).get("menu_class") or {}).get(
                        "main_ingredient_id"
                    ),
                )
                for item in eligible
            }
            kinds = ingredient_kinds()
            meat = any(v and kinds.get(i) in _MEAT for i, v in fridge.items())
            selected = _stock_order(
                eligible, recent, self.catalog.ingredients, yesterday, cores, meat
            )
        else:
            # #392: without stock priority, preserve family order inside each slot.
            eligible.sort(key=lambda item: not item["family_confirmed"])
            # #464: yesterday's dinner only fills places the others leave empty.
            selected = _slot_order(
                [item for item in eligible if item["menu_id"] not in yesterday], recent
            ) + _slot_order([item for item in eligible if item["menu_id"] in yesterday], recent)
        result = {
            "candidates": selected[:CANDIDATE_LIMIT],
            "rejected": rejected,
            "exhausted": passed > 0 and not any_eligible,
            "scoring": scoring,
        }
        if fridge is not None and stock_mode == "ready_only":
            result["almost"] = [] if selected else almost[:CANDIDATE_LIMIT]
        return result

    def _condition_fields(self, combo, cond, confirm):
        """Candidate fields that depend on today's conditions (challenge, servings, rest
        day); shared by ranking and the recheck so A5·A6 ask what A8 will check."""
        targets = {}
        for row in sorted(active_rows(combo, cond), key=lambda row: bool(row.get("optional"))):
            ingredient_id = row["ingredient_id"]
            # pantry: basic seasoning a parent may confirm with one "all here" tap.
            # Non-pantry rows past PHOTO_LIMIT are asked one by one.
            targets[ingredient_id] = {
                "ingredient_id": ingredient_id,
                "name": row["name"],
                "pantry": ingredient_id in PANTRY,
            }
        photo_targets = [row for iid, row in targets.items() if iid not in PANTRY][:PHOTO_LIMIT]
        return {
            "child_tip": _child_tip(combo, cond) if cond.servings["children"] else None,
            # Team cooked this version (verified); False for data-reviewed menus the
            # #375 switch adds, so A4·A7 can mark them "조리 확인 전".
            "cooking_confirmed": _cooking_confirmed(combo),
            # Only risky or unclear items (allergy unknown, unchecked ingredient) need a
            # check; registered allergies are already filtered out, so the rest is 일반 추천.
            "family_confirmed": not confirm,
            "photo_targets": photo_targets,
            "manual_ingredients": [row for row in targets.values() if row not in photo_targets],
            "needs_confirmation": confirm,
        }

    def _eligibility(self, combo, cond):
        """Issues and A8 confirmations for one menu; shared by ranking and the recheck."""
        issues, confirm = check_combo(combo, cond, self.catalog)
        if cond.servings["children"] and child_split_status(combo) == "pending":
            # #309: a spicy seasoning reaches the child's portion and no review says
            # how to split it, so a household with a child does not get it.
            issues = [*issues, CHILD_SPLIT_PENDING]
        return issues, confirm

    def recheck_candidates(
        self,
        conditions: dict[str, Any],
        candidates: Iterable[Mapping[str, Any]],
        *,
        excluded_ingredient_ids: Iterable[str] = (),
        require_resolved_labels: bool = False,
        stock: Iterable[Mapping[str, Any]] | None = None,
    ) -> dict[str, Any]:
        """Recheck saved candidates for "처음 목록으로" without ranking again (#247, #110).

        Takes the candidates a job saved from ``rank_menus`` and keeps, in the same
        order, those that still pass the same filters with today's conditions. A menu
        whose saved version is no longer the latest verified one is dropped
        (``version_changed``); a saved entry without ``menu_id`` or ``version`` is
        dropped as ``invalid_saved_candidate``. Kept candidates keep their saved
        identity and ``is_new``; ``child_tip``, ``photo_targets``,
        ``manual_ingredients`` and ``needs_confirmation`` are rebuilt for today's
        conditions, as ``rank_menus`` would. Stock fields are rebuilt from the latest
        confirmed rows without changing the saved order. Every ``dropped`` entry has ``menu_id``,
        ``reason``, ``issues`` and ``needs_confirmation``. Shown-menu history is not
        touched here.

        Unlike ``rank_menus`` (empty ``rejected``), ``require_resolved_labels`` with an
        allergy status that is not known drops every candidate with
        ``allergy_status_unknown``, so the reason stays visible.
        """
        cond = self._conditions(conditions, excluded_ingredient_ids)
        fridge = _confirmed_stock_index(stock)
        allowed = () if require_resolved_labels else A8_CONFIRMATIONS
        kept, dropped = [], []
        for saved in candidates:
            menu_id, version = saved.get("menu_id"), saved.get("version")
            if menu_id is None or version is None:
                reason, combo = "invalid_saved_candidate", None
            else:
                reason = "version_changed"
                combo = self._current_combo(menu_id, version)
            if combo is None:
                dropped.append(
                    {"menu_id": menu_id, "reason": reason, "issues": [], "needs_confirmation": []}
                )
                continue
            if require_resolved_labels and cond.allergy_status != "known":
                issues, confirm = [], [{"code": "allergy_status_unknown"}]
            else:
                issues, confirm = self._eligibility(combo, cond)
            if issues or any(item["code"] not in allowed for item in confirm):
                dropped.append(
                    {
                        "menu_id": menu_id,
                        "reason": "not_eligible",
                        "issues": issues,
                        "needs_confirmation": confirm,
                    }
                )
                continue
            if (combo.get("menu_class") or {}).get("dinner") is False:
                # #339 hold, same as rank_menus: a check may arrive after the first list.
                dropped.append(
                    {
                        "menu_id": menu_id,
                        "reason": "not_dinner",
                        "issues": [],
                        "needs_confirmation": [],
                    }
                )
                continue
            candidate = {
                **saved,
                **self._condition_fields(combo, cond, confirm),
            }
            # Tier is relative to the previous ranking. It must not reorder a restored list.
            for key in ("stock", "stock_ready", "stock_tier", "stock_summary"):
                candidate.pop(key, None)
            if fridge is not None:
                candidate["stock"] = _stock_split(combo, cond, fridge)
                candidate["stock_ready"] = not _stock_gap(candidate)
                candidate["stock_summary"] = _stock_summary(
                    candidate["stock"], self.catalog.ingredients
                )
            kept.append(candidate)
        return {"candidates": kept, "dropped": dropped}

    def _score(self, combo, cond, confirm, favorites, recent, counts, last, success):
        """Weighted terms for one filtered menu. Missing data scores 0, never a guess."""
        w = SCORE_WEIGHTS
        menu_id, main = combo["combo_id"], combo["main_category"]
        group = MAIN_FOOD_GROUPS.get(main)
        terms = dict.fromkeys(w, Fraction(0))
        if menu_id in favorites:
            terms["favorite"] = Fraction(w["favorite"])
        if menu_id in recent:
            index = recent.index(menu_id)
            terms["recent"] = Fraction(w["recent"][min(index, len(w["recent"]) - 1)])
        if confirm:
            terms["confirmation"] = Fraction(w["confirmation"])
        most = max(counts.values(), default=0)
        if group is not None and most > 0:
            terms["food_group_week"] = w["food_group_week"] * Fraction(
                most - counts.get(group, 0), most
            )
        lunch = cond.school_meal
        if lunch.get("status") in LUNCH_CONFIRMED and any(
            item.get("main_category") == main for item in lunch.get("items") or []
        ):
            terms["lunch_main"] = Fraction(w["lunch_main"])
        if last is not None:
            if group == "단백질" and last["main_category"] == main:
                terms["protein_repeat"] = Fraction(w["protein_repeat"])
            family = COOKING_FAMILIES.get(combo["cooking_type"], combo["cooking_type"])
            if COOKING_FAMILIES.get(last["cooking_type"], last["cooking_type"]) == family:
                terms["cooking_repeat"] = Fraction(w["cooking_repeat"])
        if group == "채소" or any(
            row["ingredient_id"] not in PANTRY
            # an optional garnish is not served; a chosen challenge row is
            and (row["role"] == "challenge" or not row.get("optional"))
            and self.catalog.food_group(row["ingredient_id"]) == "채소"
            for row in active_rows(combo, cond)
        ):
            terms["vegetable"] = Fraction(w["vegetable"])
        if success:
            terms["challenge_success"] = w["challenge_success"] * Fraction(str(success["rate"]))
        total = sum(terms.values())
        # Fractions keep ties exact; the job state stores plain floats.
        return {
            "_total": total,
            "total": round(float(total), 3),
            "terms": {name: round(float(value), 3) for name, value in terms.items()},
        }

    def _latest(self, menu_id):
        version = self.catalog.latest_version(menu_id)
        return None if version is None else self.catalog.get(menu_id, version)

    def _current_combo(self, menu_id, version):
        """Resolve the latest offerable version before checking current family rules."""
        combo = self.catalog.get(menu_id, version) if type(version) is int else None
        if (
            combo
            and is_offerable(combo, reviewed=self.reviewed_menus)
            and self.catalog.latest_version(menu_id) == version
        ):
            return combo
        return None

    def pending_presence(self, menu_id, version, conditions, presence):
        """Return only unresolved requirements when A6 or A7 changes the selected menu.

        ``None`` means the menu is no longer the latest verified version (the
        catalog changed during the job); the caller asks for new candidates.
        """
        combo = self._current_combo(menu_id, version)
        if combo is None:
            return None
        checked = _presence_index(presence)
        cond = self._conditions(conditions, ())
        pending = {}
        for row in active_rows(combo, cond):
            ingredient_id = row["ingredient_id"]
            present, reason = checked.get(ingredient_id, (None, None))
            if present is None:
                pending[ingredient_id] = {
                    "ingredient_id": ingredient_id,
                    "name": row["name"],
                    "presence_reason": reason,
                }
        return list(pending.values())

    def recheck_plan(
        self,
        menu_id: str,
        version: int,
        conditions: dict[str, Any],
        presence: Iterable[Mapping[str, Any]],
        *,
        excluded_ingredient_ids: Iterable[str] = (),
        recheck_count: int = 0,
    ) -> dict[str, Any]:
        """Rebuild the reviewed plan. Presence cannot establish quantity."""
        if type(recheck_count) is not int or recheck_count not in (0, 1):
            raise ValueError("one confirmation recheck is allowed")
        result: dict[str, Any] = {
            "ok": False,
            "issues": [],
            "needs_confirmation": [],
            "ingredients": [],
            "basis_servings": None,
            "menu_id": menu_id,
            "version": version,
            "recheck_count": recheck_count,
            # Graph B inputs (#87): what this reviewed menu serves, never guessed.
            "name": None,
            "challenge_vegetable": None,
            "challenge_guide": None,
            "food_groups": [],
        }
        combo = self._current_combo(menu_id, version)
        if combo is None:
            result["issues"].append(
                _entry("menu_unavailable", "integrity", {}, "최신 검수 메뉴 필요")
            )
            return result

        cond = self._conditions(conditions, excluded_ingredient_ids)
        result.update(_served(combo, cond))
        result["child_tip"] = _child_tip(combo, cond) if cond.servings["children"] else None
        amounts = merge_amounts(
            active_rows(combo, cond), cond.servings, combo.get("recipe_servings"), combo=combo
        )
        presence_by_id = _presence_index(presence)
        missing = {
            row["ingredient_id"]
            for row in amounts
            if presence_by_id.get(row["ingredient_id"], (None, None))[0] is None
        }
        result["basis_servings"] = {
            "adult": cond.servings["adults"],
            "child": cond.servings["children"],
        }
        if missing:
            result["issues"].append(
                _entry(
                    "presence_not_ready",
                    "inventory",
                    {"ingredient_ids": sorted(missing)},
                    "보유 여부 확인 필요",
                )
            )
            return result
        issues, confirm = check_combo(combo, cond, self.catalog)
        if cond.servings["children"] and child_split_status(combo) == "pending":
            # Same hold as rank_menus: children may be added after the menu was picked.
            issues = [*issues, CHILD_SPLIT_PENDING]
        for row in amounts:
            ingredient_id = row["ingredient_id"]
            present, reason = presence_by_id[ingredient_id]
            result["ingredients"].append(
                {
                    "ingredient_id": ingredient_id,
                    "name": row["name"],
                    "unit": row["unit"],
                    "need_min": row["min"],
                    "need_max": row["max"],
                    "presence": present,
                    "presence_reason": reason,
                    "to_buy": present is False,
                    **({"estimated": True} if row.get("estimated") else {}),
                }
            )
        pending = []
        unknown_members = (
            conditions.get("unknown_allergy_members", {}) if isinstance(conditions, Mapping) else {}
        )
        if not isinstance(unknown_members, Mapping):
            unknown_members = {}
        current = (
            conditions.get("current_product_ids", {}) if isinstance(conditions, Mapping) else {}
        )
        if not isinstance(current, Mapping):
            current = {}
        label_allowed = (
            LABEL_RESOLUTIONS if cond.allergy_status == "known" else UNKNOWN_ALLERGY_RESOLUTIONS
        )
        for item in confirm:
            code, target = item["code"], item["target"]
            if code == "label_unconfirmed":
                # Only the current product: facts for another product must not open a label check.
                product_id = current.get(target["ingredient_id"])
                if not isinstance(product_id, str) or not product_id:
                    product_id = None
                # A product still to buy has no package to read (#429, R5 2026-12-16).
                to_buy = presence_by_id.get(target["ingredient_id"], (None, None))[0] is False
                row = {
                    "type": "label_unchecked",
                    "ingredient_id": target["ingredient_id"],
                    # The product whose label the parent checks (#186); None = not chosen yet.
                    "product_id": product_id,
                    "allowed": [
                        a
                        for a in label_allowed
                        if (product_id and not to_buy) or a != "label_checked_ok"
                    ],
                }
                if to_buy:
                    row["to_buy"] = True
                if "facts_doubts" in target:
                    # Why the source data alone is not enough (shown to the parent).
                    row["facts_doubts"] = target["facts_doubts"]
                if "check_allergens" in target:
                    # Allergens some products contain: what to look for on the label.
                    row["check_allergens"] = target["check_allergens"]
                pending.append(row)
            elif code == "allergy_unknown":
                for allergen in target["allergens"]:
                    matching_members = unknown_members.get(allergen)
                    if not isinstance(matching_members, list) or not matching_members:
                        matching_members = [None]
                    for alias in matching_members:
                        row = {
                            "type": code,
                            "ingredient_id": target["ingredient_id"],
                            "allergen": allergen,
                            "allowed": UNKNOWN_ALLERGY_RESOLUTIONS.copy(),
                        }
                        if isinstance(alias, str) and alias.strip():
                            row["member_alias"] = alias
                        pending.append(row)
            else:
                issues.append(item)
        unique = {
            (row["type"], row["ingredient_id"], row.get("allergen"), row.get("member_alias")): row
            for row in pending
        }
        result.update(
            ok=not issues and not unique, issues=issues, needs_confirmation=list(unique.values())
        )
        return result

    def apply_ingredient_resolutions(
        self,
        conditions: dict[str, Any],
        recheck: dict[str, Any],
        resolutions: Iterable[Mapping[str, Any]],
        *,
        current_product_ids: Mapping[str, str],
        label_proofs: Mapping[str, Mapping[str, Any]] | None = None,
    ) -> dict[str, Any]:
        """Apply one response to server-held pending items. The caller reruns A8."""
        if recheck["recheck_count"] != 0 or not recheck["needs_confirmation"]:
            raise ValueError("no ingredient confirmation round is available")
        pending: dict[str, set[str]] = {}
        for item in recheck["needs_confirmation"]:
            pending.setdefault(item["ingredient_id"], set()).add(item["type"])
        to_buy = {
            row["ingredient_id"] for row in recheck.get("ingredients") or [] if row.get("to_buy")
        }
        labels = dict(conditions.get("product_labels") or {})
        products = dict(current_product_ids)
        parsed = parse(conditions, self.catalog)
        seen, excluded, unresolved = set(), set(), set()
        for choice in resolutions:
            # Resume payload from the parent: a missing key is a ValueError, not a crash.
            ingredient_id = choice.get("ingredient_id")
            if ingredient_id not in pending or ingredient_id in seen:
                raise ValueError("ingredient is not pending or was submitted twice")
            seen.add(ingredient_id)
            resolution = choice.get("resolution")
            if resolution == "exclude":
                excluded.add(ingredient_id)
            elif resolution == "unresolved":
                unresolved.add(ingredient_id)
            elif resolution == "label_checked_ok":
                product_id = current_product_ids.get(ingredient_id)
                proof_id = choice.get("proof_id")
                proof = (label_proofs or {}).get(proof_id, {}) if isinstance(proof_id, str) else {}
                codes = proof.get("allergens")
                if (
                    parsed.allergy_status != "known"
                    or ingredient_id in to_buy
                    or "label_unchecked" not in pending[ingredient_id]
                    or "allergy_unknown" in pending[ingredient_id]
                    or choice.get("basis") != "product_label"
                    or not proof_id
                    or not product_id
                    or choice.get("product_id") != product_id
                    or proof.get("product_id") != product_id
                    or proof.get("ingredient_id") != ingredient_id
                    or proof.get("status") != "confirmed"
                    or not isinstance(codes, list)
                    or any(not isinstance(code, str) for code in codes)
                ):
                    raise ValueError("verified proof for the current product label is required")
                seen_hash = choice.get("label_hash")
                fact = parsed.facts.get(ingredient_id)
                if fact is not None and fact.product_id == product_id:
                    if fact.label_hash is None:
                        raise ValueError("current product facts lack a label hash")
                    if not isinstance(seen_hash, str) or not seen_hash.strip():
                        raise ValueError("the label hash the parent saw is required")
                if seen_hash is not None and seen_hash != proof.get("label_hash"):
                    # The parent checked a label that is no longer the one on record
                    # (source changed between screen and answer). R6 decides how to
                    # ask again; R3 never records it as a check of the new label.
                    raise ValueError("label changed after the parent checked it")
                labels[ingredient_id] = {
                    "status": "confirmed",
                    "product_id": product_id,
                    "allergens": sorted(allergens.normalize_all(codes)),
                    "proof_id": proof_id,
                }
                if isinstance(proof.get("label_hash"), str):
                    labels[ingredient_id]["label_hash"] = proof["label_hash"]
            else:
                raise ValueError("unsupported ingredient resolution")
        return {
            "conditions": {**conditions, "product_labels": labels, "current_product_ids": products},
            "excluded_ingredient_ids": sorted(excluded),
            "unresolved_ingredient_ids": sorted(unresolved | (pending.keys() - seen)),
            "recheck_count": 1,
        }

    def suggest_alternatives(
        self,
        menu_id,
        version,
        conditions,
        presence,
        *,
        excluded_ingredient_ids=(),
        without_ingredient_ids: Iterable[str] = (),
        recent_menu_ids=(),
        tried_menu_ids=(),
        confirmation_budget_exhausted: bool = False,
    ):
        """Return verified replacements and the original recipe's purchase option.

        If the original menu is no longer the latest verified version, replacements
        are still offered, but buying for the old recipe is not
        (``menu_unavailable: True``).
        """
        combo = self._current_combo(menu_id, version)
        presence = list(presence)
        checked = _presence_index(presence)
        excluded = frozenset(excluded_ingredient_ids)
        without = frozenset(without_ingredient_ids)
        cond = self._conditions(conditions, excluded)
        selected_ids = (
            {row["ingredient_id"] for row in active_rows(combo, cond)} if combo else set()
        )
        on_hand = {
            ingredient_id for ingredient_id, (present, _) in checked.items() if present is True
        }
        absent = {
            ingredient_id for ingredient_id, (present, _) in checked.items() if present is False
        }
        missing = selected_ids & absent
        # Tonight only (#448): kept apart from family exclusions so they alone do not
        # require product labels on every replacement.
        unavailable = absent | without
        if confirmation_budget_exhausted:
            unavailable |= self.catalog.ingredients.keys() - on_hand
        replacements = self.rank_menus(
            conditions,
            excluded_ingredient_ids=excluded,
            unavailable_ingredient_ids=unavailable - excluded,
            recent_menu_ids=recent_menu_ids,
            tried_menu_ids=(*tried_menu_ids, menu_id),
            require_resolved_labels=True,
        )["candidates"]
        issues, confirm = check_combo(combo, cond, self.catalog) if combo else ([], [])
        can_shop = (
            combo is not None
            and bool(missing)
            and selected_ids <= on_hand | absent
            and selected_ids.isdisjoint(without)
            and not issues
            and cond.allergy_status == "known"
            and {item["code"] for item in confirm} <= {"label_unconfirmed"}
        )
        for candidate in replacements:
            candidate["pending_presence"] = self.pending_presence(
                candidate["menu_id"],
                candidate["version"],
                conditions,
                presence,
            )
        return {
            "candidates": replacements,
            "shopping_ingredients": [
                {
                    "ingredient_id": row["ingredient_id"],
                    "unit": row["unit"],
                    "need_min": row["min"],
                    "need_max": row["max"],
                }
                for row in merge_amounts(
                    active_rows(combo, cond),
                    cond.servings,
                    combo.get("recipe_servings"),
                    combo=combo,
                )
                if row["ingredient_id"] in missing
            ]
            if can_shop
            else [],
            "menu_unavailable": combo is None,
            "basis_servings": {
                "adult": cond.servings["adults"],
                "child": cond.servings["children"],
            },
            "held_reason": "no_safe_menu" if not replacements and not can_shop else None,
        }

    def check_substitute_product(self, conditions, product, *, seen_label_hash=None):
        """A4a: whether one packaged substitute is safe to offer, from its source facts.

        Same rules as ingredients (numbers and flags as a union, a registered hit
        cannot be confirmed away). Anything that needs the parent (unknown allergy
        status, doubtful facts, may-contain, ingredient exclusions the facts cannot
        show, a label that changed since ``seen_label_hash``) goes to
        ``needs_confirmation``; A4a offers only ``ok`` products. Food groups come
        from the reviewed source only, never guessed from the name (#112).
        """
        cond = parse(conditions, self.catalog)
        result: dict[str, Any] = {
            "ok": False,
            "issues": [],
            "needs_confirmation": [],
            "name": None,
            "food_groups": [],
            "challenge_vegetable": None,
        }
        issues, confirm = result["issues"], result["needs_confirmation"]
        valid = isinstance(product, Mapping)
        product_id = product.get("product_id") if valid else None
        name = product.get("name") if valid else None
        facts = _product_facts(product.get("product_facts")) if valid else None
        target = {"product_id": product_id if isinstance(product_id, str) else None}
        if (
            facts is None
            or facts.product_id != product_id
            or not isinstance(name, str)
            or not name.strip()
        ):
            issues.append(_entry("product_invalid", "integrity", target, "상품 자료 형식 오류"))
            return result

        # Conditions that cannot be read: never "no allergies".
        if cond.invalid_fields:
            fields = {**target, "fields": list(cond.invalid_fields)}
            issues.append(
                _entry("conditions_invalid", "conditions", fields, "형식이 잘못된 가족 조건")
            )
        if cond.allergy_status == "missing":
            issues.append(
                _entry("allergy_status_missing", "allergy", target, "알레르기 상태 미등록")
            )
        for value in cond.unresolved_allergies:
            issues.append(
                _entry(
                    "allergy_unresolved",
                    "allergy",
                    {**target, "value": value},
                    "해석 불가 알레르기",
                )
            )
        for value in cond.unresolved_exclusions:
            issues.append(
                _entry(
                    "exclusion_unresolved", "allergy", {**target, "value": value}, "해석 불가 제외"
                )
            )

        found = allergens.hits(facts.known, cond.avoid)
        if found:
            hit = {**target, "allergens": sorted(found)}
            issues.append(_entry("allergen_hit", "allergy", hit, f"{name}: 가족 알레르기 재료"))
        if cond.allergy_status == "unknown":
            unknown = {**target, "allergens": sorted(facts.known)}
            confirm.append(
                _entry("allergy_unknown", "allergy", unknown, "알레르기 '모름' 가족 확인 필요")
            )
        doubts = list(facts.doubts)
        if product["product_facts"].get("allergy_numbers") == []:
            # Facts alone approve a substitute: an empty list may be a failed parse, not "none".
            doubts.append("allergy_numbers_empty")
        if doubts:
            doubt = {**target, "facts_doubts": doubts}
            confirm.append(_entry("label_unconfirmed", "label", doubt, f"{name}: 성분표 확인 필요"))
        contact = allergens.hits(facts.cross_contact, cond.avoid)
        if contact:
            may = {**target, "allergens": sorted(contact)}
            confirm.append(_entry("cross_contact", "allergy", may, f"{name}: 혼입 우려 확인 필요"))
        if cond.excluded_ids:
            # Facts list allergens, not ingredients: an excluded ingredient cannot be ruled out.
            excluded = {**target, "ingredient_ids": sorted(cond.excluded_ids)}
            confirm.append(
                _entry("exclusion_unverified", "allergy", excluded, "제외 재료 확인 불가")
            )
        if seen_label_hash is not None and seen_label_hash != facts.label_hash:
            confirm.append(
                _entry("label_changed", "label", target, f"{name}: 부모 확인 뒤 성분표 변경")
            )

        groups = product.get("food_groups")
        if (
            isinstance(groups, list)
            and groups
            and all(group in FOOD_GROUP_ORDER for group in groups)
        ):
            result["food_groups"] = [group for group in FOOD_GROUP_ORDER if group in groups]
        result.update(name=name.strip(), ok=not issues and not confirm)
        return result

    def next_month_menu_plan(self, conditions, summary, *, recent_menu_ids=()):
        """Next-month menus plus the reason when none are offered (#89, graph D2).

        ``status`` is ``ok`` when menus are offered; otherwise, checked in order:
        ``allergy_unconfirmed`` (allergy status not ``known``), ``no_reviewed_menu``
        (no latest ``verified`` menu), ``needs_confirmation`` (some menus wait only
        for a parent's label or allergy check), ``excluded`` (every reviewed menu
        fails a known allergy or condition). ``held`` counts menus left out by kind.
        """
        # A single day-specific school lunch must not filter the whole next month.
        conditions = {**conditions, "school_meal": None}
        reviewed = len(self._offerable())
        plan = {
            "menus": [],
            "status": "allergy_unconfirmed",
            "reviewed_menus": reviewed,
            "held": {"needs_confirmation": 0, "excluded": 0},
        }
        if self._conditions(conditions, ()).allergy_status != "known":
            return plan
        counts = Counter(summary["school_lunch"]["food_groups"])
        counts.update(summary["dinner"]["food_groups"])
        ranked = self.rank_menus(
            conditions,
            recent_menu_ids=recent_menu_ids,
            food_group_counts=counts,
            require_resolved_labels=True,
        )
        for item in ranked["rejected"]:
            kind = "excluded" if item["issues"] else "needs_confirmation"
            plan["held"][kind] += 1
        plan["menus"] = [
            {key: item[key] for key in ("menu_id", "version", "name", "main_food_group")}
            for item in ranked["candidates"]
        ]
        if plan["menus"]:
            plan["status"] = "ok"
        elif not reviewed:
            plan["status"] = "no_reviewed_menu"
        elif plan["held"]["needs_confirmation"]:
            plan["status"] = "needs_confirmation"
        else:
            plan["status"] = "excluded"
        return plan

    def menu_list(
        self,
        conditions,
        *,
        query=None,
        food_group=None,
        offset=0,
        limit=20,
        favorite_menu_ids=(),
        favorite_only=False,
        sort_by="favorites_first",
        child_split=None,
        role=None,
        category=None,
        cuisine=None,
        course=None,
        cooking_methods=(),
        main_ingredients=(),
        keep=None,
    ):
        """Menus a parent may browse before the family confirmation (사전 확인·후보군) and
        for favorite chips and search (기획서 30·32쪽). R3 draft until the R2·R3·R6
        contract: listing is neither a confirmation nor an approval.

        Lists the latest version of every catalog menu that is not retired, has a complete
        team data review (``data_review``, human or AI) and passes
        this household's conditions with the same acceptance as
        ``rank_menus`` (only A8 confirmations may remain, given in ``needs_confirmation``).
        Today's school lunch and challenge do not filter it. ``child_split`` (#309)
        keeps only menus with that status: together | split | pending (a fact, not a
        heat level; see ``child_split.py``). ``role`` and ``cuisine`` (#316) keep only
        menus with that fact (``menu_class.py``); unclassified menus never match.
        ``course`` (main | side) picks the 메인/사이드 tab. ``cooking_methods`` and
        ``main_ingredients`` keep menus matching any listed value (OR inside a group,
        AND across groups); ``keep=True`` keeps only 밑반찬.
        Order: favorites, then name
        (temporary until #240 decides the order).

        Team data review is required (#254 option 1, replacing the 2026-12-03 decision):
        recipes are reviewed before the Tool, which then judges only per family.

        ``status``: ok | not_found (search matched no menu) | no_menu (catalog has no
        reviewed listable menu: "준비 중") | excluded (every matching menu fails the
        conditions) | allergy_status_missing | allergy_unresolved | conditions_invalid.
        """
        if self.list_catalog is not None and self.list_catalog is not self.catalog:
            return R3MenuTools(self.list_catalog).menu_list(
                conditions,
                query=query,
                food_group=food_group,
                offset=offset,
                limit=limit,
                favorite_menu_ids=favorite_menu_ids,
                favorite_only=favorite_only,
                sort_by=sort_by,
                child_split=child_split,
                role=role,
                category=category,
                cuisine=cuisine,
                course=course,
                cooking_methods=cooking_methods,
                main_ingredients=main_ingredients,
                keep=keep,
            )
        if (
            type(offset) is not int  # bool is an int subclass: reject True/False
            or type(limit) is not int
            or offset < 0
            or not 1 <= limit <= 50
        ):
            raise ValueError("offset must be >= 0 and limit 1..50")
        if food_group is not None and food_group not in FOOD_GROUP_ORDER:
            raise ValueError("unknown food group")
        if sort_by not in ("favorites_first", "name"):
            raise ValueError("unknown menu list sort")
        if child_split is not None and child_split not in CHILD_SPLIT_STATUSES:
            raise ValueError("unknown child split status")
        if category is not None and category not in ("one_dish", "main", "soup", "side"):
            raise ValueError("unknown search category")
        if role is not None and role not in ROLES:
            raise ValueError("unknown menu role")
        if cuisine is not None and cuisine not in CUISINES:
            raise ValueError("unknown cuisine")
        if course is not None and course not in COURSES:
            raise ValueError("unknown course")
        cooking_methods, main_ingredients = set(cooking_methods), set(main_ingredients)
        if not cooking_methods <= set(COOK_METHODS):
            raise ValueError("unknown cooking method")
        if not main_ingredients <= set(MAIN_INGREDIENTS):
            raise ValueError("unknown main ingredient")
        if keep not in (None, True, False):
            raise ValueError("keep must be true or false")
        result = {"status": None, "total": 0, "items": [], "next_offset": None}
        cond = self._conditions({**conditions, "school_meal": None, "challenge": None}, ())
        if cond.invalid_fields:
            return {**result, "status": "conditions_invalid"}
        if cond.unresolved_allergies or cond.unresolved_exclusions:
            return {**result, "status": "allergy_unresolved"}
        if cond.allergy_status == "missing":
            return {**result, "status": "allergy_status_missing"}
        # published() judges the latest version only, so a retired one hides older ones.
        menus = [
            c
            for c in self.catalog.published(("candidate", "testing", "verified"))
            if is_data_reviewed(c)
        ]
        if not menus:
            return {**result, "status": "no_menu"}
        text = _search_key(query) if isinstance(query, str) else ""
        if text:
            menus = [
                c
                for c in menus
                if text in _search_key(c["name"])
                or any(
                    text in _search_key(i["name"])
                    for i in c["ingredients"]
                    if ingredient_kinds().get(i["ingredient_id"]) not in _SEARCH_SKIP_KINDS
                )
            ]
        if food_group is not None:
            menus = [c for c in menus if MAIN_FOOD_GROUPS.get(c["main_category"]) == food_group]
        if child_split is not None:
            menus = [c for c in menus if child_split_status(c) == child_split]
        if category is not None:
            # #456: browse across courses without changing the role used to plan a meal.
            roles = ("side", "kimchi") if category == "side" else (category,)
            menus = [c for c in menus if (c.get("menu_class") or {}).get("role") in roles]
        for key, value in (
            ("role", role),
            ("cuisine", cuisine),
            ("course", course),
            ("keep", keep),
        ):
            if value is not None:
                menus = [c for c in menus if (c.get("menu_class") or {}).get(key) == value]
        for key, values in (
            ("cooking_method", cooking_methods),
            ("main_ingredient", main_ingredients),
        ):
            if values:
                menus = [c for c in menus if (c.get("menu_class") or {}).get(key) in values]
        if not menus:
            return {**result, "status": "not_found"}
        favorites = set(favorite_menu_ids)
        items = []
        for combo in menus:
            listed = self._listable_menu(combo, cond)
            if listed is not None:
                item, _ = listed
                items.append({**item, "favorite": item["menu_id"] in favorites})
        if not items:
            return {**result, "status": "excluded"}
        if favorite_only:
            items = [item for item in items if item["favorite"]]
            if not items:
                return {**result, "status": "not_found"}
        # #422 R2 review: menus named after the search come before ingredient-only matches.
        items.sort(
            key=lambda item: (
                bool(text) and text not in _search_key(item["name"]),
                sort_by == "favorites_first" and not item["favorite"],
                item["name"],
                item["menu_id"],
            )
        )
        end = offset + limit
        return {
            "status": "ok",
            "total": len(items),
            "items": items[offset:end],
            "next_offset": end if end < len(items) else None,
        }

    def recommend_sides(
        self,
        conditions,
        main_menu_id,
        *,
        basket_menu_ids=(),
        rejected_menu_ids=(),
        favorite_menu_ids=(),
    ):
        """Sides that go with a main just put in the basket (menu-basket S5), at most 3.

        One side per meal place the basket still lacks, in this order: 국 (``role: soup``),
        채소 부찬 (``role: side`` whose main ingredient is 채소), 김치 (``role: kimchi``).
        Basis: 어린이급식관리지원센터 meals are 밥·국·주찬·부찬·김치, with the 주찬 a protein
        dish and the 부찬 a vegetable dish (#316). A place already in the basket (the main
        included, so a soup main means no soup side) is skipped, so 국 is at most one.

        Candidates pass the same filters as ``menu_list`` plus today's confirmed school
        lunch, the A8/A9 ``meal_overlap`` rule (#344 review: a side the recheck would
        reject is never offered; a place with only overlapping sides stays empty). They
        are side-course menus not in the basket, not rejected by the parent's review, and
        not ``child_split: pending`` when the household has a child.

        Inside a place, the side that goes with this main comes first, by these keys in
        order (each a ``match`` code on the side):

        1. ``challenge_vegetable``: has today's challenge vegetable (기획서 핵심 3), only
           when the main does not have it already.
        2. ``other_main_ingredient``: main ingredient differs from the main's (학교급식법
           시행규칙: use various kinds of food).
        3. ``other_cooking_method``: cooking method differs from the main's (교육부 2025
           학교급식 기본계획: use various cooking methods).

        Then favorites, then name. Each side has ``place`` (soup | vegetable | kimchi) and
        ``match`` for the reason line. ``options`` keeps, per place, the first
        ``SIDE_OPTION_LIMIT`` sides in the same order, so the planning Agent may pick
        another one that suits the main and reword the reason (#328); ``sides`` is the
        fallback when it does not.

        ``status``: ok | no_side | main_not_found | allergy_status_missing |
        allergy_unresolved | conditions_invalid.
        """
        if self.list_catalog is not None and self.list_catalog is not self.catalog:
            return R3MenuTools(self.list_catalog).recommend_sides(
                conditions,
                main_menu_id,
                basket_menu_ids=basket_menu_ids,
                rejected_menu_ids=rejected_menu_ids,
                favorite_menu_ids=favorite_menu_ids,
            )
        result = {"status": None, "main_menu_id": main_menu_id, "sides": [], "options": {}}
        # The challenge is a ranking key here, not a filter (sides need not carry it).
        # Only a confirmed lunch filters: an unmapped one is no reason to drop every side.
        lunch = conditions.get("school_meal") or {}
        lunch = lunch if lunch.get("status") in LUNCH_CONFIRMED else None
        cond = self._conditions({**conditions, "school_meal": lunch, "challenge": None}, ())
        if cond.invalid_fields:
            return {**result, "status": "conditions_invalid"}
        if cond.unresolved_allergies or cond.unresolved_exclusions:
            return {**result, "status": "allergy_unresolved"}
        if cond.allergy_status == "missing":
            return {**result, "status": "allergy_status_missing"}
        menus = {
            c["combo_id"]: c
            # Duplicates stay readable here: the chosen main may be a hidden one.
            for c in self.catalog.published(
                ("candidate", "testing", "verified"), include_duplicates=True
            )
            if is_data_reviewed(c) and c.get("menu_class")
        }
        main = menus.get(main_menu_id)
        if (
            main is None
            or main["menu_class"]["course"] != "main"
            or main["menu_class"].get("dinner") is False
        ):
            return {**result, "status": "main_not_found"}
        basket = {main_menu_id, *basket_menu_ids}
        filled = {_side_place(menus[m]) for m in basket if m in menus}
        skip = basket | set(rejected_menu_ids) | HIDDEN
        favorites = set(favorite_menu_ids)
        vegetable = ((conditions.get("challenge") or {}).get("vegetable") or "").strip()
        facts = main["menu_class"]
        # The child meets the challenge vegetable once per dinner: if the main has it,
        # sides need not.
        if vegetable and any(vegetable in row["name"] for row in main["ingredients"]):
            vegetable = ""

        def match(combo):
            side = combo["menu_class"]
            checks = (
                (
                    "challenge_vegetable",
                    bool(vegetable)
                    and any(vegetable in row["name"] for row in combo["ingredients"]),
                ),
                ("other_main_ingredient", side["main_ingredient"] != facts["main_ingredient"]),
                ("other_cooking_method", side["cooking_method"] != facts["cooking_method"]),
            )
            return [code for code, ok in checks if ok]

        by_place = {place: [] for place in SIDE_PLACES}
        for combo in menus.values():
            place = _side_place(combo)
            if (
                place not in by_place
                or place in filled
                or combo["menu_class"]["course"] != "side"
                or combo["menu_class"].get("dinner") is False
                or combo["combo_id"] in skip
                or (cond.servings["children"] and child_split_status(combo) == "pending")
            ):
                continue
            listed = self._listable_menu(combo, cond)
            if listed is not None:
                item = listed[0]
                by_place[place].append(
                    {**item, "favorite": item["menu_id"] in favorites, "match": match(combo)}
                )
        sides = []
        for place in SIDE_PLACES:
            items = sorted(
                by_place[place],
                key=lambda item: (
                    *(code not in item["match"] for code in SIDE_MATCHES),
                    not item["favorite"],
                    item["name"],
                    item["menu_id"],
                ),
            )
            # Two recipes with one name (가지볶음 F0xxx·F0yyy) read as one dish to a parent.
            items = [
                i for n, i in enumerate(items) if i["name"] not in {j["name"] for j in items[:n]}
            ]
            if items:
                sides.append({**items[0], "place": place})
                result["options"][place] = items[:SIDE_OPTION_LIMIT]
        return {**result, "status": "ok" if sides else "no_side", "sides": sides}

    def _listable_menu(self, combo, cond):
        issues, confirm = check_combo(combo, cond, self.catalog)
        if issues or any(item["code"] not in A8_CONFIRMATIONS for item in confirm):
            return None
        return (
            {
                "menu_id": combo["combo_id"],
                "version": combo["version"],
                "name": combo["name"],
                "main_food_group": MAIN_FOOD_GROUPS.get(combo["main_category"]),
                "cooking_confirmed": _cooking_confirmed(combo),
                "time_measured": (combo.get("time") or {}).get("measured") is True,
                "child_split": child_split_status(combo),
                # #316 facts; None until the menu is classified.
                **{
                    key: (combo.get("menu_class") or {}).get(key)
                    for key in (
                        "course",
                        "role",
                        "cooking_method",
                        "main_ingredient",
                        "keep",
                        "cuisine",
                    )
                },
                "needs_confirmation": sorted({item["code"] for item in confirm}),
            },
            confirm,
        )

    def reviewed_menu_detail(self, conditions, menu_id):
        """Return ingredients for a parent-facing listing eligible under current conditions."""
        if self.list_catalog is not None and self.list_catalog is not self.catalog:
            return R3MenuTools(self.list_catalog).reviewed_menu_detail(conditions, menu_id)
        combo = self._latest(menu_id)
        if (
            combo is None
            or combo["status"] not in ("candidate", "testing", "verified")
            or not is_data_reviewed(combo)
        ):
            return None
        cond = self._conditions({**conditions, "school_meal": None, "challenge": None}, ())
        listed = self._listable_menu(combo, cond)
        if listed is None:
            return None
        item, confirm = listed
        label_checks = {
            issue["target"]["ingredient_id"]: issue["target"].get("check_allergens", [])
            for issue in confirm
            if issue["code"] == "label_unconfirmed"
        }
        label_ids = set(label_checks)
        rows = active_rows(combo, cond)
        codes_by_ingredient = {}
        for row in rows:
            codes_by_ingredient.setdefault(row["ingredient_id"], set()).update(
                row_codes(self.catalog, cond, row)
            )
        forms = vegetable_forms(combo)
        ingredients = []
        for row in merge_amounts(rows, cond.servings, combo.get("recipe_servings"), combo=combo):
            ingredient_id = row["ingredient_id"]
            codes = codes_by_ingredient[ingredient_id]
            ingredients.append(
                {
                    "ingredient_id": ingredient_id,
                    "name": row["name"],
                    "unit": row["unit"],
                    "amount": None
                    if row["min"] is None
                    else {"min": row["min"], "max": row["max"]},
                    "amount_basis": row.get("amount_basis"),
                    # Kitchen wording for grams (약 2작은술 반 (12g)); display only.
                    "display_amount": row.get("reading")
                    or household_reading(row["name"], row["unit"], row["min"], row["max"]),
                    "pantry": ingredient_id in PANTRY,
                    "allergen_ingredients": (
                        None
                        if ingredient_id in label_ids
                        else sorted(allergens.ALLERGENS[code] for code in codes)
                    ),
                    "check_allergens": label_checks.get(ingredient_id, []),
                    # #316: how a vegetable goes in (form, position, step), or stock only.
                    "vegetable_form": forms.get(ingredient_id),
                }
            )
        split = combo.get("split")
        finishes = combo.get("finishes") or {}
        guide = combo.get("guide")
        if combo.get("child_guide") and cond.servings["children"]:
            # The age-band steps go after the child's own steps, in the text the app
            # shows (the beginner guide when there is one), numbered after every step.
            texts = guide["steps"] if guide else {"child": finishes.get("child") or []}
            served = [*(combo.get("common_steps") or []), *(finishes.get("adult") or [])]
            last = max((x["no"] for x in [*served, *texts["child"]]), default=0)
            child = [
                *texts["child"],
                *child_guides.child_steps(combo["child_guide"], cond.child_ages, last + 1),
            ]
            if guide:
                guide = {**guide, "steps": {**guide["steps"], "child": child}}
            else:
                finishes = {**finishes, "child": child}
        steps = {
            "common": combo.get("common_steps") or [],
            "adult": finishes.get("adult") or [],
            "child": finishes.get("child") or [],
            "split": split,
            # Beginner guide next to the original steps (recipe_guides.py); null when none.
            "guide": guide,
        }
        return {
            **item,
            "ingredients": ingredients,
            "product_check_ids": sorted(label_ids),
            "steps": steps,
        }

    def _challenge_passes(self, combo, cond, vegetable):
        # A choice is not an approval: unchecked labels are asked at A8, anything else skips.
        scoped = replace(cond, challenge_vegetable=vegetable, school_meal={})
        issues, confirm = check_combo(combo, scoped, self.catalog)
        return not issues and all(item["code"] == "label_unconfirmed" for item in confirm)

    @staticmethod
    def _challenge_blocker(cond):
        if cond.allergy_status != "known":
            return "allergy_unconfirmed"
        if not cond.servings["children"]:
            return "no_child"
        return None

    def challenge_options(self, conditions):
        """First use (#125 PM decision): every reviewed challenge vegetable that passes the
        household's conditions, for the parent to choose. Nothing is chosen automatically.

        ``status``: ok | no_option (go on without a challenge) | allergy_unconfirmed | no_child.
        """
        cond = self._conditions(conditions, ())
        blocker = self._challenge_blocker(cond)
        if blocker:
            return {"status": blocker, "options": []}
        options = self._challenge_menus(cond)
        return {
            "status": "ok" if options else "no_option",
            "options": [{"vegetable": v, "menu_ids": ids} for v, ids in options.items()],
        }

    def challenge_vegetables(self, conditions, *, query=None, offset=0, limit=20):
        """Parent's challenge picker (#125, #194): search and "more" paging over the
        ingredient master's challenge vegetables (``challenge: true``). Only vegetables safe
        for this household are listed. Each item says whether the parent may pick it now
        (``selectable``); otherwise ``reason`` is ``allergy_unreviewed`` (allergen codes still
        an R3 draft) or ``menu_pending`` (no verified menu passes for this household).
        Selectable ones come first, then ones with menus, then by name.

        ``status``: ok | not_found (search matched nothing) | hidden (search matched only
        vegetables this household must avoid, named in ``hidden``) | allergy_unconfirmed |
        allergy_unresolved (an allergy or exclusion name could not be read: list nothing) |
        conditions_invalid | no_child.
        """
        if (
            type(offset) is not int  # bool is an int subclass: reject True/False
            or type(limit) is not int
            or offset < 0
            or not 1 <= limit <= 50
        ):
            raise ValueError("offset must be >= 0 and limit 1..50")
        result = {"status": None, "total": 0, "items": [], "next_offset": None, "hidden": []}
        cond = self._conditions(conditions, ())
        blocker = self._vegetable_blocker(cond)
        if blocker:
            return {**result, "status": blocker}
        vegetables = [i for i in self.catalog.ingredients.values() if i.get("challenge") is True]
        text = query.strip() if isinstance(query, str) else ""
        if text:
            vegetables = [i for i in vegetables if text in i["name"]]
            if not vegetables:
                return {**result, "status": "not_found"}
        safe = [i for i in vegetables if not self._vegetable_blocked(i, cond)]
        hidden = sorted(i["name"] for i in vegetables if i not in safe) if text else []
        if not safe:
            return {**result, "status": "hidden", "hidden": hidden}
        menus = self._challenge_menus(cond)
        safe.sort(
            key=lambda i: (_not_ready(i, menus) is not None, not menus.get(i["name"]), i["name"])
        )
        page = safe[offset : offset + limit]
        return {
            "status": "ok",
            "total": len(safe),
            "items": [
                {
                    "ingredient_id": i["ingredient_id"],
                    "vegetable": i["name"],
                    "menu_ids": menus.get(i["name"], []),
                    "selectable": _not_ready(i, menus) is None,
                    "reason": _not_ready(i, menus),
                }
                for i in page
            ],
            "next_offset": offset + limit if offset + limit < len(safe) else None,
            "hidden": hidden,
        }

    def check_challenge_vegetable(self, conditions, vegetable):
        """Save-time recheck of the parent's pick (the list may be stale).

        ``status``: ok (selectable: save allowed) | not_ready (listed but ``reason`` is
        ``allergy_unreviewed`` or ``menu_pending``: do not save) | blocked (family allergy or
        exclusion) | not_found (not a listed challenge vegetable) | the blockers of
        ``challenge_vegetables``.
        """
        result = {"status": None, "vegetable": vegetable, "menu_ids": [], "reason": None}
        cond = self._conditions(conditions, ())
        blocker = self._vegetable_blocker(cond)
        if blocker:
            return {**result, "status": blocker}
        item = next(
            (
                i
                for i in self.catalog.ingredients.values()
                if i.get("challenge") is True and i["name"] == vegetable
            ),
            None,
        )
        if item is None:
            return {**result, "status": "not_found"}
        if self._vegetable_blocked(item, cond):
            return {**result, "status": "blocked"}
        menus = self._challenge_menus(cond)
        reason = _not_ready(item, menus)
        return {
            **result,
            "status": "not_ready" if reason else "ok",
            "menu_ids": menus.get(vegetable, []),
            "reason": reason,
        }

    def check_custom_vegetable(self, conditions, name):
        """A vegetable the parent types because it is not in the list (#125, R5 #207 rule).

        Its allergen codes are unknown and nothing is judged automatically: the request is
        only accepted for R3 review (``pending_review``, not selectable). It joins the list
        after review. A name that mentions a family allergen (e.g. "콩", "토마토") or a
        family exclusion is blocked.

        ``status``: pending_review (``custom: true``) | blocked | not_vegetable
        (a master ingredient that is not a challenge vegetable, e.g. 두부) | invalid_name |
        listed-vegetable statuses (the name is already in the list) | the blockers of
        ``challenge_vegetables``.
        """
        text = " ".join(name.split()) if isinstance(name, str) else ""
        result = {
            "status": None,
            "vegetable": text or None,
            "custom": False,
            "menu_ids": [],
            "reason": None,
        }
        if not VEGETABLE_NAME.fullmatch(text):
            return {**result, "status": "invalid_name", "vegetable": None}
        known = self.catalog.id_for_name(text)
        if known is not None:
            if self.catalog.ingredients[known].get("challenge") is not True:
                return {**result, "status": "not_vegetable"}
            return {**result, **self.check_challenge_vegetable(conditions, text)}
        cond = self._conditions(conditions, ())
        blocker = self._vegetable_blocker(cond)
        if blocker:
            return {**result, "status": blocker}
        excluded_names = (self.catalog.ingredients[i]["name"] for i in cond.excluded_ids)
        if allergens.hits(allergens.codes_named_in(text), cond.avoid) or any(
            excluded in text for excluded in excluded_names
        ):
            return {**result, "status": "blocked"}
        return {**result, "status": "pending_review", "custom": True}

    def _vegetable_blocker(self, cond):
        if cond.invalid_fields:
            return "conditions_invalid"
        if cond.unresolved_allergies or cond.unresolved_exclusions:
            # An unreadable allergy name could be any vegetable: list none.
            return "allergy_unresolved"
        return self._challenge_blocker(cond)

    def _vegetable_blocked(self, item, cond):
        codes = self.catalog.ingredient_allergens(item["ingredient_id"])
        return bool(allergens.hits(codes, cond.avoid)) or item["ingredient_id"] in cond.excluded_ids

    def _challenge_menus(self, cond):
        menus: dict[str, list[str]] = {}
        for combo in self._offerable():
            for option in combo["challenge_slot"]["options"]:
                if self._challenge_passes(combo, cond, option["vegetable"]):
                    menus.setdefault(option["vegetable"], []).append(combo["combo_id"])
        return menus

    def suggest_next_challenge(
        self, conditions, *, start_date: date, as_of: date, previous_vegetables=()
    ):
        """The household's current challenge (``conditions.challenge.vegetable``, saved by R6).

        ``status``: keep (within 14 days and still passes the latest conditions) |
        current_invalid (within 14 days but no longer passes: hold, ask the parent) |
        suggest (14 days over: one next vegetable for the parent to confirm) |
        no_option | allergy_unconfirmed | no_child | no_current (no saved vegetable: use
        ``challenge_options``) | invalid_start (``start_date`` after ``as_of``: bad saved data).
        """
        cond = self._conditions(conditions, ())
        result = {"status": None, "vegetable": None, "menu_id": None}
        blocker = self._challenge_blocker(cond)
        if blocker:
            return {**result, "status": blocker}
        combos = self._offerable()
        current = cond.challenge_vegetable
        if start_date > as_of:
            return {**result, "status": "invalid_start"}
        if as_of < start_date + timedelta(days=14):
            if current is None:
                return {**result, "status": "no_current"}
            for combo in combos:
                vegetables = {o["vegetable"] for o in combo["challenge_slot"]["options"]}
                if current in vegetables and self._challenge_passes(combo, cond, current):
                    return {"status": "keep", "vegetable": current, "menu_id": combo["combo_id"]}
            return {**result, "status": "current_invalid", "vegetable": current}
        previous = set(previous_vegetables) | {current}
        for combo in combos:
            for option in combo["challenge_slot"]["options"]:
                vegetable = option["vegetable"]
                if vegetable not in previous and self._challenge_passes(combo, cond, vegetable):
                    return {
                        "status": "suggest",
                        "vegetable": vegetable,
                        "menu_id": combo["combo_id"],
                    }
        return {**result, "status": "no_option"}


def _not_ready(item, menus):
    """Why a safe challenge vegetable cannot be picked yet (None = selectable)."""
    if item.get("allergens_reviewed") is False:
        return "allergy_unreviewed"
    if not menus.get(item["name"]):
        return "menu_pending"
    return None


def _cooking_confirmed(combo):
    """Whether the team cooked this menu version (``verified``). Data-reviewed menus
    offered with ``ONEEAT_DINNER_REVIEWED_MENUS`` are ``False``: the app marks them
    '조리 확인 전' (#375)."""
    return combo["status"] == "verified"


def _side_place(combo):
    """soup | vegetable | kimchi | None: the meal place a classified menu takes."""
    facts = combo.get("menu_class") or {}
    if is_staple_soup(combo):
        return "soup"  # 면상: 떡국·국수 replace rice and 국 (menu_class.py rule 1)
    if facts.get("role") in ("soup", "kimchi"):
        return facts["role"]
    if facts.get("role") == "side" and facts.get("main_ingredient") == "채소":
        return "vegetable"
    return None


def _challenge_success(rows, menu_id, vegetable):
    """All households' recorded tastes for this menu, or ``None`` when none were shared.

    With a challenge vegetable chosen only that vegetable counts; otherwise every
    vegetable of the menu is added up, weighted by its households. ``rate`` gives each
    household one equal share, so it can differ from ``tasted / recorded``.
    """
    matched = [
        row
        for row in rows
        if row["menu_id"] == menu_id and (vegetable is None or row["vegetable"] == vegetable)
    ]
    if not matched:
        return None
    households = sum(row["households"] for row in matched)
    return {
        "tasted": sum(row["tasted"] for row in matched),
        "recorded": sum(row["recorded"] for row in matched),
        "rate": round(sum(row["rate"] * row["households"] for row in matched) / households, 4),
    }


def _child_tip(combo, cond=None):
    """One line for the child's portion: the split instruction, or the tip of a no-split
    menu. None while the split is pending (#309): the common tip would be wrong there.
    A person-confirmed line (#341: choking prep, salt timing) replaces either, only
    while the split state is the one its reviewers saw (#347). The age-band guide
    (``child_guides``) replaces the common no-split tip and follows a split instruction."""
    if child_split_status(combo) == "pending":
        return None
    if child_notes.note_applies(combo):
        return combo["child_note"]["child_tip"]
    split = combo.get("split")
    guide = combo.get("child_guide")
    tip = guide[child_guides.band_for(cond and cond.child_ages)]["tip"] if guide else None
    if split:
        return f"{split['instruction']} {tip}" if tip else split["instruction"]
    return tip or combo.get("child_tip")


def _not_home(item):
    """Sorts everyday home dishes (``M``, the basic home recipe import) first."""
    return not item["menu_id"].startswith("M")


def _legacy_order(recent: Counter, counts: dict[str, int]):
    """Pre-#247 order (#239 demo contract): fewer recent dinners, no confirmation
    question, less-served food group, challenge vegetable tasted by more households
    (#309, when given), familiar before new, home dishes, then menu ID."""
    most = max(counts.values(), default=0)

    def group_count(group):
        # A known group missing from the records was served 0 times, so it comes
        # first; a menu whose group is unknown gets no head start.
        return most if group is None else counts.get(group, 0)

    return lambda item: (
        recent[item["menu_id"]],
        bool(item["needs_confirmation"]),
        group_count(item["main_food_group"]),
        -(item.get("challenge_success") or {}).get("rate", 0),
        item["is_new"],
        _not_home(item),
        item["menu_id"],
    )
