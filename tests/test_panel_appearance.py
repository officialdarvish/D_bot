from datetime import timedelta

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api import admin_web as web
from app.database import defaults
from test_miniapp import client


def test_theme_access_save_and_initial_render(client, monkeypatch):
    _, sessions = client
    monkeypatch.setattr(web, 'SessionLocal', sessions)
    monkeypatch.setattr(defaults, 'SessionLocal', sessions)
    monkeypatch.setattr(web, '_sessions', {'fixture': {
        'username': 'owner', 'csrf': 'fixture-csrf',
        'expires_at': web._now() + timedelta(minutes=5),
    }})
    app = FastAPI()
    app.include_router(web.router)
    endpoint = '/admin/api/v2/theme'
    headers = {'Cookie': 'dbot_admin_token=fixture', 'X-CSRF-Token': 'fixture-csrf'}
    with TestClient(app) as browser:
        assert 'data-palette="dark"' in browser.get('/login').text
        assert browser.post(endpoint, data={'theme': 'light'}).status_code == 401
        assert browser.post(endpoint, headers={'Cookie': headers['Cookie']},
                            data={'theme': 'light'}).status_code == 403
        assert web.PANEL_THEMES['classic']['name'] == 'D Bot V1'
        assert web.PANEL_THEMES['dark']['name'] == 'D Bot Dark'
        for value in sorted(web.PANEL_THEMES):
            result = browser.post(endpoint, headers=headers, data={'theme': value})
            assert result.json() == {'ok': True, 'theme': value}
            public = browser.get('/login/appearance')
            assert public.json() == {'ok': True, 'theme': value}
            assert public.headers['cache-control'] == 'no-store'
            response = browser.get('/login')
            assert f'data-appearance="{value}"' in response.text
            layout = web.PANEL_THEMES[value]['layout']
            assert ('data-palette=' in response.text) == (layout == 'palette')
            assert ('data-dbot-theme="classic"' in response.text) == (layout == 'classic')
            assert response.headers['cache-control'] == 'no-store'
        assert browser.post(endpoint, headers=headers, data={'theme': 'invalid'}).status_code == 400
    with TestClient(app) as other:
        assert f'data-appearance="{value}"' in other.get('/login').text
