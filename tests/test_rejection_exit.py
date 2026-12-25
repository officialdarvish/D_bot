from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from aiogram.fsm.context import FSMContext
from aiogram.fsm.storage.base import StorageKey
from aiogram.fsm.storage.memory import MemoryStorage

from app.bot.handlers.admin import pending_receipts as inbox, panel_reseller_sale as panel
from app.bot.rejection import prompt, PanelReceiptReject
from app.bot.states.admin_states import OrderReceiptReject, WalletReceiptReject, ResellerReceiptReject


@pytest.mark.parametrize('step,kind', [(OrderReceiptReject.reason,'order'), (WalletReceiptReject.reason,'order'),
                                       (ResellerReceiptReject.reason,'reseller'), (PanelReceiptReject.confirm,'panel')])
@pytest.mark.parametrize('action', ['cancel','back'])
async def test_exit_does_not_decide_or_clear_another_draft(monkeypatch, step, kind, action):
    state = FSMContext(MemoryStorage(), StorageKey(bot_id=1,chat_id=2,user_id=2))
    cb = SimpleNamespace(message=AsyncMock(), answer=AsyncMock(), model_copy=Mock())
    detail = AsyncMock()
    monkeypatch.setattr(inbox, 'pending_receipts_detail', detail)
    await prompt(cb,state,step,kind,11,'reason','approve:11')
    buttons = cb.message.answer.await_args.kwargs['reply_markup'].inline_keyboard[-1]
    cb.data = next(b.callback_data for b in buttons if f':{action}:' in b.callback_data)
    cb.message.edit_reply_markup.assert_not_awaited()
    await inbox.exit_rejection(cb,state)
    assert await state.get_state() is None and not await state.get_data()
    if action=='back':
        cb.model_copy.assert_called_once_with(update={'data':f'pending_receipts:{kind}:11'})
        detail.assert_awaited_once()
    else:
        detail.assert_not_awaited()
    await prompt(cb,state,step,kind,12,'reason','approve:12')
    await inbox.exit_rejection(cb,state)
    assert (await state.get_data())['rejection_id']==12


async def test_panel_first_click_is_not_final(monkeypatch):
    state = FSMContext(MemoryStorage(), StorageKey(bot_id=1,chat_id=2,user_id=2))
    order = SimpleNamespace(status='pending',password_encrypted='fixture')
    session = AsyncMock()
    session.get.return_value = order
    manager = AsyncMock()
    manager.__aenter__.return_value = session
    monkeypatch.setattr(panel,'SessionLocal',lambda:manager)
    monkeypatch.setattr(panel,'_owner',lambda cb:True)
    cb = SimpleNamespace(message=AsyncMock(),answer=AsyncMock(),data='pgadmin:reject:11')
    cb.message.message_id=12
    await panel.panel_sale_reject(cb,state)
    assert order.status=='pending' and order.password_encrypted=='fixture'
    session.commit.assert_not_awaited()
    rows = cb.message.answer.await_args.kwargs['reply_markup'].inline_keyboard
    cb.data=rows[1][1].callback_data
    await inbox.exit_rejection(cb,state)
    cb.data=rows[0][0].callback_data
    await panel.confirm_panel_rejection(cb,state)
    session.commit.assert_not_awaited()
