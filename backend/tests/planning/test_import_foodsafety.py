"""식품안전나라 COOKRCP01 → R3 등록 초안 (offline, saved sample rows)."""

import datetime as dt
import io
import json
from pathlib import Path

import pytest

from app.planning.importers import foodsafety as fs

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "cookrcp01_sample.json"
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


def test_missing_nutrition_and_unicode_fraction_in_complete_draft(seed):
    draft = fs.to_draft(
        {
            "RCP_NM": "테스트",
            "RCP_PARTS_DTLS": "고명\n우유 ½컵",
            "INFO_CAR": None,
            "INFO_PRO": "0",
            "INFO_FAT": "",
        },
        seed,
        TODAY,
    )
    assert draft["nutrition_per_serving"] == {
        "kcal": None,
        "carbohydrate_g": None,
        "protein_g": 0.0,
        "fat_g": None,
        "sodium_mg": None,
    }
    (milk,) = draft["ingredients"]
    assert milk["name"] == "우유"
    assert milk["group"] == "고명"
    assert milk["amount"] == {"value": 0.5, "unit": "컵"}
    assert milk["suggested_allergens"] == ["milk"]


def test_bare_ingredients_keep_missing_amounts_and_allergen_suggestions(seed):
    draft = fs.to_draft(
        {"RCP_NM": "테스트", "RCP_PARTS_DTLS": "우유\n소금 약간\n낯선 재료"},
        seed,
        TODAY,
    )
    milk, salt, unknown = draft["ingredients"]
    assert (milk["name"], milk["group"], milk["amount"]) == ("우유", None, None)
    assert draft["review"]["suggested_allergens"] == ["milk"]
    assert (salt["name"], salt["group"], salt["note"]) == ("소금", None, "약간")
    assert (unknown["name"], unknown["amount"]) == ("낯선 재료", None)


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


def test_steps_are_cleaned_and_mixing_steps_flagged(drafts):
    steps = drafts["FS-28"]["steps"]
    assert steps[0]["text"] == "손질된 새우를 끓는 물에 데쳐 건진다."
    assert not any(s["text"].endswith(("a", "b", "c")) for s in steps)
    assert drafts["FS-28"]["review"]["steps_mixing_or_mincing"] == [2, 3]  # 갈아, 다져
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


@pytest.mark.parametrize(
    ("raw", "name", "value", "unit", "note"),
    [
        ("당근(20g)", "당근", 20.0, "g", None),
        ("애호박(1/2개)", "애호박", 0.5, "개", None),
        ("브로콜리(¼개)", "브로콜리", 0.25, "개", None),
        ("물 300ml(1½컵)", "물", 300.0, "ml", "1½컵"),
        ("오리고기(훈제오리 가슴살, 150g)", "오리고기", 150.0, "g", "훈제오리 가슴살"),
        ("그린커리", "그린커리", None, None, None),
        ("설탕적당량", "설탕", None, None, "적당량"),
    ],
)
def test_ingredient_formats(raw, name, value, unit, note):
    entry = fs._parse_item(raw, None)
    assert entry["name"] == name and entry["note"] == note
    if value is None:
        assert entry["amount"] is None
    else:
        assert entry["amount"] == {"value": value, "unit": unit}


@pytest.mark.parametrize(
    ("text", "servings", "first"),
    [
        ("[ 2인분 ] 양파(25g), 삼겹살(200g)", 2, "양파"),
        ("2인분 기준<br>양파(1개)", 2, "양파"),
        ("재료 1인분 봄동 10g", 1, "봄동"),
        ("[추가 재료] 두부(150g)", None, "두부"),
    ],
)
def test_servings_and_bracket_groups(text, servings, first):
    items, got = fs.parse_ingredients(text, "테스트")
    assert got == servings and items[0]["name"] == first


def test_spoon_abbreviations_and_equals():
    assert fs._parse_item("꿀(1Ts)", None)["amount"] == {"value": 1.0, "unit": "Ts"}
    assert fs._parse_item("소금(0.4ts)", None)["amount"] == {"value": 0.4, "unit": "ts"}
    assert fs._parse_item("물(4컵=800g)", None)["amount"] == {"value": 800.0, "unit": "g"}


def test_api_key_is_sent_over_https():
    assert fs.build_url("test-key", 1, 1).startswith("https://")
