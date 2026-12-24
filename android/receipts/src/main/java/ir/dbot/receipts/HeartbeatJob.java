package ir.dbot.receipts;

import android.app.job.*;
import android.content.ComponentName;
import android.content.Context;
import org.json.JSONArray;
import org.json.JSONObject;

public final class HeartbeatJob extends JobService {
    private static final int ID = 5814;
    private static final int NEXT = 5815;
    private final java.util.concurrent.ConcurrentMap<Integer, JobParameters> running = new java.util.concurrent.ConcurrentHashMap<>();
    private final android.os.Handler main = new android.os.Handler(android.os.Looper.getMainLooper());

    static void schedule(Context context) {
        JobScheduler scheduler = context.getSystemService(JobScheduler.class);
        if (scheduler.getPendingJob(ID) == null && scheduler.getPendingJob(NEXT) == null)
            enqueue(context, scheduler, ID);
    }

    private static boolean enqueue(Context context, JobScheduler scheduler, int jobId) {
        return scheduler.schedule(new JobInfo.Builder(jobId, new ComponentName(context, HeartbeatJob.class))
            .setPersisted(true).setRequiredNetworkType(JobInfo.NETWORK_TYPE_ANY)
            .setMinimumLatency(300000).build()) == JobScheduler.RESULT_SUCCESS;
    }

    @Override public boolean onStartJob(JobParameters parameters) {
        running.put(parameters.getJobId(), parameters);
        new Thread(new Runnable() { public void run() {
            boolean again = false;
            try {
                SecureStore store = new SecureStore(HeartbeatJob.this);
                JSONArray profiles = store.profiles();
                for (int i = 0; i < profiles.length() && running.get(parameters.getJobId()) == parameters; i++) {
                    JSONObject profile = profiles.getJSONObject(i);
                    if (profile.has("_parent") || !"dbot".equals(profile.optString("project"))) continue;
                    if (!BankAccess.ENABLED && !"review".equals(profile.optString("role"))) continue;
                    again = true;
                    try {
                        Server.send(profile.getString("host"), profile.getString("token"), "GET", "/heartbeat", null);
                    } catch (Exception offline) { /* API revalidates every action. Preserve pending work. */ }
                }
            } catch (Exception unavailable) { again = true; }
            final boolean repeat = again;
            main.post(new Runnable() { public void run() { finishCycle(parameters, repeat); } });
        }}, "receipt-heartbeat").start();
        return true;
    }

    private void finishCycle(JobParameters parameters, boolean repeat) {
        int current = parameters.getJobId();
        if (!running.remove(current, parameters)) return;
        boolean retry = false;
        if (repeat) {
            // Persist the successor before releasing this job. Reusing the
            // active ID would cancel the current run on some Android versions.
            int next = current == ID ? NEXT : ID;
            try {
                JobScheduler scheduler = getSystemService(JobScheduler.class);
                retry = scheduler.getPendingJob(next) == null && !enqueue(this, scheduler, next);
            } catch (RuntimeException restricted) { retry = true; }
        }
        jobFinished(parameters, retry);
    }

    @Override public boolean onStopJob(JobParameters parameters) {
        running.remove(parameters.getJobId());
        return true;
    }
}
