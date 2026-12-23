from __future__ import annotations

from datetime import datetime

from sqlalchemy import func, select

from app.database.models import DiscountCode, DiscountRelease, DiscountUsage, Order, Plan


async def apply_discount_amount(
    session,
    code: str | None,
    amount: int,
    user_id: int | None = None,
    source: str = 'buy',
    server_id: int | None = None,
    *,
    plan_id: int | None = None,
) -> tuple[int, str | None, DiscountCode | None]:
    """Validate a discount code and return the payable amount.

    ``source`` is stored only when the usage is finalized. Validation rules are
    shared by new purchases, renewals, and any other public checkout flow.
    """
    if not code:
        return int(amount or 0), None, None

    clean = str(code).strip().upper().replace(' ', '')
    discount = (
        await session.execute(
            select(DiscountCode).where(
                func.upper(DiscountCode.code) == clean,
                DiscountCode.is_active == True,  # noqa: E712
                DiscountCode.archived_at.is_(None),
            ).with_for_update()
        )
    ).scalar_one_or_none()

    if not discount:
        return int(amount or 0), 'کد تخفیف معتبر نیست.', None
    if discount.expires_at and discount.expires_at <= datetime.utcnow():
        return int(amount or 0), 'کد تخفیف منقضی شده است.', None
    if discount.max_uses and discount.used_count >= discount.max_uses:
        return int(amount or 0), 'ظرفیت استفاده از این کد تکمیل شده است.', None

    allowed_servers: list[int] = []
    try:
        allowed_servers = [
            int(value)
            for value in (getattr(discount, 'allowed_server_ids', None) or [])
            if int(value) > 0
        ]
    except (TypeError, ValueError):
        allowed_servers = []

    if allowed_servers and (not server_id or int(server_id) not in allowed_servers):
        return int(amount or 0), 'این کد تخفیف برای سرور انتخابی شما فعال نیست.', None

    # Resolve the authoritative plan/category from storage; never trust a client category.
    allowed_categories = getattr(discount, 'allowed_category_ids', None) or []
    allowed_plans = getattr(discount, 'allowed_plan_ids', None) or []
    if allowed_categories or allowed_plans:
        plan = await session.get(Plan, plan_id) if plan_id else None
        if not plan:
            return int(amount or 0), 'این کد تخفیف برای پلن انتخابی شما فعال نیست.', None
        if allowed_plans and plan.id not in allowed_plans:
            return int(amount or 0), 'این کد تخفیف برای پلن انتخابی شما فعال نیست.', None
        if allowed_categories and plan.category_id not in allowed_categories:
            return int(amount or 0), 'این کد تخفیف برای دسته‌بندی انتخابی شما فعال نیست.', None

    if user_id and getattr(discount, 'per_user_limit', 1):
        used_by_user = (
            await session.execute(
                select(func.count(DiscountUsage.id)).where(
                    DiscountUsage.discount_id == discount.id,
                    DiscountUsage.user_id == user_id,
                )
            )
        ).scalar() or 0
        if used_by_user >= discount.per_user_limit:
            return (
                int(amount or 0),
                f'شما قبلاً از این کد {used_by_user} بار استفاده کرده‌اید و سقف استفاده شما تکمیل شده است.',
                None,
            )

    base_amount = max(int(amount or 0), 0)
    if discount.discount_type == 'percent':
        discount_amount = base_amount * min(max(discount.value, 0), 100) // 100
    else:
        discount_amount = int(discount.value or 0)

    return max(base_amount - discount_amount, 0), None, discount


async def mark_discount_used(
    session,
    discount_obj: DiscountCode | None,
    user_id: int,
    source: str = 'buy',
) -> None:
    if not discount_obj:
        return
    discount_obj.used_count += 1
    session.add(
        DiscountUsage(
            discount_id=discount_obj.id,
            user_id=user_id,
            source=source,
        )
    )


def order_discount_usage_source(order_id: int, source: str = 'renew') -> str:
    return f'{source}_order:{int(order_id)}'


async def release_order_discount_usage(session, order: Order, status: str) -> bool:
    """Caller locks the order first. Release only this order's exact reservation."""
    if status not in {'cancelled', 'rejected'}:
        raise ValueError('Unsupported discount release status')
    kind = 'renew' if order.payment_method.startswith('renew:') else 'buy'
    source = order_discount_usage_source(order.id, kind)
    usage = await session.scalar(select(DiscountUsage).where(
        DiscountUsage.user_id == order.user_id, DiscountUsage.source == source,
    ).with_for_update())
    if not usage:
        return False
    # Match the original ID even if an administrator renamed or disabled the code.
    discount = await session.get(DiscountCode, usage.discount_id, with_for_update=True, populate_existing=True)
    if not discount:
        return False
    session.add(DiscountRelease(
        discount_id=usage.discount_id, user_id=usage.user_id, source=kind, used_at=usage.used_at,
        order_id=order.id, amount_irt=order.amount_irt, status=status,
    ))
    await session.delete(usage)
    discount.used_count = max(int(discount.used_count or 0) - 1, 0)
    await session.flush()
    return True


async def remove_discount(session, discount: DiscountCode) -> bool:
    """Delete an unused code; archive a referenced code without touching its ledger.

    Callers must lock the code row before calling. Archived codes are never
    reactivated or physically deleted by a repeated delete request.
    """
    if (discount.archived_at is not None or discount.used_count or
            await session.scalar(select(DiscountUsage.id).where(DiscountUsage.discount_id == discount.id).limit(1)) or
            await session.scalar(select(DiscountRelease.id).where(DiscountRelease.discount_id == discount.id).limit(1))):
        discount.is_active = False
        if discount.archived_at is None:
            discount.archived_at = datetime.utcnow()
        return False
    await session.delete(discount)
    return True
