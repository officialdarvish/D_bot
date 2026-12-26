from sqlalchemy.ext.asyncio import AsyncSession
from app.database.models import User, WalletTransaction

from sqlalchemy import select


MAX_BALANCE = 2**63 - 1


class RepeatedAdjustment(ValueError):
    pass


async def _applied(session, key, uid, amount):
    if not key:
        return False
    tx = await session.scalar(select(WalletTransaction).where(WalletTransaction.operation_id == key))
    if tx and (tx.user_id != uid or tx.amount_irt != amount):
        raise ValueError('Wallet operation conflict')
    return tx is not None


class WalletService:
    async def add_balance(self, session: AsyncSession, user: User, amount: int, description: str, *, operation_id: str | None = None):
        if type(amount) is not int or not 0 < amount <= MAX_BALANCE:
            raise ValueError('Invalid wallet amount')
        user = await session.get(User, user.id, with_for_update=True, populate_existing=True)
        if user is None:
            raise ValueError('Wallet user not found')
        if await _applied(session, operation_id, user.id, amount):
            raise RepeatedAdjustment('Wallet operation already applied')
        if user.wallet_balance > MAX_BALANCE - amount:
            raise ValueError('Wallet balance limit exceeded')
        user.wallet_balance += amount
        session.add(WalletTransaction(operation_id=operation_id, user_id=user.id, amount_irt=amount, tx_type='credit', description=description))
        await session.commit()

    async def charge(self, session: AsyncSession, user: User, amount: int, description: str, *, operation_id: str | None = None) -> bool:
        if type(amount) is not int or not 0 < amount <= MAX_BALANCE:
            raise ValueError('Invalid wallet amount')
        user = await session.get(User, user.id, with_for_update=True, populate_existing=True)
        if user and await _applied(session, operation_id, user.id, -amount):
            raise RepeatedAdjustment('Wallet operation already applied')
        if user is None or user.wallet_balance < amount:
            return False
        user.wallet_balance -= amount
        session.add(WalletTransaction(operation_id=operation_id, user_id=user.id, amount_irt=-amount, tx_type='debit', description=description))
        await session.commit()
        return True
