"""Receipts observe existing orders. Live approval and simulation use separate controls."""

from datetime import datetime
from sqlalchemy import BigInteger, Boolean, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base


class ReceiptAccount(Base):
    __tablename__ = 'receipt_lab_accounts'
    card_id: Mapped[int] = mapped_column(ForeignKey('payment_cards.id', ondelete='CASCADE'), primary_key=True)
    suffix: Mapped[str] = mapped_column(String(4))
    source_package: Mapped[str] = mapped_column(String(200))
    source_title: Mapped[str] = mapped_column(String(100))
    mode: Mapped[str] = mapped_column(String(12), default='suggest')
    paused: Mapped[bool] = mapped_column(Boolean, default=True)
    match_seconds: Mapped[int] = mapped_column(Integer, default=60)
    wait_seconds: Mapped[int] = mapped_column(Integer, default=1800)
    ceiling: Mapped[int] = mapped_column(BigInteger, default=0)
    revision: Mapped[int] = mapped_column(Integer, default=0)


class ReceiptPairing(Base):
    __tablename__ = 'receipt_lab_pairings'
    digest: Mapped[str] = mapped_column(String(64), primary_key=True)
    role: Mapped[str] = mapped_column(String(12))
    actor: Mapped[int | None] = mapped_column(BigInteger)
    card_id: Mapped[int | None] = mapped_column(ForeignKey('receipt_lab_accounts.card_id', ondelete='CASCADE'))
    expires_at: Mapped[datetime] = mapped_column(DateTime)
    used_at: Mapped[datetime | None] = mapped_column(DateTime)


class ReceiptCredential(Base):
    __tablename__ = 'receipt_lab_credentials'
    id: Mapped[int] = mapped_column(primary_key=True)
    digest: Mapped[str] = mapped_column(String(64), unique=True)
    role: Mapped[str] = mapped_column(String(12))
    actor: Mapped[int | None] = mapped_column(BigInteger)
    card_id: Mapped[int | None] = mapped_column(ForeignKey('receipt_lab_accounts.card_id', ondelete='CASCADE'))
    expires_at: Mapped[datetime] = mapped_column(DateTime)
    revoked: Mapped[bool] = mapped_column(Boolean, default=False)


class ReceiptObservation(Base):
    __tablename__ = 'receipt_lab_observations'
    order_id: Mapped[int] = mapped_column(ForeignKey('orders.id', ondelete='CASCADE'), primary_key=True)
    card_id: Mapped[int] = mapped_column(ForeignKey('receipt_lab_accounts.card_id', ondelete='CASCADE'), index=True)
    submitted_at: Mapped[datetime] = mapped_column(DateTime, index=True)
    deadline: Mapped[datetime] = mapped_column(DateTime)
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime, index=True)
    file_digest: Mapped[str] = mapped_column(String(64))
    replaced: Mapped[bool] = mapped_column(Boolean, default=False)
    extracted_amount: Mapped[int | None] = mapped_column(BigInteger)
    suffix: Mapped[str | None] = mapped_column(String(4))
    transaction_at: Mapped[datetime | None] = mapped_column(DateTime)
    reference: Mapped[str | None] = mapped_column(String(64))
    state: Mapped[str] = mapped_column(String(24), default='processing')
    reason: Mapped[str] = mapped_column(String(36), default='ocr')
    analyzed: Mapped[bool] = mapped_column(Boolean, default=False)


class ReceiptSignal(Base):
    __tablename__ = 'receipt_lab_signals'
    __table_args__ = (UniqueConstraint('card_id', 'fingerprint'),)
    id: Mapped[int] = mapped_column(primary_key=True)
    card_id: Mapped[int] = mapped_column(ForeignKey('receipt_lab_accounts.card_id', ondelete='CASCADE'), index=True)
    fingerprint: Mapped[str] = mapped_column(String(64))
    amount: Mapped[int] = mapped_column(BigInteger, index=True)
    suffix: Mapped[str] = mapped_column(String(4))
    transaction_at: Mapped[datetime] = mapped_column(DateTime, index=True)
    received_at: Mapped[datetime] = mapped_column(DateTime)
    reference: Mapped[str | None] = mapped_column(String(64))
    conflicting: Mapped[bool] = mapped_column(Boolean, default=False)


class ReceiptEvent(Base):
    __tablename__ = 'receipt_lab_events'
    credential_id: Mapped[int] = mapped_column(ForeignKey('receipt_lab_credentials.id', ondelete='CASCADE'), primary_key=True)
    event_key: Mapped[str] = mapped_column(String(36), primary_key=True)
    signal_id: Mapped[int] = mapped_column(ForeignKey('receipt_lab_signals.id', ondelete='CASCADE'))


class ReceiptCommand(Base):
    __tablename__ = 'receipt_lab_commands'
    order_id: Mapped[int] = mapped_column(ForeignKey('orders.id', ondelete='CASCADE'), primary_key=True)
    signal_id: Mapped[int] = mapped_column(ForeignKey('receipt_lab_signals.id', ondelete='CASCADE'), unique=True)
    created_at: Mapped[datetime] = mapped_column(DateTime)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime)
    state: Mapped[str] = mapped_column(String(16), default='queued')


class ReceiptCase(Base):
    __tablename__ = 'receipt_lab_cases'
    order_id: Mapped[int] = mapped_column(ForeignKey('orders.id', ondelete='CASCADE'), primary_key=True)
    key: Mapped[str] = mapped_column(String(40), unique=True)
    status: Mapped[str] = mapped_column(String(12))
    updated_at: Mapped[datetime] = mapped_column(DateTime)


class ReceiptAudit(Base):
    __tablename__ = 'receipt_lab_audit'
    id: Mapped[int] = mapped_column(primary_key=True)
    order_id: Mapped[int] = mapped_column(ForeignKey('receipt_lab_cases.order_id', ondelete='CASCADE'), index=True)
    actor: Mapped[int] = mapped_column(BigInteger)
    telegram_message_id: Mapped[int | None] = mapped_column(BigInteger)
    action: Mapped[str] = mapped_column(String(20))
    text: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime)


class ReceiptApproval(Base):
    """A deliberate reviewer action, stored before starting service delivery."""
    __tablename__ = 'receipt_approvals'
    order_id: Mapped[int] = mapped_column(ForeignKey('orders.id', ondelete='CASCADE'), primary_key=True)
    credential_id: Mapped[int] = mapped_column(ForeignKey('receipt_lab_credentials.id'))
    actor: Mapped[int] = mapped_column(BigInteger)
    created_at: Mapped[datetime] = mapped_column(DateTime)
    started_at: Mapped[datetime | None] = mapped_column(DateTime)
    receipt_digest: Mapped[str] = mapped_column(String(64))
    amount_irt: Mapped[int] = mapped_column(BigInteger)
    state: Mapped[str] = mapped_column(String(16), index=True, default='queued')


class ReceiptAutoPolicy(Base):
    """Separate additive table: older auto simulation settings never activate live delivery."""
    __tablename__ = 'receipt_auto_policies'
    card_id: Mapped[int] = mapped_column(ForeignKey('receipt_lab_accounts.card_id', ondelete='CASCADE'), primary_key=True)
    primary_kind: Mapped[str] = mapped_column(String(24), default='bank_notification')
    sms_package: Mapped[str] = mapped_column(String(200), default='')
    sms_title: Mapped[str] = mapped_column(String(100), default='')
    enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    exclusive_card: Mapped[bool] = mapped_column(Boolean, default=False)
    configured_at: Mapped[datetime] = mapped_column(DateTime)
    scope: Mapped[str] = mapped_column(String(64), default='')


class ReceiptVerifiedSignal(Base):
    """Binding of allowlisted modern device event to current license and source."""
    __tablename__ = 'receipt_verified_signals'
    signal_id: Mapped[int] = mapped_column(ForeignKey('receipt_lab_signals.id', ondelete='CASCADE'), primary_key=True)
    credential_id: Mapped[int] = mapped_column(ForeignKey('receipt_lab_credentials.id'))
    source_kind: Mapped[str] = mapped_column(String(24))
    source_package: Mapped[str] = mapped_column(String(200))
    source_title: Mapped[str] = mapped_column(String(100))
    scope: Mapped[str] = mapped_column(String(64))
    recorded_at: Mapped[datetime] = mapped_column(DateTime)


class ReceiptAutoClaim(Base):
    """Permanent consumed reference, independent of evidence/order retention."""
    __tablename__ = 'receipt_auto_claims'
    reference: Mapped[str] = mapped_column(String(64), primary_key=True)
    order_id: Mapped[int] = mapped_column(BigInteger, unique=True)
    card_id: Mapped[int] = mapped_column(BigInteger)
    signal_id: Mapped[int] = mapped_column(BigInteger)
    scope: Mapped[str] = mapped_column(String(64))
    configured_at: Mapped[datetime] = mapped_column(DateTime)
    created_at: Mapped[datetime] = mapped_column(DateTime)



class ReceiptEventProof(Base):
    """Exact modern event payload binding, independent of merged bank signal."""
    __tablename__ = 'receipt_event_proofs'
    credential_id: Mapped[int] = mapped_column(ForeignKey('receipt_lab_credentials.id', ondelete='CASCADE'), primary_key=True)
    event_key: Mapped[str] = mapped_column(String(36), primary_key=True)
    signal_id: Mapped[int] = mapped_column(ForeignKey('receipt_lab_signals.id', ondelete='CASCADE'))
    payload_digest: Mapped[str] = mapped_column(String(64))


class ReceiptBankProfile(Base):
    __tablename__ = 'receipt_bank_profile'
    card_id: Mapped[int] = mapped_column(ForeignKey('receipt_lab_accounts.card_id', ondelete='CASCADE'), primary_key=True)
    bank_id: Mapped[str] = mapped_column(String(32))
    destination: Mapped[str] = mapped_column(String(64))


class ReceiptDeviceSources(Base):
    __tablename__ = 'receipt_device_sources'
    credential_id: Mapped[int] = mapped_column(ForeignKey('receipt_lab_credentials.id', ondelete='CASCADE'), primary_key=True)
    data: Mapped[str] = mapped_column(Text, default='[]')


class ReceiptReviewMessage(Base):
    """Private, dedicated Telegram receipt messages, never shared menu pages."""
    __tablename__ = 'receipt_review_messages'
    __table_args__ = (UniqueConstraint('bot_id', 'chat_id', 'message_id'),)
    id: Mapped[int] = mapped_column(primary_key=True)
    order_id: Mapped[int] = mapped_column(ForeignKey('orders.id', ondelete='CASCADE'), index=True)
    bot_id: Mapped[int] = mapped_column(BigInteger)
    chat_id: Mapped[int] = mapped_column(BigInteger)
    message_id: Mapped[int] = mapped_column(BigInteger)
    file_digest: Mapped[str] = mapped_column(String(64))
    is_detail: Mapped[bool] = mapped_column(Boolean, default=False)
    shown: Mapped[str] = mapped_column(String(32))
    due: Mapped[datetime] = mapped_column(DateTime, index=True)
    attempts: Mapped[int] = mapped_column(Integer, default=0)


class LocalReceiptPolicy(Base):
    """Explicit, versioned web consent. Legacy auto flags cannot create it."""
    __tablename__ = 'receipt_local_opt_in_v1'
    card_id: Mapped[int] = mapped_column(ForeignKey('receipt_lab_accounts.card_id', ondelete='CASCADE'), primary_key=True)
    actor: Mapped[int] = mapped_column(BigInteger)
    credential_id: Mapped[int] = mapped_column(Integer)
    channel: Mapped[str] = mapped_column(String(24))
    sources: Mapped[str] = mapped_column(Text)
    destination: Mapped[str] = mapped_column(String(64))
    configured_at: Mapped[datetime] = mapped_column(DateTime)
