"""Financial regressions: unknown counters, offset, lifetime, exact-once refund."""
from types import SimpleNamespace
from unittest.mock import AsyncMock
import pytest
from app.services import usage_counters as counters
from app.services import reseller_service as rs
from app.services import reseller_billing as billing
from app.services import miniapp_usage
from app.database.models import ClientService, ResellerAccount, Server, ServiceDeletionTask
from app.xui.client import XUIClient
from test_reseller_payg import finance

G = 1024**3


@pytest.mark.parametrize('bad',[None,'invalid',-1,True,1.5,2**63])
def test_bad_counter_not_zero(bad):
    assert counters.counter(bad) is None
    assert counters.xui_counters({'used_traffic':bad,'traffic':{'total':10*G}})==(None,10*G)


def test_explicit_zero_and_large_exact_integer():
    assert counters.counter('0')==0
    assert counters.counter('9007199254740993')==9007199254740993
    assert counters.xui_counters({'traffic':{'up':0,'down':0,'total':0}})==(0,0)


@pytest.mark.parametrize('obj',[{'client':{'email':'fixture','totalGB':10*G}},
    {'client':{'email':'fixture','totalGB':10*G},'usedTraffic':'invalid'}])
async def test_sanaei_partial_sample_has_no_fake_usage(obj):
    fake=SimpleNamespace(_client_api_request=AsyncMock(return_value={'success':True,'obj':obj}),
        _is_success=lambda d:d['success'],_obj=lambda d:d['obj'],_normalize_client_record=lambda d:d)
    result=await XUIClient._get_client_api(fake,'fixture')
    assert result['usage_known'] is False
    assert counters.xui_counters(result)==(None,10*G)


async def test_invalid_or_unconfirmed_decrease_cannot_double_bill(finance):
    async with finance() as s:
        account=await s.get(ResellerAccount,1);svc=await s.get(ClientService,1)
        svc.used_bytes=svc.reseller_lifetime_used_bytes=5*G;account.used_bytes=5*G
        await s.commit()
        for bad in (None,'invalid',-1,True):
            with pytest.raises(ValueError):await rs.apply_reseller_usage_delta(s,svc,bad,confirmed_reset=False)
        with pytest.raises(ValueError,match='confirmed reset'):
            await rs.apply_reseller_usage_delta(s,svc,0,confirmed_reset=False)
        assert svc.used_bytes==5*G and account.used_bytes==5*G
        assert await rs.apply_reseller_usage_delta(s,svc,6*G,confirmed_reset=False)==G
        assert await rs.apply_reseller_usage_delta(s,svc,6*G,confirmed_reset=False)==0
        assert account.used_bytes==6*G and svc.reseller_lifetime_used_bytes==6*G


async def test_renewal_carryover_identical_on_background_and_miniapp(finance,monkeypatch):
    from app.services import panel_snapshot
    with monkeypatch.context() as m:
        m.setattr(panel_snapshot.XuiService,'find_client_any',AsyncMock(return_value={
            'client':{'email':'client1','totalGB':15*G,'enable':True,'expiryTime':0},
            'traffic':{'up':0,'down':6*G,'total':15*G}}))
        m.setattr(miniapp_usage,'SessionLocal',finance)
        async with finance() as s:
            svc=await s.get(ClientService,1);svc.used_bytes=0;svc.reseller_lifetime_used_bytes=5*G
            svc.traffic_baseline_bytes=5*G;svc.total_bytes=10*G
            rs.begin_reseller_cycle(svc,10*G)
            await s.commit()
        await miniapp_usage.refresh_usage(1)
        async with finance() as s:
            svc=await s.get(ClientService,1);server=await s.get(Server,1)
            assert svc.used_bytes==G and svc.total_bytes==10*G
            assert await panel_snapshot.refresh_panel_snapshot(s,svc,server=server) is True
            assert svc.used_bytes==G and svc.total_bytes==10*G and svc.reseller_lifetime_used_bytes==6*G


async def test_refund_uses_lifetime_across_confirmed_reset_only_once(finance):
    async with finance() as s:
        a=await s.get(ResellerAccount,1);a.billing_mode='volume';a.total_bytes=90*G
        svc=await s.get(ClientService,1);svc.used_bytes=svc.reseller_lifetime_used_bytes=0
        rs.begin_reseller_cycle(svc,10*G)
        await s.commit()
        await rs.apply_reseller_usage_delta(s,svc,4*G,confirmed_reset=True)
        await rs.apply_reseller_usage_delta(s,svc,G,confirmed_reset=True)
        assert rs.unused_reseller_volume(svc)==5*G
        assert await rs.release_reserved_volume(s,svc,a,refresh=False)==5*G
        await s.commit()
        assert await rs.release_reserved_volume(s,svc,a,refresh=False)==0
        assert a.total_bytes==95*G
        assert svc.reseller_lifetime_used_bytes==5*G
        svc.used_bytes=0
        rs.begin_reseller_cycle(svc,8*G)
        assert rs.unused_reseller_volume(svc)==8*G


async def test_pending_delete_refunds_after_confirmation_once(finance,monkeypatch):
    from app.jobs import service_cleanup as cleanup
    from datetime import datetime
    async with finance() as s:
        a=await s.get(ResellerAccount,1);a.billing_mode='volume';a.total_bytes=90*G
        svc=await s.get(ClientService,1);svc.client_username='deleted_1_client1';svc.is_active=False
        svc.reseller_reserved_bytes=10*G;svc.used_bytes=svc.reseller_lifetime_used_bytes=3*G
        s.add(ServiceDeletionTask(source_service_id=1,user_id=1,server_id=1,server_type='xui',username='client1',
            status='pending',reason='reseller_delete',next_attempt_at=datetime.utcnow(),
            identifiers={'deletion_snapshot':{'reseller_refund_state':'pending'}}))
        await s.commit()
    monkeypatch.setattr(cleanup,'SessionLocal',finance)
    monkeypatch.setattr(cleanup,'sync_reseller_service_panel_snapshot',AsyncMock(return_value=True))
    monkeypatch.setattr(cleanup,'_delete_task_from_panel',AsyncMock(return_value=(True,None)))
    assert await cleanup.process_service_deletion_queue(limit=1)==1
    assert await cleanup.process_service_deletion_queue(limit=1)==0
    async with finance() as s:
        assert (await s.get(ResellerAccount,1)).total_bytes==97*G
        svc=await s.get(ClientService,1)
        assert svc.reseller_cycle_settled


def test_signed_fractional_admin_quota_adjustment():
    assert rs.gb_to_bytes('-0.2') == -214748364
    assert rs.gb_to_bytes('0.2') == 214748364
    with pytest.raises(ValueError):
        rs.gb_to_bytes('NaN')


async def test_admin_can_reduce_only_available_pool_and_duplicate_message_is_safe(finance,monkeypatch):
    from app.bot.handlers.admin import resellers
    from app.database.models import ResellerServiceActivity
    from sqlalchemy import select
    async with finance() as s:
        account=await s.get(ResellerAccount,1);account.billing_mode='volume';account.total_bytes=4*G
        await s.commit()
    monkeypatch.setattr(resellers,'SessionLocal',finance)
    monkeypatch.setattr(resellers,'admin',lambda _:True)
    monkeypatch.setattr(resellers,'ui_message',AsyncMock())
    message=SimpleNamespace(text='-2',from_user=SimpleNamespace(id=99),chat=SimpleNamespace(id=99),message_id=123)
    state=SimpleNamespace(get_data=AsyncMock(return_value={'telegram_id':11}),clear=AsyncMock())
    await resellers.reseller_adjust_volume_save(message,state)
    await resellers.reseller_adjust_volume_save(message,state)
    async with finance() as s:
        account=await s.get(ResellerAccount,1)
        assert account.total_bytes==2*G
        rows=(await s.scalars(select(ResellerServiceActivity).where(ResellerServiceActivity.action=='quota_adjustment'))).all()
        assert len(rows)==1 and rows[0].meta['quota_delta_bytes']==-2*G
