"""One active receiver per bot ID on a shared Redis, with flood-safe long polling.

Only GetUpdates is delayed. Outgoing messages, callbacks, payments and other
Telegram methods are not automatically replayed or delayed by this middleware.
"""
from __future__ import annotations

import asyncio
import logging
import math
import random
import time
from typing import Awaitable, Callable

from aiogram.exceptions import TelegramConflictError, TelegramRetryAfter
from aiogram.methods import GetUpdates
from aiogram.utils.backoff import BackoffConfig

logger = logging.getLogger(__name__)
POLLING_TIMEOUT_SECONDS = 50
NETWORK_BACKOFF = BackoffConfig(min_delay=2.0, max_delay=60.0, factor=2.0, jitter=0.1)
LEASE_SECONDS = 120
LEASE_RENEW_SECONDS = 20
CONFLICT_WAIT_SECONDS = 60
FAST_EMPTY_INTERVAL_SECONDS = 1.0
# Monotonic max across workers/restarts. An interrupted older poller can never
# overwrite a longer TTL written by its successor. A persistent key is invalid
# and deliberately not modified here.
SAVE_COOLDOWN = """
local existing = redis.call('PTTL', KEYS[1])
local requested = tonumber(ARGV[1])
if existing == -1 then return -1 end
if existing < requested then
    redis.call('SET', KEYS[1], '1', 'PX', requested)
    return requested
end
return existing
"""


class PollingLeaseUnavailable(RuntimeError):
    """Another worker owns the receiver or Redis cannot verify ownership."""


def same_bot_identity(first: str, second: str) -> bool:
    """Detect the same bot even when one token was rotated; never log tokens."""
    left, sep_left, _ = str(first or '').partition(':')
    right, sep_right, _ = str(second or '').partition(':')
    return bool(sep_left and sep_right and left.isdigit() and right.isdigit() and left.lstrip('0') == right.lstrip('0'))


class PollingGuard:
    def __init__(self, redis, lease, bot_id: int, *, clock=time.monotonic,
                 sleep=asyncio.sleep, jitter=lambda: random.uniform(1, 2)):
        self.redis = redis
        self.lease = lease
        self.bot_id = bot_id
        self.cooldown_key = f'dbot:telegram:poll-cooldown:{bot_id}'
        self.clock = clock
        self.sleep = sleep
        self.jitter = jitter
        self.not_before = 0.0
        self._serial = asyncio.Lock()

    async def verify_lease(self) -> None:
        # Redis Lock.reacquire uses compare-and-expire with the lock's token.
        # A stale worker cannot renew a new worker's lease.
        try:
            if not await self.lease.reacquire():
                raise PollingLeaseUnavailable('Telegram receiver lease is no longer owned')
        except asyncio.CancelledError:
            raise
        except Exception:
            raise PollingLeaseUnavailable('Telegram receiver lease is no longer verified') from None

    async def wait_until_allowed(self) -> None:
        # Persisted expiry survives a container restart; a local monotonic
        # deadline remains as an additional guard against early retries.
        while True:
            await self.verify_lease()
            try:
                ttl_ms = await self.redis.pttl(self.cooldown_key)
            except asyncio.CancelledError:
                raise
            except Exception:
                raise PollingLeaseUnavailable('Telegram receiver cooldown is unavailable') from None
            if ttl_ms == -1:
                # An invalid persistent deadline is not safe to ignore.
                raise PollingLeaseUnavailable('Telegram receiver cooldown has no expiry')
            delay = max(self.not_before - self.clock(), max(0, ttl_ms) / 1000)
            if delay <= 0:
                return
            # Renew/check ownership during a long Retry-After, and respond to
            # cancellation promptly even if Telegram asks us to wait hours.
            await self.sleep(min(delay, LEASE_RENEW_SECONDS))

    async def defer(self, seconds: float) -> None:
        delay = max(0.0, float(seconds)) + max(1.0, min(2.0, float(self.jitter())))
        self.not_before = max(self.not_before, self.clock() + delay)
        # There is only one owned receiver. Do not shorten a previous cooldown,
        # including one saved by a worker that was interrupted mid-wait.
        try:
            await self.verify_lease()
            await self.redis.eval(SAVE_COOLDOWN, 1, self.cooldown_key,
                                  max(math.ceil((self.not_before-self.clock())*1000), 1))
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            # Keep the monotonic deadline. Next request fails closed until
            # ownership and persisted cooldown can be checked again.
            logger.warning('Telegram receiver cooldown persistence unavailable (%s)', type(exc).__name__)

    async def __call__(self, make_request, bot, method):
        if not isinstance(method, GetUpdates):
            return await make_request(bot, method)
        async with self._serial:
            await self.wait_until_allowed()
            started = self.clock()
            try:
                result = await make_request(bot, method)
            except TelegramRetryAfter as exc:
                await self.defer(exc.retry_after)
                # Preserve the original error for existing incident diagnostics.
                # Aiogram's own backoff still runs, but cannot shorten the gate.
                raise
            except TelegramConflictError:
                # Another external poller/webhook can conflict even across
                # independent Redis instances. Do not hammer the endpoint.
                await self.defer(CONFLICT_WAIT_SECONDS)
                raise
            # Genuine long polling naturally waits when idle. A proxy or
            # endpoint returning fast empty batches must not create a hot loop.
            if not result:
                self.not_before = max(self.not_before, started + FAST_EMPTY_INTERVAL_SECONDS)
            return result


async def run_guarded_polling(dispatcher, bot, redis, *, handle_signals: bool = True,
                              on_owned: Callable[[], Awaitable[None]] | None = None):
    """Take ownership before startup actions, long-poll, and release on shutdown."""
    lease = redis.lock(f'dbot:telegram:poller:{bot.id}', timeout=LEASE_SECONDS,
                       blocking_timeout=0, thread_local=False)
    try:
        acquired = await lease.acquire(blocking=False)
    except asyncio.CancelledError:
        raise
    except Exception:
        raise PollingLeaseUnavailable('Telegram receiver ownership is unavailable') from None
    if not acquired:
        raise PollingLeaseUnavailable(f'Telegram receiver already active for bot ID {bot.id}')

    guard = PollingGuard(redis, lease, bot.id)
    try:
        bot.session.middleware(guard)
    except BaseException:
        try:
            await lease.release()
        except Exception:
            pass
        raise

    async def maintain_lease():
        while True:
            await asyncio.sleep(LEASE_RENEW_SECONDS)
            await guard.verify_lease()

    async def poll():
        if on_owned is not None:
            await on_owned()
        # Existing pending updates are preserved. A startup flood wait is
        # honored too; deleteWebhook with drop_pending_updates=False is safe
        # to repeat after an explicit 429 rejection, never an ambiguous timeout.
        while True:
            await guard.wait_until_allowed()
            try:
                await bot.delete_webhook(drop_pending_updates=False)
            except TelegramRetryAfter as exc:
                await guard.defer(exc.retry_after)
                continue
            break
        # Aiogram adds the session HTTP timeout (default 20s) to this 50s
        # polling timeout. Ordinary outbound Telegram calls keep their timeout.
        await dispatcher.start_polling(bot, polling_timeout=POLLING_TIMEOUT_SECONDS,
                                       backoff_config=NETWORK_BACKOFF,
                                       handle_signals=handle_signals)

    heartbeat = asyncio.create_task(maintain_lease())
    receiver = asyncio.create_task(poll())
    try:
        done, _ = await asyncio.wait((heartbeat, receiver), return_when=asyncio.FIRST_COMPLETED)
        if heartbeat in done:
            heartbeat.result()  # Propagates lost ownership; stop receiver below.
        return receiver.result()
    finally:
        # Ask aiogram to cancel and join its own inner polling tasks. Directly
        # cancelling the top-level task alone can strand an inner listener.
        controlled_stop = receiver.done() and not receiver.cancelled()
        if not receiver.done():
            try:
                await asyncio.wait_for(dispatcher.stop_polling(), timeout=8)
                controlled_stop = True
            except (RuntimeError, asyncio.TimeoutError):
                pass
            except Exception as exc:
                logger.debug('Telegram receiver shutdown (%s)', type(exc).__name__)
            receiver.cancel()
        heartbeat.cancel()
        await asyncio.gather(receiver, heartbeat, return_exceptions=True)
        if controlled_stop:
            # Never reuse a released guard. If shutdown could not be verified,
            # keep it installed and fail closed for any straggling listener.
            try:
                bot.session.middleware.unregister(guard)
            except ValueError:
                pass
        try:
            await lease.release()  # Compare-and-delete: never releases another worker's lease.
        except Exception:
            logger.debug('Telegram receiver lease already expired or unavailable')
