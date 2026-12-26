"""Build 37 regression cases. External panels, payment endpoints and Telegram are simulated."""
import asyncio
from contextlib import asynccontextmanager
from datetime import datetime,timedelta
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock
from sqlalchemy import select,func
from fastapi import HTTPException
from test_receipts_lab import lab
from test_failed_receipt_inbox import callback,codes
from app.database.models import User,Order,Server,ServerCategory,Plan,ClientService,WalletTransaction
from app.core.config import settings
from app.receipts import worker,approval,matching
from app.receipts.models import ReceiptApproval,ReceiptCredential
from app.api import miniapp_checkout as mini
from app.bot.handlers.admin import pending_receipts as inbox
from app.bot.handlers.public import my_services as renew,buy
from app.services import darvish_bridge as bridge
import pytest
def row(i=1,**kw):
    d=dict(id=i,user_id=1,plan_id=1,amount_irt=385000,payment_method='card:dummy',status='waiting_receipt',payment_card_id=1,receipt_file_id='photo'+str(i),pricing_meta={})
    return Order(**(d|kw))
@pytest.fixture
async def scenario(lab,monkeypatch):
    _,s=lab
    async with s.begin() as db:
        if db.bind.dialect.name!='postgresql':pytest.skip('requires isolated PostgreSQL')
        db.add(Server(id=1,server_type='xui',name='Test',password_encrypted='dummy',username='fixture',panel_url='https://invalid.example'))
        db.add(ServerCategory(id=1,name='Fixture'))
        await db.flush()
        p=await db.get(Plan,1);p.server_id=p.category_id=1;p.duration_days=30;p.volume_gb=1
        u=await db.get(User,1);u.wallet_balance=1000000
        await db.flush()
        for i in [1,2]:db.add(ClientService(id=i,user_id=1,server_id=1,plan_id=1,purchase_category_id=1,client_username='user'+str(i),xui_email='user'+str(i),total_bytes=1024**3,is_active=True,expires_at=datetime.utcnow()+timedelta(days=3)))
    for mod in (buy,mini,inbox,renew,worker,approval):monkeypatch.setattr(mod,'SessionLocal',s)
    monkeypatch.setattr(settings,'ADMIN_IDS','99')
    for mod,keys in [(renew,['notify_paid_order','send_building_notice','edit_or_answer','handle_user_facing_error']),(buy,['notify_paid_order','send_buyer_notice','send_admin_notice','report_bot_error','send_home','send_service_card','ui_message'])]:
        for k in keys:monkeypatch.setattr(mod,k,AsyncMock())
    buy.send_service_card.return_value=NS(message_id=7)
    monkeypatch.setattr(buy,'apply_purchase_commission',AsyncMock(return_value=0))
    bot=NS(id=1,send_photo=AsyncMock(),send_document=AsyncMock(),send_message=AsyncMock(),edit_message_reply_markup=AsyncMock())
    return s,bot

async def test_restart(scenario,monkeypatch):
    s,bot=scenario
    async with s.begin() as db:db.add(row())
    pending=[]
    monkeypatch.setattr(buy,'asyncio',NS(create_task=pending.append))
    await buy.approve_order_cb(callback(bot,data='order:approve:1'))
    assert len(pending)==1
    pending.pop().close()
    async with s.begin() as db:
        o=await db.get(Order,1);o.pricing_meta={**o.pricing_meta,'receipt_processing_started_at':(datetime.utcnow()-timedelta(hours=2)).isoformat()}; o.created_at=datetime.utcnow()-timedelta(hours=2)
    from app.services.order_work import recover_orders
    async with s.begin() as db:
        o=await db.get(Order,1)
        o.pricing_meta={**o.pricing_meta,'work_at':(datetime.utcnow()-timedelta(hours=2)).isoformat()}
    monkeypatch.setattr(buy,'build_service',AsyncMock(side_effect=TimeoutError()))
    await recover_orders(bot,s)
    await recover_orders(bot,s)
    buy.build_service.assert_awaited_once()
    monkeypatch.setattr(settings,'RECEIPTS_ENABLED',True)
    await approval.dispatch()
    monkeypatch.setattr(settings,'RECEIPTS_ENABLED',False)
    await buy.approve_order_cb(callback(bot,data='order:approve:1'))
    await inbox.pending_receipts_detail(callback(bot,data='pending_receipts:order:1'))
    async with s() as db:
        status=(await db.get(Order,1)).status
        assert status=='failed' and not pending

async def test_two_ordinary_renewals(scenario,monkeypatch):
    s,bot=scenario
    barrier=asyncio.Barrier(2)
    async def remote(*a,**kw):
        await asyncio.wait_for(barrier.wait(),timeout=4)
        return {}
    monkeypatch.setattr(renew.XuiService,'renew_client_on_plan',AsyncMock(side_effect=remote))
    async def one(i):
        state=NS(get_data=AsyncMock(return_value={}),update_data=AsyncMock(),clear=AsyncMock())
        cb=callback(bot,uid=55,data=f'svc:renew_pay:{i}:1:wallet')
        await renew.renew_pay(cb,state)
    await asyncio.gather(one(1),one(2))
    async with s() as db:
        paid=list((await db.scalars(select(Order).where(Order.status=='paid'))).all())
        bal=(await db.get(User,1)).wallet_balance
        ledger=await db.scalar(select(func.count(WalletTransaction.id)))
        assert len(paid)==2 and bal==230000 and ledger==2

async def test_backlog(scenario):
    s,bot=scenario
    async with s.begin() as db:db.add_all([row(i) for i in range(1,106)])
    keys=codes(await inbox.pending_receipts_keyboard(99))
    assert 'pending_receipts:list:1:0' in keys
    pages=[codes(await inbox.pending_receipts_keyboard(99,p)) for p in range(6)]
    assert sum(k.startswith('pending_receipts:order:') for page in pages for k in page)==105
    assert 'pending_receipts:order:1' in pages[-1]
    assert 'pending_receipts:order:1' in codes(await inbox.pending_receipts_keyboard(99,0,True))

async def test_ocr(scenario,monkeypatch):
    s,bot=scenario
    t=datetime.utcnow()
    async with s.begin() as db:
        for i in range(1,8):
            o=row(i);db.add(o);await db.flush();await matching.observe(db,o,t-timedelta(seconds=10-i))
    calls=[]
    async def fetch(fid):
        calls.append(fid)
        if fid!='photo1':raise RuntimeError('transient')
        return b'fixture'
    monkeypatch.setattr(worker,'get_receipt_image',fetch)
    for _ in range(3):await worker.tick()
    assert len(calls)==7 and 'photo1' in calls
async def test_bridge_wait(scenario):
    s,bot=scenario
    async with s.begin() as db:
        db.add(row(checkout_key='demo',status='waiting_bridge',receipt_file_id=None,pricing_meta={'miniapp_method':'bridge'}))
    with pytest.raises(HTTPException) as ex:await mini.cancel_order(1,NS(id=1))
    assert ex.value.status_code==409
    async with s.begin() as db:
        assert (await db.get(Order,1)).status=='waiting_bridge'
    assert ex.value.status_code==409
async def test_no_reviewer(scenario,monkeypatch):
    s,bot=scenario
    async with s.begin() as db:db.add(row(receipt_file_id=None,receipt_reviewer_telegram_id=77))
    state=NS(get_data=AsyncMock(return_value={'order_id':1,'username':'test'}),clear=AsyncMock())
    msg=NS(photo=[NS(file_id='photo1')],from_user=NS(id=55,full_name='Fixture',username='test'),bot=bot,answer=AsyncMock())
    bot.send_photo.side_effect=ConnectionError()
    await buy.buy_receipt(msg,state)
    assert buy.ui_message.called and bot.send_photo.await_count>=2
    from app.services.order_work import recover_orders
    await recover_orders(bot,s)
    async with s() as db:
        assert 'review_notice_due' not in (await db.get(Order,1)).pricing_meta
    assert bot.send_message.called
async def test_bridge_backlog(scenario,monkeypatch):
    s,bot=scenario
    async with s.begin() as db:db.add_all([row(i,status='paid',pricing_meta={'miniapp_method':'bridge','buyer_delivery_done':True,'bridge_invoice_id':str(i)}) for i in range(1,102)])
    calls=[]
    async def req(conn,*a,**kw):
        calls.append(conn)
        if conn<=100:raise ConnectionError()
    monkeypatch.setattr(bridge,'request',req)
    monkeypatch.setattr(bridge,'order_connection',lambda o:o.id)
    for _ in range(2):
        async with s() as db:await bridge.report_deliveries(db)
    assert 101 in calls and len(calls)==101

async def test_sales(scenario,monkeypatch):
    s,bot=scenario
    from app.database import session
    from app.services.sales_report import collect_sales_report
    from app.bot.handlers.public.account import credit_wallet
    monkeypatch.setattr(session,'SessionLocal',s)
    async with s.begin() as db:
        u=await db.get(User,1)
        u.wallet_balance=0
        top=row(plan_id=None,payment_method='wallet_topup:all')
        db.add(top);await db.flush()
        await credit_wallet(db,top)
        assert u.wallet_balance==385000
        u.wallet_balance-=385000
        db.add(row(2,payment_method='wallet',status='paid',receipt_file_id=None))
    now=datetime.utcnow()
    report=await collect_sales_report(now-timedelta(days=1),now+timedelta(days=1))
    assert report['total_revenue']==385000 and report['order_count']==1

async def test_pgpanel_notice(scenario,monkeypatch):
    s,bot=scenario
    from app.bot.handlers.admin import panel_reseller_sale as pg
    from app.database.models import PasarGuardPanelOrder
    monkeypatch.setattr(pg,'SessionLocal',s)
    monkeypatch.setattr(pg,'decrypt_text',lambda x:'test')
    fake=AsyncMock(return_value={})
    monkeypatch.setattr(pg.PanelResellerProvisioner,'create_account',fake)
    async with s.begin() as db:
        srv=await db.get(Server,1);srv.server_type='pasarguard';srv.meta={'scope':'all'}
        db.add(PasarGuardPanelOrder(id=1,user_id=1,server_id=1,username='sample',password_encrypted='sample',amount_irt=100,receipt_file_id='photo1',status='pending'))
    cb=callback(bot,data='pgadmin:approve:1')
    cb.answer.side_effect=TimeoutError()
    cb.message.answer=AsyncMock()
    await pg.panel_sale_approve(cb)
    await pg.panel_sale_approve(callback(bot,data='pgadmin:approve:1'))
    async with s() as db:
        status=(await db.get(PasarGuardPanelOrder,1)).status
        assert status=='review_required' and fake.await_count==1

async def test_attention(scenario,monkeypatch):
    s,bot=scenario
    monkeypatch.setattr(settings,'RECEIPTS_ENABLED',True)
    now=approval.now_utc()
    async with s.begin() as db:
        db.add(row(status='processing'));await db.flush()
        key=await db.scalar(select(ReceiptCredential.id).where(ReceiptCredential.actor==99))
        db.add(ReceiptApproval(order_id=1,credential_id=key,actor=99,amount_irt=385000,created_at=now-timedelta(hours=1),started_at=now-timedelta(minutes=21),receipt_digest='a'*64,state='running'))
    await approval.dispatch()
    async with s() as db:
        status=(await db.get(Order,1)).status;job=(await db.get(ReceiptApproval,1)).state
        assert status=='processing' and job=='attention'
    await inbox.order_action(callback(bot,data='work:status:1'))
    async with s() as db:
        assert (await db.get(Order,1)).pricing_meta['work_stage']=='review'

async def test_wallet_queue_aged(scenario,monkeypatch):
    s,bot=scenario
    t=datetime.utcnow()-timedelta(minutes=40)
    async with s.begin() as db:
        db.add(row(status='processing',checkout_key='wk',payment_method='wallet:fixture',pricing_meta={'miniapp_method':'wallet','miniapp_processing_at':t.isoformat()},receipt_file_id=None))
    @asynccontextmanager
    async def fixture():
        yield bot
    monkeypatch.setattr(mini,'telegram_bot',fixture)
    bot.send_message.side_effect=TimeoutError()
    await mini.recover_stalled_wallet_orders()
    bot.send_message.side_effect=None
    await mini.recover_stalled_wallet_orders()
    async with s() as db:
        status=(await db.get(Order,1)).status
        assert status=='failed' and bot.send_message.await_count==1
        assert len((await inbox._visible_receipts(99))[0])==1

async def test_currency_unit(scenario,monkeypatch):
    import httpx
    from app.services import nowpayments_service as pay
    client=AsyncMock(); seen={}
    async def send(url,**kw):
        seen.update(kw['json'])
        return httpx.Response(200,json={'payment_id':'fixture'},request=httpx.Request('POST','https://invalid.example'))
    client.post=send
    @asynccontextmanager
    async def offline(**kw):yield client
    monkeypatch.setattr(pay.httpx,'AsyncClient',offline)
    monkeypatch.setattr(pay.NowPaymentsService,'enabled',lambda _:True)
    await pay.NowPaymentsService().create_payment(order_id=123,amount_irt=120000,description='synthetic')
    assert seen['price_amount']==1200000 and seen['price_currency']=='irr'

async def test_reviewer_notification_only(scenario,monkeypatch):
    s,bot=scenario
    async with s.begin() as db:db.add(row(status='processing'))
    created=AsyncMock()
    async def add(db,user,server,plan,name,**kw):
        await created()
        svc=ClientService(id=9,user_id=1,server_id=1,plan_id=1,sub_link='https://invalid.example/demo',client_username='demo',xui_email='demo')
        db.add(svc);await db.flush()
        return svc,'https://invalid.example/demo'
    monkeypatch.setattr(buy,'build_service',add)
    buy.send_service_card.side_effect=TimeoutError()
    await buy.process_approved_order_background(1,bot,admin_chat_id=99)
    buy.send_service_card.side_effect=None
    await buy.process_approved_order_background(1,bot,admin_chat_id=99)
    async with s() as db:
        o=await db.get(Order,1)
        assert o.status=='paid' and created.await_count==1 and buy.send_service_card.await_count==1 and not o.pricing_meta.get('buyer_delivery_done')
    from app.services.order_work import resend_existing
    async with s.begin() as db:
        o=await db.get(Order,1)
        o.pricing_meta={**o.pricing_meta,'delivery_at':''}
    assert not await resend_existing(s,bot,1,77)
    assert await resend_existing(s,bot,1,99)
    assert not await resend_existing(s,bot,1,99)
    assert created.await_count==1 and buy.send_service_card.await_count==2

async def test_reminder_tracking(scenario,monkeypatch):
    s,bot=scenario
    from app.receipts.models import ReceiptReviewMessage
    monkeypatch.setattr(settings,'RECEIPTS_ENABLED',True)
    bot.send_photo.return_value=NS(message_id=7)
    bot.send_message.return_value=NS(message_id=8)
    @asynccontextmanager
    async def transport():yield bot
    monkeypatch.setattr(mini,'telegram_bot',transport)
    async with s.begin() as db:db.add(row());user=await db.get(User,1)
    await mini.resend_order(1,user)
    async with s() as db:
        n=await db.scalar(select(func.count(ReceiptReviewMessage.id)))
        assert bot.send_message.called and n==1

async def test_commission(scenario,monkeypatch):
    s,bot=scenario
    from app.services import referral_service as ref
    async def conf(name,default):return '10' if 'percent' in name else '1'
    monkeypatch.setattr(ref,'get_setting_value',conf)
    async with s.begin() as db:
        db.add(row(status='paid'))
        db.add_all([User(id=i,telegram_id=100+i,referred_by_user_id=1) for i in [2,3]])
    barrier=asyncio.Barrier(2)
    async def apply(i):
        async with s.begin() as db:
            await db.get(User,1)
            await asyncio.wait_for(barrier.wait(),5)
            x=await ref.apply_purchase_commission(db,await db.get(User,i),100000,order_id=i)
            assert x==10000
    await asyncio.gather(apply(2),apply(3))
    async with s.begin() as db:
        assert await ref.apply_purchase_commission(db,await db.get(User,2),100000,order_id=2)==0
    async with s() as db:
        total=await db.scalar(select(func.sum(WalletTransaction.amount_irt)))
        diff=(await db.get(User,1)).wallet_balance-1000000
        assert total==20000 and diff==20000

async def test_unsettled_failed(scenario,monkeypatch):
    s,bot=scenario
    async with s.begin() as db:db.add(row(status='processing'))
    monkeypatch.setattr(buy,'build_service',AsyncMock(side_effect=TimeoutError()))
    await buy.process_approved_order_background(1,bot,admin_chat_id=99)
    await inbox.pending_receipts_detail(callback(bot,data='pending_receipts:order:1'))
    opts=codes(bot.send_photo.await_args.kwargs['reply_markup'])
    assert 'order:approve:1' not in opts and 'order:reject:1' not in opts
    assert 'work:probe:1' in opts
    await buy.approve_order_cb(callback(bot,data='order:approve:1'))
    buy.build_service.assert_awaited_once()

async def test_commit_remote_gap(scenario,monkeypatch):
    s,bot=scenario
    async with s.begin() as db:db.add(row(status='processing'))
    remote=[]
    async def add(db,user,server,plan,name,**kw):
        remote.append('provider ack')
        svc=ClientService(id=9,user_id=1,server_id=1,plan_id=1,sub_link='https://invalid.example/demo',client_username='demo',xui_email='demo')
        db.add(svc);await db.flush()
        return svc,'https://invalid.example/demo'
    monkeypatch.setattr(buy,'build_service',add)
    buy.apply_purchase_commission.side_effect=RuntimeError('synthetic transient failure')
    await buy.process_approved_order_background(1,bot,admin_chat_id=99)
    async with s() as db:
        o=await db.get(Order,1)
        assert len(remote)==1 and o.status=='paid' and o.service_id==9 and o.pricing_meta['commission_pending']


async def test_explicit_draft_deadline_only(scenario,monkeypatch):
    from app.services.order_work import expire_card_drafts, set_card_deadline
    s,_=scenario
    due={'draft_until':(datetime.utcnow()-timedelta(days=1)).isoformat()}
    monkeypatch.setattr(settings,'CARD_DRAFT_TTL_HOURS',1)
    async with s.begin() as db:
        future=row(4,receipt_file_id=None)
        set_card_deadline(future)
        db.add_all([row(1,receipt_file_id=None,pricing_meta=due),row(2,pricing_meta=due),
                    row(3,receipt_file_id=None),future,row(5,receipt_file_id=None,pricing_meta=due,external_payment_id='2')])
    await asyncio.gather(expire_card_drafts(s),expire_card_drafts(s))
    async with s() as db:
        assert list(await db.scalars(select(Order.status).order_by(Order.id)))==['cancelled']+['waiting_receipt']*4


async def test_expired_zero_vs_partial_and_late_payment(scenario,monkeypatch):
    from app.api import main
    s,_=scenario
    monkeypatch.setattr(main,'SessionLocal',s)
    monkeypatch.setattr(settings,'NOWPAYMENTS_IPN_SECRET','synthetic')
    monkeypatch.setattr(main.NowPaymentsService,'verify_ipn',lambda *args:True)
    data={'payment_id':'101','order_id':'1','payment_status':'expired','price_amount':'3850000',
          'price_currency':'irr','actually_paid':'0.3'}
    monkeypatch.setattr(main.NowPaymentsService,'get_payment',AsyncMock(return_value=data))
    req=NS(json=AsyncMock(return_value=data),body=AsyncMock(return_value=b'{}'))
    async with s.begin() as db:
        db.add(row(status='waiting_crypto',payment_method='crypto:sample',external_payment_id='101',receipt_file_id=None))
    with pytest.raises(HTTPException) as exc:
        await main.nowpayments_ipn(req,'synthetic')
    assert exc.value.status_code==409
    data['actually_paid']='0'
    assert (await main.nowpayments_ipn(req,'synthetic'))['status']=='expired'
    assert (await main.nowpayments_ipn(req,'synthetic'))['status']=='already_processed'
    data.update(payment_status='finished',actually_paid='1')
    assert (await main.nowpayments_ipn(req,'synthetic'))['status']=='review'
    async with s() as db:
        assert (await db.get(Order,1)).status=='failed'


async def test_offline_error_report_retries_only_summary(scenario,monkeypatch):
    from app.services import error_backup
    from app.database.models.core import ErrorRetry
    s,bot=scenario
    ticket=await error_backup._enqueue('order_id=42 stage=buyer_delivery PRIVATE_TEST_VALUE',s)
    async with s.begin() as db:
        item=await db.get(ErrorRetry,ticket)
        assert 'PRIVATE_TEST_VALUE' not in item.summary and 'order_id=42' in item.summary
        item.due=datetime.utcnow()-timedelta(seconds=30)
    deliver=AsyncMock(return_value='sent')
    monkeypatch.setattr(error_backup,'_deliver',deliver)
    await error_backup.retry_errors(bot,s)
    await error_backup.retry_errors(bot,s)
    deliver.assert_awaited_once()
    async with s() as db:assert await db.get(ErrorRetry,ticket) is None


async def test_stalled_panel_order_is_read_only(scenario,monkeypatch):
    from app.bot.handlers.admin import panel_reseller_sale as pg
    from app.services.order_work import recover_orders
    from app.database.models import PasarGuardPanelOrder
    s,bot=scenario
    monkeypatch.setattr(pg,'SessionLocal',s)
    monkeypatch.setattr(settings,'RECEIPTS_ENABLED',False)
    monkeypatch.setattr(settings,'RECEIPTS_TEST_ENABLED',False)
    async with s.begin() as db:
        srv=await db.get(Server,1)
        srv.server_type='pasarguard'
        db.add(PasarGuardPanelOrder(id=1,user_id=1,server_id=1,username='sample',password_encrypted='sample',
                amount_irt=100,receipt_file_id='photo1',status='processing',reviewed_at=datetime.utcnow()-timedelta(hours=1)))
    await recover_orders(bot,s)
    mock=AsyncMock()
    mock.client._request.return_value={'admins':[]}
    monkeypatch.setattr(pg,'PanelResellerProvisioner',lambda:mock)
    await pg.panel_sale_probe(callback(bot,uid=77,data='pgadmin:probe:1'))
    mock.client._request.assert_not_awaited()
    await pg.panel_sale_probe(callback(bot,data='pgadmin:probe:1'))
    assert mock.client._request.await_args.args[1]=='GET'
    mock.create_account.assert_not_awaited()
    async with s() as db:assert (await db.get(PasarGuardPanelOrder,1)).status=='review_required'


async def test_wallet_timeout_reserves_once_and_rejects_replay(scenario,monkeypatch):
    s,bot=scenario
    monkeypatch.setattr(buy,'get_service_username_error',AsyncMock(return_value=None))
    monkeypatch.setattr(buy,'build_service',AsyncMock(side_effect=TimeoutError()))
    monkeypatch.setattr(buy,'ui_callback_message',AsyncMock())
    state=NS(get_data=AsyncMock(return_value=dict(plan_id=1,server_id=1,username='sample')),
             set_state=AsyncMock(),update_data=AsyncMock(),clear=AsyncMock())
    cb=callback(bot,uid=55,data='pay:wallet')
    await buy.buy_payment(cb,state)
    await buy.buy_payment(cb,state)
    async with s() as db:
        item=(await db.scalars(select(Order))).one()
        assert item.status=='failed' and item.pricing_meta['work_stage']=='review'
        assert (await db.get(User,1)).wallet_balance==615000
        assert (await db.scalars(select(WalletTransaction.amount_irt))).one()==-385000
    buy.build_service.assert_awaited_once()


async def test_additive_schema_upgrade_twice(scenario):
    from app.database.order_upgrade import ensure_order_columns
    s,_=scenario
    # lab owns a fresh, random PostgreSQL schema. A temporary schema shadows the lab tables.
    async with s.kw['bind'].begin() as conn:
        await conn.exec_driver_sql('CREATE TEMP TABLE orders (id INTEGER PRIMARY KEY, status TEXT)')
        await conn.exec_driver_sql('CREATE TEMP TABLE wallet_transactions (id INTEGER PRIMARY KEY, amount_irt BIGINT)')
        await conn.exec_driver_sql("INSERT INTO orders VALUES (1, 'paid')")
        await conn.exec_driver_sql('INSERT INTO wallet_transactions VALUES (1, 200)')
        await ensure_order_columns(conn)
        await ensure_order_columns(conn)
        result=await conn.exec_driver_sql('SELECT status,paid_at,payment_intent FROM orders')
        assert result.one()==('paid',None,None)
        result=await conn.exec_driver_sql('SELECT amount_irt,commission_order_id FROM wallet_transactions')
        assert result.one()==(200,None)
        result=await conn.exec_driver_sql('SELECT operation_id FROM wallet_transactions')
        assert result.scalar_one() is None


async def test_admin_json_does_not_expose_provisioning_fields(scenario):
    from app.api.admin_web import order_json
    order=row(external_invoice_url='mtpass:synthetic',pricing_meta={
        'miniapp_password':'private','work_token':'private','review_nonce':'private','currency':'IRT'})
    output=order_json(order)
    assert output['external_invoice_url'] is None
    assert output['pricing_meta']=={'currency':'IRT'}


def test_delivery_records_confirmation_and_refuses_warning_only():
    from app.services.order_work import delivery_evidence
    assert delivery_evidence(NS(message_id=128))['delivery_message_id']==128
    for missing in (False, None, True, object(), NS(message_id=0), NS(message_id=True)):
        with pytest.raises(RuntimeError):
            delivery_evidence(missing)


async def test_wallet_operation_identity_and_invalid_amounts(scenario):
    from app.services.wallet_service import WalletService,RepeatedAdjustment
    from app.database.models import WalletTransaction
    from sqlalchemy import func,select
    sessions,_=scenario
    service=WalletService()

    async def apply(method,amount,key):
        async with sessions() as db:
            user=await db.get(User,1)
            try:
                await method(db,user,amount,'test',operation_id=key)
            except RepeatedAdjustment:
                return False
            return True

    for method,key in ((service.add_balance,'test-credit'),(service.charge,'test-debit')):
        results=await asyncio.gather(*(apply(method,200,key) for _ in range(2)))
        assert sorted(results)==[False,True]
        for amount in (-1,0,True,2**63):
            with pytest.raises(ValueError):
                await apply(method,amount,'bad')
        with pytest.raises(ValueError):
            await apply(method,201,key)
    async with sessions() as db:
        assert (await db.get(User,1)).wallet_balance==1000000
        assert await db.scalar(select(func.count()).select_from(WalletTransaction))==2


async def test_two_delivery_requests_only_one_telegram_send(scenario,monkeypatch):
    from app.bot.handlers.admin import panel_reseller_sale as pg
    from app.database.models import PasarGuardPanelOrder
    s,bot=scenario
    monkeypatch.setattr(pg,'SessionLocal',s)
    monkeypatch.setattr(pg,'decrypt_text',lambda value:'fixture')
    monkeypatch.setattr(pg,'login_url',lambda server:'https://example.invalid')
    async with s.begin() as db:
        db.add(PasarGuardPanelOrder(id=1,user_id=1,server_id=1,username='sample',password_encrypted='sample',
                admin_id=4,amount_irt=100,receipt_file_id='photo1',status='delivery_pending'))
    bot.send_message.return_value=NS(message_id=7)
    answers=await asyncio.gather(pg._deliver(bot,1),pg._deliver(bot,1))
    assert sorted(answers)==[False,True]
    bot.send_message.assert_awaited_once()
    async with s() as db:
        assert (await db.get(PasarGuardPanelOrder,1)).status=='approved'


async def test_delayed_error_does_not_change_destination(scenario,monkeypatch):
    from app.services import error_backup
    from app.database.models.core import ErrorRetry,Setting
    s,bot=scenario
    ticket=await error_backup._enqueue('order_id=42',s)
    async with s.begin() as db:
        item=await db.get(ErrorRetry,ticket)
        item.due=datetime.utcnow()-timedelta(seconds=30)
        db.add(Setting(key='backup_chat_id',value='-1234'))
    status=await error_backup.diagnostics(s)
    assert status['pending']==1 and status['oldest']
    deliver=AsyncMock()
    monkeypatch.setattr(error_backup,'_deliver',deliver)
    await error_backup.retry_errors(bot,s)
    deliver.assert_not_awaited()
    async with s() as db:
        assert (await db.get(ErrorRetry,ticket)).attempts==1
