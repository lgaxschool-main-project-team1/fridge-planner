import json
from datetime import datetime, timedelta, timezone
from unittest.mock import Mock
from uuid import UUID

import pytest

from app.graphs.runner import JobForbidden
from app.jobs import resume

JOB_ID = "00000000-0000-4000-8000-000000000001"
NOW = datetime(2026, 12, 7, 12, tzinfo=timezone(timedelta(hours=9)))
NOW_UTC = datetime(2026, 12, 7, 3)


@pytest.fixture
def job_store(monkeypatch):
    connection = Mock()
    claim = Mock(side_effect=lambda cursor, scope, request_hash: (request_hash, None))
    accept = Mock(return_value=True)
    save = Mock()
    monkeypatch.setattr(resume, "claim_request_key", claim)
    monkeypatch.setattr(resume, "accept_job_response", accept)
    monkeypatch.setattr(resume, "save_request_result", save)
    return connection, claim, accept, save


def request_resume(connection, *, confirmation="confirm_meal"):
    return resume.resume_job_once(
        connection,
        household_id="test-household",
        job_id=JOB_ID,
        actor_id="test-user",
        idempotency_key=UUID(int=1),
        expected_version=3,
        confirmation_type=confirmation,
        data={"ate": True} if confirmation == "confirm_meal" else {"tasted_knowingly": True},
        request_time=NOW,
    )


@pytest.mark.parametrize(
    ("status", "version", "deadline", "expected"),
    [
        ("waiting", 3, NOW_UTC, resume.ResumeDeadlinePassed),
        ("expired", 4, NOW_UTC, resume.ResumeDeadlinePassed),
        ("expired", 4, None, resume.ResumeDeadlinePassed),
        ("done", 4, NOW_UTC, resume.ResumeVersionConflict),
        ("waiting", 4, None, resume.ResumeVersionConflict),
    ],
)
def test_late_and_stale_responses_do_not_accept_or_commit(
    job_store, status, version, deadline, expected
):
    connection, _, accept, save = job_store
    connection.cursor.return_value.fetchone.side_effect = [
        ("parent",),
        ("meal_record", status, version, "confirm_meal", "{}", deadline),
    ]

    with pytest.raises(expected):
        request_resume(connection)

    accept.assert_not_called()
    save.assert_not_called()
    connection.rollback.assert_called_once()
    connection.commit.assert_not_called()


def test_active_member_cannot_answer_parent_taste_confirmation(job_store):
    connection, _, accept, save = job_store
    connection.cursor.return_value.fetchone.side_effect = [
        ("member",),
        ("meal_record", "waiting", 3, "confirm_taste", "{}", None),
    ]

    with pytest.raises(JobForbidden):
        request_resume(connection, confirmation="confirm_taste")

    accept.assert_not_called()
    save.assert_not_called()
    connection.rollback.assert_called_once()


def test_active_member_can_answer_meal_confirmation(job_store):
    connection, _, accept, save = job_store
    connection.cursor.return_value.fetchone.side_effect = [
        ("member",),
        ("meal_record", "waiting", 3, "confirm_meal", "{}", None),
    ]

    snapshot, accepted = request_resume(connection)

    assert accepted is True
    assert snapshot["version"] == 4
    assert accept.call_args.kwargs["actor_role"] == "member"
    assert accept.call_args.kwargs["request_time"] == NOW
    save.assert_called_once()
    connection.commit.assert_called_once()


def test_same_request_still_replays_after_deadline(job_store):
    connection, claim, accept, save = job_store
    snapshot = {"job_id": JOB_ID, "version": 4}
    connection.cursor.return_value.fetchone.side_effect = [
        ("parent",),
        ("meal_record", "done", 5, None, None, NOW_UTC),
    ]
    claim.side_effect = lambda cursor, scope, request_hash: (request_hash, json.dumps(snapshot))

    assert request_resume(connection) == (snapshot, False)

    accept.assert_not_called()
    save.assert_not_called()
    connection.commit.assert_called_once()


def _a8_pending(product_id):
    return {
        "items": [
            {
                "ingredient_id": "soy_sauce",
                "allowed": ["label_checked_ok", "exclude", "unresolved"],
                "checks": [{"type": "label_unchecked", "product_id": product_id}],
            }
        ]
    }


def request_a8(connection, answer):
    return resume.resume_job_once(
        connection,
        household_id="test-household",
        job_id=JOB_ID,
        actor_id="test-user",
        idempotency_key=UUID(int=2),
        expected_version=3,
        confirmation_type="resolve_ingredients",
        data={"items": [answer]},
        request_time=NOW,
    )


@pytest.mark.parametrize("profile_version", [2, 3])
def test_a8_family_label_answer_saves_only_for_current_profile(
    job_store, monkeypatch, profile_version
):
    """#400: the parent's '표시 확인했어요' is stored with the answer, in one transaction."""
    connection, _, accept, save = job_store
    product = f"family:{JOB_ID}:soy_sauce:p2"
    connection.cursor.return_value.fetchone.side_effect = [
        ("parent",),
        (
            "dinner_plan",
            "waiting",
            3,
            "resolve_ingredients",
            json.dumps(_a8_pending(product)),
            None,
        ),
    ]
    monkeypatch.setattr(resume, "require_service_consent", Mock())
    record = Mock()
    monkeypatch.setattr(resume, "record_declarations", record)

    answer = {
        "ingredient_id": "soy_sauce",
        "resolution": "label_checked_ok",
        "basis": "product_label",
        "product_id": product,
        "proof_id": f"family-proof:{product}",
    }
    monkeypatch.setattr(resume, "read_profile_version", Mock(return_value=profile_version))
    if profile_version == 3:
        with pytest.raises(resume.InvalidAnswer, match="Household profile changed"):
            request_a8(connection, answer)
        accept.assert_not_called()
        record.assert_not_called()
        connection.rollback.assert_called_once()
        return

    _, accepted = request_a8(connection, answer)
    assert accepted is True
    assert record.call_args.kwargs["declarations"] == [("soy_sauce", 2)]
    assert record.call_args.kwargs["actor_id"] == "test-user"
    connection.commit.assert_called_once()


def test_a8_family_label_answer_with_a_foreign_proof_is_rejected(job_store, monkeypatch):
    connection, _, accept, save = job_store
    product = f"family:{JOB_ID}:soy_sauce:p2"
    connection.cursor.return_value.fetchone.side_effect = [
        ("parent",),
        (
            "dinner_plan",
            "waiting",
            3,
            "resolve_ingredients",
            json.dumps(_a8_pending(product)),
            None,
        ),
    ]
    monkeypatch.setattr(resume, "require_service_consent", Mock())
    record = Mock()
    monkeypatch.setattr(resume, "record_declarations", record)

    with pytest.raises(resume.InvalidAnswer):
        request_a8(
            connection,
            {
                "ingredient_id": "soy_sauce",
                "resolution": "label_checked_ok",
                "basis": "product_label",
                "product_id": product,
                "proof_id": "family-proof:somebody-else",
            },
        )

    accept.assert_not_called()
    record.assert_not_called()
    connection.rollback.assert_called_once()
