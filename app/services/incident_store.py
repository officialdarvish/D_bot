"""Transactional archive and bounded fallback for temporary database outages."""

import hashlib
import json
import logging
import os
import secrets
from datetime import datetime, timedelta
from pathlib import Path

from sqlalchemy import delete, select, text, update
from sqlalchemy.orm import undefer

from app.core.security import fernet
from app.database.models.core import ErrorIncident as Incident
from app.database.models.core import ErrorRetry, Setting
from app.services.incident_report import Report

log = logging.getLogger(__name__)
SPOOL = Path("/var/lib/dbot/backup/diagnostics")
POLICY_KEYS = ("error_days", "error_level", "error_daily_hour")
MINUTE = timedelta(minutes=1)


def policy(values):
    def number(key, low, high, default):
        try:
            n = int(values[key])
            if low <= n <= high:
                return n
        except (ValueError, TypeError, KeyError):
            pass
        return default

    return dict(
        days=number("error_days", 1, 30, 7),
        level=number("error_level", 1, 3, 3),
        hour=number("error_daily_hour", -1, 23, 9),
    )


async def read_policy(s):
    return policy(
        dict((await s.execute(select(Setting.key, Setting.value).where(Setting.key.in_(POLICY_KEYS)))).all())
    )


def fingerprint(r):
    # Never group purchases across orders, stages or destinations.
    key = [r.code, r.level, r.reason, r.ids]
    if r.code == 5301:
        key = ["sync", r.ids.get("server")]
    elif r.code in (5304, 5305) and r.ids.get("server"):
        key = ["snapshot", r.code, r.ids["server"], r.reason]
    elif r.code in (1002, 1003):
        key = ["telegram", "poll" if "fetch updates" in r.detail.lower() else "request", r.ids]
    elif not r.ids or r.code == 9900:
        key.append(r.detail.split(" | ", 1)[-1])
    return hashlib.sha256(json.dumps(key, sort_keys=True).encode()).hexdigest()


def write_private(path, data):
    SPOOL.mkdir(mode=0o700, exist_ok=True)
    if SPOOL.is_symlink() or SPOOL.stat().st_uid != os.geteuid() or SPOOL.stat().st_mode & 0o077:
        raise PermissionError("unsafe diagnostic directory")
    tmp = SPOOL / ("." + secrets.token_hex(10))
    try:
        with tmp.open("xb") as f:
            os.fchmod(f.fileno(), 0o600)
            f.write(fernet.encrypt(json.dumps(data).encode()))
            f.flush()
            os.fsync(f.fileno())
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)


def remember_route(route, options):
    try:
        path = SPOOL / "route"
        data = [route, options]
        if path.is_file() and json.loads(fernet.decrypt(path.read_bytes())) == data:
            return
    except Exception:
        pass
    try:
        write_private(SPOOL / "route", data)
    except OSError:
        log.warning("Diagnostic fallback storage unavailable")


def spool(report):
    """Fail closed if this installation has no previously confirmed routing policy."""
    route, options = json.loads(fernet.decrypt((SPOOL / "route").read_bytes()))
    if not route or len(list(SPOOL.glob("*.inc"))) >= 256:
        return False
    write_private(SPOOL / (report.ref + ".inc"), [route, options, report.seal()])
    return True


async def persist(s, r, route, options, summary, *, offline=False):
    created = datetime.fromisoformat(r.created)
    expiry = created + timedelta(days=options["days"])
    now = datetime.utcnow()
    if expiry <= now:
        return "expired"
    fp = fingerprint(r)
    if s.get_bind().dialect.name == "postgresql":
        await s.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": int(fp[:15], 16)})
    if offline and await s.scalar(select(Incident.id).where(Incident.ref == r.ref)):
        return "merged"
    if "order" not in r.ids and r.level != 1 and not offline:
        q = select(Incident).where(
            Incident.id.startswith(route),
            Incident.fingerprint == fp,
            Incident.expires > now,
            Incident.resolved.is_(None),
            Incident.delivery.in_(["sent", "pending", "filtered"]),
        )
        if r.code not in (5301, 1003):
            q = q.where(Incident.updated >= now - timedelta(minutes=10))
        old = await s.scalar(q.order_by(Incident.updated.desc()).limit(1).with_for_update())
        if old and (old.delivery != "filtered" or r.level > options["level"]):
            old.occurrences += 1
            old.updated = now
            if old.delivery == "sent":
                old.expires = expiry
            return "merged"
    ticket = route + secrets.token_hex(10)
    state = "filtered" if r.level > options["level"] else "pending"
    if state == "pending":
        if await s.scalar(select(ErrorRetry.id).offset(999).limit(1)):
            state = "overflow"
        else:
            s.add(
                ErrorRetry(
                    id=ticket, summary=summary, due=now if offline else now + 2 * MINUTE, expires=expiry
                )
            )
    s.add(
        Incident(
            id=ticket,
            ref=r.ref,
            code=r.code,
            level=r.level,
            title=r.title,
            lookup=" ".join(f"{k}={v}" for k, v in sorted(r.ids.items())),
            fingerprint=fp,
            payload=r.seal(),
            created=created,
            updated=created,
            expires=expiry,
            delivery=state,
            next_notice=now + 5 * MINUTE,
        )
    )
    return "filtered" if state == "filtered" else ticket


async def drain(factory, route, options):
    from app.services.error_backup import _safe_summary

    done = 0
    for path in sorted(SPOOL.glob("*.inc"), key=lambda p: p.stat().st_mtime):
        if done >= 10:
            break
        try:
            dest, old_opts, blob = json.loads(fernet.decrypt(path.read_bytes()))
            r = Report.open(blob)
        except Exception:
            if path.stat().st_mtime < (datetime.now() - timedelta(days=30)).timestamp():
                path.unlink(missing_ok=True)
            log.warning("Unreadable diagnostic spool entry")
            continue
        if route == dest:
            opts = dict(
                options,
                days=min(options["days"], old_opts["days"]),
                level=min(options["level"], old_opts["level"]),
            )
            done += 1
            async with factory.begin() as s:
                await persist(s, r, route, opts, _safe_summary(r.detail, r.ref), offline=True)
        elif (
            route and datetime.fromisoformat(r.created) + timedelta(days=old_opts["days"]) > datetime.utcnow()
        ):
            continue
        path.unlink(missing_ok=True)


async def finish(factory, ticket, status, message_id=None):
    async with factory.begin() as s:
        if status in ("sent", "off", "filtered"):
            await s.execute(delete(ErrorRetry).where(ErrorRetry.id == ticket))
            await s.execute(
                update(Incident)
                .where(Incident.id == ticket)
                .values(delivery=status, message_id=message_id, notified=1)
            )
        else:
            await s.execute(
                update(Incident)
                .where(Incident.id == ticket, Incident.delivery == "overflow")
                .values(delivery="failed")
            )


async def resolve_servers(factory, server_ids):
    now = datetime.utcnow()
    async with factory.begin() as s:
        await s.execute(
            update(Incident)
            .where(
                Incident.code == 5301,
                Incident.lookup.in_([f"server={sid}" for sid in server_ids]),
                Incident.resolved.is_(None),
            )
            .values(resolved=now, next_notice=now)
        )


async def load_report(s, ticket):
    row = await s.scalar(select(Incident).options(undefer(Incident.payload)).where(Incident.id == ticket))
    if row:
        r = Report.open(row.payload)
        if r.ref != row.ref:
            raise ValueError("Mismatched incident")
        return r
