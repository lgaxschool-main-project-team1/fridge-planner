import pytest

from app.tools import food_product_lookup as food

ROW = {
    "PRDLST_REPORT_NO": "195505090011",
    "PRDLST_NM": "시연용 소스",
    "BAR_CD": "08801791000055",
    "POG_DAYCNT": "실온 2년",
    "BSSH_NM": "시연 제조사",
}


@pytest.mark.parametrize(
    ("field", "service", "param", "barcode"),
    [
        ("barcode", "C005", "BAR_CD", ROW["BAR_CD"]),
        ("report_number", "I1250", "PRDLST_REPORT_NO", None),
    ],
)
def test_exact_product_lookup_preserves_reference_period(
    monkeypatch, field, service, param, barcode
):
    monkeypatch.setenv("ONEEAT_FOODSAFETY_API_KEY", "fake-key")

    def fetch(key, fetched_service, fetched_param, value):
        assert (key, fetched_service, fetched_param, value) == (
            "fake-key",
            service,
            param,
            ROW[param],
        )
        return {service: {"RESULT": {"CODE": "INFO-000"}, "total_count": "2", "row": [ROW, ROW]}}

    monkeypatch.setattr(food, "_fetch", fetch)
    assert food.lookup_food_product(field, ROW[param]) == {
        "source": "food_safety_korea",
        "items": [
            {
                "report_number": ROW["PRDLST_REPORT_NO"],
                "barcode": barcode,
                "product_name": "시연용 소스",
                "manufacturer": "시연 제조사",
                "reference_period_text": "실온 2년",
            }
        ],
        "truncated": False,
    }


@pytest.mark.parametrize("code", ["INFO-100", "INFO-110", "INFO-300", "ERROR-500"])
def test_lookup_errors_are_not_no_match(code):
    batch = {"RESULT": {"CODE": code}}
    with pytest.raises(food.FoodProductLookupUnavailable):
        food._parse({"C005": batch}, "C005", "BAR_CD", ROW["BAR_CD"])


def test_empty_and_inexact_provider_results_are_distinct():
    empty = {"RESULT": {"CODE": "INFO-200"}}
    assert food._parse({"C005": empty}, "C005", "BAR_CD", ROW["BAR_CD"]) == ([], False)
    wrong = {"RESULT": {"CODE": "INFO-000"}, "total_count": "1", "row": [ROW]}
    # Rows without an exact match are "no product", not an outage (no 503).
    assert food._parse({"C005": wrong}, "C005", "BAR_CD", "8801000000000") == ([], False)
    page = {"RESULT": {"CODE": "INFO-000"}, "total_count": "25", "row": [ROW] * 20}
    assert food._parse({"C005": page}, "C005", "BAR_CD", "8801000000000") == ([], True)
