"""Owner web-panel controls for the receipt app."""

from .device_proof import pairing_lock
from datetime import timedelta, timezone
import re
import secrets
import json
from . import bank_sources as banks
from .models import ReceiptBankProfile, ReceiptDeviceSources, LocalReceiptPolicy, ReceiptObservation
from typing import Literal
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import JSONResponse
from sqlalchemy import select, update

from app.api.admin_web import _auth_user
from app.core.config import settings
from app.database.models import PaymentCard, Order
from app.database.session import SessionLocal
from .api import access_digest, digest
from .license_client import LicenseFailure, TEXT, activate, activation_configured, panel_domain, require_active, status
from .matching import lock_account, now_utc
from .models import ReceiptAccount, ReceiptAutoPolicy, ReceiptCredential, ReceiptPairing
from .parse import normalize

router = APIRouter(prefix='/admin/api/v2/receipt-app', dependencies=[Depends(_auth_user)])
licence_router = APIRouter(prefix='/admin/api/v2/licence', dependencies=[Depends(_auth_user)])
TEN_MINUTES = timedelta(minutes=10)


def panel_origin(request: Request) -> str:
    origin = request.headers.get('origin') or f'{request.url.scheme}://{request.url.netloc}'
    try:
        parts = urlsplit(origin)
        port = parts.port
    except ValueError:
        raise HTTPException(400, 'Invalid panel origin')
    if (parts.scheme != 'https' or not parts.hostname or parts.username is not None
            or parts.netloc.lower() != request.url.netloc.lower() or parts.path
            or parts.query or parts.fragment or (port is not None and not 1 <= port <= 65535)
            or not re.fullmatch(r'[A-Za-z0-9.\[\]:-]{1,253}', parts.netloc)):
        raise HTTPException(400, 'Open the existing web panel over HTTPS')
    if settings.RECEIPTS_ENABLED:
        try:
            if request.url.scheme != 'https' or port not in (443, None) or parts.hostname != panel_domain():
                raise HTTPException(400, 'Open the licensed HTTPS panel')
        except LicenseFailure as exc:
            raise HTTPException(exc.status_code, TEXT[exc.state]) from exc
    return f'https://{parts.netloc.lower()}'


def no_store(**data):
    return JSONResponse({'ok': True, **data}, headers={'Cache-Control': 'no-store'})


def primary_reviewer():
    # Keep installation order. Never default to a seller by sorting staff IDs.
    return next((uid for uid in settings.owner_ids if uid > 0), None)


@router.get('')
async def config():
    if not settings.receipts_enabled:
        return no_store(enabled=False)
    license_info = await status()
    async with SessionLocal() as session:
        credentials = (await session.scalars(select(ReceiptCredential).where(
            ReceiptCredential.revoked.is_(False), ReceiptCredential.expires_at > now_utc()
        ).order_by(ReceiptCredential.id.desc()).limit(100))).all()
        devices = [{'id': key.id, 'role': key.role, 'actor': key.actor, 'card_id': key.card_id}
                   for key in credentials]
        if license_info.get('state') not in {'test', 'active'}:
            # Revocation must remain available during an issuer outage.
            # Same authenticated reviewer list as /licence for pre-activation selection.
            # No card data or pairing credential is returned here.
            return no_store(enabled=True, default_reviewer=primary_reviewer(), license=license_info, activation_configured=activation_configured(),
                            reviewers=settings.staff_ids if settings.RECEIPTS_ENABLED else [], cards=[], devices=devices)
        cards = (await session.execute(select(PaymentCard, ReceiptAccount).outerjoin(
            ReceiptAccount, ReceiptAccount.card_id == PaymentCard.id
        ).where(PaymentCard.is_active.is_(True)).order_by(PaymentCard.id))).all()
        all_cards = []
        for card, account in cards:
            if not re.fullmatch(r'[0-9]{16}', re.sub(r'[ -]', '', normalize(card.card_number))):
                continue
            policy = await session.get(ReceiptAutoPolicy, card.id) if account else None
            profile = await session.get(ReceiptBankProfile,card.id)
            local = await session.get(LocalReceiptPolicy,card.id)
            latest = (await session.execute(select(ReceiptObservation, Order)
                .join(Order, Order.id == ReceiptObservation.order_id)
                .where(ReceiptObservation.card_id == card.id)
                .order_by(ReceiptObservation.submitted_at.desc()).limit(6))).all()
            sources = []
            for cid,raw in (await session.execute(select(ReceiptCredential.id,ReceiptDeviceSources.data)
                    .join(ReceiptDeviceSources,ReceiptDeviceSources.credential_id==ReceiptCredential.id)
                    .where(ReceiptCredential.card_id==card.id,ReceiptCredential.revoked.is_(False),
                           ReceiptCredential.expires_at>now_utc()))).all():
                sources.extend(dict(item,device=cid) for item in json.loads(raw))
            all_cards.append({'id': card.id,'bank_id':profile.bank_id if profile else '', 'sources':sources, 'name': card.owner_name, 'suffix': card.card_number[-4:],
                              'package': account.source_package if account else '', 'title': account.source_title if account else '',
                              'configured': bool(account), 'primary_kind': policy.primary_kind if policy else 'bank_notification',
                              'sms_package': policy.sms_package if policy else '',
                              'sms_title': policy.sms_title if policy else '',
                              'auto_enabled': bool(local and policy and policy.enabled and account.mode=='auto' and not account.paused),
                              'channel': local.channel if local else 'either',
                              'approved_sources': list(json.loads(local.sources)) if local else [],
                              'recent': [{'id':o.id,'status':o.status,'reason':(o.pricing_meta or {}).get('receipt_match_reason') or x.reason} for x,o in latest],
                              'exclusive_card': bool(policy and policy.exclusive_card),
                              'mode': account.mode if account else 'suggest', 'paused': account.paused if account else True,
                              'match_seconds': account.match_seconds if account else 60,
                              'wait_seconds': account.wait_seconds if account else 1800,
                              'ceiling': account.ceiling if account else 0})
        return no_store(enabled=True, default_reviewer=primary_reviewer(), license=license_info, activation_configured=activation_configured(), reviewers=settings.staff_ids, cards=all_cards, banks=banks.choices(), devices=devices)


@router.post('/license')
async def activate_license(request: Request, code: str = Form()):
    if not settings.RECEIPTS_ENABLED:
        raise HTTPException(404)
    panel_origin(request)
    try:
        result = await activate(code.strip())
    except LicenseFailure as exc:
        raise HTTPException(exc.status_code, TEXT.get(exc.state, TEXT['unavailable'])) from exc
    except (OSError, KeyError, TypeError, ValueError) as exc:
        raise HTTPException(503, TEXT['unavailable']) from exc
    return no_store(license=result)


@licence_router.get('')
async def licence_config(request: Request):
    # Report readiness without disclosing the configured host or issuer.
    # POST handlers independently enforce the origin on every action.
    try:
        panel_origin(request)
        issue = None
    except HTTPException:
        try:
            expected = panel_domain()
            issue = 'host' if request.url.hostname != expected or request.url.port not in (443, None) else 'https'
        except (LicenseFailure, ValueError):
            issue = 'domain'
    configured = activation_configured()
    license_info = await status(panel_details=True)
    paired = []
    names = {}
    if settings.RECEIPTS_ENABLED and license_info.get('state') == 'active':
        async with SessionLocal() as session:
            paired = list(await session.scalars(select(ReceiptCredential.actor).where(
                ReceiptCredential.role == 'review', ReceiptCredential.actor.in_(settings.staff_ids),
                ReceiptCredential.revoked.is_(False), ReceiptCredential.expires_at > now_utc()).distinct()))
            from app.database.models import User
            people = (await session.execute(select(User.telegram_id, User.full_name).where(
                User.telegram_id.in_(settings.staff_ids)))).all()
            names = {str(uid): name[:60] for uid, name in people if name}
    return no_store(reviewer_names=names, owner_reviewers=settings.owner_ids, paired_reviewers=paired, default_reviewer=primary_reviewer(), reviewers=sorted(settings.staff_ids), license=license_info, live_enabled=settings.RECEIPTS_ENABLED,
                    panel_ready=issue is None, panel_issue=issue, activation_configured=configured,
                    issuer_issue=None if configured else ('invalid' if settings.RECEIPTS_LICENSE_URL.strip() else 'missing'),
                    purchase_url='https://t.me/officialdarvish_bot')


@licence_router.post('/activate')
async def licence_activate(request: Request, code: str = Form(max_length=60)):
    # Alias keeps the old panel/receipt route intact and shares the same auth,
    # HTTPS host proof and Ed25519 verification. No independent trust path.
    return await activate_license(request, code)


@router.post('/tokens')
async def issue_token(request: Request, role: Literal['review', 'device'] = Form(),
                      reviewer_id: int = Form(0), card_id: int = Form(0),
                      bank_id: str = Form('',max_length=32), source_package: str = Form('', max_length=200), source_title: str = Form('', max_length=100)):
    if not settings.receipts_enabled:
        raise HTTPException(404)
    origin = panel_origin(request)
    scope = await require_active()
    instant = now_utc()
    async with SessionLocal.begin() as session:
        await pairing_lock(session)
        actor = None
        if role == 'review':
            actor = reviewer_id
            card_id = None
            if actor not in settings.staff_ids:
                raise HTTPException(422, 'Select an authorized Telegram reviewer')
        else:
            card = await session.get(PaymentCard, card_id, with_for_update=True)
            digits = re.sub(r'[ -]', '', normalize(card.card_number)) if card else ''
            if not card or not card.is_active or not re.fullmatch(r'[0-9]{16}', digits):
                raise HTTPException(422, 'Select an active bank card')
            package, title = source_package.strip(), source_title.strip()
            if bank_id:
                if bank_id not in banks.BANKS or package or title:
                    raise HTTPException(422,'Invalid bank')
            elif not re.fullmatch(r'[A-Za-z0-9_]+(?:\.[A-Za-z0-9_]+)+',package) or not title or any(c in title for c in '*?'):
                raise HTTPException(422,'Select a bank')
            profile = await session.get(ReceiptBankProfile,card_id)
            if profile and (profile.bank_id!=bank_id or profile.destination!=digest(digits)):
                if await session.scalar(select(ReceiptCredential.id).where(ReceiptCredential.card_id==card_id,
                        ReceiptCredential.revoked.is_(False),ReceiptCredential.expires_at>instant)):
                    raise HTTPException(409,'Revoke the old device before changing the bank')
                if not bank_id:
                    raise HTTPException(422,'Select a bank')
                profile.bank_id,profile.destination = bank_id,digest(digits)
            account = await session.get(ReceiptAccount, card_id)
            source = (digits[-4:], package, title)
            if not account:
                session.add(ReceiptAccount(card_id=card_id, suffix=source[0], source_package=package, source_title=title))
                await session.flush()
            elif source != (account.suffix, account.source_package, account.source_title):
                if bank_id and await session.scalar(select(ReceiptCredential.id).where(
                        ReceiptCredential.card_id==card_id,ReceiptCredential.revoked.is_(False),ReceiptCredential.expires_at>instant)):
                    raise HTTPException(409,'Revoke the old device before changing the bank')
                account = await lock_account(session, card_id)
                account.suffix, account.source_package, account.source_title = source
                policy = await session.get(ReceiptAutoPolicy, card_id)
                if policy:
                    policy.enabled = False
                    policy.configured_at = instant
                account.paused = True
                await session.execute(update(ReceiptCredential).where(
                    ReceiptCredential.card_id == card_id, ReceiptCredential.role == 'device'
                ).values(revoked=True))
                await session.execute(update(ReceiptPairing).where(
                    ReceiptPairing.card_id == card_id, ReceiptPairing.used_at.is_(None)
                ).values(used_at=instant))
            if bank_id and not profile:
                session.add(ReceiptBankProfile(card_id=card_id,bank_id=bank_id,destination=digest(digits)))
        if settings.RECEIPTS_ENABLED:
            owner = ReceiptCredential.actor == actor if actor else ReceiptCredential.card_id == card_id
            pending = ReceiptPairing.actor == actor if actor else ReceiptPairing.card_id == card_id
            if await session.scalar(select(ReceiptCredential.id).where(
                    ReceiptCredential.role == role, owner, ReceiptCredential.revoked.is_(False),
                    ReceiptCredential.expires_at > now_utc()).limit(1)):
                raise HTTPException(409, 'ابتدا دسترسی گوشی قبلی را ریست کنید.')
            await session.execute(update(ReceiptPairing).where(
                ReceiptPairing.role == role, pending, ReceiptPairing.used_at.is_(None)
            ).values(used_at=now_utc()))
        secret = secrets.token_urlsafe(24)
        session.add(ReceiptPairing(digest=access_digest(secret, scope), role=role, actor=actor, card_id=card_id,
                                   expires_at=instant + TEN_MINUTES))
    return no_store(token=f'{origin}/api/receipts/v1/pair#{secret}', expires_seconds=600)


@licence_router.post('/reset-device')
async def reset_device(request: Request, reviewer_id: int = Form()):
    panel_origin(request)
    if reviewer_id not in settings.staff_ids:
        raise HTTPException(422, 'مدیر معتبر انتخاب کنید.')
    async with SessionLocal.begin() as session:
        await pairing_lock(session)
        await session.execute(update(ReceiptPairing).where(
            ReceiptPairing.role == 'review', ReceiptPairing.actor == reviewer_id,
            ReceiptPairing.used_at.is_(None)).values(used_at=now_utc()))
        await session.execute(update(ReceiptCredential).where(
            ReceiptCredential.actor == reviewer_id
        ).values(revoked=True))
    return no_store()


@router.post('/devices/{device_id}/revoke')
async def revoke_device(device_id: int):
    if not settings.receipts_enabled:
        raise HTTPException(404)
    async with SessionLocal.begin() as session:
        await pairing_lock(session)
        key = await session.get(ReceiptCredential, device_id, with_for_update=True)
        if not key:
            raise HTTPException(404)
        if key.role == 'review' and key.actor and not key.revoked and key.expires_at > now_utc():
            await session.execute(update(ReceiptCredential).where(
                ReceiptCredential.role == 'device', ReceiptCredential.actor == key.actor
            ).values(revoked=True))
        key.revoked = True
    return no_store()


@router.post('/pause-all')
async def pause_all():
    # Keep the emergency brake reachable even if the license service cannot be contacted.
    async with SessionLocal.begin() as session:
        await session.execute(update(ReceiptAccount).where(ReceiptAccount.mode=='auto').values(paused=True))
        await session.execute(update(ReceiptAutoPolicy).values(enabled=False))
    return no_store(paused=True)


@router.post('/pause')
async def pause(request: Request, card_id:int=Form()):
    # Same authenticated CSRF-protected admin route, even while the issuer is down.
    async with SessionLocal.begin() as session:
        account = await lock_account(session, card_id)
        if not account:
            raise HTTPException(404)
        account.paused = True
        policy = await session.get(ReceiptAutoPolicy, card_id)
        if policy:
            policy.enabled = False
    return no_store(paused=True)


@router.post('/policy')
async def configure_policy(request: Request, card_id: int = Form(),
                           primary_kind: Literal['bank_notification', 'bank_sms'] = Form('bank_notification'),
                           sms_package: str = Form('', max_length=200), sms_title: str = Form('', max_length=100),
                           enabled: bool = Form(False), exclusive_card: bool = Form(False),
                           mode: Literal['manual', 'suggest', 'auto'] = Form('suggest'),
                           paused: bool = Form(True),
                           channel: Literal['either','bank_sms','bank_notification'] = Form('either'),
                           risk: bool = Form(False), selected: str = Form('',max_length=800),
                           match_seconds: int = Form(60, ge=0, le=600),
                           wait_seconds: int = Form(1800, ge=60, le=86400),
                           ceiling: int = Form(0, ge=0, le=10**13)):
    if not settings.receipts_enabled:
        raise HTTPException(404)
    panel_origin(request)
    scope = await require_active()
    package, title = sms_package.strip(), sms_title.strip()
    if primary_kind == 'bank_sms' and (package or title):
        raise HTTPException(422, 'Only the primary SMS source is needed for SMS-only mode')
    if any(c in title for c in '*?') or bool(package) != bool(title) or (package and not re.fullmatch(r'[A-Za-z0-9_]+(?:\.[A-Za-z0-9_]+)+', package)):
        raise HTTPException(422, 'Enter the SMS app package and exact bank sender title, or leave both blank')
    if mode=='auto' or enabled:
        if not (settings.RECEIPTS_ENABLED and mode=='auto' and enabled and risk and exclusive_card
                and primary_reviewer() and not paused and 0 < match_seconds <= 300 and ceiling > 0):
            raise HTTPException(422,'Confirm exclusive card, risk, positive ceiling and a 1–300 second window')
    instant = now_utc()
    async with SessionLocal.begin() as session:
        account = await lock_account(session, card_id)
        card = await session.get(PaymentCard, card_id)
        if not account or not card or not card.is_active:
            raise HTTPException(404)
        if package and (package, title) == (account.source_package, account.source_title):
            raise HTTPException(422, 'Choose separate exact identities for bank app and SMS notifications')
        if enabled:
            profile = await session.get(ReceiptBankProfile,card_id)
            digits = re.sub(r'[ -]', '', normalize(card.card_number))
            if not profile or profile.destination != digest(digits) or digits[-4:] != account.suffix:
                raise HTTPException(409,'Pair the bank card first')
            devices = (await session.execute(select(ReceiptCredential.id, ReceiptDeviceSources.data)
                .join(ReceiptDeviceSources,ReceiptDeviceSources.credential_id==ReceiptCredential.id)
                .where(ReceiptCredential.card_id==card_id, ReceiptCredential.role=='device',
                       ReceiptCredential.revoked.is_(False), ReceiptCredential.expires_at>instant))).all()
            if len(devices)!=1:
                raise HTTPException(409,'One paired device required')
            device, data = devices[0]
            available = banks.eligible_sources(json.loads(data),profile.bank_id,channel,
                int(instant.replace(tzinfo=timezone.utc).timestamp()))
            ids=set(selected.split(','))
            if not ids.issubset(available):
                raise HTTPException(422,'Choose complete, unexpired, enrolled sources for this channel')
            await session.merge(LocalReceiptPolicy(card_id=card_id,actor=primary_reviewer(),
                credential_id=device,channel=channel,configured_at=instant,destination=profile.destination,
                sources=json.dumps({sid:available[sid] for sid in ids})))
            same_suffix = [c.id for c in await session.scalars(select(PaymentCard))
                           if re.sub(r'[ -]', '', normalize(c.card_number))[-4:] == account.suffix]
            if same_suffix != [card_id]:
                raise HTTPException(409, 'Duplicate destination suffix: automatic approval is unavailable')
        policy = await session.get(ReceiptAutoPolicy, card_id)
        source_changed = bool(package or title or primary_kind != 'bank_notification') if not policy else (
            primary_kind, package, title) != (policy.primary_kind, policy.sms_package, policy.sms_title)
        if enabled and source_changed:
            raise HTTPException(409,'Do not mix legacy settings with registry sources')
        if not policy:
            policy = ReceiptAutoPolicy(card_id=card_id, configured_at=instant)
            session.add(policy)
        policy.primary_kind = primary_kind
        policy.sms_package, policy.sms_title = package, title
        policy.enabled, policy.exclusive_card = enabled, exclusive_card
        policy.scope, policy.configured_at = scope, instant
        account.mode, account.paused = mode, paused
        account.match_seconds, account.wait_seconds, account.ceiling = match_seconds, wait_seconds, ceiling
        if source_changed:
            # New source allowlist only reaches freshly paired devices.
            await session.execute(update(ReceiptCredential).where(
                ReceiptCredential.card_id == card_id, ReceiptCredential.role == 'device'
            ).values(revoked=True))
            await session.execute(update(ReceiptPairing).where(
                ReceiptPairing.card_id == card_id, ReceiptPairing.used_at.is_(None)
            ).values(used_at=instant))
    return no_store(repair_required=source_changed)


@router.post('/remove-source')
async def remove_source(request:Request, device:int=Form(), source_id:str=Form(max_length=32)):
    panel_origin(request)
    await require_active()
    async with SessionLocal.begin() as session:
        key=await session.get(ReceiptCredential,device,with_for_update=True)
        record=await session.get(ReceiptDeviceSources,device)
        if not key or not record or key.role!='device':
            raise HTTPException(404)
        record.data=json.dumps([s for s in json.loads(record.data) if s['source_id']!=source_id])
    return no_store()
