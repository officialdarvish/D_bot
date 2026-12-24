"""Public metadata only. Local approval authorizes suggestions, never bank settlement."""
import json
import re
import time
from pathlib import Path
from typing import Literal
from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field

REGISTRY = json.loads(Path(__file__).with_name('bank_registry.json').read_text('utf-8'))
BANKS = {b['bank_id']: b for b in REGISTRY['banks']}
VERSION = REGISTRY['version']


def choices():
    return [{'bank_id':k, **{lang:' / '.join([b[lang]]+[v[lang] for v in b['services']]) for lang in ('fa','en')}}
            for k,b in BANKS.items()]


def profile(bank_id):
    bank = BANKS[bank_id]
    return dict(bank_id=bank_id, bank_fa=bank['fa'], bank_en=bank['en'], registry_version=VERSION,
                template_version=bank['template_version'],
                candidates=[h['sender'] for b in [bank]+bank['services'] for h in b['sender_candidates']
                            if h['approval_status']=='reported'],
                candidate_packages=[s['app_package'] for s in bank['services'] if s['app_package']])


class Change(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    action: Literal['add','remove']
    bank_id: str = Field(max_length=32)
    source_id: str = Field(default='',max_length=32)
    source_kind: Literal['bank_sms','bank_notification'] | None = None
    app_package: str = Field(default='',max_length=200)
    notification_title: str = Field(default='',max_length=64)
    signing_cert: str = Field(default='',pattern=r'^(?:[a-f0-9]{64})?$')
    sample_complete: bool = False
    confirmed: bool = False
    registry_version: int = 0


def source_id(bank,kind,package,title,cert):
    import hashlib
    return hashlib.sha256(json.dumps([bank,kind,package,title,cert]).encode()).hexdigest()[:32]


def update_sources(current, change, bank_id, expires):
    if change.bank_id != bank_id or bank_id not in BANKS:
        raise HTTPException(409,'Bank changed')
    if change.action=='remove':
        return [s for s in current if s['source_id']!=change.source_id]
    pkg, title = change.app_package, change.notification_title
    if (not change.confirmed or not change.source_kind or change.registry_version!=VERSION
        or not re.fullmatch(r'[A-Za-z][A-Za-z0-9_]*(?:\.[A-Za-z0-9_]+)+',pkg)
        or not re.fullmatch(r'[+\w .()\-\u200c]{1,64}',title) or title.strip()!=title
        or not any(c.isalnum() for c in title)
        or re.search(r'رمز|ورود|تایید|تأیید|otp|password|https?|تومان|ریال|مبلغ|مانده|balance|passcode|verification|\d{13}',title,re.I)):
        raise HTTPException(422,'Confirm an exact source after checking the bank statement')
    now = int(time.time())
    sid = source_id(bank_id,change.source_kind,pkg,title,change.signing_cert)
    if any(s['source_id']==sid and s['valid_until']>now for s in current):
        return current
    rows = [s for s in current if s['source_id']!=sid and s['valid_until']>now]
    if len(rows)>=24:
        raise HTTPException(409,'Too many sources')
    rows.append(dict(source_id=sid,bank_id=bank_id,source_kind=change.source_kind,
                     app_package=pkg,notification_title=title,signing_cert=change.signing_cert,
                     approval_status='manual_only',template_version=BANKS[bank_id]['template_version'],
                     registry_version=VERSION,provenance='device_statement_review',
                     sample_complete=change.sample_complete,reviewed_at=now,valid_until=min(expires,now+90*86400)))
    return rows


def matches(rows, bank_id, body, transaction):
    now = int(time.time())
    return bool(bank_id in BANKS and body.reference and any(
        s['bank_id']==bank_id and s['registry_version']==VERSION and s['approval_status']=='manual_only'
        and s['reviewed_at']<=transaction<=now+30 and max(now,transaction)<s['valid_until']
        and (s['source_kind'],s['app_package'],s['notification_title'],s['signing_cert'])==
            (body.source_kind,body.source_package,body.source_title,body.signing_cert)
        for s in rows))


def bank_confirms_transaction(*args):
    # No independent settlement adapter is provisioned. Neither SMS nor an APK
    # attestation is an independent transaction, even for an exclusive card.
    return False


def eligible_sources(rows, bank_id, channel, instant):
    """Eligible for owner selection, never an assertion of settlement."""
    eligible = {}
    for row in rows:
        kind, package = row['source_kind'], row['app_package']
        if (row['bank_id'] != bank_id or row['registry_version'] != VERSION
                or row['approval_status'] != 'manual_only' or not row.get('sample_complete')
                or not row['reviewed_at'] <= instant < row['valid_until']
                or channel not in ('either', kind)):
            continue
        direct = package == 'android.telephony.sms'
        if direct:
            if kind != 'bank_sms' or row['signing_cert']:
                continue
        elif not re.fullmatch('[a-f0-9]{64}', row['signing_cert']):
            continue
        sid = source_id(bank_id, kind, package, row['notification_title'], row['signing_cert'])
        if sid == row['source_id']:
            eligible[sid] = row['reviewed_at']
    return eligible
