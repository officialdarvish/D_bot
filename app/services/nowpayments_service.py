import hmac
from decimal import Decimal, InvalidOperation
import hashlib
import json
from typing import Any

import httpx

from app.core.config import settings


class NowPaymentsService:
    def __init__(self) -> None:
        self.base_url = settings.NOWPAYMENTS_API_URL.rstrip('/')
        self.api_key = settings.NOWPAYMENTS_API_KEY

    def enabled(self) -> bool:
        return bool(settings.NOWPAYMENTS_ENABLED and self.api_key)

    async def create_payment(self, *, order_id: int, amount_irt: int, description: str) -> dict[str, Any]:
        if not self.enabled():
            raise RuntimeError('NOWPayments is not enabled. Set NOWPAYMENTS_ENABLED=true and NOWPAYMENTS_API_KEY.')
        payload: dict[str, Any] = {
            'price_amount': amount_irt * 10,
            'price_currency': 'irr',
            'pay_currency': settings.NOWPAYMENTS_PAY_CURRENCY.lower(),
            'order_id': str(order_id),
            'order_description': description[:255],
        }
        if settings.NOWPAYMENTS_IPN_CALLBACK_URL:
            payload['ipn_callback_url'] = settings.NOWPAYMENTS_IPN_CALLBACK_URL
        async with httpx.AsyncClient(timeout=25) as client:
            r = await client.post(
                f'{self.base_url}/payment',
                headers={'x-api-key': self.api_key, 'Content-Type': 'application/json'},
                json=payload,
            )
            r.raise_for_status()
            return r.json()


    async def get_payment(self, payment_id: str) -> dict[str, Any]:
        if not self.enabled():
            raise RuntimeError('NOWPayments is not enabled. Set NOWPAYMENTS_ENABLED=true and NOWPAYMENTS_API_KEY.')
        if not str(payment_id or '').strip():
            raise ValueError('payment_id is required')
        async with httpx.AsyncClient(timeout=25) as client:
            r = await client.get(
                f'{self.base_url}/payment/{payment_id}',
                headers={'x-api-key': self.api_key},
            )
            r.raise_for_status()
            return r.json()

    @staticmethod
    def validate_payment_details(details: dict[str, Any], *, order_id: int, payment_id: str, amount_irt: int, expired: bool = False) -> None:
        if str(details.get('order_id') or '') != str(order_id):
            raise ValueError('NOWPayments order_id mismatch')
        if payment_id and str(details.get('payment_id') or '') != str(payment_id):
            raise ValueError('NOWPayments payment_id mismatch')
        status = str(details.get('payment_status') or '').lower()
        if expired:
            try:
                actual = Decimal(str(details.get('actually_paid')))
                if status != 'expired' or not actual.is_finite() or actual != 0:
                    raise ValueError('Invoice requires manual reconciliation')
            except InvalidOperation as exc:
                raise ValueError('Missing actual payment amount') from exc
        elif status not in {'finished', 'confirmed', 'sending'}:
            raise ValueError('NOWPayments payment is not confirmed')
        currency = str(details.get('price_currency') or '').lower()
        if currency != 'irr':
            raise ValueError('NOWPayments price currency mismatch')
        try:
            price = Decimal(str(details.get('price_amount')))
            if not price.is_finite() or amount_irt <= 0 or price != amount_irt * 10:
                raise ValueError('NOWPayments price amount mismatch')
        except InvalidOperation as exc:
            raise ValueError('NOWPayments price amount is invalid') from exc

    @staticmethod
    def verify_ipn(raw_body: bytes, signature: str | None) -> bool:
        secret = settings.NOWPAYMENTS_IPN_SECRET or ''
        if not secret or not signature:
            return False
        try:
            parsed = json.loads(raw_body.decode('utf-8'))
            normalized = json.dumps(parsed, separators=(',', ':'), sort_keys=True)
        except Exception:
            normalized = raw_body.decode('utf-8', errors='ignore')
        digest = hmac.new(secret.encode(), normalized.encode(), hashlib.sha512).hexdigest()
        return hmac.compare_digest(digest, signature)
