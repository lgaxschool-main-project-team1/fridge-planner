// Run from any directory: node backend/scripts/fill_recipe_amounts.mjs [--check]
import { readFileSync, writeFileSync } from "node:fs";
import { isDeepStrictEqual } from "node:util";

const planning = new URL("../app/planning/", import.meta.url);
const read = (path) => readFileSync(new URL(path, planning), "utf8");
const data = (path) => JSON.parse(read(`data/${path}.json`));
const output = new URL("data/recipe_amounts.json", planning);

const mafraBasis = data("imports/mafra_amount_basis");
const measures = read("measures.py");
const spoon = {
  큰술: Number(measures.match(/^TABLESPOON_G = (\d+)/m)[1]),
  작은술: Number(measures.match(/^TEASPOON_G = (\d+)/m)[1]),
};
const cupMl = Number(mafraBasis.rule.match(/액체 1컵은 (\d+)ml/)[1]);
const weights = mafraBasis.unit_weights;
const compact = (name) => name.replace(/[\s()（）]/g, "");
const aliases = {
  후추: "후춧가루", 후추가루: "후춧가루", 흰후추: "흰후춧가루", 백후추: "흰후춧가루",
  올리브오일: "올리브유", 식물성기름: "식용유", 튀김기름: "식용유",
  생수: "물", 찬물: "물", 쇠고기: "소고기", 계란: "달걀", 청고추: "풋고추",
  브로컬리: "브로콜리", 케찹: "케첩", 녹말: "녹말가루", 전분: "녹말가루",
};
const ingredientKey = (name) => aliases[compact(name)] ?? compact(name);
// These names share an ingredient, without merging different oils or pepper colors.
const equivalentNames = [
  ["후춧가루", "통후추", "후추가루", "검은후추", "검은후춧가루", "흑후추", "흑후춧가루"],
  ["백후춧가루", "흰후추", "흰후춧가루", "흰후추가루", "백후추가루"],
  ["참깨", "통깨", "볶은참깨", "볶은통깨"],
  ["쪽파", "실파", "다진쪽파", "다진실파"],
  ["양지머리", "쇠고기양지", "소고기양지", "쇠고기양지머리"],
  ["달걀지단", "계란지단"],
  ["가쓰오부시", "가츠오부시", "가다랑어포"],
  ["토마토케첩", "케첩", "케찹", "토마토케찹"],
  ["래디쉬", "래디시", "래디쉬(적환무)", "적환무"],
  ["컬리플라워", "콜리플라워", "컬리플라워(꽃양배추)", "꽃양배추"],
  ["그린빈", "그린빈스", "껍질콩"],
  ["파마산치즈가루", "파마산가루", "파르메산치즈가루", "간파르메산치즈", "간파마산치즈"],
  ["감자전분", "감자전분가루", "감자녹말", "감자녹말가루"],
  ["카레가루", "커리파우더", "카레분말"],
  ["파슬리가루", "파슬리분말"],
  ["마늘가루", "마늘분말"],
  ["파프리카가루", "파프리카분말"],
  ["물녹말", "물전분", "녹말물", "전분물"],
  ["다시마육수", "다시마국물"],
  ["다진소고기", "다진쇠고기", "소고기다짐육", "쇠고기다짐육", "쇠고기다진것", "쇠고기갈은것"],
  ["다진돼지고기", "돼지고기다짐육"],
  ["셀러리", "샐러리"],
  ["실고추", "고추실"],
  ["흑임자", "검은깨", "검정깨"],
  ["들기름", "들깨기름"],
  ["포도씨유", "포도씨기름"],
  ["콩기름", "대두유"],
  ["정종", "청주"],
  ["생크림", "생크림(무가당)", "무가당생크림"],
  ["밥", "쌀밥", "흰쌀밥", "흰밥"],
  ["새싹채소", "새싹야채", "새싹"],
  ["알배추", "알배기배추", "알배기"],
  ["청경채", "청경채잎"],
  ["통마늘", "마늘", "깐마늘"],
  ["와사비", "와사미", "고추냉이갠것"],
  ["타임", "다진타임", "타임다진것"],
  ["레몬껍질", "다진레몬껍질", "레몬제스트"],
  ["말린바질", "건바질", "바질마른것"],
  ["달걀흰자", "계란흰자", "흰자"],
  ["크래미", "크래비"],
  ["미나리잎", "미나리잎장식"],
  ["수삼", "생인삼"],
  ["파슬리", "다진파슬리", "파슬리다진것"],
  ["계피가루", "계핏가루", "계피분말"],
  ["고추기름", "고추씨기름", "고추오일"],
  ["케이엔페퍼", "카이엔페퍼"],
  ["건멸치", "마른멸치"],
  ["화이트와인", "백포도주"],
];
// Same culinary use, different product: amounts follow the everyday ingredient.
const sameUse = {
  콩기름: "식용유", 포도씨유: "식용유", 들기름: "참기름",
  맛소금: "소금", 죽염: "소금", 굵은소금: "소금",
  피망: "파프리카", 홍피망: "파프리카", 홍파프리카: "파프리카", 노랑파프리카: "파프리카",
  상추: "양상추", 치커리: "양상추", 케일: "양상추", 앤다이브: "양상추", 샐러드채소: "양상추",
  그린샐러드: "양상추", 무순: "새싹채소", 배추잎: "배추", 얼갈이배추: "배추", 호박잎: "깻잎",
  버섯: "느타리버섯", 불린표고버섯: "표고버섯", 고추: "풋고추", 돼지호박: "애호박",
  패주: "관자", 조갯살: "바지락살", 소라살: "골뱅이", 통조림골뱅이: "골뱅이",
  요리술: "맛술", 화이트와인: "맛술", 생강청: "설탕", 설탕기호에따라: "설탕",
  파마산치즈: "파마산치즈가루", 파르메산치즈가루: "파마산치즈가루",
};
const equivalentKeys = new Map(equivalentNames.flatMap(
  (names) => names.map((name) => [ingredientKey(name), [...new Set(names.map(ingredientKey))]]),
));
const toTaste = new Set([
  "소금", "참기름", "깨소금", "맛소금", "죽염", "굵은소금", "천일염", "꽃소금",
  ...equivalentKeys.get(ingredientKey("후춧가루")), ...equivalentKeys.get(ingredientKey("흰후춧가루")),
  ...equivalentKeys.get(ingredientKey("참깨")),
].map(ingredientKey));
const waterLike = /^(?:물|끓는물|냉수|온수|미지근한물|쌀뜨물)$|육수$/;
const liquid = /(?:기름|오일|식용유|올리브유|포도씨유|카놀라유|대두유|채종유|해바라기씨유|옥수수유|우유|두유|생크림|간장|식초|액젓|국물|주스|즙|맛술|청주|미림|정종|와인|매실액|매실청|시럽|올리고당|물엿|꿀)$/;
const unitFor = (name) => waterLike.test(name) || liquid.test(name) ? "ml" : "g";
const unitSpelling = {
  "㎖": "ml", cc: "ml", mL: "ml", ML: "ml", G: "g", "㎏": "kg",
  Ts: "큰술", T: "큰술", ts: "작은술", t: "작은술",
};

function toMetric(name, value, rawUnit) {
  if (!(value > 0 && Number.isFinite(value))) return null;
  const unit = unitSpelling[rawUnit] ?? rawUnit;
  const target = unitFor(name);
  if (unit === target) return value;
  if (unit === "g" && (waterLike.test(name) || /(?:우유|두유)$/.test(name))) return value;
  if (unit === "kg") return toMetric(name, value * 1000, "g");
  if (unit === "L" && target === "ml") return value * 1000;
  if (unit === "컵" && target === "ml") return value * cupMl;
  if (Object.hasOwn(spoon, unit)) return value * spoon[unit];
  const weight = weights[`${name} 1${unit}`];
  return target === "g" && weight?.records >= 2 ? value * weight.grams : null;
}

const unicodeFractions = { "½": 0.5, "⅓": 1 / 3, "¼": 0.25, "¾": 0.75, "⅔": 2 / 3 };
const koreanCounts = { 한: 1, 두: 2, 세: 3, 반: 0.5 };
const numberPattern = "(?:\\d+(?:\\s+\\d+/\\d+|/\\d+|\\.\\d+|[½⅓¼¾⅔])?|[½⅓¼¾⅔한두세반])";
const unitPattern = "(?:작은\\s*술|큰\\s*술|㎖|ml|mL|ML|cc|kg|㎏|g|G|L|컵|Ts|ts|T|t|개|쪽|줄기|뿌리)";
const quantityPattern = `(${numberPattern})\\s*(${unitPattern})(?![A-Za-z0-9]|씩|당)`;

function number(text) {
  if (Object.hasOwn(koreanCounts, text)) return koreanCounts[text];
  const last = text.at(-1);
  if (Object.hasOwn(unicodeFractions, last)) {
    return Number(text.slice(0, -1)) + unicodeFractions[last];
  }
  const [whole, part] = text.includes(" ") ? text.split(/\s+/) : ["0", text];
  const [top, bottom = 1] = part.split("/");
  return Number(whole) + Number(top) / bottom;
}

function exactQuoteAmount(quote, name) {
  // Grams or ml in parentheses outrank household conversions in the same quote.
  const matches = [...quote.matchAll(new RegExp(quantityPattern, "g"))];
  matches.sort((a, b) => Number(b[2] === unitFor(name)) - Number(a[2] === unitFor(name)));
  for (const [, quantity, unit] of matches) {
    const amount = toMetric(name, number(quantity), unit.replace(/\s/g, ""));
    if (amount !== null) return amount;
  }
  return null;
}

const escapeRegex = (value) => value.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
const namePattern = (name) => [...name].map(escapeRegex).join("\\s*");

function stepAmount(steps, rowName, comboId, extraNames = []) {
  const key = ingredientKey(rowName);
  const names = Object.keys(aliases).filter((name) => aliases[name] === key);
  const ingredient = `(?:${[...new Set([compact(rowName), key, ...names, ...extraNames])].map(namePattern).join("|")})`;
  const patterns = [
    `(?<![가-힣A-Za-z])${ingredient}(?:을|를|은|는)?\\s*[:(]?\\s*`
      + `(?:약\\s*|(?:약간|조금|적당량)\\s*\\(\\s*)?${quantityPattern}`
      + "(?:\\s*(반))?(?!\\s*[~～–-]\\s*\\d)",
    `(?<![\\d./~～–-])${quantityPattern}\\s*의\\s*${ingredient}(?![가-힣])`,
  ].map((pattern) => new RegExp(pattern, "g"));
  const values = [];
  for (const [index, step] of steps.entries()) {
    for (const pattern of patterns) {
      for (const [, quantity, unit, half] of step.text.matchAll(pattern)) {
        const amount = toMetric(key, number(quantity) + (half ? 0.5 : 0), unit.replace(/\s/g, ""));
        if (amount !== null) values.push([amount, step.no ?? index + 1]);
      }
    }
  }
  // F0309 uses water in the pork broth and in two separate dashi extractions.
  if (comboId === "F0309" && key === "물" && values.length === 3) {
    const stepNos = [...new Set(values.map(([, no]) => no))].join("·");
    return [values.reduce((sum, [amount]) => sum + amount, 0), stepNos];
  }
  return new Set(values.map(([amount]) => amount)).size === 1 ? values[0] : null;
}

const seed = data("combos");
const mafra = data("mafra_combos");
const foodsafety = data("foodsafety_combos");
const drafts = data("imports/foodsafety_drafts");
// Researched per-serving amounts for rows no source recipe quantifies (imports/amount_research.json).
const research = data("imports/amount_research").rows;
const corrections = data("imports/foodsafety_corrections").menus;
const sourceServings = data("reviews/foodsafety_servings_sources");
const aiReviews = new Map(data("reviews/ai_review").map((review) => [review.combo_id, review]));
const repairs = new Map(data("reviews/recipe_repairs").map((repair) => [repair.combo_id, repair]));
const knownNonSource = new Set(
  mafraBasis.amounts_not_in_source.map((row) => `${row.combo_id}/${row.name}`),
);
const fsId = (draft) => `F${draft.source.rcp_seq.padStart(4, "0")}`;
const mafraServings = (combo) => Number(combo.verification.notes.match(/원문\s*(\d+)\s*인분/)?.[1]);
const fsServings = (draft) => {
  const id = fsId(draft);
  const review = aiReviews.get(id);
  // The review rejects false source headers such as the serving count of a sauce.
  return sourceServings[id]?.servings
    ?? (review?.servings_source === "source" ? review.recipe_servings : null);
};
const fsRows = (draft) => {
  const fix = corrections[fsId(draft)];
  return fix?.fixable ? fix.ingredients : draft.ingredients;
};
const draftById = new Map(drafts.map((draft) => [fsId(draft), draft]));
const sourceId = (id) => id.startsWith("F")
  ? `식약처 COOKRCP01 RCP_SEQ ${Number(id.slice(1))}`
  : `농정원 MAFRA ${Number(id.slice(1))}`;
const sourceAmount = (row, name) => {
  const quote = row.source_quote ?? row.raw ?? "";
  if (/[~～–]/.test(quote)) return null;
  const explicit = toMetric(name, row.amount?.value, row.amount?.unit);
  if (explicit !== null) return explicit;
  // Null parsed amounts can hide actual quantities in parentheses.
  const parenthetical = quote.match(/(?:약간|적당량|조금)\s*\(([^)]+)\)/)?.[1];
  if (!row.amount) return parenthetical ? exactQuoteAmount(parenthetical, name) : null;
  // An oil stated in g is usable in ml only if this quote also gives its volume.
  return unitFor(name) === "ml" ? exactQuoteAmount(quote, name) : null;
};

const samples = new Map();
const seenRecipes = new Set();
// #517 review: deep-frying oil and the oil a pan is coated with are different amounts.
const OIL = /(?:기름|오일|식용유|올리브유|포도씨유|카놀라유|대두유|채종유|해바라기씨유|옥수수유)$/;
// Real deep-frying only: not "튀기듯 지지다" nor a mere 튀김가루 batter.
const FRY = /튀기(?!듯)|튀겨|튀긴다|기름에\s*튀/;
const deepFries = (steps) => steps.some((step) => FRY.test(step.text));
function addSamples(id, name, type, servings, rows, fried = false) {
  if (!(servings > 0)) return;
  const fingerprint = JSON.stringify([compact(name), servings, [...rows].sort()]);
  if (seenRecipes.has(fingerprint)) return;
  seenRecipes.add(fingerprint);
  const totals = new Map();
  for (const [ingredient, amount] of rows) {
    if (amount !== null) totals.set(ingredient, (totals.get(ingredient) ?? 0) + amount);
  }
  for (const [ingredient, total] of totals) {
    if (!samples.has(ingredient)) samples.set(ingredient, []);
    samples.get(ingredient).push({ id, dish: compact(name), type, fried, total, value: total / servings });
  }
}

for (const draft of drafts) {
  const ingredients = fsRows(draft);
  const rows = ingredients.map((row) => {
    const name = ingredientKey(row.name);
    const step = ingredients.filter((other) => ingredientKey(other.name) === name).length === 1
      ? stepAmount(draft.steps, row.name, fsId(draft))?.[0]
      : null;
    return [name, sourceAmount(row, name) ?? step ?? null];
  });
  addSamples(fsId(draft), draft.name, draft.suggested_cooking_type, fsServings(draft), rows, deepFries(draft.steps));
}
for (const combo of mafra) {
  const rows = combo.ingredients.map((row) => {
    const name = ingredientKey(row.name);
    const { min, max } = row.amount.fixed ?? {};
    const amount = min === max && !knownNonSource.has(`${combo.combo_id}/${row.name}`)
      ? toMetric(name, min, row.amount.unit)
      : null;
    const step = combo.ingredients.filter((other) => ingredientKey(other.name) === name).length === 1
      ? stepAmount(combo.common_steps, row.name)?.[0]
      : null;
    return [name, amount ?? step ?? null];
  });
  addSamples(combo.combo_id, combo.name, combo.cooking_type, mafraServings(combo), rows, deepFries(combo.common_steps));
}

function median(values) {
  const sorted = values.map((entry) => entry.value).sort((a, b) => a - b);
  const mid = Math.floor(sorted.length / 2);
  return sorted.length % 2 ? sorted[mid] : (sorted[mid - 1] + sorted[mid]) / 2;
}

function evidence(combo, name, steps, servings, allowDirect) {
  if (allowDirect) {
    const direct = stepAmount(steps, name, combo.combo_id);
    if (direct) {
      const [amount, step] = direct;
      return [amount, `step:${combo.combo_id} 조리 ${step}단계`];
    }
    const draft = draftById.get(combo.combo_id);
    const quotes = draft && fsRows(draft).filter(
      (row) => ingredientKey(row.name) === ingredientKey(name),
    );
    if (quotes?.length === 1) {
      const amount = sourceAmount(quotes[0], ingredientKey(name));
      if (amount !== null) return [amount, `source_ingredient:${sourceId(combo.combo_id)}`];
    }
  }
  const fried = deepFries(steps);
  const all = (samples.get(ingredientKey(name)) ?? []).filter((row) => row.id !== combo.combo_id
    && (!OIL.test(ingredientKey(name)) || row.fried === fried));
  // Pan oil coats one pan, so it does not grow with servings: the per-serving median, at most
  // the per-recipe median (a 1인분 stays small, a 4인분 gets no 4 pans' worth).
  if (OIL.test(ingredientKey(name)) && !fried) {
    const pan = all.filter((row) => row.type === combo.cooking_type);
    const pool = pan.length >= 3 ? pan : all;
    if (pool.length >= 3) {
      const where = pan.length >= 3 ? `cooking_type_median:${combo.cooking_type}` : "all_median:";
      const value = Math.min(median(pool) * servings, median(pool.map((row) => ({ value: row.total }))));
      return [value, `${where} 팬 기름 ${pool.length}건`];
    }
  }
  const same = all.filter((row) => row.dish === compact(combo.name));
  if (same.length) {
    return [median(same) * servings, `same_dish:${same.map((row) => sourceId(row.id)).join(", ")}`];
  }
  const type = all.filter((row) => row.type === combo.cooking_type);
  if (type.length >= 3) {
    return [median(type) * servings, `cooking_type_median:${combo.cooking_type} ${type.length}건`];
  }
  if (all.length >= 5) return [median(all) * servings, `all_median:${all.length}건`];
  return null;
}

function additionalEvidence(combo, name, servings) {
  const key = ingredientKey(name);
  const keys = equivalentKeys.get(key) ?? [key];
  const byRecipe = new Map();
  for (const variant of keys) {
    if (unitFor(variant) !== unitFor(key)) continue;
    for (const row of samples.get(variant) ?? []) {
      if (row.id === combo.combo_id) continue;
      const previous = byRecipe.get(row.id);
      byRecipe.set(row.id, previous ? { ...row, value: previous.value + row.value } : row);
    }
  }
  const all = [...byRecipe.values()];
  const same = all.filter((row) => row.dish === compact(combo.name));
  const type = all.filter((row) => row.type === combo.cooking_type);
  const equivalent = same.length ? same : type.length >= 3 ? type : all.length >= 5 ? all : [];
  if (equivalent.length) {
    return [median(equivalent) * servings, `equivalent_name:${equivalent.length}건`];
  }
  if (all.length) {
    return [median(all) * servings, `few_records_median:${all.length}건`];
  }
  // No public figure under any name: borrow the ingredient used the same way (same unit only).
  const use = sameUse[compact(name)];
  const used = use && unitFor(use) === unitFor(key)
    ? (samples.get(ingredientKey(use)) ?? []).filter((row) => row.id !== combo.combo_id)
    : [];
  if (used.length) return [median(used) * servings, `same_use_median:${use} ${used.length}건`];
  return null;
}

function sourceStepEvidence(combo, name, rows) {
  const key = ingredientKey(name);
  const keys = equivalentKeys.get(key) ?? [key];
  if (rows.filter((row) => keys.includes(ingredientKey(row.name))).length !== 1) return null;
  const draft = draftById.get(combo.combo_id);
  const steps = draft?.steps ?? (combo.combo_id.startsWith("M") ? combo.common_steps : []);
  const found = stepAmount(steps, name, combo.combo_id, keys);
  if (!found) return null;
  const [amount, step] = found;
  return [amount, `source_step:${sourceId(combo.combo_id)} 조리 ${step}단계`];
}

// #517: rice, batter, dough and starch water follow the usual ratio to the grain or flour
// the same menu already measures. Rice: 농촌진흥청 "맛있는 밥 짓기" (쌀 무게 1.3~1.5배,
// 부피 약 1.2배); batter: median of 9 public recipes here (0.9 by weight, ~1:1 by volume);
// dough 2:1 flour to water; 물녹말 starch 1:1~2 water.
const VOLUME_ML = { ml: 1, 컵: 200, 큰술: 15, 작은술: 5 };
const WATER_RATIOS = [
  {
    use: "밥물", cue: /밥을?\s*짓|밥물|안쳐|앉혀|안친|앉힌|취사|밥솥|쌀.{0,10}(?:위로|잠기)/,
    base: /^(?:불린)?(?:쌀|멥쌀|백미|찹쌀|현미|현미찹쌀|발아현미|흑미|잡곡|보리)$/,
    ratio: (name, volume) => /^불린/.test(name) ? (volume ? 1 : 1.2)
      : /현미|흑미|잡곡|보리/.test(name) ? (volume ? 1.4 : 1.6) : (volume ? 1.2 : 1.4),
  },
  {
    use: "물녹말", cue: /녹말|전분/,
    base: /^(?:감자|고구마|옥수수)?(?:녹말|전분)(?:가루)?$/, ratio: () => 1.5,
  },
  {
    use: "밀가루 반죽", cue: /반죽.*(?:치대|뜯|떼|밀어|밀대|수제비|칼국수|만두피)|(?:수제비|칼국수|만두피).*반죽/,
    base: /^(?:밀가루|중력분|강력분)$/, ratio: (name, volume) => volume ? null : 0.55,
  },
  {
    use: "부침·튀김 반죽", cue: /반죽|튀김옷|부침|믹서에\s*간/,
    base: /^(?:밀가루|중력분|박력분|부침가루|튀김가루|찹쌀가루|쌀가루|메밀가루)$/,
    ratio: (name, volume) => volume ? 1 : 0.9,
  },
];

const POWDER_PASTE = {
  // 겨자·카레가루는 같은 양의 물에 개는 것이 통상 비율이다.
  use: "가루 개기", cue: /개어|개서|갠다|(?:겨자|카레)가루.{0,12}물/,
  base: /^(?:겨자가루|연겨자가루|카레가루)$/, ratio: () => 1,
};
const VINEGAR_MIX = {
  // 단촛물·초절이 물은 식초와 같은 양(식초:설탕:물 1:1:1)이 통상 비율이다.
  use: "단촛물", cue: /단촛물|초절이|식초.{0,6}물.{0,12}(?:섞|만들)|물.{0,6}식초.{0,12}(?:섞|만들)/,
  base: /^(?:식초|현미식초|사과식초|양조식초)$/, ratio: () => 1,
};
const KINDS = [...WATER_RATIOS.slice(0, 2), POWDER_PASTE, VINEGAR_MIX, ...WATER_RATIOS.slice(2)];

function baseAmount(row, filled) {
  // A base the same menu filled from an estimate counts too (the water stays an estimate).
  return row.amount.fixed ? row.amount : filled ?? null;
}

function statedRatio(rows, filledRows, sentence) {
  // "물과 저염간장을 2:1 비율로": the step itself gives water's share of a measured partner.
  const match = sentence.match(/([가-힣\s,]+?)(?:을|를)\s*(\d+(?:\s*:\s*\d+)+)\s*(?:의\s*)?비율/);
  if (!match) return null;
  const names = match[1].replace(/^.*(?:에|에서|는|은)\s+/, "").trim().split(/\s*,\s*|(?<=[가-힣])(?:와|과)\s+/).map((n) => n.replace(/\s/g, ""));
  const parts = match[2].split(":").map(Number);
  if (names.length !== parts.length) return null;
  const waterAt = names.indexOf("물");
  if (waterAt < 0) return null;
  for (const [k, name] of names.entries()) {
    if (k === waterAt) continue;
    const at = rows.findIndex((row) => row.name.replace(/\s/g, "") === name);
    const amount = at >= 0 ? baseAmount(rows[at], filledRows?.[at]?.amount) : null;
    if (!amount?.fixed) continue;
    const ml = amount.unit in VOLUME_ML ? amount.fixed.max * VOLUME_ML[amount.unit]
      : amount.unit === "g" ? amount.fixed.max : null;
    if (ml != null) return [ml * parts[waterAt] / parts[k], `조리 단계 비율 ${match[2].replace(/\s/g, "")} (${rows[at].name})`];
  }
  return null;
}

function ratioWater(rows, sentences, filledRows) {
  // Each remaining water sentence must be a known use; the row covers their sum.
  if (!sentences.length) return null;
  let total = 0;
  const notes = [];
  for (const sentence of sentences) {
    const stated = statedRatio(rows, filledRows, sentence);
    if (stated) {
      total += stated[0];
      notes.push(stated[1]);
      continue;
    }
    const kind = KINDS.find((candidate) => candidate.cue.test(sentence));
    if (!kind) return null;
    if (notes.some((note) => note.startsWith(kind.use))) continue;  // one use, several sentences
    const bases = rows.map((row, at) => [row, baseAmount(row, filledRows?.[at]?.amount)])
      .filter(([row]) => kind.base.test(row.name.replace(/\s/g, "")));
    if (!bases.length || bases.some(([, amount]) => !amount?.fixed)) return null;
    const volume = bases.every(([, amount]) => amount.unit in VOLUME_ML);
    if (!volume && !bases.every(([, amount]) => amount.unit === "g")) return null;
    for (const [row, amount] of bases) {
      const ratio = kind.ratio(row.name.replace(/\s/g, ""), volume);
      if (ratio == null) return null;
      total += amount.fixed.max * (volume ? VOLUME_ML[amount.unit] : 1) * ratio;
    }
    notes.push(`${kind.use} ${bases.map(([row]) => row.name).join("·")} ${volume ? "부피" : "무게"} 기준`);
  }
  return [total, `ratio:${notes.join(", ")}`, "ml"];
}

// #517: rows the public recipe leaves unmeasured, decided one by one.
// "name": shown by name only, like 소금·후추 (seasoning, garnish, a dip the eater picks, optional fruit).
// "drop": not part of the dish (a soaking brine; a second row of an ingredient the menu already measures).
// {per_serving}: the main fish/shellfish/bean of the dish, at the 1인1회 분량 of 보건복지부
// 「2020 한국인 영양소 섭취기준」 (생선 70g, 조개류 80g, 대두 20g).
const KDRI = "serving_size:2020 한국인 영양소 섭취기준 1인1회 분량";
const ROW_DECISIONS = {
  "M00337/청정원맛선생": "name",  // kept (not dropped) so its 밀·대두·우유·쇠고기 label check stays
  "F0849/이탈리안 시즈닝": "name",
  "F0979/케이엔페퍼": "name",
  // Codex rv5: garnish, wrapping leaf, steeping peel, a thin coat of butter, cooking wine for
  // parboiling, ice — no public amount, so the name only (the steps say how to use them).
  "F0078/식용 꽃": "name", "F0331/청주": "name", "F0583/호박잎": "name",
  "F0915/오렌지껍질": "name", "F0915/멜론": "name", "F0915/생크림": "name",
  "F0916/버터": "name", "F0972/계피가루": "name", "F0981/생크림": "name",
  "F3087/얼음": "name", "F3216/어린잎채소": "name", "M00115/토마토케첩": "name",
  "M00120/치커리": "name", "M00467/식용유": "name", "M00495/얼음": "name",
  // Rows no step uses.
  "F0969/다진 레몬껍질": "drop", "F1028/바질": "drop", "M00272/실파": "drop",
  "F0993/팔각": "name", "F0788/다진 타임": "name", "F0919/다진 타임": "name",
  // 원문 "0.5" lacks only its unit; with 물 100ml that is 0.5g (레시틴 거품 통상 0.5~1%).
  "F0078/레시틴가루": { total: 0.5, unit: "g", basis: "source_step:원문 0.5(물 100ml에 0.5%)" },
  // 베이킹파우더: 밀가루 100g에 1작은술(약 4g) 통상 배합, 밀가루 35g.
  "F0795/베이킹 파우더": { total: 1.5, unit: "g", basis: "ratio:베이킹파우더 밀가루 무게의 4%" }, "F0795/체리": "name",
  "F0795/청포도": "name", "F0915/자두": "name", "F0940/된장소스": "name", "F0940/참깨소스": "name",
  "F0805/래디쉬": "name", "F0808/래디쉬": "name", "F0888/래디쉬": "name", "F0819/유자": "name",
  "F0750/깍두기": "name", "F0859/소고기육수": "name", "F3207/파프리카 피클": "name",
  "F3363/식용유": "name",  // deep-frying oil; the batter's 5g row stays measured
  "F0494/소금물": "drop", "M00074/다진마늘": "drop", "M00074/다진파": "drop",
  "F0876/금태": { per_serving: 70, unit: "g", basis: `${KDRI} 생선 70g` },
  "F0878/꽁치": { per_serving: 70, unit: "g", basis: `${KDRI} 생선 70g` },
  "F0886/조갯살": { per_serving: 80, unit: "g", basis: `${KDRI} 조개류 80g` },
  "F0832/대두": { per_serving: 20, unit: "g", basis: `${KDRI} 대두 20g` },
  "F0442/삼색분말": { total: 30, unit: "g", basis: "source_step:원문 삼색 가루 각 10g" },
  // 나물 무침 국간장: 공공 레시피 M00324·F0682·F0678 모두 채소 100g당 5ml (콩나물·숙주·미나리 60g → 3ml).
  "M00001/국간장": { total: 3, unit: "ml", basis: "ratio:나물 무침 국간장 채소 100g당 5ml(M00324·F0682·F0678)" },
  // Water in a few-gram sauce only sets its thickness, like seasoning to taste.
  "F3572/물": "name", "F0631/물": "name", "F3081/물": "name", "F0656/물": "name", "F0618/물": "name",
  "F0941/물": "drop",  // blanching water; the 물전분 has its own measured row
  // 조림장 물:간장 2:1 as stated in 식약처 F3080 구기자모듬장조림 (간장 2g → 4ml).
  "F0836/물": { total: 4, unit: "ml", basis: "ratio:조림장 물:간장 2:1 (F3080 구기자모듬장조림 조리 단계)" },
  "F3099/물": { total: 4, unit: "ml", basis: "ratio:조림장 물:간장 2:1 (F3080 구기자모듬장조림 조리 단계)" },
  // 익반죽: 쌀가루 무게의 약 0.3배 끓는 물 (멥쌀가루 180g).
  "F3768/물": { total: 55, unit: "ml", basis: "ratio:익반죽 멥쌀가루 무게의 0.3배" },
};

// #517 review (Codex, b3622a8): water rows whose steps the rules above misread, per menu.
// "median": broth/porridge/braising water the dish keeps (the rules had dropped it).
// {base, ratio}: water as a multiple of a grain/flour/egg row of the same menu.
const RICE = "ratio:밥물 농촌진흥청 쌀 무게의 1.3~1.5배";
const WATER_DECISIONS = {
  M00036: "median", F0113: "median", F0278: "median", F0606: "median", F2962: "median",
  F3569: "median",
  // 원문 "동량의 물과 저염간장" (저염간장 30g).
  F0621: { base: /^저염간장$/, ratio: 1, basis: "source_step:원문 물과 저염간장 동량" },
  F0545: { base: /^쌀$/, ratio: 6, basis: "ratio:죽 쌀 무게의 6배(쌀:물 1:6 통상)" },
  F0585: { base: /^찹쌀$/, ratio: 6, basis: "ratio:죽 찹쌀 무게의 6배(쌀:물 1:6 통상)" },
  F0749: { base: /^누룽지$/, ratio: 6, basis: "ratio:죽 누룽지 무게의 6배(쌀:물 1:6 통상)" },
  F0661: { base: /^보리$/, ratio: 5, basis: "source_step:원문 보리의 5배 물" },
  F0406: { base: /^쌀$/, ratio: 1.4, basis: RICE },
  F1065: { base: /^쌀$/, ratio: 1.4, basis: RICE },
  F0216: { base: /^쌀$/, ratio: 1, basis: "source_step:원문 쌀과 동량의 물" },
  F0125: { base: /^(?:현미|찹쌀)$/, ratio: 1.5, basis: RICE },
  F0478: { base: /^밀가루$/, ratio: 0.55, basis: "ratio:만두피 반죽 밀가루 무게의 0.55배(2:1 통상)" },
  F0794: { base: /^밀가루$/, ratio: 0.55, basis: "ratio:만두피 반죽 밀가루 무게의 0.55배(2:1 통상)" },
  F3003: { base: /^찹쌀가루$/, ratio: 0.9, basis: "ratio:부침·튀김 반죽 찹쌀가루 무게 기준" },
  F2958: { base: /^계란$/, ratio: 1 / 3, basis: "ratio:달걀말이 육수 달걀 무게의 1/3(다시마키 통상 배합)" },
  // Sauce water only sets thickness (like F3572 etc.); steaming, dipping and a second curry row are not eaten.
  F2955: "name", F0891: "name", F2959: "name", M00008: "drop", F0245: "drop", F3267: "drop",
  // Codex rv5: water for bean milk, dough, stock to simmer down, a dipping sauce, starch
  // slurry, steeping or pasta water — a 국 median does not fit, so the name only.
  F0113: "name", F0131: "name", F0547: "name", F0961: "name", F0991: "name", F2970: "name",
  F3084: "name", F3094: "name", M00169: "name", M00349: "name", F0836: "name",
  F0494: "drop", F0701: "drop",  // noodle-boiling water; soaking water poured away
};

const unresolvedReasons = {
  "F0038/표고버섯 기둥": "원문에서 육수에 쓴 표고버섯 기둥을 건지는 단계이며 별도 중량 없음",
  "F0078/레시틴가루": "원문 0.5에 계량 단위 없음",
  "F0376/대파뿌리": "채소국물 총량만 있고 대파뿌리 분량 없음",
  "F0442/삼색분말": "원문은 각 10g이며 한 행에 합산할 분말 종류가 특정되지 않음",
  "F0683/콩기름": "원문 4g을 ml로 환산할 기존 근거 없음",
  "F0749/누룽지": "원문 50에 계량 단위 없음",
  "F0749/파래김": "원문 0.5에 계량 단위 없음",
  "F0750/깍두기": "원문 5에 계량 단위 없음",
  "F0750/건멸치": "원문 2.5에 계량 단위 없음",
  "F0788/다진 타임": "원문 0.5에 계량 단위 없음",
  "F0919/다진 타임": "원문 0.5에 계량 단위 없음",
  "F3087/콩기름": "원문 5g을 ml로 환산할 기존 근거 없음",
  "F3299/크래미": "원문 2줄을 g으로 환산할 기존 근거 없음",
  "F3568/스파게티면(건면)(5g)": "원문 재료표 5g이 메뉴명과 조리 단계에 부합하지 않음",
};

function effectiveRows(combo, repair) {
  const rows = combo.ingredients.map((row) => ({ ...row }));
  for (const fix of repair?.amounts ?? []) rows[fix.row].amount = fix.amount;
  return rows.filter((row) => !repair?.drop?.includes(row.name)).concat(repair?.add ?? []);
}

function targetServings(combo) {
  const review = aiReviews.get(combo.combo_id);
  if (review) return review.recipe_servings;
  return combo.servings_basis.adults + combo.servings_basis.children;
}

const result = { amounts: {}, drops: {}, unresolved: [] };
const changes = [];
for (const combo of [...seed, ...mafra, ...foodsafety]) {
  const id = combo.combo_id;
  const repair = repairs.get(id);
  const rows = effectiveRows(combo, repair);
  const steps = Object.entries({ common: combo.common_steps, ...combo.finishes }).flatMap(
    ([scope, entries]) => entries.map(
      (step) => repair?.steps?.find(
        (fix) => fix.version === combo.version && fix.scope === scope && fix.no === step.no,
      ) ?? step,
    ),
  );
  const servings = targetServings(combo);
  for (const [index, row] of rows.entries()) {
    if (row.amount.unit !== "적당량") continue;
    const key = ingredientKey(row.name);
    // To-taste seasonings keep no amount: the list shows the name, the steps say how much.
    if (toTaste.has(key)) continue;
    // A salty seasoning used only "to season" (간을 맞춘다) is to taste, like 소금.
    const said = steps.flatMap((step) => step.text.split(/[.!?\n]/))
      .filter((sentence) => sentence.replace(/\s/g, "").includes(row.name.replace(/\s/g, "")));
    if (/간장$|액젓$|새우젓$/.test(key) && said.length && !ROW_DECISIONS[`${id}/${row.name}`]
      && said.every((sentence) => /간을|간하|간\s*맞|간이\s*맞|기호에|입맛에/.test(sentence))) continue;
    // Garnish (장식·고명·곁들임) the source leaves unmeasured: name only; the steps say how to use it.
    // The garnish word must follow this ingredient in its own clause (not "밥을 담고 … 고추장을 곁들인다").
    const garnish = (sentence) => {
      const flat = sentence.replace(/\s/g, "");
      const after = flat.slice(flat.indexOf(row.name.replace(/\s/g, "")));
      const clause = after.split(/담고|담은|올리고|넣고|굽고|찍어|바르고|뿌린뒤|썰어/)[0];
      return /장식|고명|곁들|띄워/.test(clause.slice(0, 25));
    };
    if (said.length && said.every(garnish)
      && !ROW_DECISIONS[`${id}/${row.name}`]) continue;
    // Deep-frying oil depends on the pot and is not eaten: name only (like F3363).
    if (OIL.test(key) && !/참기름|들기름|고추기름/.test(key) && deepFries(steps)) continue;
    const waterDecision = waterLike.test(key) || key === "생수" ? WATER_DECISIONS[id] : undefined;
    if (waterDecision?.base) {
      let total = 0;
      for (const [at, other] of rows.entries()) {
        if (!waterDecision.base.test(other.name.replace(/\s/g, ""))) continue;
        const amount = baseAmount(other, result.amounts[id]?.[at]?.amount);
        if (amount?.fixed && amount.unit === "g") total += amount.fixed.max * waterDecision.ratio;
      }
      if (total) {
        const value = Math.max(5, Math.round(total / 5) * 5);
        (result.amounts[id] ??= {})[index] = {
          name: row.name, servings, amount: { unit: "ml", fixed: { min: value, max: value } },
          amount_basis: waterDecision.basis,
        };
        changes.push([combo.name, row.name, `${value}ml`, waterDecision.basis]);
        continue;
      }
    }
    const decision = typeof waterDecision === "string" && waterDecision !== "median"
      ? waterDecision : ROW_DECISIONS[`${id}/${row.name}`];
    if (decision === "name") continue;
    if (decision === "drop") {
      (result.drops[id] ??= []).push(index);
      continue;
    }
    if (decision) {
      const value = decision.total ?? decision.per_serving * servings;
      (result.amounts[id] ??= {})[index] = {
        name: row.name, servings, amount: { unit: decision.unit, fixed: { min: value, max: value } },
        amount_basis: decision.basis,
      };
      changes.push([combo.name, row.name, `${value}${decision.unit}`, decision.basis]);
      continue;
    }
    const allowDirect = rows.filter((other) => ingredientKey(other.name) === key).length === 1;
    const found = evidence(combo, row.name, steps, servings, allowDirect)
      ?? additionalEvidence(combo, row.name, servings)
      ?? sourceStepEvidence(combo, row.name, rows)
      ?? (([found]) => found && [found.per_serving * servings, found.basis, found.unit])(
        [research[`${id}/${index}`]?.name === row.name ? research[`${id}/${index}`] : null],
      );
    if (!found) {
      result.unresolved.push({
        combo_id: id, menu: combo.name, row: index, name: row.name,
        reason: unresolvedReasons[`${id}/${row.name}`]
          ?? "같은 재료의 환산·인분 근거와 해당 메뉴의 조리 단계 수치 없음",
      });
      continue;
    }
    const [value, basis, unit] = found;
    // #517 review: water's use differs by dish. A median stands in only for broth (poured in
    // and boiled or braised, not batter/sauce/rice water); plain water the steps use only to
    // blanch, soak or rinse is dropped; anything else holds the menu.
    if (waterLike.test(key) && waterDecision !== "median"
      && /^(?:cooking_type|all|few_records)_median/.test(basis)) {
      const text = steps.map((step) => step.text).join(" ");
      const uses = text.split(/[.!?]/).filter(
        (sentence) => /(?<!소금)(?<!해)(?<!핏)(?<!나)(?<!계란)(?<!달걀)(?<!김치\s*국)물(?![기엿총밤])/.test(sentence)
          || (key !== "물" && sentence.replace(/\s/g, "").includes(key)),
      );
      const discarded = (s) => /데치|데쳐|데친|삶|불리|불려|불린|부린|헹|씻|해감|담가|담갔|담근|담그|담궈|담군|담구|얼음물|끓는\s*물에|물에\s*절|깔고|김이\s*오른|찜통/.test(s) && !/육수|국물/.test(s);
      // Water made into batter, dressing, a sauce or rice water (not 후춧가루·양념한 고기).
      // "반죽을 (얇게) 뜯어 넣는다" adds dough to broth; the water is still the broth.
      const mixed = (s) => /반죽(?!을\s*(?:얇게\s*)?(?:뜯|떼))|단촛물|드레싱|밥을\s*짓|밥물|취사|소스를\s*만|양념장을\s*만|식초와\s*물|물과\s*식초/.test(s);
      const plain = /^(?:물|끓는물|냉수|온수|미지근한물|찬물|생수)$/.test(key);
      // The steps decide; the dish type only when no step mentions water (types are noisy).
      const brothStep = uses.some(
        (s) => !discarded(s) && !mixed(s) && ((/붓|부어|넣|부은|붓는/.test(s)
          && /조리|조린|조려|익히|국물|육수|자작/.test(s)) || /끓|졸|우려|우린|다시물|국물을\s*만들/.test(s)),
      );
      const soupType = ["국", "찌개"].includes(combo.cooking_type) && !uses.every(discarded);
      const broth = brothStep || (soupType && !uses.some(mixed));
      // Blanching water and "국물 없이" are not the row's use; rice water may reuse blanching water.
      const rice = WATER_RATIOS[0].cue;
      let ratioUses = uses.filter((s) => rice.test(s)
        || (!discarded(s) && !/끓는\s*물에/.test(s) && !/국물\s*없이/.test(s)));
      if (!ratioUses.length) ratioUses = text.split(/[.!?]/).filter((s) => rice.test(s));
      const ratioFound = !broth
        ? ratioWater(rows, ratioUses, result.amounts[id]) : null;
      if (ratioFound) {
        const [total, ratioBasis] = ratioFound;
        const rounded = Math.max(5, Math.round(total / 5) * 5);
        (result.amounts[id] ??= {})[index] = {
          name: row.name, servings, amount: { unit: "ml", fixed: { min: rounded, max: rounded } },
          amount_basis: ratioBasis,
        };
        changes.push([combo.name, row.name, `${rounded}ml`, ratioBasis]);
        continue;
      }
      if (!broth) {
        if ((plain || key === "쌀뜨물") && uses.length && uses.every(discarded) && !uses.some(mixed)) {
          (result.drops[id] ??= []).push(index);
        } else {
          result.unresolved.push({
            combo_id: id, menu: combo.name, row: index, name: row.name,
            reason: "물이 국물이 아니라 반죽·양념·밥물 등에 쓰여 다른 요리의 물 양을 쓸 수 없음",
          });
        }
        continue;
      }
    }
    // #517 review: a second unit for an ingredient the menu already measures cannot be merged.
    const newUnit = unit ?? unitFor(key);
    const clash = rows.some((other) => other !== row && other.ingredient_id === row.ingredient_id
      && other.amount.unit !== "적당량" && other.amount.unit !== newUnit);
    if (clash) {
      result.unresolved.push({
        combo_id: id, menu: combo.name, row: index, name: row.name,
        reason: "같은 재료가 다른 단위로 이미 있어 합칠 수 없음",
      });
      continue;
    }
    const increment = value < 1 ? 0.5 : value < 10 ? 1 : 5;
    const rounded = Math.max(increment, Math.round(value / increment) * increment);
    const amount = { unit: unit ?? unitFor(key), fixed: { min: rounded, max: rounded } };
    (result.amounts[id] ??= {})[index] = {
      name: row.name,
      servings,
      amount,
      amount_basis: basis,
    };
    changes.push([combo.name, row.name, `${rounded}${amount.unit}`, basis]);
  }
}

if (process.argv.includes("--check")) {
  if (!isDeepStrictEqual(result, JSON.parse(readFileSync(output, "utf8")))) {
    throw new Error("recipe_amounts.json is stale");
  }
} else {
  // One line per ingredient keeps the generated artifact easy to scan in a diff.
  const menus = Object.entries(result.amounts).map(([id, rows]) => {
    const lines = Object.entries(rows).map(
      ([index, row]) => `      "${index}": ${JSON.stringify(row)}`,
    );
    return `    "${id}": {\n${lines.join(",\n")}\n    }`;
  });
  const unresolved = result.unresolved.map((row) => `    ${JSON.stringify(row)}`);
  writeFileSync(
    output,
    `{\n  "amounts": {\n${menus.join(",\n")}\n  },\n  "drops": ${JSON.stringify(result.drops)},\n  "unresolved": [\n`
      + `${unresolved.join(",\n")}\n  ]\n}\n`,
  );
}

const groups = {};
for (const [, , , basis] of changes) {
  const key = basis.split(":")[0];
  groups[key] = (groups[key] ?? 0) + 1;
}
console.log("Converted:", groups);
console.log("Unresolved:", result.unresolved.length, result.unresolved.slice(0, 20));
for (const name of ["소금", "후춧가루", "참기름", "깨소금", "식용유", "물"]) {
  const entries = samples.get(name) ?? [];
  console.log(name, entries.length ? median(entries) : null, unitFor(name), entries.length);
}
const drawn = [...changes];
for (let i = 0; i < 10 && drawn.length; i++) {
  console.log(...drawn.splice(Math.floor(Math.random() * drawn.length), 1)[0]);
}
