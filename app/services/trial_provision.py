"""A single attempt on one authorized target. Recovery is strictly read-only."""
from datetime import datetime, timezone
from types import SimpleNamespace
import hashlib
import secrets
import string
import re

from app.services.mikrotik_service import MikroTikService
from app.services.pasarguard_service import PasarGuardService, PasarGuardUsernameConflict
from app.services.traffic_units import gb_to_bytes
from app.services.xui_service import XuiService
from app.xui.client import XuiClientPayload, SanaeiNodeApplyUnconfirmed


def proof(value):
    return hashlib.sha256(str(value or '').encode()).hexdigest()


def new_marker(provider):
    if provider=='mikrotik':
        return MikroTikService().generate_password()
    if provider=='xui':
        return ''.join(secrets.choice(string.ascii_letters+string.digits) for _ in range(16))
    return 'dbot:create:'+secrets.token_hex(16)


def rejected(exc):
    # A connection or parsing error after a write is NOT proof of rejection.
    if isinstance(exc,SanaeiNodeApplyUnconfirmed):
        return False
    if isinstance(exc,PasarGuardUsernameConflict):
        return True
    if re.match(r'^(?:PasarGuard API POST /api/user(?:/from_template)?|NX API POST /users|Rebecca API POST) failed \((?:400|401|403|404|405|422|429)\)',str(exc)):
        return True
    return str(exc).lower().startswith((
        'x-ui login failed','no active 3x-ui inbound','mikrotik router name is not configured',
        'pasarguard has no usable group','pasarguard group is outside','pasarguard requires templates',
        'select an nx template','select exactly one rebecca service',
        'email already in use','email is already in use','email already exists','duplicate email',
    ))


async def create_remote(server,attempt,marker):
    name=attempt['name']
    ids=attempt['target']['inbound_ids']
    plan=SimpleNamespace(volume_gb=attempt['volume'],duration_days=attempt['days'],inbound_ids=ids,
                         hwid_limit=0,is_test_account=True,trial_marker=marker,enforce_group_ids=True)
    if server.server_type=='xui':
        payload=XuiClientPayload(email=name,total_gb=plan.volume_gb,expire_days=plan.duration_days,trial_sub_id=marker)
        result=await XuiService().create_client_on_inbounds(server,ids,payload,automatic=False)
        if result.get('sub_id')!=marker:
            raise RuntimeError('Trial subscription did not match this request')
    elif server.server_type=='mikrotik':
        result=await MikroTikService().create_user_on_plan(server,plan,name,password=marker)
        if not result.get('password'):
            raise RuntimeError('Missing trial login confirmation')
        return dict(username=name,uuid=result['password'],sub_link=None)
    else:
        provider=PasarGuardService()
        provider.trial_marker=marker
        if server.server_type=='pasarguard' and (server.meta or {}).get('pasarguard_require_template'):
            from app.services.trial_catalog import matching_templates
            templates=matching_templates(server,ids)
            if not templates:
                raise RuntimeError('PasarGuard requires templates with the selected groups')
            # Restrict only this call. Never mutate the persisted server settings.
            server=SimpleNamespace(**{**vars(server),'meta':{**server.meta,'pasarguard_templates':templates,
                                       'pasarguard_allowed_template_ids':[t['id'] for t in templates]}})
        result=await provider.create_user_on_plan(server,plan,name)
    actual=result.get('inbound_ids')
    if actual is not None and set(actual)!=set(ids):
        raise RuntimeError('Trial inbound scope was not confirmed')
    if not result.get('sub_link'):
        raise RuntimeError('Missing trial subscription confirmation')
    return dict(username=result.get('username') or name,uuid=result.get('uuid'),sub_link=result['sub_link'])


def expiry_seconds(raw):
    try:
        if isinstance(raw,str) and not raw.isdigit():
            value=datetime.fromisoformat(raw.replace('Z','+00:00'))
            return (value if value.tzinfo else value.replace(tzinfo=timezone.utc)).timestamp()
        return int(raw or 0)
    except (ValueError,TypeError):
        return 0


async def inspect_remote(server,attempt):
    """Never adopt by name. Verify per-write proof, quota, scope and expiration."""
    name=attempt['name']
    if server.server_type=='xui':
        service=XuiService()
        found=await service.find_client_any(server,name)
        if not found:
            return None
        row=found.get('client') or {}
        sub=row.get('subId') or row.get('sub_id')
        if row.get('email')!=name or not sub or proof(sub)!=attempt['proof'] or not row.get('enable'):
            return None
        ids=found.get('inbound_ids') or row.get('inboundIds') or row.get('inbound_ids') or []
        quota=row.get('totalGB')
        expiry=int(row.get('expiryTime') or 0)/1000
        link=service.build_subscription_link(server,sub,name)
        uid=row.get('uuid') or row.get('id')
    elif server.server_type=='mikrotik':
        row=await MikroTikService().get_user(server,name)
        if not row or row.get('name')!=name or not row.get('password') or proof(row['password'])!=attempt['proof']:
            return None
        if row.get('disabled') or not row.get('volume_gb') or int(row.get('expire_days') or 0)!=attempt['days']:
            return None
        if gb_to_bytes(row['volume_gb'])!=gb_to_bytes(attempt['volume']):
            return None
        return dict(username=name,uuid=row['password'],sub_link=None)
    else:
        service=PasarGuardService()
        names=[name]
        if server.server_type=='pasarguard' and (server.meta or {}).get('pasarguard_require_template'):
            from app.services.trial_catalog import matching_templates
            names.extend(t['username_prefix']+name+t['username_suffix']
                         for t in matching_templates(server,attempt['target']['inbound_ids']))
        for candidate in dict.fromkeys(names):
            row=await service.get_user(server,candidate)
            if (row and (row.get('username') or row.get('name'))==candidate
                    and proof(row.get('desc') if server.server_type=='nx' else row.get('note'))==attempt['proof']):
                name=candidate
                break
        else:
            return None
        if row.get('status','active')!='active' or row.get('enable') is False or row.get('licensed') is False:
            return None
        ids=row.get('inbound_ids') or row.get('group_ids') or []
        quota=row.get('data_limit')
        expiry=expiry_seconds(row.get('expire'))
        uid=row.get('id')
        link=row.get('sub_link') or await service.current_subscription_link(server,name,row)
    if (not link or set(map(int,ids))!=set(attempt['target']['inbound_ids'])
            or int(quota or 0)!=gb_to_bytes(attempt['volume'])
            or abs(expiry-attempt['expiry'])>300 or expiry<=datetime.now(timezone.utc).timestamp()):
        return None
    return dict(username=name,uuid=uid,sub_link=link)
