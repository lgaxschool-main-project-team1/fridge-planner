from typing import Any

from app.graphs.runner import InMemoryJobLedger, JobRecord

# Ledger format is owned by R2 (docs/contracts/state.md), API format by R6
# (docs/08_API명세.md). This module is the only place that converts between them.
JobSummary = dict[str, Any]

_STATUS_BY_LEDGER_STATE = {
    "queued": "queued",
    "running": "running",
    "resuming": "running",
    "waiting": "needs_input",
    "done": "completed",
    "failed": "failed",
    "expired": "expired",
}


def to_api_status(ledger_status: str) -> str:
    return _STATUS_BY_LEDGER_STATE[ledger_status]


def ledger_statuses(public_status: str) -> tuple[str, ...]:
    return tuple(
        state for state, public in _STATUS_BY_LEDGER_STATE.items() if public == public_status
    )


_MEMBER_ISSUES = {
    "appliance_unavailable": "필요한 가전이 없어요.",
    "challenge_unavailable": "사용할 수 있는 도전 채소가 없어요.",
    "meal_overlap": "오늘 점심 급식과 겹쳐요.",
    "menu_unavailable": "이 메뉴를 사용할 수 없어요.",
}
_MEMBER_LABEL_FIELDS = ("type", "ingredient_id", "product_id", "label_hash", "allowed")


def _public_issues(value: Any, *, is_parent: bool) -> list[dict[str, Any]]:
    issues = []
    for issue in value if isinstance(value, list) else []:
        if not isinstance(issue, dict) or not isinstance(code := issue.get("code"), str):
            continue
        message = issue.get("message") if is_parent else _MEMBER_ISSUES.get(code)
        if not isinstance(message, str):
            continue
        public: dict[str, Any] = {"code": code, "message": message}
        target = issue.get("target")
        if isinstance(target, dict) and isinstance(target.get("ingredient_id"), str):
            public["target"] = {"ingredient_id": target["ingredient_id"]}
        issues.append(public)
    return issues


def _public_value(value: Any, *, is_parent: bool, in_details: bool = False) -> Any:
    if isinstance(value, list):
        return [_public_value(item, is_parent=is_parent) for item in value]
    if not isinstance(value, dict):
        return value

    result = {}
    for key, item in value.items():
        if key == "confirmed_by" or (
            not is_parent and key in {"allergen", "allergens", "member_alias"}
        ):
            continue
        if not is_parent and key == "presence_reason" and item == "stock_recent":
            continue
        if in_details and key == "issues":
            result[key] = _public_issues(item, is_parent=is_parent)
        elif not is_parent and key in {"needs_confirmation", "checks"} and isinstance(item, list):
            result[key] = [
                {field: check[field] for field in _MEMBER_LABEL_FIELDS if field in check}
                for check in item
                if isinstance(check, dict) and check.get("type") == "label_unchecked"
            ]
        elif not is_parent and in_details and key == "rejected_codes" and isinstance(item, list):
            result[key] = [
                code for code in item if isinstance(code, str) and code in _MEMBER_ISSUES
            ]
        else:
            result[key] = _public_value(item, is_parent=is_parent, in_details=key == "details")
    return result


def public_job_snapshot(snapshot: JobSummary, *, is_parent: bool) -> JobSummary:
    pending = _public_value(snapshot["pending_input"], is_parent=is_parent)
    if not is_parent and isinstance(pending, dict) and pending.get("type") == "confirm_ingredients":
        pending.pop("known", None)
        pending.pop("stock_status", None)
        for item in pending.get("items") or []:
            if isinstance(item, dict):
                item.pop("stock", None)
    return {
        **snapshot,
        "pending_input": pending,
        "result": _public_value(snapshot["result"], is_parent=is_parent),
    }


def to_pending_input(job: JobRecord) -> dict[str, Any] | None:
    """Ledger ``pending["kind"]`` -> API ``pending_input.type``; other fields pass through.

    Only a ``waiting`` job can be answered. A ``resuming`` job still keeps its
    pending payload in the ledger (state.md section 5) but is shown as running,
    so it gets no ``pending_input``. A pending payload without a text ``kind``
    breaks the ledger contract; it cannot be answered either, so it also gets
    ``None`` instead of failing the read API.
    """
    if job.status != "waiting" or job.pending is None:
        return None
    pending = dict(job.pending)
    kind = pending.pop("kind", None)
    if not isinstance(kind, str) or not kind:
        return None
    # ``type`` comes last so a payload field can never overwrite it.
    return {**pending, "type": kind}


def job_to_api_summary(job: JobRecord) -> JobSummary:
    return {
        "job_id": job.job_id,
        "graph": job.graph,
        "status": to_api_status(job.status),
        "version": job.version,
        "pending_input": to_pending_input(job),
        "result_status": job.result_status,
        "result": job.result,
    }


def get_household_job_summary(
    ledger: InMemoryJobLedger,
    job_id: str,
    authorized_household_id: str,
) -> JobSummary | None:
    job = ledger.get(job_id)
    if job is None or job.household_id != authorized_household_id:
        return None
    return job_to_api_summary(job)
