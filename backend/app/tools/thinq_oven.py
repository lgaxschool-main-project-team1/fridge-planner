"""LG ThinQ Connect oven calls: preheat command and current state.

Request and response shapes follow LG's published documents (checked 2026-12-17):
https://smartsolution.developer.lge.com/ko/apiManage/thinq_connect (headers, control, state)
https://smartsolution.developer.lge.com/ko/apiManage/device_profile (Oven)

By default the calls go over HTTP to the team mock inside this API process
(``app/api/thinq_mock.py``). Pointing ``ONEEAT_THINQ_BASE_URL`` at an LG host, with a device
ID, PAT file and API key, switches to an LG virtual oven without changing this code.
"""

import base64
import json
import os
import secrets
from pathlib import Path
from typing import Any, Literal
from urllib.error import HTTPError
from urllib.parse import quote, urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener
from uuid import uuid4

OvenSource = Literal["team_mock", "thinq_virtual"]

MOCK_PREFIX = "/mock/thinq"
DEFAULT_BASE_URL = f"http://127.0.0.1:8000{MOCK_PREFIX}"
# Only this process knows the value, so the public proxy cannot drive the mock.
# The API image runs one Uvicorn process, which makes both sides share it.
MOCK_TOKEN = secrets.token_urlsafe(32)
LOCATION = "OVEN"
# Below MySQL's 5-second read timeout, so a second tap waiting on the same key gets the result.
TIMEOUT_SECONDS = 3
MAX_RESPONSE_BYTES = 256 * 1024


class OvenError(Exception):
    """The oven did not accept the call. ``code`` is ThinQ's code, safe to log."""

    def __init__(self, code: str = "") -> None:
        super().__init__(code)
        self.code = code


class OvenTimeout(OvenError):
    """No answer in time; the command may or may not have reached the oven."""


class OvenRemoteControlOff(OvenError):
    """Remote control is switched off on the appliance."""


class OvenStateConflict(OvenError):
    """The appliance cannot preheat in its current state."""


_ERRORS: dict[str, type[OvenError]] = {
    "2209": OvenTimeout,  # DEVICE_RESPONSE_DELAY
    "2301": OvenRemoteControlOff,
    "1222": OvenStateConflict,  # NOT_CONNECTED_DEVICE
    "1223": OvenStateConflict,
    "2205": OvenStateConflict,
    "2302": OvenStateConflict,
    "2303": OvenStateConflict,
    "2304": OvenStateConflict,
    "2305": OvenStateConflict,
}


class _NoRedirect(HTTPRedirectHandler):
    """Never forward the bearer token to another address."""

    def redirect_request(self, *args: Any, **kwargs: Any) -> None:
        return None


_open = build_opener(ProxyHandler({}), _NoRedirect).open


def _base_url() -> str:
    return (os.environ.get("ONEEAT_THINQ_BASE_URL") or DEFAULT_BASE_URL).rstrip("/")


def oven_source() -> OvenSource:
    """Decided by where the server sends the call, never by what the other side answers."""
    url = urlsplit(_base_url())
    is_lg = url.scheme == "https" and (url.hostname or "").endswith(".lgthinq.com")
    return "thinq_virtual" if is_lg else "team_mock"


def _connection(household_id: str) -> tuple[str, str, str]:
    """Device ID, bearer token and API key. The PAT is only ever read for an LG host."""
    if oven_source() == "team_mock":
        return f"mock-oven-{household_id}", MOCK_TOKEN, "team-mock"
    try:
        token = Path(os.environ["ONEEAT_THINQ_PAT_FILE"]).read_text("utf-8").strip()
        return os.environ["ONEEAT_THINQ_DEVICE_ID"], token, os.environ["ONEEAT_THINQ_API_KEY"]
    except (KeyError, OSError) as error:
        raise OvenError("NOT_CONFIGURED") from error


def _call(household_id: str, action: str, body: dict[str, Any] | None = None) -> Any:
    device_id, token, api_key = _connection(household_id)
    headers = {
        "Authorization": f"Bearer {token}",
        "x-message-id": base64.urlsafe_b64encode(uuid4().bytes).rstrip(b"=").decode(),
        "x-country": "KR",
        "x-client-id": "oneeat-api",
        "x-api-key": api_key,
        "Content-Type": "application/json",
    }
    if body is not None:
        headers["x-conditional-control"] = "true"
    request = Request(
        f"{_base_url()}/devices/{quote(device_id, safe='')}/{action}",
        data=None if body is None else json.dumps(body).encode(),
        headers=headers,
    )
    try:
        with _open(request, timeout=TIMEOUT_SECONDS) as response:
            payload = json.loads(response.read(MAX_RESPONSE_BYTES))
        return payload["response"]
    except HTTPError as error:
        code = _error_code(error)
        raise _ERRORS.get(code, OvenError)(code) from None
    except TimeoutError:
        raise OvenTimeout("TIMEOUT") from None
    except OSError as error:
        if isinstance(getattr(error, "reason", None), TimeoutError):
            raise OvenTimeout("TIMEOUT") from None
        raise OvenError("CONNECTION_FAILED") from None
    except (ValueError, KeyError, TypeError):
        raise OvenError("INVALID_RESPONSE") from None


def _error_code(error: HTTPError) -> str:
    try:
        with error:
            return str(json.loads(error.read(MAX_RESPONSE_BYTES))["error"]["code"])[:20]
    except (OSError, ValueError, KeyError, TypeError):
        return f"HTTP_{error.code}"


def start_preheat(household_id: str) -> None:
    """Ask the oven to preheat. LG answers with an empty object: accepted, not finished.

    No temperature is sent: LG's example oven profile is read-only, and support varies by model.
    """
    _call(
        household_id,
        "control",
        {
            "location": {"locationName": LOCATION},
            "operation": {"ovenOperationMode": "PREHEATING"},
        },
    )


def read_oven_state(household_id: str) -> str:
    """LG ``runState.currentState``, such as ``PREHEATING`` or ``PREHEATING_IS_DONE``."""
    response = _call(household_id, "state")
    try:
        for part in response:
            if part["location"]["locationName"] == LOCATION:
                return str(part["runState"]["currentState"])
    except (KeyError, TypeError):
        pass
    raise OvenError("INVALID_RESPONSE")
