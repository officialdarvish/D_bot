import asyncio
from unittest.mock import AsyncMock

import httpx
import pytest

from app import bot
from app.models import Dispatch, Outbox


@pytest.mark.parametrize('error,expected', [(None, 'sent'), (httpx.ReadTimeout('test'), 'review'),
                                             (httpx.ConnectTimeout('test'), 'retry')])
def test_one_claim_no_blind_resend(db, monkeypatch, error, expected):
    row = Outbox(kind='telegram_message', target='123', payload_json='{"text":"sample"}')
    db.add(row)
    db.commit()

    async def send(*args):
        with bot.SessionLocal() as other:
            assert other.get(Dispatch, 'out:' + row.id).state == 'sending'
        if error:
            raise error

    mock = AsyncMock(side_effect=send)
    monkeypatch.setattr(bot, 'send', mock)
    assert asyncio.run(bot.dispatch_one(None))
    assert not asyncio.run(bot.dispatch_one(None))
    mock.assert_awaited_once()
    db.refresh(row)
    assert row.delivered == (expected == 'sent')
    assert row.attempts == (16 if expected == 'review' else 1)
    trace = db.get(Dispatch, 'out:' + row.id)
    assert (trace.state if trace else None) == ('review' if expected == 'review' else None)


@pytest.mark.parametrize('error,state', [(None, 'done'), (TimeoutError(), 'review')])
def test_update_claim_is_durable(db, monkeypatch, error, state):
    handler = AsyncMock(side_effect=error)
    monkeypatch.setattr(bot, 'on_message', handler)
    for _ in range(2):
        asyncio.run(bot.receive_once(None, {'update_id': 7, 'message': {}}, {}))
    handler.assert_awaited_once()
    assert db.get(Dispatch, 'in:7').state == state


def test_overview_retains_cutoff_between_pages(db):
    from app.api import admin_overview
    from datetime import datetime
    db.add_all(Dispatch(id=str(i),state='review') for i in range(51))
    db.commit()
    first=admin_overview(db=db)
    assert first['page_totals']['review']==51 and first['more']
    db.add(Dispatch(id='newer',state='review'))
    db.commit()
    second=admin_overview(db=db,page=2,as_of=datetime.fromisoformat(first['as_of']))
    assert len(second['review'])==1 and not second['more']
    assert {row['id'] for row in first['review']+second['review']}=={str(i) for i in range(51)}
