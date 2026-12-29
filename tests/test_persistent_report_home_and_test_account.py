from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


async def test_persistent_reports_have_home_button_and_stale_guard_exception(monkeypatch):
    from app.bot.keyboards.common import report_home_inline
    from app import main
    from types import SimpleNamespace
    from unittest.mock import AsyncMock

    keyboard = report_home_inline()
    assert [[b.callback_data for b in row] for row in keyboard.inline_keyboard] == [['restart:start']]
    assert keyboard.inline_keyboard[0][0].text == '🔄 شروع مجدد ربات'
    monkeypatch.setattr(main, 'get_ui_message_id', lambda chat_id: 99)
    handled = AsyncMock(return_value='handled')
    middleware = main.FreshCallbackOnlyMiddleware()
    # Both the new restart action and messages sent with the legacy callback
    # must work even when their message is no longer the active UI page.
    for route in ('restart:start', 'report:home'):
        message = SimpleNamespace(chat=SimpleNamespace(id=11), message_id=1,
                                  edit_reply_markup=AsyncMock())
        cb = SimpleNamespace(data=route, message=message, answer=AsyncMock())
        assert await middleware(handled, cb, {}) == 'handled'
        message.edit_reply_markup.assert_not_awaited()
    message = SimpleNamespace(chat=SimpleNamespace(id=11), message_id=1,
                              edit_reply_markup=AsyncMock())
    stale = SimpleNamespace(data='tutorial:app:old', message=message, answer=AsyncMock())
    assert await middleware(handled, stale, {}) is None
    stale.answer.assert_awaited_once()
    message.edit_reply_markup.assert_awaited_once_with(reply_markup=None)
    assert handled.await_count == 2

def test_new_user_join_report_has_persistent_home_button():
    start = (ROOT / 'app/bot/handlers/start.py').read_text()
    assert 'await bot.send_message(admin_id, text_msg, reply_markup=report_home_inline())' in start


def test_test_account_shows_progress_and_notifies_admin_with_identity_and_name():
    text = (ROOT / 'app/bot/handlers/public/test_account.py').read_text()
    assert '⏳ در حال ساخت اکانت تست شما هستیم، لطفاً چند لحظه صبر کن...' in text
    assert '🧪 گزارش دریافت اکانت تست' in text
    assert '🆔 آیدی عددی:' in text
    assert '🔗 یوزرنیم:' in text
    assert '🕒 تاریخ و ساعت:' in text
    assert '🧪 نام اکانت تست:' in text
    assert 'reply_markup=report_home_inline()' in text


def test_deletion_notification_has_persistent_home_button():
    text = (ROOT / 'app/services/service_deletion_audit.py').read_text()
    assert 'reply_markup=report_home_inline()' in text
