from aiogram import Router, F
from aiogram.types import Message, CallbackQuery, InlineKeyboardMarkup, InlineKeyboardButton
from aiogram.fsm.context import FSMContext
from sqlalchemy import select, update, delete
from app.core.roles import is_owner
from app.core.security import encrypt_text, decrypt_text
from app.database.session import SessionLocal
from app.database.models import Server, Plan, ServerCategory, ClientService, PaymentCard, Order, TestAccountUsage, Setting
from app.bot.states.admin_states import AddServer
from app.services.xui_service import XuiService
from app.services.pasarguard_service import PasarGuardService
from app.jobs.server_sync import refresh_server_inbounds, refresh_mikrotik_server
from app.bot.keyboards.common import CB_SERVERS, back_button, main_menu_inline
from app.bot.utils import edit_or_answer, ui_message, ui_callback_message
from app.bot.error_reporting import handle_user_facing_error

router = Router()
def admin(uid): return is_owner(uid)

def status_text(s): return '🟢 فعال' if s.is_active else '🔴 غیر فعال'

def router_connection_text(server: Server | None) -> str:
    if not server or server.server_type != 'mikrotik':
        return '-'
    meta = server.meta or {}
    if 'router_online' not in meta:
        return '🟡 نامشخص'
    return '🟢 آنلاین' if bool(meta.get('router_online')) else '🔴 آفلاین موقت'
def type_text(t):
    if t == 'xui': return 'Sanaei / 3x-ui'
    if t == 'pasarguard': return 'PasarGuard'
    if t == 'nx':return 'NX Panel'
    if t == 'rebecca':return 'Rebecca'
    if t == 'mikrotik': return 'MikroTik'
    return 'OpenVPN'
def is_public_server(s: Server | None) -> bool:
    return bool(s) and not (s.meta or {}).get('connection_alias_of') and not (s.meta or {}).get('deleted_from_panel') and (s.meta or {}).get('scope') != 'reseller'

def _clean_inbound_ids(value) -> list[int]:
    ids: list[int] = []
    if isinstance(value, str):
        items = re.split(r'[,;\s]+', value.strip())
    else:
        items = list(value) if isinstance(value, (list, tuple, set)) else ([] if value is None else [value])
    for item in items:
        if isinstance(item, dict):
            item = item.get('id') or item.get('inbound_id') or item.get('inboundId')
        try:
            iid = int(item)
        except Exception:
            continue
        if iid > 0 and iid not in ids:
            ids.append(iid)
    return ids

def server_inbounds(server: Server | None) -> list[int]:
    return _clean_inbound_ids((server.meta or {}).get('inbound_ids') if server else [])

def _chunked_ids_text(ids: list[int], per_line: int = 4) -> str:
    ids = _clean_inbound_ids(ids or [])
    if not ids:
        return '└ -'
    return '\n'.join('└ ' + ' • '.join(map(str, ids[i:i + per_line])) for i in range(0, len(ids), per_line))

def _keep_or_new(value: str, old: str | None) -> str:
    value = (value or '').strip()
    return old if value == '-' and old is not None else value

def _split_panel_url(server: Server | None) -> tuple[str, str]:
    if not server:
        return '', '/'
    meta = server.meta or {}
    base = (meta.get('panel_base_url') or '').strip()
    path = (meta.get('panel_path') or '').strip()
    if base:
        return base.rstrip('/'), path or '/'
    url = (server.panel_url or '').strip().rstrip('/')
    if not url:
        return '', '/'
    try:
        from urllib.parse import urlsplit
        parsed = urlsplit(url)
        base = f'{parsed.scheme}://{parsed.netloc}' if parsed.scheme and parsed.netloc else url
        return base.rstrip('/'), parsed.path or '/'
    except Exception:
        return url, '/'

def _compose_panel_url(base_url: str, panel_path: str) -> str:
    base = (base_url or '').strip().rstrip('/')
    path = (panel_path or '').strip() or '/'
    if path == '-': path = '/'
    if not path.startswith('/'): path = '/' + path
    if path != '/' and not path.endswith('/'): path += '/'
    return f'{base}{path}'

def _server_summary(data: dict, action_text: str = 'اضافه کردن') -> str:
    inbound_ids = _clean_inbound_ids(data.get('inbound_ids') or [])
    panel_url = _compose_panel_url(data.get('panel_url', ''), data.get('panel_path', '/'))
    password_preview = '••••••••' if data.get('password') else '-'
    if data.get('server_type') == 'pasarguard':
        role = str(data.get('pasarguard_role_name') or 'Restricted Admin')
        scope = str(data.get('pasarguard_user_scope') or 'OWN').upper()
        group_text = _chunked_ids_text(inbound_ids) if inbound_ids else 'Auto-detected template mode'
        return (
            '🛡 پیش‌نمایش سرور PasarGuard\n\n'
            f'🏷 نام سرور\n└ {data.get("name") or "-"}\n\n'
            f'🌐 آدرس پنل\n└ {data.get("panel_url") or "-"}\n\n'
            f'👤 ادمین PasarGuard\n└ {data.get("username") or "-"}\n\n'
            f'🔐 رمز عبور\n└ {password_preview}\n\n'
            f'🧩 Role\n└ {role} · {scope}\n\n'
            f'👥 Group / Template\n└ {group_text}\n\n'
            '━━━━━━━━━━━━━━━\n\n'
            'D Bot فقط یوزرهایی را مدیریت می‌کند که همین Admin مجاز به مدیریت آن‌هاست.\n'
            f'اگر اطلاعات درست است روی «✅ {action_text}» بزنید.'
        )
    return (
        '🖥 پیش‌نمایش سرور فروش\n\n'
        f'🏷 نام سرور\n└ {data.get("name") or "-"}\n\n'
        f'🌐 آدرس پنل\n└ {data.get("panel_url") or "-"}\n\n'
        f'📂 Path پنل\n└ {data.get("panel_path") or "/"}\n\n'
        f'🔗 آدرس نهایی\n└ {panel_url or "-"}\n\n'
        f'👤 نام کاربری\n└ {data.get("username") or "-"}\n\n'
        f'🔐 رمز عبور\n└ {password_preview}\n\n'
        f'📡 لینک ساب\n└ {data.get("subscription_url") or "-"}\n\n'
        f'📥 Inbounds\n{_chunked_ids_text(inbound_ids)}\n\n'
        '━━━━━━━━━━━━━━━\n\n'
        'لطفاً اطلاعات را بررسی کنید.\n'
        f'اگر درست است روی «✅ {action_text}» بزنید.\n'
        'اگر نیاز به اصلاح دارد روی «❌ اصلاح اطلاعات» بزنید.'
    )

def _server_confirm_kb(mode: str) -> InlineKeyboardMarkup:
    label = 'تغییر' if mode == 'edit' else 'اضافه کردن'
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text='✅ تایید و ثبت', callback_data='server:confirm')],
        [InlineKeyboardButton(text='❌ عدم تایید و اصلاح', callback_data='server:restart')],
        [back_button('admin:servers')],
    ])

async def _fetch_panel_inbounds(data: dict) -> tuple[bool, list[int], str]:
    if data.get('server_type') == 'pasarguard':
        server = Server(
            name=data.get('name') or 'preview', server_type='pasarguard',
            panel_url=_compose_panel_url(data.get('panel_url', ''), data.get('panel_path', '/')),
            subscription_url=None, username=data.get('username') or '',
            password_encrypted=encrypt_text(data.get('password') or ''), is_active=True,
            meta={
                'scope': 'public',
                'panel_base_url': data.get('panel_url'),
                'panel_path': data.get('panel_path'),
            },
        )
        try:
            probe = await PasarGuardService().probe_server(server)
        except Exception as exc:
            return False, [], str(exc)
        if not probe.get('ok'):
            missing = ', '.join(str(x) for x in (probe.get('missing') or []))
            return False, [], missing or 'PasarGuard reseller permissions/group access are insufficient'
        rows = list(probe.get('groups') or [])
        ids = _clean_inbound_ids([r.get('id') for r in rows if isinstance(r, dict)])
        return True, ids, ''
    if data.get('server_type') != 'xui':
        return True, [], ''
    server = Server(
        name=data.get('name') or 'preview', server_type='xui',
        panel_url=_compose_panel_url(data.get('panel_url', ''), data.get('panel_path', '/')),
        subscription_url=data.get('subscription_url'), username=data.get('username') or '',
        password_encrypted=encrypt_text(data.get('password') or ''), is_active=True,
        meta={'scope': 'public', 'panel_base_url': data.get('panel_url'), 'panel_path': data.get('panel_path')},
    )
    try:
        ok, rows = await XuiService().test_server(server)
    except Exception as exc:
        return False, [], str(exc)
    if not ok:
        return False, [], 'Login/List inbounds failed'
    ids = _clean_inbound_ids([r.get('id') for r in (rows or []) if isinstance(r, dict)])
    if not ids:
        return False, [], 'هیچ Inbound فعالی از پنل دریافت نشد.'
    return True, ids, ''

async def servers_keyboard():
    async with SessionLocal() as session:
        all_servers = (await session.execute(select(Server).order_by(Server.id.desc()))).scalars().all()
    servers = [srv for srv in all_servers if is_public_server(srv)]
    rows = [[InlineKeyboardButton(text='سرور', callback_data='noop'), InlineKeyboardButton(text='نوعیت', callback_data='noop'), InlineKeyboardButton(text='تنظیمات', callback_data='noop'), InlineKeyboardButton(text='وضعیت', callback_data='noop')]]
    for s in servers:
        rows.append([
            InlineKeyboardButton(text=s.name[:18], callback_data=f'server:detail:{s.id}'),
            InlineKeyboardButton(text=type_text(s.server_type), callback_data='noop'),
            InlineKeyboardButton(text='⚙️', callback_data=f'server:detail:{s.id}'),
            InlineKeyboardButton(text=status_text(s), callback_data=f'server:toggle:{s.id}'),
        ])
    rows.append([
        InlineKeyboardButton(text='➕ Sanaei / 3x-ui', callback_data='server:add:xui'),
        InlineKeyboardButton(text='➕ PasarGuard', callback_data='server:add:pasarguard'),
    ])
    rows.append([InlineKeyboardButton(text='➕ NX Panel',callback_data='server:add:nx'),
                 InlineKeyboardButton(text='➕ Rebecca',callback_data='server:add:rebecca')])
    rows.append([back_button('admin:sales_section')])
    return InlineKeyboardMarkup(inline_keyboard=rows)

@router.callback_query(F.data == 'noop')
async def noop(callback: CallbackQuery): await callback.answer()

@router.callback_query(F.data == CB_SERVERS)
async def servers_menu(callback: CallbackQuery, state: FSMContext):
    if not admin(callback.from_user.id): return
    await state.clear()
    await edit_or_answer(callback, '🛒 بخش فروش > مدیریت سرور', reply_markup=await servers_keyboard()); await callback.answer()

async def _start_server_questions(callback: CallbackQuery, state: FSMContext, mode: str = 'add', server: Server | None = None, server_type: str = 'xui'):
    base, path = _split_panel_url(server)
    if server and server.server_type in {'nx', 'rebecca'}:base,path=server.panel_url.rstrip('/'),'/'
    old_password = None
    if server:
        try: old_password = decrypt_text(server.password_encrypted)
        except Exception: old_password = None
    await state.clear()
    await state.update_data(
        mode=mode, server_type=server.server_type if server else server_type,
        edit_server_id=server.id if server else None,
        old_name=server.name if server else None,
        old_panel_url=base or None,
        old_panel_path=path or '/',
        old_subscription_url=server.subscription_url if server else None,
        old_username=server.username if server else None,
        old_password=old_password,
        old_inbound_ids=server_inbounds(server) if server else [],
    )
    await state.set_state(AddServer.name)
    await edit_or_answer(callback, 'نام سرور فروش را وارد کنید:', reply_markup=InlineKeyboardMarkup(inline_keyboard=[[back_button('admin:servers')]]))
    await callback.answer()

@router.callback_query(F.data.startswith('server:add:'))
async def add_server_type(callback: CallbackQuery, state: FSMContext):
    if not admin(callback.from_user.id): return
    await _start_server_questions(callback, state, 'add', None, callback.data.split(':')[-1])

@router.message(AddServer.name)
async def server_name(message: Message, state: FSMContext):
    if not admin(message.from_user.id): return
    data = await state.get_data()
    name = _keep_or_new(message.text or '', data.get('old_name'))
    if not name:
        await ui_message(message, 'نام سرور نمی‌تواند خالی باشد.'); return
    await state.update_data(name=name); await state.set_state(AddServer.panel_url)
    await ui_message(message, 'آدرس اصلی پنل را بدون path وارد کنید:\nمثال: https://domain.com یا https://domain.com:2053', reply_markup=InlineKeyboardMarkup(inline_keyboard=[[back_button('admin:servers')]]))

@router.message(AddServer.panel_url)
async def server_url(message: Message, state: FSMContext):
    if not admin(message.from_user.id): return
    data = await state.get_data()
    panel_url = _keep_or_new(message.text or '', data.get('old_panel_url'))
    if not panel_url.startswith(('http://', 'https://')):
        await ui_message(message, '❌ آدرس پنل باید با http:// یا https:// شروع شود. دوباره وارد کنید:'); return
    await state.update_data(panel_url=panel_url.rstrip('/'))
    if data.get('server_type') in {'nx', 'rebecca'}:
        await state.update_data(panel_path='/',username='api-token',subscription_url=data.get('old_subscription_url'))
        await state.set_state(AddServer.password)
        await ui_message(message, 'کلید شخصی Rebecca با پیشوند rk_ را از My Account → API Keys وارد کنید.' if data['server_type']=='rebecca' else 'توکن API پنل NX را وارد کنید؛ آدرس واردشده باید مسیر خصوصی پنل را نیز داشته باشد.',reply_markup=InlineKeyboardMarkup(inline_keyboard=[[back_button('admin:servers')]]))
        return
    if data.get('server_type') == 'pasarguard':
        await state.update_data(panel_path='/')
        await state.set_state(AddServer.subscription_url)
        await ui_message(message, 'آدرس پایه ساب‌اسکریپشن PasarGuard را وارد کنید؛ آدرس عمومی ساب پنل، نه لینک یک کاربر.\nمثال: https://sub.domain.com/sub/\nلینک کامل کاربران از خود پنل دریافت می‌شود.', reply_markup=InlineKeyboardMarkup(inline_keyboard=[[back_button('admin:servers')]]))
        return
    await state.set_state(AddServer.panel_path)
    await ui_message(message, 'Path پنل را وارد کنید:\nمثال: /secretpath/ یا /\n\nاگر پنل path ندارد / بفرستید.', reply_markup=InlineKeyboardMarkup(inline_keyboard=[[back_button('admin:servers')]]))

@router.message(AddServer.panel_path)
async def server_path(message: Message, state: FSMContext):
    if not admin(message.from_user.id): return
    data = await state.get_data()
    panel_path = _keep_or_new(message.text or '', data.get('old_panel_path') or '/') or '/'
    if not panel_path.startswith('/'):
        panel_path = '/' + panel_path
    if panel_path != '/' and not panel_path.endswith('/'):
        panel_path += '/'
    await state.update_data(panel_path=panel_path); await state.set_state(AddServer.subscription_url)
    await ui_message(message, 'لینک ساب‌اسکریپشن را وارد کنید. مثال:\nhttps://sub.domain.com/subb/', reply_markup=InlineKeyboardMarkup(inline_keyboard=[[back_button('admin:servers')]]))

@router.message(AddServer.subscription_url)
async def server_subscription_url(message: Message, state: FSMContext):
    if not admin(message.from_user.id): return
    data = await state.get_data()
    sub = _keep_or_new(message.text or '', data.get('old_subscription_url'))
    if data.get('server_type') == 'pasarguard':
        from app.services.pasarguard_service import validate_subscription_base
        try:sub = validate_subscription_base(sub)
        except ValueError as exc:
            await ui_message(message, f'❌ {exc}'); return
    await state.update_data(subscription_url=sub)
    await state.set_state(AddServer.username)
    await ui_message(message, 'نام کاربری پنل را وارد کنید:', reply_markup=InlineKeyboardMarkup(inline_keyboard=[[back_button('admin:servers')]]))

@router.message(AddServer.username)
async def server_username(message: Message, state: FSMContext):
    if not admin(message.from_user.id): return
    data = await state.get_data()
    username = _keep_or_new(message.text or '', data.get('old_username'))
    if not username:
        await ui_message(message, 'نام کاربری نمی‌تواند خالی باشد. دوباره وارد کنید:'); return
    await state.update_data(username=username); await state.set_state(AddServer.password)
    await ui_message(message, 'رمز عبور پنل را وارد کنید:', reply_markup=InlineKeyboardMarkup(inline_keyboard=[[back_button('admin:servers')]]))

async def _pasarguard_finish_or_request_scope(message: Message, state: FSMContext) -> bool:
    data = await state.get_data()
    ok, inbound_ids, err = await _fetch_panel_inbounds(data)
    if ok:
        server = Server(
            name=data.get('name') or 'preview', server_type='pasarguard',
            panel_url=_compose_panel_url(data.get('panel_url', ''), '/'), username=data.get('username') or '',
            password_encrypted=encrypt_text(data.get('password') or ''), is_active=True,
            meta={'scope': 'public'},
        )
        probe = await PasarGuardService().probe_server(server)
        access = probe.get('access') or {}
        caps = access.get('capabilities') or {}
        await state.update_data(
            inbound_ids=inbound_ids,
            pasarguard_role_name=access.get('role_name') or 'custom',
            pasarguard_user_scope=caps.get('users_read_scope') or 'own',
        )
        final = await state.get_data()
        await state.set_state(AddServer.confirm)
        action_text = 'تغییر' if final.get('mode') == 'edit' else 'اضافه کردن'
        await ui_message(message, _server_summary(final, action_text), reply_markup=_server_confirm_kb(final.get('mode') or 'add'))
        return True

    low = (err or '').lower()
    if 'group' in low:
        friendly = (
            'اتصال PasarGuard برقرار شد اما D Bot نتوانست Group مجاز را به‌صورت خودکار تشخیص دهد.\n\n'
            'از صاحب پنل بخواهید برای Role شما groups.read_simple را فعال کند یا allowed_group_ids را تنظیم کند.'
        )
    elif 'template' in low:
        friendly = (
            'اتصال PasarGuard برقرار شد اما این Role ساخت سرویس را از طریق Template اجباری کرده و Template مجاز قابل تشخیص نیست.\n\n'
            'از صاحب پنل بخواهید Template مجاز را برای این Admin قابل مشاهده کند.'
        )
    else:
        friendly = err or 'PasarGuard permission check failed'
    await handle_user_facing_error(
        message, Exception(friendly),
        context='Admin PasarGuard automatic scope discovery failed',
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[[back_button('admin:servers')]]),
    )
    await state.clear()
    return False


@router.message(AddServer.password)
async def server_password(message: Message, state: FSMContext):
    if not admin(message.from_user.id): return
    data = await state.get_data()
    password = _keep_or_new(message.text or '', data.get('old_password'))
    if not password:
        await ui_message(message, 'رمز عبور نمی‌تواند خالی باشد. دوباره وارد کنید:'); return
    await state.update_data(password=password)
    data = await state.get_data()
    if data.get('server_type') == 'rebecca':
        from app.services.rebecca_service import RebeccaService, api_key, panel_parts
        try:
            _, _, url = panel_parts(data['panel_url'])
            candidate = Server(server_type='rebecca', panel_url=url, username='api-token',
                               password_encrypted=encrypt_text(api_key(password)), meta={})
            probe = await RebeccaService().probe_server(candidate)
            if not probe['ok']:
                raise ValueError('Rebecca Service with a working Host is required.')
        except Exception as exc:
            await ui_message(message, f'اتصال Rebecca تأیید نشد. {str(exc)}')
            return
        await state.update_data(panel_url=url, password=api_key(password),
                                inbound_ids=[int(row['id']) for row in probe['groups']])
        await state.set_state(AddServer.confirm)
        await ui_message(message, _server_summary(await state.get_data()),
                         reply_markup=_server_confirm_kb(data.get('mode') or 'add'))
        return
    if data.get('server_type')=='nx':
        from app.services.nx_service import NxService
        candidate=Server(server_type='nx',panel_url=data['panel_url'],username='api-token',password_encrypted=encrypt_text(password),meta={})
        try:
            probe=await NxService().probe_server(candidate)
            if not probe['ok']:raise ValueError('No visible NX templates')
        except Exception:
            await ui_message(message,'اتصال NX تأیید نشد؛ آدرس کامل پنل، توکن و دسترسی قالب‌ها را بررسی کنید.')
            return
        await state.update_data(inbound_ids=[int(row['id']) for row in probe['groups']])
        await state.set_state(AddServer.confirm)
        await ui_message(message,_server_summary(await state.get_data()),reply_markup=_server_confirm_kb(data.get('mode') or 'add'))
        return
    if data.get('server_type') == 'pasarguard':
        await _pasarguard_finish_or_request_scope(message, state)
        return
    ok, inbound_ids, err = await _fetch_panel_inbounds(data)
    if not ok:
        await handle_user_facing_error(message, Exception(err or 'Login/List inbounds failed'), context='Admin public server inbound fetch failed', reply_markup=InlineKeyboardMarkup(inline_keyboard=[[back_button('admin:servers')]]))
        await state.clear(); return
    await state.update_data(inbound_ids=inbound_ids)
    data = await state.get_data()
    await state.set_state(AddServer.confirm)
    action_text = 'تغییر' if data.get('mode') == 'edit' else 'اضافه کردن'
    await ui_message(message, _server_summary(data, action_text), reply_markup=_server_confirm_kb(data.get('mode') or 'add'))


@router.callback_query(F.data == 'server:restart')
async def server_restart(callback: CallbackQuery, state: FSMContext):
    if not admin(callback.from_user.id): return
    data = await state.get_data()
    sid = data.get('edit_server_id')
    if data.get('mode') == 'edit' and sid:
        async with SessionLocal() as session: server = await session.get(Server, int(sid))
        await _start_server_questions(callback, state, 'edit', server)
        return
    await _start_server_questions(callback, state, 'add', None, data.get('server_type') or 'xui')

@router.callback_query(F.data == 'server:confirm')
async def server_confirm(callback: CallbackQuery, state: FSMContext):
    if not admin(callback.from_user.id): return
    data = await state.get_data()
    panel_url_full = _compose_panel_url(data.get('panel_url', ''), data.get('panel_path', '/'))
    inbound_ids = _clean_inbound_ids(data.get('inbound_ids') or [])
    server_type = data.get('server_type') or 'xui'
    server = Server(
        name=data['name'], server_type=server_type, panel_url=panel_url_full,
        subscription_url=data.get('subscription_url'), username=data['username'],
        password_encrypted=encrypt_text(data['password']), is_active=True,
        meta={
            'scope': 'public', 'inbound_ids': inbound_ids,
            'panel_base_url': data.get('panel_url'), 'panel_path': data.get('panel_path'),
        },
    )
    if server_type in ('xui', 'pasarguard','nx', 'rebecca'):
        ok=False; err=''; rows=[]
        try:
            if server_type in {'pasarguard','nx', 'rebecca'}:
                probe = await PasarGuardService().probe_server(server)
                ok = bool(probe.get('ok'))
                rows = list(probe.get('groups') or [])
                if not ok:
                    err = ', '.join(str(x) for x in (probe.get('missing') or [])) or 'PasarGuard reseller permissions/group access are insufficient'
            else:
                probe = None
                ok, rows = await XuiService().test_server(server)
        except Exception as exc: err=str(exc)
        if not ok:
            await handle_user_facing_error(callback, Exception(err or 'Panel login/sync failed'), context='Admin public server confirm test failed', reply_markup=_server_confirm_kb(data.get('mode') or 'add'))
            await callback.answer(); return
        live_ids = _clean_inbound_ids([r.get('id') for r in (rows or []) if isinstance(r, dict)])
        inbound_ids = live_ids
        server.meta = {
            'scope': 'public', 'inbound_ids': inbound_ids, 'panel_base_url': data.get('panel_url'), 'panel_path': data.get('panel_path'),
            'inbounds': ([{'id': int(r.get('id')), 'remark': str(r.get('name') or f'Group {r.get("id")}'), 'protocol': 'group', 'enable': True} for r in (rows or []) if server_type in {'pasarguard','nx', 'rebecca'} and isinstance(r, dict) and r.get('id')] if server_type in {'pasarguard','nx', 'rebecca'} else []),
        }
        if server_type in {'pasarguard','nx', 'rebecca'} and probe:
            server.meta.update(PasarGuardService().probe_meta(probe))
    mode = data.get('mode') or 'add'
    async with SessionLocal() as session:
        if mode == 'edit' and data.get('edit_server_id'):
            target = await session.get(Server, int(data['edit_server_id']))
            if not is_public_server(target):
                await callback.answer('سرور پیدا نشد.', show_alert=True); return
            target.name = data['name']; target.server_type = server_type; target.panel_url = panel_url_full
            target.subscription_url = data.get('subscription_url'); target.username = data['username']
            target.password_encrypted = encrypt_text(data['password'])
            target.meta = {**dict(server.meta or {}),'scope':'all' if (target.meta or {}).get('scope')=='all' else 'public',**{k:v for k,v in (target.meta or {}).items() if k.startswith(('reseller_', 'rebecca_', 'nx_subscription_'))}}
            from app.services.server_migration import sync_alias_connections
            await sync_alias_connections(session,target)
            server_id = target.id; success_text = '✅ اطلاعات سرور فروش با موفقیت تغییر کرد.'
        else:
            from app.services.server_connections import add_shared_connection
            server=await add_shared_connection(session,server); await session.flush(); server_id = server.id; success_text = '✅ سرور فروش با موفقیت اضافه شد.'
        if server_type in {'nx', 'rebecca'} and not await session.get(Setting, f'service_type:custom:{server_type}'):
            await session.merge(Setting(key=f'service_type:custom:{server_type}', value='Rebecca' if server_type == 'rebecca' else 'NX'))
            await session.merge(Setting(key=f'service_type_provider:{server_type}', value=server_type))
        await session.commit()
    await state.clear()
    await edit_or_answer(callback, f'{success_text}\n\n🖥 سرور: {data["name"]}\n🆔 ID: {server_id}\n🔢 اینباندها: {", ".join(map(str, inbound_ids)) if inbound_ids else "-"}\n\n📋 لیست سرورها بروزرسانی شد:', reply_markup=await servers_keyboard())
    await callback.answer()

@router.callback_query(F.data.startswith('server:toggle:'))
async def toggle_server(callback: CallbackQuery):
    if not admin(callback.from_user.id): return
    sid=int(callback.data.split(':')[-1])
    async with SessionLocal() as session:
        s=await session.get(Server,sid)
        if is_public_server(s):
            s.is_active = not s.is_active
            if s.server_type == 'mikrotik':
                meta = dict(s.meta or {})
                meta['admin_enabled'] = bool(s.is_active)
                s.meta = meta
            from app.services.server_migration import sync_alias_connections
            await sync_alias_connections(session,s)
            await session.commit()
    await edit_or_answer(callback, '✅ وضعیت سرور بروزرسانی شد.', reply_markup=await servers_keyboard()); await callback.answer()

@router.callback_query(F.data.startswith('server:detail:'))
async def server_detail(callback: CallbackQuery):
    if not admin(callback.from_user.id): return
    sid=int(callback.data.split(':')[-1])
    async with SessionLocal() as session: s=await session.get(Server,sid)
    if not is_public_server(s): await callback.answer('سرور پیدا نشد.', show_alert=True); return
    ids=server_inbounds(s); base, path = _split_panel_url(s)
    kb=InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text='🔄 بروزرسانی سرور', callback_data=f'server:refresh:{s.id}')],
        [InlineKeyboardButton(text='✏️ تغییر اطلاعات لاگین', callback_data=f'server:edit:{s.id}')],
        [InlineKeyboardButton(text='🔄 تغییر وضعیت', callback_data=f'server:toggle:{s.id}')],
        [InlineKeyboardButton(text='🗑 حذف سرور', callback_data=f'server:delete:{s.id}')],
        [back_button('admin:servers')],
    ])
    st = '✅ فعال' if s.is_active else '❌ غیرفعال'
    text=(
        '🖥 اطلاعات سرور فروش\n\n'
        f'🏷 نام سرور\n└ {s.name}\n\n'
        f'🌐 آدرس پنل\n└ {base or s.panel_url}\n\n'
        f'📂 Path پنل\n└ {path}\n\n'
        f'🔗 آدرس نهایی\n└ {s.panel_url}\n\n'
        f'👤 نام کاربری\n└ {s.username}\n\n'
        f'📡 لینک ساب\n└ {s.subscription_url or "-"}\n\n'
        f'⚙️ وضعیت در D Bot\n└ {st}\n\n'
        f'📶 وضعیت Router\n└ {router_connection_text(s)}\n\n'
        f'📥 Inbounds\n{_chunked_ids_text(ids)}'
    )
    await edit_or_answer(callback, text, reply_markup=kb); await callback.answer()


@router.callback_query(F.data.startswith('server:refresh:'))
async def refresh_server(callback: CallbackQuery):
    if not admin(callback.from_user.id): return
    sid = int(callback.data.split(':')[-1])
    async with SessionLocal() as session:
        s = await session.get(Server, sid)
        if not is_public_server(s):
            await callback.answer('سرور پیدا نشد.', show_alert=True); return
        if s.server_type == 'mikrotik':
            ok, err = await refresh_mikrotik_server(session, s)
            await session.commit()
            connection = router_connection_text(s)
            admin_state = 'فعال' if s.is_active else 'غیرفعال دستی'
            if not ok:
                await edit_or_answer(
                    callback,
                    f'⚠️ اتصال لحظه‌ای MikroTik برقرار نشد.\n\nوضعیت در D Bot: {admin_state}\nوضعیت Router: {connection}\nخطا: {err or "نامشخص"}\n\nاین خطا سرور را خودکار غیرفعال نمی‌کند.',
                    reply_markup=await servers_keyboard(),
                )
                await callback.answer('اتصال موقتاً ناموفق بود.', show_alert=True)
                return
            await edit_or_answer(
                callback,
                f'✅ وضعیت MikroTik بروزرسانی شد.\n\nوضعیت در D Bot: {admin_state}\nوضعیت Router: {connection}\n\nآنلاین/آفلاین شدن Router وضعیت فعال سرور را تغییر نمی‌دهد.',
                reply_markup=await servers_keyboard(),
            )
            await callback.answer('بروزرسانی شد.')
            return
        ok, old_ids, new_ids, err = await refresh_server_inbounds(session, s, force_plan_update=True)
        if ok:
            await session.commit()
    if not ok:
        await handle_user_facing_error(callback, Exception(err or 'Refresh server inbounds failed'), context='Admin public server refresh failed', reply_markup=await servers_keyboard())
        return
    changed = 'تغییر کرد' if old_ids != new_ids else 'تغییری نداشت'
    await edit_or_answer(callback, f'✅ سرور بروزرسانی شد.\n\nقبلی: {", ".join(map(str, old_ids)) or "-"}\nجدید: {", ".join(map(str, new_ids)) or "-"}\nوضعیت: {changed}', reply_markup=await servers_keyboard())
    await callback.answer('بروزرسانی شد.')

@router.callback_query(F.data.startswith('server:edit:'))
async def server_edit(callback: CallbackQuery, state: FSMContext):
    if not admin(callback.from_user.id): return
    sid=int(callback.data.split(':')[-1])
    async with SessionLocal() as session: s=await session.get(Server,sid)
    if not is_public_server(s): await callback.answer('سرور پیدا نشد.', show_alert=True); return
    await _start_server_questions(callback, state, 'edit', s)

@router.callback_query(F.data.startswith('server:delete:'))
async def delete_server_ask(callback: CallbackQuery):
    if not admin(callback.from_user.id): return
    if callback.data.startswith('server:delete_confirm:'): return
    sid=int(callback.data.split(':')[-1])
    kb=InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text='✅ بله، سرور حذف شود', callback_data=f'server:delete_confirm:{sid}')],
        [back_button(f'server:detail:{sid}')],
    ])
    await edit_or_answer(callback, '⚠️ مطمئنی می‌خواهی این سرور حذف شود؟\nپلن‌ها و کارت‌های متصل حذف/غیرفعال می‌شوند، اما یوزرهای ساخته‌شده از دیتابیس حذف نمی‌شوند و فقط از سرور جدا می‌شوند.', reply_markup=kb); await callback.answer()

@router.callback_query(F.data.startswith('server:delete_confirm:'))
async def delete_server(callback: CallbackQuery):
    if not admin(callback.from_user.id): return
    sid=int(callback.data.split(':')[-1])
    async with SessionLocal() as session:
        s=await session.get(Server,sid)
        if is_public_server(s):
            # Keep receipt orders, tariff snapshots, service ownership and ledger joins.
            s.is_active=False;s.meta={**(s.meta or {}),'deleted_from_panel':True}
            from app.services.server_migration import sync_alias_connections
            await sync_alias_connections(session,s)
            await session.commit()
    await edit_or_answer(callback, '✅ سرور از فهرست خارج شد؛ سرویس‌ها، رسیدها و سوابق مالی نگهداری شدند.\n\n📋 لیست سرورها:', reply_markup=await servers_keyboard()); await callback.answer()

@router.callback_query(F.data.startswith('server:toggle:'))
async def toggle_server(callback: CallbackQuery):
    if not admin(callback.from_user.id): return
    sid=int(callback.data.split(':')[-1])
    async with SessionLocal() as session:
        s=await session.get(Server,sid)
        if is_public_server(s):
            s.is_active = not s.is_active
            if s.server_type == 'mikrotik':
                meta = dict(s.meta or {})
                meta['admin_enabled'] = bool(s.is_active)
                s.meta = meta
            await session.commit()
    await edit_or_answer(callback, '✅ وضعیت سرور بروزرسانی شد.', reply_markup=await servers_keyboard()); await callback.answer()

@router.callback_query(F.data.startswith('server:detail:'))
async def server_detail(callback: CallbackQuery):
    if not admin(callback.from_user.id): return
    sid=int(callback.data.split(':')[-1])
    async with SessionLocal() as session: s=await session.get(Server,sid)
    if not is_public_server(s): await callback.answer('سرور پیدا نشد.', show_alert=True); return
    ids=server_inbounds(s); base, path = _split_panel_url(s)
    kb=InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text='🔄 بروزرسانی سرور', callback_data=f'server:refresh:{s.id}')],
        [InlineKeyboardButton(text='✏️ تغییر اطلاعات لاگین', callback_data=f'server:edit:{s.id}')],
        [InlineKeyboardButton(text='🔄 تغییر وضعیت', callback_data=f'server:toggle:{s.id}')],
        [InlineKeyboardButton(text='🗑 حذف سرور', callback_data=f'server:delete:{s.id}')],
        [back_button('admin:servers')],
    ])
    st = '✅ فعال' if s.is_active else '❌ غیرفعال'
    text=(
        '🖥 اطلاعات سرور فروش\n\n'
        f'🏷 نام سرور\n└ {s.name}\n\n'
        f'🌐 آدرس پنل\n└ {base or s.panel_url}\n\n'
        f'📂 Path پنل\n└ {path}\n\n'
        f'🔗 آدرس نهایی\n└ {s.panel_url}\n\n'
        f'👤 نام کاربری\n└ {s.username}\n\n'
        f'📡 لینک ساب\n└ {s.subscription_url or "-"}\n\n'
        f'⚙️ وضعیت در D Bot\n└ {st}\n\n'
        f'📶 وضعیت Router\n└ {router_connection_text(s)}\n\n'
        f'📥 Inbounds\n{_chunked_ids_text(ids)}'
    )
    await edit_or_answer(callback, text, reply_markup=kb); await callback.answer()
