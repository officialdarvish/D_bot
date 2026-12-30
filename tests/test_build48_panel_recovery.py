"""Regression coverage for production incidents reported on Build 47."""
import asyncio
from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import pytest
from sqlalchemy import select, func

from test_miniapp import client
from app.database.models import ClientService, Plan, Server, ServiceConversion, ServiceDeletionTask
from app.jobs import server_sync, service_cleanup
from app.services import conversion_recovery as recovery, incident_store, panel_snapshot as snap
from app.services.incident_report import Report
from app.services.panel_read_diagnostics import describe_read_failure
from app.services.pasarguard_service import PasarGuardConnectionError


def test_safe_read_diagnostic_and_incident_grouping():
    err = PasarGuardConnectionError(httpx.ReadTimeout("https://secret.invalid/secret?token=abcdef"))
    desc = describe_read_failure(err)
    assert desc.kind == 'timeout' and desc.transient
    assert 'ReadTimeout' in desc.fields() and 'secret' not in desc.fields()
    first = Report.make("WARNING | Panel snapshot unavailable server_id=5 service_id=20 provider=pasarguard " + desc.fields())
    second = Report.make("WARNING | Panel snapshot unavailable server_id=5 service_id=21 provider=pasarguard " + desc.fields())
    other = Report.make("WARNING | Panel snapshot unavailable server_id=8 service_id=21 provider=pasarguard " + desc.fields())
    assert first.code == 5304 and first.ids == {'server':'5','service':'20'}
    assert incident_store.fingerprint(first) == incident_store.fingerprint(second)
    assert incident_store.fingerprint(first) != incident_store.fingerprint(other)
    api = describe_read_failure(RuntimeError("PasarGuard API GET /api/user/private failed (403): token=abcdef"))
    assert api.kind == 'api' and api.status == 403 and not api.transient and 'private' not in api.fields()
    assert Report.make("Panel snapshot unavailable server_id=5 " + api.fields()).code == 5305


def test_scan_aggregates_only_failed_server_and_preserves_services(client, monkeypatch, caplog):
    _, sessions = client
    monkeypatch.setattr(server_sync, 'SessionLocal', sessions)
    async def respond(server, name):
        if server.id == 1:
            raise RuntimeError("PasarGuard API GET /api/user/private failed (403): token=secret")
        return {'status':'active','data_limit':100,'expire':None,'used_traffic':4}
    read = AsyncMock(side_effect=respond)
    monkeypatch.setattr(snap.PasarGuardService, 'get_user', read)
    async def run():
        async with sessions() as s:
            (await s.get(Server,1)).server_type='pasarguard'
            (await s.get(Server,2)).server_type='pasarguard'
            s.add(ClientService(id=3,user_id=1,server_id=2,client_username='independent',xui_email='independent',total_bytes=100))
            await s.commit()
            svc=await s.get(ClientService,1)
            before=(svc.is_active,svc.used_bytes,svc.total_bytes)
        await server_sync.sync_pasarguard_usage()
        async with sessions() as s:
            svc=await s.get(ClientService,1)
            assert (svc.is_active,svc.used_bytes,svc.total_bytes)==before
            assert (await s.get(ClientService,3)).used_bytes==4
        assert read.await_count==2
    asyncio.run(run())
    logs=[r.getMessage() for r in caplog.records if 'Panel snapshot unavailable' in r.getMessage()]
    assert len(logs)==1 and 'affected_services=2' in logs[0] and 'http_status=403' in logs[0]
    assert 'secret' not in logs[0] and 'private' not in logs[0]


def test_read_retry_is_bounded_and_never_retries_api_error(client, monkeypatch):
    _, sessions=client
    remote={'status':'active','data_limit':100,'expire':None,'used_traffic':4}
    read=AsyncMock(side_effect=[httpx.ReadTimeout('secret'),remote])
    monkeypatch.setattr(snap.PasarGuardService,'get_user',read)
    async def run():
        async with sessions() as s:
            (await s.get(Server,1)).server_type='pasarguard';await s.commit()
            svc=await s.get(ClientService,1)
            assert await snap.refresh_panel_snapshot(s,svc) is True
            assert read.await_count==2
    asyncio.run(run())


def test_ambiguous_sanaei_missing_is_not_disabled(client, monkeypatch):
    _, sessions=client
    monkeypatch.setattr(snap.XuiService,'find_client_any',AsyncMock(return_value=None))
    monkeypatch.setattr(snap.XuiService,'client_username_exists',AsyncMock(side_effect=RuntimeError('API unavailable')))
    async def run():
        async with sessions() as s:
            svc=await s.get(ClientService,1)
            before=(svc.is_active,svc.used_bytes,svc.total_bytes)
            assert await snap.refresh_panel_snapshot(s,svc) is None
            assert (svc.is_active,svc.used_bytes,svc.total_bytes)==before
    asyncio.run(run())


@pytest.fixture
def pending_conversion(client,monkeypatch):
    _, sessions=client
    expiry=(datetime.utcnow()+timedelta(days=5)).replace(microsecond=0)
    async def seed():
        async with sessions() as s:
            plan=await s.get(Plan,1)
            plan.inbound_ids=[7,9]
            plan.meta={'inbound_mode':'manual'}
            s.add(ServiceConversion(id=6,source_service_id=1,target_plan_id=1,user_id=1,status='needs_review',
                target_total_bytes=1000,expires_at=expiry,
                error='stage=create_target: 3x-ui node application unconfirmed: update; nodes=(13,)'))
            await s.commit()
    asyncio.run(seed())
    source={'client':{'email':'mine','enable':False}}
    target={'client':{'email':'cv1_1','enable':True,'totalGB':1000,
                      'expiryTime':int(expiry.replace(tzinfo=__import__('datetime').timezone.utc).timestamp()*1000),
                      'subId':'fixture-sub','id':'12345678-1234-1234-1234-123456789012'},'inbound_ids':[7,9]}
    monkeypatch.setattr(recovery,'source_state',AsyncMock(return_value=source))
    read=AsyncMock(return_value=target)
    monkeypatch.setattr(recovery.XuiService,'find_client_any',read)
    monkeypatch.setattr(recovery.XuiService,'query_client',AsyncMock(return_value={'up':20,'down':30}))
    mutate=AsyncMock(side_effect=AssertionError('unexpected mutation'))
    monkeypatch.setattr(recovery,'set_enabled',mutate)
    return sessions,source,target,read,mutate


def test_manual_confirmation_required_and_inconsistent_target_refused(pending_conversion):
    sessions,source,target,read,mutate=pending_conversion
    async def run():
        with pytest.raises(ValueError):
            await recovery.complete_existing_sanaei(6,sessions)
        assert read.await_count==0
        target['client']['totalGB']=1001
        with pytest.raises(ValueError,match='حجم یا انقضای'):
            await recovery.complete_existing_sanaei(6,sessions,nodes_verified=True)
        target['client']['totalGB']=1000; target['inbound_ids']=[7]
        with pytest.raises(ValueError,match='اینباند'):
            await recovery.complete_existing_sanaei(6,sessions,nodes_verified=True)
        async with sessions() as s:
            assert (await s.get(ServiceConversion,6)).status=='needs_review'
            assert await s.scalar(select(func.count()).select_from(ClientService))==2
        mutate.assert_not_awaited()
    asyncio.run(run())


def test_manual_finalize_existing_preserves_usage_is_idempotent_and_never_replays(pending_conversion):
    sessions,source,target,read,mutate=pending_conversion
    async def run():
        with pytest.raises(ValueError):
            await recovery.release_failed(6,sessions)
        ident=await recovery.complete_existing_sanaei(6,sessions,nodes_verified=True)
        assert await recovery.complete_existing_sanaei(6,sessions,nodes_verified=True)==ident
        async with sessions() as s:
            item=await s.get(ServiceConversion,6)
            assert item.status=='completed' and item.target_service_id==ident
            svc=await s.get(ClientService,ident)
            assert svc.used_bytes==50 and svc.total_bytes==1000 and svc.inbound_ids==[7,9]
            assert svc.user_id==1 and svc.sub_link.endswith('fixture-sub')
            assert await s.get(ClientService,1) is None
            tasks=(await s.scalars(select(ServiceDeletionTask))).all()
            assert len(tasks)==1 and tasks[0].source_service_id==1
        assert read.await_count==1
        mutate.assert_not_awaited()
    asyncio.run(run())


def test_unresolved_conversion_protects_source_from_auto_purge(pending_conversion, monkeypatch):
    sessions,*_=pending_conversion
    check=AsyncMock(side_effect=AssertionError('unresolved source should not be read or purged'))
    monkeypatch.setattr(service_cleanup,'verified_panel_snapshot',check)
    async def run():
        async with sessions() as s:
            svc=await s.get(ClientService,1)
            svc.is_active=False
            svc.disabled_reason='expired'
            svc.expires_at=datetime.utcnow()-timedelta(days=5)
            svc.disabled_at=svc.expires_at
            await s.commit()
            assert await service_cleanup._cleanup_service_snapshot(s,1,datetime.utcnow())==0
            assert await service_cleanup._enqueue_due_services(s,datetime.utcnow())==0
            assert await s.get(ClientService,1)
    asyncio.run(run())


def test_manual_admin_flow_two_step_and_nonadmin_denied(pending_conversion, monkeypatch):
    from app.bot.handlers.admin import conversion_requests as ui
    sessions,*_=pending_conversion
    monkeypatch.setattr(ui,'SessionLocal',sessions)
    monkeypatch.setattr(ui,'settings',SimpleNamespace(admin_ids=[11]))
    output=AsyncMock()
    monkeypatch.setattr(ui,'edit_or_answer',output)
    complete=AsyncMock(return_value=99)
    monkeypatch.setattr(ui,'complete_existing_sanaei',complete)
    def button(action, uid=11):
        return SimpleNamespace(data=f'admin:conversions:{action}:6:0:0',from_user=SimpleNamespace(id=uid),answer=AsyncMock())
    async def run():
        await ui.conversion_requests(button('complete',22))
        complete.assert_not_awaited()
        await ui.conversion_requests(button('complete_ask'))
        complete.assert_not_awaited()
        assert 'همه نودهای مرتبط' in output.await_args.args[1]
        await ui.conversion_requests(button('complete'))
        complete.assert_awaited_once_with(6,sessions,nodes_verified=True)
    asyncio.run(run())


def test_conversion_node_report_prioritizes_node_error_and_surfaces_request_id():
    report=Report.make('Plan conversion failed conversion_id=6 stage=create_target SanaeiNodeApplyUnconfirmed\nSanaei node diagnostic | unconfirmed_nodes=13')
    assert report.code==5002 and report.ids['conversion']=='6' and 'درخواست تبدیل #6' in report.caption()


from test_native_conversion_and_rotation import conversion


def test_failed_conversion_admin_notice_has_direct_repair_button(conversion,monkeypatch):
    import uuid
    from test_miniapp import signed
    from app.api import miniapp_actions as actions
    from app.core.config import settings
    from app.xui.client import SanaeiNodeApplyUnconfirmed
    c,sessions,flow,presenter,bot=conversion
    monkeypatch.setattr(settings,'OWNER_IDS','99')
    flow.create_converted.side_effect=SanaeiNodeApplyUnconfirmed(operation='update',nodes=(13,))
    base='/api/miniapp/services/1/conversion';key=str(uuid.uuid4());h={'X-Telegram-Init-Data':signed()}
    assert c.post(base+'/preview',headers=h,json={'key':key,'target_plan_id':4}).status_code==200
    result=c.post(base+'/confirm',headers=h,json={'key':key})
    assert result.status_code==200
    asyncio.run(actions.process_operations())
    async def verify():
        async with sessions() as s:
            entry=await s.scalar(select(ServiceConversion))
            assert entry.status=='needs_review'
            return entry.id
    ident=asyncio.run(verify())
    calls=[call for call in bot.send_message.await_args_list if call.args and call.args[0]==99]
    assert len(calls)==1
    button=calls[0].kwargs['reply_markup'].inline_keyboard[0][0]
    assert button.text=='🔧 اصلاح و بررسی تبدیل'
    assert button.callback_data==f'admin:conversions:check:{ident}:0:0'
    # The notification did not invoke a new mutation or deliver a second config.
    flow.create_converted.assert_awaited_once();presenter.assert_not_awaited()
