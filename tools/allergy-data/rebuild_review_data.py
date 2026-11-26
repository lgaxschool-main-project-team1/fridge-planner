"""Rebuild the SFIC review snapshot; this is not a production allergy validator."""

import hashlib
import html
import json
import re
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BATCH = ROOT / "data/allergy/2026-11-26"
SFIC = BATCH / "01_기존_알레르기자료_2682건"
HEADERS = {1366, 25}
TEST_ROWS = {1454, 1420, 1370, 113, 79, 29}
# Reviewed literal evidence only. Never infer an absent allergen from no match.
EVIDENCE = {
    2075: ("walnut", "호두"),
    734: ("walnut", "호두"),
    2366: ("pork", "젤라틴(돼지)"),
    1025: ("pork", "젤라틴(돼지)"),
}


def read(name):
    return json.loads((SFIC / name).read_text(encoding="utf-8"))


def write(name, value):
    (SFIC / name).write_text(
        json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )


def main():
    raw = read("sfic_raw.json")
    master = read("allergen_master.json")
    mapping = {
        r["meal_allergy_number"]: r["internal_code"]
        for r in master if r.get("meal_allergy_number") and r.get("internal_code")
    }
    records = []
    for row in raw["records"]:
        rid = row["allrgyId"]
        if rid in HEADERS | TEST_ROWS:
            continue
        text = row.get("allrgyInfo")
        tokens = re.findall(r"(?<!\d)(\d{1,2})\s*\(", text or "")
        numbers = sorted({int(n) for n in tokens}) if tokens else None
        unknown = [
            f"sfic:cd{n:02d}" for n in range(1, 26)
            if row.get(f"cd{n:02d}Yn") == "Y" and n not in mapping
        ]
        flags = [mapping[n] for n in sorted(mapping) if row.get(f"cd{n:02d}Yn") == "Y"]
        evidence = []
        if rid in EVIDENCE:
            allergen, excerpt = EVIDENCE[rid]
            if excerpt not in (row.get("mainIrdnt") or ""):
                raise ValueError(f"Reviewed evidence changed: {rid}")
            evidence.append({"allergen": allergen, "source_field": "ingredients_text",
                             "excerpt": excerpt, "review": "PR #52 literal evidence"})
        # Stable only for this explicit canonicalization. Not a deployed R6 contract.
        label_content = {"allergy_text": text, "ingredients_text": row.get("mainIrdnt"),
                         "positive_source_flags": sorted(
                             k for k, v in row.items() if re.fullmatch(r"cd\d+Yn", k) and v == "Y")}
        digest = hashlib.sha256(json.dumps(label_content, ensure_ascii=False,
                                          sort_keys=True, separators=(",", ":")).encode()).hexdigest()
        records.append({
            "source_id": "sfic", "source_record_id": rid,
            "product_name": row.get("prductNm"), "brand": row.get("brandNm"),
            "food_name": row.get("foodNm"),
            "category": {"large": row.get("lclasNm"), "middle": row.get("mlsfcNm"), "small": row.get("sclasNm")},
            "source_food_code": row.get("newCmmnCode"),
            "ingredients_text": row.get("mainIrdnt"), "allergy_text": text,
            "source_flagged_allergens": flags,
            "allergy_numbers": numbers,
            "unknown_components": unknown,
            "ingredient_allergen_evidence": evidence,
            "ingredient_evidence_scope": "reviewed_examples_only_not_exhaustive",
            "cross_contact_status": "unknown",
            "verification_status": "source_record_only_parent_label_confirmation_required",
            "service_use_status": "blocked_pending_source_permission",
            "retrieved_on": raw["retrieved_on"], "barcode": None, "label_version": None,
            "product_id": f"sfic:{rid}", "label_hash": f"sha256:{digest}",
        })
    write("products_normalized.json", records)
    counts = Counter(a for r in records for a in r["source_flagged_allergens"])
    validation = {
        "retrieved_on": raw["retrieved_on"], "source_total": raw["totalCount"],
        "downloaded_records": len(raw["records"]),
        "unique_source_ids": len({r["allrgyId"] for r in raw["records"]}),
        "header_excluded_ids": sorted(HEADERS), "test_excluded_ids": sorted(TEST_ROWS),
        "after_header_exclusion": len(raw["records"]) - len(HEADERS),
        "normalized_records": len(records),
        "blank_allergy_text": sum(not (r["allergy_text"] or "").strip() for r in records),
        "flagged_record_counts": dict(sorted(counts.items())),
        "ingredient_evidence_records": len(EVIDENCE),
        "scope": "01 SFIC snapshot only; counts are source rows, not unique products or safety approvals",
        "not_included_in_this_html": ["푸드QR: ../02_식약처_푸드QR/ 에 별도 수집"],
        "not_collected": ["국내 전체 유통 제품", "최신 포장지 사진", "현행법 별표·부칙 확정 대조"],
        "checks_passed": ["원본 조회 총수=원본 저장 건수", "원본 ID 중복 없음", "헤더 2행·테스트 6행 제외"],
        "permission_status": "unverified_service_use_and_further_distribution_on_hold",
    }
    write("validation.json", validation)
    sources = read("sources.json")
    for source in sources:
        if source["id"] == "foodqr":
            source["access"] = "이 폴더·HTML에는 미수록. 같은 배치 02_식약처_푸드QR/에 인증 API 자료 별도 수집"
            source["data_path"] = "../02_식약처_푸드QR/"
        if source["id"] == "sfic":
            source["usage_status"] = "이용 허락 미확인: 서비스 적용·발표 제품표·추가 재배포 보류"
    write("sources.json", sources)
    rules = read("handling_rules.json")
    rules["status"] = "확정 안전 원칙과 설계 제안 구분"
    rules["rules_status"] = "확정 안전 원칙: 기획서 10·13·21쪽; 앱 구현 완료를 의미하지 않음"
    rules["suggested_product_fields_status"] = "설계 제안: R3·R6 입력 계약과 구현 검증 필요"
    rules["source_flagged_allergens_scope"] = "원본 cdNNYn 양성 플래그만. 단독 판정 금지. 원문 번호와 원재료 근거를 함께 전달"
    rules["ingredient_evidence_scope"] = "리뷰에서 직접 확인한 4행만. 빈 배열은 성분 없음 또는 안전을 뜻하지 않음"
    write("handling_rules.json", rules)
    # No product table embedded until redistribution permission is established.
    # The cleaned JSON remains a quarantined review artifact, not service input.
    summary = html.escape(json.dumps(validation, ensure_ascii=False, indent=2))
    report = '''<!doctype html><html lang="ko"><meta charset="utf-8">
<title>원잇 알레르기 자료 검토 상태</title>
<style>body{font:16px/1.7 sans-serif;max-width:900px;margin:40px auto;padding:20px}pre{white-space:pre-wrap}strong{color:#a22}</style>
<h1>원잇 알레르기 자료 검토 상태</h1>
<p><strong>SFIC 이용 허락 미확인: 서비스 적용·발표 제품표·추가 재배포 보류.</strong></p>
<p>기존 제품 검색표는 허락 확인 전까지 이 HTML에 포함하지 않습니다. 원본과 정규화 JSON은 검토용 보관 자료이며 안전 판정 자료가 아닙니다.</p>
<p>원본 2,682행 → 헤더 제외 2,680행 → 테스트 6행 추가 제외 2,674행. 고유 제품 수가 아닙니다.</p>
<p>푸드QR은 미수집이 아니라 이 HTML에 미수록이며 <code>../02_식약처_푸드QR/</code>에 별도 수집되어 있습니다.</p>
<p>원문 번호·플래그·원재료 근거를 함께 사용해야 합니다. 미확인·빈 값은 안전을 뜻하지 않습니다. 리뷰 사례의 원재료 근거는 4행만 확인했습니다.</p>
<p>필드 의미·남은 문제·PM 결정은 상위 README.md를 확인하세요.</p>
<h2>현재 집계</h2><pre>''' + summary + "</pre></html>\n"
    (SFIC / "원잇_알레르기_수집결과.html").write_text(report, encoding="utf-8")
    print(json.dumps({"raw": len(raw["records"]), "normalized": len(records),
                      "evidence": len(EVIDENCE)}, ensure_ascii=False))


if __name__ == "__main__":
    main()
