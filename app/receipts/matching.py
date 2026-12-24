"""Match to authoritative D BOT orders, with a durable dry-run command per order."""

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
import hashlib
import json

from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

from app.core.config import settings
from app.database.models import Order
from . import bank_sources as banks
from .models import ReceiptCredential, ReceiptDeviceSources, ReceiptAutoClaim, ReceiptBankProfile, ReceiptAccount, ReceiptCase, ReceiptCommand, ReceiptEvent, ReceiptEventProof, ReceiptObservation, ReceiptSignal, ReceiptVerifiedSignal
from .parse import Extracted

KEEP = timedelta(days=7)
FUTURE_GRACE = timedelta(minutes=2)


def now_utc() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def conflict_safe_insert(session, model):
    return sqlite_insert(model) if session.get_bind().dialect.name == 'sqlite' else pg_insert(model)


async def lock_account(session, card_id: int) -> ReceiptAccount | None:
    # Takes a writer/row lock on both supported dialects before reading candidates.
    await session.execute(update(ReceiptAccount).where(ReceiptAccount.card_id == card_id)
                          .values(revision=ReceiptAccount.revision + 1))
    return await session.get(ReceiptAccount, card_id, populate_existing=True)


def direct_card(order: Order) -> bool:
    method = order.payment_method or ''
    mode = (order.pricing_meta or {}).get('miniapp_method')
    if method == 'wallet_topup:all':
        return bool(order.payment_card_id and not order.plan_id and order.amount_irt > 0)
    return bool(order.payment_card_id and order.plan_id and order.amount_irt > 0
                and (mode == 'card' or (not mode and method.startswith(('card:', 'renew:')))))


async def reused_receipt(session, order):
    """Stop reuse of the same Telegram file ID on another open or paid order."""
    return await session.scalar(select(Order.id).where(
        Order.id != order.id, Order.receipt_file_id == order.receipt_file_id,
        Order.status.in_(['waiting_receipt', 'processing', 'paid']),
    ).limit(1)) is not None


async def observe(session, order: Order, instant: datetime | None = None):
    if not settings.receipts_enabled or not direct_card(order) or order.status != 'waiting_receipt' or not order.receipt_file_id:
        return
    account = await session.get(ReceiptAccount, order.payment_card_id)
    if not account:
        return
    instant = instant or now_utc()
    file_digest = hashlib.sha256(order.receipt_file_id.encode()).hexdigest()
    insert = conflict_safe_insert(session, ReceiptObservation).values(
        order_id=order.id, card_id=account.card_id, submitted_at=instant,
        deadline=instant + timedelta(seconds=account.wait_seconds), file_digest=file_digest,
    )
    await session.execute(insert.on_conflict_do_update(
        index_elements=['order_id'],
        set_={'file_digest': file_digest, 'replaced': True, 'analyzed': True, 'state': 'review',
              'reason': 'replaced', 'extracted_amount': None, 'suffix': None, 'transaction_at': None,
              'reference': None},
        where=ReceiptObservation.file_digest != file_digest,
    ))


async def mark_confirmed(session, order):
    """Record the existing service delivery's timestamp in the same transaction."""
    await session.execute(update(ReceiptObservation).where(
        ReceiptObservation.order_id == order.id, ReceiptObservation.confirmed_at.is_(None)
    ).values(confirmed_at=now_utc(), state='confirmed', reason='existing_order'))


def record_extraction(item: ReceiptObservation, extracted: Extracted):
    item.extracted_amount = extracted.amount
    item.suffix = extracted.suffix
    item.transaction_at = extracted.transaction_at
    item.reference = extracted.reference
    item.analyzed = True


def set_state(item, state, reason):
    item.state, item.reason = state, reason


def has_details(item, order, account):
    return (item.extracted_amount is not None and item.suffix is not None and item.transaction_at is not None
            and order.created_at - FUTURE_GRACE <= item.transaction_at <= item.submitted_at + FUTURE_GRACE
            and item.extracted_amount == order.amount_irt and item.suffix == account.suffix)


def event_digest(amount, suffix, at, reference, source, scope, reviewed):
    # Keep the original, versioned event representation for replay checks.
    return hashlib.sha256(json.dumps([
        amount, suffix, at.isoformat(), reference, source.source_kind,
        source.source_package, source.source_title, scope,
        *([source.signing_cert] if reviewed else []),
    ], ensure_ascii=False, separators=(',', ':')).encode()).hexdigest()


async def current_sources(session, profile, signals, instant):
    """Require a still-authorized source on the same phone for a registry suggestion."""
    by_id = {s.id: s for s in signals if s.reference}
    valid = set()
    if not by_id:
        return valid
    proofs = await session.execute(select(ReceiptEventProof.signal_id, ReceiptEventProof.payload_digest,
                                          ReceiptDeviceSources.data)
        .join(ReceiptCredential, ReceiptCredential.id == ReceiptEventProof.credential_id)
        .join(ReceiptDeviceSources, ReceiptDeviceSources.credential_id == ReceiptCredential.id)
        .where(ReceiptEventProof.signal_id.in_(by_id), ReceiptCredential.card_id == profile.card_id,
               ReceiptCredential.role == 'device', ReceiptCredential.revoked.is_(False),
               ReceiptCredential.expires_at > instant))
    for sid, proof, data in proofs:
        event = by_id[sid]
        timestamp = int(event.transaction_at.replace(tzinfo=timezone.utc).timestamp())
        for row in json.loads(data):
            src = SimpleNamespace(source_kind=row['source_kind'], source_package=row['app_package'],
                                  source_title=row['notification_title'], signing_cert=row['signing_cert'],
                                  reference=event.reference)
            if (banks.matches([row], profile.bank_id, src, timestamp) and
                    event_digest(event.amount, event.suffix, event.transaction_at,
                                 event.reference, src, None, True) == proof):
                valid.add(sid)
                break
    return valid


async def reconcile(session, account: ReceiptAccount, instant: datetime):
    pairs = (await session.execute(select(ReceiptObservation, Order)
             .join(Order, Order.id == ReceiptObservation.order_id)
             .where(ReceiptObservation.card_id == account.card_id, ReceiptObservation.submitted_at >= instant - KEEP))).all()
    signals = list(await session.scalars(select(ReceiptSignal).where(
        ReceiptSignal.card_id == account.card_id, ReceiptSignal.received_at >= instant - KEEP)))
    commands = {c.order_id: c for c in await session.scalars(
        select(ReceiptCommand).join(ReceiptObservation, ReceiptObservation.order_id == ReceiptCommand.order_id)
        .where(ReceiptObservation.card_id == account.card_id))}
    claimed = {c.signal_id: c.order_id for c in commands.values()}
    open_cases = set(await session.scalars(select(ReceiptCase.order_id).join(
        ReceiptObservation, ReceiptObservation.order_id == ReceiptCase.order_id
    ).where(ReceiptObservation.card_id == account.card_id, ReceiptCase.status == 'open')))
    open_orders = set(await session.scalars(select(Order.id).where(
        Order.payment_card_id == account.card_id, Order.status == 'waiting_receipt',
        Order.created_at >= instant - KEEP,
        Order.amount_irt.in_({signal.amount for signal in signals}))))

    # Build both sides of the match, including ambiguous pairs that may need review.
    eligible = [(item, order) for item, order in pairs if order.status == 'waiting_receipt'
                and item.analyzed and not item.replaced and direct_card(order) and has_details(item, order, account)]
    pending_orders = list(await session.scalars(select(Order).where(Order.id.in_(open_orders))))
    bank_profile = await session.get(ReceiptBankProfile, account.card_id)
    # Never present a matched reference as
    # unique if another active receipt, a consumed claim or another card uses it.
    references = {i.reference for i, _ in eligible if i.reference} if bank_profile else set()
    from .models import LocalReceiptPolicy
    consent = await session.get(LocalReceiptPolicy, account.card_id) if bank_profile else None
    current = await current_sources(session, bank_profile, signals, instant) if references else set()
    taken = {}
    if references:
        for ref, oid in await session.execute(select(ReceiptObservation.reference, Order.id)
                .join(Order, Order.id == ReceiptObservation.order_id)
                .where(ReceiptObservation.reference.in_(references),
                       Order.status.in_(('waiting_receipt', 'processing', 'paid')))):
            taken.setdefault(ref, set()).add(oid)
        for ref in await session.scalars(select(ReceiptAutoClaim.reference).where(
                ReceiptAutoClaim.reference.in_(references))):
            taken.setdefault(ref, set()).add(None)
        for ref in await session.scalars(select(ReceiptSignal.reference).where(
                ReceiptSignal.reference.in_(references), ReceiptSignal.card_id != account.card_id)):
            taken.setdefault(ref, set()).add(None)
    by_order = {}
    owners = {}
    for item, order in eligible:
        candidates = [
            signal for signal in signals
            if signal.amount == order.amount_irt and signal.suffix == item.suffix
            and abs((signal.transaction_at - item.transaction_at).total_seconds()) <= account.match_seconds
            and (not bank_profile or (item.reference and signal.reference == item.reference))
            and not (item.reference and signal.reference and item.reference != signal.reference)
        ]
        by_order[order.id] = candidates
        for signal in candidates:
            owners.setdefault(signal.id, set()).add(order.id)

    for item, order in pairs:
        cmd = commands.get(order.id)
        if order.status == 'paid':
            set_state(item, 'confirmed', 'existing_order')
        elif order.status != 'waiting_receipt' or order.id in open_cases:
            set_state(item, 'review', 'case' if order.id in open_cases else 'existing_order')
        elif item.replaced:
            set_state(item, 'review', 'replaced')
        elif account.mode == 'manual':
            set_state(item, 'review', 'manual')
        elif not item.analyzed:
            set_state(item, 'review' if instant > item.deadline else 'processing',
                      'ocr_timeout' if instant > item.deadline else 'ocr')
        elif not has_details(item, order, account) or (bank_profile and not item.reference):
            set_state(item, 'review', 'unreadable_or_conflict')
        else:
            candidates = by_order.get(order.id, [])
            if not candidates:
                if item.reference and any(
                    s.amount == order.amount_irt and s.suffix == item.suffix and s.reference
                    and s.reference != item.reference
                    and abs((s.transaction_at - item.transaction_at).total_seconds()) <= account.match_seconds
                    for s in signals
                ):
                    set_state(item, 'review', 'reference_conflict')
                    continue
                set_state(item, 'review' if instant > item.deadline else 'waiting',
                          'deadline' if instant > item.deadline else 'no_signal')
                continue
            signal = candidates[0]
            somebody_else = any(other.id != order.id and other.amount_irt == signal.amount and
                                other.created_at - FUTURE_GRACE <= signal.transaction_at and direct_card(other)
                                for other in pending_orders)
            if (len(candidates) != 1 or len(owners[signal.id]) != 1 or signal.conflicting
                    or somebody_else or claimed.get(signal.id, order.id) != order.id):
                set_state(item, 'review', 'ambiguous')
            elif bank_profile and (taken.get(item.reference) != {order.id} or any(
                    other.id != signal.id and other.amount == signal.amount and other.suffix == item.suffix
                    and abs((other.transaction_at - item.transaction_at).total_seconds()) <= account.match_seconds
                    for other in signals)):
                set_state(item, 'review', 'ambiguous')
            elif bank_profile and signal.id not in current:
                set_state(item, 'review', 'unreadable_or_conflict')
            elif signal.received_at > item.deadline:
                set_state(item, 'review', 'late')
            elif cmd and cmd.signal_id != signal.id:
                set_state(item, 'review', 'ambiguous')
            elif cmd and cmd.state == 'simulated':
                set_state(item, 'simulated', 'test_only')
            elif cmd and cmd.state in {'blocked', 'claimed'}:
                set_state(item, 'review', 'ambiguous')
            elif bank_profile and account.ceiling and order.amount_irt > account.ceiling:
                set_state(item, 'review', 'ceiling')
            elif (bank_profile and not consent) or account.mode != 'auto' or account.paused:
                set_state(item, 'suggested', 'exact_match' if bank_profile else 'match')
            elif order.amount_irt > account.ceiling:
                set_state(item, 'review', 'ceiling')
            else:
                if not cmd:
                    session.add(ReceiptCommand(order_id=order.id, signal_id=signal.id, created_at=instant))
                set_state(item, 'queued', 'match')


async def consume_simulated_commands(session, account, instant):
    """Call only under account lock after reconciliation. No D BOT delivery call."""
    pending = (await session.execute(select(ReceiptCommand, ReceiptObservation)
               .join(ReceiptObservation, ReceiptObservation.order_id == ReceiptCommand.order_id)
               .where(ReceiptObservation.card_id == account.card_id, ReceiptCommand.state == 'queued'))).all()
    for command, item in pending:
        if item.state == 'queued' and account.mode == 'auto' and not account.paused:
            command.state = 'simulated'
            command.completed_at = instant
            set_state(item, 'simulated', 'test_only')


async def ingest_signal(session, credential, account, body, transaction_at, instant, trusted_scope=None, reviewed=False):
    # Same amount and occurrence minute for one account cannot be separated
    # reliably across notification IDs without an exact bank reference.
    minute = transaction_at.replace(second=0, microsecond=0)
    fingerprint = hashlib.sha256(f'{body.amount_irt}|{body.suffix}|{minute.isoformat()}'.encode()).hexdigest()
    event_key = str(body.event_id)
    proof_hash = None
    if trusted_scope or reviewed:
        proof_hash = event_digest(body.amount_irt, body.suffix, transaction_at, body.reference,
                                  body, trusted_scope, reviewed)
    old = await session.get(ReceiptEvent, (credential.id, event_key))
    if old:
        signal = await session.get(ReceiptSignal, old.signal_id)
        proof = await session.get(ReceiptEventProof, (credential.id, event_key))
        if proof or proof_hash:
            if not proof or proof.payload_digest != proof_hash:
                raise ValueError('event_conflict')
        elif not signal or signal.fingerprint != fingerprint or signal.reference != body.reference:
            raise ValueError('event_conflict')
        return False

    # A verified bank app and a verified bank SMS may render timestamps with
    # different precision. Merge only exact reference/amount/card matches
    # within the configured time window and a single previous *trusted* signal.
    # An untrusted legacy signal never gains live approval through a duplicate.
    signal = None
    merged = False
    contradictions = []
    if (trusted_scope or reviewed) and body.reference:
        same_ref = list(await session.scalars(select(ReceiptSignal).where(
            ReceiptSignal.card_id == account.card_id,
            ReceiptSignal.reference == body.reference)))
        if len(same_ref) == 1:
            candidate = same_ref[0]
            evidence = await session.get(ReceiptVerifiedSignal, candidate.id)
            # Collapse two reports on the same phone, never promote legacy
            # evidence or inherit another device's permission.
            compatible = (reviewed and (not evidence or evidence.credential_id == credential.id)) or (
                evidence and evidence.scope == trusted_scope)
            if (compatible and not candidate.conflicting
                    and candidate.amount == body.amount_irt and candidate.suffix == body.suffix
                    and abs((candidate.transaction_at - transaction_at).total_seconds()) <= account.match_seconds):
                signal, merged = candidate, True
            elif (candidate.amount != body.amount_irt or candidate.suffix != body.suffix
                  or abs((candidate.transaction_at - transaction_at).total_seconds()) > account.match_seconds):
                contradictions = same_ref
        elif len(same_ref) > 1:
            contradictions = same_ref
    if merged:
        collision = await session.scalar(select(ReceiptSignal).where(
            ReceiptSignal.card_id == account.card_id, ReceiptSignal.fingerprint == fingerprint,
            ReceiptSignal.id != signal.id))
        if collision:
            contradictions = [collision]
    if signal is None:
        signal = await session.scalar(select(ReceiptSignal).where(
            ReceiptSignal.card_id == account.card_id, ReceiptSignal.fingerprint == fingerprint))
    fresh = signal is None
    if fresh:
        signal = ReceiptSignal(card_id=account.card_id, fingerprint=fingerprint, amount=body.amount_irt,
                               suffix=body.suffix, transaction_at=transaction_at,
                               received_at=instant, reference=body.reference, conflicting=bool(contradictions))
        session.add(signal)
        await session.flush()
    elif not merged and (signal.reference != body.reference or signal.transaction_at != transaction_at):
        # The legacy minute-fingerprint path remains conservative.
        signal.conflicting = True
    if signal.conflicting and reviewed:
        account.paused = True
    if contradictions:
        if reviewed:
            account.paused = True
        for conflict in contradictions:
            conflict.conflicting = True
        signal.conflicting = True
    session.add(ReceiptEvent(credential_id=credential.id, event_key=event_key, signal_id=signal.id))
    if proof_hash:
        session.add(ReceiptEventProof(credential_id=credential.id, event_key=event_key,
                                      signal_id=signal.id, payload_digest=proof_hash))
    await session.flush()
    await reconcile(session, account, instant)
    return fresh


async def reserve_manual_reference(session, order):
    """Use the same permanent unique reference for recognized manual approvals."""
    if not settings.RECEIPTS_ENABLED or not direct_card(order):
        return True
    obs = await session.get(ReceiptObservation, order.id)
    if not obs or not obs.reference or obs.file_digest != hashlib.sha256(order.receipt_file_id.encode()).hexdigest():
        return True
    instant = now_utc()
    await session.execute(conflict_safe_insert(session, ReceiptAutoClaim).values(
        reference=obs.reference, order_id=order.id, card_id=obs.card_id, signal_id=0,
        scope='manual', configured_at=instant, created_at=instant).on_conflict_do_nothing())
    claim = await session.get(ReceiptAutoClaim, obs.reference)
    return bool(claim and claim.order_id == order.id)
