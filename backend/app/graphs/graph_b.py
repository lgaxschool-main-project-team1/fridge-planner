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
  one. A quality tool error uses a retake and a Vision error leaves the hint
  ``indeterminate``.
- The plate state is a hint shown on the taste screen; ``indeterminate`` asks
  nothing. ``None`` means there is no photo (skipped, rejected or out of tries).
- No answer before the deadline is handled outside the graph; silence is never
  turned into "not eaten". B1 ``confirm_meal`` -> ``expired`` (R6 writes one
  ``unconfirmed`` row only if the record key has no row, in the expiry
  transaction). B2/B5 come after ``ate: true`` -> ``GraphRunner.close_on_deadline``
  records the eaten dinner (no photo, taste unconfirmed) and ends
  ``done(approved)`` (#87, #122). Late responses get DEADLINE_PASSED; any
  correction uses a new B job.

Start input (R6 #87): the server assigns ``plan_id`` on approval and builds B's
``plan``, ``child_id`` and ``meal_date`` from that stored plan. B needs the plan
ID and menu name. Missing ``food_groups`` leaves the list empty.

A plan approved before the household started its challenge has no
``challenge_vegetable`` (#452). After ``ate: true`` the graph asks the
``load_current_challenge`` Tool once for the challenge running on ``meal_date``.
Only when that vegetable is one of the approved plan's ingredients
(``ingredient_id``) is it copied into the graph's ``plan``, so the taste
question, the record's ``vegetable`` and the deadline record all use it. A
vegetable already in the plan is never replaced; no match or a Tool error keeps
the old behaviour (no taste question). The production adapters are separate from
this graph.
"""

import logging
import math
from collections.abc import Mapping
from datetime import date
from typing import Any, Protocol

from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt

from app.graphs.state import CommonState
from app.planning.meal_records import build_meal_record
from app.tools.errors import PlateCleanupNotQueued

logger = logging.getLogger(__name__)

# 1 first photo + 2 retakes (CLAUDE.md "재촬영 최대 2회").
MAX_PLATE_PHOTOS = 3
# R1 ``plate_vision.md`` ``remaining_state`` values (2026-12-01 decision, #153).
# Anything else, including the old names, becomes ``indeterminate``.
PLATE_STATES = frozenset({"unchanged", "reduced", "almost_none", "indeterminate"})
# Waits after B1 ``ate: true``: a passed deadline records the dinner and ends
# ``done(approved)`` instead of ``expired`` (state.md section 5, #87).
DEADLINE_DONE_KINDS = frozenset({"submit_plate_image", "confirm_taste"})


class MealRecordTools(Protocol):
    """R6/R1 tools scoped to the current household and job by the Worker factory."""

    def check_plate_photo(self, image_id: str) -> dict[str, Any]:
        """Return quality and face status; raise PermissionError for an out-of-scope image."""
        ...

    def enqueue_rejected_plate_cleanup(self, image_id: str) -> dict[str, Any]:
        """Queue deletion of a rejected photo, after checking its scope."""
        ...

    def read_plate_state(self, image_id: str, menu_name: str) -> dict[str, Any]:
        """R1/R6 Vision: {"plate_state": "unchanged" | "reduced" | "almost_none"
        | "indeterminate", "calendar_crop": {"x", "y", "width", "height"} | None}.

        ``plate_state`` carries R1's ``remaining_state`` value (key unchanged, #153).

        ``calendar_crop`` is normalized to the orientation-corrected photo
        (R1 ``plate_vision.md``); ``None`` when the target plate is unclear.
        """
        ...

    def save_meal_record(
        self,
        record: dict[str, Any],
        job_id: str,
        *,
        photo_cleanup: dict[str, dict[str, float] | None] | None = None,
        rejected_photo_ids: frozenset[str] = frozenset(),
    ) -> dict[str, Any]:
        """Return the stored row, including the revision assigned by R6.

        Store one row per ``record_key``. Replaying the same job keeps its write
        idempotent; a new job correcting the same key increments the revision.
        Queue photo cleanup in the same database transaction as the record.
        """
        ...

    def refresh_balance(self, household_id: str, child_id: str, meal_date: str) -> dict[str, Any]:
        """R6 loads records, R3 ``weekly_balance`` counts them (recorded meals only)."""
        ...

    def load_current_challenge(self, meal_date: str) -> dict[str, Any] | None:
        """The household's challenge running on ``meal_date`` (#452).

        ``{"vegetable": str, "ingredient_id": str}`` or ``None`` when there is no
        challenge, it started after ``meal_date``, the parent skipped the challenge
        for the dinner job that made this plan (#233) or the vegetable is not in
        the catalog. Read only.
        """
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
    calendar_crop: dict[str, float] | None
    deferred_plate_cleanup: list[str]
    tasted_knowingly: bool | None
    record: dict[str, Any]


def _text(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def plan_with_current_challenge(
    tools: MealRecordTools, plan: dict[str, Any], meal_date: str
) -> dict[str, Any]:
    """Fill an empty ``challenge_vegetable`` from the challenge running now (#452).

    The vegetable is used only when the approved plan really serves it: one of
    ``plan["ingredients"]`` has its ``ingredient_id``. The menu's optional
    challenge row is not added afterwards, so a vegetable the child did not get
    is never asked about. Food groups are left unchanged.
    """
    if _text(plan.get("challenge_vegetable")):
        return plan
    try:
        current = tools.load_current_challenge(meal_date)
    except Exception as exc:
        logger.warning("Current challenge lookup failed (%s)", type(exc).__name__)
        return plan
    if not isinstance(current, dict):
        return plan
    vegetable, ingredient_id = current.get("vegetable"), current.get("ingredient_id")
    if not _text(vegetable) or not _text(ingredient_id):
        return plan
    rows = plan.get("ingredients")
    served = isinstance(rows, list) and any(
        isinstance(row, dict) and row.get("ingredient_id") == ingredient_id for row in rows
    )
    return {**plan, "challenge_vegetable": vegetable} if served else plan


CROP_KEYS = ("x", "y", "width", "height")


def valid_calendar_crop(value: Any) -> dict[str, float] | None:
    """R1 ``calendar_crop`` as plain floats, or None when it is missing or malformed.

    Same bounds as R6 ``CalendarCrop`` (#152): numbers in [0, 1], positive size,
    inside the photo. A malformed crop becomes None so R6 still deletes the
    original after the record is stored. A crop smaller than one pixel can pass
    here and still fail in R6 (pixel size is unknown to the graph).
    """
    if not isinstance(value, dict) or set(value) != set(CROP_KEYS):
        return None
    nums = [value[key] for key in CROP_KEYS]
    if not all(type(n) in (int, float) and math.isfinite(n) and 0 <= n <= 1 for n in nums):
        return None
    x, y, width, height = (float(n) for n in nums)
    if width <= 0 or height <= 0 or x + width > 1 or y + height > 1:
        return None
    return {"x": x, "y": y, "width": width, "height": height}


def meal_record_input(values: Mapping[str, Any]) -> dict[str, Any]:
    """R3 record for this job's state, without ``revision`` (R6 assigns it).

    Shared by B6 and the deadline path so both store the same shape.
    """
    plan = values["plan"]
    ate = values["ate"]
    record = build_meal_record(
        household_id=values["household_id"],
        child_id=values["child_id"],
        meal_date=date.fromisoformat(values["meal_date"]),
        plan_id=plan["plan_id"],
        ate=ate,
        vegetable=plan.get("challenge_vegetable") if ate else None,
        tasted_knowingly=values.get("tasted_knowingly"),
        food_groups=plan.get("food_groups") or (),
    )
    record.pop("revision")
    image_id = values.get("image_id")
    if ate is True and _text(image_id) and valid_calendar_crop(values.get("calendar_crop")):
        record["plate_image_id"] = image_id
    return record


def meal_record_result(
    saved: Mapping[str, Any],
    plate_state: str | None,
    balance: Any,
    *,
    deadline_passed: bool = False,
) -> dict[str, Any]:
    # ``deadline_passed`` is always present so the screen (R4) never guesses (R6 #126).
    return {
        "status": "approved",
        "record_key": saved["record_key"],
        "revision": saved["revision"],
        "meal_status": saved["status"],
        "tasted_knowingly": saved["tasted_knowingly"],
        "plate_state": plate_state,
        "balance": balance,
        "deadline_passed": deadline_passed,
    }


def _rejected_photo_ids(values: Mapping[str, Any], kept: str | None) -> frozenset[str]:
    return frozenset(
        image_id for image_id in values.get("deferred_plate_cleanup", []) if image_id != kept
    )


def _photo_cleanup_requests(
    values: Mapping[str, Any], kept: str | None
) -> dict[str, dict[str, float] | None]:
    requests: dict[str, dict[str, float] | None] = dict.fromkeys(
        values.get("deferred_plate_cleanup", [])
    )
    if _text(kept):
        requests[kept] = valid_calendar_crop(values.get("calendar_crop"))
    return requests


def deadline_record(pending_type: str, values: Mapping[str, Any]) -> dict[str, Any]:
    """What R6's expiry stores when B2 or B5 passes its deadline (#87, #122).

    B1 already answered ``ate: true``, so the dinner is recorded as eaten instead
    of being lost: no new photo, ``tasted_knowingly: null`` (not a taste).
    A photo that already passed B3 is returned as ``plate_image_id`` with its
    ``calendar_crop`` so the expiry job can delete the original and keep only the
    calendar crop (#153).
    """
    if pending_type not in DEADLINE_DONE_KINDS:
        raise ValueError(f"{pending_type} has no deadline record")
    if values.get("ate") is not True:
        raise ValueError("deadline record needs ate: true from B1")
    kept = values.get("image_id") if pending_type == "confirm_taste" else None
    record = meal_record_input({**values, "tasted_knowingly": None, "image_id": kept})
    return {
        "record": record,
        "plate_image_id": kept if _text(kept) else None,
        "plate_state": values.get("plate_state") if pending_type == "confirm_taste" else None,
        "calendar_crop": (
            valid_calendar_crop(values.get("calendar_crop")) if _text(kept) else None
        ),
        "photo_cleanup": _photo_cleanup_requests(values, kept),
        "rejected_photo_ids": _rejected_photo_ids(values, kept),
    }


def build_graph_b(tools: MealRecordTools, checkpointer):
    if checkpointer is None:
        raise ValueError("graph B needs a checkpointer to wait for the parent")

    def start(state: MealRecordState) -> dict[str, Any]:
        plan = state.get("plan")
        if not isinstance(plan, dict) or (
            plan.get("status") != "approved"
            and not (plan.get("status") == "substitute" and plan.get("accepted") is True)
        ):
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
            "calendar_crop": None,
            "deferred_plate_cleanup": [],
            "tasted_knowingly": None,
            "hold_reason": None,
            "result": None,
        }

    def confirm_meal(state: MealRecordState) -> dict[str, Any]:
        menu = state["plan"]["menu"]
        answer = interrupt({"kind": "confirm_meal", "menu": {"name": menu["name"]}})
        update: dict[str, Any] = {"stage": "confirm_meal", "ate": answer["ate"]}
        if answer["ate"] is True:
            # Read after the answer so this runs once, in the run that ends the node (#452).
            plan = plan_with_current_challenge(tools, state["plan"], state["meal_date"])
            if plan is not state["plan"]:
                update["plan"] = plan
        return update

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
            return {**update, "image_id": None, "issues": ["check_failed"], "calendar_crop": None}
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
                tools.enqueue_rejected_plate_cleanup(image_id)
            except PlateCleanupNotQueued:
                deferred = state.get("deferred_plate_cleanup", [])
                update["deferred_plate_cleanup"] = list(dict.fromkeys([*deferred, image_id]))
                logger.warning("Rejected plate cleanup retained for meal record completion")
            except Exception as exc:
                logger.warning("Plate image cleanup deferred (%s)", type(exc).__name__)
            return {**update, "image_id": None, "issues": issues, "calendar_crop": None}
        try:
            result = tools.read_plate_state(image_id, state["plan"]["menu"]["name"])
        except Exception as exc:
            logger.warning("Plate state lookup failed (%s)", type(exc).__name__)
            result = {}
        result = result if isinstance(result, dict) else {}
        plate_state = result.get("plate_state")
        if not isinstance(plate_state, str) or plate_state not in PLATE_STATES:
            plate_state = "indeterminate"
        return {
            **update,
            "issues": [],
            "plate_state": plate_state,
            "calendar_crop": valid_calendar_crop(result.get("calendar_crop")),
        }

    def confirm_taste(state: MealRecordState) -> dict[str, Any]:
        answer = interrupt(
            {
                "kind": "confirm_taste",
                "vegetable": state["plan"]["challenge_vegetable"],
                # Hint only; "indeterminate" is shown as "사진으로 판단하기 어려워요" (R4),
                # None means no photo.
                "plate_state": state.get("plate_state"),
            }
        )
        return {"stage": "confirm_taste", "tasted_knowingly": answer["tasted_knowingly"]}

    def save_record(state: MealRecordState) -> dict[str, Any]:
        kept = state.get("image_id")
        saved = tools.save_meal_record(
            meal_record_input(state),
            state["job_id"],
            photo_cleanup=_photo_cleanup_requests(state, kept),
            rejected_photo_ids=_rejected_photo_ids(state, kept),
        )
        return {"stage": "save_meal_record", "record": saved}

    def refresh(state: MealRecordState) -> dict[str, Any]:
        record = state["record"]
        balance = tools.refresh_balance(state["household_id"], state["child_id"], record["date"])
        return {
            "stage": "refresh_balance",
            "result": meal_record_result(record, state.get("plate_state"), balance),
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
