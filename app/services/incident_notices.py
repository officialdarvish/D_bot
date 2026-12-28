"""One scheduler job in the bot process. Never retry a purchase or a provider action."""

import logging
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from sqlalchemy import func, or_, select, update

from app.core.config import settings
from app.database.models.core import ErrorIncident as Incident
from app.database.models.core import ErrorRetry, Order, Server, Setting
from app.services import error_backup as delivery
from app.services.incident_report import LEVELS
from app.services.incident_store import MINUTE, read_policy

log = logging.getLogger(__name__)


_last_poll = None


def record_successful_poll():
    global _last_poll
    _last_poll = datetime.utcnow()


async def reconcile(s, now):
    if _last_poll:
        await s.execute(
            update(Incident)
            .where(Incident.code == 1003, Incident.updated < _last_poll, Incident.resolved.is_(None))
            .values(resolved=_last_poll, next_notice=now)
        )
    rows = list(
        await s.scalars(
            select(Incident).where(
                Incident.resolved.is_(None),
                Incident.code.in_([4001, 4002, 4003, 3302, 4008]),
                Incident.lookup.contains("order="),
            )
        )
    )
    groups = {}
    for row in rows:
        number = int(row.lookup.split("order=")[1].split()[0])
        if 0 < number < 2**63:
            groups.setdefault(number, []).append(row)
    if not groups:
        return
    for oid, meta in await s.execute(
        select(Order.id, Order.pricing_meta).where(Order.id.in_(groups.keys()), Order.status == "paid")
    ):
        if (meta or {}).get("buyer_delivery_done") and not meta.get("attachment_pending"):
            for row in groups[oid]:
                row.resolved = now
                row.next_notice = now


async def digest(s, route, now):
    count = func.count(Incident.id)
    scoped = [Incident.id.startswith(route), Incident.expires > now]
    totals = dict(
        (
            await s.execute(
                select(Incident.level, count)
                .where(*scoped, Incident.created >= now - timedelta(days=1))
                .group_by(Incident.level)
            )
        ).all()
    )
    unresolved = await s.scalar(select(count).where(*scoped, Incident.resolved.is_(None)))
    resolved = await s.scalar(select(count).where(*scoped, Incident.resolved >= now - timedelta(days=1)))
    pending = await s.scalar(select(func.count(ErrorRetry.id)).where(ErrorRetry.id.startswith(route)))
    from sqlalchemy import distinct

    affected = await s.scalar(
        select(func.count(distinct(Incident.lookup))).where(
            *scoped,
            Incident.resolved.is_(None),
            Incident.code.in_([4002, 4003, 4008]),
            Incident.lookup.contains("order="),
        )
    )
    servers = await s.scalar(select(func.count(Server.id)).where(Server.is_active.is_(True)))
    lines = [
        "📊 گزارش روزانه D BOT · ۲۴ ساعت اخیر",
        "رخدادهای جدید",
        *(f"{LEVELS[i]}  {totals.get(i, 0)}" for i in [1, 2, 3]),
        f"🟢 بسته‌شده در این بازه  {resolved}",
        f"باز در کل آرشیو  {unresolved}",
        f"موارد باز تحویل پس از پرداخت  {affected}",
        f"فایل در صف ارسال  {pending}",
        f"سرورهای فعال در تنظیمات  {servers}",
    ]
    critical = list(
        await s.scalars(
            select(Incident.ref)
            .where(*scoped, Incident.resolved.is_(None), Incident.level == 1)
            .order_by(Incident.updated.desc())
            .limit(5)
        )
    )
    if critical:
        lines.append("نیازمند بررسی\n" + " · ".join("INC-" + ref for ref in critical))
    return "\n".join(lines)


async def notices(bot, factory=None):
    from app.database.session import SessionLocal

    factory = factory or SessionLocal
    token = delivery._delivering.set(True)
    try:
        now = datetime.utcnow()
        local = now.replace(tzinfo=timezone.utc).astimezone(ZoneInfo(settings.TZ))
        async with factory.begin() as s:
            route = await delivery._destination_id(s)
            if not route:
                return
            options = await read_policy(s)
            await reconcile(s, now)
            rows = list(
                await s.scalars(
                    select(Incident)
                    .where(
                        Incident.id.startswith(route),
                        Incident.expires > now,
                        Incident.delivery == "sent",
                        Incident.level <= options["level"],
                        Incident.next_notice <= now,
                        Incident.closed_notice.is_(False),
                        or_(Incident.resolved.is_not(None), Incident.occurrences > Incident.notified),
                    )
                    .order_by(Incident.next_notice)
                    .limit(5)
                    .with_for_update(skip_locked=True)
                )
            )
            for row in rows:
                row.next_notice = now + 5 * MINUTE
            daily = None
            day = str(local.date())
            if 0 <= options["hour"] <= local.hour:
                recent = await s.get(Setting, "error_digest_sent")
                if not recent or recent.value != day:
                    daily = await digest(s, route, now)
        if (
            daily
            and await delivery._deliver(delivery.Notice(daily), bot, False, expected_destination=route)
            == "sent"
        ):
            async with factory.begin() as s:
                await s.merge(Setting(key="error_digest_sent", value=day))
        for row in rows:
            if row.resolved:
                elapsed = int((row.resolved - row.created).total_seconds() // 60)
                state = f"🟢 رخداد بسته شد · زمان تا ثبت رفع {elapsed} دقیقه"
            else:
                state = "🔁 تکرار خطا"
            msg = f"{state}\n{row.title}\nDB-{row.code} · INC-{row.ref}\nتعداد رخدادها  {row.occurrences}"
            if (
                await delivery._deliver(
                    delivery.Notice(msg, row.message_id), bot, False, expected_destination=route
                )
                == "sent"
            ):
                async with factory.begin() as s:
                    await s.execute(
                        update(Incident)
                        .where(Incident.id == row.id)
                        .values(notified=row.occurrences, closed_notice=bool(row.resolved))
                    )
    except Exception as exc:
        log.warning("Diagnostic notices delayed (%s)", type(exc).__name__)
    finally:
        delivery._delivering.reset(token)
