"""Ten-minute PAYG cadence, strict active-server gates, and immediate cutoff."""
from datetime import datetime,timedelta
from unittest.mock import AsyncMock
from types import SimpleNamespace
import pytest
from sqlalchemy import select
from app.database.models import User,Server,ClientService,ResellerAccount,ResellerUsageMeter,ResellerBillingEntry,PasarGuardPanelMeter,WalletTransaction
from app.services import reseller_billing as billing,payg_scheduler as gate,pasarguard_panel_meter as panel
from app.bot.handlers.public import reseller as flow
from test_reseller_payg import finance
from test_payg_scheduler import add_panel

G=1024**3
real_sync=flow.sync_all_reseller_services

@pytest.fixture(autouse=True)
def isolated_scheduled_stop():
    billing._scheduled_suspension_attempt.clear()
    yield
    billing._scheduled_suspension_attempt.clear()


async def test_due_ten_minutes_fresh_read_once_and_exact_zero_stops_now(finance,monkeypatch):
    async with finance() as s:
        a=await s.get(ResellerAccount,1);a.wallet_balance_irt=25;a.billing_last_run_at=datetime.utcnow()-timedelta(minutes=9)
        (await s.get(ResellerAccount,2)).billing_last_run_at=datetime.utcnow()
        await s.commit()
    sync=AsyncMock();stop=AsyncMock()
    monkeypatch.setattr(flow,'sync_all_reseller_services',sync)
    monkeypatch.setattr(billing,'set_remote',stop)
    await billing.billing_cycle()
    sync.assert_not_awaited();stop.assert_not_awaited()
    async with finance() as s:
        (await s.get(ResellerAccount,1)).billing_last_run_at=datetime.utcnow()-timedelta(minutes=11)
        await s.commit()
    await billing.billing_cycle()
    sync.assert_awaited_once()
    assert sync.call_args.kwargs['active_servers_only'] is True
    assert set(sync.call_args.kwargs['eligible_server_ids'])=={1,2}
    assert [call.args[1].id for call in stop.call_args_list]==[1,2]
    assert all(call.args[2] is False for call in stop.call_args_list)
    await billing.billing_cycle()
    await billing.reconcile_suspensions(scheduled=True)
    assert sync.await_count==1 and stop.await_count==2
    async with finance() as s:
        a=await s.get(ResellerAccount,1)
        assert a.wallet_balance_irt==0
        assert not (await s.get(ClientService,1)).is_active
        assert len((await s.scalars(select(ResellerBillingEntry).where(ResellerBillingEntry.reseller_id==1))).all())==2


async def test_inactive_server_and_other_mode_never_read_or_mutate(finance,monkeypatch):
    async with finance() as s:
        for sid in (1,2):
            (await s.get(Server,sid)).is_active=False
        for rid in (1,2):
            (await s.get(ResellerAccount,rid)).wallet_balance_irt=0
        await s.commit()
        assert await gate.reseller_ids(s)==[]
        assert not await gate.maintenance_needed(s)
    sync=AsyncMock(side_effect=AssertionError('inactive server usage read'))
    stop=AsyncMock(side_effect=AssertionError('inactive server mutation'))
    monkeypatch.setattr(flow,'sync_all_reseller_services',sync)
    monkeypatch.setattr(billing,'set_remote',stop)
    await billing.billing_cycle();await billing.reconcile_suspensions(scheduled=True)
    sync.assert_not_awaited();stop.assert_not_awaited()


async def test_strict_usage_scan_skips_inactive_and_volume_only_provider(finance,monkeypatch):
    from app.services.xui_service import XuiService
    from app.services.pasarguard_service import PasarGuardService
    monkeypatch.setattr(flow,'sync_all_reseller_services',real_sync)
    found=AsyncMock(return_value={'client':{'email':'client1','enable':True,'totalGB':10*G},
        'traffic':{'up':0,'down':2*G,'total':10*G}})
    forbidden=AsyncMock(side_effect=AssertionError('ineligible server probe'))
    monkeypatch.setattr(XuiService,'find_client_any',found);monkeypatch.setattr(PasarGuardService,'get_user',forbidden)
    async with finance() as s:
        (await s.get(Server,2)).meta={'reseller_billing_modes':['volume']}
        await s.commit()
        a=await s.get(ResellerAccount,1)
        eligible=await gate.active_payg_server_ids(s)
        assert eligible==[1]
        assert await flow.sync_all_reseller_services(s,a,active_servers_only=True,eligible_server_ids=eligible)=={1:True}
        found.assert_awaited_once();forbidden.assert_not_awaited()


async def test_scheduled_suspension_overlap_retries_only_once_but_manual_can_retry(finance,monkeypatch):
    async with finance() as s:
        (await s.get(ResellerAccount,1)).wallet_balance_irt=0;await s.commit()
    stop=AsyncMock(side_effect=RuntimeError('offline'))
    monkeypatch.setattr(billing,'set_remote',stop)
    await billing.reconcile_suspensions(scheduled=True)
    count=stop.await_count
    assert count==2
    await billing.reconcile_suspensions(scheduled=True)
    assert stop.await_count==count
    await billing.reconcile_suspensions(1)
    assert stop.await_count==count*2


async def test_panel_exact_zero_uses_one_verified_listing_and_never_resumes(finance,monkeypatch):
    await add_panel(finance)
    monkeypatch.setattr(panel,'SessionLocal',finance)
    async with finance() as s:
        (await s.get(User,1)).wallet_balance=1000;await s.commit()
    remote_status={'value':'active'}
    async def request(server,method,path,**kwargs):
        if method=='GET':
            return {'total':1,'users':[{'id':11,'admin':{'id':77},'used_traffic':G,'status':remote_status['value']}]}
        assert path=='/api/users/bulk/disable'
        assert kwargs['json']=={'ids':[11]}
        remote_status['value']='disabled'
        return {'ok':True}
    provider=SimpleNamespace(_request=AsyncMock(side_effect=request))
    api=panel.PanelMeterAPI(provider)
    result=await api.poll(1)
    assert result['charged']==1000 and result['remaining']==0 and result['suspended']
    assert [c.args[1] for c in provider._request.call_args_list]==['GET','POST']
    with pytest.raises(ValueError):
        await api.resume(1,already_metered=True)
    assert provider._request.await_count==2
    second=await api.poll(1)
    assert second['charged']==0 and second['remaining']==0
    assert [c.args[1] for c in provider._request.call_args_list]==['GET','POST','GET']
    async with finance() as s:
        m=await s.scalar(select(PasarGuardPanelMeter).where(PasarGuardPanelMeter.order_id==1))
        assert m.suspended and m.auto_disabled_user_ids==[11] and m.total_charged_irt==1000
        assert len((await s.scalars(select(WalletTransaction).where(WalletTransaction.user_id==1))).all())==1


async def test_panel_known_zero_unknown_traffic_stops_without_invented_debit(finance,monkeypatch):
    await add_panel(finance)
    monkeypatch.setattr(panel,'SessionLocal',finance)
    async with finance() as s:
        (await s.get(User,1)).wallet_balance=0;await s.commit()
    async def request(server,method,path,**kwargs):
        if method=='GET':
            return {'total':1,'users':[{'id':11,'admin':{'id':77},'used_traffic':None,'status':'active'}]}
        assert path=='/api/users/bulk/disable'
        return {'ok':True}
    provider=SimpleNamespace(_request=AsyncMock(side_effect=request))
    with pytest.raises(RuntimeError,match='usage data'):
        await panel.PanelMeterAPI(provider).poll(1)
    assert [c.args[1] for c in provider._request.call_args_list]==['GET','GET','POST']
    async with finance() as s:
        m=await s.scalar(select(PasarGuardPanelMeter).where(PasarGuardPanelMeter.order_id==1))
        assert m.suspended and m.usage_offsets=={} and m.total_charged_irt==0
        assert (await s.get(User,1)).wallet_balance==0


async def test_panel_scheduler_no_second_meter_when_resuming_positive_wallet(monkeypatch):
    poll=AsyncMock(return_value={'remaining':1,'suspended':True})
    resume=AsyncMock(return_value=1)
    monkeypatch.setattr(panel,'PanelMeterAPI',lambda:SimpleNamespace(poll=poll,resume=resume))
    await panel._sync_panel_ids([5])
    poll.assert_awaited_once_with(5,bot=None)
    resume.assert_awaited_once_with(5,already_metered=True)


async def test_recent_positive_recovery_never_delays_new_exact_zero_cutoff(finance,monkeypatch):
    async with finance() as s:
        a=await s.get(ResellerAccount,1);a.wallet_balance_irt=1
        svc=await s.get(ClientService,1);svc.is_active=False;svc.disabled_reason='billing_credit'
        s.add(ResellerUsageMeter(reseller_id=1,service_id=1,server_id=1,suspended=True))
        await s.commit()
    mutate=AsyncMock();monkeypatch.setattr(billing,'set_remote',mutate)
    await billing.reconcile_suspensions(1,scheduled=True)
    assert mutate.call_args.args[2] is True
    async with finance() as s:
        (await s.get(ResellerAccount,1)).wallet_balance_irt=0
        await s.commit()
    await billing.reconcile_suspensions(1,scheduled=True)
    assert [c.args[2] for c in mutate.call_args_list]==[True,False,False]
