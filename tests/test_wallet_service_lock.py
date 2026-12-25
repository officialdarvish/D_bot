import asyncio
import os
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock
from uuid import uuid4

import pytest
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.database.models import User, WalletTransaction
from app.services.wallet_service import WalletService


@pytest.mark.asyncio
async def test_wallet_uses_refreshed_row_for_both_operations():
    stale = User(id=10, wallet_balance=200)
    current = User(id=10, wallet_balance=20)
    session = SimpleNamespace(get=AsyncMock(return_value=current), add=Mock(), commit=AsyncMock())
    service = WalletService()
    assert await service.charge(session, stale, 50, 'debit') is False
    session.get.assert_awaited_once_with(User, 10, with_for_update=True, populate_existing=True)
    session.add.assert_not_called()
    session.commit.assert_not_awaited()
    session.get.reset_mock()
    await service.add_balance(session, stale, 30, 'credit')
    session.get.assert_awaited_once_with(User, 10, with_for_update=True, populate_existing=True)
    assert current.wallet_balance == 50 and stale.wallet_balance == 200
    assert session.add.call_args.args[0].amount_irt == 30
    session.commit.assert_awaited_once()


@pytest.mark.asyncio
@pytest.mark.skipif(not os.getenv('RECEIPTS_TEST_POSTGRES'), reason='Requires disposable PostgreSQL')
async def test_concurrent_debits_and_credits():
    url = os.environ['RECEIPTS_TEST_POSTGRES']
    schema = 'wallet_test_' + uuid4().hex
    admin = create_async_engine(url)
    async with admin.begin() as conn:
        await conn.execute(text(f'CREATE SCHEMA {schema}'))
    engine = create_async_engine(url, connect_args={'server_settings': {'search_path': schema}})
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    try:
        async with engine.begin() as conn:
            await conn.run_sync(User.__table__.create)
            await conn.run_sync(WalletTransaction.__table__.create)
        async with sessions.begin() as session:
            session.add(User(id=1, telegram_id=101, wallet_balance=100))
        barrier = asyncio.Barrier(2)

        async def change(credit):
            async with sessions() as session:
                user = await session.get(User, 1)
                await asyncio.wait_for(barrier.wait(), 10)
                if credit:
                    await WalletService().add_balance(session, user, 15, 'credit')
                else:
                    return await WalletService().charge(session, user, 80, 'debit')

        results = await asyncio.gather(change(False), change(False))
        assert sorted(results) == [False, True]
        await asyncio.gather(change(True), change(True))
        async with sessions() as session:
            assert (await session.get(User, 1)).wallet_balance == 50
            amounts = await session.scalars(select(WalletTransaction.amount_irt))
            assert sorted(amounts) == [-80, 15, 15]
    finally:
        await engine.dispose()
        async with admin.begin() as conn:
            await conn.execute(text(f'DROP SCHEMA {schema} CASCADE'))
        await admin.dispose()
