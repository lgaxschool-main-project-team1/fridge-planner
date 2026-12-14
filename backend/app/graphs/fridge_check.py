"""Graph A, A5-A6: fridge photo check loop (docs/contracts/fridge_vision.md).

The loop asks for a fridge photo, inspects it and decides, per the agreed
priority, whether to ask for a retake or to ask the parent with one tap. It
ends when every required ingredient is settled: ``present`` true/false from the
photo or the parent, or ``without`` ("recommend without this ingredient").

Vision only reports what it saw (R1/R6). Which action comes next is decided by
``decide`` below, a pure function owned by R2. ``not_seen`` is never turned into
"absent": only the parent's answer can say an ingredient is missing.

Rules and numbers marked "proposal" follow the #40 drafts and may still change:
- The contract caps retakes and questions together at ``MAX_FRIDGE_ROUNDS``. A
  question settles every asked ingredient and ends the loop, and a retake is
  always tried before a question, so in practice only retakes use the budget:
  at most ``MAX_FRIDGE_ROUNDS`` retakes, then one question.
- After the budget, one final batch question asks every unsettled ingredient;
  it is outside the budget (docs/02 section 1-2: never assume "absent").
- A failure the parent cannot fix by retaking is not spent on the budget (#244):
  ``vision_unavailable`` (Vision not configured, consent or lookup failure,
  provider outage, invalid output twice) goes straight to the final batch
  question. ``photo_unavailable`` (photo missing or not stored for this
  household) gets a full-frame retake only while no retake has been used yet
  (for any reason); after that it goes to the final question.
- Re-checking an alternative menu after A7 asks only, without a new photo (R3).
- ``manual_ingredient_ids`` (pantry seasonings, items past the 6-photo limit) are
  never sent to Vision. They are asked with one tap, together with any photo
  question, or on their own when the photo settled everything. A manual-only
  question is not counted and is not "final", so it never exhausts the budget
  (R2/R3 2026-11-26, state.md section 6 A2~A4 note).
- Every parent answer (photo or manual item) sets ``presence_reason`` to
  ``parent_yes``/``parent_no``; R3 Tools reject a reason that does not match the
  value. The earlier Vision reason is kept as ``vision_reason`` in ``ingredient_checks``.
- Supervisor agent (#328, off by default): when ``tools.fridge_supervisor`` is set,
  an AI picks one of the moves these rules allow (``app.graphs.fridge_supervisor``).
  It runs only in ``decide_fridge``, which has no interrupt, so a resumed job never
  calls it twice. Each pick is logged in ``supervisor_decisions``.
"""

from typing import Any, Literal, Protocol, TypedDict

from langgraph.graph import StateGraph
from langgraph.types import interrupt

from app.graphs import agent_log
from app.tools.errors import VisionUnavailable

# Proposal (fridge_vision.md section 5): retakes + questions before the final one.
MAX_FRIDGE_ROUNDS = 2

UNCERTAIN = "uncertain"
NOT_SEEN = "not_seen"
CONFIRMED = "confirmed"
FULL_FRAME = {"fridge_zone": None, "frame_region": "full_frame"}
NO_HINT = {"fridge_zone": None, "frame_region": None}
# Quality reasons R6 Tools return that a new photo cannot (or rarely can) fix.
VISION_UNAVAILABLE = "vision_unavailable"
PHOTO_UNAVAILABLE = "photo_unavailable"

Presence = bool | None


class FridgeCheckTools(Protocol):
    def check_photo_quality(self, image_id: str) -> dict[str, Any]:
        """OpenCV check (R6). Return {"ok": bool, "reason": str | None}."""

    def recognize_ingredients(
        self, image_id: str, required: list[dict[str, str]]
    ) -> dict[str, Any]:
        """Vision output already validated against fridge_vision.md (R1/R6).

        {"photo_quality": "ok" | "unreadable", "photo_issues": [...],
         "ingredient_results": [{"ingredient_id", "status", "reason", "retake_hint"}]}

        On a schema failure the Tool retries Vision once by itself; that retry
        is not a parent retake. Raise ``app.tools.errors.VisionUnavailable`` only
        if the retry fails too; the graph then asks the final batch question
        without a retake (#244).
        """


class FridgeCheckState(TypedDict, total=False):
    # Input: the selected menu's required ingredients [{"ingredient_id", "name"}].
    required_ingredients: list[dict[str, Any]]
    # "photo" (A5 first visit) or "confirm" (re-check after A7, no new photo).
    fridge_entry: Literal["photo", "confirm"]
    # Input: IDs from ``required_ingredients`` that are asked without a photo.
    manual_ingredient_ids: list[str]
    # Output, reused across visits. None = not settled yet (never "absent").
    presence: dict[str, Presence]
    presence_reason: dict[str, str]
    without_ingredient_ids: list[str]
    ingredient_checks: list[dict[str, Any]]
    # Loop bookkeeping.
    fridge_rounds: int
    final_confirm_used: bool
    fridge_image_id: str | None
    fridge_quality_reason: str | None
    fridge_vision: dict[str, Any] | None
    fridge_decision: dict[str, Any] | None
    fridge_stock: dict[str, Any] | None
    # Supervisor agent log (#328): source, rule vs chosen action, latency. Never shown on screen.
    supervisor_decisions: list[dict[str, Any]]
    # Every agent, parent and code step of the job (``app.graphs.agent_log``, #328).
    agent_messages: list[dict[str, Any]]


def pending_ingredients(state: FridgeCheckState) -> list[dict[str, str]]:
    """Required ingredients that are neither true/false nor ``without``."""
    presence = state.get("presence") or {}
    without = set(state.get("without_ingredient_ids") or [])
    return [
        item
        for item in state.get("required_ingredients") or []
        if presence.get(item["ingredient_id"]) is None and item["ingredient_id"] not in without
    ]


def split_pending(
    state: FridgeCheckState,
) -> tuple[list[dict[str, str]], list[dict[str, str]]]:
    """Pending ingredients split into (photo targets, manual one-tap items)."""
    manual = set(state.get("manual_ingredient_ids") or [])
    pending = pending_ingredients(state)
    return (
        [item for item in pending if item["ingredient_id"] not in manual],
        [item for item in pending if item["ingredient_id"] in manual],
    )


def _has_hint(hint: dict[str, Any] | None) -> bool:
    return bool(hint) and any(hint.get(key) is not None for key in ("fridge_zone", "frame_region"))


def decide(
    pending: list[dict[str, str]],
    vision: dict[str, Any] | None,
    quality_reason: str | None,
    rounds_used: int,
    max_rounds: int = MAX_FRIDGE_ROUNDS,
    manual: list[dict[str, str]] | None = None,
) -> dict[str, Any]:
    """Next action after a photo was inspected (fridge_vision.md section 5, R2 proposal).

    The first matching rule wins:
    0. nothing pending -> done; budget used -> final batch question;
       ``vision_unavailable`` -> final batch question (a retake cannot fix it);
       ``photo_unavailable`` once any retake was used -> final batch question
    1. unreadable photo (or failed quality check) -> full-frame retake
    2. ``uncertain`` with a location hint -> retake that spot
    3. photo issues and a pending ``uncertain``/``not_seen`` item -> retake the issue area
    4. otherwise -> one-tap question (default)

    ``pending`` holds photo targets only. ``manual`` items join any question;
    when only they are left, they are asked alone without using the budget.
    """
    pending_ids = [item["ingredient_id"] for item in pending]
    manual_ids = [item["ingredient_id"] for item in manual or []]
    if not pending_ids:
        if manual_ids:
            return {"action": "ask", "final": False, "counted": False, "ingredient_ids": manual_ids}
        return {"action": "done"}
    final = {"action": "ask", "final": True, "ingredient_ids": pending_ids + manual_ids}
    # ``rounds_used`` counts retakes and photo questions together (the shared budget).
    unfixable = vision is None and quality_reason in (VISION_UNAVAILABLE, PHOTO_UNAVAILABLE)
    if rounds_used >= max_rounds:
        # Keep the outage reason even when the budget is already used (#245 R6 review),
        # so the screen can still say why the photo could not settle anything.
        return {**final, "reason": quality_reason} if unfixable else final
    if vision is None and (
        quality_reason == VISION_UNAVAILABLE
        or (quality_reason == PHOTO_UNAVAILABLE and rounds_used >= 1)
    ):
        # Not the parent's photo to fix: ask once now instead of spending retakes.
        return {**final, "reason": quality_reason}

    if vision is None or vision.get("photo_quality") != "ok":
        reason = quality_reason or "unreadable"
        return {"action": "retake", "target": dict(FULL_FRAME), "reason": reason}

    results = {r["ingredient_id"]: r for r in vision.get("ingredient_results", [])}
    for ingredient_id in pending_ids:
        result = results.get(ingredient_id)
        if result and result["status"] == UNCERTAIN and _has_hint(result.get("retake_hint")):
            return {
                "action": "retake",
                "target": dict(result["retake_hint"]),
                "reason": result["reason"],
            }

    issues = vision.get("photo_issues") or []
    unseen = any(
        results.get(ingredient_id, {"status": NOT_SEEN})["status"] in (UNCERTAIN, NOT_SEEN)
        for ingredient_id in pending_ids
    )
    if issues and unseen:
        issue = issues[0]
        target = {
            "fridge_zone": issue.get("fridge_zone"),
            "frame_region": issue.get("frame_region"),
        }
        return {"action": "retake", "target": target, "reason": issue["type"]}

    return {"action": "ask", "final": False, "ingredient_ids": pending_ids + manual_ids}


def to_r3_presence(state: FridgeCheckState) -> dict[str, Any]:
    """Hand-off to R3 (A7/A8): presence, reasons, ``without`` IDs and budget flag."""
    return {
        "presence": dict(state.get("presence") or {}),
        "presence_reason": dict(state.get("presence_reason") or {}),
        "without_ingredient_ids": list(state.get("without_ingredient_ids") or []),
        # R3 then offers only menus made from ingredients already confirmed present.
        "confirmation_budget_exhausted": bool(state.get("final_confirm_used")),
    }


def add_fridge_check_nodes(builder: StateGraph, tools: FridgeCheckTools, exit_to: str) -> None:
    """Add the A5-A6 loop to ``builder``. Enter at ``fridge_start``; leave to ``exit_to``."""

    def fridge_start(state: FridgeCheckState) -> dict:
        required = state.get("required_ingredients") or []
        presence = dict(state.get("presence") or {})
        for item in required:
            presence.setdefault(item["ingredient_id"], None)
        update: dict[str, Any] = {
            "stage": "fridge_check",
            "presence": presence,
            "presence_reason": dict(state.get("presence_reason") or {}),
            "without_ingredient_ids": list(state.get("without_ingredient_ids") or []),
            "ingredient_checks": list(state.get("ingredient_checks") or []),
            "fridge_rounds": state.get("fridge_rounds", 0),
            "final_confirm_used": state.get("final_confirm_used", False),
            "fridge_vision": None,
            "fridge_quality_reason": None,
            "fridge_stock": None,
        }
        pending = pending_ingredients({**state, **update})
        if not pending:
            update["fridge_decision"] = {"action": "done"}
        elif update["final_confirm_used"]:
            # Budget already used on an earlier visit: never ask or photograph again.
            # The loop enforces this itself instead of trusting the caller (R3
            # should have offered only confirmed-present menus). Unsettled
            # ingredients stay None, so graph A must not enter A8 and holds
            # with no_safe_menu instead.
            update["fridge_decision"] = {"action": "done"}
        elif state.get("fridge_entry") == "confirm":
            # After A7: ask only the new menu's unsettled ingredients, no new photo (R3).
            update["fridge_decision"] = {
                "action": "ask",
                "final": True,
                "ingredient_ids": [item["ingredient_id"] for item in pending],
            }
        elif (load_stock := getattr(tools, "load_household_stock", None)) is not None:
            stock = load_stock([item["ingredient_id"] for item in pending])
            available = stock["items"]
            known = []
            for item in pending:
                ingredient_id = item["ingredient_id"]
                evidence = available.get(ingredient_id)
                if (
                    evidence
                    and evidence["state"] == "recent"
                    and evidence["origin"] == "parent"
                    and evidence["present"] is True
                ):
                    presence[ingredient_id] = True
                    update["presence_reason"][ingredient_id] = "stock_recent"
                    known.append({**item, "stock": evidence})
            remaining, manual = split_pending({**state, **update})
            update["fridge_stock"] = {
                "known": known,
                "stock_status": stock["stock_status"],
                "photo_option": bool(remaining),
                "items": available,
            }
            if remaining or manual:
                update["fridge_decision"] = {
                    "action": "ask",
                    "final": False,
                    "ingredient_ids": [item["ingredient_id"] for item in remaining + manual],
                }
            else:
                update["fridge_decision"] = {"action": "done"}
        elif not split_pending({**state, **update})[0]:
            # Only manual items (seasonings): no photo to take, ask with one tap.
            update["fridge_decision"] = decide([], None, None, 0, manual=pending)
        else:
            update["fridge_decision"] = {"action": "photo", "target": None, "reason": None}
        return update

    def request_fridge_photo(state: FridgeCheckState) -> dict:
        decision = state["fridge_decision"]
        answer = interrupt(
            {
                "kind": "submit_fridge_image",
                "target": "fridge",
                "required": split_pending(state)[0],
                "retake_target": decision.get("target"),
                "reason": decision.get("reason"),
                "retake_count": state.get("fridge_rounds", 0),
            }
        )
        return {"stage": "request_fridge_photo", "fridge_image_id": answer["image_id"]}

    def inspect_fridge_photo(state: FridgeCheckState) -> dict:
        image_id = state["fridge_image_id"]
        quality = tools.check_photo_quality(image_id)
        if not quality["ok"]:
            reason = quality.get("reason") or "unreadable"
            return {
                "stage": "inspect_fridge_photo",
                "fridge_vision": None,
                "fridge_quality_reason": reason,
            }
        requested = split_pending(state)[0]
        try:
            vision = tools.recognize_ingredients(image_id, requested)
        except VisionUnavailable:
            return {
                "stage": "inspect_fridge_photo",
                "fridge_vision": None,
                "fridge_quality_reason": "vision_unavailable",
            }
        # Use only results for the photo targets we asked about. Manual items
        # (seasonings) and already settled ingredients are never set from Vision,
        # even if the response mentions them: only the parent settles those.
        requested_ids = {item["ingredient_id"] for item in requested}
        vision = {
            **vision,
            "ingredient_results": [
                r
                for r in vision.get("ingredient_results", [])
                if r["ingredient_id"] in requested_ids
            ],
        }
        presence = dict(state["presence"])
        reasons = dict(state["presence_reason"])
        for result in vision["ingredient_results"]:
            ingredient_id = result["ingredient_id"]
            reasons[ingredient_id] = result["reason"]
            # Only "confirmed" settles from the photo; uncertain/not_seen stay None.
            if result["status"] == CONFIRMED:
                presence[ingredient_id] = True
        return {
            "stage": "inspect_fridge_photo",
            "fridge_vision": vision,
            "fridge_quality_reason": None,
            "presence": presence,
            "presence_reason": reasons,
        }

    def decide_fridge(state: FridgeCheckState) -> dict:
        from app.graphs import fridge_supervisor

        photo, manual = split_pending(state)
        vision = state.get("fridge_vision")
        quality_reason = state.get("fridge_quality_reason")
        rounds = state.get("fridge_rounds", 0)
        decision = decide(photo, vision, quality_reason, rounds, manual=manual)
        update: dict[str, Any] = {"stage": "decide_fridge"}
        supervisor = getattr(tools, "fridge_supervisor", None)
        entry = None
        if supervisor is not None:
            options = fridge_supervisor.fridge_options(
                photo, vision, quality_reason, rounds, manual=manual
            )
            context = fridge_supervisor.supervisor_context(photo, vision, rounds) if options else {}
            decision, entry = fridge_supervisor.supervise(supervisor, decision, options, context)
            if entry is not None:
                update["supervisor_decisions"] = [
                    *(state.get("supervisor_decisions") or []),
                    {**entry, "round": rounds},
                ]
        update["agent_messages"] = agent_log.appended(
            state,
            agent_log.a6_message(fridge_supervisor.action_label(decision), entry, rounds),
        )
        # The budget is counted from the chosen move, the same way for rules and AI.
        counted = decision["action"] == "retake" or (
            decision["action"] == "ask" and not decision["final"] and decision.get("counted", True)
        )
        return {
            **update,
            "fridge_decision": decision,
            "fridge_rounds": rounds + 1 if counted else rounds,
        }

    def confirm_ingredients(state: FridgeCheckState) -> dict:
        decision = state["fridge_decision"]
        asked = set(decision["ingredient_ids"])
        manual_ids = set(state.get("manual_ingredient_ids") or [])
        results = {
            r["ingredient_id"]: r
            for r in (state.get("fridge_vision") or {}).get("ingredient_results", [])
        }
        items = [
            {
                "ingredient_id": item["ingredient_id"],
                "name": item.get("name"),
                # Manual items have no photo. Only ``pantry`` (basic seasoning) items
                # may share the "모두 있어요" tap; other manual items are asked one by
                # one (R3, #53). Missing flag -> False, so nothing is bundled by mistake.
                "source": "manual" if item["ingredient_id"] in manual_ids else "photo",
                "pantry": bool(item.get("pantry")),
                "status": results.get(item["ingredient_id"], {}).get("status"),
                # The app uses this hint for the "모르겠어요" guide (R3).
                "retake_hint": results.get(item["ingredient_id"], {}).get("retake_hint")
                or dict(NO_HINT),
            }
            for item in state["required_ingredients"]
            if item["ingredient_id"] in asked
        ]
        question = {"kind": "confirm_ingredients", "final": decision["final"], "items": items}
        if decision.get("reason"):
            # Why the photo could not settle these (screen copy, #244), e.g.
            # vision_unavailable: "사진 확인을 지금 쓸 수 없어요".
            question["reason"] = decision["reason"]
        stock = state.get("fridge_stock")
        if stock is not None:
            for item in items:
                if evidence := stock["items"].get(item["ingredient_id"]):
                    item["stock"] = evidence
            question.update(
                known=stock["known"],
                stock_status=stock["stock_status"],
                photo_option=stock["photo_option"],
            )
        answer = interrupt(question)
        if stock is not None and stock["photo_option"] and answer.get("use_photo") is True:
            return {
                "stage": "confirm_ingredients",
                "fridge_stock": None,
                "fridge_decision": {"action": "photo", "target": None, "reason": None},
            }
        presence = dict(state["presence"])
        reasons = dict(state["presence_reason"])
        without = list(state["without_ingredient_ids"])
        checks = list(state["ingredient_checks"])
        # Kept with each check: after A7 the plan lists the new menu's ingredients,
        # so the screen cannot look the earlier menu's names up there (#328 V1).
        names = {i["ingredient_id"]: i.get("name") for i in state["required_ingredients"]}
        for item in answer["items"]:
            ingredient_id = item["ingredient_id"]
            if item.get("without") is True:
                # Stays None: not confirmed, and never added to shopping (R3).
                without.append(ingredient_id)
                outcome: dict[str, Any] = {"without": True}
            else:
                presence[ingredient_id] = item["present"]
                # The parent's answer settles it, so the reason must match the value:
                # R3 Tools reject e.g. present=false with a Vision "no_visible_evidence".
                # The Vision reason is kept in the check record below.
                outcome = {"present": item["present"]}
                if ingredient_id in reasons:
                    outcome["vision_reason"] = reasons[ingredient_id]
                reasons[ingredient_id] = "parent_yes" if item["present"] else "parent_no"
            checks.append(
                {
                    "ingredient_id": ingredient_id,
                    **({"name": names[ingredient_id]} if names.get(ingredient_id) else {}),
                    **outcome,
                    "confirmed_by": answer["confirmed_by"],
                    "confirmed_at": answer["confirmed_at"],
                }
            )
        return {
            "stage": "confirm_ingredients",
            "presence": presence,
            "presence_reason": reasons,
            "without_ingredient_ids": without,
            "ingredient_checks": checks,
            "final_confirm_used": state.get("final_confirm_used", False) or decision["final"],
            "fridge_stock": None,
            "fridge_decision": {"action": "done"},
        }

    def route(state: FridgeCheckState) -> str:
        action = state["fridge_decision"]["action"]
        if action in ("photo", "retake"):
            return "request_fridge_photo"
        if action == "ask":
            return "confirm_ingredients"
        return exit_to

    for name, node in [
        ("fridge_start", fridge_start),
        ("request_fridge_photo", request_fridge_photo),
        ("inspect_fridge_photo", inspect_fridge_photo),
        ("decide_fridge", decide_fridge),
        ("confirm_ingredients", confirm_ingredients),
    ]:
        builder.add_node(name, node)
    targets = ["request_fridge_photo", "confirm_ingredients", exit_to]
    builder.add_conditional_edges("fridge_start", route, targets)
    builder.add_edge("request_fridge_photo", "inspect_fridge_photo")
    builder.add_edge("inspect_fridge_photo", "decide_fridge")
    builder.add_conditional_edges("decide_fridge", route, targets)
    builder.add_conditional_edges("confirm_ingredients", route, ["request_fridge_photo", exit_to])
