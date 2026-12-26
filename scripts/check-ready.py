"""Check the local running API and bot against the selected checkout."""
import json
from pathlib import Path
import sys
import time
from urllib.request import build_opener, ProxyHandler


def check(port, expected):
    http = build_opener(ProxyHandler({}))
    for _ in range(60):
        try:
            for endpoint in ('health', 'ready'):
                with http.open(f'http://127.0.0.1:{port}/{endpoint}', timeout=5) as response:
                    data = json.loads(response.read(4096))
                if any(data.get(k) != expected[k] for k in ('build','version')) or data.get('status')!='ok':
                    raise ValueError('Build mismatch')
            print("API and bot ready", expected['version'], "Build", expected['build'])
            return 0
        except (OSError,ValueError,AttributeError):
            time.sleep(2)
    print("D BOT readiness failed for build", expected['build'], file=sys.stderr)
    return 1


if __name__ == '__main__':
    expected=json.loads((Path(__file__).resolve().parents[1]/'update.json').read_text())
    sys.exit(check(int(sys.argv[1] or 8000),expected))
