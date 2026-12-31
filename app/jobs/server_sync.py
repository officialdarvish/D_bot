from __future__ import annotations

import asyncio
import logging
from datetime import datetime
from sqlalchemy import or_, select
from app.database.session import SessionLocal
from app.core.config import settings
from app.database.models import Server, Plan, ResellerBuildConfig, ClientService
from app.services.panel_snapshot import apply_panel_expiry, reset_volume_alerts
from app.services.panel_read_diagnostics import describe_read_failure
from app.services.xui_service import XuiService
from app.xui.client import SANAEI_TARGET_VERSION
from app.services.mikrotik_service import MikroTikService
from app.services.pasarguard_service import PasarGuardService
from app.services.reseller_service import apply_reseller_usage_delta, release_reserved_volume, drop_inactive_reservation
from app.services.service_grace import local_terminal_reason, mark_service_active, mark_service_disabled

logger = logging.getLogger(__name__)


async def _sync_provider_usage(provider: str | None) -> None:
    from app.services.panel_snapshot import refresh_panel_snapshot
    from app.database.transaction_retry import run_snapshot_transaction
    async with SessionLocal() as session:
        providers = ('xui', 'mikrotik', 'pasarguard', 'nx', 'rebecca') if provider is None else (
            ('pasarguard', 'nx', 'rebecca') if provider == 'pasarguard' else (provider,))
        ids = list((await session.execute(select(ClientService.id, ClientService.server_id).join(Server, Server.id == ClientService.server_id)
            .where(Server.is_active.is_(True), Server.server_type.in_(providers))
            .where(or_(ClientService.client_username.is_(None), ~ClientService.client_username.like('deleted_%')))
            .order_by(ClientService.reseller_id.asc(), ClientService.id.asc()))).all())
    # One failed remote read per server per scan. Other servers are still
    # serviced; no service is marked missing or disabled on a read failure.
    failures = {}
    for service_id, server_id in ids:
        if server_id in failures:
            failures[server_id][2] += 1
            continue
        async def operation(session):
            svc = await session.get(ClientService, service_id)
            if svc and svc.server_id == server_id:
                from app.services.service_grace import is_auto_purge_service
                # Known ended services are rechecked only in the dedicated
                # eight-hour cleanup cycle; a manual disable is not terminal.
                if not svc.is_active and svc.disabled_at is not None and is_auto_purge_service(svc):
                    return None
                session.info.update(aggregate_snapshot_failures=True, background_usage_scan=True)
                server = await session.get(Server, server_id)
                if not server or not server.is_active or server.server_type not in providers:
                    return None
                await refresh_panel_snapshot(session, svc, server=server)
                failure = session.info.get('snapshot_read_failure')
                if failure:
                    return failure, server.server_type, session.info.get('snapshot_failure_suppressed', False)
        try:
            result = await run_snapshot_transaction(SessionLocal, operation, label=f'{provider}:{service_id}')
            if result:
                (failure, elapsed), kind, suppressed = result
                failures[server_id] = [failure, elapsed, 1, kind, service_id, suppressed]
        except Exception:
            logger.exception('Panel usage sync failed type=%s service_id=%s', provider, service_id)
    for server_id, (failure, elapsed, count, kind, first_service, suppressed) in failures.items():
        if not suppressed:
            logger.warning('Panel snapshot unavailable server_id=%s service_id=%s provider=%s elapsed_ms=%s affected_services=%s %s',
                           server_id, first_service, kind, elapsed, count, failure.fields())


async def sync_all_usage() -> None:
    """One coalescing background scan for every supported provider."""
    await _sync_provider_usage(None)


async def sync_mikrotik_usage() -> None:
    await _sync_provider_usage('mikrotik')


async def refresh_mikrotik_server(session, server: Server) -> tuple[bool, str]:
    """Refresh MikroTik / Custom router status metadata from /api/routers."""
    if not server or server.server_type != "mikrotik":
        return True, ""
    service = MikroTikService()
    try:
        routers = await service.routers(server)
    except Exception as exc:
        # A temporary connection/API failure is runtime health only. Never turn
        # off the administratively enabled server because the next scheduler run
        # would skip it forever.
        meta = dict(server.meta or {})
        meta.update({
            "router_online": False,
            "router_error": str(exc),
            "last_router_sync_at": datetime.utcnow().isoformat(timespec="seconds"),
        })
        meta.setdefault("admin_enabled", bool(server.is_active))
        server.meta = meta
        return False, str(exc)
    meta = dict(server.meta or {})
    router_name = str(meta.get("router_name") or server.username or "").strip()
    matched = None
    for row in routers:
        if str(row.get("name") or "").strip().lower() == router_name.lower():
            matched = row
            break
    matched = matched or (routers[0] if routers else {})
    if not matched:
        meta.update({
            "router_online": False,
            "router_error": "No router was returned by /api/routers",
            "routers_snapshot": routers,
            "last_router_sync_at": datetime.utcnow().isoformat(timespec="seconds"),
        })
        meta.setdefault("admin_enabled", bool(server.is_active))
        server.meta = meta
        return False, "No router was returned by /api/routers"
    if matched:
        meta.update({
            "custom_panel": True,
            "custom_panel_name": "MikroTik / Custom",
            "router_name": str(matched.get("name") or router_name).strip(),
            "router_host": matched.get("host") or "",
            "router_port": matched.get("port") or "",
            "router_online": service.router_is_online(matched, True),
            "router_identity": matched.get("identity") or "",
            "router_version": matched.get("version") or "",
            "router_uptime": matched.get("uptime") or "",
            "router_secrets": int(matched.get("secrets") or 0),
            "router_active": int(matched.get("active") or 0),
            "router_error": matched.get("error") or "",
            "routers_snapshot": routers,
            "last_router_sync_at": datetime.utcnow().isoformat(timespec="seconds"),
        })
        online = service.router_is_online(matched, True)
        meta["router_online"] = online
        meta.setdefault("admin_enabled", bool(server.is_active))
        if online:
            meta["last_router_success_at"] = datetime.utcnow().isoformat(timespec="seconds")
        server.username = str(matched.get("name") or router_name).strip()
        # server.is_active is an administrator switch. Router reachability is
        # stored separately in metadata and must never auto-disable the server.
        server.meta = meta
    return True, ""


def _inbound_summary(row: dict) -> dict:
    """Return a stable, UI-friendly inbound summary from a panel row."""
    try:
        iid = int(row.get("id"))
    except Exception:
        return {}
    if iid <= 0:
        return {}
    return {
        "id": iid,
        "remark": row.get("remark") or row.get("tag") or row.get("name") or f"Inbound {iid}",
        "protocol": row.get("protocol") or row.get("proto") or "",
        "enable": bool(row.get("enable", row.get("enabled", True))),
    }

def _clean_inbound_ids(value) -> list[int]:
    ids: list[int] = []
    items = list(value) if isinstance(value, (list, tuple, set)) else ([] if value is None else [value])
    for item in items:
        if isinstance(item, dict):
            item = item.get("id") or item.get("inbound_id") or item.get("inboundId")
        try:
            iid = int(item)
        except Exception:
            continue
        if iid > 0 and iid not in ids:
            ids.append(iid)
    return ids

async def refresh_server_inbounds(session, server: Server, *, force_plan_update: bool = True) -> tuple[bool, list[int], list[int], str]:
    if not server or server.server_type not in {"xui", "pasarguard", "nx", "rebecca"}:
        return True, [], [], ""
    old_ids = _clean_inbound_ids((server.meta or {}).get("inbound_ids") or [])
    probe = None
    try:
        if server.server_type in {'pasarguard','nx', 'rebecca'}:
            probe = await PasarGuardService().probe_server(server)
            ok = bool(probe.get('ok'))
            rows = list(probe.get('groups') or [])
        else:
            ok, rows = await XuiService().test_server(server)
    except Exception as exc:
        return False, old_ids, old_ids, str(exc)
    if not ok:
        if server.server_type in {'pasarguard','nx', 'rebecca'} and probe:
            missing = ', '.join(str(x) for x in (probe.get('missing') or []))
            return False, old_ids, old_ids, missing or "PasarGuard reseller permissions/group access are insufficient"
        return False, old_ids, old_ids, "Login/List groups failed" if server.server_type in {'pasarguard','nx', 'rebecca'} else "Login/List inbounds failed"
    if server.server_type in {'pasarguard','nx', 'rebecca'}:
        inbound_rows = [
            {"id": int(r.get("id")), "remark": r.get("name") or f"Group {r.get('id')}", "protocol": "group", "enable": True}
            for r in (rows or []) if isinstance(r, dict) and str(r.get("id") or "").isdigit()
        ]
    else:
        inbound_rows = [_inbound_summary(r) for r in (rows or []) if isinstance(r, dict)]
    inbound_rows = [r for r in inbound_rows if r.get("id")]
    new_ids = _clean_inbound_ids([r.get("id") for r in inbound_rows])
    active_new_ids = _clean_inbound_ids([
        r.get("id") for r in inbound_rows if r.get("enable") is not False
    ])
    if not active_new_ids:
        # Template-restricted PasarGuard roles can provision users without a
        # directly selectable group because the allowed template owns the group
        # configuration. Other PasarGuard roles must expose at least one usable
        # group through API, role.allowed_group_ids or manual D Bot fallback.
        if not (server.server_type in {'pasarguard','nx', 'rebecca'} and probe and (probe.get('access') or {}).get('require_template')):
            return False, old_ids, old_ids, "No active inbound/group was returned by panel"
    meta = dict(server.meta or {})
    if server.server_type in {'pasarguard','nx', 'rebecca'} and probe:
        meta.update(PasarGuardService().probe_meta(probe))
    old_rows = meta.get("inbounds") or []
    changed = old_ids != new_ids or old_rows != inbound_rows
    if changed:
        meta["inbound_ids"] = new_ids
        meta["inbounds"] = inbound_rows
        meta["last_inbound_sync_at"] = datetime.utcnow().isoformat(timespec="seconds")
    if changed or (server.server_type in {'pasarguard','nx', 'rebecca'} and probe):
        server.meta = meta
    scope = meta.get("scope")
    # Always refresh public customer plans tied to this server when the current
    # panel inbounds are known. This fixes plan edits where the server changes
    # but stale inbound IDs remain attached to the plan.
    if force_plan_update:
        plans = (await session.execute(select(Plan).where(Plan.server_id == server.id))).scalars().all()
        for plan in plans:
            if server.server_type not in {"xui", "pasarguard", "nx", "rebecca"}:
                continue
            mode = str((plan.meta or {}).get('inbound_mode') or 'automatic').strip().lower()
            # Automatic plans follow the live server list. Manual plans must keep
            # their administrator-selected inbound IDs and must never be
            # overwritten by a background server refresh.
            if mode != 'manual':
                plan.inbound_ids = active_new_ids
    if scope in {"reseller", "all"}:
        configs = (await session.execute(select(ResellerBuildConfig).where(ResellerBuildConfig.server_id == server.id))).scalars().all()
        for cfg in configs:
            cfg.inbound_ids = new_ids
    return True, old_ids, new_ids, ""

async def sync_all_servers() -> None:
    """Refresh active server metadata without serially blocking on slow panels.

    3x-ui v3.8.0 performs node/client fan-out concurrently. Mirror that model on
    the D Bot side: each server gets its own short-lived database session and a
    bounded number of panels are refreshed in parallel. One unreachable panel
    therefore does not delay every other server or hold the main sync session.
    """
    async with SessionLocal() as session:
        server_ids = list((await session.execute(
            select(Server.id).where(Server.is_active == True)
        )).scalars().all())

    if not server_ids:
        return

    semaphore = asyncio.Semaphore(max(int(getattr(settings, 'SERVER_SYNC_CONCURRENCY', 2) or 2), 1))

    async def _sync_one(server_id: int) -> tuple[int, str, bool, str]:
        async with semaphore:
            async with SessionLocal() as session:
                server = await session.get(Server, server_id)
                if not server or not server.is_active:
                    return server_id, 'missing', False, ''
                provider = server.server_type
                try:
                    if server.server_type == 'xui':
                        ok, old_ids, new_ids, err = await refresh_server_inbounds(session, server)
                        if ok:
                            meta = dict(server.meta or {})
                            meta['sanaei_target_version'] = SANAEI_TARGET_VERSION
                            meta['sanaei_api_profile'] = 'panel-api-v3'
                            # This is optional, sanitized, read-only diagnostics.
                            # A 3.13.0 panel/failed read is not an empty queue.
                            try:
                                meta['sanaei_pending_deletes'] = await XuiService().pending_delete_diagnostics(server)
                            except Exception:
                                meta['sanaei_pending_deletes'] = XuiService.unavailable_pending_deletes()
                            server.meta = meta
                            await session.commit()
                            if old_ids != new_ids:
                                logger.info(
                                    'Server inbound IDs refreshed server_id=%s old=%s new=%s',
                                    server.id, old_ids, new_ids,
                                )
                            return server_id, 'xui', True, ''
                        await session.rollback()
                        # Never present a stale clear queue as fresh if the
                        # server cannot be read; preserve other metadata.
                        server = await session.get(Server, server_id)
                        if server and server.server_type == 'xui':
                            meta = dict(server.meta or {})
                            meta['sanaei_pending_deletes'] = XuiService.unavailable_pending_deletes()
                            server.meta = meta
                            await session.commit()
                        return server_id, 'xui', False, err
                    if server.server_type == 'mikrotik':
                        ok, err = await refresh_mikrotik_server(session, server)
                        await session.commit()
                        return server_id, 'mikrotik', ok, err
                    if server.server_type in {'pasarguard','nx', 'rebecca'}:
                        ok, old_ids, new_ids, err = await refresh_server_inbounds(session, server)
                        await session.commit()
                        return server_id, provider, ok, err
                    return server_id, str(server.server_type or ''), True, ''
                except Exception as exc:
                    await session.rollback()
                    return server_id, str(provider or ''), False, str(exc)

    results = await asyncio.gather(*(_sync_one(server_id) for server_id in server_ids))
    verified=[sid for sid,provider,ok,_ in results if ok and provider in {'xui','mikrotik','pasarguard','nx','rebecca'}]
    if verified:
        try:
            from app.services.incident_store import resolve_servers
            await resolve_servers(SessionLocal,verified)
        except Exception:
            logger.debug('Diagnostic state update unavailable')
    for server_id, server_type, ok, err in results:
        if not ok and server_type != 'missing':
            # Report controlled metadata instead of API response text, which
            # can include account names, private URLs or credentials.
            failure = describe_read_failure(RuntimeError(str(err)))
            logger.warning('Server sync failed server_id=%s type=%s %s', server_id, server_type, failure.fields())


async def sync_pasarguard_usage() -> None:
    await _sync_provider_usage('pasarguard')
