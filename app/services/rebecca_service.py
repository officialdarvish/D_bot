"""Adapter for Rebecca v1.9.5's documented user and service HTTP API."""
from datetime import datetime, timedelta, timezone
import re
from urllib.parse import quote, urlsplit, urlunsplit
from uuid import uuid4

import httpx

from app.core.security import decrypt_text
from app.services.pasarguard_service import PasarGuardCreateUnconfirmed, PasarGuardUsernameConflict
from app.services.rebecca_subscription import absolute_link, profile_links, subscription_links
from app.services.traffic_units import gb_to_bytes


def panel_parts(url, prefix=None):
    raw = str(url or '').strip()
    parts = urlsplit(raw)
    if (parts.scheme not in {'http', 'https'} or not parts.hostname or parts.username
            or parts.password or parts.query or parts.fragment or any(c.isspace() for c in raw)):
        raise ValueError('Enter a valid Rebecca panel URL.')
    parts.port
    path = '/' + str(prefix or '').strip().strip('/')
    path = (path.rstrip('/') or parts.path.rstrip('/'))
    for suffix in ('/api/v2', '/api', '/dashboard', '/login', '/docs'):
        if path.endswith(suffix):
            path = path[:-len(suffix)]
            break
    if (any(c.isspace() for c in path) or any(c in path for c in ('?', '#', '\\', '://'))
            or any(part in {'.', '..'} for part in path.split('/'))):
        raise ValueError('Enter a valid Rebecca API reverse proxy prefix.')
    origin = urlunsplit((parts.scheme, parts.netloc, '', '', ''))
    return origin, path + '/' if path else '/', origin + path


def api_key(value):
    key = str(value or '').strip()
    if not re.fullmatch(r'rk_[A-Za-z0-9_-]+', key):
        raise ValueError('Enter a personal Rebecca API key (rk_…) from My Account → API Keys.')
    return key


def service_id(server, ids):
    choices = list(dict.fromkeys(int(i) for i in ids or [] if int(i) > 0))
    if not choices:
        meta = server.meta or {}
        choices = [int(meta['rebecca_default_service_id'])] if meta.get('rebecca_default_service_id') else meta.get('inbound_ids', [])
    if len(choices) != 1:
        raise ValueError('Select exactly one Rebecca Service or set a default Service on the server.')
    return int(choices[0])


def expires(days):
    return int((datetime.now(timezone.utc) + timedelta(days=days)).timestamp()) if days else None


def username_path(username):
    if not re.fullmatch(r'[A-Za-z0-9._@-]{3,32}', username):
        raise ValueError('Rebecca usernames require 3–32 ASCII letters, digits, dots, underscores, @ or hyphens.')
    return '/api/user/' + quote(username, safe='')


class RebeccaAPIError(RuntimeError):
    def __init__(self, status, method, *, user_missing=False):
        self.status = status
        self.user_missing = user_missing
        hints = {401: 'Check the personal API key.', 403: 'Check the assigned Services and admin permissions.',
                 404: 'Check the origin, reverse proxy prefix and requested resource.'}
        super().__init__(f'Rebecca API {method} failed ({status}). {hints.get(status, "")}'.rstrip())


class RebeccaCreateUnconfirmed(PasarGuardCreateUnconfirmed):
    user_message = 'نتیجهٔ ساخت کاربر Rebecca هنوز تأیید نشده است. برای جلوگیری از ساخت تکراری، مدیر باید وضعیت سفارش را بررسی کند.'

    def __init__(self, cause):
        self.error_code = type(cause).__name__
        RuntimeError.__init__(self, 'Rebecca may have created the user, but the result could not be verified.')


class RebeccaService:
    async def _request(self, server, method, path, **kwargs):
        _, _, base = panel_parts(server.panel_url, (server.meta or {}).get('panel_path'))
        headers = {'Accept': 'application/json', 'Authorization': 'Bearer ' + api_key(decrypt_text(server.password_encrypted))}
        async with httpx.AsyncClient(timeout=httpx.Timeout(25, connect=8), follow_redirects=False) as client:
            response = await client.request(method, base + path, headers=headers, **kwargs)
        if not response.is_success:
            missing = False
            if response.status_code == 404:
                try:
                    missing = response.json().get('detail', '').casefold() == 'user not found'
                except (ValueError, AttributeError):
                    pass
            raise RebeccaAPIError(response.status_code, method, user_missing=missing)
        try:
            result = response.json()
            if not isinstance(result, dict):
                raise ValueError
            return result
        except ValueError:
            raise httpx.ReadError('Rebecca returned an invalid JSON response.') from None

    async def list_groups(self, server):
        choices = {}
        for offset in range(0, 10000, 100):
            data = await self._request(server, 'GET', '/api/v2/services', params={'offset': offset, 'limit': 100})
            rows = data.get('services')
            if not isinstance(rows, list) or not isinstance(data.get('total'), int):
                raise RuntimeError('Invalid Rebecca Services response.')
            choices.update({row['id']: {'id': row['id'], 'name': row['name']}
                            for row in rows if row.get('has_hosts') and not row.get('broken')})
            if len(rows) < 100 or offset + len(rows) >= data['total']:
                return list(choices.values())
        raise RuntimeError('Rebecca Services exceed the supported pagination limit.')

    async def probe_server(self, server):
        groups = await self.list_groups(server)
        users = await self._request(server, 'GET', '/api/users', params={'limit': 1})
        if not isinstance(users.get('users'), list):
            raise RuntimeError('Invalid Rebecca users response.')
        return {'ok': bool(groups), 'groups': groups, 'templates': [], 'api_base': '/api',
                'missing': [] if groups else ['Rebecca Service with a working Host'],
                'access': {'role_name': 'Rebecca API key', 'require_template': False}}

    async def test_server(self, server):
        probe = await self.probe_server(server)
        return probe['ok'], probe['groups']

    def normalize(self, server, data):
        required = {'username', 'used_traffic', 'data_limit', 'expire', 'status', 'service_id'}
        if not required.issubset(data) or data['used_traffic'] is None:
            raise RuntimeError('Incomplete Rebecca user data. Check API permissions.')
        alternatives = data.get('subscription_urls') or {}
        primary = data.get('subscription_url') or alternatives.get('primary') or ''
        # Subadress aliases survive revoke_sub. Use a revocable credential link
        # when the panel prefers that stable alias.
        if primary and primary == alternatives.get('subadress'):
            primary = alternatives.get('username-key') or alternatives.get('key') or primary
        primary = absolute_link(server, primary)
        links = subscription_links(server, primary, canonical=True)
        return {**data, 'subscription_url': links[0]['url'] if links else '',
                'sub_link': links[0]['url'] if links else '', 'subscription_links': links,
                'subscription_page': primary, 'connection_links': profile_links(data),
                'used_traffic': int(data['used_traffic']), 'used_bytes': int(data['used_traffic']),
                'enabled': data['status'] == 'active', 'data_limit': int(data['data_limit'] or 0),
                'total_bytes': int(data['data_limit'] or 0), 'expire': int(data['expire'] or 0),
                'group_ids': [data['service_id']] if data['service_id'] else [],
                'inbound_ids': [data['service_id']] if data['service_id'] else [],
                'disabled': data['status'] == 'disabled'}

    async def get_user(self, server, username):
        try:
            data = await self._request(server, 'GET', username_path(username))
        except RebeccaAPIError as exc:
            if exc.user_missing:
                return None
            raise
        if data.get('username') != username:
            raise RuntimeError('Rebecca returned a different user.')
        if not data.get('used_traffic'):
            usage = await self._request(server, 'GET', username_path(username) + '/usage')
            if usage.get('username') != username or not isinstance(usage.get('usages'), list):
                raise RuntimeError('Rebecca did not confirm access to the usage counters.')
        return self.normalize(server, data)

    async def published_profiles(self, server, user):
        """Read Rebecca's private /info with no admin key, on a configured origin."""
        page = urlsplit(user['subscription_page'])
        origins = {(parts.scheme, parts.netloc.lower())
                   for value in (server.panel_url, server.subscription_url) if value
                   for parts in (urlsplit(value),)}
        if not page.hostname or (page.scheme, page.netloc.lower()) not in origins:
            return []
        url = urlunsplit((page.scheme, page.netloc, page.path.rstrip('/') + '/info', page.query, ''))
        try:
            async with httpx.AsyncClient(timeout=httpx.Timeout(6, connect=4), follow_redirects=False) as client:
                response = await client.get(url, headers={'Accept': 'application/json'})
                response.raise_for_status()
                data = response.json()
            if not isinstance(data, dict) or data.get('user', {}).get('username') != user['username']:
                return []
        except (httpx.HTTPError, ValueError, AttributeError):
            return []
        rows = []
        for key, label in {'openvpn': 'OpenVPN', 'wireguard': 'WireGuard', 'amneziawg': 'AmneziaWG'}.items():
            section = data.get(key)
            if not isinstance(section, dict) or not isinstance(section.get('downloads'), list):
                continue
            for link in profile_links({'links': section['downloads']}):
                if link['format'] == 'file':
                    rows.append({**link, 'label': label})
        return rows

    async def _existing(self, server, username):
        user = await self.get_user(server, username)
        if not user:
            raise RuntimeError('Rebecca user not found.')
        return user

    async def current_subscription_link(self, server, username, *responses):
        for row in reversed(responses):
            if row and row.get('username') == username and row.get('sub_link'):
                return row['sub_link']
        user = await self._existing(server, username)
        if not user['sub_link']:
            raise RuntimeError('Rebecca did not publish a subscription URL for this user.')
        return user['sub_link']

    async def create_user_on_plan(self, server, plan, username):
        username_path(username)
        if getattr(plan, 'hwid_limit', 0):
            raise ValueError('Rebecca does not expose HWID device limits.')
        marker = 'D BOT ' + uuid4().hex
        limit = 0 if getattr(plan, 'is_unlimited', False) else gb_to_bytes(plan.volume_gb)
        if getattr(plan, 'is_test_account', False) and limit <= 0:
            raise ValueError('Rebecca trials require a positive quota.')
        payload = {'username': username, 'service_id': service_id(server, plan.inbound_ids),
                   'data_limit': limit, 'expire': expires(plan.duration_days), 'status': 'active', 'note': marker}

        def confirmed(row):
            return (row and row['username'] == username and row.get('note') == marker
                    and row['data_limit'] == limit and row['expire'] == (payload['expire'] or 0)
                    and row['service_id'] == payload['service_id'] and row['status'] == 'active'
                    and row['sub_link'])

        try:
            data = await self._request(server, 'POST', '/api/v2/users', json=payload)
            result = self.normalize(server, data)
            if confirmed(result):
                return result
            failure = RuntimeError('Rebecca creation response did not confirm the provisioned user.')
        except RebeccaAPIError as exc:
            if exc.status == 409:
                raise PasarGuardUsernameConflict('Rebecca username already exists.') from exc
            if exc.status < 500:
                raise
            failure = exc
        except (httpx.TransportError, RuntimeError, ValueError) as exc:
            failure = exc
        try:
            result = await self.get_user(server, username)
            if confirmed(result):
                return result
        except Exception:
            pass
        raise RebeccaCreateUnconfirmed(failure) from failure

    async def _update(self, server, username, payload):
        data = await self._request(server, 'PUT', '/api/v2/users/' + username_path(username).rsplit('/', 1)[-1], json=payload)
        if 'data_limit' not in data:
            return await self._existing(server, username)
        if data.get('username') != username:
            raise RuntimeError('Rebecca returned a different user.')
        return self.normalize(server, data)

    async def update_user(self, server, username, *, data_limit_bytes=None, expire_at=None, expire_days=None,
                          group_ids=None, hwid_limit=None, status='active'):
        payload = {}
        if data_limit_bytes is not None:
            payload['data_limit'] = max(0, int(data_limit_bytes))
        if expire_at is not None:
            payload['expire'] = int((expire_at if expire_at.tzinfo else expire_at.replace(tzinfo=timezone.utc)).timestamp())
        elif expire_days is not None:
            payload['expire'] = expires(expire_days)
        if group_ids is not None:
            payload['service_id'] = service_id(server, group_ids)
        if status is not None:
            payload['status'] = status
        if hwid_limit:
            raise ValueError('Rebecca does not expose HWID device limits.')
        return await self._update(server, username, payload)

    async def renew_user_on_plan(self, server, plan, username):
        user = await self._existing(server, username)
        limit = 0 if getattr(plan, 'is_unlimited', False) else user['used_traffic'] + gb_to_bytes(plan.volume_gb)
        return await self._update(server, username, {'data_limit': limit, 'expire': expires(plan.duration_days),
            'status': 'active', 'service_id': service_id(server, plan.inbound_ids or user['inbound_ids'])})

    async def add_volume(self, server, username, add_bytes):
        user = await self._existing(server, username)
        if not user['data_limit']:
            return user
        return await self._update(server, username, {'data_limit': user['data_limit'] + max(0, int(add_bytes))})

    async def add_days(self, server, username, days):
        user = await self._existing(server, username)
        if not user['expire']:
            return user
        return await self._update(server, username, {
            'expire': max(user['expire'], int(datetime.now(timezone.utc).timestamp())) + max(0, int(days)) * 86400})

    async def set_enabled(self, server, username, enabled):
        return await self._update(server, username, {'status': 'active' if enabled else 'disabled'})

    async def delete_user(self, server, username):
        try:
            await self._request(server, 'DELETE', username_path(username))
        except RebeccaAPIError as exc:
            if not exc.user_missing:
                raise

    async def revoke_subscription(self, server, username):
        old = await self._existing(server, username)
        data = await self._request(server, 'POST', username_path(username) + '/revoke_sub')
        result = self.normalize(server, data) if 'data_limit' in data else await self._existing(server, username)
        if (result['username'] != username or not result['sub_link'] or result['sub_link'] == old['sub_link']
                or (old.get('credential_key') and result.get('credential_key') == old['credential_key'])):
            raise RuntimeError('Rebecca did not confirm subscription rotation.')
        return result
