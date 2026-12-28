"""Authenticated admin views. Never expose raw database rows or unredacted input."""

from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from cryptography.fernet import InvalidToken
from fastapi import APIRouter, Depends, Form, HTTPException, Query, Response
from sqlalchemy import func, select

from app.core.config import settings
from app.database.models.core import ErrorIncident as Incident
from app.database.models.core import ErrorRetry
from app.services import incident_store as store
from app.services.error_backup import _destination_id


def incident_router(auth):
    router = APIRouter(prefix="/admin/api/v2/incidents", dependencies=[Depends(auth)])

    @router.get("")
    async def history(
        response: Response,
        q: str = Query("", max_length=80),
        status: str = Query("all", pattern="^(all|open|resolved|pending|failed)$"),
        level: int = Query(0, ge=0, le=3),
        day: str = "",
        page: int = Query(1, ge=1, le=100000),
    ):
        from app.api.admin_web import SessionLocal

        response.headers["Cache-Control"] = "no-store"
        now = datetime.utcnow()
        live = Incident.expires > now
        filters = [live]
        key = q.strip().upper().removeprefix("INC-").removeprefix("DB-").lstrip("#")
        if key:
            filters.append(
                Incident.ref.contains(key, autoescape=True)
                | Incident.lookup.contains(key.lower(), autoescape=True)
                | Incident.title.contains(key, autoescape=True)
                | (Incident.code == int(key) if key.isdecimal() and len(key) == 4 else False)
            )
        if status == "open":
            filters.append(Incident.resolved.is_(None))
        elif status == "resolved":
            filters.append(Incident.resolved.is_not(None))
        elif status == "pending":
            filters.append(Incident.delivery == "pending")
        elif status == "failed":
            filters.append(Incident.delivery.in_(["failed", "overflow"]))
        if level:
            filters.append(Incident.level == level)
        if day:
            try:
                local = datetime.strptime(day, "%Y-%m-%d").replace(tzinfo=ZoneInfo(settings.TZ))
                start, end = [
                    dt.astimezone(timezone.utc).replace(tzinfo=None)
                    for dt in (local, local + timedelta(days=1))
                ]
            except (ValueError, OverflowError):
                raise HTTPException(422, "Invalid date")
            filters.extend([Incident.created >= start, Incident.created < end])
        async with SessionLocal() as s:
            route = await _destination_id(s)
            options = await store.read_policy(s)
            count = func.count(Incident.id)
            total = await s.scalar(select(count).where(*filters))
            levels = dict(
                (
                    await s.execute(
                        select(Incident.level, count)
                        .where(live, Incident.resolved.is_(None))
                        .group_by(Incident.level)
                    )
                ).all()
            )
            closed = await s.scalar(select(count).where(live, Incident.resolved.is_not(None)))
            stmt = select(Incident, ErrorRetry.attempts, ErrorRetry.due).outerjoin(
                ErrorRetry, ErrorRetry.id == Incident.id
            )
            rows = await s.execute(
                stmt.where(*filters)
                .order_by(Incident.updated.desc(), Incident.id)
                .offset((page - 1) * 25)
                .limit(25)
            )
            items = [
                dict(
                    ref=r.ref,
                    code=r.code,
                    level=r.level,
                    title=r.title,
                    ids=r.lookup,
                    created=r.created.isoformat() + "Z",
                    updated=r.updated.isoformat() + "Z",
                    resolved=r.resolved.isoformat() + "Z" if r.resolved else None,
                    delivery=r.delivery,
                    count=r.occurrences,
                    attempts=tries,
                    due=due.isoformat() + "Z" if due else None,
                    same_route=bool(route and r.id.startswith(route)),
                )
                for r, tries, due in rows
            ]
        return dict(
            ok=True,
            items=items,
            total=total,
            open=levels,
            closed=closed,
            policy=options,
            timezone=settings.TZ,
            local_pending=len(list(store.SPOOL.glob("*.inc"))),
        )

    @router.post("/policy")
    async def save_policy(
        days: int = Form(..., ge=1, le=30),
        level: int = Form(..., ge=1, le=3),
        hour: int = Form(..., ge=-1, le=23),
    ):
        from app.api.admin_web import _save_settings_map

        await _save_settings_map(dict(error_days=days, error_level=level, error_daily_hour=hour))
        return {"ok": True}

    @router.get("/{ref}/file")
    async def download(ref: str):
        from app.api.admin_web import SessionLocal

        async with SessionLocal() as s:
            ticket = await s.scalar(
                select(Incident.id).where(Incident.ref == ref, Incident.expires > datetime.utcnow())
            )
            if not ticket:
                raise HTTPException(404, "Incident unavailable")
            try:
                report = await store.load_report(s, ticket)
            except (InvalidToken, ValueError, TypeError):
                raise HTTPException(409, "Report could not be decrypted")
            if not report:
                raise HTTPException(404, "Incident unavailable")
            return Response(
                report.document(),
                media_type="text/plain",
                headers={
                    "Cache-Control": "private, no-store",
                    "X-Content-Type-Options": "nosniff",
                    "Content-Disposition": f'attachment; filename="{report.filename}"',
                },
            )

    @router.post("/{ref}/{action}")
    async def manage(ref: str, action: str):
        from app.api.admin_web import SessionLocal

        now = datetime.utcnow()
        async with SessionLocal.begin() as s:
            row = await s.scalar(
                select(Incident).where(Incident.ref == ref, Incident.expires > now).with_for_update()
            )
            if not row:
                raise HTTPException(404, "Incident unavailable")
            if action == "resolve":
                if not row.resolved:
                    row.resolved = now
                    row.next_notice = now
            elif action == "retry":
                route = await _destination_id(s)
                retry = await s.get(ErrorRetry, row.id, with_for_update=True)
                if (
                    not route
                    or not row.id.startswith(route)
                    or not retry
                    or row.created > now - timedelta(seconds=30)
                ):
                    raise HTTPException(409, "Retry unavailable")
                retry.due = now
            else:
                raise HTTPException(404, "Invalid action")
        return {"ok": True}

    return router
