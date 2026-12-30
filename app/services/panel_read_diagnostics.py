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
                       "ValueError", "TypeError", "KeyError", "OSError", "ConnectionError"}

@dataclass(frozen=True)
class ReadFailure:
    kind: str
    exception: str
    cause: str
    status: int | None
    location: str

    @property
    def transient(self):
        return self.kind in {"timeout", "transport"}

    def fields(self):
        return (f"failure={self.kind} exception={self.exception} cause={self.cause} "
                f"http_status={self.status or 'unknown'} location={self.location}")

def describe_read_failure(exc):
    chain, seen = [], set()
    current = exc
    status = None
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
            status = current.response.status_code
        elif isinstance(current, RuntimeError):
            # Known provider message format only: extract numeric status and
            # never copy the response body, path or underlying error string.
            match = re.match(r"^PasarGuard API [A-Z]+ .*? failed \(([1-5]\d\d)\):", str(current))
            if match:
                status = int(match.group(1))
            if str(current) == "X-UI login failed":
                status = 401
            match = re.match(r"^PasarGuard connection unavailable \(([A-Za-z]+)\)\.", str(current))
            if match and match.group(1) in _TRANSIENT:
                types.append(match.group(1))
        current = current.__cause__ or current.__context__
    kind = "timeout" if any("Timeout" in t for t in types) else (
        "transport" if any(t in _TRANSIENT for t in types) else
        "api" if status is not None else "unexpected")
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
    return ReadFailure(kind, types[0], types[-1], status, location)
