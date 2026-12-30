from datetime import datetime
from sqlalchemy import BigInteger, Boolean, DateTime, ForeignKey, Integer, String, Text, Numeric, JSON, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship
from app.database.base import Base

class User(Base):
    __tablename__ = 'users'
    id: Mapped[int] = mapped_column(primary_key=True)
    telegram_id: Mapped[int] = mapped_column(BigInteger, unique=True, index=True)
    username: Mapped[str | None] = mapped_column(String(128), nullable=True)
    full_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    wallet_balance: Mapped[int] = mapped_column(BigInteger, default=0)
    wallet_v2ray_balance: Mapped[int] = mapped_column(BigInteger, default=0)
    wallet_openvpn_balance: Mapped[int] = mapped_column(BigInteger, default=0)
    accepted_rules: Mapped[bool] = mapped_column(Boolean, default=False)
    is_blocked: Mapped[bool] = mapped_column(Boolean, default=False)
    referral_code: Mapped[str | None] = mapped_column(String(64), unique=True, index=True, nullable=True)
    referred_by_user_id: Mapped[int | None] = mapped_column(ForeignKey('users.id', ondelete='SET NULL'), nullable=True)
    referral_joined_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    joined_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

class ServerCategory(Base):
    __tablename__ = 'server_categories'
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    server_id: Mapped[int | None] = mapped_column(ForeignKey('servers.id'), nullable=True)
    server_ids: Mapped[list] = mapped_column(JSON, default=list)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)

class Server(Base):
    __tablename__ = 'servers'
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(150))
    server_type: Mapped[str] = mapped_column(String(32)) # xui, openvpn, pasargad
    panel_url: Mapped[str] = mapped_column(Text)
    subscription_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    username: Mapped[str] = mapped_column(String(255))
    password_encrypted: Mapped[str] = mapped_column(Text)
    category_id: Mapped[int | None] = mapped_column(ForeignKey('server_categories.id'), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    meta: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

class Plan(Base):
    __tablename__ = 'plans'
    id: Mapped[int] = mapped_column(primary_key=True)
    title: Mapped[str] = mapped_column(String(150))
    volume_gb: Mapped[int] = mapped_column(Integer, default=0)
    duration_days: Mapped[int] = mapped_column(Integer, default=0)
    price_irt: Mapped[int] = mapped_column(BigInteger)
    category_id: Mapped[int | None] = mapped_column(ForeignKey('server_categories.id'), nullable=True)
    server_id: Mapped[int | None] = mapped_column(ForeignKey('servers.id'), nullable=True)
    inbound_ids: Mapped[list] = mapped_column(JSON, default=list)
    is_unlimited: Mapped[bool] = mapped_column(Boolean, default=False)
    # Sanaei / 3x-ui v3.8.0 HWID device limit. 0 means unlimited / no HWID cap.
    hwid_limit: Mapped[int] = mapped_column(Integer, default=0)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    meta: Mapped[dict] = mapped_column(JSON, default=dict)

class ServiceConversion(Base):
    """Durable, single-use source claim prevents replaying a quota conversion."""
    __tablename__ = 'service_conversions'
    id: Mapped[int] = mapped_column(primary_key=True)
    source_service_id: Mapped[int] = mapped_column(Integer, unique=True, index=True)
    target_service_id: Mapped[int | None] = mapped_column(ForeignKey('client_services.id', ondelete='SET NULL'), nullable=True)
    user_id: Mapped[int] = mapped_column(ForeignKey('users.id'))
    target_plan_id: Mapped[int] = mapped_column(ForeignKey('plans.id'))
    status: Mapped[str] = mapped_column(String(32), default='reserved')
    source_remaining_bytes: Mapped[int] = mapped_column(BigInteger, default=0)
    target_total_bytes: Mapped[int] = mapped_column(BigInteger, default=0)
    source_rate_irt: Mapped[int] = mapped_column(BigInteger, default=0)
    target_rate_irt: Mapped[int] = mapped_column(BigInteger, default=0)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

class DiscountCode(Base):
    __tablename__ = 'discount_codes'
    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str] = mapped_column(String(80), unique=True)
    discount_type: Mapped[str] = mapped_column(String(16)) # percent, fixed
    value: Mapped[int] = mapped_column(BigInteger)
    max_uses: Mapped[int] = mapped_column(Integer, default=1)
    per_user_limit: Mapped[int] = mapped_column(Integer, default=1)
    allowed_server_ids: Mapped[list] = mapped_column(JSON, default=list)
    allowed_category_ids: Mapped[list] = mapped_column(JSON, default=list)
    allowed_plan_ids: Mapped[list] = mapped_column(JSON, default=list)
    used_count: Mapped[int] = mapped_column(Integer, default=0)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    archived_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

class DiscountUsage(Base):
    __tablename__ = 'discount_usages'
    id: Mapped[int] = mapped_column(primary_key=True)
    discount_id: Mapped[int] = mapped_column(ForeignKey('discount_codes.id', ondelete='CASCADE'))
    user_id: Mapped[int] = mapped_column(ForeignKey('users.id', ondelete='CASCADE'))
    source: Mapped[str] = mapped_column(String(32), default='buy')
    used_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

class DiscountRelease(Base):
    """Preserve the exact reservation when a receipt is rejected or a draft is deleted."""
    __tablename__ = 'discount_releases'
    id: Mapped[int] = mapped_column(primary_key=True)
    discount_id: Mapped[int] = mapped_column(ForeignKey('discount_codes.id'), index=True)
    user_id: Mapped[int] = mapped_column(Integer)
    source: Mapped[str] = mapped_column(String(32))
    used_at: Mapped[datetime] = mapped_column(DateTime)
    order_id: Mapped[int] = mapped_column(Integer)
    amount_irt: Mapped[int] = mapped_column(BigInteger)
    status: Mapped[str] = mapped_column(String(16))


class PaymentCard(Base):
    __tablename__ = 'payment_cards'
    id: Mapped[int] = mapped_column(primary_key=True)
    server_type: Mapped[str] = mapped_column(String(32))
    server_id: Mapped[int | None] = mapped_column(ForeignKey('servers.id'), nullable=True)
    card_number: Mapped[str] = mapped_column(String(32))
    owner_name: Mapped[str] = mapped_column(String(150))
    # Optional per-card receipt reviewer. This enables multi-vendor sales: the
    # card used for a server determines which Telegram account receives and can
    # approve/reject that server's card-to-card receipts.
    reviewer_telegram_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)

class ClientService(Base):
    __tablename__ = 'client_services'
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey('users.id'))
    server_id: Mapped[int | None] = mapped_column(ForeignKey('servers.id'), nullable=True)
    reseller_id: Mapped[int | None] = mapped_column(ForeignKey('reseller_accounts.id', ondelete='SET NULL'), nullable=True)
    reseller_reserved_bytes: Mapped[int] = mapped_column(BigInteger, default=0)
    reseller_reserved_used_baseline: Mapped[int] = mapped_column(BigInteger, default=0, server_default='0')
    reseller_lifetime_used_bytes: Mapped[int] = mapped_column(BigInteger, default=0)
    reseller_cycle_lifetime_baseline: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    reseller_cycle_settled: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    plan_id: Mapped[int | None] = mapped_column(ForeignKey('plans.id'), nullable=True)
    purchase_category_id: Mapped[int | None] = mapped_column(ForeignKey('server_categories.id', ondelete='SET NULL'), nullable=True)
    client_username: Mapped[str] = mapped_column(String(150), index=True)
    xui_email: Mapped[str] = mapped_column(String(150), index=True)
    xui_uuid: Mapped[str | None] = mapped_column(String(80), nullable=True)
    inbound_ids: Mapped[list] = mapped_column(JSON, default=list)
    sub_link: Mapped[str | None] = mapped_column(Text, nullable=True)
    total_bytes: Mapped[int] = mapped_column(BigInteger, default=0)
    used_bytes: Mapped[int] = mapped_column(BigInteger, default=0)
    traffic_baseline_bytes: Mapped[int] = mapped_column(BigInteger, default=0)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    # Local list removal must never disable/delete the upstream client.
    hidden_from_owner: Mapped[bool] = mapped_column(Boolean, default=False, server_default='false')
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    notify_1gb_sent: Mapped[bool] = mapped_column(Boolean, default=False)
    notify_500mb_sent: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    notify_100mb_sent: Mapped[bool] = mapped_column(Boolean, default=False)
    notify_24h_sent: Mapped[bool] = mapped_column(Boolean, default=False)
    notify_2h_sent: Mapped[bool] = mapped_column(Boolean, default=False)
    notify_20m_sent: Mapped[bool] = mapped_column(Boolean, default=False)
    disabled_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    disabled_reason: Mapped[str | None] = mapped_column(String(32), nullable=True)
    disabled_notify_count: Mapped[int] = mapped_column(Integer, default=0)
    disabled_last_notified_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    __table_args__ = (UniqueConstraint('server_id', 'client_username', name='uq_server_client_username'),)


class ServiceDeletionTask(Base):
    """Persistent panel-cleanup queue for locally removed services.

    Panel APIs can be temporarily unreachable (especially MikroTik/OpenVPN).
    The service is removed from the user's lists once the 72-hour grace period
    ends, while this row keeps the minimum identifiers needed to retry the
    upstream deletion without keeping the full service record alive.
    """

    __tablename__ = 'service_deletion_tasks'

    id: Mapped[int] = mapped_column(primary_key=True)
    source_service_id: Mapped[int] = mapped_column(BigInteger, unique=True, index=True)
    user_id: Mapped[int | None] = mapped_column(
        ForeignKey('users.id', ondelete='SET NULL'), nullable=True, index=True
    )
    server_id: Mapped[int | None] = mapped_column(
        ForeignKey('servers.id', ondelete='SET NULL'), nullable=True, index=True
    )
    server_type: Mapped[str] = mapped_column(String(32), default='')
    username: Mapped[str] = mapped_column(String(150), default='')
    identifiers: Mapped[dict] = mapped_column(JSON, default=dict)
    reason: Mapped[str | None] = mapped_column(String(32), nullable=True)
    status: Mapped[str] = mapped_column(String(16), default='pending', index=True)
    attempt_count: Mapped[int] = mapped_column(Integer, default=0)
    next_attempt_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)
    last_attempt_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    notified_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    admin_notified_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)



class ResellerAccount(Base):
    __tablename__ = 'reseller_accounts'
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey('users.id'), unique=True, index=True)
    server_id: Mapped[int | None] = mapped_column(ForeignKey('servers.id'), nullable=True)
    # Explicit per-reseller server allowlist. Empty preserves the legacy single-server setting.
    allowed_server_ids: Mapped[list] = mapped_column(JSON, default=list)
    # {server_id: {mode: automatic|manual, inbound_ids: [...]}}; server-specific restrictions.
    inbound_policies: Mapped[dict] = mapped_column(JSON, default=dict)
    # Per-reseller X-UI inbound policy. Automatic means every currently active
    # inbound on the reseller's server; manual means only inbound_ids below.
    inbound_mode: Mapped[str] = mapped_column(String(16), default='automatic')
    inbound_ids: Mapped[list] = mapped_column(JSON, default=list)
    # A reseller's selected Sanaei client group; empty leaves clients ungrouped.
    billing_mode: Mapped[str] = mapped_column(String(16), default='volume', server_default='volume')
    wallet_balance_irt: Mapped[int] = mapped_column(BigInteger, default=0, server_default='0')
    billing_last_run_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    group_name: Mapped[str] = mapped_column(String(150), default='', server_default='')
    total_bytes: Mapped[int] = mapped_column(BigInteger, default=0)
    used_bytes: Mapped[int] = mapped_column(BigInteger, default=0)
    reserved_bytes: Mapped[int] = mapped_column(BigInteger, default=0)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

class ResellerServiceActivity(Base):
    __tablename__ = 'reseller_service_activities'
    id: Mapped[int] = mapped_column(primary_key=True)
    reseller_id: Mapped[int] = mapped_column(ForeignKey('reseller_accounts.id', ondelete='CASCADE'), index=True)
    service_id: Mapped[int | None] = mapped_column(ForeignKey('client_services.id', ondelete='SET NULL'), nullable=True, index=True)
    server_id: Mapped[int | None] = mapped_column(ForeignKey('servers.id', ondelete='SET NULL'), nullable=True)
    action: Mapped[str] = mapped_column(String(32), index=True)
    event_key: Mapped[str] = mapped_column(String(180), unique=True, index=True)
    username: Mapped[str] = mapped_column(String(150))
    volume_bytes: Mapped[int] = mapped_column(BigInteger, default=0)
    previous_volume_bytes: Mapped[int] = mapped_column(BigInteger, default=0)
    duration_days: Mapped[int] = mapped_column(Integer, default=0)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    meta: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)


class ResellerAccessRequest(Base):
    __tablename__ = 'reseller_access_requests'
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey('users.id'), unique=True, index=True)
    status: Mapped[str] = mapped_column(String(32), default='pending')  # pending, approved, rejected
    reviewed_by: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

class PasarGuardPanelOrder(Base):
    """Card-to-card order for a restricted PasarGuard dashboard login."""
    __tablename__ = 'pasarguard_panel_orders'
    delivery_started: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey('users.id'), index=True)
    server_id: Mapped[int] = mapped_column(ForeignKey('servers.id'), index=True)
    username: Mapped[str] = mapped_column(String(64), index=True)
    password_encrypted: Mapped[str | None] = mapped_column(Text, nullable=True)
    amount_irt: Mapped[int] = mapped_column(BigInteger)
    payg_gb_price_irt: Mapped[int] = mapped_column(BigInteger, default=0)
    payg_hourly_price_irt: Mapped[int] = mapped_column(BigInteger, default=0)
    payg_max_users: Mapped[int] = mapped_column(Integer, default=0)
    card_id: Mapped[int | None] = mapped_column(ForeignKey('payment_cards.id', ondelete='SET NULL'), nullable=True)
    receipt_file_id: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(32), default='pending', index=True)
    admin_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    role_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    reviewed_by: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    rejection_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class ResellerPackage(Base):
    __tablename__ = 'reseller_packages'
    id: Mapped[int] = mapped_column(primary_key=True)
    title: Mapped[str] = mapped_column(String(150))
    server_id: Mapped[int | None] = mapped_column(ForeignKey('servers.id'), nullable=True)
    volume_gb: Mapped[int] = mapped_column(Integer, default=0)
    price_irt: Mapped[int] = mapped_column(BigInteger, default=0)
    reseller_validity_days: Mapped[int] = mapped_column(Integer, default=365)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    meta: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class OpenVPNProfile(Base):
    __tablename__ = 'openvpn_profiles'
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(150))
    server_id: Mapped[int | None] = mapped_column(ForeignKey('servers.id', ondelete='SET NULL'), nullable=True)
    file_name: Mapped[str] = mapped_column(String(255), default='profile.ovpn')
    content: Mapped[str] = mapped_column(Text)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class ResellerBuildConfig(Base):
    __tablename__ = 'reseller_build_configs'
    id: Mapped[int] = mapped_column(primary_key=True)
    server_id: Mapped[int | None] = mapped_column(ForeignKey('servers.id'), nullable=True)
    inbound_ids: Mapped[list] = mapped_column(JSON, default=list)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

class ResellerTopupRequest(Base):
    __tablename__ = 'reseller_topup_requests'
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey('users.id'))
    reseller_id: Mapped[int | None] = mapped_column(ForeignKey('reseller_accounts.id', ondelete='SET NULL'), nullable=True)
    package_id: Mapped[int | None] = mapped_column(ForeignKey('reseller_packages.id'), nullable=True)
    amount_irt: Mapped[int] = mapped_column(BigInteger, default=0)
    volume_bytes: Mapped[int] = mapped_column(BigInteger, default=0)
    receipt_file_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(32), default='pending')
    rejection_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    rejected_by: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    rejected_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

class Order(Base):
    __tablename__ = 'orders'
    paid_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True, index=True)
    payment_intent: Mapped[str | None] = mapped_column(String(64), nullable=True, unique=True, index=True)
    checkout_key: Mapped[str | None] = mapped_column(String(64), nullable=True, unique=True, index=True)
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey('users.id'))
    plan_id: Mapped[int | None] = mapped_column(ForeignKey('plans.id'), nullable=True)
    service_id: Mapped[int | None] = mapped_column(ForeignKey('client_services.id', ondelete='SET NULL'), nullable=True)
    amount_irt: Mapped[int] = mapped_column(BigInteger)
    payment_method: Mapped[str] = mapped_column(String(160))
    status: Mapped[str] = mapped_column(String(32), default='pending')
    receipt_file_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Snapshot the card/reviewer selected at checkout so later card edits or
    # deletion cannot redirect an existing receipt to another vendor.
    payment_card_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    receipt_reviewer_telegram_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    external_payment_id: Mapped[str | None] = mapped_column(String(120), nullable=True, index=True)
    external_invoice_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Immutable pricing snapshot captured when checkout starts. USD-priced plans
    # store the Wallex USDTTMN rate and the converted Toman base amount here.
    pricing_meta: Mapped[dict] = mapped_column(JSON, default=dict)
    rejection_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    rejected_by: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    rejected_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

from sqlalchemy import event, inspect as inspect_model


@event.listens_for(Order, 'before_update')
def stamp_settlement(mapper, connection, order):
    if order.status == 'paid' and order.paid_at is None and inspect_model(order).attrs.status.history.has_changes():
        order.paid_at = datetime.utcnow()


class WalletTransaction(Base):
    __tablename__ = 'wallet_transactions'
    operation_id: Mapped[str | None] = mapped_column(String(96), nullable=True, unique=True, index=True)
    commission_order_id: Mapped[int | None] = mapped_column(Integer, nullable=True, unique=True, index=True)
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey('users.id'))
    amount_irt: Mapped[int] = mapped_column(BigInteger)
    tx_type: Mapped[str] = mapped_column(String(32))
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class Ticket(Base):
    __tablename__ = 'tickets'
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey('users.id'))
    subject: Mapped[str] = mapped_column(String(180))
    status: Mapped[str] = mapped_column(String(32), default='open')
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

class TicketMessage(Base):
    __tablename__ = 'ticket_messages'
    id: Mapped[int] = mapped_column(primary_key=True)
    ticket_id: Mapped[int] = mapped_column(ForeignKey('tickets.id'))
    sender_type: Mapped[str] = mapped_column(String(16))
    message: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

class Setting(Base):
    __tablename__ = 'settings'
    key: Mapped[str] = mapped_column(String(120), primary_key=True)
    value: Mapped[str] = mapped_column(Text)

class TestAccountUsage(Base):
    __tablename__ = 'test_account_usages'
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey('users.id'))
    telegram_id: Mapped[int] = mapped_column(BigInteger, unique=True, index=True)
    service_id: Mapped[int | None] = mapped_column(ForeignKey('client_services.id', ondelete='SET NULL'), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class TestAccountCounter(Base):
    """Persistent, concurrency-safe sequence for readable test client names."""
    __tablename__ = 'test_account_counters'
    id: Mapped[int] = mapped_column(primary_key=True, default=1)
    next_number: Mapped[int] = mapped_column(BigInteger, default=1, nullable=False)


class ServiceUsernameCounter(Base):
    """Global sequence used only when a requested service username is duplicated."""
    __tablename__ = 'service_username_counters'
    id: Mapped[int] = mapped_column(primary_key=True, default=1)
    next_number: Mapped[int] = mapped_column(BigInteger, default=1, nullable=False)


class ResellerUsernameCounter(Base):
    """Independent four-digit sequence for duplicated reseller service names."""
    __tablename__ = 'reseller_username_counters'
    id: Mapped[int] = mapped_column(primary_key=True, default=1)
    next_number: Mapped[int] = mapped_column(BigInteger, default=1, nullable=False)

class PasarGuardPanelMeter(Base):
    """Immutable per-purchase PAYG tariff and durable, idempotent billing checkpoint."""
    __tablename__ = 'pasarguard_panel_meters'
    id: Mapped[int] = mapped_column(primary_key=True)
    order_id: Mapped[int] = mapped_column(ForeignKey('pasarguard_panel_orders.id'), unique=True, index=True)
    gb_price_irt: Mapped[int] = mapped_column(BigInteger, default=0)
    hourly_price_irt: Mapped[int] = mapped_column(BigInteger, default=0)
    max_users: Mapped[int] = mapped_column(Integer, default=0)
    started_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    last_meter_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    # Per-remote-user byte counters, prevents deleted users or reset counters from
    # removing historic charged usage and supports many users on the same panel.
    usage_offsets: Mapped[dict] = mapped_column(JSON, default=dict)
    traffic_bytes: Mapped[int] = mapped_column(BigInteger, default=0)
    billable_seconds: Mapped[int] = mapped_column(BigInteger, default=0)
    billed_traffic_irt: Mapped[int] = mapped_column(BigInteger, default=0)
    billed_hours_irt: Mapped[int] = mapped_column(BigInteger, default=0)
    total_charged_irt: Mapped[int] = mapped_column(BigInteger, default=0)
    suspended: Mapped[bool] = mapped_column(Boolean, default=False)
    # Never re-enable users who were disabled by the reseller intentionally.
    auto_disabled_user_ids: Mapped[list] = mapped_column(JSON, default=list)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)


class MiniAppOperation(Base):
    """Durable idempotency boundary for native Mini App remote/financial actions."""
    __tablename__='miniapp_operations'
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey('users.id'),index=True)
    key: Mapped[str] = mapped_column(String(64),unique=True,index=True)
    kind: Mapped[str] = mapped_column(String(40))
    status: Mapped[str] = mapped_column(String(32),default='queued',index=True)
    payload: Mapped[dict] = mapped_column(JSON,default=dict)
    result: Mapped[dict] = mapped_column(JSON,default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime,default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime,default=datetime.utcnow)


class ErrorRetry(Base):
    """Bounded diagnostic summaries only. Never persist messages, credentials or tracebacks."""
    __tablename__ = 'error_delivery_retry'
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    summary: Mapped[str] = mapped_column(String(250))
    due: Mapped[datetime] = mapped_column(DateTime, index=True)
    expires: Mapped[datetime] = mapped_column(DateTime, index=True)
    attempts: Mapped[int] = mapped_column(Integer, default=0)


class ErrorIncident(Base):
    """Encrypted, sanitized evidence. Keep the old retry table compatible with upgrades."""
    __tablename__ = 'error_incidents'
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    ref: Mapped[str] = mapped_column(String(12), unique=True)
    code: Mapped[int] = mapped_column(Integer, index=True)
    level: Mapped[int] = mapped_column(Integer)
    title: Mapped[str] = mapped_column(String(120))
    lookup: Mapped[str] = mapped_column(String(200))
    fingerprint: Mapped[str] = mapped_column(String(64), index=True)
    payload: Mapped[str] = mapped_column(Text, deferred=True)
    created: Mapped[datetime] = mapped_column(DateTime, index=True)
    updated: Mapped[datetime] = mapped_column(DateTime, index=True)
    expires: Mapped[datetime] = mapped_column(DateTime, index=True)
    resolved: Mapped[datetime | None] = mapped_column(DateTime)
    occurrences: Mapped[int] = mapped_column(Integer, default=1)
    delivery: Mapped[str] = mapped_column(String(24), default='pending')
    message_id: Mapped[int | None] = mapped_column(BigInteger)
    notified: Mapped[int] = mapped_column(Integer, default=0)
    next_notice: Mapped[datetime] = mapped_column(DateTime)
    closed_notice: Mapped[bool] = mapped_column(Boolean, default=False)
