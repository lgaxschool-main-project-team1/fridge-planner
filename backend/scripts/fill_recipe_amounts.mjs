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

function stepAmount(steps, rowName, comboId) {
  const key = ingredientKey(rowName);
  const names = Object.keys(aliases).filter((name) => aliases[name] === key);
  const ingredient = `(?:${[...new Set([compact(rowName), key, ...names])].map(namePattern).join("|")})`;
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
function addSamples(id, name, type, servings, rows) {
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
    samples.get(ingredient).push({ id, dish: compact(name), type, value: total / servings });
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
  addSamples(fsId(draft), draft.name, draft.suggested_cooking_type, fsServings(draft), rows);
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
  addSamples(combo.combo_id, combo.name, combo.cooking_type, mafraServings(combo), rows);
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
  const all = (samples.get(ingredientKey(name)) ?? []).filter((row) => row.id !== combo.combo_id);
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

const result = { amounts: {}, unresolved: [] };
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
    const allowDirect = rows.filter((other) => ingredientKey(other.name) === key).length === 1;
    const found = evidence(combo, row.name, steps, servings, allowDirect);
    if (!found) {
      result.unresolved.push({ combo_id: id, menu: combo.name, row: index, name: row.name });
      continue;
    }
    const [value, basis] = found;
    const increment = value < 1 ? 0.5 : value < 10 ? 1 : 5;
    const rounded = Math.max(increment, Math.round(value / increment) * increment);
    const amount = { unit: unitFor(key), fixed: { min: rounded, max: rounded } };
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
    `{\n  "amounts": {\n${menus.join(",\n")}\n  },\n  "unresolved": [\n`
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
