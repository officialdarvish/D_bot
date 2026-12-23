"""Owner web-panel controls for the receipt app."""

from base64 import urlsafe_b64encode
from datetime import timedelta
import re
import secrets
from typing import Literal
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import JSONResponse
from sqlalchemy import select, update

from app.api.admin_web import _auth_user
from app.core.config import settings
from app.database.models import PaymentCard
from app.database.session import SessionLocal
from .api import access_digest
from .license_client import LicenseFailure, TEXT, activate, panel_domain, require_active, status
from .matching import now_utc
from .models import ReceiptAccount, ReceiptCredential, ReceiptPairing
from .parse import normalize

router = APIRouter(prefix='/admin/api/v2/receipt-app', dependencies=[Depends(_auth_user)])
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
            return no_store(enabled=True, license=license_info, reviewers=[], cards=[], devices=devices)
        cards = (await session.execute(select(PaymentCard, ReceiptAccount).outerjoin(
            ReceiptAccount, ReceiptAccount.card_id == PaymentCard.id
        ).where(PaymentCard.is_active.is_(True)).order_by(PaymentCard.id))).all()
        return no_store(
            enabled=True, license=license_info, reviewers=settings.staff_ids,
            cards=[{'id': card.id, 'name': card.owner_name, 'suffix': card.card_number[-4:],
                    'package': account.source_package if account else '', 'title': account.source_title if account else ''}
                   for card, account in cards if re.fullmatch(r'[0-9]{16}', re.sub(r'[ -]', '', normalize(card.card_number)))],
            devices=devices,
        )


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


@router.post('/tokens')
async def issue_token(request: Request, role: Literal['review', 'device'] = Form(),
                      reviewer_id: int = Form(0), card_id: int = Form(0),
                      source_package: str = Form('', max_length=200), source_title: str = Form('', max_length=100)):
    if not settings.receipts_enabled:
        raise HTTPException(404)
    origin = panel_origin(request)
    scope = await require_active()
    instant = now_utc()
    async with SessionLocal.begin() as session:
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
            if not re.fullmatch(r'[A-Za-z0-9_]+(?:\.[A-Za-z0-9_]+)+', package) or not title:
                raise HTTPException(422, 'Enter the app package and exact notification title')
            account = await session.get(ReceiptAccount, card_id)
            source = (digits[-4:], package, title)
            if not account:
                session.add(ReceiptAccount(card_id=card_id, suffix=source[0], source_package=package, source_title=title))
                await session.flush()
            elif source != (account.suffix, account.source_package, account.source_title):
                account.suffix, account.source_package, account.source_title = source
                await session.execute(update(ReceiptCredential).where(
                    ReceiptCredential.card_id == card_id, ReceiptCredential.role == 'device'
                ).values(revoked=True))
                await session.execute(update(ReceiptPairing).where(
                    ReceiptPairing.card_id == card_id, ReceiptPairing.used_at.is_(None)
                ).values(used_at=instant))
        secret = secrets.token_urlsafe(24)
        session.add(ReceiptPairing(digest=access_digest(secret, scope), role=role, actor=actor, card_id=card_id,
                                   expires_at=instant + TEN_MINUTES))
    host = urlsafe_b64encode(origin.encode('ascii')).decode('ascii').rstrip('=')
    return no_store(token=f'dbot1.{host}.{secret}', expires_seconds=int(TEN_MINUTES.total_seconds()))


@router.post('/devices/{device_id}/revoke')
async def revoke_device(device_id: int):
    if not settings.receipts_enabled:
        raise HTTPException(404)
    async with SessionLocal.begin() as session:
        result = await session.execute(update(ReceiptCredential).where(
            ReceiptCredential.id == device_id
        ).values(revoked=True))
        if not result.rowcount:
            raise HTTPException(404)
    return no_store()
