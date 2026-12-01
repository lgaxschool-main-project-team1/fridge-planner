"""R3 ``check_substitute_product``: A4a "오늘은 요리 못 해요" substitute (#112)."""

import pytest
from conftest import base_conditions

from app.planning.menu_tools import R3MenuTools


def product(**facts):
    return {
        "product_id": "partner-mock-001",
        "name": "두부 채소 덮밥 도시락",
        "food_groups": ["채소", "곡류", "단백질"],
        "product_facts": {
            "product_id": "partner-mock-001",
            "label_hash": "sha256:h1",
            "allergy_numbers": [5, 6],
            "flagged_allergens": ["soybean", "wheat"],
            "unknown_components": [],
            "cross_contact": [],
            **facts,
        },
    }


def check(seed, conditions=None, item=None, **kw):
    return R3MenuTools(seed).check_substitute_product(
        base_conditions() if conditions is None else conditions,
        product() if item is None else item,
        **kw,
    )


def codes(result, key):
    return [entry["code"] for entry in result[key]]


def test_safe_product_is_ok_with_reviewed_groups(seed):
    result = check(seed)

    assert result["ok"] is True
    assert (result["issues"], result["needs_confirmation"]) == ([], [])
    assert result["name"] == "두부 채소 덮밥 도시락"
    assert result["food_groups"] == ["곡류", "단백질", "채소"]
    assert result["challenge_vegetable"] is None


@pytest.mark.parametrize(
    ("allergy", "facts"),
    [
        ("대두", {}),  # printed number and flag
        ("새우", {"allergy_numbers": [5, 6, 9]}),  # number only: union still blocks
        ("새우", {"flagged_allergens": ["soybean", "wheat", "shrimp"]}),  # flag only
    ],
)
def test_registered_allergy_is_an_issue_not_a_question(seed, allergy, facts):
    result = check(seed, base_conditions(allergies=[allergy]), product(**facts))

    assert result["ok"] is False
    assert "allergen_hit" in codes(result, "issues")


@pytest.mark.parametrize(
    ("facts", "doubt"),
    [
        ({"allergy_numbers": None}, "allergy_numbers_missing"),
        ({"allergy_numbers": [5]}, "numbers_flags_disagree"),
        ({"flagged_allergens": ["soybean", "wheat", "unknown-x"]}, "flag_unmapped"),
        ({"unknown_components": ["복합조미료"]}, "unknown_components"),
        ({"label_hash": None}, "facts_label_hash_missing"),
        ({"allergy_numbers": [], "flagged_allergens": []}, "allergy_numbers_empty"),
    ],
)
def test_doubtful_facts_are_never_offered(seed, facts, doubt):
    result = check(seed, item=product(**facts))

    assert result["ok"] is False
    entry = next(e for e in result["needs_confirmation"] if e["code"] == "label_unconfirmed")
    assert doubt in entry["target"]["facts_doubts"]


def test_empty_numbers_and_flags_are_unconfirmed_not_allergen_free(seed):
    # PR #173 review: [] behaved like "no allergens" while null was held.
    empty = product(allergy_numbers=[], flagged_allergens=[])
    result = check(seed, base_conditions(allergies=["대두"]), empty)

    assert result["ok"] is False
    assert "label_unconfirmed" in codes(result, "needs_confirmation")


def test_cross_contact_is_kept_apart_from_contained(seed):
    may_contain = product(cross_contact=["알류"])

    assert check(seed, item=may_contain)["ok"] is True  # no egg allergy registered
    result = check(seed, base_conditions(allergies=["달걀"]), may_contain)
    assert "allergen_hit" not in codes(result, "issues")
    assert "cross_contact" in codes(result, "needs_confirmation")
    assert result["ok"] is False


@pytest.mark.parametrize(
    ("override", "where", "code"),
    [
        ({"allergy_status": "unknown"}, "needs_confirmation", "allergy_unknown"),
        ({"allergy_status": None}, "issues", "allergy_status_missing"),
        ({"allergies": "새우"}, "issues", "conditions_invalid"),
        ({"allergies": ["모르는알레르기"]}, "issues", "allergy_unresolved"),
        ({"required_exclusions": ["양파"]}, "needs_confirmation", "exclusion_unverified"),
    ],
)
def test_conditions_the_facts_cannot_settle_block_the_product(seed, override, where, code):
    result = check(seed, base_conditions(**override))

    assert result["ok"] is False
    assert code in codes(result, where)


def test_label_changed_after_parent_saw_it(seed):
    assert check(seed, seen_label_hash="sha256:h1")["ok"] is True
    result = check(seed, seen_label_hash="sha256:h0")
    assert "label_changed" in codes(result, "needs_confirmation")
    assert result["ok"] is False


@pytest.mark.parametrize(
    "item",
    [
        None,
        "partner-mock-001",
        {**product(), "product_facts": None},
        {**product(), "product_id": "other"},  # facts for another product
        {**product(), "name": " "},
        {**product(), "product_facts": {**product()["product_facts"], "cross_contact": "egg"}},
    ],
)
def test_malformed_product_is_rejected(seed, item):
    result = R3MenuTools(seed).check_substitute_product(base_conditions(), item)

    assert result["ok"] is False
    assert codes(result, "issues") == ["product_invalid"]


@pytest.mark.parametrize("groups", [None, [], ["곡류", "간식"], "곡류", [{"x": 1}]])
def test_unreviewed_food_groups_are_left_empty(seed, groups):
    result = check(seed, item={**product(), "food_groups": groups})

    assert result["ok"] is True
    assert result["food_groups"] == []
