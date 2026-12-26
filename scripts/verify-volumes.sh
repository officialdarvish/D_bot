#!/usr/bin/env bash
# Run from the Compose project, using the configured service users, never root.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."
if docker compose version >/dev/null 2>&1; then compose=(docker compose); else compose=(docker-compose); fi

explain(){
  # Do not dump application logs, environment variables or any secret file.
  "${compose[@]}" logs --no-color --tail=80 volume-init api bot 2>/dev/null |
    grep -F 'DBOT_VOLUME_ERROR ' | tail -6 >&2 || true
}

if [[ ${1:-} == --explain ]]; then explain; exit 0; fi
for role in api bot; do
  if ! "${compose[@]}" exec -T "$role" python -I -S -B /app/scripts/volume_access.py check "$role"; then
    echo "DBOT_VOLUME_ERROR $role: cannot verify access as 10001:10001. Check the service and its named volumes." >&2
    explain
    exit 73
  fi
done
