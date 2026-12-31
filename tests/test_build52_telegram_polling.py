"""Flood handling on the real aiogram request path, without live Telegram."""
import asyncio
import os
import secrets
import time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from aiogram import Bot, Dispatcher
from aiogram.client.session.base import BaseSession
from aiogram.exceptions import TelegramConflictError, TelegramRetryAfter
from aiogram.methods import DeleteWebhook, GetUpdates, SendMessage
from aiogram.types import Update
from aiogram.utils.backoff import Backoff

from app.services import telegram_polling as polling


class Clock:
    def __init__(self):
        self.now = 0.0
        self.sleeps = []

    def __call__(self):
        return self.now

    async def sleep(self, seconds):
        self.sleeps.append(seconds)
        self.now += seconds


class TestRedis:
    __test__ = False

    def __init__(self, clock):
        self.clock = clock
        self.owners = {}
        self.expiry = {}
        self.verify_failed = False

    async def pttl(self, key):
        until = self.expiry.get(key)
        return -2 if until is None or until <= self.clock() else round((until - self.clock()) * 1000)

    async def eval(self, script, nkeys, key, ms):
        assert script == polling.SAVE_COOLDOWN and nkeys == 1
        current=await self.pttl(key)
        if current == -1:
            return -1
        if current < ms:
            self.expiry[key]=self.clock()+ms/1000
            return ms
        return current

    def lock(self, key, *, timeout, blocking_timeout, thread_local):
        assert timeout == polling.LEASE_SECONDS and blocking_timeout == 0 and thread_local is False
        redis = self
        owner = object()

        class Lock:
            async def acquire(self, *, blocking=False):
                if key in redis.owners:
                    return False
                redis.owners[key] = owner
                return True

            async def reacquire(self):
                if redis.verify_failed or redis.owners.get(key) is not owner:
                    raise RuntimeError('lost lease')
                return True

            async def release(self):
                if redis.owners.get(key) is not owner:
                    raise RuntimeError('different owner')
                del redis.owners[key]
                return True

        return Lock()


async def guard(clock, redis=None, *, ident=42):
    redis = redis or TestRedis(clock)
    lock = redis.lock(f'dbot:telegram:poller:{ident}', timeout=polling.LEASE_SECONDS,
                       blocking_timeout=0, thread_local=False)
    assert await lock.acquire(blocking=False)
    return polling.PollingGuard(redis, lock, ident, clock=clock, sleep=clock.sleep, jitter=lambda:1.5)


@pytest.mark.parametrize('retry_after', [5, 65, 3600])
async def test_exact_flood_wait_never_shortened_by_aiogram(retry_after):
    clock = Clock(); receiver = await guard(clock)
    times=[]
    method = GetUpdates(timeout=50)
    async def request(bot, method):
        times.append(clock())
        if len(times) == 1:
            raise TelegramRetryAfter(method, 'Flood control exceeded', retry_after)
        return [Update(update_id=1)]
    with pytest.raises(TelegramRetryAfter):
        await receiver(request, None, method)
    await clock.sleep(2)  # Simulate dispatcher trying again too early.
    result=await receiver(request, None, method)
    assert result[0].update_id == 1
    assert times == [0, retry_after+1.5]
    assert max(clock.sleeps) <= polling.LEASE_RENEW_SECONDS


async def test_flood_deadline_survives_restart_and_conflict_waits():
    clock = Clock(); redis = TestRedis(clock); first = await guard(clock, redis)
    method = GetUpdates(timeout=50)
    error = AsyncMock(side_effect=TelegramRetryAfter(method, '429', 30))
    with pytest.raises(TelegramRetryAfter):
        await first(error, None, method)
    await first.lease.release()
    second = await guard(clock, redis)
    async def conflict(bot, method):
        assert clock() >= 31.5
        raise TelegramConflictError(method, 'Terminated by another getUpdates request')
    with pytest.raises(TelegramConflictError):
        await second(conflict, None, method)
    success = AsyncMock(return_value=[])
    await second(success, None, method)
    assert clock() == 31.5 + polling.CONFLICT_WAIT_SECONDS + 1.5
    assert success.await_count == 1


async def test_other_methods_are_not_delayed_or_replayed():
    clock = Clock(); receiver = await guard(clock)
    method = SendMessage(chat_id=1, text='test')
    response = AsyncMock(side_effect=TelegramRetryAfter(method, '429', 60))
    with pytest.raises(TelegramRetryAfter):
        await receiver(response, None, method)
    assert response.await_count == 1 and clock() == 0
    assert receiver.not_before == 0 and not receiver.redis.expiry


async def test_fast_empty_response_cannot_create_busy_loop_but_updates_are_immediate():
    clock=Clock(); receiver=await guard(clock)
    method=GetUpdates(timeout=50); times=[]
    async def call(bot, method):
        times.append(clock())
        return [] if len(times) == 1 else [Update(update_id=len(times))]
    for _ in range(3):
        await receiver(call, None, method)
    assert times==[0, 1, 1]


async def test_lost_lease_and_unavailable_cooldown_fail_closed():
    clock=Clock(); receiver=await guard(clock)
    receiver.redis.verify_failed=True
    call=AsyncMock(return_value=[])
    with pytest.raises(polling.PollingLeaseUnavailable):
        await receiver(call, None, GetUpdates(timeout=50))
    call.assert_not_awaited()
    receiver.redis.verify_failed=False
    receiver.redis.pttl=AsyncMock(side_effect=RuntimeError('offline'))
    with pytest.raises(polling.PollingLeaseUnavailable):
        await receiver(call, None, GetUpdates(timeout=50))
    call.assert_not_awaited()


class ScriptedSession(BaseSession):
    def __init__(self, clock):
        super().__init__(timeout=20)
        self.clock=clock
        self.requests=[]

    async def close(self):
        pass

    async def stream_content(self, *args, **kwargs):
        if False:
            yield b''

    async def make_request(self, bot, method, timeout=None):
        self.requests.append((self.clock(), method.timeout, timeout, method.offset))
        if len(self.requests) == 1:
            raise TelegramRetryAfter(method, 'flood', 5)
        return [Update(update_id=len(self.requests)+100)]


async def test_real_aiogram_listener_preserves_timeout_offset_and_retry_after(monkeypatch):
    clock=Clock(); receiver=await guard(clock)
    session=ScriptedSession(clock)
    session.middleware(receiver)
    bot=Bot(token='42:fixture-token', session=session)
    # The dispatcher may attempt an early retry; the actual session middleware
    # must enforce the Telegram-specified deadline regardless of its backoff.
    async def short_backoff(self):
        await clock.sleep(2)
    monkeypatch.setattr(Backoff, 'asleep', short_backoff)
    stream=Dispatcher._listen_updates(bot, polling_timeout=polling.POLLING_TIMEOUT_SECONDS,
                                      backoff_config=polling.NETWORK_BACKOFF)
    try:
        assert (await anext(stream)).update_id == 102
        assert (await anext(stream)).update_id == 103
    finally:
        await stream.aclose()
        await session.close()
    assert session.requests == [(0,50,70,None),(6.5,50,70,None),(6.5,50,70,103)]


class FakeDispatcher:
    def __init__(self):
        self.started=asyncio.Event(); self.stop=asyncio.Event(); self.settings=None

    async def start_polling(self, bot, **kw):
        self.settings=kw
        self.started.set()
        await self.stop.wait()

    async def stop_polling(self):
        self.stop.set()


class FakeBot:
    def __init__(self, ident):
        from aiogram.client.session.middlewares.manager import RequestMiddlewareManager
        self.id=ident
        self.session=SimpleNamespace(middleware=RequestMiddlewareManager())
        self.delete_webhook=AsyncMock()


async def test_duplicate_worker_cannot_start_or_delete_webhook_and_independent_bot_can():
    redis=TestRedis(Clock()); primary=FakeBot(42); other=FakeBot(42); backup=FakeBot(43)
    dp=FakeDispatcher(); backup_dp=FakeDispatcher()
    startup=AsyncMock()
    task=asyncio.create_task(polling.run_guarded_polling(dp, primary, redis, on_owned=startup))
    second=None
    try:
        await asyncio.wait_for(dp.started.wait(), timeout=2)
        with pytest.raises(polling.PollingLeaseUnavailable):
            await polling.run_guarded_polling(FakeDispatcher(), other, redis, on_owned=AsyncMock(side_effect=AssertionError()))
        other.delete_webhook.assert_not_awaited()
        startup.assert_awaited_once()
        primary.delete_webhook.assert_awaited_once_with(drop_pending_updates=False)
        assert dp.settings['polling_timeout']==50
        assert dp.settings['backoff_config'].min_delay==2 and dp.settings['backoff_config'].max_delay==60
        second=asyncio.create_task(polling.run_guarded_polling(backup_dp, backup, redis, handle_signals=False))
        await asyncio.wait_for(backup_dp.started.wait(), timeout=2)
        assert backup_dp.settings['handle_signals'] is False
    finally:
        dp.stop.set(); backup_dp.stop.set()
        await task
        if second:
            await second
    assert not redis.owners
    assert len(primary.session.middleware)==len(backup.session.middleware)==0


async def test_startup_flood_wait_preserves_pending_updates(monkeypatch):
    clock=Clock(); redis=TestRedis(clock); bot=FakeBot(42); dp=FakeDispatcher()
    original=polling.PollingGuard
    monkeypatch.setattr(polling,'PollingGuard',lambda redis, lease, ident: original(
        redis,lease,ident,clock=clock,sleep=clock.sleep,jitter=lambda:1.5))
    calls=[]
    async def delete_webhook(*,drop_pending_updates):
        assert drop_pending_updates is False
        calls.append(clock())
        if len(calls)==1:
            raise TelegramRetryAfter(DeleteWebhook(drop_pending_updates=False),'429',5)
        return True
    bot.delete_webhook=delete_webhook
    dp.stop.set()  # A completed startup need not run a real listener in this test.
    await polling.run_guarded_polling(dp,bot,redis)
    assert calls==[0,6.5] and dp.started.is_set() and not redis.owners


async def test_lost_ownership_stops_receiver_without_releasing_another_owners_lock(monkeypatch):
    redis=TestRedis(Clock()); bot=FakeBot(42); dp=FakeDispatcher()
    monkeypatch.setattr(polling, 'LEASE_RENEW_SECONDS', .01)
    task=asyncio.create_task(polling.run_guarded_polling(dp, bot, redis))
    await asyncio.wait_for(dp.started.wait(), timeout=2)
    new_owner=object(); redis.owners['dbot:telegram:poller:42']=new_owner
    with pytest.raises(polling.PollingLeaseUnavailable):
        await asyncio.wait_for(task,timeout=2)
    assert dp.stop.is_set() and redis.owners['dbot:telegram:poller:42'] is new_owner


async def test_secondary_same_bot_id_is_never_started(monkeypatch):
    from app.bot import backup_bot
    stop=asyncio.Event()
    monkeypatch.setattr(backup_bot.settings, 'BOT_TOKEN', '42:current-token')
    async def token():
        stop.set()
        return '42:old-token'
    monkeypatch.setattr(backup_bot,'_read_secondary_token',token)
    connect=AsyncMock(side_effect=AssertionError('same bot ID must not connect'))
    monkeypatch.setattr(backup_bot,'get_connection_config',connect)
    await backup_bot.backup_bot_supervisor(stop, TestRedis(Clock()))
    connect.assert_not_awaited()
    assert polling.same_bot_identity('42:a','42:b')
    assert not polling.same_bot_identity('42:a','43:b')


def test_production_receivers_use_guard():
    root=Path(__file__).parents[1]
    main=(root/'app/main.py').read_text()
    backup=(root/'app/bot/backup_bot.py').read_text()
    assert 'await run_guarded_polling(dp, bot, redis, on_owned=start_owned_runtime)' in main
    assert 'run_guarded_polling(dp, bot, redis, handle_signals=False)' in backup
    assert 'dp.start_polling(' not in main and 'dp.start_polling(' not in backup


@pytest.mark.skipif(not os.environ.get('DBOT_TEST_REDIS_URL'), reason='Requires disposable Redis')
async def test_real_redis_lease_exclusion_and_flood_cooldown_survive_restart():
    """Use isolated Redis only (the release workflow provides a throwaway server)."""
    from redis.asyncio import Redis
    redis=Redis.from_url(os.environ['DBOT_TEST_REDIS_URL'])
    ident=secrets.randbelow(10**12)+1
    owner_key=f'dbot:telegram:poller:{ident}'
    cooldown_key=f'dbot:telegram:poll-cooldown:{ident}'
    old=redis.lock(owner_key,timeout=polling.LEASE_SECONDS,blocking_timeout=0,thread_local=False)
    new=redis.lock(owner_key,timeout=polling.LEASE_SECONDS,blocking_timeout=0,thread_local=False)
    try:
        assert await old.acquire(blocking=False)
        assert not await new.acquire(blocking=False)
        first=polling.PollingGuard(redis,old,ident,jitter=lambda:1.0)
        await first.defer(3)
        before=await redis.pttl(cooldown_key)
        assert 2000 <= before <= 4000
        # An attempted shorter cooldown cannot overwrite the longer deadline.
        tick=time.monotonic()
        await redis.eval(polling.SAVE_COOLDOWN,1,cooldown_key,200)
        after=await redis.pttl(cooldown_key)
        assert after >= before-int((time.monotonic()-tick)*1000)-150
        await old.release()
        assert await new.acquire(blocking=False)
        with pytest.raises(polling.PollingLeaseUnavailable):
            await first.verify_lease()
        second=polling.PollingGuard(redis,new,ident,jitter=lambda:1.0)
        current=await redis.pttl(cooldown_key)
        started=time.monotonic()
        calls=AsyncMock(return_value=[])
        await asyncio.wait_for(second(calls,None,GetUpdates(timeout=50)),timeout=8)
        assert time.monotonic()-started >= current/1000-.05
        calls.assert_awaited_once()
        await new.release()
    finally:
        # Unique fixture-only keys on the throwaway Redis, never project data.
        await redis.delete(owner_key,cooldown_key)
        await redis.aclose()
