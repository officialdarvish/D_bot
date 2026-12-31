from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup
from sqlalchemy import and_, delete, func, or_, select, update

from app.database.models import (
    ClientService,
    Order,
    Server,
    Setting,
    ServiceDeletionTask,
    ServiceConversion, ResellerAccount, ResellerServiceActivity,
    TestAccountUsage,
    User,
)
from app.database.session import SessionLocal
from app.database.transaction_retry import run_snapshot_transaction
from app.services.mikrotik_service import MikroTikService
from app.services.pasarguard_service import PasarGuardService
from app.services.reseller_service import (
    apply_reseller_usage_delta,
    drop_inactive_reservation,
    reconcile_reseller_accounting,
    release_reserved_volume,
    sync_reseller_service_panel_snapshot, lock_reseller_accounting,
)
from app.services.service_deletion_audit import (
    build_service_deletion_snapshot,
    notify_admins_service_deletion,
)
from app.services.service_grace import (
    AUTO_PURGE_DISABLED_REASONS,
    SERVICE_RENEWAL_GRACE,
    grace_deadline,
    is_auto_purge_service,
    is_tombstone,
    local_terminal_reason,
    mark_service_active,
    mark_service_disabled,
)
from app.services.panel_snapshot import verified_panel_snapshot, apply_panel_expiry
from app.services.xui_service import XuiService

logger = logging.getLogger(__name__)

TEST_ACCOUNT_PURGE_AFTER = timedelta(hours=6)
TASK_BATCH_SIZE = 50
SERVICE_SCAN_BATCH_SIZE = 500
CLEANUP_SCAN_INTERVAL = timedelta(hours=8)
CLEANUP_NEXT_DUE_KEY = 'service_cleanup_next_due_utc'

_PENDING_TASK_STATUSES = ('pending', 'retry')
_AUTOMATIC_REASONS = frozenset(AUTO_PURGE_DISABLED_REASONS)
_EXPLICIT_REASONS = frozenset(('user_delete', 'reseller_delete', 'converted'))


def _automatic_deadline(svc, now, is_test):
    if is_test:
        return svc.expires_at + TEST_ACCOUNT_PURGE_AFTER if svc.expires_at else None
    return grace_deadline(svc, now)


def _automatic_task(task):
    # All documented explicit intents use these three reasons. Unknown/old
    # tasks are held to automatic deadline checks, not treated as consent to
    # bypass the grace period.
    return task.reason not in _EXPLICIT_REASONS


def _automatic_task_filter():
    return or_(ServiceDeletionTask.reason.is_(None),
               ~ServiceDeletionTask.reason.in_(_EXPLICIT_REASONS))


async def _has_pending_explicit_deletion(session, service_id):
    return bool(await session.scalar(select(ServiceDeletionTask.id).where(
        ServiceDeletionTask.source_service_id == service_id,
        ServiceDeletionTask.status.in_(_PENDING_TASK_STATUSES),
        ServiceDeletionTask.reason.in_(_EXPLICIT_REASONS)).limit(1)))


def _no_open_conversion():
    return ~select(ServiceConversion.id).where(
        ServiceConversion.source_service_id == ClientService.id,
        ServiceConversion.status.in_(('reserved', 'retry_check', 'needs_review', 'failed', 'error', 'review_archived')),
    ).exists()




def retry_delay(attempt_count: int) -> timedelta:
    """Return a bounded retry delay for temporary panel failures."""
    delays_minutes = (5, 15, 30, 60, 180, 360, 720)
    index = min(max(int(attempt_count or 1) - 1, 0), len(delays_minutes) - 1)
    return timedelta(minutes=delays_minutes[index])


def _panel_missing(exc: Exception) -> bool:
    from app.services.panel_presence import is_confirmed_missing
    return is_confirmed_missing(exc)


def _task_identifiers(
    svc: ClientService,
    *,
    is_test: bool,
    deletion_snapshot: dict | None = None,
) -> dict:
    return {
        'client_username': svc.client_username,
        'xui_email': svc.xui_email,
        'xui_uuid': svc.xui_uuid,
        'sub_link': svc.sub_link,
        'inbound_ids': list(svc.inbound_ids or []),
        'is_reseller_service': bool(getattr(svc, 'reseller_id', None)),
        'is_test_service': bool(is_test or (deletion_snapshot or {}).get('is_test_service')),
        'deletion_snapshot': dict(deletion_snapshot or {}),
    }


async def enqueue_service_deletion(
    session,
    svc: ClientService,
    *,
    now: datetime | None = None,
    reason: str | None = None,
    is_test: bool = False,
    deletion_snapshot: dict | None = None,
    reseller_volume_released: bool = False,
) -> ServiceDeletionTask:
    """Remove a due service locally and persist its panel deletion request.

    Local removal is deliberately not blocked by an unavailable panel. The
    task keeps the upstream identifiers and is retried by the cleanup worker.
    """
    now = now or datetime.utcnow()
    source_service_id = int(svc.id)
    server = await session.get(Server, svc.server_id) if svc.server_id else None
    resolved_reason = reason or local_terminal_reason(svc, now) or svc.disabled_reason or 'expired'
    if deletion_snapshot is None:
        deletion_snapshot = await build_service_deletion_snapshot(
            session,
            svc,
            server=server,
            source='automatic_72h',
            reason=resolved_reason,
            deleted_at=now,
        )

    if resolved_reason in _AUTOMATIC_REASONS:
        # Keep the verified deadline with the durable task. A later retry
        # must not silently shorten the grace period of a restored service.
        is_test = bool(is_test or deletion_snapshot.get('is_test_service'))
        deadline = _automatic_deadline(svc, now, is_test)
        if not is_auto_purge_service(svc, now) or svc.is_active or not deadline or deadline > now:
            raise ValueError('Automatic cleanup is not yet due.')
        deletion_snapshot = {**deletion_snapshot, 'automatic_deadline_at': deadline.isoformat(),
                             'traffic_baseline_bytes': int(svc.traffic_baseline_bytes or 0),
                             'is_test_service': is_test}

    task = (await session.execute(
        select(ServiceDeletionTask)
        .where(ServiceDeletionTask.source_service_id == source_service_id)
        .limit(1)
    )).scalar_one_or_none()

    original_username = svc.client_username or svc.xui_email or f'#{source_service_id}'
    if (task is not None and task.status in _PENDING_TASK_STATUSES and
            task.reason in _EXPLICIT_REASONS and resolved_reason in _AUTOMATIC_REASONS):
        raise ValueError('Existing explicit deletion intent must be reconciled, not replaced.')
    if task is None:
        task = ServiceDeletionTask(
            source_service_id=source_service_id,
            user_id=svc.user_id,
            server_id=svc.server_id,
            server_type=(server.server_type if server else ''),
            username=original_username[:150],
            identifiers=_task_identifiers(svc, is_test=is_test, deletion_snapshot=deletion_snapshot),
            reason=resolved_reason[:32],
            status='pending',
            attempt_count=0,
            next_attempt_at=now,
            created_at=now,
        )
        session.add(task)
        await session.flush()
    else:
        # Defensive recovery for restored/partially rolled-back databases: if a
        # live service row exists again, refresh the snapshot and make sure the
        # cleanup task is actionable rather than trusting stale completion data.
        task.user_id = svc.user_id
        task.server_id = svc.server_id
        task.server_type = server.server_type if server else task.server_type
        task.username = original_username[:150]
        task.identifiers = _task_identifiers(svc, is_test=is_test, deletion_snapshot=deletion_snapshot)
        task.reason = resolved_reason[:32]
        task.admin_notified_at = None
        if task.status == 'completed':
            task.status = 'pending'
            task.completed_at = None
            task.notified_at = None
            task.next_attempt_at = now

    # Accounting/history rows remain, but no longer point at a service that is
    # outside its renewal window.
    await session.execute(update(Order).where(Order.service_id == source_service_id).values(service_id=None))
    await session.execute(
        update(TestAccountUsage)
        .where(TestAccountUsage.service_id == source_service_id)
        .values(service_id=None)
    )

    if getattr(svc, 'reseller_id', None):
        # Reseller activity/accounting screens rely on the historical row, so
        # keep a non-visible tombstone while releasing any reserved inventory.
        if not reseller_volume_released:
            ids = dict(task.identifiers or {})
            snapshot = dict(ids.get('deletion_snapshot') or {})
            snapshot['reseller_refund_state'] = 'pending'
            account = await session.get(ResellerAccount, svc.reseller_id)
            if account:
                snapshot['reseller_billing_mode'] = account.billing_mode
            ids['deletion_snapshot'] = snapshot
            task.identifiers = ids
        svc.is_active = False
        svc.disabled_reason = 'purge_queued'
        svc.disabled_at = svc.disabled_at or now
        if not is_tombstone(svc):
            svc.client_username = f'deleted_{source_service_id}_{original_username}'[:150]
        account = await session.get(ResellerAccount, svc.reseller_id)
        if account:
            # Reserved reflects active services only; the deducted sellable
            # inventory remains held until the separate verified settlement.
            await reconcile_reseller_accounting(session, account)
    else:
        # Public/test services can be fully removed. The queue now owns all
        # identifiers needed for eventual deletion from the upstream panel.
        await session.delete(svc)

    return task


async def record_completed_service_deletion(
    session,
    svc: ClientService,
    *,
    now: datetime | None = None,
    reason: str,
    deletion_snapshot: dict,
    panel_status: str = 'deleted',
) -> ServiceDeletionTask:
    """Persist a completed deletion as a durable admin-audit event.

    Successful direct panel deletions do not need retry processing, but keeping
    a completed queue row guarantees that a temporary Telegram outage cannot
    make the manager report disappear.
    """
    now = now or datetime.utcnow()
    source_service_id = int(svc.id)
    server = await session.get(Server, svc.server_id) if svc.server_id else None
    snapshot = dict(deletion_snapshot or {})
    snapshot['panel_status'] = panel_status

    task = (await session.execute(
        select(ServiceDeletionTask)
        .where(ServiceDeletionTask.source_service_id == source_service_id)
        .limit(1)
    )).scalar_one_or_none()
    original_username = svc.client_username or svc.xui_email or f'#{source_service_id}'
    identifiers = _task_identifiers(svc, is_test=False, deletion_snapshot=snapshot)

    if task is None:
        task = ServiceDeletionTask(
            source_service_id=source_service_id,
            user_id=svc.user_id,
            server_id=svc.server_id,
            server_type=(server.server_type if server else ''),
            username=original_username[:150],
            identifiers=identifiers,
            reason=(reason or 'user_delete')[:32],
            status='completed',
            attempt_count=1,
            next_attempt_at=now,
            last_attempt_at=now,
            completed_at=now,
            admin_notified_at=None,
            created_at=now,
        )
        session.add(task)
        await session.flush()
    else:
        task.user_id = svc.user_id
        task.server_id = svc.server_id
        task.server_type = server.server_type if server else task.server_type
        task.username = original_username[:150]
        task.identifiers = identifiers
        task.reason = (reason or 'user_delete')[:32]
        task.status = 'completed'
        task.attempt_count = max(int(task.attempt_count or 0), 1)
        task.next_attempt_at = now
        task.last_attempt_at = now
        task.last_error = None
        task.completed_at = now
        task.admin_notified_at = None
    return task


async def _task_admin_snapshot(session, task: ServiceDeletionTask) -> dict:
    identifiers = dict(task.identifiers or {})
    snapshot = dict(identifiers.get('deletion_snapshot') or {})
    if snapshot:
        snapshot['is_test_service'] = bool(snapshot.get('is_test_service') or identifiers.get('is_test_service'))
        return snapshot

    # Backward-compatible fallback for deletion tasks created before detailed
    # admin audit snapshots were introduced.
    user = await session.get(User, task.user_id) if task.user_id else None
    server = await session.get(Server, task.server_id) if task.server_id else None
    return {
        'service_id': task.source_service_id,
        'owner_telegram_id': user.telegram_id if user else None,
        'owner_username': user.username if user else None,
        'owner_full_name': user.full_name if user else None,
        'actor_telegram_id': None,
        'actor_username': None,
        'actor_full_name': None,
        'deletion_source': 'automatic_72h' if task.reason not in ('user_delete', 'reseller_delete') else (
            'reseller_manual' if task.reason == 'reseller_delete' else 'user_manual'
        ),
        'deletion_reason': task.reason,
        'client_username': task.username,
        'panel_username': identifiers.get('xui_email') or identifiers.get('client_username') or task.username,
        'server_name': server.name if server else '-',
        'server_type': task.server_type or (server.server_type if server else '-'),
        'plan_title': '-',
        'total_bytes': 0,
        'used_bytes': 0,
        'remaining_bytes': 0,
        'created_at': None,
        'expires_at': None,
        'deleted_at': task.created_at.isoformat() if task.created_at else None,
        'is_test_service': bool(identifiers.get('is_test_service')),
    }


async def notify_service_deletion_task_admin(
    bot,
    *,
    task_id: int | None = None,
    limit: int = TASK_BATCH_SIZE,
) -> int:
    """Send durable admin reports for queued/automatic deletions.

    A successful report is timestamped on the queue row, so scheduler retries
    Telegram delivery without creating duplicate reports on normal runs.
    """
    if bot is None:
        return 0

    async with SessionLocal() as session:
        query = select(ServiceDeletionTask.id).where(ServiceDeletionTask.admin_notified_at.is_(None))
        if task_id is not None:
            query = query.where(ServiceDeletionTask.id == int(task_id))
        task_ids = list((await session.execute(
            query.order_by(ServiceDeletionTask.id.asc()).limit(max(int(limit or 0), 0))
        )).scalars().all())

    sent = 0
    for current_task_id in task_ids:
        async with SessionLocal() as session:
            task = (await session.execute(
                select(ServiceDeletionTask)
                .where(
                    ServiceDeletionTask.id == int(current_task_id),
                    ServiceDeletionTask.admin_notified_at.is_(None),
                )
                .with_for_update(skip_locked=True)
                .limit(1)
            )).scalar_one_or_none()
            if task is None:
                continue

            snapshot = await _task_admin_snapshot(session, task)
            panel_status = snapshot.get('panel_status') or ('deleted' if task.status == 'completed' else 'queued')
            delivered = await notify_admins_service_deletion(
                bot,
                snapshot,
                panel_status=panel_status,
                task_id=task.id,
            )
            if delivered:
                task.admin_notified_at = datetime.utcnow()
                sent += 1
            await session.commit()
    return sent


async def _delete_task_from_panel(session, task: ServiceDeletionTask) -> tuple[bool, str | None]:
    server = await session.get(Server, task.server_id) if task.server_id else None
    if not server:
        return False, 'Server record is unavailable; panel deletion will be retried.'

    identifiers = dict(task.identifiers or {})
    server_type = str(task.server_type or server.server_type or '').lower()
    try:
        if server_type == 'xui':
            await XuiService().delete_client(
                server,
                identifiers.get('xui_email'),
                identifiers.get('client_username'),
                identifiers.get('xui_uuid'),
                identifiers.get('sub_link'),
            )
        elif server_type in {'pasarguard','nx', 'rebecca'}:
            username = identifiers.get('xui_email') or identifiers.get('client_username') or task.username
            if not username:
                return False, 'No PasarGuard username was stored for deletion.'
            await PasarGuardService().delete_user(server, username)
        elif server_type in ('mikrotik', 'openvpn', 'l2tp'):
            username = identifiers.get('xui_email') or identifiers.get('client_username') or task.username
            if not username:
                return False, 'No MikroTik/OpenVPN username was stored for deletion.'
            await MikroTikService().delete_user(server, username)
        else:
            return False, f'Unsupported server type for deletion: {server_type or "unknown"}'
        return True, None
    except Exception as exc:
        if _panel_missing(exc):
            # The desired end state is already true, so the task is complete.
            return True, None
        return False, str(exc)


async def _notify_completed_task(bot, session, task: ServiceDeletionTask, now: datetime) -> None:
    if bot is None or task.notified_at is not None:
        return
    identifiers = dict(task.identifiers or {})
    if identifiers.get('is_test_service') or task.reason == 'converted':
        # Conversion already notifies the customer of the replacement service.
        # An unrelated expired-service deletion message would be misleading.
        task.notified_at = now
        return
    user = await session.get(User, task.user_id) if task.user_id else None
    if not user:
        task.notified_at = now
        return
    try:
        if task.reason in ('user_delete', 'reseller_delete'):
            text = (
                '✅ پاک‌سازی کانفیگ از پنل تکمیل شد.\n\n'
                f'👤 کانفیگ: {task.username or "-"}\n'
                'این کانفیگ قبلاً از ربات حذف شده بود و اکنون حذف آن از پنل نیز با موفقیت انجام شد.'
            )
        else:
            text = (
                '🗑 کانفیگ منقضی‌شده شما پس از پایان مهلت ۷۲ ساعته حذف شد.\n\n'
                f'👤 کانفیگ: {task.username or "-"}\n'
                '✅ از بخش کانفیگ‌های ربات حذف شد.\n'
                '✅ از پنل سرویس نیز حذف شد.'
            )
        await bot.send_message(
            user.telegram_id,
            text,
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(text='🏠 خانه', callback_data='home:main')]
            ]),
        )
        task.notified_at = now
    except Exception as exc:
        # Panel cleanup is complete even if Telegram cannot deliver this notice.
        logger.warning('Service deletion completion notice failed task_id=%s: %s', task.id, exc)


def _confirm_deletion_credential(kind, found, expected):
    """Match the stored credential/immutable provider ID when comparable.

    No legacy ID means no new requirement. Known, differing identifiers must
    never authorize deletion of a replacement user with the same name.
    """
    token = str(expected or '').strip()
    if not token:
        return
    if kind == 'xui':
        client = found.get('client') or {}
        values = [client.get(key) for key in ('uuid','id','password','auth')]
        comparable = True
    elif kind == 'nx':
        config = found.get('config') or {}
        values = [found.get('uuid'), found.get('id'), config.get('uuid'), config.get('password')]
        comparable = True
    elif kind == 'pasarguard' and token.isdigit():
        # PasarGuard create stores the numeric user ID, but rotation may store
        # a non-numeric protocol credential instead. Never compare unlike IDs.
        values = [found.get('id')]
        comparable = True
    elif kind in {'mikrotik','openvpn','l2tp'} and found.get('password') is not None:
        values = [found.get('password')]
        comparable = True
    else:
        return
    candidates = {str(value).strip() for value in values if value is not None and str(value).strip()}
    if comparable and token not in candidates:
        raise ValueError('Stored deletion identity is not verified; possible replacement user.')


async def read_reseller_deletion_state(server, name, expected_credential=None):
    """Read an exact client on the original panel; None means confirmed absence."""
    if not server or not name:
        raise ValueError('Original deletion server or username is unavailable.')
    if server.server_type == 'xui':
        provider = XuiService()
        found = await provider.find_client_any(server, name)
        if found is None:
            if await provider.client_username_exists(server, name):
                raise ValueError('Sanaei client exists but its snapshot is unavailable.')
            return None
        if not isinstance(found, dict) or (found.get('client') or {}).get('email') != name:
            raise ValueError('Sanaei deletion identity did not match.')
        _confirm_deletion_credential(server.server_type, found, expected_credential)
        return found
    if server.server_type in {'pasarguard', 'nx', 'rebecca'}:
        found = await PasarGuardService().get_user(server, name)
    elif server.server_type in {'mikrotik', 'openvpn', 'l2tp'}:
        found = await MikroTikService().get_user(server, name)
    else:
        raise ValueError('Unsupported deletion panel.')
    if found is None:
        return None
    if not isinstance(found, dict) or found.get('username') != name:
        raise ValueError('Deletion identity did not match.')
    _confirm_deletion_credential(server.server_type, found, expected_credential)
    return found


async def freeze_and_read_reseller_deletion(session, svc, task):
    """No deletion until consumption is frozen and a fresh exact counter is available.

    Sanaei node-apply failures propagate: master disable by itself is insufficient.
    A verified absent record cannot provide a new final counter.
    """
    from app.services.conversion_provider import set_enabled, _status_matches
    from app.services.reseller_service import logical_reseller_usage
    from app.services.usage_counters import xui_counters, account_counters, logical_quota
    server = await session.get(Server, task.server_id) if task.server_id else None
    ids = task.identifiers or {}
    name = ids.get('xui_email') or ids.get('client_username') or task.username
    if not server or svc.server_id != task.server_id:
        raise ValueError('Original deletion server changed.')
    found = await read_reseller_deletion_state(server, name, ids.get('xui_uuid'))
    if found is None:
        return False
    if server.server_type in {'mikrotik', 'openvpn', 'l2tp'}:
        provider = MikroTikService()
        await provider.set_enabled(server, name, False)
        found = await read_reseller_deletion_state(server, name, ids.get('xui_uuid'))
        if found is None:
            return False
        # Both opposite defaults must agree: no assumed disabled status.
        if provider.user_is_active(found, True):
            raise ValueError('MikroTik disable status unconfirmed.')
        baseline = int(svc.traffic_baseline_bytes or 0)
        used = provider.logical_used_bytes(found, baseline)
        total = provider.logical_total_bytes(found, baseline)
    else:
        await set_enabled(server, name, False)
        found = await read_reseller_deletion_state(server, name, ids.get('xui_uuid'))
        if found is None:
            return False
        if not _status_matches(server.server_type, found, False):
            raise ValueError('Panel disable status unconfirmed.')
        raw, total = xui_counters(found) if server.server_type == 'xui' else account_counters(found)
        used = logical_reseller_usage(svc, raw)
        total = logical_quota(total, svc.traffic_baseline_bytes)
    if used is None or total is None:
        raise ValueError('Final usage or quota is unknown.')
    await apply_reseller_usage_delta(session, svc, used, confirmed_reset=False)
    # Quota for a historical funded cycle is not inferred anew from a panel
    # adjustment during deletion; only actual consumption determines settlement.
    svc.is_active = False
    await session.flush()
    return True


async def _book_reseller_deletion_settlement(session, task, svc, *, source, review=None):
    """Book a unique settlement and record the original pending activity separately."""
    from app.services.reseller_billing import is_payg
    account = await session.get(ResellerAccount, svc.reseller_id)
    if not account:
        raise ValueError('Reseller account is unavailable.')
    ids = dict(task.identifiers or {})
    snapshot = dict(ids.get('deletion_snapshot') or {})
    if snapshot.get('reseller_billing_mode') not in (None, account.billing_mode):
        raise ValueError('Reseller billing mode changed; review is required.')
    before = int(account.total_bytes or 0)
    refund = await release_reserved_volume(session, svc, refresh=False, allow_tombstone=True)
    after = int(account.total_bytes or 0)
    snapshot.update(reseller_refund_state='settled', reseller_refunded_bytes=refund)
    if review:
        snapshot['reseller_refund_review'] = review
    ids['deletion_snapshot'] = snapshot
    task.identifiers = ids
    task.admin_notified_at = None
    activity = await session.scalar(select(ResellerServiceActivity).where(
        ResellerServiceActivity.event_key == f'delete:{task.source_service_id}'))
    if activity:
        activity.meta = {**(activity.meta or {}), 'panel_cleanup_pending':False,
                         'refund_state':'settled', 'settlement_released_bytes':refund}
    key = f'delete_settlement:{task.source_service_id}'
    if not await session.scalar(select(ResellerServiceActivity.id).where(ResellerServiceActivity.event_key==key)):
        session.add(ResellerServiceActivity(reseller_id=svc.reseller_id,service_id=svc.id,
            server_id=task.server_id,username=task.username,action='delete_settlement',event_key=key,
            volume_bytes=refund,meta={'source':source,'status':'success','refund_state':'settled',
            'billing_mode':account.billing_mode,'released_bytes':refund,'quota_before_bytes':before,
            'quota_after_bytes':after,'quota_remaining_after_bytes':after,'quota_delta_bytes':refund,
            'quota_snapshot_version':2, **({'manual_review':review} if review else {})}))
    return refund


async def unresolved_reseller_deletions(session, reseller_id):
    rows = (await session.execute(select(ServiceDeletionTask, ClientService).join(
        ClientService, ClientService.id == ServiceDeletionTask.source_service_id
    ).where(ClientService.reseller_id == reseller_id))).all()
    return [(task, svc) for task, svc in rows if
            (task.identifiers or {}).get('deletion_snapshot',{}).get('reseller_refund_state') in {'pending','review'}
            and not svc.reseller_cycle_settled]


async def reconcile_reseller_deletion(session, reseller_id, task_id, final_used, note, reviewer, confirmed):
    """Manager attests a verified final cycle counter after independently checking all nodes.

    No remote mutation, no arbitrary refund, no repeat credits. Exact bytes only.
    """
    from app.services.usage_counters import counter
    from app.services.reseller_service import allocated_reseller_volume
    if not confirmed or not 8 <= len(note.strip()) <= 500:
        raise ValueError('Confirm panel/all-node absence and provide a verification reference.')
    used = counter(final_used)
    if used is None:
        raise ValueError('Enter the verified final renewal-cycle counter in bytes.')
    task = await session.get(ServiceDeletionTask, task_id)
    if not task:
        raise ValueError('Deletion task not found.')
    svc = await session.get(ClientService, task.source_service_id)
    if not svc or svc.reseller_id != reseller_id:
        raise ValueError('Deletion does not belong to this reseller.')
    # All financial paths acquire the reseller before task/service locks.
    await lock_reseller_accounting(session, reseller_id)
    task = await session.get(ServiceDeletionTask, task_id, with_for_update=True, populate_existing=True)
    if not task:
        raise ValueError('Deletion task no longer exists.')
    svc = await session.get(ClientService, task.source_service_id, with_for_update=True, populate_existing=True)
    if not svc or svc.reseller_id != reseller_id:
        raise ValueError('Deletion ownership changed.')
    snapshot = (task.identifiers or {}).get('deletion_snapshot',{})
    state = snapshot.get('reseller_refund_state')
    if state == 'settled':
        return {'ok':True, 'already_settled':True, 'refunded_bytes':int(snapshot.get('reseller_refunded_bytes') or 0)}
    if state not in {'pending','review'} or svc.reseller_cycle_settled or not is_tombstone(svc):
        raise ValueError('Deletion is not eligible for settlement.')
    if used < int(svc.used_bytes or 0):
        raise ValueError('Verified final consumption cannot be below the last confirmed sample.')
    account = await session.get(ResellerAccount, reseller_id)
    if not account or snapshot.get('reseller_billing_mode') not in (None, account.billing_mode):
        raise ValueError('Reseller billing mode changed.')
    server = await session.get(Server, task.server_id) if task.server_id else None
    ids = task.identifiers or {}
    name = ids.get('xui_email') or ids.get('client_username') or task.username
    try:
        if await read_reseller_deletion_state(server, name, ids.get('xui_uuid')) is not None:
            raise ValueError('Client still exists on the panel; settle only after confirmed deletion.')
    except ValueError:
        raise
    except Exception as exc:
        raise ValueError('Panel absence could not be verified; settlement remains pending.') from exc
    await apply_reseller_usage_delta(session, svc, used, confirmed_reset=False)
    review = {'reviewer':str(reviewer), 'reference':note.strip(),
              'final_used_bytes':used,'confirmed_at':datetime.utcnow().isoformat()}
    refund = await _book_reseller_deletion_settlement(session,task,svc,source='manager_review',review=review)
    task.status='completed';task.completed_at=datetime.utcnow();task.last_error=None
    return {'ok':True,'already_settled':False,'refunded_bytes':refund}


def _parse_queued_time(value):
    from app.services.panel_snapshot import parse_panel_expiry
    try:
        return parse_panel_expiry(value)
    except (TypeError, ValueError, OverflowError, OSError):
        return None


async def _guard_queued_deletion(session, task, candidate, now):
    """Stop destructive retries for a restored or remotely renewed service.

    A task that still has a visible local record is inconsistent with the
    durable deletion intent. The normal verified scan can re-queue a due
    service, but never let a stale worker delete a live/possibly reused row.
    For automatic tasks also recheck the original grace and fresh upstream
    expiry/consumption. Explicit user actions keep their immediate attempt.
    """
    if candidate is not None and not is_tombstone(candidate):
        raise ValueError('A live local service record exists; deletion is held for verified reconciliation.')
    if not _automatic_task(task):
        return

    identifiers = task.identifiers or {}
    snapshot = identifiers.get('deletion_snapshot') or {}
    is_test = bool(identifiers.get('is_test_service') or snapshot.get('is_test_service'))
    # Legacy queue entries contain these timestamps in the audit snapshot.
    # A missing deadline cannot be invented from the queued time.
    start = _parse_queued_time(snapshot.get('expires_at' if is_test else 'disabled_at'))
    deadline = _parse_queued_time(snapshot.get('automatic_deadline_at'))
    if start:
        derived = start + (TEST_ACCOUNT_PURGE_AFTER if is_test else SERVICE_RENEWAL_GRACE)
        deadline = max(deadline, derived) if deadline else derived
    if not deadline or now < deadline:
        raise ValueError('Automatic cleanup grace deadline is not verified.')

    server = await session.get(Server, task.server_id) if task.server_id else None
    name = identifiers.get('xui_email') or identifiers.get('client_username') or task.username
    if not server or not name or (task.server_type and server.server_type != task.server_type):
        raise ValueError('The original deletion panel is not verified.')
    found = await read_reseller_deletion_state(server, name, identifiers.get('xui_uuid'))
    if found is None:
        # Still call the provider's idempotent deletion path to verify child
        # nodes; a Sanaei master being absent is not confirmation of all nodes.
        return

    kind = server.server_type
    from app.services.usage_counters import xui_counters, account_counters
    from app.services.panel_snapshot import parse_panel_expiry
    remote = (found.get('client') or {}) if kind == 'xui' else found
    keys = ('expiryTime','expiry_time') if kind == 'xui' else ('expire','expires_at','expire_at','expiry','expiration','valid_until')
    for key in keys:
        if key in remote:
            expiry = parse_panel_expiry(remote[key], milliseconds=kind == 'xui')
            break
    else:
        expiry = None
    window = TEST_ACCOUNT_PURGE_AFTER if is_test else SERVICE_RENEWAL_GRACE
    # A newly expired account receives its own entire grace window, even
    # when an older queue task from before a renewal still exists.
    if expiry is not None and expiry + window <= now:
        return
    if not is_test and task.reason == 'volume':
        if kind == 'xui':
            used,total = xui_counters(found)
        elif kind in {'pasarguard','nx','rebecca'}:
            used,total = account_counters(found)
        else:
            used = MikroTikService.logical_used_bytes(found, 0)
            total = MikroTikService.logical_total_bytes(found, 0)
        # Compare logical counters with the immutable cycle recorded at queue
        # time; raw cumulative providers may have a renewal offset.
        baseline = snapshot.get('traffic_baseline_bytes')
        if baseline is None:
            baseline = getattr(candidate, 'traffic_baseline_bytes', 0) or 0
        if type(baseline) is not int or baseline < 0:
            raise ValueError('Recorded deletion traffic baseline is invalid.')
        if used is not None and total is not None and baseline:
            from app.services.usage_counters import effective_used, logical_quota
            used, offset = effective_used(used, baseline)
            total = logical_quota(total, offset)
        old_expiry = _parse_queued_time(snapshot.get('expires_at'))
        # A later expiry proves a renewal; unknown or lower counter samples
        # cannot establish that the previously exhausted cycle is unchanged.
        old_used = snapshot.get('used_bytes')
        old_total = snapshot.get('total_bytes')
        if (used is not None and total is not None and total > 0 and used >= total
                and old_expiry == expiry and type(old_used) is int and type(old_total) is int
                and used >= old_used and total == old_total):
            return
    raise ValueError('Upstream terminal state or original grace is no longer verified; deletion held.')


async def process_service_deletion_queue(bot=None, *, limit: int | None = TASK_BATCH_SIZE, task_id=None, sessions=None, due_before=None) -> int:
    """Retry cleanup; never refund stale samples or interpret routing errors as absence."""
    processed = 0
    sessions = sessions or SessionLocal
    cutoff = due_before or datetime.utcnow()
    remaining = None if limit is None else max(int(limit), 0)
    cursor = None
    while remaining is None or remaining > 0:
        if remaining is not None:
            remaining -= 1
        async with sessions() as session:
            now = datetime.utcnow()
            query = select(ServiceDeletionTask).where(
                ServiceDeletionTask.status.in_(_PENDING_TASK_STATUSES),
                ServiceDeletionTask.next_attempt_at <= cutoff)
            if cursor is not None:
                scheduled_at, last_id = cursor
                query = query.where(or_(ServiceDeletionTask.next_attempt_at > scheduled_at,
                    and_(ServiceDeletionTask.next_attempt_at == scheduled_at, ServiceDeletionTask.id > last_id)))
            if task_id is not None:
                query = query.where(ServiceDeletionTask.id == task_id)
            task = (await session.execute(query.order_by(ServiceDeletionTask.next_attempt_at.asc(),
                ServiceDeletionTask.id.asc()).limit(1))).scalar_one_or_none()
            if task is None:
                break
            tid = task.id
            cursor = (task.next_attempt_at, tid)
            candidate = await session.get(ClientService, task.source_service_id)
            if candidate and candidate.reseller_id:
                await lock_reseller_accounting(session, candidate.reseller_id)
            task = (await session.execute(select(ServiceDeletionTask).where(
                ServiceDeletionTask.id == tid, ServiceDeletionTask.status.in_(_PENDING_TASK_STATUSES),
                ServiceDeletionTask.next_attempt_at <= cutoff).with_for_update(skip_locked=True)
                .execution_options(populate_existing=True))).scalar_one_or_none()
            if task is None:
                continue
            # Re-read any restored service after the accounting/task locks.
            candidate = await session.get(ClientService, task.source_service_id, populate_existing=True)
            task.attempt_count = int(task.attempt_count or 0) + 1
            task.last_attempt_at = now
            ids = dict(task.identifiers or {})
            snapshot = dict(ids.get('deletion_snapshot') or {})
            pending_refund = snapshot.get('reseller_refund_state') == 'pending'
            svc = await session.get(ClientService, task.source_service_id) if pending_refund else None
            verified_usage = False
            already_absent = False
            error = None
            try:
                await _guard_queued_deletion(session, task, candidate, now)
            except Exception as exc:
                error = 'Deletion safety check failed: ' + type(exc).__name__ + (
                    ': ' + str(exc) if isinstance(exc, ValueError) else '')
            if pending_refund and error is None:
                if not svc or not svc.reseller_id:
                    error = 'Reseller deletion lacks its accounting record.'
                else:
                    await lock_reseller_accounting(session, svc.reseller_id)
                    account = await session.get(ResellerAccount, svc.reseller_id)
                    if not account or snapshot.get('reseller_billing_mode') not in (None, account.billing_mode):
                        error = 'Reseller billing mode changed; manual review required.'
                    else:
                        snapshot.setdefault('reseller_billing_mode', account.billing_mode)
                        try:
                            fresh = await freeze_and_read_reseller_deletion(session, svc, task)
                            already_absent = fresh is False
                            verified_usage = fresh is True
                            if verified_usage:
                                # Persist the frozen final reading BEFORE the destructive call.
                                snapshot['reseller_final_used_bytes'] = int(svc.used_bytes or 0)
                                snapshot['reseller_final_usage_verified'] = True
                                ids['deletion_snapshot'] = snapshot
                                task.identifiers = ids
                                tid = task.id
                                rid = svc.reseller_id
                                await session.commit()
                                await lock_reseller_accounting(session, rid)
                                task = await session.get(ServiceDeletionTask, tid, with_for_update=True, populate_existing=True)
                                if not task or task.status not in _PENDING_TASK_STATUSES:
                                    processed += 1
                                    continue
                                # Another worker/manager may have changed the
                                # evidence while this transaction was unlocked.
                                svc = await session.get(ClientService, task.source_service_id, with_for_update=True, populate_existing=True)
                                ids = dict(task.identifiers or {})
                                snapshot = dict(ids.get('deletion_snapshot') or {})
                                if (not svc or svc.reseller_id != rid or
                                    snapshot.get('reseller_refund_state') != 'pending' or
                                    snapshot.get('reseller_final_used_bytes') != int(svc.used_bytes or 0) or
                                    not snapshot.get('reseller_final_usage_verified')):
                                    raise ValueError('Final usage evidence changed while reacquiring lock.')
                            elif already_absent:
                                verified_usage = bool(snapshot.get('reseller_final_usage_verified') and
                                    snapshot.get('reseller_final_used_bytes') == int(svc.used_bytes or 0))
                        except Exception as exc:
                            error = 'Cannot verify frozen final consumption: ' + type(exc).__name__
                if svc:
                    svc.is_active = False
            if error is not None:
                success = False
            else:
                # The adapter must confirm deletion/absence, including Sanaei
                # node outcomes. Master absence alone is insufficient.
                success, error = await _delete_task_from_panel(session, task)
            if success:
                if pending_refund:
                    if verified_usage and svc and svc.reseller_id:
                        await _book_reseller_deletion_settlement(session,task,svc,source='deletion_worker')
                    else:
                        snapshot.update(reseller_refund_state='review',reseller_refunded_bytes=0)
                        ids['deletion_snapshot'] = snapshot
                        task.identifiers = ids
                        task.admin_notified_at = None
                        activity = await session.scalar(select(ResellerServiceActivity).where(
                            ResellerServiceActivity.event_key == f'delete:{task.source_service_id}'))
                        if activity:
                            activity.meta = {**(activity.meta or {}),'panel_cleanup_pending':False,
                                             'refund_state':'review','settlement_released_bytes':0}
                task.status = 'completed'
                task.completed_at = now
                task.last_error = None
                await _notify_completed_task(bot, session, task, now)
                logger.info('Service panel deletion completed task_id=%s source_service_id=%s attempts=%s',
                            task.id, task.source_service_id, task.attempt_count)
            else:
                task.status = 'retry'
                task.last_error = (error or 'Unknown panel deletion error')[:4000]
                task.next_attempt_at = now + retry_delay(task.attempt_count)
                logger.warning('Service panel deletion retry scheduled task_id=%s source_service_id=%s attempt=%s next=%s error=%s',
                               task.id, task.source_service_id, task.attempt_count, task.next_attempt_at, task.last_error)
            await session.commit()
            processed += 1
    return processed


async def _test_service_ids(session, service_ids: list[int]) -> set[int]:
    if not service_ids:
        return set()
    usage_rows = (await session.execute(
        select(TestAccountUsage.service_id)
        .where(TestAccountUsage.service_id.in_(service_ids))
    )).scalars().all()
    # Multi-server trial requests create several ClientService rows while the
    # historical TestAccountUsage table has only one service_id column. Trial
    # names are system-reserved and globally generated as test_######, so use
    # that marker to classify every service in the batch without a DB migration.
    named_rows = (await session.execute(
        select(ClientService.id)
        .where(
            ClientService.id.in_(service_ids),
            or_(
                ClientService.client_username.ilike('test_%'),
                ClientService.xui_email.ilike('test_%'),
            ),
        )
    )).scalars().all()
    return {
        int(service_id)
        for service_id in [*usage_rows, *named_rows]
        if service_id is not None
    }


async def _mark_terminal_services(session, now: datetime, *, limit: int | None = SERVICE_SCAN_BATCH_SIZE) -> None:
    """Backfill/refresh the start of the renewal grace period."""
    terminal_query = (
        select(ClientService)
        .where(ClientService.hidden_from_owner.is_(False))
        .where(or_(
            ClientService.client_username.is_(None),
            ~ClientService.client_username.like('deleted_%'),
        ))
        .where(or_(
            and_(ClientService.expires_at.is_not(None), ClientService.expires_at <= now),
            and_(ClientService.total_bytes > 0, ClientService.used_bytes >= ClientService.total_bytes),
        ))
        .order_by(ClientService.id.asc())
    )
    if limit is not None:
        terminal_query = terminal_query.limit(max(int(limit), 1))
    terminal_candidates = (await session.execute(terminal_query)).scalars().all()
    for svc in terminal_candidates:
        if await verified_panel_snapshot(session, svc) is None:
            continue
        reason = local_terminal_reason(svc, now)
        if reason:
            mark_service_disabled(svc, now, reason=reason)

    # Older installs may already have an inactive auto-purge service without a
    # disabled_at timestamp. Start/backfill the clock once so it cannot remain
    # forever merely because an old sync path omitted the tracking fields.
    tracking_query = (
        select(ClientService)
        .where(ClientService.hidden_from_owner.is_(False))
        .where(
            ClientService.is_active == False,
            ClientService.disabled_at.is_(None),
            or_(
                ClientService.client_username.is_(None),
                ~ClientService.client_username.like('deleted_%'),
            ),
        )
        .order_by(ClientService.id.asc())
    )
    if limit is not None:
        tracking_query = tracking_query.limit(max(int(limit), 1))
    missing_tracking = (await session.execute(tracking_query)).scalars().all()
    for svc in missing_tracking:
        if await verified_panel_snapshot(session, svc) is None or svc.is_active:
            continue
        reason = local_terminal_reason(svc, now) or svc.disabled_reason
        if reason in ('expired', 'volume', 'missing_on_panel', 'panel'):
            mark_service_disabled(svc, now, reason=reason)

    await session.flush()


async def _prune_stale_deletion_tasks(session, now: datetime) -> int:
    """Remove queue entries that no longer represent a deletable live service.

    Public/test services are physically removed when they enter the deletion
    queue, so tasks whose source row no longer exists must be preserved: the
    task owns the identifiers required to finish the upstream panel deletion.
    Reseller tombstones are preserved for the same reason.  For every other
    still-existing service, however, the queue must match the service's current
    state after a manual reconciliation.
    """
    rows = (await session.execute(
        select(ServiceDeletionTask, ClientService)
        .outerjoin(ClientService, ClientService.id == ServiceDeletionTask.source_service_id)
        .where(ServiceDeletionTask.status.in_(_PENDING_TASK_STATUSES))
    )).all()
    stale_ids: list[int] = []
    for task, svc in rows:
        if not _automatic_task(task) or svc is None or is_tombstone(svc):
            continue

        stale = bool(svc.is_active) or not is_auto_purge_service(svc, now)
        if not stale:
            identifiers = dict(task.identifiers or {})
            is_test = bool(identifiers.get('is_test_service'))
            if is_test:
                expired_at = svc.expires_at if svc.expires_at and svc.expires_at <= now else None
                due = bool(expired_at and (now - expired_at) >= TEST_ACCOUNT_PURGE_AFTER)
            else:
                deadline = grace_deadline(svc, now)
                due = bool(deadline and deadline <= now)
            stale = not due

        if stale:
            stale_ids.append(int(task.id))

    if stale_ids:
        await session.execute(delete(ServiceDeletionTask).where(ServiceDeletionTask.id.in_(stale_ids)))
    return len(stale_ids)


async def _enqueue_due_services(session, now: datetime, *, limit: int | None = SERVICE_SCAN_BATCH_SIZE) -> int:
    # Six hours is the shortest supported cleanup window (test accounts), so it
    # is a safe lower bound for fetching candidates before applying per-type
    # deadlines in Python.
    candidate_cutoff = now - TEST_ACCOUNT_PURGE_AFTER
    candidate_query = (
        select(ClientService)
        .where(ClientService.hidden_from_owner.is_(False), _no_open_conversion())
        .where(
            ClientService.is_active == False,
            ClientService.disabled_at.is_not(None),
            ClientService.disabled_at <= candidate_cutoff,
            or_(
                ClientService.client_username.is_(None),
                ~ClientService.client_username.like('deleted_%'),
            ),
        )
        .order_by(ClientService.reseller_id.asc(), ClientService.disabled_at.asc(), ClientService.id.asc())
    )
    if limit is not None:
        candidate_query = candidate_query.limit(max(int(limit), 1))
    candidates = (await session.execute(candidate_query)).scalars().all()

    test_ids = await _test_service_ids(session, [int(svc.id) for svc in candidates])
    queued = 0
    for candidate in candidates:
        await lock_reseller_accounting(session, candidate.reseller_id)
        svc = await session.get(ClientService, candidate.id, with_for_update=True, populate_existing=True)
        if not svc or is_tombstone(svc) or svc.hidden_from_owner:
            continue
        if await verified_panel_snapshot(session, svc) is None or svc.is_active:
            continue
        if not is_auto_purge_service(svc, now) or await _has_pending_explicit_deletion(session, svc.id):
            continue

        is_test = int(svc.id) in test_ids
        if is_test:
            expired_at = svc.expires_at if svc.expires_at and svc.expires_at <= now else None
            due = bool(expired_at and (now - expired_at) >= TEST_ACCOUNT_PURGE_AFTER)
        else:
            deadline = grace_deadline(svc, now)
            due = bool(deadline and deadline <= now)
        if not due:
            continue

        await enqueue_service_deletion(
            session,
            svc,
            now=now,
            reason=local_terminal_reason(svc, now) or svc.disabled_reason,
            is_test=is_test,
        )
        queued += 1
    return queued


def _panel_enabled(value, fallback: bool = False) -> bool:
    if value is None:
        return bool(fallback)
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in {'1', 'true', 'yes', 'on', 'enabled', 'active'}


def _xui_expiry_datetime(client: dict) -> datetime | None:
    try:
        raw = int(client.get('expiryTime') or client.get('expiry_time') or 0)
    except Exception:
        raw = 0
    if raw <= 0:
        return None
    # Sanaei stores expiryTime in milliseconds. Accept seconds as a defensive
    # compatibility fallback for older/custom panel forks.
    if raw > 10_000_000_000:
        raw = raw / 1000
    try:
        return datetime.utcfromtimestamp(raw)
    except Exception:
        return None


def _xui_snapshot_email(found: dict | None) -> str:
    client = (found or {}).get('client') or {}
    return str(client.get('email') or '').strip()


async def _apply_xui_snapshot(session, svc: ClientService, found: dict, now: datetime) -> tuple[bool, bool]:
    """Apply a live X-UI snapshot and return (reactivated, disabled_changed)."""
    if getattr(svc,'reseller_id',None):
        await lock_reseller_accounting(session,svc.reseller_id)
        from app.services.usage_counters import xui_counters, effective_used, logical_quota
        raw,total = xui_counters(found)
        used,offset = effective_used(raw,int(svc.traffic_baseline_bytes or 0))
        if used is None or logical_quota(total,offset) is None or used < int(svc.used_bytes or 0):
            return False,False
    client = found.get('client') or {}
    traffic = found.get('traffic') or {}
    panel_email = str(client.get('email') or svc.xui_email or svc.client_username or '').strip()
    if panel_email:
        svc.xui_email = panel_email
        if not svc.client_username:
            svc.client_username = panel_email

    inbound_ids: list[int] = []
    for raw in found.get('inbound_ids') or []:
        try:
            iid = int(raw)
        except Exception:
            continue
        if iid > 0 and iid not in inbound_ids:
            inbound_ids.append(iid)
    if inbound_ids:
        svc.inbound_ids = inbound_ids

    from app.services.usage_counters import xui_counters, effective_used, logical_quota
    used,total_raw = xui_counters(found)
    if used is not None:
        if getattr(svc, 'reseller_id', None):
            used,offset=effective_used(used,int(svc.traffic_baseline_bytes or 0))
            if used is not None and used >= int(svc.used_bytes or 0):
                await apply_reseller_usage_delta(session, svc, used, confirmed_reset=False)
                svc.traffic_baseline_bytes=offset
                total_raw=logical_quota(total_raw, offset)
            else:
                total_raw=None
        else:
            svc.used_bytes = used

    if total_raw is not None and found.get('total_known', True):
        try:
            svc.total_bytes = max(int(total_raw or 0), 0)
        except Exception:
            pass

    if 'expiryTime' in client or 'expiry_time' in client:
        svc.expires_at = _xui_expiry_datetime(client)

    before_active = bool(svc.is_active)
    terminal_reason = local_terminal_reason(svc, now)
    panel_active = _panel_enabled(client.get('enable', client.get('enabled')), before_active)
    if panel_active and terminal_reason is None:
        mark_service_active(svc)
        return (not before_active), False

    reason = terminal_reason or 'disabled_on_panel'
    previous_reason = svc.disabled_reason
    mark_service_disabled(svc, now, reason=reason)
    if getattr(svc, 'reseller_id', None):
        await drop_inactive_reservation(session, svc)
    return False, previous_reason != svc.disabled_reason or before_active


async def reconcile_expired_service_list(*, scan_limit: int | None = None) -> dict:
    """Reconcile DB-inactive services with panels and rebuild the deletion queue.

    This is the manual repair action behind "بررسی لیست منقضی ها". It does not
    execute panel deletions. It refreshes inactive service state from the live
    panel, restores rows that are actually active again, marks genuinely ended
    or missing services correctly, and rebuilds the pending/retry deletion list
    according to the existing 6h test / 72h normal grace rules.
    """
    now = datetime.utcnow()
    stats = {
        'scanned': 0,
        'reactivated': 0,
        'still_inactive': 0,
        'missing_on_panel': 0,
        'updated': 0,
        'queued_now': 0,
        'removed_stale': 0,
        'ready_total': 0,
        'errors': 0,
    }
    reseller_ids: set[int] = set()

    async with SessionLocal() as session:
        try:
            inactive_query = (
                select(ClientService)
                .where(ClientService.hidden_from_owner.is_(False))
                .where(
                    ClientService.is_active == False,
                    or_(
                        ClientService.client_username.is_(None),
                        ~ClientService.client_username.like('deleted_%'),
                    ),
                )
                .order_by(ClientService.id.asc())
            )
            if scan_limit is not None:
                inactive_query = inactive_query.limit(max(int(scan_limit), 1))
            services = (await session.execute(inactive_query)).scalars().all()
            stats['scanned'] = len(services)

            server_ids = {int(svc.server_id) for svc in services if svc.server_id}
            servers: dict[int, Server] = {}
            if server_ids:
                rows = (await session.execute(select(Server).where(Server.id.in_(server_ids)))).scalars().all()
                servers = {int(row.id): row for row in rows}

            # Fetch each X-UI client list once. This keeps the admin repair fast
            # even with hundreds of inactive DB rows.
            xui_maps: dict[int, dict[str, dict]] = {}
            xui_failures: set[int] = set()
            for sid, server in servers.items():
                if str(server.server_type or '').lower() != 'xui':
                    continue
                try:
                    snapshots = await XuiService().list_client_snapshots(server)
                    xui_maps[sid] = {
                        _xui_snapshot_email(row).lower(): row
                        for row in snapshots
                        if _xui_snapshot_email(row)
                    }
                except Exception as exc:
                    xui_failures.add(sid)
                    stats['errors'] += 1
                    logger.warning('Manual expired-list X-UI snapshot failed server_id=%s: %s', sid, exc)

            for svc in services:
                server = servers.get(int(svc.server_id or 0))
                if not server:
                    # Do not classify a service as missing when its server record
                    # itself is unavailable; preserve it for a later repair.
                    stats['errors'] += 1
                    continue
                try:
                    server_type = str(server.server_type or '').lower()
                    found = None
                    if server_type == 'xui':
                        if int(server.id) in xui_failures:
                            continue
                        client_map = xui_maps.get(int(server.id), {})
                        for ident in (svc.xui_email, svc.client_username):
                            key = str(ident or '').strip().lower()
                            if key and key in client_map:
                                found = client_map[key]
                                break
                        if found is None:
                            # Legacy records can have a stale email but still be
                            # recoverable by UUID/subscription identifiers.
                            try:
                                found = await XuiService().find_client_by_identifiers(
                                    server, svc.xui_email, svc.client_username, svc.xui_uuid, svc.sub_link
                                )
                            except Exception as exc:
                                stats['errors'] += 1
                                logger.warning('Expired-list targeted X-UI lookup failed service_id=%s: %s', svc.id, exc)
                                continue
                        if found:
                            reactivated, changed = await _apply_xui_snapshot(session, svc, found, now)
                            stats['reactivated'] += int(reactivated)
                            stats['updated'] += int(changed or reactivated)
                            if svc.is_active:
                                # A stale deletion task must never delete a service
                                # that the panel now confirms as active.
                                await session.execute(delete(ServiceDeletionTask).where(
                                    ServiceDeletionTask.source_service_id == int(svc.id),
                                    ServiceDeletionTask.status.in_(_PENDING_TASK_STATUSES),
                                    _automatic_task_filter(),
                                ))
                            else:
                                stats['still_inactive'] += 1
                        else:
                            previous = svc.disabled_reason
                            mark_service_disabled(svc, now, reason='missing_on_panel')
                            if getattr(svc, 'reseller_id', None):
                                reseller_ids.add(int(svc.reseller_id))
                                await drop_inactive_reservation(session, svc)
                            stats['missing_on_panel'] += 1
                            stats['still_inactive'] += 1
                            stats['updated'] += int(previous != 'missing_on_panel')
                    elif server_type in {'pasarguard','nx', 'rebecca'}:
                        try:
                            found = await PasarGuardService().get_user(server, svc.xui_email or svc.client_username)
                        except Exception as exc:
                            stats['errors'] += 1
                            logger.warning('Expired-list PasarGuard lookup failed service_id=%s: %s', svc.id, exc)
                            continue
                        if not found:
                            previous = svc.disabled_reason
                            mark_service_disabled(svc, now, reason='missing_on_panel')
                            if getattr(svc, 'reseller_id', None):
                                reseller_ids.add(int(svc.reseller_id))
                                await drop_inactive_reservation(session, svc)
                            stats['missing_on_panel'] += 1
                            stats['still_inactive'] += 1
                            stats['updated'] += int(previous != 'missing_on_panel')
                            continue
                        from app.services.usage_counters import account_counters, effective_used, logical_quota
                        used,total=account_counters(found)
                        if used is None or total is None:
                            stats['errors']+=1
                            continue
                        if getattr(svc, 'reseller_id', None):
                            reseller_ids.add(int(svc.reseller_id))
                            used,offset=effective_used(used,int(svc.traffic_baseline_bytes or 0))
                            total=logical_quota(total,offset)
                            if used is None or total is None:continue
                            if used < int(svc.used_bytes or 0):continue
                            await apply_reseller_usage_delta(session, svc, used, confirmed_reset=False)
                            svc.traffic_baseline_bytes=offset
                        else:
                            svc.used_bytes = used
                        svc.total_bytes = total
                        svc.sub_link = found.get('subscription_url') or svc.sub_link
                        apply_panel_expiry(svc, found, 'pasarguard')
                        if str(found.get('status') or '').lower() == 'active':
                            mark_service_active(svc)
                            stats['reactivated'] += 1
                        else:
                            mark_service_disabled(svc, now, reason=str(found.get('status') or 'panel_disabled'))
                            stats['still_inactive'] += 1
                        stats['updated'] += 1
                    elif server_type in ('mikrotik', 'openvpn', 'l2tp'):
                        try:
                            found = await MikroTikService().get_user(server, svc.xui_email or svc.client_username)
                        except Exception as exc:
                            stats['errors'] += 1
                            logger.warning('Expired-list MikroTik lookup failed service_id=%s: %s', svc.id, exc)
                            continue
                        if not found:
                            previous = svc.disabled_reason
                            mark_service_disabled(svc, now, reason='missing_on_panel')
                            if getattr(svc, 'reseller_id', None):
                                reseller_ids.add(int(svc.reseller_id))
                                await drop_inactive_reservation(session, svc)
                            stats['missing_on_panel'] += 1
                            stats['still_inactive'] += 1
                            stats['updated'] += int(previous != 'missing_on_panel')
                            continue
                        baseline = int(getattr(svc, 'traffic_baseline_bytes', 0) or 0)
                        used = MikroTikService.logical_used_bytes(found, baseline)
                        total = MikroTikService.logical_total_bytes(found, baseline)
                        if used is None or total is None:
                            stats['errors'] += 1
                            continue
                        if getattr(svc, 'reseller_id', None):
                            reseller_ids.add(int(svc.reseller_id))
                            if used < int(svc.used_bytes or 0):continue
                            await apply_reseller_usage_delta(session, svc, used, confirmed_reset=False)
                        else:
                            svc.used_bytes = used
                        svc.total_bytes = total
                        exp = found.get('expire_at')
                        if exp:
                            try:
                                svc.expires_at = datetime.fromisoformat(str(exp).replace('Z', '+00:00')).replace(tzinfo=None)
                            except Exception:
                                try:
                                    svc.expires_at = datetime.fromisoformat(str(exp)[:10])
                                except Exception:
                                    pass
                        terminal_reason = local_terminal_reason(svc, now)
                        panel_active = MikroTikService().user_is_active(found, svc.is_active)
                        if panel_active and terminal_reason is None:
                            mark_service_active(svc)
                            await session.execute(delete(ServiceDeletionTask).where(
                                ServiceDeletionTask.source_service_id == int(svc.id),
                                ServiceDeletionTask.status.in_(_PENDING_TASK_STATUSES),
                                _automatic_task_filter(),
                            ))
                            stats['reactivated'] += 1
                            stats['updated'] += 1
                        else:
                            mark_service_disabled(svc, now, reason=terminal_reason or 'disabled_on_mikrotik_panel')
                            if getattr(svc, 'reseller_id', None):
                                await drop_inactive_reservation(session, svc)
                            stats['still_inactive'] += 1
                    else:
                        reason = local_terminal_reason(svc, now)
                        if reason:
                            mark_service_disabled(svc, now, reason=reason)
                            stats['still_inactive'] += 1
                except Exception as exc:
                    stats['errors'] += 1
                    logger.exception('Manual expired-list reconcile failed service_id=%s: %s', svc.id, exc)
                if getattr(svc, 'reseller_id', None):
                    reseller_ids.add(int(svc.reseller_id))

            # Catch active DB rows that have locally crossed quota/expiry while
            # rebuilding the queue, then enqueue every service whose grace period
            # is actually due. This updates the "ready for deletion" list only;
            # panel deletion remains the scheduler's responsibility.
            await _mark_terminal_services(session, now, limit=None)
            # Remove old queue rows that became active, were renewed, or are no
            # longer eligible/due for automatic cleanup, then add every service
            # that is due now.  This makes the manual button a true queue
            # reconciliation instead of an append-only scan.
            stats['removed_stale'] = await _prune_stale_deletion_tasks(session, now)
            stats['queued_now'] = await _enqueue_due_services(session, now, limit=None)

            for reseller_id in reseller_ids:
                try:
                    from app.database.models import ResellerAccount
                    reseller = await session.get(ResellerAccount, reseller_id)
                    if reseller:
                        await reconcile_reseller_accounting(session, reseller)
                except Exception:
                    stats['errors'] += 1

            stats['ready_total'] = int(await session.scalar(
                select(func.count()).select_from(ServiceDeletionTask).where(
                    ServiceDeletionTask.status.in_(_PENDING_TASK_STATUSES)
                )
            ) or 0)
            await session.commit()
        except Exception:
            await session.rollback()
            logger.exception('Manual expired-list reconciliation failed')
            raise
    return stats


def _cleanup_reminder_identity(svc):
    """Revision of the authoritative sample needed for a disabled reminder."""
    return (svc.id, svc.user_id, svc.reseller_id, svc.server_id, svc.xui_email,
            svc.client_username, svc.xui_uuid, svc.expires_at, svc.disabled_at,
            svc.disabled_reason, svc.total_bytes, svc.used_bytes,
            svc.is_active, svc.hidden_from_owner)


def _cleanup_reminder_due(svc, now):
    from app.jobs.service_alerts import DISABLED_NOTIFY_INTERVAL
    if not svc or svc.is_active or svc.hidden_from_owner or is_tombstone(svc):
        return False
    deadline = grace_deadline(svc, now)
    if not deadline or deadline <= now or not svc.disabled_at or svc.disabled_at > now:
        return False
    last = svc.disabled_last_notified_at
    return last is None or now - last >= DISABLED_NOTIFY_INTERVAL


async def _deliver_cleanup_reminder(bot, service_id, identity):
    # This is deliberately separate from run_snapshot_transaction: a Telegram
    # send must never be replayed automatically on a DB deadlock. No panel
    # read here; use only the exact committed state from the eight-hour scan.
    if bot is None or identity is None:
        return
    from app.jobs.service_alerts import _alert_lock, _is_test_service, _notify_disabled_service
    async with _alert_lock(), SessionLocal() as session:
        try:
            svc = await session.get(ClientService, service_id, with_for_update=True)
            now = datetime.utcnow()
            if (not svc or _cleanup_reminder_identity(svc) != identity
                    or not _cleanup_reminder_due(svc, now)
                    or await _is_test_service(session, svc)
                    or await _has_pending_explicit_deletion(session, service_id)):
                return
            await _notify_disabled_service(bot, session, svc, now)
            await session.commit()
        except Exception:
            await session.rollback()
            logger.exception('Cleanup renewal reminder deferred service_id=%s', service_id)


async def _cleanup_service_snapshot(session, service_id, now):
    svc = await session.get(ClientService, service_id)
    if not svc or is_tombstone(svc) or svc.hidden_from_owner:
        return 0
    await lock_reseller_accounting(session, svc.reseller_id)
    svc = await session.get(ClientService, service_id, with_for_update=True, populate_existing=True)
    if not svc or is_tombstone(svc) or svc.hidden_from_owner:
        return 0
    if not await session.scalar(select(ClientService.id).where(ClientService.id == service_id, _no_open_conversion())):
        return 0
    if await verified_panel_snapshot(session, svc) is None or svc.is_active:
        return 0
    reason = local_terminal_reason(svc, now) or svc.disabled_reason
    if reason in ('expired', 'volume', 'missing_on_panel', 'panel'):
        mark_service_disabled(svc, now, reason=reason)
    if not is_auto_purge_service(svc, now) or await _has_pending_explicit_deletion(session, svc.id):
        return 0
    is_test = service_id in await _test_service_ids(session, [service_id])
    if is_test:
        expiry = svc.expires_at
        due = bool(expiry and expiry <= now - TEST_ACCOUNT_PURGE_AFTER)
    else:
        deadline = grace_deadline(svc, now)
        due = bool(deadline and deadline <= now)
    if not due:
        if not is_test and _cleanup_reminder_due(svc, now):
            session.info['cleanup_reminder_candidate'] = _cleanup_reminder_identity(svc)
        return 0
    await enqueue_service_deletion(session, svc, now=now, reason=reason, is_test=is_test)
    return 1


def _utc_naive(value):
    return value.astimezone(timezone.utc).replace(tzinfo=None) if value.tzinfo else value


async def _cleanup_schedule_state(sessions=None, *, now=None, claim=False):
    """Persist the next automatic scan deadline and claim it once atomically.

    First use seeds an 8h deadline without a boot scan. A restart preserves
    the existing anchor, including when a previous process crashed during a
    scan. The database row holds only scheduling metadata, no panel details.
    """
    from sqlalchemy.dialects.postgresql import insert as pg_insert
    from sqlalchemy.dialects.sqlite import insert as sqlite_insert
    sessions = sessions or SessionLocal
    now = _utc_naive(now or datetime.now(timezone.utc))
    initial_due = now + CLEANUP_SCAN_INTERVAL
    async with sessions() as session:
        insert = sqlite_insert if session.get_bind().dialect.name == 'sqlite' else pg_insert
        await session.execute(insert(Setting).values(
            key=CLEANUP_NEXT_DUE_KEY, value=initial_due.isoformat()
        ).on_conflict_do_nothing(index_elements=['key']))
        raw = await session.scalar(select(Setting.value).where(
            Setting.key == CLEANUP_NEXT_DUE_KEY).with_for_update())
        due = _parse_queued_time(raw)
        if due is None:
            # Corrupt metadata must not trigger an immediate boot scan.
            due = initial_due
        claimed = bool(claim and due <= now)
        next_due = initial_due if claimed else due
        persisted = next_due.isoformat()
        if raw != persisted:
            result = await session.execute(update(Setting).where(
                Setting.key == CLEANUP_NEXT_DUE_KEY, Setting.value == raw
            ).values(value=persisted))
            if result.rowcount != 1:
                # A concurrent process won the claim or initialized the row.
                # Read the committed deadline; never assume ownership.
                claimed = False
                current = await session.scalar(select(Setting.value).where(
                    Setting.key == CLEANUP_NEXT_DUE_KEY))
                next_due = _parse_queued_time(current) or initial_due
        await session.commit()
    return claimed, next_due.replace(tzinfo=timezone.utc)


async def cleanup_schedule_next_run(sessions=None, *, now=None):
    """Get first/restart APScheduler time without starting any panel reads."""
    current = _utc_naive(now or datetime.now(timezone.utc)).replace(tzinfo=timezone.utc)
    _, due = await _cleanup_schedule_state(sessions, now=current)
    return max(current, due)


async def scheduled_cleanup_expired_services(bot=None, scheduler=None):
    """Gate the automatic scan across bot restarts/multiple worker instances."""
    claimed, next_due = await _cleanup_schedule_state(claim=True)
    if scheduler is not None:
        # Anchor the actual next wake to the saved UTC deadline; interval
        # scheduling alone can drift and accidentally run too early or skip
        # a whole cycle when a previous wake was late by milliseconds.
        scheduler.modify_job('service_cleanup', next_run_time=next_due)
    if claimed:
        await cleanup_expired_services(bot)


async def cleanup_expired_services(bot=None) -> None:
    """Process each candidate and due queue item once in this scheduled scan.

    Called by the 8-hour scheduler. No new automatic timer or startup scan
    is introduced here. Explicit user deletion still tries its own task
    immediately. Retried DB transactions never repeat remote deletes.
    """
    now = datetime.utcnow()
    async with SessionLocal() as session:
        ceiling = await session.scalar(select(func.max(ClientService.id)))
    cursor = 0
    queued = 0
    while ceiling is not None:
        async with SessionLocal() as session:
            ids = list((await session.execute(select(ClientService.id)
                .where(ClientService.id > cursor, ClientService.id <= ceiling)
                .where(ClientService.hidden_from_owner.is_(False), _no_open_conversion())
                .where(or_(ClientService.client_username.is_(None), ~ClientService.client_username.like('deleted_%')))
                .where(or_(and_(ClientService.is_active.is_(False),
                               or_(ClientService.disabled_at.is_(None), ClientService.disabled_reason.in_(['expired','volume','missing_on_panel','panel']))),
                           and_(ClientService.expires_at.is_not(None), ClientService.expires_at <= now),
                           and_(ClientService.total_bytes > 0, ClientService.used_bytes >= ClientService.total_bytes)))
                .order_by(ClientService.id.asc())
                .limit(SERVICE_SCAN_BATCH_SIZE))).scalars().all())
        if not ids:
            break
        cursor = ids[-1]
        for service_id in ids:
            async def operation(session):
                count = await _cleanup_service_snapshot(session, service_id, now)
                return count, session.info.get('cleanup_reminder_candidate')
            try:
                count, reminder = await run_snapshot_transaction(
                    SessionLocal, operation, label=f'cleanup:{service_id}')
                queued += count
                if reminder is not None:
                    await _deliver_cleanup_reminder(bot, service_id, reminder)
            except Exception:
                logger.exception('Expired service cleanup failed service_id=%s', service_id)

    # Every due task gets at most one attempt against this fixed cutoff, even
    # if this scan takes longer than an individual retry backoff. Newly queued
    # manual requests have their own immediate path, not a periodic 5m retry.
    processed = await process_service_deletion_queue(bot, limit=None, due_before=now)
    await notify_service_deletion_task_admin(bot)
    if queued or processed:
        logger.info('Service cleanup queued=%s processed_tasks=%s grace=%s', queued, processed, SERVICE_RENEWAL_GRACE)
