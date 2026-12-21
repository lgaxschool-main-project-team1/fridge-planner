"""Load-time fixes for converted 식품안전나라 menus (#386).

The stored recipes stay as converted: a changed name or step would no longer match the
content hash of its data review. So these fixes run after every review is attached.
"""

import json
import re
from pathlib import Path
from typing import Any

from app.planning import allergens

# combo_id -> name shown instead of a typo no word rule below covers.
NAMES = {
    "F0468": "LA갈비구이",  # source: L..A갈비구이
    "F0577": "참깨흑임자 연두부샐러드",  # source: 참깨흑임 자연두부샐러드
}

# Typo in the source -> what the parent reads, in names, ingredient rows and steps.
# Only clear errors; loanwords with several common spellings (스프, 돈가스) stay.
TYPOS = {
    # names and ingredients
    "L.A 갈비": "LA갈비",
    "L.A갈비": "LA갈비",
    "견과류복음": "견과류볶음",
    "과매기": "과메기",
    "모듬": "모둠",
    "씨리얼": "시리얼",
    "수퍼 브리또": "슈퍼 브리또",
    "딸기쨈": "딸기잼",
    "흰추후": "흰후추",
    "후추가루": "후춧가루",
    "크렌베리": "크랜베리",
    "크린베리": "크랜베리",
    "석박지": "섞박지",
    "브로컬리": "브로콜리",
    "케찹": "케첩",
    "쥬스": "주스",
    "디존": "디종",
    "에벤탈": "에멘탈",
    "앤다이브": "엔다이브",
    "레디쉬": "래디시",
    "래디쉬": "래디시",
    "카엔패퍼": "카옌페퍼",
    "카엔페퍼": "카옌페퍼",
    "메론": "멜론",
    # steps
    "강황가루을": "강황가루를",
    "흑임자을": "흑임자를",
    "국믈": "국물",
    "귀뢰": "귀리",
    "깍뚝": "깍둑",
    "깨소긂": "깨소금",
    "꺽어": "꺾어",
    "담군다": "담근다",
    "담궈": "담가",
    "담궜 다가": "담갔다가",
    "담궜": "담갔",
    "담그어": "담가",
    "돌려 깍기": "돌려 깎기",
    "돌맹이": "돌멩이",
    "둥그스럼": "둥그스름",
    "뭍혀": "묻혀",
    "마직막": "마지막",
    "발사믹 크레타": "발사믹 크레마",
    "보프라기": "보푸라기",
    "보프리": "보푸라기",
    "부드러우질": "부드러워질",
    "부워서": "부어서",
    "불린통은": "불린 콩은",
    "불순문": "불순물",
    "붕간 불": "중간 불",
    "붙혀": "붙여",
    "뿌리뒤": "뿌린 뒤",
    "살엄음": "살얼음",
    "양끝을 오무려": "양끝을 오므려",
    "잎은한입": "잎은 한입",
    "조심스럼게": "조심스럽게",
    "졸인다음": "졸인 다음",
    "중간불고": "중간불로",
    "짜투리": "자투리",
    "참기름, 추후로": "참기름, 후추로",
    "치차 물": "치자 물",
    "통훗추": "통후추",
    "파프라카": "파프리카",
    "표교버섯": "표고버섯",
    "푸슬리": "푸실리",
    "홍보추": "홍고추",
    "후라이팬": "프라이팬",
    "휑구": "헹구",
    "영양밥과에": "영양밥에",
    "다진양파, 를": "다진양파를",
}

# Words the source cut with a line break (모짜렐/라치즈): "|" marks the cut to close.
CUT_WORDS = (
    "끓|여준다 검은깨|를 거른|다 노릇|하게 방|울토마토는 버터|에 제거하|고 믹서|에 모양|으로 "
    "채소|와 망고|를 올리브오일|과 완성|한다 함초소금|으로 데리|야끼소스를 바삭|하게 양념|한다 "
    "후춧|가루를 스위|트칠리소스를 후춧가루|를 준비|한다 몽글|거리면 모짜렐|라치즈를 소시|지에 "
    "어우러|지면 떡갈|비 치|대어 녹말|가루를 카레|가루를 제거|한다 따끈해|지면 골고|루 자작|하게 "
    "마무리|한다 숙성|시킨다 동글동글|하게 포도|주스 "
    "노릇노릇|하게 편으|로 썰|어 맛술|과 불|로 제거|한"
).split()
_CUTS = [
    (re.compile(rf"(?<![가-힣]){left} {right}(?![가-힣])"), left + right)
    for left, right in (word.split("|") for word in CUT_WORDS)
]

# 농정원 ingredient ID -> the 식품안전나라 ID of the same food (same name, kind, allergens).
# Two IDs for one food left registered stock "unconfirmed" in the other menus (#481 review).
SAME_INGREDIENTS = {
    "hr_5b13087bd7": "fs_e5e6b1d5ed",  # 쇠고기육수
    "hr_0611627cb2": "fs_d8b0fdb76b",  # 굵은고춧가루
    "hr_b56d28c00b": "fs_8c03640d70",  # 돼지고기안심
}

# Hidden menu -> the same recipe that stays listed. The source registered it twice.
DUPLICATES = {
    "F0775": "F0221",  # 구운주먹밥: same amounts
    "F0774": "F0224",  # 봄주먹밥: the kept one has the 두부·청양고추 amounts
    "F0225": "F0776",  # 깻잎장아찌롤: the kept one has the reviewed child split
    "F0779": "F0269",  # 효종갱: the kept one has the 전복·표고버섯 amounts
    "F0919": "F0788",  # 버섯 리조또: same amounts
    "F1034": "F0807",  # 가지볶음: same amounts
    "F2957": "F3064",  # 바지락 맑은국: the kept one has the water amount
}

# combo_id -> (wrong, right) in its steps only: the recipe itself shows the right word
# (its ingredient list, another step, or the step number that made the thing named).
STEP_FIXES = {
    # The source blanches 껍질콩 and never adds it. 식약처 799 and 820 add blanched 그린빈
    # after the other vegetables are fried.
    "M00328": [("당근 , 완두, 옥수수 순으로", "당근, 완두, 옥수수, 데친 껍질콩 순으로")],
    "F0144": [("원문대로 중탕해", "뜨거운 물 3g에 중탕해")],
    "F0319": [("오리 가슴살", "닭가슴살")],
    "F0339": [("채소와 안심을", "채소와 채끝살을")],
    "F0393": [("참치", "삼치")],
    "F0559": [("쪄낸 양배추", "데친 양상추")],
    "F0694": [("3의 반죽", "4의 반죽")],
    "F0696": [("4의 재료", "5의 재료")],
    "F0699": [("2, 3의 재료", "2, 3, 4의 재료")],
    "F0722": [("원문 기준 ", "")],
    "F0738": [("1,2의 재료", "2,3의 재료")],
    "F0752": [("원문 기준 ", "")],
    "F0762": [("냄비에 1을", "냄비에 2를")],
    "F0804": [("4에 끼얹어", "5에 끼얹어")],
    "F0889": [("2, 3의 재료", "2, 3, 4의 재료"), ("4의 오징어", "5의 오징어")],
    "F0923": [("2를 믹서", "1을 믹서")],
    "F0932": [("2의 검은깨", "4의 검은깨")],
    "F2959": [("계란노른자, 밀가루, 물을", "1의 소고기에 계란노른자, 밀가루, 물을")],
    "F3364": [("게살을", "크래미를")],
    "M00053": [("③을 뚝배기", "④를 뚝배기")],
    "M00289": [("①의 떡볶이를", "①의 떡볶이 양념장을")],
    "M00310": [("②의 쇠고기", "③의 쇠고기")],
    "M00336": [("③에 물녹말", "④에 물녹말")],
}

# Menu left out of the list -> why the source recipe cannot be cooked as written. Saved
# plans still find it. Nothing is made up to complete it (2026-12-18 catalog audit).
HELD = {
    "F0140": "물 250g에 멸치 60g·다시마 20g으로 양이 맞지 않고 원문에 바른 양이 없음",
    "F0150": "배추 10g에 소금 5g이고 원문 나트륨값과 맞지 않음",
    "F0201": "오렌지 껍질 양이 40g과 1/5개로 서로 맞지 않음",
    "F0226": "참치를 겉만 익혀 속이 날것",
    "F0307": "정향·월계수잎이 각각 5g이고 원문 영양값끼리도 맞지 않음",
    "F0323": "강황가루 15g이 1인분에 지나치게 많고 원문에 바른 양이 없음",
    "F0315": "연어를 익히지 않고 냄",
    "F0425": "연어를 익히지 않고 냄",
    "F0475": "소금 5g이 원문 나트륨 206mg과 맞지 않음",
    "F0483": "어른 한 몫에 고춧가루 20g이고 원문에 바른 양이 없음",
    "F0554": "연어를 익히지 않고 냄",
    "F0573": "연어를 익히지 않고 냄",
    "F0590": "연어를 익히지 않고 냄",
    "F0665": "연근 60g에 계피가루 20g이고 원문에 바른 양이 없음",
    "F0689": "쌀 90g에 국물 1컵 반으로 밥물 양이 맞지 않음",
    "F0761": "멍게를 익히지 않고 냄",
    "F0840": "카레와 물녹말에 쓸 물의 양이 원문에 없음",
    "F0863": "돼지고기를 분홍빛으로 익히고(식약처 기준 75℃ 1분) 주재료 양도 없음",
    "F0913": "물의 양이 70g과 4컵으로 서로 다름",
    "F1082": "우유를 쓰는 단계가 원문에 없음",
    "F3001": "주재료 양지가 3g이고 원문에 바른 양이 없음",
    "F3166": "물 10ml에 식초 30g으로 양이 맞지 않음",
    "F3236": "누룽지에 쓸 밥을 짓는 물의 양과 방법이 원문에 없음",
    "F3280": "마늘소스의 재료와 양이 원문에 없음",
    "F3466": "소금 15g이 지나치게 많고 원문에 바른 양이 없음",
    "F3570": "강황가루 15g이 1인분에 지나치게 많고 원문에 바른 양이 없음",
    "M00091": "간장 200ml를 졸이는 양이 지나치게 짜고 원문에 바른 양이 없음",
    "M00128": "고기를 붙일 갈빗대가 재료에 없음",
    "M00297": "흰떡을 넣는 단계가 원문에 없음",
    "M00298": "프랑크소시지를 꿰는 단계가 원문에 없음",
    "M00457": "콩을 갈 때 쓸 물의 양이 원문에 없음",
    "M00489": "4인분에 쫄면 120g으로 양이 맞지 않음",
}
# The source gives no amount for the main ingredient; back once the original page answers.
HELD |= dict.fromkeys(
    """
    F0791 F0792 F0794 F0804 F0809 F0811 F0812 F0819 F0821 F0825 F0832 F0834
    F0835 F0849 F0851 F0852 F0853 F0857 F0867 F0871 F0872 F0873 F0874 F0876
    F0878 F0879 F0881 F0882 F0883 F0884 F0885 F0888 F0889 F0890 F0891
    """.split(),
    "원문에 주재료 양이 없음",
)
# Public recipes give no figure for these rows, under any name (#517: no 적당량 left on screen).
HELD |= {
    menu_id: f"원문과 공공 레시피 어디에도 {names} 양이 없음"
    for menu_id, names in {
        "M00337": "청정원맛선생",
        "F0078": "레시틴가루",
        "F0442": "삼색분말",
        "F0494": "소금물",
        "F0750": "깍두기",
        "F0788": "다진 타임",
        "F0795": "베이킹 파우더·체리·청포도",
        "F0805": "래디쉬",
        "F0808": "래디쉬",
        "F0859": "소고기육수",
        "F0886": "조갯살",
        "F0915": "자두",
        "F0940": "된장소스·참깨소스",
        "F0979": "케이엔페퍼",
        "F0993": "팔각",
        "F3207": "파프리카 피클",
    }.items()
}
HIDDEN = DUPLICATES.keys() | HELD.keys()

# Per-menu repairs with the source each rests on: rows no step uses, rows the steps need,
# amounts whose unit the source left out, and whole step texts (2026-12-18 audit).
REPAIRS = Path(__file__).parent / "data" / "reviews" / "recipe_repairs.json"


def _fix_typos(text: str) -> str:
    for wrong, right in TYPOS.items():
        text = text.replace(wrong, right)
    # Whole words only: 젓갈은, 야채에 and 잡채에 are other words.
    text = re.sub(r"(?<![가-힣])갈은 ", "간 ", text)
    return re.sub(r"(?<![가-힣])채에", "체에", text)  # a sieve


# Reviewed equivalents for family exclusions only. Keep recipe, stock and label IDs
# separate. No substring matching: e.g. 사과 and 사과주스 are distinct products.
_EXCLUSION_NAMES = {
    "굵게 다진 사과": "사과",
    "유 자청": "유자청",
    "다진 브로콜리": "브로콜리",
    "파프리카(빨강)": "빨강 파프리카",
    "파프리카(노랑)": "노랑 파프리카",
    "토마토페스트": "토마토페이스트",
    "돼지고기(목살)": "돼지고기 목살",
    "소고기(홍두깨살)": "소고기 홍두깨살",
    "무청시래기 불린 것": "불린 무청시래기",
}


def exclusion_name(name: str) -> str:
    shown = _fix_typos(name)
    return _EXCLUSION_NAMES.get(shown, shown)


def _clean_step(text: str) -> str:
    """One line without the source's column breaks and typos."""
    text = re.sub(r"(?<!\.)\.\.$", ".", " ".join(text.split()))
    for cut, whole in _CUTS:
        text = cut.sub(whole, text)
    return _fix_typos(text)


def _repair(combo: dict[str, Any], repair: dict[str, Any], master: dict[str, Any]) -> None:
    rows = combo["ingredients"]
    for fix in repair.get("amounts", []):
        row = rows[fix["row"]]
        if row["name"] != fix["name"]:
            raise ValueError(f"{combo['combo_id']}: row {fix['row']} is not {fix['name']}")
        row["amount"] = dict(fix["amount"])
    dropped = {r["ingredient_id"] for r in rows if r["name"] in repair.get("drop", [])}
    rows[:] = [r for r in rows if r["name"] not in repair.get("drop", [])]
    for new in repair.get("add", []):
        item = master[new["ingredient_id"]]
        rows.append(
            {
                "ingredient_id": new["ingredient_id"],
                "name": new["name"],
                "role": new.get("role", "common"),
                "allergens": list(item["allergens"]),
                "processed": item["processed"],
                "amount": dict(new["amount"]),
            }
        )
    combo["allergens"]["may_contain_via_processed"] = sorted(
        {r["ingredient_id"] for r in rows if r["processed"]}
    )
    left = {r["ingredient_id"] for r in rows}
    if menu := combo.get("menu_class"):
        gone = dropped - left
        menu["vegetables"] = [v for v in menu["vegetables"] if v["ingredient_id"] not in gone]
    for fix in repair.get("steps", []):
        if fix["version"] != combo["version"]:
            continue
        scope = (
            combo["common_steps"] if fix["scope"] == "common" else combo["finishes"][fix["scope"]]
        )
        next(s for s in scope if s["no"] == fix["no"])["text"] = fix["text"]


def apply(
    combos: list[dict[str, Any]],
    ingredients: list[dict[str, Any]],
    master: list[dict[str, Any]],
) -> None:
    """Fix converted menus and ingredients in place."""
    repairs = {r["combo_id"]: r for r in json.loads(REPAIRS.read_text("utf-8"))}
    by_id = {i["ingredient_id"]: i for i in master}
    for combo in combos:
        combo["name"] = NAMES.get(combo["combo_id"]) or _fix_typos(combo["name"])
        # Rows only: the master name is the key that finds a saved excluded ingredient.
        for row in combo["ingredients"]:
            row["name"] = _fix_typos(row["name"])
            row["ingredient_id"] = SAME_INGREDIENTS.get(row["ingredient_id"], row["ingredient_id"])
        via = combo["allergens"]["may_contain_via_processed"]
        combo["allergens"]["may_contain_via_processed"] = sorted(
            SAME_INGREDIENTS.get(i, i) for i in via
        )
        for steps in (combo["common_steps"], *combo["finishes"].values()):
            for step in steps:
                step["text"] = _clean_step(step["text"])
                for wrong, right in STEP_FIXES.get(combo["combo_id"], ()):
                    step["text"] = step["text"].replace(wrong, right)
        if combo["combo_id"] in repairs:
            _repair(combo, repairs[combo["combo_id"]], by_id)
    # 칵테일새우 and 칵테일 새우 are one food judged twice: both get every code found.
    codes: dict[str, set[str]] = {}
    for item in ingredients:
        codes.setdefault("".join(item["name"].split()), set()).update(item["allergens"])
    for item in ingredients:
        found = codes["".join(item["name"].split())]
        if not found <= set(item["allergens"]):
            item["allergens"] = sorted(found, key=allergens.normalize)
