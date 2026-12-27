package ir.dbot.receipts

import android.Manifest.permission.*
import android.app.AppOpsManager
import android.app.NotificationManager
import android.content.ComponentName
import android.content.Context
import android.content.pm.PackageInstaller
import android.content.pm.PackageManager
import android.os.Build
import android.os.Process
import android.os.UserManager
import android.provider.Settings
import java.io.PrintWriter

/** Evidence for this UID only. A negative callback is not evidence of who denied it. */
internal enum class SmsOp { ALLOWED, DEFAULT, IGNORED, ERRORED, FOREGROUND, UNKNOWN }
internal enum class AccessReason {
    GRANTED, POLICY, USER_RESTRICTION, NEGATIVE_RESULT, NOT_GRANTED, APP_OP, FOREGROUND_ONLY,
    CHECK_UNAVAILABLE, LISTENER_OFF, SETTINGS_BLOCKED, ALERTS_OFF
}

internal data class SmsAccess(
    val runtime:Boolean, val policy:Boolean, val userRestriction:Boolean, val op:SmsOp
) {
    fun reason(negative:Boolean=false)=when {
        policy -> AccessReason.POLICY
        userRestriction -> AccessReason.USER_RESTRICTION
        // An ignored op is normal before the first runtime grant.
        !runtime -> if(negative)AccessReason.NEGATIVE_RESULT else AccessReason.NOT_GRANTED
        op==SmsOp.IGNORED || op==SmsOp.ERRORED -> AccessReason.APP_OP
        op==SmsOp.FOREGROUND -> AccessReason.FOREGROUND_ONLY
        op==SmsOp.UNKNOWN -> AccessReason.CHECK_UNAVAILABLE
        else -> AccessReason.GRANTED
    }
    val granted get()=reason()==AccessReason.GRANTED
    val restricted get()=reason() in setOf(AccessReason.POLICY,AccessReason.USER_RESTRICTION,
        AccessReason.APP_OP,AccessReason.FOREGROUND_ONLY)
}

// Do not carry navigation failures across app restarts.
internal object AccessSession {
    @Volatile var listenerSettingsBlocked=false
}

internal fun listenerReason(granted:Boolean?,settingsBlocked:Boolean)=when {
    granted==true -> AccessReason.GRANTED
    settingsBlocked -> AccessReason.SETTINGS_BLOCKED
    granted==null -> AccessReason.CHECK_UNAVAILABLE
    else -> AccessReason.LISTENER_OFF
}

internal fun Context.policyDenies(permission:String)=runCatching {
    packageManager.isPermissionRevokedByPolicy(permission,packageName)
}.getOrDefault(false)

@Suppress("DEPRECATION")
private fun Context.smsOp():SmsOp=runCatching {
    val ops=getSystemService(AppOpsManager::class.java) ?: return SmsOp.UNKNOWN
    val mode=if(Build.VERSION.SDK_INT>=29)
        ops.unsafeCheckOpRawNoThrow(AppOpsManager.OPSTR_RECEIVE_SMS,Process.myUid(),packageName)
    else ops.checkOpNoThrow(AppOpsManager.OPSTR_RECEIVE_SMS,Process.myUid(),packageName)
    when {
        mode==AppOpsManager.MODE_ALLOWED -> SmsOp.ALLOWED
        mode==AppOpsManager.MODE_DEFAULT -> SmsOp.DEFAULT
        mode==AppOpsManager.MODE_IGNORED -> SmsOp.IGNORED
        mode==AppOpsManager.MODE_ERRORED -> SmsOp.ERRORED
        Build.VERSION.SDK_INT>=29 && mode==AppOpsManager.MODE_FOREGROUND -> SmsOp.FOREGROUND
        else -> SmsOp.UNKNOWN
    }
}.getOrDefault(SmsOp.UNKNOWN)

internal fun Context.smsAccess()=SmsAccess(
    checkSelfPermission(RECEIVE_SMS)==PackageManager.PERMISSION_GRANTED,
    policyDenies(RECEIVE_SMS),
    runCatching{getSystemService(UserManager::class.java)?.hasUserRestriction(UserManager.DISALLOW_SMS)==true}
        .getOrDefault(false),smsOp()
)

internal fun Context.hasSms()=smsAccess().granted

internal fun Context.listenerGrant():Boolean?=runCatching {
    val service=ComponentName(this,DepositListener::class.java)
    if(Build.VERSION.SDK_INT>=27)getSystemService(NotificationManager::class.java)?.isNotificationListenerAccessGranted(service)
    else Settings.Secure.getString(contentResolver,"enabled_notification_listeners").orEmpty().split(':')
        .any{ComponentName.unflattenFromString(it)==service}
}.getOrNull()

internal fun Context.hasListener()=listenerGrant()==true

private fun Context.installCategory():String {
    if(Build.VERSION.SDK_INT<33)return "UNAVAILABLE"
    return runCatching {
        when(packageManager.getInstallSourceInfo(packageName).packageSource){
            PackageInstaller.PACKAGE_SOURCE_LOCAL_FILE -> "LOCAL_FILE"
            PackageInstaller.PACKAGE_SOURCE_DOWNLOADED_FILE -> "DOWNLOADED_FILE"
            PackageInstaller.PACKAGE_SOURCE_STORE -> "STORE"
            PackageInstaller.PACKAGE_SOURCE_OTHER -> "OTHER"
            else -> "UNSPECIFIED"
        }
    }.getOrDefault("UNAVAILABLE")
}

/** Only fixed diagnostic codes. Never dump a message, notification, profile, grant token or installer name. */
internal fun Context.dumpAccess(writer:PrintWriter){
    val prefs=getSharedPreferences("permission_ui_v1",Context.MODE_PRIVATE)
    val sms=smsAccess()
    val listener=listenerGrant()
    val post=Build.VERSION.SDK_INT<33 || checkSelfPermission(POST_NOTIFICATIONS)==PackageManager.PERMISSION_GRANTED
    val alerts=runCatching{getSystemService(NotificationManager::class.java)?.areNotificationsEnabled()}.getOrNull()
    fun line(key:String,value:Any)=writer.println("DAPP_ACCESS $key=$value")
    line("SOURCE",installCategory())
    line("SMS_RUNTIME",sms.runtime)
    line("SMS_POLICY",sms.policy)
    line("SMS_USER_RESTRICTION",sms.userRestriction)
    line("SMS_OP",sms.op)
    line("SMS_RESULT",sms.reason(prefs.getBoolean("denied_sms",false)))
    line("LISTENER_RESULT",listenerReason(listener,AccessSession.listenerSettingsBlocked))
    line("LISTENER_CONNECTED",DepositListener.connected)
    line("ALERT_RESULT",when{
        Build.VERSION.SDK_INT>=33 && policyDenies(POST_NOTIFICATIONS)->AccessReason.POLICY
        !post->if(prefs.getBoolean("denied_alerts",false))AccessReason.NEGATIVE_RESULT else AccessReason.NOT_GRANTED
        alerts==null->AccessReason.CHECK_UNAVAILABLE
        !alerts->AccessReason.ALERTS_OFF
        else->AccessReason.GRANTED
    })
}
