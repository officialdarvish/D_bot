"""Safe diagnostics for read-only panel operations; never log URL, payload or credentials."""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import PurePosixPath
import traceback
import httpx

_TRANSIENT = {"TimeoutError", "ReadTimeout", "ConnectTimeout", "PoolTimeout", "WriteTimeout",
              "ConnectError", "ReadError", "RemoteProtocolError"}
_TYPES = _TRANSIENT | {"RuntimeError", "HTTPStatusError", "PasarGuardConnectionError",
                       "ValueError", "TypeError", "KeyError", "OSError", "ConnectionError",
                       "PanelReadRejected", "RebeccaAPIError"}

@dataclass(frozen=True)
class ReadFailure:
    kind: str
    exception: str
    cause: str
    status: int | None
    location: str
    retry_after: int | None = None
    credential_hint: str | None = None

    @property
    def transient(self):
        return self.kind in {"timeout", "transport"}

    def fields(self):
        return (f"failure={self.kind} exception={self.exception} cause={self.cause} "
                f"http_status={self.status or 'unknown'} location={self.location}"
                + (f" retry_after_seconds={self.retry_after}" if self.retry_after is not None else "")
                + (f" credential_hint={self.credential_hint}" if self.credential_hint else ""))

class PanelReadRejected(RuntimeError):
    """Provider rejection with numeric evidence; response content is not logged."""

    def __init__(self, message, status, *, retry_after=None, api_key=False):
        super().__init__(message)
        self.status = status
        self.retry_after = _retry_seconds(retry_after)
        self.api_key = bool(api_key)


def _retry_seconds(value):
    # Retry-After can be an integer or HTTP date. Bound it to one hour.
    try:
        if isinstance(value, str) and not value.strip().isdigit():
            from email.utils import parsedate_to_datetime
            from datetime import datetime, timezone
            parsed = parsedate_to_datetime(value)
            if parsed.tzinfo is None:
                parsed = parsed.replace(tzinfo=timezone.utc)
            value = max(0, int((parsed - datetime.now(timezone.utc)).total_seconds()))
        if type(value) is int or (isinstance(value, str) and value.isdigit()):
            return min(3600, max(0, int(value)))
    except (ValueError, TypeError, OverflowError):
        pass
    return None


def describe_read_failure(exc, *, api_key=False):
    chain, seen = [], set()
    current = exc
    status = retry_after = None
    types = []
    while current is not None and id(current) not in seen and len(chain) < 8:
        seen.add(id(current))
        chain.append(current)
        name = type(current).__name__
        types.append(name if name in _TYPES else "OtherError")
        code = getattr(current, "error_code", None)
        if isinstance(code, str) and code in _TRANSIENT:
            types.append(code)
        if isinstance(current, httpx.HTTPStatusError):
            if status is None:
                status = current.response.status_code
            if retry_after is None:
                retry_after = _retry_seconds(current.response.headers.get("Retry-After"))
        elif isinstance(current, PanelReadRejected) or name == "RebeccaAPIError":
            if status is None and type(getattr(current, "status", None)) is int:
                status = current.status
            retry_after = retry_after if retry_after is not None else _retry_seconds(getattr(current, "retry_after", None))
            api_key |= getattr(current, "api_key", False) is True
        if isinstance(current, RuntimeError):
            # Known provider message formats only. Never copy text, paths or key.
            match = re.match(
                r"^(?:PasarGuard (?:API [A-Z]+ .*?|API Token Panel|login)|NX API [A-Z]+ .*?|Rebecca API [A-Z]+) failed \(([1-5]\d\d)\)[.:]?",
                str(current),
            )
            if match and status is None:
                status = int(match.group(1))
            if str(current) == "X-UI login failed" and status is None:
                # The boolean login wrapper does not retain safe upstream
                # status evidence; don't guess that a timeout was HTTP 401.
                pass
            if str(current).startswith("Unauthorized: /api/routers ") and status is None:
                status = 401
            match = re.match(r"^PasarGuard connection unavailable \(([A-Za-z]+)\)\.", str(current))
            if match and match.group(1) in _TRANSIENT:
                types.append(match.group(1))
        current = current.__cause__ or current.__context__
    kind = "timeout" if any("Timeout" in t for t in types) else (
        "transport" if any(t in _TRANSIENT for t in types) else
        "api" if status is not None else "unexpected")
    # Upstream PasarGuard uses the same HTTP 401 for a revoked, invalid,
    # expired or max_requests-exhausted key. State rejection, not a diagnosis
    # of quota exhaustion unless distinct evidence is actually available.
    hint = ("key_rejected_possible_exhaustion" if api_key and status == 401 else
            "rate_limited" if status == 429 else
            "permission_denied" if status == 403 else None)
    frames = traceback.extract_tb(chain[-1].__traceback__) if chain else []
    location = "unknown"
    for frame in reversed(frames):
        path = PurePosixPath(frame.filename)
        if "app" in path.parts:
            index = len(path.parts) - 1 - path.parts[::-1].index("app")
            relative = "/".join(path.parts[index:])
            if re.fullmatch(r"app/[A-Za-z0-9_/.-]+\.py", relative):
                location = f"{relative}:{frame.lineno}"
                break
    return ReadFailure(kind, types[0], types[-1], status, location, retry_after, hint)
