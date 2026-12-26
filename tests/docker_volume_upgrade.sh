#!/usr/bin/env bash
# CI-only disposable Compose project. Never run the application or contact Telegram.
set -euo pipefail
[[ "${GITHUB_ACTIONS:-}" == true && "${RUNNER_ENVIRONMENT:-}" == github-hosted ]] || {
  echo "This smoke test requires an isolated GitHub-hosted runner." >&2; exit 1;
}
work=$(mktemp -d)
export COMPOSE_PROJECT_NAME="dbotvol$(openssl rand -hex 12)"
unset COMPOSE_FILE COMPOSE_PROFILES
export DBOT_IMAGE=dbot-release-check
mkdir "$work/scripts"
cp scripts/verify-volumes.sh "$work/scripts/"
python - "$work" <<'PY'
import sys
from pathlib import Path
import yaml
out=Path(sys.argv[1])
config=yaml.safe_load(Path('docker-compose.yml').read_text())
services=config['services']
for name in ['db', 'redis']:
    services.pop(name)
for name in ['postgres_data', 'redis_data']:
    config['volumes'].pop(name)
for name in ['api', 'bot']:
    service=services[name]
    for key in ['build','environment','env_file','ports','healthcheck']:
        service.pop(key,None)
    service['volumes']=[v for v in service['volumes'] if v.split(':')[0] in config['volumes']]
    service['depends_on']={'volume-init':service['depends_on']['volume-init']}
    service['network_mode']='none'
    service['restart']='no'
    service['command']=['python','-c','import time; time.sleep(360)']
    service['environment']={'BOT_TOKEN':'dummy','DATABASE_URL':'sqlite+aiosqlite:///:memory:'}
(out/'compose.yaml').write_text(yaml.safe_dump(config))
PY
cd "$work"
cleanup(){
  # Only the random isolated test project has ever used these synthetic volumes.
  docker compose down --timeout 1 >/dev/null
}
trap cleanup EXIT
start_check(){
  docker compose up -d --no-build --pull never --force-recreate
  bash scripts/verify-volumes.sh
}
start_check
docker compose exec -T bot python - <<'PY'
import os
assert os.geteuid()==os.getegid()==10001
assert os.statvfs('/var/lib/dbot/receipt-license').f_flag & os.ST_RDONLY
assert not os.path.exists('/var/lib/dbot/backup/backup.key')
PY
docker compose stop --timeout 1 api bot
# Seed a legacy root-owned lock, key, bundle, binding, identity and unrelated file.
docker compose run -T --rm --no-deps --entrypoint python volume-init - <<'PY'
from pathlib import Path
import os
os.environ.update(BOT_TOKEN='dummy',DATABASE_URL='sqlite+aiosqlite:///:memory:')
from app.services import encrypted_backup as crypto
root=Path('/var/lib/dbot/backup')
assert os.geteuid()==0
(root/'before.dbot').write_bytes(crypto.encode_backup({'example':'previous'}))
(root/'before.dbot').chmod(0o644)
crypto.recovery_keys()
(root/'unmanaged.txt').write_text('kept')
Path('/var/lib/dbot/receipt-license/binding.json').write_text('{}')
Path('/var/lib/dbot/installation/token').write_text('1'*64)
for directory in (root,Path('/var/lib/dbot/receipt-license'),Path('/var/lib/dbot/installation'),Path('/tmp/dbot-artifacts')):
    os.chown(directory,0,0)
    directory.chmod(0o755)
for path in root.glob('*.lock'):
    path.chmod(0o600)
PY
# Compare the key and recovery bundle byte for byte without printing their contents.
fingerprints(){
  docker compose run -T --rm --no-deps --entrypoint python volume-init -c 'from pathlib import Path; import hashlib; print([hashlib.sha256((Path("/var/lib/dbot/backup")/n).read_bytes()).hexdigest() for n in ("backup.key","recovery-keys.json")])'
}
prior=$(fingerprints)
start_check
[[ "$prior" == "$(fingerprints)" ]]
start_check
[[ "$prior" == "$(fingerprints)" ]]
for service in api bot; do
  docker compose exec -T "$service" python - <<'PY'
import os,stat
from pathlib import Path
from app.services import encrypted_backup as crypto
root=Path('/var/lib/dbot/backup')
for name in ('backup.key','backup.key.lock','recovery-keys.json','recovery-keys.json.lock'):
    info=(root/name).stat()
    assert info.st_uid==info.st_gid==10001 and stat.S_IMODE(info.st_mode)==0o600
assert (root/'unmanaged.txt').stat().st_uid==0
assert crypto.decode_backup((root/'before.dbot').read_bytes())=={'example':'previous'}
assert crypto.decode_backup(crypto.encode_backup({'example':'after'}))=={'example':'after'}
assert Path('/var/lib/dbot/receipt-license/binding.json').read_text()=='{}'
PY
done
# A symlink in a managed slot must stop the init job. No application services running.
docker compose stop --timeout 1 api bot
docker compose run -T --rm --no-deps --entrypoint python volume-init -c 'import os;os.symlink("binding.json","/var/lib/dbot/receipt-license/key.json")'
if docker compose run -T --rm --no-deps volume-init >"$work/refusal.log" 2>&1; then
  echo 'Unsafe license link was accepted' >&2
  exit 1
fi
grep -Fq 'unsafe file, link or nested mount' "$work/refusal.log"
[[ "$prior" == "$(fingerprints)" ]]
echo "PASS fresh install, root-owned upgrade, repeat, key continuity, old backup, read-only binding and unsafe link"
