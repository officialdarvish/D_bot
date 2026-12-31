"""Read-only panel snapshots, normalized to naive UTC database timestamps."""
import asyncio
import logging
import time
import weakref
from datetime import datetime, timezone

from app.services.xui_service import XuiService
from app.services.pasarguard_service import PasarGuardService, PasarGuardConnectionError
from app.services.mikrotik_service import MikroTikService
from app.services.reseller_service import apply_reseller_usage_delta, drop_inactive_reservation, lock_reseller_accounting
from app.services.service_grace import local_terminal_reason, mark_service_active, mark_service_disabled

from app.services.panel_read_diagnostics import describe_read_failure
from app.services.usage_counters import xui_counters, account_counters, effective_used, logical_quota

logger = logging.getLogger(__name__)

GB = 1024**3
MB = 1024**2


def parse_panel_expiry(value, *, milliseconds=False):
    if value is None or str(value).strip().lower() in ('', '0', 'none', 'null'):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        date = datetime.fromisoformat(str(value).replace('Z', '+00:00'))
        return date.astimezone(timezone.utc).replace(tzinfo=None) if date.tzinfo else date
    if number <= 0:  # X-UI negative expiry is an unstarted relative duration.
        return None
    if milliseconds or number > 100_000_000_000:
        number /= 1000
    return datetime.fromtimestamp(number, timezone.utc).replace(tzinfo=None)


def apply_panel_expiry(svc, remote, server_type):
    keys = ('expiryTime', 'expiry_time') if server_type == 'xui' else ('expire', 'expires_at', 'expire_at', 'expiry', 'expiration', 'valid_until')
    for key in keys:
        if key in remote:
            expiry = parse_panel_expiry(remote[key], milliseconds=server_type == 'xui')
            old = svc.expires_at
            svc.panel_expiry_pending = server_type == "xui" and str(remote[key]).startswith("-")
            svc.expires_at = expiry
            if old != expiry:
                for attr in ('notify_24h_sent', 'notify_2h_sent', 'notify_20m_sent'):
                    setattr(svc, attr, False)
            return True
    return False


def reset_volume_alerts(svc):
    remaining = max(int(svc.total_bytes or 0) - int(svc.used_bytes or 0), 0)
    for attr, threshold in (('notify_1gb_sent', GB), ('notify_500mb_sent', 500*MB), ('notify_100mb_sent', 100*MB)):
        if not svc.total_bytes or remaining > threshold:
            setattr(svc, attr, False)


PANEL_READ_TIMEOUT_SECONDS = 12
# Bound simultaneous background/interactive reads in this process. The semaphore
# belongs to the running event loop (also permits isolated test event loops).
_read_slots = weakref.WeakKeyDictionary()


def _background(session):
    return bool(session.info.get("alert_scan") or session.info.get("background_usage_scan"))


def _api_key_mode(server):
    meta = getattr(server, "meta", None) or {}
    return str(meta.get("auth_mode") or meta.get("pasarguard_auth_mode") or "").lower() in {
        "api_key", "api-token", "api_token", "panel_token", "bearer", "token",
    } or server.server_type in {"nx", "rebecca"}


async def _read_panel_user(session, server, name, *, adapter=None):
    """Fresh exact read; never infer absence from a bulk list or cache."""
    if server.server_type == 'xui':
        provider = XuiService()
        found = await provider.find_client_any(server, name)
        if found:
            email = (found.get("client") or {}).get("email")
            if email is not None and email != name:
                raise RuntimeError("Sanaei returned a different user")
        else:
            if await provider.client_username_exists(server, name):
                raise RuntimeError("X-UI client exists but snapshot is unavailable")
        return found
    if server.server_type in {'pasarguard','nx', 'rebecca'}:
        found = await (adapter or PasarGuardService()).get_user(server, name)
        if found and "username" in found:
            actual = found["username"]
            if not isinstance(actual, str) or (actual.casefold() != name.casefold() if server.server_type == "nx" else actual != name):
                raise RuntimeError("Panel returned a different user")
        return found
    if server.server_type == 'mikrotik':
        found = await MikroTikService().get_user(server, name)
        if found and "username" in found and found["username"] != name:
            raise RuntimeError("MikroTik returned a different user")
        return found
    raise ValueError('Unsupported panel type')


async def _bulk_records(server, adapter):
    """Provider-supported lists only, positively scope- and shape-checked."""
    from app.services.background_panel_reads import strict_pages
    kind = server.server_type
    if kind == "xui":
        return await XuiService().list_client_snapshots(server, strict=True)
    if kind == "pasarguard":
        profile = await adapter.get_admin_profile(server)
        if not isinstance(profile, dict) or not isinstance(profile.get("username"), str) or not profile["username"].strip():
            raise ValueError("Invalid PasarGuard admin identity")
        expected = (server.meta or {}).get("pasarguard_admin_username")
        if expected and profile["username"] != expected:
            raise ValueError("PasarGuard scope changed")
        # Fresh profile overrides saved RBAC metadata. OWN queries include
        # exact admin_id and reject any row whose owner differs.
        access = adapter.summarize_access(profile)
        caps = access.get("capabilities") or {}
        scope = caps.get("users_read_scope")
        if caps.get("users_read") is not True or scope not in {"own", "all"}:
            raise ValueError("PasarGuard read scope not verified")
        own_id = None
        params = {"load_sub": "false"}
        if scope == "own":
            own_id = profile.get("id")
            if type(own_id) is not int or own_id <= 0:
                raise ValueError("PasarGuard owner identity unavailable")
            params["admin_ids"] = own_id
        async def request(query):
            return await adapter._request(server, "GET", "/api/users", params=query)
        return await strict_pages(request, "users", "username", "id", params=params, own_id=own_id)
    if kind == "nx":
        from app.services.nx_service import NxService
        provider = NxService()
        async def request(query):
            return await provider._request(server, "GET", "/users", params=query)
        rows = await strict_pages(request, "items", "name", "id", unique_casefold=True)
        result = []
        for row in rows:
            # Existing normalizer defaults unknown expiry/enable. Bulk reads
            # must establish these explicitly; otherwise exact read only.
            if type(row.get("enable")) is not bool or "expiry" not in row:
                continue
            try:
                result.append(provider.normalize(server, row))
            except (TypeError, ValueError, RuntimeError, OverflowError):
                continue
        return result
    if kind == "rebecca":
        from app.services.rebecca_service import RebeccaService
        provider = RebeccaService()
        async def request(query):
            return await provider._request(server, "GET", "/api/users", params=query)
        # Rebecca v1.9.5 list enforces principal/Service visibility; hidden
        # traffic becomes zero. Such rows must fall back to get_user + /usage.
        return await strict_pages(request, "users", "username", "id", params={"links": "false"})
    raise ValueError("Bulk user list unsupported")


async def _prepare_background_revisions(session, server, svc):
    """Capture DB revisions *before* bulk I/O, outside the network deadline."""
    from sqlalchemy import select
    from app.database.models import ClientService
    from app.services.background_panel_reads import read_state, REVISION_KEYS, MAX_ROWS
    state = read_state(server)
    if not state.needs_bulk(server, svc):
        return None
    cols = [getattr(ClientService, name) for name in REVISION_KEYS]
    rows = (await session.execute(select(*cols).where(
        ClientService.server_id == server.id, ClientService.reseller_id.is_(None),
        ClientService.is_active.is_(True), ClientService.hidden_from_owner.is_(False),
    ).limit(MAX_ROWS + 1))).all()
    if len(rows) > MAX_ROWS:
        # Keep huge fleets on bounded exact reads rather than an incomplete list.
        state.bulk_skip_until = time.monotonic() + 600
        return None
    result = {}
    for row in rows:
        record = tuple(row)
        name = record[3] or record[2]
        if not name or name in result:  # local alias ambiguity: don't cache either
            if name in result:
                result[name] = None
            continue
        result[name] = record
    return result


async def _background_user_read(session, server, name, svc, revisions, state):
    from app.services.background_panel_reads import (
        Observation, BackgroundReadFailure, now_utc, eligible_public, positive_snapshot,
        service_revision, same_remote_identity, remote_identity_match, UNKNOWN_ROW,
        SNAPSHOT_TTL, BULK_UNSUPPORTED_COOLDOWN, MAX_ROWS,
    )
    now = time.monotonic()
    if state.failure and state.fail_until > now:
        raise BackgroundReadFailure(state.failure, suppressed=True)

    def use_observation():
        cached = state.observations.get(svc.id)
        if not cached or not eligible_public(svc, now_utc()) or not cached.valid(svc):
            return None
        # Even a matched revision cannot rewind a public usage observation.
        from app.services.usage_counters import counter
        used = (xui_counters(cached.payload)[0] if server.server_type == "xui" else
                account_counters(cached.payload)[0] if server.server_type != "mikrotik" else
                MikroTikService.raw_used_bytes(cached.payload))
        local_used = counter(svc.used_bytes)
        if used is None or local_used is None or used < local_used:
            return None
        # Same-terms renewal can reset an already-zero DB counter without
        # altering any observable field. A cached positive count cannot
        # overwrite that zero; obtain a fresh exact sample instead.
        if local_used == 0 and used > 0:
            return None
        session.info["snapshot_observation"] = cached
        session.info["snapshot_observed_at"] = cached.observed_at
        # Caller mutates DB only, not the cached dictionary.
        from copy import deepcopy
        return deepcopy(cached.payload)

    found = use_observation()
    if found is not None:
        return found
    if server.server_type in {"pasarguard", "nx", "rebecca"} and state.provider is None:
        state.provider = PasarGuardService()
        state.provider._background_usage_reads = True
    if state.needs_bulk(server, svc) and revisions is not None:
        observed = now_utc()
        deadline = time.monotonic() + SNAPSHOT_TTL
        try:
            # The outer background read deadline remains the maximum. No
            # unbounded pages or fallback fan-out after a transport/rate failure.
            rows = await _bulk_records(server, state.provider)
            if not isinstance(rows, list) or len(rows) > MAX_ROWS:
                raise ValueError("Invalid bulk response")
            candidates = {}
            names = set()
            for row in rows:
                if not isinstance(row, dict):
                    raise ValueError("Invalid bulk row")
                identity = ((row.get("client") or {}).get("email")
                            if server.server_type == "xui" else row.get("username"))
                if not isinstance(identity, str) or not identity.strip() or identity.casefold() in names:
                    raise ValueError("Invalid or ambiguous bulk identity")
                names.add(identity.casefold())
                revision = revisions.get(identity)
                if revision is None or not same_remote_identity(server.server_type, revision, row):
                    continue
                positive = positive_snapshot(server.server_type, identity, row, parse_panel_expiry, observed)
                if positive is not None:
                    candidates[revision[0]] = Observation(positive, revision, observed, deadline)
            state.observations = candidates
            state.bulk_until = deadline
            state.recover()
        except Exception as exc:
            failure = describe_read_failure(exc, api_key=_api_key_mode(server))
            # Route/scope/format/no pagination support may still expose
            # targeted exact reads. A network/backpressure/auth outage must
            # not fall through to hundreds of per-user requests.
            if failure.transient or failure.status in {401, 429} or (failure.status or 0) >= 500:
                raise
            state.bulk_skip_until = time.monotonic() + BULK_UNSUPPORTED_COOLDOWN
            state.bulk_until = 0
            state.observations.clear()
        found = use_observation()
        if found is not None:
            return found

    # Missing, partial, mismatched revision, terminal, reseller, or approaching
    # thresholds: always request the exact user's current data, never the list
    # and never stale success. Reseller settlement paths never enter this cache.
    observed = now_utc()
    deadline = time.monotonic() + SNAPSHOT_TTL
    found = await _read_panel_user(session, server, name, adapter=state.provider)
    state.recover()
    if found is None:
        if server.server_type == "pasarguard":
            # 404 can be scope-masked (PasarGuard get_validated_user); require
            # fresh all-user scope evidence, otherwise preserve the row.
            saved = (server.meta or {}).get("pasarguard_capabilities") or {}
            if saved.get("users_read_scope") != "all":
                return UNKNOWN_ROW
            profile = await state.provider.get_admin_profile(server)
            expected = (server.meta or {}).get("pasarguard_admin_username")
            if not isinstance(profile, dict) or not profile.get("username") or (expected and profile["username"] != expected):
                return UNKNOWN_ROW
            caps = state.provider.summarize_access(profile).get("capabilities") or {}
            if caps.get("users_read") is not True or caps.get("users_read_scope") != "all":
                return UNKNOWN_ROW
        elif server.server_type in {"nx", "rebecca"}:
            # Their exact reads may be masked by token/owner/service scope.
            # No global permission proof in this background adapter.
            return UNKNOWN_ROW
    elif isinstance(found, dict) and remote_identity_match(server.server_type, service_revision(svc), found) is False:
        return UNKNOWN_ROW
    session.info["snapshot_observed_at"] = observed
    if eligible_public(svc, observed) and isinstance(found, dict) and same_remote_identity(server.server_type, service_revision(svc), found):
        positive = positive_snapshot(server.server_type, name, found, parse_panel_expiry, observed)
        if positive is not None:
            entry = Observation(positive, service_revision(svc), observed, deadline)
            if len(state.observations) < MAX_ROWS:
                state.observations[svc.id] = entry
                session.info["snapshot_observation"] = entry
    return found


async def _bounded_panel_read(session, server, name, *, svc=None, revisions=None):
    loop = asyncio.get_running_loop()
    slots = _read_slots.setdefault(loop, asyncio.Semaphore(4))
    if _background(session) and svc is not None:
        from app.services.background_panel_reads import BackgroundReadFailure, read_state
        state = read_state(server)
        # Serialize only the *same* authenticated panel while allowing other
        # servers to use available global slots. Shared failure state is read
        # under the lock, so overlapping scans do not each hit an unavailable API.
        async with state.lock:
            try:
                async with asyncio.timeout(PANEL_READ_TIMEOUT_SECONDS):
                    async with slots:
                        return await _background_user_read(session, server, name, svc, revisions, state)
            except BackgroundReadFailure:
                raise
            except Exception as exc:
                failure = describe_read_failure(exc, api_key=_api_key_mode(server))
                state.fail(failure)
                raise BackgroundReadFailure(failure) from None

    deadline = loop.time() + PANEL_READ_TIMEOUT_SECONDS
    async with asyncio.timeout(PANEL_READ_TIMEOUT_SECONDS):
        async with slots:
            for attempt in range(2):
                try:
                    from app.services.background_panel_reads import now_utc
                    session.info["snapshot_observed_at"] = now_utc()
                    return await _read_panel_user(session, server, name)
                except Exception as exc:
                    if (attempt or isinstance(exc, PasarGuardConnectionError) or not describe_read_failure(exc).transient
                            or deadline - loop.time() < .5):
                        raise
                    await asyncio.sleep(.25)
    raise TimeoutError()


async def refresh_panel_snapshot(session, svc, *, server=None):
    """True=verified; False=confirmed missing; None=unavailable/invalid.

    Only the remote read has a deadline. Database work stays in the caller's
    task/transaction and failures propagate so that caller can roll it back.
    """
    from app.database.models import Server
    service_id, server_id = svc.id, svc.server_id
    server = server or (await session.get(Server, server_id) if server_id else None)
    if not server or server.server_type not in ('xui', 'pasarguard', 'nx', 'rebecca', 'mikrotik'):
        return None
    kind = server.server_type
    name = svc.xui_email or svc.client_username
    from app.services.background_panel_reads import BackgroundReadFailure, service_revision, UNKNOWN_ROW
    session.info.pop('snapshot_read_failure', None)
    session.info.pop('snapshot_failure_suppressed', None)
    session.info.pop('snapshot_observed_at', None)
    session.info.pop('snapshot_observation', None)
    background = _background(session)
    if background and not server.is_active:
        return None
    initial_revision = service_revision(svc) if background else None
    # This database query is deliberately outside the network deadline. Any
    # DB failure propagates normally so callers can roll back their transaction.
    revisions = await _prepare_background_revisions(session, server, svc) if background else None
    started = time.monotonic()
    try:
        found = await _bounded_panel_read(session, server, name, svc=svc, revisions=revisions)
    except Exception as exc:
        # Capture scalar identifiers before any awaited work. Never dereference
        # an expired ORM object while handling a failed transaction.
        failure = exc.failure if isinstance(exc, BackgroundReadFailure) else describe_read_failure(exc, api_key=_api_key_mode(server))
        elapsed = round((time.monotonic() - started) * 1000)
        session.info['snapshot_read_failure'] = (failure, elapsed)
        suppressed = isinstance(exc, BackgroundReadFailure) and exc.suppressed
        session.info['snapshot_failure_suppressed'] = suppressed
        if not suppressed and not session.info.get('aggregate_snapshot_failures'):
            logger.warning('Panel snapshot unavailable server_id=%s service_id=%s provider=%s elapsed_ms=%s %s',
                           server_id, service_id, kind, elapsed, failure.fields())
        return None

    if found is UNKNOWN_ROW:
        session.info.pop("snapshot_observed_at", None)
        return None
    if background:
        # Catch concurrent renewal, deletion, ownership or quota changes
        # between the initial DB revision and the read. No stale background
        # sample (including absence) may overwrite these changes.
        if getattr(svc, "reseller_id", None) is None:
            await session.refresh(svc, with_for_update=True)
            observation = session.info.get("snapshot_observation")
            if (service_revision(svc) != initial_revision or
                    (observation is not None and time.monotonic() > observation.deadline)):
                session.info.pop("snapshot_observed_at", None)
                return None

    # Do not dirty/lock a child service before its reseller account.
    await lock_reseller_accounting(session, getattr(svc, 'reseller_id', None))
    if not found:
        mark_service_disabled(svc, reason='missing_on_panel')
        if getattr(svc, 'reseller_id', None):
            await drop_inactive_reservation(session, svc)
        return False

    try:
        if kind == 'xui':
            remote = found.get('client') or {}
            traffic = found.get('traffic') or {}
            used, total = xui_counters(found)
            enabled = str(remote.get('enable', svc.is_active)).lower() not in ('false', '0', 'disabled')
        elif kind in {'pasarguard','nx', 'rebecca'}:
            remote = found
            used, total = account_counters(remote)
            enabled = str(remote.get('status') or '').lower() == 'active'
        else:
            remote = found
            baseline = int(getattr(svc, 'traffic_baseline_bytes', 0) or 0)
            used = MikroTikService.logical_used_bytes(remote, baseline, svc.used_bytes or 0)
            total = MikroTikService.logical_total_bytes(remote, baseline)
            if used is None or total is None:
                return None
            enabled = MikroTikService().user_is_active(remote, svc.is_active)
        usage_known, total_known = used is not None, total is not None
        if getattr(svc,'reseller_id',None) and not (usage_known and total_known):
            return None
        # Public-service status can be updated with partial counters, but the
        # last known usage/quota must never be replaced with invented zeroes.
        if not usage_known: used = int(svc.used_bytes or 0)
        if not total_known: total = int(svc.total_bytes or 0)
        if kind != 'mikrotik' and getattr(svc,'reseller_id',None):
            used, baseline = effective_used(used, int(svc.traffic_baseline_bytes or 0))
            total = logical_quota(total, baseline)
            if used is None or total is None: return None
            if used < int(svc.used_bytes or 0): return None
        if getattr(svc,'reseller_id',None) and used < int(svc.used_bytes or 0): return None
        if not apply_panel_expiry(svc, remote, kind):
            return None
    except (ValueError, TypeError, OverflowError, OSError) as exc:
        logger.warning('Invalid panel snapshot service_id=%s: %s', service_id, type(exc).__name__)
        return None

    # From here on exceptions belong to the database transaction, not the
    # panel connection. In particular, never swallow a flush/rollback error.
    if used < int(svc.used_bytes or 0) or total > int(svc.total_bytes or 0):
        for attr in ('notify_1gb_sent', 'notify_500mb_sent', 'notify_100mb_sent'):
            setattr(svc, attr, False)
    if usage_known:
        if getattr(svc,'reseller_id',None):
            await apply_reseller_usage_delta(session, svc, used, confirmed_reset=False)
            if kind != 'mikrotik': svc.traffic_baseline_bytes = baseline
        else:
            await apply_reseller_usage_delta(session, svc, used)
    if total_known:
        svc.total_bytes = total
    reset_volume_alerts(svc)
    if kind in {'pasarguard','nx', 'rebecca'}:
        svc.sub_link = remote.get('subscription_url') or svc.sub_link
    reason = local_terminal_reason(svc)
    if enabled and reason is None:
        mark_service_active(svc)
    else:
        mark_service_disabled(svc, reason=reason or str(remote.get('status') or 'disabled_on_panel'))
        if getattr(svc, 'reseller_id', None):
            await drop_inactive_reservation(session, svc)
    observation = session.info.get("snapshot_observation")
    if background and observation is not None and svc.is_active:
        observation.applied_revision = service_revision(svc)
    return True


async def verified_panel_snapshot(session, svc):
    """Reuse only reads from this scan; database failures must reach rollback."""
    service_id, server_id = svc.id, svc.server_id
    cache = session.info.setdefault('verified_panel_snapshots', {})
    observed = session.info.setdefault("verified_panel_observed_at", {})
    if service_id not in cache:
        failed = session.info.setdefault('snapshot_failed_servers', set())
        if server_id in failed:
            session.info.pop("snapshot_observed_at", None)
            return None
        cache[service_id] = await refresh_panel_snapshot(session, svc)
        observed[service_id] = session.info.get("snapshot_observed_at")
        if cache[service_id] is None and session.info.get("snapshot_read_failure"):
            failed.add(server_id)
    session.info["snapshot_observed_at"] = observed.get(service_id)
    return cache[service_id]
