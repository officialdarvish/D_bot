"""Eight-hour cleanup semantics: one scan, verified deadlines, durable intents."""
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app.database.models import ClientService, ServiceDeletionTask
from app.jobs import service_cleanup as cleanup
from test_miniapp import client


def queued_task(task_id, *, created, expires, reason='expired', trial=False, source_id=None):
    grace = timedelta(hours=6 if trial else 72)
    return ServiceDeletionTask(
        id=task_id, source_service_id=source_id or 1000+task_id, user_id=1,
        server_id=1, server_type='xui', username=f'fixture-{task_id}',
        status='pending', reason=reason, next_attempt_at=created,
        identifiers={'is_test_service':trial, 'xui_email':f'fixture-{task_id}',
                     'deletion_snapshot':{'deletion_source':'automatic_72h',
                         'expires_at':expires.isoformat(), 'disabled_at':expires.isoformat(),
                         'automatic_deadline_at':(expires+grace).isoformat()}},
        created_at=created)


@pytest.mark.parametrize('trial', [False, True])
async def test_auto_guard_respects_exact_deadline_and_renewed_remote(client, monkeypatch, trial):
    _, sessions=client
    now=datetime.utcnow()
    window=timedelta(hours=6 if trial else 72)
    expiry=now-window
    task=queued_task(1,created=now-timedelta(seconds=1),expires=expiry,trial=trial)
    read=AsyncMock(return_value={'client':{'email':'fixture-1','expiryTime':int(expiry.replace(tzinfo=timezone.utc).timestamp()*1000)}})
    monkeypatch.setattr(cleanup,'read_reseller_deletion_state',read)
    async with sessions() as session:
        with pytest.raises(ValueError,match='grace'):
            await cleanup._guard_queued_deletion(session,task,None,now-timedelta(microseconds=1))
        read.assert_not_awaited()
        await cleanup._guard_queued_deletion(session,task,None,now)
        # New future expiry must never be destroyed by an old deletion task.
        read.return_value={'client':{'email':'fixture-1','expiryTime':int((now+timedelta(days=30)).replace(tzinfo=timezone.utc).timestamp()*1000)}}
        with pytest.raises(ValueError,match='terminal'):
            await cleanup._guard_queued_deletion(session,task,None,now)
        read.side_effect=TimeoutError()
        with pytest.raises(TimeoutError):
            await cleanup._guard_queued_deletion(session,task,None,now)


async def test_auto_task_worker_never_deletes_renewed_live_or_early_account(client, monkeypatch):
    _, sessions=client
    now=datetime.utcnow()
    delete=AsyncMock(return_value=(True,None))
    read=AsyncMock(return_value={'client':{'expiryTime':int((now+timedelta(days=2)).replace(tzinfo=timezone.utc).timestamp()*1000)}})
    monkeypatch.setattr(cleanup,'_delete_task_from_panel',delete)
    monkeypatch.setattr(cleanup,'read_reseller_deletion_state',read)
    async with sessions() as s:
        s.add_all([
            queued_task(1,created=now-timedelta(minutes=1),expires=now-timedelta(days=1)),
            queued_task(2,created=now-timedelta(minutes=1),expires=now-timedelta(days=5)),
            queued_task(3,created=now-timedelta(minutes=1),expires=now-timedelta(days=5),source_id=1),
        ])
        await s.commit()
    assert await cleanup.process_service_deletion_queue(limit=None, sessions=sessions)==3
    delete.assert_not_awaited()
    assert read.await_count==1
    async with sessions() as s:
        for i in (1,2,3):
            assert (await s.get(ServiceDeletionTask,i)).status=='retry'
            assert (await s.get(ServiceDeletionTask,i)).attempt_count==1


async def test_explicit_queue_drains_each_due_task_once_and_preserves_future_tasks(client, monkeypatch):
    _, sessions=client
    now=datetime.utcnow()
    calls=[]
    async def remote(_session, task):
        calls.append(task.id)
        return False,'offline'
    monkeypatch.setattr(cleanup,'_delete_task_from_panel',remote)
    # Even when one task's backoff elapses during a long scan, the fixed
    # cutoff prevents another remote request until the next interval.
    monkeypatch.setattr(cleanup,'retry_delay',lambda attempts:timedelta(0))
    async with sessions() as s:
        for i in range(1,cleanup.TASK_BATCH_SIZE+3):
            s.add(queued_task(i,created=now-timedelta(seconds=1),expires=now,
                              reason='user_delete'))
        future=queued_task(999,created=now+timedelta(hours=1),expires=now,reason='user_delete')
        s.add(future);await s.commit()
    assert await cleanup.process_service_deletion_queue(limit=None, due_before=now, sessions=sessions)==cleanup.TASK_BATCH_SIZE+2
    assert calls==list(range(1,cleanup.TASK_BATCH_SIZE+3))
    async with sessions() as s:
        assert (await s.get(ServiceDeletionTask,999)).attempt_count==0


async def test_manual_single_task_is_immediate_and_explicit_intent_not_pruned(client, monkeypatch):
    _, sessions=client
    now=datetime.utcnow()
    delete=AsyncMock(return_value=(True,None))
    monkeypatch.setattr(cleanup,'_delete_task_from_panel',delete)
    async with sessions() as s:
        s.add_all([queued_task(1,created=now,expires=now,reason='user_delete'),
                   queued_task(2,created=now,expires=now,reason='reseller_delete',source_id=1)])
        await s.commit()
        assert await cleanup._prune_stale_deletion_tasks(s,now)==0
        await s.commit()
    assert await cleanup.process_service_deletion_queue(task_id=1,limit=1,sessions=sessions)==1
    delete.assert_awaited_once()
    async with sessions() as s:
        assert (await s.get(ServiceDeletionTask,1)).status=='completed'
        assert (await s.get(ServiceDeletionTask,2)).status=='pending'


async def test_scan_paginates_without_starving_later_eligible_rows(client,monkeypatch):
    _,sessions=client
    monkeypatch.setattr(cleanup,'SessionLocal',sessions)
    monkeypatch.setattr(cleanup,'SERVICE_SCAN_BATCH_SIZE',1)
    async with sessions() as s:
        for sid in (1,2):
            (await s.get(ClientService,sid)).expires_at=datetime.utcnow()-timedelta(days=5)
        await s.commit()
    calls=[]
    async def scan(s,sid,now):
        calls.append(sid)
        return 0  # Old early rows are retained; later rows must still be examined.
    monkeypatch.setattr(cleanup,'_cleanup_service_snapshot',scan)
    process=AsyncMock(return_value=0)
    monkeypatch.setattr(cleanup,'process_service_deletion_queue',process)
    monkeypatch.setattr(cleanup,'notify_service_deletion_task_admin',AsyncMock(return_value=0))
    await cleanup.cleanup_expired_services()
    assert calls==[1,2]
    process.assert_awaited_once()
    assert process.await_args.kwargs['limit'] is None


async def test_persistent_eight_hour_schedule_survives_restart_and_claims_once(client):
    import asyncio
    from app.database.models import Setting
    _,sessions=client
    initial=datetime(2026,1,1,12,tzinfo=timezone.utc)
    due=initial+timedelta(hours=8)
    assert await cleanup.cleanup_schedule_next_run(sessions,now=initial)==due
    assert await cleanup.cleanup_schedule_next_run(sessions,now=initial+timedelta(hours=2))==due
    early=await cleanup._cleanup_schedule_state(sessions,now=due-timedelta(seconds=1),claim=True)
    assert early==(False,due)
    # A restart after a missed wake gets one immediate due run, then a new
    # interval measured from the actual claim; another process cannot claim.
    late=due+timedelta(minutes=17)
    assert await cleanup.cleanup_schedule_next_run(sessions,now=late)==late
    results=await asyncio.gather(
        cleanup._cleanup_schedule_state(sessions,now=late,claim=True),
        cleanup._cleanup_schedule_state(sessions,now=late,claim=True))
    next_due=late+timedelta(hours=8)
    assert sorted(claim for claim,_ in results)==[False,True]
    assert all(next_time==next_due for _,next_time in results)
    assert await cleanup.cleanup_schedule_next_run(sessions,now=late+timedelta(hours=1))==next_due
    async with sessions() as s:
        anchor=await s.get(Setting,cleanup.CLEANUP_NEXT_DUE_KEY)
        assert datetime.fromisoformat(anchor.value).replace(tzinfo=timezone.utc)==next_due


async def test_schedule_wrapper_does_not_probe_before_deadline(client,monkeypatch):
    from unittest.mock import Mock
    _,sessions=client
    monkeypatch.setattr(cleanup,'SessionLocal',sessions)
    scan=AsyncMock()
    monkeypatch.setattr(cleanup,'cleanup_expired_services',scan)
    scheduler=SimpleNamespace(modify_job=Mock())
    await cleanup.cleanup_schedule_next_run(sessions)
    await cleanup.scheduled_cleanup_expired_services(scheduler=scheduler)
    scan.assert_not_awaited()
    scheduler.modify_job.assert_called_once()
    assert scheduler.modify_job.call_args.args==('service_cleanup',)


async def test_failed_automatic_scan_keeps_claim_and_does_not_repeat_on_restart(client,monkeypatch):
    from app.database.models import Setting
    from unittest.mock import Mock
    _,sessions=client
    monkeypatch.setattr(cleanup,'SessionLocal',sessions)
    now=datetime.utcnow()
    async with sessions() as s:
        s.add(Setting(key=cleanup.CLEANUP_NEXT_DUE_KEY,
                      value=(now-timedelta(hours=1)).isoformat()))
        await s.commit()
    scan=AsyncMock(side_effect=RuntimeError('simulated process failure'))
    monkeypatch.setattr(cleanup,'cleanup_expired_services',scan)
    scheduler=SimpleNamespace(modify_job=Mock())
    with pytest.raises(RuntimeError,match='simulated process failure'):
        await cleanup.scheduled_cleanup_expired_services(scheduler=scheduler)
    first_due=scheduler.modify_job.call_args.kwargs['next_run_time']
    assert first_due.tzinfo==timezone.utc
    assert first_due>=now.replace(tzinfo=timezone.utc)+timedelta(hours=8)
    # Restarting after claiming the run cannot trigger a second immediate
    # network sweep, even if the previous sweep stopped before completing.
    assert await cleanup.cleanup_schedule_next_run(sessions)==first_due
    await cleanup.scheduled_cleanup_expired_services(scheduler=scheduler)
    assert scan.await_count==1


async def test_cleanup_reuses_verified_sample_for_daily_reminder_no_trial_or_postgrace(client,monkeypatch):
    _,sessions=client
    monkeypatch.setattr(cleanup,'SessionLocal',sessions)
    now=datetime.utcnow()
    # Service 1 is due for a renewal reminder; trial service 2 is not, and
    # service 3 is past its grace and must go to cleanup without a reminder.
    async with sessions() as s:
        for sid,age,name in [(1,10,'mine'),(2,2,'test_12345')]:
            svc=await s.get(ClientService,sid)
            svc.hidden_from_owner=False
            svc.client_username=svc.xui_email=name
            svc.is_active=False
            svc.disabled_at=svc.expires_at=now-timedelta(hours=age)
            svc.disabled_reason='expired'
        s.add(ClientService(id=3,user_id=1,server_id=1,plan_id=1,client_username='expired-old',
                            xui_email='expired-old',is_active=False,disabled_reason='expired',
                            expires_at=now-timedelta(hours=80),disabled_at=now-timedelta(hours=80)))
        await s.commit()
    observed=[]
    async def read(_s,svc):
        observed.append(svc.id)
        return True
    monkeypatch.setattr(cleanup,'verified_panel_snapshot',read)
    monkeypatch.setattr(cleanup,'process_service_deletion_queue',AsyncMock(return_value=0))
    monkeypatch.setattr(cleanup,'notify_service_deletion_task_admin',AsyncMock(return_value=0))
    bot=SimpleNamespace(send_message=AsyncMock())
    await cleanup.cleanup_expired_services(bot)
    assert observed==[1,2,3]  # One panel read each, none repeated for reminders.
    bot.send_message.assert_awaited_once()
    assert bot.send_message.await_args.args[0]==11
    assert 'پایان تاریخ' in bot.send_message.await_args.args[1]
    async with sessions() as s:
        svc=await s.get(ClientService,1)
        assert svc.disabled_notify_count==1 and svc.disabled_last_notified_at is not None
        assert (await s.get(ClientService,2)).disabled_notify_count==0
        assert await s.get(ClientService,3) is None
    observed.clear()
    await cleanup.cleanup_expired_services(bot)
    assert observed==[1,2]
    assert bot.send_message.await_count==1


async def test_cleanup_reminder_revalidates_committed_revision_without_another_panel_read(client,monkeypatch):
    _,sessions=client
    monkeypatch.setattr(cleanup,'SessionLocal',sessions)
    read=AsyncMock(side_effect=AssertionError('Reminder must not call panel'))
    monkeypatch.setattr(cleanup,'verified_panel_snapshot',read)
    bot=SimpleNamespace(send_message=AsyncMock())
    now=datetime.utcnow()
    async with sessions() as s:
        svc=await s.get(ClientService,1)
        svc.is_active=False
        svc.disabled_reason='expired'
        svc.expires_at=svc.disabled_at=now-timedelta(hours=10)
        await s.commit()
        identity=cleanup._cleanup_reminder_identity(svc)
        # Another action renewed this account after the verification committed.
        svc.is_active=True;svc.expires_at=now+timedelta(days=30)
        await s.commit()
    await cleanup._deliver_cleanup_reminder(bot,1,identity)
    bot.send_message.assert_not_awaited()
    read.assert_not_awaited()
