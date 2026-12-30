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
python3(){ printf 'v1.5.0-build.50 aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa\n'; }
git(){
  case "$*" in
    *diff*) [ "$test_state" != dirty ] ;;
    fetch*) [ "$test_state" != fetch ] ;;
    rev-parse*) echo aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa ;;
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


def test_interrupted_installer_does_not_fetch_main_and_rejects_missing_verifier():
    source=(ROOT/'install.sh').read_text()
    project=source[source.index('get_project(){'):source.index('patch_compose(){')]
    assert 'fetch origin "$BRANCH"' not in project
    assert 'scripts/dbot_release_gate.py' in project
    assert 'refs/tags/$release_tag' in project
    assert "FETCH_HEAD^{commit}" in project
    assert 'refusing branch asset fallback' in project
    # Fresh installation retains its original documented clone route.
    assert 'git clone --depth 1 --branch "$BRANCH"' in project


@pytest.mark.parametrize('state',['missing_helper','verify_fail','tag_changed','ok'])
def test_interrupted_installer_release_gate_preserves_checkout(tmp_path,state):
    source=(ROOT/'install.sh').read_text()
    function=source[source.index('get_project(){'):source.index('patch_compose(){')]
    project=tmp_path/'project';project.mkdir()
    for path in ('.git','app','scripts'):(project/path).mkdir()
    for path in ('docker-compose.yml','Dockerfile','scripts/setup_web_ssl.sh'):
        (project/path).write_text('fixture')
    if state!='missing_helper':(project/'scripts/dbot_release_gate.py').write_text('# fixture')
    script=tmp_path/'install-fixture.sh'
    script.write_text(function+"""
APP_DIR="$PWD/project"
REPO_URL=https://github.com/officialdarvish/D_bot.git
BRANCH=main
info(){ :; }
ok(){ :; }
fail(){ echo "$*" >&2; exit 1; }
ensure_runtime_scripts(){ :; }
python3(){
  [ "$test_state" != verify_fail ] || return 1
  echo 'v1.5.0-build.50 aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa'
}
git(){
  printf '%s\\n' "$*" >> "$PWD/calls"
  case "$*" in
    *diff*) return 0 ;;
    *'fetch --no-tags'*) return 0 ;;
    *rev-parse*) if [ "$test_state" = tag_changed ]; then echo bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb; else echo aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa; fi ;;
    *merge-base*) return 0 ;;
    *checkout*) touch "$PWD/checked" ;;
    *) return 1 ;;
  esac
}
test_state="$1"
get_project
""")
    result=subprocess.run(['bash',str(script),state],cwd=tmp_path,capture_output=True,text=True)
    assert (result.returncode==0)==(state=='ok'),result.stderr
    assert (tmp_path/'checked').exists()==(state=='ok')
    calls=(tmp_path/'calls').read_text()
    assert 'fetch origin main' not in calls
    assert ('refs/tags/v1.5.0-build.50' in calls)==(state in ('ok','tag_changed'))
