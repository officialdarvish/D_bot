# DApp 0.3.7 • APK versionCode 35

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
bash sign-release.sh "$PWD/DApp-Pulse-Cyan-0.3.7.apk"
```

Pulse Cyan is an APK-only update. D BOT server Build 41 and the D Licence integration remain unchanged. The unsigned file cannot be installed. The user distribution consists of one signed APK. The application ID is ir.dbot.receipts, versionCode 35, minimum API 26, target 35. Compose brings AndroidX graphics path native code, packaged for ARM64, ARMv7, x86 and x86_64. The older zero-native-library guard is intentionally confined to the previous implementation.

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

REPORT-FA.md records the earlier native migration. For current permission and upgrade steps see Build 41 below.

## Emulator UI smoke check

Use an isolated, unpaired emulator at 432 × 960 dp. Never capture live credentials, bank messages or customer data. Select English on the entry page and keep dark mode. Capture UIAutomator dumps with `adb shell uiautomator dump /data/local/tmp/ui.xml` and `adb exec-out cat /data/local/tmp/ui.xml > first.xml` for each step, changing the filename.

1. Save the entry page as `first.xml`, open the shield for `toggle.xml` and tap Allow screenshots for `consent.xml`. Confirm. Force-stop and relaunch. Check that the consent persists.
2. Browse sample data. Save `demo.xml`, `orders.xml`, `detail.xml` (first receipt), `banks.xml` and `eng.xml` (Settings).
3. From Profiles save `connections.xml`, then use the menu for `permissions.xml`. Return to Settings, select Light and Persian, then save `prefs.xml`.
4. Run `python3 check-preview.py DIRECTORY_WITH_DUMPS`. Compare the rendered screens separately. Disable capture again and check protection after a restart. Discard local UI dumps.

## D BOT Build 41 compatibility

The native project keeps application ID ir.dbot.receipts, version 0.3.7 and the existing Keystore aliases. This source uses versionCode 35. Verify the owner certificate and installed version code before an in-place upgrade. An unsigned build is for inspection only.

- Pairing uses the existing signed POST /pair. The encrypted vault retains a random request ID and a digest of the submitted link. The initial request sets X-DBot-Pair-Check and X-DBot-Pair-Request. Older servers may issue the credential immediately. Updated D BOT checks the local profile constraints before final issuance. If the reply is lost, submit the same link on the same device within two minutes and before link expiry. Every attempt requires a fresh proof. Do not log request headers, links or credentials.
- Retry the existing profile after restoring access. When the original credential cannot be recovered, an explicit archive action preserves pending events locally without the token. Reconcile archived events manually. Never move a queue to a different profile by matching the card suffix.
- Check queue pressure and missed intervals in settings. Android can delay heartbeat jobs. Notification access, background handling and signing still need a real-device check. A bank registry entry or a recognizable sample does not establish a verified deposit.

## Build 41 · consent and delivery

- Open DApp without permissions. The onboarding guide is optional. For manual review, skip bank access. On an attached receiver or a device profile, select a method in Bank sources. Android permission and local receiver opt-in are independent. Confirm for the intended card after Android grants access. No grant automatically enables existing or future profiles. Existing profiles keep the same Keystore identity, tokens and encrypted queues, with capture paused until explicit opt-in. The local flags contain a random profile identifier, channel and activation time only.
- Android can deliver new SMS (RECEIVE_SMS) or grant notification listener access. DApp checks the method, sender or package, source and card. Sample only on the visible page for five minutes with a bank registry candidate or an explicit exact identifier. Verify against the statement, then confirm. Sampling does not upload a transaction. POST_NOTIFICATIONS on API 33+ affects only local alerts. Battery settings and user-started live review remain optional.
- Stop a method on a card or withdraw the Android grant for the entire app. Android revocation is checked on resume, reception and delivery. A request that already reached the server cannot be recalled. Re-enabling resumes previously captured eligible events. There is no READ_SMS, Inbox query, historical cursor or automatic replay of messages from a disabled period. Check missed payments manually.
- A new eligible event is persisted before scheduling. Recheck on resume, boot, app replacement and network-constrained jobs. The 15-minute job drains the encrypted outbox only. The existing five-minute heartbeat target is independent. Both are best effort. Retry delay doubles from 15 seconds to 15 minutes, subject to Android scheduling. Up to eight eligible events per receiver per flush. A manual retry bypasses only the local timer.
- Pending normalized matches and the last 512 acknowledged digests per receiver (up to 24 hours) suppress repeated observations. The backend remains responsible for authorization and atomic use. A positive boolean accepted on the authenticated response for this event is required, including an ID match if present. Access errors and retryable failures preserve the same event ID. Invalid items stay held inside the encrypted queue without blocking eligible items. The 500-item capacity still applies. Archive and disconnect is a separate, explicit action, never an acknowledgement.
- Validate a denied grant, local stop, OS revocation, expired source, offline restart, two profiles, duplicate SMS/notification, access loss, replay and reconnect on disposable devices. Use Suggest mode on one dedicated card with independent statement reconciliation before considering automation. Do not copy production data into tests.

The [Google Play SMS policy](https://support.google.com/googleplay/android-developer/answer/10208820) requires eligible use and review. No SMS exception or Play approval is presumed. Consult [Play Protect developer guidance](https://developers.google.com/android/play-protect/warning-dev-guidance) for an incorrect block. This build retains target 35 with the existing SDK. An updated Play submission also needs a supported API 36 toolchain and Android 16 checks.


## Screenshot privacy

Capture is blocked by default. Choose Settings → Security and Privacy → Allow screenshots or use the shield before pairing. Confirm after reviewing the disclosure. This device-wide DApp choice persists across restarts, covers all profiles, receipt images, dialogs, recording and Recents previews, and can be turned off immediately. Pairing fields remain masked. Device policy can still prohibit capture. Consider disabling capture before handling a real receipt.

## Android access diagnostics

Prepare receiver is optional before pairing. In a linked receiver, open Sources or Settings → Notifications. Reviewer profiles do not need bank grants. Grant only the intended Android access, then confirm the local card switch. A denied runtime request is recorded separately from an unrequested permission. Restricted by system requires an explicit policy, a blocked SMS operation after a runtime grant, or an exception when opening listener settings. Returning from Settings without a grant cannot identify the cause. The listener and DApp alerts are independent.

Check Android App info if the OS disables a switch. Follow [Android restricted settings](https://support.google.com/android/answer/12623953), [Google Play SMS declaration](https://support.google.com/googleplay/android-developer/answer/10208820) and [Play Protect review](https://developers.google.com/android/play-protect/warning-dev-guidance). Permission declarations require review. Keep manual review available when blocked. Never disable verification, change package identity, force grants, or clear a paired device to troubleshoot access.

### Read-only diagnostics on a trusted development computer

With the phone unlocked and DApp open in the current Android user, run:

```powershell
adb shell dumpsys activity ir.dbot.receipts/.MainActivity dapp-access-v1 | Select-String 'DAPP_ACCESS '
```

This optional activity dump prints fixed codes only. Do not share full system logs. Inspect the active user's permission flags separately from other profiles. Android 15 [restricted settings](https://source.android.com/docs/compatibility/15/android-15-cdd) cover both SMS and notification listeners for certain install sources. SOURCE is installer-reported context. It cannot prove a device enforced Enhanced Confirmation.

* SMS_RUNTIME, SMS_OP, SMS_POLICY and SMS_USER_RESTRICTION are independent. An ignored operation before a grant is inconclusive. NEGATIVE_RESULT means Android returned false. It does not identify who declined. CHECK_UNAVAILABLE pauses use of that source. Confirmed revocation clears its per-card opt-in.
* LISTENER_RESULT reports the exact service grant. SETTINGS_BLOCKED means a settings launch raised SecurityException during this session. LISTENER_CONNECTED tracks service callbacks separately. An off switch alone does not identify an OEM or Play Protect decision.
* ALERT_RESULT describes DApp's own notifications. A successful grant never enables bank processing without local card consent and an eligible receiver profile. Validate each channel in Suggest mode with synthetic inputs before relying on delivery.
