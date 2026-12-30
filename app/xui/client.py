from __future__ import annotations

import asyncio
import hashlib
import json
import re
import secrets
import time
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Iterable
from urllib.parse import quote, urlsplit, urlunsplit

import httpx
from app.core.config import settings

GB = 1024 ** 3
# The modern JSON Client API remains compatible with 3.8.x and later.
# Target is the release contract reviewed/tested by D BOT, not the live server version.
SANAEI_MIN_API_VERSION = "3.8.0"
SANAEI_TARGET_VERSION = "3.13.5"


# The unchanged v3.13.0/v3.13.5 ClientNodeApplyResponse contract. Do not retain raw
# provider messages, request URLs, client identities, or arbitrary reason text.
_NODE_STATUSES = frozenset({"applied", "pending", "failed"})
_NODE_REASONS = frozenset({"deferred", "downstream_pending", "timeout", "busy", "push_failed", "local_save_failed"})
_DELETE_OUTCOMES = frozenset({"applied", "verified_absent", "pending"})
_DELETE_REASONS = frozenset({"desired_record_present", "child_delete_pending", "legacy_membership", "runtime_remnant", "verification_unavailable"})
_NODE_OPERATIONS = frozenset({"add", "update", "del", "attach", "detach", "externalLinks", "resetTraffic", "updateTraffic", "hwids", "groups", "bulkAdjust", "bulkEnable", "bulkDisable", "bulkDel", "bulkCreate", "bulkAttach", "bulkDetach", "bulkResetTraffic", "resetAllTraffics", "delDepleted", "delOrphans"})
_MUTATING_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})
_NODE_DIAGNOSTIC_LIMIT = 32


def _enum_for_log(value: Any, allowed: frozenset[str]) -> str:
    if value is None or value == "":
        return "not_reported"
    return value if isinstance(value, str) and value in allowed else "unrecognized"


def _node_id_for_log(value: Any) -> int | None:
    try:
        node_id = int(value)
        return node_id if 0 < node_id <= 2**63 - 1 else None
    except (ValueError, TypeError, OverflowError):
        return None


@dataclass(frozen=True, slots=True)
class _NodeDiagnostic:
    envelope: str
    field: str
    value: str = "not_reported"
    node_id: int | None = None
    reason: str = "not_reported"

    def line(self) -> str:
        # Only the constant envelope, field, safe enums and bounded numeric ID
        # are formatted. Unknown upstream values are never copied to a report.
        envelope = _enum_for_log(self.envelope, frozenset({"root", "obj", "data", "result"}))
        if self.field == "nodeResult":
            value = _enum_for_log(self.value, _NODE_STATUSES | {"invalid", "not_reported", "unrecognized"})
            reason = _enum_for_log(self.reason, _NODE_REASONS | {"not_reported", "unrecognized"})
            node_id = _node_id_for_log(self.node_id)
            return f"{envelope}.nodeResults nodeId={node_id if node_id is not None else 'not_reported'} status={value} reason={reason}"
        if self.field == "nodePending":
            return f"{envelope}.nodePending=true"
        if self.field == "nodeResults":
            return f"{envelope}.nodeResults=invalid_type"
        if self.field == "deleteOutcome":
            value = _enum_for_log(self.value, _DELETE_OUTCOMES | {"unrecognized"})
            reason = _enum_for_log(self.reason, _DELETE_REASONS | {"not_reported", "unrecognized"})
            return f"{envelope}.deleteOutcome={value} deletePendingReason={reason}"
        return f"{envelope}.diagnostic=unrecognized"


class SanaeiNodeApplyUnconfirmed(RuntimeError):
    """The master may have committed a write but node application is not confirmed.

    Never classify this as an ordinary transport failure or retry a mutation based
    on a read of the master's desired state alone.
    """

    user_message = (
        "⚠️ وضعیت اعمال تغییرات روی سرور هنوز تأیید نشده است. "
        "لطفاً عملیات یا پرداخت را دوباره انجام ندهید و با پشتیبانی در ارتباط باشید."
    )
    review_message = (
        "سنایی اعمال تغییر روی یک یا چند نود را تأیید نکرده است. "
        "ممکن است تغییر روی پنل اصلی ثبت شده باشد. قبل از هر تلاش مجدد، "
        "وضعیت واقعی کانفیگ روی همه نودها و پنل اصلی را بررسی کنید."
    )

    def __init__(self, *, operation: str = "client write", nodes: Iterable[int] = (),
                 method: str = "", api_success: bool | None = None,
                 diagnostics: Iterable[_NodeDiagnostic] = (), omitted: int = 0) -> None:
        self.operation = operation if operation in _NODE_OPERATIONS else "client write"
        self.nodes = tuple(sorted(set(nodes)))
        self.method = method if method in _MUTATING_METHODS else "not_reported"
        self.api_success = api_success if type(api_success) is bool else None
        self._diagnostics = tuple(diagnostics)[:_NODE_DIAGNOSTIC_LIMIT]
        self._omitted = max(0, omitted)
        # Keep the exception string unchanged in meaning. A node reason such as
        # timeout must never be treated as a retryable transport exception.
        super().__init__(f"3x-ui node application unconfirmed: {self.operation}; nodes={self.nodes}")

    def diagnostic_log(self) -> str:
        success = "not_reported" if self.api_success is None else str(self.api_success).lower()
        ids = [str(n) for n in self.nodes[:_NODE_DIAGNOSTIC_LIMIT] if _node_id_for_log(n) is not None]
        nodes = ",".join(ids) or "not_reported"
        if len(self.nodes) > _NODE_DIAGNOSTIC_LIMIT:
            nodes += ",..."
        header = f"Sanaei node diagnostic | operation={self.operation} | method={self.method} | api_success={success} | unconfirmed_nodes={nodes}"
        lines = [header, *(entry.line() for entry in self._diagnostics)]
        if self._omitted:
            lines.append(f"additional_diagnostics_omitted={self._omitted}")
        if not self._diagnostics:
            lines.append("node details not reported")
        return "\n".join(lines)

    def diagnostic_summary(self) -> str:
        """Short, allowlisted incident detail for the existing 250-char retry row."""
        lines = self.diagnostic_log().splitlines()
        # Prefer an actual unconfirmed node over the aggregate pending flag.
        detail = next((line for line in lines[1:] if ".nodeResults nodeId=" in line and "status=applied" not in line),
                      lines[1] if len(lines) > 1 else "node details not reported")
        return f"Sanaei {self.operation} | {detail}"


def _require_node_application(data: Any, method: str, path: str) -> None:
    """Check optional 3.13 node results as well as the older nodePending flag.

    Absent fields are expected for standalone and older servers. Protobuf is
    explicitly negotiated by node peers only; this client requests JSON.
    """
    method = method.upper()
    if method not in _MUTATING_METHODS or not isinstance(data, dict):
        return
    nodes: set[int] = set()
    unconfirmed = False
    diagnostics: list[_NodeDiagnostic] = []
    omitted = 0

    def remember(entry: _NodeDiagnostic) -> None:
        nonlocal omitted
        if len(diagnostics) < _NODE_DIAGNOSTIC_LIMIT:
            diagnostics.append(entry)
        else:
            omitted += 1

    # The official envelope is obj. Also tolerate direct/legacy response shapes.
    for envelope, obj in (("root", data), *((key, data.get(key)) for key in ("obj", "data", "result"))):
        if not isinstance(obj, dict):
            continue
        pending = obj.get("nodePending")
        if pending is True or pending == 1 or str(pending).strip().lower() == "true":
            unconfirmed = True
            remember(_NodeDiagnostic(envelope, "nodePending"))
        outcome = obj.get("deleteOutcome")
        if outcome not in (None, "", "applied", "verified_absent"):
            unconfirmed = True
            remember(_NodeDiagnostic(envelope, "deleteOutcome", _enum_for_log(outcome, _DELETE_OUTCOMES),
                                     reason=_enum_for_log(obj.get("deletePendingReason"), _DELETE_REASONS)))
        results = obj.get("nodeResults")
        if results is not None and not isinstance(results, list):
            unconfirmed = True
            remember(_NodeDiagnostic(envelope, "nodeResults"))
        for row in results if isinstance(results, list) else ():
            if not isinstance(row, dict):
                unconfirmed = True
                remember(_NodeDiagnostic(envelope, "nodeResult", "invalid"))
                continue
            node_id = _node_id_for_log(row.get("nodeId"))
            if row.get("status") != "applied":
                unconfirmed = True
                if node_id is not None:
                    nodes.add(node_id)
                remember(_NodeDiagnostic(envelope, "nodeResult", _enum_for_log(row.get("status"), _NODE_STATUSES),
                                         node_id, _enum_for_log(row.get("reason"), _NODE_REASONS)))
    if unconfirmed:
        # Only the constant operation family is reported, not path parameters.
        tail = path.split("/panel/api/clients/", 1)[-1].split("?", 1)[0].split("/")
        action = tail[-1] if tail[-1] in {"attach", "detach", "externalLinks"} else tail[0]
        raise SanaeiNodeApplyUnconfirmed(operation=action, nodes=nodes, method=method,
                                         api_success=data.get("success"), diagnostics=diagnostics, omitted=omitted)


@dataclass(slots=True)
class XuiClientPayload:
    """Minimal client creation payload used by the bot/service layer."""

    email: str
    total_gb: int | float = 0
    expire_days: int = 0
    limit_ip: int = 0
    # Sanaei / 3x-ui v3.8.0 registered-device limit (0 = unlimited).
    limit_hwid: int = 0
    enable: bool = True
    trial_sub_id: str | None = None

    @property
    def total_bytes(self) -> int:
        try:
            total = float(self.total_gb or 0)
        except Exception:
            total = 0
        return int(total * GB) if total > 0 else 0

    @property
    def expiry_ms(self) -> int:
        try:
            days = int(self.expire_days or 0)
        except Exception:
            days = 0
        if days <= 0:
            return 0
        return int((datetime.now(timezone.utc) + timedelta(days=days)).timestamp() * 1000)


class XUIClient:
    """Async client for Sanaei x-ui / 3x-ui panels.

    This wrapper centralizes all Sanaei / 3x-ui communication. Client create,
    update, delete, renew, revoke, traffic and IP actions use the current
    3x-ui Client API after a CSRF/cookie login. Removed inbound-client endpoints
    are never used for client mutations.
    """

    _shared_clients: dict[str, httpx.AsyncClient] = {}
    _shared_auth_until: dict[str, float] = {}
    _shared_auth_locks: dict[str, asyncio.Lock] = {}

    def __init__(self, base_url: str, username: str, password: str, *, timeout: float | httpx.Timeout | None = None) -> None:
        self.base_url = self._normalize_base_url(base_url)
        if not self.base_url:
            raise ValueError("X-UI base URL is empty")
        self.username = username
        self.password = password
        self.last_error: str = ""
        headers = {
            "Accept": "application/json, text/plain, */*",
            "X-Requested-With": "XMLHttpRequest",
            "User-Agent": f"D-Bot/3x-ui-client sanaei/{SANAEI_TARGET_VERSION}",
        }
        # 3x-ui v3.8.0 recommends Bearer tokens for automation. Keep backward
        # compatibility with username/password while supporting token:, bearer:
        # and api-token: prefixes in the existing encrypted secret field.
        lowered = (password or "").strip().lower()
        token = ""
        for prefix in ("token:", "bearer:", "api-token:", "apitoken:"):
            if lowered.startswith(prefix):
                token = (password or "")[len(prefix):].strip()
                break
        self.api_token = token
        if token:
            headers["Authorization"] = f"Bearer {token}"
        verify_tls: bool | str = bool(settings.XUI_VERIFY_TLS)
        if settings.XUI_CA_BUNDLE:
            verify_tls = settings.XUI_CA_BUNDLE
        request_timeout = timeout or httpx.Timeout(
            connect=max(float(settings.XUI_CONNECT_TIMEOUT_SECONDS or 8.0), 1.0),
            read=max(float(settings.XUI_READ_TIMEOUT_SECONDS or 35.0), 5.0),
            write=max(float(settings.XUI_WRITE_TIMEOUT_SECONDS or 25.0), 5.0),
            pool=max(float(settings.XUI_POOL_TIMEOUT_SECONDS or 8.0), 1.0),
        )
        self.read_retry_attempts = max(int(settings.XUI_READ_RETRY_ATTEMPTS or 3), 1)
        secret_fingerprint = hashlib.sha256((password or "").encode("utf-8")).hexdigest()[:20]
        self._pool_key = f"{self.base_url}|{self.username}|{secret_fingerprint}|{verify_tls}"
        pooled = self._shared_clients.get(self._pool_key)
        if pooled is None:
            pooled = httpx.AsyncClient(
                base_url=self.base_url + "/",
                timeout=request_timeout,
                follow_redirects=True,
                verify=verify_tls,
                headers=headers,
                limits=httpx.Limits(
                    max_connections=max(int(getattr(settings, "XUI_MAX_CONNECTIONS", 12) or 12), 4),
                    max_keepalive_connections=max(int(getattr(settings, "XUI_MAX_KEEPALIVE_CONNECTIONS", 4) or 4), 2),
                    keepalive_expiry=max(float(getattr(settings, "XUI_KEEPALIVE_EXPIRY_SECONDS", 30.0) or 30.0), 5.0),
                ),
            )
            self._shared_clients[self._pool_key] = pooled
        self.client = pooled
        self._auth_lock = self._shared_auth_locks.setdefault(self._pool_key, asyncio.Lock())

    def _normalize_base_url(self, value: str) -> str:
        raw = (value or "").strip().rstrip("/")
        if not raw:
            return ""
        # Admins sometimes paste the full login/API URL. Keep the 3x-ui web
        # base path but strip endpoint tails so requests become:
        #   <origin>/<web-base-path>/login
        #   <origin>/<web-base-path>/panel/api/inbounds/list
        try:
            parsed = urlsplit(raw)
            path = parsed.path or ""
            strip_markers = (
                "/panel/api/openapi.json",
                "/panel/api/inbounds/list",
                "/panel/api/inbounds",
                "/panel/api/clients",
                "/panel/api/server",
                "/panel/api",
                "/panel/inbound",
                "/panel",
                "/login",
            )
            changed = True
            while changed:
                changed = False
                for marker in strip_markers:
                    idx = path.find(marker)
                    if idx >= 0:
                        path = path[:idx]
                        changed = True
                        break
            path = path.rstrip("/")
            return urlunsplit((parsed.scheme, parsed.netloc, path, "", "")).rstrip("/")
        except Exception:
            return raw

    async def close(self) -> None:
        # Clients are process-scoped and pooled by server/auth fingerprint so
        # subsequent Telegram actions reuse TCP/TLS connections and login cookies.
        # Actual cleanup happens once during process shutdown.
        return None

    @classmethod
    async def close_shared_clients(cls) -> None:
        clients = list({id(c): c for c in cls._shared_clients.values()}.values())
        cls._shared_clients.clear()
        cls._shared_auth_until.clear()
        cls._shared_auth_locks.clear()
        if clients:
            await asyncio.gather(*(c.aclose() for c in clients), return_exceptions=True)

    def _path(self, path: str) -> str:
        """Return a relative URL so httpx keeps hidden 3x-ui base paths.

        With a base URL like https://host/secret/, requesting "/login" would
        jump to https://host/login and lose the secret path. 3x-ui commonly
        uses hidden web base paths, so every API path must be joined relative
        to self.client.base_url.
        """
        clean = (path or "").strip()
        if clean in {"", "/"}:
            return "."
        return clean.lstrip("/")

    def _extract_csrf_token(self, html: str) -> str:
        if not html:
            return ""
        for tag in re.findall(r"<meta[^>]+>", html, flags=re.IGNORECASE):
            if "csrf-token" not in tag.lower():
                continue
            match = re.search(r"content=[\"']([^\"']+)[\"']", tag, flags=re.IGNORECASE)
            if match:
                return match.group(1).strip()
        match = re.search(r"csrf[-_]token[\"']?\s*[:=]\s*[\"']([^\"']+)", html, flags=re.IGNORECASE)
        return match.group(1).strip() if match else ""

    def _origin(self) -> str:
        parsed = urlsplit(self.base_url)
        return urlunsplit((parsed.scheme, parsed.netloc, "", "", "")).rstrip("/")

    async def _prepare_3xui_session(self) -> str:
        """Prepare a cookie session using the official v3.8.0 CSRF endpoint.

        /csrf-token is much smaller than loading the full SPA shell. Older panels
        that do not expose it fall back to the historical login-page probe.
        """
        try:
            response = await self.client.get(self._path("/csrf-token"))
            if response.status_code < 400:
                try:
                    data = response.json()
                except Exception:
                    data = {}
                token = ""
                if isinstance(data, dict):
                    raw = data.get("obj") or data.get("csrfToken") or data.get("token")
                    if raw:
                        token = str(raw).strip()
                if token:
                    self.client.headers["X-CSRF-Token"] = token
                    return token
        except Exception:
            pass

        last_error = ""
        for entry in (".", "login"):
            try:
                response = await self.client.get(entry)
                token = self._extract_csrf_token(response.text or "")
                if token:
                    self.client.headers["X-CSRF-Token"] = token
                    return token
                if response.status_code < 400:
                    return ""
                last_error = f"GET {response.url} -> HTTP {response.status_code}"
            except Exception as exc:
                last_error = str(exc)
        self.last_error = last_error or "Could not prepare 3x-ui login session"
        return ""

    def _is_transient_transport_error(self, exc: BaseException) -> bool:
        return isinstance(
            exc,
            (
                httpx.TimeoutException,
                httpx.ConnectError,
                httpx.ReadError,
                httpx.WriteError,
                httpx.PoolTimeout,
                httpx.RemoteProtocolError,
            ),
        )

    async def _request(self, method: str, path: str, **kwargs: Any) -> Any:
        # GET/HEAD calls are safe to retry. Some Sanaei panels pause briefly
        # while expiring/enabling a client, which previously caused a hard
        # ReadTimeout after only 12 seconds. Mutating POST requests are NOT
        # retried here because the panel may have completed them before the
        # connection timed out; renewal code reconciles those operations first.
        require_json = bool(kwargs.pop("_require_json", False))
        retry_safe = bool(kwargs.pop("_retry_safe", False)) or str(method).upper() in {"GET", "HEAD", "OPTIONS"}
        attempts = self.read_retry_attempts if retry_safe else 1
        last_exc: BaseException | None = None
        for attempt in range(attempts):
            try:
                response = await self.client.request(method, self._path(path), **kwargs)
                if response.status_code >= 400:
                    body = (response.text or "").strip().replace("\n", " ")[:300]
                    self.last_error = f"{method} {response.url} -> HTTP {response.status_code}: {body}"
                    if response.status_code in {401, 403}:
                        self._shared_auth_until[self._pool_key] = 0.0
                    response.raise_for_status()
                ctype = response.headers.get("content-type", "")
                if "application/json" in ctype:
                    data = response.json()
                    if isinstance(data, dict) and not self._is_success(data):
                        self.last_error = self._error_message(data)
                    return data
                text = response.text.strip()
                if not text:
                    if require_json:
                        raise RuntimeError("Sanaei JSON response unavailable")
                    return {"success": response.is_success}
                try:
                    data = json.loads(text)
                    if isinstance(data, dict) and not self._is_success(data):
                        self.last_error = self._error_message(data)
                    return data
                except Exception:
                    if require_json:
                        raise RuntimeError("Sanaei JSON response unavailable") from None
                    return {"success": response.is_success, "raw": text}
            except Exception as exc:
                if not retry_safe or not self._is_transient_transport_error(exc) or attempt >= attempts - 1:
                    raise
                last_exc = exc
                self.last_error = f"Transient {type(exc).__name__} on {method} {path}; retry {attempt + 2}/{attempts}"
                await asyncio.sleep((0.35, 0.8, 1.4, 2.0)[min(attempt, 3)])
        if last_exc is not None:
            raise last_exc
        raise RuntimeError(f"X-UI request failed: {method} {path}")

    def _is_success(self, data: Any) -> bool:
        if isinstance(data, dict):
            if "success" in data:
                return bool(data.get("success"))
            if "status" in data and str(data.get("status")).lower() in {"ok", "success", "true"}:
                return True
        return True

    def _obj(self, data: Any) -> Any:
        if isinstance(data, dict):
            for key in ("obj", "data", "result", "results"):
                if key in data:
                    return data[key]
        return data

    def _error_message(self, data: Any) -> str:
        if isinstance(data, dict):
            return str(data.get("msg") or data.get("message") or data.get("error") or data)
        return str(data)

    async def login(self) -> bool:
        """Authenticate against 3x-ui v3.8.0 with pooled-session reuse.

        Bearer tokens are verified against the lightweight server/status endpoint
        and cached briefly. Cookie sessions reuse both the HTTP connection and the
        authenticated cookie, eliminating repeated login round-trips on every bot
        button press.
        """
        now = time.monotonic()
        if self._shared_auth_until.get(self._pool_key, 0.0) > now:
            return True
        async with self._auth_lock:
            now = time.monotonic()
            if self._shared_auth_until.get(self._pool_key, 0.0) > now:
                return True
            ttl = max(float(getattr(settings, "XUI_AUTH_CACHE_SECONDS", 180.0) or 180.0), 15.0)
            if self.api_token:
                try:
                    data = await self._request("GET", "/panel/api/server/status")
                    if self._is_success(data):
                        self._shared_auth_until[self._pool_key] = time.monotonic() + ttl
                        return True
                except Exception as exc:
                    self.last_error = str(exc)
                    return False
                return False

            csrf_token = await self._prepare_3xui_session()
            payload = {"username": self.username, "password": self.password}
            headers = {
                "X-Requested-With": "XMLHttpRequest",
                "Origin": self._origin(),
                "Referer": self.base_url + "/",
            }
            if csrf_token:
                headers["X-CSRF-Token"] = csrf_token

            last_error: Exception | None = None
            for kwargs in (
                {"json": payload, "headers": headers},
                {"data": payload, "headers": headers},
            ):
                try:
                    response = await self.client.post(self._path("/login"), **kwargs)
                    if response.status_code >= 400:
                        body = (response.text or "").strip().replace("\n", " ")[:300]
                        self.last_error = f"POST {response.url} -> HTTP {response.status_code}: {body}"
                        response.raise_for_status()
                    new_token = self._extract_csrf_token(response.text or "")
                    if new_token:
                        self.client.headers["X-CSRF-Token"] = new_token
                    try:
                        data = response.json()
                    except Exception:
                        data = {}
                    # Official v3.8.0 returns {success:true}; trust that response
                    # instead of adding another verification request.
                    if isinstance(data, dict) and self._is_success(data):
                        self._shared_auth_until[self._pool_key] = time.monotonic() + ttl
                        return True
                    # Compatibility fallback for older builds with non-JSON login.
                    probe = await self._request("GET", "/panel/api/server/status")
                    if self._is_success(probe):
                        self._shared_auth_until[self._pool_key] = time.monotonic() + ttl
                        return True
                except Exception as exc:
                    last_error = exc
            if last_error:
                self.last_error = str(last_error)
            return False

    async def get_inbounds(self, *, strict: bool = False) -> list[dict[str, Any]]:
        for method, path in (
            ("GET", "/panel/api/inbounds/list"),
            ("POST", "/panel/api/inbounds/list"),
        ):
            try:
                data = await self._client_api_request(method, path, _retry_safe=True)
                if not self._is_success(data) or (strict and (
                    not isinstance(data, dict) or data.get("success") is not True
                )):
                    continue
                obj = self._obj(data)
                if isinstance(obj, list):
                    if strict and any(not isinstance(x, dict) for x in obj):
                        raise RuntimeError("Invalid Sanaei inbound record")
                    return [x for x in obj if isinstance(x, dict)]
                if isinstance(obj, dict) and isinstance(obj.get("inbounds"), list):
                    if strict and any(not isinstance(x, dict) for x in obj["inbounds"]):
                        raise RuntimeError("Invalid Sanaei inbound record")
                    return [x for x in obj["inbounds"] if isinstance(x, dict)]
            except Exception:
                continue
        if strict:
            raise RuntimeError("Could not verify inbound client names on Sanaei panel")
        return []

    async def get_server_status(self) -> dict[str, Any]:
        data = await self._client_api_request("GET", "/panel/api/server/status")
        obj = self._obj(data)
        return obj if isinstance(obj, dict) else {}

    def _load_settings(self, inbound: dict[str, Any] | None) -> dict[str, Any]:
        if not inbound:
            return {}
        settings = inbound.get("settings") or {}
        if isinstance(settings, str):
            try:
                settings = json.loads(settings or "{}")
            except Exception:
                settings = {}
        return settings if isinstance(settings, dict) else {}

    def _client_template(self, payload: XuiClientPayload, inbound: dict[str, Any] | None = None) -> dict[str, Any]:
        settings = self._load_settings(inbound)
        existing_clients = settings.get("clients") if isinstance(settings, dict) else []
        sample = existing_clients[0] if isinstance(existing_clients, list) and existing_clients and isinstance(existing_clients[0], dict) else {}
        client_id = str(uuid.uuid4())
        sub_id = getattr(payload, 'trial_sub_id', None) or secrets.token_urlsafe(12).replace("-", "").replace("_", "")[:16]
        client = {
            "id": client_id,
            "flow": sample.get("flow", ""),
            "email": payload.email,
            "limitIp": int(payload.limit_ip or 0),
            "limitHwid": max(int(payload.limit_hwid or 0), 0),
            "totalGB": payload.total_bytes,
            "expiryTime": payload.expiry_ms,
            "enable": bool(payload.enable),
            "tgId": 0,
            "subId": sub_id,
            "reset": 0,
        }
        # Some older panels expect slightly different keys to already exist.
        for key in ("alterId", "security", "method", "password"):
            if key in sample and key not in client:
                client[key] = sample.get(key)
        return client

    def _inbound_map(self, inbounds: Iterable[dict[str, Any]]) -> dict[int, dict[str, Any]]:
        result: dict[int, dict[str, Any]] = {}
        for inbound in inbounds:
            try:
                iid = int(inbound.get("id"))
            except Exception:
                continue
            result[iid] = inbound
        return result

    async def add_client_to_inbounds(
        self,
        inbound_ids: list[int],
        payload: XuiClientPayload,
        *,
        keep_identifiers: Iterable[str | None] | None = None,
        strict_owned_cleanup: bool = False,
        deleted_identifiers: Iterable[str | None] | None = None,
    ) -> dict[str, Any]:
        """Create one client through the official 3x-ui Client API.

        No inbound JSON rewrite, legacy endpoint, tombstone sweep or global list
        scan is performed on the purchase path. 3x-ui itself validates the
        inbound IDs and fills protocol-specific credentials.
        """
        clean_ids: list[int] = []
        for inbound_id in inbound_ids or []:
            try:
                iid = int(inbound_id)
            except Exception:
                continue
            if iid > 0 and iid not in clean_ids:
                clean_ids.append(iid)
        if not clean_ids:
            raise RuntimeError("No valid inbound IDs supplied")

        new_client = self._client_template(payload, None)
        data = await self.create_client(new_client, clean_ids)
        return {"results": [data], "_client": new_client}

    async def get_client_traffic(self, email: str) -> dict[str, Any] | None:
        if not email:
            return None
        encoded = quote(str(email), safe="")
        # Use the current 3x-ui Client API only. Older inbound getClientTraffics
        # endpoints are removed on many panels and create repeated 404 requests.
        try:
            data = await self._client_api_request("GET", f"/panel/api/clients/traffic/{encoded}")
            if self._is_success(data):
                obj = self._obj(data)
                if isinstance(obj, dict):
                    return obj
        except Exception:
            return None
        return None

    async def get_client_hwids(self, email: str) -> list[dict[str, Any]]:
        """Return registered Sanaei HWID devices for one client.

        The v3.8.0 API intentionally exposes device metadata / short fingerprints
        only; the raw X-HWID and full stored hash are never requested or logged.
        """
        clean = str(email or "").strip()
        if not clean:
            return []
        data = await self._client_api_request(
            "POST", f"/panel/api/clients/hwids/{quote(clean, safe='')}"
        )
        obj = self._obj(data)
        if isinstance(obj, list):
            return [row for row in obj if isinstance(row, dict)]
        if isinstance(obj, dict):
            for key in ("hwids", "devices", "items", "data"):
                rows = obj.get(key)
                if isinstance(rows, list):
                    return [row for row in rows if isinstance(row, dict)]
        return []

    async def clear_client_hwids(self, email: str) -> Any:
        clean = str(email or "").strip()
        if not clean:
            raise RuntimeError("X-UI client email not found")
        return await self._client_api_request(
            "DELETE", f"/panel/api/clients/hwids/{quote(clean, safe='')}"
        )

    async def delete_client_hwid(self, email: str, hwid_id: int) -> Any:
        clean = str(email or "").strip()
        try:
            device_id = int(hwid_id)
        except Exception as exc:
            raise RuntimeError("Invalid HWID device id") from exc
        if not clean or device_id <= 0:
            raise RuntimeError("Invalid HWID device")
        return await self._client_api_request(
            "DELETE", f"/panel/api/clients/hwids/{quote(clean, safe='')}/{device_id}"
        )

    async def direct_node_ids(self) -> list[int]:
        """Read official NodeView records; never persist node addresses or secrets."""
        data = await self._client_api_request("GET", "/panel/api/nodes/list")
        if not isinstance(data, dict) or data.get("success") is not True:
            raise RuntimeError("Sanaei node list unavailable")
        rows = data.get("obj")
        if not isinstance(rows, list):
            raise RuntimeError("Invalid Sanaei node list")
        ids: set[int] = set()
        for row in rows:
            if not isinstance(row, dict):
                raise RuntimeError("Invalid Sanaei node record")
            # Transitive nodes cannot be queried by pendingDeletes on this panel.
            transitive = row.get("transitive", False)
            if type(transitive) is not bool:
                raise RuntimeError("Invalid Sanaei node scope")
            if transitive:
                continue
            node_id = row.get("id")
            if type(node_id) is not int or not 0 < node_id <= 2**63 - 1 or node_id in ids:
                raise RuntimeError("Invalid Sanaei node ID")
            ids.add(node_id)
        if rows and not ids:
            raise RuntimeError("No direct node found in nonempty Sanaei node list")
        return sorted(ids)

    async def read_pending_delete_summary(self, node_id: int) -> dict[str, int]:
        """v3.13.5 local queue diagnostics; the documented POST is read-only.

        Request only one row plus the aggregate in a single consistent snapshot.
        Do not retain, log or return the sensitive email/cursor, even if present.
        Missing/invalid responses, older unsupported routes, permissions failures
        and network failures are *unavailable*, never proof of a clear queue.
        """
        if type(node_id) is not int or not 0 < node_id <= 2**63 - 1:
            raise ValueError("Invalid Sanaei node ID")
        try:
            data = await self._client_api_request(
                "POST", f"/panel/api/nodes/pendingDeletes/{node_id}",
                json={"limit": 1, "includeSummary": True},
                headers={"Cache-Control": "no-store"}, _retry_safe=True, _require_json=True,
            )
            if not isinstance(data, dict) or data.get("success") is not True:
                raise ValueError()
            obj = data.get("obj")
            if (not isinstance(obj, dict) or type(obj.get("nodeId")) is not int
                    or obj["nodeId"] != node_id or not isinstance(obj.get("items"), list)
                    or len(obj["items"]) > 1 or type(obj.get("hasMore")) is not bool
                    or not isinstance(obj.get("nextCursor"), str)):
                raise ValueError()
            summary = obj.get("summary")
            if not isinstance(summary, dict) or not isinstance(summary.get("countsByReason"), dict):
                raise ValueError()
            def valid_count(value):
                if type(value) is not int or not 0 <= value <= 2**63 - 1:
                    raise ValueError()
                return value
            pending = valid_count(summary.get("totalPending"))
            quarantined = valid_count(summary.get("quarantined"))
            reasons = summary["countsByReason"]
            # The documented counts partition pending; quarantine excludes ordinary.
            counts = {key: valid_count(reasons.get(key)) for key in (
                "ordinary", "originalIdentityUnavailable", "receiverIdentityMismatch",
                "boundPeerRequired", "other",
            )}
            if (sum(counts.values()) != pending or pending - counts["ordinary"] != quarantined
                    or bool(obj["items"]) != bool(pending) or obj["hasMore"] != (pending > 1)):
                raise ValueError()
            return {"pending_count": pending, "quarantined_count": quarantined}
        except Exception:
            # Provider text may contain the cursor/client identity. Do not copy
            # exception chains or the transport's last response into diagnostics.
            self.last_error = "Sanaei pending deletion diagnostics unavailable"
            raise RuntimeError(self.last_error) from None

    async def set_client_hwid_limit(self, email: str, limit_hwid: int) -> Any:
        """Update only the HWID limit through v3.8.0 bulkAdjust.

        This avoids replacing the full client record when support/admin actions
        only need to change the allowed registered-device count.
        """
        clean = str(email or "").strip()
        if not clean:
            raise RuntimeError("X-UI client email not found")
        try:
            limit = max(int(limit_hwid or 0), 0)
        except Exception as exc:
            raise RuntimeError("Invalid HWID limit") from exc
        return await self.bulk_adjust_clients([clean], limit_hwid=limit)

    async def _client_api_request(self, method: str, path: str, **kwargs: Any) -> Any:
        """Call the v3.8.0 panel API with one safe cookie re-authentication.

        Sanaei v3.8.0 returns HTTP 401 for invalid/expired API authentication.
        Bearer tokens are intentionally never retried because a 401 means the
        token itself must be fixed. Cookie sessions, however, may simply have
        expired; re-authenticate once and replay the request. A 401/403 is
        rejected by auth middleware before the mutation is applied, so this
        retry cannot duplicate a successful write.
        """
        try:
            data = await self._request(method, path, **kwargs)
        except httpx.HTTPStatusError as exc:
            status = exc.response.status_code if exc.response is not None else 0
            if self.api_token or status not in {401, 403}:
                raise
            self._shared_auth_until[self._pool_key] = 0.0
            if not await self.login():
                raise
            data = await self._request(method, path, **kwargs)
        _require_node_application(data, method, path)
        if not self._is_success(data):
            raise RuntimeError(self._error_message(data) or f"3x-ui Client API {method} {path} failed")
        return data

    async def list_clients(self, *, page: int | None = None, page_size: int = 100, search: str | None = None) -> Any:
        if page is None:
            data = await self._client_api_request("GET", "/panel/api/clients/list")
        else:
            query = f"page={max(int(page), 1)}&pageSize={max(int(page_size), 1)}"
            if search:
                query += "&search=" + quote(str(search), safe="")
            data = await self._client_api_request("GET", f"/panel/api/clients/list/paged?{query}")
        return self._obj(data)

    async def get_client(self, email: str) -> dict[str, Any] | None:
        return await self._get_client_api(email)

    async def get_happ_encrypted_link(self, email: str) -> str:
        """Generate 3x-ui's own Happ crypt5 link, never using a third-party service.

        The Happ endpoint takes the *numeric database record id*, not the
        subscription ID, the inbound ID or the VLESS UUID. Read the raw
        /clients/get response before our client-normalizer replaces `id` with
        the protocol credential.
        """
        clean = str(email or '').strip()
        if not clean:
            raise RuntimeError('Happ link requires a client username')
        raw = await self._client_api_request('GET', f'/panel/api/clients/get/{quote(clean, safe="")}')
        obj = self._obj(raw)
        client = obj.get('client') if isinstance(obj, dict) and isinstance(obj.get('client'), dict) else obj
        candidates = [client.get('id'), client.get('clientId'), client.get('client_id')] if isinstance(client, dict) else []
        if isinstance(obj, dict) and obj is not client:
            candidates.extend((obj.get('id'), obj.get('clientId')))
        record_id = next((int(v) for v in candidates if str(v or '').isdigit() and int(v) > 0), None)
        if record_id is None:
            raise RuntimeError('3x-ui did not return a numeric client record ID for Happ')
        result = await self._client_api_request('POST', f'/panel/api/clients/happLink/{record_id}')
        data = self._obj(result)
        link = data.get('encryptedLink') if isinstance(data, dict) else None
        if not isinstance(link, str) or not link.startswith('happ://crypt5/') or len(link) <= len('happ://crypt5/'):
            raise RuntimeError('3x-ui Happ encrypted link is not enabled or response is invalid')
        return link

    async def list_client_groups(self) -> list[dict[str, Any]]:
        """Return Sanaei/3x-ui client groups in a stable list shape.

        3x-ui v3.8.x exposes client groups separately from inbound membership.
        The exact response envelope varies slightly between panel builds, so
        normalize the common list/data/items/groups wrappers here and keep only
        named groups for callers.
        """
        data = await self._client_api_request("GET", "/panel/api/clients/groups")
        obj = self._obj(data)
        candidates: Any = obj
        if isinstance(obj, dict):
            for key in ("groups", "items", "list", "rows", "data"):
                if isinstance(obj.get(key), list):
                    candidates = obj.get(key)
                    break
        result: list[dict[str, Any]] = []
        for row in candidates if isinstance(candidates, list) else []:
            if isinstance(row, str):
                name = row.strip()
                item = {"name": name}
            elif isinstance(row, dict):
                name = str(row.get("name") or row.get("group") or row.get("groupName") or "").strip()
                item = dict(row)
                item["name"] = name
            else:
                continue
            if not name or any(existing.get("name") == name for existing in result):
                continue
            result.append(item)
        return result

    async def bulk_add_clients_to_group(self, emails: Iterable[str], group: str) -> Any:
        clean = self._clean_emails(emails)
        group_name = str(group or "").strip()
        if not clean or not group_name:
            return {"success": True, "skipped": True}
        return await self._client_api_request(
            "POST", "/panel/api/clients/groups/bulkAdd",
            json={"emails": clean, "group": group_name},
        )

    async def bulk_remove_clients_from_group(self, emails: Iterable[str], group: str = "") -> Any:
        clean = self._clean_emails(emails)
        if not clean:
            return {"success": True, "skipped": True}
        payload: dict[str, Any] = {"emails": clean}
        group_name = str(group or "").strip()
        if group_name:
            payload["group"] = group_name
        return await self._client_api_request(
            "POST", "/panel/api/clients/groups/bulkRemove", json=payload
        )

    async def get_subscription_links(self, sub_id: str) -> Any:
        data = await self._client_api_request("GET", f"/panel/api/clients/subLinks/{quote(str(sub_id), safe='')}")
        return self._obj(data)

    async def get_client_links(self, email: str) -> Any:
        data = await self._client_api_request("GET", f"/panel/api/clients/links/{quote(str(email), safe='')}")
        return self._obj(data)

    def _clean_int_ids(self, values: Iterable[Any] | None) -> list[int]:
        result: list[int] = []
        for value in values or []:
            try:
                number = int(value)
            except Exception:
                continue
            if number > 0 and number not in result:
                result.append(number)
        return result

    def _clean_emails(self, values: Iterable[Any] | None) -> list[str]:
        result: list[str] = []
        for value in values or []:
            text = str(value or '').strip()
            if text and text not in result:
                result.append(text)
        return result

    async def create_client(self, client: dict[str, Any], inbound_ids: Iterable[int]) -> Any:
        ids = self._clean_int_ids(inbound_ids)
        if not ids:
            raise RuntimeError("At least one valid 3x-ui inbound ID is required")
        return await self._client_api_request(
            "POST", "/panel/api/clients/add", json={"client": client, "inboundIds": ids}
        )

    async def update_client(self, email: str, client: dict[str, Any], inbound_ids: Iterable[int] | None = None) -> Any:
        query = ""
        if inbound_ids is not None:
            ids = self._clean_int_ids(inbound_ids)
            if ids:
                query = "?inboundIds=" + ",".join(str(x) for x in ids)
        return await self._client_api_request(
            "POST", f"/panel/api/clients/update/{quote(str(email), safe='')}{query}", json=client
        )

    async def delete_client_by_email(self, email: str, *, keep_traffic: bool = False) -> Any:
        query = "?keepTraffic=1" if keep_traffic else ""
        data = await self._client_api_request(
            "POST", f"/panel/api/clients/del/{quote(str(email), safe='')}{query}", _require_json=True
        )
        # An HTML login/proxy page or empty success envelope cannot verify deletion.
        if not isinstance(data, dict) or data.get("success") is not True:
            raise RuntimeError("Sanaei delete response unverified")
        return data

    async def attach_client(self, email: str, inbound_ids: Iterable[int]) -> Any:
        ids = self._clean_int_ids(inbound_ids)
        return await self._client_api_request(
            "POST", f"/panel/api/clients/{quote(str(email), safe='')}/attach", json={"inboundIds": ids}
        )

    async def detach_client(self, email: str, inbound_ids: Iterable[int]) -> Any:
        ids = self._clean_int_ids(inbound_ids)
        return await self._client_api_request(
            "POST", f"/panel/api/clients/{quote(str(email), safe='')}/detach", json={"inboundIds": ids}
        )

    async def set_client_external_links(self, email: str, external_links: list[dict[str, Any]]) -> Any:
        return await self._client_api_request(
            "POST", f"/panel/api/clients/{quote(str(email), safe='')}/externalLinks", json={"externalLinks": external_links}
        )

    async def export_clients(self) -> Any:
        data = await self._client_api_request("GET", "/panel/api/clients/export")
        return self._obj(data)

    async def import_clients(self, exported_json: str) -> Any:
        return await self._client_api_request("POST", "/panel/api/clients/import", json={"data": exported_json})

    async def delete_orphan_clients(self) -> Any:
        return await self._client_api_request("POST", "/panel/api/clients/delOrphans")

    async def reset_all_client_traffic(self) -> Any:
        return await self._client_api_request("POST", "/panel/api/clients/resetAllTraffics")

    async def delete_depleted_clients(self) -> Any:
        return await self._client_api_request("POST", "/panel/api/clients/delDepleted")

    async def bulk_adjust_clients(
        self,
        emails: Iterable[str],
        *,
        add_days: int = 0,
        add_bytes: int = 0,
        flow: str = "",
        limit_hwid: int | None = None,
        ad_tag: str | None = None,
    ) -> Any:
        payload: dict[str, Any] = {
            "emails": self._clean_emails(emails),
            "addDays": int(add_days or 0),
            "addBytes": int(add_bytes or 0),
            "flow": str(flow or ""),
        }
        # Added to the official bulk-adjust contract in Sanaei 3x-ui v3.8.0.
        if limit_hwid is not None:
            payload["limitHwid"] = max(int(limit_hwid), 0)
        if ad_tag is not None:
            payload["adTag"] = str(ad_tag)
        return await self._client_api_request("POST", "/panel/api/clients/bulkAdjust", json=payload)

    async def bulk_set_enabled(self, emails: Iterable[str], enabled: bool) -> Any:
        path = "/panel/api/clients/bulkEnable" if enabled else "/panel/api/clients/bulkDisable"
        return await self._client_api_request("POST", path, json={"emails": self._clean_emails(emails)})

    async def bulk_delete_clients(self, emails: Iterable[str], *, keep_traffic: bool = False) -> Any:
        return await self._client_api_request("POST", "/panel/api/clients/bulkDel", json={
            "emails": self._clean_emails(emails), "keepTraffic": bool(keep_traffic),
        })

    async def bulk_create_clients(self, payloads: list[dict[str, Any]]) -> Any:
        return await self._client_api_request("POST", "/panel/api/clients/bulkCreate", json=payloads)

    async def bulk_attach_clients(self, emails: Iterable[str], inbound_ids: Iterable[int]) -> Any:
        return await self._client_api_request("POST", "/panel/api/clients/bulkAttach", json={
            "emails": self._clean_emails(emails),
            "inboundIds": self._clean_int_ids(inbound_ids),
        })

    async def bulk_detach_clients(self, emails: Iterable[str], inbound_ids: Iterable[int]) -> Any:
        return await self._client_api_request("POST", "/panel/api/clients/bulkDetach", json={
            "emails": self._clean_emails(emails),
            "inboundIds": self._clean_int_ids(inbound_ids),
        })

    async def bulk_reset_client_traffic(self, emails: Iterable[str]) -> Any:
        return await self._client_api_request("POST", "/panel/api/clients/bulkResetTraffic", json={
            "emails": self._clean_emails(emails),
        })

    async def reset_client_traffic(self, email: str) -> Any:
        return await self._client_api_request("POST", f"/panel/api/clients/resetTraffic/{quote(str(email), safe='')}")

    async def update_client_traffic(self, email: str, *, upload: int = 0, download: int = 0) -> Any:
        return await self._client_api_request(
            "POST", f"/panel/api/clients/updateTraffic/{quote(str(email), safe='')}",
            json={"upload": int(upload or 0), "download": int(download or 0)},
        )

    async def get_client_ips(self, email: str) -> Any:
        data = await self._client_api_request("POST", f"/panel/api/clients/ips/{quote(str(email), safe='')}")
        return self._obj(data)

    async def clear_client_ips(self, email: str) -> Any:
        return await self._client_api_request("POST", f"/panel/api/clients/clearIps/{quote(str(email), safe='')}")

    async def get_online_clients_by_guid(self) -> Any:
        data = await self._client_api_request("POST", "/panel/api/clients/onlinesByGuid")
        return self._obj(data)

    async def get_client_ips_by_guid(self) -> Any:
        data = await self._client_api_request("POST", "/panel/api/clients/clientIpsByGuid")
        return self._obj(data)

    async def get_active_inbounds_by_guid(self) -> Any:
        data = await self._client_api_request("POST", "/panel/api/clients/activeInbounds")
        return self._obj(data)

    async def get_clients_last_online(self) -> Any:
        data = await self._client_api_request("POST", "/panel/api/clients/lastOnline")
        return self._obj(data)

    def _looks_like_client_credential(self, value: Any) -> bool:
        """Return True only for a real 3x-ui client credential/id string.

        Newer 3x-ui Client API responses can contain a numeric database row id
        or inbound id in the field named ``id``. That value must never be stored
        as client UUID and must never be sent back as the client credential. The
        actual connection credential is usually ``uuid`` or a string ``id`` from
        the inbound client settings.
        """
        if value is None:
            return False
        text = str(value).strip()
        if not text:
            return False
        if text.isdigit():
            return False
        # UUID, trojan/shadowsocks password/auth tokens, and mixed tokens are all
        # strings. Pure numbers are database ids and are rejected above.
        return True

    def _safe_client_credential(self, *values: Any) -> str | None:
        for value in values:
            if self._looks_like_client_credential(value):
                return str(value).strip()
        return None

    def _normalize_string_list(self, value: Any) -> list[str]:
        """Normalize 3x-ui list fields that older APIs may return as strings.

        3x-ui v3.4.x validates fields such as ``allowedIPs`` as ``[]string``.
        Some panel responses return the same field as ``""`` or a JSON string
        like ``"[]"``. Sending that raw value back to ``/clients/update`` makes
        Go fail with: ``cannot unmarshal string into Go struct field``.
        """
        if value is None:
            return []
        if isinstance(value, str):
            text = value.strip()
            if not text:
                return []
            try:
                parsed = json.loads(text)
                if parsed is not value:
                    return self._normalize_string_list(parsed)
            except Exception:
                pass
            return [item.strip() for item in re.split(r"[,\n\r\t ]+", text) if item.strip()]
        if isinstance(value, (list, tuple, set)):
            result: list[str] = []
            for item in value:
                if item is None:
                    continue
                if isinstance(item, str):
                    text = item.strip()
                    if text:
                        result.append(text)
                elif isinstance(item, dict):
                    text = item.get("ip") or item.get("address") or item.get("value")
                    if text:
                        result.append(str(text).strip())
                else:
                    result.append(str(item).strip())
            return [item for item in result if item]
        if isinstance(value, dict):
            for key in ("ips", "items", "list", "data", "allowedIPs"):
                if key in value:
                    return self._normalize_string_list(value[key])
        return []

    def _normalize_client_record(self, client: dict[str, Any] | None) -> dict[str, Any]:
        """Convert 3x-ui ClientRecord/API shapes to the client update shape.

        /panel/api/clients/get may return record fields like id=407 plus
        uuid=<real client uuid>. /panel/api/clients/update expects the real
        client credential in ``id``. This normalizer prevents storing/sending the
        numeric DB/inbound id as ``xui_uuid`` and makes renew/revoke update the
        actual panel client. It also converts list fields returned as strings
        into the Go API shape expected by 3x-ui v3.4.x.
        """
        if not isinstance(client, dict):
            return {}
        out = dict(client)

        credential = self._safe_client_credential(
            out.get("uuid"),
            out.get("clientUuid"),
            out.get("client_uuid"),
            out.get("id"),
            out.get("password"),
            out.get("auth"),
        )
        if credential:
            out["id"] = credential
        else:
            # Keep numeric record ids out of the update payload and DB xui_uuid.
            out.pop("id", None)

        if not out.get("subId") and out.get("sub_id"):
            out["subId"] = out.get("sub_id")
        if not out.get("subId") and out.get("subscriptionId"):
            out["subId"] = out.get("subscriptionId")
        if not out.get("subId") and out.get("subscription_id"):
            out["subId"] = out.get("subscription_id")
        if out.get("subId") is not None:
            out["subId"] = str(out.get("subId"))

        if not out.get("created_at") and out.get("createdAt"):
            out["created_at"] = out.get("createdAt")
        if not out.get("updated_at") and out.get("updatedAt"):
            out["updated_at"] = out.get("updatedAt")

        # 3x-ui v3.4.x Client API expects these fields as JSON arrays. Older
        # responses can return allowedIPs as an empty string or JSON-encoded
        # string. Never send raw strings back to updateClient.
        if "allowed_ips" in out and "allowedIPs" not in out:
            out["allowedIPs"] = out.get("allowed_ips")
        if "allowedIPs" in out:
            out["allowedIPs"] = self._normalize_string_list(out.get("allowedIPs"))

        for int_key in ("limitIp", "limitHwid", "totalGB", "expiryTime", "tgId", "reset", "resetDay", "resetWeekday", "resetMax", "resetCount", "persistentKeepalive", "keepAlive"):
            if int_key in out and out.get(int_key) is not None:
                try:
                    out[int_key] = int(out.get(int_key) or 0)
                except Exception:
                    out[int_key] = 0

        out.pop("uuid", None)
        out.pop("clientUuid", None)
        out.pop("client_uuid", None)
        out.pop("sub_id", None)
        out.pop("subscriptionId", None)
        out.pop("subscription_id", None)
        out.pop("createdAt", None)
        out.pop("updatedAt", None)
        out.pop("allowed_ips", None)
        return out

    async def _get_client_api(self, email: str) -> dict[str, Any] | None:
        if not email:
            return None
        encoded = quote(str(email), safe="")
        try:
            data = await self._client_api_request("GET", f"/panel/api/clients/get/{encoded}")
        except httpx.HTTPStatusError as exc:
            if exc.response is not None and exc.response.status_code in {404, 400}:
                return None
            raise
        except Exception:
            return None
        if not self._is_success(data):
            return None
        obj = self._obj(data)
        client: dict[str, Any] | None = None
        inbound_ids: list[int] = []
        if isinstance(obj, dict):
            if isinstance(obj.get("client"), dict):
                client = obj.get("client")
            elif obj.get("email"):
                client = obj
            raw_ids = obj.get("inboundIds") or obj.get("inbound_ids") or []
            if isinstance(raw_ids, list):
                for item in raw_ids:
                    try:
                        iid = int(item)
                    except Exception:
                        continue
                    if iid > 0 and iid not in inbound_ids:
                        inbound_ids.append(iid)
        if not client:
            return None
        from app.services.usage_counters import first_counter
        used_traffic = first_counter((obj, "usedTraffic"), (obj, "used_traffic"),
                                     (client, "usedTraffic"), (client, "used_traffic"))
        total = first_counter((client, "totalGB"), (client, "total"), (obj, "totalGB"))
        external_links = []
        raw_links = obj.get("externalLinks") or obj.get("external_links") or []
        if isinstance(raw_links, list):
            external_links = raw_links
        normalized = self._normalize_client_record(client)
        traffic = {}
        if used_traffic is not None:
            traffic.update(up=0, down=used_traffic)
        if total is not None:
            traffic["total"] = total
        return {
            "client": normalized, "traffic": traffic, "used_traffic": used_traffic,
            "usage_known": used_traffic is not None, "total_known": total is not None,
            "external_links": external_links, "inbound": None, "inbound_ids": inbound_ids,
        }

    async def _list_clients_api(self) -> list[dict[str, Any]]:
        """Return the official client list for legacy-record repair only.

        Normal create/renew/delete paths never call this method. The unpaged
        official endpoint is preferred; a bounded page is only a compatibility
        fallback for panel builds where /list is unavailable.
        """
        rows: list[dict[str, Any]] = []
        for path in (
            "/panel/api/clients/list",
            "/panel/api/clients/list/paged?page=1&pageSize=500",
        ):
            try:
                data = await self._client_api_request("GET", path)
            except Exception:
                continue
            obj = self._obj(data)
            candidates: Any = obj
            if isinstance(obj, dict):
                for key in ("items", "list", "rows", "clients", "data"):
                    if isinstance(obj.get(key), list):
                        candidates = obj.get(key)
                        break
            if isinstance(candidates, list):
                for item in candidates:
                    if not isinstance(item, dict):
                        continue
                    record = item.get("client") if isinstance(item.get("client"), dict) else item
                    rows.append(self._normalize_client_record(record))
                if rows:
                    return rows
        return rows
    async def email_exists_casefold(self, email: str) -> bool:
        """Check names, including legacy inbound records, without folding secrets.

        Unlike repair lookups, inability to enumerate is an error, never proof
        that a name is available. Page until exhausted, including panels that
        clamp pageSize. Never silently accept a repeated or truncated page.
        """
        needle = email.strip().casefold()

        def unpack(data):
            if not isinstance(data, dict) or data.get("success") is not True:
                raise RuntimeError("Sanaei client enumeration unavailable")
            obj = data.get("obj")
            if isinstance(obj, list):
                return obj, None
            if isinstance(obj, dict):
                totals = [obj[k] for k in ("total", "totalCount", "totalRecords") if k in obj]
                if (any(type(value) is not int or value < 0 for value in totals)
                        or len(set(totals)) > 1):
                    raise RuntimeError("Invalid Sanaei client count")
                total = totals[0] if totals else None
                for key in ("items", "list", "rows", "clients", "data"):
                    if isinstance(obj.get(key), list):
                        return obj[key], total
            raise RuntimeError("Unrecognized Sanaei client list response")

        def names(rows):
            if not isinstance(rows, list):
                raise RuntimeError("Invalid Sanaei client list")
            values: list[str] = []
            for row in rows:
                if not isinstance(row, dict):
                    raise RuntimeError("Invalid Sanaei client record")
                client = row.get("client") if isinstance(row.get("client"), dict) else row
                value = client.get("email")
                if not isinstance(value, str) or not value.strip():
                    raise RuntimeError("Invalid Sanaei client identity")
                values.append(value.strip().casefold())
            return values

        complete = False
        # Fallback only to a successful authoritative paginated read. Rejected,
        # malformed, or contradictory responses alone cannot establish absence.
        try:
            rows, total = unpack(await self._client_api_request("GET", "/panel/api/clients/list"))
        except Exception:
            pass
        else:
            values = names(rows)
            if total is not None and total < len(rows):
                raise RuntimeError("Invalid Sanaei client count")
            if len(set(values)) != len(values):
                raise RuntimeError("Ambiguous Sanaei client names")
            if needle in values:
                return True
            complete = total is None or total == len(rows)
        if not complete:
            seen_pages = set()
            seen_names: set[str] = set()
            expected_total = None
            count = 0
            for page in range(1, 10001):
                rows, total = unpack(await self._client_api_request(
                    "GET", f"/panel/api/clients/list/paged?page={page}&pageSize=500"))
                if total is not None:
                    if expected_total is not None and expected_total != total:
                        raise RuntimeError("Sanaei client count changed during verification")
                    expected_total = total
                values = names(rows)
                fingerprint = json.dumps(rows, sort_keys=True)
                if rows and fingerprint in seen_pages:
                    raise RuntimeError("Sanaei client pagination did not advance")
                seen_pages.add(fingerprint)
                if len(set(values)) != len(values) or seen_names.intersection(values):
                    raise RuntimeError("Sanaei client pagination overlaps")
                seen_names.update(values)
                count += len(rows)
                if expected_total is not None and count > expected_total:
                    raise RuntimeError("Invalid Sanaei client count")
                if needle in values:
                    return True
                if expected_total is not None and count == expected_total:
                    break
                if not rows:
                    if expected_total is not None and count < expected_total:
                        raise RuntimeError("Sanaei client list is incomplete")
                    break
            else:
                raise RuntimeError("Sanaei client pagination limit exceeded")
        for inbound in await self.get_inbounds(strict=True):
            settings = inbound.get("settings")
            if isinstance(settings, str):
                settings = json.loads(settings)
            if not isinstance(settings, dict):
                raise RuntimeError("Invalid Sanaei inbound settings")
            if "clients" in settings and needle in names(settings["clients"]):
                return True
            if inbound.get("clientStats") is not None and needle in names(inbound["clientStats"]):
                return True
        return False

    def _client_identifier_values(self, client: dict[str, Any] | None) -> set[str]:
        values: set[str] = set()
        if not isinstance(client, dict):
            return values
        for key in (
            "email",
            "id",
            "uuid",
            "clientUuid",
            "client_uuid",
            "password",
            "auth",
            "subId",
            "sub_id",
            "subscriptionId",
            "subscription_id",
        ):
            value = str(client.get(key) or "").strip()
            if value:
                values.add(value)
        return values

    def _identifier_tokens(self, identifiers: Iterable[str | None]) -> set[str]:
        values: set[str] = set()
        for item in identifiers:
            value = str(item or "").strip()
            if not value:
                continue
            values.add(value)
            if value.startswith("http://") or value.startswith("https://"):
                token = value.rstrip("/").split("/")[-1].strip()
                if token:
                    values.add(token)
        return values

    async def find_client(self, keyword: str, *, exhaustive: bool = False) -> dict[str, Any] | None:
        """Find a client through official Client API endpoints only.

        The normal path performs one direct GET by panel email. Expensive list
        lookup is opt-in for repairing older records that only have UUID/subId.
        """
        if not keyword:
            return None
        needle = str(keyword).strip()
        if not needle or needle.startswith('deleted_'):
            return None

        direct = await self._get_client_api(needle)
        if direct and direct.get("client"):
            return direct
        if not exhaustive:
            return None

        for client in await self._list_clients_api():
            if (needle not in self._client_identifier_values(client)
                    and needle.casefold() != str(client.get("email") or "").strip().casefold()):
                continue
            email = str(client.get("email") or "").strip()
            if email:
                canonical = await self._get_client_api(email)
                if canonical and canonical.get("client"):
                    return canonical
            return {"client": client, "traffic": {}, "usage_known": False, "total_known": False, "inbound": None, "inbound_ids": []}
        return None

    async def find_client_by_identifiers(self, identifiers: Iterable[str | None]) -> dict[str, Any] | None:
        tokens = self._identifier_tokens(identifiers)
        if not tokens:
            return None
        for token in tokens:
            direct = await self.find_client(token)
            if direct and direct.get("client"):
                return direct
        rows = await self._list_clients_api()
        for client in rows:
            if not self._client_identifier_values(client).intersection(tokens):
                continue
            email = str(client.get("email") or "").strip()
            if email:
                canonical = await self._get_client_api(email)
                if canonical and canonical.get("client"):
                    return canonical
            return {"client": client, "traffic": {}, "usage_known": False, "total_known": False, "inbound": None, "inbound_ids": []}
        return None

    def _parse_online_obj(self, obj: Any) -> list[str]:
        if obj is None:
            return []
        if isinstance(obj, str):
            try:
                obj = json.loads(obj)
            except Exception:
                return [obj] if obj else []
        if isinstance(obj, list):
            result: list[str] = []
            for item in obj:
                if isinstance(item, str) and item:
                    result.append(item)
                elif isinstance(item, dict):
                    val = item.get("email") or item.get("client") or item.get("name")
                    if val:
                        result.append(str(val))
            return sorted(set(result))
        if isinstance(obj, dict):
            for key in ("emails", "clients", "onlines", "list"):
                if key in obj:
                    return self._parse_online_obj(obj[key])
        return []

    async def get_online_clients(self) -> list[str]:
        try:
            data = await self._client_api_request("POST", "/panel/api/clients/onlines")
            return self._parse_online_obj(self._obj(data))
        except Exception:
            return []


    async def _update_client(self, client: dict[str, Any], inbound: dict[str, Any] | None = None, inbound_ids: list[int] | None = None) -> dict[str, Any]:
        client = self._normalize_client_record(client)
        email = str(client.get("email") or "").strip()
        if not email:
            raise RuntimeError("X-UI client email not found")
        return await self.update_client(email, client, inbound_ids)

    async def set_client_enabled(self, email: str, enabled: bool) -> dict[str, Any]:
        """Toggle a client through v3.8.0's dedicated bulk endpoint.

        The panel's dedicated enable/disable path preserves traffic-reset
        schedule fields and applies multi-inbound / multi-node changes with the
        concurrent fan-out added in v3.8.0. It also avoids the old
        read-modify-write round trip, which noticeably speeds admin actions.
        """
        clean_email = str(email or '').strip()
        if not clean_email:
            raise RuntimeError("X-UI client email not found")
        data = await self.bulk_set_enabled([clean_email], bool(enabled))
        return data if isinstance(data, dict) else {"result": data}

    def _new_sub_id(self) -> str:
        return secrets.token_urlsafe(18).replace("-", "").replace("_", "")[:24]

    async def rotate_client_uuid(self, email: str) -> dict[str, Any]:
        found = await self.find_client(email)
        if not found or not found.get("client"):
            raise RuntimeError("X-UI client not found")
        client = dict(found["client"])
        inbound_ids = self._clean_int_ids(found.get("inbound_ids") or [])
        # Membership is owned by the panel. Supplying inboundIds (even the same
        # IDs) can trigger detach/attach in Sanaei. Rotation edits credentials
        # on the existing client only, without any membership parameters.
        for key in ("inboundIds", "inbound_ids", "inbounds", "inboundId", "inbound_id"):
            client.pop(key, None)
        old_sub = str(client.get("subId") or client.get("sub_id") or "").strip()
        old_id = str(client.get("uuid") or client.get("id") or client.get("password") or client.get("auth") or "").strip()

        # Revoke means the old subscription link must stop working. Therefore
        # rotate BOTH the connection credential and the Subscription ID.
        client["subId"] = self._new_sub_id()
        for key in ("sub_id", "subscriptionId", "subscription_id"):
            if key in client: client[key] = client["subId"]
        new_uuid = str(uuid.uuid4())
        for key in ("uuid", "clientUuid", "client_uuid"):
            if key in client: client[key] = new_uuid
        if client.get("id") or not (client.get("password") or client.get("auth")):
            client["id"] = new_uuid
        if client.get("password"):
            client["password"] = secrets.token_hex(8)
        if client.get("auth"):
            client["auth"] = secrets.token_hex(8)
        data = await self._update_client(client)

        # Read back and verify. Some panel variants return success but ignore
        # subId/credential if inboundIds or payload shape is wrong. Never send the
        # old subscription link again as a successful revoke.
        after = await self.find_client(email)
        real = dict((after or {}).get("client") or {})
        if not real:
            raise RuntimeError("X-UI revoke failed: rotated client could not be read back")
        new_sub = str(real.get("subId") or real.get("sub_id") or "").strip()
        new_id = str(real.get("uuid") or real.get("id") or real.get("password") or real.get("auth") or "").strip()
        if not new_sub or new_sub == old_sub:
            raise RuntimeError("X-UI revoke failed: Subscription ID did not change")
        if not new_id or new_id == old_id:
            raise RuntimeError("X-UI revoke failed: client credential did not change")
        if set(self._clean_int_ids((after or {}).get("inbound_ids") or [])) != set(inbound_ids):
            raise RuntimeError("X-UI revoke failed: inbound membership changed")
        return {"result": data, "client": real}

    async def add_client_volume(self, email: str, add_gb: int | float) -> dict[str, Any]:
        found = await self.find_client(email)
        if not found or not found.get("client"):
            raise RuntimeError("X-UI client not found")
        client = dict(found["client"])
        inbound_ids = found.get("inbound_ids") or None
        traffic = found.get("traffic") or {}
        add_bytes = XuiClientPayload(email=email, total_gb=add_gb, expire_days=0).total_bytes
        if add_bytes <= 0:
            raise RuntimeError("Volume must be greater than zero")
        from app.services.usage_counters import xui_counters, counter
        _, current_total = xui_counters(found)
        if current_total is None or counter(current_total + add_bytes) is None:
            raise RuntimeError("X-UI did not report a valid current quota; volume addition stopped")
        new_total = current_total + add_bytes
        client["totalGB"] = new_total
        client["enable"] = True
        data = await self._update_client(client, inbound_ids=inbound_ids)
        after = await self.find_client(email)
        real = (after or {}).get("client") or {}
        real_tr = (after or {}).get("traffic") or {}
        try:
            real_total = int(real.get("totalGB") or real.get("total") or real_tr.get("total") or 0)
        except Exception:
            real_total = 0
        _, verified_total = xui_counters(after)
        if verified_total is None or verified_total != new_total:
            raise RuntimeError("X-UI add volume unconfirmed: verify the quota before retrying")
        return data

    async def add_client_days(self, email: str, add_days: int) -> dict[str, Any]:
        found = await self.find_client(email)
        if not found or not found.get("client"):
            raise RuntimeError("X-UI client not found")
        client = dict(found["client"])
        inbound_ids = found.get("inbound_ids") or None
        try:
            days = int(add_days or 0)
        except Exception:
            days = 0
        if days <= 0:
            raise RuntimeError("Days must be greater than zero")
        now_ms = int(datetime.utcnow().timestamp() * 1000)
        try:
            current_expiry = int(client.get("expiryTime") or 0)
        except Exception:
            current_expiry = 0
        base_ms = current_expiry if current_expiry > now_ms else now_ms
        new_expiry = base_ms + days * 24 * 60 * 60 * 1000
        client["expiryTime"] = new_expiry
        client["enable"] = True
        data = await self._update_client(client, inbound_ids=inbound_ids)
        after = await self.find_client(email)
        real = (after or {}).get("client") or {}
        try:
            real_expiry = int(real.get("expiryTime") or 0)
        except Exception:
            real_expiry = 0
        if real_expiry and real_expiry < new_expiry - 60000:
            raise RuntimeError("X-UI add days failed: expiryTime did not change on panel")
        return data

    async def reset_client_plan(self, email: str, total_gb: int | float, expire_days: int, inbound_ids: Iterable[int] | None = None, current_inbound_ids_hint: Iterable[int] | None = None, *, exact_inbound_scope: bool = False, limit_hwid: int | None = None) -> dict[str, Any]:
        """Start a fresh service cycle and update inbounds additively.

        Renewal resets consumed traffic, replaces quota/expiry, and enables the
        client. Existing inbound attachments are always preserved. When
        ``inbound_ids`` is provided, those IDs are reattached after enable so a
        Sanaei auto-detach on expiry cannot leave the renewed service unusable.
        By default no inbound is detached. When ``exact_inbound_scope`` is true
        (used by a reseller in Manual mode), memberships outside the configured
        scope are removed after the required IDs are reattached.
        ``current_inbound_ids_hint`` can restore memberships recorded locally
        only when no explicit current plan scope is supplied. When the caller
        supplies ``inbound_ids``, historical hints are non-authoritative so IDs
        from a replaced server cannot break renewal verification.
        """
        found = await self.find_client(email)
        if not found or not found.get("client"):
            raise RuntimeError("X-UI client not found")

        client = dict(found["client"])
        panel_inbound_ids_before = self._clean_int_ids(found.get("inbound_ids") or [])
        preserved_inbound_ids = self._clean_int_ids(
            [*panel_inbound_ids_before, *(current_inbound_ids_hint or [])]
        )
        additive_inbound_ids = self._clean_int_ids(inbound_ids or [])

        # When renewal has an explicit current plan scope, that scope is the only
        # authoritative set of memberships that must exist after renewal.  The
        # locally stored/current hint may contain IDs from a server/inbound set
        # that was deleted or replaced after the service was created.  Treating
        # those stale IDs as required made an otherwise successful renewal fail
        # forever after a server migration (for example old IDs 149/150 no longer
        # existing on the new panel).
        #
        # Existing extra memberships are still never detached: updateClient omits
        # inboundIds entirely.  We simply do not try to resurrect stale historical
        # IDs when the caller has supplied the current plan's inbound scope.
        explicit_plan_scope = bool(additive_inbound_ids)
        required_inbound_ids = self._clean_int_ids(
            additive_inbound_ids if explicit_plan_scope else preserved_inbound_ids
        )

        try:
            before_total = int(client.get("totalGB") or 0)
        except Exception:
            before_total = 0
        try:
            before_expiry = int(client.get("expiryTime") or 0)
        except Exception:
            before_expiry = 0

        def used_bytes(snapshot: dict[str, Any] | None) -> int:
            snapshot = snapshot or {}
            for key in ("used_traffic", "usedTraffic"):
                if key in snapshot:
                    try:
                        return max(int(snapshot.get(key) or 0), 0)
                    except Exception:
                        pass
            traffic = snapshot.get("traffic") or {}
            try:
                return max(int(traffic.get("up") or 0) + int(traffic.get("down") or 0), 0)
            except Exception:
                return 0

        before_used = used_bytes(found)
        payload = XuiClientPayload(
            email=email, total_gb=total_gb, expire_days=expire_days,
            limit_hwid=max(int(limit_hwid or 0), 0) if limit_hwid is not None else 0,
        )
        target_hwid_limit = max(int(limit_hwid or 0), 0) if limit_hwid is not None else None

        # Never pass inboundIds to updateClient. Some 3x-ui builds interpret the
        # query as an exact replacement and detach memberships that are omitted.
        # Additional memberships are applied later through an attach endpoint.

        def panel_enabled(value: Any) -> bool:
            if isinstance(value, bool):
                return value
            if isinstance(value, (int, float)):
                return value != 0
            return str(value or "").strip().lower() in {"1", "true", "yes", "on", "enabled"}

        async def read_after_traffic_reset(delays: tuple[float, ...]) -> tuple[dict[str, Any], bool, int]:
            latest: dict[str, Any] = {}
            latest_used = before_used
            for delay in delays:
                if delay:
                    await asyncio.sleep(delay)
                candidate = await self.find_client(email)
                if candidate and candidate.get("client"):
                    latest = candidate
                    latest_used = used_bytes(candidate)
                    # Exact zero is ideal. A lower value also proves the old
                    # cycle was cleared and a few new bytes arrived meanwhile.
                    if before_used <= 0 or latest_used == 0 or latest_used < before_used:
                        return latest, True, latest_used
            return latest, False, latest_used

        traffic_reset_errors: list[str] = []
        try:
            await self.reset_client_traffic(email)
        except Exception as exc:
            # A POST can time out after Sanaei has already committed the reset.
            # Reconcile from the panel before retrying so a transient slow reply
            # does not abort the reseller renewal.
            if not self._is_transient_transport_error(exc):
                raise
            traffic_reset_errors.append(f"{type(exc).__name__}: {exc}")
        refreshed, traffic_reset_ok, after_reset_used = await read_after_traffic_reset(
            (0.0, 0.25, 0.6, 1.0)
        )

        # One retry handles both a real reset race and a timed-out request that
        # was not committed by the panel. Verify again after the retry.
        if before_used > 0 and not traffic_reset_ok:
            try:
                await self.reset_client_traffic(email)
            except Exception as exc:
                if not self._is_transient_transport_error(exc):
                    raise
                traffic_reset_errors.append(f"{type(exc).__name__}: {exc}")
            refreshed, traffic_reset_ok, after_reset_used = await read_after_traffic_reset(
                (0.15, 0.4, 0.8, 1.25)
            )

        if not refreshed or not refreshed.get("client"):
            raise RuntimeError("X-UI renew failed: client disappeared after resetTraffic")
        if before_used > 0 and not traffic_reset_ok:
            transport_detail = f", transient_errors={traffic_reset_errors}" if traffic_reset_errors else ""
            raise RuntimeError(
                "X-UI renew failed: consumed traffic did not reset "
                f"(email={email}, before_used={before_used}, after_reset_used={after_reset_used}{transport_detail})"
            )

        client = dict(refreshed["client"])
        client["totalGB"] = payload.total_bytes
        client["expiryTime"] = payload.expiry_ms
        client["enable"] = True
        if target_hwid_limit is not None:
            client["limitHwid"] = target_hwid_limit

        # Deliberately omit inboundIds. This updates the existing client record
        # in place and keeps every inbound exactly as it was before renewal. A
        # transport timeout is ambiguous: Sanaei may have committed the update
        # but failed to return the response. Verify first, then retry at most once.
        update_transport_error: Exception | None = None
        try:
            data = await self._update_client(client)
        except Exception as exc:
            if not self._is_transient_transport_error(exc):
                raise
            update_transport_error = exc
            data = {"success": False, "transport_timeout_reconciled": True}

        real: dict[str, Any] = {}
        real_total = 0
        real_expiry = 0
        real_enabled = False
        real_hwid_limit = 0
        latest_found: dict[str, Any] = {}

        async def verify_direct(delays: tuple[float, ...]) -> bool:
            nonlocal real, real_total, real_expiry, real_enabled, real_hwid_limit, latest_found
            for delay in delays:
                if delay:
                    await asyncio.sleep(delay)
                after = await self.find_client(email)
                latest_found = after or {}
                real = dict((after or {}).get("client") or {})
                try:
                    real_total = int(real.get("totalGB") or 0)
                except Exception:
                    real_total = 0
                try:
                    real_expiry = int(real.get("expiryTime") or 0)
                except Exception:
                    real_expiry = 0
                real_enabled = panel_enabled(real.get("enable"))
                try:
                    real_hwid_limit = max(int(real.get("limitHwid") or 0), 0)
                except Exception:
                    real_hwid_limit = 0

                total_ok = real_total == payload.total_bytes
                expiry_ok = (real_expiry == 0 if not payload.expiry_ms else abs(real_expiry - payload.expiry_ms) <= 120000)
                hwid_ok = target_hwid_limit is None or real_hwid_limit == target_hwid_limit
                if total_ok and expiry_ok and hwid_ok and real_enabled:
                    return True
            return False

        verified = await verify_direct((0.0, 0.35, 0.75, 1.25, 2.0))

        # If updateClient timed out and the desired state is not visible, retry
        # the idempotent set operation once. This is safe because quota/expiry
        # are absolute values, not increments.
        if not verified and (update_transport_error is not None or (payload.total_bytes == 0 and real_total != 0)):
            try:
                data = await self._update_client(client)
                update_transport_error = None
            except Exception as exc:
                if not self._is_transient_transport_error(exc):
                    raise
                update_transport_error = exc
            verified = await verify_direct((0.2, 0.6, 1.2, 2.0))

        # Some 3x-ui versions accept quota/expiry but keep enable=false. Enable
        # through the dedicated endpoint, then verify again. Neither fallback
        # receives inbound IDs, so membership remains untouched.
        enable_error: Exception | None = None
        if not verified and not real_enabled:
            try:
                await self.bulk_set_enabled([email], True)
            except SanaeiNodeApplyUnconfirmed:
                raise
            except Exception as exc:
                enable_error = exc
                try:
                    await self.set_client_enabled(email, True)
                    enable_error = None
                except SanaeiNodeApplyUnconfirmed:
                    raise
                except Exception as fallback_exc:
                    enable_error = fallback_exc
            if enable_error is None:
                verified = await verify_direct((0.0, 0.3, 0.7, 1.2))

        if not verified:
            try:
                for row in await self._list_clients_api():
                    if str(row.get("email") or "").strip() != str(email).strip():
                        continue
                    real = dict(row)
                    real_total = int(real.get("totalGB") or 0)
                    real_expiry = int(real.get("expiryTime") or 0)
                    real_enabled = panel_enabled(real.get("enable"))
                    try:
                        real_hwid_limit = max(int(real.get("limitHwid") or 0), 0)
                    except Exception:
                        real_hwid_limit = 0
                    total_ok = real_total == payload.total_bytes
                    expiry_ok = (real_expiry == 0 if not payload.expiry_ms else abs(real_expiry - payload.expiry_ms) <= 120000)
                    hwid_ok = target_hwid_limit is None or real_hwid_limit == target_hwid_limit
                    if total_ok and expiry_ok and hwid_ok and real_enabled:
                        verified = True
                    break
            except Exception:
                pass

        if not verified:
            enable_detail = f", enable_error={enable_error}" if enable_error else ""
            update_detail = f", update_transport_error={update_transport_error}" if update_transport_error else ""
            raise RuntimeError(
                "X-UI renew verification failed: "
                f"email={email}, before_total={before_total}, target_total={payload.total_bytes}, after_total={real_total}, "
                f"before_expiry={before_expiry}, target_expiry={payload.expiry_ms}, after_expiry={real_expiry}, "
                f"target_hwid_limit={target_hwid_limit}, after_hwid_limit={real_hwid_limit}, "
                f"after_enabled={real_enabled}{enable_detail}{update_detail}"
            )

        verified_found = await self.find_client(email) or latest_found
        panel_inbound_ids = self._clean_int_ids((verified_found or {}).get("inbound_ids") or [])

        # Reassert the configured scope after the client is enabled. Sanaei can
        # detach memberships while disabling an expired client, and some builds
        # briefly return stale membership data after re-enable. Therefore every
        # explicitly configured ID is sent to attach again, even when the lookup
        # says it is already present. Existing extras are never detached.
        if explicit_plan_scope:
            # Reassert only the current plan scope.  Historical hints are not
            # authoritative across server/inbound migrations and may reference
            # IDs that no longer exist on this panel.
            attach_ids = list(additive_inbound_ids)
        else:
            # Generic reset without an explicit plan keeps the old preservation
            # behavior and restores locally-known memberships if Sanaei detached
            # them while disabling the client.
            attach_ids = self._clean_int_ids(
                iid for iid in preserved_inbound_ids if iid not in panel_inbound_ids
            )
        if attach_ids:
            attach_error: Exception | None = None
            try:
                await self.attach_client(email, attach_ids)
            except SanaeiNodeApplyUnconfirmed:
                raise
            except Exception as exc:
                attach_error = exc
                # If attach-all timed out, it may still have been committed.
                # Read the panel first and retry only memberships truly missing.
                try:
                    current_after_error = await self.find_client(email)
                except Exception:
                    current_after_error = None
                current_ids = self._clean_int_ids((current_after_error or {}).get("inbound_ids") or [])
                still_missing = [iid for iid in required_inbound_ids if iid not in current_ids]
                if not still_missing:
                    attach_error = None
                    panel_inbound_ids = current_ids
                    verified_found = current_after_error or verified_found
                else:
                    try:
                        await self.bulk_attach_clients([email], still_missing)
                        attach_error = None
                    except SanaeiNodeApplyUnconfirmed:
                        raise
                    except Exception as fallback_exc:
                        attach_error = fallback_exc
                        # bulkAttach can have the same ambiguous timeout. One
                        # final read decides whether the write actually landed.
                        if self._is_transient_transport_error(fallback_exc):
                            try:
                                await asyncio.sleep(0.4)
                                after_bulk_timeout = await self.find_client(email)
                            except Exception:
                                after_bulk_timeout = None
                            ids_after_timeout = self._clean_int_ids(
                                (after_bulk_timeout or {}).get("inbound_ids") or []
                            )
                            if ids_after_timeout and set(required_inbound_ids).issubset(set(ids_after_timeout)):
                                attach_error = None
                                panel_inbound_ids = ids_after_timeout
                                verified_found = after_bulk_timeout or verified_found
            if attach_error is not None:
                raise RuntimeError(
                    "X-UI renew failed: could not reattach required inbounds "
                    f"(email={email}, requested={attach_ids}, error={type(attach_error).__name__}: {attach_error})"
                ) from attach_error

            for delay in (0.0, 0.25, 0.6, 1.0):
                if delay:
                    await asyncio.sleep(delay)
                attached_found = await self.find_client(email)
                attached_ids = self._clean_int_ids((attached_found or {}).get("inbound_ids") or [])
                if attached_ids:
                    panel_inbound_ids = attached_ids
                    verified_found = attached_found or verified_found
                # Some older panels do not return inbound membership in the
                # client lookup response. In that case the successful attach
                # response is the best available confirmation.
                if not attached_ids or set(required_inbound_ids).issubset(set(attached_ids)):
                    break

        if panel_inbound_ids:
            missing_after = [iid for iid in required_inbound_ids if iid not in panel_inbound_ids]
            if missing_after:
                raise RuntimeError(
                    "X-UI renew failed: required inbound memberships are missing "
                    f"(required={required_inbound_ids}, after={panel_inbound_ids}, missing={missing_after})"
                )

        # A reseller in Manual mode is an exact allow-list, not merely an
        # additive list. If this service previously had all server inbounds,
        # remove memberships outside the reseller's selected scope. This runs
        # only when the caller explicitly opts into exact_inbound_scope; public
        # renewals and automatic reseller renewals keep their additive behavior.
        if exact_inbound_scope and required_inbound_ids and panel_inbound_ids:
            extra_ids = [iid for iid in panel_inbound_ids if iid not in required_inbound_ids]
            if extra_ids:
                detach_returned = False
                detach_error: Exception | None = None
                try:
                    await self.detach_client(email, extra_ids)
                    detach_returned = True
                except SanaeiNodeApplyUnconfirmed:
                    raise
                except Exception as exc:
                    detach_error = exc
                    if not self._is_transient_transport_error(exc):
                        raise RuntimeError(
                            "X-UI renew failed: could not enforce reseller manual inbound scope "
                            f"(email={email}, extra={extra_ids}, error={type(exc).__name__}: {exc})"
                        ) from exc
                latest_scope = None
                for delay in (0.0, 0.3, 0.7):
                    if delay:
                        await asyncio.sleep(delay)
                    try:
                        latest_scope = await self.find_client(email)
                    except Exception:
                        latest_scope = None
                    ids_now = self._clean_int_ids((latest_scope or {}).get("inbound_ids") or [])
                    if ids_now:
                        still_extra = [iid for iid in ids_now if iid not in required_inbound_ids]
                        missing_required = [iid for iid in required_inbound_ids if iid not in ids_now]
                        if not still_extra and not missing_required:
                            panel_inbound_ids = ids_now
                            verified_found = latest_scope or verified_found
                            detach_error = None
                            break
                    elif detach_returned:
                        # Older Sanaei builds can omit inboundIds from client/get.
                        # A successful detach response is the strongest available
                        # confirmation; return the exact configured scope locally.
                        panel_inbound_ids = list(required_inbound_ids)
                        detach_error = None
                        break
                if detach_error is not None:
                    raise RuntimeError(
                        "X-UI renew failed: manual reseller inbound cleanup could not be confirmed "
                        f"(email={email}, required={required_inbound_ids}, extra={extra_ids})"
                    ) from detach_error
                if panel_inbound_ids:
                    still_extra = [iid for iid in panel_inbound_ids if iid not in required_inbound_ids]
                    if still_extra:
                        raise RuntimeError(
                            "X-UI renew failed: reseller manual inbound scope still has extra memberships "
                            f"(required={required_inbound_ids}, after={panel_inbound_ids}, extra={still_extra})"
                        )

        actual_inbound_ids = list(required_inbound_ids) if exact_inbound_scope and required_inbound_ids else (panel_inbound_ids or required_inbound_ids)

        return {
            "result": data,
            "client": real or client,
            "inbound_ids": actual_inbound_ids,
            "traffic_reset_warning": None,
        }

    def _delete_candidates(self, identifiers: tuple[str | None, ...]) -> list[str]:
        candidates: list[str] = []
        for item in identifiers:
            value = str(item or "").strip()
            if not value or value in candidates:
                continue
            # A full subscription URL is not an email; extract the last token as
            # a weak lookup candidate but keep real emails/usernames first.
            if value.startswith("http://") or value.startswith("https://"):
                token = value.rstrip("/").split("/")[-1]
                if token and token not in candidates:
                    candidates.append(token)
                continue
            candidates.append(value)
        return candidates

    async def _strict_delete_matches(self, candidates: list[str]) -> set[str]:
        """Resolve identity using complete official lists and legacy memberships.

        No error text, first page, malformed row or generic 404 can establish
        that a client is absent. Unlike the historic best-effort repair lookup,
        failures here propagate and keep deletion in the reconciliation queue.
        """
        needles = {value.casefold() for value in candidates}
        matches: set[str] = set()

        def collect(rows):
            if not isinstance(rows, list):
                raise RuntimeError("Invalid Sanaei client list")
            for row in rows:
                if not isinstance(row, dict):
                    raise RuntimeError("Invalid Sanaei client record")
                client = row.get("client") if isinstance(row.get("client"), dict) else row
                email = client.get("email")
                if not isinstance(email, str) or not email.strip():
                    raise RuntimeError("Invalid Sanaei client identity")
                email = email.strip()
                if (email.casefold() in needles
                        or self._client_identifier_values(client).intersection(candidates)):
                    matches.add(email)

        def unpack(data):
            if not isinstance(data, dict) or data.get("success") is not True:
                raise RuntimeError("Sanaei client enumeration unavailable")
            obj = data.get("obj")
            if isinstance(obj, list):
                return obj, None
            if isinstance(obj, dict):
                total = next((obj[k] for k in ("total", "totalCount", "totalRecords") if k in obj), None)
                if total is not None and (type(total) is not int or total < 0):
                    raise RuntimeError("Invalid Sanaei client count")
                for key in ("items", "list", "rows", "clients", "data"):
                    if isinstance(obj.get(key), list):
                        return obj[key], total
            raise RuntimeError("Invalid Sanaei client list")

        try:
            rows, total = unpack(await self._client_api_request("GET", "/panel/api/clients/list"))
        except Exception:
            complete = False
        else:
            collect(rows)
            complete = total is None or total == len(rows)
            if total is not None and len(rows) > total:
                raise RuntimeError("Invalid Sanaei client count")
        if not complete:
            count = 0
            seen_pages = set()
            seen_emails: set[str] = set()
            expected_total = None
            for page in range(1, 10001):
                rows, total = unpack(await self._client_api_request(
                    "GET", f"/panel/api/clients/list/paged?page={page}&pageSize=500"))
                if total is not None:
                    if expected_total is not None and total != expected_total:
                        raise RuntimeError("Sanaei client count changed during verification")
                    expected_total = total
                fingerprint = json.dumps(rows, sort_keys=True)
                if rows and fingerprint in seen_pages:
                    raise RuntimeError("Sanaei client pagination did not advance")
                seen_pages.add(fingerprint)
                collect(rows)
                for row in rows:
                    record = row.get("client") if isinstance(row.get("client"), dict) else row
                    email = record["email"].strip().casefold()
                    if email in seen_emails:
                        raise RuntimeError("Sanaei client pagination overlaps")
                    seen_emails.add(email)
                count += len(rows)
                if expected_total is not None and count >= expected_total:
                    if count != expected_total:
                        raise RuntimeError("Invalid Sanaei client count")
                    break
                if not rows:
                    if expected_total is not None and count < expected_total:
                        raise RuntimeError("Sanaei client list incomplete")
                    break
            else:
                raise RuntimeError("Sanaei client pagination limit exceeded")

        for inbound in await self.get_inbounds(strict=True):
            settings = inbound.get("settings")
            if isinstance(settings, str):
                settings = json.loads(settings)
            if not isinstance(settings, dict):
                raise RuntimeError("Invalid Sanaei inbound settings")
            # Not all protocols have per-client records; if present, the list
            # must be structurally valid rather than a silently discarded row.
            if "clients" in settings:
                collect(settings["clients"])
            if inbound.get("clientStats") is not None:
                collect(inbound["clientStats"])
        return matches

    async def delete_client(self, *identifiers: str | None) -> dict[str, Any]:
        candidates = self._delete_candidates(identifiers)
        if not candidates:
            raise RuntimeError("No client identifier supplied")

        first = candidates[0]
        try:
            data = await self.delete_client_by_email(first)
            return {"result": data, "email": first}
        except SanaeiNodeApplyUnconfirmed:
            raise
        except httpx.HTTPStatusError as exc:
            # 400/404 may indicate a legacy opaque identifier or an incorrect
            # route. Neither proves absence. All other errors are ambiguous.
            if exc.response.status_code not in (400, 404):
                raise RuntimeError("Sanaei delete unconfirmed") from None
        except RuntimeError:
            # A structured rejection still needs strict readback; it must not
            # be treated as an absent account based on provider text.
            pass
        except Exception:
            # In particular, never replay after a transport timeout.
            raise RuntimeError("Sanaei delete unconfirmed") from None

        try:
            async with asyncio.timeout(20):
                matches = await self._strict_delete_matches(candidates)
                if not matches:
                    # A master can lose its desired record while one or more node
                    # deletions remain pending. A clear master list (or even an
                    # empty pendingDeletes diagnostic) is not runtime convergence.
                    # Only a verified standalone panel establishes absence here.
                    if await self.direct_node_ids():
                        raise RuntimeError("Node deletion unconfirmed")
                    return {"result": {"success": True, "verified_absent": True}, "email": first}
                if len(matches) != 1 or first.casefold() == next(iter(matches)).casefold():
                    raise RuntimeError("Deletion unconfirmed")
                canonical = next(iter(matches))
        except Exception:
            raise RuntimeError("Sanaei deletion could not be verified") from None
        # A legacy UUID/subId was positively matched to a single canonical
        # client; do not guess another identifier or retry an ambiguous write.
        try:
            data = await self.delete_client_by_email(canonical)
            return {"result": data, "email": canonical}
        except SanaeiNodeApplyUnconfirmed:
            raise
        except Exception:
            raise RuntimeError("Sanaei delete unconfirmed") from None
