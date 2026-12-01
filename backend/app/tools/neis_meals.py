"""Fetch NEIS lunches for the graph C parent-confirmation draft."""

import json
import logging
import os
import re
from datetime import date, datetime
from typing import Any
from urllib.error import URLError
from urllib.parse import urlencode
from urllib.request import urlopen

from app.planning.school_meal import parse_neis_dishes

logger = logging.getLogger(__name__)

NEIS_ENDPOINT = "https://open.neis.go.kr/hub/mealServiceDietInfo"
PAGE_SIZE = 1_000
MAX_RANGE_DAYS = 366
MAX_RESPONSE_BYTES = 4 * 1024 * 1024
SOURCE_PATTERN = re.compile(r"neis:([A-Z][0-9]{2}):([0-9]{7})")


def _get_json(params: dict[str, str]) -> Any:
    url = f"{NEIS_ENDPOINT}?{urlencode(params)}"
    with urlopen(url, timeout=5) as response:
        body = response.read(MAX_RESPONSE_BYTES + 1)
    if len(body) > MAX_RESPONSE_BYTES:
        raise ValueError("NEIS response is too large")
    return json.loads(body)


def _parse_rows(
    payload: Any,
    *,
    source_id: str,
    office: str,
    school: str,
    start: date,
    end: date,
) -> list[dict[str, Any]]:
    if not isinstance(payload, dict):
        raise ValueError("Invalid NEIS response")

    result = payload.get("RESULT")
    if isinstance(result, dict) and result.get("CODE") == "INFO-200":
        return []

    sections = payload.get("mealServiceDietInfo")
    if not isinstance(sections, list):
        raise ValueError("NEIS meal data is unavailable")

    head = next(
        (
            section["head"]
            for section in sections
            if isinstance(section, dict) and "head" in section
        ),
        None,
    )
    rows = next(
        (section["row"] for section in sections if isinstance(section, dict) and "row" in section),
        None,
    )
    if not isinstance(head, list) or not isinstance(rows, list):
        raise ValueError("Invalid NEIS meal data")

    total = next(
        (
            entry["list_total_count"]
            for entry in head
            if isinstance(entry, dict) and "list_total_count" in entry
        ),
        None,
    )
    success = any(
        isinstance(entry, dict)
        and isinstance(entry.get("RESULT"), dict)
        and entry["RESULT"].get("CODE") == "INFO-000"
        for entry in head
    )
    if not success or type(total) is not int or total != len(rows) or total > PAGE_SIZE:
        raise ValueError("NEIS meal data is incomplete")

    output = []
    seen = set()
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("Invalid NEIS meal row")
        if (
            row.get("ATPT_OFCDC_SC_CODE") != office
            or row.get("SD_SCHUL_CODE") != school
            or str(row.get("MMEAL_SC_CODE")) != "2"
        ):
            raise ValueError("NEIS row does not match the requested school or meal")

        raw_day = row.get("MLSV_YMD")
        if not isinstance(raw_day, str) or not re.fullmatch(r"[0-9]{8}", raw_day):
            raise ValueError("Invalid NEIS meal date")
        day = datetime.strptime(raw_day, "%Y%m%d").date()
        if not start <= day <= end or day in seen:
            raise ValueError("Unexpected or duplicate NEIS meal date")
        seen.add(day)

        items = parse_neis_dishes(row.get("DDISH_NM"))
        if not items:
            raise ValueError("NEIS meal row has no readable menu")
        output.append(
            {
                "source_id": source_id,
                "date": day.isoformat(),
                "meal": "lunch",
                "items": items,
            }
        )

    return sorted(output, key=lambda row: row["date"])


def fetch_neis_meals(source_id: str, start: str, end: str) -> dict[str, Any]:
    """Fetch lunch rows without marking them as parent-confirmed."""
    source = SOURCE_PATTERN.fullmatch(source_id)
    if source is None:
        raise ValueError("source_id must be neis:{office_code}:{school_code}")
    first, last = date.fromisoformat(start), date.fromisoformat(end)
    if first.isoformat() != start or last.isoformat() != end:
        raise ValueError("NEIS dates must use YYYY-MM-DD")
    if first > last or (last - first).days >= MAX_RANGE_DAYS:
        raise ValueError("NEIS date range must contain between 1 and 366 days")

    api_key = os.environ.get("ONEEAT_NEIS_API_KEY", "").strip()
    if not api_key:
        logger.warning("NEIS meal lookup skipped because the API key is missing")
        return {"status": "unavailable", "rows": []}

    office, school = source.groups()
    params = {
        "KEY": api_key,
        "Type": "json",
        "pIndex": "1",
        "pSize": str(PAGE_SIZE),
        "ATPT_OFCDC_SC_CODE": office,
        "SD_SCHUL_CODE": school,
        "MMEAL_SC_CODE": "2",
        "MLSV_FROM_YMD": first.strftime("%Y%m%d"),
        "MLSV_TO_YMD": last.strftime("%Y%m%d"),
    }
    try:
        rows = _parse_rows(
            _get_json(params),
            source_id=source_id,
            office=office,
            school=school,
            start=first,
            end=last,
        )
    except (URLError, OSError, ValueError) as error:
        # HTTP errors can include the URL, which contains the API key.
        logger.warning("NEIS meal lookup failed exception_type=%s", type(error).__name__)
        return {"status": "unavailable", "rows": []}

    return {"status": "ok", "rows": rows}
