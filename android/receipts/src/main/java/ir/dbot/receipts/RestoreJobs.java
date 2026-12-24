package ir.dbot.receipts;

import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;

/** Restore scheduled work only. Never open the UI or start a foreground service at boot. */
public final class RestoreJobs extends BroadcastReceiver {
    @Override public void onReceive(Context context, Intent intent) {
        if (intent == null || !"ir.dbot.receipts".equals(context.getPackageName())) return;
        String action = intent.getAction();
        if (Intent.ACTION_BOOT_COMPLETED.equals(action) || Intent.ACTION_MY_PACKAGE_REPLACED.equals(action))
            schedule(context);
    }

    static void schedule(Context context) {
        try { HeartbeatJob.schedule(context); }
        catch (RuntimeException restricted) { /* Try again on next launch. */ }
        try { BankAccess.schedule(context); }
        catch (RuntimeException restricted) { /* Encrypted pending events stay on disk. */ }
    }
}
