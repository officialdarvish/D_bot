#!/usr/bin/env python3
"""Check a receipt app APK is a self-contained Java/DEX package without native ABI restrictions.

Android framework and System WebView supply their own platform-specific libraries.
This is structural verification, not evidence of install/runtime on any device.
"""
from pathlib import Path
import re
import sys
from zipfile import ZipFile


def verify_apk(path, *, review=False):
    with ZipFile(path) as apk:
        names = apk.namelist()
        if len(set(names)) != len(names):
            raise ValueError("Duplicate APK entries")
        if "AndroidManifest.xml" not in names or "resources.arsc" not in names:
            raise ValueError("APK is missing manifest or compiled resources")
        if "classes.dex" not in names:
            raise ValueError("APK has no primary DEX")
        for name in names:
            # Android native libraries normally live under lib/<abi>/.
            # Reject shared libraries or ELF executables even if copied to assets.
            if name.lower().startswith("lib/") or name.lower().endswith(".so"):
                raise ValueError(f"Native/ABI-specific APK entry: {name}")
            if name.endswith("/"):
                continue
            with apk.open(name) as stream:
                header = stream.read(8)
            if header.startswith(b"\x7fELF"):
                raise ValueError(f"Native ELF binary in APK: {name}")
            if re.fullmatch(r"classes(?:[2-9]|[1-9][0-9]+)?\.dex", name):
                if not re.fullmatch(rb"dex\n[0-9]{3}\x00", header):
                    raise ValueError(f"Invalid DEX header: {name}")
                if review:
                    dex = apk.read(name)
                    for marker in (
                        b"NotificationListenerService", b"notification_listener_settings",
                        b"NOTIFICATION_LISTENER_SETTINGS", b"android/telephony/", b"android/provider/Telephony",
                        b"AccessibilityService", b"RECEIVE_SMS", b"READ_SMS", b"SEND_SMS",
                        b"BankSmsReceiver;", b"DepositListener;", b"UploadJob;", b"BankSetup;",
                        b"BankParser;", b"NotificationParser;", b"/signals", b"/bank-sources",
                    ):
                        if marker in dex:
                            raise ValueError(f"Reviewer DEX includes a bank input or upload dependency: {marker!r}")
        bad = apk.testzip()
        if bad:
            raise ValueError(f"Corrupt APK entry: {bad}")


if __name__ == "__main__":
    review = len(sys.argv) == 3 and sys.argv[1] == "--review"
    if not review and len(sys.argv) != 2:
        raise SystemExit("usage: verify-universal-apk.py [--review] APK")
    verify_apk(Path(sys.argv[-1]), review=review)
    print("PASS: universal Java/DEX APK; no native ABI libraries")
