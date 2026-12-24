#!/usr/bin/env bash
# Produce a separate offline preview or a certificate-checked official build.
set -euo pipefail
umask 077
src="$(cd "$(dirname "$0")" && pwd)"
: "${ANDROID_PLATFORM_JAR:?Android 35 android.jar required}"
: "${ANDROID_BUILD_TOOLS:?Build tools 35.0.0 required}"
: "${ECJ_JAR:?ECJ 3.38.0 required}"
mode="${1:?preview, unsigned or release}"
dest="${2:?absolute APK path required}"
[[ "$dest" == /*.apk ]] || exit 2
tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT
tools="$ANDROID_BUILD_TOOLS"
project="$src/src/main"
mkdir -p "$tmp/res" "$tmp/classes" "$tmp/dex" "$(dirname "$dest")"
manifest="$project/AndroidManifest.xml"
# Keep the minimum API used by D8 and the Android manifest in lockstep.
# This app deliberately uses Java/DEX and no ABI-specific libraries.
read -r min_api target_api version_code version_name < <(python3 - "$manifest" <<'PY_SDK'
import sys
import xml.etree.ElementTree as ET
manifest = ET.parse(sys.argv[1]).getroot()
sdk = manifest.find("uses-sdk")
ns = "{http://schemas.android.com/apk/res/android}"
minimum, target = int(sdk.attrib[ns+"minSdkVersion"]), int(sdk.attrib[ns+"targetSdkVersion"])
if minimum != 26 or target < minimum:
    raise SystemExit("Unexpected Android compatibility contract")
print(minimum, target, manifest.attrib[ns+"versionCode"], manifest.attrib[ns+"versionName"])
PY_SDK
)
case "$mode" in
  preview)
    # No INTERNET permission, no background services, separate application ID.
    sed -e 's/package="ir.dbot.receipts"/package="ir.dbot.receipts.preview"/' \
        -e 's/android:name=".MainActivity"/android:name="ir.dbot.receipts.MainActivity"/' \
        -e 's/android:label="DApp"/android:label="DApp (Preview)"/' \
        -e '/<uses-permission/d' -e '/<receiver /,/<\/receiver>/d' -e '/<service /,/<\/service>/d' "$manifest" >"$tmp/AndroidManifest.xml"
    manifest="$tmp/AndroidManifest.xml"
    export PREVIEW_PASS="$(openssl rand -hex 24)"
    keytool -genkeypair -keystore "$tmp/preview.p12" -storepass:env PREVIEW_PASS \
      -alias preview -keyalg RSA -keysize 3072 -validity 365 -dname "CN=D Bot Offline Preview"
    signing=(--ks "$tmp/preview.p12" --ks-key-alias preview --ks-pass env:PREVIEW_PASS)
    ;;
  release)
    : "${DBOT_RELEASE_KEYSTORE:?missing official keystore}" "${DBOT_RELEASE_ALIAS:?missing alias}"
    : "${DBOT_RELEASE_PASS:?missing keystore password}" "${DBOT_PREVIOUS_APK:?verified previous APK required}"
    cert() {
      "$tools/apksigner" verify --print-certs "$1" | awk '/^Signer #[0-9]+ certificate SHA-256 digest:/ {print $NF}'
    }
    previous="$(cert "$DBOT_PREVIOUS_APK")"
    pinned="$(tr -d '[:space:]' < "$src/signing-certificate.sha256")"
    [[ "$pinned" =~ ^[0-9a-f]{64}$ && "$previous" == "$pinned" ]] || {
      echo 'Previous APK does not have the canonical 0.3.2+ signing certificate.' >&2; exit 3;
    }
    previous_info="$("$tools/aapt" dump badging "$DBOT_PREVIOUS_APK")"
    previous_code="$(sed -n "s/^package: name='ir.dbot.receipts' versionCode='\([0-9][0-9]*\)'.*/\1/p" <<< "$previous_info")"
    [[ "$previous_code" =~ ^[0-9]+$ && "$previous_code" -ge 5 && "$previous_code" -le "$version_code" ]] || exit 3
    signing=(--ks "$DBOT_RELEASE_KEYSTORE" --ks-key-alias "$DBOT_RELEASE_ALIAS" --ks-pass env:DBOT_RELEASE_PASS)
    if [[ -n "${DBOT_RELEASE_KEY_PASS:-}" ]]; then signing+=(--key-pass env:DBOT_RELEASE_KEY_PASS); fi
    ;;
  unsigned) ;;
  *) exit 2 ;;
esac
"$tools/aapt2" compile --dir "$project/res" -o "$tmp/res/source.zip"
"$tools/aapt2" link -I "$ANDROID_PLATFORM_JAR" --manifest "$manifest" -A "$project/assets" \
    -o "$tmp/raw.apk" "$tmp/res/source.zip"
mapfile -t sources < <(find "$project/java" -name '*.java' -print | sort)
java -jar "$ECJ_JAR" -1.8 -proc:none -bootclasspath "$ANDROID_PLATFORM_JAR" -d "$tmp/classes" "${sources[@]}"
(cd "$tmp/classes" && zip -rq "$tmp/classes.jar" .)
"$tools/d8" --min-api "$min_api" --lib "$ANDROID_PLATFORM_JAR" --output "$tmp/dex" "$tmp/classes.jar"
(cd "$tmp/dex" && zip -q "$tmp/raw.apk" classes*.dex)
"$tools/zipalign" -f -p 4 "$tmp/raw.apk" "$tmp/aligned.apk"
if [[ "$mode" == unsigned ]]; then
  mv "$tmp/aligned.apk" "$tmp/result.apk"
else
  "$tools/apksigner" sign "${signing[@]}" --out "$tmp/result.apk" "$tmp/aligned.apk"
  "$tools/apksigner" verify --verbose --print-certs "$tmp/result.apk"
  if [[ "$mode" == release && "$(cert "$tmp/result.apk")" != "$previous" ]]; then
    echo 'Signing certificate mismatch. No release produced.' >&2
    exit 3
  fi
fi
"$tools/zipalign" -c -p 4 "$tmp/result.apk"
# Fail before delivering an APK if packaging ever introduces native code.
python3 "$src/verify-universal-apk.py" "$tmp/result.apk"
badging="$("$tools/aapt" dump badging "$tmp/result.apk")"
expected_package="ir.dbot.receipts"
if [[ "$mode" == preview ]]; then expected_package+=".preview"; fi
grep -qF "package: name='$expected_package' versionCode='$version_code' versionName='$version_name'" <<<"$badging"
grep -qFx "sdkVersion:'$min_api'" <<<"$badging"
grep -qFx "targetSdkVersion:'$target_api'" <<<"$badging"
if grep -q '^native-code:' <<<"$badging"; then
  echo 'ABI-specific native code is not permitted.' >&2
  exit 4
fi
mv "$tmp/result.apk" "$dest"
sha256sum "$dest"
