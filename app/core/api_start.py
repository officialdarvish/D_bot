"""Start the managed API behind host Nginx without trusting arbitrary headers."""
import os
from ipaddress import IPv4Address, IPv4Network
from pathlib import Path

PRIVATE = tuple(IPv4Network(block) for block in ('10.0.0.0/8','172.16.0.0/12','192.168.0.0/16'))


def bridge_peer(routes: str) -> str | None:
    """Linux /proc/net/route encodes IPv4 words in native byte order."""
    import sys
    peers = []
    try:
        for line in routes.splitlines()[1:]:
            fields = line.split()
            if len(fields) < 8 or fields[1] != '00000000' or fields[7] != '00000000':
                continue
            if int(fields[3], 16) & 3 != 3:  # route is up and has a gateway
                continue
            address = IPv4Address(int.from_bytes(bytes.fromhex(fields[2]), sys.byteorder))
            if not any(address in block for block in PRIVATE):
                return None
            peers.append(str(address))
    except ValueError:
        return None
    return peers[0] if len(peers) == 1 else None


def proxy_peers(env, route_file=Path('/proc/net/route')):
    # Standalone/custom deployments keep their own proxy configuration.
    explicit = env.get('FORWARDED_ALLOW_IPS','').strip()
    if explicit:
        return explicit
    if (env.get('DBOT_API_BIND_PREFIX') == '127.0.0.1:' and env.get('DOMAIN_NAME')
            and env.get('ENABLE_HTTPS','true').lower() in ('true','yes','on','1')):
        try:
            peer = bridge_peer(route_file.read_text(encoding='ascii'))
        except (OSError, UnicodeError):
            peer = None
        if peer:
            return '127.0.0.1,' + peer
    return '127.0.0.1'


def scheme_proxy(app, trusted_hosts):
    """Keep HTTPS forwarding but let admin login evaluate the actual socket peer."""
    from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware

    async def dispatch(scope, receive, send):
        if 'dbot_headers' in scope:
            scope['headers'] = scope.pop('dbot_headers')
        await app(scope, receive, send)

    proxy = ProxyHeadersMiddleware(dispatch, trusted_hosts=trusted_hosts)

    async def wrapped(scope, receive, send):
        if scope['type'] in ('http', 'websocket'):
            headers = scope['headers']
            scope = dict(scope, dbot_headers=headers,
                         headers=[h for h in headers if h[0] != b'x-forwarded-for'])
        await proxy(scope, receive, send)

    return wrapped


def create_app():
    from app.api.main import app
    return scheme_proxy(app, proxy_peers(os.environ))


if __name__ == '__main__':
    os.execvp('uvicorn', ['uvicorn','app.core.api_start:create_app','--factory',
                          '--host','0.0.0.0','--port','8000','--no-proxy-headers'])
