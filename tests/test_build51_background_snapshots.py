"""Background coalescing, scoped list verification and read-only safety."""
import asyncio
from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import pytest

from test_miniapp import client
from app.database.models import ClientService, Server
from app.jobs import server_sync
from app.services import panel_snapshot as snap
from app.services import background_panel_reads as cache
from app.services.panel_read_diagnostics import PanelReadRejected, describe_read_failure
from app.services.pasarguard_service import PasarGuardService

G = 1024**3


async def seed(sessions, kind="pasarguard", scope="own"):
    async with sessions() as s:
        server = await s.get(Server, 1)
        server.server_type=kind
        server.meta={
            "auth_mode":"api_key", "pasarguard_admin_username":"fixture",
            "pasarguard_capabilities":{"users_read":True,"users_read_scope":scope},
        }
        for i in (1,2):
            svc = await s.get(ClientService,i)
            svc.total_bytes=30*G; svc.used_bytes=12*G; svc.expires_at=None
        await s.commit()


def pgrow(name, ident=17, owner=7, used=13*G):
    return {"id":ident,"username":name,"status":"active","expire":None,
            "data_limit":30*G,"used_traffic":used,"admin":{"id":owner}}


def profile(scope="own"):
    return {"id":7,"username":"fixture","role":{"is_owner":False,
            "permissions":{"users":{"read":{"scope":1 if scope=="own" else 2}}}}}


async def survey(sessions, sid, flag=True):
    async with sessions() as s:
        if flag:
            s.info["background_usage_scan"] = True
        svc = await s.get(ClientService,sid)
        result = await snap.refresh_panel_snapshot(s,svc)
        stamp = s.info.get("snapshot_observed_at")
        await s.commit()
        return result,stamp,svc.used_bytes


async def test_pasarguard_scoped_bulk_coalesces_across_sessions_and_keeps_timestamp(client,monkeypatch):
    _,sessions=client;await seed(sessions)
    async def request(server,method,path,params=None):
        assert method=="GET" and path=="/api/users"
        assert params["admin_ids"]==7 and params["load_sub"]=="false"
        return {"users":[pgrow("mine",17),pgrow("other",18)],"total":2}
    list_read=AsyncMock(side_effect=request)
    monkeypatch.setattr(PasarGuardService,"_request",list_read)
    monkeypatch.setattr(PasarGuardService,"get_admin_profile",AsyncMock(return_value=profile()))
    exact=AsyncMock(side_effect=AssertionError("Unnecessary exact read"))
    monkeypatch.setattr(PasarGuardService,"get_user",exact)
    a=await survey(sessions,1);b=await survey(sessions,2);c=await survey(sessions,1)
    assert a[0] is b[0] is c[0] is True and a[2]==b[2]==c[2]==13*G
    assert a[1]==b[1]==c[1] and a[1] is not None
    assert list_read.await_count==1 and exact.await_count==0


@pytest.mark.parametrize("reason",["wrong_owner","missing_row","bad_total","duplicate"])
async def test_ambiguous_pasarguard_bulk_falls_back_to_exact(client,monkeypatch,reason):
    _,sessions=client;await seed(sessions)
    data={"users":[pgrow("mine",17)],"total":1}
    if reason=="wrong_owner":data["users"]=[pgrow("mine",17,owner=9)]
    if reason=="missing_row":data={"users":[pgrow("other",18)],"total":1}
    if reason=="bad_total":data["total"]=0
    if reason=="duplicate":data={"users":[pgrow("mine",17),pgrow("mine",18)],"total":2}
    monkeypatch.setattr(PasarGuardService,"get_admin_profile",AsyncMock(return_value=profile()))
    monkeypatch.setattr(PasarGuardService,"_request",AsyncMock(return_value=data))
    exact=AsyncMock(return_value=pgrow("mine",17,used=14*G))
    monkeypatch.setattr(PasarGuardService,"get_user",exact)
    assert (await survey(sessions,1))[2]==14*G
    exact.assert_awaited_once()


async def test_background_scope_masked_missing_and_manual_read_are_not_conflated(client,monkeypatch):
    _,sessions=client;await seed(sessions)
    monkeypatch.setattr(PasarGuardService,"get_admin_profile",AsyncMock(return_value=profile()))
    monkeypatch.setattr(PasarGuardService,"_request",AsyncMock(return_value={"users":[],"total":0}))
    exact=AsyncMock(return_value=None);monkeypatch.setattr(PasarGuardService,"get_user",exact)
    result=await survey(sessions,1)
    assert result[0] is None and result[2]==12*G
    async with sessions() as s:
        assert (await s.get(ClientService,1)).is_active
    # Default/manual still performs the current exact verification path.
    result=await survey(sessions,1,flag=False)
    assert result[0] is False and exact.await_count==2


async def test_stale_revision_renewal_zero_counter_and_near_threshold_force_exact(client,monkeypatch):
    _,sessions=client;await seed(sessions)
    monkeypatch.setattr(PasarGuardService,"get_admin_profile",AsyncMock(return_value=profile()))
    monkeypatch.setattr(PasarGuardService,"_request",AsyncMock(return_value={"users":[pgrow("mine",17)],"total":1}))
    exact=AsyncMock(return_value=pgrow("mine",17,used=1*G))
    monkeypatch.setattr(PasarGuardService,"get_user",exact)
    assert (await survey(sessions,1))[2]==13*G
    async with sessions() as s:
        svc=await s.get(ClientService,1);svc.used_bytes=0;await s.commit()
    assert (await survey(sessions,1))[2]==1*G and exact.await_count==1
    async with sessions() as s:
        svc=await s.get(ClientService,1);svc.expires_at=datetime.utcnow()+timedelta(minutes=20)
        await s.commit()
    assert (await survey(sessions,1))[0] is True and exact.await_count==2


async def test_key_rejection_cooldown_shared_but_manual_and_new_credentials_read(client,monkeypatch,caplog):
    _,sessions=client;await seed(sessions)
    # Unknown list scope => targeted reads (no extra probes).
    async with sessions() as s:
        server=await s.get(Server,1);server.meta={"auth_mode":"api_key"};await s.commit()
    exact=AsyncMock(side_effect=PanelReadRejected("secret URL",401,api_key=True))
    monkeypatch.setattr(PasarGuardService,"get_user",exact)
    assert (await survey(sessions,1))[0] is None
    assert (await survey(sessions,2))[0] is None
    assert exact.await_count==1
    assert (await survey(sessions,1,flag=False))[0] is None
    assert exact.await_count==2
    async with sessions() as s:
        server=await s.get(Server,1);server.password_encrypted="changed";await s.commit()
    assert (await survey(sessions,1))[0] is None and exact.await_count==3
    logs="\n".join(record.getMessage() for record in caplog.records)
    assert "key_rejected_possible_exhaustion" in logs and "secret URL" not in logs


async def test_disabled_server_and_terminal_usage_scan_do_not_probe(client,monkeypatch):
    _,sessions=client;await seed(sessions)
    async with sessions() as s:
        server=await s.get(Server,1);server.is_active=False;await s.commit()
    exact=AsyncMock(side_effect=AssertionError("disabled server contacted"))
    monkeypatch.setattr(PasarGuardService,"get_user",exact)
    assert (await survey(sessions,1))[0] is None and exact.await_count==0
    async with sessions() as s:
        server=await s.get(Server,1);server.is_active=True;server.meta={}
        svc=await s.get(ClientService,1);svc.is_active=False;svc.disabled_at=datetime.utcnow();svc.disabled_reason="expired"
        other=await s.get(ClientService,2);other.is_active=False;other.disabled_at=datetime.utcnow();other.disabled_reason="disabled_on_panel"
        await s.commit()
    monkeypatch.setattr(server_sync,"SessionLocal",sessions)
    calls=[]
    async def read(session,svc,*,server):
        assert session.info["background_usage_scan"]
        calls.append(svc.id)
        return True
    monkeypatch.setattr(snap,"refresh_panel_snapshot",read)
    await server_sync.sync_all_usage()
    assert calls==[2]


async def test_static_key_background_rejection_no_reauth_replay(monkeypatch):
    from app.services import pasarguard_service as pg
    monkeypatch.setattr(pg,"decrypt_text",lambda _: "pg_key_private")
    server=SimpleNamespace(panel_url="https://example.test",username="fixture",password_encrypted="fake",meta={"auth_mode":"api_key"})
    calls=[]
    original=httpx.AsyncClient
    def handler(req):
        calls.append(req.url.path)
        if req.url.path=="/api/admin":
            return httpx.Response(200,json=profile())
        return httpx.Response(401,json={"detail":"Could not validate credentials"})
    monkeypatch.setattr(pg.httpx,"AsyncClient",lambda **kw:original(transport=httpx.MockTransport(handler),**kw))
    api=PasarGuardService();api._background_usage_reads=True
    # Reuse actual authenticated admin response; don't charge the same key twice.
    assert await api.get_admin_profile(server)==profile()
    with pytest.raises(PanelReadRejected) as exc:await api.get_user(server,"mine")
    diagnostic=describe_read_failure(exc.value)
    assert diagnostic.status==401 and diagnostic.credential_hint=="key_rejected_possible_exhaustion"
    assert calls==["/api/admin","/api/user/by-username/mine"]


def test_rate_limit_and_exhaustion_reports_use_only_verified_evidence():
    from app.services.incident_report import classify
    rate=describe_read_failure(PanelReadRejected("private-url",429,retry_after="120"))
    assert rate.status==429 and rate.retry_after==120 and rate.credential_hint=="rate_limited"
    assert "private-url" not in rate.fields()
    assert "وقفه" in classify("Panel snapshot unavailable " + rate.fields())[3]
    auth=describe_read_failure(PanelReadRejected("private-key",401,api_key=True))
    reason=classify("Panel snapshot unavailable " + auth.fields())[3]
    assert "علت قطعی" in reason and "سقف" in reason
