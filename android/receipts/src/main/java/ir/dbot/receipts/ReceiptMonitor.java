package ir.dbot.receipts;

import android.app.*;
import android.content.Intent;
import android.os.IBinder;
import org.json.JSONObject;

/** Opt-in visible sync of the selected D BOT inbox. No transaction decisions here. */
public final class ReceiptMonitor extends Service {
    private static final String STOP="ir.dbot.receipts.STOP_SYNC";
    private static final int SERVICE_ID=5820, ALERT_ID=5821;
    private static volatile String active="";
    private volatile boolean stopping;
    private Thread worker;
    static boolean active(String id) { return !id.isEmpty() && id.equals(active); }

    @Override public IBinder onBind(Intent intent) { return null; }

    private Notification notice(boolean changed, String text) {
        PendingIntent open=PendingIntent.getActivity(this,0,
            new Intent(this,MainActivity.class).addFlags(Intent.FLAG_ACTIVITY_CLEAR_TOP|Intent.FLAG_ACTIVITY_SINGLE_TOP),
            PendingIntent.FLAG_IMMUTABLE|PendingIntent.FLAG_UPDATE_CURRENT);
        Notification.Builder b=new Notification.Builder(this,changed?"receipt_updates":"receipt_sync")
            .setContentTitle("DApp").setContentText(text).setSmallIcon(android.R.drawable.stat_notify_sync)
            .setVisibility(Notification.VISIBILITY_SECRET).setContentIntent(open)
            .setOnlyAlertOnce(!changed).setOngoing(!changed).setAutoCancel(changed);
        if (!changed) b.addAction(new Notification.Action.Builder(
            android.graphics.drawable.Icon.createWithResource(this,android.R.drawable.ic_menu_close_clear_cancel),
            "توقف",PendingIntent.getService(this,1,new Intent(this,ReceiptMonitor.class).setAction(STOP),
            PendingIntent.FLAG_IMMUTABLE|PendingIntent.FLAG_UPDATE_CURRENT)).build());
        return b.build();
    }

    @Override public int onStartCommand(Intent intent,int flags,int startId) {
        if (intent==null || STOP.equals(intent.getAction())) { stopSelf();return START_NOT_STICKY; }
        if (worker!=null) return START_NOT_STICKY;
        String id=intent.getStringExtra("profile");
        if(id==null || id.isEmpty()){stopSelf();return START_NOT_STICKY;}
        NotificationManager manager=getSystemService(NotificationManager.class);
        manager.createNotificationChannel(new NotificationChannel("receipt_sync","همگام‌سازی DApp",NotificationManager.IMPORTANCE_LOW));
        manager.createNotificationChannel(new NotificationChannel("receipt_updates","تغییر رسیدها",NotificationManager.IMPORTANCE_DEFAULT));
        try {
            startForeground(SERVICE_ID,notice(false,"در حال همگام‌سازی رسیدها"));
        } catch(RuntimeException denied) { stopSelf();return START_NOT_STICKY; }
        active=id;
        worker=new Thread(new Runnable(){ @Override public void run(){watch(id,manager);} },"receipt-sync");
        worker.start();
        return START_NOT_STICKY;
    }

    private void watch(String id,NotificationManager manager) {
        SecureStore store=new SecureStore(this);
        String cursor="";
        boolean offline=false;
        long delay=5000;
        try {
            while(!stopping) {
                try {
                    JSONObject session=store.session();
                    if(!id.equals(session.optString("_id")) || !"review".equals(session.optString("role"))
                        || !"dbot".equals(session.optString("project")) || !manager.areNotificationsEnabled()) break;
                    JSONObject result=Server.send(session.getString("host"),session.getString("token"),
                        "GET","/changes?cursor="+cursor,null);
                    String next=result.getString("cursor");
                    if(!next.matches("[0-9a-f]{64}") || stopping || !id.equals(store.session().optString("_id"))) break;
                    if(!cursor.isEmpty() && !next.equals(cursor))
                        manager.notify(ALERT_ID,notice(true,"فهرست رسیدها تغییر کرد. برای بررسی باز کنید."));
                    if(offline) manager.notify(SERVICE_ID,notice(false,"در حال همگام‌سازی رسیدها"));
                    cursor=next;
                    offline=false;
                    delay=5000;
                    Thread.sleep(800);
                } catch(Exception failure) {
                    if(stopping || failure instanceof InterruptedException) break;
                    if(failure instanceof Server.Error) {
                        Server.Error error=(Server.Error)failure;
                        if(error.status==401 || error.status==403 && error.licenseMessage.isEmpty()) break;
                    }
                    if(!offline) manager.notify(SERVICE_ID,notice(false,"ارتباط برقرار نیست؛ تلاش دوباره به‌صورت خودکار"));
                    offline=true;
                    Thread.sleep(delay);
                    delay=Math.min(300000,delay*2);
                }
            }
        } catch(InterruptedException stopped) { Thread.currentThread().interrupt(); }
          catch(RuntimeException denied) { /* Notification permission may have changed. */ }
        finally { if(!stopping) stopSelf(); }
    }

    @Override public void onTimeout(int startId,int type) { stopSelf(); }
    @Override public void onDestroy() {
        stopping=true;
        active="";
        if(worker!=null) worker.interrupt();
        stopForeground(STOP_FOREGROUND_REMOVE);
        super.onDestroy();
    }
}
