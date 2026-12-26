"""Contract tests against JSON shapes from Sanaei v3.13.0 controllers.

No production server, credentials, or remote mutation is used.
"""
from unittest.mock import AsyncMock
import httpx
import pytest

from app.xui.client import XUIClient, SanaeiNodeApplyUnconfirmed, SANAEI_MIN_API_VERSION, SANAEI_TARGET_VERSION
from app.services.xui_service import XuiService

@pytest.fixture
def simulated_panel(monkeypatch):
    for key in ("ALL_PROXY", "HTTP_PROXY", "HTTPS_PROXY", "all_proxy", "http_proxy", "https_proxy"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setattr(XUIClient, "_shared_clients", {})
    monkeypatch.setattr(XUIClient, "_shared_auth_locks", {})
    monkeypatch.setattr(XUIClient, "_shared_auth_until", {})
    def create(response):
        calls = []
        def handler(request):
            calls.append(request)
            return httpx.Response(200, json=response, request=request)
        client = XUIClient("https://panel.example/secret", "fixture", "token:fixture")
        return client, calls, handler
    return create

@pytest.mark.parametrize("obj", [None, {}, {"nodePending": False}, {"nodeResults": [{"nodeId": 7, "status": "applied"}]}, {"nodePending":False,"nodeResults":None}])
async def test_legacy_and_new_confirmed_json_write(simulated_panel,obj):
    expected={"success":True,"msg":"ok","obj":obj}
    xui,calls,handler=simulated_panel(expected)
    async with httpx.AsyncClient(base_url=xui.base_url+"/",transport=httpx.MockTransport(handler), headers=xui.client.headers) as client:
        await xui.client.aclose()
        xui.client=client
        assert await xui.create_client({"email":"alice","totalGB":1024}, [3])==expected
    assert len(calls)==1 and calls[0].method=="POST"
    assert calls[0].url.path=="/secret/panel/api/clients/add"
    assert calls[0].headers["accept"].startswith("application/json")
    assert calls[0].headers["authorization"]=="Bearer fixture"
    assert SANAEI_MIN_API_VERSION=="3.8.0" and SANAEI_TARGET_VERSION=="3.13.0"

@pytest.mark.parametrize("obj", [
    {"nodePending":True},
    {"nodeResults":[{"nodeId":7,"status":"pending","reason":"timeout"}]},
    {"nodeResults":[{"nodeId":7,"status":"applied"},{"nodeId":8,"status":"failed","reason":"secret"}]},
    {"deleteOutcome":"pending"},
    {"nodeResults":[{"nodeId":9,"status":"unknown"}]},
    {"nodeResults":"invalid"},
])
@pytest.mark.parametrize("success",[True,False])
async def test_unconfirmed_write_never_replayed_or_treated_as_success(simulated_panel,obj,success):
    xui,calls,handler=simulated_panel({"success":success,"obj":obj})
    async with httpx.AsyncClient(base_url=xui.base_url+"/",transport=httpx.MockTransport(handler)) as client:
        await xui.client.aclose()
        xui.client=client
        with pytest.raises(SanaeiNodeApplyUnconfirmed) as err:
            await xui.update_client("alice", {"totalGB":1024})
    assert len(calls)==1
    assert not XuiService()._is_transient_panel_error(err.value)
    assert "secret" not in str(err.value) and "timeout" not in str(err.value)

async def test_delete_stops_before_alternate_identifier_when_node_pending():
    xui=object.__new__(XUIClient)
    xui.delete_client_by_email=AsyncMock(side_effect=SanaeiNodeApplyUnconfirmed(operation="del",nodes=[7]))
    xui.find_client_by_identifiers=AsyncMock()
    with pytest.raises(SanaeiNodeApplyUnconfirmed):
        await xui.delete_client("alice","fixture-alternate")
    xui.delete_client_by_email.assert_awaited_once_with("alice")
    xui.find_client_by_identifiers.assert_not_awaited()

@pytest.mark.parametrize("stage",["update","attach","enable","detach"])
async def test_renewal_never_reconciles_pending_node_from_master_read(monkeypatch,stage):
    import app.xui.client as module
    monkeypatch.setattr(module.asyncio,"sleep",AsyncMock())
    xui=object.__new__(XUIClient)
    target={}
    pending=SanaeiNodeApplyUnconfirmed(operation=stage,nodes=[7])
    async def find(email):
        return {"client":{"email":email,"id":"4b51495f-b409-44a8-a020-20a4af05a332",
                   "totalGB":target.get("totalGB",10*module.GB),"expiryTime":target.get("expiryTime",1),
                   "enable":stage!="enable" and bool(target)},
                "inbound_ids":[1,2],"used_traffic":0}
    async def update(payload):
        target.update(payload)
        if stage=="update":
            raise pending
        return {"success":True}
    xui.find_client=AsyncMock(side_effect=find)
    xui.reset_client_traffic=AsyncMock(return_value={"success":True})
    xui._update_client=AsyncMock(side_effect=update)
    xui.attach_client=AsyncMock(side_effect=pending if stage=="attach" else None,return_value={"success":True})
    xui.bulk_attach_clients=AsyncMock()
    xui.bulk_set_enabled=AsyncMock(side_effect=pending if stage=="enable" else None,return_value={"success":True})
    xui.set_client_enabled=AsyncMock()
    xui.detach_client=AsyncMock(side_effect=pending if stage=="detach" else None,return_value={"success":True})
    xui._list_clients_api=AsyncMock(return_value=[])
    with pytest.raises(SanaeiNodeApplyUnconfirmed):
        await xui.reset_client_plan("alice",20,30,inbound_ids=[1],exact_inbound_scope=True)
    xui._update_client.assert_awaited_once()
    xui.bulk_attach_clients.assert_not_awaited()
    xui.set_client_enabled.assert_not_awaited()
    if stage=="update":
        xui.attach_client.assert_not_awaited()
    if stage=="attach":
        xui.detach_client.assert_not_awaited()


def test_node_diagnostic_uses_only_upstream_allowlisted_codes_and_ids():
    from app.xui.client import _require_node_application
    payload = {
        'success': True,
        'msg': 'PRIVATE_PANEL_MESSAGE https://secret.invalid',
        'obj': {
            'nodePending': True,
            'nodeResults': [
                {'nodeId': 7, 'status': 'pending', 'reason': 'timeout'},
                {'nodeId': 8, 'status': 'failed', 'reason': 'local_save_failed'},
                {'nodeId': 9, 'status': 'PRIVATE_STATUS', 'reason': 'PRIVATE_REASON'},
                {'nodeId': 10, 'status': 'applied'},
                'PRIVATE_ROW',
            ],
            'deleteOutcome': 'pending', 'deletePendingReason': 'child_delete_pending',
        },
    }
    with pytest.raises(SanaeiNodeApplyUnconfirmed) as caught:
        _require_node_application(payload, 'POST', '/panel/api/clients/update/PRIVATE_CLIENT?token=PRIVATE_TOKEN')
    exc = caught.value
    assert exc.nodes == (7, 8, 9)
    assert 'timeout' not in str(exc)  # remains non-retryable
    assert not XuiService()._is_transient_panel_error(exc)
    detail = exc.diagnostic_log()
    assert 'operation=update | method=POST | api_success=true | unconfirmed_nodes=7,8,9' in detail
    assert 'obj.nodePending=true' in detail
    assert 'nodeId=7 status=pending reason=timeout' in detail
    assert 'nodeId=8 status=failed reason=local_save_failed' in detail
    assert 'nodeId=9 status=unrecognized reason=unrecognized' in detail
    assert 'status=invalid' in detail
    assert 'deleteOutcome=pending deletePendingReason=child_delete_pending' in detail
    assert 'PRIVATE' not in detail and 'https://' not in detail
    assert 'nodeId=10' not in detail
    assert 'nodeId=7 status=pending reason=timeout' in exc.diagnostic_summary()


def test_node_diagnostic_is_bounded_and_reports_invalid_and_legacy_shapes():
    from app.xui.client import _require_node_application
    with pytest.raises(SanaeiNodeApplyUnconfirmed) as caught:
        _require_node_application({'success': False, 'obj': {'nodePending': True, 'nodeResults': 'PRIVATE'},
                                   'data': {'nodeResults': [{'nodeId': i, 'status': 'pending', 'reason': 'busy'} for i in range(1, 100)]}},
                                  'POST', '/panel/api/clients/update/PRIVATE')
    detail = caught.value.diagnostic_log()
    assert 'api_success=false' in detail and 'obj.nodeResults=invalid_type' in detail
    assert 'additional_diagnostics_omitted=' in detail and len(detail.splitlines()) <= 34
    assert 'PRIVATE' not in detail
    with pytest.raises(SanaeiNodeApplyUnconfirmed) as legacy:
        _require_node_application({'obj': {'nodePending': True}}, 'POST', '/panel/api/clients/update/a')
    assert 'unconfirmed_nodes=not_reported' in legacy.value.diagnostic_log()
    assert 'obj.nodePending=true' in legacy.value.diagnostic_log()
