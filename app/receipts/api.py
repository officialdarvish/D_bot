"""HTTPS API for paired D BOT receipt devices."""

import asyncio
import json
from . import bank_sources as banks
from .models import ReceiptBankProfile, ReceiptDeviceSources
from datetime import datetime, time, timedelta, timezone
from hashlib import sha256
import re
import secrets
from uuid import UUID
from zoneinfo import ZoneInfo
from typing import Literal

from fastapi import Depends, FastAPI, Header, HTTPException, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import case as sql_case, func, or_, select, update

from app.core.config import settings
from app.database.models import Order, PaymentCard
from app.database.session import SessionLocal
from app.utils.jalali import fa_date
from .imaging import get_receipt_image
from .license_client import licensed_origin, require_active
from .matching import FUTURE_GRACE, KEEP, direct_card, ingest_signal, lock_account, now_utc, reconcile, reused_receipt
from .models import ReceiptAccount, ReceiptApproval, ReceiptAudit, ReceiptAutoPolicy, ReceiptCase, ReceiptCommand, ReceiptCredential, ReceiptEvent, ReceiptObservation, ReceiptPairing, ReceiptSignal, ReceiptVerifiedSignal
from .device_proof import pairing_lock, verify, record_nonce
from .automatic import source_matches
from .parse import normalize, utc_naive

api = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
def panel_zone() -> ZoneInfo:
    return ZoneInfo(settings.TZ)


def digest(value: str) -> str:
    return sha256(value.encode()).hexdigest()


def access_digest(value: str, scope: str) -> str:
    return digest('receipts-v1:' + scope + ':' + value)


@api.middleware('http')
async def guard(request, call_next):
    if not settings.receipts_enabled:
        response = JSONResponse({'detail': 'مدیریت رسید غیرفعال است.'}, status_code=404)
    elif request.url.scheme != 'https':
        response = JSONResponse({'detail': 'اتصال HTTPS لازم است.'}, status_code=400)
    elif settings.RECEIPTS_ENABLED and not licensed_origin(request):
        response = JSONResponse({'detail': 'دامنهٔ پنل مجاز نیست.'}, status_code=403,
                                headers={'X-Receipt-License': 'binding_mismatch'})
    else:
        try:
            request.state.receipt_scope = await require_active()
        except HTTPException as exc:
            response = JSONResponse({'detail': exc.detail}, status_code=exc.status_code, headers=exc.headers)
        else:
            response = await call_next(request)
    response.headers['Cache-Control'] = 'no-store'
    response.headers['X-Content-Type-Options'] = 'nosniff'
    return response


@api.exception_handler(RequestValidationError)
async def safe_validation(_request, _exc):
    return JSONResponse({'detail': 'داده معتبر نیست.'}, status_code=422)


def admin_actor(actor):
    return actor in settings.owner_ids


def can_read(actor, order):
    return actor is not None and (admin_actor(actor) or
        actor in settings.staff_ids and order.receipt_reviewer_telegram_id == actor)


async def credential(request: Request, authorization: str = Header(default='')):
    prefix, _, token = authorization.partition(' ')
    if prefix.lower() != 'bearer' or not re.fullmatch(r'[A-Za-z0-9_-]{43}', token):
        raise HTTPException(401, 'ابتدا دستگاه را متصل کنید.')
    signed = settings.RECEIPTS_ENABLED or 'x-apk-key' in request.headers
    if signed:
        fingerprint, nonce = await verify(request, token)
        token += ':' + fingerprint
    async with SessionLocal() as session:
        key = await session.scalar(select(ReceiptCredential).where(ReceiptCredential.digest == access_digest(token, request.state.receipt_scope)))
        if not key or key.revoked or key.expires_at <= now_utc():
            raise HTTPException(401, 'اعتبار اتصال پایان یافته یا لغو شده است.')
        if key.role == 'review' and key.actor not in settings.staff_ids:
            raise HTTPException(403, 'دسترسی مدیر لغو شده است.')
        if signed:
            session.expunge(key)
            await record_nonce(session, fingerprint, nonce)
        return key


@api.get('/heartbeat')
async def heartbeat(key=Depends(credential)):
    return {'connected': True}


def require_role(key, role):
    if key.role != role:
        raise HTTPException(403, 'این اعتبارنامه برای این عملیات مجاز نیست.')


class StrictBody(BaseModel):
    model_config = ConfigDict(extra='forbid')


class Pair(StrictBody):
    code: str = Field(pattern=r'^[A-Za-z0-9_-]{32}$')


def account_view(account, policy=None, scope=None):
    return {'card_id': account.card_id, 'suffix': account.suffix, 'package': account.source_package,
            'title': account.source_title, 'source_kind': policy.primary_kind if policy else 'bank_notification',
            'sms_package': policy.sms_package if policy else '', 'sms_title': policy.sms_title if policy else '',
            'mode': 'manual' if settings.RECEIPTS_ENABLED and account.mode=='auto' else account.mode, 'paused': account.paused,
            'wait_seconds': account.wait_seconds, 'match_seconds': account.match_seconds, 'ceiling': account.ceiling,
            'live_auto': False}


async def source_state(session, key, change=None):
    account = await lock_account(session, key.card_id)
    active = await session.get(ReceiptCredential, key.id, with_for_update=True, populate_existing=True)
    if not active or active.revoked or active.expires_at <= now_utc() or active.role!='device' or active.card_id!=key.card_id:
        raise HTTPException(401)
    bank = await session.get(ReceiptBankProfile,key.card_id)
    card = await session.get(PaymentCard,key.card_id)
    if not account or not bank or not card or not card.is_active or bank.destination!=digest(
            re.sub(r'[ -]','',normalize(card.card_number))):
        raise HTTPException(409,'Pair this card with a bank first')
    record = await session.get(ReceiptDeviceSources,key.id)
    rows = json.loads(record.data) if record else []
    if change:
        rows = banks.update_sources(rows,change,bank.bank_id,int(active.expires_at.replace(tzinfo=timezone.utc).timestamp()))
        if not record:
            record = ReceiptDeviceSources(credential_id=key.id)
            session.add(record)
        record.data = json.dumps(rows)
    return {**banks.profile(bank.bank_id),'sources':rows,'manual_only':True}


@api.get('/bank-sources')
async def device_sources(key=Depends(credential)):
    require_role(key,'device')
    async with SessionLocal.begin() as session:
        return await source_state(session,key)


@api.post('/bank-sources')
async def edit_sources(body:banks.Change,key=Depends(credential)):
    require_role(key,'device')
    async with SessionLocal.begin() as session:
        return await source_state(session,key,body)


@api.post('/pair')
async def pair(body: Pair, request: Request):
    binding = ''
    if settings.RECEIPTS_ENABLED or 'x-apk-key' in request.headers:
        fingerprint, _ = await verify(request, body.code)
        binding = ':' + fingerprint
    async with SessionLocal.begin() as session:
        await pairing_lock(session)
        instant = now_utc()
        result = await session.execute(update(ReceiptPairing).where(
            ReceiptPairing.digest == access_digest(body.code, request.state.receipt_scope), ReceiptPairing.expires_at > instant,
            ReceiptPairing.used_at.is_(None)
        ).values(used_at=instant).returning(ReceiptPairing))
        pairing = result.scalar_one_or_none()
        if not pairing:
            raise HTTPException(401, 'کد اتصال نامعتبر یا مصرف شده است.')
        acct = await session.get(ReceiptAccount, pairing.card_id) if pairing.card_id else None
        if pairing.role == 'device' and not acct or pairing.role == 'review' and pairing.actor not in settings.staff_ids:
            raise HTTPException(403, 'نقش اتصال دیگر معتبر نیست.')
        token = secrets.token_urlsafe(32)
        session.add(ReceiptCredential(digest=access_digest(token + binding, request.state.receipt_scope), role=pairing.role, actor=pairing.actor,
                                      card_id=pairing.card_id, expires_at=instant + timedelta(days=30)))
        policy = await session.get(ReceiptAutoPolicy, acct.card_id) if acct else None
        info = account_view(acct, policy, request.state.receipt_scope) if acct else None
        bank = await session.get(ReceiptBankProfile,acct.card_id) if acct else None
        if bank:
            card = await session.get(PaymentCard,acct.card_id)
            if not card or not card.is_active or bank.destination!=digest(re.sub(r'[ -]','',normalize(card.card_number))):
                raise HTTPException(409)
            info.update(banks.profile(bank.bank_id),sources=[],manual_only=True,sms_package='',sms_title='')
        return {'token': token, 'role': pairing.role, 'account': info,
                'timezone': settings.TZ, 'live_approval': settings.RECEIPTS_ENABLED, 'project': 'dbot'}


class Signal(StrictBody):
    signing_cert: str = Field(default='',pattern=r'^(?:[a-f0-9]{64})?$')
    event_id: UUID
    kind: Literal['credit']
    source_package: str = Field(min_length=1, max_length=200)
    source_kind: Literal['bank_notification', 'bank_sms'] | None = None
    source_title: str | None = Field(default=None, min_length=1, max_length=100)
    amount_irt: int = Field(strict=True, gt=0, le=10**13)
    suffix: str = Field(pattern=r'^[0-9]{4}$')
    transaction_at: datetime
    reference: str | None = Field(default=None, pattern=r'^[a-f0-9]{64}$')


@api.post('/signals')
async def signals(body: Signal, request: Request, key=Depends(credential)):
    require_role(key, 'device')
    instant = now_utc()
    try:
        transaction_at = utc_naive(body.transaction_at)
    except ValueError:
        raise HTTPException(422, 'منطقه زمانی تراکنش مشخص نیست.')
    if not instant - KEEP <= transaction_at <= instant + FUTURE_GRACE:
        raise HTTPException(422, 'زمان تراکنش معتبر نیست.')
    async with SessionLocal.begin() as session:
        account = await lock_account(session, key.card_id)
        current = await session.get(ReceiptCredential, key.id, with_for_update=True, populate_existing=True)
        if (not current or current.revoked or current.expires_at <= now_utc()
                or current.role != 'device' or current.card_id != key.card_id):
            raise HTTPException(401, 'اعتبارنامه لغو شده است.')
        card = await session.get(PaymentCard, key.card_id)
        policy = await session.get(ReceiptAutoPolicy, key.card_id)
        modern = body.source_kind is not None or body.source_title is not None
        trusted = bool(account and source_matches(account, policy, body.source_kind,
                                                  body.source_package, body.source_title))
        bank = await session.get(ReceiptBankProfile,key.card_id)
        if bank:
            record = await session.get(ReceiptDeviceSources,key.id)
            if (not record or not card or bank.destination!=digest(re.sub(r'[ -]','',normalize(card.card_number)))
                    or not banks.matches(json.loads(record.data),bank.bank_id,body,
                                         int(transaction_at.replace(tzinfo=timezone.utc).timestamp()))):
                raise HTTPException(422,'Unapproved or expired source')
            trusted = False
        if (not account or not card or not card.is_active or body.suffix != account.suffix
                or (modern and not trusted and not bank) or (not modern and body.source_package != account.source_package)
                or re.sub(r'[^0-9]', '', normalize(card.card_number))[-4:] != body.suffix):
            raise HTTPException(403, 'این اعلان به حساب متصل مربوط نیست.')
        try:
            fresh = await ingest_signal(session, key, account, body, transaction_at, instant,
                                        trusted_scope=request.state.receipt_scope if trusted else None,
                                        reviewed=bool(bank))
        except ValueError:
            raise HTTPException(409, 'شناسه رویداد قبلاً با داده دیگری ثبت شده است.')
        # Legacy events remain usable for suggestions, never for live automatic
        # delivery. A replay cannot retroactively make an old event trusted.
        if trusted and fresh and body.reference:
            event = await session.get(ReceiptEvent, (key.id, str(body.event_id)))
            signal = await session.get(ReceiptSignal, event.signal_id)
            if signal and not signal.conflicting:
                session.add(ReceiptVerifiedSignal(
                    signal_id=signal.id, credential_id=key.id, source_kind=body.source_kind,
                    source_package=body.source_package, source_title=body.source_title,
                    scope=request.state.receipt_scope, recorded_at=instant,
                ))
    return {'accepted': True, 'new': fresh}


def scoped(actor):
    return True if admin_actor(actor) else Order.receipt_reviewer_telegram_id == actor


def local_stamp(value):
    if value is None:
        return None
    local = value.replace(tzinfo=timezone.utc).astimezone(panel_zone())
    return f'{fa_date(local)} {local:%H:%M}'


def bank_label(bank_id):
    # Display only an explicitly configured bank, never infer from a partial PAN.
    bank = banks.BANKS.get(bank_id)
    return {'bank_id': bank_id, 'bank_fa': bank['fa']} if bank else {}


def summary(order, item, case, command, approval_state=None, bank_id=None):
    if order.status == 'paid':
        status = 'confirmed'
    elif order.status == 'rejected':
        status = 'rejected'
    elif approval_state == 'attention':
        status = 'review'
    elif order.status == 'processing':
        status = 'delivering'
    elif order.status == 'failed' or case and case.status == 'open':
        status = 'review'
    else:
        status = item.state
    reason = 'case' if case and case.status == 'open' else item.reason
    if approval_state == 'attention' and order.status != 'paid':
        reason = 'delivery_unknown'
    return {**bank_label(bank_id), 'id': order.id, 'amount': order.amount_irt, 'status': status, 'reason': reason,
            'submitted': local_stamp(item.submitted_at), 'transaction': local_stamp(item.transaction_at),
            'confirmed_at': local_stamp(item.confirmed_at),
            'simulated_at': local_stamp(command.completed_at) if command else None,
            'case_status': case.status if case else None}


@api.get('/orders')
async def orders(today: bool = True, status: Literal['confirmed', 'suggested', 'simulated', 'review', 'waiting', 'processing', 'queued', 'delivering', 'rejected'] | None = None,
                 order_id: int | None = None, offset: int = 0, key=Depends(credential)):
    require_role(key, 'review')
    instant = now_utc()
    local_day = instant.replace(tzinfo=timezone.utc).astimezone(panel_zone()).date()
    midnight = utc_naive(datetime.combine(local_day, time.min, panel_zone()))
    state_col = sql_case((Order.status == 'paid', 'confirmed'), (Order.status == 'rejected', 'rejected'),
                         (ReceiptApproval.state == 'attention', 'review'),
                         (Order.status == 'processing', 'delivering'), (Order.status == 'failed', 'review'),
                         (ReceiptCase.status == 'open', 'review'), else_=ReceiptObservation.state)
    async with SessionLocal() as session:
        statement = (select(Order, ReceiptObservation, ReceiptCase, ReceiptCommand, ReceiptApproval.state, ReceiptBankProfile.bank_id)
                     .join(ReceiptObservation, ReceiptObservation.order_id == Order.id)
                     .outerjoin(ReceiptBankProfile, ReceiptBankProfile.card_id == ReceiptObservation.card_id)
                     .outerjoin(ReceiptApproval, ReceiptApproval.order_id == Order.id)
                     .outerjoin(ReceiptCase, ReceiptCase.order_id == Order.id)
                     .outerjoin(ReceiptCommand, ReceiptCommand.order_id == Order.id)
                     .where(scoped(key.actor), ReceiptObservation.submitted_at >= instant - KEEP))
        if today:
            statement = statement.where(or_(ReceiptObservation.submitted_at >= midnight,
                                           ReceiptObservation.confirmed_at >= midnight,
                                           ReceiptCommand.completed_at >= midnight))
        if order_id is not None:
            statement = statement.where(Order.id == order_id)
        # Scope the full-day chart exactly like the list, before pagination.
        # Only timestamped confirmations belong to the daily amount.
        daily = {}
        if today and not status and order_id is None and offset == 0:
            hourly = [0] * 24
            paid = statement.with_only_columns(ReceiptObservation.confirmed_at, Order.amount_irt,
                                               maintain_column_froms=True).where(
                Order.status == 'paid', ReceiptObservation.confirmed_at.between(midnight, instant))
            zone = panel_zone()
            for stamp, amount in await session.execute(paid):
                hourly[stamp.replace(tzinfo=timezone.utc).astimezone(zone).hour] += amount
            daily = {'confirmed_hourly_irt': hourly, 'local_hour': instant.replace(tzinfo=timezone.utc).astimezone(zone).hour}
        counts = {}
        if today:
            totals = statement.with_only_columns(state_col.label('state'), func.count(), maintain_column_froms=True)
            counts = {name: count for name, count in (await session.execute(totals.group_by(state_col))).all()}
        if status == 'review':
            statement = statement.where(or_(state_col == 'review', ReceiptCase.status == 'open'))
        elif status:
            statement = statement.where(state_col == status)
        rows = (await session.execute(statement.order_by(ReceiptObservation.submitted_at.desc())
                 .offset(max(0, min(offset, 10_000))).limit(51))).all()
    return {**daily, 'day': fa_date(local_day), 'timezone': settings.TZ, 'more': len(rows) > 50, 'counts': counts,
            'items': [summary(*row) for row in rows[:50]]}


async def owned(session, oid, actor):
    item = await session.get(ReceiptObservation, oid)
    order = await session.get(Order, oid)
    if not item or not order or not direct_card(order) or not can_read(actor, order) or item.submitted_at < now_utc() - KEEP:
        raise HTTPException(404, 'رسید موجود نیست.')
    return item, order


@api.get('/orders/{oid}')
async def detail(oid: int, key=Depends(credential)):
    require_role(key, 'review')
    async with SessionLocal() as session:
        item, order = await owned(session, oid, key.actor)
        acct = await session.get(ReceiptAccount, item.card_id)
        case = await session.get(ReceiptCase, oid)
        cmd = await session.get(ReceiptCommand, oid)
        signal = await session.get(ReceiptSignal, cmd.signal_id) if cmd else None
        if not signal and item.state == 'suggested' and item.transaction_at:
            window = timedelta(seconds=acct.match_seconds)
            candidates = list(await session.scalars(select(ReceiptSignal).where(
                ReceiptSignal.card_id == acct.card_id, ReceiptSignal.amount == order.amount_irt,
                ReceiptSignal.transaction_at.between(item.transaction_at - window, item.transaction_at + window))))
            signal = candidates[0] if len(candidates) == 1 else None
        bot = settings.RECEIPTS_BOT_USERNAME if settings.RECEIPTS_ENABLED else settings.RECEIPTS_TEST_BOT_USERNAME
        link = f'https://t.me/{bot}?start=rc_{case.key}' if case and re.fullmatch(r'[A-Za-z0-9_]{5,32}', bot) else None
        approval = await session.get(ReceiptApproval, oid)
        profile = await session.get(ReceiptBankProfile, item.card_id)
        return {**summary(order, item, case, cmd, approval.state if approval else None,
                          profile.bank_id if profile else None),
                'approval_state': approval.state if approval else None,
                'buyer_notified': bool((order.pricing_meta or {}).get('buyer_delivery_done')) if approval else None,
                'approval_snapshot': item.file_digest if settings.RECEIPTS_ENABLED and (not approval or approval.state == 'cancelled')
                and order.status == 'waiting_receipt' and order.receipt_file_id
                and not (case and case.status == 'open') else None,
                'suffix': acct.suffix, 'has_image': bool(order.receipt_file_id),
                'receipt': {'amount': item.extracted_amount, 'suffix': item.suffix},
                'signal': {'amount': signal.amount, 'suffix': signal.suffix, 'transaction': local_stamp(signal.transaction_at),
                           'received': local_stamp(signal.received_at)} if signal else None,
                'bot_link': link}


class ApprovalDecision(StrictBody):
    snapshot: str = Field(pattern=r'^[a-f0-9]{64}$')
    amount: int = Field(strict=True, gt=0, le=10**13)


@api.post('/orders/{oid}/approve')
async def approve(oid: int, body: ApprovalDecision, request: Request, key=Depends(credential)):
    require_role(key, 'review')
    if not settings.RECEIPTS_ENABLED:
        raise HTTPException(403, 'تأیید مستقیم در این سرور فعال نیست.')
    instant = now_utc()
    async with SessionLocal.begin() as session:
        item, order = await owned(session, oid, key.actor)
        # Shared with the payment paths. Switching the status and writing the
        # durable handoff occur in one transaction on the original order.
        account = await lock_account(session, item.card_id)
        await session.refresh(order, with_for_update=True)
        await session.refresh(item)
        live_key = await session.get(ReceiptCredential, key.id, with_for_update=True, populate_existing=True)
        if (not live_key or live_key.revoked or live_key.expires_at <= now_utc()
                or live_key.role != 'review' or live_key.actor != key.actor):
            raise HTTPException(401, 'اعتبار اتصال پایان یافته یا لغو شده است.')
        if not can_read(key.actor, order) or not direct_card(order):
            raise HTTPException(404, 'رسید موجود نیست.')
        existing = await session.get(ReceiptApproval, oid)
        if existing and existing.state != 'cancelled':
            return {'state': existing.state}
        case = await session.get(ReceiptCase, oid)
        card = await session.get(PaymentCard, item.card_id)
        if (not account or not card or not card.is_active or order.payment_card_id != item.card_id
                or re.sub(r'[ -]', '', normalize(card.card_number))[-4:] != account.suffix
                or order.status != 'waiting_receipt' or not order.receipt_file_id
                or order.amount_irt != body.amount or item.file_digest != body.snapshot
                or digest(order.receipt_file_id) != body.snapshot or case and case.status == 'open'):
            raise HTTPException(409, 'رسید، مبلغ یا وضعیت سفارش تغییر کرده است. جزئیات را دوباره باز کنید.')
        if await reused_receipt(session, order):
            raise HTTPException(409, 'همین رسید در سفارش دیگری ثبت شده است. بررسی دستی لازم است.',
                                headers={'X-Receipt-Conflict': 'duplicate'})
        changed = await session.execute(update(Order).where(
            Order.id == oid, Order.status == 'waiting_receipt', Order.amount_irt == body.amount,
            Order.receipt_file_id == order.receipt_file_id
        ).values(status='processing', pricing_meta={**(order.pricing_meta or {}),
                  'receipt_processing_started_at': instant.isoformat(), 'receipt_approved_from': 'app',
                  'receipt_approved_by': key.actor, 'receipt_approval_scope': request.state.receipt_scope}))
        if not changed.rowcount:
            raise HTTPException(409, 'وضعیت سفارش تغییر کرده است.')
        if existing:
            existing.credential_id, existing.actor, existing.created_at = key.id, key.actor, instant
            existing.started_at, existing.state = None, 'queued'
            existing.amount_irt, existing.receipt_digest = body.amount, body.snapshot
        else:
            session.add(ReceiptApproval(order_id=oid, credential_id=key.id, actor=key.actor,
                        created_at=instant, amount_irt=body.amount, receipt_digest=body.snapshot))
    return {'state': 'queued'}


@api.get('/orders/{oid}/image')
async def image(oid: int, key=Depends(credential)):
    require_role(key, 'review')
    async with SessionLocal() as session:
        _, order = await owned(session, oid, key.actor)
    if not order.receipt_file_id:
        raise HTTPException(404)
    try:
        payload = await get_receipt_image(order.receipt_file_id)
    except Exception:
        raise HTTPException(503, 'دریافت تصویر در حال حاضر ممکن نیست.')
    return Response(payload, media_type='image/jpeg')


def redact_human_text(value):
    text = normalize(value).strip()
    if re.search(r'رمز|کد\s*(?:تایید|تأیید|ورود)|\b(?:otp|password|pin|cvv2?)\b', text, re.I):
        return ''
    return re.sub(r'(?<!\d)(?:\d[ .–—-]*){11,}\d(?!\d)', '[پوشانده شد]', text)


class Issue(StrictBody):
    reason: str = Field(min_length=3, max_length=500)


@api.post('/orders/{oid}/case')
async def flag(oid: int, body: Issue, key=Depends(credential)):
    require_role(key, 'review')
    instant = now_utc()
    async with SessionLocal.begin() as session:
        item, _ = await owned(session, oid, key.actor)
        await lock_account(session, item.card_id)
        case = await session.get(ReceiptCase, oid)
        if case is None:
            case = ReceiptCase(order_id=oid, key=secrets.token_urlsafe(24), status='open', updated_at=instant)
            session.add(case)
            await session.flush()
        clean = redact_human_text(body.reason)
        if len(clean) < 3:
            raise HTTPException(422, 'دلیل کوتاه است.')
        existing = await session.scalar(select(ReceiptAudit.id).where(
            ReceiptAudit.order_id == oid, ReceiptAudit.actor == key.actor, ReceiptAudit.action == 'flag',
            ReceiptAudit.text == clean).limit(1))
        if case.status != 'open' or existing is None:
            session.add(ReceiptAudit(order_id=oid, actor=key.actor, action='flag', text=clean, created_at=instant))
        case.status, case.updated_at = 'open', instant
    bot = settings.RECEIPTS_BOT_USERNAME if settings.RECEIPTS_ENABLED else settings.RECEIPTS_TEST_BOT_USERNAME
    return {'bot_link': f'https://t.me/{bot}?start=rc_{case.key}' if re.fullmatch(r'[A-Za-z0-9_]{5,32}', bot) else None}


class AccountSettings(StrictBody):
    mode: Literal['manual', 'suggest', 'auto']
    paused: bool
    match_seconds: int = Field(strict=True, ge=0, le=600)
    wait_seconds: int = Field(strict=True, ge=60, le=86400)
    ceiling: int = Field(strict=True, ge=0, le=10**13)


@api.get('/accounts')
async def accounts(request: Request, key=Depends(credential)):
    require_role(key, 'review')
    async with SessionLocal() as session:
        query = select(ReceiptAccount)
        if not admin_actor(key.actor):
            query = query.join(PaymentCard, PaymentCard.id == ReceiptAccount.card_id).where(
                PaymentCard.reviewer_telegram_id == key.actor)
        items = []
        for account in await session.scalars(query):
            policy = await session.get(ReceiptAutoPolicy, account.card_id)
            items.append(account_view(account, policy, request.state.receipt_scope))
        return {'items': items, 'editable': admin_actor(key.actor), 'live_approval': settings.RECEIPTS_ENABLED}


@api.put('/accounts/{card_id}')
async def update_account(card_id: int, body: AccountSettings, request: Request, key=Depends(credential)):
    require_role(key, 'review')
    if not admin_actor(key.actor):
        raise HTTPException(403, 'تنظیمات فقط در اختیار مالک ربات است.')
    async with SessionLocal.begin() as session:
        account = await lock_account(session, card_id)
        if not account:
            raise HTTPException(404)
        if settings.RECEIPTS_ENABLED and body.mode=='auto':
            raise HTTPException(422,'Independent bank confirmation unavailable')
        for name, value in body.model_dump().items():
            setattr(account, name, value)
        await reconcile(session, account, now_utc())
        return account_view(account, await session.get(ReceiptAutoPolicy, card_id), request.state.receipt_scope)


@api.post('/orders/{oid}/reject')
async def reject(oid: int, body: ApprovalDecision, request: Request, key=Depends(credential)):
    require_role(key, 'review')
    if not settings.RECEIPTS_ENABLED:
        raise HTTPException(403, 'تأیید مستقیم در این سرور فعال نیست.')
    instant = now_utc()
    async with SessionLocal.begin() as session:
        item, order = await owned(session, oid, key.actor)
        # Shared with the payment paths. Switching the status and writing the
        # durable handoff occur in one transaction on the original order.
        account = await lock_account(session, item.card_id)
        await session.refresh(order, with_for_update=True)
        await session.refresh(item)
        live_key = await session.get(ReceiptCredential, key.id, with_for_update=True, populate_existing=True)
        if (not live_key or live_key.revoked or live_key.expires_at <= now_utc()
                or live_key.role != 'review' or live_key.actor != key.actor):
            raise HTTPException(401, 'اعتبار اتصال پایان یافته یا لغو شده است.')
        if not can_read(key.actor, order) or not direct_card(order):
            raise HTTPException(404, 'رسید موجود نیست.')
        existing = await session.get(ReceiptApproval, oid)
        if existing and existing.state != 'cancelled':
            raise HTTPException(409, 'تأیید قبلاً ثبت شده است.')
        case = await session.get(ReceiptCase, oid)
        card = await session.get(PaymentCard, item.card_id)
        if (not account or not card or not card.is_active or order.payment_card_id != item.card_id
                or re.sub(r'[ -]', '', normalize(card.card_number))[-4:] != account.suffix
                or order.status != 'waiting_receipt' or not order.receipt_file_id
                or order.amount_irt != body.amount or item.file_digest != body.snapshot
                or digest(order.receipt_file_id) != body.snapshot or case and case.status == 'open'):
            raise HTTPException(409, 'رسید، مبلغ یا وضعیت سفارش تغییر کرده است. جزئیات را دوباره باز کنید.')
        from app.services.discount_service import release_order_discount_usage
        await release_order_discount_usage(session, order, 'rejected')
        order.status = 'rejected'
        order.rejection_reason = 'رسید پرداخت در بررسی مدیر تأیید نشد.'
        order.rejected_by = key.actor
        order.rejected_at = instant
    return {'state': 'rejected'}


@api.get('/changes')
async def watch_orders(request: Request, cursor: str = '', key=Depends(credential)):
    # Return only an opaque change marker. Reading the receipt requires fresh authorization.
    require_role(key, 'review')
    for attempt in range(7):
        async with SessionLocal() as session:
            live = await session.get(ReceiptCredential, key.id)
            if not live or live.revoked or live.expires_at <= now_utc():
                raise HTTPException(401)
            rows = (await session.execute(select(Order.id, Order.status, ReceiptObservation.file_digest,
                ReceiptObservation.state).join(ReceiptObservation, ReceiptObservation.order_id == Order.id)
                .where(scoped(key.actor), ReceiptObservation.submitted_at >= now_utc() - KEEP)
                .order_by(ReceiptObservation.submitted_at.desc(), Order.id.desc()).limit(50))).all()
            marker = digest(repr([tuple(row) for row in rows]))
        if marker != cursor or attempt == 6 or await request.is_disconnected():
            return {'cursor': marker}
        await asyncio.sleep(2)
