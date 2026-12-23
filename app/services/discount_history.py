"""Administrative views of discount reservations, paid orders and released capacity."""
from datetime import datetime, timezone
import re
from zoneinfo import ZoneInfo

from sqlalchemy import String, and_, case, cast, func, literal, or_, select, union_all

from app.core.config import settings
from app.database.models import DiscountRelease, DiscountUsage, Order, User


def panel_time(value: datetime | None) -> str | None:
    if value is None:
        return None
    return value.replace(tzinfo=timezone.utc).astimezone(ZoneInfo(settings.TZ)).isoformat()


def parse_expiry(form, previous=None):
    """Old clients omit expiry. An explicit empty field or 'never' removes it."""
    mode = form.get('expiry_mode')
    if mode == 'never':
        return None
    if mode not in (None, 'at'):
        raise ValueError('Invalid expiration mode')
    if mode is None and 'expires_at' not in form:
        return previous
    raw = str(form.get('expires_at', '')).strip()
    if not raw and mode is None:
        return None
    if not re.fullmatch(r'\d{4}-\d\d-\d\dT\d\d:\d\d(?::\d\d(?:\.\d{1,6})?)?(?:Z|[+-](?:[01]\d|2[0-3]):[0-5]\d)?', raw):
        raise ValueError('Invalid expiration date and time')
    value = datetime.fromisoformat(raw.replace('Z', '+00:00'))
    if value.tzinfo is None:
        zone = ZoneInfo(settings.TZ)
        local = value.replace(tzinfo=zone)
        if local.utcoffset() != local.replace(fold=1).utcoffset():
            raise ValueError('Ambiguous or missing local time')
        value = local
    utc = value.astimezone(timezone.utc)
    # Reject boundary timestamps that overflow when displayed in the panel.
    utc.astimezone(ZoneInfo(settings.TZ))
    return utc.replace(tzinfo=None)


def discount_status(discount, now):
    if discount.archived_at is not None:
        return 'archived'
    if not discount.is_active:
        return 'inactive'
    if discount.expires_at and discount.expires_at <= now:
        return 'expired'
    return 'active'


def _records(discount_id):
    # Only the exact tagged sources identify an order. Legacy 'buy'/'renew'
    # rows cannot be attributed using a user's other orders or timestamps.
    order_id = cast(Order.id, String)
    source = DiscountUsage.source
    kind = case(
        (or_(source == 'renew', source == 'renew_order:' + order_id), 'renew'),
        (or_(source == 'buy', source == 'buy_order:' + order_id), 'buy'),
        (source == 'reseller', 'reseller'),
        else_='unknown',
    )
    status = case(
        (Order.id.is_(None), 'unknown'),
        (Order.status == 'paid', 'approved'),
        (Order.status.in_(['cancelled', 'canceled']), 'cancelled'),
        (Order.status == 'rejected', 'rejected'),
        (Order.status == 'failed', 'failed'),
        (and_(Order.status == 'waiting_receipt', Order.receipt_file_id.is_(None)), 'awaiting_receipt'),
        (Order.status.in_(['waiting_receipt', 'processing', 'miniapp_queued', 'pending',
                           'waiting_bridge', 'waiting_crypto']), 'pending'),
        else_='unknown',
    )
    current = select(
        DiscountUsage.id.label('event_id'), DiscountUsage.user_id, DiscountUsage.used_at,
        kind.label('kind'), status.label('status'), Order.id.label('order_id'), Order.amount_irt,
        literal(False).label('released'),
    ).select_from(DiscountUsage).outerjoin(Order, and_(
        Order.user_id == DiscountUsage.user_id,
        or_(source == 'buy_order:' + order_id, source == 'renew_order:' + order_id),
    )).where(DiscountUsage.discount_id == discount_id)
    released = select(
        DiscountRelease.id, DiscountRelease.user_id, DiscountRelease.used_at,
        DiscountRelease.source, DiscountRelease.status, DiscountRelease.order_id,
        DiscountRelease.amount_irt, literal(True),
    ).where(DiscountRelease.discount_id == discount_id)
    return union_all(current, released).cte('discount_events')


async def usage_history(session, discount, query, page, page_size, status_filter):
    records = _records(discount.id)
    event = records.c
    confirmed = event.status == 'approved'
    totals = (await session.execute(select(
        func.count(func.distinct(case((confirmed, event.user_id)))).label('users'),
        func.count(case((confirmed, 1))).label('uses'),
        func.count(case((event.status == 'unknown', 1))).label('unknown'),
        func.count(case((event.status.in_(['pending', 'awaiting_receipt']), 1))).label('pending'),
        func.count(case((event.released.is_(False), 1))).label('tracked'),
    ))).one()

    counted = select(
        records,
        func.count(case((confirmed, 1))).over(partition_by=event.user_id).label('user_uses'),
    ).cte('counted')
    row = counted.c
    selection = select(counted, User.telegram_id, User.username, User.full_name).outerjoin(
        User, User.id == row.user_id,
    )
    term = query.strip().lstrip('@#')
    if term:
        selection = selection.where(or_(
            User.full_name.icontains(term, autoescape=True),
            User.username.icontains(term, autoescape=True),
            cast(User.telegram_id, String).contains(term, autoescape=True),
            cast(row.order_id, String).contains(term, autoescape=True),
        ))
    if status_filter:
        selection = selection.where(row.status == status_filter)
    total = await session.scalar(select(func.count()).select_from(selection.subquery()))
    results = await session.execute(selection.order_by(
        row.used_at.desc(), row.released, row.event_id.desc(),
    ).offset((page - 1) * page_size).limit(page_size))
    items = [{
        'full_name': item.full_name, 'username': item.username, 'telegram_id': item.telegram_id,
        'used_at': panel_time(item.used_at), 'user_uses': item.user_uses,
        'kind': item.kind, 'order_id': item.order_id, 'amount_irt': item.amount_irt,
        'status': item.status,
    } for item in results]
    return {
        'ok': True, 'items': items, 'page': page, 'page_size': page_size, 'total': total,
        'timezone': settings.TZ, 'unique_users': totals.users, 'confirmed_uses': totals.uses,
        'pending': totals.pending, 'unknown': totals.unknown,
        'untracked': max(0, discount.used_count - totals.tracked),
        'used_count': discount.used_count,
        'remaining': max(0, discount.max_uses - discount.used_count) if discount.max_uses else None,
    }
