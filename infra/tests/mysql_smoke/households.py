"""Verify household creation against the disposable CI MySQL database."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import date
from hashlib import sha256
from secrets import token_bytes
from threading import Barrier
from unittest.mock import patch
from uuid import UUID, uuid4

from fastapi import Response
from pymysql.err import IntegrityError

from app.api import menus
from app.api.auth import AuthenticatedUser
from app.api.households import favorite_menus
from app.api.menus import MenuListQuery, list_reviewed_menus
from app.auth.membership_reader import read_memberships_by_user_id
from app.db.connection import open_mysql
from app.db.households.challenge import ChallengeVersionConflict, read_challenge, save_challenge
from app.db.households.consents import (
    ConsentChoices,
    ConsentState,
    HouseholdConsentForbidden,
    HouseholdConsentNotFound,
    HouseholdConsentVersionConflict,
    read_household_consents,
    update_household_consents,
)
from app.db.households.household import (
    HouseholdCreationConflict,
    HouseholdDetailForbidden,
    HouseholdMembershipNotFound,
    HouseholdRevocationForbidden,
    create_household_once,
    read_household_detail,
    revoke_household_member,
)
from app.db.households.invitations import issue_member_invitation_once
from app.db.households.menu_confirmations import read_confirmed_menus
from app.db.households.profiles import (
    AllergyConsentRequired,
    ProfileForbidden,
    ProfileNotFound,
    ProfileVersionConflict,
    UnknownProfileIngredient,
    read_household_profile,
    read_profile_menu_conditions,
    update_household_profile,
)
from app.jobs.creation import IdempotencyConflict
from app.jobs.worker_claim import ClaimedJob
from app.planning.catalog import Catalog, load_catalog
from app.planning.menu_tools import R3MenuTools
from app.worker.tools_factory import tools_for_job

user_id = str(uuid4())
request_key = uuid4()
display_name = "CI 가구"
concurrent_requests = 5
ready = Barrier(concurrent_requests)

with open_mysql() as connection, closing(connection.cursor()) as cursor:
    cursor.execute("INSERT INTO app_user (id) VALUES (%s)", (user_id,))


def create_concurrently(_attempt):
    with open_mysql() as connection:
        ready.wait(timeout=15)
        return create_household_once(
            connection, user_id=user_id, display_name=display_name, request_key=request_key
        )


with ThreadPoolExecutor(max_workers=concurrent_requests) as executor:
    household_ids = list(executor.map(create_concurrently, range(concurrent_requests)))

household_id = household_ids[0]
assert household_ids == [household_id] * concurrent_requests

with open_mysql() as connection, closing(connection.cursor()) as cursor:
    assert (
        create_household_once(
            connection, user_id=user_id, display_name=display_name, request_key=request_key
        )
        == household_id
    )
    try:
        create_household_once(
            connection, user_id=user_id, display_name="다른 이름", request_key=request_key
        )
    except HouseholdCreationConflict:
        pass
    else:
        raise AssertionError("Reusing the key for a different name must fail")

    cursor.execute(
        """
        SELECT h.id, h.display_name, m.role
        FROM household AS h JOIN household_membership AS m ON m.household_id = h.id
        WHERE m.user_id = %s
        """,
        (user_id,),
    )
    assert cursor.fetchall() == ((household_id, display_name, "parent"),)

    missing_user_id = str(uuid4())
    rollback_name = f"CI rollback {missing_user_id}"
    try:
        create_household_once(
            connection, user_id=missing_user_id, display_name=rollback_name, request_key=uuid4()
        )
    except IntegrityError as error:
        assert error.args[0] == 1452
    else:
        raise AssertionError("A missing parent must fail the membership insert")

    cursor.execute("SELECT COUNT(*) FROM household WHERE display_name = %s", (rollback_name,))
    assert cursor.fetchone() == (0,)
    cursor.execute("SELECT COUNT(*) FROM idempotency_record WHERE user_id = %s", (missing_user_id,))
    assert cursor.fetchone() == (0,)

print("MySQL household creation, replay, conflict, concurrent requests and rollback verified.")

member_id, revoked_id, outsider_id = (str(uuid4()) for _ in range(3))
with open_mysql() as connection, closing(connection.cursor()) as cursor:
    cursor.executemany(
        "INSERT INTO app_user (id) VALUES (%s)",
        [(member_id,), (revoked_id,), (outsider_id,)],
    )
    cursor.execute(
        """
        INSERT INTO household_membership (household_id, user_id, role, nickname, revoked_at)
        VALUES (%s, %s, 'member', '가족', NULL),
               (%s, %s, 'member', '철회됨', UTC_TIMESTAMP(6))
        """,
        (household_id, member_id, household_id, revoked_id),
    )
    detail = read_household_detail(connection, household_id=household_id, user_id=user_id)
    assert detail == (display_name, [(user_id, None, "parent"), (member_id, "가족", "member")])
    for hidden_user_id in (outsider_id, revoked_id):
        assert (
            read_household_detail(connection, household_id=household_id, user_id=hidden_user_id)
            is None
        )
    assert read_household_detail(connection, household_id=str(uuid4()), user_id=user_id) is None
    try:
        read_household_detail(connection, household_id=household_id, user_id=member_id)
    except HouseholdDetailForbidden:
        pass
    else:
        raise AssertionError("An active member must not see the roster")

print("MySQL household detail, nickname and membership access verified.")

invitation_key = uuid4()
invitation_signing_key = token_bytes(32)
invitation_barrier = Barrier(concurrent_requests)


def issue_invitation(connection):
    return issue_member_invitation_once(
        connection,
        household_id=household_id,
        user_id=user_id,
        request_key=invitation_key,
        signing_key=invitation_signing_key,
    )


def issue_concurrently(_attempt):
    with open_mysql() as connection:
        invitation_barrier.wait(timeout=15)
        return issue_invitation(connection)


with ThreadPoolExecutor(max_workers=concurrent_requests) as executor:
    invitations = list(executor.map(issue_concurrently, range(concurrent_requests)))

first = invitations[0]
assert all(invitation == first for invitation in invitations)
with open_mysql() as connection, closing(connection.cursor()) as cursor:
    assert issue_invitation(connection) == first
    cursor.execute(
        """
        SELECT id, token_hash, TIMESTAMPDIFF(SECOND, created_at, expires_at)
        FROM household_invitation WHERE household_id = %s
        """,
        (household_id,),
    )
    token_hash = sha256(first.token.encode("ascii")).digest()
    assert cursor.fetchall() == ((first.invitation_id, token_hash, 86400),)
    cursor.execute(
        "SELECT result FROM idempotency_record WHERE user_id = %s AND request_key = %s",
        (user_id, str(invitation_key)),
    )
    assert first.token not in cursor.fetchone()[0]

print("MySQL household invitation, replay, concurrency, hash storage and expiration verified.")

with open_mysql() as connection, closing(connection.cursor()) as cursor:
    for actor, target, expected_error in (
        (outsider_id, member_id, HouseholdMembershipNotFound),
        (user_id, outsider_id, HouseholdMembershipNotFound),
        (member_id, member_id, HouseholdRevocationForbidden),
        (user_id, user_id, HouseholdRevocationForbidden),
    ):
        try:
            revoke_household_member(
                connection, household_id=household_id, parent_id=actor, member_id=target
            )
        except expected_error:
            pass
        else:
            raise AssertionError("An ineligible actor or target passed revocation")

    revoke_household_member(
        connection, household_id=household_id, parent_id=user_id, member_id=member_id
    )
    revoked_at_query = """
    SELECT revoked_at FROM household_membership WHERE household_id = %s AND user_id = %s
    """
    cursor.execute(revoked_at_query, (household_id, member_id))
    original_timestamp = cursor.fetchone()[0]
    assert original_timestamp is not None

    revoke_household_member(
        connection, household_id=household_id, parent_id=user_id, member_id=member_id
    )
    cursor.execute(revoked_at_query, (household_id, member_id))
    assert cursor.fetchone() == (original_timestamp,)
    assert read_memberships_by_user_id(connection, member_id).households == ()
    assert read_household_detail(connection, household_id=household_id, user_id=member_id) is None
    assert read_household_detail(connection, household_id=household_id, user_id=user_id) == (
        display_name,
        [(user_id, None, "parent")],
    )

print("MySQL household revocation, permissions, idempotency and access removal verified.")

second_parent_id = str(uuid4())
with open_mysql() as connection, closing(connection.cursor()) as cursor:
    cursor.execute("INSERT INTO app_user (id) VALUES (%s)", (second_parent_id,))
    cursor.executemany(
        "INSERT INTO household_membership (household_id, user_id, role) VALUES (%s, %s, %s)",
        [(household_id, second_parent_id, "parent"), (household_id, outsider_id, "member")],
    )
    assert read_household_consents(
        connection, household_id=household_id, user_id=outsider_id
    ) == ConsentState(0, ConsentChoices())
    try:
        read_household_consents(connection, household_id=household_id, user_id=member_id)
    except HouseholdConsentNotFound:
        pass
    else:
        raise AssertionError("A revoked member read household consents")

    try:
        update_household_consents(
            connection,
            policy_version="consent-v1",
            household_id=household_id,
            user_id=outsider_id,
            expected_version=0,
            choices=ConsentChoices(service_use=True),
        )
    except HouseholdConsentForbidden:
        pass
    else:
        raise AssertionError("A regular member updated household consents")

    assert update_household_consents(
        connection,
        policy_version="consent-v1",
        household_id=household_id,
        user_id=user_id,
        expected_version=0,
        choices=ConsentChoices(),
    ) == ConsentState(1, ConsentChoices(), "consent-v1")

consent_barrier = Barrier(2)
granted_choices = ConsentChoices(service_use=True, allergy_sensitive_data=True)


def update_concurrently(parent_id):
    with open_mysql() as connection:
        consent_barrier.wait(timeout=15)
        try:
            state = update_household_consents(
                connection,
                policy_version="consent-v1",
                household_id=household_id,
                user_id=parent_id,
                expected_version=1,
                choices=granted_choices,
            )
        except HouseholdConsentVersionConflict:
            return None
        assert state == ConsentState(2, granted_choices, "consent-v1")
        return parent_id


with ThreadPoolExecutor(max_workers=2) as executor:
    outcomes = list(executor.map(update_concurrently, (user_id, second_parent_id)))
assert outcomes.count(None) == 1
winner = next(outcome for outcome in outcomes if outcome is not None)

with open_mysql() as connection, closing(connection.cursor()) as cursor:
    assert update_household_consents(
        connection,
        policy_version="consent-v1",
        household_id=household_id,
        user_id=user_id,
        expected_version=2,
        choices=granted_choices,
    ) == ConsentState(2, granted_choices, "consent-v1")
    withdrawn_choices = ConsentChoices(service_use=True)
    assert update_household_consents(
        connection,
        policy_version="consent-v1",
        household_id=household_id,
        user_id=user_id,
        expected_version=2,
        choices=withdrawn_choices,
    ) == ConsentState(3, withdrawn_choices, "consent-v1")
    assert read_household_consents(
        connection, household_id=household_id, user_id=outsider_id
    ) == ConsentState(3, withdrawn_choices, "consent-v1")
    cursor.execute(
        """
        SELECT version, allergy_sensitive_data, changed_by, changed_at IS NOT NULL
        FROM household_consent_history WHERE household_id = %s ORDER BY version
        """,
        (household_id,),
    )
    assert cursor.fetchall() == ((1, 0, user_id, 1), (2, 1, winner, 1), (3, 0, user_id, 1))

print("MySQL household consents, concurrent updates, withdrawal and history verified.")

child_id = str(uuid4())
profile_members = [
    {"member_id": child_id, "kind": "child", "nickname": "CI 별칭", "age": 6, "affiliation": "none"}
]
profile_allergies = [{"member_id": child_id, "status": "present", "ingredients": ["대두"]}]


def parent_for_profile(connection):
    memberships = read_memberships_by_user_id(connection, user_id)
    return AuthenticatedUser(
        memberships.user_id,
        frozenset(row.household_id for row in memberships.households),
        memberships.households,
    )


def reviewed_menus_for_profile(connection):
    user = parent_for_profile(connection)
    response = Response()
    result = list_reviewed_menus(
        UUID(household_id), response, user, MenuListQuery(food_group="단백질", limit=2)
    )
    assert response.headers["Cache-Control"] == "no-store"
    return result


with open_mysql() as connection, closing(connection.cursor()) as cursor:
    for viewer, error in ((outsider_id, ProfileForbidden), (member_id, ProfileNotFound)):
        try:
            read_household_profile(connection, household_id=household_id, user_id=viewer)
        except error:
            pass
        else:
            raise AssertionError("A non-parent was allowed access to the family profile")

    def patch_profile(version, **changes):
        return update_household_profile(
            connection,
            household_id=household_id,
            user_id=user_id,
            expected_version=version,
            changes=changes,
        )

    assert patch_profile(0, members=profile_members)[0] == 1
    try:
        patch_profile(1, allergies=profile_allergies)
    except AllergyConsentRequired:
        pass
    else:
        raise AssertionError("Allergy data was written without consent")

    assert read_profile_menu_conditions(connection, household_id=household_id) == {
        "allergy_status": "unknown",
        "allergies": [],
        "servings": {"adults": 2, "children": 1},
        "child_ages": [6],
    }
    update_household_consents(
        connection,
        policy_version="consent-v1",
        household_id=household_id,
        user_id=user_id,
        expected_version=3,
        choices=ConsentChoices(service_use=True, allergy_sensitive_data=True),
    )
    try:
        patch_profile(
            1,
            allergies=[
                {**profile_allergies[0], "ingredients": ["대두", "invalid_item", "invalid_item"]}
            ],
        )
    except UnknownProfileIngredient as error:
        assert error.positions == [(0, 1), (0, 2)]
        assert (
            read_household_profile(connection, household_id=household_id, user_id=user_id)[0] == 1
        )
    else:
        raise AssertionError("An unknown profile ingredient was accepted")

    profile_allergies[0]["ingredients"].append("양파")
    assert patch_profile(1, allergies=profile_allergies)[2] == profile_allergies
    restricted_menus = reviewed_menus_for_profile(connection)
    assert restricted_menus.catalog_scope == "reviewed" and restricted_menus.items
    reviewed_catalog = load_catalog(include_imported=True)
    onion_ids = reviewed_catalog.family_exclusion_ids("양파")
    for menu in restricted_menus.items:
        recipe = reviewed_catalog.get(menu.menu_id, menu.version)
        assert not onion_ids.intersection(row["ingredient_id"] for row in recipe["ingredients"])
    try:
        patch_profile(2, allergies=[{**profile_allergies[0], "ingredients": ["unknown_new_value"]}])
    except UnknownProfileIngredient:
        saved = read_household_profile(connection, household_id=household_id, user_id=user_id)
        assert saved[0] == 2 and saved[2] == profile_allergies
    else:
        raise AssertionError("An unknown ingredient overwrote a saved profile")
    assert read_profile_menu_conditions(connection, household_id=household_id) == {
        "allergy_status": "known",
        "allergies": ["대두"],
        "required_exclusions": ["양파"],
        "servings": {"adults": 2, "children": 1},
        "child_ages": [6],
    }
    update_household_consents(
        connection,
        policy_version="consent-v1",
        household_id=household_id,
        user_id=user_id,
        expected_version=4,
        choices=ConsentChoices(),
    )
    cursor.execute(
        "SELECT version, allergies FROM household_profile WHERE household_id = %s", (household_id,)
    )
    assert cursor.fetchone() == (3, None)
    assert read_profile_menu_conditions(connection, household_id=household_id) == {
        "allergy_status": "unknown",
        "allergies": [],
        "servings": {"adults": 2, "children": 1},
        "child_ages": [6],
    }
    update_household_consents(
        connection,
        policy_version="consent-v1",
        household_id=household_id,
        user_id=user_id,
        expected_version=5,
        choices=ConsentChoices(service_use=True, allergy_sensitive_data=True),
    )
    assert read_household_profile(connection, household_id=household_id, user_id=user_id)[2] == []
    try:
        patch_profile(2, allergies=profile_allergies)
    except ProfileVersionConflict:
        pass
    else:
        raise AssertionError("A stale profile could restore purged allergy data")

    restored_menus = reviewed_menus_for_profile(connection)
    assert restored_menus.catalog_scope == "reviewed" and restored_menus.next_offset == 2
    assert all(menu.needs_confirmation for menu in restored_menus.items)
print("MySQL reviewed menu list: parent scope and consent-filtered exclusions verified.")
print("MySQL family profile permissions, allergy consent, deletion and stale updates verified.")


with open_mysql() as connection, closing(connection.cursor()) as cursor:
    current = read_household_consents(connection, household_id=household_id, user_id=user_id)
    cursor.execute(
        "UPDATE household_consent_history SET policy_version = NULL "
        "WHERE household_id = %s AND version = %s",
        (household_id, current.version),
    )
    legacy = read_household_consents(connection, household_id=household_id, user_id=user_id)
    assert legacy == ConsentState(current.version, current.choices)
    for old, label in ((legacy, "consent-v1"), (None, "consent-v2")):
        before = old or read_household_consents(
            connection, household_id=household_id, user_id=user_id
        )
        saved = update_household_consents(
            connection,
            household_id=household_id,
            user_id=user_id,
            expected_version=before.version,
            choices=before.choices,
            policy_version=label,
        )
        assert saved == ConsentState(before.version + 1, before.choices, label)
        assert (
            update_household_consents(
                connection,
                household_id=household_id,
                user_id=user_id,
                expected_version=saved.version,
                choices=saved.choices,
                policy_version=label,
            )
            == saved
        )
    assert read_household_consents(connection, household_id=household_id, user_id=user_id) == saved
print("MySQL consent policy: legacy NULL, new revision and same-version replay verified.")


class ChallengeRules:
    def check_challenge_vegetable(self, conditions, vegetable):
        return {"status": "ok" if vegetable in {"브로콜리", "당근"} else "not_ready"}

    def suggest_next_challenge(self, conditions, *, start_date, as_of, previous_vegetables):
        return {"status": "suggest", "vegetable": "당근"}


challenge_key = uuid4()
challenge_start = date(2026, 12, 3)


def write_challenge(key, version, vegetable, today=challenge_start):
    with open_mysql() as connection:
        return save_challenge(
            connection,
            household_id=household_id,
            user_id=user_id,
            request_key=key,
            expected_version=version,
            vegetable=vegetable,
            today=today,
            tools=ChallengeRules(),
        )


initial = write_challenge(challenge_key, 0, "브로콜리")
assert initial == {
    "vegetable": "브로콜리",
    "start_date": "2026-12-03",
    "previous_vegetables": [],
    "version": 1,
}
assert write_challenge(challenge_key, 0, "브로콜리") == initial
try:
    write_challenge(challenge_key, 0, "당근")
except IdempotencyConflict:
    pass
else:
    raise AssertionError("Challenge request replay accepted a different vegetable")

challenge_barrier = Barrier(2)


def replace_challenge(_):
    challenge_barrier.wait(timeout=15)
    try:
        return write_challenge(uuid4(), 1, "당근", date(2026, 12, 17))
    except ChallengeVersionConflict:
        return None


with ThreadPoolExecutor(max_workers=2) as executor:
    replacements = list(executor.map(replace_challenge, range(2)))
assert replacements.count(None) == 1
with open_mysql() as connection, closing(connection.cursor()) as cursor:
    assert read_challenge(cursor, household_id) == {
        "vegetable": "당근",
        "start_date": "2026-12-17",
        "previous_vegetables": ["브로콜리"],
        "version": 2,
    }
print("MySQL challenge: same-key replay, changed input conflict and concurrent revision verified.")


with open_mysql() as connection:
    menu_parent = parent_for_profile(connection)
    before = read_household_profile(connection, household_id=household_id, user_id=user_id)[0]
    profile_version, _, _ = update_household_profile(
        connection,
        household_id=household_id,
        user_id=user_id,
        expected_version=before,
        # A family that avoids something still reads labels; a confirmed "none" family
        # skips them (#424), so this flow uses a 땅콩 family. F3065 has no 땅콩.
        changes={
            "allergies": [{"member_id": child_id, "status": "present", "ingredients": ["땅콩"]}]
        },
    )

home = UUID(household_id)
confirmation_key = str(uuid4())


def confirm_menu(menu_id, *, version, key):
    response = Response()
    result = menus.put_menu_confirmation(
        home,
        menu_id,
        menus.MenuConfirmationUpdate(
            menu_version=1,
            expected_profile_version=profile_version,
            expected_version=version,
            product_answers=[],
        ),
        response,
        menu_parent,
        key,
    )
    return result


real_detail = menus.get_reviewed_menu(home, "F3065", Response(), menu_parent, 1)
assert not real_detail.can_confirm and real_detail.product_checks
assert confirm_menu("F3065", version=0, key=str(uuid4())).status_code == 422

# The current imported batch always needs product evidence. Isolate one team-reviewed
# synthetic recipe with no processed ingredients to exercise the successful path.
catalog = load_catalog(include_imported=True)
synthetic = {
    **catalog.get("F3065", 1),
    "combo_id": "SMOKE_MENU",
    "name": "검수 저장 시험용 밥",
    "ingredients": [
        {
            "ingredient_id": "rice",
            "name": "쌀",
            "role": "common",
            "amount": {"unit": "g", "fixed": {"min": 100, "max": 100}},
        }
    ],
}
assert "rice" in catalog.ingredients and not catalog.is_processed("rice")
tools = R3MenuTools(Catalog((synthetic,), catalog.ingredients))

with patch.object(menus, "_list_tools", return_value=tools):
    ready_detail = menus.get_reviewed_menu(home, "SMOKE_MENU", Response(), menu_parent, 1)
    assert ready_detail.can_confirm and not ready_detail.product_checks
    initial_confirmation = confirm_menu("SMOKE_MENU", version=0, key=confirmation_key)
    assert initial_confirmation.confirmation.status == "confirmed"
    assert initial_confirmation.confirmation.version == 1
    assert confirm_menu("SMOKE_MENU", version=0, key=confirmation_key) == initial_confirmation
    assert confirm_menu("SMOKE_MENU", version=1, key=confirmation_key).status_code == 409

    save_barrier = Barrier(2)

    def save_again(_):
        save_barrier.wait(timeout=15)
        return confirm_menu("SMOKE_MENU", version=1, key=str(uuid4()))

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(save_again, range(2)))
    assert sorted(getattr(result, "status_code", 200) for result in results) == [200, 409]

    listed = menus.list_reviewed_menus(home, Response(), menu_parent, menus.MenuListQuery())
    assert listed.items[0].confirmation.status == "confirmed"
    assert listed.items[0].confirmation.version == 2

    with open_mysql() as connection, closing(connection.cursor()) as cursor:
        cursor.execute(
            "SELECT menu_id, version FROM household_menu_confirmation WHERE household_id=%s",
            (household_id,),
        )
        assert cursor.fetchall() == (("SMOKE_MENU", 2),)
        # #386: recommendation reads only records of the current profile version.
        assert read_confirmed_menus(connection, household_id) == {"SMOKE_MENU": 1}
        update_household_profile(
            connection,
            household_id=household_id,
            user_id=user_id,
            expected_version=profile_version,
            changes={"adult_goal": "시험 변경"},
        )
        assert read_confirmed_menus(connection, household_id) == {}
    refreshed = menus.get_reviewed_menu(home, "SMOKE_MENU", Response(), menu_parent, 1)
    assert refreshed.confirmation.status == "reconfirm_required"
    assert confirm_menu("SMOKE_MENU", version=2, key=str(uuid4())).status_code == 409

print("MySQL menu confirmation: unresolved products, replay, concurrent writes and profile change verified.")


def set_favorites(version, menu_ids):
    return favorite_menus.put_favorite_menus(
        home,
        favorite_menus.FavoriteMenusUpdate(expected_version=version, menu_ids=menu_ids),
        Response(),
        menu_parent,
    )


def get_favorites():
    return favorite_menus.get_favorite_menus(home, Response(), menu_parent)


assert get_favorites().model_dump() == {"version": 0, "menu_ids": []}
assert set_favorites(0, ["F3065"]).model_dump() == {"version": 1, "menu_ids": ["F3065"]}
named_favorites = favorite_menus.get_favorite_menus(
    home, Response(), menu_parent, include_names=True
)
assert set(named_favorites.menu_names) == {"F3065"}
assert isinstance(named_favorites.menu_names["F3065"], str) and named_favorites.menu_names["F3065"]
assert set_favorites(1, ["F3065"]).version == 1
assert set_favorites(1, ["C001"]).status_code == 422
assert get_favorites().menu_ids == ["F3065"]
listed = menus.list_reviewed_menus(
    home, Response(), menu_parent, menus.MenuListQuery(favorite_only=True)
)
assert [item.menu_id for item in listed.items] == ["F3065"] and listed.items[0].favorite
dinner_tools = tools_for_job(ClaimedJob(str(uuid4()), household_id, "dinner_plan", 1, {}))
context = dinner_tools.load_menu_context(household_id, "2026-12-05")
assert context["favorite_menu_ids"] == ["F3065"]
assert all(
    item["menu_id"] != "F3065"
    for item in dinner_tools.rank_menus(
        context["conditions"], favorite_menu_ids=context["favorite_menu_ids"]
    )["candidates"]
)

favorites_barrier = Barrier(2)


def update_favorites(menu_id):
    favorites_barrier.wait(timeout=15)
    return set_favorites(1, [menu_id])


with ThreadPoolExecutor(max_workers=2) as executor:
    changed_favorites = list(executor.map(update_favorites, ["F1073", "F0673"]))
assert sorted(getattr(row, "status_code", 200) for row in changed_favorites) == [200, 409]
assert get_favorites().version == 2
assert set_favorites(2, []).model_dump() == {"version": 3, "menu_ids": []}
print("MySQL favorite menus: save, listing, worker input, conflicts and clearing verified.")
