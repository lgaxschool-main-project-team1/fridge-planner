"""Seed one initial challenge in the isolated C001 demo Worker."""

import argparse
import json
import os
from contextlib import closing
from datetime import datetime
from uuid import NAMESPACE_URL, UUID, uuid5
from zoneinfo import ZoneInfo

from pymysql.err import MySQLError

from app.db.connection import open_mysql
from app.db.households.challenge import (
    ChallengeForbidden,
    ChallengeUnavailable,
    ChallengeVersionConflict,
    save_challenge,
)
from app.db.households.profiles import ProfileNotFound
from app.jobs.creation import IdempotencyConflict
from app.planning.catalog import load_catalog
from app.planning.menu_tools import R3MenuTools

DEMO_FACTORY = "app.worker.demo_tools_factory:tools_for_job"
DEMO_MARKER = "Synthetic fixture for the isolated #125 demo"
DEMO_VEGETABLES = ("브로콜리", "당근")


def seed_challenge(*, household_id, parent_id, vegetable, demo_server_uuid):
    if os.environ.get("ONEEAT_DINNER_TOOLS_FACTORY") != DEMO_FACTORY:
        raise ValueError("Run inside the isolated demo Worker")
    if vegetable not in DEMO_VEGETABLES:
        raise ValueError("Unsupported C001 demo vegetable")
    catalog = load_catalog()
    if len(catalog.combos) != 1 or any(
        menu["combo_id"] != "C001"
        or menu["status"] != "verified"
        or menu.get("verification", {}).get("notes") != DEMO_MARKER
        for menu in catalog.combos
    ):
        raise ValueError("The synthetic C001 demo catalog is required")

    today = datetime.now(ZoneInfo("Asia/Seoul")).date()
    request_key = uuid5(
        NAMESPACE_URL, f"oneeat:125:challenge:{household_id}:{parent_id}:{vegetable}:{today}"
    )
    with open_mysql() as connection, closing(connection.cursor()) as cursor:
        cursor.execute("SELECT @@server_uuid")
        if UUID(cursor.fetchone()[0]) != demo_server_uuid:
            raise ValueError("MySQL server UUID does not match the isolated demo DB")
        return save_challenge(
            connection,
            household_id=str(household_id),
            user_id=str(parent_id),
            request_key=request_key,
            expected_version=0,
            vegetable=vegetable,
            today=today,
            tools=R3MenuTools(catalog),
        )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--household-id", required=True, type=UUID)
    parser.add_argument("--parent-id", required=True, type=UUID)
    parser.add_argument("--vegetable", required=True, choices=DEMO_VEGETABLES)
    parser.add_argument("--demo-mysql-server-uuid", required=True, type=UUID)
    args = parser.parse_args()
    try:
        result = seed_challenge(
            household_id=args.household_id,
            parent_id=args.parent_id,
            vegetable=args.vegetable,
            demo_server_uuid=args.demo_mysql_server_uuid,
        )
    except ProfileNotFound:
        parser.exit(1, "시연 가구의 가족 프로필을 먼저 설정해 주세요.\n")
    except ChallengeVersionConflict:
        parser.exit(
            1, "이미 도전이 설정된 가구입니다. 최초 설정은 새 시연 가구에서 실행해 주세요.\n"
        )
    except (
        ValueError,
        ChallengeForbidden,
        ChallengeUnavailable,
        IdempotencyConflict,
        MySQLError,
        OSError,
    ) as error:
        parser.exit(1, f"시연 도전 저장 실패: {type(error).__name__}\n")
    print(json.dumps({"자료": "합성 검수 시연 데이터", **result}, ensure_ascii=False))


if __name__ == "__main__":
    main()
