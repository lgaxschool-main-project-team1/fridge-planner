"""Compare recorded fridge Vision responses against the same reviewed requests."""

import argparse
import csv
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
STATUSES = {"confirmed", "uncertain", "not_seen"}
QUALITY_ALIASES = {"readable": "ok", "partial": "ok"}


def read_csv(name):
    with (ROOT / name).open(encoding="utf-8-sig", newline="") as source:
        return list(csv.DictReader(source))


def rate(numerator, denominator):
    return round(numerator / denominator, 4) if denominator else None


def load_gold(smoke_draft=None):
    requests = read_csv("fridge_requests.csv")
    labels = read_csv("fridge_ingredient_labels.csv")
    gold = {}
    for request in requests:
        key = request["request_id"]
        if smoke_draft is not None:
            if key not in smoke_draft or request["review_status"] != "draft":
                continue
            required_review_status = "draft"
        elif request["review_status"] == "reviewed":
            required_review_status = "reviewed"
        else:
            continue
        quality = request["expected_photo_quality"]
        quality = QUALITY_ALIASES.get(quality, quality)
        rows = [row for row in labels if row["request_id"] == key]
        expected = {row["ingredient_id"]: row for row in rows}
        ids = {item["ingredient_id"] for item in json.loads(request["required_ingredients_json"])}
        if quality == "unreadable":
            if rows:
                raise ValueError(f"{key}: unreadable gold must have no ingredient labels")
        elif set(expected) != ids or len(rows) != len(ids) or any(
            row["review_status"] != required_review_status for row in rows
        ):
            raise ValueError(f"{key}: incomplete or unreviewed ingredient labels")
        gold[key] = (quality, expected)
    if smoke_draft is not None and (missing := sorted(smoke_draft - gold.keys())):
        raise ValueError(f"Unknown or non-draft smoke requests: {missing}")
    if not gold:
        raise ValueError("No reviewed requests. Freeze the reviewed labels before scoring.")
    return gold


def read_predictions(path, gold):
    predictions = {}
    with path.open(encoding="utf-8-sig") as source:
        for line in source:
            if not line.strip():
                continue
            row = json.loads(line)
            key = row["request_id"]
            if key in predictions:
                raise ValueError(f"{path.name}: duplicate request {key}")
            predictions[key] = row["response"]
    if predictions.keys() != gold.keys():
        missing = sorted(gold.keys() - predictions.keys())
        extra = sorted(predictions.keys() - gold.keys())
        raise ValueError(f"{path.name}: missing {missing}, extra {extra}")
    return predictions


def score(gold, predictions):
    tp = fp = fn = no_evidence = unsupported = uncertain = targets = 0
    uncertain_gold = overconfirmed = 0
    unreadable = unreadable_correct = false_unreadable = quality_correct = 0
    reasons = reason_matches = invalid = 0
    for key, (quality, expected) in gold.items():
        response = predictions[key]
        predicted_quality = response.get("photo_quality")
        results = response.get("ingredient_results")
        quality_correct += predicted_quality == quality
        if not isinstance(results, list):
            invalid += 1
            results = []
        actual = {}
        for row in results:
            ingredient = row.get("ingredient_id")
            if ingredient in actual or ingredient not in expected or row.get("status") not in STATUSES:
                invalid += 1
                continue
            actual[ingredient] = row
        if quality == "unreadable":
            unreadable += 1
            unreadable_correct += predicted_quality == "unreadable" and not results
            continue
        if predicted_quality == "unreadable":
            false_unreadable += 1
            actual = {}
        for ingredient, label in expected.items():
            prediction = actual.get(ingredient, {})
            status = prediction.get("status")
            targets += 1
            uncertain += status == "uncertain"
            positive = label["status"] == "confirmed"
            tp += positive and status == "confirmed"
            fp += not positive and status == "confirmed"
            fn += positive and status != "confirmed"
            no_evidence += label["status"] == "not_seen"
            unsupported += label["status"] == "not_seen" and status == "confirmed"
            uncertain_gold += label["status"] == "uncertain"
            overconfirmed += label["status"] == "uncertain" and status == "confirmed"
            if label["reason"]:
                reasons += 1
                reason_matches += prediction.get("reason") == label["reason"]
    return {
        "requests": len(gold),
        "ingredient_targets": targets,
        "tp": tp, "fp": fp, "fn": fn,
        "precision": rate(tp, tp + fp),
        "recall": rate(tp, tp + fn),
        "f1": rate(2 * tp, 2 * tp + fp + fn),
        "not_seen_targets": no_evidence,
        "not_seen_confirmed": unsupported,
        "unsupported_confirmation_rate": rate(unsupported, no_evidence),
        "uncertain_targets": uncertain_gold,
        "uncertain_confirmed": overconfirmed,
        "overconfirmation_rate": rate(overconfirmed, uncertain_gold),
        "uncertain_rate": rate(uncertain, targets),
        "photo_quality_accuracy": rate(quality_correct, len(gold)),
        "unreadable_gold": unreadable,
        "unreadable_correct": unreadable_correct,
        "false_unreadable": false_unreadable,
        "invalid_ingredient_rows_or_result_arrays": invalid,
        "reason_accuracy": rate(reason_matches, reasons),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("predictions", nargs="+", type=Path)
    parser.add_argument("--smoke-draft", action="append", metavar="REQUEST_ID",
                        help="Score only these draft requests for a preliminary smoke check.")
    args = parser.parse_args()
    try:
        gold = load_gold(set(args.smoke_draft) if args.smoke_draft else None)
        for path in args.predictions:
            mode = "draft_smoke" if args.smoke_draft else "reviewed"
            print(json.dumps({"file": str(path), "evaluation_mode": mode,
                              **score(gold, read_predictions(path, gold))}))
    except (ValueError, KeyError, OSError) as error:
        parser.exit(2, f"{error}\n")


if __name__ == "__main__":
    main()
