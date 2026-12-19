"""Build ``reviews/recipe_guides.json`` (see ``app.planning.recipe_guides``).

    python -m app.planning.importers.recipe_guides_build inputs OUT_DIR [--ids F0028] [--batch 40]
    (AI rewrites each OUT_DIR/in_*.json into OUT_DIR/out_*.json, following PROMPT)
    python -m app.planning.importers.recipe_guides_build merge OUT_DIR
    python -m app.planning.importers.recipe_guides_build retry OUT_DIR   (once, then merge)

``merge`` keeps a rewrite only when ``rewrite_problems`` finds nothing; any other menu
still gets its sourced aids and shows its original step text. It writes every latest
menu version, so re-running it replaces the whole file.
"""

import json
import sys
from pathlib import Path

from app.planning import recipe_guides as rg
from app.planning.catalog import DATA_DIR, load_catalog

DRAFTS = DATA_DIR / "imports" / "foodsafety_drafts.json"
PROMPT = """아래 JSON의 각 레시피 단계를 요리를 처음 하는 사람이 따라 할 수 있게 다시 써 주세요.
규칙:
1. 단계 하나는 그 단계 원문만 다시 씁니다. 단계 번호(no)와 개수는 그대로 둡니다.
2. text: 해요체로 자연스럽게 씁니다. 한 문장에는 이어지는 동작 한두 개만 담고(예: "부추는 씻어 물기를 빼고 5cm 길이로 썰어요."), 같은 재료 이름을 문장마다 반복하지 않습니다. 원문의 동작 순서를 지킵니다. 무엇을 어디에 넣는지 분명히 씁니다.
3. 원문에 있는 숫자·단위·시간·불 세기는 모두 그대로 씁니다. 원문에 없는 숫자·시간·온도·불 세기·분량은 절대 쓰지 않습니다.
4. 원문에 없는 재료·도구·양념·조리법·감각 신호(색, 소리 등)를 더하지 않습니다. 그릇·볼·접시·숟가락만 예외입니다.
5. '새우(1)', '①' 같은 앞 단계 참조는 그 결과물 이름으로 바꿉니다(예: 데친 새우). 이때 숫자는 쓰지 않습니다.
6. title: 이 단계를 2~12자 명사구로(예: 새우 데치기, 달걀물 만들기). 숫자를 넣지 않습니다.
7. 영양·건강·효능·칼로리 표현을 쓰지 않습니다.
출력: 입력과 같은 키를 가진 JSON 하나만 출력합니다. 형식
{"<key>": {"common": [{"no": 1, "title": "...", "text": "..."}], "adult": [...], "child": [...]}}
빈 목록은 빈 목록으로 둡니다. JSON 밖에는 아무것도 쓰지 않습니다.
problems_last_time이 있으면 지난번 답이 그 이유로 거절된 것이니, 원문 표현을 더 그대로 따라 고쳐 씁니다
(예: 원문에 없는 재료 이름 대신 원문 표현, 앞 단계 참조는 '준비한 재료'처럼 이름 없이).
"""  # noqa: E501


def _versions(catalog):
    latest = {}
    for combo in catalog.combos:
        key = (combo["combo_id"], combo["version"])
        latest[key] = combo
    return latest


def _drafts():
    drafts = json.loads(DRAFTS.read_text("utf-8"))
    return {f"F{int(d['source']['rcp_seq']):04d}": d for d in drafts}


def _recipe_words(combo, draft):
    words = [combo["name"]] + [i["name"] for i in combo["ingredients"]]
    words += [s["text"] for rows in rg.steps_of(combo).values() for s in rows]
    if draft:
        words += [i["raw"] for i in draft["ingredients"]] + [s["text"] for s in draft["steps"]]
    text = " ".join(words).replace("전자렌지", "전자레인지").replace("냉수", "냉수 찬물")
    # 계란 and 달걀 are one food; the rewrite may use either.
    return f"{text} {text.replace('계란', '달걀')} {text.replace('달걀', '계란')}"


def own_names(combo):
    return sorted({i["name"] for i in combo["ingredients"] if len(i["name"]) >= 2})


def foreign_names(names, words):
    """Catalog names the recipe does not have. 달걀물·생강즙·현미밥 are made from the
    recipe's own 달걀·생강·현미 and 불린 쌀 is its own 쌀, so they are not new."""
    return [
        n
        for n in names
        if n not in words
        and not (n[-1] in "물즙밥" and n[:-1] in words)
        and not (" " in n and n.rsplit(" ", 1)[1] in words)
    ]


def inputs(out_dir: Path, ids: set[str] | None, batch: int) -> None:
    catalog = load_catalog(include_imported=True)
    items = {
        f"{cid}:v{ver}": {
            "menu": combo["name"],
            **{
                scope: [{"no": s["no"], "text": s["text"]} for s in rows]
                for scope, rows in rg.steps_of(combo).items()
            },
        }
        for (cid, ver), combo in _versions(catalog).items()
        if ids is None or cid in ids
    }
    out_dir.mkdir(parents=True, exist_ok=True)
    keys = sorted(items)
    for n, start in enumerate(range(0, len(keys), batch)):
        chunk = {k: items[k] for k in keys[start : start + batch]}
        (out_dir / f"in_{n:03d}.json").write_text(
            json.dumps(chunk, ensure_ascii=False, indent=1), "utf-8"
        )
    (out_dir / "PROMPT.txt").write_text(PROMPT, "utf-8")
    print(f"{len(items)} menus in {n + 1} batches")


def retry(out_dir: Path) -> None:
    """One more try for the rewrites ``merge`` refused, told what was wrong.

    Writes ``in_retry.json``; its ``out_retry.json`` sorts after ``out_NNN`` and wins."""
    failed = json.loads((out_dir / "failed.json").read_text("utf-8"))
    items = {}
    for path in sorted(out_dir.glob("in_[0-9]*.json")):
        items.update(json.loads(path.read_text("utf-8")))
    chunk = {k: {**items[k], "problems_last_time": failed[k]} for k in sorted(failed)}
    (out_dir / "in_retry.json").write_text(json.dumps(chunk, ensure_ascii=False, indent=1), "utf-8")
    print(f"{len(chunk)} menus to retry")


def merge(out_dir: Path) -> None:
    catalog = load_catalog(include_imported=True)
    drafts = _drafts()
    names = sorted({i["name"] for i in catalog.ingredients.values() if len(i["name"]) >= 2})
    rewrites = {}
    for path in sorted(out_dir.glob("out_*.json")):
        text = path.read_text("utf-8").strip()
        text = text[text.index("{") : text.rindex("}") + 1]
        rewrites.update(json.loads(text))
    records, failed, tips = [], {}, 0
    for (cid, ver), combo in sorted(_versions(catalog).items()):
        draft = drafts.get(cid)
        words = _recipe_words(combo, draft)
        foreign = foreign_names(names, words)
        rewrite = rewrites.get(f"{cid}:v{ver}")
        steps = None
        if rewrite is not None:
            problems = rg.rewrite_problems(
                rg.steps_of(combo), rewrite, words, foreign, own_names(combo)
            )
            if problems:
                failed[f"{cid}:v{ver}"] = problems
            else:
                steps = {s: rewrite.get(s) or [] for s in rg.SCOPES}
        tip = rg.keep_tip(draft and draft.get("tip"), words, foreign)
        tips += bool(tip)
        records.append(
            {
                "combo_id": cid,
                "version": ver,
                "steps_sha256": rg.steps_hash(combo),
                "method": rg.METHOD,
                "steps": steps,
                "aids": rg.attach_aids(combo),
                "tip": tip,
            }
        )
    rg.GUIDES.write_text(json.dumps(records, ensure_ascii=False, indent=1) + "\n", "utf-8")
    asked = sum(1 for r in records if f"{r['combo_id']}:v{r['version']}" in rewrites)
    passed = asked - len(failed)
    print(f"menus {len(records)}, rewrites asked {asked}, passed {passed}, tips kept {tips}")
    (out_dir / "failed.json").write_text(json.dumps(failed, ensure_ascii=False, indent=1), "utf-8")


if __name__ == "__main__":
    command, folder = sys.argv[1], Path(sys.argv[2])
    if command == "retry":
        retry(folder)
    elif command == "inputs":
        args = dict(zip(sys.argv[3::2], sys.argv[4::2], strict=False))
        wanted = set(args["--ids"].split(",")) if "--ids" in args else None
        inputs(folder, wanted, int(args.get("--batch", 40)))
    else:
        merge(folder)
