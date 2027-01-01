#!/usr/bin/env bash
# Migrate an installed Git-based D BOT to the validated build updater.
set -euo pipefail
[[ $EUID == 0 ]] || { echo 'Run as root.' >&2; exit 1; }
cd "${DBOT_APP_DIR:-/opt/d-bot}"
target=${1:?Expected the reviewed build SHA}
[[ $target =~ ^[0-9a-f]{40}$ ]] || exit 1
git -c core.fileMode=false diff --quiet HEAD -- || { echo 'Tracked edits found. Existing files retained.' >&2; exit 1; }
command -v systemctl >/dev/null
docker compose version >/dev/null
git fetch --no-tags https://github.com/officialdarvish/D_bot.git "$target"
[[ $(git rev-parse 'FETCH_HEAD^{commit}') == "$target" ]] || exit 1
git merge-base --is-ancestor HEAD "$target" || { echo 'Divergent source. No changes made.' >&2; exit 1; }
if [[ $(git rev-parse HEAD) == "$target" ]]; then
  echo 'This build is already checked out. Checking service readiness.'
  docker compose exec -T api curl -fsS --max-time 10 http://localhost:8000/ready
  exit 0
fi
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
for file in dbot_release_gate.py web-update-worker.py; do
  git show "$target:scripts/$file" > "$work/$file"
done
python3 -E -s "$work/web-update-worker.py" --install-build "$(pwd -P)" "$target"
