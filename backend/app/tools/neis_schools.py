"""Look up elementary schools in the NEIS directory."""

import logging
import os
from http.client import HTTPException

from app.tools.neis_client import SOURCE_PATTERN, fetch_neis_json

logger = logging.getLogger(__name__)
_ENDPOINT = "https://open.neis.go.kr/hub/schoolInfo"
PAGE_SIZE = 20


class SchoolDirectoryUnavailable(Exception):
    """NEIS failed to return a usable response."""


def _lookup(filters: dict[str, str], page: int) -> tuple[list[dict[str, str]], bool]:
    key = os.environ.get("ONEEAT_NEIS_API_KEY", "").strip()
    if not key:
        raise SchoolDirectoryUnavailable
    try:
        payload = fetch_neis_json(
            {
                "KEY": key,
                "Type": "json",
                "pIndex": str(page),
                "pSize": str(PAGE_SIZE),
                "SCHUL_KND_SC_NM": "초등학교",
                **filters,
            },
            endpoint=_ENDPOINT,
        )
        if payload.get("RESULT", {}).get("CODE") == "INFO-200":
            return [], False
        head, data = payload["schoolInfo"]
        metadata = head["head"]
        count = next(
            (item["list_total_count"] for item in metadata if "list_total_count" in item), None
        )
        success = any(item.get("RESULT", {}).get("CODE") == "INFO-000" for item in metadata)
        if not success or type(count) is not int or count < 0:
            raise ValueError("Invalid school directory status")
        rows = data["row"]
        expected_rows = min(PAGE_SIZE, max(0, count - (page - 1) * PAGE_SIZE))
        if not isinstance(rows, list) or len(rows) != expected_rows:
            raise ValueError("Incomplete school directory page")
        schools = {}
        for row in rows:
            if row.get("SCHUL_KND_SC_NM") != "초등학교":
                continue
            office = row.get("ATPT_OFCDC_SC_CODE")
            school_id = f"neis:{office}:{row.get('SD_SCHUL_CODE')}"
            name = (row.get("SCHUL_NM") or "").strip()
            if SOURCE_PATTERN.fullmatch(school_id) and 1 <= len(name) <= 100:
                schools[school_id] = {
                    "school_id": school_id,
                    "name": name,
                    "office_code": office,
                    "region": (row.get("LCTN_SC_NM") or "").strip(),
                }
        return list(schools.values()), page * PAGE_SIZE < count
    except (HTTPException, OSError, ValueError, KeyError, TypeError, AttributeError) as error:
        logger.warning("NEIS school lookup failed exception_type=%s", type(error).__name__)
        raise SchoolDirectoryUnavailable from None


def search_schools(
    query: str, office_code: str | None, page: int
) -> tuple[list[dict[str, str]], bool]:
    filters = {"SCHUL_NM": query}
    if office_code is not None:
        filters["ATPT_OFCDC_SC_CODE"] = office_code
    return _lookup(filters, page)


def get_school_name(school_id: str) -> str | None:
    source = SOURCE_PATTERN.fullmatch(school_id)
    if source is None:
        return None
    office, code = source.groups()
    schools, _ = _lookup({"ATPT_OFCDC_SC_CODE": office, "SD_SCHUL_CODE": code}, 1)
    return next((school["name"] for school in schools if school["school_id"] == school_id), None)
