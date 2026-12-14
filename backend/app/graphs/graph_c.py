"""Graph C: NEIS or schedule photo, parent confirmation, then idempotent save."""

import logging
from datetime import date
from typing import Any, Literal, Protocol

from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt
from pydantic import BaseModel, ConfigDict

from app.graphs.state import CommonState
from app.planning.school_meal import (
    draft_from_neis,
    draft_from_schedule_vision,
    rows_from_confirmation,
)

logger = logging.getLogger(__name__)


class SchoolMealTools(Protocol):
    """R6 tools scoped to the current household and job by the Worker factory."""

    def fetch_neis_meals(self, source_id: str, start: str, end: str) -> dict[str, Any]:
        """Return ok with rows, cached with an exact confirmed match, or unavailable."""
        ...

    def check_schedule_quality(self, image_id: str) -> dict[str, Any]:
        """Raise for IDs outside this household, job or purpose; return quality only."""
        ...

    def recognize_schedule(self, image_id: str) -> dict[str, Any]:
        """Return the R1 Vision result, raising ValueError for unusable output."""
        ...

    def save_school_meals(
        self,
        source_id: str,
        rows: list[dict[str, Any]],
        job_id: str,
        *,
        cleanup_image_ids: list[str] | None = None,
    ) -> int:
        """Return applied rows and queue any photo cleanup in the save transaction."""
        ...

    def enqueue_schedule_photo_cleanup(self, image_ids: list[str]) -> None:
        """Queue cleanup after terminal unreadable, without saving meal rows."""
        ...


class SchoolMealState(CommonState, total=False):
    source_type: Literal["neis", "photo"]
    source_id: str
    start: str
    end: str
    image_id: str
    image_ids: list[str]
    attempts: int
    issues: list[Any]
    draft: dict[str, Any]
    rows: list[dict[str, Any]]


class SchedulePeriod(BaseModel):
    model_config = ConfigDict(strict=True)

    year: int | None
    month: int | None


class ScheduleMenu(BaseModel):
    model_config = ConfigDict(strict=True)

    name: str
    allergy_marking_raw: str | None


class ScheduleCell(BaseModel):
    model_config = ConfigDict(strict=True)

    cell_id: str
    region: str | None = None
    day: int | None
    meal_label: str | None
    menus: list[ScheduleMenu] | None
    status: Literal["read", "needs_review"]
    reason_codes: list[str]


class ScheduleIssue(BaseModel):
    reason_code: Literal["period_unknown", "cropped", "small_text", "blur", "glare", "not_target"]
    region: str | None


class ScheduleVision(BaseModel):
    period: SchedulePeriod
    cells: list[ScheduleCell]
    image_issues: list[ScheduleIssue]


def schedule_answer_rows(
    answer: dict[str, Any], pending: dict[str, Any], *, source_id: str
) -> list[dict[str, Any]]:
    """Validate response structure and reuse R3's canonical stored-row validation."""
    cells, ranges = answer.get("cells"), answer.get("ranges")
    for items, key, known in (
        (cells, "cell_id", {cell["cell_id"] for cell in pending["cells"]}),
        (
            ranges,
            "issue_id",
            {issue["issue_id"] for issue in pending["image_issues"] if "issue_id" in issue},
        ),
    ):
        if not isinstance(items, list) or any(not isinstance(item, dict) for item in items):
            raise ValueError(f"{key} entries must be objects in an array")
        ids = [item.get(key) for item in items if key in item or key == "issue_id"]
        if any(not isinstance(value, str) or value not in known for value in ids):
            raise ValueError(f"{key} must identify an entry in the current confirmation")
        if len(set(ids)) != len(ids):
            raise ValueError(f"duplicate {key}")
    if any(type(item.get("resolved")) is not bool for item in ranges):
        raise ValueError("ranges require a boolean resolved value")
    for cell in cells:
        if "confirmed_empty" in cell and cell["confirmed_empty"] is not True:
            raise ValueError("confirmed_empty must be true when supplied")
        if not isinstance(cell.get("meal"), str):
            raise ValueError("confirmed cell requires a known meal")

    rows = rows_from_confirmation(answer, source_id=source_id)
    if pending["source_type"] == "neis":
        if any(not pending["start"] <= row["date"] <= pending["end"] for row in rows):
            raise ValueError("confirmed dates must be inside the NEIS lookup range")
        by_id = {cell["cell_id"]: cell for cell in pending["cells"]}
        by_date = {(cell["date"], cell["meal"]): cell for cell in pending["cells"]}
        for cell, row in zip(cells, rows, strict=True):
            original = by_id.get(cell.get("cell_id")) or by_date.get((row["date"], row["meal"]))
            known = {
                menu["name"].strip()
                for menu in (original or {}).get("menus") or []
                if isinstance(menu.get("name"), str) and menu["allergy_numbers"] is not None
            }
            for item in row["items"]:
                if item["menu"] not in known:
                    item["allergy_numbers"] = None
    else:
        period = SchedulePeriod.model_validate(answer.get("period"))
        if period.year is not None and period.month is not None:
            date(period.year, period.month, 1)
            # A photo may span several months. The supplied period is used to
            # resolve unknown dates, while each saved row has an explicit date.
        if not pending["standard_numbers_confirmed"]:
            for row in rows:
                for item in row["items"]:
                    item["allergy_numbers"] = None
    return rows


def _confirmation_complete(
    answer: dict[str, Any], pending: dict[str, Any], rows: list[dict[str, Any]]
) -> bool:
    if not rows:
        return False
    if pending["source_type"] == "photo":
        period = SchedulePeriod.model_validate(answer["period"])
        if (period.year is None or period.month is None) and len(
            {row["date"][:7] for row in rows}
        ) < 2:
            return False
    answered_cells = {cell.get("cell_id") for cell in answer["cells"]}
    answered_keys = {(row["date"], row["meal"]) for row in rows}
    if any(
        cell["cell_id"] not in answered_cells
        and (cell["needs_review"] or (cell["date"], cell["meal"]) not in answered_keys)
        for cell in pending["cells"]
    ):
        return False
    required_ranges = {
        issue["issue_id"] for issue in pending["image_issues"] if "issue_id" in issue
    }
    return required_ranges == {item["issue_id"] for item in answer["ranges"] if item["resolved"]}


def build_graph_c(tools: SchoolMealTools, checkpointer):
    def start(state: SchoolMealState) -> dict[str, Any]:
        if not isinstance(state.get("source_id"), str) or not state["source_id"].strip():
            raise ValueError("source_id is required")
        if state.get("source_type") not in ("neis", "photo"):
            raise ValueError("source_type must be neis or photo")
        return {
            "stage": "source",
            "image_ids": [],
            "attempts": 0,
            "issues": [],
            "draft": {},
            "rows": [],
            "result": None,
        }

    def lookup(state: SchoolMealState) -> dict[str, Any]:
        start, end = (date.fromisoformat(state[key]).isoformat() for key in ("start", "end"))
        if start > end:
            raise ValueError("start must be no later than end")
        response = tools.fetch_neis_meals(state["source_id"], start, end)
        status = response["status"]
        update = {"stage": "fetch_neis_meals", "start": start, "end": end}
        if status in ("cached", "unavailable"):
            return {**update, "result": {"status": "approved", "lookup_status": status}}
        if status != "ok" or not isinstance(response.get("rows"), list):
            raise ValueError("invalid NEIS lookup response")
        rows = response["rows"]
        if any(
            not isinstance(row, dict) or row.get("source_id") != state["source_id"] for row in rows
        ):
            raise ValueError("NEIS row belongs to a different source")
        if not rows:
            return {**update, "result": {"status": "approved", "lookup_status": "no_data"}}
        return {**update, "draft": draft_from_neis(rows)}

    def request_photo(state: SchoolMealState) -> dict[str, Any]:
        answer = interrupt({"kind": "submit_schedule_image", "issues": state.get("issues", [])})
        image_id = answer.get("image_id")
        if not isinstance(image_id, str) or not image_id.strip():
            raise ValueError("image_id must be a non-empty string")
        return {"stage": "submit_schedule_image", "image_id": image_id}

    def inspect_photo(state: SchoolMealState) -> dict[str, Any]:
        image_id = state["image_id"]
        quality = tools.check_schedule_quality(image_id)
        attempts = state.get("attempts", 0) + 1
        update = {
            "stage": "inspect_schedule_image",
            "attempts": attempts,
            "image_ids": list(dict.fromkeys([*state.get("image_ids", []), image_id])),
        }
        if quality.get("ok") is not True:
            return {**update, "issues": quality.get("issues") or ["schedule_unreadable"]}
        try:
            vision = ScheduleVision.model_validate(tools.recognize_schedule(image_id))
        except ValueError:
            return {**update, "issues": ["schedule_unreadable"]}
        draft = draft_from_schedule_vision(vision.model_dump())
        for cell, original in zip(draft["cells"], vision.cells, strict=True):
            cell["region"] = original.region
        if draft["not_target"] or not (
            draft["cells"] or any(i["reason_code"] == "cropped" for i in draft["image_issues"])
        ):
            return {
                **update,
                "issues": ["not_target" if draft["not_target"] else "schedule_unreadable"],
            }
        return {**update, "draft": draft, "issues": []}

    def confirm(state: SchoolMealState) -> dict[str, Any]:
        draft = state["draft"]
        cells = [
            {
                **cell,
                "cell_id": f"cell-{index}",
                "needs_review": cell["needs_review"] or not cell["menus"],
            }
            for index, cell in enumerate(draft["cells"], start=1)
        ]
        issues = [
            {**issue, "issue_id": f"range-{index}"} if issue["reason_code"] == "cropped" else issue
            for index, issue in enumerate(draft["image_issues"], start=1)
        ]
        pending = {
            **draft,
            "kind": "confirm_schedule_cells",
            "source_type": state["source_type"],
            "source_id": state["source_id"],
            "cells": cells,
            "image_issues": issues,
        }
        if state["source_type"] == "neis":
            pending.update(start=state["start"], end=state["end"])
        answer = interrupt(pending)
        rows = schedule_answer_rows(answer, pending, source_id=state["source_id"])
        if not _confirmation_complete(answer, pending, rows):
            return {
                "stage": "confirm_schedule_cells",
                "result": {
                    "status": "held",
                    "reason": "needs_confirmation",
                    "retained_image_ids": state.get("image_ids", []),
                },
            }
        return {"stage": "confirm_schedule_cells", "rows": rows}

    def unreadable(state: SchoolMealState) -> dict[str, Any]:
        image_ids = state.get("image_ids", [])
        cleanup = {}
        if image_ids:
            try:
                tools.enqueue_schedule_photo_cleanup(image_ids)
            except Exception as exc:
                logger.warning(
                    "Schedule photo reservation deferred job_id=%s exception_type=%s",
                    state.get("job_id"),
                    type(exc).__name__,
                )
                cleanup["cleanup_status"] = "deferred"
            else:
                cleanup["cleanup_status"] = "queued"
        return {
            "stage": "inspect_schedule_image",
            "result": {
                "status": "held",
                "reason": "schedule_unreadable",
                "cleanup_pending_image_ids": image_ids,
                **cleanup,
            },
        }

    def save(state: SchoolMealState) -> dict[str, Any]:
        rows = state["rows"]
        image_ids = state.get("image_ids", [])
        saved_count = tools.save_school_meals(
            state["source_id"], rows, state["job_id"], cleanup_image_ids=image_ids
        )
        if type(saved_count) is not int or not 0 <= saved_count <= len(rows):
            raise ValueError("School meal save must return the number of applied rows")
        return {
            "stage": "save_school_meals",
            "result": {
                "status": "approved",
                "saved_count": saved_count,
                "cleanup_pending_image_ids": image_ids,
                **({"cleanup_status": "queued"} if image_ids else {}),
            },
        }

    def after_photo(state: SchoolMealState) -> str:
        if state.get("draft"):
            return "confirm"
        return "unreadable" if state["attempts"] >= 3 else "request_photo"

    def after_start(state: SchoolMealState) -> str:
        if state["source_type"] == "neis":
            return "lookup"
        return "inspect_photo" if state.get("image_id") else "request_photo"

    graph = StateGraph(SchoolMealState)
    for node in (start, lookup, request_photo, inspect_photo, confirm, unreadable, save):
        graph.add_node(node.__name__, node)
    graph.add_edge(START, "start")
    graph.add_conditional_edges("start", after_start, ["lookup", "inspect_photo", "request_photo"])
    graph.add_conditional_edges(
        "lookup", lambda state: END if state.get("result") else "confirm", [END, "confirm"]
    )
    graph.add_edge("request_photo", "inspect_photo")
    graph.add_conditional_edges(
        "inspect_photo", after_photo, ["confirm", "unreadable", "request_photo"]
    )
    graph.add_conditional_edges(
        "confirm", lambda state: END if state.get("result") else "save", [END, "save"]
    )
    graph.add_edge("save", END)
    graph.add_edge("unreadable", END)
    return graph.compile(checkpointer=checkpointer)
