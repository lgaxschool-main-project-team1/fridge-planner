"""Persist an explicitly selected household challenge."""

import json
from contextlib import closing
from datetime import date
from hashlib import sha256

from app.db.households.profiles import read_profile_menu_conditions
from app.db.idempotency import claim_request_key, save_request_result
from app.jobs.creation import IdempotencyConflict


class ChallengeVersionConflict(Exception):
    pass


class ChallengeUnavailable(Exception):
    pass


class ChallengeForbidden(Exception):
    pass


def read_challenge(cursor, household_id):
    cursor.execute(
        """
        SELECT vegetable, start_date, previous_vegetables, version
        FROM household_challenge WHERE household_id = %s
        """,
        (household_id,),
    )
    row = cursor.fetchone()
    if row is None:
        return None
    vegetable, start_date, previous, version = row
    return {
        "vegetable": vegetable,
        "start_date": start_date.isoformat(),
        "previous_vegetables": json.loads(previous),
        "version": version,
    }


def challenge_status(tools, conditions, current, today):
    if current is None:
        return {"status": "no_current", "vegetable": None, "menu_id": None}
    return tools.suggest_next_challenge(
        {**conditions, "challenge": {"vegetable": current["vegetable"]}},
        start_date=date.fromisoformat(current["start_date"]),
        as_of=today,
        previous_vegetables=current["previous_vegetables"],
    )


def save_challenge(
    connection, *, household_id, user_id, request_key, expected_version, vegetable, today, tools
):
    scope = (user_id, household_id, "/v1/households/{hid}/challenge", str(request_key))
    digest = sha256(json.dumps([expected_version, vegetable]).encode()).digest()
    connection.begin()
    try:
        with closing(connection.cursor()) as cursor:
            cursor.execute(
                """
                SELECT role FROM household_membership
                WHERE household_id = %s AND user_id = %s AND revoked_at IS NULL
                FOR UPDATE
                """,
                (household_id, user_id),
            )
            if cursor.fetchone() != ("parent",):
                raise ChallengeForbidden
            cursor.execute("SELECT id FROM household WHERE id = %s FOR UPDATE", (household_id,))
            cursor.fetchone()
            stored_digest, stored = claim_request_key(cursor, scope, digest)
            if stored_digest != digest:
                raise IdempotencyConflict
            if stored is not None:
                connection.commit()
                return json.loads(stored)

            current = read_challenge(cursor, household_id)
            version = current["version"] if current else 0
            if version != expected_version:
                raise ChallengeVersionConflict
            conditions = read_profile_menu_conditions(connection, household_id=household_id)
            if tools.check_challenge_vegetable(conditions, vegetable)["status"] != "ok":
                raise ChallengeUnavailable
            previous = []
            if current is not None:
                if vegetable == current["vegetable"]:
                    raise ChallengeUnavailable
                if current["start_date"] == today.isoformat():
                    # 시작한 날(KST) 안에는 잘못 고른 채소를 바로잡을 수 있다(R5 승인 2026-12-14).
                    # 정정이므로 잘못 고른 채소는 지난 도전 목록에 넣지 않는다.
                    previous = list(current["previous_vegetables"])
                else:
                    suggestion = challenge_status(tools, conditions, current, today)
                    if not (
                        suggestion["status"] == "current_invalid"
                        or (
                            suggestion["status"] == "suggest"
                            and suggestion["vegetable"] == vegetable
                        )
                    ):
                        raise ChallengeUnavailable
                    previous = [*current["previous_vegetables"], current["vegetable"]]

            result = {
                "vegetable": vegetable,
                "start_date": today.isoformat(),
                "previous_vegetables": previous,
                "version": version + 1,
            }
            cursor.execute(
                """
                INSERT INTO household_challenge
                    (household_id, vegetable, start_date, previous_vegetables, version, updated_at)
                VALUES (%s, %s, %s, %s, %s, UTC_TIMESTAMP(6)) AS new
                ON DUPLICATE KEY UPDATE vegetable = new.vegetable, start_date = new.start_date,
                    previous_vegetables = new.previous_vegetables, version = new.version,
                    updated_at = new.updated_at
                """,
                (household_id, vegetable, today, json.dumps(previous), version + 1),
            )
            save_request_result(cursor, scope, result)
        connection.commit()
        return result
    except Exception:
        connection.rollback()
        raise
