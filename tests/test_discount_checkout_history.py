"""Discounts across actual dispatcher pages, the checkout API and admin reporting."""
import asyncio
from datetime import datetime
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock

import pytest
from aiogram import F
from aiogram.filters import StateFilter
from sqlalchemy import func, select

from test_discount_scopes import admin, form
from test_miniapp import client
from test_miniapp_checkout import native, H, body, image_bytes
from test_unified_bot_navigation import env, ui
from app.bot.handlers.public import my_services as renew
from app.database.models import ClientService, DiscountCode, DiscountUsage, Order, Plan, User, WalletTransaction

ADMIN = '/admin/api/v2/discounts'
CHECKOUT = '/api/miniapp/checkout'
JSON = {'Accept': 'application/json'}


async def setup_code(sessions, **changes):
    async with sessions() as s:
        (await s.get(Plan, 1)).price_irt = 650000
        (await s.get(ClientService, 1)).purchase_category_id = 1
        user = await s.get(User, 1)
        user.wallet_balance = 2000000
        user.username = 'customer'
        code = await s.get(DiscountCode, 1)
        for key, value in dict({'discount_type': 'percent', 'value': 20}, **changes).items():
            setattr(code, key, value)
        await s.commit()


def test_expiry_form_and_permissions(admin, monkeypatch):
    api, sessions = admin
    from app.core.config import settings
    monkeypatch.setattr(settings, 'TZ', 'Asia/Tehran')
    url = '/admin/discounts/add'
    for invalid in ['', '2035-02-29T11:10', 'not a date', '2035-02-01T10:00+02:65']:
        assert api.post(url, data=form(expiry_mode='at', expires_at=invalid), headers=JSON).status_code == 400
    assert api.post(url, data=form(expiry_mode='at', expires_at='2035-11-11T08:30'), headers=JSON).status_code == 200
    def read():
        return api.get(ADMIN).json()['items'][0]
    assert read()['expires_at'] == '2035-11-11T08:30:00+03:30'
    assert read()['status'] == 'active'
    did = read()['id']
    def edit(**kw):
        assert api.post(f'/admin/discounts/{did}/edit', data=form(**kw), headers=JSON).status_code == 200
    edit()
    assert read()['expires_at'] == '2035-11-11T08:30:00+03:30'
    edit(expires_at='2020-01-01T10:00Z')
    assert read()['status'] == 'expired' and read()['expires_at'].startswith('2020-01-01T13:30')
    edit(expiry_mode='never', is_active='false')
    assert read()['expires_at'] is None and read()['status'] == 'inactive'
    api.app.dependency_overrides.clear()
    assert api.get(f'{ADMIN}/{did}/history', follow_redirects=False).status_code in (401, 403)


def test_history_counts_and_unknown_orders(native, admin):
    api, sessions = admin
    async def seed():
        await setup_code(sessions, used_count=4, max_uses=7)
        async with sessions() as s:
            s.add(Order(id=2, user_id=1, plan_id=1, amount_irt=520000, payment_method='renew:1', status='paid'))
            s.add(Order(id=3, user_id=2, plan_id=1, amount_irt=520000, payment_method='card:a',
                        status='waiting_receipt', receipt_file_id='photo'))
            for uid, source in [(1, 'buy_order:1'), (1, 'renew_order:2'), (2, 'buy_order:3'), (2, 'buy')]:
                s.add(DiscountUsage(discount_id=1, user_id=uid, source=source))
            await s.commit()
    asyncio.run(seed())
    url = ADMIN + '/1/history'
    page = api.get(url, params={'q': '@CUSTOMER', 'page_size': 1, 'page': 2})
    assert 'no-store' in page.headers['cache-control']
    data = page.json()
    assert data['total'] == 2 and len(data['items']) == 1
    assert data['unique_users'] == 1 and data['confirmed_uses'] == 2 and data['remaining'] == 3
    assert data['unknown'] == data['pending'] == 1
    row = data['items'][0]
    assert row['user_uses'] == 2 and row['telegram_id'] == 11 and row['full_name'] == 'مشتری'
    assert api.get(url + '?q=22&status=pending').json()['items'][0]['order_id'] == 3
    legacy = api.get(url + '?status=unknown').json()['items'][0]
    assert legacy['order_id'] is None and legacy['amount_irt'] is None
    assert api.get(url + '?q=%25').json()['total'] == 0
    assert api.get(url + '?page_size=101').status_code == 422
    assert api.post('/admin/discounts/1/delete', headers=JSON).status_code == 200
    assert api.get(ADMIN).json()['items'] == []
    archived = api.get(ADMIN + '?include_archived=true').json()['items'][0]
    assert archived['status'] == 'archived' and archived['archived_at'] and not archived['is_active']
    assert api.get(url).json()['total'] == 4
    assert api.post('/admin/discounts/1/delete', headers=JSON).status_code == 200
    assert api.get(url).json()['total'] == 4
    assert api.post('/admin/discounts/1/edit', headers=JSON, data=form(is_active='true')).status_code == 409


def mock_delivery(buy, monkeypatch):
    for name in ['send_buyer_notice', 'notify_paid_order', 'send_service_card', 'send_service_success_notice',
                 'send_home', 'send_admin_notice', 'edit_admin_receipt_keyboard', 'report_bot_error',
                 'safe_callback_answer', 'ui_message']:
        monkeypatch.setattr(buy, name, AsyncMock())
    monkeypatch.setattr(buy, 'apply_purchase_commission', AsyncMock(return_value=0))
    monkeypatch.setattr(buy.XuiService, 'renew_client_on_plan', AsyncMock(return_value={}))
    async def create(s, user, server, plan, name, password=None):
        service = ClientService(user_id=user.id, server_id=server.id, plan_id=plan.id,
                                client_username=name, xui_email=name, sub_link='https://example.test/sub')
        s.add(service)
        await s.flush()
        return service, service.sub_link
    monkeypatch.setattr(buy, 'build_service', AsyncMock(side_effect=create))


async def test_renew_discount_real_page_to_approved_receipt(native, env, monkeypatch, admin):
    api, sessions, reviewer, buy = native
    await setup_code(sessions)
    monkeypatch.setattr(renew, 'SessionLocal', sessions)
    mock_delivery(buy, monkeypatch)
    bot, tg, dp, text, click, _ = env
    router = dp.sub_routers[0]
    router.message.register(renew.renew_discount_apply, StateFilter(renew.RenewDiscountInput.code))
    router.callback_query.register(renew.renew_pay, F.data.startswith('svc:renew_pay:'))
    await text('/start')
    state = dp.fsm.get_context(bot=bot, chat_id=11, user_id=11)
    await state.update_data(renewal_service_id=1, renewal_plan_id=1)
    await state.set_state(renew.RenewDiscountInput.code)
    await text('SAVE', mid=3)
    async def active():
        page = (await ui.load_ui(bot, 11))['active']
        assert page
        return tg.messages[page['id']]
    page = await active()
    assert '520,000' in page.text
    buttons = [b for row in page.reply_markup.inline_keyboard for b in row]
    assert any('کیف پول' in b.text for b in buttons)
    assert (await state.get_data())['renew_discount_code'] == 'SAVE'
    await click(next(b.text for b in buttons if 'کارت به کارت' in b.text))
    card = await active()
    assert all(v in card.text for v in ('520,000', '6037000000000001', 'Seller'))
    data = await state.get_data()
    oid = data['order_id']
    assert data['renew_final_amount'] == 520000
    callback = NS(data=f'order:approve:{oid}', from_user=NS(id=99), answer=AsyncMock(),
                  message=NS(bot=reviewer, chat=NS(id=99), message_id=123))
    await buy.approve_order_cb(callback)
    assert 'هنوز رسیدی' in buy.safe_callback_answer.await_args.args[1]
    await setup_code(sessions, expires_at=datetime(2020, 1, 1))
    receipt = NS(bot=reviewer, from_user=NS(id=11, username='customer', full_name='مشتری'),
                 photo=[NS(file_id='photo')], answer=AsyncMock())
    await buy.buy_receipt(receipt, state)
    assert '520,000' in reviewer.send_photo.await_args.kwargs['caption']
    tasks = []
    with monkeypatch.context() as local:
        local.setattr(buy, 'asyncio', NS(create_task=tasks.append))
        await buy.approve_order_cb(callback)
    assert len(tasks) == 1
    await tasks[0]
    await buy.process_approved_order_background(oid, reviewer)
    buy.XuiService.renew_client_on_plan.assert_awaited_once()
    buy.build_service.assert_not_awaited()
    async with sessions() as s:
        order = await s.get(Order, oid)
        assert (order.amount_irt, order.status, order.service_id) == (520000, 'paid', 1)
        assert (await s.get(DiscountCode, 1)).used_count == 1
    item = admin[0].get(ADMIN + '/1/history').json()['items'][0]
    assert (item['kind'], item['amount_irt'], item['status']) == ('renew', 520000, 'approved')


@pytest.mark.parametrize('sid', [None, 1])
def test_miniapp_invalid_expired_limits_and_free(native, sid, monkeypatch):
    api, sessions, bot, buy = native
    mock_delivery(buy, monkeypatch)
    payload = body('wallet', service_id=sid, discount_code='SAVE') | {'expected_amount_irt': 0}
    if sid:
        payload['username'] = 'mine'
    def post(data, suffix=''):
        return api.post(CHECKOUT + suffix, headers=H, json=data)
    for changes in [{'expires_at': datetime(2020, 1, 1)}, {'expires_at': None, 'used_count': 2},
                    {'used_count': 0, 'is_active': False}]:
        asyncio.run(setup_code(sessions, **changes))
        assert post(payload, '/quote').status_code in (400, 409, 422)
        assert post(payload).status_code in (400, 409, 422)
    asyncio.run(setup_code(sessions, is_active=True, value=100))
    assert post(payload | {'discount_code': 'BAD'}).status_code in (400, 409, 422)
    q = post(payload, '/quote')
    assert q.json()['methods'] == ['wallet'] and q.json()['amount_irt'] == 0
    result = post(payload)
    assert result.status_code == 200, result.text
    assert post(payload).json()['id'] == result.json()['id']
    assert post(payload, '/quote').status_code in (400, 409, 422)
    from app.api.miniapp_checkout import process_wallet_queue
    asyncio.run(process_wallet_queue())
    async def check():
        async with sessions() as s:
            order = await s.get(Order, result.json()['id'])
            assert order.status == 'paid' and order.amount_irt == 0
            assert (await s.get(User, 1)).wallet_balance == 2000000
            assert not await s.scalar(select(func.count(WalletTransaction.id)))
            assert (await s.get(DiscountCode, 1)).used_count == 1
    asyncio.run(check())


@pytest.mark.parametrize('sid', [None, 1])
def test_miniapp_card_cancel_resend_reject(native, sid, monkeypatch, admin):
    api, sessions, bot, buy = native
    mock_delivery(buy, monkeypatch)
    asyncio.run(setup_code(sessions))
    def create():
        data = body('card', discount_code='SAVE', service_id=sid) | {'expected_amount_irt': 520000}
        if sid:
            data['username'] = 'mine'
        r = api.post(CHECKOUT, headers=H, json=data)
        assert r.status_code == 200, r.text
        return r.json()['id']
    def history():
        return admin[0].get(ADMIN + '/1/history').json()
    path = f'{CHECKOUT}/orders/{create()}'
    for _ in range(2):
        assert api.post(path + '/cancel', headers=H, json={}).status_code == 200
    assert history()['used_count'] == 0
    oid = create()
    for _ in range(2):
        r = api.post(f'{CHECKOUT}/orders/{oid}/receipt', headers=H, files={'file': ('a.png', image_bytes(), 'image/png')})
        assert r.status_code == 200, r.text
    assert api.post(f'/api/miniapp/orders/{oid}/resend', headers=H).status_code == 200
    assert history()['pending'] == history()['used_count'] == 1
    state = NS(get_data=AsyncMock(return_value={'reject_order_id': oid}), clear=AsyncMock())
    msg = NS(text='wrong', from_user=NS(id=99), bot=bot, answer=AsyncMock(), delete=AsyncMock())
    for _ in range(2):
        asyncio.run(buy.reject_order_reason(msg, state))
    data = history()
    assert data['used_count'] == 0 and data['remaining'] == 2
    assert sorted(i['status'] for i in data['items']) == ['cancelled', 'rejected']
    assert all(i['kind'] == ('renew' if sid else 'buy') and i['amount_irt'] == 520000 for i in data['items'])
    create()
    assert history()['used_count'] == 1


@pytest.mark.parametrize('kind', ['buy', 'renew'])
@pytest.mark.parametrize('percent', [20, 100])
async def test_bot_revalidates_then_pays_once(kind, percent, native, env, monkeypatch):
    _, sessions, reviewer, buy = native
    await setup_code(sessions, value=percent)
    mock_delivery(buy, monkeypatch)
    monkeypatch.setattr(renew, 'SessionLocal', sessions)
    for name in ('notify_paid_order', 'edit_or_answer', 'send_building_notice'):
        monkeypatch.setattr(renew, name, AsyncMock())
    for name in ('send_service_info', 'ui_callback_message', 'ui_page'):
        monkeypatch.setattr(buy, name, AsyncMock())
    bot, _, dp, *_ = env
    state = dp.fsm.get_context(bot=bot, chat_id=11, user_id=11)
    user = NS(id=11)
    msg = NS(bot=reviewer, from_user=user, chat=NS(id=11), message_id=4)
    cb = NS(message=msg, from_user=user, answer=AsyncMock(),
            data='pay:wallet' if kind == 'buy' else 'svc:renew_pay:1:1:wallet')
    async def pay(code):
        await state.set_data(dict(plan_id=1, server_id=1, username='new_customer',
                                  renewal_service_id=1, renewal_plan_id=1, renew_discount_code=code,
                                  discount_code=code))
        if kind == 'buy':
            await buy.buy_payment(cb, state)
        else:
            await renew.renew_pay(cb, state)
    await pay('NO_SUCH_CODE')
    await setup_code(sessions, expires_at=datetime(2020, 1, 1))
    await pay('SAVE')
    await setup_code(sessions, expires_at=None, used_count=2)
    await pay('SAVE')
    assert not buy.build_service.called and not buy.XuiService.renew_client_on_plan.called
    await setup_code(sessions, used_count=0, value=percent)
    await pay('SAVE')
    await pay('SAVE')
    amount = 0 if percent == 100 else 520000
    async with sessions() as s:
        order = (await s.scalars(select(Order).where(Order.id != 1))).one()
        assert order.amount_irt == amount and order.status == 'paid'
        assert (await s.get(User, 1)).wallet_balance == 2000000 - amount
        assert (await s.get(DiscountCode, 1)).used_count == 1
        assert await s.scalar(select(DiscountUsage.source)) == f'{kind}_order:{order.id}'
    assert buy.build_service.await_count + buy.XuiService.renew_client_on_plan.await_count == 1


@pytest.mark.parametrize('kind', ['buy', 'renew'])
async def test_real_back_releases_only_draft_then_allows_retry(kind, native, env, monkeypatch):
    _, sessions, reviewer, buy = native
    await setup_code(sessions)
    monkeypatch.setattr(renew, 'SessionLocal', sessions)
    bot, tg, dp, text, click, _ = env
    router = dp.sub_routers[0]
    state = dp.fsm.get_context(bot=bot, chat_id=11, user_id=11)
    await text('/start')
    if kind == 'buy':
        router.message.register(buy.buy_discount_apply, StateFilter(buy.DiscountInput.code))
        router.callback_query.register(buy.buy_payment, F.data == 'pay:card')
        await state.update_data(plan_id=1, server_id=1, username='new_customer')
        await state.set_state(buy.DiscountInput.code)
    else:
        router.message.register(renew.renew_discount_apply, StateFilter(renew.RenewDiscountInput.code))
        router.callback_query.register(renew.renew_pay, F.data.startswith('svc:renew_pay:'))
        await state.update_data(renewal_service_id=1, renewal_plan_id=1)
        await state.set_state(renew.RenewDiscountInput.code)
    await text('SAVE', mid=3)
    async def press(label):
        active = (await ui.load_ui(bot, 11))['active']
        msg = tg.messages[active['id']]
        await click(next(b.text for row in msg.reply_markup.inline_keyboard for b in row if label in b.text))
    await press('کارت به کارت')
    first = (await state.get_data())['order_id']
    await press('بازگشت')
    async with sessions() as s:
        assert (await s.get(Order, first)).status == 'cancelled'
        assert (await s.get(DiscountCode, 1)).used_count == 0
    await press('کارت به کارت')
    second = (await state.get_data())['order_id']
    assert second != first
    async with sessions() as s:
        assert (await s.get(Order, second)).amount_irt == 520000
        assert (await s.get(DiscountCode, 1)).used_count == 1
