"""Simulate the host checks without a Docker daemon, VPS or external network."""
import importlib.util
import io
import json
from pathlib import Path
import subprocess
from unittest.mock import Mock

import pytest

ROOT = Path(__file__).resolve().parents[1]


def test_both_endpoints_must_serve_the_target_build(monkeypatch):
    spec = importlib.util.spec_from_file_location('ready_check', ROOT / 'scripts/check-ready.py')
    ready = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(ready)
    expected = {'version': '1.5.0', 'build': 40}
    http = Mock()
    monkeypatch.setattr(ready, 'build_opener', lambda *_: http)
    monkeypatch.setattr(ready.time, 'sleep', lambda *_: None)

    def serve(url, **kwargs):
        build = 39 if url.endswith('/ready') else 40
        return io.BytesIO(json.dumps(dict(expected, status='ok', build=build)).encode())

    http.open.side_effect = serve
    assert ready.check(8000, expected) == 1
    http.open.side_effect = lambda *a, **k: io.BytesIO(json.dumps(dict(expected, status='ok')).encode())
    assert ready.check(8000, expected) == 0


@pytest.mark.parametrize('state', ['dirty', 'fetch', 'diverged', 'ok'])
def test_cli_update_stops_before_checkout(tmp_path, state):
    source = (ROOT / 'scripts/dbot-control.sh').read_text()
    function = source[source.index('prepare_update(){'):source.index('update_app(){', source.index('prepare_update(){'))]
    # Replace the root-owned lock directory bootstrap only, keeping real flock.
    lock = function.index('  private=')
    function = function[:lock] + '  private=$PWD\n' + function[function.index('  command -v flock', lock):]
    (tmp_path / '.git').mkdir()
    result = subprocess.run(['bash','-c',function + """
git(){
  case "$*" in
    *diff*) [ "$test_state" != dirty ] ;;
    fetch*) [ "$test_state" != fetch ] ;;
    rev-parse*) echo fixture ;;
    merge-base*) [ "$test_state" != diverged ] ;;
    *checkout*) touch checked ;;
    *) return 1 ;;
  esac
}
test_state="$1"
prepare_update
""", "test", state], cwd=tmp_path, capture_output=True)
    assert (result.returncode == 0) == (state == 'ok')
    assert (tmp_path / 'checked').exists() == (state == 'ok')
