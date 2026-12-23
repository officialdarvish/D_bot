"""Regression tests for the persistent restart button under delivered configs."""
from __future__ import annotations

import ast
from pathlib import Path
from dataclasses import dataclass
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock
import pytest

ROOT = Path(__file__).resolve().parents[1]


@dataclass
class _Button:
    text: str
    callback_data: str | None = None


@dataclass
class _Markup:
    inline_keyboard: list[list[_Button]]


def _load_keyboard_helper():
    """Exercise the production helper without requiring the Telegram SDK."""
    path = ROOT / 'app/bot/service_presenter.py'
    tree = ast.parse(path.read_text('utf-8'))
    helper = next(node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == 'config_restart_keyboard')
    code = compile(ast.Module(body=[helper], type_ignores=[]), str(path), 'exec')
    namespace = {
        'InlineKeyboardMarkup': _Markup,
        'InlineKeyboardButton': _Button,
        'RESTART_BOT_LABEL': '🔄 شروع مجدد ربات',
        'RESTART_BOT_CALLBACK': 'restart:start',
    }
    exec(code, namespace)
    return namespace['config_restart_keyboard']


def _callbacks(markup):
    return [[button.callback_data for button in row] for row in markup.inline_keyboard]


def test_restart_keyboard_is_full_width_and_persistent():
    markup = _load_keyboard_helper()()
    assert len(markup.inline_keyboard) == 1
    button = markup.inline_keyboard[0][0]
    assert button.text == '🔄 شروع مجدد ربات'
    assert button.callback_data == 'restart:start'


def test_restart_keyboard_replaces_old_controls_without_mutating_input():
    helper = _load_keyboard_helper()
    original = _Markup(inline_keyboard=[[_Button('📥 پروفایل', 'svc:profile:24')], [_Button('🏠 خانه', 'report:home')]])
    result = helper(original)
    assert _callbacks(original) == [['svc:profile:24'], ['report:home']]
    assert _callbacks(result) == [['restart:start']]
    assert result.inline_keyboard[0] is not original.inline_keyboard[0]


def test_restart_keyboard_is_not_duplicated_if_provided_by_caller():
    helper = _load_keyboard_helper()
    original = _Markup(inline_keyboard=[[_Button('🔄 شروع مجدد ربات', 'restart:start')]])
    result = helper(original)
    assert _callbacks(result) == [['restart:start']]


@pytest.mark.parametrize('case', ['qr', 'text', 'long_caption', 'qr_overflow'])
async def test_all_standard_config_cards_attach_restart_action(monkeypatch, tmp_path, case):
    from app.bot import service_presenter as presenter
    from app.services import user_content
    from qrcode.exceptions import DataOverflowError
    from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

    qr = tmp_path / 'qr.png'
    qr.write_bytes(b'local test image')
    caption = 'Service details' if case != 'long_caption' else 'Long caption ' * 200
    monkeypatch.setattr(presenter, 'build_delivery_caption', AsyncMock(return_value=caption))
    monkeypatch.setattr(user_content, 'background_bytes', AsyncMock(return_value=None))
    make = Mock(return_value=str(qr))
    if case == 'qr_overflow':
        make.side_effect = DataOverflowError()
    monkeypatch.setattr(presenter, 'make_qr_card', make)
    bot = SimpleNamespace(send_message=AsyncMock(), send_photo=AsyncMock(), send_document=AsyncMock())
    original = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text='Temporary', callback_data='svc:profile:42')]])
    await presenter.send_service_info(bot, 42, 'customer', 'Trial', 10, 7,
                                      None if case == 'text' else 'https://example.test/sub',
                                      reply_markup=original)
    if case == 'qr':
        assert bot.send_photo.await_count == 1
        assert bot.send_photo.await_args.kwargs['caption'] == caption
        bot.send_message.assert_not_awaited()
        sent = bot.send_photo.await_args
    else:
        sent = bot.send_message.await_args
        assert sent.args == (42, caption)
        if case == 'long_caption':
            assert bot.send_photo.await_count == 1 and bot.send_photo.await_args.kwargs['reply_markup'] is None
        else:
            bot.send_photo.assert_not_awaited()
    keyboard = sent.kwargs['reply_markup']
    assert _callbacks(keyboard) == [['restart:start']]
    assert _callbacks(original) == [['svc:profile:42']]
    bot.send_document.assert_not_awaited()
    if case in {'qr', 'long_caption'}:
        assert not qr.exists()


def test_special_delivery_paths_attach_restart_action():
    reseller = (ROOT / 'app/bot/handlers/public/reseller.py').read_text('utf-8')
    public = (ROOT / 'app/bot/handlers/public/my_services.py').read_text('utf-8')
    convert = (ROOT / 'app/bot/handlers/public/convert.py').read_text('utf-8')
    renewal = (ROOT / 'app/bot/renewal_delivery.py').read_text('utf-8')
    profile = (ROOT / 'app/bot/profile_delivery.py').read_text('utf-8')
    assert "await send_config_photo(message.bot, message.chat.id, FSInputFile(qr_path), caption," in reseller
    assert "reply_markup=config_restart_keyboard(reseller_home_kb())" in reseller
    revoke = public.split("@router.callback_query(F.data.startswith('svc:revoke:'))", 1)[1].split("@router.callback_query(F.data.startswith('svc:refresh:'))", 1)[0]
    assert 'await send_config_photo(' in revoke
    assert 'await send_config_text(' in revoke
    assert 'reply_markup=config_restart_keyboard()' in revoke
    assert 'await send_service_info(' in convert
    assert 'return config_restart_keyboard(' in renewal
    assert 'reply_markup=config_restart_keyboard(reply_markup or profile_home_keyboard())' in profile


def test_restart_action_bypasses_stale_guard_and_reopens_fresh_start_page():
    main = (ROOT / 'app/main.py').read_text('utf-8')
    start = (ROOT / 'app/bot/handlers/start.py').read_text('utf-8')
    assert "'restart:start'," in main
    handler = start.split("@router.callback_query(F.data == 'restart:start')", 1)[1].split('async def _open_main_menu_from_callback', 1)[0]
    assert 'await state.clear()' in handler
    assert "get_setting_value('rules_enabled', '0')" in handler
    assert 'await check_channel_join(' in handler
    assert '_open_main_menu_from_callback(callback, state, force_new_message=True)' in handler
