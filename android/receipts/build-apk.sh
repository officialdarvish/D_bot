#!/usr/bin/env bash
# Produce a separate offline preview or a certificate-checked official build.
set -euo pipefail
umask 077
src="$(cd "$(dirname "$0")" && pwd)"
: "${ANDROID_PLATFORM_JAR:?Android 35 android.jar required}"
: "${ANDROID_BUILD_TOOLS:?Build tools 35.0.0 required}"

mode="${1:?preview, unsigned or release, optionally suffixed with -review or -notifications}"
dest="${2:?absolute APK path required}"
[[ "$dest" == /*.apk ]] || exit 2
tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT
tools="$ANDROID_BUILD_TOOLS"
project="$src/src/main"
mkdir -p "$tmp/res" "$tmp/classes" "$tmp/dex" "$(dirname "$dest")"
manifest="$project/AndroidManifest.xml"
direct_sms=true
review_only=false
case "$mode" in
  preview) direct_sms=false ;;
  release-notifications|unsigned-notifications|release-review|unsigned-review)
    if [[ "$mode" == *-review ]]; then review_only=true; fi
    mode="${mode%%-*}"
    direct_sms=false
    # Reserve three successive codes. All must exceed the preceding build.
    python3 - "$manifest" "$tmp/AndroidManifest.xml" "$review_only" <<'PY_NOTIFICATIONS'
import sys
import xml.etree.ElementTree as ET
uri = "http://schemas.android.com/apk/res/android"
ET.register_namespace("android", uri)
tree = ET.parse(sys.argv[1])
root = tree.getroot()
code = f"{{{uri}}}versionCode"
review_only = sys.argv[3] == "true"
root.set(code, str(int(root.attrib[code]) - (2 if review_only else 1)))
if review_only:
    root.remove(root.find("queries"))
    app = root.find("application")
    app.remove(next(e for e in app.findall("receiver") if e.get(f"{{{uri}}}name") == ".RestoreJobs"))
    for service in (".DepositListener", ".UploadJob"):
        child, = [e for e in app.findall("service") if e.get(f"{{{uri}}}name") == service]
        app.remove(child)
for parent, tag, name in (
    (root, "uses-permission", "android.permission.RECEIVE_SMS"),
    (root, "uses-feature", "android.hardware.telephony"),
    (root.find("application"), "receiver", ".BankSmsReceiver"),
):
    child, = [e for e in parent.findall(tag) if e.get(f"{{{uri}}}name") == name]
    parent.remove(child)
tree.write(sys.argv[2], encoding="utf-8", xml_declaration=True)
PY_NOTIFICATIONS
    manifest="$tmp/AndroidManifest.xml"
    ;;
esac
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
    [[ "$previous_code" =~ ^[0-9]+$ && "$previous_code" -ge 5 && "$previous_code" -lt "$version_code" ]] || {
      echo 'Expected a previous official DApp APK with a strictly lower versionCode.' >&2; exit 3;
    }
    signing=(--ks "$DBOT_RELEASE_KEYSTORE" --ks-key-alias "$DBOT_RELEASE_ALIAS" --ks-pass env:DBOT_RELEASE_PASS)
    if [[ -n "${DBOT_RELEASE_KEY_PASS:-}" ]]; then signing+=(--key-pass env:DBOT_RELEASE_KEY_PASS); fi
    ;;
  unsigned) ;;
  *) exit 2 ;;
esac
"$tools/aapt2" compile --dir "$project/res" -o "$tmp/res/source.zip"
"$tools/aapt2" link -I "$ANDROID_PLATFORM_JAR" --manifest "$manifest" -A "$project/assets" \
    -o "$tmp/raw.apk" "$tmp/res/source.zip"
exclude=()
if [[ "$direct_sms" == false ]]; then exclude=(! -name BankSmsReceiver.java); fi
if [[ "$review_only" == true ]]; then
  for file in BankAccess BankSetup DepositListener UploadJob BankParser NotificationParser; do
    exclude+=(! -name "$file.java")
  done
fi
mapfile -t sources < <(find "$project/java" -name '*.java' "${exclude[@]}" -print | sort)
if [[ "$review_only" == true ]]; then
  sources+=("$src/src/review/java/ir/dbot/receipts/BankAccess.java")
fi
if [[ "$direct_sms" == true ]]; then
  # The release command always compiles these sources afresh. Only the
  # unsigned Gradle task supplies its own JavaCompile output.
  if [[ "$mode" == unsigned && -n "${DAPP_CLASSES:-}" ]]; then
    cp -R "$DAPP_CLASSES/." "$tmp/classes/"
  else
    javac --release 17 -XDstringConcat=inline -encoding UTF-8 -proc:none -classpath "$ANDROID_PLATFORM_JAR" -d "$tmp/classes" "${sources[@]}"
  fi
else
  java -jar "${ECJ_JAR:?ECJ required for legacy modes}" -1.8 -proc:none -bootclasspath "$ANDROID_PLATFORM_JAR" -d "$tmp/classes" "${sources[@]}"
fi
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
compiled_manifest="$("$tools/aapt" dump xmltree "$tmp/result.apk" AndroidManifest.xml)"
for marker in android.permission.RECEIVE_SMS .BankSmsReceiver android.provider.Telephony.SMS_RECEIVED; do
  found=false
  if grep -Fq "$marker" <<<"$compiled_manifest"; then found=true; fi
  if [[ "$found" != "$direct_sms" ]]; then
    echo "Unexpected SMS capability in compiled manifest: $marker" >&2
    exit 4
  fi
done
if [[ "$review_only" == true ]]; then
  if grep -Eq 'E: (queries|receiver)|NOTIFICATION_LISTENER|NotificationListenerService|ACCESSIBILITY_SERVICE|READ_SMS|SEND_SMS|DepositListener|UploadJob' <<<"$compiled_manifest"; then
    echo "Unexpected bank input capability in reviewer manifest" >&2
    exit 4
  fi
  python3 "$src/verify-universal-apk.py" --review "$tmp/result.apk"
fi
if grep -q '^native-code:' <<<"$badging"; then
  echo 'ABI-specific native code is not permitted.' >&2
  exit 4
fi
mv "$tmp/result.apk" "$dest"
sha256sum "$dest"
