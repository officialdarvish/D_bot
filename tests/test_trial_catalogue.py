"""Exercise the actual catalogue, web save endpoint and shared durable trial gate."""
import asyncio
import json
from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from sqlalchemy import select, func
from starlette.requests import Request

from test_miniapp import client
from test_miniapp_trial_video import trials, H, OTHER, selection
from app.api import miniapp_actions as actions, admin_web as web
from app.bot.handlers.public import test_account as trial
from app.database.models import User, MiniAppOperation, TestAccountUsage as Usage, ClientService, Server, ServerCategory, Setting
from app.services import trial_catalog as catalog
from app.services.trial_provision import inspect_remote,proof,create_remote


def route(cid=1,enabled=True,sid=1,ids=(5,)):
    return dict(id=cid,enabled=enabled,targets=[dict(server_id=sid,inbound_ids=list(ids))])


def rules(*cats,kind='v2ray',enabled=True):
    return dict(id=catalog.kind_id(kind),enabled=enabled,categories=list(cats))


async def save(sessions,rows):
    async with sessions() as s:
        value=await catalog.validate_settings(s,json.dumps(rows))
        await s.merge(Setting(key=catalog.POLICY,value=value))
        await s.commit()


def test_web_save_preserves_legacy_restricts_routes_and_leaves_sales_untouched(trials,monkeypatch):
    c,sessions,*_=trials
    monkeypatch.setattr(web,'SessionLocal',sessions)
    request=Request({'type':'http','headers':[(b'accept',b'application/json')],'method':'POST','path':'/admin/test-account/save'})
    async def publish(rows):
        return await web.test_account_save(request,enabled='1',button_visible='1',volume_gb='0.25',duration_days=3,catalogue_json=json.dumps(rows))
    async def scenario():
        async with sessions() as s:
            await s.delete(await s.get(Setting,catalog.POLICY))
            s.add_all([Setting(key='test_account_server_id',value='1'),Setting(key='test_account_inbound_ids',value='5')])
            await s.commit()
        data=await web.api_v2_test_account()
        assert not data['configured']
        first=data['catalogue'][0]['categories'][0]
        assert not first['enabled'] and first['targets'][0]['inbound_ids']==[5]
        assert (await publish([rules(route())])).status_code==200
        for bad in [route(sid=2),route(ids=[7,99]),route(ids=[]),route(cid=2),route(cid=99)]:
            assert (await publish([rules(bad)])).status_code==409
        async with sessions() as s:
            assert (await s.get(Setting,'test_account_inbound_ids')).value=='5'
            assert (await catalog.resolve(s,catalog.kind_id('v2ray'),1))[1:]==(.25,3)
            s.add(ServerCategory(id=3,name='New',server_id=1))
            await s.commit()
            assert [x['id'] for x in (await catalog.catalogue(s))[0]['categories']]==[1]
        assert (await publish([rules(route(enabled=False))])).status_code==200
        async with sessions() as s:
            assert (await s.get(ServerCategory,1)).is_active
            assert not await catalog.catalogue(s)
    asyncio.run(scenario())
    assert c.get('/api/miniapp/trial',headers=H).json()['types']==[]
    assert c.post('/api/miniapp/trial',headers=H,json=selection()).status_code==409


def test_catalogue_bindings_group_order_and_fallback(trials,monkeypatch):
    c,sessions,*_=trials
    from app.bot.handlers.public import buy
    monkeypatch.setattr(buy,'get_public_service_types',AsyncMock(return_value=[('v2ray','A','xui'),('other','B','xui')]))
    async def scenario():
        async with sessions() as s:
            s.add_all([ServerCategory(id=3,name='Second',server_ids=[1,3]),ServerCategory(id=4,name=' second ',server_id=1),
                Server(id=3,name='Another',server_type='xui',panel_url='https://example.invalid',username='fixture',
                       password_encrypted='fixture',meta={'inbound_ids':[5]}),
                Setting(key='category_order_public',value='3,1'),Setting(key='category_service_type:3',value='service_type:custom:v2ray')])
            await s.commit()
        pair=route(4)
        pair['targets'].append(route(sid=3)['targets'][0])
        await save(sessions,[rules(route(),pair),rules(kind='other',enabled=False)])
        async with sessions() as s:
            menu=await catalog.catalogue(s)
            assert [x['id'] for x in menu[0]['categories']]==[4,1]
            assert len(menu)==1
            with pytest.raises(catalog.TrialUnavailable):
                await catalog.resolve(s,catalog.kind_id('other'),4)
            (await s.get(Server,1)).is_active=False
            await s.commit()
            assert (await catalog.resolve(s,catalog.kind_id('v2ray'),4))[0]['server_id']==3
    asyncio.run(scenario())


@pytest.mark.parametrize('change',['category','server','inbound','deleted','type','policy','scope','button','renamed','endpoint'])
def test_queue_revalidates_before_writing(trials,change,monkeypatch):
    c,sessions,_,calls,_=trials
    body=selection()
    assert c.post('/api/miniapp/trial',headers=H,json=body).status_code==200
    async def mutate():
        async with sessions() as s:
            cat=await s.get(ServerCategory,1)
            server=await s.get(Server,1)
            if change=='category':cat.is_active=False
            if change=='renamed':cat.name='Replacement'
            if change=='endpoint':server.panel_url='https://replacement.invalid'
            if change=='deleted':await s.delete(cat)
            if change=='server':server.is_active=False
            if change=='inbound':server.meta={'inbounds':[{'id':5,'enable':False},7]}
            if change=='scope':server.meta={'scope':'reseller','inbound_ids':[5]}
            if change=='policy':(await s.get(Setting,catalog.POLICY)).value='{}'
            if change=='button':s.add(Setting(key='test_account_enabled',value='0'))
            if change=='type':
                from app.bot.handlers.public import buy
                monkeypatch.setattr(buy,'get_public_service_types',AsyncMock(return_value=[]))
            await s.commit()
        await actions.process_operations()
        async with sessions() as s:
            assert not await s.scalar(select(Usage.id))
            assert (await trial.latest(s,1)).status=='failed'
    asyncio.run(mutate())
    assert not calls
    assert c.post('/api/miniapp/trial',headers=H,json=selection()).status_code==409


def test_concurrent_bot_and_app_and_workers(trials):
    c,sessions,_,calls,_=trials
    async def attempt(origin):
        async with sessions() as s:
            user=await s.get(User,1)
            try:
                op=await trial.enqueue(s,user,origin,catalog.kind_id('v2ray'),1,0,origin=origin)
                return op.id
            except catalog.TrialUnavailable:
                return None
    async def scenario():
        results=await asyncio.gather(attempt('bot'),attempt('miniapp'))
        ids=set(results)
        assert len(ids)==1 and None not in ids
        oid=ids.pop()
        bot=SimpleNamespace(send_message=AsyncMock())
        await asyncio.gather(*(trial.process_trial(bot,oid) for _ in range(4)))
        await trial.process_trial(bot,oid)
        async with sessions() as s:
            assert await s.scalar(select(func.count(Usage.id)))==1
            assert await s.scalar(select(func.count(ClientService.id)).where(ClientService.plan_id.is_(None)))==1
        assert not await trial.deliver(bot,oid,22)
        assert not await trial.deliver(bot,oid,999)
    asyncio.run(scenario())
    assert calls==[(1,.2)]
    assert c.post('/api/miniapp/trial',headers=H,json={**selection(),'server_id':1}).status_code==422
    assert c.post('/api/miniapp/trial',headers=H,json=selection(1)).status_code==409


def test_bot_keyboard_and_stale_server_callback(trials,monkeypatch):
    c,sessions,_,calls,_=trials
    page=AsyncMock()
    monkeypatch.setattr(trial,'ui_page',page)
    message=SimpleNamespace(chat=SimpleNamespace(id=11),message_id=14)
    cb=SimpleNamespace(message=message,from_user=SimpleNamespace(id=11),answer=AsyncMock(),data='trial:server:1')
    asyncio.run(trial.test_account_cb(cb))
    assert page.await_args.args[1]==trial.TYPE_PROMPT and not calls
    buttons=page.await_args.kwargs['reply_markup'].inline_keyboard
    assert buttons[-1][0].callback_data=='back:main'
    cb.data=buttons[0][0].callback_data
    asyncio.run(trial.test_account_cb(cb))
    assert page.await_args.args[1]==trial.CATEGORY_PROMPT
    buttons=page.await_args.kwargs['reply_markup'].inline_keyboard
    assert buttons[-1][0].callback_data==trial.CB_TEST_ACCOUNT
    cb.data=buttons[0][0].callback_data
    asyncio.run(save(sessions,[rules(route(enabled=False))]))
    asyncio.run(trial.test_account_cb(cb))
    assert not calls and page.await_args.args[1]==trial.EMPTY_TEXT


def test_timeout_review_rechecks_without_writing_or_leaking(trials,monkeypatch):
    c,sessions,*_=trials
    import app.bot.error_reporting as reports
    create=AsyncMock(side_effect=TimeoutError())
    monkeypatch.setattr(trial,'create_remote',create)
    op=c.post('/api/miniapp/trial',headers=H,json=selection()).json()
    asyncio.run(actions.process_operations())
    after=c.get('/api/miniapp/trial',headers=H).json()
    assert after['operation']['result']['review'] and not after['can_request']
    reports.report_bot_error.assert_awaited_once()
    assert 'Test account' in reports.report_bot_error.await_args.kwargs['context']
    assert c.post(f"/api/miniapp/trial/{op['id']}/check",headers=OTHER,json={}).status_code==409
    async def reset():
        async with sessions() as s:
            await s.execute(catalog.resettable_trials())
            await s.commit()
            assert await s.scalar(select(Usage.id))
    asyncio.run(reset())
    trial.inspect_remote.return_value=dict(username='test_000001',uuid='fixture',sub_link='https://example.invalid/test')
    assert c.post(f"/api/miniapp/trial/{op['id']}/check",headers=H,json={}).status_code==200
    asyncio.run(actions.process_operations())
    data=c.get('/api/miniapp/trial',headers=H).json()
    assert data['operation']['status']=='done' and len(data['services'])==1
    assert create.await_count==1 and trial.inspect_remote.await_count==2


def test_xui_disables_unrestricted_fallback_and_checks_proof(monkeypatch):
    from app.services.xui_service import XuiService
    marker='fixture'
    server=SimpleNamespace(server_type='xui')
    a=dict(target=dict(inbound_ids=[5]),volume=1,days=1,expiry=int(datetime.now().timestamp())+86400,
           proof=proof(marker),name='test_1')
    post=AsyncMock(return_value={'sub_id':marker,'sub_link':'https://example.invalid/test','inbound_ids':[5]})
    monkeypatch.setattr(XuiService,'create_client_on_inbounds',post)
    asyncio.run(create_remote(server,a,marker))
    assert post.await_args.kwargs['automatic'] is False
    row=dict(email='test_1',enable=True,subId='wrong',inboundIds=[5],totalGB=1024**3,expiryTime=a['expiry']*1000)
    monkeypatch.setattr(XuiService,'find_client_any',AsyncMock(return_value={'client':row}))
    monkeypatch.setattr(XuiService,'build_subscription_link',lambda *args:'https://example.invalid/test')
    assert asyncio.run(inspect_remote(server,a)) is None
    row['subId']=marker
    assert asyncio.run(inspect_remote(server,a))
    row['inboundIds']=[7]
    assert asyncio.run(inspect_remote(server,a)) is None


def test_customized_prompts_match_bot_and_miniapp():
    from pathlib import Path
    from app.bot.custom_texts import build_catalog
    items={i.default for i in build_catalog(force=True)}
    copy=json.loads((Path(__file__).parents[1]/'frontend/lib/miniapp-copy-catalog.json').read_text())
    for key,text in [('choose_type',trial.TYPE_PROMPT),('choose_category',trial.CATEGORY_PROMPT),
                     ('ca7830eb60',trial.WAIT_TEXT),('ready',trial.READY_TEXT)]:
        assert text in items and copy['trial.text.'+key]['text']==text
    assert {trial.BACK_BUTTON,trial.CHECK_BUTTON,trial.REDELIVER_BUTTON}<=items


def test_recovery_after_write_never_reissues_create(trials):
    c,sessions,_,calls,_=trials
    oid=c.post('/api/miniapp/trial',headers=H,json=selection()).json()['id']
    async def simulate_crash():
        async with sessions() as s:
            op=await s.get(MiniAppOperation,oid)
            op.status='processing'
            op.payload={**op.payload,'phase':'writing','proof':proof('fixture'),'name':'test_000001',
                        'volume':.2,'days':1,'expiry':int(datetime.now().timestamp())+86400}
            op.updated_at=datetime.utcnow()-timedelta(minutes=18)
            await s.commit()
        await actions.recover_operations()
        await actions.process_operations()
        async with sessions() as s:
            op=await s.get(MiniAppOperation,oid)
            assert op.result['review'] and op.status=='failed'
            assert (await s.execute(catalog.resettable_trials())).rowcount==0
    asyncio.run(simulate_crash())
    assert not calls and trial.inspect_remote.await_count==1


def test_replaced_worker_cannot_write_after_resume(trials,monkeypatch):
    c,sessions,_,calls,_=trials
    oid=c.post('/api/miniapp/trial',headers=H,json=selection()).json()['id']
    real=trial._next_test_client_name
    async def scenario():
        paused=asyncio.Event()
        wake=asyncio.Event()
        async def sleepy():
            name=await real()
            paused.set()
            await wake.wait()
            return name
        monkeypatch.setattr(trial,'_next_test_client_name',sleepy)
        bot=SimpleNamespace(send_message=AsyncMock())
        old=asyncio.create_task(trial.process_trial(bot,oid))
        await asyncio.wait_for(paused.wait(),5)
        async with sessions() as s:
            op=await s.get(MiniAppOperation,oid)
            op.updated_at=datetime.utcnow()-timedelta(minutes=18)
            await s.commit()
        await actions.recover_operations()
        paused.clear()
        new=asyncio.create_task(trial.process_trial(bot,oid))
        await asyncio.wait_for(paused.wait(),5)
        wake.set()
        await asyncio.gather(old,new)
        async with sessions() as s:
            op=await s.get(MiniAppOperation,oid)
            assert op.status=='done' and op.payload['name']=='test_000002'
    asyncio.run(scenario())
    assert len(calls)==1


def test_disabling_only_miniapp_prevents_queued_provisioning(trials):
    c,sessions,_,calls,_=trials
    c.post('/api/miniapp/trial',headers=H,json=selection()).raise_for_status()
    async def hide():
        async with sessions() as s:
            await s.merge(Setting(key='miniapp_config',value='{"show_trial":false}'))
            await s.commit()
        await actions.process_operations()
        async with sessions() as s:
            assert not await s.scalar(select(Usage.id))
            assert await catalog.catalogue(s)
    asyncio.run(hide())
    assert not calls
    assert c.get('/api/miniapp/trial',headers=H).status_code==403
    assert c.post('/api/miniapp/trial',headers=H,json=selection()).status_code==403


def test_pasarguard_requires_an_exact_trial_template(monkeypatch):
    from app.services.pasarguard_service import PasarGuardService
    meta={'inbound_ids':[1,2],'pasarguard_require_template':True,'pasarguard_allowed_template_ids':[3,4],
          'pasarguard_templates':[{'id':3,'group_ids':[1,2]},{'id':4,'group_ids':[1]}]}
    server=SimpleNamespace(meta=meta,server_type='pasarguard',is_active=True)
    assert not catalog.usable(server,[2])
    assert catalog.usable(server,[1])
    post=AsyncMock(return_value={'sub_link':'https://example.invalid','inbound_ids':[1]})
    monkeypatch.setattr(PasarGuardService,'create_user_on_plan',post)
    a=dict(target=dict(inbound_ids=[1]),volume=.2,days=1,name='test_000001')
    asyncio.run(create_remote(server,a,'fixture'))
    assert post.await_args.args[0].meta['pasarguard_allowed_template_ids']==[4]
    assert server.meta['pasarguard_allowed_template_ids']==[3,4]


@pytest.mark.parametrize('message,confirmed',[
    ('PasarGuard API POST /api/user failed (403): denied',True),
    ('NX API POST /users failed (422).',True),
    ('Rebecca API POST failed (400).',True),
    ('PasarGuard API GET /api/user failed (403): denied',False),
    ('PasarGuard API POST /api/user failed (500): unknown',False),
    ('NX API POST /users failed (408).',False),
])
def test_definitive_and_ambiguous_failures(message,confirmed):
    assert trial.rejected(RuntimeError(message)) is confirmed
