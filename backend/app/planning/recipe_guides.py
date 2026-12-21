"""Beginner recipe guide: the recipe's own steps in plain sentences, plus sourced aids.

A guide never changes a menu. It sits next to the served steps (``combo["guide"]``)
and the original ``text`` stays as it is. Each record names one menu version and the
hash of the steps it rewrote (after ``display_fixes``), so a changed recipe drops its
guide until it is built again.

What a guide may add, and where it comes from:
- ``title`` and ``text`` per step: an AI rewrite of that step only. ``problems`` keeps
  every number, heat level, ingredient and tool of the source and nothing new.
- ``cues`` / ``terms`` / ``before_start``: fixed sentences from ``cooking_cues.json``,
  each with an official source (식약처, 정책브리핑, 식품안전나라 DB, 표준국어대사전).
  They are attached by keyword rules, not by the AI.
- ``tip``: the recipe's own 식품안전나라 tip, kept only when it is about cooking (no
  nutrition or health claim, no substitute ingredient).
No person has checked the guides (``method``); the steps' original text stays served.
"""

import hashlib
import json
import re
from typing import Any

from app.planning.catalog import DATA_DIR

GUIDES = DATA_DIR / "reviews" / "recipe_guides.json"
CUES = DATA_DIR / "reviews" / "cooking_cues.json"
MAX_SENTENCE = 60  # characters; a beginner follows one or two actions at a time
SCOPES = ("common", "adult", "child")
METHOD = "AI 문장 정리 + 규칙 검사(숫자·불 세기·재료·도구 보존), 사람 검수 전"

COOK = r"(볶|굽|구워|구운|익히|익혀|익힌|삶|찌|쪄|찐|끓|데치|데쳐|데친|튀기|튀겨|조리|조려|졸여|졸이|졸인|부치|부쳐)"  # noqa: E501
# 건새우·자숙새우·새우젓 are dried, precooked or seasoning.
SHRIMP = r"((?<!건)(?<!자숙)새우(?!젓|가루)|게살|꽃게|대게|관자|가리비|랍스터|홍게)"
FISH = r"(연어|고등어|대구|가자미|명태|동태|조기|삼치|갈치|꽁치|도미|광어|우럭|임연수|아귀|생선|민어|병어|전갱이|코다리)"  # noqa: E501
SHELL = r"(바지락|홍합|모시조개|조개|백합|동죽|꼬막)"
MEAT = r"(소고기|쇠고기|돼지고기|닭고기|닭가슴살|닭다리|닭안심|닭날개|오리고기|오리(?!엔탈)|다짐육|간 고기|등갈비|갈비|삼겹살|목살|안심|우둔|양지|사태|차돌|불고기용|닭)"  # noqa: E501
EGG = r"(달걀|계란|메추리알)"
BROTH = re.compile(r"\S*(육수|스톡|국물)")
DONE = re.compile(
    r"볶은\s?소금|(데친|구운|찐|익힌|볶은|삶은|졸인|튀긴|부친|조린|끓인|구워진|구어진|익은)(?=\s)(?!\s*(후|뒤|다음))"
)
CUE_RULES = (
    ("meat", MEAT),
    ("shrimp", SHRIMP),
    ("fish", FISH),
    ("shell", SHELL),
    ("egg", EGG),
)
TERM_RULES = (
    ("blanch", r"데치|데쳐|데친"),
    ("mince", r"다지|다져|다진"),
    ("dice", r"깍둑"),
    ("songsong", r"송송"),
    ("bias", r"어슷"),
    ("julienne", r"채\s?(썰|썬|친|쳐)"),
    ("halfmoon", r"반달"),
    ("hansokkum", r"한소끔"),
    ("reduce", r"졸이|졸여|졸인"),
    ("season", r"무치|무쳐|무친"),
    ("toss", r"버무리|버무려|버무린"),
    ("garnish", r"고명"),
    ("panfry", r"부치|부쳐|부친"),
    ("golden", r"노릇"),
    ("gently", r"은근히"),
    ("egg_sheet", r"지단"),
    ("rice_water", r"쌀뜨물"),
    ("stock", r"맛국물"),
    ("starch_water", r"물\s?전분|물\s?녹말|녹말\s?물|전분\s?물"),
    ("preseason", r"밑간"),
)
TOOLS = (
    "냄비",
    "프라이팬",
    "팬",
    "찜기",
    "찜통",
    "믹서",
    "블렌더",
    "오븐",
    "전자레인지",
    "에어프라이어",
    "체",
    "면보",
    "도마",
    "뚜껑",
    "국자",
    "주걱",
    "채반",
    "밀대",
    "석쇠",
    "뚝배기",
)
# Said of any kitchen; not a new instruction when the rewrite names them.
GENERIC_TOOLS = ("그릇", "볼", "접시", "숟가락", "젓가락")
HEAT = {
    "센": r"센\s?불|강불|강한\s?불",
    "중강": r"중강\s?불",
    "중": r"중간\s?불|중\s?불",
    "중약": r"중약\s?불",
    "약": r"약한\s?불|약\s?불",
}
BANNED = r"칼로리|영양|효능|건강|면역|다이어트|상했|신선도|소비기한|혈압|혈당|콜레스테롤|항산화|해독|예방"  # noqa: E501
TIP_HEALTH = (
    r"영양|칼륨|나트륨|비타민|효능|효과|건강|면역|예방|풍부|칼로리|다이어트|혈|콜레스테롤|"
    r"항산화|성장|소화|피로|섬유|단백질|칼슘|철분|지방|무기질|해독|노화|암|당뇨|성분|함유|도움|좋아|좋은|좋다"  # noqa: E501
)
TIP_SWAP = r"대신|대체|넣어도|써도|사용해도|바꿔|생략"
# Salt-reduction and safety claims are claims, not how-to (CLAUDE.md 표현 원칙).
TIP_CLAIM = r"염분|저염|염도|짠맛|싱거|소금.{0,12}(줄|적게|없이|낮|않)|간.{0,8}(줄|않아도|없이)|생으로|쓰레기|연료"  # noqa: E501
# Step references, not amounts: 새우(1), ①번, "2와 밥", "1의 재료".
# Doneness cues a recipe states itself; a rewrite may not add one its step lacks.
SENSE = (
    "투명",
    "노릇",
    "숨이 죽",
    "한소끔",
    "끓어오르",
    "김이 오르",
    "김 오른",
    "익을 때까지",
    "부드러워",
    "윤기",
    "바삭",
    "속까지",
    "되직",
    "향이 나",
    "향이 우러",
    "충분히",
    "갈색",
    "가늘고 길게",
    "곱게",
    "말랑",
    "투명해",
    "색이 변",
    "걸쭉",
    "끈기",
)
SOFT_EGG = r"반숙|수란|흐르는 노른자|촉촉하게"
REF = re.compile(
    r"\((?:\d+|[①-⑳])\)|[①-⑳]번?|"
    r"(?<![\d.~/])[1-9](?:\s?,\s?[1-9])*(?=번|단계|의 |와 |과 |에 |\s?를 |\s?을 |가 |이 )"
)
# Words that stand for several ingredients of the recipe; spelling them out from the
# recipe's own list is what a beginner needs ("분량의 양념 재료").
# "1의 재료" is not one of them: it means what step 1 already named.
COLLECTIVE = re.compile(
    r"분량의|양념|소스|(?<!의 )재료|육수|장국|국물|다시|드레싱|반죽|채소|야채|밑간|고명|"
    r"쌈장|맛장|곁들이장|조림장|간장물|절임물|소로 나"
)
# A rewrite names what an earlier step made; its reader sees no ① (#417).
LEFT_REF = re.compile(r"\([1-9]\)|[①-⑳]")
# Endings a word-by-word conversion gets wrong (썰어요·잘라요·지어요·구워요 are right).
WRONG_ENDING = re.compile(r"(자러|가러|누러|두러|바러|굽어|짓어|저밀어)(요|서|(?= ))")
NUMBER = re.compile(r"\d+(?:[./~]\d+)*")


def _load_cues() -> dict[str, Any]:
    return json.loads(CUES.read_text("utf-8"))


def steps_of(combo: dict[str, Any]) -> dict[str, list[dict[str, Any]]]:
    finishes = combo.get("finishes") or {}
    return {
        "common": combo.get("common_steps") or [],
        "adult": finishes.get("adult") or [],
        "child": finishes.get("child") or [],
    }


def steps_hash(combo: dict[str, Any]) -> str:
    """sha256 of the served step texts, the only thing a guide rewrites."""
    # source_text: the step before catalog._explain_unmeasured adds its how-to sentence.
    body = {
        s: [[x["no"], x.get("source_text", x["text"])] for x in rows]
        for s, rows in steps_of(combo).items()
    }
    raw = json.dumps(body, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return "sha256:" + hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _numbers(text: str) -> list[str]:
    return sorted(NUMBER.findall(REF.sub("", text)))


def _heat(text: str) -> set[str]:
    # Longest names first, so 중약불 is not also read as 약불.
    found, rest = set(), text
    for key in ("중강", "중약", "센", "중", "약"):
        if re.search(HEAT[key], rest):
            found.add(key)
            rest = re.sub(HEAT[key], " ", rest)
    return found


def _tools(text: str) -> list[str]:
    found, rest = [], text
    for tool in sorted(TOOLS, key=len, reverse=True):
        if tool in rest:
            found.append(tool)
            rest = rest.replace(tool, " ")
    return found


def _flat(text: str) -> str:
    return text.replace(" ", "").replace("계란", "달걀")


def rewrite_problems(
    source: dict[str, list[dict[str, Any]]],
    rewrite: dict[str, list[dict[str, Any]]],
    recipe_words: str,
    foreign_names: list[str],
    recipe_names: list[str] = (),
) -> list[str]:
    """Why an AI rewrite of a recipe's steps cannot be shown (empty when it can).

    ``recipe_words`` is every name and step text of the source recipe; ``foreign_names``
    are catalog ingredient names that do not appear in it. ``recipe_names`` are the
    recipe's own ingredients: one may be named only once the source steps up to that
    step have named it, so "1의 재료" is not spelled out as a guess. A step that only says
    양념 재료 or 육수 (``COLLECTIVE``) may name them.
    """
    problems = []
    seen = ""
    for scope in SCOPES:
        src, new = source.get(scope) or [], rewrite.get(scope) or []
        if [s["no"] for s in src] != [s.get("no") for s in new]:
            problems.append(f"{scope}: step numbers")
            continue
        for s, n in zip(src, new, strict=True):
            title, text = n.get("title") or "", n.get("text") or ""
            where = f"{scope} {s['no']}"
            seen += s["text"].replace(" ", "").replace("고추가루", "고춧가루")
            said = f"{seen}{seen.replace('계란', '달걀')}{seen.replace('달걀', '계란')}"
            # Spacing and short names differ (백일송이 버섯, 팽이 → 팽이버섯).
            early = [
                r
                for r in recipe_names
                if not COLLECTIVE.search(s["text"])
                and r in f"{title} {text}"
                and r.replace(" ", "") not in said
                and r[:2] not in said
            ]
            both = f"{title} {text}"
            src_flat, new_flat = _flat(s["text"]), _flat(both)
            # Spelling fixes, and 채's own dictionary meaning (가늘고 길게), are not new cues.
            for wrong, right in (("한소큼", "한소끔"), ("걸죽", "걸쭉")):
                src_flat = src_flat.replace(wrong, right)
            if re.search(r"채\s?(썰|썬|친|쳐)", s["text"]):
                src_flat += "가늘고길게"
            if added := [w for w in SENSE if _flat(w) in new_flat and _flat(w) not in src_flat]:
                problems.append(f"{where}: added cue {added[:3]}")
            if dropped := [
                r for r in recipe_names if _flat(r) in src_flat and _flat(r) not in new_flat
            ]:
                problems.append(f"{where}: dropped {dropped[:3]}")
            if early:
                problems.append(f"{where}: not yet named {early[:3]}")
            if not text.strip() or not title.strip() or len(title) > 14 or "\n" in title:
                problems.append(f"{where}: empty or long")
                continue
            if _numbers(s["text"]) != _numbers(text) or NUMBER.search(REF.sub("", title)):
                problems.append(f"{where}: numbers")
            if LEFT_REF.search(both):
                problems.append(f"{where}: step reference left")
            if wrong := WRONG_ENDING.search(both):
                problems.append(f"{where}: wrong ending {wrong[0]}")
            if any(len(x) > MAX_SENTENCE for x in re.split(r"(?<=[.!?])\s+", text)):
                problems.append(f"{where}: sentence over {MAX_SENTENCE}")
            if _heat(s["text"]) != _heat(both):
                problems.append(f"{where}: heat")
            # 영양부추 is an ingredient: a banned stem is fine when the source has it as written.
            if any(
                both[m.start() : m.end() + 2] not in recipe_words for m in re.finditer(BANNED, both)
            ):
                problems.append(f"{where}: banned word")
            if new_tools := [t for t in _tools(both) if t not in recipe_words]:
                problems.append(f"{where}: new tool {new_tools}")
            if lost := [t for t in _tools(s["text"]) if t.removeprefix("프라이") not in both]:
                problems.append(f"{where}: dropped tool {lost}")
            if new_names := [n for n in foreign_names if n in both]:
                problems.append(f"{where}: new ingredient {new_names[:3]}")
    return problems


def _cooks(text: str, food: str = "") -> bool:
    """A cooking verb done in this step, after ``food`` when given (Korean puts the verb
    last: 달걀흰자와 섞어 소를 만든다 does not cook the egg). 데친 미나리·구운 마늘 name
    food cooked earlier."""
    return bool(re.search(f"{food}.*{COOK}" if food else COOK, DONE.sub(" ", text)))


def _carries(no: int, text: str) -> bool:
    """The next step cooks what the step before made (혼합물 그릇(2)에 ... 찐다)."""
    mark = f"({no})" in text or (no <= 20 and chr(0x245F + no) in text)
    return _cooks(text) and (mark or bool(re.search(r"혼합물|달걀물|계란물|반죽", text)))


def _first_steps(steps: dict[str, list[dict[str, Any]]], pattern: str, need_cook: bool):
    """(scope, no) of the step a rule belongs to.

    Without ``need_cook``: the first step whose text matches. With it, the step where the
    food is finally cooked: the last matching step that cooks (오소부코: seared at 1,
    braised at 2), else the very next step when it cooks what that step made (계란찜:
    달걀물 at 2, steamed at 3 as 그릇(2)). Anything further apart gets no cue rather
    than a wrong one.
    """
    order = [(scope, step) for scope in SCOPES for step in steps[scope]]
    # 닭뼈육수 is broth, not chicken to cook.
    hits = [i for i, (_, s) in enumerate(order) if re.search(pattern, BROTH.sub("", s["text"]))]
    if not hits:
        return None
    if not need_cook:
        scope, step = order[hits[0]]
        return scope, step["no"]
    cooked = [i for i in hits if _cooks(BROTH.sub("", order[i][1]["text"]), pattern)]
    nxt = hits[0] + 1
    if not cooked and nxt < len(order) and _carries(order[hits[0]][1]["no"], order[nxt][1]["text"]):
        cooked = [nxt]
    if not cooked:
        return None
    scope, step = order[cooked[-1]]
    return scope, step["no"]


def attach_aids(combo: dict[str, Any]) -> dict[str, Any]:
    """Sourced cue, term, tool and before-start ids for one menu, by keyword rules."""
    steps = steps_of(combo)
    names = " ".join(i["name"] for i in combo["ingredients"])
    all_text = " ".join(s["text"] for rows in steps.values() for s in rows)
    at: dict[tuple[str, int], dict[str, list[str]]] = {}

    def put(where, kind, item_id):
        if where:
            slot = at.setdefault(where, {"cues": [], "terms": []})
            if item_id not in slot[kind]:
                slot[kind].append(item_id)

    for cue, pattern in CUE_RULES:
        where = _first_steps(steps, pattern, need_cook=True)
        if cue == "egg" and where and re.search(SOFT_EGG, all_text):
            where = None  # the recipe's own soft egg would contradict the cue
        put(where, "cues", cue)
    put(
        _first_steps(steps, r"(찜기|찜통).*(찌|쪄|찐)|(찌|쪄|찐).*(찜기|찜통)", False),
        "cues",
        "steam",
    )
    put(_first_steps(steps, r"데치|데쳐", False), "cues", "blanch")
    put(
        _first_steps(steps, r"버터(를|에)?\s*(녹이|녹여|두르|둘러)|버터가 녹", False),
        "cues",
        "butter",
    )
    for term, pattern in TERM_RULES:
        put(_first_steps(steps, pattern, False), "terms", term)
    # Broth listed as an ingredient is bought or made beforehand; other recipes make their own.
    if any(i["name"] == "육수" for i in combo["ingredients"]):
        named = [(s, x["no"]) for s in SCOPES for x in steps[s] if "육수" in x["text"]]
        put(named[0] if named else None, "terms", "broth")
    raw = any(re.search(p, names) for p in (MEAT, SHRIMP, FISH, SHELL))
    before = ["hand"] + (["raw_hand", "raw_board"] if raw else [])
    if re.search(EGG, names):
        before.append("egg_hand")
    return {
        "tools": _tools(all_text),
        "before_start": before,
        "at": {f"{scope}:{no}": v for (scope, no), v in at.items()},
    }


def keep_tip(tip: str | None, recipe_words: str, foreign_names: list[str]) -> str | None:
    """The source tip when it is only about cooking or taste."""
    tip = " ".join((tip or "").replace("•", " ").split())
    if not tip or any(re.search(p, tip) for p in (TIP_HEALTH, TIP_SWAP, TIP_CLAIM, BANNED)):
        return None
    if any(n in tip for n in foreign_names) or len(tip) > 120:
        return None
    return tip


def record_problems(record: dict[str, Any], cues: dict[str, Any]) -> list[str]:
    ids = {k: {x["id"] for x in cues[k]} for k in ("cues", "terms", "before_start")}
    problems = [
        k for k in ("combo_id", "version", "steps_sha256", "steps", "aids") if k not in record
    ]
    aids = record.get("aids") or {}
    if not set(aids.get("before_start", [])) <= ids["before_start"]:
        problems.append("before_start")
    for slot in (aids.get("at") or {}).values():
        if not set(slot["cues"]) <= ids["cues"] or not set(slot["terms"]) <= ids["terms"]:
            problems.append("aid id")
    return problems


def _resolve(record: dict[str, Any], combo: dict[str, Any], cues: dict[str, Any]) -> dict[str, Any]:
    by_id = {k: {x["id"]: x for x in cues[k]} for k in ("cues", "terms", "before_start")}
    used: set[str] = set()

    def text_of(kind, item_id):
        item = by_id[kind][item_id]
        used.update(item["sources"])
        return item

    aids = record["aids"]
    steps = {}
    for scope, rows in steps_of(combo).items():
        rewritten = {s["no"]: s for s in (record["steps"] or {}).get(scope, [])}
        steps[scope] = []
        for step in rows:
            new = rewritten.get(step["no"]) or {}
            slot = aids["at"].get(f"{scope}:{step['no']}", {"cues": [], "terms": []})
            steps[scope].append(
                {
                    "no": step["no"],
                    "title": new.get("title"),
                    "text": new.get("text") or step["text"],
                    "cues": [text_of("cues", c)["text"] for c in slot["cues"]],
                    "terms": [
                        {"word": (t := text_of("terms", i))["word"], "text": t["text"]}
                        for i in slot["terms"]
                    ],
                }
            )
    before = [text_of("before_start", i)["text"] for i in aids["before_start"]]
    sources = []
    if combo["combo_id"].startswith("F") or any(s.startswith("fsdb_") for s in used):
        sources.append(
            {"name": "식품안전나라 조리식품 레시피 DB", "url": cues["sources"]["fsdb_245"]["url"]}
        )
    if combo["combo_id"].startswith("M"):
        sources.append(
            {
                "name": "농림수산식품교육문화정보원 레시피",
                "url": "https://www.data.go.kr/data/15057205/openapi.do",
            }
        )
    sources += [
        {"name": cues["sources"][s]["name"], "url": cues["sources"][s]["url"]}
        for s in sorted(used)
        if not s.startswith("fsdb_")
    ]
    return {
        "tools": aids["tools"],
        "before_start": before,
        "steps": steps,
        "tip": record.get("tip"),
        "rewritten": bool(record["steps"]),
        "method": METHOD,
        "sources": sources,
    }


def apply_recipe_guides(combos: list[dict[str, Any]]) -> None:
    """Attach ``guide`` to each menu version whose served steps match a record."""
    if not GUIDES.exists():
        return
    cues = _load_cues()
    records = {
        (r["combo_id"], r["version"]): r
        for r in json.loads(GUIDES.read_text("utf-8"))
        if not record_problems(r, cues)
    }
    for combo in combos:
        record = records.get((combo["combo_id"], combo["version"]))
        if record and record["steps_sha256"] == steps_hash(combo):
            combo["guide"] = _resolve(record, combo, cues)
