"""Public answer check for the MySQL resume API (R6 #98).

The resume API rebuilds the wait point from the ledger row as
``{"kind": pending_type, **pending_payload}`` and calls ``validate_answer`` right
before ``accept_job_response``. These tests call it that way, for every kind,
with the same valid answers the runner tests use.
"""

import copy
import json

import pytest
from runner_fakes import MEMBER_KINDS, WAIT_POINTS

from app.graphs.runner import (
    ALLOWED_ROLES,
    CONFIRMER_REQUIRED,
    InvalidAnswer,
    JobForbidden,
    validate_answer,
)


def ledger_pending(kind: str) -> dict:
    """What the resume API reads back: stored ``pending_type`` + JSON ``pending_payload``."""
    payload, _ = WAIT_POINTS[kind]
    stored = json.loads(json.dumps({k: v for k, v in payload.items() if k != "kind"}))
    return {"kind": kind, **stored}


@pytest.mark.parametrize("kind", sorted(ALLOWED_ROLES))
def test_valid_answer_passes_for_every_kind(kind):
    _, valid = WAIT_POINTS[kind]
    assert validate_answer(ledger_pending(kind), valid, actor_role="parent", actor_id="u1") is None


@pytest.mark.parametrize("kind", sorted(ALLOWED_ROLES))
def test_validation_does_not_change_pending_or_answer(kind):
    pending = ledger_pending(kind)
    _, valid = WAIT_POINTS[kind]
    before = copy.deepcopy((pending, valid))

    validate_answer(pending, valid, actor_role="parent", actor_id="u1")

    assert (pending, valid) == before


@pytest.mark.parametrize("kind", sorted(set(ALLOWED_ROLES) - MEMBER_KINDS))
def test_member_is_forbidden_except_meal_check_and_plate_photo(kind):
    _, valid = WAIT_POINTS[kind]
    with pytest.raises(JobForbidden):
        validate_answer(ledger_pending(kind), valid, actor_role="member", actor_id="u1")


@pytest.mark.parametrize("kind", sorted(MEMBER_KINDS))
def test_member_may_answer_meal_check_and_plate_photo(kind):
    _, valid = WAIT_POINTS[kind]
    validate_answer(ledger_pending(kind), valid, actor_role="member", actor_id="u1")


@pytest.mark.parametrize("role", ["owner", "", None])
def test_unknown_role_is_forbidden(role):
    _, valid = WAIT_POINTS["approve_plan"]
    with pytest.raises(JobForbidden):
        validate_answer(ledger_pending("approve_plan"), valid, actor_role=role)


def test_role_is_checked_before_the_answer_shape():
    # A member's malformed answer is a 403, not a 422: no hint about the shape.
    with pytest.raises(JobForbidden):
        validate_answer(ledger_pending("approve_plan"), {"bad": 1}, actor_role="member")


@pytest.mark.parametrize("kind", sorted(ALLOWED_ROLES))
@pytest.mark.parametrize("server_key", ["confirmed_by", "confirmed_at"])
def test_client_cannot_send_server_keys(kind, server_key):
    _, valid = WAIT_POINTS[kind]
    forged = {**valid, server_key: {"role": "parent", "id": "someone-else"}}
    with pytest.raises(InvalidAnswer, match="set by the server"):
        validate_answer(ledger_pending(kind), forged, actor_role="parent", actor_id="u1")


@pytest.mark.parametrize("kind", sorted(CONFIRMER_REQUIRED))
@pytest.mark.parametrize("actor_id", [None, "", "  "])
def test_confirmation_records_need_a_confirmer_id(kind, actor_id):
    _, valid = WAIT_POINTS[kind]
    with pytest.raises(InvalidAnswer, match="confirmer ID"):
        validate_answer(ledger_pending(kind), valid, actor_role="parent", actor_id=actor_id)


@pytest.mark.parametrize("kind", sorted(set(ALLOWED_ROLES) - CONFIRMER_REQUIRED))
def test_other_kinds_do_not_need_a_confirmer_id(kind):
    _, valid = WAIT_POINTS[kind]
    validate_answer(ledger_pending(kind), valid, actor_role="parent")


@pytest.mark.parametrize(
    "pending",
    [
        {},
        {"kind": None},
        {"kind": "choose_followups"},  # removed in #143: not a wait point
        {"kind": "no_such_kind"},
        None,
        ["approve_plan"],
    ],
)
def test_unknown_or_missing_kind_is_invalid(pending):
    with pytest.raises(InvalidAnswer, match="kind"):
        validate_answer(pending, {"approved": True}, actor_role="parent", actor_id="u1")


@pytest.mark.parametrize(
    ("kind", "bad"),
    [
        ("approve_plan", {"approved": "yes"}),
        ("approve_plan", ["approved"]),
        ("choose_menu", {"candidate_id": "not-offered"}),
        ("choose_menu", {"candidate_id": "C001", "cannot_cook": True}),
        ("confirm_meal", {"ate": 1}),
        ("confirm_taste", {"tasted_knowingly": None}),
        ("submit_plate_image", {"image_id": ""}),
        ("submit_fridge_image", {"image_id": None}),
        ("choose_alternative", {"option_id": "not-offered"}),
    ],
)
def test_bad_answers_are_invalid(kind, bad):
    with pytest.raises(InvalidAnswer):
        validate_answer(ledger_pending(kind), bad, actor_role="parent", actor_id="u1")
