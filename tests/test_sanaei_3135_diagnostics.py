"""Mocked official v3.13.5 OpenAPI contract; no real server or customer data.

Source: MHSanaei/3x-ui v3.13.5 docs/public/openapi.json,
NodePendingDeletesPage and NodePendingDeletesSummary. v3.13.0 lacks this endpoint.
"""
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import httpx
import pytest

from app.xui.client import XUIClient, SanaeiNodeApplyUnconfirmed
from app.services.xui_service import XuiService
from test_sanaei_313_contract import simulated_panel
from test_miniapp import client


def response(node_id=7, pending=3, quarantine=2):
    return {"success":True,"msg":"OK","obj":{
        "nodeId":node_id,"items":[{"email":"private@example.test","reason":"ordinary","bindingStage":"unbound"}] if pending else [],
        "nextCursor":"private@example.test" if pending else "", "hasMore":pending>1,
        "summary":{"totalPending":pending,"quarantined":quarantine,"countsByReason":{
            "ordinary":pending-quarantine,"originalIdentityUnavailable":quarantine,
            "receiverIdentityMismatch":0,"boundPeerRequired":0,"other":0,
        }},
    }}


@pytest.mark.parametrize("pending,quarantine", [(0,0),(1,0),(3,2)])
async def test_pending_delete_post_is_read_only_sanitized(simulated_panel,pending,quarantine):
    xui,calls,handler=simulated_panel(response(pending=pending,quarantine=quarantine))
    async with httpx.AsyncClient(base_url=xui.base_url+"/",transport=httpx.MockTransport(handler)) as transport:
        await xui.client.aclose()
        xui.client=transport
        result=await xui.read_pending_delete_summary(7)
    assert result=={"pending_count":pending,"quarantined_count":quarantine}
    assert len(calls)==1 and calls[0].method=="POST"
    assert calls[0].url.path=="/secret/panel/api/nodes/pendingDeletes/7"
    assert json.loads(calls[0].content)=={"limit":1,"includeSummary":True}
    assert not calls[0].url.query and "private@example.test" not in repr(result)
    assert calls[0].headers["Cache-Control"]=="no-store"


@pytest.mark.parametrize("kind", ["wrong_id","missing_summary","invalid_count","hidden_pending","old_404","forbidden","html"])
async def test_pending_delete_invalid_never_zero(simulated_panel,kind):
    data=response()
    if kind=="wrong_id": data["obj"]["nodeId"]=8
    elif kind=="missing_summary": data["obj"].pop("summary")
    elif kind=="invalid_count": data["obj"]["summary"]["totalPending"]=True
    elif kind=="hidden_pending": data["obj"]["summary"]["totalPending"]=0
    xui,calls,handler=simulated_panel(data)
    def respond(request):
        if kind in {"old_404","forbidden","html"}:
            return httpx.Response({"old_404":404,"forbidden":403,"html":200}[kind],
                text="private@example.test",request=request)
        return handler(request)
    async with httpx.AsyncClient(base_url=xui.base_url+"/",transport=httpx.MockTransport(respond)) as transport:
        await xui.client.aclose()
        xui.client=transport
        with pytest.raises(RuntimeError,match="diagnostics unavailable") as err:
            await xui.read_pending_delete_summary(7)
    assert "private@example.test" not in str(err.value)
    assert "private@example.test" not in xui.last_error


async def test_node_list_excludes_transitive_and_validates_records(simulated_panel):
    payload={"success":True,"obj":[{"id":7,"address":"sensitive.test"},{"id":8,"transitive":True},{"id":3,"transitive":False}]}
    xui,calls,handler=simulated_panel(payload)
    async with httpx.AsyncClient(base_url=xui.base_url+"/",transport=httpx.MockTransport(handler)) as transport:
        await xui.client.aclose(); xui.client=transport
        assert await xui.direct_node_ids()==[3,7]
    assert len(calls)==1 and calls[0].method=="GET"


@pytest.mark.parametrize("ids,expected", [([1,2],"partial"),([2],"unavailable"),([1],"complete"),([],"complete")])
async def test_service_aggregates_only_complete_reads(ids,expected):
    async def read(node_id):
        if node_id==2: raise RuntimeError("private@example.test")
        return {"pending_count":4,"quarantined_count":1}
    panel=SimpleNamespace(login=AsyncMock(return_value=True),close=AsyncMock(),
                          direct_node_ids=AsyncMock(return_value=ids),read_pending_delete_summary=AsyncMock(side_effect=read))
    with patch("app.services.xui_service.XUIClient",return_value=panel),patch("app.services.xui_service.decrypt_text",return_value="fixture"):
        result=await XuiService().pending_delete_diagnostics(SimpleNamespace(panel_url="https://example.test",username="",password_encrypted=""))
    assert result["state"]==expected
    assert result["pending_count"]==(4 if ids==[1] else 0 if ids==[] else None)
    assert result["quarantined_count"]==(1 if ids==[1] else 0 if ids==[] else None)
    assert result["node_count"]==len(ids)
    assert "private@example.test" not in repr(result)
    assert panel.close.await_count==1


async def test_404_is_not_absence_on_broken_list():
    xui=object.__new__(XUIClient)
    request=httpx.Request("POST","https://example.test/delete")
    xui.delete_client_by_email=AsyncMock(side_effect=httpx.HTTPStatusError("404",request=request,response=httpx.Response(404,request=request)))
    xui._client_api_request=AsyncMock(side_effect=RuntimeError("bad route"))
    with pytest.raises(RuntimeError,match="could not be verified"):
        await xui.delete_client("alice", "opaque")
    xui.delete_client_by_email.assert_awaited_once_with("alice")


@pytest.mark.parametrize("nodes,success",[([],True),([7],False)])
async def test_confirmed_absence_requires_strict_standalone_read(nodes,success):
    xui=object.__new__(XUIClient)
    xui.delete_client_by_email=AsyncMock(side_effect=RuntimeError("not found"))
    xui._client_api_request=AsyncMock(return_value={"success":True,"obj":[]})
    xui.get_inbounds=AsyncMock(return_value=[])
    xui.direct_node_ids=AsyncMock(return_value=nodes)
    if success:
        result=await xui.delete_client("alice")
        assert result["result"]["verified_absent"] is True
    else:
        with pytest.raises(RuntimeError,match="could not be verified"):
            await xui.delete_client("alice")
    xui.direct_node_ids.assert_awaited_once()


async def test_delete_ambiguous_timeout_does_not_read_or_try_alternate():
    xui=object.__new__(XUIClient)
    xui.delete_client_by_email=AsyncMock(side_effect=httpx.ReadTimeout("timeout"))
    xui._strict_delete_matches=AsyncMock()
    with pytest.raises(RuntimeError,match="unconfirmed"):
        await xui.delete_client("alice","opaque")
    xui.delete_client_by_email.assert_awaited_once_with("alice")
    xui._strict_delete_matches.assert_not_awaited()


async def test_delete_html_success_does_not_count_as_verified(simulated_panel):
    xui,calls,_=simulated_panel({"success":True})
    def handler(request):
        calls.append(request)
        return httpx.Response(200, text="<html>Login</html>",request=request)
    async with httpx.AsyncClient(base_url=xui.base_url+"/",transport=httpx.MockTransport(handler)) as transport:
        await xui.client.aclose(); xui.client=transport
        with pytest.raises(RuntimeError,match="could not be verified"):
            await xui.delete_client("alice")
    assert len([r for r in calls if r.method=="POST"])==1


def test_admin_pending_delete_entry_point_auth_and_serialization(client,monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from app.api import admin_web as web
    from app.database.models import Server
    import asyncio
    _,sessions=client
    monkeypatch.setattr(web,"SessionLocal",sessions)
    diagnostic=XuiService.unavailable_pending_deletes()
    reader=AsyncMock(return_value=diagnostic)
    monkeypatch.setattr(web.XuiService,"pending_delete_diagnostics",reader)
    app=FastAPI();app.include_router(web.router)
    with TestClient(app) as c:
        unauthorized=c.post("/admin/servers/1/pending-deletes",headers={"X-Requested-With":"XMLHttpRequest"},follow_redirects=False)
        assert unauthorized.status_code in (303,401,403)
        reader.assert_not_called()
        app.dependency_overrides[web._auth_user]=lambda:"owner"
        res=c.post("/admin/servers/1/pending-deletes")
        assert res.status_code==200 and res.json()=={"ok":True,"diagnostic":diagnostic}
        assert res.headers["cache-control"]=="no-store"
    async def verify():
        async with sessions() as session:
            server=await session.get(Server,1)
            assert server.meta["sanaei_pending_deletes"]==diagnostic
            assert web.srv_json(server)["sanaei_pending_deletes"]==diagnostic
    asyncio.run(verify())


@pytest.mark.parametrize("data", [
    {"success":False,"obj":[]},
    {"success":True,"obj":{"items":[],"total":True}},
    {"success":True,"obj":{"items":[{"email":"other"}],"total":0}},
    {"success":True,"obj":{"items":[],"total":0,"totalCount":5}},
    {"success":True,"obj":[{"id":123}]},
    {"success":True,"obj":[{"email":""}]},
])
async def test_username_absence_rejects_bad_envelopes_and_rows(data):
    xui=object.__new__(XUIClient)
    xui._client_api_request=AsyncMock(return_value=data)
    xui.get_inbounds=AsyncMock(return_value=[])
    with pytest.raises(RuntimeError):
        await xui.email_exists_casefold("target")
    xui.get_inbounds.assert_not_awaited()


async def test_username_absence_rejects_overlapping_paged_records():
    xui=object.__new__(XUIClient)
    xui._client_api_request=AsyncMock(side_effect=[
        RuntimeError("old route"),
        {"success":True,"obj":{"items":[{"email":"one"},{"email":"two"}],"total":4}},
        {"success":True,"obj":{"items":[{"email":"two"},{"email":"three"}],"total":4}},
    ])
    xui.get_inbounds=AsyncMock(return_value=[])
    with pytest.raises(RuntimeError,match="overlaps"):
        await xui.email_exists_casefold("target")
    xui.get_inbounds.assert_not_awaited()


async def test_username_absence_validates_legacy_membership_list():
    xui=object.__new__(XUIClient)
    xui._client_api_request=AsyncMock(return_value={"success":True,"obj":[]})
    xui.get_inbounds=AsyncMock(return_value=[{"settings":{"clients":{"unexpected":"row"}}}])
    with pytest.raises(RuntimeError):
        await xui.email_exists_casefold("target")
    xui.get_inbounds.return_value=[{"settings":{"clients":[]},"clientStats":[]}]
    assert await xui.email_exists_casefold("target") is False
