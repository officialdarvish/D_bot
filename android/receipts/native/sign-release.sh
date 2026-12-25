#!/usr/bin/env bash
# Run only on a trusted signing host after the separate unsigned Gradle build.
set -euo pipefail
umask 077
root="$(cd "$(dirname "$0")" && pwd)"
tools="${ANDROID_BUILD_TOOLS:?Build tools 35 required}"
prev="${DBOT_PREVIOUS_APK:?Previous official APK required}"
out="${1:?Absolute destination APK path required}"
[[ "$out" == /*.apk && "$prev" != "$out" ]]
apk="$root/build/outputs/apk/release/DApp-release-unsigned.apk"
expected="$(tr -d '[:space:]' < "$root/signing-certificate.sha256")"
cert() { "$tools/apksigner" verify --print-certs "$1" | awk '/^Signer #[0-9]+ certificate SHA-256 digest:/ {print $NF}'; }
code() { "$tools/aapt" dump badging "$1" | sed -n "s/^package: name='ir.dbot.receipts' versionCode='\\([0-9]*\\)'.*/\\1/p"; }
[[ "$expected" =~ ^[0-9a-f]{64}$ && "$(cert "$prev")" == "$expected" ]]
old="$(code "$prev")"
next="$(code "$apk")"
[[ "$old" =~ ^[0-9]+$ && "$next" =~ ^[0-9]+$ && "$next" -gt "$old" ]]
: "${DBOT_RELEASE_KEYSTORE:?}" "${DBOT_RELEASE_ALIAS:?}" "${DBOT_RELEASE_PASS:?}"
key=()
if [[ -n "${DBOT_RELEASE_KEY_PASS:-}" ]];then key+=(--key-pass env:DBOT_RELEASE_KEY_PASS);fi
tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT
"$tools/apksigner" sign --ks "$DBOT_RELEASE_KEYSTORE" --ks-key-alias "$DBOT_RELEASE_ALIAS" \
    --ks-pass env:DBOT_RELEASE_PASS "${key[@]}" --out "$tmp/verified.apk" "$apk"
[[ "$(cert "$tmp/verified.apk")" == "$expected" && "$(code "$tmp/verified.apk")" == "$next" ]]
"$tools/zipalign" -c -P 16 4 "$tmp/verified.apk"
"$tools/apksigner" verify --verbose "$tmp/verified.apk"
python3 "$root/verify-apk.py" "$tmp/verified.apk"
mv "$tmp/verified.apk" "$out"
sha256sum "$out"
