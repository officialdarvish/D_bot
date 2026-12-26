"""Structural checks for a native, universal DApp build. No trust in the APK filename."""
import os
from pathlib import Path
import re
import subprocess
import sys
import xml.etree.ElementTree as ET
from zipfile import ZipFile

apk = Path(sys.argv[1])
root = Path(__file__).resolve().parent
tools = Path(os.environ["ANDROID_BUILD_TOOLS"])
def aapt(*args):
    return subprocess.check_output([tools / "aapt", "dump", *args], text=True)
def require(value, message):
    if not value:
        raise SystemExit(message)

source = ET.parse(root / "src/main/AndroidManifest.xml")
name = "{http://schemas.android.com/apk/res/android}name"
expected = {p.attrib[name] for p in source.findall("uses-permission")}
allowed = {"android.permission." + p for p in (
    "INTERNET", "ACCESS_NETWORK_STATE", "POST_NOTIFICATIONS", "RECEIVE_BOOT_COMPLETED",
    "RECEIVE_SMS", "FOREGROUND_SERVICE", "FOREGROUND_SERVICE_DATA_SYNC")}
require(expected == allowed, "Unexpected source permission")
badging = aapt("badging", apk)
compiled = aapt("xmltree", apk, "AndroidManifest.xml")
custom = "ir.dbot.receipts.DYNAMIC_RECEIVER_NOT_EXPORTED_PERMISSION"
permissions = set(re.findall(r"^uses-permission: name='([^']+)'", badging, re.M))
require(permissions == allowed | {custom}, "Unexpected merged permission")
require(re.search(r'android:protectionLevel.*0x2$', compiled, re.M), "Missing signature protection")
for field in ("usesCleartextTraffic", "allowBackup"):
    require(re.search("android:" + field + r".*0x0$", compiled, re.M), field)
for item in ("package: name='ir.dbot.receipts' versionCode='31' versionName='0.3.3'",
             "sdkVersion:'26'", "targetSdkVersion:'35'"):
    require(item in badging, "Package, version or runtime mismatch")
# Check permission bindings on each component, not just anywhere in the file.
components = re.split(r"^      E: ", compiled, flags=re.M)[1:]
for component, gate in {
    "BankSmsReceiver": "BROADCAST_SMS", "DepositListener": "BIND_NOTIFICATION_LISTENER_SERVICE",
    "UploadJob": "BIND_JOB_SERVICE", "HeartbeatJob": "BIND_JOB_SERVICE",
    "RestoreJobs": None, "ReceiptMonitor": None,
}.items():
    rows = [r for r in components if f'="ir.dbot.receipts.{component}"' in r]
    require(len(rows) == 1, "Missing or duplicate " + component)
    attrs = rows[0].split("\n        E: ", 1)[0]
    if gate:
        require(re.search(r'android:permission[^=]*="android\.permission\.' + gate + '"', attrs),
                "Incorrect system permission on " + component)
    else:
        require(re.search(r"android:exported.*0x0$", attrs, re.M), "Unexpected export " + component)
for action in ("BOOT_COMPLETED", "MY_PACKAGE_REPLACED"):
    require('android.intent.action.' + action in compiled, "Missing " + action)
require("android.provider.Telephony.SMS_RECEIVED" in compiled, "No SMS receiver")
require("BIND_ACCESSIBILITY_SERVICE" not in compiled, "Unexpected accessibility service")
require("uses-permission-sdk-" not in compiled, "Unexpected version-specific permission")
with ZipFile(apk) as archive:
    require(archive.testzip() is None, "Bad ZIP")
    paths = archive.namelist()
    require(len(paths) == len(set(paths)), "Duplicate entry")
    require(not any(p.endswith((".html", ".js", ".css", ".jks", ".p12", ".keystore")) for p in paths),
            "Legacy web asset or key material present")
    require({p.split("/")[1] for p in paths if p.startswith("lib/") and p.endswith(".so")} ==
            {"arm64-v8a", "armeabi-v7a", "x86", "x86_64"}, "Missing ABI")
    dex = [archive.read(p) for p in paths if re.fullmatch(r"classes[0-9]*.dex", p)]
    require(any(b"Lir/dbot/receipts/MainActivity;" in d for d in dex), "Missing entry point")
    require(any(b"Landroidx/compose/material3/" in d for d in dex), "Missing Material 3")
subprocess.run([tools / "zipalign", "-c", "-P", "16", "4", apk], check=True)
print("PASS: identity, SDK, permission allowlist, components, HTTPS, 4 ABIs, Compose, ZIP alignment")
