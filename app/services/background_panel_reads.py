"""Bounded positive-only snapshots for *background* public service observations.

A snapshot is never evidence of deletion or final financial consumption. It is
keyed by the exact panel connection + local service revision; old/missing
rows and account boundary changes require a fresh exact user read.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import time
import weakref
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

from app.services.panel_read_diagnostics import ReadFailure, describe_read_failure
from app.services.usage_counters import counter, xui_counters, account_counters

SNAPSHOT_TTL = 30.0
BULK_UNSUPPORTED_COOLDOWN = 600.0
MAX_SERVERS = 128
MAX_ROWS = 20000
MAX_PAGES = MAX_ROWS // 100
REVISION_KEYS = (
    "id", "server_id", "client_username", "xui_email", "xui_uuid", "user_id",
    "reseller_id", "plan_id", "total_bytes", "used_bytes", "traffic_baseline_bytes",
    "expires_at", "is_active", "hidden_from_owner", "disabled_at", "disabled_reason",
    "created_at", "sub_link",
)
GB = 1024**3
UNKNOWN_ROW = object()


def now_utc():
    return datetime.now(timezone.utc).replace(tzinfo=None)


def service_revision(svc):
    return tuple(getattr(svc, field, None) for field in REVISION_KEYS)


def service_name(svc):
    return str(getattr(svc, "xui_email", None) or getattr(svc, "client_username", None) or "")


def server_key(server):
    # No secret, URL or customer identifier is stored in the key or logs.
    meta = getattr(server, "meta", None) or {}
    identity = [getattr(server, key, None) for key in
                ("id", "server_type", "panel_url", "username", "password_encrypted", "subscription_url")]
    identity.extend(meta.get(key) for key in (
        "auth_mode", "pasarguard_auth_mode", "panel_path", "pasarguard_api_base",
        "pasarguard_api_key", "api_key", "api_token", "auth_username",
        "pasarguard_admin_username", "pasarguard_capabilities",
        "pasarguard_allowed_group_ids", "router_name", "scope",
    ))
    return hashlib.sha256(json.dumps(identity, default=str, sort_keys=True).encode()).hexdigest()


def eligible_public(svc, now):
    if (getattr(svc, "reseller_id", None) is not None
            or not getattr(svc, "is_active", False)
            or getattr(svc, "hidden_from_owner", False)
            or not service_name(svc) or service_name(svc).startswith("deleted_")
            or getattr(svc, "disabled_at", None) is not None
            or getattr(svc, "traffic_baseline_bytes", 0)):
        return False
    used, total = counter(getattr(svc, "used_bytes", None)), counter(getattr(svc, "total_bytes", None))
    expiry = getattr(svc, "expires_at", None)
    if used is None or total is None or (total and total - used <= GB):
        return False
    if expiry and expiry <= now + timedelta(minutes=30):
        return False
    return True


def remote_identity_match(kind, revision, row):
    expected = revision[4]
    if not expected:
        # Legacy records can prove only the exact panel name.
        return None
    remote = row.get("client") if kind == "xui" else row
    if not isinstance(remote, dict):
        return None
    fields = ("id", "uuid", "clientUuid", "client_uuid", "auth", "password") if kind == "xui" else ("id", "uuid")
    # Panel DB integer records are not comparable to protocol UUIDs.
    expected = str(expected)
    actual = {str(remote[k]) for k in fields if remote.get(k) is not None and
              str(remote[k]).isdigit() == expected.isdigit()}
    return expected in actual if actual else None


def same_remote_identity(kind, revision, row):
    return not revision[4] or remote_identity_match(kind, revision, row) is True


def positive_snapshot(kind, name, found, parse_expiry, now):
    """Retain the minimum safe read fields; never keep links/credentials in cache.

    Only explicitly active, complete, nonterminal samples qualify. Sufficient
    remaining quota/time keeps near-boundary checks on the fresh exact path.
    """
    if not isinstance(found, dict):
        return None
    if kind == "xui":
        remote = found.get("client")
        if not isinstance(remote, dict) or remote.get("email") != name or remote.get("enable") is not True:
            return None
        used, total = xui_counters(found)
        expiry_raw = remote.get("expiryTime")
        if counter(expiry_raw) is None:
            return None
        try:
            expiry = parse_expiry(expiry_raw, milliseconds=True)
        except (ValueError, TypeError, OverflowError, OSError):
            return None
        safe = {"client": {"email": name, "enable": True, "expiryTime": expiry_raw, "totalGB": total},
                "traffic": {"up": 0, "down": used, "total": total},
                "used_traffic": used, "usage_known": True, "total_known": True}
    elif kind in {"pasarguard", "nx", "rebecca"}:
        if found.get("username") != name or found.get("status") != "active" or "expire" not in found:
            return None
        used, total = account_counters(found)
        try:
            expiry = parse_expiry(found["expire"])
        except (ValueError, TypeError, OverflowError, OSError):
            return None
        # Rebecca hides traffic as zero when account permission is denied.
        # Its existing exact get_user verifies /usage for this situation.
        if kind == "rebecca" and used == 0:
            return None
        safe = {"username": name, "status": "active", "expire": found["expire"],
                "used_traffic": used, "data_limit": total,
                "usage_known": True, "total_known": True}
    else:
        # The MikroTik adapter has no verified bulk user contract. A positive
        # exact sample can still be coalesced, without accepting inferred counters.
        from app.services.mikrotik_service import MikroTikService
        if not isinstance(found.get("username"), str) or found["username"] != name:
            return None
        # Require explicit live state; never default missing enabled to true.
        if type(found.get("disabled")) is not bool or found.get("disabled"):
            return None
        if found.get("expired") is not False:
            return None
        key = next((k for k in ("expire", "expires_at", "expire_at", "expiry", "expiration", "valid_until") if k in found), None)
        if not key:
            return None
        used = MikroTikService.raw_used_bytes(found)
        total = MikroTikService.logical_total_bytes(found, 0)
        try:
            expiry = parse_expiry(found[key])
        except (ValueError, TypeError, OverflowError, OSError):
            return None
        safe = {"username": name, "disabled": False, "expired": False, key: found[key],
                "used_bytes": used, "volume_bytes": total}
    if used is None or total is None or (total and total - used <= GB):
        return None
    if expiry and expiry <= now + timedelta(minutes=30):
        return None
    return safe


def bulk_supported(server):
    kind = server.server_type
    meta = getattr(server, "meta", None) or {}
    if kind == "xui":
        return True
    if kind == "pasarguard":
        caps = meta.get("pasarguard_capabilities") or {}
        # The known probe scope is only an admission gate; a fresh profile
        # verifies actual current permissions before each list.
        return caps.get("users_read") is True and caps.get("users_read_scope") in {"all", "own"}
    if kind == "nx":
        return meta.get("pasarguard_role_name") == "NX API token"
    if kind == "rebecca":
        return meta.get("pasarguard_role_name") == "Rebecca API key"
    return False


async def strict_pages(request, row_key, name_key, id_key, *, params=None, own_id=None, unique_casefold=False):
    """Require a complete, stable total with non-overlapping identities.

    Changed totals, duplicate rows and out-of-scope owned results are ambiguous;
    caller falls back to fresh exact user reads instead of using a partial list.
    """
    result = []
    offset = 0
    expected_total = None
    seen_names, seen_ids = set(), set()
    for _ in range(MAX_PAGES + 1):
        data = await request({**(params or {}), "limit": 100, "offset": offset})
        if not isinstance(data, dict) or not isinstance(data.get(row_key), list):
            raise ValueError("Invalid bulk response")
        rows = data[row_key]
        total = data.get("total")
        if (type(total) is not int or not 0 <= total <= MAX_ROWS or len(rows) > 100
                or offset + len(rows) > total or (expected_total is not None and total != expected_total)):
            raise ValueError("Inconsistent bulk pagination")
        expected_total = total
        for row in rows:
            if not isinstance(row, dict):
                raise ValueError("Invalid bulk user")
            ident = row.get(id_key)
            name = row.get(name_key)
            unique_name = name.casefold() if isinstance(name, str) and unique_casefold else name
            if (not isinstance(name, str) or not name.strip() or name != name.strip()
                    or unique_name in seen_names or type(ident) is not int or ident <= 0 or ident in seen_ids):
                raise ValueError("Invalid or duplicate bulk user identity")
            seen_names.add(unique_name); seen_ids.add(ident)
            if own_id is not None:
                admin = row.get("admin")
                if not isinstance(admin, dict) or type(admin.get("id")) is not int or admin["id"] != own_id:
                    raise ValueError("Bulk user is outside verified owner scope")
            result.append(row)
        offset += len(rows)
        if offset == total:
            return result
        if not rows:
            raise ValueError("Incomplete bulk pagination")
    raise ValueError("Bulk pagination limit exceeded")


@dataclass
class Observation:
    payload: dict
    revision: tuple
    observed_at: datetime
    deadline: float
    applied_revision: tuple | None = None

    def valid(self, svc):
        return (time.monotonic() <= self.deadline and
                service_revision(svc) in (self.revision, self.applied_revision))


@dataclass
class ReadState:
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    observations: dict[int, Observation] = field(default_factory=dict)
    bulk_until: float = 0.0
    bulk_skip_until: float = 0.0
    failure: ReadFailure | None = None
    fail_until: float = 0.0
    failures: int = 0
    last_access: float = 0.0
    provider: object = None

    def needs_bulk(self, server, svc):
        now = time.monotonic()
        return (bulk_supported(server) and eligible_public(svc, now_utc())
                and now >= max(self.bulk_until, self.bulk_skip_until, self.fail_until))

    def fail(self, failure):
        self.observations.clear()
        self.bulk_until = 0
        self.failure = failure
        self.failures += 1
        # Failure state is shared across background scans. No stale positive
        # snapshot can survive it; manual/destructive reads do not consult it.
        base, maximum = ((900, 3600) if failure.status == 401 else
                         (300, 1800) if failure.status in (403, 429) else (60, 900))
        delay = min(maximum, base * 2**min(self.failures - 1, 6))
        if failure.retry_after is not None:
            delay = min(3600, max(delay, failure.retry_after))
        self.fail_until = time.monotonic() + delay

    def recover(self):
        self.failure = None
        self.fail_until = 0
        self.failures = 0


_states = weakref.WeakKeyDictionary()


def read_state(server):
    loop = asyncio.get_running_loop()
    states = _states.setdefault(loop, {})
    key = server_key(server)
    if key not in states:
        # Bound retained snapshots even when server connections are edited.
        if len(states) >= MAX_SERVERS:
            idle = [(v.last_access, k) for k, v in states.items() if not v.lock.locked()]
            if idle:
                states.pop(min(idle)[1])
        states[key] = ReadState()
    state = states[key]
    state.last_access = time.monotonic()
    if not state.lock.locked() and state.bulk_until <= state.last_access:
        state.observations = {k:v for k,v in state.observations.items() if v.deadline >= state.last_access}
    return state


class BackgroundReadFailure(RuntimeError):
    def __init__(self, failure, *, suppressed=False):
        self.failure = failure
        self.suppressed = suppressed
        super().__init__("Background panel read unavailable")
