"""Graph B (meal_record): after-dinner check, optional plate photo, taste, record.

Graph flow (2026-11-27 R2, R3/R6 replies in #87 and #88):

B1 [wait] ``confirm_meal``        {"ate": bool}           parent or member
B2 [wait] ``submit_plate_image``  {"image_id": str|null}  parent or member, optional
B3 R6 ``check_plate_photo``       quality + a second face check before Vision
B4 R1/R6 ``read_plate_state``     reference only, never decides taste or intake
B5 [wait] ``confirm_taste``       {"tasted_knowingly": bool}  parent only
B6 R3 ``build_meal_record`` -> R6 ``save_meal_record`` (one row per record key)
B7 R6/R3 ``refresh_balance``      weekly balance (recorded meals only)

Rules kept here (CLAUDE.md, planning doc graph B):
- Starts only from an approved graph A plan.
- ``ate: false`` skips the photo and taste questions and records ``not_eaten``.
- A face in the plate photo: the photo is deleted and Vision is never called.
- Photos are optional: after 3 tries (1 + 2 retakes) the graph goes on without
  one. A quality tool error uses a retake and a Vision error leaves the hint unknown.
- The plate state is a hint shown on the taste screen; "unknown" asks nothing.
- No answer before the deadline is handled by the ledger (``expired``); the
  graph never turns silence into "not eaten". R6's #87 server contract writes one
  ``unconfirmed`` row only if the record key has no row, in the expiry transaction.
  Late responses get DEADLINE_PASSED; any correction uses a new B job.

Start input (R6 #87): the server assigns ``plan_id`` on approval and builds B's
``plan``, ``child_id`` and ``meal_date`` from that stored plan. B needs the plan
ID and menu name. Missing ``food_groups`` leaves the list empty and a missing
``challenge_vegetable`` skips the taste question. The production adapters are
separate from this graph.
"""

import logging
from datetime import date
from typing import Any, Protocol

from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt

from app.graphs.state import CommonState
from app.r3.meal_records import build_meal_record

logger = logging.getLogger(__name__)

# 1 first photo + 2 retakes (CLAUDE.md "재촬영 최대 2회").
MAX_PLATE_PHOTOS = 3
PLATE_STATES = frozenset({"as_is", "reduced", "almost_gone", "unknown"})


class MealRecordTools(Protocol):
    """R6/R1 tools scoped to the current household and job by the Worker factory."""

    def check_plate_photo(self, image_id: str) -> dict[str, Any]:
        """Return quality and face status; raise PermissionError for an out-of-scope image."""
        ...

    def delete_plate_image(self, image_id: str) -> dict[str, Any]:
        """Verify the household, job and image purpose, then delete idempotently."""
        ...

    def read_plate_state(self, image_id: str, menu_name: str) -> dict[str, Any]:
        """R1/R6 Vision: {"plate_state": "as_is" | "reduced" | "almost_gone" | "unknown"}."""
        ...

    def save_meal_record(self, record: dict[str, Any], job_id: str) -> dict[str, Any]:
        """Return the stored row, including the revision assigned by R6.

        Store one row per ``record_key``. Replaying the same job keeps its write
        idempotent; a new job correcting the same key increments the revision.
        """
        ...

    def refresh_balance(self, household_id: str, child_id: str, meal_date: str) -> dict[str, Any]:
        """R6 loads records, R3 ``weekly_balance`` counts them (recorded meals only)."""
        ...


class MealRecordState(CommonState, total=False):
    # Input (Worker request payload, from the approved graph A job).
    child_id: str
    meal_date: str
    plan: dict[str, Any]
    # Answers and checks.
    ate: bool
    attempts: int
    issues: list[str]
    image_id: str | None
    plate_state: str | None
    tasted_knowingly: bool | None
    record: dict[str, Any]


def _text(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def build_graph_b(tools: MealRecordTools, checkpointer):
    if checkpointer is None:
        raise ValueError("graph B needs a checkpointer to wait for the parent")

    def start(state: MealRecordState) -> dict[str, Any]:
        plan = state.get("plan")
        if not isinstance(plan, dict) or plan.get("status") != "approved":
            raise ValueError("graph B starts only from an approved dinner plan")
        if not _text(plan.get("plan_id")) or not _text((plan.get("menu") or {}).get("name")):
            raise ValueError("plan_id and menu name are required")
        if not _text(state.get("child_id")):
            raise ValueError("child_id is required")
        date.fromisoformat(state["meal_date"])
        return {
            "stage": "start",
            "attempts": 0,
            "issues": [],
            "image_id": None,
            "plate_state": None,
            "tasted_knowingly": None,
            "hold_reason": None,
            "result": None,
        }

    def confirm_meal(state: MealRecordState) -> dict[str, Any]:
        menu = state["plan"]["menu"]
        answer = interrupt({"kind": "confirm_meal", "menu": {"name": menu["name"]}})
        return {"stage": "confirm_meal", "ate": answer["ate"]}

    def request_plate_photo(state: MealRecordState) -> dict[str, Any]:
        answer = interrupt(
            {
                "kind": "submit_plate_image",
                "optional": True,
                "issues": state.get("issues", []),
                "attempts_left": MAX_PLATE_PHOTOS - state.get("attempts", 0),
            }
        )
        return {"stage": "submit_plate_image", "image_id": answer["image_id"]}

    def inspect_plate_photo(state: MealRecordState) -> dict[str, Any]:
        image_id = state["image_id"]
        attempts = state.get("attempts", 0) + 1
        update: dict[str, Any] = {"stage": "inspect_plate_photo", "attempts": attempts}
        try:
            check = tools.check_plate_photo(image_id)
            if (
                not isinstance(check, dict)
                or type(check.get("ok")) is not bool
                or type(check.get("face_detected")) is not bool
            ):
                raise ValueError("invalid plate photo check")
        except PermissionError:
            # A reference outside this job must never be sent to deletion or Vision.
            return {**update, "image_id": None, "issues": ["check_failed"]}
        except Exception as exc:
            logger.warning("Plate photo check failed (%s)", type(exc).__name__)
            check = {"ok": False, "issues": ["check_failed"], "face_detected": False}

        if check.get("face_detected") is True or check.get("ok") is not True:
            issues = check.get("issues")
            if check["face_detected"]:
                issues = ["face_detected"]
            elif not isinstance(issues, list) or not issues or not all(_text(i) for i in issues):
                issues = ["plate_unreadable"]
            # A rejected photo is not kept; a face photo never reaches Vision.
            try:
                tools.delete_plate_image(image_id)
            except Exception as exc:
                logger.warning("Plate image cleanup deferred (%s)", type(exc).__name__)
            return {**update, "image_id": None, "issues": issues}
        try:
            result = tools.read_plate_state(image_id, state["plan"]["menu"]["name"])
        except Exception as exc:
            logger.warning("Plate state lookup failed (%s)", type(exc).__name__)
            result = {}
        plate_state = result.get("plate_state") if isinstance(result, dict) else None
        if not isinstance(plate_state, str) or plate_state not in PLATE_STATES:
            plate_state = "unknown"
        return {**update, "issues": [], "plate_state": plate_state}

    def confirm_taste(state: MealRecordState) -> dict[str, Any]:
        answer = interrupt(
            {
                "kind": "confirm_taste",
                "vegetable": state["plan"]["challenge_vegetable"],
                # Hint only; "unknown" is shown as "사진으로 판단하기 어려워요" (R4).
                "plate_state": state.get("plate_state"),
            }
        )
        return {"stage": "confirm_taste", "tasted_knowingly": answer["tasted_knowingly"]}

    def save_record(state: MealRecordState) -> dict[str, Any]:
        plan = state["plan"]
        record = build_meal_record(
            household_id=state["household_id"],
            child_id=state["child_id"],
            meal_date=date.fromisoformat(state["meal_date"]),
            plan_id=plan["plan_id"],
            ate=state["ate"],
            vegetable=plan.get("challenge_vegetable") if state["ate"] else None,
            tasted_knowingly=state.get("tasted_knowingly"),
            food_groups=plan.get("food_groups") or (),
        )
        record.pop("revision")
        saved = tools.save_meal_record(record, state["job_id"])
        return {"stage": "save_meal_record", "record": saved}

    def refresh(state: MealRecordState) -> dict[str, Any]:
        record = state["record"]
        balance = tools.refresh_balance(state["household_id"], state["child_id"], record["date"])
        return {
            "stage": "refresh_balance",
            "result": {
                "status": "approved",
                "record_key": record["record_key"],
                "revision": record["revision"],
                "meal_status": record["status"],
                "tasted_knowingly": record["tasted_knowingly"],
                "plate_state": state.get("plate_state"),
                "balance": balance,
            },
        }

    def needs_taste(state: MealRecordState) -> bool:
        return state["ate"] is True and _text(state["plan"].get("challenge_vegetable"))

    def after_meal(state: MealRecordState) -> str:
        return "request_plate_photo" if state["ate"] else "save_record"

    def after_taste_inputs(state: MealRecordState) -> str:
        return "confirm_taste" if needs_taste(state) else "save_record"

    def after_photo_answer(state: MealRecordState) -> str:
        return "inspect_plate_photo" if state.get("image_id") else after_taste_inputs(state)

    def after_inspect(state: MealRecordState) -> str:
        if state.get("issues") and state["attempts"] < MAX_PLATE_PHOTOS:
            return "request_plate_photo"
        # Passed, or out of tries: go on without a photo (never held).
        return after_taste_inputs(state)

    graph = StateGraph(MealRecordState)
    nodes = (
        start,
        confirm_meal,
        request_plate_photo,
        inspect_plate_photo,
        confirm_taste,
        save_record,
        refresh,
    )
    for node in nodes:
        graph.add_node(node.__name__, node)
    graph.add_edge(START, "start")
    graph.add_edge("start", "confirm_meal")
    graph.add_conditional_edges("confirm_meal", after_meal, ["request_plate_photo", "save_record"])
    graph.add_conditional_edges(
        "request_plate_photo",
        after_photo_answer,
        ["inspect_plate_photo", "confirm_taste", "save_record"],
    )
    graph.add_conditional_edges(
        "inspect_plate_photo",
        after_inspect,
        ["request_plate_photo", "confirm_taste", "save_record"],
    )
    graph.add_edge("confirm_taste", "save_record")
    graph.add_edge("save_record", "refresh")
    graph.add_edge("refresh", END)
    return graph.compile(checkpointer=checkpointer)
