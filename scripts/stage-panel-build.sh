#!/usr/bin/env bash
# Stage the reviewed 1.5.1 Build 2 for confirmation in an existing Build 1 panel.
set -euo pipefail
[[ $EUID == 0 ]] || { echo 'Run as root.' >&2; exit 1; }
cd "${DBOT_APP_DIR:-/opt/d-bot}"
base=746b218886938c7613537d5a64f24807499b38cb
target=${1:?Provide the reviewed Git commit SHA}
[[ $target =~ ^[a-f0-9]{40}$ && $(git rev-parse HEAD) == "$base" ]] || {
  echo 'Requires D BOT 1.5.1 Build 1 at its original commit.' >&2; exit 1;
}
git merge-base --is-ancestor "$base" "$target"
git -c core.fileMode=false diff --quiet HEAD -- || { echo 'Tracked local edits found.' >&2; exit 1; }
systemctl is-active --quiet dbot-web-update.service
docker compose version >/dev/null
bash scripts/verify-volumes.sh
private=/var/lib/dbot-web-updater/$(printf %s "$(pwd -P)" | sha256sum | cut -c1-20)
[[ -d $private && ! -L $private && $(stat -c %u:%a "$private") == 0:700 ]] || exit 1
exec 9>>"$private/operation.lock"
flock -w 15 9 || { echo 'Another operation is running.' >&2; exit 1; }
[[ ! -e .web-update/request.json && ! -e .web-update/domain-request.json ]] || exit 1
stage=$(mktemp -d "$private/theme.XXXXXXXX")
git show "$target:app/services/web_update.py" > "$stage/web_update.py"
git show "$target:scripts/web-update-worker.py" > "$stage/worker.py"
git show "$target:update.json" > "$stage/update.json"
python3 - "$stage" "$base" "$target" <<'PY'
import sys,json,pathlib
root=pathlib.Path(sys.argv[1])
manifest=json.loads((root/'update.json').read_text())
if (manifest['version'],manifest['build'],manifest['channel'])!=('1.5.1',2,'main'):
    raise SystemExit('Unexpected build')
for f in root.glob('*.py'):
    compile(f.read_text(),str(f),'exec')
(root/'candidate.json').write_text(json.dumps(dict(base=sys.argv[2],commit=sys.argv[3],manifest=manifest)))
PY
chmod 644 "$stage/web_update.py" "$stage/candidate.json"
cat > "$stage/preview.yml" <<YAML
services:
  api:
    volumes:
      - "$stage/web_update.py:/app/app/services/web_update.py:ro"
      - "$stage/candidate.json:/run/dbot-panel-build.json:ro"
YAML
worker=/usr/local/lib/dbot-web-update-worker.py
cp -p "$worker" "$stage/previous.py"
[[ ! -e "$private/panel-build.json" ]] || { echo 'A build is already staged.' >&2; exit 1; }
rollback(){
  trap - ERR
  rm -f "$private/panel-build.json"
  install -m 700 "$stage/previous.py" "$worker"
  systemctl restart dbot-web-update.service
  docker compose up -d --no-build --no-deps --pull never --force-recreate api
}
trap rollback ERR
install -m 600 "$stage/candidate.json" "$private/panel-build.json"
install -m 700 "$stage/worker.py" "$worker"
systemctl restart dbot-web-update.service
docker compose -f docker-compose.yml -f "$stage/preview.yml" up -d --no-build --no-deps --pull never --force-recreate api
ready=0
for attempt in {1..60}; do
  if docker compose exec -T api python -c 'from app.services.web_update import panel_candidate,local_manifest; import sys; assert panel_candidate(local_manifest())["commit"]==sys.argv[1]' "$target" &&
     docker compose exec -T api curl -fsS --max-time 5 http://localhost:8000/ready >/dev/null; then ready=1; break; fi
  sleep 2
done
test "$ready" = 1
systemctl is-active --quiet dbot-web-update.service
trap - ERR
echo 'Build 2 is staged. Sign in and confirm under Dashboard > Version > Details and update.'
