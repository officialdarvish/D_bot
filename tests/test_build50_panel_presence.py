from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app.services.panel_presence import PanelUserMissing, is_confirmed_missing
from app.services.pasarguard_service import PasarGuardService
from app.services.nx_service import NxService


@pytest.mark.parametrize('message', [
    'HTTP 404',
    'PasarGuard API GET /api/user/by-username/demo failed (404): Not Found',
    'PasarGuard API GET /api/groups/simple failed (404): user not found',
    'NX API DELETE /users/1 failed (404). Check panel URL',
    'X-UI delete client failed: 404 not found',
])
def test_unavailable_route_is_not_deleted_account(message):
    assert not is_confirmed_missing(RuntimeError(message))


def test_explicit_user_missing_and_legacy_exact_message():
    assert is_confirmed_missing(PanelUserMissing('confirmed absent'))
    assert is_confirmed_missing(RuntimeError('PasarGuard API failed (404): user not found'))


@pytest.mark.asyncio
async def test_pasarguard_only_confirms_user_specific_missing(monkeypatch):
    server=SimpleNamespace(server_type='pasarguard')
    api=PasarGuardService()
    ambiguous=RuntimeError('PasarGuard API GET /api/user/by-username/demo failed (404): Not Found')
    monkeypatch.setattr(api, '_request', AsyncMock(side_effect=ambiguous))
    with pytest.raises(RuntimeError, match='Not Found'):
        await api.get_user(server, 'demo')
    with pytest.raises(RuntimeError, match='Not Found'):
        await api.delete_user(server, 'demo')
    monkeypatch.setattr(api, '_request', AsyncMock(side_effect=PanelUserMissing('confirmed absent')))
    assert await api.get_user(server, 'demo') is None
    await api.delete_user(server, 'demo')


@pytest.mark.asyncio
async def test_nx_incomplete_pagination_never_claims_absent(monkeypatch):
    api=NxService()
    remote=AsyncMock(side_effect=[{'items':[{'id':1,'name':'other'}],'total':2}, {'items':[],'total':2}])
    monkeypatch.setattr(api,'_request',remote)
    with pytest.raises(RuntimeError,match='Incomplete'):
        await api.get_user(object(),'demo')
    assert remote.await_args_list[1].kwargs['params']['offset']==1


@pytest.mark.asyncio
async def test_nx_valid_empty_list_and_wrong_path_distinguished(monkeypatch):
    api=NxService()
    monkeypatch.setattr(api,'_request',AsyncMock(return_value={'items':[],'total':0}))
    assert await api.get_user(object(),'demo') is None
    monkeypatch.setattr(api,'_request',AsyncMock(side_effect=RuntimeError('NX API GET /users failed (404)')))
    with pytest.raises(RuntimeError,match='404'):
        await api.get_user(object(),'demo')


@pytest.mark.asyncio
async def test_nx_duplicate_identifier_list_is_not_trusted(monkeypatch):
    api=NxService()
    monkeypatch.setattr(api,'_request',AsyncMock(return_value={'items':[{'id':1,'name':'a'},{'id':1,'name':'b'}],'total':2}))
    with pytest.raises(RuntimeError,match='repeated'):
        await api.get_user(object(),'demo')


@pytest.mark.asyncio
@pytest.mark.parametrize('body,structured,missing',[
    ('User not found',True,True),
    ('Not Found',True,False),
    ('User not found',False,False),
])
async def test_pasarguard_actual_http_404_distinguishes_body(monkeypatch,body,structured,missing):
    import httpx
    for key in ('HTTP_PROXY','HTTPS_PROXY','ALL_PROXY','http_proxy','https_proxy','all_proxy'):
        monkeypatch.delenv(key,raising=False)
    api=PasarGuardService()
    server=SimpleNamespace(server_type='pasarguard')
    monkeypatch.setattr(api,'_auth_headers',AsyncMock(return_value=({},'https://panel.test')))
    response=httpx.Response(404,json={'detail':body}) if structured else httpx.Response(404,text=body)
    monkeypatch.setattr(api,'_network_request',AsyncMock(return_value=response))
    if missing:
        assert await api.get_user(server,'demo') is None
        await api.delete_user(server,'demo')
    else:
        with pytest.raises(RuntimeError):
            await api.get_user(server,'demo')
        with pytest.raises(RuntimeError):
            await api.delete_user(server,'demo')
