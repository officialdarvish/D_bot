"""Private routing for official DBR1 purchases. Never grants entitlements."""
import asyncio
from hashlib import sha256
import hmac
import re
import secrets
import time

from aiogram.methods.base import TelegramMethod
from redis.asyncio import Redis

from app.core.config import OFFICIAL_RECEIPTS_PUBLIC_KEY, is_legacy_receipts_issuer, settings
from .license_protocol import encode, hostname, message, verify

OFFICIAL_BOT = 'officialdarvish_bot'
RESPONSE = re.compile(r'/dbot_endpoint ([0-9]{10}) ([A-Za-z0-9_-]{43}) ([a-z0-9.-]{3,253}) ([A-Za-z0-9_-]{86})')


class EnableCommunication(TelegramMethod[bool]):
    # Compatible with the project's pinned aiogram and Telegram setMySettings.
    __returning__ = bool
    __api_method__ = 'setMySettings'
    can_communicate_with_bots: bool = True


async def prepare_bot(bot):
    # Already-enabled bots on older local Bot API servers may not know this method.
    # Real message delivery and the issuer's Telegram proof remain mandatory.
    try:
        await bot(EnableCommunication())
    except Exception:
        pass


def route_request(code, uid, username, stamp, nonce):
    digest = sha256(code.encode()).digest()
    payload = message('route-request', uid, username, stamp, nonce)
    proof = encode(hmac.digest(digest, payload, 'sha256'))
    return f'/dbot_route {digest.hex()[:12]} {stamp} {nonce} {proof}'


def verified_origin(text, uid, username, stamp, nonce):
    parsed = RESPONSE.fullmatch(text)
    if not parsed or parsed[1] != stamp or parsed[2] != nonce or abs(time.time()-int(stamp)) > 60:
        raise ValueError('Invalid discovery response')
    host, signature = parsed[3], parsed[4]
    origin = 'https://' + host
    if (hostname(host) != host or not is_legacy_receipts_issuer(origin)
            or not verify(OFFICIAL_RECEIPTS_PUBLIC_KEY,signature,'issuer-route',uid,username,stamp,nonce,host)):
        raise ValueError('Issuer verification failed')
    return origin


class RouteInbox:
    """Consume machine replies before normal chat, reporting or user storage."""
    def __init__(self, redis):
        self.redis = redis

    async def __call__(self, handler, event, data):
        sender = event.from_user
        if not sender or not sender.is_bot or event.chat.type != 'private':
            return await handler(event, data)
        if ((sender.username or '').lower() != OFFICIAL_BOT or sender.id != event.chat.id
                or event.forward_origin or not event.text):
            return
        parsed = RESPONSE.fullmatch(event.text)
        if parsed:
            try:
                # The API creates an unpredictable, short-lived rendezvous key.
                await self.redis.set('dbot:route:'+parsed[2], event.text, xx=True, ex=20)
            except Exception:
                return  # Do not put Telegram payloads into error reports.


async def discover(bot, code, uid, username):
    stamp, nonce = str(int(time.time())), secrets.token_urlsafe(32)
    key = 'dbot:route:' + nonce
    async with Redis.from_url(settings.REDIS_URL, socket_connect_timeout=2, socket_timeout=2,
                              decode_responses=True) as redis:
        if not await redis.set(key,'waiting',ex=25,nx=True):
            raise ValueError('Discovery already pending')
        try:
            await bot.send_message('@'+OFFICIAL_BOT, route_request(code,uid,username,stamp,nonce),
                                   protect_content=True, parse_mode=None)
            async with asyncio.timeout(12):
                while True:
                    response = await redis.get(key)
                    if response != 'waiting':
                        return verified_origin(response or '',uid,username,stamp,nonce)
                    await asyncio.sleep(.2)
        finally:
            await redis.delete(key)
