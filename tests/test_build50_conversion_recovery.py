"""Interrupted conversion and delivery regressions, with no external accounts."""
import asyncio
from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app.database.models import ClientService, ServiceConversion
from app.services import conversion_recovery as recovery
from app.services import conversion_provider as provider
from app.services.nx_service import NxService
from app.services.rebecca_service import RebeccaService, RebeccaAPIError
from test_miniapp import client
from test_build48_panel_recovery import pending_conversion


@pytest.mark.parametrize('kind', ['pasarguard', 'nx', 'rebecca'])
async def test_conversion_source_usage_unknown_blocks_quote(monkeypatch, kind):
    service = SimpleNamespace(get_user=AsyncMock(return_value={
        'username': 'fixture', 'status':'active', 'used_bytes':0, 'data_limit':1000,
        'usage_known':False, 'expire':2000000000
    }))
    monkeypatch.setattr(provider, 'PasarGuardService', lambda:service)
    with pytest.raises(ValueError, match='live usage'):
        await provider.live_source(SimpleNamespace(server_type=kind),
                                   SimpleNamespace(xui_email='fixture'))


async def test_nx_uses_native_users_api_and_rejects_route_errors(monkeypatch):
    server=SimpleNamespace(server_type='nx')
    request=AsyncMock(return_value={'items':[], 'total':0})
    monkeypatch.setattr(NxService,'_request',request)
    assert await recovery.destination_absent(server,'cv1_4')
    assert request.await_args.args[:3] == (server,'GET','/users')
    request.side_effect=RuntimeError('NX API GET /users failed (404).')
    with pytest.raises(RuntimeError):
        await recovery.destination_absent(server,'cv1_4')
    request.side_effect=None
    request.return_value={'total':0} # Missing items is not verified absence.
    with pytest.raises(RuntimeError):
        await recovery.destination_absent(server,'cv1_4')


async def test_rebecca_uses_native_user_missing_contract(monkeypatch):
    server=SimpleNamespace(server_type='rebecca')
    request=AsyncMock(side_effect=RebeccaAPIError(404,'GET',user_missing=True))
    monkeypatch.setattr(RebeccaService,'_request',request)
    assert await recovery.destination_absent(server,'cv1_4')
    assert request.await_args.args[:3] == (server,'GET','/api/user/cv1_4')
    request.side_effect=RebeccaAPIError(404,'GET',user_missing=False)
    with pytest.raises( RebeccaAPIError):
        await recovery.destination_absent(server,'cv1_4')


def test_stale_reservation_promoted_and_fresh_claim_protected(client,monkeypatch):
    _, sessions=client
    from app.bot.handlers.admin import conversion_requests as ui
    monkeypatch.setattr(ui,'SessionLocal',sessions)
    monkeypatch.setattr(ui,'settings',SimpleNamespace(admin_ids=[11]))
    output=AsyncMock()
    monkeypatch.setattr(ui,'edit_or_answer',output)
    mutate=AsyncMock(side_effect=AssertionError('sweep must not mutate panel'))
    monkeypatch.setattr(recovery,'set_enabled',mutate)
    async def run():
        async with sessions() as s:
            now=datetime.utcnow()
            s.add_all([
                ServiceConversion(id=10,source_service_id=1,target_plan_id=1,user_id=1,
                    status='reserved',created_at=now-timedelta(hours=1),
                    error='stage=create_target: processing'),
                ServiceConversion(id=11,source_service_id=2,target_plan_id=1,user_id=1,
                    status='reserved',created_at=now,error='stage=disable_source: processing'),
                ServiceConversion(id=12,source_service_id=99,target_plan_id=1,user_id=1,
                    status='retry_check',created_at=now-timedelta(hours=1)),
            ])
            await s.commit()
        await ui.conversion_requests(SimpleNamespace(data='admin:conversions',from_user=SimpleNamespace(id=11),answer=AsyncMock()))
        buttons=[b for row in output.await_args.kwargs['reply_markup'].inline_keyboard for b in row]
        assert any('#10' in b.text for b in buttons)
        assert any('#12' in b.text for b in buttons)
        assert not any('#11' in b.text for b in buttons)
        async with sessions() as s:
            stale=await s.get(ServiceConversion,10)
            assert stale.status=='needs_review' and recovery.interrupted_review(stale)
            assert stale.error.startswith('stage=create_target:')
            legacy=await s.get(ServiceConversion,12)
            assert legacy.status=='needs_review' and legacy.error.startswith('stage=unknown:')
            assert (await s.get(ServiceConversion,11)).status=='reserved'
        assert await recovery.sweep_abandoned_conversions(sessions)==0
        with pytest.raises(RuntimeError):
            await recovery.mark_conversion_stage(10,sessions,'save_conversion')
        with pytest.raises(ValueError,match='همه|تمام نود'):
            await recovery.release_failed(10,sessions)
        mutate.assert_not_awaited()
    asyncio.run(run())


def test_customer_notice_only_to_owner_after_commit_at_most_once(pending_conversion):
    sessions,*_=pending_conversion
    bot=SimpleNamespace(send_message=AsyncMock())
    async def run():
        service_id=await recovery.complete_existing_sanaei(6,sessions,nodes_verified=True)
        assert await recovery.notify_manual_conversion(6,999,sessions,bot)=='unavailable'
        results=await asyncio.gather(
            recovery.notify_manual_conversion(6,service_id,sessions,bot),
            recovery.notify_manual_conversion(6,service_id,sessions,bot))
        assert 'sent' in results
        assert await recovery.notify_manual_conversion(6,service_id,sessions,bot)=='sent'
        bot.send_message.assert_awaited_once()
        chat,text=bot.send_message.await_args.args
        assert chat==11 and 'fixture-sub' not in text and 'https:' not in text
        assert bot.send_message.await_args.kwargs['reply_markup'].inline_keyboard[0][0].callback_data=='menu:my_services'
    asyncio.run(run())


def test_ambiguous_notice_result_never_replays(pending_conversion):
    sessions,*_=pending_conversion
    bot=SimpleNamespace(send_message=AsyncMock(side_effect=TimeoutError()))
    async def run():
        service_id=await recovery.complete_existing_sanaei(6,sessions,nodes_verified=True)
        assert await recovery.notify_manual_conversion(6,service_id,sessions,bot)=='uncertain'
        assert await recovery.notify_manual_conversion(6,service_id,sessions,bot)=='uncertain'
        bot.send_message.assert_awaited_once()
    asyncio.run(run())


def test_manual_recovery_updates_only_matching_miniapp_operation(pending_conversion):
    from app.database.models import MiniAppOperation
    import uuid
    sessions,*_=pending_conversion
    async def run():
        async with sessions() as s:
            item=await s.get(ServiceConversion,6)
            item.source_remaining_bytes=2000
            item.source_rate_irt=1
            item.target_rate_irt=2
            payload={'service_id':1,'quote':{'source_id':1,'target_plan_id':1,
                'source_remaining_bytes':2000,'expires_at':item.expires_at.isoformat(),
                'source_rate':1,'dest_rate':2}}
            s.add_all([
                MiniAppOperation(id=70,user_id=1,key=str(uuid.uuid4()),kind='public_convert',status='failed',payload=payload),
                MiniAppOperation(id=71,user_id=2,key=str(uuid.uuid4()),kind='public_convert',status='failed',payload=payload),
                MiniAppOperation(id=72,user_id=1,key=str(uuid.uuid4()),kind='public_convert',status='failed',
                    payload={'service_id':2,'quote':payload['quote']})
            ])
            await s.commit()
        service_id=await recovery.complete_existing_sanaei(6,sessions,nodes_verified=True)
        async with sessions() as s:
            op=await s.get(MiniAppOperation,70)
            assert op.status=='done' and op.result['service_id']==service_id
            assert (await s.get(MiniAppOperation,71)).status=='failed'
            assert (await s.get(MiniAppOperation,72)).status=='failed'
            # Lost API response after committing success can be reconstructed
            # from our own durable claim without issuing a second panel write.
            op.status='processing';op.result={}
            await s.commit()
            status,result=await recovery.conversion_operation_result(s,op)
            assert status=='done' and result['service_id']==service_id
    asyncio.run(run())


@pytest.mark.parametrize('kind',['pasarguard','nx','rebecca'])
async def test_manual_target_checks_native_provider_quota_groups_usage(kind):
    expiry=(datetime.utcnow()+timedelta(days=2)).replace(microsecond=0)
    server=SimpleNamespace(server_type=kind,meta={},panel_url='https://fixture.invalid',subscription_url=None)
    plan=SimpleNamespace(inbound_ids=[7])
    item=SimpleNamespace(target_total_bytes=1000,expires_at=expiry)
    from datetime import timezone
    row={'username':'cv1_4','status':'active','used_traffic':0,'data_limit':1000,
        'expire':int(expiry.replace(tzinfo=timezone.utc).timestamp()),'group_ids':[7],
        'subscription_url':'https://fixture.invalid/private'}
    assert (await recovery._verified_account_target(server,plan,'cv1_4',item,row))[:3]==(1000,0,[7])
    for change in ({'username':'another'}, {'usage_known':False}, {'group_ids':[9]}, {'data_limit':1001}):
        with pytest.raises(ValueError):
            await recovery._verified_account_target(server,plan,'cv1_4',item,{**row,**change})
