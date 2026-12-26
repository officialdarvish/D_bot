"""Isolated test-APK acceptance: only ordinary D BOT Order rows are observed."""
import asyncio
from base64 import b64encode
from hashlib import sha256
import time
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
import os
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import httpx
import pytest
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.core.config import settings
from app.database.base import Base
from app.database.models import Order, PaymentCard, Plan, User
from app.receipts import api as routes, bot as telegram
from app.receipts.license_client import scope_for
from app.receipts.matching import consume_simulated_commands, lock_account, observe, reconcile, record_extraction
from app.receipts.models import ReceiptAccount, ReceiptAudit, ReceiptCase, ReceiptCommand, ReceiptCredential, ReceiptObservation, ReceiptPairing, ReceiptSignal
from app.receipts.parse import Extracted, extract_receipt

PAID = datetime(2026, 12, 14, 6, 32)  # 10:02 in Asia/Tehran
LIVE = {'state': 'active', 'id': '1234567890abcdef'}
OWNER = 'o' * 43
REVIEWER = 'r' * 43
DEVICE = 'd' * 43


DEVICE_KEY = ec.generate_private_key(ec.SECP256R1())
PUBLIC = DEVICE_KEY.public_key().public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)


async def sign_live_request(request):
    if not settings.RECEIPTS_ENABLED or 'authorization' not in request.headers:
        return
    token = request.headers['authorization'].split()[-1]
    stamp, nonce = str(int(time.time())), uuid4().hex
    message = '\n'.join(('dbot-apk-v1', request.method, request.url.raw_path.decode(), stamp, nonce,
                         sha256(token.encode()).hexdigest(), sha256(request.content).hexdigest()))
    signature = DEVICE_KEY.sign(message.encode(), ec.ECDSA(hashes.SHA256()))
    request.headers.update({'X-Apk-Key': b64encode(PUBLIC).decode(), 'X-Apk-Time': stamp,
                            'X-Apk-Nonce': nonce, 'X-Apk-Signature': b64encode(signature).decode()})


@pytest.fixture
async def lab(tmp_path, monkeypatch):
    # Explicit opt-in only. Never drop or recreate an existing application's tables.
    url = os.getenv('RECEIPTS_TEST_POSTGRES')
    if url:
        schema = 'receipts_test_' + uuid4().hex
        admin = create_async_engine(url)
        async with admin.begin() as conn:
            await conn.execute(text(f'CREATE SCHEMA {schema}'))
        eng = create_async_engine(url, connect_args={'server_settings': {'search_path': schema}})
    else:
        eng = create_async_engine('sqlite+aiosqlite:///' + str(tmp_path / 'receipts.sqlite'))
    sessions = async_sessionmaker(eng, expire_on_commit=False)
    from app.receipts import approval
    monkeypatch.setattr(settings, 'RECEIPTS_ENABLED', False)
    monkeypatch.setattr(settings, 'RECEIPTS_TEST_ENABLED', True)
    monkeypatch.setattr(settings, 'RECEIPTS_LICENSE_URL', 'https://issuer.example.org')
    monkeypatch.setattr(settings, 'RECEIPTS_TEST_BOT_USERNAME', 'test_receipts_bot')
    monkeypatch.setattr(settings, 'RECEIPTS_TEST_CUSTOMER_IDS', '55')
    monkeypatch.setattr(settings, 'PUBLIC_BASE_URL', 'https://receipts.test')
    monkeypatch.setattr(settings, 'TZ', 'Asia/Tehran')
    monkeypatch.setattr(settings, 'OWNER_IDS', '99')
    monkeypatch.setattr(settings, 'SELLER_IDS', '88')
    monkeypatch.setattr(routes, 'SessionLocal', sessions)
    monkeypatch.setattr(telegram, 'SessionLocal', sessions)
    monkeypatch.setattr(routes, 'now_utc', lambda: PAID + timedelta(minutes=23))
    monkeypatch.setattr(approval, 'now_utc', routes.now_utc)
    async with eng.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    async with sessions.begin() as session:
        session.add_all([User(id=1, telegram_id=55), Plan(id=1, title='Fixture', price_irt=385_000),
                         PaymentCard(id=1, card_number='9999999999994821', owner_name='Test', server_type='all')])
        await session.flush()
        session.add(ReceiptAccount(card_id=1, suffix='4821', source_package='bank.fixture', source_title='واریز موفق',
                                   mode='auto', paused=False, ceiling=500_000))
        await session.flush()
        for token, role, actor in [(OWNER, 'review', 99), (REVIEWER, 'review', 88), (DEVICE, 'device', None)]:
            session.add(ReceiptCredential(digest=routes.access_digest(token, 'test'), role=role, actor=actor,
                                          card_id=1 if role == 'device' else None, expires_at=PAID + timedelta(days=1)))
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=routes.api), event_hooks={'request': [sign_live_request]}, base_url='https://receipts.test') as client:
        yield client, sessions
    await eng.dispose()
    if url:
        async with admin.begin() as conn:
            await conn.execute(text(f'DROP SCHEMA {schema} CASCADE'))
        await admin.dispose()


async def enable_live_access(sessions, monkeypatch):
    # Fixtures represent separately provisioned credentials on the licensed panel.
    monkeypatch.setattr(settings, 'RECEIPTS_ENABLED', True)
    async with sessions.begin() as s:
        for token in (OWNER, REVIEWER, DEVICE):
            key = await s.scalar(select(ReceiptCredential).where(
                ReceiptCredential.digest == routes.access_digest(token, 'test')))
            key.digest = routes.access_digest(token + ':' + sha256(PUBLIC).hexdigest(), scope_for(LIVE))


def auth(token):
    return {'Authorization': f'Bearer {token}'}


def notice(**overrides):
    return dict(event_id=str(uuid4()), kind='credit', source_package='bank.fixture', suffix='4821',
                amount_irt=385_000, transaction_at=PAID.replace(tzinfo=timezone.utc).isoformat()) | overrides


async def seed(sessions, ident=1042, extracted=Extracted(385_000,'4821',PAID,None), amount=385_000, method='card:fixture'):
    async with sessions.begin() as session:
        order = Order(id=ident, user_id=1, plan_id=1, payment_card_id=1, amount_irt=amount,
                      payment_method=method, status='waiting_receipt', receipt_file_id='test-file',
                      created_at=PAID-timedelta(minutes=2))
        session.add(order)
        await session.flush()
        await observe(session, order, PAID)
        item = await session.get(ReceiptObservation, ident)
        if item and extracted is not None:
            record_extraction(item, extracted)
            await session.flush()
            await reconcile(session, await lock_account(session, 1), PAID + timedelta(minutes=23))


async def review(sessions, instant=None):
    async with sessions.begin() as session:
        acct = await lock_account(session, 1)
        await reconcile(session, acct, instant or PAID + timedelta(minutes=23))
        await consume_simulated_commands(session, acct, instant or PAID + timedelta(minutes=23))


@pytest.mark.parametrize('signal_first', [False, True])
async def test_exact_delayed_credit_both_orders_and_safe_replay(lab, signal_first):
    client, sessions = lab
    payload = notice()
    if signal_first:
        assert (await client.post('/signals', headers=auth(DEVICE), json=payload)).status_code == 200
    await seed(sessions)
    if not signal_first:
        assert (await client.post('/signals', headers=auth(DEVICE), json=payload)).status_code == 200
    # Crash/restart between atomic queueing and execution is represented by a fresh session.
    async with sessions() as session:
        assert (await session.get(ReceiptCommand, 1042)).state == 'queued'
    retry, alias = await asyncio.gather(
        client.post('/signals', headers=auth(DEVICE), json=payload),
        client.post('/signals', headers=auth(DEVICE), json=notice()),
    )
    assert retry.json() == alias.json() == {'accepted': True, 'new': False}
    await asyncio.gather(review(sessions), review(sessions))
    async with sessions() as session:
        assert await session.scalar(select(func.count()).select_from(ReceiptCommand)) == 1
        assert await session.scalar(select(func.count()).select_from(ReceiptSignal)) == 1
        assert (await session.get(ReceiptCommand, 1042)).state == 'simulated'
        assert (await session.get(Order, 1042)).status == 'waiting_receipt'
    detail = (await client.get('/orders/1042', headers=auth(OWNER))).json()
    assert detail['signal']['received'].endswith('10:25')
    assert detail['signal']['transaction'].endswith('10:02')


@pytest.mark.parametrize('case', ['late','no_time','wrong_amount','wrong_destination','same_amount','suggest','paused','manual','ceiling','overlap','duplicate_conflict'])
async def test_conservative_matching(lab, monkeypatch, case):
    client, sessions = lab
    if case == 'late':
        monkeypatch.setattr(routes, 'now_utc', lambda: PAID + timedelta(minutes=31))
    if case in {'suggest','manual','paused','ceiling'}:
        data = dict(mode=case if case in {'suggest','manual'} else 'auto', paused=case == 'paused', match_seconds=60,
                    wait_seconds=1800, ceiling=100 if case == 'ceiling' else 500_000)
        assert (await client.put('/accounts/1', headers=auth(OWNER), json=data)).status_code == 200
    extracted = Extracted(384_999 if case == 'wrong_amount' else 385_000,
                          '0000' if case == 'wrong_destination' else '4821',
                          None if case == 'no_time' else PAID,None)
    await seed(sessions, extracted=extracted)
    if case in ('same_amount','overlap'):
        await seed(sessions, ident=1041, extracted=extracted if case == 'same_amount' else None)
    if case == 'duplicate_conflict':
        await client.post('/signals', headers=auth(DEVICE), json=notice(reference='a'*64))
        await client.post('/signals', headers=auth(DEVICE), json=notice(reference='b'*64))
    else:
        await client.post('/signals', headers=auth(DEVICE), json=notice())
    await review(sessions, PAID + timedelta(minutes=31) if case == 'late' else None)
    async with sessions() as session:
        item = await session.get(ReceiptObservation, 1042)
        assert item.state == ('suggested' if case in {'suggest','paused'} else 'review')
        assert (await session.get(Order, 1042)).status == 'waiting_receipt'
        command = await session.get(ReceiptCommand, 1042)
        assert command is None or case == 'duplicate_conflict' and command.state == 'queued'


async def test_expiry_roles_revoke_and_cases_chat(lab, monkeypatch):
    client, sessions = lab
    await seed(sessions)
    assert (await client.get('/orders/1042', headers=auth(REVIEWER))).status_code == 404
    assert (await client.get('/orders/1042/image', headers=auth(DEVICE))).status_code == 403
    assert (await client.post('/signals', headers=auth(OWNER), json=notice())).status_code == 403
    assert (await client.post('/signals', headers=auth(DEVICE), json=notice(kind='debit'))).status_code == 422
    assert (await client.post('/signals', headers=auth(DEVICE), json=notice(raw_sms='secret'))).status_code == 422
    assert (await client.post('/signals', headers=auth(DEVICE), json=notice(suffix='0000'))).status_code == 403
    await review(sessions, PAID + timedelta(minutes=31))
    issue = await client.post('/orders/1042/case', headers=auth(OWNER), json={'reason':'زمان ثبت واضح نیست.'})
    assert issue.status_code == 200
    link = issue.json()['bot_link']
    key = link.split('rc_', 1)[1]
    assert len(key) == 32 and '1042' not in link

    blocked = SimpleNamespace(text=f'/start rc_{key}', from_user=SimpleNamespace(id=77), answer=AsyncMock())
    await telegram.open_case(blocked, SimpleNamespace(clear=AsyncMock()))
    assert 'دسترس نیست' in blocked.answer.await_args.args[0]
    message = SimpleNamespace(text=f'/start rc_{key}', from_user=SimpleNamespace(id=99), answer=AsyncMock())
    await telegram.open_case(message, SimpleNamespace(clear=AsyncMock()))
    assert '#1042' in message.answer.await_args.args[0]
    staff = SimpleNamespace(text='لطفاً اطلاعات رسید را دوباره بررسی کنید.', message_id=17,
                            from_user=SimpleNamespace(id=99), answer=AsyncMock(),
                            bot=SimpleNamespace(send_message=AsyncMock()))
    state = SimpleNamespace(get_data=AsyncMock(return_value=dict(receipt_case_key=key, receipt_case_action='rcmsg')), clear=AsyncMock())
    await telegram.record_text(staff, state)
    await telegram.record_text(staff, state)
    assert staff.bot.send_message.await_count == 1
    assert staff.bot.send_message.await_args.args[0] == 55
    staff.text = 'اختلاف تاریخ با مشتری حل شد.'
    staff.message_id = 18
    state.get_data.return_value['receipt_case_action']='rcresolve'
    await telegram.record_text(staff, state)
    async with sessions.begin() as session:
        case = await session.get(ReceiptCase, 1042)
        assert case.status == 'resolved'
        assert await session.scalar(select(func.count()).select_from(ReceiptAudit)) == 3
        assert (await session.get(Order, 1042)).status == 'waiting_receipt'
        keyrow = await session.scalar(select(ReceiptCredential).where(ReceiptCredential.digest == routes.access_digest(DEVICE, 'test')))
        keyrow.revoked = True
    assert (await client.post('/signals', headers=auth(DEVICE), json=notice())).status_code == 401


async def test_pair_single_use_and_default_off_no_bridge(lab, monkeypatch):
    client, sessions = lab
    code = 'x'*32
    async with sessions.begin() as session:
        session.add(ReceiptPairing(digest=routes.access_digest(code, 'test'), role='device', card_id=1, actor=None,
                                   expires_at=PAID+timedelta(days=1)))
    # A mistaken review-only pairing must not burn, bind or elevate this link.
    assert (await client.post('/pair?review_only=1', json={'code':code})).status_code == 409
    first, second = await asyncio.gather(client.post('/pair', json={'code':code}), client.post('/pair', json={'code':code}))
    assert {first.status_code, second.status_code} == {200,401}
    body = (first if first.status_code == 200 else second).json()
    assert body['role'] == 'device' and '4821' == body['account']['suffix']
    assert (await client.get('/orders', headers=auth(body['token']))).status_code == 403
    await seed(sessions, method='bridge:fixture')
    monkeypatch.setattr(settings, 'RECEIPTS_TEST_ENABLED', False)
    await seed(sessions, ident=1041)
    assert (await client.get('/orders', headers=auth(OWNER))).status_code == 404
    async with sessions() as session:
        assert await session.scalar(select(func.count()).select_from(ReceiptObservation)) == 0


def test_persian_ocr_fields_currency_calendar_and_noise():
    farsi = extract_receipt('کارت مقصد: ••••۴۸۲۱\n۳٬۸۵۰٬۰۰۰ ریال\n۱۴۰۵/۰۹/۲۳ ۱۰:۰۲\nکد پیگیری: ۱۲۳۴۵۶', 'Asia/Tehran')
    latin = extract_receipt('destination: 4821\n385,000 toman\n2026-12-14 10:02\nreference: 123456','Asia/Tehran')
    assert farsi == latin and latin.amount == 385_000 and latin.transaction_at == PAID
    assert extract_receipt('3,850,001 rial', 'Asia/Tehran').amount is None
    assert extract_receipt('385,000.1 toman','Asia/Tehran').amount is None
    assert extract_receipt('385,000 تومان\n10:02','Asia/Tehran').transaction_at is None


async def test_receipt_replacement_and_today_confirmation(lab):
    from app.receipts.license_client import scope_for
    from app.receipts.matching import mark_confirmed

    client, sessions = lab
    await seed(sessions)
    async with sessions.begin() as session:
        order = await session.get(Order, 1042)
        await observe(session, order, PAID)
        item = await session.get(ReceiptObservation, 1042)
        assert not item.replaced
        order.receipt_file_id = 'replacement'
        await observe(session, order, PAID)
    assert (await client.post('/signals', headers=auth(DEVICE), json=notice())).status_code == 200
    await review(sessions)
    async with sessions.begin() as session:
        item = await session.get(ReceiptObservation, 1042)
        assert item.state == 'review' and item.reason == 'replaced' and item.extracted_amount is None
        assert await session.get(ReceiptCommand, 1042) is None
        item.submitted_at -= timedelta(days=1)
        order = await session.get(Order, 1042)
        order.status = 'paid'
        await mark_confirmed(session, order)
    response = await client.get('/orders?status=confirmed', headers=auth(OWNER))
    assert response.status_code == 200, response.text
    assert response.json()['counts'] == {'confirmed': 1}
    assert [row['id'] for row in response.json()['items']] == [1042]
    assert response.json()['items'][0]['confirmed_at'] is not None
    flagged = await client.post('/orders/1042/case', headers=auth(OWNER), json={'reason': 'پیگیری رسید تحویل‌شده'})
    assert flagged.status_code == 200
    followed = await client.get('/orders?today=false&status=review', headers=auth(OWNER))
    assert [(row['id'], row['status'], row['case_status'], row['reason']) for row in followed.json()['items']] == [
        (1042, 'confirmed', 'open', 'case'),
    ]


async def test_panel_token_resolves_origin_grants_scope_and_can_be_revoked(lab, monkeypatch):
    from fastapi import FastAPI
    from app.api import admin_web
    from app.receipts import panel

    app = FastAPI()
    app.include_router(panel.router)
    monkeypatch.setattr(panel, 'SessionLocal', lab[1])
    monkeypatch.setattr(panel, 'now_utc', routes.now_utc)
    monkeypatch.setattr(admin_web, 'db_setting', AsyncMock(return_value=''))
    monkeypatch.setitem(admin_web._sessions, 'fixture', {
        'csrf': 'fixture-csrf', 'username': 'owner', 'expires_at': datetime.utcnow() + timedelta(minutes=10),
    })
    endpoint = '/admin/api/v2/receipt-app'
    admin = {'Cookie': 'dbot_admin_token=fixture', 'X-CSRF-Token': 'fixture-csrf', 'Origin': 'https://receipts.test:8443'}
    request = {'role': 'review', 'reviewer_id': 99}
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='https://receipts.test:8443') as web:
        assert (await web.post(endpoint + '/tokens', data=request)).status_code == 401
        assert (await web.post(endpoint + '/tokens', data=request, headers={'Cookie': admin['Cookie']})).status_code == 403
        assert (await web.post(endpoint + '/tokens', data=request, headers={**admin, 'Origin':'https://receipts.test:9443'})).status_code == 400
        created = await web.post(endpoint + '/tokens', data=request, headers=admin)
        assert created.status_code == 200 and created.headers['Cache-Control'] == 'no-store'
        origin, secret = created.json()['token'].split('#')
        assert origin == 'https://receipts.test:8443/api/receipts/v1/pair'
        mobile = lab[0]
        login = await mobile.post('/pair', json={'code': secret})
        assert login.status_code == 200 and login.json()['role'] == 'review'
        assert (await mobile.post('/pair', json={'code': secret})).status_code == 401
        enrolled = auth(login.json()['token'])
        assert (await mobile.get('/orders', headers=enrolled)).status_code == 200
        assert (await mobile.post('/signals', headers=enrolled, json=notice())).status_code == 403

        result = await web.get(endpoint, headers=admin)
        assert result.status_code == 200 and '9999999999994821' not in result.text
        new_key = result.json()['devices'][0]['id']
        assert (await web.post(f'{endpoint}/devices/{new_key}/revoke', headers=admin)).status_code == 200
        assert (await mobile.get('/orders', headers=enrolled)).status_code == 401

        device = await web.post(endpoint + '/tokens', headers=admin, data={
            'role':'device', 'card_id':1, 'source_package':'bank.new', 'source_title':'اعلان واریز',
        })
        assert device.status_code == 200
        assert (await mobile.post('/signals', headers=auth(DEVICE), json=notice())).status_code == 401
        paired = await mobile.post('/pair', json={'code': device.json()['token'].rsplit('#',1)[1]})
        assert paired.json()['account']['package'] == 'bank.new'
        assert (await mobile.get('/orders', headers=auth(paired.json()['token']))).status_code == 403
        # An existing device cannot silently change its bank or inherit sources.
        form={'role':'device','card_id':1,'bank_id':'saman'}
        assert (await web.post(endpoint+'/tokens',headers=admin,data=form)).status_code==409
        cfg=(await web.get(endpoint,headers=admin)).json()
        device_id=next(x['id'] for x in cfg['devices'] if x['role']=='device')
        assert (await web.post(f'{endpoint}/devices/{device_id}/revoke',headers=admin)).status_code==200
        link=await web.post(endpoint+'/tokens',headers=admin,data=form)
        assert link.status_code==200
        paired=(await mobile.post('/pair',json={'code':link.json()['token'].split('#')[1]})).json()
        assert paired['account']['bank_id']=='saman' and paired['account']['sources']==[]
        headers=auth(paired['token'])
        metadata=dict(action='add',bank_id='saman',source_kind='bank_sms',app_package='sms.example',
                      notification_title='0999920000',confirmed=True,registry_version=1)
        assert (await mobile.post('/bank-sources',headers=headers,json=metadata)).status_code==200
        cfg=(await web.get(endpoint,headers=admin)).json()
        source=cfg['cards'][0]['sources'][0]
        assert source['notification_title']=='0999920000'
        assert (await web.post(endpoint+'/remove-source',headers=admin,data={
            'device':source['device'],'source_id':source['source_id']})).status_code==200
        assert (await mobile.get('/bank-sources',headers=headers)).json()['sources']==[]


async def test_app_approval_hands_original_order_to_bot_once(lab, monkeypatch):
    from contextlib import asynccontextmanager
    from app.api import miniapp
    from app.bot.handlers.public import buy
    from app.receipts import approval, license_client
    from app.receipts.models import ReceiptApproval

    client, sessions = lab
    await seed(sessions)
    detail = '/orders/1042'
    action = detail + '/approve'
    decision = {'snapshot': routes.digest('test-file'), 'amount': 385_000}
    assert (await client.post(action, headers=auth(OWNER), json=decision)).status_code == 403
    await enable_live_access(sessions, monkeypatch)
    monkeypatch.setattr(license_client, 'status', AsyncMock(return_value=LIVE))
    monkeypatch.setattr(approval, 'license_status', AsyncMock(return_value=LIVE))
    monkeypatch.setattr(approval, 'SessionLocal', sessions)
    assert (await client.post(action, headers=auth(DEVICE), json=decision)).status_code == 403
    assert (await client.post(action, headers=auth(REVIEWER), json=decision)).status_code == 404
    assert (await client.post(action, headers=auth(OWNER), json={**decision, 'amount': 1})).status_code == 409
    assert (await client.post(action, headers=auth(OWNER), json={**decision, 'snapshot': '0'*64})).status_code == 409
    responses = await asyncio.gather(*(client.post(action, headers=auth(OWNER), json=decision) for _ in range(2)))
    assert [r.json() for r in responses] == [{'state':'queued'}, {'state':'queued'}]
    assert (await client.get(detail, headers=auth(OWNER))).json()['status'] == 'delivering'

    bot = object()

    @asynccontextmanager
    async def connected():
        yield bot

    async def complete(oid, calling_bot, *, admin_chat_id):
        assert calling_bot is bot and admin_chat_id == 99
        async with sessions.begin() as s:
            order = await s.get(Order, oid)
            assert order.status == 'processing' and order.pricing_meta['receipt_approved_from'] == 'app'
            order.status = 'paid'

    deliver = AsyncMock(side_effect=complete)
    monkeypatch.setattr(miniapp, 'telegram_bot', connected)
    monkeypatch.setattr(buy, 'process_approved_order_background', deliver)
    await asyncio.gather(approval.dispatch(), approval.dispatch())
    await approval.dispatch()
    deliver.assert_awaited_once_with(1042, bot, admin_chat_id=99)
    async with sessions() as s:
        assert (await s.get(ReceiptApproval, 1042)).state == 'done'
    final = (await client.get(detail, headers=auth(OWNER))).json()
    assert final['status'] == 'confirmed' and final['approval_snapshot'] is None


async def test_started_approval_is_never_claimed_again(lab, monkeypatch):
    from app.receipts import approval, license_client
    from app.receipts.models import ReceiptApproval

    client, sessions = lab
    await seed(sessions)
    await enable_live_access(sessions, monkeypatch)
    monkeypatch.setattr(license_client, 'status', AsyncMock(return_value=LIVE))
    monkeypatch.setattr(approval, 'license_status', AsyncMock(return_value=LIVE))
    monkeypatch.setattr(approval, 'SessionLocal', sessions)
    monkeypatch.setattr(approval, 'now_utc', routes.now_utc)
    response = await client.post('/orders/1042/approve', headers=auth(OWNER),
                                 json={'snapshot': routes.digest('test-file'), 'amount': 385_000})
    assert response.status_code == 200
    assert await approval.claim(1042, scope_for(LIVE)) == 99
    monkeypatch.setattr(approval, 'now_utc', lambda: routes.now_utc() + timedelta(minutes=21))
    await approval.dispatch()
    assert await approval.claim(1042, scope_for(LIVE)) is None
    async with sessions() as s:
        assert (await s.get(ReceiptApproval, 1042)).state == 'attention'
        assert (await s.get(Order, 1042)).status == 'processing'


async def test_sync_includes_preexisting_pending_card_receipt_only(lab, monkeypatch):
    from app.receipts import worker

    client, sessions = lab
    monkeypatch.setattr(worker, 'SessionLocal', sessions)
    async with sessions.begin() as session:
        for oid, method in [(1042, 'card:fixture'), (1043, 'bridge:fixture')]:
            session.add(Order(id=oid, user_id=1, plan_id=1, payment_card_id=1, amount_irt=385_000,
                        payment_method=method, status='waiting_receipt', receipt_file_id='prior',
                        created_at=PAID - timedelta(minutes=2)))
    await worker.sync_pending_orders(PAID)
    await worker.sync_pending_orders(PAID)
    result = await client.get('/orders', headers=auth(OWNER))
    assert [(row['id'], row['amount']) for row in result.json()['items']] == [(1042, 385_000)]



@pytest.mark.parametrize('state,code', [('unused', 403), ('expired', 403), ('suspended', 403),
                                        ('revoked', 403), ('binding_mismatch', 403), ('unavailable', 503)])
async def test_live_receipts_cannot_be_accessed_without_current_license(lab, monkeypatch, state, code):
    from app.receipts import license_client

    client, _ = lab
    monkeypatch.setattr(settings, 'RECEIPTS_ENABLED', True)
    monkeypatch.setattr(license_client, 'status', AsyncMock(return_value={'state': state}))
    result = await client.get('/orders', headers=auth(OWNER))
    assert result.status_code == code
    result = await client.post('/pair', json={'code': 'a' * 32})
    assert result.status_code == code


@pytest.mark.parametrize('change', ['revoke', 'expire', 'role', 'actor', 'card', 'amount', 'image', 'case'])
async def test_worker_stops_stale_approval(lab, monkeypatch, change):
    from app.receipts import approval, license_client
    from app.receipts.models import ReceiptApproval

    client, sessions = lab
    await seed(sessions, method='renew:fixture')
    await enable_live_access(sessions, monkeypatch)
    monkeypatch.setattr(license_client, 'status', AsyncMock(return_value=LIVE))
    monkeypatch.setattr(approval, 'SessionLocal', sessions)
    decision = {'snapshot': routes.digest('test-file'), 'amount': 385_000}
    assert (await client.post('/orders/1042/approve', json=decision, headers=auth(OWNER))).status_code == 200
    async with sessions.begin() as s:
        job = await s.get(ReceiptApproval, 1042)
        key = await s.get(ReceiptCredential, job.credential_id)
        order = await s.get(Order, 1042)
        if change == 'revoke':
            key.revoked = True
        elif change == 'expire':
            key.expires_at = routes.now_utc()
        elif change == 'role':
            key.role = 'device'
        elif change == 'actor':
            key.actor = 88
        elif change == 'card':
            (await s.get(PaymentCard, 1)).is_active = False
        elif change == 'amount':
            order.amount_irt += 1
        elif change == 'image':
            order.receipt_file_id = 'new-file'
        else:
            s.add(ReceiptCase(order_id=1042, status='open', key='x'*32, updated_at=PAID))
    assert await approval.claim(1042, scope_for(LIVE)) is None
    async with sessions() as s:
        assert (await s.get(ReceiptApproval, 1042)).state == 'cancelled'
        assert (await s.get(Order, 1042)).status == 'waiting_receipt'


async def test_interrupted_approval_is_in_review_filter(lab, monkeypatch):
    from app.receipts import license_client, approval
    client, sessions = lab
    await seed(sessions)
    await enable_live_access(sessions, monkeypatch)
    monkeypatch.setattr(license_client, 'status', AsyncMock(return_value=LIVE))
    monkeypatch.setattr(approval, 'SessionLocal', sessions)
    await client.post('/orders/1042/approve', headers=auth(OWNER),
                      json={'snapshot': routes.digest('test-file'), 'amount':385_000})
    assert await approval.claim(1042, scope_for(LIVE)) == 99
    await approval.finish(1042)
    result = (await client.get('/orders?status=review', headers=auth(OWNER))).json()
    assert result['counts'] == {'review': 1}
    assert result['items'][0]['reason'] == 'delivery_unknown'
    detail = (await client.get('/orders/1042', headers=auth(OWNER))).json()
    assert detail['status'] == 'review' and detail['approval_snapshot'] is None
    assert await approval.claim(1042, scope_for(LIVE)) is None


async def test_reference_disagreement_and_same_amount_conflict(lab):
    client, sessions = lab
    await seed(sessions, extracted=Extracted(385_000, '4821', PAID, 'a'*64))
    await client.post('/signals', headers=auth(DEVICE), json=notice(reference='b'*64))
    await review(sessions)
    detail = (await client.get('/orders/1042', headers=auth(OWNER))).json()
    assert detail['status'] == 'review' and detail['reason'] == 'reference_conflict'
    await seed(sessions, ident=1043, extracted=Extracted(385_000, '4821', PAID, 'b'*64))
    await review(sessions)
    async with sessions() as s:
        assert (await s.get(ReceiptObservation, 1043)).reason == 'ambiguous'
        assert not await s.scalar(select(func.count()).select_from(ReceiptCommand))


async def test_expired_pairing_and_expired_role(lab):
    client, sessions = lab
    code = 'x'*32
    async with sessions.begin() as s:
        s.add(ReceiptPairing(digest=routes.access_digest(code, 'test'), role='review', actor=99, expires_at=PAID))
        key = await s.scalar(select(ReceiptCredential).where(ReceiptCredential.actor == 99))
        key.expires_at = PAID
    assert (await client.post('/pair', json={'code': code})).status_code == 401
    assert (await client.get('/orders', headers=auth(OWNER))).status_code == 401
    assert (await client.get('http://receipts.test/orders', headers=auth(OWNER))).status_code == 400


async def test_license_outage_halts_case_and_ocr(lab, monkeypatch):
    from app.receipts import license_client, worker
    client, sessions = lab
    await seed(sessions)
    flag = await client.post('/orders/1042/case', headers=auth(OWNER), json={'reason':'اختلاف زمان'})
    assert flag.is_success
    monkeypatch.setattr(settings, 'RECEIPTS_ENABLED', True)
    outage = AsyncMock(return_value={'state': 'unavailable'})
    monkeypatch.setattr(license_client, 'status', outage)
    monkeypatch.setattr(worker, 'license_status', outage)
    monkeypatch.setattr(worker, 'SessionLocal', sessions)
    monkeypatch.setattr(worker, 'now_utc', routes.now_utc)
    monkeypatch.setattr(worker, 'sync_pending_orders', AsyncMock())
    await worker.tick()
    worker.sync_pending_orders.assert_not_awaited()
    async with sessions() as s:
        key = (await s.get(ReceiptCase, 1042)).key
        assert await telegram.authorized_case(s, key, 99) == (None, None)


def test_card_and_password_redaction():
    assert '4821' not in routes.redact_human_text('کارت ۹۹۹۹-۹۹۹۹-۹۹۹۹-۴۸۲۱')
    assert not routes.redact_human_text('رمز یکبارمصرف ۱۲۳۴۵')


def test_ocr_spaces_and_conflicting_references():
    stamp = '۱۴۰۵ / ۰۹ / ۲۳ ۱۰ : ۰۲'
    receipt = 'مقصد: ۴۸۲۱\n۳۸۵۰۰۰ تومان\n' + stamp
    assert extract_receipt(receipt, 'Asia/Tehran').transaction_at == PAID
    assert extract_receipt(receipt + '\nکد پیگیری: ۱۲۳۴۵۶\nکد پیگیری: ۱۲۳۴۵۷', 'Asia/Tehran').amount is None
    assert extract_receipt(receipt + '\n۱۰:۰۴', 'Asia/Tehran').transaction_at is None


async def test_live_tokens_must_match_licensed_domain(monkeypatch):
    from app.receipts import panel
    from fastapi import HTTPException, Request
    monkeypatch.setattr(settings, 'RECEIPTS_ENABLED', True)
    monkeypatch.setattr(settings, 'PUBLIC_BASE_URL', 'https://panel.example.org')
    def request(host, scheme='https'):
        return Request({'type':'http','path':'/','scheme':scheme,'headers':[(b'host',host.encode())],
                        'query_string':b''})
    assert panel.panel_origin(request('panel.example.org')) == 'https://panel.example.org'
    for host in ['mirror.example.org', 'panel.example.org:8443']:
        with pytest.raises(HTTPException):
            panel.panel_origin(request(host))
    with pytest.raises(HTTPException):
        panel.panel_origin(request('panel.example.org', 'http'))


async def test_worker_outage_keeps_unstarted_order_queued(lab, monkeypatch):
    from app.api import miniapp
    from app.bot.handlers.public import buy
    from app.receipts import approval, license_client
    from app.receipts.models import ReceiptApproval
    from contextlib import asynccontextmanager

    client, sessions = lab
    await seed(sessions)
    await enable_live_access(sessions, monkeypatch)
    monkeypatch.setattr(license_client, 'status', AsyncMock(return_value=LIVE))
    monkeypatch.setattr(approval, 'SessionLocal', sessions)
    decision = {'snapshot': routes.digest('test-file'), 'amount': 385_000}
    assert (await client.post('/orders/1042/approve', json=decision, headers=auth(OWNER))).is_success

    @asynccontextmanager
    async def connected():
        yield object()

    monkeypatch.setattr(miniapp, 'telegram_bot', connected)
    deliver = AsyncMock(side_effect=TimeoutError())
    monkeypatch.setattr(buy, 'process_approved_order_background', deliver)
    monkeypatch.setattr(approval, 'license_status', AsyncMock(return_value={'state': 'unavailable'}))
    await approval.dispatch()
    deliver.assert_not_awaited()
    async with sessions() as s:
        assert (await s.get(ReceiptApproval, 1042)).state == 'queued'
    monkeypatch.setattr(approval, 'license_status', AsyncMock(return_value=LIVE))
    with pytest.raises(TimeoutError):
        await approval.dispatch()
    await approval.dispatch()
    assert deliver.await_count == 1
    async with sessions() as s:
        assert (await s.get(ReceiptApproval, 1042)).state == 'attention'


@pytest.mark.parametrize('text,amount,suffix', [
    ('کارت مقصد: ۰۷۶۹\n۲٬۴۵۰٬۰۰۰ ریال', 245000, '0769'),
    ('مقصد: ٩٨٧٦\nتومان: ٥١٢٬٣٠٠', 512300, '9876'),
    ('کارت مقصد: ۱۶۴۰\n۱۳۳/۸۵۰۰۰۰ ریال', None, '1640'),
    ('مقصد: ۴۸۲۱\nمقصد: ۲۸۲۱\n۳۸۵۰۰۰ تومان', 385000, None),
    ('۲۳۰۰۰ تومان\n۳۰۰۰۰ تومان', None, None),
])
def test_money_and_card_boundaries(text, amount, suffix):
    fields = extract_receipt(text, 'Asia/Tehran')
    assert (fields.amount, fields.suffix) == (amount, suffix)


async def test_live_rejects_test_tokens_and_other_host(lab, monkeypatch):
    from app.receipts import license_client
    client, sessions = lab
    monkeypatch.setattr(settings, 'RECEIPTS_ENABLED', True)
    check = AsyncMock(return_value=LIVE)
    monkeypatch.setattr(license_client, 'status', check)
    wrong = await client.get('https://other.example.org/orders', headers=auth(OWNER))
    assert wrong.status_code == 403 and wrong.headers['X-Receipt-License'] == 'binding_mismatch'
    check.assert_not_awaited()
    assert (await client.get('/orders', headers=auth(OWNER))).status_code == 401
    await enable_live_access(sessions, monkeypatch)
    assert (await client.get('/orders', headers=auth(OWNER))).is_success
    check.return_value = dict(LIVE, id='fedcba0987654321')
    assert (await client.get('/orders', headers=auth(OWNER))).status_code == 401


@pytest.mark.parametrize('status,body,expected', [
    (401, {'error': 'invalid_code'}, 'unavailable'),
    (403, {'error': 'signature_replayed'}, 'signature_replayed'),
    (403, {'error': 'binding_mismatch'}, 'binding_mismatch'),
    (429, {}, 'rate_limited'),
    (500, {'error': 'revoked'}, 'unavailable'),
    (502, {'state': 'active'}, 'unavailable'),
    (503, {'error': 'invalid_code'}, 'unavailable'),
    (200, {'error': 'expired'}, 'unavailable'),
    (None, {}, 'unavailable'),
])
async def test_issuer_failure_mapping(monkeypatch, status, body, expected):
    from app.receipts import license_client as lic

    def reply(request):
        if status is None:
            raise httpx.ReadTimeout('fixture')
        return httpx.Response(status, json=body)
    factory = httpx.AsyncClient
    monkeypatch.setattr(lic, 'issuer_url', lambda: 'https://issuer.example.org')
    monkeypatch.setattr(lic.httpx, 'AsyncClient', lambda **kw: factory(transport=httpx.MockTransport(reply), **kw))
    with pytest.raises(lic.LicenseFailure) as failure:
        await lic.remote('/v1/check', {})
    assert failure.value.state == expected


async def test_receipt_reused_between_orders_is_not_queued(lab, monkeypatch):
    from app.receipts import license_client
    from app.receipts.models import ReceiptApproval
    client, sessions = lab
    await seed(sessions)
    await seed(sessions, ident=1043)
    await enable_live_access(sessions, monkeypatch)
    monkeypatch.setattr(license_client, 'status', AsyncMock(return_value=LIVE))
    response = await client.post('/orders/1042/approve', headers=auth(OWNER),
                                 json={'snapshot': routes.digest('test-file'), 'amount': 385_000})
    assert response.status_code == 409 and response.headers['X-Receipt-Conflict'] == 'duplicate'
    async with sessions() as session:
        assert not await session.get(ReceiptApproval, 1042)
        assert (await session.get(Order, 1042)).status == 'waiting_receipt'


@pytest.mark.parametrize('kind,package,title', [
    ('bank_notification','bank.fixture','واریز موفق'),
    ('bank_sms','sms.fixture','BANK'),
])
@pytest.mark.parametrize('signal_first',[False,True])
async def test_live_auto_requires_one_exact_allowlisted_event(lab,monkeypatch,kind,package,title,signal_first):
    from app.receipts import approval, automatic, license_client
    from app.receipts.models import ReceiptApproval, ReceiptAutoClaim, ReceiptAutoPolicy
    monkeypatch.setattr(automatic,'bank_confirms_transaction',lambda *args: True)  # synthetic independent confirmation

    client,sessions=lab
    instant=PAID+timedelta(minutes=23)
    await enable_live_access(sessions,monkeypatch)
    monkeypatch.setattr(license_client,'status',AsyncMock(return_value=LIVE))
    monkeypatch.setattr(automatic,'now_utc',lambda:instant)
    monkeypatch.setattr(approval,'SessionLocal',sessions)
    scope=scope_for(LIVE)
    async with sessions.begin() as s:
        s.add(ReceiptAutoPolicy(card_id=1, enabled=True, exclusive_card=True,
                                sms_package='sms.fixture',sms_title='BANK',
                                configured_at=PAID-timedelta(minutes=1),scope=scope))
    data=notice(source_kind=kind,source_package=package,source_title=title,reference='a'*64)
    if signal_first:
        assert (await client.post('/signals',headers=auth(DEVICE),json=data)).is_success
    await seed(sessions,extracted=Extracted(385_000,'4821',PAID,'a'*64))
    if not signal_first:
        assert (await client.post('/signals',headers=auth(DEVICE),json=data)).is_success
    # Replay of the event cannot create a second claim. The other bank
    # notification mechanism may report this same transaction as well.
    assert (await client.post('/signals',headers=auth(DEVICE),json=data)).json()['new'] is False
    other=notice(source_kind='bank_sms',source_package='sms.fixture',source_title='BANK',reference='a'*64,
                 transaction_at=(PAID+timedelta(seconds=30)).replace(tzinfo=timezone.utc).isoformat())
    assert (await client.post('/signals',headers=auth(DEVICE),json=other)).json()['new'] is False
    assert (await client.post('/signals',headers=auth(DEVICE),json=other)).json()['new'] is False
    assert (await client.post('/signals',headers=auth(DEVICE),json=dict(other,amount_irt=1))).status_code==409
    async with sessions.begin() as s:
        account=await lock_account(s,1)
        await reconcile(s,account,instant)
        await automatic.enqueue_live(s,account,scope)
    async with sessions.begin() as s:
        assert (await s.get(Order,1042)).status=='processing'
        assert (await s.get(ReceiptApproval,1042)).state=='queued'
        assert await s.scalar(select(func.count()).select_from(ReceiptAutoClaim))==1
    assert await approval.claim(1042,scope)==99
    assert await approval.claim(1042,scope) is None


@pytest.mark.parametrize('case',['disabled','shared','no_reference','legacy','wrong_sender','revoked','no_settlement'])
async def test_live_auto_fails_closed(lab,monkeypatch,case):
    from app.receipts import automatic, license_client
    from app.receipts.models import ReceiptApproval, ReceiptAutoClaim, ReceiptAutoPolicy
    if case!='no_settlement':
        monkeypatch.setattr(automatic,'bank_confirms_transaction',lambda *args: True)
    client,sessions=lab
    instant=PAID+timedelta(minutes=23)
    await enable_live_access(sessions,monkeypatch)
    monkeypatch.setattr(license_client,'status',AsyncMock(return_value=LIVE))
    monkeypatch.setattr(automatic,'now_utc',lambda:instant)
    scope=scope_for(LIVE)
    async with sessions.begin() as s:
        s.add(ReceiptAutoPolicy(card_id=1,enabled=case!='disabled',exclusive_card=case!='shared',
                                configured_at=PAID-timedelta(minutes=1),scope=scope))
    reference=None if case=='no_reference' else 'b'*64
    await seed(sessions,extracted=Extracted(385_000,'4821',PAID,reference))
    data=notice(reference=reference)
    if case!='legacy':
        data.update(source_kind='bank_notification',source_title='wrong' if case=='wrong_sender' else 'واریز موفق')
    response=await client.post('/signals',headers=auth(DEVICE),json=data)
    assert response.status_code==(403 if case=='wrong_sender' else 200)
    async with sessions.begin() as s:
        if case=='revoked':
            key=await s.scalar(select(ReceiptCredential).where(ReceiptCredential.role=='device'))
            key.revoked=True
        account=await lock_account(s,1)
        await reconcile(s,account,instant)
        await automatic.enqueue_live(s,account,scope)
    async with sessions() as s:
        assert (await s.get(Order,1042)).status=='waiting_receipt'
        assert not await s.get(ReceiptApproval,1042)
        assert not await s.scalar(select(func.count()).select_from(ReceiptAutoClaim))


async def test_apk_reject_checks_snapshot_and_finality(lab, monkeypatch):
    from app.receipts import license_client
    client, sessions = lab
    await seed(sessions)
    await enable_live_access(sessions, monkeypatch)
    monkeypatch.setattr(license_client, 'status', AsyncMock(return_value=LIVE))
    detail = (await client.get('/orders/1042', headers=auth(OWNER))).json()
    body = {'snapshot': detail['approval_snapshot'], 'amount': detail['amount']}
    path = '/orders/1042/reject'
    assert (await client.post(path, headers=auth(OWNER), json={**body, 'amount': 1})).status_code == 409
    assert (await client.post(path, headers=auth(OWNER), json=body)).status_code == 200
    assert (await client.post(path, headers=auth(OWNER), json=body)).status_code == 409
    assert (await client.post('/orders/1042/approve', headers=auth(OWNER), json=body)).status_code == 409


async def test_device_proof_replay_reset_and_repair(lab, monkeypatch):
    from app.receipts import panel, license_client
    from fastapi import Request, HTTPException
    client, sessions = lab
    monkeypatch.setattr(panel, 'SessionLocal', sessions)
    monkeypatch.setattr(panel, 'now_utc', routes.now_utc)
    monkeypatch.setattr(settings, 'RECEIPTS_ENABLED', True)
    monkeypatch.setattr(license_client, 'status', AsyncMock(return_value=LIVE))
    request = Request({'type':'http', 'scheme':'https', 'path':'/', 'query_string':b'',
                       'headers':[(b'host', b'receipts.test')]})
    await panel.reset_device(request, 99)

    async def issue():
        import json
        result = await panel.issue_token(request, 'review', 99, 0, '', '')
        return json.loads(result.body)['token'].split('#')[1]

    async def pair(code, path='/pair'):
        req = client.build_request('POST', path, json={'code': code}, headers=auth(code))
        await sign_live_request(req)
        del req.headers['authorization']
        return await client.send(req)

    old, code = await issue(), await issue()
    assert (await pair(old)).status_code == 401
    result = await pair(code, '/pair?review_only=1')
    assert result.status_code == 200
    assert (await pair(code)).status_code == 401
    with pytest.raises(HTTPException) as conflict:
        await issue()
    assert conflict.value.status_code == 409
    token = result.json()['token']
    req = client.build_request('GET', '/heartbeat', headers=auth(token))
    await sign_live_request(req)
    client.event_hooks['request'].clear()
    assert (await client.send(req)).status_code == 200
    assert (await client.send(req)).status_code == 401
    assert (await client.get('/heartbeat', headers=auth(token))).status_code == 401
    await panel.reset_device(request, 99)
    await sign_live_request(req)
    assert (await client.send(req)).status_code == 401
    assert (await pair(await issue())).status_code == 200


async def test_panel_activation_and_link_recheck_are_separate(lab, monkeypatch):
    import json
    from fastapi import Request, HTTPException
    from app.receipts import panel, license_client
    _, sessions = lab
    monkeypatch.setattr(panel, 'SessionLocal', sessions)
    monkeypatch.setattr(panel, 'now_utc', routes.now_utc)
    monkeypatch.setattr(settings, 'RECEIPTS_ENABLED', True)
    monkeypatch.setattr(settings, 'RECEIPTS_TEST_ENABLED', False)
    monkeypatch.setattr(panel, 'status', AsyncMock(return_value={'state': 'unused'}))
    config = json.loads((await panel.config()).body)
    assert 99 in config['reviewers'] and config['cards'] == [] and 'token' not in config
    request = Request({'type':'http', 'scheme':'https', 'path':'/', 'query_string':b'',
                       'headers':[(b'host', b'receipts.test')]})
    monkeypatch.setattr(panel, 'activate', AsyncMock(return_value=LIVE))
    activated = await panel.licence_activate(request, 'synthetic-only')
    assert json.loads(activated.body) == {'ok': True, 'license': LIVE}
    await panel.reset_device(request, 99)
    # A successful activation cannot be reused after a change at the issuer.
    for state, expected in [('suspended',403), ('revoked',403), ('expired',403), ('unavailable',503)]:
        monkeypatch.setattr(license_client, 'status', AsyncMock(return_value={'state':state}))
        with pytest.raises(HTTPException) as error:
            await panel.issue_token(request, 'review', 99, 0, '', '')
        assert error.value.status_code == expected
    monkeypatch.setattr(license_client, 'status', AsyncMock(return_value=LIVE))
    with pytest.raises(HTTPException) as error:
        await panel.issue_token(request, 'review', 999999, 0, '', '')
    assert error.value.status_code == 422
    response = await panel.issue_token(request, 'review', 99, 0, '', '')
    data = json.loads(response.body)
    assert response.headers['cache-control'] == 'no-store'
    assert data['expires_seconds'] == 600
    path, secret = data['token'].split('#')
    assert path == 'https://receipts.test/api/receipts/v1/pair'
    assert len(secret) == 32 and 'synthetic-only' not in data['token']


def test_registry_hints_are_never_authorizations():
    registry = routes.banks
    assert len(registry.BANKS)==len(registry.REGISTRY['banks'])==30
    assert sum(x['category']=='domestic' for x in registry.BANKS.values())==26
    assert not any(b['verified_sources'] for b in registry.BANKS.values())
    assert '700717' not in registry.profile('melli')['candidates']
    assert {'0999920000','9999920000','09999987641'} <= set(registry.profile('saman')['candidates'])
    assert 'com.samanpr.blu' in registry.profile('saman')['candidate_packages']
    assert not registry.bank_confirms_transaction()


async def test_device_reviewed_sources_never_elevate_an_event(lab,monkeypatch):
    client,sessions=lab
    async with sessions.begin() as s:
        s.add(routes.ReceiptBankProfile(card_id=1,bank_id='saman',destination=routes.digest('9999999999994821')))
    epoch=int(PAID.replace(tzinfo=timezone.utc).timestamp())
    monkeypatch.setattr(routes.banks,'time',SimpleNamespace(time=lambda:epoch-1))
    path='/bank-sources'
    headers=auth(DEVICE)
    assert (await client.get(path,headers=auth(OWNER))).status_code==403
    assert (await client.get(path,headers=headers)).json()['sources']==[]
    new=dict(action='add',bank_id='saman',source_kind='bank_sms',app_package='sms.example',
             notification_title='0999920000',signing_cert='b'*64,confirmed=True,registry_version=1)
    async def change(**kw):
        return await client.post(path,headers=headers,json=new|kw)
    for invalid in [dict(confirmed=False),dict(notification_title='3000*'),dict(notification_title='OTP 12345'),
                    dict(registry_version=0),dict(raw='forbidden')]:
        assert (await change(**invalid)).status_code==422
    assert (await change(bank_id='sepah')).status_code==409
    row=(await change()).json()['sources'][0]
    assert row['approval_status']=='manual_only' and (await change()).json()['sources']==[row]
    assert len((await change(notification_title='9999920000')).json()['sources'])==2
    event=notice(source_package='sms.example',source_kind='bank_sms',source_title='0999920000',
                 signing_cert='b'*64,reference='a'*64)
    async def send(**kw):
        return await client.post('/signals',headers=headers,json=event|kw)
    for invalid in [dict(source_title='+98999920000'),dict(source_title='20000'),dict(source_kind='bank_notification'),
                    dict(signing_cert='c'*64),dict(reference=None),dict(source_package='sms.other')]:
        assert (await send(**invalid)).status_code==422
    assert (await send()).json()['new']
    assert not (await send()).json()['new']
    assert (await send(source_title='9999920000')).status_code==409
    assert not (await send(event_id=str(uuid4()),source_title='9999920000')).json()['new']
    assert (await send(event_id=str(uuid4()),amount_irt=123)).status_code==200
    async with sessions.begin() as s:
        assert (await s.get(ReceiptAccount,1)).paused
        assert not await s.scalar(select(func.count()).select_from(routes.ReceiptVerifiedSignal))
    assert (await change(action='remove',source_id=row['source_id'])).status_code==200
    assert (await send()).status_code==422
    monkeypatch.setattr(routes.banks,'time',SimpleNamespace(time=lambda:row['valid_until']))
    assert (await send(source_title='9999920000')).status_code==422


async def test_dapp_day_chart_is_scoped_and_not_paginated(lab):
    client,sessions=lab
    async with sessions.begin() as s:
        s.add(routes.ReceiptBankProfile(card_id=1,bank_id='saman',destination=routes.digest('9999999999994821')))
        for i in range(54):
            order=Order(id=5000+i,user_id=1,plan_id=1,payment_card_id=1,amount_irt=10000,
                        payment_method='card:fixture',status='waiting_receipt',receipt_file_id=f'fixture-{i}',
                        receipt_reviewer_telegram_id=88 if i<2 else 99,created_at=PAID-timedelta(minutes=2))
            s.add(order)
            await s.flush()
            await observe(s,order,PAID)
            if i!=52:
                item=await s.get(ReceiptObservation,order.id)
                order.status='paid'
                item.confirmed_at=PAID if i!=53 else PAID-timedelta(days=1)
    result=(await client.get('/orders',headers=auth(OWNER))).json()
    assert len(result['items'])==50 and result['more']
    assert len(result['confirmed_hourly_irt'])==24 and sum(result['confirmed_hourly_irt'])==520000
    assert result['confirmed_hourly_irt'][10]==520000 and result['local_hour']==10
    assert result['items'][0]['bank_fa']=='سامان'
    restricted=(await client.get('/orders',headers=auth(REVIEWER))).json()
    assert sum(restricted['confirmed_hourly_irt'])==20000
    assert 'confirmed_hourly_irt' not in (await client.get('/orders?today=false',headers=auth(REVIEWER))).json()
    assert (await client.get('/orders/5000',headers=auth(REVIEWER))).json()['bank_id']=='saman'
    assert (await client.get('/orders/5004',headers=auth(REVIEWER))).status_code==404


async def test_one_link_owner_phone_and_receiver_revocation(lab,monkeypatch):
    from app.receipts import panel,license_client
    from fastapi import Request
    client,sessions=lab
    await enable_live_access(sessions,monkeypatch)
    monkeypatch.setattr(panel,'SessionLocal',sessions)
    monkeypatch.setattr(panel,'now_utc',routes.now_utc)
    monkeypatch.setattr(license_client,'status',AsyncMock(return_value=LIVE))
    monkeypatch.setattr(routes.banks,'time',SimpleNamespace(time=lambda:PAID.replace(tzinfo=timezone.utc).timestamp()-10))
    async with sessions.begin() as s:
        s.add(PaymentCard(id=2,card_number='9999999999996801',owner_name='Fixture',server_type='all'))
    body={'bank_id':'saman','suffix':'6801'}
    path='/accounts/2/receiver'
    assert (await client.post(path,headers=auth(REVIEWER),json=body)).status_code==403
    assert (await client.post(path,headers=auth(DEVICE),json=body)).status_code==403
    assert 'receiver_banks' not in (await client.get('/accounts',headers=auth(REVIEWER))).json()
    assert (await client.get('/heartbeat',headers=auth(OWNER))).status_code==200
    accounts=(await client.get('/accounts',headers=auth(OWNER))).json()
    assert accounts['receiver_banks'] and '9999999999996801' not in str(accounts)
    assert next(a for a in accounts['items'] if a['card_id']==2)['receiver_available']
    assert (await client.post('/accounts/1/receiver',headers=auth(OWNER),json=dict(body,suffix='4821'))).status_code==409
    assert (await client.post(path,headers=auth(OWNER),json=dict(body,suffix='0000'))).status_code==409
    assert (await client.post(path,headers=auth(OWNER),json=dict(body,bank_id='unknown'))).status_code==422
    reply=(await client.post(path,headers=auth(OWNER),json=body)).json()
    assert 'token' not in reply
    rid=reply['receiver']
    assert (await client.post(path,headers=auth(OWNER),json=body)).json()['receiver']==rid
    assert (await client.post(path,headers=auth(OWNER),json=dict(body,bank_id='melli'))).status_code==409
    q='?receiver='+str(rid)
    assert (await client.get('/bank-sources',headers=auth(OWNER))).status_code==403
    assert (await client.get('/bank-sources'+q,headers=auth(REVIEWER))).status_code==403
    assert (await client.get('/bank-sources'+q,headers=auth(DEVICE))).status_code==403
    src={'action':'add','bank_id':'saman','registry_version':1,'app_package':'android.telephony.sms',
         'source_kind':'bank_sms','notification_title':'0999920000','confirmed':True,'sample_complete':True}
    evt=notice(source_kind='bank_sms',source_title=src['notification_title'],source_package=src['app_package'],
               suffix='6801',reference='a'*64)
    assert (await client.post('/signals'+q,headers=auth(OWNER),json=evt)).status_code==422
    result=await client.post('/bank-sources'+q,headers=auth(OWNER),json=src)
    assert result.json()['sources'][0]['approval_status']=='manual_only'
    assert (await client.post('/signals'+q,headers=auth(OWNER),json=dict(evt,source_title='other'))).status_code==422
    for new in (True,False):
        assert (await client.post('/signals'+q,headers=auth(OWNER),json=evt)).json()['new'] is new
    assert (await client.get('/orders',headers=auth(OWNER))).status_code==200
    request=Request({'type':'http','scheme':'https','path':'/','query_string':b'','headers':[(b'host',b'receipts.test')]})
    await panel.reset_device(request,99)
    assert (await client.get('/bank-sources'+q,headers=auth(OWNER))).status_code==401
    async with sessions() as s:
        assert (await s.get(ReceiptCredential,rid)).revoked
        assert await s.scalar(select(func.count()).select_from(routes.ReceiptVerifiedSignal))==0
        assert await s.scalar(select(func.count()).select_from(routes.ReceiptApproval))==0


async def test_signed_renewal_never_extends_replay_outage_or_expired_session(lab,monkeypatch):
    from app.receipts import license_client
    client,sessions=lab
    await enable_live_access(sessions,monkeypatch)
    status=AsyncMock(return_value=LIVE)
    monkeypatch.setattr(license_client,'status',status)
    async def expiry():
        async with sessions() as s:
            return await s.scalar(select(ReceiptCredential.expires_at).where(ReceiptCredential.actor==99))
    original=await expiry()
    for state in ('suspended','unavailable','expired','revoked'):
        status.return_value={'state':state}
        assert (await client.get('/heartbeat',headers=auth(OWNER))).status_code in (403,503)
        assert await expiry()==original
    status.return_value=LIVE
    client.event_hooks['request'].clear()
    request=client.build_request('GET','/heartbeat',headers=auth(OWNER))
    assert (await client.send(request)).status_code==401 and await expiry()==original
    await sign_live_request(request)
    assert (await client.send(request)).status_code==200
    renewed=await expiry()
    assert renewed==routes.now_utc()+timedelta(days=30)
    monkeypatch.setattr(routes,'now_utc',lambda:renewed-timedelta(days=1))
    assert (await client.send(request)).status_code==401 and await expiry()==renewed
    monkeypatch.setattr(routes,'now_utc',lambda:renewed)
    await sign_live_request(request)
    assert (await client.send(request)).status_code==401 and await expiry()==renewed


@pytest.mark.parametrize('decision', ['approve','reject'])
async def test_app_decision_updates_each_private_telegram_message(lab,monkeypatch,decision):
    from app.receipts import license_client, telegram_sync as sync
    from app.receipts.models import ReceiptReviewMessage, ReceiptApproval
    from contextlib import asynccontextmanager
    from app.api import miniapp
    client,sessions=lab
    await seed(sessions)
    await enable_live_access(sessions,monkeypatch)
    monkeypatch.setattr(license_client,'status',AsyncMock(return_value=LIVE))
    monkeypatch.setattr(sync,'SessionLocal',sessions)
    monkeypatch.setattr(settings,'BOT_TOKEN','123:fixture')
    bot=SimpleNamespace(id=123,edit_message_reply_markup=AsyncMock())
    @asynccontextmanager
    async def connected():
        yield bot
    monkeypatch.setattr(miniapp,'telegram_bot',connected)
    async with sessions() as s:
        order=await s.get(Order,1042)
    for chat,mid in ((99,14),(99,14),(88,14),(99,27)):
        await sync.remember(sessions,bot,order,chat,SimpleNamespace(message_id=mid,chat=SimpleNamespace(id=chat)))
    await sync.remember(sessions,bot,order,99,SimpleNamespace(message_id=19,chat=SimpleNamespace(id=88)))
    await sync.dispatch()
    bot.edit_message_reply_markup.assert_not_awaited()
    data={'amount':385000,'snapshot':routes.digest('test-file')}
    path='/orders/1042/'
    assert (await client.post(path+decision,headers=auth(OWNER),json=data)).status_code==200
    assert (await client.post(path+('reject' if decision=='approve' else 'approve'),headers=auth(OWNER),json=data)).status_code==409
    await sync.dispatch()
    if decision=='approve':
        assert all('پردازش' in c.kwargs['reply_markup'].inline_keyboard[0][0].text
                   for c in bot.edit_message_reply_markup.await_args_list)
        assert bot.edit_message_reply_markup.await_count==3
        bot.edit_message_reply_markup.reset_mock()
        async with sessions.begin() as s:
            (await s.get(Order,1042)).status='paid'
            (await s.get(ReceiptApproval,1042)).state='done'
    # A slow sendPhoto may finish after the decision.
    await sync.remember(sessions,bot,order,99,SimpleNamespace(message_id=71))
    await sync.dispatch()
    await sync.dispatch()
    calls=bot.edit_message_reply_markup.await_args_list
    assert len(calls)==4
    assert {(c.kwargs['chat_id'],c.kwargs['message_id']) for c in calls}=={(99,14),(88,14),(99,27),(99,71)}
    for c in calls:
        row,=c.kwargs['reply_markup'].inline_keyboard
        label,=row
        assert label.callback_data=='noop'
        assert ('تأیید شد' if decision=='approve' else 'رد شد') in label.text
    async with sessions() as s:
        assert not await s.scalar(select(ReceiptReviewMessage.id))


async def test_telegram_failure_retries_only_the_edit_and_restores_cancelled_approval(lab,monkeypatch):
    from app.receipts import telegram_sync as sync
    from app.receipts.models import ReceiptReviewMessage
    _,sessions=lab
    await seed(sessions)
    await enable_live_access(sessions,monkeypatch)
    bot=SimpleNamespace(id=123,edit_message_reply_markup=AsyncMock(side_effect=[TimeoutError(),True]))
    async with sessions() as s:
        order=await s.get(Order,1042)
    await sync.remember(sessions,bot,order,99,SimpleNamespace(message_id=200))
    async with sessions.begin() as s:
        (await s.get(Order,1042)).status='processing'
        ident=await s.scalar(select(ReceiptReviewMessage.id))
    await sync.sync_one(sessions,bot,ident)
    async with sessions.begin() as s:
        msg=await s.get(ReceiptReviewMessage,ident)
        assert msg.attempts==1 and msg.due>sync.now_utc()
        msg.due=sync.now_utc()
        (await s.get(Order,1042)).status='waiting_receipt'
    await sync.sync_one(sessions,bot,ident)
    rows=bot.edit_message_reply_markup.await_args.kwargs['reply_markup'].inline_keyboard
    assert rows[-1][0].callback_data=='pending_receipts:order:1042'
    async with sessions() as s:
        assert (await s.get(Order,1042)).status=='waiting_receipt'
        assert not await s.scalar(select(routes.ReceiptApproval.order_id))


@pytest.mark.parametrize('signal_first',[False,True])
async def test_ocr_and_device_source_exact_match_no_delivery_or_reuse(lab,monkeypatch,signal_first):
    from app.receipts import license_client,worker
    client,sessions=lab
    await enable_live_access(sessions,monkeypatch)
    monkeypatch.setattr(license_client,'status',AsyncMock(return_value=LIVE))
    monkeypatch.setattr(worker,'license_status',AsyncMock(return_value=LIVE))
    monkeypatch.setattr(worker,'now_utc',routes.now_utc)
    monkeypatch.setattr(worker,'SessionLocal',sessions)
    epoch=int(PAID.replace(tzinfo=timezone.utc).timestamp())
    monkeypatch.setattr(routes.banks,'time',SimpleNamespace(time=lambda:epoch-1))
    async with sessions.begin() as s:
        s.add(routes.ReceiptBankProfile(card_id=1,bank_id='saman',destination=routes.digest('9999999999994821')))
        (await s.get(ReceiptAccount,1)).mode='suggest'
    new=dict(action='add',bank_id='saman',source_kind='bank_sms',app_package='sms.example',
             notification_title='0999920000',signing_cert='b'*64,confirmed=True,registry_version=1)
    assert (await client.post('/bank-sources',headers=auth(DEVICE),json=new)).status_code==200
    text='۳٬۸۵۰٬۰۰۰ ریال\nکارت مقصد: ۴۸۲۱\n۱۴۰۵/۰۹/۲۳ ۱۰:۰۲\nشناسه رهگیری: ۰۰۱۲۳۴۵۶'
    fields=extract_receipt(text,'Asia/Tehran')
    assert fields==Extracted(385000,'4821',PAID,routes.digest('00123456'))
    assert extract_receipt(text+'\nکد پیگیری: ۲۳۴۵۶۷','Asia/Tehran').reference is None
    monkeypatch.setattr(worker,'get_receipt_image',AsyncMock(return_value=b'synthetic'))
    monkeypatch.setattr(worker,'recognize',AsyncMock(return_value=fields))
    data=notice(source_package='sms.example',source_kind='bank_sms',source_title='0999920000',
                signing_cert='b'*64,reference=fields.reference)
    async def submit():
        assert (await client.post('/signals',headers=auth(DEVICE),json=data)).status_code==200
    if signal_first: await submit()
    await seed(sessions,extracted=None)
    await worker.tick()
    if not signal_first: await submit()
    await worker.tick()
    item=(await client.get('/orders/1042',headers=auth(OWNER))).json()
    assert item['status']=='suggested' and item['reason']=='exact_match' and item['signal']['amount']==385000
    worker.recognize.assert_awaited_once()
    async with sessions() as s:
        assert (await s.get(Order,1042)).status=='waiting_receipt'
        assert not await s.scalar(select(routes.ReceiptApproval.order_id))
    from app.receipts import telegram_sync as sync
    bot=SimpleNamespace(id=123,edit_message_reply_markup=AsyncMock())
    async with sessions() as s:
        order=await s.get(Order,1042)
    for mid in (17,18):
        await sync.remember(sessions,bot,order,99,SimpleNamespace(message_id=mid),detail=mid==18)
    async with sessions() as s:
        ids=list(await s.scalars(sync.changes(bot.id)))
    assert len(ids)==1
    await sync.sync_one(sessions,bot,ids[0])
    edited=bot.edit_message_reply_markup.await_args.kwargs
    assert edited['message_id']==17 and 'تطبیق' in edited['reply_markup'].inline_keyboard[0][0].text
    async with sessions() as s:
        assert not list(await s.scalars(sync.changes(bot.id)))
    if signal_first:
        removed=(await client.get('/bank-sources',headers=auth(DEVICE))).json()['sources'][0]
        assert (await client.post('/bank-sources',headers=auth(DEVICE),
                json=new|dict(action='remove',source_id=removed['source_id']))).status_code==200
        item=(await client.get('/orders/1042',headers=auth(OWNER))).json()
        assert item['signal'] is None and item['status']=='review'
        return
    # A second receipt cannot use the same event.
    await seed(sessions,ident=1043,extracted=fields)
    async with sessions() as s:
        assert (await s.get(ReceiptObservation,1042)).reason=='ambiguous'


@pytest.mark.parametrize('flow', ['sms','renew','wallet','pause','wrong','dupe','revoke','late','channel','pause_all','conflict','ceiling','unlicensed','dispatch'])
async def test_local_owner_policy(lab,monkeypatch,flow):
    from app.receipts import panel, approval, automatic, license_client
    from fastapi import FastAPI
    client,sessions=lab
    await enable_live_access(sessions,monkeypatch)
    clock=[PAID-timedelta(minutes=4)]
    for module in (routes,panel,automatic,approval):
        monkeypatch.setattr(module,'now_utc',lambda:clock[0])
    monkeypatch.setattr(routes.banks,'time',SimpleNamespace(
        time=lambda:int(clock[0].replace(tzinfo=timezone.utc).timestamp())))
    monkeypatch.setattr(license_client,'status',AsyncMock(return_value=LIVE))
    for module in (panel,approval):
        monkeypatch.setattr(module,'SessionLocal',sessions)
    app=FastAPI()
    app.include_router(panel.router)
    app.dependency_overrides[panel._auth_user]=lambda:'owner'
    async with sessions.begin() as s:
        s.add(routes.ReceiptBankProfile(card_id=1,bank_id='saman',destination=routes.digest('9999999999994821')))
    sources=[('bank_sms','android.telephony.sms','09999987641',''),
             ('bank_notification','com.samanpr.blu','بلو','b'*64)]
    for kind,pkg,title,cert in sources:
        change=dict(action='add',bank_id='saman',source_kind=kind,app_package=pkg,
                    notification_title=title,signing_cert=cert,confirmed=True,registry_version=1,sample_complete=True)
        result=await client.post('/bank-sources',headers=auth(DEVICE),json=change)
        assert result.status_code==200
    ids=[row['source_id'] for row in result.json()['sources']]
    base='/admin/api/v2/receipt-app/'
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url='https://receipts.test') as web:
        form=dict(card_id=1,channel='either',selected=','.join(ids),exclusive_card=True,enabled=True,
                  mode='auto',paused=False,ceiling=500000,match_seconds=60,wait_seconds=1800)
        if flow=='ceiling':
            form.update(ceiling=384999)
        if flow=='channel':
            form.update(channel='bank_notification',selected=ids[1])
        assert (await web.post(base+'policy',data=form)).status_code==422
        assert (await web.post(base+'policy',data=form|dict(risk=True,exclusive_card=False))).status_code==422
        saved=await web.post(base+'policy',data=form|dict(risk=True))
        assert saved.status_code==200,saved.text
        clock[0]=PAID+timedelta(seconds=10)
        fields=Extracted(385000,'4821',PAID,'a'*64)
        method='renew:1' if flow=='renew' else 'card:fixture'
        if flow!='sms':
            await seed(sessions,extracted=fields,method=method)
        if flow=='dupe':
            await seed(sessions,ident=1043,extracted=fields)
        if flow=='wallet':
            async with sessions.begin() as s:
                order=await s.get(Order,1042)
                order.plan_id=None
                order.payment_method='wallet_topup:all'
        if flow=='late':
            clock[0]+=timedelta(minutes=17)
        for idx in ([0,1] if flow in ('wallet','conflict') else [int(flow=='renew')]):
            kind,pkg,title,cert=sources[idx]
            event=notice(source_package=pkg,source_kind=kind,source_title=title,
                         signing_cert=cert,reference=fields.reference,amount_irt=385001 if flow=='wrong' or (flow=='conflict' and idx) else 385000)
            assert (await client.post('/signals',headers=auth(DEVICE),
                json=event|dict(destination_proof='0'*64))).status_code==422
            event['destination_proof']=routes.digest(event['event_id']+':9999999999994821')
            for _ in range(2):
                response=await client.post('/signals',headers=auth(DEVICE),json=event)
                assert response.status_code==200
        if flow=='sms':
            await seed(sessions,extracted=fields)
        for delay in [1,40]:
            clock[0]+=timedelta(seconds=delay)
            async with sessions.begin() as s:
                account=await lock_account(s,1)
                await reconcile(s,account,clock[0])
                await automatic.enqueue_live(s,account,scope_for(LIVE))
                await s.flush()
                if delay==1:
                    assert not await s.get(routes.ReceiptApproval,1042)
        if flow=='pause_all':
            assert (await web.post(base+'pause-all')).status_code==200
        if flow=='pause':
            assert (await web.post(base+'pause',data={'card_id':1})).status_code==200
        if flow=='revoke':
            assert (await client.post('/bank-sources',headers=auth(DEVICE),
                json=dict(action='remove',source_id=ids[0],bank_id='saman'))).status_code==200
    if flow=='dispatch':
        from contextlib import asynccontextmanager
        from app.api import miniapp
        from app.bot.handlers.public import buy
        bot=object()
        @asynccontextmanager
        async def connected():
            yield bot
        async def complete(oid,calling_bot,*,admin_chat_id):
            async with sessions.begin() as s:
                order=await s.get(Order,oid)
                assert order.pricing_meta['receipt_match_reason']=='local_exact'
                order.status='paid'
        deliver=AsyncMock(side_effect=complete)
        monkeypatch.setattr(approval,'license_status',AsyncMock(return_value=LIVE))
        monkeypatch.setattr(miniapp,'telegram_bot',connected)
        monkeypatch.setattr(buy,'process_approved_order_background',deliver)
        await asyncio.gather(approval.dispatch(),approval.dispatch())
        await approval.dispatch()
        deliver.assert_awaited_once_with(1042,bot,admin_chat_id=99)
        result=await client.get('/orders/1042',headers=auth(OWNER))
        assert result.json()['reason']=='local_exact'
        return
    accepted=flow in ('sms','renew','wallet')
    async with sessions() as s:
        obs=await s.get(ReceiptObservation,1042)
        if accepted or flow in ('pause','revoke','pause_all','unlicensed'):
            assert await s.get(routes.ReceiptApproval,1042),(obs.state,obs.reason)
    scope='other' if flow=='unlicensed' else scope_for(LIVE)
    assert await approval.claim(1042,scope)==(99 if accepted else None)
    assert await approval.claim(1042,scope_for(LIVE)) is None
    async with sessions() as s:
        if flow=='wallet':
            assert (await s.get(User,1)).wallet_balance==385000
            assert (await s.get(Order,1042)).status=='paid'
            assert await s.scalar(select(func.count()).select_from(ReceiptSignal))==1
        if not accepted:
            assert (await s.get(Order,1042)).status=='waiting_receipt'


def test_receipt_destination_and_negative_status():
    text='385000 toman\ndestination: 9999999999994821\n2026-12-14 10:02\ntracking: 00123456'
    item=extract_receipt(text,'Asia/Tehran')
    assert item.for_card('9999-9999-9999-4821').reference
    assert not item.for_card('1111111111114821').reference
    for extra in ['OTP','pending','rejected','برداشت','رمز پویا','برگشت خورد','ناموفق']:
        assert not extract_receipt(text+'\n'+extra,'Asia/Tehran').reference


async def test_pair_preview_and_lost_response_are_scoped_and_single_issue(lab,monkeypatch):
    client,sessions = lab
    code = 'x'*32
    async with sessions.begin() as s:
        s.add(ReceiptPairing(digest=routes.access_digest(code,'test'), role='device',card_id=1,
                             expires_at=PAID+timedelta(days=1)))

    async def signed(key='a'*64, check=False):
        req=client.build_request('POST','/pair',json={'code':code},headers=auth(code))
        with monkeypatch.context() as mp:
            mp.setattr(settings,'RECEIPTS_ENABLED',True)
            await sign_live_request(req)
        del req.headers['authorization']
        req.headers['X-DBot-Pair-Request']=key
        if check:
            req.headers['X-DBot-Pair-Check']='1'
        return req

    preview = await client.send(await signed(check=True))
    assert preview.status_code==200 and preview.json()['preview']
    assert 'token' not in preview.json() and preview.json()['account']['suffix']=='4821'
    async with sessions.begin() as s:
        link=await s.get(ReceiptPairing,routes.access_digest(code,'test'))
        assert link.used_at is None
        before=await s.scalar(select(func.count()).select_from(ReceiptCredential))

    req=await signed()
    first=await client.send(req)
    assert first.status_code==200
    assert (await client.send(req)).status_code==401
    assert (await client.send(await signed('b'*64))).status_code==401
    second=await client.send(await signed(check=True))
    assert second.status_code==200 and second.json()['token']==first.json()['token']
    now=routes.now_utc()
    with monkeypatch.context() as mp:
        mp.setattr(routes,'now_utc',lambda:now+timedelta(minutes=2))
        assert (await client.send(await signed())).status_code==401
    async with sessions.begin() as s:
        assert await s.scalar(select(func.count()).select_from(ReceiptCredential))==before+1
        cred=await s.scalar(select(ReceiptCredential).order_by(ReceiptCredential.id.desc()).limit(1))
        cred.revoked=True
    assert (await client.send(await signed())).status_code==401
