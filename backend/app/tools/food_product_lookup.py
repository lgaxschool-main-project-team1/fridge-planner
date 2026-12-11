"""Read public product reference text from the Food Safety Korea Open API."""

import json
import os
import re
from http.client import HTTPException, HTTPSConnection
from typing import Literal

LookupField = Literal["barcode", "report_number"]
_LIMIT = 20
_MAX_BYTES = 256 * 1024
_HOST = "openapi.foodsafetykorea.go.kr"
BARCODE_PATTERN = r"^[0-9]{8,14}$"
REPORT_NUMBER_PATTERN = r"^[0-9]{8,24}$"


class FoodProductLookupUnavailable(Exception):
    """Product information could not be read from the configured provider."""


def _fetch(key: str, service: str, param: str, value: str) -> dict:
    # The provider requires the secret in the request path. Do not use a client
    # that logs URLs or follows redirects to a different host.
    connection = HTTPSConnection(_HOST, timeout=4)
    try:
        connection.request("GET", f"/api/{key}/{service}/json/1/{_LIMIT}/{param}={value}")
        response = connection.getresponse()
        if response.status != 200:
            raise FoodProductLookupUnavailable
        body = response.read(_MAX_BYTES + 1)
        if len(body) > _MAX_BYTES:
            raise FoodProductLookupUnavailable
        return json.loads(body)
    except (OSError, HTTPException, ValueError):
        raise FoodProductLookupUnavailable from None
    finally:
        connection.close()


def _parse(payload: dict, service: str, param: str, value: str) -> tuple[list[dict], bool]:
    try:
        batch = payload[service]
        code = batch["RESULT"]["CODE"]
        if code == "INFO-200":
            return [], False
        if code != "INFO-000":
            raise FoodProductLookupUnavailable
        count = int(batch["total_count"])
        rows = batch.get("row", [])
        if not isinstance(rows, list) or count < len(rows) or len(rows) != min(count, _LIMIT):
            raise FoodProductLookupUnavailable
        items = []
        for row in rows:
            report = row["PRDLST_REPORT_NO"].strip()
            name = row["PRDLST_NM"].strip()
            if (
                row[param].strip() != value
                or not name
                or not re.fullmatch(REPORT_NUMBER_PATTERN, report)
            ):
                continue
            item = {
                "report_number": report,
                "barcode": value if param == "BAR_CD" else None,
                "product_name": name,
                "manufacturer": (row.get("BSSH_NM") or "").strip() or None,
                "reference_period_text": (row.get("POG_DAYCNT") or "").strip() or None,
            }
            if item not in items:
                items.append(item)
        # Rows that are not an exact match mean "no such product", not a provider
        # failure: the parent can still type the printed date.
        return items, count > _LIMIT
    except (AttributeError, KeyError, TypeError, ValueError):
        raise FoodProductLookupUnavailable from None


def lookup_food_product(field: LookupField, value: str) -> dict:
    service, param, pattern = (
        ("C005", "BAR_CD", BARCODE_PATTERN)
        if field == "barcode"
        else ("I1250", "PRDLST_REPORT_NO", REPORT_NUMBER_PATTERN)
    )
    key = os.environ.get("ONEEAT_FOODSAFETY_API_KEY", "").strip()
    if not re.fullmatch(r"[a-zA-Z0-9_-]+", key) or not re.fullmatch(pattern, value):
        raise FoodProductLookupUnavailable
    items, truncated = _parse(_fetch(key, service, param, value), service, param, value)
    return {"source": "food_safety_korea", "items": items, "truncated": truncated}
