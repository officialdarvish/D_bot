import datetime
import hmac
import time

import jwt

from app.core.config import settings


def _jwt_secret() -> str:
    secret = settings.JWT_SECRET.strip()
    if secret:
        return secret
    if not settings.BOT_TOKEN.strip():
        raise RuntimeError("JWT_SECRET or BOT_TOKEN must be configured before issuing JWT tokens.")
    return hmac.digest(settings.BOT_TOKEN.encode(), b"dbot:jwt:v1", "sha256").hex()


def create_token(payload: dict):
    data = dict(payload)
    data["exp"] = datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(hours=12)
    return jwt.encode(data, _jwt_secret(), algorithm="HS256")


def verify_token(token: str):
    try:
        return jwt.decode(token, _jwt_secret(), algorithms=["HS256"])
    except jwt.InvalidSignatureError:
        # Only for an explicitly scheduled migration of old 12-hour fallback tokens.
        cutoff = settings.JWT_LEGACY_CUTOFF
        if settings.JWT_SECRET.strip() or not (0 < cutoff <= time.time() < cutoff + 43200):
            raise
        old = (settings.FERNET_KEY or settings.BOT_TOKEN).strip()
        if not old:
            raise
        data = jwt.decode(token, old, algorithms=["HS256"], options={"require": ["exp"]})
        if type(data["exp"]) is not int or data["exp"] > cutoff + 43200:
            raise
        return data
