"""Shared NEIS transport and school identifier format."""

import json
import re
from typing import Any
from urllib.parse import urlencode
from urllib.request import urlopen

SOURCE_PATTERN = re.compile(r"neis:([A-Z][0-9]{2}):([0-9]{7})")
MAX_RESPONSE_BYTES = 4 * 1024 * 1024


def fetch_neis_json(params: dict[str, str], *, endpoint: str) -> Any:
    with urlopen(f"{endpoint}?{urlencode(params)}", timeout=5) as response:
        body = response.read(MAX_RESPONSE_BYTES + 1)
    if len(body) > MAX_RESPONSE_BYTES:
        raise ValueError("NEIS response is too large")
    return json.loads(body)
