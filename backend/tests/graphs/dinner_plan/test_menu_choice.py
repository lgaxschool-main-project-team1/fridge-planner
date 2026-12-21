"""Graph A, A1-A4: context lookup, ranked candidates and the parent's menu choice."""

from datetime import date

import pytest
from conftest import all_labels, base_conditions
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command

from app.graphs.graph_a import build_graph_a
from app.graphs.menu_choice import lunch_food_groups, merge_lunches, with_today_lunch
from app.graphs.runner import GraphRunner, InMemoryJobLedger, InvalidAnswer, JobForbidden
from app.planning.menu_tools import R3MenuTools
from app.planning.rules import meal_overlaps
from app.planning.school_meal import build_school_meal

HOUSEHOLD = "house-1"
MEAL_DATE = "2026-12-01"

CANDIDATE = {
    "candidate_id": "C001",
    "menu_id": "C001",
    "version": 3,
    "name": "두부 채소 카레",
    "is_new": False,
    "main_food_group": "grain",
    "child_tip": "카레 가루 넣기 전 아이 몫을 덜어 주세요.",
    "cooking_confirmed": False,
    "family_confirmed": True,
    "photo_targets": [{"ingredient_id": "tofu", "name": "두부"}],
    "manual_ingredients": [{"ingredient_id": "soy_sauce", "name": "간장"}],
    "needs_confirmation": [],
}


class FakeTools:
    """Stand-ins for R6 lookups, R3 ranking and fridge Vision. No rules computed here."""

    def __init__(self, candidates=None, rejected=None, source_id="school-1"):
        self.candidates = [CANDIDATE] if candidates is None else candidates
        self.rejected = rejected or []
        self.source_id = source_id
        self.calls: list[tuple[str, dict]] = []

    def load_menu_context(self, household_id, meal_date):
        self.calls.append(("load_menu_context", {"meal_date": meal_date}))
        return {
            "conditions": base_conditions(allergies=["우유"]),
            "favorite_menu_ids": ["C001"],
            "recent_menu_ids": [],
            "food_group_counts": {"grain": 2},
            "school_source_id": self.source_id,
            "school_schedules": [],
        }

    def build_school_meal(self, schedules, *, source_id, meal_date, allergies):
        self.calls.append(("build_school_meal", {"meal_date": meal_date, "allergies": allergies}))
        return {"status": "none", "items": [], "source_id": source_id}

    def rank_menus(self, conditions, **kw):
        self.calls.append(("rank_menus", {"conditions": conditions, **kw}))
        return {"candidates": self.candidates, "rejected": self.rejected}

    def check_photo_quality(self, image_id):
        return {"ok": True, "reason": None}

    def load_substitute_candidates(self, household_id, meal_date):
        return {"partner_display": False, "candidates": []}

    def recognize_ingredients(self, image_id, required):
        raise AssertionError("A1-A4 tests stop before Vision")


def start(tools):
    graph = build_graph_a(tools, checkpointer=InMemorySaver())
    runner = GraphRunner(graph, "dinner_plan", InMemoryJobLedger())
    return runner, runner.start("job-1", HOUSEHOLD, {"meal_date": MEAL_DATE})


def answer(runner, job, value, role="parent"):
    return runner.resume(job.job_id, HOUSEHOLD, role, job.version, value)


def test_waits_for_menu_choice_with_screen_fields_only():
    runner, job = start(FakeTools())

    assert job.status == "waiting"
    assert job.pending == {
        "kind": "choose_menu",
        "options": [
            {
                "candidate_id": "C001",
                "name": "두부 채소 카레",
                "is_new": False,
                "child_tip": "카레 가루 넣기 전 아이 몫을 덜어 주세요.",
                "main_food_group": "grain",
                "cooking_confirmed": False,
                "family_confirmed": True,
            }
        ],
        "cannot_cook_option": True,
        "lunch_food_groups": NO_LUNCH_GUIDE,
    }


NO_LUNCH_GUIDE = {"status": "none", "lunch": [], "to_add": [], "partial": False, "estimated": False}


@pytest.mark.parametrize(
    ("school_meal", "expected"),
    [
        (None, NO_LUNCH_GUIDE),
        ({"status": "none", "items": []}, NO_LUNCH_GUIDE),
        ({"status": "none", "reason": "conflicting_records", "items": []}, NO_LUNCH_GUIDE),
        (
            {"status": "mapping_failed", "items": [{"menu": "특식", "food_groups": None}]},
            NO_LUNCH_GUIDE,
        ),
        (
            # Menus outside R3's overlap dictionary still carry rule food groups (#83 R3).
            {
                "status": "mapping_failed",
                "items": [
                    {"menu": "현미밥", "food_groups": ["곡류"], "food_group_source": "rule"},
                    {"menu": "우유", "food_groups": ["유제품"], "food_group_source": "rule"},
                ],
            },
            {
                "status": "ok",
                "lunch": ["곡류", "유제품"],
                "to_add": ["단백질", "채소", "과일"],
                "partial": False,
                "estimated": True,
            },
        ),
        (
            {
                "status": "ok",
                "items": [
                    {"menu": "흰쌀밥", "food_groups": ["곡류"]},
                    {"menu": "쇠고기양팟국", "food_groups": ["단백질", "채소"]},
                ],
            },
            {
                "status": "ok",
                "lunch": ["곡류", "단백질", "채소"],
                "to_add": ["과일", "유제품"],
                "partial": False,
                "estimated": False,
            },
        ),
        (
            {
                "status": "partial",
                "items": [
                    {
                        "menu": "요구르트(딸기)",
                        "food_groups": ["유제품"],
                        "food_group_source": "rule",
                    },
                    {"menu": "특식", "food_groups": None, "food_group_source": None},
                ],
            },
            {
                "status": "ok",
                "lunch": ["유제품"],
                "to_add": ["곡류", "단백질", "채소", "과일"],
                "partial": True,
                "estimated": True,
            },
        ),
    ],
)
def test_lunch_food_groups_use_confirmed_lunch_only(school_meal, expected):
    assert lunch_food_groups(school_meal) == expected


def test_real_school_meal_rule_groups_reach_the_a4_guide():
    # Menus outside R3's overlap dictionary: status mapping_failed, groups from #80 rules.
    row = {
        "source_id": "school-1",
        "date": MEAL_DATE,
        "meal": "lunch",
        "confirmed": True,
        "items": [
            {"menu": menu, "allergy_numbers": None}
            for menu in ("현미밥", "소고기미역국", "바나나우유")
        ],
    }
    meal = build_school_meal([row], source_id="school-1", meal_date=date(2026, 12, 1))

    assert meal["status"] == "mapping_failed"
    assert lunch_food_groups(meal) == {
        "status": "ok",
        "lunch": ["곡류", "단백질", "채소", "유제품"],
        "to_add": ["과일"],  # flavoured milk is dairy, not fruit
        "partial": False,
        "estimated": True,
    }


class LunchTools(FakeTools):
    """Today's lunch: rice and beef soup; R6 counts up to yesterday."""

    def load_menu_context(self, household_id, meal_date):
        return {
            **super().load_menu_context(household_id, meal_date),
            "food_group_counts": {
                "곡류": 5,
                "채소": 3,
            },
        }

    def build_school_meal(self, schedules, *, source_id, meal_date, allergies):
        return {
            "status": "ok",
            "source_id": source_id,
            "items": [
                {"menu": "흰쌀밥", "food_groups": ["곡류"]},
                {"menu": "쇠고기양팟국", "food_groups": ["단백질", "채소"]},
            ],
        }


@pytest.mark.parametrize(("status", "unchecked"), [("mapping_failed", True), ("ok", False)])
def test_a4_says_when_the_lunch_overlap_was_not_checked(status, unchecked):
    class Tools(LunchTools):
        def build_school_meal(self, schedules, **kw):
            return {**super().build_school_meal(schedules, **kw), "status": status}

    _, job = start(Tools())

    assert job.status == "waiting"
    assert job.pending.get("lunch_overlap_unchecked", False) is unchecked


def test_confirmed_lunch_groups_reach_a4_and_ranking():
    tools = LunchTools()
    runner, job = start(tools)

    assert job.pending["lunch_food_groups"]["lunch"] == ["곡류", "단백질", "채소"]
    assert job.pending["lunch_food_groups"]["to_add"] == ["과일", "유제품"]
    # Option 1 (#86): counts up to yesterday + 1 per group in today's lunch.
    assert dict(tools.calls)["rank_menus"]["food_group_counts"] == {
        "곡류": 6,
        "채소": 4,
        "단백질": 1,
    }


def test_no_confirmed_lunch_leaves_weekly_counts_as_loaded():
    tools = FakeTools()  # build_school_meal returns status none
    start(tools)

    assert dict(tools.calls)["rank_menus"]["food_group_counts"] == {"grain": 2}


def test_today_lunch_is_added_once_without_changing_the_loaded_counts():
    loaded = {"곡류": 2}
    guide = lunch_food_groups(
        {"status": "ok", "items": [{"menu": "현미밥", "food_groups": ["곡류", "곡류"]}]}
    )

    assert with_today_lunch(loaded, guide) == {"곡류": 3}  # one meal, counted once
    assert loaded == {"곡류": 2}
    assert with_today_lunch(None, lunch_food_groups(None)) == {}


def test_a4_without_lunch_field_falls_back_to_general_guide():
    # A job checkpointed at A4 before this field existed resumes with no key.
    graph = build_graph_a(FakeTools(), checkpointer=InMemorySaver())
    config = {"configurable": {"thread_id": "old-job"}}
    graph.invoke({"household_id": HOUSEHOLD, "meal_date": MEAL_DATE}, config)
    graph.update_state(config, {"lunch_food_groups": None})

    graph.invoke(None, config)  # re-runs choose_menu and waits again
    (pending,) = graph.get_state(config).interrupts
    assert pending.value["lunch_food_groups"] == NO_LUNCH_GUIDE

    graph.invoke(Command(resume={"candidate_id": "C001"}), config)
    assert graph.get_state(config).values["selected_menu"]["candidate_id"] == "C001"


def test_lookup_feeds_school_meal_and_history_into_ranking():
    tools = FakeTools()
    start(tools)

    meal = dict(tools.calls)["build_school_meal"]
    assert meal == {"meal_date": date(2026, 12, 1), "allergies": ["우유"]}
    ranked = dict(tools.calls)["rank_menus"]
    assert ranked["conditions"]["school_meal"]["status"] == "none"
    assert ranked["favorite_menu_ids"] == ["C001"]
    assert ranked["food_group_counts"] == {"grain": 2}
    assert ranked["tried_menu_ids"] == []


class YesterdayTools(FakeTools):
    """R6 context with ``yesterday_menu_ids`` (#464)."""

    def __init__(self, yesterday, **kw):
        super().__init__(**kw)
        self.yesterday = yesterday

    def load_menu_context(self, household_id, meal_date):
        ctx = super().load_menu_context(household_id, meal_date)
        if self.yesterday is not None:
            ctx["yesterday_menu_ids"] = self.yesterday
        return ctx


def test_yesterday_dinner_reaches_ranking():
    tools = YesterdayTools(["C007"])
    runner, job = start(tools)

    assert dict(tools.calls)["rank_menus"]["yesterday_menu_ids"] == ["C007"]
    state = runner._graph.get_state({"configurable": {"thread_id": job.job_id}}).values
    assert state["yesterday_menu_ids"] == ["C007"]
    job = answer(runner, job, {"candidate_id": "C001"})
    state = runner._graph.get_state({"configurable": {"thread_id": job.job_id}}).values
    assert state["yesterday_menu_ids"] == ["C007"]  # kept in the checkpoint after A4


@pytest.mark.parametrize("yesterday", [None, [], [None, ""]])
def test_without_yesterday_the_ranking_call_is_unchanged(yesterday):
    # Missing, empty or blank: no argument, so Tools and jobs from before #464 still work.
    tools = YesterdayTools(yesterday)
    start(tools)

    assert "yesterday_menu_ids" not in dict(tools.calls)["rank_menus"]


def ranked(menu_id, *, confirmed=True, tier=None):
    item = {**CANDIDATE, "candidate_id": menu_id, "menu_id": menu_id}
    item["family_confirmed"] = confirmed
    if tier is not None:
        item["stock_tier"] = tier
    return item


@pytest.mark.parametrize("with_stock", [True, False])
def test_yesterday_stays_behind_an_unconfirmed_menu(with_stock):
    # R3 used yesterday's family-confirmed dinner to fill the third place. The family
    # re-sort must not lift it above the menus still waiting for a family check.
    tiers = (0, 1, 2) if with_stock else (None, None, None)
    tools = YesterdayTools(
        ["C007"],
        candidates=[
            ranked("C001", tier=tiers[0]),
            ranked("C002", confirmed=False, tier=tiers[1]),
            ranked("C007", tier=tiers[2]),
        ],
    )
    runner, job = start(tools)

    shown = [option["candidate_id"] for option in job.pending["options"]]
    assert shown == ["C001", "C002", "C007"]
    # The order is kept in the checkpoint: A4 shows the same list after a resume.
    state = runner._graph.get_state({"configurable": {"thread_id": job.job_id}}).values
    assert [c["menu_id"] for c in state["candidates"]] == shown


def test_yesterday_with_real_r3_goes_last(tmp_path, seed):
    import copy

    from conftest import VERIFIED_EVIDENCE, make_catalog

    combos = [copy.deepcopy(c) for c in seed.combos]
    for combo in combos:
        if combo["combo_id"] in ("C001", "C007"):
            combo["status"] = "verified"
            combo["verification"] = dict(VERIFIED_EVIDENCE)
            combo["time"]["measured"] = True
    verified_catalog = make_catalog(tmp_path, combos)

    class R3Yesterday(R3Tools):
        yesterday: list[str] = []

        def load_menu_context(self, household_id, meal_date):
            return {
                **super().load_menu_context(household_id, meal_date),
                "yesterday_menu_ids": self.yesterday,
            }

    # 당근 fits both menus (브로콜리, the default challenge, would hold C007 back).
    conditions = base_conditions(
        product_labels=all_labels(verified_catalog), challenge={"vegetable": "당근"}
    )
    tools = R3Yesterday(verified_catalog, conditions)
    _, job = start(tools)
    before = [option["candidate_id"] for option in job.pending["options"]]
    assert len(before) >= 2

    tools.yesterday = [before[0]]
    _, job = start(tools)
    after = [option["candidate_id"] for option in job.pending["options"]]
    # Yesterday's dinner is out of the list or behind every other menu.
    assert before[0] not in after[:-1]
    assert after[0] != before[0]


def test_a_job_from_before_the_field_ranks_without_it():
    from app.graphs.menu_choice import yesterday_of

    assert yesterday_of({}) == []
    assert yesterday_of({"yesterday_menu_ids": None}) == []
    assert yesterday_of({"yesterday_menu_ids": ["C007"]}) == ["C007"]


def test_no_registered_school_continues_without_lunch_info():
    tools = FakeTools(source_id=None)
    runner, job = start(tools)

    assert "build_school_meal" not in dict(tools.calls)
    assert dict(tools.calls)["rank_menus"]["conditions"]["school_meal"]["status"] == "none"
    assert job.pending["kind"] == "choose_menu"


def test_ranking_is_called_once_and_one_candidate_is_offered():
    tools = FakeTools()
    runner, job = start(tools)

    assert [name for name, _ in tools.calls].count("rank_menus") == 1
    assert len(job.pending["options"]) == 1


def test_chosen_menu_asks_for_photo_of_ranked_targets_only():
    runner, job = start(FakeTools())

    job = answer(runner, job, {"candidate_id": "C001"})

    # Photo targets come from the ranked candidate in state, not from the client;
    # seasonings (manual items) are not part of the photo request.
    assert job.pending["kind"] == "submit_fridge_image"
    assert job.pending["required"] == [{"ingredient_id": "tofu", "name": "두부"}]


def test_cannot_cook_stops_before_photos_without_approval():
    runner, job = start(FakeTools())

    job = answer(runner, job, {"cannot_cook": True})

    assert (job.status, job.result_status) == ("done", "held")
    assert job.result == {"status": "held", "reason": "no_substitute"}


def test_no_candidate_holds_without_waiting():
    rejected = [{"menu_id": "C001", "issues": [{"code": "allergen_hit"}]}]
    runner, job = start(FakeTools(candidates=[], rejected=rejected))

    assert (job.status, job.result_status) == ("done", "held")
    assert job.result["reason"] == "no_candidate"
    assert job.result["details"] == {"rejected_codes": ["allergen_hit"]}


@pytest.mark.parametrize(
    "bad",
    [
        {},
        {"candidate_id": "C999"},
        {"candidate_id": ""},
        {"candidate_id": "C001", "cannot_cook": True},
        {"cannot_cook": False},
        {"candidate_id": "C001", "confirmed_by": {"role": "parent"}},
        "C001",
    ],
)
def test_invalid_choice_is_rejected_and_can_be_resent(bad):
    runner, job = start(FakeTools())

    with pytest.raises(InvalidAnswer):
        answer(runner, job, bad)

    # Rejected before the claim, so the same version still accepts a valid answer.
    assert answer(runner, job, {"candidate_id": "C001"}).pending["kind"] == "submit_fridge_image"


def test_member_cannot_choose_menu():
    runner, job = start(FakeTools())

    with pytest.raises(JobForbidden):
        answer(runner, job, {"candidate_id": "C001"}, role="member")


def test_requires_checkpointer():
    with pytest.raises(ValueError, match="checkpointer"):
        build_graph_a(FakeTools(), checkpointer=None)


class R3Tools(R3MenuTools):
    """Real R3 ranking and lunch Tools; R6 lookup and Vision are stubbed."""

    def __init__(self, catalog, conditions):
        super().__init__(catalog)
        self._conditions_in = conditions

    def load_menu_context(self, household_id, meal_date):
        return {
            "conditions": self._conditions_in,
            "favorite_menu_ids": [],
            "recent_menu_ids": [],
            "food_group_counts": {},
            "school_source_id": "school-1",
            "school_schedules": [],
        }

    def build_school_meal(self, schedules, **kw):
        return build_school_meal(schedules, **kw)

    def check_photo_quality(self, image_id):
        return {"ok": True, "reason": None}

    def recognize_ingredients(self, image_id, required):
        raise AssertionError("not reached")


def test_real_r3_tools_offer_verified_menu(verified_catalog):
    tools = R3Tools(verified_catalog, base_conditions(product_labels=all_labels(verified_catalog)))
    runner, job = start(tools)

    assert job.pending["kind"] == "choose_menu"
    offered = [option["candidate_id"] for option in job.pending["options"]]
    assert offered
    job = answer(runner, job, {"candidate_id": offered[0]})
    assert job.pending["kind"] in ("submit_fridge_image", "confirm_ingredients")
    if job.pending["kind"] == "submit_fridge_image":
        assert len(job.pending["required"]) <= 6


@pytest.mark.parametrize("status", ["no_current", "keep", "suggest", "current_invalid"])
def test_household_challenge_only_applies_kept_vegetable(status):
    class ChallengeTools(FakeTools):
        def load_menu_context(self, household_id, meal_date):
            ctx = super().load_menu_context(household_id, meal_date)
            ctx["household_challenge"] = (
                None
                if status == "no_current"
                else {
                    "vegetable": "당근",
                    "start_date": "2026-11-18",
                    "previous_vegetables": ["무"],
                }
            )
            return ctx

        def suggest_next_challenge(self, conditions, *, start_date, as_of, previous_vegetables):
            assert status != "no_current"
            assert conditions["challenge"]["vegetable"] == "당근"
            assert start_date == date(2026, 11, 18)
            assert as_of == date.fromisoformat(MEAL_DATE)
            assert previous_vegetables == ["무"]
            return {"status": status, "vegetable": "브로콜리" if status == "suggest" else "당근"}

    tools = ChallengeTools()
    _, job = start(tools)
    assert job.pending["challenge_status"]["status"] == status
    ranked = next(args["conditions"] for name, args in tools.calls if name == "rank_menus")
    assert ranked.get("challenge") == ({"vegetable": "당근"} if status == "keep" else None)


# ---- one school-meal source per child (siblings at different institutions) ----


def _lunch(source_id, status, *items, reason=None):
    meal = {"source_id": source_id, "date": MEAL_DATE, "meal": "lunch", "status": status}
    meal["items"] = [
        {"menu": name, "main_category": main, "cooking_type": cooking, "food_groups": groups}
        for name, main, cooking, groups in items
    ]
    if reason:
        meal["reason"] = reason
    return meal


RICE = ("흰쌀밥", "밥", "밥", ["곡류"])
CURRY = ("카레라이스", "카레", "덮밥", ["곡류", "채소"])
SOUP = ("미역국", "국", "국", ["채소"])
SPECIAL = ("특식", None, None, None)


def test_one_source_keeps_the_tool_result_unchanged():
    meal = _lunch("school-1", "ok", RICE)
    assert merge_lunches([meal]) is meal


def test_lunches_of_every_child_are_joined_for_overlap():
    school = _lunch("school-1", "ok", RICE, SOUP)
    daycare = _lunch("photo:어린이집", "ok", CURRY, RICE)

    merged = merge_lunches([school, daycare])

    assert merged["status"] == "ok"
    assert merged["source_ids"] == ["school-1", "photo:어린이집"]
    assert [item["menu"] for item in merged["items"]] == ["흰쌀밥", "미역국", "카레라이스"]
    # A curry dinner overlaps the younger child's daycare lunch, not the school lunch.
    assert not meal_overlaps(school, "카레", "덮밥")
    assert meal_overlaps(merged, "카레", "덮밥")


@pytest.mark.parametrize(
    ("meals", "status", "reason"),
    [
        ([_lunch("a", "ok", RICE), _lunch("b", "none")], "ok", None),
        ([_lunch("a", "cached", RICE), _lunch("b", "cached", SOUP)], "cached", None),
        ([_lunch("a", "cached", RICE), _lunch("b", "ok", SOUP)], "ok", None),
        ([_lunch("a", "ok", RICE), _lunch("b", "mapping_failed", SPECIAL)], "partial", None),
        ([_lunch("a", "mapping_failed", SPECIAL), _lunch("b", "none")], "mapping_failed", None),
        (
            [
                _lunch("a", "none", reason="confirmed_no_meal"),
                _lunch("b", "none", reason="confirmed_no_meal"),
            ],
            "none",
            "confirmed_no_meal",
        ),
        (
            [_lunch("a", "none", reason="confirmed_no_meal"), _lunch("b", "none")],
            "none",
            None,
        ),
        (
            [_lunch("a", "none", reason="conflicting_records"), _lunch("b", "none")],
            "none",
            "conflicting_records",
        ),
    ],
)
def test_merged_status_follows_build_school_meal(meals, status, reason):
    merged = merge_lunches(meals)
    assert merged["status"] == status
    assert merged.get("reason") == reason
    if status == "none":
        assert merged["items"] == []


class SiblingTools(FakeTools):
    """Two children at different institutions; a third shares the first school."""

    def load_menu_context(self, household_id, meal_date):
        return {
            **super().load_menu_context(household_id, meal_date),
            "school_sources": [
                {"child_id": "k1", "source_id": "school-1", "schedules": ["s1"]},
                {"child_id": "k2", "source_id": "photo:어린이집", "schedules": ["d1"]},
                {"child_id": "k3", "source_id": "school-1", "schedules": ["s1"]},
            ],
        }

    def build_school_meal(self, schedules, *, source_id, meal_date, allergies):
        self.calls.append(("build_school_meal", {"source_id": source_id, "rows": schedules}))
        if source_id == "school-1":
            return _lunch(source_id, "ok", RICE)
        return _lunch(source_id, "ok", CURRY)


def test_graph_a_checks_dinner_against_every_childs_lunch():
    tools = SiblingTools()
    runner, job = start(tools)

    built = [kw for name, kw in tools.calls if name == "build_school_meal"]
    assert built == [
        {"source_id": "school-1", "rows": ["s1"]},
        {"source_id": "photo:어린이집", "rows": ["d1"]},
    ]
    meal = dict(tools.calls)["rank_menus"]["conditions"]["school_meal"]
    assert [item["menu"] for item in meal["items"]] == ["흰쌀밥", "카레라이스"]
    assert job.pending["lunch_food_groups"]["lunch"] == ["곡류", "채소"]


class OneUnsetTools(FakeTools):
    """k1's parent confirmed no meal today; k2 has no source yet."""

    def load_menu_context(self, household_id, meal_date):
        return {
            **super().load_menu_context(household_id, meal_date),
            "school_sources": [
                {"child_id": "k1", "source_id": "school-1", "schedules": ["s1"]},
                {"child_id": "k2", "source_id": None, "schedules": []},
            ],
        }

    def build_school_meal(self, schedules, *, source_id, meal_date, allergies):
        self.calls.append(("build_school_meal", {"source_id": source_id, "rows": schedules}))
        return _lunch(source_id, "none", reason="confirmed_no_meal")


def test_one_childs_no_meal_is_not_the_households_when_a_sibling_has_no_source():
    tools = OneUnsetTools()
    runner, job = start(tools)

    assert [kw for name, kw in tools.calls if name == "build_school_meal"] == [
        {"source_id": "school-1", "rows": ["s1"]}
    ]
    meal = dict(tools.calls)["rank_menus"]["conditions"]["school_meal"]
    assert meal["status"] == "none" and meal["items"] == []
    # k2's lunch is unknown: "every child confirmed no meal" must not be claimed.
    assert "reason" not in meal
    assert meal["source_ids"] == ["school-1", None]


def test_one_child_with_a_source_alone_keeps_the_confirmed_no_meal():
    class OnlyChild(OneUnsetTools):
        def load_menu_context(self, household_id, meal_date):
            ctx = super().load_menu_context(household_id, meal_date)
            return {**ctx, "school_sources": ctx["school_sources"][:1]}

    tools = OnlyChild()
    runner, job = start(tools)

    meal = dict(tools.calls)["rank_menus"]["conditions"]["school_meal"]
    assert meal["reason"] == "confirmed_no_meal"


def test_children_without_any_source_continue_without_lunch_info():
    class NoSourceTools(FakeTools):
        def load_menu_context(self, household_id, meal_date):
            return {
                **super().load_menu_context(household_id, meal_date),
                "school_sources": [{"child_id": "k1", "source_id": None, "schedules": []}],
            }

    tools = NoSourceTools()
    runner, job = start(tools)

    assert "build_school_meal" not in dict(tools.calls)
    assert dict(tools.calls)["rank_menus"]["conditions"]["school_meal"]["status"] == "none"


def test_stock_refresh_and_manual_refresh_keep_same_a4_job():
    second = {**CANDIDATE, "candidate_id": "C002", "menu_id": "C002", "name": "돼지고기볶음"}

    class RefreshTools(FakeTools):
        stock = [{"ingredient_id": "tofu", "present": True}]

        def load_ranking_stock(self):
            return self.stock

        def rank_menus(self, conditions, **kw):
            self.calls.append(("rank_menus", kw))
            ordered = [second, CANDIDATE] if len(self.stock) > 1 else [CANDIDATE, second]
            unseen = [c for c in ordered if c["menu_id"] not in kw.get("shown_menu_ids", [])]
            return {"candidates": unseen[:1], "rejected": [], "exhausted": not unseen}

        def recheck_candidates(self, conditions, candidates, *, stock=None):
            return {"candidates": candidates, "dropped": []}

    tools = RefreshTools()
    runner, job = start(tools)
    assert job.pending["options"][0]["candidate_id"] == "C001"
    tools.stock.append({"ingredient_id": "pork", "present": True})
    job = answer(runner, job, {"refresh": "stock"})
    assert job.pending["kind"] == "choose_menu"
    assert job.pending["options"][0]["candidate_id"] == "C002"
    job = answer(runner, job, {"refresh": "next"})
    assert job.pending["options"][0]["candidate_id"] == "C001"
    job = answer(runner, job, {"refresh": "next"})
    assert job.pending["refresh_exhausted"] is True
    assert job.pending["options"][0]["candidate_id"] == "C001"
    job = answer(runner, job, {"refresh": "restore"})
    assert job.pending["refresh_restored"] is True
    assert job.pending["options"][0]["candidate_id"] == "C002"
    assert len([call for call in tools.calls if call[0] == "rank_menus"]) == 4
    with pytest.raises(InvalidAnswer):
        answer(runner, job, {"refresh": "next"})
    with pytest.raises(JobForbidden):
        answer(runner, job, {"refresh": "stock"}, role="member")
    job = answer(runner, job, {"candidate_id": "C002"})
    assert job.pending["kind"] == "submit_fridge_image"


@pytest.mark.parametrize("all_invalid", [False, True])
def test_exhaustion_keeps_restore_available_when_last_page_is_invalid(all_invalid):
    second = {**CANDIDATE, "candidate_id": "C002", "menu_id": "C002", "name": "돼지고기볶음"}

    class ChangedFamilyTools(FakeTools):
        blocked = set()
        stock = [{"ingredient_id": "broccoli", "present": True}]

        def load_ranking_stock(self):
            return self.stock

        def rank_menus(self, conditions, **kw):
            eligible = [c for c in (CANDIDATE, second) if c["menu_id"] not in self.blocked]
            unseen = [c for c in eligible if c["menu_id"] not in kw.get("shown_menu_ids", [])]
            return {
                "candidates": unseen[:1],
                "rejected": [],
                "exhausted": bool(eligible) and not unseen,
            }

        def recheck_candidates(self, conditions, candidates, *, stock=None):
            assert stock == self.stock
            return {
                "candidates": [c for c in candidates if c["menu_id"] not in self.blocked],
                "dropped": [],
            }

    tools = ChangedFamilyTools()
    runner, job = start(tools)
    job = answer(runner, job, {"refresh": "next"})
    assert job.pending["options"][0]["candidate_id"] == "C002"
    tools.blocked = {"C001", "C002"} if all_invalid else {"C002"}
    job = answer(runner, job, {"refresh": "next"})
    if all_invalid:
        assert job.status == "done" and job.result["reason"] == "no_candidate"
    else:
        assert job.status == "waiting"
        assert job.pending["kind"] == "choose_menu"
        assert job.pending["refresh_exhausted"] is True
        assert job.pending["options"] == []
        job = answer(runner, job, {"refresh": "restore"})
        assert job.pending["options"][0]["candidate_id"] == "C001"
        assert job.pending["refresh_restored"] is True
