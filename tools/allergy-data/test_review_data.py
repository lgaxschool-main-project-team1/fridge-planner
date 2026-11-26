"""Regression checks for review findings, preserving unknown != absent."""

import json
import unittest

from rebuild_review_data import SFIC, HEADERS, TEST_ROWS


class ReviewSnapshotTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.raw = json.loads((SFIC / "sfic_raw.json").read_text(encoding="utf-8"))
        cls.rows = json.loads((SFIC / "products_normalized.json").read_text(encoding="utf-8"))
        cls.by_id = {r["source_record_id"]: r for r in cls.rows}

    def test_exclusions_preserve_null_named_normal_foods(self):
        raw_ids = {r["allrgyId"] for r in self.raw["records"]}
        self.assertEqual(set(self.by_id), raw_ids - HEADERS - TEST_ROWS)
        self.assertEqual(len(self.rows), 2674)
        self.assertTrue(any(r["product_name"] is None for r in self.rows))

    def test_raw_flags_and_text_preserved_for_all_rows(self):
        raw_by_id = {r["allrgyId"]: r for r in self.raw["records"]}
        for rid, row in self.by_id.items():
            original = raw_by_id[rid]
            self.assertEqual(row["allergy_text"], original.get("allrgyInfo"))
            self.assertEqual(row["ingredients_text"], original.get("mainIrdnt"))
            expected = [f"sfic:cd{n:02d}" for n in range(20, 26)
                        if original.get(f"cd{n:02d}Yn") == "Y"]
            self.assertEqual(row["unknown_components"], expected)

    def test_reviewed_ingredients_survive_null_or_incomplete_allergy_fields(self):
        for rid, allergen, excerpt in [(2075, "walnut", "호두"), (734, "walnut", "호두"),
                                       (2366, "pork", "젤라틴(돼지)"), (1025, "pork", "젤라틴(돼지)")]:
            row = self.by_id[rid]
            self.assertNotIn(allergen, row["source_flagged_allergens"])
            evidence = row["ingredient_allergen_evidence"]
            self.assertEqual(evidence[0]["allergen"], allergen)
            self.assertEqual(evidence[0]["excerpt"], excerpt)
            self.assertIn(excerpt, row["ingredients_text"])
        self.assertIsNone(self.by_id[2075]["allergy_numbers"])
        self.assertEqual(self.by_id[2074]["allergy_numbers"], [5, 6])
        self.assertEqual(self.by_id[2074]["source_flagged_allergens"], ["wheat"])

    def test_no_row_is_a_service_safety_approval(self):
        self.assertTrue(all(r["service_use_status"] == "blocked_pending_source_permission" for r in self.rows))
        self.assertTrue(all(r["cross_contact_status"] == "unknown" for r in self.rows))
        report = (SFIC / "원잇_알레르기_수집결과.html").read_text(encoding="utf-8")
        self.assertNotIn("<tbody>", report)
        self.assertNotIn("인증키 미보유", report)


if __name__ == "__main__":
    unittest.main()
