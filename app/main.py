import asyncio
import logging
from datetime import datetime
from aiogram import Bot, Dispatcher
from aiogram import BaseMiddleware
from aiogram.fsm.storage.redis import RedisStorage
from redis.asyncio import Redis
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.executors.asyncio import AsyncIOExecutor
from app.core.config import settings
from app.core.logging import setup_logging
from app.core.security import warn_missing_secrets
from app.database.base import Base
from app.database.session import engine
from app.database import models
from app.jobs.service_alerts import scan_service_alerts, scan_cached_expiry_alerts
from app.jobs.service_cleanup import cleanup_schedule_next_run, scheduled_cleanup_expired_services
from app.jobs.server_sync import sync_all_servers, sync_all_usage
from app.services.pasarguard_panel_meter import sync_panel_payg
from app.jobs.backup_delivery import deliver_scheduled_backup
from app.jobs.monthly_sales_report import deliver_monthly_sales_report
from app.jobs.revenue_cycle_summary import deliver_revenue_cycle_summary
from app.bot.handlers import start
from app.bot.handlers.admin import admin_panel, servers, categories, plans, wallet, settings as admin_settings, resellers as admin_resellers, panel_reseller_sale as admin_panel_sale, pending_receipts, conversion_requests, service_list_removal
from app.bot.handlers.public import account, my_services, tickets, buy, test_account, reseller, private_messages, panel_reseller_sale as public_panel_sale
from app.bot.backup_bot import backup_bot_supervisor
from app.bot.utils import get_ui_message_id
from app.bot.error_reporting import report_bot_error, show_generic_error
from app.bot.keyboards.common import get_user_button
from app.bot.custom_texts import CustomizableBot
from app.bot.ui_navigation import UnifiedUiMiddleware, configure_ui_storage
from app.xui.client import XUIClient
from app.services.telegram_polling import run_guarded_polling
from app.services.telegram_connection import (
    get_connection_config, prepare_runtime_connection, build_telegram_session,
    connection_revision_watcher,
)


class UserSafeErrorMiddleware(BaseMiddleware):
    """Never expose technical exceptions to end users.

    Technical traces are sent to the configured diagnostics destination.
    Users receive a fixed support message.
    """

    async def __call__(self, handler, event, data):
        try:
            return await handler(event, data)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            bot = data.get('bot') if isinstance(data, dict) else None
            try:
                await report_bot_error(bot, exc, context='Unhandled bot handler exception', event=event)
            except Exception:
                logging.getLogger(__name__).exception('Failed to report unhandled bot exception')
            try:
                await show_generic_error(event)
            except Exception:
                logging.getLogger(__name__).exception('Failed to show generic bot error')
            return None


class UserButtonAccessMiddleware(BaseMiddleware):
    """Block callbacks from old messages after an admin disables a user button."""

    CALLBACK_TO_SETTING = {
        'menu:buy': 'buy',
        'menu:my_services': 'my_services',
        'menu:account': 'account',
        'menu:test_account': 'test_account',
        'menu:tickets': 'tickets',
        'menu:referral': 'referral',
        'menu:query': 'query',
        'menu:tutorials': 'tutorials',
        'menu:rules': 'rules',
        'menu:admin': 'admin',
        'menu:convert': 'convert',
        'wallet:topup': 'wallet_topup',
    }

    async def __call__(self, handler, event, data):
        callback_data = str(getattr(event, 'data', '') or '')
        setting_name = self.CALLBACK_TO_SETTING.get(callback_data)
        if setting_name:
            _, enabled = await get_user_button(setting_name)
            if not enabled:
                try:
                    await event.answer('این بخش در حال حاضر توسط مدیریت غیرفعال شده است.', show_alert=True)
                except Exception:
                    pass
                return None
        return await handler(event, data)


class FreshCallbackOnlyMiddleware(BaseMiddleware):
    """Ignore inline buttons from old bot messages.

    Approval/receipt callbacks are allowed because they live on admin notification
    messages, not on the user's current UI page.
    """
    ALLOWED_PREFIXES = (
        # Home must work from every old document/photo/service message.
        # These callbacks deliberately open a fresh main-menu message and should
        # never be blocked by the stale-message guard.
        'restart:start',
        'report:home',  # Legacy persistent reports also open a fresh, gated menu.
        'rcmsg:', 'rcresolve:',  # Opaque case links are re-authorized by the receipt router.
        'receipt_exit:', 'pgadmin:confirm_reject:',
        'rjoin:', 'paygwallet:review:', 'order:approve:', 'order:node_review:', 'order:reject:', 'pending_receipts:', 'work:', 'receipt_archive:', 'receipt_restore:',
        'wallet_topup:approve:', 'wallet_topup:reject:',
        'resadmin:access_approve:', 'resadmin:access_reject:', 'resadmin:access_payg:', 'resadmin:aw',
        'resadmin:req_approve:', 'resadmin:req_reject:', 'resadmin:req:',
        'pgadmin:approve:', 'pgadmin:reject:', 'pgadmin:deliver:', 'pgadmin:cancelreview:', 'pgadmin:order:', 'pgadmin:probe:',
        # Renewal reminders are proactive bot messages, not the user's current UI page.
        'svc:renew_menu:', 'reseller:renew:',
        # Private-message conversation controls are attached to proactive messages
        # and must work even when another menu message is the chat's active UI.
        'private_chat:', 'private_admin:',
        # Ticket controls are attached to proactive support notifications and
        # ticket history pages. Handlers perform their own admin/ownership checks,
        # so these callbacks must not be discarded as stale UI messages.
        'ticket:', 'ticket_user:', 'ticket_admin:', 'menu:tickets',
        # Purchased-panel action keyboards are persistent and have per-order
        # ownership validation inside each handler.
        'pgsale:shop', 'pgsale:topup:', 'pgsale:panel:', 'pgsale:panels', 'pgsale:password:',
        'pgsale:changepass:', 'pgsale:refresh:', 'pgsale:disable:',
        'pgsale:enable:',
    )

    async def __call__(self, handler, event, data):
        try:
            callback_data = event.data or ''
            if callback_data.startswith(self.ALLOWED_PREFIXES):
                return await handler(event, data)
            message = getattr(event, 'message', None)
            if message:
                active_mid = get_ui_message_id(message.chat.id)
                if active_mid and int(active_mid) != int(message.message_id):
                    try:
                        await event.answer('این پیام قدیمی است. لطفاً /start را بزنید تا ربات برای شما پیام جدید ارسال کند.', show_alert=False, cache_time=8)
                    except Exception:
                        pass
                    try:
                        await message.edit_reply_markup(reply_markup=None)
                    except Exception:
                        pass
                    return None
        except Exception:
            pass
        return await handler(event, data)


async def create_tables():
    logger = logging.getLogger(__name__)

    async def safe_upgrade(conn, sql: str) -> None:
        try:
            async with conn.begin_nested():
                await conn.exec_driver_sql(sql)
        except Exception as exc:
            # SQLite/PostgreSQL differ on a few ALTER syntaxes; keep startup alive but log the reason.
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
        # Safe lightweight upgrades for older installed versions.
        upgrades = [
            'ALTER TABLE orders ADD COLUMN IF NOT EXISTS checkout_key VARCHAR(64)',
            'CREATE UNIQUE INDEX IF NOT EXISTS ix_orders_checkout_key ON orders (checkout_key)',
            "ALTER TABLE reseller_accounts ADD COLUMN IF NOT EXISTS billing_mode VARCHAR(16) DEFAULT 'volume'",
            'ALTER TABLE reseller_accounts ADD COLUMN IF NOT EXISTS wallet_balance_irt BIGINT DEFAULT 0',
            'ALTER TABLE reseller_accounts ADD COLUMN IF NOT EXISTS billing_last_run_at TIMESTAMP NULL',
            'ALTER TABLE client_services ADD COLUMN IF NOT EXISTS reseller_reserved_used_baseline BIGINT DEFAULT 0',
            'ALTER TABLE server_categories ADD COLUMN IF NOT EXISTS server_id INTEGER',
            "ALTER TABLE server_categories ADD COLUMN IF NOT EXISTS server_ids JSON DEFAULT '[]'",
            'ALTER TABLE server_categories ADD COLUMN IF NOT EXISTS is_active BOOLEAN DEFAULT TRUE',
            'ALTER TABLE payment_cards ADD COLUMN IF NOT EXISTS server_id INTEGER',
            'ALTER TABLE payment_cards ADD COLUMN IF NOT EXISTS reviewer_telegram_id BIGINT',
            'ALTER TABLE client_services ADD COLUMN IF NOT EXISTS notify_20m_sent BOOLEAN DEFAULT FALSE',
            'ALTER TABLE client_services ADD COLUMN IF NOT EXISTS disabled_at TIMESTAMP NULL',
            'ALTER TABLE client_services ADD COLUMN IF NOT EXISTS disabled_reason VARCHAR(32)',
            'ALTER TABLE client_services ADD COLUMN IF NOT EXISTS disabled_notify_count INTEGER DEFAULT 0',
            'ALTER TABLE client_services ADD COLUMN IF NOT EXISTS disabled_last_notified_at TIMESTAMP NULL',
            'ALTER TABLE client_services ADD COLUMN IF NOT EXISTS reseller_id INTEGER NULL',
            'ALTER TABLE client_services ADD COLUMN IF NOT EXISTS reseller_reserved_bytes BIGINT DEFAULT 0',
            'ALTER TABLE client_services ADD COLUMN IF NOT EXISTS reseller_lifetime_used_bytes BIGINT DEFAULT 0',
            'ALTER TABLE client_services ADD COLUMN IF NOT EXISTS reseller_cycle_lifetime_baseline BIGINT',
            'ALTER TABLE client_services ADD COLUMN IF NOT EXISTS reseller_cycle_settled BOOLEAN NOT NULL DEFAULT FALSE',
            "WITH marker AS (INSERT INTO settings(key, value) VALUES ('reseller_inventory_model_v114_applied', '1') ON CONFLICT (key) DO NOTHING RETURNING key) UPDATE reseller_accounts SET total_bytes = GREATEST(COALESCE(total_bytes, 0) - COALESCE(reserved_bytes, 0), 0) WHERE EXISTS (SELECT 1 FROM marker)",
            "ALTER TABLE reseller_accounts ADD COLUMN IF NOT EXISTS inbound_mode VARCHAR(16) DEFAULT 'automatic'",
            "ALTER TABLE reseller_accounts ADD COLUMN IF NOT EXISTS inbound_ids JSON DEFAULT '[]'",
            "ALTER TABLE reseller_accounts ADD COLUMN IF NOT EXISTS allowed_server_ids JSON DEFAULT '[]'",
            "ALTER TABLE reseller_accounts ADD COLUMN IF NOT EXISTS inbound_policies JSON DEFAULT '{}'",
            "UPDATE reseller_accounts SET allowed_server_ids = '[]' WHERE allowed_server_ids IS NULL",
            "ALTER TABLE reseller_accounts ADD COLUMN IF NOT EXISTS group_name VARCHAR(150) DEFAULT ''",
            "UPDATE reseller_accounts SET group_name = '' WHERE group_name IS NULL",
            "UPDATE reseller_accounts SET inbound_mode = 'automatic' WHERE inbound_mode IS NULL OR inbound_mode NOT IN ('automatic', 'manual')",
            "UPDATE reseller_accounts SET inbound_ids = '[]' WHERE inbound_ids IS NULL",
            'ALTER TABLE client_services ADD COLUMN IF NOT EXISTS notify_2h_sent BOOLEAN DEFAULT FALSE',
            'ALTER TABLE client_services ADD COLUMN IF NOT EXISTS notify_24h_sent BOOLEAN DEFAULT FALSE',
            'ALTER TABLE client_services ADD COLUMN IF NOT EXISTS notify_100mb_sent BOOLEAN DEFAULT FALSE',
            'ALTER TABLE client_services ADD COLUMN IF NOT EXISTS notify_1gb_sent BOOLEAN DEFAULT FALSE',
            'ALTER TABLE client_services ADD COLUMN IF NOT EXISTS traffic_baseline_bytes BIGINT DEFAULT 0',
            'ALTER TABLE client_services ADD COLUMN IF NOT EXISTS purchase_category_id INTEGER NULL',
            'UPDATE client_services cs SET purchase_category_id = p.category_id FROM plans p WHERE cs.plan_id = p.id AND cs.purchase_category_id IS NULL AND p.category_id IS NOT NULL',
            'ALTER TABLE client_services DROP CONSTRAINT IF EXISTS client_services_purchase_category_id_fkey',
            'ALTER TABLE client_services ADD CONSTRAINT client_services_purchase_category_id_fkey FOREIGN KEY (purchase_category_id) REFERENCES server_categories(id) ON DELETE SET NULL',
            'ALTER TABLE client_services ADD COLUMN IF NOT EXISTS xui_uuid VARCHAR(80)',
            'ALTER TABLE plans ADD COLUMN IF NOT EXISTS is_unlimited BOOLEAN DEFAULT FALSE',
            'ALTER TABLE plans ADD COLUMN IF NOT EXISTS hwid_limit INTEGER DEFAULT 0',
            'UPDATE plans SET is_unlimited = TRUE WHERE COALESCE(volume_gb, 0) <= 0',
            'ALTER TABLE servers ADD COLUMN IF NOT EXISTS subscription_url TEXT',
            "ALTER TABLE servers ADD COLUMN IF NOT EXISTS display_name VARCHAR(150)",
            "ALTER TABLE servers ADD COLUMN IF NOT EXISTS profile VARCHAR(32) DEFAULT '3x-ui'",
            "ALTER TABLE payment_cards ADD COLUMN IF NOT EXISTS scopes JSON DEFAULT '[]'",
            'ALTER TABLE client_services ALTER COLUMN server_id DROP NOT NULL',
            'ALTER TABLE plans ALTER COLUMN server_id DROP NOT NULL',
            'ALTER TABLE plans ALTER COLUMN category_id DROP NOT NULL',
            'ALTER TABLE plans DROP CONSTRAINT IF EXISTS plans_category_id_fkey',
            'ALTER TABLE plans ADD CONSTRAINT plans_category_id_fkey FOREIGN KEY (category_id) REFERENCES server_categories(id) ON DELETE SET NULL',
            'ALTER TABLE plans DROP CONSTRAINT IF EXISTS plans_server_id_fkey',
            'ALTER TABLE plans ADD CONSTRAINT plans_server_id_fkey FOREIGN KEY (server_id) REFERENCES servers(id) ON DELETE SET NULL',
            'ALTER TABLE client_services DROP CONSTRAINT IF EXISTS client_services_server_id_fkey',
            'ALTER TABLE client_services ADD CONSTRAINT client_services_server_id_fkey FOREIGN KEY (server_id) REFERENCES servers(id) ON DELETE SET NULL',
            'ALTER TABLE server_categories DROP CONSTRAINT IF EXISTS server_categories_server_id_fkey',
            'ALTER TABLE server_categories ADD CONSTRAINT server_categories_server_id_fkey FOREIGN KEY (server_id) REFERENCES servers(id) ON DELETE SET NULL',
            'ALTER TABLE payment_cards DROP CONSTRAINT IF EXISTS payment_cards_server_id_fkey',
            'ALTER TABLE payment_cards ADD CONSTRAINT payment_cards_server_id_fkey FOREIGN KEY (server_id) REFERENCES servers(id) ON DELETE SET NULL',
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
            'ALTER TABLE reseller_topup_requests ADD COLUMN IF NOT EXISTS rejection_reason TEXT',
            'ALTER TABLE reseller_topup_requests ADD COLUMN IF NOT EXISTS rejected_by BIGINT',
            'ALTER TABLE reseller_topup_requests ADD COLUMN IF NOT EXISTS rejected_at TIMESTAMP',
            'UPDATE client_services SET reseller_lifetime_used_bytes = COALESCE(NULLIF(reseller_lifetime_used_bytes, 0), used_bytes, 0) WHERE reseller_id IS NOT NULL',
            'ALTER TABLE users ADD COLUMN IF NOT EXISTS wallet_openvpn_balance BIGINT DEFAULT 0',
            'ALTER TABLE users ADD COLUMN IF NOT EXISTS wallet_v2ray_balance BIGINT DEFAULT 0',
            'ALTER TABLE users ADD COLUMN IF NOT EXISTS referral_code VARCHAR(64)',
            'CREATE UNIQUE INDEX IF NOT EXISTS ix_users_referral_code ON users(referral_code)',
            'ALTER TABLE users ADD COLUMN IF NOT EXISTS referred_by_user_id INTEGER',
            'ALTER TABLE users ADD COLUMN IF NOT EXISTS referral_joined_at TIMESTAMP',
            'ALTER TABLE users DROP CONSTRAINT IF EXISTS users_referred_by_user_id_fkey',
            'ALTER TABLE users ADD CONSTRAINT users_referred_by_user_id_fkey FOREIGN KEY (referred_by_user_id) REFERENCES users(id) ON DELETE SET NULL',
            'ALTER TABLE orders ALTER COLUMN service_id DROP NOT NULL',
            'ALTER TABLE service_deletion_tasks ADD COLUMN IF NOT EXISTS admin_notified_at TIMESTAMP NULL',
            'ALTER TABLE test_account_usages ALTER COLUMN service_id DROP NOT NULL',
            'ALTER TABLE orders DROP CONSTRAINT IF EXISTS orders_service_id_fkey',
            "ALTER TABLE orders ADD CONSTRAINT orders_service_id_fkey FOREIGN KEY (service_id) REFERENCES client_services(id) ON DELETE SET NULL",
            'ALTER TABLE test_account_usages DROP CONSTRAINT IF EXISTS test_account_usages_service_id_fkey',
            "ALTER TABLE test_account_usages ADD CONSTRAINT test_account_usages_service_id_fkey FOREIGN KEY (service_id) REFERENCES client_services(id) ON DELETE SET NULL",
        ]
        for sql in upgrades:
            await safe_upgrade(conn, sql)
        # Remove legacy IP-record / anti-sharing data and columns. Safe-upgrade keeps SQLite/older DBs alive if a DROP is unsupported.
        cleanup_sql = [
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
            'UPDATE plans SET is_unlimited = TRUE WHERE COALESCE(volume_gb, 0) <= 0',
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
        ]
        for sql in cleanup_sql:
            await safe_upgrade(conn, sql)

        # PostgreSQL restores/backups that insert explicit IDs can leave SERIAL/IDENTITY
        # sequences behind MAX(id). When that happens, new /start users fail with
        # duplicate users_pkey even though telegram_id is new. Repair critical sequences
        # on every startup; it is safe and idempotent.
        sequence_repairs = [
            ("users", "id"),
            ("client_services", "id"),
            ("orders", "id"),
            ("reseller_accounts", "id"),
            ("reseller_packages", "id"),
            ("reseller_topup_requests", "id"),
            ("pasarguard_panel_orders", "id"),
            ("pasarguard_panel_meters", "id"),
            ("servers", "id"),
            ("plans", "id"),
            ("payment_cards", "id"),
            ("discount_usages", "id"),
            ("discount_releases", "id"),
            ("service_deletion_tasks", "id"),
            ("service_conversions", "id"),
        ]
        for table_name, column_name in sequence_repairs:
            await safe_upgrade(
                conn,
                f"SELECT setval(pg_get_serial_sequence('{table_name}', '{column_name}'), "
                f"GREATEST(COALESCE((SELECT MAX({column_name}) FROM {table_name}), 0) + 1, 1), false)",
            )

async def main():
    setup_logging()
    warn_missing_secrets()
    from app.services.error_backup import install_error_backup
    install_error_backup()
    await create_tables()
    from app.services.server_migration import upgrade_connections
    await upgrade_connections()
    # Database must stay raw: nothing is inserted by default.
    redis = Redis.from_url(
        settings.REDIS_URL,
        max_connections=max(int(settings.REDIS_MAX_CONNECTIONS or 20), 10),
        health_check_interval=30,
        socket_connect_timeout=3,
        socket_timeout=5,
        retry_on_timeout=True,
    )
    configure_ui_storage(redis)
    connection_config = await get_connection_config(include_secrets=True)
    runtime_connection = await prepare_runtime_connection(connection_config)
    telegram_session = await build_telegram_session(runtime_connection)
    logging.getLogger(__name__).info(
        'Telegram connection mode: %s (%s)',
        runtime_connection.mode, runtime_connection.description,
    )
    bot = CustomizableBot(token=settings.BOT_TOKEN, session=telegram_session)
    install_error_backup(bot)
    from app.bot.miniapp import sync_menu_safely
    dp = Dispatcher(storage=RedisStorage(redis=redis))
    if settings.RECEIPTS_ENABLED:
        from app.receipts.issuer_discovery import RouteInbox
        dp.message.outer_middleware(RouteInbox(redis))
    dp.message.outer_middleware(UnifiedUiMiddleware())
    dp.callback_query.outer_middleware(UnifiedUiMiddleware())
    dp.message.middleware(UserSafeErrorMiddleware())
    dp.callback_query.middleware(UserSafeErrorMiddleware())
    dp.callback_query.middleware(UserButtonAccessMiddleware())
    dp.callback_query.middleware(FreshCallbackOnlyMiddleware())
    from app.bot.handlers.public import reseller_wallet
    from app.bot.handlers import user_content
    from app.bot.handlers.public import convert as conversion_handler
    from app.bot.handlers.public import reseller_join
    from app.bot.module_gate import install_module_gate
    for module,routers in [('resellers',[reseller.router,reseller_join.router,reseller_wallet.router,public_panel_sale.router]),('trials',[test_account.router])]:
        for item in routers:
            install_module_gate(item, module)
    if settings.receipts_enabled:
        from app.receipts.bot import router as receipts_case_router
        dp.include_router(receipts_case_router)
    for r in [
        user_content.router, reseller_wallet.router, conversion_handler.router, start.router,
        admin_panel.router, servers.router, categories.router, plans.router, wallet.router, admin_settings.router, admin_resellers.router, admin_panel_sale.router, pending_receipts.router, conversion_requests.router, service_list_removal.router,
        reseller_join.router, account.router, my_services.router, tickets.router, buy.router, test_account.router, reseller.router, private_messages.router, public_panel_sale.router,
    ]:
        dp.include_router(r)
    scheduler = AsyncIOScheduler(
        timezone=settings.TZ,
        executors={'default': AsyncIOExecutor()},
        job_defaults={'coalesce': True, 'max_instances': 1, 'misfire_grace_time': 60},
    )
    scheduler.add_job(scan_service_alerts, 'interval', minutes=30, args=[bot], id='service_alerts', replace_existing=True)
    # Time reminders use recent verified database values; they never call a panel.
    scheduler.add_job(scan_cached_expiry_alerts, 'interval', minutes=5, args=[bot], id='cached_expiry_alerts', replace_existing=True)
    from app.services.conversion_recovery import sweep_abandoned_conversions
    scheduler.add_job(sweep_abandoned_conversions, 'interval', minutes=1,
                      id='conversion_claim_recovery', replace_existing=True,
                      next_run_time=datetime.now(scheduler.timezone))
    scheduler.add_job(
        scheduled_cleanup_expired_services,
        'interval',
        hours=8,
        args=[bot, scheduler],
        id='service_cleanup',
        replace_existing=True,
        next_run_time=await cleanup_schedule_next_run(),
    )
    scheduler.add_job(sync_all_servers, 'interval', seconds=max(1800, settings.SERVER_SYNC_SECONDS), id='server_auto_sync', replace_existing=True)
    scheduler.add_job(sync_all_usage, 'interval', minutes=45, id='all_provider_usage_sync', replace_existing=True)
    scheduler.add_job(sync_panel_payg, 'interval', minutes=10, args=[bot], id='pasarguard_panel_payg', replace_existing=True, next_run_time=None)
    scheduler.add_job(
        deliver_scheduled_backup,
        'interval',
        minutes=1,
        id='scheduled_backup_delivery',
        replace_existing=True,
        next_run_time=datetime.now(scheduler.timezone),
    )
    scheduler.add_job(
        deliver_monthly_sales_report,
        'interval',
        hours=1,
        id='monthly_sales_report_delivery',
        replace_existing=True,
        next_run_time=datetime.now(scheduler.timezone),
    )
    scheduler.add_job(
        deliver_revenue_cycle_summary,
        'interval',
        minutes=10,
        args=[bot],
        id='revenue_cycle_summary',
        replace_existing=True,
        next_run_time=datetime.now(scheduler.timezone),
    )
    scheduler.add_job(sync_menu_safely, 'interval', minutes=5, args=[bot], id='miniapp_menu', replace_existing=True)
    from app.services.reseller_billing import billing_cycle, reconcile_suspensions
    scheduler.add_job(billing_cycle, 'interval', minutes=10, args=[bot], id='reseller_payg_billing', replace_existing=True, next_run_time=None)
    scheduler.add_job(reconcile_suspensions, 'interval', minutes=10, kwargs={'scheduled': True}, id='reseller_payg_suspension', replace_existing=True, next_run_time=None)
    from app.services.payg_scheduler import reconcile_payg_jobs
    from app.services.pasarguard_panel_meter import sync_volume_panels
    from app.services.panel_wallet_recharge import process_panel_recharges
    scheduler.add_job(sync_volume_panels, 'interval', minutes=60, args=[bot], id='panel_volume_sync', replace_existing=True, next_run_time=None)
    from app.services.order_work import recover_orders, expire_card_drafts
    scheduler.add_job(expire_card_drafts, 'interval', minutes=5, id='expire_card_drafts', replace_existing=True, max_instances=1)
    scheduler.add_job(recover_orders, 'interval', seconds=20, args=[bot], id='recover_orders', replace_existing=True, max_instances=1)
    scheduler.add_job(process_panel_recharges, 'interval', minutes=1, args=[bot], id='panel_recharge_recovery', replace_existing=True)
    scheduler.add_job(reconcile_payg_jobs, 'interval', minutes=1, args=[scheduler], id='payg_job_gate', replace_existing=True)
    await reconcile_payg_jobs(scheduler)
    from app.services.installation_counter import heartbeat
    scheduler.add_job(heartbeat, 'interval', minutes=5, id='anonymous_installation_heartbeat', replace_existing=True, next_run_time=datetime.now(scheduler.timezone))
    from app.services.error_backup import retry_errors
    from app.services.incident_notices import notices
    scheduler.add_job(notices, 'interval', minutes=1, args=[bot], id='incident_notices', max_instances=1)
    scheduler.add_job(retry_errors, 'interval', minutes=1, args=[bot], id='retry_errors', max_instances=1, next_run_time=datetime.now(scheduler.timezone))

    async def track_poll(make_request, bot, method):
        from aiogram.methods import GetUpdates
        import time
        response = await make_request(bot, method)
        if isinstance(method, GetUpdates):
            # Empty polls are also successes. Never retry a Telegram request on telemetry failure.
            try:
                from app.services.incident_notices import record_successful_poll
                record_successful_poll()
                await redis.set('dbot:bot:poll', str(int(time.time())), ex=120)
            except Exception as exc:
                logging.getLogger(__name__).debug('Poll telemetry unavailable (%s)',type(exc).__name__)
        return response

    bot.session.middleware(track_poll)

    async def signal_ready():
        from app.services.web_update import local_manifest
        await redis.set('dbot:bot:ready', str(local_manifest()['build']), ex=90)

    scheduler.add_job(signal_ready, 'interval', seconds=20, id='bot_ready', max_instances=1,
                      next_run_time=datetime.now(scheduler.timezone))
    secondary_stop = asyncio.Event()
    secondary_task = None
    connection_watch_task = None

    async def start_owned_runtime():
        nonlocal secondary_task, connection_watch_task
        # Do not let a duplicate receiver start jobs, change the Telegram menu
        # or delete a webhook before it has obtained the per-bot lease.
        await sync_menu_safely(bot)
        scheduler.start()
        secondary_task = asyncio.create_task(backup_bot_supervisor(secondary_stop, redis))
        connection_watch_task = asyncio.create_task(
            connection_revision_watcher(dp, str(connection_config.get('revision') or ''))
        )

    try:
        await run_guarded_polling(dp, bot, redis, on_owned=start_owned_runtime)
    finally:
        if connection_watch_task is not None:
            connection_watch_task.cancel()
            try:
                await connection_watch_task
            except asyncio.CancelledError:
                pass
            except Exception:
                pass
        secondary_stop.set()
        if secondary_task is not None:
            try:
                await asyncio.wait_for(secondary_task, timeout=10)
            except Exception:
                secondary_task.cancel()
        if scheduler.running:
            scheduler.shutdown(wait=False)
        await bot.session.close()
        await runtime_connection.close()
        try:
            await redis.aclose()
        except AttributeError:
            await redis.close()
        await XUIClient.close_shared_clients()
        await engine.dispose()

if __name__ == '__main__':
    try:
        import uvloop
        uvloop.install()
    except Exception:
        pass
    asyncio.run(main())
