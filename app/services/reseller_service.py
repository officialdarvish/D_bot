from __future__ import annotations
from datetime import datetime, timedelta
from sqlalchemy import select, func
from app.services.usage_counters import counter, effective_used, xui_counters, account_counters, logical_quota
from sqlalchemy.ext.asyncio import AsyncSession
from app.database.models import ResellerAccount, ResellerPackage, ResellerTopupRequest, ResellerAccessRequest, ClientService, User, Server, ResellerServiceActivity

GB = 1024 ** 3

def gb_to_bytes(value: float | int) -> int:
    from decimal import Decimal, InvalidOperation
    from app.services.traffic_units import gb_to_bytes as exact
    try: number=Decimal(str(value))
    except (InvalidOperation,ValueError,TypeError):
        raise ValueError('Invalid reseller volume.') from None
    if not number.is_finite(): raise ValueError('Invalid reseller volume.')
    result=exact(abs(number))
    if counter(result) is None: raise ValueError('Reseller volume exceeds limit.')
    return -result if number<0 else result

def bytes_to_gb(value: int | None) -> float:
    return round((value or 0) / GB, 2)

def days_left(expires_at) -> int:
    if not expires_at:
        return 0
    return max((expires_at.date() - datetime.utcnow().date()).days, 0)

def is_reseller_access_active(reseller: ResellerAccount | None) -> bool:
    if not reseller or not reseller.is_active:
        return False
    if reseller.expires_at and reseller.expires_at < datetime.utcnow():
        return False
    return True

def _is_deleted_service(service: ClientService | None) -> bool:
    if not service:
        return True
    name = str(service.client_username or '')
    return name.startswith('deleted_')

def _service_reserved_bytes(service: ClientService | None) -> int:
    if not service or _is_deleted_service(service) or not bool(service.is_active):
        return 0
    return allocated_reseller_volume(service)

def remaining_bytes(reseller: ResellerAccount) -> int:
    """Current sellable reseller volume.

    In the reseller inventory model, ``total_bytes`` is the live sellable pool.
    Creating a 10GB client subtracts 10GB from this pool immediately.  Deleting
    that client returns only the unused part back to this pool.  ``used_bytes``
    is display-only historical traffic and ``reserved_bytes`` is the active
    allocation total; neither should be subtracted again here.
    """
    return max(int(reseller.total_bytes or 0), 0)

async def reconcile_reseller_accounting(session: AsyncSession, reseller: ResellerAccount | None, *, force_used_rebuild: bool = False) -> dict | None:
    """Keep reseller counters consistent with the inventory accounting model.

    Total     = current sellable volume still available to create users.
    Reserved  = volume allocated to active reseller-created users.
    Used      = cumulative traffic consumed by reseller users; display-only.
    Remaining = same as Total, because Total is the live sellable pool.
    """
    if not reseller:
        return None
    await lock_reseller_accounting(session, reseller.id)
    services = (await session.execute(
        select(ClientService).where(ClientService.reseller_id == reseller.id)
    )).scalars().all()
    active_services = [svc for svc in services if bool(svc.is_active) and not _is_deleted_service(svc)]
    from app.services.reseller_billing import is_payg
    reserved = 0 if is_payg(reseller) else sum(_service_reserved_bytes(svc) for svc in active_services)
    used_floor = sum(
        max(int(getattr(svc, 'reseller_lifetime_used_bytes', 0) or 0), int(svc.used_bytes or 0))
        for svc in services
    )
    reseller.total_bytes = max(int(reseller.total_bytes or 0), 0)
    reseller.reserved_bytes = int(reserved)
    if force_used_rebuild:
        # Admin repair action: overwrite an accidentally edited aggregate with
        # the exact sum retained on every reseller-created service.
        reseller.used_bytes = int(used_floor)
    else:
        reseller.used_bytes = max(int(reseller.used_bytes or 0), int(used_floor))
    return {
        'total_users': len(active_services),
        'used_bytes': int(reseller.used_bytes or 0),
        'total_bytes': int(reseller.total_bytes or 0),
        'reserved_bytes': int(reseller.reserved_bytes or 0),
        'remaining_bytes': remaining_bytes(reseller),
        'days_left': days_left(reseller.expires_at),
    }

async def lock_reseller_accounting(session: AsyncSession, reseller_id) -> None:
    """Parent-before-child lock; pending service edits must not autoflush first."""
    if not reseller_id or not isinstance(session, AsyncSession):
        return
    transaction = session.sync_session.get_transaction()
    key = (transaction, int(reseller_id))
    held = session.info.setdefault('reseller_accounting_locks', set())
    if key in held:
        return
    with session.no_autoflush:
        await session.execute(select(ResellerAccount.id).where(
            ResellerAccount.id == reseller_id).with_for_update())
        existing=session.sync_session.identity_map.get(session.sync_session.identity_key(ResellerAccount,int(reseller_id)))
        if existing is not None and not session.is_modified(existing):
            await session.refresh(existing)
    held.add((session.sync_session.get_transaction(), int(reseller_id)))


async def apply_reseller_usage_delta(session: AsyncSession, service: ClientService, new_used_bytes: int, *, confirmed_reset=True) -> int:
    """Set service usage and add only positive traffic delta to reseller.used_bytes."""
    new_used = counter(new_used_bytes)
    if new_used is None:
        raise ValueError('Unverified traffic counter; accounting unchanged.')
    await lock_reseller_accounting(session, getattr(service, 'reseller_id', None))
    if isinstance(session, AsyncSession):
        await session.refresh(service, attribute_names=['used_bytes','reseller_lifetime_used_bytes','reseller_cycle_lifetime_baseline'], with_for_update=True)
    old_used = max(int(service.used_bytes or 0), 0)
    if getattr(service,'reseller_id',None) and new_used < old_used and not confirmed_reset:
        # A lower sample may be delayed/out of order. Never turn it into a
        # new billing cycle without an explicit confirmed reset.
        raise ValueError('Reseller counter decreased without a confirmed reset.')
    lifetime_used = max(int(getattr(service, 'reseller_lifetime_used_bytes', 0) or 0), old_used)
    if getattr(service, 'reseller_id', None) and getattr(service, 'reseller_cycle_lifetime_baseline', None) is None:
        legacy_consumed = max(0, old_used - int(getattr(service,'reseller_reserved_used_baseline',0) or 0))
        service.reseller_cycle_lifetime_baseline = max(0, lifetime_used - legacy_consumed)
    delta = new_used - old_used if new_used >= old_used else new_used
    service.used_bytes = new_used
    if getattr(service, 'reseller_id', None):
        service.reseller_lifetime_used_bytes = lifetime_used + delta
        if delta:
            reseller = await session.get(ResellerAccount, service.reseller_id)
            if reseller:
                reseller.used_bytes = int(reseller.used_bytes or 0) + delta
    # Persist the observation in this transaction before another refresh can
    # discard the dirty value and count the same bytes a second time.
    if isinstance(session, AsyncSession):
        await session.flush()
    return delta

def logical_reseller_usage(service, raw):
    value, offset = effective_used(raw, int(getattr(service, 'traffic_baseline_bytes', 0) or 0))
    if value is None:
        raise ValueError('Unverified traffic counter; accounting unchanged.')
    if getattr(service,'reseller_id',None) and value < int(service.used_bytes or 0):
        raise ValueError('Reseller counter decreased without a confirmed reset.')
    service.traffic_baseline_bytes = offset
    return value


def allocated_reseller_volume(service):
    if getattr(service, 'reseller_cycle_settled', False):
        return 0
    reserved = int(service.reseller_reserved_bytes or 0)
    # Legacy inactive clients have zero active reservation. Their cycle quota
    # excludes the carried-over usage already paid for.
    return max(0, reserved or (int(service.total_bytes or 0) -
                             int(getattr(service, 'reseller_reserved_used_baseline', 0) or 0)))


def unused_reseller_volume(service):
    allocated = allocated_reseller_volume(service)
    lifetime_start = getattr(service, 'reseller_cycle_lifetime_baseline', None)
    if lifetime_start is None:
        used = max(0, int(service.used_bytes or 0) - int(getattr(service,'reseller_reserved_used_baseline',0) or 0))
    else:
        lifetime = max(int(service.used_bytes or 0), int(getattr(service,'reseller_lifetime_used_bytes',0) or 0))
        used = max(0, lifetime - int(lifetime_start))
    return max(0, allocated - used)


def begin_reseller_cycle(service, allocation, *, used_baseline=0):
    service.reseller_reserved_bytes = allocation
    service.reseller_reserved_used_baseline = used_baseline
    service.reseller_cycle_lifetime_baseline = max(int(service.used_bytes or 0), int(getattr(service,'reseller_lifetime_used_bytes',0) or 0))
    service.reseller_cycle_settled = False


async def drop_inactive_reservation(session: AsyncSession, service: ClientService, reseller: ResellerAccount | None = None) -> int:
    """Remove an inactive service from Reserved without refunding Total.

    Inactivity/volume exhaustion only changes the active allocation counter.
    Sellable Total is credited only by explicit deletion or renewal settlement.
    """
    if not service or not getattr(service, 'reseller_id', None):
        return 0
    if service.disabled_reason=='mode_switch_manual':return 0
    await lock_reseller_accounting(session, service.reseller_id)
    if reseller is None:
        reseller = await session.get(ResellerAccount, service.reseller_id)
    if not reseller:
        return 0
    allocated = int(service.reseller_reserved_bytes or service.total_bytes or 0)
    reseller.reserved_bytes = max(int(reseller.reserved_bytes or 0) - allocated, 0)
    service.reseller_reserved_bytes = 0
    await reconcile_reseller_accounting(session, reseller)
    return allocated


async def release_reserved_volume(session: AsyncSession, service: ClientService, reseller: ResellerAccount | None = None, *, refresh=True, allow_tombstone=False) -> int:
    """Settle a reseller-created service and return only its unused volume.

    Example: a reseller creates a 10GB user, so 10GB is removed from the
    sellable pool.  If the user consumed 4GB before deletion/expiry, only 6GB
    returns to the reseller.  If the full 10GB was consumed, nothing returns.
    Historical traffic remains in reseller.used_bytes for display/reporting.
    """
    if not service.reseller_id or (_is_deleted_service(service) and not allow_tombstone):
        return 0
    await lock_reseller_accounting(session, service.reseller_id)
    if isinstance(session, AsyncSession):
        await session.refresh(service, attribute_names=['reseller_cycle_settled'], with_for_update=True)
    if service.reseller_cycle_settled:
        return 0
    if reseller is None:
        reseller = await session.get(ResellerAccount, service.reseller_id)
    if not reseller:
        return 0

    # Compatibility callers requesting a refresh must fail closed on missing
    # or unverified data. Actual deletion uses the durable freeze/read path.
    if refresh:
        if await sync_reseller_service_panel_snapshot(session, service, strict_server=True) is not True:
            raise ValueError('Final reseller usage is not verified; settlement unchanged.')

    from app.services.reseller_billing import is_payg, settle
    if is_payg(reseller):
        reseller = await session.get(ResellerAccount, reseller.id, with_for_update=True, populate_existing=True)
        await settle(session, reseller)
        service.reseller_reserved_bytes = 0
        service.reseller_cycle_settled = True
        return 0

    allocated = allocated_reseller_volume(service)
    if allocated <= 0:
        service.reseller_cycle_settled = True
        await reconcile_reseller_accounting(session, reseller)
        return 0
    unused = unused_reseller_volume(service)

    reseller.total_bytes = max(int(reseller.total_bytes or 0), 0) + unused
    reseller.reserved_bytes = max(int(reseller.reserved_bytes or 0) - allocated, 0)
    service.reseller_reserved_bytes = 0
    service.reseller_cycle_settled = True
    await reconcile_reseller_accounting(session, reseller)
    return unused


def _service_identifier_candidates(service: ClientService | None) -> list[str]:
    values: list[str] = []
    if not service:
        return values
    for raw in (
        getattr(service, 'xui_email', None),
        getattr(service, 'client_username', None),
        getattr(service, 'xui_uuid', None),
        getattr(service, 'sub_link', None),
    ):
        text = str(raw or '').strip()
        if not text:
            continue
        if text not in values:
            values.append(text)
        if text.startswith(('http://', 'https://')):
            token = text.rstrip('/').split('/')[-1].strip()
            if token and token not in values:
                values.append(token)
    return values


def _server_is_reseller_like(server: Server | None) -> bool:
    if not server:
        return False
    meta = getattr(server, 'meta', None) or {}
    scope = meta.get('scope')
    return scope in {'reseller', 'all', 'reseller_deleted'}


async def _candidate_servers_for_reseller_service(session: AsyncSession, service: ClientService) -> list[Server]:
    """Return server records that may still contain a reseller-created client.

    Existing reseller users must not disappear from the DB/UI simply because a
    server was edited, refreshed, detached, or archived.  The service row itself
    is the source of truth for ownership; panel lookups are used only to repair
    the server link and update live usage.
    """
    candidates: list[Server] = []
    seen: set[int] = set()
    if getattr(service, 'server_id', None):
        current = await session.get(Server, service.server_id)
        if current:
            candidates.append(current)
            seen.add(current.id)
    rows = (await session.execute(select(Server).order_by(Server.id.desc()))).scalars().all()
    for server in rows:
        if server.id in seen:
            continue
        if not _server_is_reseller_like(server):
            continue
        candidates.append(server)
        seen.add(server.id)
    return candidates


async def sync_reseller_service_panel_snapshot(session: AsyncSession, service: ClientService, *, strict_server=False) -> bool | None:
    """Find a reseller-created user on the panel by its saved username and repair DB fields.

    This is intentionally conservative: it never deletes or hides a DB record.
    It only attaches the service to the server where the username is found and
    refreshes usage/expiry/link fields.  This keeps reseller services visible
    after server edits or archived/deleted server records.
    """
    if not service or not getattr(service, 'reseller_id', None):
        return None
    identifiers = _service_identifier_candidates(service)
    if not identifiers:
        return None

    # Local imports avoid making the reseller accounting module part of the
    # bot/API import graph at startup.
    from app.services.xui_service import XuiService
    from app.services.mikrotik_service import MikroTikService

    for server in await _candidate_servers_for_reseller_service(session, service):
        if strict_server and server.id != service.server_id: continue
        try:
            if server.server_type == 'xui':
                found = await XuiService().find_client_by_identifiers(server, *identifiers)
                if not found:
                    continue
                client = found.get('client') or {}
                traffic = found.get('traffic') or {}
                raw_used, total = xui_counters(found)
                if raw_used is None or total is None:
                    continue
                panel_email = str(client.get('email') or service.xui_email or service.client_username or '').strip()
                if panel_email:
                    service.xui_email = panel_email
                if not service.client_username and panel_email:
                    service.client_username = panel_email
                service.server_id = server.id
                inbound_ids = found.get('inbound_ids') or []
                if inbound_ids:
                    service.inbound_ids = inbound_ids
                sub_id = client.get('subId') or client.get('sub_id') or traffic.get('subId') or traffic.get('sub_id')
                if sub_id:
                    service.sub_link = XuiService().build_subscription_link(server, str(sub_id), panel_email or service.client_username)
                uuid_val = client.get('uuid') or client.get('id') or client.get('password') or client.get('auth')
                if uuid_val and not str(uuid_val).isdigit():
                    service.xui_uuid = str(uuid_val)
                await apply_reseller_usage_delta(session, service, logical_reseller_usage(service, raw_used), confirmed_reset=False)
                total = logical_quota(total, service.traffic_baseline_bytes)
                if total is not None:
                    service.total_bytes = total
                if 'enable' in client:
                    service.is_active = bool(client.get('enable'))
                await session.flush()
                return True
            if server.server_type in {'pasarguard','nx','rebecca'} and server.id == service.server_id:
                from app.services.pasarguard_service import PasarGuardService
                found = await PasarGuardService().get_user(server, service.xui_email or service.client_username)
                if not found: continue
                raw_used, total = account_counters(found)
                if raw_used is None or total is None: continue
                await apply_reseller_usage_delta(session, service, logical_reseller_usage(service, raw_used), confirmed_reset=False)
                total = logical_quota(total,service.traffic_baseline_bytes)
                if total is not None: service.total_bytes = total
                await session.flush()
                return True
            if server.server_type == 'mikrotik':
                for ident in identifiers:
                    found = await MikroTikService().get_user(server, ident)
                    if not found:
                        continue
                    service.server_id = server.id
                    service.xui_email = str(found.get('username') or ident).strip() or service.xui_email
                    if not service.client_username:
                        service.client_username = service.xui_email
                    baseline = int(getattr(service, 'traffic_baseline_bytes', 0) or 0)
                    used = MikroTikService.logical_used_bytes(found, baseline)
                    total = MikroTikService.logical_total_bytes(found, baseline)
                    if used is None or total is None:
                        continue
                    await apply_reseller_usage_delta(session, service, used, confirmed_reset=False)
                    service.total_bytes = total
                    service.is_active = not bool(found.get('disabled') or found.get('expired'))
                    await session.flush()
                    return True
        except Exception:
            continue
    return False


async def repair_reseller_services_from_panels(session: AsyncSession, reseller: ResellerAccount | None) -> int:
    """Repair missing/stale server links for a reseller before rendering lists."""
    if not reseller:
        return 0
    services = (await session.execute(
        select(ClientService).where(ClientService.reseller_id == reseller.id)
    )).scalars().all()
    repaired = 0
    for service in services:
        if _is_deleted_service(service):
            continue
        needs_repair = not getattr(service, 'server_id', None)
        if not needs_repair and getattr(service, 'server_id', None):
            srv = await session.get(Server, service.server_id)
            needs_repair = srv is None
        if needs_repair:
            ok = await sync_reseller_service_panel_snapshot(session, service)
            if ok:
                repaired += 1
    return repaired

async def get_user_reseller(session: AsyncSession, telegram_id: int) -> tuple[User | None, ResellerAccount | None]:
    user = (await session.execute(select(User).where(User.telegram_id == telegram_id))).scalar_one_or_none()
    if not user:
        return None, None
    reseller = (await session.execute(select(ResellerAccount).where(ResellerAccount.user_id == user.id))).scalar_one_or_none()
    return user, reseller

async def get_reseller_access_request(session: AsyncSession, user_id: int) -> ResellerAccessRequest | None:
    return (await session.execute(select(ResellerAccessRequest).where(ResellerAccessRequest.user_id == user_id))).scalar_one_or_none()

async def create_reseller_access_request(session: AsyncSession, user_id: int) -> ResellerAccessRequest:
    req = await get_reseller_access_request(session, user_id)
    if req:
        if req.status == 'rejected':
            req.status = 'pending'
            req.reviewed_by = None
            req.reviewed_at = None
            req.created_at = datetime.utcnow()
        await session.flush()
        return req
    req = ResellerAccessRequest(user_id=user_id, status='pending')
    session.add(req)
    await session.flush()
    return req

async def approve_reseller_access(session: AsyncSession, request: ResellerAccessRequest, reviewer_telegram_id: int | None = None) -> ResellerAccount:
    request.status = 'approved'
    request.reviewed_by = reviewer_telegram_id
    request.reviewed_at = datetime.utcnow()
    reseller = await ensure_reseller_for_user(session, request.user_id, None, 0)
    reseller.is_active = True
    if reseller.expires_at and reseller.expires_at < datetime.utcnow():
        reseller.expires_at = None
    await session.flush()
    return reseller

async def reject_reseller_access(session: AsyncSession, request: ResellerAccessRequest, reviewer_telegram_id: int | None = None) -> None:
    request.status = 'rejected'
    request.reviewed_by = reviewer_telegram_id
    request.reviewed_at = datetime.utcnow()
    await session.flush()

async def ensure_reseller_for_user(session: AsyncSession, user_id: int, server_id: int | None, validity_days: int = 365) -> ResellerAccount:
    reseller = (await session.execute(select(ResellerAccount).where(ResellerAccount.user_id == user_id))).scalar_one_or_none()
    if reseller:
        if server_id and not reseller.server_id:
            reseller.server_id = server_id
        await reconcile_reseller_accounting(session, reseller)
        return reseller
    reseller = ResellerAccount(user_id=user_id, server_id=server_id, total_bytes=0, used_bytes=0, reserved_bytes=0, expires_at=(datetime.utcnow() + timedelta(days=validity_days) if validity_days else None), is_active=True)
    session.add(reseller)
    await session.flush()
    return reseller

def reseller_package_server_ids(account):
    return [int(x) for x in (account.allowed_server_ids or ([account.server_id] if account.server_id else [])) if str(x).isdigit() and int(x)>0]


def package_inbound_policy(package):
    meta = (package.meta if package else None) or {}
    ids = list(dict.fromkeys(int(x) for x in meta.get('inbound_ids', []) if str(x).isdigit() and int(x)>0))
    return {'mode': 'manual' if meta.get('inbound_mode')=='manual' else 'automatic', 'inbound_ids': ids}


def apply_package_inbound_policy(account, server_id, policy):
    """Package purchases may restrict access, never widen an admin restriction."""
    if not server_id or policy.get('mode')!='manual': return
    ids = list(policy.get('inbound_ids') or [])
    mapping = dict(account.inbound_policies or {})
    previous = mapping.get(str(server_id)) or {}
    if not previous and server_id==account.server_id and account.inbound_mode=='manual':
        previous={'mode':'manual','inbound_ids':account.inbound_ids or []}
    if previous.get('mode')=='manual': ids=[x for x in ids if x in previous.get('inbound_ids', [])]
    mapping[str(server_id)]={**previous,'mode':'manual','inbound_ids':ids}
    account.inbound_policies=mapping
    if server_id==account.server_id:account.inbound_mode='manual';account.inbound_ids=ids


async def apply_package(
    session: AsyncSession,
    request: ResellerTopupRequest,
    *,
    source: str = 'reseller_topup',
    actor_telegram_id: int | None = None,
) -> ResellerAccount:
    """Apply a reseller quota package exactly once and record the recharge.

    ``ResellerTopupRequest.status`` plus the unique activity event make repeated
    approval callbacks idempotent, so a double-click cannot recharge the quota
    twice.
    """
    pkg = await session.get(ResellerPackage, request.package_id)
    reseller = await ensure_reseller_for_user(session, request.user_id, pkg.server_id if pkg else None, pkg.reseller_validity_days if pkg else 365)

    # A second approval callback must never add the same package again.
    if str(request.status or '').lower() == 'approved':
        await reconcile_reseller_accounting(session, reseller)
        return reseller

    before_total = int(reseller.total_bytes or 0)
    added_bytes = int(request.volume_bytes or 0)
    reseller.total_bytes = before_total + added_bytes
    if pkg and pkg.server_id:
        if reseller.server_id and reseller.server_id != pkg.server_id:
            # Preserve a legacy primary-server restriction before switching the
            # selected recharge server; never copy its IDs or group to another panel.
            policies=dict(reseller.inbound_policies or {})
            if str(reseller.server_id) not in policies and reseller.inbound_mode=='manual':
                policies[str(reseller.server_id)]={'mode':'manual','inbound_ids':list(reseller.inbound_ids or [])}
            reseller.inbound_policies=policies
            reseller.group_name = ''
            target_policy=policies.get(str(pkg.server_id),{})
            reseller.inbound_mode=target_policy.get('mode','automatic')
            reseller.inbound_ids=list(target_policy.get('inbound_ids',[]))
        reseller.server_id = pkg.server_id
    if pkg: apply_package_inbound_policy(reseller, pkg.server_id, package_inbound_policy(pkg))
    now = datetime.utcnow()
    add_days = pkg.reseller_validity_days if pkg else 365
    base = reseller.expires_at if reseller.expires_at and reseller.expires_at > now else now
    reseller.expires_at = base + timedelta(days=add_days)
    reseller.is_active = True
    request.reseller_id = reseller.id
    request.status = 'approved'
    await reconcile_reseller_accounting(session, reseller)

    event_key = f'topup:{request.id}' if request.id else None
    existing = None
    if event_key:
        existing = (await session.execute(
            select(ResellerServiceActivity).where(ResellerServiceActivity.event_key == event_key)
        )).scalar_one_or_none()
    if not existing:
        user = await session.get(User, request.user_id)
        username = (
            (getattr(user, 'username', None) if user else None)
            or (getattr(user, 'full_name', None) if user else None)
            or (str(getattr(user, 'telegram_id', '')) if user else '')
            or '-'
        )
        after_total = int(reseller.total_bytes or 0)
        session.add(ResellerServiceActivity(
            reseller_id=reseller.id,
            service_id=None,
            server_id=(pkg.server_id if pkg and pkg.server_id else reseller.server_id),
            action='topup',
            event_key=event_key or f'topup:pending:{request.user_id}:{now.strftime("%Y%m%d%H%M%S%f")}',
            username=username,
            volume_bytes=added_bytes,
            previous_volume_bytes=before_total,
            duration_days=int(add_days or 0),
            expires_at=reseller.expires_at,
            meta={
                'source': source,
                'request_id': request.id,
                'package_id': request.package_id,
                'package_title': pkg.title if pkg else None,
                'actor_telegram_id': actor_telegram_id,
                'added_bytes': added_bytes,
                'deducted_bytes': 0,
                'quota_before_bytes': before_total,
                'quota_after_bytes': after_total,
                'quota_remaining_after_bytes': after_total,
                'quota_delta_bytes': after_total - before_total,
                'quota_snapshot_version': 2,
            },
            created_at=now,
        ))
    await session.flush()
    return reseller

async def reserve_volume_for_service(session: AsyncSession, reseller: ResellerAccount, bytes_amount: int) -> None:
    """Spend reseller sellable volume and reserve it for a new/updated service."""
    if bytes_amount <= 0:
        raise ValueError('حجم باید بیشتر از صفر باشد.')
    from app.services.reseller_billing import is_payg
    if is_payg(reseller):
        if int(reseller.wallet_balance_irt or 0) <= 0:
            raise ValueError('کیف پول نمایندگی اعتبار کافی ندارد.')
        return
    await reconcile_reseller_accounting(session, reseller)
    available = remaining_bytes(reseller)
    if available < bytes_amount:
        raise ValueError('حجم باقی‌مانده نمایندگی کافی نیست.')
    reseller.total_bytes = max(int(reseller.total_bytes or 0) - int(bytes_amount or 0), 0)
    reseller.reserved_bytes = int(reseller.reserved_bytes or 0) + int(bytes_amount or 0)
    await session.flush()

async def refund_unused_volume(session: AsyncSession, service: ClientService, reseller: ResellerAccount | None = None, *, refresh=True) -> int:
    # Backward-compatible name used by existing handlers.
    return await release_reserved_volume(session, service, reseller, refresh=refresh)

async def reseller_stats(session: AsyncSession, reseller: ResellerAccount) -> dict:
    stats = await reconcile_reseller_accounting(session, reseller)
    if stats is None:
        return {
            'total_users': 0,
            'used_bytes': 0,
            'total_bytes': 0,
            'reserved_bytes': 0,
            'remaining_bytes': 0,
            'days_left': 0,
        }
    return stats
