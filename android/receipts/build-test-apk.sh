#!/usr/bin/env bash
# Compatibility entry point. Never replace the production application with a test signer.
set -euo pipefail
exec "$(dirname "$0")/build-apk.sh" preview "${1:?absolute preview APK path required}"
