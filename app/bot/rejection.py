"""A rejection is a draft until the reviewer sends a reason or confirms."""
from secrets import token_hex

from aiogram.fsm.state import State, StatesGroup
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup


class PanelReceiptReject(StatesGroup):
    confirm = State()


async def prompt(callback, state, step, kind, oid, text, approve, **data):
    nonce = token_hex(8)
    rows = [[InlineKeyboardButton(text='↩️ بازگشت به رسید', callback_data=f'receipt_exit:back:{nonce}'),
             InlineKeyboardButton(text='لغو رد رسید', callback_data=f'receipt_exit:cancel:{nonce}')]]
    if kind == 'panel':
        rows.insert(0, [InlineKeyboardButton(text='❌ تأیید نهایی رد', callback_data=f'pgadmin:confirm_reject:{nonce}')])
    # Keep the original receipt intact, including any custom or retry buttons.
    await state.clear()
    await callback.message.answer(text, reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))
    await state.update_data(**data, rejection_nonce=nonce, rejection_step=step.state,
                            rejection_kind=kind, rejection_id=oid, rejection_approve=approve)
    await state.set_state(step)


async def active_draft(callback, state):
    data = await state.get_data()
    if (not data.get('rejection_nonce') or data['rejection_nonce'] != callback.data.split(':')[-1]
            or await state.get_state() != data.get('rejection_step')):
        await callback.answer('این درخواست دیگر فعال نیست.', show_alert=True)
        return None
    return data


async def dismiss(callback):
    try:
        await callback.message.edit_reply_markup(reply_markup=None)
    except Exception:
        pass  # An expired Telegram message cannot reactivate a cleared draft.
