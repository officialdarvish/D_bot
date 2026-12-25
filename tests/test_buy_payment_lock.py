from types import SimpleNamespace as NS
from unittest.mock import AsyncMock

import pytest
from sqlalchemy import event, select, text

from app.bot.handlers.public import buy
from app.database.models import Order, Server, User
from test_receipts_lab import lab


@pytest.fixture
async def checkout(lab, monkeypatch):
    _, sessions = lab
    async with sessions.begin() as s:
        s.add(Server(id=1, server_type='all', name='Test', username='test',
                     password_encrypted='test', panel_url='https://panel.invalid'))
        (await s.get(User, 1)).wallet_balance = 400_000

    monkeypatch.setattr(buy, 'SessionLocal', sessions)
    for name in ('ui_callback_message', 'send_buyer_notice', 'build_service'):
        monkeypatch.setattr(buy, name, AsyncMock())
    cb = NS(from_user=NS(id=55), message=NS(bot=NS()), answer=AsyncMock(), data='pay:wallet')
    state = NS(get_data=AsyncMock(return_value=dict(plan_id=1, server_id=1, username='buyer')),
               set_state=AsyncMock(), update_data=AsyncMock(), clear=AsyncMock())
    locks = []

    @event.listens_for(sessions.kw['bind'].sync_engine, 'before_execute')
    def record_lock(conn, clauseelement, multiparams, params, execution_options):
        if getattr(clauseelement, 'is_select', False) and 'FOR UPDATE' in str(clauseelement):
            locks.append(str(clauseelement))

    return sessions, cb, state, locks


async def test_buy_refreshes_concurrent_debit_after_both_lookups(checkout, monkeypatch):
    sessions, cb, state, locks = checkout

    async def debit(amount):
        async with sessions.begin() as s:
            if s.bind.dialect.name == 'postgresql':
                await s.execute(text("SET LOCAL lock_timeout = '1s'"))
            user = await s.get(User, 1)
            user.wallet_balance -= amount

    async def check_name(*args):
        await debit(10_000)
        assert not locks

    async def quote(*args, **kwargs):
        await debit(10_000)
        assert not locks
        return NS(amount_irt=385_000)

    monkeypatch.setattr(buy, 'get_service_username_error', check_name)
    monkeypatch.setattr(buy, '_prepare_buy_quote', quote)
    # A slow Telegram error message should not hold the insufficient-funds lock.
    async def on_message(*args, **kwargs):
        await debit(1)

    buy.ui_callback_message.side_effect = on_message
    await buy.buy_payment(cb, state)
    assert len(locks) == 1 and 'FROM users' in locks[0]
    assert 'کافی نیست' in buy.ui_callback_message.await_args.args[1]
    buy.build_service.assert_not_awaited()
    async with sessions() as s:
        assert (await s.get(User, 1)).wallet_balance == 379_999
        assert await s.scalar(select(Order.id)) is None


@pytest.mark.parametrize('case', ['name', 'connection', 'rate', 'card', 'crypto'])
async def test_buy_no_wallet_lock_on_error_or_external_payment(checkout, monkeypatch, case):
    sessions, cb, state, locks = checkout
    if case in {'card', 'crypto'}:
        cb.data = f'pay:{case}'
    check = AsyncMock(return_value='duplicate' if case == 'name' else None,
                      side_effect=RuntimeError if case == 'connection' else None)
    price = AsyncMock(return_value=NS(amount_irt=385_000),
                      side_effect=buy.LivePricingError if case == 'rate' else None)
    monkeypatch.setattr(buy, 'get_service_username_error', check)
    monkeypatch.setattr(buy, '_prepare_buy_quote', price)
    monkeypatch.setattr(buy.NowPaymentsService, 'create_payment', AsyncMock(return_value={'payment_id': 7}))
    await buy.buy_payment(cb, state)
    assert not locks
    assert price.await_count == int(case not in {'name', 'connection'})
    cb.answer.assert_awaited_once()
    buy.build_service.assert_not_awaited()
    async with sessions() as s:
        assert (await s.get(User, 1)).wallet_balance == 400_000
        status = await s.scalar(select(Order.status))
        assert status == {'card': 'waiting_receipt', 'crypto': 'waiting_crypto'}.get(case)


async def test_buy_rolls_back_debit_if_provisioning_fails(checkout, monkeypatch):
    sessions, cb, state, locks = checkout
    monkeypatch.setattr(buy, 'get_service_username_error', AsyncMock(return_value=None))
    monkeypatch.setattr(buy, 'handle_user_facing_error', AsyncMock())
    buy.build_service.side_effect = RuntimeError('panel unavailable')
    await buy.buy_payment(cb, state)
    assert len(locks) == 1
    buy.handle_user_facing_error.assert_awaited_once()
    state.clear.assert_awaited_once()
    async with sessions() as s:
        assert (await s.get(User, 1)).wallet_balance == 400_000
        assert await s.scalar(select(Order.id)) is None
