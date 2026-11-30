"""Keep Rebecca's panel-issued subscription addresses intact."""
from urllib.parse import urlsplit, urlunsplit


def absolute_link(server, value):
    if not isinstance(value, str) or not value.strip():
        return ''
    link = value.strip()
    if '\\' in link or link.startswith('//') or any(c.isspace() or ord(c) < 32 or ord(c) == 127 for c in link):
        raise ValueError('Rebecca returned an invalid subscription URL.')
    if link.startswith('/'):
        base = getattr(server, 'subscription_url', None) or server.panel_url
        origin = urlsplit(base)
        link = urlunsplit((origin.scheme, origin.netloc, '', '', '')) + link
    parts = urlsplit(link)
    if parts.scheme not in {'http', 'https'} or not parts.hostname or parts.username or parts.password:
        raise ValueError('Rebecca returned an invalid subscription URL.')
    parts.port
    return link


def subscription_links(server, data):
    """Read the primary address and any alternatives supplied by the panel."""
    alternatives = data.get('subscription_urls')
    if not isinstance(alternatives, dict):
        alternatives = {}
    primary = absolute_link(server, data.get('subscription_url')) or absolute_link(server, alternatives.get('primary'))
    rows = [{'format': 'primary', 'label': 'Rebecca', 'url': primary}] if primary else []
    seen = {primary}
    labels = {'key': 'Key', 'username-key': 'Username + Key', 'key-username': 'Key + Username',
              'subadress': 'Subscription alias', 'token': 'Token'}
    for key, raw in alternatives.items():
        if key == 'primary':
            continue
        try:
            url = absolute_link(server, raw)
        except ValueError:
            continue
        if not url or url in seen:
            continue
        seen.add(url)
        kind, separator, port = key.partition('@')
        label = labels.get(kind, kind) + (f' ({port})' if separator else '')
        rows.append({'format': key, 'label': label, 'url': url})
    return primary, rows


def profile_links(data):
    """Keep Rebecca-issued Xray share links and public file URLs verbatim."""
    supported = {'vless', 'vmess', 'ss', 'trojan', 'hysteria', 'hysteria2', 'hy2', 'tuic',
                 'socks', 'socks5', 'ssh', 'masque', 'wireguard', 'wg', 'amneziawg', 'anytls', 'mieru'}
    links = data.get('links') or []
    if not isinstance(links, list):
        return []
    result = []
    for link in dict.fromkeys(value for value in links if isinstance(value, str)):
        if not link or len(link) > 8192:
            continue
        try:
            parts = urlsplit(link)
        except ValueError:
            continue
        if parts.scheme in supported:
            result.append({'format': parts.scheme, 'label': parts.scheme.upper(), 'url': link})
        elif (parts.scheme in {'http', 'https'} and parts.hostname and not parts.username and not parts.password
              and parts.path.endswith(('.ovpn', '.conf'))):
            label = 'OpenVPN' if parts.path.endswith('.ovpn') else 'WireGuard / AmneziaWG'
            result.append({'format': 'file', 'label': label, 'url': link})
    return result
