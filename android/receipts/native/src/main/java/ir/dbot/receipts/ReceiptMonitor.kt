package ir.dbot.receipts

import android.app.*
import android.content.Context
import android.content.Intent
import android.os.IBinder
import kotlinx.coroutines.*

/** Only user-started, visible review inbox monitoring. Bank intake never depends on it. */
class ReceiptMonitor:Service() {
    companion object {
        const val STOP="ir.dbot.receipts.STOP_SYNC"
        @Volatile var active=""
            private set
    }
    private val scope=CoroutineScope(SupervisorJob()+Dispatchers.IO)
    private val manager by lazy { getSystemService(NotificationManager::class.java)!! }
    private fun notification(alert:Boolean,offline:Boolean=false):Notification {
        val fa=getSharedPreferences("appearance",Context.MODE_PRIVATE).getBoolean("fa",true)
        val flags=PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT
        val open=PendingIntent.getActivity(this,0,Intent(this,MainActivity::class.java)
            .addFlags(Intent.FLAG_ACTIVITY_CLEAR_TOP or Intent.FLAG_ACTIVITY_SINGLE_TOP),flags)
        val stop=PendingIntent.getService(this,1,Intent(this,ReceiptMonitor::class.java).setAction(STOP),flags)
        val text=when {
            alert -> if(fa)"رسیدها تغییر کردند. برای بررسی باز کنید." else "Receipts changed. Open to review."
            offline -> if(fa)"در انتظار اتصال دوباره" else "Waiting to reconnect"
            else -> if(fa)"همگام‌سازی رسیدها" else "Syncing receipts"
        }
        return Notification.Builder(this,if(alert)"receipt_updates" else "receipt_sync")
            .setContentTitle("DApp").setContentText(text).setSmallIcon(android.R.drawable.stat_notify_sync)
            .setVisibility(Notification.VISIBILITY_SECRET).setContentIntent(open)
            .setOnlyAlertOnce(!alert).setOngoing(!alert).setAutoCancel(alert)
            .apply { if(!alert)addAction(Notification.Action.Builder(android.graphics.drawable.Icon.createWithResource(
                this@ReceiptMonitor,android.R.drawable.ic_menu_close_clear_cancel),if(fa)"توقف" else "Stop",stop).build()) }
            .build()
    }
    override fun onBind(intent:Intent?):IBinder?=null
    override fun onStartCommand(intent:Intent?,flags:Int,startId:Int):Int {
        val id=intent?.getStringExtra("profile").orEmpty()
        if(id.isEmpty() || intent?.action==STOP){stopSelf();return START_NOT_STICKY}
        if(active.isNotEmpty())return START_NOT_STICKY
        try {
            manager.createNotificationChannel(NotificationChannel("receipt_sync","DApp • Sync",NotificationManager.IMPORTANCE_LOW))
            manager.createNotificationChannel(NotificationChannel("receipt_updates","DApp • Receipts",NotificationManager.IMPORTANCE_DEFAULT))
            startForeground(5820,notification(false))
        } catch(_:RuntimeException){stopSelf();return START_NOT_STICKY}
        active=id
        scope.launch {
            var cursor=""
            var backoff=5000L
            val vault=Vault(applicationContext)
            try {
                while(isActive && manager.areNotificationsEnabled()) {
                    try {
                        val state=vault.snapshot()
                        val p=state.rows("profiles").firstOrNull{it.uid==id && it.str("role")=="review" && it.str("project")=="dbot"} ?: break
                        if(state.str("active")!=id)break
                        val next=p.call("/changes?cursor=$cursor").getString("cursor")
                        if(!next.matches(Regex("[a-f0-9]{64}")) || vault.snapshot().str("active")!=id)break
                        ensureActive()
                        if(cursor.isNotEmpty() && cursor!=next)manager.notify(5821,notification(true))
                        if(backoff>5000)manager.notify(5820,notification(false))
                        cursor=next
                        backoff=5000
                        delay(800)
                    } catch(e:Exception) {
                        if(e is CancellationException || e is Failure && e.status in listOf(401,403))break
                        if(backoff==5000L)manager.notify(5820,notification(false,true))
                        delay(backoff)
                        backoff=minOf(300000L,backoff*2)
                    }
                }
            } catch(_:RuntimeException) { /* revoked access */ }
            finally { if(isActive)stopSelf() }
        }
        return START_NOT_STICKY
    }
    override fun onTimeout(startId:Int,fgsType:Int)=stopSelf()
    override fun onDestroy() {
        active=""
        scope.cancel()
        stopForeground(STOP_FOREGROUND_REMOVE)
        super.onDestroy()
    }
}
