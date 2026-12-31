"""Read purchased-panel configs without enrolling them in retail billing/sync."""
import asyncio
import time
from collections import OrderedDict
from datetime import datetime, timedelta, timezone
from sqlalchemy import select
from app.database.models import MiniAppOperation, PasarGuardPanelOrder, Server
from app.services.pasarguard_panel_meter import PanelMeterAPI


def configuration_data(op, panel, server, remote=None):
    saved = dict((op.result or {}).get('configuration') or {})
    request = op.payload
    total = int((remote or {}).get('data_limit', saved.get('total_bytes', request['volume'] * 1024**3)) or 0)
    used = int((remote or {}).get('used_traffic', saved.get('used_bytes', 0)) or 0)
    expiry = (remote or {}).get('expire', saved.get('expires_at'))
    if expiry is None:
        expiry = (op.created_at.replace(tzinfo=timezone.utc) + timedelta(days=request['days'])).isoformat()
    if isinstance(expiry, (int, float)):
        expiry = datetime.fromtimestamp(expiry, timezone.utc).isoformat()
    elif isinstance(expiry, datetime):
        expiry = expiry.isoformat()
    status = (remote or {}).get('status', saved.get('status', 'active'))
    try:
        parsed = datetime.fromisoformat(expiry.replace('Z', '+00:00'))
        if parsed.tzinfo is None:parsed = parsed.replace(tzinfo=timezone.utc)
        expired = parsed <= datetime.now(timezone.utc)
    except (ValueError, TypeError): expired = False
    return dict(id=-op.id, panel_id=panel.id, panel_operation_id=op.id, source='panel_reseller', source_label='نمایندگی',
        reseller=False, username=(op.result or {}).get('username') or request['username'], title='کانفیگ پنل نمایندگی',
        server=server.name, provider='pasarguard', total_bytes=total, used_bytes=used,
        remaining_bytes=max(total-used, 0) if total else None, unlimited=total == 0,
        active=status=='active' and not expired and (not total or used<total), expires_at=expiry,
        created_at=op.created_at.isoformat()+'Z')


# Only used to render read-only cards in cached UI refreshes. Never used by
# billing, ownership checks, renewals, deletion, or other panel mutations.
_display_cache = OrderedDict()
DISPLAY_TTL = 30 * 60
MAX_DISPLAY_PANELS = 256

async def panel_configurations(session, user, *, cached=False):
    panels = (await session.execute(select(PasarGuardPanelOrder, Server).join(Server, Server.id==PasarGuardPanelOrder.server_id).where(
        PasarGuardPanelOrder.user_id==user.id, PasarGuardPanelOrder.status.in_(['approved','delivery_pending'])))).all()
    operations = (await session.execute(select(MiniAppOperation).where(MiniAppOperation.user_id==user.id,
        MiniAppOperation.kind=='panel_create', MiniAppOperation.status=='done').order_by(MiniAppOperation.id.desc()))).scalars().all()
    by_panel={p.id:(p,server) for p,server in panels}
    needed={op.payload.get('panel_id') for op in operations} & by_panel.keys()
    known_ids={pid:{int((op.result or {}).get('remote_id') or 0) for op in operations
                    if op.payload.get('panel_id')==pid and not (op.result or {}).get('deleted')}
               for pid in needed}
    async def read(pid):
        panel,server=by_panel[pid]
        key=(id(session.get_bind()), user.id, panel.id, server.id, panel.admin_id)
        if cached:
            sample=_display_cache.get(key)
            if sample and time.monotonic()-sample[0] <= DISPLAY_TTL:
                _display_cache.move_to_end(key)
                return pid,(sample[1],sample[2])
            _display_cache.pop(key,None)
            return pid,None
        try:
            rows=await asyncio.wait_for(PanelMeterAPI().list_own_users(server,panel), timeout=4)
            scope=known_ids[pid]
            result={int(row['id']):row for row in rows if int(row['id']) in scope}
            # Keep only verified read-only card fields for operations in this
            # snapshot. A newly created operation wasn't in that scope and
            # must not be hidden because it is absent from an older cache.
            _display_cache[key]=(time.monotonic(),{ident:{k:row[k] for k in ('data_limit','used_traffic','expire','status') if k in row} for ident,row in result.items()},scope)
            _display_cache.move_to_end(key)
            while len(_display_cache)>MAX_DISPLAY_PANELS:
                _display_cache.popitem(last=False)
            return pid,(result,scope)
        except Exception:
            _display_cache.pop(key,None)
            return pid,None
    live=dict(await asyncio.gather(*(read(pid) for pid in needed)))
    result=[]
    for op in operations:
        if (op.result or {}).get('deleted'):continue
        pid=op.payload.get('panel_id')
        if pid not in by_panel:continue
        panel,server=by_panel[pid];sample=live.get(pid);remote_id=int((op.result or {}).get('remote_id') or 0)
        rows=sample[0] if sample is not None and remote_id in sample[1] else None
        remote=rows.get(remote_id) if rows is not None else None
        # An authoritative empty/missing row indicates deletion or transfer.
        if rows is not None and remote is None:continue
        item=configuration_data(op,panel,server,remote)
        item['stale']=rows is None and not cached
        item['cached']=cached
        result.append(item)
    return result
