"""Financial regressions: stale renewal samples and safe deletion settlement."""
from datetime import datetime
from unittest.mock import AsyncMock
from types import SimpleNamespace
import pytest
from sqlalchemy import select
from app.database.models import ClientService, ResellerAccount, Server, ServiceDeletionTask, ResellerServiceActivity
from app.services import reseller_service as rs, reseller_billing as billing
from app.services import panel_snapshot, miniapp_usage
from app.services.mikrotik_service import MikroTikService
from app.jobs import service_cleanup as cleanup
from test_reseller_payg import finance

G=1024**3


@pytest.mark.parametrize('mode',['volume','payg'])
async def test_stale_offset_after_renewal_never_rebills_and_public_independent(finance,monkeypatch,mode):
    async with finance() as s:
        account=await s.get(ResellerAccount,1); account.billing_mode=mode; account.wallet_balance_irt=100
        svc=await s.get(ClientService,1); svc.used_bytes=0;svc.reseller_lifetime_used_bytes=10*G
        svc.traffic_baseline_bytes=10*G;svc.total_bytes=20*G
        # A previous period was already charged; set PAYG checkpoints for both.
        account.used_bytes=10*G
        rs.begin_reseller_cycle(svc,20*G)
        await billing.meter_for(s,account,svc,baseline=True)
        other=await s.get(ClientService,2);await billing.meter_for(s,account,other,baseline=True)
        s.add(ClientService(id=4,user_id=1,server_id=1,client_username='public4',xui_email='public4',
                             total_bytes=30*G,used_bytes=0,is_active=True))
        await s.commit()
    monkeypatch.setattr(miniapp_usage,'SessionLocal',finance)
    raw={'value':12*G}
    async def found(server,name):
        return {'client':{'email':name,'totalGB':30*G,'enable':True,'expiryTime':0},
                'traffic':{'up':0,'down':raw['value'],'total':30*G}}
    monkeypatch.setattr(panel_snapshot.XuiService,'find_client_any',AsyncMock(side_effect=found))
    monkeypatch.setattr(miniapp_usage.PasarGuardService,'get_user',AsyncMock(return_value=None))
    for sample in (12,9,12):
        raw['value']=sample*G
        stale=await miniapp_usage.refresh_usage(1)
        async with finance() as s:
            svc=await s.get(ClientService,1);public=await s.get(ClientService,4);account=await s.get(ResellerAccount,1)
            assert svc.used_bytes==2*G
            assert svc.traffic_baseline_bytes==10*G
            assert svc.reseller_lifetime_used_bytes==12*G
            assert public.used_bytes==sample*G # Public uses its own raw counter, never reseller offset.
            assert account.used_bytes==12*G
            assert (1 in stale)==(sample==9)
            # Background read must not accept the delayed sample either.
            assert await panel_snapshot.refresh_panel_snapshot(s,svc,server=await s.get(Server,1)) == (None if sample==9 else True)
            await s.commit()
            if mode=='payg':
                await billing.settle(s,account);await s.commit()
                assert account.wallet_balance_irt==80
            else:
                assert rs.unused_reseller_volume(svc)==18*G


@pytest.mark.parametrize('bad',[{}, {'used_bytes': None},{'used_bytes':True},{'used_bytes':-1},
                                {'used_bytes':'nan'},{'used_bytes':1.5}])
async def test_mikrotik_invalid_counter_is_unknown_and_never_fresh(finance,monkeypatch,bad):
    async with finance() as s:
        svc=await s.get(ClientService,1);server=await s.get(Server,1);server.server_type='mikrotik'
        sample={'username':'client1','volume_bytes':10*G, 'disabled':False,**bad}
        monkeypatch.setattr(MikroTikService,'get_user',AsyncMock(return_value=sample))
        assert MikroTikService.raw_used_bytes(sample,G) is None
        assert await miniapp_usage.read_usage(server,svc) is None
        assert await panel_snapshot.refresh_panel_snapshot(s,svc,server=server) is None
        assert svc.used_bytes==G and svc.total_bytes==10*G
        assert await rs.sync_reseller_service_panel_snapshot(s,svc,strict_server=True) is False
        assert svc.used_bytes==G


def test_mikrotik_explicit_zero_and_no_implicit_reset():
    assert MikroTikService.raw_used_bytes({'used_bytes':'0'})==0
    assert MikroTikService.logical_total_bytes({'volume_bytes':0})==0
    assert MikroTikService.logical_used_bytes({'used_bytes':9*G},10*G) is None
    assert MikroTikService.logical_used_bytes({'used_bytes':12*G},10*G)==2*G
    assert MikroTikService.logical_total_bytes({'volume_bytes':'invalid'},fallback=10*G) is None


async def seed_delete(finance,mode):
    async with finance() as s:
        a=await s.get(ResellerAccount,1);a.billing_mode=mode;a.total_bytes=90*G;a.wallet_balance_irt=100
        svc=await s.get(ClientService,1);svc.used_bytes=svc.reseller_lifetime_used_bytes=0
        rs.begin_reseller_cycle(svc,10*G)
        svc.client_username='deleted_1_client1';svc.is_active=False
        await billing.meter_for(s,a,svc,baseline=True)
        await billing.meter_for(s,a,await s.get(ClientService,2),baseline=True)
        await rs.apply_reseller_usage_delta(s,svc,3*G,confirmed_reset=False)
        s.add(ServiceDeletionTask(id=1,source_service_id=1,user_id=1,server_id=1,server_type='xui',username='client1',
            status='pending',reason='reseller_delete',next_attempt_at=datetime.utcnow(),
            identifiers={'deletion_snapshot':{'reseller_refund_state':'pending','reseller_billing_mode':mode}}))
        await s.commit()


@pytest.mark.parametrize('mode',['volume','payg'])
async def test_manual_review_requires_attestation_and_exact_evidence_once(finance,monkeypatch,mode):
    await seed_delete(finance,mode)
    monkeypatch.setattr(cleanup,'freeze_and_read_reseller_deletion',AsyncMock(return_value=False))
    monkeypatch.setattr(cleanup,'_delete_task_from_panel',AsyncMock(return_value=(True,None)))
    assert await cleanup.process_service_deletion_queue(limit=1,sessions=finance)==1
    monkeypatch.setattr(cleanup,'read_reseller_deletion_state',AsyncMock(return_value=None))
    async with finance() as s:
        a=await s.get(ResellerAccount,1)
        assert a.total_bytes==90*G
        assert len(await cleanup.unresolved_reseller_deletions(s,1))==1
        with pytest.raises(ValueError):await cleanup.reconcile_reseller_deletion(s,1,1,4*G,'verified export', 'owner',False)
        with pytest.raises(ValueError):await cleanup.reconcile_reseller_deletion(s,2,1,4*G,'verified export', 'owner',True)
        with pytest.raises(ValueError):await cleanup.reconcile_reseller_deletion(s,1,1,2*G,'verified export', 'owner',True)
        result=await cleanup.reconcile_reseller_deletion(s,1,1,4*G,'verified export', 'owner',True)
        await s.commit()
        assert result['refunded_bytes']==(6*G if mode=='volume' else 0)
        assert a.total_bytes==(96*G if mode=='volume' else 90*G)
        assert a.wallet_balance_irt==(100 if mode=='volume' else 60)
        result2=await cleanup.reconcile_reseller_deletion(s,1,1,4*G,'verified export', 'owner',True)
        await s.commit()
        assert result2['already_settled']
        assert not await cleanup.unresolved_reseller_deletions(s,1)
        ledger=(await s.scalars(select(ResellerServiceActivity).where(ResellerServiceActivity.action=='delete_settlement'))).all()
        assert len(ledger)==1 and ledger[0].meta['manual_review']['reviewer']=='owner'


async def test_unknown_final_usage_never_deletes_or_refunds(finance,monkeypatch):
    await seed_delete(finance,'volume')
    monkeypatch.setattr(cleanup,'freeze_and_read_reseller_deletion',AsyncMock(side_effect=ValueError('unknown counters')))
    delete=AsyncMock();monkeypatch.setattr(cleanup,'_delete_task_from_panel',delete)
    await cleanup.process_service_deletion_queue(limit=1,sessions=finance)
    delete.assert_not_awaited()
    async with finance() as s:
        task=await s.get(ServiceDeletionTask,1);a=await s.get(ResellerAccount,1)
        assert task.status=='retry'
        assert a.total_bytes==90*G
        assert len(await cleanup.unresolved_reseller_deletions(s,1))==1


async def test_durable_final_read_survives_lost_delete_response(finance,monkeypatch):
    await seed_delete(finance,'volume')
    monkeypatch.setattr(cleanup,'freeze_and_read_reseller_deletion',AsyncMock(return_value=True))
    monkeypatch.setattr(cleanup,'_delete_task_from_panel',AsyncMock(return_value=(False,'timeout')))
    await cleanup.process_service_deletion_queue(limit=1,sessions=finance)
    async with finance() as s:
        task=await s.get(ServiceDeletionTask,1)
        assert task.identifiers['deletion_snapshot']['reseller_final_used_bytes']==3*G
        task.next_attempt_at=datetime.utcnow();await s.commit()
    monkeypatch.setattr(cleanup,'freeze_and_read_reseller_deletion',AsyncMock(return_value=False))
    monkeypatch.setattr(cleanup,'_delete_task_from_panel',AsyncMock(return_value=(True,None)))
    await cleanup.process_service_deletion_queue(limit=1,sessions=finance)
    async with finance() as s:
        assert (await s.get(ResellerAccount,1)).total_bytes==97*G
        assert (await s.get(ClientService,1)).reseller_cycle_settled


async def test_reseller_deletion_freezes_and_persists_fresh_sample_before_mutation(finance,monkeypatch):
    from app.services import conversion_provider
    from app.services.xui_service import XuiService
    await seed_delete(finance,'volume')
    calls=[]
    disabled=False
    async def read(server,name):
        assert server.id==1 and name=='client1'
        calls.append('read-disabled' if disabled else 'read-active')
        return {'client':{'email':name,'enable':not disabled,'totalGB':10*G},
                'traffic':{'up':0,'down':4*G if disabled else 3*G,'total':10*G}}
    async def freeze(server,name,enabled):
        nonlocal disabled
        assert server.id==1 and name=='client1' and enabled is False
        calls.append('freeze');disabled=True
    async def delete(session,task):
        async with finance() as verify:
            data=(await verify.get(ServiceDeletionTask,1)).identifiers['deletion_snapshot']
            assert data['reseller_final_usage_verified'] is True
            assert data['reseller_final_used_bytes']==4*G
        calls.append('delete')
        return True,None
    monkeypatch.setattr(XuiService,'find_client_any',AsyncMock(side_effect=read))
    monkeypatch.setattr(conversion_provider,'set_enabled',AsyncMock(side_effect=freeze))
    monkeypatch.setattr(cleanup,'_delete_task_from_panel',AsyncMock(side_effect=delete))
    assert await cleanup.process_service_deletion_queue(limit=1,sessions=finance)==1
    assert calls==['read-active','freeze','read-disabled','delete']
    async with finance() as s:
        assert (await s.get(ResellerAccount,1)).total_bytes==96*G


async def test_manual_settlement_refuses_when_master_absent_but_delete_unconfirmed(finance,monkeypatch):
    await seed_delete(finance,'volume')
    monkeypatch.setattr(cleanup,'freeze_and_read_reseller_deletion',AsyncMock(return_value=False))
    delete=AsyncMock(return_value=(False,'node deletion unconfirmed'))
    monkeypatch.setattr(cleanup,'_delete_task_from_panel',delete)
    await cleanup.process_service_deletion_queue(limit=1,sessions=finance)
    delete.assert_awaited_once()
    async with finance() as s:
        assert (await s.get(ServiceDeletionTask,1)).status=='retry'
        assert (await s.get(ResellerAccount,1)).total_bytes==90*G


async def test_reused_sanaei_username_with_different_stored_credential_not_deleted(finance,monkeypatch):
    from app.services import conversion_provider
    from app.services.xui_service import XuiService
    await seed_delete(finance,'volume')
    async with finance() as s:
        task=await s.get(ServiceDeletionTask,1)
        task.identifiers={**task.identifiers,'xui_uuid':'original-credential','xui_email':'client1'}
        await s.commit()
    monkeypatch.setattr(XuiService,'find_client_any',AsyncMock(return_value={
        'client':{'email':'client1','id':'replacement-credential','enable':True,'totalGB':10*G},
        'traffic':{'up':0,'down':0,'total':10*G}}))
    freeze=AsyncMock();delete=AsyncMock()
    monkeypatch.setattr(conversion_provider,'set_enabled',freeze)
    monkeypatch.setattr(cleanup,'_delete_task_from_panel',delete)
    await cleanup.process_service_deletion_queue(limit=1,sessions=finance)
    freeze.assert_not_awaited();delete.assert_not_awaited()
    async with finance() as s:
        assert (await s.get(ServiceDeletionTask,1)).status=='retry'
        assert (await s.get(ResellerAccount,1)).total_bytes==90*G


def test_known_provider_identity_matches_and_legacy_empty_is_allowed():
    cleanup._confirm_deletion_credential('xui', {'client':{'email':'legacy'}},None)
    cleanup._confirm_deletion_credential('nx',{'id':12,'config':{'uuid':'credential'}},'credential')
    cleanup._confirm_deletion_credential('pasarguard',{'id':12},'12')
    with pytest.raises(ValueError):
        cleanup._confirm_deletion_credential('nx',{'id':14,'config':{'uuid':'other'}},'credential')
