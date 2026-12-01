"""Verify invitation acceptance against the disposable CI MySQL database."""

import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from secrets import token_bytes
from threading import Barrier
from uuid import uuid4

from app.db.connection import open_mysql
from app.db.households.invitations import InvitationKeyConflict, issue_member_invitation_once
from app.db.households.household import create_household_once
from app.db.households.invitation_acceptance import (
    InvitationAlreadyMember,
    InvitationMembershipRevoked,
    InvitationUnavailable,
    accept_invitation_once,
)


class InvitationAcceptanceSmoke(unittest.TestCase):
    def setUp(self):
        self.parent_id, self.first_id, self.second_id = (str(uuid4()) for _ in range(3))
        self.signing_key = token_bytes(32)
        with open_mysql() as connection, closing(connection.cursor()) as cursor:
            cursor.executemany(
                "INSERT INTO app_user (id) VALUES (%s)",
                [(self.parent_id,), (self.first_id,), (self.second_id,)],
            )
            self.household_id = create_household_once(
                connection,
                user_id=self.parent_id,
                display_name="CI 초대 수락 가구",
                request_key=uuid4(),
            )

    def issue(self):
        with open_mysql() as connection:
            return issue_member_invitation_once(
                connection,
                household_id=self.household_id,
                user_id=self.parent_id,
                request_key=uuid4(),
                signing_key=self.signing_key,
            )

    def accept(self, user_id, token, key):
        with open_mysql() as connection:
            return accept_invitation_once(connection, user_id=user_id, token=token, request_key=key)

    def test_concurrent_acceptance_and_replay(self):
        invitation = self.issue()
        keys = {self.first_id: uuid4(), self.second_id: uuid4()}
        ready = Barrier(2)

        def try_accept(user_id):
            ready.wait(timeout=15)
            try:
                return user_id, self.accept(user_id, invitation.token, keys[user_id])
            except InvitationUnavailable:
                return user_id, None

        with ThreadPoolExecutor(max_workers=2) as executor:
            results = dict(executor.map(try_accept, keys))

        expected = (self.household_id, "member")
        winners = [user_id for user_id, result in results.items() if result == expected]
        self.assertEqual(len(winners), 1)
        winner = winners[0]
        loser = next(user_id for user_id in keys if user_id != winner)
        self.assertIsNone(results[loser])
        self.assertEqual(self.accept(winner, invitation.token, keys[winner]), expected)

        another = self.issue()
        with self.assertRaises(InvitationKeyConflict):
            self.accept(winner, another.token, keys[winner])

        with open_mysql() as connection, closing(connection.cursor()) as cursor:
            cursor.execute(
                "SELECT accepted_by FROM household_invitation WHERE id = %s",
                (invitation.invitation_id,),
            )
            self.assertEqual(cursor.fetchone(), (winner,))
            cursor.execute(
                "SELECT user_id, role FROM household_membership WHERE household_id = %s",
                (self.household_id,),
            )
            self.assertEqual(
                set(cursor.fetchall()), {(self.parent_id, "parent"), (winner, "member")}
            )

    def test_active_parent_and_member_do_not_consume_invitation(self):
        initial = self.issue()
        self.accept(self.first_id, initial.token, uuid4())

        invitation = self.issue()
        for user_id in (self.parent_id, self.first_id):
            with self.assertRaises(InvitationAlreadyMember):
                self.accept(user_id, invitation.token, uuid4())

        self.assertEqual(
            self.accept(self.second_id, invitation.token, uuid4()),
            (self.household_id, "member"),
        )
        with open_mysql() as connection, closing(connection.cursor()) as cursor:
            cursor.execute(
                "SELECT accepted_by FROM household_invitation WHERE id = %s",
                (invitation.invitation_id,),
            )
            self.assertEqual(cursor.fetchone(), (self.second_id,))

    def test_expired_and_revoked_memberships_do_not_consume_invitations(self):
        accepted = self.issue()
        original_key = uuid4()
        self.accept(self.first_id, accepted.token, original_key)

        expired = self.issue()
        unused = self.issue()
        with open_mysql() as connection, closing(connection.cursor()) as cursor:
            cursor.execute(
                """
                UPDATE household_invitation
                SET created_at = UTC_TIMESTAMP(6) - INTERVAL 2 DAY,
                    expires_at = UTC_TIMESTAMP(6) - INTERVAL 1 DAY
                WHERE id = %s
                """,
                (expired.invitation_id,),
            )
            cursor.execute(
                """
                UPDATE household_membership SET revoked_at = UTC_TIMESTAMP(6)
                WHERE household_id = %s AND user_id = %s
                """,
                (self.household_id, self.first_id),
            )

        with self.assertRaises(InvitationUnavailable):
            self.accept(self.second_id, expired.token, uuid4())
        with self.assertRaises(InvitationMembershipRevoked):
            self.accept(self.first_id, accepted.token, original_key)
        with self.assertRaises(InvitationMembershipRevoked):
            self.accept(self.first_id, unused.token, uuid4())

        with open_mysql() as connection, closing(connection.cursor()) as cursor:
            cursor.execute(
                """
                SELECT COUNT(*) FROM household_invitation
                WHERE id IN (%s, %s) AND accepted_at IS NULL AND accepted_by IS NULL
                """,
                (expired.invitation_id, unused.invitation_id),
            )
            self.assertEqual(cursor.fetchone(), (2,))
            cursor.execute(
                """
                SELECT user_id, revoked_at IS NOT NULL
                FROM household_membership
                WHERE household_id = %s AND user_id IN (%s, %s)
                """,
                (self.household_id, self.first_id, self.second_id),
            )
            self.assertEqual(cursor.fetchall(), ((self.first_id, 1),))


if __name__ == "__main__":
    unittest.main()
