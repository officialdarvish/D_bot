"""Rebecca serves explicit client formats as suffixes on its subscription URL."""
from urllib.parse import urljoin, urlsplit, urlunsplit

FORMATS = {
    'v2ray': 'V2Ray / Base64',
    'clash-meta': 'Mihomo / Clash Meta',
    'clash': 'Clash YAML',
    'sing-box': 'sing-box JSON',
    'xray-json': 'Xray JSON',
    'v2ray-json': 'V2Ray JSON',
    'happ': 'Happ',
    'outline': 'Outline',
    'shadowrocket': 'Shadowrocket',
    'v2raytun': 'v2rayTun',
    'throne': 'Throne',
    'karing': 'Karing',
    'hiddify': 'Hiddify',
    'clash-mi': 'Clash Mi',
    'incy': 'Incy',
    'passwall': 'PassWall',
    'nekobox': 'NekoBox',
}
DEFAULT_FORMATS = ['v2ray', 'clash-meta', 'sing-box', 'xray-json']


def parse_formats(value=None):
    if value is None:
        return DEFAULT_FORMATS.copy()
    rows = value.split(',') if isinstance(value, str) else value
    if not isinstance(rows, (tuple, list)):
        raise ValueError('Invalid Rebecca subscription formats.')
    selected = list(dict.fromkeys(str(row).strip() for row in rows if str(row).strip()))
    if not selected or any(row not in FORMATS for row in selected):
        raise ValueError('Choose at least one supported Rebecca subscription format.')
    return selected


def absolute_link(server, value):
    value = str(value or '').strip()
    if not value:
        return ''
    if any(c.isspace() for c in value) or '\\' in value or value.startswith('//'):
        raise ValueError('Rebecca returned an invalid subscription URL.')
    base = getattr(server, 'subscription_url', None) or server.panel_url
    base_parts = urlsplit(base)
    origin = urlunsplit((base_parts.scheme, base_parts.netloc, '', '', ''))
    link = urljoin(origin + '/', value)
    parts = urlsplit(link)
    if parts.scheme not in {'http', 'https'} or not parts.hostname or parts.username or parts.password:
        raise ValueError('Rebecca returned an invalid subscription URL.')
    return link


def subscription_links(server, link, *, canonical=False, formats=None):
    if not link:
        return []
    parts = urlsplit(absolute_link(server, link))
    path = parts.path.rstrip('/')
    if not canonical and path.rsplit('/', 1)[-1] in FORMATS:
        path = path.rsplit('/', 1)[0]
    formats = (server.meta or {}).get('rebecca_subscription_formats') if formats is None else formats
    return [
        {'format': fmt, 'label': FORMATS[fmt],
         'url': urlunsplit((parts.scheme, parts.netloc, f'{path}/{fmt}', parts.query, parts.fragment))}
        for fmt in parse_formats(formats)
    ]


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
