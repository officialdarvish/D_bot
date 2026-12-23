"""Proof of possession for the one-time pairing and subsequent APK requests."""
from base64 import b64decode
from datetime import timedelta
from hashlib import sha256
import re
import time

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi import HTTPException
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from .models import ReceiptPairing
from .matching import now_utc


async def pairing_lock(session):
    # Serialize issue, consume and reset across API workers. SQLite serializes writes.
    if session.get_bind().dialect.name == 'postgresql':
        await session.execute(text('SELECT pg_advisory_xact_lock(781345201)'))


async def verify(request, secret):
    headers = request.headers
    stamp = headers.get('x-apk-time', '')
    nonce = headers.get('x-apk-nonce', '')
    try:
        if not re.fullmatch('[0-9]{10}', stamp) or abs(time.time() - int(stamp)) > 90:
            raise ValueError
        if not re.fullmatch('[0-9a-f]{32}', nonce):
            raise ValueError
        raw = b64decode(headers.get('x-apk-key', ''), validate=True)
        if len(raw) != 91:
            raise ValueError
        key = serialization.load_der_public_key(raw)
        if not isinstance(key, ec.EllipticCurvePublicKey) or not isinstance(key.curve, ec.SECP256R1):
            raise ValueError
        target = request.url.path.removeprefix('/api/receipts/v1')
        if request.url.query:
            target += '?' + request.url.query
        message = '\n'.join(('dbot-apk-v1', request.method, target, stamp, nonce,
                             sha256(secret.encode()).hexdigest(), sha256(await request.body()).hexdigest()))
        key.verify(b64decode(headers.get('x-apk-signature', ''), validate=True),
                   message.encode(), ec.ECDSA(hashes.SHA256()))
        return sha256(raw).hexdigest(), nonce
    except (InvalidSignature, ValueError, TypeError):
        raise HTTPException(401, 'لینک تازه بگیرید و ساعت دستگاه را بررسی کنید.') from None


async def record_nonce(session, fingerprint, nonce):
    # Use the existing short-lived, uniquely indexed and periodically purged table.
    now = now_utc()
    session.add(ReceiptPairing(digest=sha256(f'apk:{fingerprint}:{nonce}'.encode()).hexdigest(),
                               role='proof', used_at=now, expires_at=now + timedelta(minutes=4)))
    try:
        await session.commit()
    except IntegrityError:
        raise HTTPException(401, 'درخواست تکراری است.') from None
