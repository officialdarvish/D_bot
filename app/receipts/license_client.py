"""Issuer verification shared by the receipt app API and its approval worker."""
import asyncio
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import secrets
from tempfile import NamedTemporaryFile
import time
from urllib.parse import urlsplit

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fastapi import HTTPException
import httpx

from app.core.config import OFFICIAL_RECEIPTS_PUBLIC_KEY, is_legacy_receipts_issuer, settings
from .issuer_discovery import discover, prepare_bot
from .license_protocol import TOKEN, bot_username, decode, encode, hostname, message, public_ip, verify

STATE_DIR = Path("/var/lib/dbot/receipt-license")
TOKEN_RE = re.compile(r"DBR1-[A-Za-z0-9_-]{43}\Z")
LICENSE_ID = re.compile(r"[a-f0-9]{16}\Z")
TEXT = {
    "discovery_failed": "تأیید کد از D Licence دریافت نشد. کد خرید را بررسی و دوباره تلاش کنید.",
    "unconfigured": "سرویس لایسنس اپ رسید روی سرور تنظیم نشده است.",
    "unused": "لایسنس اپ رسید هنوز فعال نشده است.",
    "expired": "لایسنس اپ رسید منقضی شده است.",
    "suspended": "لایسنس اپ رسید معلق شده است.",
    "revoked": "لایسنس اپ رسید باطل شده است.",
    "binding_mismatch": "دامنه، IP یا مشخصات ربات با لایسنس مطابقت ندارد.",
    "signature_invalid": "کلید نصب یا ساعت VPS معتبر نیست.",
    "invalid_code": "کد لایسنس معتبر نیست.",
    "code_unavailable": "این کد قبلاً مصرف شده یا در دسترس نیست.",
    "telegram_proof_pending": "تأیید تلگرام هنوز نرسیده است. دوباره تلاش کنید.",
    "challenge_expired": "مهلت این درخواست تمام شد. فعال‌سازی را دوباره بزنید.",
    "domain_proof_failed": "دامنهٔ پنل با HTTPS معتبر روی پورت 443 قابل تأیید نیست.",
    "telegram_unavailable": "ارتباط با ربات در تلگرام برقرار نشد. تنظیم ارتباط ربات‌به‌ربات را بررسی کنید.",
    "invalid_panel_url": "نشانی اصلی پنل باید دامنهٔ عمومی با HTTPS روی پورت 443 باشد.",
    "unavailable": "اعتبار لایسنس فعلاً قابل بررسی نیست.",
    "rate_limited": "تعداد درخواست‌ها زیاد است. کمی بعد دوباره تلاش کنید.",
    "signature_replayed": "درخواست تکراری است. دوباره وضعیت لایسنس را بررسی کنید.",
    "busy": "فعال‌سازی دیگری در حال انجام است.",
}

_activation = asyncio.Lock()
_identity_lock = asyncio.Lock()
_bot_cache: tuple[float, str, int, str] | None = None


class LicenseFailure(Exception):
    def __init__(self, state: str, status_code: int = 403):
        self.state = state
        self.status_code = status_code
        super().__init__(state)


def issuer_url() -> str:
    value = settings.RECEIPTS_LICENSE_URL.strip().rstrip("/")
    try:
        # Legacy deployments may have an existing binding using the old
        # implicit issuer. Only recover the exact known issuer, not arbitrary
        # URLs from local state. Entitlement still needs a fresh signed check.
        if not value:
            binding = read_state("binding.json")
            if (not isinstance(binding, dict) or
                    not LICENSE_ID.fullmatch(binding.get("id", "")) or
                    not isinstance(binding.get("issuer"), str) or
                    not is_legacy_receipts_issuer(binding["issuer"]) or
                    settings.RECEIPTS_LICENSE_PUBLIC_KEY.strip() != OFFICIAL_RECEIPTS_PUBLIC_KEY):
                raise ValueError
            public_ip(binding["ip"])
            value = binding["issuer"].strip().rstrip("/")
        parts = urlsplit(value)
        if parts.scheme != "https" or not parts.hostname or parts.path or parts.port not in (443, None):
            raise ValueError
        if parts.username is not None or parts.query or parts.fragment:
            raise ValueError
        decode(settings.RECEIPTS_LICENSE_PUBLIC_KEY.strip(), 32)
        return "https://" + hostname(parts.hostname)
    except (ValueError, KeyError, TypeError, OSError) as exc:
        raise LicenseFailure("unconfigured", 503) from exc


def automatic_issuer():
    return (settings.RECEIPTS_ENABLED and not settings.RECEIPTS_LICENSE_URL.strip()
            and settings.RECEIPTS_LICENSE_PUBLIC_KEY.strip() == OFFICIAL_RECEIPTS_PUBLIC_KEY)


def activation_configured() -> bool:
    # Recovery metadata alone never authorizes sending a new purchase code.
    if not settings.RECEIPTS_LICENSE_URL.strip():
        return automatic_issuer()
    try:
        issuer_url()
        return True
    except LicenseFailure:
        return False


def panel_domain() -> str:
    try:
        # Older managed installers stored the TLS domain but left the URL blank.
        # Only use server configuration, never a request Host/forwarded header.
        if not settings.PUBLIC_BASE_URL.strip():
            if not settings.ENABLE_HTTPS or settings.NGINX_HTTPS_PORT != 443:
                raise ValueError
            return hostname(settings.DOMAIN_NAME)
        parts = urlsplit(settings.PUBLIC_BASE_URL)
        if parts.scheme != "https" or not parts.hostname or parts.port not in (443, None):
            raise ValueError
        if parts.username is not None or parts.query or parts.fragment:
            raise ValueError
        return hostname(parts.hostname)
    except ValueError as exc:
        raise LicenseFailure("invalid_panel_url", 422) from exc


def read_state(name):
    try:
        return json.loads((STATE_DIR / name).read_text(encoding="ascii"))
    except FileNotFoundError:
        return None


def write_state(name, value):
    STATE_DIR.mkdir(mode=0o700, parents=True, exist_ok=True)
    with NamedTemporaryFile(mode="w", encoding="ascii", dir=STATE_DIR, delete=False) as file:
        path = Path(file.name)
        try:
            json.dump(value, file, ensure_ascii=True)
            file.flush()
            os.fsync(file.fileno())
            os.replace(path, STATE_DIR / name)
        finally:
            path.unlink(missing_ok=True)
    directory = os.open(STATE_DIR, os.O_DIRECTORY)
    try:
        os.fsync(directory)
    finally:
        os.close(directory)


def key(create=False):
    data = read_state("key.json")
    if data is None:
        if not create:
            raise LicenseFailure("signature_invalid")
        private = Ed25519PrivateKey.generate()
        write_state("key.json", encode(private.private_bytes_raw()))
        return private
    return Ed25519PrivateKey.from_private_bytes(decode(data, 32))


def sign(private, *fields) -> str:
    return encode(private.sign(message(*fields)))


async def remote(path, body, *, discovered=None):
    if path == '/v1/check':
        base = issuer_url()
    elif automatic_issuer():
        if not discovered or not is_legacy_receipts_issuer(discovered):
            raise LicenseFailure('unconfigured',503)
        base = discovered
    else:
        if not settings.RECEIPTS_LICENSE_URL.strip():
            raise LicenseFailure('unconfigured',503)
        base = issuer_url()
    try:
        async with httpx.AsyncClient(timeout=10, trust_env=False, follow_redirects=False) as client:
            response = await client.post(base + path, json=body)
        # Do not let a proxy failure impersonate a decision by the issuer.
        if response.status_code == 429:
            raise LicenseFailure("rate_limited", 429)
        if response.status_code not in (200, 403, 404, 409, 422):
            raise LicenseFailure("unavailable", 503)
        data = response.json()
        if response.status_code == 200 and isinstance(data, dict) and "error" not in data:
            return data
        error = data.get("error") if isinstance(data, dict) else None
        decisions = {
            403: ("binding_mismatch", "signature_invalid", "signature_replayed"),
            404: ("invalid_code", "challenge_expired"),
            409: ("code_unavailable", "telegram_proof_pending", "domain_proof_failed"),
        }
        if error in decisions.get(response.status_code, ()):
            raise LicenseFailure(error, response.status_code)
    except (httpx.HTTPError, ValueError):
        pass
    raise LicenseFailure("unavailable", 503)


async def bot_identity(refresh=False):
    from app.api.miniapp import telegram_bot

    global _bot_cache
    token_digest = sha256(settings.BOT_TOKEN.encode()).hexdigest()
    async with _identity_lock:
        if not refresh and _bot_cache and _bot_cache[0] > time.monotonic() and _bot_cache[1] == token_digest:
            return _bot_cache[2:]
        try:
            async with asyncio.timeout(8), telegram_bot() as bot:
                me = await bot.get_me()
                result = me.id, bot_username(me.username or "")
        except Exception as exc:
            raise LicenseFailure("telegram_unavailable", 503) from exc
        _bot_cache = (time.monotonic() + 30, token_digest, *result)
        return result


async def status(*, panel_details=False):
    if not settings.RECEIPTS_ENABLED:
        return {"state": "test" if settings.RECEIPTS_TEST_ENABLED else "disabled"}
    result = {"state": "unavailable"}
    try:
        binding = read_state("binding.json")
        if binding is None and automatic_issuer():
            return {"state": "unused"}
        issuer = issuer_url()
        if not binding:
            return {"state": "unused"}
        identifier = binding["id"]
        if issuer != binding["issuer"]:
            return {"state": "binding_mismatch"}
        private = key()
        domain = panel_domain()
        bot_id, username = await bot_identity()
        now = int(time.time())
        nonce = secrets.token_urlsafe(32)
        identity = binding["ip"], bot_id, username, domain
        result = await remote("/v1/check", {
            "id": identifier, "bot_id": bot_id, "username": username, "domain": domain,
            "timestamp": now, "nonce": nonce,
            "signature": sign(private, "check", identifier, *identity, now, nonce),
        })
        if (result.get("state") not in ("active", "expired", "suspended", "revoked")
                or not isinstance(result.get("signature"), str)
                or type(result.get("expires")) is not int):
            return {"state": "unavailable"}
        if result.get("id") != identifier or not verify(
            settings.RECEIPTS_LICENSE_PUBLIC_KEY.strip(), result.get("signature", ""),
            "entitlement", identifier, result.get("state"), result.get("expires") or 0, *identity, nonce,
        ):
            return {"state": "signature_invalid" if panel_details else "unavailable"}
    except LicenseFailure as exc:
        return {"state": exc.state}
    except (OSError, KeyError, TypeError, ValueError, AttributeError):
        return {"state": "unavailable"}
    expires = result.get("expires")
    if type(expires) is not int:
        return {"state": "unavailable"}
    remaining = expires - int(time.time())
    state = "expired" if result["state"] == "active" and remaining <= 0 else result["state"]
    details = {}
    if panel_details:
        details = {"verification": {"domain": domain, "ip": binding["ip"],
                                    "bot": username, "checked_at": int(time.time())}}
    return {**details, "id": identifier, "state": state, "expires": expires,
            "days_left": max(0, (remaining + 86_399) // 86_400)}


def licensed_origin(request) -> bool:
    try:
        url = request.url
        domain = panel_domain()
        return url.scheme == "https" and url.netloc.lower() in {domain, domain + ":443"}
    except (LicenseFailure, ValueError):
        return False


def scope_for(current):
    # A local namespace only. Every live operation still needs a fresh signed check.
    if current.get("state") == "active" and settings.RECEIPTS_ENABLED and current.get("id"):
        try:
            # Preserve the scope of existing credentials, including legacy
            # installs whose URL came from the former official default.
            origin = settings.RECEIPTS_LICENSE_URL.strip().rstrip("/").lower() or issuer_url()
        except LicenseFailure:
            return None
        identity = [current["id"], origin,
                    settings.RECEIPTS_LICENSE_PUBLIC_KEY.strip(), panel_domain()]
        return sha256(json.dumps(identity).encode()).hexdigest()
    if current.get("state") == "test" and settings.RECEIPTS_TEST_ENABLED and not settings.RECEIPTS_ENABLED:
        return "test"
    return None


async def require_active():
    current = await status()
    scope = scope_for(current)
    if scope:
        return scope
    state = current.get("state")
    http_status = 503 if state in {"unconfigured", "unavailable", "telegram_unavailable", "rate_limited"} else 403
    reason = state if state in TEXT else "unavailable"
    raise HTTPException(http_status, TEXT[reason], headers={"X-Receipt-License": reason})


def proof_response(nonce):
    if not TOKEN.fullmatch(nonce):
        return None
    try:
        pending = read_state("pending.json")
        if (pending and pending["expires"] > time.time() and
                secrets.compare_digest(pending["nonce"], nonce) and pending["domain"] == panel_domain()):
            return sign(key(), "domain", pending["id"], nonce)
    except (LicenseFailure, OSError, KeyError, TypeError, ValueError):
        return None
    return None


async def activate(code):
    from app.api.miniapp import telegram_bot

    if not TOKEN_RE.fullmatch(code):
        raise LicenseFailure("invalid_code", 422)
    if _activation.locked():
        raise LicenseFailure("busy", 409)
    async with _activation:
        if not activation_configured():
            raise LicenseFailure("unconfigured", 503)
        current = await status()
        if current.get("state") == "active":
            (STATE_DIR / "pending.json").unlink(missing_ok=True)
            return current
        if current.get("state") in {"unavailable", "rate_limited", "telegram_unavailable"}:
            raise LicenseFailure(current["state"], 503)
        domain = panel_domain()
        bot_id, username = await bot_identity(refresh=True)
        automatic = automatic_issuer()
        try:
            async with asyncio.timeout(24), telegram_bot() as bot:
                await prepare_bot(bot)
                issuer = await discover(bot,code,bot_id,username) if automatic else issuer_url()
        except LicenseFailure:
            raise
        except Exception:
            raise LicenseFailure("discovery_failed" if automatic else "telegram_unavailable",503) from None
        routing = {"discovered": issuer} if automatic else {}
        private = key(create=True)
        identity = {"domain": domain, "bot_id": bot_id, "username": username}
        code_hash = sha256(code.encode()).hexdigest()
        pending = read_state("pending.json")
        if not (pending and pending["expires"] > time.time() and pending["issuer"] == issuer and
                pending["code_hash"] == code_hash and all(pending[name] == value for name, value in identity.items())):
            started = await remote("/v1/activation/start", {
                **identity, "code": code, "public_key": encode(private.public_key().public_bytes_raw()),
            }, **routing)
            if not TOKEN.fullmatch(started["nonce"]) or not LICENSE_ID.fullmatch(started["id"]):
                raise LicenseFailure("unavailable", 503)
            pending = {
                **identity, "issuer": issuer, "id": started["id"], "nonce": started["nonce"],
                "ip": public_ip(started["ip"]), "management_bot": bot_username(started["management_bot"]),
                "expires": int(time.time()) + min(int(started["expires_in"]), 600), "code_hash": code_hash,
            }
            write_state("pending.json", pending)
        nonce, identifier = pending["nonce"], pending["id"]
        try:
            async with asyncio.timeout(8), telegram_bot() as bot:
                await bot.send_message("@" + pending["management_bot"], "/dbot_license " + nonce)
        except Exception as exc:
            raise LicenseFailure("telegram_unavailable", 503) from exc
        binding = {name: pending[name] for name in ("id", "ip", "issuer")}
        previous = read_state("binding.json")
        finished = False
        # Save before finish so the next check recovers an issuer success even
        # when the response is lost. Definitive rejections restore the prior ID.
        write_state("binding.json", binding)
        try:
            for index in range(5):
                try:
                    await remote("/v1/activation/finish", {
                        "nonce": nonce, "code": code, "signature": sign(private, "activate", identifier, nonce),
                    }, **routing)
                    finished = True
                    (STATE_DIR / "pending.json").unlink(missing_ok=True)
                    verified = await status()
                    if verified.get("state") != "active":
                        raise LicenseFailure(verified.get("state", "unavailable"), 503)
                    return verified
                except LicenseFailure as exc:
                    if exc.state != "telegram_proof_pending" or index == 4:
                        raise
                    await asyncio.sleep(1)
        except LicenseFailure as exc:
            if exc.state in {"challenge_expired", "code_unavailable", "invalid_code", "binding_mismatch"}:
                (STATE_DIR / "pending.json").unlink(missing_ok=True)
            if not finished and exc.state not in {"unavailable", "telegram_unavailable"}:
                if previous:
                    write_state("binding.json", previous)
                else:
                    (STATE_DIR / "binding.json").unlink(missing_ok=True)
            raise
