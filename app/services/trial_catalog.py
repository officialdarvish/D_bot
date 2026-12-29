"""Trial permissions are references into the sales catalogue, never a copy of it."""
import hashlib
import json

from sqlalchemy import select, delete, or_

from app.database.models import Server, ServerCategory, Setting, TestAccountUsage, MiniAppOperation
from app.services.catalog_settings import SERVICE_PREFIX, categories_for_service, category_service_bindings, category_service_key
from app.services.category_visibility import category_linked_server_ids, category_name_key
from app.services.plan_order import saved_category_order, sort_categories_by_saved_order
from app.services.service_type_catalog import provider_members_for_service_type
from app.services.traffic_units import parse_positive_trial_gb
from app.services.trial_policy import trial_duration

POLICY = 'test_account_catalog_v1'


class TrialUnavailable(ValueError):
    pass


def resettable_trials():
    # The panel and the Telegram admin menu must never release uncertain writes.
    active=select(MiniAppOperation.user_id).where(
        MiniAppOperation.kind=='trial',
        or_(MiniAppOperation.status.in_(['queued','processing']),
            MiniAppOperation.payload['phase'].as_string()=='review'))
    return delete(TestAccountUsage).where(TestAccountUsage.user_id.not_in(active))


async def miniapp_visible(s):
    from app.services.miniapp_settings import read_preferences
    config=await read_preferences(s)
    return config['enabled'] and config['show_trial']


def inbound_options(server):
    if server.server_type == 'mikrotik':
        return []
    meta = server.meta or {}
    source = meta.get('inbounds') or meta.get('inbound_ids') or []
    if isinstance(source, str):
        source = source.split(',')
    allowed = meta.get('pasarguard_allowed_group_ids') if server.server_type == 'pasarguard' else None
    if isinstance(allowed,str):
        allowed=allowed.split(',')
    if not source and allowed:
        source = allowed
    if not source and server.server_type=='pasarguard' and meta.get('pasarguard_require_template'):
        source=[i for t in meta.get('pasarguard_templates') or [] if isinstance(t,dict)
                and not t.get('is_disabled') for i in t.get('group_ids') or []]
    if not isinstance(source,(list,tuple)):
        return []
    options = {}
    for value in source:
        row = value if isinstance(value, dict) else {'id': value}
        if (any(str(row.get(k,True)).lower() in ('0','false','off','disabled','inactive')
                for k in ('enable','enabled','active','is_active','status'))
                or any(str(row.get(k,False)).lower() in ('1','true','yes') for k in ('disabled','is_disabled'))):
            continue
        try:
            iid = int(row['id'])
        except (ValueError, KeyError, TypeError):
            continue
        if iid <= 0 or (allowed is not None and str(iid) not in map(str,allowed)):
            continue
        options[iid] = str(row.get('remark') or row.get('name') or row.get('tag') or f'#{iid}')[:100]
    return [{'id':k,'name':v} for k,v in options.items()]


def server_reference(server):
    # A deleted and re-created server or a different panel URL needs new approval.
    return hashlib.sha256(f'{server.created_at}|{server.panel_url}'.encode()).hexdigest()[:24]


def usable(server, ids):
    if not server or not server.is_active or str((server.meta or {}).get('scope') or 'public').lower() not in ('public','all'):
        return False
    if not isinstance(ids,list) or any(type(i) is not int or i<=0 for i in ids):
        return False
    if server.server_type == 'mikrotik':
        return not ids
    if server.server_type == 'rebecca' and len(ids)!=1:
        return False
    if not ids or len(ids)!=len(set(ids)):
        return False
    if not set(ids).issubset({i['id'] for i in inbound_options(server)}):
        return False
    meta=server.meta or {}
    if server.server_type=='pasarguard' and meta.get('pasarguard_require_template'):
        return bool(matching_templates(server,ids))
    return True


def matching_templates(server,ids):
    """Do not provision through a template that grants other groups, even transiently."""
    from app.services.pasarguard_service import PasarGuardService
    meta=server.meta or {}
    allowed=meta.get('pasarguard_allowed_template_ids')
    rows=[]
    for row in meta.get('pasarguard_templates') or []:
        template=PasarGuardService._normalize_template(row)
        if not template or template['is_disabled'] or set(template['group_ids'])!=set(ids):
            continue
        if allowed is None or template['id'] in PasarGuardService._clean_ids(allowed):
            rows.append(template)
    return rows


def kind_id(slug):
    # Compact, stable reference within Telegram's 64-byte callback limit.
    return hashlib.sha256(slug.encode()).hexdigest()[:16]


def load_rules(raw):
    try:
        value=json.loads(raw or '{}')
    except (ValueError,TypeError):
        return {}
    return value if isinstance(value,dict) else {}


async def snapshot(s):
    # Read the trial flags directly, without the bot's short-lived menu cache.
    rows=(await s.execute(select(Setting).where(Setting.key.in_([
        POLICY,'test_account_enabled','test_account_button_visible','button_test_account_enabled',
        'test_account_volume_gb','test_account_duration_days','feature_trials',
    ])))).scalars().all()
    return {r.key:r.value for r in rows}


def parameters(values):
    if any(values.get(k,'1')!='1' for k in ('test_account_enabled','test_account_button_visible',
                                            'button_test_account_enabled','feature_trials')):
        raise TrialUnavailable()
    try:
        volume=float(parse_positive_trial_gb(values.get('test_account_volume_gb','1')))
    except ValueError:
        volume=1.0
    return volume,trial_duration(values.get('test_account_duration_days','1'))


async def catalogue(s, *, admin=False, legacy=(), values=None):
    # Reuse the exact storefront provider resolution, including explicit bindings,
    # combined V2Ray and legacy duplicate category groups.
    from app.bot.handlers.public.buy import get_public_service_types
    values=values if values is not None else await snapshot(s)
    rules=load_rules(values.get(POLICY))
    types=await get_public_service_types(s)
    rows=sort_categories_by_saved_order((await s.scalars(select(ServerCategory))).all(),await saved_category_order(s))
    bindings=await category_service_bindings(s)
    servers={x.id:x for x in (await s.scalars(select(Server))).all()
             if str((x.meta or {}).get('scope') or 'public').lower() in ('public','all')}
    legacy={x['server_id']:x['inbound_ids'] for x in legacy}
    result=[]
    for slug,label,provider in types:
        selected=rules.get(slug,{})
        enabled=selected.get('enabled') is True
        if not admin and not enabled:
            continue
        providers=provider_members_for_service_type(provider)
        groups={}
        for row in categories_for_service(rows,slug,bindings):
            name=category_name_key(row.name)
            if name:
                groups.setdefault(name,[]).append(row)
        categories=[]
        for group in groups.values():
            active=[r for r in group if r.is_active]
            rep=max(active or group,key=lambda r:r.id)
            members={r.id for r in active}
            links={}
            for r in active or group:
                for sid in category_linked_server_ids(r):
                    srv=servers.get(sid)
                    if srv and srv.server_type in providers:
                        links.setdefault(sid,set()).add(r.id)
            if not links and not (admin and category_service_key(group,bindings)==SERVICE_PREFIX+slug):
                continue
            saved=selected.get('categories',{}).get(str(rep.id),{})
            approved=set(saved.get('members',[]))
            chosen=(saved.get('enabled') is True and rep.id in approved and
                    saved.get('name_key')==category_name_key(rep.name))
            targets=[]
            for item in saved.get('targets',[]):
                sid=item['server_id']
                if (links.get(sid,set()) & members & approved and
                        item.get('provider')==servers[sid].server_type and
                        item.get('reference')==server_reference(servers[sid]) and usable(servers[sid],item['inbound_ids'])):
                    targets.append(item)
            if not admin and not (chosen and targets):
                continue
            cat=dict(id=rep.id,name=rep.name,targets=targets)
            if admin:
                options=[]
                for sid in links:
                    server=servers[sid]
                    options.append(dict(id=sid,name=server.name,provider=server.server_type,
                                        active=bool(server.is_active),inbounds=inbound_options(server)))
                    if not saved and sid in legacy:
                        ids=legacy[sid]
                        if not ids and server.server_type!='mikrotik':
                            ids=[x['id'] for x in inbound_options(server)]
                            if server.server_type=='rebecca' and len(ids)>1:
                                ids=[(server.meta or {}).get('rebecca_default_service_id')]
                        if usable(server,ids):
                            targets.append(dict(server_id=sid,inbound_ids=ids,provider=server.server_type))
                cat.update(active=bool(active),enabled=bool(chosen and targets),
                           members=sorted(members),servers=options,stale=bool(saved.get('enabled') and not (chosen and targets)))
            categories.append(cat)
        if admin or categories:
            result.append(dict(id=kind_id(slug),slug=slug,name=label,enabled=enabled,categories=categories))
    return result


def customer_menu(types):
    return [dict(id=t['id'],name=t['name'],categories=[dict(id=c['id'],name=c['name']) for c in t['categories']])
            for t in types]


async def resolve(s,kind,cid):
    values=await snapshot(s)
    volume,days=parameters(values)
    for service in await catalogue(s,values=values):
        if service['id']==kind:
            for category in service['categories']:
                if category['id']==cid:
                    # Preference order is explicit. Never fall through after a write.
                    return category['targets'][0],volume,days
    raise TrialUnavailable()


async def validate_settings(s,raw):
    """Validate every submitted ID against current relationships. Preserve dormant rules."""
    try:
        incoming=json.loads(raw)
        if not isinstance(incoming,list):
            raise ValueError()
        values=await snapshot(s)
        rules=load_rules(values.get(POLICY))
        known={t['id']:t for t in await catalogue(s,admin=True,values=values)}
        seen=set()
        for row in incoming:
            t=known[row['id']]
            if t['id'] in seen or type(row['enabled']) is not bool:
                raise ValueError()
            seen.add(t['id'])
            cats={c['id']:c for c in t['categories']}
            saved=rules.setdefault(t['slug'],{})
            saved['enabled']=row['enabled']
            for cat in row['categories']:
                if type(cat['id']) is not int:
                    raise ValueError()
                current=cats.pop(cat['id'])
                if type(cat['enabled']) is not bool or not isinstance(cat['targets'],list):
                    raise ValueError()
                if cat['enabled'] and (not current['active'] or not cat['targets']):
                    raise ValueError()
                candidates={x['id']:x for x in current['servers']}
                targets=[]
                for target in cat['targets']:
                    sid=target['server_id']
                    if type(sid) is not int:
                        raise ValueError()
                    server=candidates.pop(sid)
                    ids=target['inbound_ids']
                    destination=await s.get(Server,sid)
                    if not usable(destination,ids):
                        raise ValueError()
                    targets.append(dict(server_id=sid,inbound_ids=ids,provider=server['provider'],
                                        reference=server_reference(destination)))
                saved.setdefault('categories',{})[str(current['id'])]=dict(
                    enabled=cat['enabled'],members=current['members'],targets=targets,
                    name_key=category_name_key(current['name']))
            if any(c['enabled'] for c in cats.values()):
                raise ValueError()
        if seen!=set(known):
            raise ValueError()
        return json.dumps(rules,separators=(',',':'))
    except (ValueError,TypeError,KeyError,AttributeError,IndexError) as exc:
        raise TrialUnavailable() from exc
