"""Simulated Telegram transport, real archive, local recovery and authenticated web routes."""

from datetime import datetime, timedelta
from unittest.mock import AsyncMock

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import func, select
from sqlalchemy.orm import undefer

from app.api import admin_web
from app.api.incident_center import incident_router
from app.database import session
from app.database.models.core import ErrorIncident as Incident
from app.database.models.core import ErrorRetry, Order, Setting
from app.services import error_backup as delivery
from app.services import incident_notices as notices
from app.services import incident_store as store
from app.services.incident_report import Report
from test_receipts_lab import lab as lab


@pytest.fixture
async def archive(lab, monkeypatch, tmp_path):
    _, factory = lab
    monkeypatch.setattr(store, "SPOOL", tmp_path / "queue")
    monkeypatch.setattr(session, "SessionLocal", factory)
    monkeypatch.setattr(admin_web, "SessionLocal", factory)
    monkeypatch.setattr(admin_web, "_telegram_token", AsyncMock(return_value="123456:fixture"))
    monkeypatch.setattr(delivery, "_upload", AsyncMock(return_value={"ok": True, "message_id": 345}))
    monkeypatch.setattr(delivery, "_repeats", {})
    async with factory.begin() as s:
        s.add(Setting(key="backup_chat_id", value="-100987"))
        s.add(Setting(key="error_daily_hour", value="-1"))
    return factory


@pytest.mark.parametrize(
    "context,code",
    [
        ("Background admin approval delivery failed after paid order_id=12 stage=admin_menu", 4004),
        ("Background admin approval delivery failed after paid order_id=12 stage=record_delivery", 4003),
        ("Background admin approval delivery failed after paid order_id=12 stage=buyer_delivery", 4002),
        ("User revoke/regenerate service link failed", 4201),
        ("Admin public server inbound fetch failed", 5302),
        ("Failed to fetch updates - TelegramNetworkError", 1003),
        ("Receipt OCR failed order_id=77", 3102),
        ("Some new failure", 9900),
    ],
)
def test_report_classification(context, code):
    r = Report.make(context + "\nTraceback:\n  at xui.py\nTimeoutError")
    assert r.code == code and "زمان مجاز" in r.caption()
    assert "Traceback" not in r.caption() and r.ref in r.filename and r.ref in r.caption()
    assert len(r.caption()) < 1024


async def test_archive_full_retry_and_expiry(archive):
    delivery._upload.return_value = {"ok": False}
    detail = (
        "Background admin approval delivery failed after paid order_id=42 stage=buyer_delivery\nTraceback:\n"
        + "frame\n" * 200
    )
    assert (
        await delivery.send_error_log(
            detail + 'TimeoutError\npassword="private value"\nhttps://private.invalid/key'
        )
        == "queued"
    )
    initial = delivery._upload.await_args.args
    async with archive.begin() as s:
        row = await s.scalar(select(Incident).options(undefer(Incident.payload)))
        retry = await s.get(ErrorRetry, row.id)
        assert row.code == 4002 and row.level == 1 and row.delivery == "pending"
        assert "Traceback" not in row.payload + retry.summary
        assert "private" not in Report.open(row.payload).detail
        assert 6 < (retry.expires - datetime.utcnow()).total_seconds() / 86400 <= 7
        retry.due = datetime.utcnow() - timedelta(seconds=30)
    delivery._upload.return_value = {"ok": True, "message_id": 123}
    await delivery.retry_errors(None, archive)
    assert delivery._upload.await_args.args[4:] == initial[4:]
    assert "frame\n" * 200 in initial[4].decode()
    async with archive.begin() as s:
        assert not await s.get(ErrorRetry, row.id)
        stored = await s.get(Incident, row.id)
        assert stored.message_id == 123 and stored.delivery == "sent"
        stored.expires = datetime.utcnow()
    await delivery.retry_errors(None, archive)
    async with archive() as s:
        assert not await s.get(Incident, row.id)


async def test_fallback_is_encrypted_and_bound_to_destination(archive, monkeypatch):
    await delivery.retry_errors(None, archive)
    with monkeypatch.context() as m:
        m.setattr(delivery, "_enqueue", AsyncMock(side_effect=ConnectionError()))
        assert await delivery.send_error_log("Database error\nTraceback:\nmarker-14\notp=999991") == "queued"
    (file,) = list(store.SPOOL.glob("*.inc"))
    assert b"marker" not in file.read_bytes() and file.stat().st_mode & 0o077 == 0
    async with archive.begin() as s:
        (await s.get(Setting, "backup_chat_id")).value = "-100222"
    await delivery.retry_errors(None, archive)
    delivery._upload.assert_not_awaited()
    async with archive.begin() as s:
        (await s.get(Setting, "backup_chat_id")).value = "-100987"
    await delivery.retry_errors(None, archive)
    await delivery.retry_errors(None, archive)
    delivery._upload.assert_awaited_once()
    content = delivery._upload.await_args.args[4]
    assert b"marker-14" in content and b"999991" not in content and not file.exists()


async def test_group_only_same_server_resolve_and_reply_once(archive, monkeypatch):
    for server, expected in [(1, "sent"), (1, "merged"), (3, "sent")]:
        assert (
            await delivery.send_error_log(f"Server sync failed server_id={server} type=xui: timeout")
            == expected
        )
    await store.resolve_servers(archive, [1])
    async with archive() as s:
        first, other = list(await s.scalars(select(Incident).order_by(Incident.created)))
        assert first.occurrences == 2 and first.resolved and not other.resolved
    send = AsyncMock(return_value="sent")
    monkeypatch.setattr(delivery, "_deliver", send)
    await notices.notices(None, archive)
    await notices.notices(None, archive)
    send.assert_awaited_once()
    notice = send.await_args.args[0]
    assert notice.reply == 345 and first.ref in notice.text and "بسته شد" in notice.text


async def test_orders_independent_and_resolution_requires_evidence(archive, monkeypatch):
    for n in (11, 12):
        assert (
            await delivery.send_error_log(
                f"Background admin approval service provisioning failed order_id={n}"
            )
            == "sent"
        )
    async with archive.begin() as s:
        for n in (11, 12):
            s.add(
                Order(
                    id=n,
                    user_id=1,
                    status="paid",
                    amount_irt=100,
                    payment_method="card",
                    pricing_meta={"buyer_delivery_done": True, "attachment_pending": n == 12},
                )
            )
    monkeypatch.setattr(delivery, "_deliver", AsyncMock(return_value="sent"))
    await notices.notices(None, archive)
    async with archive() as s:
        one, two = list(await s.scalars(select(Incident).order_by(Incident.created)))
        assert one.resolved and not two.resolved


async def test_policy_filter_and_daily_digest(archive, monkeypatch):
    async with archive.begin() as s:
        s.add(Setting(key="error_level", value="1"))
        (await s.get(Setting, "error_daily_hour")).value = "0"
    assert await delivery.send_error_log("Telegram timeout") == "filtered"
    delivery._upload.assert_not_awaited()
    send = AsyncMock(return_value="sent")
    monkeypatch.setattr(delivery, "_deliver", send)
    await notices.notices(None, archive)
    await notices.notices(None, archive)
    send.assert_awaited_once()
    assert "گزارش روزانه" in send.await_args.args[0].text
    async with archive.begin() as s:
        s.add(Setting(key="error_log_mode", value="off"))
    assert await delivery.send_error_log("Internal failure") == "off"
    async with archive() as s:
        assert await s.scalar(select(func.count(Incident.id))) == 1


async def test_web_auth_archive_download_and_policy(archive):
    app = FastAPI()
    app.include_router(incident_router(admin_web._auth_user))
    path = "/admin/api/v2/incidents"
    await delivery.send_error_log(
        "Server sync failed server_id=17\nTraceback:\nmarker-444\nAuthorization: Bearer private"
    )
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="https://test") as client:
        assert (await client.get(path)).status_code == 401
        assert (await client.get(path + "/ABC/file")).status_code == 401
        assert (await client.post(path + "/ABC/resolve")).status_code == 401
        app.dependency_overrides[admin_web._auth_user] = lambda: "owner"
        res = await client.get(path, params={"q": "server=17", "status": "open"})
        assert res.status_code == 200 and "marker-444" not in res.text
        (row,) = res.json()["items"]
        key = path + "/" + row["ref"]
        file = await client.get(key + "/file")
        assert (
            "marker-444" in file.text
            and "private" not in file.text
            and "no-store" in file.headers["cache-control"]
        )
        assert row["ref"] in file.headers["content-disposition"]
        assert (await client.post(key + "/resolve")).json()["ok"]
        assert (await client.get(path + "?status=open")).json()["total"] == 0
        assert (await client.post(path + "/policy", data=dict(days=0, level=1, hour=0))).status_code == 422
        assert (await client.post(path + "/policy", data=dict(days=12, level=2, hour=16))).status_code == 200
        assert (await client.get(path)).json()["policy"] == dict(days=12, level=2, hour=16)


def test_actor_id_is_not_a_telegram_transport_failure():
    from app.services.network_errors import telegram_timeout

    text = "Unhandled bot handler exception telegram_id=1256"
    assert Report.make(text).code == 1203
    assert Report.make("Unknown failure telegram_id=1256").code == 9900
    assert not telegram_timeout(TimeoutError(), "Test account provisioning failed telegram_id=1256")
    assert telegram_timeout(TimeoutError(), "Telegram connection unavailable telegram_id=1256")


def test_catalogue_provides_a_persian_next_step_for_every_known_code():
    from app.services.incident_report import ACTIONS, RULES

    for code, _, title, *_ in RULES:
        assert any("\u0600" <= ch <= "\u06ff" for ch in title)
        assert any("\u0600" <= ch <= "\u06ff" for ch in ACTIONS[code])


def test_provider_independent_errors_do_not_claim_an_unverified_cause():
    from app.bot.error_reporting import _error_reason_fa

    assert "سنایی" not in _error_reason_fa(RuntimeError("401 Unauthorized"))
    assert "تکراری" not in _error_reason_fa(RuntimeError("IntegrityError: foreign key"))
