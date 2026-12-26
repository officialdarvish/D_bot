"""Small filesystem fixtures. Docker/UID integration is in docker_volume_upgrade.sh."""
from io import BytesIO
import os
from pathlib import Path
import stat
import subprocess
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
import yaml

from app.services import encrypted_backup as crypto
from scripts import volume_access as access


@pytest.fixture
def volumes(tmp_path, monkeypatch):
    roots = {}
    paths = {}
    for volume, (path, _) in access.VOLUMES.items():
        d = tmp_path / volume
        d.mkdir(mode=0o700)
        roots[volume] = d
        paths[path] = str(d)
    original = access.open_directory
    monkeypatch.setattr(access, 'open_directory', lambda stack, path: original(stack, paths[path]))
    monkeypatch.setattr(access, 'check_mount', lambda fd, *_: (access.mount_id(fd), 'testproject'))
    # Only the UID mapping and mount topology are simulated here.
    monkeypatch.setattr(access, 'UID', os.geteuid())
    monkeypatch.setattr(access, 'GID', os.getegid())
    monkeypatch.delenv('BACKUP_ENCRYPTION_KEY_FILE', raising=False)
    monkeypatch.delenv('DBOT_INSTALLATION_DIR', raising=False)
    return roots


def repair(monkeypatch):
    with monkeypatch.context() as m:
        m.setattr(os, 'geteuid', lambda: 0)
        access.check('repair')


def test_empty_volumes_are_checked_without_generating_keys(volumes, monkeypatch):
    repair(monkeypatch)
    writes = []
    real = access.write_probe
    def track(fd):
        writes.append(Path(os.readlink(f'/proc/self/fd/{fd}')).name)
        real(fd)
    monkeypatch.setattr(access, 'write_probe', track)
    access.check('api')
    assert set(writes) == {'receipt_license', 'backup_keys', 'disposable_artifacts'}
    writes.clear()
    access.check('bot')
    assert set(writes) == {'installation_identity', 'backup_keys', 'disposable_artifacts'}
    assert not any(list(d.iterdir()) for d in volumes.values())


def test_legacy_recovery_and_second_repair_without_changes(volumes, monkeypatch):
    root = volumes['backup_keys']
    monkeypatch.setattr(crypto.settings, 'BACKUP_ENCRYPTION_KEY', '')
    monkeypatch.setattr(crypto.settings, 'BACKUP_ENCRYPTION_KEY_FILE', str(root / 'backup.key'))
    data = {'meta': {'app': 'D BOT'}, 'synthetic': True}
    old = crypto.encode_backup(data)
    crypto.recovery_keys()
    for volume, d in volumes.items():
        for name in access.VOLUMES[volume][1]:
            if not (d / name).exists():
                (d / name).write_bytes(b'test')
            (d / name).chmod(0o644)
        d.chmod(0o755)
    unrelated = root / 'not-managed.txt'
    unrelated.write_bytes(b'keep')
    unrelated.chmod(0o640)
    original = {p: p.read_bytes() for d in volumes.values() for p in d.iterdir()}
    repair(monkeypatch)
    for d in volumes.values():
        assert stat.S_IMODE(d.stat().st_mode) == 0o700
    for p, contents in original.items():
        assert p.read_bytes() == contents
        assert stat.S_IMODE(p.stat().st_mode) == (0o640 if p == unrelated else 0o600)
    monkeypatch.setattr(os, 'fchown', Mock(side_effect=AssertionError('unexpected chown')))
    monkeypatch.setattr(os, 'fchmod', Mock(side_effect=AssertionError('unexpected chmod')))
    repair(monkeypatch)
    access.check('api')
    access.check('bot')
    assert crypto.decode_backup(old) == data
    assert crypto.decode_backup(crypto.encode_backup(data)) == data


@pytest.mark.parametrize('bad', ['symlink', 'broken', 'directory', 'fifo', 'hardlink', 'parent'])
def test_unsafe_objects_stop_before_mutation(volumes, tmp_path, monkeypatch, bad):
    first = volumes['backup_keys']
    first.chmod(0o755)
    target = tmp_path/'foreign'
    target.write_bytes(b'unchanged')
    target.chmod(0o640)
    last = volumes['installation_identity']
    path = last/'token'
    if bad == 'symlink':
        path.symlink_to(target)
    elif bad == 'broken':
        path.symlink_to(tmp_path/'missing')
    elif bad == 'directory':
        path.mkdir()
    elif bad == 'fifo':
        os.mkfifo(path)
    elif bad == 'hardlink':
        os.link(target, path)
    else:
        last.rmdir()
        last.symlink_to(first, target_is_directory=True)
    with pytest.raises(access.VolumeError, match='installation_identity'):
        repair(monkeypatch)
    assert stat.S_IMODE(first.stat().st_mode) == 0o755
    assert target.read_bytes() == b'unchanged' and stat.S_IMODE(target.stat().st_mode) == 0o640


def test_reject_foreign_owner_and_bad_key_override(volumes, monkeypatch):
    with pytest.raises(access.VolumeError, match='unexpected owner'):
        access.check_owner(SimpleNamespace(st_uid=81111, st_gid=0))
    monkeypatch.setenv('BACKUP_ENCRYPTION_KEY_FILE', '/var/lib/dbot/backup/../private.key')
    with pytest.raises(access.VolumeError, match='unsupported BACKUP'):
        access.check('api')


def test_check_fails_if_lock_is_unsafe_without_logging_contents(volumes, capsys):
    lock = volumes['backup_keys'] / 'backup.key.lock'
    lock.write_text('fixture-do-not-log')
    lock.chmod(0o644)
    assert access.main(['check', 'bot']) == 73
    error = capsys.readouterr().err
    assert 'backup.key.lock' in error and 'DBOT_VOLUME_ERROR bot' in error
    assert 'fixture-do-not-log' not in error


@pytest.mark.parametrize('source,readonly,success', [
    ('/var/lib/docker/volumes/d-bot_receipt_license/_data', True, True),
    ('/var/lib/docker/volumes/d-bot_receipt_license/_data', False, False),
    ('/var/lib/docker/volumes/d-bot_postgres_data/_data', True, False),
    ('/var/lib/docker/volumes/d-bot_redis_data/_data', True, False),
    ('/unmanaged', True, False),
])
def test_bot_requires_the_named_read_only_mount(monkeypatch, source, readonly, success):
    path = '/var/lib/dbot/receipt-license'
    line = f'42 1 1:2 {source} {path} ro - ext4 /dev/example rw\n'
    monkeypatch.setattr(access, 'mount_id', lambda fd: '42')
    monkeypatch.setattr(access, 'open', lambda *a: BytesIO(line.encode()), raising=False)
    monkeypatch.setattr(os, 'fstatvfs', lambda fd: SimpleNamespace(f_flag=os.ST_RDONLY if readonly else 0))
    if success:
        assert access.check_mount(5, path, 'receipt_license', True) == ('42','d-bot')
    else:
        with pytest.raises(access.VolumeError):
            access.check_mount(5, path, 'receipt_license', True)


def test_compose_isolates_init_and_keeps_real_runtime_users():
    services = yaml.safe_load(Path('docker-compose.yml').read_text())['services']
    init = services['volume-init']
    assert init['network_mode'] == 'none' and init['read_only'] and 'env_file' not in init
    assert init['cap_drop'] == ['ALL'] and 'SYS_ADMIN' not in init['cap_add']
    assert set(init['volumes']) == {f'{name}:{spec[0]}' for name,spec in access.VOLUMES.items()}
    for role in ('api','bot'):
        assert services[role]['depends_on']['volume-init']['condition'] == 'service_completed_successfully'
        assert services[role]['entrypoint'][-2:] == ['start',role]
        assert services[role]['image'] == init['image']
        assert 'user' not in services[role]
    assert 'receipt_license:/var/lib/dbot/receipt-license:ro' in services['bot']['volumes']


@pytest.mark.parametrize('failure', ['api', 'bot', 'none'])
def test_host_verifier_checks_running_services_and_fails_closed(tmp_path, failure):
    tool = tmp_path/'docker'
    tool.write_text("""#!/bin/bash
echo "$*" >>"$CALLS"
if [[ $2 == exec && $4 == "$FAIL" ]]; then exit 1; fi
""")
    tool.chmod(0o700)
    calls = tmp_path/'calls'
    result = subprocess.run(['bash','scripts/verify-volumes.sh'], capture_output=True, text=True,
        env={**os.environ,'PATH':str(tmp_path)+':'+os.environ['PATH'],'CALLS':str(calls),'FAIL':failure})
    checked = [x for x in calls.read_text().splitlines() if 'exec -T' in x]
    assert len(checked) == (1 if failure == 'api' else 2)
    assert all('--user' not in x for x in checked)
    assert result.returncode == (0 if failure == 'none' else 73)
    if failure != 'none':
        assert f'DBOT_VOLUME_ERROR {failure}' in result.stderr


@pytest.mark.parametrize('script,entry,success', [
    ('install.sh', 'start_app', 'were built and started'),
    ('scripts/dbot-control.sh', 'update_app', 'Service Types API verification passed'),
])
def test_host_stops_before_success_on_volume_failure(tmp_path, script, entry, success):
    source = Path(script).read_text()
    start = source.index('\n' + entry + '(){')
    function = source[start:source.index('\n}', start) + 2]
    scripts = tmp_path/'scripts'
    scripts.mkdir()
    (scripts/'verify-volumes.sh').write_text('echo checked > checked; exit 73\n')
    (scripts/'install-web-updater.sh').write_text('echo premature > installed\n')
    harness = """
set -e
APP_DIR=$PWD
COMPOSE=true
info(){ :; }
ok(){ echo "$*"; }
fail(){ exit 1; }
cd_app(){ :; }
prepare_update(){ :; }  # isolate the build and volume gate
install_manager_self(){ :; }
wait_for_api_health(){ :; }
verify_service_types_api(){ :; }
"""
    result = subprocess.run(['bash','-c',harness + function + '\n' + entry],
        cwd=tmp_path, capture_output=True, text=True)
    assert (tmp_path/'checked').exists(), result.stderr
    assert result.returncode != 0 and success not in result.stdout
    assert not (tmp_path/'installed').exists()


def test_full_disk_stops_and_cleans_only_own_probe(volumes, monkeypatch, capsys):
    import errno
    preserved = volumes['backup_keys']/'.dbot-access-existing'
    preserved.write_bytes(b'untouched')
    monkeypatch.setattr(os, 'fsync', Mock(side_effect=OSError(errno.ENOSPC, 'full')))
    assert access.main(['check','api']) == 73
    error = capsys.readouterr().err
    assert 'backup_keys' in error and 'ENOSPC' in error
    assert list(volumes['backup_keys'].iterdir()) == [preserved]
    assert preserved.read_bytes() == b'untouched'


@pytest.mark.parametrize('bad', ['mixed projects','nested mount'])
def test_all_mounts_must_be_valid_before_repair(volumes, monkeypatch, bad):
    first = volumes['backup_keys']
    first.chmod(0o755)
    (volumes['installation_identity']/'token').write_bytes(b'test')
    def mount(fd, path, volume, readonly):
        if volume == 'installation_identity':
            return ('unexpected','testproject') if bad == 'nested mount' else (access.mount_id(fd),'another')
        return access.mount_id(fd), 'testproject'
    monkeypatch.setattr(access,'check_mount',mount)
    with pytest.raises(access.VolumeError, match='installation_identity'):
        repair(monkeypatch)
    assert stat.S_IMODE(first.stat().st_mode) == 0o755
