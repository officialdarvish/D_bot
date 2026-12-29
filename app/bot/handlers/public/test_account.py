from datetime import datetime, timedelta, timezone
import logging
from zoneinfo import ZoneInfo
import re
from app.services.traffic_units import gb_to_bytes
from aiogram import Router, F
from aiogram.types import Message, CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup
from aiogram.exceptions import TelegramBadRequest
from sqlalchemy import select, update, delete, or_, func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from app.core.config import settings
from app.database.session import SessionLocal
from app.database.models import User, Server, ClientService, TestAccountUsage, TestAccountCounter
from app.database.defaults import get_setting_value
from app.bot.keyboards.common import BTN_TEST_ACCOUNT, CB_TEST_ACCOUNT, back_main_inline, report_home_inline
from app.bot.service_presenter import send_service_info
from app.xui.client import SanaeiNodeApplyUnconfirmed
from app.database.models import MiniAppOperation
from app.services import trial_catalog as catalog
from app.services.trial_provision import create_remote, inspect_remote, rejected, proof, new_marker
from app.bot.utils import ui_page
from app.services.trial_policy import trial_enabled

router = Router()

def _is_duplicate_test_usage_error(exc: Exception) -> bool:
    text = str(exc)
    return 'test_account_usages' in text and ('telegram_id' in text or 'ix_test_account_usages_telegram_id' in text)


_SEQUENTIAL_TEST_NAME_RE = re.compile(r'^test_(\d+)$', re.IGNORECASE)


def _extract_test_number(value: str | None) -> int:
    match = _SEQUENTIAL_TEST_NAME_RE.fullmatch(str(value or '').strip())
    return int(match.group(1)) if match else 0


async def _next_test_client_name() -> str:
    """Allocate a persistent sequential name such as ``test_000001``.

    The counter is updated in its own committed transaction so a number is never
    reused after a remote timeout or a local provisioning rollback. PostgreSQL
    and SQLite use an atomic UPSERT, making allocation safe across concurrent bot
    workers and repeated button clicks.
    """
    async with SessionLocal() as counter_session:
        rows = (
            await counter_session.execute(
                select(ClientService.client_username, ClientService.xui_email).where(
                    or_(
                        ClientService.client_username.ilike('test_%'),
                        ClientService.xui_email.ilike('test_%'),
                    )
                )
            )
        ).all()
        max_existing = max(
            (
                max(_extract_test_number(client_username), _extract_test_number(xui_email))
                for client_username, xui_email in rows
            ),
            default=0,
        )
        first_available = max_existing + 1
        dialect_name = counter_session.get_bind().dialect.name

        if dialect_name == 'postgresql':
            stmt = (
                pg_insert(TestAccountCounter)
                .values(id=1, next_number=first_available + 1)
                .on_conflict_do_update(
                    index_elements=[TestAccountCounter.id],
                    set_={
                        'next_number': func.greatest(
                            TestAccountCounter.next_number,
                            first_available,
                        ) + 1,
                    },
                )
                .returning(TestAccountCounter.next_number - 1)
            )
            allocated = int((await counter_session.execute(stmt)).scalar_one())
        elif dialect_name == 'sqlite':
            stmt = (
                sqlite_insert(TestAccountCounter)
                .values(id=1, next_number=first_available + 1)
                .on_conflict_do_update(
                    index_elements=[TestAccountCounter.id],
                    set_={
                        'next_number': func.max(
                            TestAccountCounter.next_number,
                            first_available,
                        ) + 1,
                    },
                )
                .returning(TestAccountCounter.next_number - 1)
            )
            allocated = int((await counter_session.execute(stmt)).scalar_one())
        else:
            counter = await counter_session.get(TestAccountCounter, 1, with_for_update=True)
            if counter is None:
                allocated = first_available
                counter_session.add(TestAccountCounter(id=1, next_number=allocated + 1))
            else:
                allocated = max(int(counter.next_number or 1), first_available)
                counter.next_number = allocated + 1

        await counter_session.commit()
    return f'test_{allocated:06d}'


async def reserve_test_account_usage(session, user_id: int, telegram_id: int) -> int | None:
    """Atomically reserve the one-time test-account slot for a Telegram user.

    PostgreSQL is the default database for D Bot. Using ON CONFLICT DO NOTHING
    makes this handler safe against double-clicks and concurrent callbacks.
    Other engines fall back to flush+IntegrityError handling.
    """
    dialect_name = session.get_bind().dialect.name
    if dialect_name in ('postgresql','sqlite'):
        insert = pg_insert if dialect_name=='postgresql' else sqlite_insert
        stmt = (
            insert(TestAccountUsage)
            .values(
                user_id=user_id,
                telegram_id=telegram_id,
                service_id=None,
                created_at=datetime.utcnow(),
            )
            .on_conflict_do_nothing(index_elements=[TestAccountUsage.telegram_id])
            .returning(TestAccountUsage.id)
        )
        result = await session.execute(stmt)
        usage_id = result.scalar_one_or_none()
        return int(usage_id) if usage_id is not None else None

    usage = TestAccountUsage(user_id=user_id, telegram_id=telegram_id, service_id=None)
    session.add(usage)
    try:
        await session.flush()
    except IntegrityError as exc:
        await session.rollback()
        if _is_duplicate_test_usage_error(exc):
            return None
        raise
    return int(usage.id)


def _display_username(value: str | None) -> str:
    text = str(value or '').strip()
    if not text:
        return '-'
    return text if text.startswith('@') else f'@{text}'


def _local_now_text() -> str:
    try:
        return datetime.now(ZoneInfo(settings.TZ)).strftime('%Y-%m-%d %H:%M:%S')
    except Exception:
        return datetime.now().strftime('%Y-%m-%d %H:%M:%S')


async def _notify_admins_test_account(
    bot,
    *,
    telegram_id: int,
    username: str | None,
    full_name: str | None,
    client_name: str,
) -> None:
    """Best-effort owner notification for every successfully created test account."""
    try:
        admin_ids = list(dict.fromkeys(settings.owner_ids or settings.admin_ids or []))
    except Exception:
        admin_ids = []
    if not admin_ids:
        return
    text = (
        '🧪 گزارش دریافت اکانت تست\n'
        '━━━━━━━━━━━━━━\n'
        f'👤 کاربر: {full_name or "-"}\n'
        f'🆔 آیدی عددی: {telegram_id}\n'
        f'🔗 یوزرنیم: {_display_username(username)}\n'
        f'🕒 تاریخ و ساعت: {_local_now_text()}\n'
        f'🧪 نام اکانت تست: {client_name}'
    )
    for admin_id in admin_ids:
        try:
            await bot.send_message(admin_id, text, reply_markup=report_home_inline())
        except Exception:
            pass


async def _delete_progress_message(message) -> None:
    if message is None:
        return
    try:
        await message.delete()
    except Exception:
        pass



TYPE_PROMPT = '🧪 لطفاً نوع سرویس موردنظرت رو برای دریافت اکانت تست انتخاب کن.'
CATEGORY_PROMPT = '📂 حالا دسته‌بندی سرویس مدنظرت رو انتخاب کن.'
WAIT_TEXT = '⏳ در حال ساخت اکانت تست شما هستیم، لطفاً چند لحظه صبر کن...'
READY_TEXT = '✅ اکانت تست شما آماده‌ست! از اطلاعات زیر برای اتصال استفاده کن.'
OFF_TEXT = '⛔️ دریافت اکانت تست فعلاً غیرفعال است.'
EMPTY_TEXT = '🧪 فعلاً گزینه‌ای برای دریافت تست موجود نیست.'
STALE_TEXT = '🔄 این گزینه دیگه در دسترس نیست. لطفاً دوباره انتخاب کن.'
USED_TEXT = '🧪 قبلاً اکانت تست گرفتی. اطلاعاتش رو در سرویس‌های من ببین.'
FAILED_TEXT = '⚠️ اکانت ساخته نشد. لطفاً دوباره تلاش کن.'
REVIEW_TEXT = '⏳ نتیجهٔ ساخت هنوز مشخص نیست. وضعیت رو بررسی کن یا به پشتیبانی پیام بده.'
BACK_BUTTON = '🔙 بازگشت'
CHECK_BUTTON = '🔎 بررسی وضعیت'
REDELIVER_BUTTON = '📥 دریافت دوبارهٔ اطلاعات'
log = logging.getLogger(__name__)


async def allowed():
    from app.bot.keyboards.common import get_user_button
    return trial_enabled((await get_user_button('test_account'))[1],
        await get_setting_value('test_account_button_visible','1'),
        await get_setting_value('test_account_enabled','1'))


async def latest(s,uid):
    return await s.scalar(select(MiniAppOperation).where(
        MiniAppOperation.user_id==uid,MiniAppOperation.kind=='trial'
    ).order_by(MiniAppOperation.id.desc()).limit(1))


async def enqueue(s,user,key,kind,cid,generation,*,origin):
    """Both entry points commit the usage and durable request in ONE transaction."""
    locked=await s.get(User,user.id,with_for_update=True,populate_existing=True)
    if not locked or locked.is_blocked:
        raise catalog.TrialUnavailable()
    prior=await s.scalar(select(MiniAppOperation).where(MiniAppOperation.key==key))
    if prior:
        if prior.kind!='trial' or prior.user_id!=user.id:
            raise catalog.TrialUnavailable()
        return prior
    previous=await latest(s,user.id)
    if previous and previous.status in ('queued','processing'):
        return previous
    if generation!=(previous.id if previous else 0) or (previous and previous.payload.get('phase')=='review'):
        raise catalog.TrialUnavailable()
    target,_,_=await catalog.resolve(s,kind,cid)
    usage=await reserve_test_account_usage(s,user.id,user.telegram_id)
    if usage is None:
        # SQLite has no row-level FOR UPDATE. The competing commit may have
        # become visible only while waiting for the unique reservation.
        winner=await latest(s,locked.id)
        if winner and winner.status in ('queued','processing'):
            return winner
        raise catalog.TrialUnavailable(USED_TEXT)
    op=MiniAppOperation(user_id=user.id,key=key,kind='trial',payload={
        'action':'trial','origin':origin,'type':kind,'category_id':cid,'target':target,
        'usage':usage,'phase':'reserved','telegram_id':user.telegram_id,
    })
    s.add(op)
    await s.commit()
    return op


async def incident(bot,exc,oid,attempt,step):
    try:
        from app.bot.error_reporting import report_bot_error
        sid=(attempt.get('target') or {}).get('server_id')
        await report_bot_error(bot,exc,context=(
            f'Test account {step} operation={oid} category_id={attempt.get("category_id")} server_id={sid}'))
    except Exception:
        log.exception('Could not report trial incident operation=%s',oid)


async def finish_failure(oid,claim,*,review=False,message=FAILED_TEXT):
    async with SessionLocal() as s:
        op=await s.get(MiniAppOperation,oid,with_for_update=True)
        if not op or op.status!='processing' or op.updated_at!=claim:
            return
        a=op.payload
        if not review and a.get('usage'):
            await s.execute(delete(TestAccountUsage).where(TestAccountUsage.id==a['usage'],
                TestAccountUsage.user_id==op.user_id,TestAccountUsage.service_id.is_(None)))
        op.status='failed'
        op.result=dict(message=REVIEW_TEXT if review else message,retryable=not review,review=review)
        op.payload={**a,'phase':'review' if review else 'failed'}
        op.updated_at=datetime.utcnow()
        await s.commit()


async def queue_check(s,user,oid):
    op=await s.get(MiniAppOperation,oid,with_for_update=True)
    if not op or op.kind!='trial' or op.user_id!=user.id or op.payload.get('phase')!='review':
        raise catalog.TrialUnavailable()
    if op.status=='failed':
        op.status='queued'
        op.updated_at=datetime.utcnow()
        await s.commit()
    return op


async def record_success(oid,claim,a,created):
    async with SessionLocal() as s:
        op=await s.get(MiniAppOperation,oid,with_for_update=True)
        if not op or op.status!='processing' or op.updated_at!=claim or op.payload.get('proof')!=a['proof']:
            return False
        usage=await s.get(TestAccountUsage,a['usage'],with_for_update=True)
        if not usage or usage.user_id!=op.user_id or usage.telegram_id!=a['telegram_id'] or usage.service_id is not None:
            raise RuntimeError('Trial reservation no longer belongs to this user')
        service=ClientService(user_id=op.user_id,server_id=a['target']['server_id'],plan_id=None,
            client_username=created['username'],xui_email=created['username'],xui_uuid=str(created.get('uuid') or ''),
            inbound_ids=a['target']['inbound_ids'],total_bytes=gb_to_bytes(a['volume']),
            expires_at=datetime.utcfromtimestamp(a['expiry']),is_active=True,sub_link=created.get('sub_link'))
        s.add(service)
        await s.flush()
        if usage.telegram_id in settings.admin_ids:
            # Existing admin repeat privilege applies only after completion.
            await s.delete(usage)
        else:
            usage.service_id=service.id
        op.status='done'
        op.payload={**a,'phase':'done'}
        op.result={'service_ids':[service.id],'message':READY_TEXT,'failed_count':0}
        op.updated_at=datetime.utcnow()
        await s.commit()
        return True


async def deliver(bot,oid,telegram_id,*,notify=False):
    """A retry of delivery never passes through the provisioning path."""
    from app.services.service_grace import visible_in_my_services
    async with SessionLocal() as s:
        op=await s.get(MiniAppOperation,oid)
        if not op or op.kind!='trial' or op.status!='done':
            return False
        user=await s.get(User,op.user_id)
        ids=op.result.get('service_ids') or []
        if not user or user.is_blocked or user.telegram_id!=telegram_id or len(ids)!=1:
            return False
        svc=await s.get(ClientService,ids[0])
        if (not svc or svc.user_id!=user.id or svc.reseller_id or svc.plan_id or not visible_in_my_services(svc)
                or svc.id not in op.result['service_ids']):
            return False
        server=await s.get(Server,svc.server_id)
        if not server or not op.payload.get('target') or server.id!=op.payload['target']['server_id']:
            return False
        a=op.payload
    if notify:
        await _notify_admins_test_account(bot,telegram_id=telegram_id,username=user.username,
            full_name=user.full_name,client_name=f'{svc.client_username} | {server.name}')
    try:
        await bot.send_message(telegram_id,READY_TEXT)
        await send_service_info(bot,telegram_id,svc.client_username,'اکانت تست',a['volume'],a['days'],
            svc.sub_link,is_test=True,reply_markup=keyboard([],back='restart:start'),service_id=svc.id,
            server_type=server.server_type,password=svc.xui_uuid if server.server_type=='mikrotik' else None,
            l2tp_server=(server.meta or {}).get('l2tp_server'),l2tp_ipsec_secret=(server.meta or {}).get('l2tp_ipsec_secret'))
        return True
    except Exception as exc:
        await incident(bot,exc,oid,a,'delivery')
        return False


async def process_trial(bot,oid):
    """CAS claim, durable write intent, one provider call, then atomic completion."""
    # The timestamp also fences a worker that wakes up after queue recovery.
    claim=datetime.utcnow()
    async with SessionLocal() as s:
        claimed=await s.execute(update(MiniAppOperation).where(
            MiniAppOperation.id==oid,MiniAppOperation.kind=='trial',MiniAppOperation.status=='queued'
        ).values(status='processing',updated_at=claim))
        if not claimed.rowcount:
            return
        await s.commit()
    a={}
    writing=False
    try:
        async with SessionLocal() as s:
            op=await s.get(MiniAppOperation,oid)
            if not op or op.status!='processing' or op.updated_at!=claim:
                return
            a=dict(op.payload)
            checking=a.get('phase') in ('writing','review')
            writing=checking
            if 'usage' not in a:
                # A queued server-only request from an older build cannot create.
                raise catalog.TrialUnavailable()
            if not checking and not await allowed():
                raise catalog.TrialUnavailable()
            if not checking:
                name=await _next_test_client_name()
        async with SessionLocal() as s:
            op=await s.get(MiniAppOperation,oid,with_for_update=True)
            if not op or op.status!='processing' or op.updated_at!=claim:
                return
            user=await s.get(User,op.user_id)
            usage=await s.get(TestAccountUsage,a['usage'])
            if (not user or user.is_blocked or user.telegram_id!=a['telegram_id'] or
                    not usage or usage.user_id!=user.id or usage.telegram_id!=user.telegram_id or usage.service_id):
                raise catalog.TrialUnavailable()
            if not checking:
                if a.get('origin')=='miniapp' and not await catalog.miniapp_visible(s):
                    raise catalog.TrialUnavailable()
                target,volume,days=await catalog.resolve(s,a['type'],a['category_id'])
                if target!=a['target']:
                    raise catalog.TrialUnavailable()
            server=await s.get(Server,a['target']['server_id'])
            if (not server or server.server_type!=a['target']['provider'] or
                    catalog.server_reference(server)!=a['target']['reference']):
                raise catalog.TrialUnavailable()
            if not checking:
                marker=new_marker(server.server_type)
                expires=datetime.now(timezone.utc)+timedelta(days=days)
                a.update(name=name,volume=volume,days=days,expiry=int(expires.timestamp()),proof=proof(marker),phase='writing')
                # Check the claim again in the UPDATE itself (also safe on SQLite,
                # where SELECT FOR UPDATE is ignored). Only its winner may write.
                started=datetime.utcnow()
                intent=await s.execute(update(MiniAppOperation).where(
                    MiniAppOperation.id==oid,MiniAppOperation.status=='processing',
                    MiniAppOperation.updated_at==claim
                ).values(payload=dict(a),updated_at=started))
                if not intent.rowcount:
                    return
                await s.commit()
                claim=started
        if checking:
            created=await inspect_remote(server,a)
        else:
            writing=True
            try:
                created=await create_remote(server,a,marker)
            except Exception as exc:
                await incident(bot,exc,oid,a,'provisioning')
                if rejected(exc):
                    await finish_failure(oid,claim)
                    return
                # A missing readback immediately after a timeout is not proof of failure.
                if isinstance(exc,SanaeiNodeApplyUnconfirmed):
                    a['node_review']=True
                    async with SessionLocal() as s:
                        await s.execute(update(MiniAppOperation).where(
                            MiniAppOperation.id==oid,MiniAppOperation.status=='processing',
                            MiniAppOperation.updated_at==claim
                        ).values(payload=dict(a)))
                        await s.commit()
                created=await inspect_remote(server,a)
        if not created or a.get('node_review'):
            await finish_failure(oid,claim,review=True)
            return
        if await record_success(oid,claim,a,created):
            await deliver(bot,oid,a['telegram_id'],notify=True)
    except catalog.TrialUnavailable:
        await finish_failure(oid,claim,review=writing,message=STALE_TEXT)
    except Exception as exc:
        await incident(bot,exc,oid,a,'reconciliation' if writing else 'preparation')
        await finish_failure(oid,claim,review=writing)


def keyboard(rows,back='back:main'):
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=label,callback_data=callback)] for label,callback in [*rows,(BACK_BUTTON,back)]
    ])


async def show_menu(message,tg,kind=None):
    if message.chat.id!=tg:
        return
    if not await allowed():
        return await ui_page(message,OFF_TEXT,reply_markup=back_main_inline())
    async with SessionLocal() as s:
        user=await s.scalar(select(User).where(User.telegram_id==tg))
        if not user or user.is_blocked:
            return
        op=await latest(s,user.id)
        usage=await s.scalar(select(TestAccountUsage).where(TestAccountUsage.telegram_id==tg))
        values=await catalog.snapshot(s)
        try:
            catalog.parameters(values)
        except catalog.TrialUnavailable:
            return await ui_page(message,OFF_TEXT,reply_markup=back_main_inline())
        items=await catalog.catalogue(s,values=values)
    if op and op.status in ('queued','processing'):
        return await ui_page(message,WAIT_TEXT,reply_markup=keyboard([]))
    if usage:
        if op and op.payload.get('phase')=='review':
            return await ui_page(message,REVIEW_TEXT,reply_markup=keyboard([(CHECK_BUTTON,f'trial:check:{op.id}')]))
        actions=[(REDELIVER_BUTTON,f'trial:send:{op.id}')] if op and op.status=='done' else []
        return await ui_page(message,USED_TEXT,reply_markup=keyboard(actions))
    if not items:
        return await ui_page(message,EMPTY_TEXT,reply_markup=keyboard([]))
    if kind:
        entry=next((x for x in items if x['id']==kind),None)
        if not entry:
            return await ui_page(message,STALE_TEXT,reply_markup=keyboard([],CB_TEST_ACCOUNT))
        rows=[(c['name'],f"trial:c:{kind}:{c['id']}:{op.id if op else 0}") for c in entry['categories']]
        return await ui_page(message,CATEGORY_PROMPT,reply_markup=keyboard(rows,CB_TEST_ACCOUNT))
    rows=[(t['name'],f"trial:t:{t['id']}") for t in items]
    await ui_page(message,TYPE_PROMPT,reply_markup=keyboard(rows))


@router.message(F.text==BTN_TEST_ACCOUNT)
async def test_account_text(message: Message):
    await show_menu(message,message.from_user.id)


async def safe_callback_answer(callback: CallbackQuery):
    try:
        await callback.answer()
    except TelegramBadRequest as exc:
        if 'query is too old' not in str(exc) and 'query ID is invalid' not in str(exc):
            raise


@router.callback_query((F.data==CB_TEST_ACCOUNT) | F.data.startswith('trial:'))
async def test_account_cb(callback: CallbackQuery):
    await safe_callback_answer(callback)
    message=callback.message
    tg=callback.from_user.id
    if not message or message.chat.id!=tg:
        return
    data=callback.data
    if data==CB_TEST_ACCOUNT or data.startswith('trial:server:'):
        return await show_menu(message,tg)
    if re.fullmatch(r'trial:t:[0-9a-f]{16}',data):
        return await show_menu(message,tg,data.split(':')[2])
    if not await allowed():
        return await ui_page(message,OFF_TEXT,reply_markup=back_main_inline())
    try:
        if re.fullmatch(r'trial:send:\d{1,18}',data):
            if not await deliver(callback.bot,int(data.split(':')[-1]),tg):
                await ui_page(message,STALE_TEXT,reply_markup=keyboard([],CB_TEST_ACCOUNT))
            return
        async with SessionLocal() as s:
            user=await s.scalar(select(User).where(User.telegram_id==tg))
            if not user or user.is_blocked:
                return
            if re.fullmatch(r'trial:check:\d{1,18}',data):
                op=await queue_check(s,user,int(data.split(':')[-1]))
            elif re.fullmatch(r'trial:c:[0-9a-f]{16}:\d{1,10}:\d{1,18}',data):
                _,_,kind,cid,generation=data.split(':')
                key=f'tg:trial:{tg}:{message.message_id}:{generation}'
                op=await enqueue(s,user,key,kind,int(cid),int(generation),origin='bot')
            else:
                raise catalog.TrialUnavailable()
            oid=op.id
    except (catalog.TrialUnavailable,IntegrityError):
        return await show_menu(message,tg)
    progress=None
    try:
        if op.status=='queued':
            try:
                progress=await callback.bot.send_message(tg,WAIT_TEXT,reply_markup=keyboard([],back='restart:start'))
            except Exception:
                pass
            await process_trial(callback.bot,oid)
    finally:
        await _delete_progress_message(progress)
    async with SessionLocal() as s:
        op=await s.get(MiniAppOperation,oid)
        if op and op.status=='failed' and op.result.get('retryable'):
            return await ui_page(message,op.result['message'],reply_markup=keyboard([],CB_TEST_ACCOUNT))
        if not op or op.status=='done':
            return
    await show_menu(message,tg)
