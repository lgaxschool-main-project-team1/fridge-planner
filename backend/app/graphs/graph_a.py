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
household conditions and product IDs; only ``ok`` returns ``approved`` (with
A8's ``to_buy`` for A10). ``approved`` is never returned anywhere else. The
approved result also carries graph B's start input from that final recheck:
``menu.name``, ``challenge_vegetable`` and ``food_groups`` (R3 #91). R6 adds
``plan_id`` when it stores the approval (#87).

Draft: A4a (substitute product) is not built yet and stops with
``held(next_step_not_built)``. A10/A11 (shopping link, oven preheat) are not
graph waits: the graph ends at A9. R6 creates the shopping list from the
approved result's ``to_buy`` once when it stores the approval; the external
shop link and the oven preheat run only when the parent asks (option 2, #143).
"""

from typing import Any, Protocol

from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt

from app.graphs.fridge_check import (
    FridgeCheckState,
    FridgeCheckTools,
    add_fridge_check_nodes,
    to_r3_presence,
)
from app.graphs.menu_choice import MenuChoiceState, MenuChoiceTools, add_menu_choice_nodes

# Draft-only hold reason; removed when A4a is wired in.
NOT_BUILT = "next_step_not_built"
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
SHOP_OPTION_ID = "shop"
# Fields of a replacement menu shown on the A7 screen (R4, proposal).
ALTERNATIVE_FIELDS = ("menu_id", "name", "is_new", "child_tip", "main_food_group")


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

    def load_label_context(self, household_id: str, ingredient_ids: list[str]) -> dict[str, Any]:
        """Return current product IDs, product facts and server-verified label proofs."""


class GraphATools(MenuChoiceTools, FridgeCheckTools, AlternativeTools, RecheckTools, Protocol):
    """R6 lookups, R3 ranking/lunch/alternative/recheck Tools and R1/R6 Vision."""


class GraphAState(MenuChoiceState, FridgeCheckState, total=False):
    # Start input from the API request (``meal_date`` is in MenuChoiceState).
    # Declared so LangGraph keeps them; used only for the adult portion (A8).
    adult_lunch: str | None
    adult_goal: str | None
    next_step: str | None
    # A8 "exclude" answers (none until A8 exists); passed to R3 as excluded IDs.
    excluded_ingredient_ids: list[str]
    alternatives: dict[str, Any] | None
    shopping_chosen: bool
    # A8: latest recheck result, confirmation round (R3 allows 0 -> 1), answers.
    plan: dict[str, Any] | None
    recheck_count: int
    ingredient_resolutions: list[dict[str, Any]]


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
                for key in ("type", "allergen", "member_alias", "product_id", "facts_doubts")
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


def _served(final: dict[str, Any], menu: dict[str, Any]) -> dict[str, Any]:
    """Approved menu name, challenge vegetable and food groups for graph B (#87).

    Taken from the final A9 recheck (R3 #91), which fills them only for what the
    reviewed menu really serves. The selected menu's name is the fallback for an
    older R3 result. A missing or malformed vegetable stays ``None`` (B then asks
    no taste question) and unknown food groups are left out, never guessed.
    """
    name = final.get("name") if _text(final.get("name")) else menu.get("name")
    vegetable = final.get("challenge_vegetable")
    groups = final.get("food_groups")
    return {
        "menu": {"menu_id": menu["menu_id"], "version": menu["version"], "name": name},
        "challenge_vegetable": vegetable if _text(vegetable) else None,
        "food_groups": list(
            dict.fromkeys(g for g in groups if _text(g)) if isinstance(groups, list) else ()
        ),
    }


def build_graph_a(tools: GraphATools, checkpointer):
    # Every normal path waits for a person, and resume needs a checkpoint.
    if checkpointer is None:
        raise ValueError("graph A requires a checkpointer")

    def prepare_fridge_check(state: GraphAState) -> dict:
        required, manual = _required_from(state["selected_menu"])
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

    def _with_latest_allergies(state: GraphAState) -> dict[str, Any]:
        latest = tools.load_menu_context(state["household_id"], state["meal_date"])["conditions"]
        return {
            **state["conditions"],
            "allergy_status": latest.get("allergy_status", "unknown"),
            "allergies": list(latest.get("allergies") or []),
        }

    def suggest_alternatives(state: GraphAState) -> dict:
        menu = state["selected_menu"]
        budget_used = bool(state.get("final_confirm_used")) or bool(
            unresolved_ingredient_ids(state)
        )
        result = tools.suggest_alternatives(
            menu["menu_id"],
            menu["version"],
            _with_latest_allergies(state),
            to_r3_presence_rows(state),
            excluded_ingredient_ids=list(state.get("excluded_ingredient_ids") or []),
            without_ingredient_ids=list(state.get("without_ingredient_ids") or []),
            recent_menu_ids=list(state.get("recent_menu_ids") or []),
            tried_menu_ids=list(state.get("tried_menu_ids") or []),
            confirmation_budget_exhausted=budget_used,
        )
        update: dict = {"stage": "suggest_alternatives", "alternatives": result}
        if result.get("held_reason") == "no_safe_menu":
            update["hold_reason"] = "no_safe_menu"
        return update

    def choose_alternative(state: GraphAState) -> dict:
        result = state["alternatives"]
        options = [
            {
                "id": f"menu:{c['menu_id']}",
                "type": "menu",
                **{key: c.get(key) for key in ALTERNATIVE_FIELDS},
                "ask_count": len(c.get("pending_presence") or []),
            }
            for c in result.get("candidates") or []
        ]
        if result.get("shopping_ingredients"):
            options.append(
                {
                    "id": SHOP_OPTION_ID,
                    "type": "shopping",
                    "items": list(result["shopping_ingredients"]),
                }
            )
        answer = interrupt({"kind": "choose_alternative", "options": options})
        option_id = answer["option_id"]  # the runner allows only offered ids or null
        if option_id is None:
            return {"stage": "choose_alternative", "hold_reason": "alternative_declined"}
        if option_id == SHOP_OPTION_ID:
            # Missing ingredients stay false; A8 computes what to buy.
            return {"stage": "choose_alternative", "shopping_chosen": True, "next_step": "A8"}
        menu_id = option_id.removeprefix("menu:")
        chosen = next(c for c in result["candidates"] if c["menu_id"] == menu_id)
        required, manual = _required_from(chosen)
        tried = [*(state.get("tried_menu_ids") or []), state["selected_menu"]["menu_id"]]
        return {
            "stage": "choose_alternative",
            "selected_menu": chosen,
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
        ctx = tools.load_label_context(household_id, ids)
        current = dict(ctx.get("current_product_ids") or {})
        return {
            **conditions,
            "current_product_ids": current,
            "product_facts": ctx.get("product_facts", {}),
        }, ctx

    def _recheck(state: GraphAState, conditions: dict[str, Any]) -> dict[str, Any]:
        menu = state["selected_menu"]
        return tools.recheck_plan(
            menu["menu_id"],
            menu["version"],
            conditions,
            to_r3_presence_rows(state),
            excluded_ingredient_ids=list(state.get("excluded_ingredient_ids") or []),
            recheck_count=state.get("recheck_count", 0),
        )

    def recheck(state: GraphAState) -> dict:
        conditions, _ = _with_products(
            _with_latest_allergies(state), state["household_id"], required_ids(state)
        )
        plan = _recheck(state, conditions)
        codes = _issue_codes(plan)
        if "presence_not_ready" in codes:
            # route_after_fridge only sends fully settled menus here.
            raise RuntimeError("A8 reached with unsettled ingredients")
        update: dict = {"stage": "recheck", "plan": plan, "next_step": None}
        if codes - MENU_ISSUES:
            update["hold_reason"] = "validation_failed"
        elif codes:
            update["next_step"] = "A7"
        elif plan.get("needs_confirmation"):
            if state.get("recheck_count", 0) >= 1:
                update["hold_reason"] = "needs_confirmation"
            else:
                update["next_step"] = "resolve"
        elif plan.get("ok"):
            update["next_step"] = "A9"
        else:
            # Not ok without a reason: never approve.
            update["hold_reason"] = "validation_failed"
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
            _with_latest_allergies(state),
            state["household_id"],
            [item["ingredient_id"] for item in items],
        )
        try:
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
        plan = state["plan"]
        menu = state["selected_menu"]
        answer = interrupt(
            {
                "kind": "approve_plan",
                "menu": {k: menu.get(k) for k in ("menu_id", "name", "child_tip")},
                "ingredients": [
                    {k: row.get(k) for k in PLAN_INGREDIENT_FIELDS}
                    for row in plan.get("ingredients") or []
                ],
                "basis_servings": plan.get("basis_servings"),
                # Shown as a note only, never used for amounts (R3 #60).
                "adult_goal": state.get("adult_goal"),
            }
        )
        if not answer["approved"]:
            return {"stage": "approve_plan", "result": {"status": "rejected"}}
        # Check again with the latest household conditions (they may have changed
        # while waiting). Keep this job's school lunch and confirmed labels.
        latest = tools.load_menu_context(state["household_id"], state["meal_date"])["conditions"]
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
        rows = final.get("ingredients") or []
        return {
            "stage": "approve_plan",
            "result": {
                "status": "approved",
                # Graph B start input (#87, R3 #91): what this final recheck serves.
                **served,
                "ingredients": rows,
                "basis_servings": final.get("basis_servings"),
                # A10 input: what to buy, from this final recheck (R3 #57).
                "to_buy": [row["ingredient_id"] for row in rows if row.get("to_buy")],
                "ingredient_checks": list(state.get("ingredient_checks") or []),
                "ingredient_resolutions": resolutions,
            },
        }

    def not_built(state: GraphAState) -> dict:
        # Draft stop for A4a (substitute product): never "approved".
        result = {"status": "held", "reason": NOT_BUILT, "next_step": "A4a"}
        return {"stage": "not_built", "result": result}

    def cannot_cook(state: GraphAState) -> dict:
        return {"stage": "cannot_cook", "next_step": "A4a"}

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
        exit_cook="prepare_fridge_check",
        exit_cannot_cook="cannot_cook",
        exit_hold="hold",
    )
    builder.add_node("prepare_fridge_check", prepare_fridge_check)
    add_fridge_check_nodes(builder, tools, exit_to="route_after_fridge")
    builder.add_node("route_after_fridge", route_after_fridge)
    builder.add_node("suggest_alternatives", suggest_alternatives)
    builder.add_node("choose_alternative", choose_alternative)
    builder.add_node("recheck", recheck)
    builder.add_node("resolve_ingredients", resolve_ingredients)
    builder.add_node("approve_plan", approve_plan)
    builder.add_node("cannot_cook", cannot_cook)
    builder.add_node("not_built", not_built)
    builder.add_node("hold", hold)

    builder.add_edge(START, "load_menu_context")
    builder.add_edge("prepare_fridge_check", "fridge_start")
    builder.add_conditional_edges(
        "route_after_fridge", route_after_route, ["suggest_alternatives", "recheck"]
    )
    builder.add_conditional_edges(
        "suggest_alternatives",
        lambda state: "hold" if state.get("hold_reason") else "choose_alternative",
        ["choose_alternative", "hold"],
    )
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
    builder.add_edge("approve_plan", END)
    builder.add_edge("cannot_cook", "not_built")
    builder.add_edge("not_built", END)
    builder.add_edge("hold", END)
    return builder.compile(checkpointer=checkpointer)
