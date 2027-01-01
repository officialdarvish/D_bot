from app.services.catalog_settings import service_badges
from datetime import datetime, timedelta
import logging
import uuid

from aiogram import Bot
from fastapi import FastAPI, Request, Header, HTTPException, Depends
from fastapi.responses import JSONResponse, RedirectResponse, FileResponse, Response, PlainTextResponse
from app.database.base import Base
from app.database.session import engine, SessionLocal
from app.database import models
from app.database.defaults import get_setting_value, WELCOME_TEXT_DEFAULT
from app.database.models import Order, User, Plan, Server, ClientService, Setting
from app.core.config import settings
from app.core.security import warn_missing_secrets
from app.core.frontend_artifact import ERROR_DETAIL, runtime_error
from app.services.nowpayments_service import NowPaymentsService
from app.services.xui_service import XuiService
from app.xui.client import XUIClient
from app.services.mikrotik_service import MikroTikService
from app.services.pasarguard_service import PasarGuardService
from app.services.service_type_catalog import (
    infer_service_provider, normalize_service_provider, normalize_service_type_mode, public_service_type_provider, service_type_provider_key,
)
from app.services.category_visibility import category_linked_server_ids
from app.bot.payment_audit import notify_paid_order
from app.bot.keyboards.common import main_menu_inline
from app.bot.custom_texts import CustomizableBot
from app.bot.service_presenter import send_service_info as send_service_card
from app.services.referral_service import apply_purchase_commission
from app.services.web_access import read_web_path
from app.services.telegram_connection import get_connection_config, prepare_runtime_connection, build_telegram_session
from app.api.custom_texts import router as custom_texts_router
from app.api.admin_web import (
    router as admin_web_router, themed_page,
    _auth_user,
    _is_service_type_row,
    _ordered_service_types,
    _service_type_is_active,
)
from fastapi.staticfiles import StaticFiles
from starlette.middleware.gzip import GZipMiddleware
from pathlib import Path
from sqlalchemy import select

app = FastAPI(title='D Bot API', default_response_class=JSONResponse)
app.add_middleware(GZipMiddleware, minimum_size=1024, compresslevel=4)
FRONTEND_ERROR = runtime_error()
if FRONTEND_ERROR is not None:
    logging.getLogger(__name__).warning('Frontend export unavailable: %s', FRONTEND_ERROR)


class _DropIpRecordAccessLog(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        return '/api/ip-record/push' not in record.getMessage()


logging.getLogger('uvicorn.access').addFilter(_DropIpRecordAccessLog())


@app.api_route('/api/ip-record/push', methods=['GET', 'POST', 'PUT', 'PATCH', 'DELETE'], include_in_schema=False)
async def disabled_ip_record_push():
    return Response(status_code=204)


@app.middleware('http')
async def web_path_middleware(request: Request, call_next):
    """Expose website/admin routes only under the configured WEB_PATH prefix.

    Internal route handlers stay unchanged (/login, /admin, /setup), while the
    public URL becomes /<web_path>/login and /<web_path>/admin. Bare legacy URLs
    are redirected so bookmarks/API calls automatically follow the active path.
    """
    path = request.url.path or '/'
    # Public assets and fixed API routes do not depend on WEB_PATH. A cold
    # page downloads many chunks/fonts; never acquire a DB connection for each.
    if FRONTEND_ERROR is not None and path.startswith(('/_next/', '/fonts/', '/static/')):
        return JSONResponse({'detail': ERROR_DETAIL}, status_code=503, headers={'Cache-Control': 'no-store'})
    if path.startswith(('/_next/', '/fonts/', '/static/', '/api/', '/webhooks/', '/.well-known/dbot-license/')) or path in {'/health', '/ready', '/miniapp', '/miniapp/', '/admin-miniapp', '/happ-launch'}:
        response = await call_next(request)
        if response.status_code == 200 and path.startswith('/_next/static/'):
            response.headers['Cache-Control'] = 'public, max-age=31536000, immutable'
        elif response.status_code == 200 and path.startswith('/fonts/'):
            response.headers['Cache-Control'] = 'public, max-age=86400'
        return response
    try:
        web_path = await read_web_path()
    except Exception:
        web_path = (getattr(settings, 'WEB_PATH', '') or 'dbot').strip().strip('/') or 'dbot'
    prefix = '/' + web_path
    managed = ('/login', '/logout', '/setup', '/admin')

    if path == prefix or path == prefix + '/':
        query = ('?' + request.url.query) if request.url.query else ''
        return RedirectResponse(prefix + '/login' + query, status_code=307)

    for base in managed:
        public_base = prefix + base
        if path == public_base or path.startswith(public_base + '/'):
            stripped = path[len(prefix):] or '/'
            request.scope.setdefault('state', {})['dbot_web_prefix'] = prefix
            request.scope['path'] = stripped
            request.scope['raw_path'] = stripped.encode('utf-8')
            if (FRONTEND_ERROR is not None and request.method in {'GET', 'HEAD'}
                    and (stripped == '/login' or stripped.startswith('/setup/options/'))):
                return JSONResponse({'detail': ERROR_DETAIL}, status_code=503, headers={'Cache-Control': 'no-store'})
            return await call_next(request)

    if path == '/' or any(path == base or path.startswith(base + '/') for base in managed):
        target_path = '/login' if path == '/' else path
        query = ('?' + request.url.query) if request.url.query else ''
        return RedirectResponse(prefix + target_path + query, status_code=307)

    return await call_next(request)


@app.middleware('http')
async def admin_json_error_middleware(request: Request, call_next):
    try:
        return await call_next(request)
    except Exception as exc:
        if request.url.path.startswith('/api/miniapp'):
            request_id = uuid.uuid4().hex[:12]
            logging.getLogger(__name__).exception('Mini App API error request_id=%s path=%s', request_id, request.url.path)
            return JSONResponse({'detail':'خطایی رخ داده؛ وضعیت سفارش را بررسی کنید و در صورت نیاز با پشتیبانی تماس بگیرید.','request_id':request_id},status_code=500)
        wants_json = (request.url.path.startswith('/admin') or request.url.path.startswith('/api/admin')) and (request.headers.get('x-requested-with', '').lower() in {'fetch', 'xmlhttprequest'} or 'application/json' in request.headers.get('accept', '') or request.query_params.get('ajax') == '1')
        if wants_json:
            request_id = uuid.uuid4().hex[:12]
            logging.getLogger(__name__).exception('Admin JSON error request_id=%s path=%s', request_id, request.url.path)
            return JSONResponse({'ok': False, 'message': 'Internal server error', 'request_id': request_id}, status_code=500)
        raise

async def _service_types_api_response() -> JSONResponse:
    async with SessionLocal() as session:
        rows = (
            await session.execute(
                select(Setting).where(Setting.key.like('service_type:custom:%'))
            )
        ).scalars().all()
        provider_rows = (
            await session.execute(
                select(Setting).where(Setting.key.like('service_type_provider:%'))
            )
        ).scalars().all()
        order_row = await session.get(Setting, 'service_type_order')
        service_rows = _ordered_service_types(
            [row for row in rows if _is_service_type_row(row)],
            order_row.value if order_row else '',
        )
        settings_map = {str(row.key): str(row.value or '') for row in rows}
        provider_map = {str(row.key): str(row.value or '') for row in provider_rows}
        active_plans = (await session.execute(
            select(Plan).where(Plan.is_active == True, Plan.server_id.is_not(None))
        )).scalars().all()
        plan_server_ids = {int(p.server_id) for p in active_plans if getattr(p, 'server_id', None)}
        sellable_providers = set()
        if plan_server_ids:
            plan_servers = (await session.execute(
                select(Server).where(Server.id.in_(plan_server_ids), Server.is_active == True)
            )).scalars().all()
            for server in plan_servers:
                scope = ((server.meta or {}).get('scope') or 'public').lower()
                if scope in ('public', 'all'):
                    provider = normalize_service_provider(server.server_type)
                    if provider:
                        sellable_providers.add(provider)

        linked_categories = (await session.execute(
            select(models.ServerCategory).where(models.ServerCategory.is_active == True)
        )).scalars().all()
        linked_server_ids = {sid for cat in linked_categories for sid in category_linked_server_ids(cat)}
        if linked_server_ids:
            linked_servers = (await session.execute(
                select(Server).where(Server.id.in_(linked_server_ids))
            )).scalars().all()
            for server in linked_servers:
                if str((server.meta or {}).get('scope') or 'public').lower() in ('public', 'all'):
                    provider = normalize_service_provider(server.server_type)
                    if provider:
                        sellable_providers.add(provider)

    has_dedicated_pasarguard_type = any(
        _service_type_is_active(settings_map, str(row.key)) and (
            normalize_service_type_mode(provider_map.get(service_type_provider_key(str(row.key)))) == 'pasarguard'
            or (not normalize_service_type_mode(provider_map.get(service_type_provider_key(str(row.key))))
                and infer_service_provider(f'{row.key} {row.value}') == 'pasarguard')
        ) for row in service_rows
    )
    items = []
    for row in service_rows:
        key = str(row.key)
        value = str(row.value or '')
        configured = normalize_service_type_mode(provider_map.get(service_type_provider_key(key)))
        slug = key.split(':')[-1].strip().lower()
        effective = public_service_type_provider(
            slug=slug, label=value, configured=configured,
            available_providers=sellable_providers,
            has_dedicated_pasarguard_type=has_dedicated_pasarguard_type,
        )
        items.append({
            'key': key,
            'value': value,
            'is_active': _service_type_is_active(settings_map, key),
            'server_type': effective,
            'server_type_mode': 'manual' if configured else 'auto',
        })
    async with SessionLocal() as session:
        badges = await service_badges(session, [(item['key'], item['value'], item['server_type']) for item in items])
    for item in items:
        item.update(badges[item['key']])
    return JSONResponse(
        {'ok': True, 'items': items, 'total': len(items)},
        headers={'X-D-Bot-API': 'service-types-v3', 'Cache-Control': 'no-store'},
    )


@app.get('/api/admin/service-types', include_in_schema=False)
@app.get('/admin/api/v2/service-types', include_in_schema=False)
async def api_service_types(_: str = Depends(_auth_user)):
    """Return JSON through a non-static API path plus the legacy alias.

    The primary /api/admin path cannot collide with the exported /admin UI.
    The older /admin/api/v2 path remains available for cached frontends.
    """
    return await _service_types_api_response()


app.include_router(custom_texts_router, dependencies=[Depends(_auth_user)])
app.include_router(admin_web_router)
from app.api.incident_center import incident_router
app.include_router(incident_router(_auth_user))
from app.api.darvish_bridge import router as darvish_bridge_router
app.include_router(darvish_bridge_router)
from app.api.miniapp import router as miniapp_router
app.include_router(miniapp_router)
from app.api.miniapp_admin import router as miniapp_admin_router
app.include_router(miniapp_admin_router)
from app.api.reseller_finance import router as reseller_finance_router
app.include_router(reseller_finance_router)
from app.api.admin_miniapp import router as admin_miniapp_router
app.include_router(admin_miniapp_router)
from app.api.miniapp_checkout import router as miniapp_checkout_router
app.include_router(miniapp_checkout_router)
from app.api.miniapp_actions import router as miniapp_actions_router
app.include_router(miniapp_actions_router)
from app.api.miniapp_panels import router as miniapp_panels_router
app.include_router(miniapp_panels_router)
from app.api.miniapp_payments import router as miniapp_payments_router
app.include_router(miniapp_payments_router)

from app.receipts.panel import licence_router, router as receipts_panel_router
app.include_router(licence_router)

if settings.receipts_enabled:
    from app.receipts.api import api as receipts_api
    app.mount('/api/receipts/v1', receipts_api)
    app.include_router(receipts_panel_router)
    if settings.RECEIPTS_ENABLED:
        from app.receipts.license_client import licensed_origin, proof_response

        @app.get('/.well-known/dbot-license/{nonce}', include_in_schema=False)
        async def dbot_license_proof(nonce: str, request: Request):
            proof = proof_response(nonce) if licensed_origin(request) else None
            if proof is None:
                raise HTTPException(404)
            return PlainTextResponse(proof, headers={'Cache-Control': 'no-store'})
else:
    @app.get('/admin/api/v2/receipt-app', dependencies=[Depends(_auth_user)])
    async def receipts_disabled():
        return {'ok': True, 'enabled': False}


@app.api_route(
    '/api/admin/{path:path}',
    methods=['GET', 'POST', 'PUT', 'PATCH', 'DELETE'],
    include_in_schema=False,
)
@app.api_route(
    '/admin/api/{path:path}',
    methods=['GET', 'POST', 'PUT', 'PATCH', 'DELETE'],
    include_in_schema=False,
)
async def missing_admin_api(path: str):
    # Never let a missing API route fall through to the exported admin HTML.
    return JSONResponse(
        {'ok': False, 'message': f'Admin API endpoint not found: {path}'},
        status_code=404,
        headers={'Cache-Control': 'no-store'},
    )

FRONTEND_OUT = Path(__file__).resolve().parents[2] / 'frontend_out'

def _frontend_file(path: str = '') -> Path:
    if FRONTEND_ERROR is not None:
        raise HTTPException(status_code=503, detail=ERROR_DETAIL)
    candidates = []
    clean = (path or '').strip('/')
    if clean:
        candidates.extend([
            FRONTEND_OUT / clean / 'index.html',
            FRONTEND_OUT / f'{clean}.html',
        ])
    candidates.append(FRONTEND_OUT / 'index.html')
    for candidate in candidates:
        if candidate.exists() and candidate.is_file():
            return candidate
    raise HTTPException(status_code=404, detail='Frontend build was not found. Run npm install && npm run build inside frontend, or rebuild the Docker image.')

if FRONTEND_ERROR is None and (FRONTEND_OUT / '_next').exists():
    app.mount('/_next', StaticFiles(directory=str(FRONTEND_OUT / '_next')), name='next_static')
if FRONTEND_ERROR is None and (FRONTEND_OUT / 'fonts').exists():
    app.mount('/fonts', StaticFiles(directory=str(FRONTEND_OUT / 'fonts')), name='miniapp_fonts')
if FRONTEND_ERROR is None and (FRONTEND_OUT / 'd-bot-logo.png').exists():
    app.mount('/static', StaticFiles(directory=str(FRONTEND_OUT)), name='frontend_static')

@app.get('/happ-launch', include_in_schema=False)
async def frontend_happ_launch():
    return FileResponse(_frontend_file('happ-launch'), headers={'Cache-Control':'no-store', 'Referrer-Policy':'no-referrer', 'X-Robots-Tag':'noindex, nofollow'})


@app.get('/admin-miniapp', include_in_schema=False)
async def frontend_admin_miniapp():
    return FileResponse(_frontend_file('admin-miniapp'), headers={'Cache-Control':'no-store'})


@app.get('/miniapp', include_in_schema=False)
@app.get('/miniapp/', include_in_schema=False)
async def frontend_miniapp():
    return FileResponse(_frontend_file('miniapp'), headers={'Cache-Control': 'no-store'})


@app.get('/', include_in_schema=False)
async def frontend_root():
    return FileResponse(_frontend_file(''))

def _public_prefixed(request: Request, path: str) -> str:
    prefix = str((request.scope.get('state') or {}).get('dbot_web_prefix') or '')
    clean = '/' + path.lstrip('/')
    return prefix + clean if prefix else clean


@app.get('/admin', include_in_schema=False)
async def frontend_admin_root(request: Request, _: str = Depends(_auth_user)):
    if (await get_setting_value('initial_setup_done', '0')) != '1':
        return RedirectResponse(_public_prefixed(request, '/setup'), status_code=303)
    return await themed_page(_frontend_file('admin'))

@app.get('/admin/{path:path}', include_in_schema=False)
async def frontend_admin_path(request: Request, path: str, _: str = Depends(_auth_user)):
    if (await get_setting_value('initial_setup_done', '0')) != '1':
        return RedirectResponse(_public_prefixed(request, '/setup'), status_code=303)
    return await themed_page(_frontend_file('admin/' + path))

@app.on_event('startup')
async def startup():
    warn_missing_secrets()
    logger = logging.getLogger(__name__)

    async def safe_upgrade(conn, sql: str) -> None:
        try:
            async with conn.begin_nested():
                await conn.exec_driver_sql(sql)
        except Exception as exc:
            logger.warning("Database upgrade skipped: %s | %s", sql, exc)

    async with engine.begin() as conn:
        if conn.dialect.name == 'postgresql':
            await conn.exec_driver_sql('SELECT pg_advisory_xact_lock(314158279)')
        await conn.run_sync(Base.metadata.create_all)
        from app.database.order_upgrade import ensure_order_columns
        await ensure_order_columns(conn)
        from app.database.discount_scope import ensure_discount_scope_columns
        await ensure_discount_scope_columns(conn)
        from app.database.service_visibility import ensure_service_visibility_column
        await ensure_service_visibility_column(conn)
        for sql in [
            'ALTER TABLE orders ADD COLUMN IF NOT EXISTS checkout_key VARCHAR(64)',
            'CREATE UNIQUE INDEX IF NOT EXISTS ix_orders_checkout_key ON orders (checkout_key)',
            "ALTER TABLE reseller_accounts ADD COLUMN IF NOT EXISTS billing_mode VARCHAR(16) DEFAULT 'volume'",
            'ALTER TABLE reseller_accounts ADD COLUMN IF NOT EXISTS wallet_balance_irt BIGINT DEFAULT 0',
            'ALTER TABLE reseller_accounts ADD COLUMN IF NOT EXISTS billing_last_run_at TIMESTAMP NULL',
            'ALTER TABLE client_services ADD COLUMN IF NOT EXISTS reseller_reserved_used_baseline BIGINT DEFAULT 0',
            'ALTER TABLE pasarguard_panel_orders ADD COLUMN IF NOT EXISTS payg_gb_price_irt BIGINT DEFAULT 0',
            'ALTER TABLE pasarguard_panel_orders ADD COLUMN IF NOT EXISTS payg_hourly_price_irt BIGINT DEFAULT 0',
            'ALTER TABLE pasarguard_panel_orders ADD COLUMN IF NOT EXISTS payg_max_users INTEGER DEFAULT 0',
            'ALTER TABLE discount_codes ADD COLUMN IF NOT EXISTS per_user_limit INTEGER DEFAULT 1',
            'ALTER TABLE orders ADD COLUMN IF NOT EXISTS payment_card_id INTEGER',
            'ALTER TABLE orders ADD COLUMN IF NOT EXISTS receipt_reviewer_telegram_id BIGINT',
            'ALTER TABLE orders ADD COLUMN IF NOT EXISTS external_payment_id VARCHAR(120)',
            'ALTER TABLE orders ADD COLUMN IF NOT EXISTS external_invoice_url TEXT',
            "ALTER TABLE orders ADD COLUMN IF NOT EXISTS pricing_meta JSON DEFAULT '{}'",
            'ALTER TABLE orders ADD COLUMN IF NOT EXISTS rejection_reason TEXT',
            'ALTER TABLE orders ADD COLUMN IF NOT EXISTS rejected_by BIGINT',
            'ALTER TABLE orders ADD COLUMN IF NOT EXISTS rejected_at TIMESTAMP',
            'ALTER TABLE orders ALTER COLUMN payment_method TYPE VARCHAR(160)',
            'ALTER TABLE reseller_topup_requests ADD COLUMN IF NOT EXISTS rejection_reason TEXT',
            'ALTER TABLE reseller_topup_requests ADD COLUMN IF NOT EXISTS rejected_by BIGINT',
            'ALTER TABLE reseller_topup_requests ADD COLUMN IF NOT EXISTS rejected_at TIMESTAMP',
            "ALTER TABLE servers ADD COLUMN IF NOT EXISTS display_name VARCHAR(150)",
            "ALTER TABLE servers ADD COLUMN IF NOT EXISTS profile VARCHAR(32) DEFAULT '3x-ui'",
            "ALTER TABLE payment_cards ADD COLUMN IF NOT EXISTS scopes JSON DEFAULT '[]'",
            'ALTER TABLE payment_cards ADD COLUMN IF NOT EXISTS reviewer_telegram_id BIGINT',
            'ALTER TABLE client_services ALTER COLUMN server_id DROP NOT NULL',
            'ALTER TABLE client_services ADD COLUMN IF NOT EXISTS disabled_at TIMESTAMP NULL',
            'ALTER TABLE client_services ADD COLUMN IF NOT EXISTS disabled_reason VARCHAR(32)',
            'ALTER TABLE client_services ADD COLUMN IF NOT EXISTS disabled_notify_count INTEGER DEFAULT 0',
            'ALTER TABLE client_services ADD COLUMN IF NOT EXISTS disabled_last_notified_at TIMESTAMP NULL',
            'ALTER TABLE client_services ADD COLUMN IF NOT EXISTS reseller_id INTEGER NULL',
            'ALTER TABLE client_services ADD COLUMN IF NOT EXISTS reseller_reserved_bytes BIGINT DEFAULT 0',
            'ALTER TABLE client_services ADD COLUMN IF NOT EXISTS reseller_lifetime_used_bytes BIGINT DEFAULT 0',
            'ALTER TABLE client_services ADD COLUMN IF NOT EXISTS reseller_cycle_lifetime_baseline BIGINT',
            'ALTER TABLE client_services ADD COLUMN IF NOT EXISTS reseller_cycle_settled BOOLEAN NOT NULL DEFAULT FALSE',
            'UPDATE client_services SET reseller_lifetime_used_bytes = COALESCE(NULLIF(reseller_lifetime_used_bytes, 0), used_bytes, 0) WHERE reseller_id IS NOT NULL',
            'ALTER TABLE client_services ADD COLUMN IF NOT EXISTS traffic_baseline_bytes BIGINT DEFAULT 0',
            'ALTER TABLE client_services ADD COLUMN IF NOT EXISTS purchase_category_id INTEGER NULL',
            'UPDATE client_services cs SET purchase_category_id = p.category_id FROM plans p WHERE cs.plan_id = p.id AND cs.purchase_category_id IS NULL AND p.category_id IS NOT NULL',
            'ALTER TABLE client_services DROP CONSTRAINT IF EXISTS client_services_purchase_category_id_fkey',
            'ALTER TABLE client_services ADD CONSTRAINT client_services_purchase_category_id_fkey FOREIGN KEY (purchase_category_id) REFERENCES server_categories(id) ON DELETE SET NULL',
            'ALTER TABLE plans ALTER COLUMN server_id DROP NOT NULL',
            'ALTER TABLE plans ALTER COLUMN category_id DROP NOT NULL',
            "ALTER TABLE server_categories ADD COLUMN IF NOT EXISTS server_ids JSON DEFAULT '[]'",
            "ALTER TABLE discount_codes ADD COLUMN IF NOT EXISTS allowed_server_ids JSON DEFAULT '[]'",
            'ALTER TABLE plans DROP CONSTRAINT IF EXISTS plans_category_id_fkey',
            'ALTER TABLE plans ADD CONSTRAINT plans_category_id_fkey FOREIGN KEY (category_id) REFERENCES server_categories(id) ON DELETE SET NULL',
            'ALTER TABLE plans DROP CONSTRAINT IF EXISTS plans_server_id_fkey',
            'ALTER TABLE plans ADD CONSTRAINT plans_server_id_fkey FOREIGN KEY (server_id) REFERENCES servers(id) ON DELETE SET NULL',
            'ALTER TABLE plans ADD COLUMN IF NOT EXISTS hwid_limit INTEGER DEFAULT 0',
            "ALTER TABLE plans ADD COLUMN IF NOT EXISTS meta JSON DEFAULT '{}'",
            "ALTER TABLE reseller_packages ADD COLUMN IF NOT EXISTS meta JSON DEFAULT '{}'",
            "WITH marker AS (INSERT INTO settings(key, value) VALUES ('reseller_inventory_model_v114_applied', '1') ON CONFLICT (key) DO NOTHING RETURNING key) UPDATE reseller_accounts SET total_bytes = GREATEST(COALESCE(total_bytes, 0) - COALESCE(reserved_bytes, 0), 0) WHERE EXISTS (SELECT 1 FROM marker)",
            'ALTER TABLE client_services DROP CONSTRAINT IF EXISTS client_services_server_id_fkey',
            'ALTER TABLE client_services ADD CONSTRAINT client_services_server_id_fkey FOREIGN KEY (server_id) REFERENCES servers(id) ON DELETE SET NULL',
            'ALTER TABLE server_categories DROP CONSTRAINT IF EXISTS server_categories_server_id_fkey',
            'ALTER TABLE server_categories ADD CONSTRAINT server_categories_server_id_fkey FOREIGN KEY (server_id) REFERENCES servers(id) ON DELETE SET NULL',
            'ALTER TABLE payment_cards DROP CONSTRAINT IF EXISTS payment_cards_server_id_fkey',
            'ALTER TABLE payment_cards ADD CONSTRAINT payment_cards_server_id_fkey FOREIGN KEY (server_id) REFERENCES servers(id) ON DELETE SET NULL',
            "ALTER TABLE reseller_accounts ADD COLUMN IF NOT EXISTS inbound_mode VARCHAR(16) DEFAULT 'automatic'",
            "ALTER TABLE reseller_accounts ADD COLUMN IF NOT EXISTS inbound_ids JSON DEFAULT '[]'",
            "ALTER TABLE reseller_accounts ADD COLUMN IF NOT EXISTS allowed_server_ids JSON DEFAULT '[]'",
            "ALTER TABLE reseller_accounts ADD COLUMN IF NOT EXISTS inbound_policies JSON DEFAULT '{}'",
            "UPDATE reseller_accounts SET allowed_server_ids = '[]' WHERE allowed_server_ids IS NULL",
            "ALTER TABLE reseller_accounts ADD COLUMN IF NOT EXISTS group_name VARCHAR(150) DEFAULT ''",
            "UPDATE reseller_accounts SET group_name = '' WHERE group_name IS NULL",
            "UPDATE reseller_accounts SET inbound_mode = 'automatic' WHERE inbound_mode IS NULL OR inbound_mode NOT IN ('automatic', 'manual')",
            "UPDATE reseller_accounts SET inbound_ids = '[]' WHERE inbound_ids IS NULL",
            'ALTER TABLE reseller_accounts ALTER COLUMN server_id DROP NOT NULL',
            'ALTER TABLE reseller_build_configs ALTER COLUMN server_id DROP NOT NULL',
            'ALTER TABLE reseller_packages ALTER COLUMN server_id DROP NOT NULL',
            'ALTER TABLE reseller_topup_requests ALTER COLUMN package_id DROP NOT NULL',
            'ALTER TABLE reseller_topup_requests DROP CONSTRAINT IF EXISTS reseller_topup_requests_package_id_fkey',
            'ALTER TABLE reseller_topup_requests ADD CONSTRAINT reseller_topup_requests_package_id_fkey FOREIGN KEY (package_id) REFERENCES reseller_packages(id) ON DELETE SET NULL',
            'ALTER TABLE users ADD COLUMN IF NOT EXISTS referral_code VARCHAR(64)',
            'CREATE UNIQUE INDEX IF NOT EXISTS ix_users_referral_code ON users(referral_code)',
            'ALTER TABLE users ADD COLUMN IF NOT EXISTS referred_by_user_id INTEGER',
            'ALTER TABLE users ADD COLUMN IF NOT EXISTS referral_joined_at TIMESTAMP',
            'ALTER TABLE users DROP CONSTRAINT IF EXISTS users_referred_by_user_id_fkey',
            'ALTER TABLE users ADD CONSTRAINT users_referred_by_user_id_fkey FOREIGN KEY (referred_by_user_id) REFERENCES users(id) ON DELETE SET NULL',
            'ALTER TABLE reseller_packages DROP CONSTRAINT IF EXISTS reseller_packages_server_id_fkey',
            'ALTER TABLE reseller_packages ADD CONSTRAINT reseller_packages_server_id_fkey FOREIGN KEY (server_id) REFERENCES servers(id) ON DELETE SET NULL',
            'ALTER TABLE reseller_build_configs DROP CONSTRAINT IF EXISTS reseller_build_configs_server_id_fkey',
            'ALTER TABLE reseller_build_configs ADD CONSTRAINT reseller_build_configs_server_id_fkey FOREIGN KEY (server_id) REFERENCES servers(id) ON DELETE SET NULL',
            'ALTER TABLE reseller_accounts DROP CONSTRAINT IF EXISTS reseller_accounts_server_id_fkey',
            'ALTER TABLE reseller_accounts ADD CONSTRAINT reseller_accounts_server_id_fkey FOREIGN KEY (server_id) REFERENCES servers(id) ON DELETE SET NULL',
        ]:
            await safe_upgrade(conn, sql)
        for sql in [
            "DELETE FROM settings WHERE key LIKE 'ip_record_%'",
            "DELETE FROM settings WHERE key LIKE 'anti_sharing_%'",
            'DROP TABLE IF EXISTS anti_sharing_violations',
            'ALTER TABLE client_services DROP COLUMN IF EXISTS ip_limit',
            'ALTER TABLE client_services DROP COLUMN IF EXISTS anti_share_violation_count',
            'ALTER TABLE client_services DROP COLUMN IF EXISTS anti_share_banned_until',
            'ALTER TABLE client_services DROP COLUMN IF EXISTS anti_share_banned_permanent',
            'ALTER TABLE client_services DROP COLUMN IF EXISTS anti_share_last_alert_at',
            'ALTER TABLE client_services DROP COLUMN IF EXISTS anti_share_last_ips',
            'ALTER TABLE plans DROP COLUMN IF EXISTS anti_sharing_enabled',
            """DO $$ BEGIN
                IF EXISTS (
                    SELECT 1 FROM information_schema.columns
                    WHERE table_name = 'client_services' AND column_name = 'last_payg_used_bytes'
                ) THEN
                    UPDATE client_services SET traffic_baseline_bytes = COALESCE(traffic_baseline_bytes, last_payg_used_bytes, 0);
                END IF;
            END $$""",
            'ALTER TABLE client_services DROP COLUMN IF EXISTS last_payg_used_bytes',
            'ALTER TABLE client_services DROP COLUMN IF EXISTS is_payg',
            'ALTER TABLE plans DROP COLUMN IF EXISTS is_payg',
            'DROP TABLE IF EXISTS payg_usage_logs',
        ]:
            await safe_upgrade(conn, sql)
    # Database must stay fully raw. No default settings, servers, plans, cards, or users are seeded.

    from app.services.server_migration import upgrade_connections
    await upgrade_connections()
    from app.services.error_backup import install_error_backup
    install_error_backup()
    from app.api.miniapp_checkout import worker_loop
    import asyncio
    app.state.checkout_worker = asyncio.create_task(worker_loop())
    if settings.receipts_enabled:
        from app.receipts.worker import run as run_receipts
        app.state.receipts_worker = asyncio.create_task(run_receipts())
    if settings.RECEIPTS_ENABLED:
        from app.receipts.telegram_sync import run as run_receipt_messages
        app.state.receipt_message_worker = asyncio.create_task(run_receipt_messages())
        from app.receipts.approval import run as run_receipt_approvals
        app.state.receipts_approval_worker = asyncio.create_task(run_receipt_approvals())


@app.on_event('shutdown')
async def shutdown():
    import asyncio
    from contextlib import suppress
    for worker in ('checkout_worker', 'receipts_worker', 'receipts_approval_worker', 'receipt_message_worker'):
        task = getattr(app.state, worker, None)
        if task:
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task
    # Close the process-scoped 3x-ui keep-alive pool only when the API worker
    # exits. Individual service actions intentionally reuse these connections.
    await XUIClient.close_shared_clients()
    await engine.dispose()


@app.get('/health')
async def health():
    from app.services.web_update import local_manifest
    current=local_manifest()
    return {'status':'ok','version':current['version'],'build':current['build']}

@app.get('/ready')
async def ready():
    """Local rollout gate. Never log connection strings or require an external payment."""
    import asyncio
    from redis.asyncio import Redis
    from sqlalchemy import select
    current = await health()
    try:
        async with asyncio.timeout(6):
            async with SessionLocal() as s:
                await s.execute(select(Order.paid_at, Order.payment_intent).limit(1))
            workers = ['checkout_worker']
            if settings.receipts_enabled:
                workers.append('receipts_worker')
            if settings.RECEIPTS_ENABLED:
                workers.extend(('receipts_approval_worker', 'receipt_message_worker'))
            if any(getattr(app.state, name).done() for name in workers):
                raise RuntimeError()
            async with Redis.from_url(settings.REDIS_URL, socket_connect_timeout=2, socket_timeout=2) as redis:
                if await redis.get('dbot:bot:ready') != str(current['build']).encode():
                    raise RuntimeError()
    except Exception:
        return JSONResponse({'status':'starting'},status_code=503)
    return current


async def _send_home(bot: Bot, chat_id: int) -> None:
    text = await get_setting_value('welcome_text', WELCOME_TEXT_DEFAULT)
    await bot.send_message(chat_id, text, reply_markup=await main_menu_inline(chat_id in settings.admin_ids))

async def _build_service(session, user: User, server: Server, plan: Plan, username: str):
    # All retail payment paths use the same uniqueness check and race handling.
    from app.bot.handlers.public.buy import build_service
    return await build_service(session, user, server, plan, username)

@app.post('/webhooks/nowpayments')
async def nowpayments_ipn(request: Request, x_nowpayments_sig: str | None = Header(default=None)):
    raw = await request.body()
    if not settings.NOWPAYMENTS_IPN_SECRET:
        raise HTTPException(status_code=503, detail='NOWPayments IPN secret is not configured')
    if not x_nowpayments_sig or not NowPaymentsService.verify_ipn(raw, x_nowpayments_sig):
        raise HTTPException(status_code=401, detail='invalid signature')
    data = await request.json()
    order_id = str(data.get('order_id') or '')
    payment_id = str(data.get('payment_id') or '')
    status = str(data.get('payment_status') or '').lower()
    if not order_id.isdigit():
        return {'ok': True, 'ignored': 'missing order_id'}
    if status not in {'finished', 'confirmed', 'sending', 'expired'}:
        return {'ok': True, 'status': status}
    if not payment_id:
        raise HTTPException(status_code=400, detail='missing payment_id')

    # Verify remotely without a DB lock, then compare again under the order lock.
    if not payment_id.isdecimal() or len(payment_id)>120 or len(order_id)>18:
        raise HTTPException(400, 'invalid identifiers')
    oid = int(order_id)
    async with SessionLocal() as session:
        order = await session.get(Order, oid)
        if not order or not order.payment_method.startswith('crypto:') or order.external_payment_id != payment_id:
            raise HTTPException(400, 'payment_id mismatch')
        if order.status != 'waiting_crypto' and not (order.status == 'cancelled' and (order.pricing_meta or {}).get('gateway_expired') and status != 'expired'):
            return {'ok': True, 'status': 'already_processed'}
    details = await NowPaymentsService().get_payment(payment_id)
    async with SessionLocal() as session:
        order = await session.get(Order, oid, with_for_update=True)
        if not order or order.external_payment_id != payment_id or not order.payment_method.startswith('crypto:'):
            raise HTTPException(400, 'payment_id mismatch')
        if order.status != 'waiting_crypto' and not (order.status == 'cancelled' and (order.pricing_meta or {}).get('gateway_expired') and status != 'expired'):
            return {'ok': True, 'status': 'already_processed'}
        try:
            NowPaymentsService.validate_payment_details(details, order_id=oid, payment_id=payment_id, amount_irt=order.amount_irt, expired=status == 'expired')
        except ValueError as exc:
            raise HTTPException(409, 'Payment needs reconciliation') from exc
        if status == 'expired':
            from app.services.discount_service import release_order_discount_usage
            if order.receipt_file_id or order.paid_at:
                raise HTTPException(409, 'Payment needs reconciliation')
            await release_order_discount_usage(session, order, 'cancelled')
            order.status = 'cancelled'
            order.pricing_meta = {**(order.pricing_meta or {}), 'gateway_expired': True}
            await session.commit()
            return {'ok': True, 'status': 'expired'}
        if order.status == 'cancelled':
            order.status = 'failed'
            order.pricing_meta = {**order.pricing_meta, 'gateway_late_payment': True, 'work_stage': 'review'}
            await session.commit()
            return {'ok': True, 'status': 'review'}
        from app.services.order_work import queued
        order.status = 'processing'
        order.pricing_meta = queued(order.pricing_meta, verified_gateway='nowpayments')
        await session.commit()
    return {'ok': True, 'status': 'processed'}


from app.api.miniapp_reseller_join import router as miniapp_reseller_join_router
app.include_router(miniapp_reseller_join_router)

from app.api.miniapp_ownership import router as miniapp_ownership_router
app.include_router(miniapp_ownership_router)
