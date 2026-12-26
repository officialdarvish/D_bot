# DApp 0.3.2 • Build 37

© 2026 Darvish Bot Owner / Darvish Style • D BOT. The repository LICENSE and DESIGN_COPYRIGHT.md apply. Gradle Wrapper and AndroidX retain their respective licences.

This is the native Android application. Open this directory as a standalone project in Android Studio. Production sources are Kotlin only. No WebView, browser bridge, remote UI or JavaScript assets are in this build. The Java file under src/test reuses the synthetic parser assertions against the Kotlin implementation. The previous application in the parent directory is preserved for migration review until device and real-panel parity has been proved.

## Build and verification

Use JDK 17, Android SDK 35, build tools 35.0.0, Python 3 and the included Gradle 8.10.2 wrapper. The pinned plugins are AGP 8.8.2 and Kotlin/Compose compiler 2.1.10. The app uses Material 3, Activity Compose, Lifecycle, Coroutines and StateFlow. Dependency resolution needs Google Maven and Maven Central on the first run.

```bash
export ANDROID_BUILD_TOOLS="$ANDROID_HOME/build-tools/35.0.0"
./gradlew --no-daemon testReleaseUnitTest assembleRelease
python3 verify-apk.py build/outputs/apk/release/DApp-release-unsigned.apk
```

Sign on the trusted owner host only. Supply DBOT_RELEASE_KEYSTORE, DBOT_RELEASE_ALIAS, DBOT_RELEASE_PASS, optional DBOT_RELEASE_KEY_PASS and DBOT_PREVIOUS_APK using the existing secure environment. Set the previous APK to a verified official lower-code version. Keep keys, passwords and paired device data outside Git and CI. The script checks the previous and output signing certificates against signing-certificate.sha256, checks application ID and version ordering, then verifies alignment and packaged permissions.

```bash
bash sign-release.sh "$PWD/DApp-B37.apk"
```

The unsigned file cannot be installed. The user distribution consists of one signed APK. The application ID is ir.dbot.receipts, versionCode 29, minimum API 26, target 35. Compose brings AndroidX graphics path native code, packaged for ARM64, ARMv7, x86 and x86_64. The older zero-native-library guard is intentionally confined to the previous implementation.

## Migration and parity map

| Existing responsibility | Native implementation | Verification |
|---|---|---|
| Private HTTPS link, dbot1 tokens, device proof | Transport.kt and ReceiptModel.kt | ContractTest.pair and existing API tests. Pair a disposable phone on each staging project before production. |
| Encrypted multi-profile state | Vault.kt | Keep receipt_lab, profiles_v2, GCM AAD and original AES and per-origin EC aliases. Test with queued synthetic events and real Android Keystore before deployment. |
| Reviewer and attached card scopes | ReceiptModel.kt and Vault.kt | ContractTest.isolated. Check link reuse, child revocation and host changes on staging. |
| Today, receipts, pending review, history, order photo, decision and case | Orders.kt and MainActivity.kt | Preview and emulator checks plus server fixtures. Recheck review, snapshot conflicts, buyer notification and bot edit on staging. |
| Bank policy, sender discovery and revoked access | Banks.kt, Preferences.kt, Sources.kt | ContractTest.noWildcardOrExpired and notificationPin. Real SMS and notification access require the device owner's consent. |
| Evidence extraction | BankParser.kt | ParserTest and ContractTest.bothSources. Bank hints come from the panel registry. A reported sender alone never enables delivery. |
| Recovery, retry, heartbeat and live alerts | Background.kt, ReceiptMonitor.kt | ContractTest.decisions and server replay tests. Network loss, boot, restricted power and app replacement need real-device coverage. |

## Contracts and trust boundary

The web panel handles activation with D Licence. The APK pairs via POST /api/receipts/v1/pair. It keeps the returned credential in the existing encrypted vault. HTTPS requests carry per-origin Android Keystore device proof and a fresh nonce and time. Only the server may authorize operations. D BOT uses /heartbeat. D Licence supports read-only /accounts for reviewers and /bank-sources for registry receivers. Polling is best effort. A five-minute minimum delay is not a delivery deadline.

Bank events use POST /signals with per-profile encrypted queues, event IDs and server acknowledgement. Order review uses /orders, /image, /approve and /reject under the order ID as applicable. D BOT also supports /case, linked receivers, limited card updates and optional live /changes. In-app review refreshes while visible. Profile switching stops live monitoring. The status shown is the most recent response and can lag the server. No local UI state settles a payment.

Do not use a shared card across deployments. Existing server policies require exclusive cards and owner activation, amount caps, a matching window and eligible sources. Duplicate controls are local to each backend. There is no global atomic claim across deployments. An SMS can be spoofed. Even a matching device signature does not establish bank settlement. Disable automatic handling for uncertain sources. Use the panel emergency pause for the relevant card.

## Safe upgrade and rollback

Confirm the signer, keep the same package and update in place. Do not clear storage or uninstall a connected phone. Check each profile and pending count, then source permissions, expiry and heartbeat before allowing live transactions. If rejected, retain the installed version, record only the installer error code and use official review channels. Never disable Play Protect.

Before rollback pause automation on both panels, stop live monitoring and reconcile pending orders with transaction records. For an app rollback restore compatible source and ship an owner-signed corrective build with a higher versionCode after verifying vault compatibility. Do not force a downgrade. The backend has no schema changes for this migration.

See REPORT-FA.md for permission scope, comparison, test evidence and limits.

## Emulator UI smoke check

On a disposable English-system API 26 emulator with default Android display size, start the unpaired app in Persian dark mode. Capture UIAutomator dumps at the following steps. Use an emulator without credentials or personal data. Never retain real application screens or real notification dumps.

1. Save the pairing page as `b34.xml`.
2. Tap the sample preview and save the dashboard as `demo.xml`.
3. Tap receipts and save the order list as `orders.xml`.
4. Tap settings and save `prefs.xml`. Toggle dark mode and language, then save `eng.xml`.

Use `adb shell uiautomator dump /data/local/tmp/ui.xml` and `adb exec-out cat /data/local/tmp/ui.xml > b34.xml` for each step, changing the local filename. Run `python3 check-preview.py DIRECTORY_WITH_DUMPS`. The assertions check Compose semantics, direction and switches. They do not prove physical device performance, accessibility or receipt delivery. Discard these local test snapshots.

## D BOT Build 40 compatibility

The native project keeps application ID ir.dbot.receipts, version 0.3.2 and the existing Keystore aliases. This source uses versionCode 30. Verify the owner certificate and installed version code before an in-place upgrade. An unsigned build is for inspection only.

- Pairing uses the existing signed POST /pair. The encrypted vault retains a random request ID and a digest of the submitted link. The initial request sets X-DBot-Pair-Check and X-DBot-Pair-Request. Older servers may issue the credential immediately. Updated D BOT checks the local profile constraints before final issuance. If the reply is lost, submit the same link on the same device within two minutes and before link expiry. Every attempt requires a fresh proof. Do not log request headers, links or credentials.
- Retry the existing profile after restoring access. When the original credential cannot be recovered, an explicit archive action preserves pending events locally without the token. Reconcile archived events manually. Never move a queue to a different profile by matching the card suffix.
- Check queue pressure and missed intervals in settings. Android can delay heartbeat jobs. Notification access, background handling and signing still need a real-device check. A bank registry entry or a recognizable sample does not establish a verified deposit.
