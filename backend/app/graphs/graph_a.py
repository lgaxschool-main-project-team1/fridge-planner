"""Graph A (planning doc 2026-11-26, 14:38 revision p.13/p.21): A1-A9 in one graph.

A1-A4 (``menu_choice``) -> ``prepare_fridge_check`` -> A5-A6 (``fridge_check``)
-> ``route_after_fridge``, which picks the next step by state.md section 6,
looking only at the current menu's ingredients:
- every required ingredient ``present: true`` -> A8 recheck
- any ``present: false`` or ``without`` -> A7 alternatives
- unsettled ingredients left after the budget -> A7 with
  ``confirmation_budget_exhausted`` (only confirmed-present menus, else no_safe_menu)

A7 (R3 ``suggest_alternatives``) offers verified replacement menus and, when
possible, buying the original menu's missing ingredients. The parent chooses
(``choose_alternative``):
- a replacement menu -> only its unsettled ingredients are asked, without a new
  photo (``fridge_entry: "confirm"``), then ``route_after_fridge`` again
- shopping -> A8 with the missing ingredients left ``present: false``
- decline (``option_id: null``) -> ``held(alternative_declined)``
R3 returns ``no_safe_menu`` when nothing is left -> ``held(no_safe_menu)``.
With the A7 agents on (``tools.alternative_agents``, #328) a
``coordinate_alternatives`` node runs between the two: the supervisor merges the
planning and shopping opinions and only the order of the same options changes
(``app.graphs.alternative_coordinator``). It has no interrupt, so a resumed
``choose_alternative`` never calls the agents again.

Why the loop ends: the re-check after A7 is a final question, so the next A7
runs with ``confirmation_budget_exhausted`` and R3 offers only menus made from
ingredients already confirmed present (nothing left to ask). Every chosen menu
is also added to ``tried_menu_ids`` and never offered again.

A8 (R3 ``recheck_plan``, latest product data from R6 ``load_label_context``):
- ``ok`` -> A9
- ``needs_confirmation`` (label unchecked, allergy unknown, ...) -> one
  ``resolve_ingredients`` round, then A8 again with ``recheck_count`` 1; anything
  still unresolved -> ``held(needs_confirmation)``. Never auto-approved.
- ``issues`` that belong to this menu only (``MENU_ISSUES``, e.g. a registered
  allergen, also an ingredient the parent chose to exclude) -> A7 alternatives
- any other ``issues`` (the conditions themselves) -> ``held(validation_failed)``;
  the parent fixes the conditions and starts a new job (state.md section 7)
- ``presence_not_ready`` -> error: A8 must only be reached with every presence set

A9 asks the parent. On approval the plan is checked again with the latest
household conditions and product IDs. If servings changed, A9 asks the parent
to approve the updated plan. The approved result includes ``to_buy`` for A10. The
approved result also carries graph B's start input from that final recheck:
``menu.name``, ``challenge_vegetable`` and ``food_groups`` (R3 #91). R6 adds
``plan_id`` when it stores the approval (#87).

A4a offers one verified substitute and asks for selection and final approval.
It rechecks consent, the label and household conditions after both waits.
A10/A11 (shopping link, oven preheat) are separate APIs. R6 creates the shopping list from the
approved result's ``to_buy`` once when it stores the approval; the external
shop link and the oven preheat run only when the parent asks (option 2, #143).
"""

from typing import Any, Protocol

from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt

from app.graphs import agent_log
from app.graphs import alternative_coordinator as a7
from app.graphs.fridge_check import (
    FridgeCheckState,
    FridgeCheckTools,
    add_fridge_check_nodes,
    to_r3_presence,
)
from app.graphs.menu_choice import (
    MenuChoiceState,
    MenuChoiceTools,
    add_menu_choice_nodes,
    dinner_conditions,
)
from app.planning.measures import challenge_reading, household_reading
from app.planning.menu_tools import PHOTO_LIMIT
from app.planning.quantities import combine_dinner_ingredients

# Neither R3 nor the chosen candidate named the menu (graph B needs it, R6 #121).
MENU_NAME_MISSING = {"code": "menu_name_missing", "rule": "integrity", "target": {}}
# A8 issues that rule out only this menu, so A7 can look for another (R3 #60).
MENU_ISSUES = frozenset(
    {
        "allergen_hit",
        "meal_overlap",
        "appliance_unavailable",
        "menu_unavailable",
        # Also menu-specific; A7 re-checks them on every replacement (R3 #64).
        "challenge_unavailable",
        "challenge_awareness_missing",
        "portion_out_of_range",
    }
)
# Fields of one ``resolve_ingredients`` answer passed to R3 (state.md section 6).
RESOLUTION_KEYS = ("ingredient_id", "resolution", "basis", "product_id", "proof_id", "label_hash")
# Fields of an A8 plan shown on the A9 screen (R4, proposal).
PLAN_INGREDIENT_FIELDS = ("ingredient_id", "name", "unit", "need_min", "need_max", "to_buy")


def _approval_ingredient(row: dict, challenge_amount: str | None = None) -> dict:
    """One A9 ingredient, worded like the saved plan screen (``api/dinner_plans.py``)."""
    item = {k: row.get(k) for k in PLAN_INGREDIENT_FIELDS}
    if row.get("estimated"):
        item["estimated"] = True  # kept in the saved plan so stock use skips it
    item["display_amount"] = challenge_amount or household_reading(
        row.get("name") or "", row.get("unit") or "", row.get("need_min"), row.get("need_max")
    )
    return item


SHOP_OPTION_ID = "shop"
MAIN_ONLY_OPTION_ID = "main_only"
SIDE_FIELDS = ("menu_id", "version", "name", "place")
# A8 next step -> outcome word in ``agent_messages`` (#328 rehearsal record).
RECHECK_OUTCOMES = {"A9": "ok", "A7": "menu_issue", "resolve": "needs_confirmation"}
# Fields of a replacement menu shown on the A7 screen (R4, proposal).
ALTERNATIVE_FIELDS = (
    "menu_id",
    "name",
    "is_new",
    "child_tip",
    "main_food_group",
    "cooking_confirmed",
    "family_confirmed",
)


class AlternativeTools(Protocol):
    def suggest_alternatives(
        self,
        menu_id: str,
        version: int,
        conditions: dict[str, Any],
        presence: list[dict[str, Any]],
        *,
        excluded_ingredient_ids: list[str],
        without_ingredient_ids: list[str],
        recent_menu_ids: list[str],
        tried_menu_ids: list[str],
        confirmation_budget_exhausted: bool,
    ) -> dict[str, Any]:
        """R3 ``R3MenuTools.suggest_alternatives``.

        {"candidates": [...ranked menus with "pending_presence"],
         "shopping_ingredients": [{"ingredient_id", "unit", "need_min", "need_max"}],
         "basis_servings": {...}, "held_reason": "no_safe_menu" | None}
        """


class RecheckTools(Protocol):
    def recheck_plan(
        self,
        menu_id: str,
        version: int,
        conditions: dict[str, Any],
        presence: list[dict[str, Any]],
        *,
        excluded_ingredient_ids: list[str],
        recheck_count: int,
    ) -> dict[str, Any]:
        """R3: {"ok", "issues", "needs_confirmation", "ingredients", "basis_servings", ...}."""

    def apply_ingredient_resolutions(
        self,
        conditions: dict[str, Any],
        recheck: dict[str, Any],
        resolutions: list[dict[str, Any]],
        *,
        current_product_ids: dict[str, str],
        label_proofs: dict[str, dict[str, Any]],
    ) -> dict[str, Any]:
        """R3: {"conditions", "excluded_ingredient_ids", "unresolved_ingredient_ids", ...}.

        Raises ``ValueError`` when a label proof does not match the current product.
        """

    def load_label_context(
        self, household_id: str, ingredient_ids: list[str], *, profile_version: int | None = None
    ) -> dict[str, Any]:
        """Return current product IDs, product facts and server-verified label proofs."""


class GraphATools(MenuChoiceTools, FridgeCheckTools, AlternativeTools, RecheckTools, Protocol):
    """R6 lookups, R3 ranking/lunch/alternative/recheck Tools and R1/R6 Vision."""

    def load_substitute_candidates(self, household_id: str, meal_date: str) -> dict[str, Any]:
        """R6: return partner_display and candidates in presentation order."""

    def load_product_facts(self, household_id: str, product_id: str) -> dict[str, Any] | None:
        """R6: return the current candidate, or None if missing or consent is off."""

    def check_substitute_product(
        self,
        conditions: dict[str, Any],
        product: dict[str, Any],
        *,
        seen_label_hash: str | None = None,
    ) -> dict[str, Any]:
        """R3: return the verdict and the fields needed by graph B."""


class GraphAState(MenuChoiceState, FridgeCheckState, total=False):
    # Start input from the API request (``meal_date`` is in MenuChoiceState).
    # Declared so LangGraph keeps them; used only for the adult portion (A8).
    adult_lunch: str | None
    adult_goal: str | None
    next_step: str | None
    # A8 "exclude" answers (none until A8 exists); passed to R3 as excluded IDs.
    excluded_ingredient_ids: list[str]
    alternatives: dict[str, Any] | None
    # A7 agents (#328): option IDs in the order to show, None for the R3 order.
    alternative_order: list[str] | None
    # Every agent step of this job, for the rehearsal record (#328).
    agent_messages: list[dict[str, Any]]
    shopping_chosen: bool
    # A8: latest recheck result, confirmation round (R3 allows 0 -> 1), answers.
    plan: dict[str, Any] | None
    # A9 is shown again because the household head count changed while waiting.
    servings_changed: bool
    recheck_count: int
    ingredient_resolutions: list[dict[str, Any]]
    substitute_product: dict[str, Any]
    side_options: list[dict[str, Any]]
    selected_sides: list[dict[str, Any]]


def required_ids(state: GraphAState) -> list[str]:
    return [item["ingredient_id"] for item in state.get("required_ingredients") or []]


def unresolved_ingredient_ids(state: GraphAState) -> list[str]:
    """Required ingredients still None and not ``without`` (A8 needs this empty)."""
    presence = state.get("presence") or {}
    without = set(state.get("without_ingredient_ids") or [])
    return [iid for iid in required_ids(state) if presence.get(iid) is None and iid not in without]


def to_r3_presence_rows(state: GraphAState) -> list[dict[str, Any]]:
    """Presence in the list form R3 Tools take: one row per checked ingredient."""
    presence = state.get("presence") or {}
    reasons = state.get("presence_reason") or {}
    return [
        {"ingredient_id": iid, "present": value, "presence_reason": reasons.get(iid)}
        for iid, value in presence.items()
    ]


def with_names(items: list[dict], ingredients: list[dict]) -> list[dict]:
    """Add each row's ingredient name, leaving the field out when it is unknown.

    R3 shopping rows carry IDs and amounts only; the screen needs the name (#328 V1).
    """
    names = {i["ingredient_id"]: i.get("name") for i in ingredients}
    named = []
    for item in items:
        name = item.get("name") or names.get(item["ingredient_id"])
        rest = {key: value for key, value in item.items() if key != "name"}
        named.append({**rest, "name": name} if name else rest)
    return named


def _issue_codes(result: dict[str, Any]) -> set[str]:
    return {issue["code"] for issue in result.get("issues") or []}


def _resolution_items(needs: list[dict[str, Any]], names: dict[str, str]) -> list[dict]:
    """One answer per ingredient (R3 takes one resolution per ingredient ID).

    An ingredient can need several checks (label and allergy). Only answers
    allowed for every one of them are offered, so an "allergy unknown" item
    never gets ``label_checked_ok``.
    """
    items: dict[str, dict[str, Any]] = {}
    for need in needs:
        iid = need["ingredient_id"]
        entry = items.setdefault(
            iid, {"ingredient_id": iid, "name": names.get(iid), "checks": [], "allowed": None}
        )
        entry["checks"].append(
            {
                key: need[key]
                for key in (
                    "type",
                    "allergen",
                    "member_alias",
                    "product_id",
                    "facts_doubts",
                    "check_allergens",
                    "label_hash",
                    "to_buy",
                )
                if key in need
            }
        )
        allowed = list(need["allowed"])
        entry["allowed"] = (
            allowed if entry["allowed"] is None else [a for a in entry["allowed"] if a in allowed]
        )
    return list(items.values())


def _required_from(menu: dict[str, Any]) -> tuple[list[dict[str, Any]], list[str]]:
    """(required ingredients, manual IDs) from a ranked menu: photo + manual items."""
    required: dict[str, dict[str, Any]] = {}
    for row in [*menu.get("photo_targets", []), *menu.get("manual_ingredients", [])]:
        item = {"ingredient_id": row["ingredient_id"], "name": row["name"]}
        if "pantry" in row:
            # R3 (#53): basic seasoning; only these share the "모두 있어요" tap.
            item["pantry"] = row["pantry"]
        required.setdefault(row["ingredient_id"], item)
    manual = [row["ingredient_id"] for row in menu.get("manual_ingredients", [])]
    return list(required.values()), manual


def _text(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _substitute_summary(product: Any) -> dict[str, Any] | None:
    if not isinstance(product, dict) or product.get("is_partner") is not True:
        return None
    facts = product.get("product_facts")
    product_id = product.get("product_id")
    if (
        not isinstance(facts, dict)
        or not _text(product_id)
        or facts.get("product_id") != product_id
    ):
        return None
    label_hash = facts.get("label_hash")
    if not all(_text(value) for value in (product.get("name"), product.get("source"), label_hash)):
        return None
    return {
        "product_id": product_id,
        "name": product["name"].strip(),
        "is_partner": True,
        "source": product["source"],
        "label_hash": label_hash,
    }


def _served(final: dict[str, Any], menu: dict[str, Any]) -> dict[str, Any]:
    """Approved menu name, challenge vegetable and food groups for graph B (#87).

    Taken from the final A9 recheck (R3 #91), which fills them only for what the
    reviewed menu really serves. The selected menu's name is the fallback for an
    older R3 result. A missing or malformed vegetable stays ``None`` (B then asks
    no taste question) and unknown food groups are left out, never guessed.
    """
    name = final.get("name") if _text(final.get("name")) else menu.get("name")
    vegetable = (
        final.get("challenge_vegetable") if _text(final.get("challenge_vegetable")) else None
    )
    groups = final.get("food_groups")
    guide = final.get("challenge_guide")
    return {
        "menu": {"menu_id": menu["menu_id"], "version": menu["version"], "name": name},
        "challenge_vegetable": vegetable,
        # Form·prep·serve of the challenge piece for the parent (#375); text fields only.
        "challenge_guide": (
            {k: v for k, v in guide.items() if k in ("form", "prep", "serve") and _text(v)} or None
        )
        if vegetable and isinstance(guide, dict)
        else None,
        "food_groups": list(
            dict.fromkeys(g for g in groups if _text(g)) if isinstance(groups, list) else ()
        ),
    }


def build_graph_a(tools: GraphATools, checkpointer):
    # Every normal path waits for a person, and resume needs a checkpoint.
    if checkpointer is None:
        raise ValueError("graph A requires a checkpointer")
    # A7 agents (#328): None (switch off) keeps the rule-only graph.
    agents = getattr(tools, "alternative_agents", None)

    def propose_sides(state: GraphAState) -> dict:
        choose = getattr(tools, "side_menu_choices", None)
        if not state.get("include_sides") or not callable(choose):
            return {"side_options": []}
        return {
            "side_options": choose(
                state["conditions"],
                state["selected_menu"]["menu_id"],
                favorite_menu_ids=state.get("favorite_menu_ids") or [],
            )
        }

    def choose_sides(state: GraphAState) -> dict:
        options = state["side_options"]
        answer = interrupt(
            {
                "kind": "choose_sides",
                "menu_name": state["selected_menu"]["name"],
                "options": [{key: option[key] for key in SIDE_FIELDS} for option in options],
            }
        )
        selected = set(answer["menu_ids"])
        return {"selected_sides": [side for side in options if side["menu_id"] in selected]}

    def prepare_fridge_check(state: GraphAState) -> dict:
        required, manual = _required_from(state["selected_menu"])
        ingredient_ids = {item["ingredient_id"] for item in required}
        photo_count = len(ingredient_ids - set(manual))
        for side in state.get("selected_sides") or []:
            for item in side["ingredients"]:
                ingredient_id = item["ingredient_id"]
                if ingredient_id in ingredient_ids:
                    continue
                ingredient_ids.add(ingredient_id)
                required.append(item)
                if item["pantry"] or photo_count >= PHOTO_LIMIT:
                    manual.append(ingredient_id)
                else:
                    photo_count += 1
        return {
            "stage": "prepare_fridge_check",
            "required_ingredients": required,
            "manual_ingredient_ids": manual,
            "fridge_entry": "photo",
            "presence": {},
            "presence_reason": {},
            "without_ingredient_ids": [],
            "ingredient_checks": [],
            "excluded_ingredient_ids": [],
            "fridge_rounds": 0,
            "final_confirm_used": False,
            "shopping_chosen": False,
            "plan": None,
            "recheck_count": 0,
            "ingredient_resolutions": [],
        }

    def route_after_fridge(state: GraphAState) -> dict:
        # Only the current menu counts: answers for an earlier menu stay in
        # ``presence`` for R3 but must not send this menu back to A7.
        presence = state.get("presence") or {}
        current = set(required_ids(state))
        missing = [iid for iid in current if presence.get(iid) is False]
        without = current & set(state.get("without_ingredient_ids") or [])
        if unresolved_ingredient_ids(state) or missing or without:
            next_step = "A7"
        else:
            next_step = "A8"
        return {"stage": "route_after_fridge", "next_step": next_step}

    def _with_latest_household_checks(state: GraphAState) -> dict[str, Any]:
        latest = tools.load_menu_context(state["household_id"], state["meal_date"])["conditions"]
        conditions = {
            **state["conditions"],
            "allergy_status": latest.get("allergy_status", "unknown"),
            "allergies": list(latest.get("allergies") or []),
        }
        for field in ("servings", "required_exclusions", "confirmed_menus", "profile_version"):
            if field in latest:
                conditions[field] = latest[field]
            else:
                conditions.pop(field, None)
        return conditions

    def suggest_alternatives(state: GraphAState) -> dict:
        menu = state["selected_menu"]
        budget_used = bool(state.get("final_confirm_used")) or bool(
            unresolved_ingredient_ids(state)
        )
        result = tools.suggest_alternatives(
            menu["menu_id"],
            menu["version"],
            _with_latest_household_checks(state),
            to_r3_presence_rows(state),
            excluded_ingredient_ids=list(state.get("excluded_ingredient_ids") or []),
            without_ingredient_ids=list(state.get("without_ingredient_ids") or []),
            recent_menu_ids=list(state.get("recent_menu_ids") or []),
            tried_menu_ids=list(state.get("tried_menu_ids") or []),
            confirmation_budget_exhausted=budget_used,
        )
        update: dict = {
            "stage": "suggest_alternatives",
            "alternatives": result,
            # A new A7 round never reuses the order chosen for an earlier one.
            "alternative_order": None,
        }
        if result.get("held_reason") == "no_safe_menu" and not state.get("selected_sides"):
            update["hold_reason"] = "no_safe_menu"
        return update

    def _shopping_ingredients(state: GraphAState) -> list[dict]:
        if not state.get("selected_sides"):
            return state["alternatives"].get("shopping_ingredients") or []
        # Buying ingredients cannot repair an A8 issue. This is the combined
        # basket's shopping option while checking ingredients, before A8.
        if (
            state.get("plan")
            or unresolved_ingredient_ids(state)
            or set(required_ids(state)).intersection(state.get("without_ingredient_ids") or [])
        ):
            return []
        return [
            item
            for item in state["required_ingredients"]
            if state["presence"].get(item["ingredient_id"]) is False
        ]

    def coordinate_alternatives(state: GraphAState) -> dict:
        names = {i["ingredient_id"]: i.get("name") for i in state["required_ingredients"]}
        order, messages = a7.coordinate(
            agents,
            {**state["alternatives"], "shopping_ingredients": _shopping_ingredients(state)},
            a7.coordination_context(state),
            names,
        )
        return {
            "stage": "coordinate_alternatives",
            "alternative_order": order,
            "agent_messages": [*(state.get("agent_messages") or []), *messages],
        }

    def choose_alternative(state: GraphAState) -> dict:
        option_id = _ask_alternative(state)
        update = _apply_alternative(state, option_id)
        if option_id is None:
            choice = "declined"
        elif option_id in (SHOP_OPTION_ID, MAIN_ONLY_OPTION_ID):
            choice = option_id
        else:
            choice = update["selected_menu"].get("name")
        update["agent_messages"] = agent_log.appended(
            state, agent_log.message("A7", "parent", "choose", choice, source="parent")
        )
        return update

    def _ask_alternative(state: GraphAState) -> str | None:
        result = state["alternatives"]
        options = [
            {
                "id": f"menu:{c['menu_id']}",
                "type": "menu",
                **{key: c.get(key) for key in ALTERNATIVE_FIELDS},
                "ask_count": len(c.get("pending_presence") or []),
                **({"drops_sides": True} if state.get("selected_sides") else {}),
            }
            for c in result.get("candidates") or []
        ]
        shopping = _shopping_ingredients(state)
        if shopping:
            options.append(
                {
                    "id": SHOP_OPTION_ID,
                    "type": "shopping",
                    "items": with_names(shopping, state["required_ingredients"]),
                }
            )
        order = state.get("alternative_order")
        by_id = {option["id"]: option for option in options}
        if order and sorted(order) == sorted(by_id):
            options = [by_id[option_id] for option_id in order]
        if state.get("selected_sides"):
            # Removing sides is always a parent choice, outside AI ranking.
            options.append(
                {
                    "id": MAIN_ONLY_OPTION_ID,
                    "type": "main_only",
                    "name": "반찬을 빼고 메인만 준비할게요",
                }
            )
        answer = interrupt({"kind": "choose_alternative", "options": options})
        return answer["option_id"]  # the runner allows only offered IDs or null

    def _apply_alternative(state: GraphAState, option_id: str | None) -> dict:
        if option_id is None:
            return {"stage": "choose_alternative", "hold_reason": "alternative_declined"}
        if option_id == SHOP_OPTION_ID:
            # Missing ingredients stay false; A8 computes what to buy.
            return {"stage": "choose_alternative", "shopping_chosen": True, "next_step": "A8"}
        if option_id == MAIN_ONLY_OPTION_ID:
            chosen = state["selected_menu"]
        else:
            menu_id = option_id.removeprefix("menu:")
            chosen = next(c for c in state["alternatives"]["candidates"] if c["menu_id"] == menu_id)
        required, manual = _required_from(chosen)
        tried = list(state.get("tried_menu_ids") or [])
        if option_id != MAIN_ONLY_OPTION_ID:
            tried.append(state["selected_menu"]["menu_id"])
        return {
            "stage": "choose_alternative",
            "selected_menu": chosen,
            "selected_sides": [],
            "tried_menu_ids": tried,
            "required_ingredients": required,
            "manual_ingredient_ids": manual,
            # Re-check without a photo; earlier answers in ``presence`` are reused.
            "fridge_entry": "confirm",
            # A new menu gets its own single confirmation round in A8.
            "recheck_count": 0,
            "plan": None,
            # An earlier "buy" choice was for the old menu; the new menu's
            # ingredients must be checked before A8 (CodeRabbit #64).
            "shopping_chosen": False,
        }

    def route_after_alternative(state: GraphAState) -> str:
        if state.get("hold_reason"):
            return "hold"
        if state.get("shopping_chosen"):
            return "recheck"
        return "fridge_start"

    def route_after_route(state: GraphAState) -> str:
        return "suggest_alternatives" if state["next_step"] == "A7" else "recheck"

    def _with_products(conditions: dict[str, Any], household_id: str, ids: list[str]):
        """Use the latest server product snapshot for every recheck."""
        version = conditions.get("profile_version")
        ctx = (
            tools.load_label_context(household_id, ids)
            if version is None
            else tools.load_label_context(household_id, ids, profile_version=version)
        )
        current = dict(ctx.get("current_product_ids") or {})
        return {
            **conditions,
            "current_product_ids": current,
            "product_facts": ctx.get("product_facts", {}),
        }, ctx

    def _recheck(state: GraphAState, conditions: dict[str, Any]) -> dict[str, Any]:
        menu = state["selected_menu"]
        presence = to_r3_presence_rows(state)
        excluded = list(state.get("excluded_ingredient_ids") or [])
        count = state.get("recheck_count", 0)
        main = tools.recheck_plan(
            menu["menu_id"],
            menu["version"],
            conditions,
            presence,
            excluded_ingredient_ids=excluded,
            recheck_count=count,
        )
        sides = state.get("selected_sides") or []
        if not sides:
            return main

        # The challenge belongs to the main. Every side still passes current family,
        # lunch, appliance, allergy and label checks on its own recipe version.
        side_conditions = {key: value for key, value in conditions.items() if key != "challenge"}
        results = [main]
        served_sides = []
        for side in sides:
            checked = tools.recheck_plan(
                side["menu_id"],
                side["version"],
                side_conditions,
                presence,
                excluded_ingredient_ids=excluded,
                recheck_count=count,
            )
            results.append(checked)
            served_sides.append(
                {
                    **{key: side[key] for key in SIDE_FIELDS},
                    "child_tip": checked.get("child_tip"),
                }
            )
        issues = [issue for result in results for issue in result.get("issues") or []]
        needs = []
        for result in results:
            for item in result.get("needs_confirmation") or []:
                if item not in needs:
                    needs.append(item)
        rows, conflicting_ids = combine_dinner_ingredients(
            row for result in results for row in result.get("ingredients") or []
        )
        issues.extend(
            {
                "code": "ingredient_units_conflict",
                "message": "같은 재료의 계량 단위가 달라 분량을 합칠 수 없어요.",
                "target": {"ingredient_id": ingredient_id},
            }
            for ingredient_id in conflicting_ids
        )
        return {
            **main,
            "ok": not issues and not needs and all(result.get("ok") for result in results),
            "issues": issues,
            "needs_confirmation": needs,
            "ingredients": rows,
            "food_groups": list(
                dict.fromkeys(
                    group
                    for result in results
                    for group in result.get("food_groups") or []
                    if _text(group)
                )
            ),
            "side_dishes": served_sides,
        }

    def recheck(state: GraphAState) -> dict:
        conditions, _ = _with_products(
            _with_latest_household_checks(state), state["household_id"], required_ids(state)
        )
        plan = _recheck(state, conditions)
        codes = _issue_codes(plan)
        if "presence_not_ready" in codes and not state.get("selected_sides"):
            # route_after_fridge only sends fully settled menus here.
            raise RuntimeError("A8 reached with unsettled ingredients")
        update: dict = {"stage": "recheck", "plan": plan, "next_step": None}
        if state.get("selected_sides") and codes & {
            "presence_not_ready",
            "ingredient_units_conflict",
        }:
            update["next_step"] = "A7"
        elif codes - MENU_ISSUES:
            update["hold_reason"] = "validation_failed"
        elif codes:
            update["next_step"] = "A7"
        elif plan.get("needs_confirmation"):
            for check in plan["needs_confirmation"]:
                fact = conditions["product_facts"].get(check["ingredient_id"])
                if (
                    check["type"] == "label_unchecked"
                    and isinstance(fact, dict)
                    and check.get("product_id") == fact.get("product_id")
                    and _text(fact.get("label_hash"))
                ):
                    check["label_hash"] = fact["label_hash"]
            if state.get("recheck_count", 0) >= 1:
                update["hold_reason"] = "needs_confirmation"
            else:
                update["next_step"] = "resolve"
        elif plan.get("ok"):
            update["next_step"] = "A9"
        else:
            # Not ok without a reason: never approve.
            update["hold_reason"] = "validation_failed"
        outcome = update.get("hold_reason") or RECHECK_OUTCOMES[update["next_step"]]
        update["agent_messages"] = agent_log.appended(
            state,
            agent_log.message(
                "A8",
                "verifier",
                "recheck",
                outcome,
                source="code",
                menu=state["selected_menu"].get("name"),
                issues=sorted(codes),
            ),
        )
        return update

    def route_after_recheck(state: GraphAState) -> str:
        if state.get("hold_reason"):
            return "hold"
        return {
            "A7": "suggest_alternatives",
            "resolve": "resolve_ingredients",
            "A9": "approve_plan",
        }[state["next_step"]]

    def resolve_ingredients(state: GraphAState) -> dict:
        plan = state["plan"]
        names = {i["ingredient_id"]: i.get("name") for i in state["required_ingredients"]}
        items = _resolution_items(plan["needs_confirmation"], names)
        answer = interrupt({"kind": "resolve_ingredients", "items": items})
        resolutions = [
            {k: v for k, v in item.items() if k in RESOLUTION_KEYS} for item in answer["items"]
        ]
        history = [
            *(state.get("ingredient_resolutions") or []),
            *(
                {
                    **res,
                    "confirmed_by": answer["confirmed_by"],
                    "confirmed_at": answer["confirmed_at"],
                }
                for res in resolutions
            ),
        ]
        conditions, ctx = _with_products(
            _with_latest_household_checks(state),
            state["household_id"],
            [item["ingredient_id"] for item in items],
        )
        shown_hashes = {
            item["ingredient_id"]: check["label_hash"]
            for item in items
            for check in item["checks"]
            if check["type"] == "label_unchecked" and "label_hash" in check
        }
        try:
            for resolution in resolutions:
                shown = shown_hashes.get(resolution["ingredient_id"])
                if (
                    resolution["resolution"] == "label_checked_ok"
                    and shown is not None
                    and resolution.get("label_hash") != shown
                ):
                    raise ValueError("label hash differs from the pending confirmation")
            applied = tools.apply_ingredient_resolutions(
                conditions,
                plan,
                resolutions,
                current_product_ids=dict(ctx.get("current_product_ids") or {}),
                label_proofs=dict(ctx.get("label_proofs") or {}),
            )
        except ValueError:
            # The proof does not match the current product: stay unconfirmed.
            return {
                "stage": "resolve_ingredients",
                "ingredient_resolutions": history,
                "hold_reason": "needs_confirmation",
            }
        excluded = {
            *(state.get("excluded_ingredient_ids") or []),
            *applied["excluded_ingredient_ids"],
        }
        update: dict = {
            "stage": "resolve_ingredients",
            "ingredient_resolutions": history,
            "conditions": applied["conditions"],
            # Excluded ingredients come back from A8 as ``allergen_hit`` -> A7 (R3).
            "excluded_ingredient_ids": sorted(excluded),
            "recheck_count": applied["recheck_count"],
        }
        if applied["unresolved_ingredient_ids"]:
            update["hold_reason"] = "needs_confirmation"
        return update

    def approve_plan(state: GraphAState) -> dict:
        update = _approve_plan(state)
        result = update.get("result")
        name = state["selected_menu"].get("name")
        if result is not None and result["status"] == "rejected":
            messages = [agent_log.message("A9", "parent", "approve", "rejected", source="parent")]
        else:
            if result is None:
                final = "servings_changed"
            elif result["status"] == "held":
                final = f"held:{result['reason']}"
            else:
                final = "ok"
            messages = [
                agent_log.message("A9", "parent", "approve", "approved", source="parent"),
                agent_log.message(
                    "A9", "verifier", "final_recheck", final, source="code", menu=name
                ),
            ]
        update["agent_messages"] = agent_log.appended(state, *messages)
        return update

    def _approve_plan(state: GraphAState) -> dict:
        plan = state["plan"]
        menu = state["selected_menu"]
        vegetable = plan.get("challenge_vegetable")
        form = (plan.get("challenge_guide") or {}).get("form")
        children = (plan.get("basis_servings") or {}).get("child")
        answer = interrupt(
            {
                "kind": "approve_plan",
                "menu": {
                    "menu_id": menu.get("menu_id"),
                    "name": menu.get("name"),
                    "child_tip": plan.get("child_tip", menu.get("child_tip")),
                },
                **({"side_dishes": plan["side_dishes"]} if plan.get("side_dishes") else {}),
                "ingredients": [
                    _approval_ingredient(
                        row,
                        challenge_reading(form, children, row.get("need_min"), row.get("need_max"))
                        if row.get("name") == vegetable
                        else None,
                    )
                    for row in plan.get("ingredients") or []
                ],
                "basis_servings": plan.get("basis_servings"),
                # Shown as a note only, never used for amounts (R3 #60).
                "adult_goal": state.get("adult_goal"),
                # True when this is the plan updated for a new head count (R4 notice).
                "servings_changed": bool(state.get("servings_changed")),
            }
        )
        if not answer["approved"]:
            return {"stage": "approve_plan", "result": {"status": "rejected"}}
        # Check again with the latest household conditions (they may have changed
        # while waiting). Keep this job's school lunch and confirmed labels.
        ctx = tools.load_menu_context(state["household_id"], state["meal_date"])
        latest, _ = dinner_conditions(ctx, state["meal_date"], tools)
        planned = (state["conditions"].get("challenge") or {}).get("vegetable")
        if (latest.get("challenge") or {}).get("vegetable") != planned:
            # The parent changed the household vegetable while this plan waited:
            # tonight's menu was chosen for the old one, so serve it without a
            # challenge (like current_invalid) instead of holding the dinner.
            latest.pop("challenge", None)
        latest = {
            **latest,
            "school_meal": state["conditions"].get("school_meal"),
            "product_labels": {
                **(latest.get("product_labels") or {}),
                **(state["conditions"].get("product_labels") or {}),
            },
        }
        conditions, _ = _with_products(latest, state["household_id"], required_ids(state))
        final = _recheck(state, conditions)
        resolutions = list(state.get("ingredient_resolutions") or [])
        if not final.get("ok"):
            codes = _issue_codes(final)
            return {
                "stage": "approve_plan",
                "result": {
                    "status": "held",
                    # #46: a rule violation is not fixed by a label check.
                    "reason": "validation_failed" if codes else "needs_confirmation",
                    "details": {
                        "issues": final.get("issues") or [],
                        "needs_confirmation": final.get("needs_confirmation") or [],
                        "menu_unavailable": "menu_unavailable" in codes,
                    },
                    "ingredient_resolutions": resolutions,
                },
            }
        served = _served(final, menu)
        if not _text(served["menu"]["name"]):
            # Graph B cannot start without a menu name (R6 #121): stop here
            # instead of approving a plan the after-dinner record cannot use.
            return {
                "stage": "approve_plan",
                "result": {
                    "status": "held",
                    "reason": "validation_failed",
                    "details": {
                        "issues": [MENU_NAME_MISSING],
                        "needs_confirmation": [],
                        "menu_unavailable": False,
                    },
                    "ingredient_resolutions": resolutions,
                },
            }
        if final.get("basis_servings") != plan.get("basis_servings") or (
            final.get("side_dishes")
            and (
                final.get("ingredients") != plan.get("ingredients")
                or final.get("side_dishes") != plan.get("side_dishes")
            )
        ):
            return {"stage": "approve_plan", "plan": final, "servings_changed": True}

        rows = final.get("ingredients") or []
        return {
            "stage": "approve_plan",
            "result": {
                "status": "approved",
                **(
                    {"_profile_version": conditions["profile_version"]}
                    if "profile_version" in conditions
                    else {}
                ),
                # Graph B start input (#87, R3 #91): what this final recheck serves.
                **served,
                **({"side_dishes": final["side_dishes"]} if final.get("side_dishes") else {}),
                "ingredients": rows,
                "basis_servings": final.get("basis_servings"),
                "child_tip": final.get("child_tip", menu.get("child_tip")),
                # A10 input: what to buy, from this final recheck (R3 #57).
                "to_buy": [row["ingredient_id"] for row in rows if row.get("to_buy")],
                "ingredient_checks": list(state.get("ingredient_checks") or []),
                "ingredient_resolutions": resolutions,
            },
        }

    def cannot_cook(state: GraphAState) -> dict:
        household_id, meal_date = state["household_id"], state["meal_date"]
        lookup = tools.load_substitute_candidates(household_id, meal_date)
        candidates = lookup["candidates"] if lookup["partner_display"] is True else []
        if candidates:
            conditions = tools.load_menu_context(household_id, meal_date)["conditions"]
            for product in candidates:
                summary = _substitute_summary(product)
                if (
                    summary is not None
                    and tools.check_substitute_product(conditions, product)["ok"] is True
                ):
                    return {"stage": "cannot_cook", "substitute_product": summary}
        return {"stage": "cannot_cook", "result": {"status": "held", "reason": "no_substitute"}}

    def choose_substitute(state: GraphAState) -> dict:
        answer = interrupt({"kind": "choose_substitute", "product": state["substitute_product"]})
        if not answer["accepted"]:
            return {"stage": "choose_substitute", "result": {"status": "rejected"}}
        return {"stage": "choose_substitute"}

    def check_current_substitute(state: GraphAState) -> dict:
        shown = state["substitute_product"]
        household_id = state["household_id"]
        product = tools.load_product_facts(household_id, shown["product_id"])
        if product is None:
            return {"status": "held", "reason": "no_substitute"}
        summary = _substitute_summary(product)
        if summary is None or summary["product_id"] != shown["product_id"]:
            return {"status": "held", "reason": "needs_confirmation"}
        conditions = tools.load_menu_context(household_id, state["meal_date"])["conditions"]
        checked = tools.check_substitute_product(
            conditions, product, seen_label_hash=shown["label_hash"]
        )
        if checked["issues"]:
            return {"status": "held", "reason": "validation_failed"}
        if checked["ok"] is not True:
            return {"status": "held", "reason": "needs_confirmation"}
        return {
            "status": "substitute",
            **(
                {"_profile_version": conditions["profile_version"]}
                if "profile_version" in conditions
                else {}
            ),
            "accepted": True,
            "product": summary,
            "menu": {"name": checked["name"]},
            "food_groups": checked["food_groups"],
            "challenge_vegetable": None,
        }

    def recheck_substitute(state: GraphAState) -> dict:
        checked = check_current_substitute(state)
        if checked["status"] == "held":
            return {"stage": "recheck_substitute", "result": checked}
        return {"stage": "recheck_substitute", "substitute_product": checked["product"]}

    def approve_substitute(state: GraphAState) -> dict:
        answer = interrupt({"kind": "approve_substitute", "product": state["substitute_product"]})
        result = check_current_substitute(state) if answer["approved"] else {"status": "rejected"}
        return {"stage": "approve_substitute", "result": result}

    def hold(state: GraphAState) -> dict:
        reason = state["hold_reason"]
        details: dict[str, Any] | None = None
        if reason == "no_candidate":
            rejected = state.get("rejected_menus") or []
            codes = sorted({issue["code"] for r in rejected for issue in r.get("issues", [])})
            details = {"rejected_codes": codes}
        elif reason in ("validation_failed", "needs_confirmation") and state.get("plan"):
            plan = state["plan"]
            details = {
                "selected_menu_id": state["selected_menu"]["menu_id"],
                "issues": plan.get("issues") or [],
                "needs_confirmation": plan.get("needs_confirmation") or [],
                "menu_unavailable": "menu_unavailable" in _issue_codes(plan),
                "ingredient_resolutions": list(state.get("ingredient_resolutions") or []),
            }
        elif reason in ("no_safe_menu", "alternative_declined"):
            details = {
                "selected_menu_id": state["selected_menu"]["menu_id"],
                "tried_menu_ids": list(state.get("tried_menu_ids") or []),
                **to_r3_presence(state),
            }
        return {
            "stage": "hold",
            "result": {"status": "held", "reason": reason, "details": details},
        }

    builder = StateGraph(GraphAState)
    add_menu_choice_nodes(
        builder,
        tools,
        exit_cook="propose_sides",
        exit_cannot_cook="cannot_cook",
        exit_hold="hold",
    )
    builder.add_node("propose_sides", propose_sides)
    builder.add_node("choose_sides", choose_sides)
    builder.add_node("prepare_fridge_check", prepare_fridge_check)
    add_fridge_check_nodes(builder, tools, exit_to="route_after_fridge")
    builder.add_node("route_after_fridge", route_after_fridge)
    builder.add_node("suggest_alternatives", suggest_alternatives)
    if agents is not None:
        builder.add_node("coordinate_alternatives", coordinate_alternatives)
    builder.add_node("choose_alternative", choose_alternative)
    builder.add_node("recheck", recheck)
    builder.add_node("resolve_ingredients", resolve_ingredients)
    builder.add_node("approve_plan", approve_plan)
    builder.add_node("cannot_cook", cannot_cook)
    builder.add_node("choose_substitute", choose_substitute)
    builder.add_node("recheck_substitute", recheck_substitute)
    builder.add_node("approve_substitute", approve_substitute)
    builder.add_node("hold", hold)

    builder.add_edge(START, "load_menu_context")
    builder.add_conditional_edges(
        "propose_sides",
        lambda state: "choose_sides" if state.get("side_options") else "prepare_fridge_check",
        ["choose_sides", "prepare_fridge_check"],
    )
    builder.add_edge("choose_sides", "prepare_fridge_check")
    builder.add_edge("prepare_fridge_check", "fridge_start")
    builder.add_conditional_edges(
        "route_after_fridge", route_after_route, ["suggest_alternatives", "recheck"]
    )
    # Switch off: the graph is exactly the rule-only A7 (#328).
    after_suggest = "choose_alternative" if agents is None else "coordinate_alternatives"
    builder.add_conditional_edges(
        "suggest_alternatives",
        lambda state: "hold" if state.get("hold_reason") else after_suggest,
        [after_suggest, "hold"],
    )
    if agents is not None:
        builder.add_edge("coordinate_alternatives", "choose_alternative")
    builder.add_conditional_edges(
        "choose_alternative", route_after_alternative, ["fridge_start", "recheck", "hold"]
    )
    builder.add_conditional_edges(
        "recheck",
        route_after_recheck,
        ["suggest_alternatives", "resolve_ingredients", "approve_plan", "hold"],
    )
    builder.add_conditional_edges(
        "resolve_ingredients",
        lambda state: "hold" if state.get("hold_reason") else "recheck",
        ["recheck", "hold"],
    )
    builder.add_conditional_edges(
        "approve_plan",
        lambda state: END if state.get("result") else "approve_plan",
        [END, "approve_plan"],
    )
    builder.add_conditional_edges(
        "cannot_cook",
        lambda state: END if state.get("result") else "choose_substitute",
        [END, "choose_substitute"],
    )
    builder.add_conditional_edges(
        "choose_substitute",
        lambda state: END if state.get("result") else "recheck_substitute",
        [END, "recheck_substitute"],
    )
    builder.add_conditional_edges(
        "recheck_substitute",
        lambda state: END if state.get("result") else "approve_substitute",
        [END, "approve_substitute"],
    )
    builder.add_edge("approve_substitute", END)
    builder.add_edge("hold", END)
    return builder.compile(checkpointer=checkpointer)
