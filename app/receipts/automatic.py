"""Opt-in live matching, independent from the existing receipt lab simulation.

Only modern allowlisted source events with exact receipt+bank reference can reach
the normal durable delivery queue. A permanent local claim consumes a reference
even if delivery later fails. Shared cards across installations are not supported.
"""
from types import SimpleNamespace
import json
from datetime import timedelta, timezone
from . import bank_sources as banks
from hashlib import sha256
import re

from sqlalchemy import select, update

from app.core.config import settings
from app.database.models import Order, PaymentCard
from .matching import (
    FUTURE_GRACE, KEEP, event_digest, conflict_safe_insert, direct_card, has_details,
    now_utc, reused_receipt, set_state,
)
from .models import (
    LocalReceiptPolicy, ReceiptBankProfile, ReceiptDeviceSources, ReceiptEventProof, ReceiptAccount, ReceiptApproval, ReceiptAutoClaim, ReceiptAutoPolicy,
    ReceiptCase, ReceiptCommand, ReceiptCredential, ReceiptObservation,
    ReceiptSignal, ReceiptVerifiedSignal,
)
from .parse import normalize
from .bank_sources import bank_confirms_transaction


def source_matches(account, policy, source_kind, package, title):
    if not package or not title:
        return False
    primary_kind = policy.primary_kind if policy else 'bank_notification'
    if source_kind == primary_kind and package == account.source_package and title == account.source_title:
        return True
    if source_kind == 'bank_sms' and policy and primary_kind == 'bank_notification':
        return package == policy.sms_package and title == policy.sms_title
    return False


async def verified_binding(session, account, signal, scope):
    policy = await session.get(ReceiptAutoPolicy, account.card_id, populate_existing=True)
    evidence = await session.get(ReceiptVerifiedSignal, signal.id, populate_existing=True)
    if (not settings.RECEIPTS_ENABLED or not scope or scope == 'test'
            or not policy or not policy.enabled or not policy.exclusive_card
            or policy.scope != scope or account.paused or account.mode != 'auto'
            or not evidence or evidence.scope != scope
            or evidence.recorded_at < policy.configured_at
            or signal.transaction_at < policy.configured_at - FUTURE_GRACE):
        return None
    key = await session.get(ReceiptCredential, evidence.credential_id, populate_existing=True)
    if not key or key.revoked or key.expires_at <= now_utc() or key.role != 'device' or key.card_id != account.card_id:
        return None
    profile = await session.get(ReceiptBankProfile, account.card_id)
    if profile:
        rule = await session.get(LocalReceiptPolicy, account.card_id)
        record = await session.get(ReceiptDeviceSources, key.id, populate_existing=True)
        if (not rule or not record or rule.credential_id != key.id or rule.configured_at != policy.configured_at
                or rule.actor != next(iter(settings.owner_ids), None) or rule.destination != profile.destination
                or not await permitted_event(session, rule, profile, record, evidence, signal)):
            return None
    elif not source_matches(account, policy, evidence.source_kind, evidence.source_package, evidence.source_title):
        return None
    return policy, key


async def permitted_event(session, rule, profile, record, evidence, signal):
    rows = json.loads(record.data)
    pinned = json.loads(rule.sources)
    now = int(now_utc().replace(tzinfo=timezone.utc).timestamp())
    allowed = banks.eligible_sources(rows, profile.bank_id, rule.channel, now)
    for row in rows:
        sid = row['source_id']
        if (sid in pinned and allowed.get(sid) == pinned[sid]
                and (row['source_kind'],row['app_package'],row['notification_title']) ==
                (evidence.source_kind,evidence.source_package,evidence.source_title)
                and signal.transaction_at >= rule.configured_at):
            src = SimpleNamespace(source_kind=row['source_kind'], source_package=row['app_package'],
                                  source_title=row['notification_title'], signing_cert=row['signing_cert'])
            proof = event_digest(signal.amount, signal.suffix, signal.transaction_at, signal.reference, src, None, True)
            if await session.scalar(select(ReceiptEventProof.signal_id).where(
                    ReceiptEventProof.credential_id == evidence.credential_id,
                    ReceiptEventProof.signal_id == signal.id, ReceiptEventProof.payload_digest == proof).limit(1)):
                return True
    return False


async def verify_match(session, account, order, item, signal, scope, *, queued=False):
    instant = now_utc()
    profile = await session.get(ReceiptBankProfile, account.card_id)
    if profile:
        # A short settling delay catches competing notifications and receipts.
        rule = await session.get(LocalReceiptPolicy, account.card_id)
        if (not rule or item.submitted_at < rule.configured_at or order.created_at < rule.configured_at
                or not instant - timedelta(minutes=15) <= signal.transaction_at <= instant
                or instant < max(item.submitted_at, signal.received_at) + timedelta(seconds=30)
                or signal.transaction_at < order.created_at - FUTURE_GRACE
                or signal.transaction_at > item.submitted_at + FUTURE_GRACE
                or signal.received_at < rule.configured_at):
            return None
    elif not bank_confirms_transaction(account, order, signal):
        return None
    target = await session.get(PaymentCard, account.card_id, populate_existing=True)
    case = await session.get(ReceiptCase, order.id)
    if (not target or not target.is_active
            or (profile and sha256(re.sub(r'[ -]', '', normalize(target.card_number)).encode()).hexdigest() != profile.destination)
            or re.sub(r'[ -]', '', normalize(target.card_number))[-4:] != account.suffix
            or not direct_card(order) or order.payment_card_id != account.card_id
            or order.status != ('processing' if queued else 'waiting_receipt')
            or not order.receipt_file_id or item.replaced or not item.analyzed
            or item.file_digest != sha256(order.receipt_file_id.encode()).hexdigest()
            or (case and case.status == 'open') or not has_details(item, order, account)
            or item.submitted_at < instant - KEEP or order.amount_irt > account.ceiling
            or signal.card_id != account.card_id or signal.suffix != account.suffix
            or signal.amount != order.amount_irt or signal.conflicting
            or signal.received_at < instant - KEEP or signal.received_at > item.deadline
            or instant > item.deadline or not item.reference or item.reference != signal.reference
            or abs((signal.transaction_at - item.transaction_at).total_seconds()) > account.match_seconds
            or await reused_receipt(session, order)):
        return None
    binding = await verified_binding(session, account, signal, scope)
    if not binding:
        return None
    # The card suffix is not itself an account identity. Multiple same-suffix
    # payment cards in this installation are ambiguous even if disabled.
    same_suffix = [c.id for c in await session.scalars(select(PaymentCard))
                   if re.sub(r'[ -]', '', normalize(c.card_number))[-4:] == account.suffix]
    if same_suffix != [account.card_id]:
        return None
    # Reject all competing recognized receipts, including paid or processing
    # orders; also reject other pending orders with same amount in time window.
    competitors = await session.scalar(select(ReceiptObservation.order_id).join(
        Order, Order.id == ReceiptObservation.order_id
    ).where(ReceiptObservation.order_id != order.id,
            ReceiptObservation.reference == item.reference,
            Order.status.in_(['waiting_receipt', 'processing', 'paid'])).limit(1))
    if competitors is not None:
        return None
    other_orders = list(await session.scalars(select(Order).where(
        Order.id != order.id, Order.payment_card_id == account.card_id,
        Order.status.in_(['waiting_receipt', 'processing']),
        Order.amount_irt == signal.amount, Order.created_at >= instant - KEEP,
        Order.created_at <= signal.transaction_at + FUTURE_GRACE)))
    if any(direct_card(other) for other in other_orders):
        return None
    other_signal = await session.scalar(select(ReceiptSignal.id).where(
        ReceiptSignal.card_id == account.card_id, ReceiptSignal.id != signal.id,
        ReceiptSignal.amount == signal.amount,
        ReceiptSignal.transaction_at.between(item.transaction_at - timedelta(seconds=account.match_seconds),
                                             item.transaction_at + timedelta(seconds=account.match_seconds))
    ).limit(1))
    if other_signal is not None:
        return None
    reference_conflict = await session.scalar(select(ReceiptSignal.id).where(
        ReceiptSignal.id != signal.id, ReceiptSignal.reference == signal.reference
    ).limit(1))
    if reference_conflict is not None:
        return None
    return binding


async def enqueue_live(session, account, scope):
    if not settings.RECEIPTS_ENABLED:
        return
    pending = (await session.execute(select(ReceiptCommand, ReceiptObservation)
               .join(ReceiptObservation, ReceiptObservation.order_id == ReceiptCommand.order_id)
               .where(ReceiptObservation.card_id == account.card_id, ReceiptCommand.state == 'queued'))).all()
    for command, item in pending:
        if item.state != 'queued':
            continue
        order = await session.get(Order, item.order_id, with_for_update=True)
        signal = await session.get(ReceiptSignal, command.signal_id, populate_existing=True)
        if signal and await session.get(ReceiptBankProfile, account.card_id) and (
                now_utc() < max(item.submitted_at, signal.received_at) + timedelta(seconds=30)):
            set_state(item, 'suggested', 'settling')
            continue
        binding = await verify_match(session, account, order, item, signal, scope) if order and signal else None
        owner = next(iter(settings.owner_ids), None)
        if not binding or owner is None:
            set_state(item, 'review', 'live_evidence_required')
            continue
        policy, key = binding
        existing = await session.get(ReceiptApproval, order.id)
        if existing:
            set_state(item, 'review', 'ambiguous')
            continue
        instant = now_utc()
        # Insert-on-conflict makes simultaneous duplicate references atomic even
        # across different card locks; do not re-use claims after cancellation.
        claim = await session.execute(conflict_safe_insert(session, ReceiptAutoClaim).values(
            reference=item.reference, order_id=order.id, card_id=account.card_id,
            signal_id=signal.id, scope=scope, configured_at=policy.configured_at, created_at=instant,
        ).on_conflict_do_nothing())
        if not claim.rowcount:
            set_state(item, 'review', 'ambiguous')
            command.state = 'blocked'
            continue
        order.status = 'processing'
        order.pricing_meta = {**(order.pricing_meta or {}),
                              'receipt_processing_started_at': instant.isoformat(),
                              'receipt_approved_from': 'bank_auto',
                              'receipt_match_reason': 'local_exact' if await session.get(ReceiptBankProfile, account.card_id) else 'bank_verified',
                              'receipt_approved_by': owner, 'receipt_approval_scope': scope}
        session.add(ReceiptApproval(order_id=order.id, credential_id=key.id, actor=owner,
                                    created_at=instant, amount_irt=order.amount_irt,
                                    receipt_digest=item.file_digest))
        command.state = 'claimed'
        set_state(item, 'queued', 'match')


async def validate_claim(session, account, order, item, key, job, scope):
    claim = await session.scalar(select(ReceiptAutoClaim).where(ReceiptAutoClaim.order_id == order.id))
    if not claim or claim.scope != scope or claim.card_id != account.card_id or claim.reference != item.reference:
        return False
    signal = await session.get(ReceiptSignal, claim.signal_id, populate_existing=True)
    if not signal:
        return False
    binding = await verify_match(session, account, order, item, signal, scope, queued=True)
    return bool(binding and key and binding[1].id == job.credential_id == key.id
                and binding[0].configured_at == claim.configured_at
                and claim.created_at == job.created_at and job.actor in settings.owner_ids)
