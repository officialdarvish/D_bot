package ir.dbot.receipts;

import android.app.job.*;
import android.content.ComponentName;
import android.content.Context;
import org.json.JSONArray;
import org.json.JSONObject;

public final class HeartbeatJob extends JobService {
    private static final int ID = 5814;
    private volatile boolean stopped;

    static void schedule(Context context) {
        JobScheduler scheduler = context.getSystemService(JobScheduler.class);
        if (scheduler.getPendingJob(ID) == null)
            scheduler.schedule(new JobInfo.Builder(ID, new ComponentName(context, HeartbeatJob.class))
                .setPersisted(true).setRequiredNetworkType(JobInfo.NETWORK_TYPE_ANY)
                .setMinimumLatency(300000).build());
    }

    @Override public boolean onStartJob(JobParameters parameters) {
        stopped = false;
        new Thread(new Runnable() { public void run() {
            boolean again = false;
            try {
                SecureStore store = new SecureStore(HeartbeatJob.this);
                JSONArray profiles = store.profiles();
                for (int i = 0; i < profiles.length() && !stopped; i++) {
                    JSONObject profile = profiles.getJSONObject(i);
                    if (profile.has("_parent") || !"dbot".equals(profile.optString("project"))) continue;
                    if (!BankAccess.ENABLED && !"review".equals(profile.optString("role"))) continue;
                    again = true;
                    try {
                        Server.send(profile.getString("host"), profile.getString("token"), "GET", "/heartbeat", null);
                    } catch (Exception offline) { /* API revalidates every action. Preserve pending work. */ }
                }
            } catch (Exception unavailable) { again = true; }
            if (!stopped) {
                jobFinished(parameters, false);
                if (again) scheduleNext();
            }
        }}).start();
        return true;
    }

    private void scheduleNext() {
        new android.os.Handler(getMainLooper()).postDelayed(new Runnable() { public void run() { schedule(HeartbeatJob.this); } }, 1500);
    }

    @Override public boolean onStopJob(JobParameters parameters) { stopped = true; return true; }
}
