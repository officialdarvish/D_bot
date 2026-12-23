from datetime import datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app.bot.handlers.public import reseller
from app.bot.handlers import start


async def test_reseller_created_admin_notice_has_persistent_home_button(monkeypatch):
    monkeypatch.setattr(reseller, 'settings', SimpleNamespace(admin_ids=[11, 22]))
    bot = SimpleNamespace(send_message=AsyncMock())
    await reseller.send_reseller_created_admin_notice(
        bot, SimpleNamespace(id=9, full_name='Representative'),
        'customer', 5, 15, datetime(2030, 1, 1), hwid_limit=2
    )
    assert [call.args[0] for call in bot.send_message.await_args_list] == [11, 22]
    for call in bot.send_message.await_args_list:
        assert 'customer' in call.args[1] and 'Representative' in call.args[1]
        buttons = call.kwargs['reply_markup'].inline_keyboard
        assert [[b.callback_data for b in row] for row in buttons] == [['restart:start']]
        assert buttons[0][0].text == '🔄 شروع مجدد ربات'


@pytest.mark.parametrize('route', ['restart:start', 'report:home'])
@pytest.mark.parametrize('joined', [True, False])
async def test_report_home_keeps_report_and_opens_new_main_menu(monkeypatch, route, joined):
    monkeypatch.setattr(start, 'settings', SimpleNamespace(admin_ids=[]))
    monkeypatch.setattr(start, 'get_or_create_user', AsyncMock(return_value=SimpleNamespace(accepted_rules=True)))
    monkeypatch.setattr(start, 'get_setting_value', AsyncMock(side_effect=lambda key, default: default))
    monkeypatch.setattr(start, 'check_channel_join', AsyncMock(return_value=(joined, 'https://t.me/example', 'Join required')))
    send = AsyncMock()
    monkeypatch.setattr(start, 'send_single_message', send)
    fresh = AsyncMock()
    monkeypatch.setattr(start, '_open_main_menu_from_callback', fresh)
    edit = AsyncMock()
    delete = AsyncMock()
    bot = SimpleNamespace()
    cb = SimpleNamespace(
        data=route, from_user=SimpleNamespace(id=11), answer=AsyncMock(),
        message=SimpleNamespace(bot=bot, edit_reply_markup=edit, delete=delete),
    )
    state = SimpleNamespace(clear=AsyncMock())
    handler = start.persistent_report_home if route == 'report:home' else start.restart_from_button
    await handler(cb, state)
    state.clear.assert_awaited()
    delete.assert_not_awaited()
    if route == 'report:home':
        edit.assert_awaited_once_with(reply_markup=None)
    else:
        edit.assert_not_awaited()
    if joined:
        fresh.assert_awaited_once_with(cb, state, force_new_message=True)
        send.assert_not_awaited()
    else:
        fresh.assert_not_awaited()
        assert send.await_args.args[:3] == (bot, 11, 'Join required')
