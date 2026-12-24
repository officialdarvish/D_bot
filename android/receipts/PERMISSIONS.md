# DApp 0.3.2 • Build 33

The full APK requests INTERNET for HTTPS, ACCESS_NETWORK_STATE for network-constrained jobs, RECEIVE_BOOT_COMPLETED for persisted jobs, POST_NOTIFICATIONS for optional inbox alerts, FOREGROUND_SERVICE and FOREGROUND_SERVICE_DATA_SYNC for user-started visible inbox sync, and RECEIVE_SMS for optional direct delivery of new texts. Notification listener access is separately granted in Android settings. No inbox read, SMS send, accessibility, contact, storage or direct battery exemption permission is requested.

During user-initiated source discovery, notifications can be examined locally while the setup screen is active. Otherwise the app checks receiver profile, package, title and source expiry before reading notification bodies for registry cards. Legacy profiles use their exact configured package/title. Matching deposits are queued locally in encrypted storage and forwarded to the linked panel. Revoke SMS under app permissions and notification access under special access. Revocation does not erase previously queued events.

Before Google Play submission, review SMS eligibility and declaration, foreground service declarations, privacy policy, retention/deletion and Data safety with the operator. Consent alone does not grant an exception. Verify device behavior including denied access. No Play approval is claimed.

- https://support.google.com/googleplay/android-developer/answer/10208820
- https://support.google.com/googleplay/android-developer/answer/10144311
