"""Deletion is a POST; referenced codes disappear from lists without losing orders."""
import asyncio
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock

from sqlalchemy import select

from test_discount_scopes import admin, form
from test_miniapp import client
from app.database.models import DiscountCode, DiscountRelease, DiscountUsage, Order
from app.services.discount_service import apply_discount_amount, release_order_discount_usage
from app.bot.handlers.public.reseller import apply_reseller_discount

ADMIN = '/admin/api/v2/discounts'
JSON = {'Accept': 'application/json'}


def test_unused_delete_is_real_and_name_can_be_reused(admin):
    api, sessions = admin
    assert api.post('/admin/discounts/add', data=form(), headers=JSON).status_code == 200
    did = api.get(ADMIN).json()['items'][0]['id']
    url = f'/admin/discounts/{did}/delete'
    assert api.get(url, headers=JSON).status_code == 405
    assert len(api.get(ADMIN).json()['items']) == 1
    assert api.post(url, headers=JSON).json()['message'] == 'Discount code deleted'
    assert api.get(ADMIN + '?include_archived=true').json()['items'] == []
    assert api.get(f'{ADMIN}/{did}/history').status_code == 404
    assert api.post('/admin/discounts/add', data=form(), headers=JSON).status_code == 200


def test_archived_pending_and_released_history_stay_intact(admin):
    api, sessions = admin
    async def seed():
        async with sessions() as s:
            d = DiscountCode(id=1, code='USED', discount_type='percent', value=20, used_count=1)
            s.add(d)
            await s.flush()
            s.add(DiscountUsage(discount_id=1, user_id=1, source='buy_order:2'))
            s.add(Order(id=2, user_id=1, plan_id=1, amount_irt=520000, payment_method='card:a',
                        status='waiting_receipt'))
            await s.commit()
    asyncio.run(seed())
    url = '/admin/discounts/1/delete'
    assert api.post(url, headers=JSON).json()['message'] == 'Discount removed from list; history archived'
    assert api.get(ADMIN).json()['items'] == []
    archived = api.get(ADMIN + '?include_archived=true').json()['items'][0]
    assert archived['status'] == 'archived' and not archived['is_active']
    history = f'{ADMIN}/1/history'
    assert api.get(history).json()['items'][0]['amount_irt'] == 520000
    duplicate = form(); duplicate['code'] = 'USED'
    assert api.post('/admin/discounts/add', data=duplicate, headers=JSON).status_code == 409
    assert api.post('/admin/discounts/1/edit', data=form(is_active='true'), headers=JSON).status_code == 409

    async def verify_and_release():
        async with sessions() as s:
            for fn in (apply_discount_amount, apply_reseller_discount):
                amount, error, obj = await fn(s, 'USED', 650000, 1)
                assert amount == 650000 and error and obj is None
            order = await s.get(Order, 2)
            assert order.status == 'waiting_receipt' and order.amount_irt == 520000
            assert await release_order_discount_usage(s, order, 'rejected')
            order.status = 'rejected'
            await s.commit()
        async with sessions() as s:
            assert (await s.get(DiscountCode, 1)).used_count == 0
            assert await s.scalar(select(DiscountRelease.order_id)) == 2
    asyncio.run(verify_and_release())
    assert api.post(url, headers=JSON).status_code == 200
    assert api.get(ADMIN + '?include_archived=true').json()['items'][0]['archived_at'] == archived['archived_at']
    assert api.get(history).json()['items'][0]['status'] == 'rejected'


def test_release_only_code_is_archived(admin):
    api, sessions = admin
    async def seed():
        async with sessions() as s:
            s.add(DiscountCode(id=1, code='RELEASED', discount_type='fixed', value=10, used_count=0))
            await s.flush()
            s.add(DiscountRelease(discount_id=1, user_id=1, source='buy', used_at=datetime.utcnow(),
                                  order_id=1, amount_irt=100, status='cancelled'))
            await s.commit()
    asyncio.run(seed())
    assert api.post('/admin/discounts/1/delete', headers=JSON).status_code == 200
    assert api.get(ADMIN).json()['items'] == []
    assert api.get(ADMIN + '?include_archived=true').json()['items'][0]['status'] == 'archived'
    assert api.get(f'{ADMIN}/1/history').json()['total'] == 1


def test_stale_telegram_toggle_cannot_revive_archived_code(admin, monkeypatch):
    from app.bot.handlers.admin import settings as handler
    api, sessions = admin
    async def seed():
        async with sessions() as s:
            s.add(DiscountCode(id=1, code='USED', discount_type='fixed', value=10, used_count=1))
            await s.commit()
    asyncio.run(seed())
    assert api.post('/admin/discounts/1/delete', headers=JSON).status_code == 200
    monkeypatch.setattr(handler, 'SessionLocal', sessions)
    monkeypatch.setattr(handler, 'admin', lambda _: True)
    monkeypatch.setattr(handler, 'discount_list', AsyncMock())
    asyncio.run(handler.discount_toggle(SimpleNamespace(data='discount:toggle:1', from_user=SimpleNamespace(id=1))))
    assert not api.get(ADMIN + '?include_archived=true').json()['items'][0]['is_active']
    api.app.dependency_overrides.clear()
    assert api.post('/admin/discounts/1/delete', headers=JSON).status_code in (401, 403)
