"""식품안전나라 COOKRCP01 → R3 등록 초안 (offline, saved sample rows)."""

import datetime as dt
import io
import json
from pathlib import Path

import pytest

from app.r3.importers import foodsafety as fs

FIXTURE = Path(__file__).parent / "fixtures" / "cookrcp01_sample.json"
TODAY = dt.date(2026, 11, 21)


@pytest.fixture(scope="module")
def rows():
    return json.loads(FIXTURE.read_text("utf-8"))["COOKRCP01"]["row"]


@pytest.fixture(scope="module")
def drafts(rows, seed):
    return {d["draft_id"]: d for d in fs.drafts_from_rows(rows, seed, TODAY)}


def test_every_draft_keeps_source_and_stays_a_draft(drafts):
    assert set(drafts) == {"FS-28", "FS-29", "FS-31", "FS-32", "FS-33"}
    for draft in drafts.values():
        assert draft["status"] == "draft"
        assert draft["source"]["service"] == "COOKRCP01"
        assert draft["source"]["fetched_on"] == "2026-11-21"
        assert draft["review"]["allergens_confirmed"] is False


def test_ingredients_parse_amount_note_group_and_master_id(drafts):
    by_name = {i["name"]: i for i in drafts["FS-28"]["ingredients"]}
    assert by_name["연두부"]["amount"] == {"value": 75.0, "unit": "g"}
    assert by_name["연두부"]["note"] == "3/4모"
    assert by_name["달걀"]["ingredient_id"] == "egg"
    assert by_name["시금치"]["group"] == "고명"
    assert "새우두부계란찜" not in by_name  # repeated title line skipped

    sesame = next(i for i in drafts["FS-29"]["ingredients"] if i["name"] == "참깨")
    assert sesame["amount"] is None and sesame["note"] == "약간"
    assert drafts["FS-29"]["servings_in_source"] == 1
    assert drafts["FS-28"]["review"]["servings_unknown"] is True


def test_allergen_suggestions_are_listed_for_review(drafts):
    assert drafts["FS-28"]["review"]["suggested_allergens"] == ["egg", "milk", "shrimp", "soybean"]
    peanut = next(i for i in drafts["FS-32"]["ingredients"] if i["name"] == "다진 땅콩")
    assert peanut["suggested_allergens"] == ["peanut"]  # 땅콩 is not 대두


def test_steps_are_cleaned_and_hidden_forms_flagged(drafts):
    steps = drafts["FS-28"]["steps"]
    assert steps[0]["text"] == "손질된 새우를 끓는 물에 데쳐 건진다."
    assert not any(s["text"].endswith(("a", "b", "c")) for s in steps)
    assert drafts["FS-28"]["review"]["steps_with_hidden_form_words"] == [2, 3]  # 갈아, 다져
    soup = drafts["FS-33"]["steps"]
    assert soup[0]["source_no"] == 2 and soup[0]["no"] == 1  # empty MANUAL01 skipped


def test_dinner_filter_and_nutrition(rows, seed):
    dessert = {**rows[0], "RCP_SEQ": "999", "RCP_PAT2": "후식"}
    ids = [d["draft_id"] for d in fs.drafts_from_rows(rows + [dessert], seed, TODAY)]
    assert "FS-999" not in ids
    every = fs.drafts_from_rows([dessert], seed, TODAY, dinner_only=False)
    assert every[0]["nutrition_per_serving"]["kcal"] == 220.0


class FakeResponse(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def test_fetch_pages_and_hides_the_key_on_errors(rows):
    calls = []

    def opener(url, timeout):
        calls.append(url)
        body = {"COOKRCP01": {"RESULT": {"CODE": "INFO-000"}, "row": rows[:1]}}
        return FakeResponse(json.dumps(body).encode())

    got = fs.fetch_rows("SECRET-KEY", 1, 250, opener=opener)
    assert len(got) == 3 and len(calls) == 3
    assert calls[0].endswith("/COOKRCP01/json/1/100") and calls[2].endswith("/201/250")

    def failing(url, timeout):
        raise OSError(f"cannot reach {url}")

    with pytest.raises(fs.ImportError_) as err:
        fs.fetch_rows("SECRET-KEY", 1, 10, opener=failing)
    assert "SECRET-KEY" not in str(err.value)

    def bad_key(url, timeout):
        body = {"COOKRCP01": {"RESULT": {"CODE": "INFO-100", "MSG": "인증키가 유효하지 않습니다."}}}
        return FakeResponse(json.dumps(body).encode())

    with pytest.raises(fs.ImportError_, match="INFO-100"):
        fs.fetch_rows("SECRET-KEY", 1, 10, opener=bad_key)


def test_cli_requires_key(tmp_path, monkeypatch):
    monkeypatch.delenv("FOODSAFETY_API_KEY", raising=False)
    assert fs.main(["--out", str(tmp_path / "x.json")]) == 2


def test_repeated_rows_become_one_draft(rows, seed):
    assert len(fs.drafts_from_rows(rows + rows, seed, TODAY)) == len(rows)
