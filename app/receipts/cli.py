"""Local operator commands. Run against an isolated test database."""

import argparse
import asyncio
from datetime import timedelta
import re
import secrets

from sqlalchemy import select, update

from app.core.config import settings
from app.database.base import Base
from app.database.models import PaymentCard
from app.database.session import SessionLocal, engine
from .api import access_digest
from .matching import now_utc
from .models import ReceiptAccount, ReceiptCredential, ReceiptPairing
from .parse import normalize


async def run(args):
    if settings.RECEIPTS_ENABLED or not settings.RECEIPTS_TEST_ENABLED:
        raise SystemExit('RECEIPTS_TEST_ENABLED must be enabled in the isolated test environment')
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    async with SessionLocal.begin() as session:
        if args.command == 'account':
            card = await session.get(PaymentCard, args.card)
            digits = re.sub(r'[^0-9]', '', normalize(card.card_number)) if card else ''
            if not card or not card.is_active or len(digits) != 16:
                raise SystemExit('An active D BOT payment card is required')
            if not re.fullmatch(r'[A-Za-z0-9_]+(?:\.[A-Za-z0-9_]+)+', args.package) or len(args.package) > 200:
                raise SystemExit('Invalid Android source package')
            if not 1 <= len(args.title) <= 100:
                raise SystemExit('The exact notification title or SMS sender is required')
            if await session.get(ReceiptAccount, args.card):
                raise SystemExit('Account already configured; revoke credentials before replacing it')
            session.add(ReceiptAccount(card_id=args.card, suffix=digits[-4:], source_package=args.package, source_title=args.title))
        elif args.command == 'pair':
            if args.role == 'review':
                if args.ident not in settings.staff_ids:
                    raise SystemExit('Actor must be assigned in OWNER_IDS or SELLER_IDS')
                actor, card_id = args.ident, None
            else:
                if not await session.get(ReceiptAccount, args.ident):
                    raise SystemExit('Configure the receipt account first')
                actor, card_id = None, args.ident
            code = secrets.token_urlsafe(24)
            session.add(ReceiptPairing(digest=access_digest(code, 'test'), role=args.role, actor=actor, card_id=card_id,
                                       expires_at=now_utc() + timedelta(minutes=10)))
        elif args.command == 'revoke':
            result = await session.execute(update(ReceiptCredential).where(ReceiptCredential.id == args.id)
                                           .values(revoked=True))
            if not result.rowcount:
                raise SystemExit('Credential not found')
        else:
            rows = await session.scalars(select(ReceiptCredential).order_by(ReceiptCredential.id))
            for row in rows:
                print(row.id, row.role, 'revoked' if row.revoked else row.expires_at.isoformat() + 'Z')
    if args.command == 'pair':
        print(code)
    await engine.dispose()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    account = commands.add_parser('account')
    account.add_argument('card', type=int)
    account.add_argument('package')
    account.add_argument('title')
    enroll = commands.add_parser('pair')
    enroll.add_argument('role', choices=('review', 'device'))
    enroll.add_argument('ident', type=int, help='Telegram actor for review; payment card ID for device')
    commands.add_parser('list')
    commands.add_parser('revoke').add_argument('id', type=int)
    asyncio.run(run(parser.parse_args()))


if __name__ == '__main__':
    main()
