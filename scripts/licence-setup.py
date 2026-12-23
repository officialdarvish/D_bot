#!/usr/bin/env python3
"""One-time provisioning for D BOT's host Nginx + Compose installation."""
import fcntl
import getpass
import ipaddress
import json
import os
from pathlib import Path
import runpy
import shlex
import subprocess
import sys
import warnings
from urllib.parse import urlsplit

APP = Path(__file__).resolve().parents[1]
domain_tool = runpy.run_path(str(APP / 'scripts/apply-web-domain.py'))
normalize_domain = domain_tool['normalize_domain']

# Use the running application's public pin. Pass the private origin only over
# stdin, never through argv, browser, logs or a remote discovery endpoint.
CHECK_ISSUER = """
import sys
from app.core.config import is_legacy_receipts_issuer, settings, OFFICIAL_RECEIPTS_PUBLIC_KEY
from app.receipts.license_client import activation_configured
candidate = sys.stdin.read()
if not settings.RECEIPTS_ENABLED or settings.RECEIPTS_TEST_ENABLED:
    sys.exit(1)
if candidate:
    if not is_legacy_receipts_issuer(candidate) or settings.RECEIPTS_LICENSE_PUBLIC_KEY.strip() != OFFICIAL_RECEIPTS_PUBLIC_KEY:
        sys.exit(1)
    settings.RECEIPTS_LICENSE_URL = candidate
sys.exit(0 if activation_configured() else 1)
"""


def run(args, data='', timeout=30):
    return subprocess.run(args, cwd=APP, input=data, capture_output=True, text=True,
                          timeout=timeout, check=True).stdout.strip()


def options(source):
    wanted = {'DOMAIN_NAME', 'ENABLE_HTTPS', 'NGINX_HTTPS_PORT', 'PUBLIC_BASE_URL',
              'RECEIPTS_LICENSE_URL', 'FORWARDED_ALLOW_IPS', 'DBOT_API_BIND_PREFIX'}
    result = {}
    for line in source.splitlines():
        key, sep, raw = line.strip().removeprefix('export ').partition('=')
        key = key.strip()
        if not sep or key not in wanted:
            continue
        words = shlex.split(raw, comments=True)
        if key in result or len(words) > 1 or '$' in raw:
            raise ValueError
        result[key] = words[0] if words else ''
    return result


def gateway(compose):
    container = run(compose + ['ps', '-q', 'api'])
    if not container or len(container.splitlines()) != 1:
        raise ValueError
    networks = json.loads(run(['docker', 'inspect', '--format', '{{json .NetworkSettings.Networks}}', container]))
    if not isinstance(networks, dict) or len(networks) != 1:
        raise ValueError
    peer = ipaddress.IPv4Address(next(iter(networks.values()))['Gateway'])
    if not any(peer in ipaddress.ip_network(cidr) for cidr in ('10.0.0.0/8','172.16.0.0/12','192.168.0.0/16')):
        raise ValueError
    return str(peer)


def changes(config, peer, candidate):
    if config.get('ENABLE_HTTPS', 'true').lower() not in ('1','true','yes','on') or (config.get('NGINX_HTTPS_PORT') or '443') != '443':
        raise ValueError
    domain = normalize_domain(config['DOMAIN_NAME'])
    panel = config.get('PUBLIC_BASE_URL')
    if panel:
        parts = urlsplit(panel)
        if (parts.scheme != 'https' or parts.hostname != domain or parts.port not in (443,None)
                or parts.username is not None or parts.query or parts.fragment):
            raise ValueError
    if config.get('DBOT_API_BIND_PREFIX') not in (None, '', '127.0.0.1:'):
        raise ValueError
    if config.get('FORWARDED_ALLOW_IPS') not in (None, '', '127.0.0.1', peer, '127.0.0.1,' + peer):
        raise ValueError
    values = {'DBOT_API_BIND_PREFIX':'127.0.0.1:', 'FORWARDED_ALLOW_IPS':'127.0.0.1,' + peer}
    if not panel:
        values['PUBLIC_BASE_URL'] = 'https://' + domain
    if not config.get('RECEIPTS_LICENSE_URL'):
        parts = urlsplit(candidate)
        if parts.scheme != 'https' or not parts.hostname or parts.path not in ('','/') or parts.query or parts.fragment:
            raise ValueError
        origin = 'https://' + normalize_domain(parts.hostname)
        if candidate.lower().removesuffix('/') != origin:
            raise ValueError
        values['RECEIPTS_LICENSE_URL'] = origin
    return values


def apply(env, original, values, compose):
    new = domain_tool['updated_env'](original, values)
    restart = compose + ['up','-d','--no-deps','--no-build','--force-recreate','api','bot']
    if env.read_text() != original:
        raise ValueError
    domain_tool['atomic_env'](env, new)
    try:
        run(restart, timeout=180)
        if '127.0.0.1,' + gateway(compose) != values['FORWARDED_ALLOW_IPS']:
            raise ValueError
        published = run(compose + ['port','api','8000'])
        if not published.startswith('127.0.0.1:') or not published.split(':',1)[1].isdigit():
            raise ValueError
        run(compose + ['exec','-T','api','python','-c',CHECK_ISSUER])
        run(compose + ['exec','-T','api','curl','-fsS','--retry','12','--retry-connrefused',
                       '--retry-delay','2','--max-time','5','http://localhost:8000/health'], timeout=100)
    except (Exception, KeyboardInterrupt):
        if env.read_text() == new:
            domain_tool['atomic_env'](env, original)
            run(restart, timeout=180)
        raise


def setup():
    env = APP / '.env'
    if env.is_symlink() or not sys.stdin.isatty():
        raise ValueError
    compose = domain_tool['compose']()
    source = env.read_text()
    config = options(source)
    peer = gateway(compose)
    candidate = ''
    if not config.get('RECEIPTS_LICENSE_URL'):
        with warnings.catch_warnings():
            warnings.simplefilter('error', getpass.GetPassWarning)
            candidate = getpass.getpass('Official D Licence HTTPS origin (hidden, NOT the purchase key): ').strip()
    values = changes(config, peer, candidate)
    try:
        run(compose + ['exec','-T','api','python','-c',CHECK_ISSUER], values.get('RECEIPTS_LICENSE_URL',''))
    except subprocess.CalledProcessError:
        print('Issuer check failed. Verify the official address, public key and live receipts mode.', file=sys.stderr)
        return 1
    print('For host Nginx only. This restricts the API port to localhost, trusts the local Docker gateway,')
    print('and recreates the API and bot. External direct API clients will lose access.')
    if input('Confirm the standard host Nginx installation and apply [y/N]: ').lower() not in ('y','yes'):
        print('No changes made.')
        return 0
    apply(env, source, values, compose)
    print('Configuration applied. Open Licence over HTTPS and check status before entering the purchase key.')
    return 0


if __name__ == '__main__':
    try:
        fd = os.open('/run/lock/d-bot-domain.lock', os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, 'w') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            sys.exit(setup())
    except (OSError, ValueError, KeyError, TypeError, EOFError, KeyboardInterrupt, getpass.GetPassWarning, subprocess.SubprocessError):
        sys.exit('Setup failed. Check the managed HTTPS domain, Compose network, .env and service health. See docs/LICENCE-FA.md.')
