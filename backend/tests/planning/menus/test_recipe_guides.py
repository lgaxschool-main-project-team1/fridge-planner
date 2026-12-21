"""Beginner recipe guides (recipe_guides.py): sourced aids and checked AI rewrites only."""

import json

from app.planning import recipe_guides as rg
from app.planning.catalog import is_data_reviewed, load_catalog, offerable_menus
from app.planning.importers.recipe_guides_build import (
    DRAFTS,
    _recipe_words,
    foreign_names,
    own_names,
)

CUES = json.loads(rg.CUES.read_text("utf-8"))


def _step(no, text):
    return {"no": no, "text": text, "minutes": 0}


def _steps(*texts):
    return {"common": [_step(i + 1, t) for i, t in enumerate(texts)], "adult": [], "child": []}


def test_every_aid_has_an_official_source():
    sources = CUES["sources"]
    for kind in ("before_start", "cues", "terms"):
        for item in CUES[kind]:
            assert item["sources"] and set(item["sources"]) <= set(sources), item["id"]
    assert all(s["url"].startswith("https://") and s["quote"] for s in sources.values())


def test_rewrite_keeps_numbers_heat_ingredients_and_tools():
    source = _steps("시금치를 다져 찜기에 넣고 중간 불에서 10분 정도 찐다.")
    words = "시금치 찜기 중간 불 10분"

    def check(text, foreign=()):
        rewrite = {"common": [{"no": 1, "title": "시금치 찌기", "text": text}]}
        return rg.rewrite_problems(source, rewrite, words, list(foreign))

    assert check("시금치를 다져요. 찜기에 넣고 중간 불에서 10분 정도 쪄요.") == []
    assert check("시금치를 다져요. 찜기에 넣고 중간 불에서 15분 정도 쪄요.")  # number
    assert check("시금치를 다져요. 찜기에 넣고 센 불에서 10분 정도 쪄요.")  # heat
    assert check("시금치를 다져요. 냄비에 넣고 중간 불에서 10분 정도 쪄요.")  # tool
    assert check("시금치와 버터를 찜기에 넣고 중간 불에서 10분 쪄요.", ["버터"])  # ingredient
    assert check("영양 많은 시금치를 찜기에 넣고 중간 불에서 10분 쪄요.")  # claim
    assert rg.rewrite_problems(source, {"common": []}, words, [])  # step dropped


def test_step_reference_numbers_are_not_counted():
    source = _steps("새우(1)를 섞고 2와 밥을 넣어 물 600g와 끓인다.")
    rewrite = {
        "common": [
            {"no": 1, "title": "새우 섞기", "text": "데친 새우와 소스, 밥을 물 600g와 끓여요."}
        ]
    }
    assert rg.rewrite_problems(source, rewrite, "새우 소스 밥 물", []) == []
    rewrite["common"][0]["text"] = "데친 새우와 소스, 밥을 물 500g와 끓여요."
    assert rg.rewrite_problems(source, rewrite, "새우 소스 밥 물", [])


def test_a_reference_is_spelled_out_only_with_ingredients_already_named():
    source = _steps("당근과 애호박을 채 썬다.", "1의 재료를 볶는다.")
    names = ["당근", "애호박", "양파"]

    def rewrite(second):
        return {
            "common": [
                {"no": 1, "title": "채소 썰기", "text": "당근과 애호박을 채 썰어요."},
                {"no": 2, "title": "채소 볶기", "text": second},
            ]
        }

    words = "당근 애호박 양파 채 썬다 볶는다"
    ok = rg.rewrite_problems(source, rewrite("채 썬 당근과 애호박을 볶아요."), words, [], names)
    guess = rg.rewrite_problems(source, rewrite("채 썬 당근과 양파를 볶아요."), words, [], names)
    assert ok == [] and guess


def test_rewrite_leaves_no_step_number_wrong_ending_or_long_sentence():
    source = _steps("갈비를 재운다.", "①의 갈비를 구워 자른다.")

    def check(second):
        rows = [("갈비 재우기", "갈비를 재워요."), ("갈비 굽기", second)]
        rewrite = {
            "common": [{"no": i + 1, "title": t, "text": x} for i, (t, x) in enumerate(rows)]
        }
        return rg.rewrite_problems(source, rewrite, "갈비 재운다 구워 자른다", [])

    assert check("재운 갈비를 구워요. 구운 갈비를 잘라요.") == []
    assert check("①의 갈비를 구워요. 구운 갈비를 잘라요.")
    assert check("재운 갈비를 굽어요. 구운 갈비를 자러요.")
    assert check("재운 갈비를 구워서 " + "갈비를 " * 14 + "잘라요.")


def test_banned_stem_inside_an_ingredient_name_is_allowed():
    source = _steps("영양부추를 썬다.")
    ok = {"common": [{"no": 1, "title": "부추 썰기", "text": "영양부추를 썰어요."}]}
    bad = {"common": [{"no": 1, "title": "부추 썰기", "text": "영양 많은 영양부추를 썰어요."}]}
    assert rg.rewrite_problems(source, ok, "영양부추를 썬다.", []) == []
    assert rg.rewrite_problems(source, bad, "영양부추를 썬다.", [])


def test_cues_go_where_the_food_is_cooked():
    combo = {
        "ingredients": [{"name": "칵테일새우"}, {"name": "달걀"}],
        "common_steps": _steps(
            "손질된 새우를 끓는 물에 데쳐 건진다.",
            "연두부, 달걀을 믹서에 넣고 간 뒤 새우(1)를 섞는다.",
            "혼합물 그릇(2)을 찜기에 넣고 중간 불에서 10분 정도 찐다.",
        )["common"],
    }
    aids = rg.attach_aids(combo)
    assert set(aids["at"]["common:1"]["cues"]) == {"shrimp", "blanch"}
    assert set(aids["at"]["common:3"]["cues"]) == {"egg", "steam"}  # 달걀물 is steamed at 3
    assert aids["before_start"] == ["hand", "raw_hand", "raw_board", "egg_hand"]
    assert aids["tools"] == ["찜기", "믹서"]
    # Not carried to a later step that does not cook what the egg step made.
    combo["common_steps"][2]["text"] = "양배추를 찜기에 넣고 5분 찐다."
    assert "egg" not in rg.attach_aids(combo)["at"].get("common:3", {"cues": []})["cues"]


def test_broth_is_not_meat_and_runny_egg_gets_no_egg_cue():
    combo = {
        "ingredients": [{"name": "닭뼈육수"}, {"name": "달걀"}],
        "common_steps": _steps("닭뼈육수를 끓인다.", "달걀을 반숙으로 삶는다.")["common"],
    }
    cues = {c for slot in rg.attach_aids(combo)["at"].values() for c in slot["cues"]}
    assert "meat" not in cues and "egg" not in cues


def test_tip_keeps_cooking_advice_only():
    assert rg.keep_tip("노란콩은 물에 충분히 불려야 잘 갈아진다.", "", []) is not None
    assert rg.keep_tip("칼륨이 풍부한 시금치로 맛을 내요.", "", []) is None
    assert rg.keep_tip("두부 대신 순두부를 넣어도 좋아요.", "", []) is None
    assert rg.keep_tip("다시마 물로 소금을 줄였어요.", "", []) is None
    assert rg.keep_tip("잣을 올려 마무리해요.", "", ["잣"]) is None


def test_stored_guides_match_their_menus_and_pass_the_checks():
    catalog = load_catalog(include_imported=True)
    records = json.loads(rg.GUIDES.read_text("utf-8"))
    combos = {(c["combo_id"], c["version"]): c for c in catalog.combos}
    drafts = {
        f"F{int(d['source']['rcp_seq']):04d}": d for d in json.loads(DRAFTS.read_text("utf-8"))
    }
    names = sorted({i["name"] for i in catalog.ingredients.values() if len(i["name"]) >= 2})
    for record in records:
        combo = combos[(record["combo_id"], record["version"])]
        assert rg.record_problems(record, CUES) == []
        assert record["steps_sha256"] == rg.steps_hash(combo)
        if record["steps"] is not None:
            # A guide is checked against the steps before the #517 notes and adult-only pepper.
            steps = {
                scope: [{**x, "text": x.get("source_text", x["text"])} for x in rows]
                for scope, rows in rg.steps_of(combo).items()
            }
            source = {**combo, "common_steps": steps["common"]}
            source["finishes"] = {k: steps[k] for k in combo["finishes"] if k in steps}
            words = _recipe_words(source, drafts.get(record["combo_id"]))
            foreign = foreign_names(names, words)
            assert (
                rg.rewrite_problems(steps, record["steps"], words, foreign, own_names(combo)) == []
            )
    assert all("guide" in c for c in catalog.combos)


def test_guide_changes_no_menu_content(monkeypatch):
    with_guides = load_catalog(include_imported=True)
    monkeypatch.setattr(rg, "GUIDES", rg.GUIDES.with_name("missing.json"))
    without = load_catalog(include_imported=True)
    strip = [{k: v for k, v in c.items() if k != "guide"} for c in with_guides.combos]
    assert strip == list(without.combos)
    assert sum(map(is_data_reviewed, with_guides.combos)) == sum(
        map(is_data_reviewed, without.combos)
    )
    assert len(offerable_menus(with_guides, reviewed=True)) == len(
        offerable_menus(without, reviewed=True)
    )


def test_changed_steps_drop_the_guide(monkeypatch, tmp_path):
    catalog = load_catalog(include_imported=True)
    combo = next(c for c in catalog.combos if c["combo_id"] == "F0028")
    record = next(r for r in json.loads(rg.GUIDES.read_text("utf-8")) if r["combo_id"] == "F0028")
    path = tmp_path / "guides.json"
    path.write_text(json.dumps([{**record, "steps_sha256": "sha256:old"}]), "utf-8")
    monkeypatch.setattr(rg, "GUIDES", path)
    fresh = {k: v for k, v in combo.items() if k != "guide"}
    rg.apply_recipe_guides([fresh])
    assert "guide" not in fresh


def test_rewrite_may_not_add_a_cue_or_drop_an_ingredient():
    source = _steps("양파와 당근을 채 썰어 볶는다.")
    names = ["양파", "당근"]

    def check(text):
        rewrite = {"common": [{"no": 1, "title": "채소 볶기", "text": text}]}
        return rg.rewrite_problems(source, rewrite, "양파 당근 채 썰어 볶는다", [], names)

    assert check("양파와 당근을 가늘고 길게 채 썰어 볶아요.") == []  # 채's own meaning
    assert check("양파와 당근을 채 썰어 투명해질 때까지 볶아요.")  # cue not in the source
    assert check("양파를 채 썰어 볶아요.")  # 당근 dropped


def test_soft_egg_recipe_gets_no_firm_egg_cue():
    combo = {
        "ingredients": [{"name": "달걀"}],
        "common_steps": _steps("달걀을 넣고 수란을 만든다.")["common"],
    }
    cues = {c for slot in rg.attach_aids(combo)["at"].values() for c in slot["cues"]}
    assert "egg" not in cues


def test_vague_sauce_steps_name_only_the_recipes_own_ingredients():
    """A bare 소스 step cannot be cooked; the names it adds are on the allergy-checked list."""
    menu = load_catalog(include_imported=True).get("F0372", 1)
    text = menu["guide"]["steps"]["common"][0]["text"]
    names = {i["name"] for i in menu["ingredients"]}
    # 흰후추 goes to the adult share only (#517), so the shared step no longer names it.
    for name in ("블루베리잼", "다진마늘", "포도주", "올리고당", "볶은소금"):
        assert name in text and name in names


def test_doneness_cues_use_korean_sources_only():
    assert not any("foodsafety.gov" in s["url"] for s in CUES["sources"].values())


def test_broth_is_explained_only_when_it_is_an_ingredient():
    def terms(*names):
        combo = {**_steps("육수를 넣고 끓인다."), "finishes": {}, "ingredients": []}
        combo["common_steps"] = combo["common"]
        combo["ingredients"] = [{"name": n} for n in names]
        return rg.attach_aids(combo)["at"].get("common:1", {"terms": []})["terms"]

    assert "broth" in terms("육수")
    assert "broth" not in terms("멸치", "물")
