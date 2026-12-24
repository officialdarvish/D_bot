package ir.dbot.receipts;

import android.app.job.*;
import android.content.ComponentName;
import android.content.Context;
import java.util.HashMap;
import java.util.Map;
import java.util.concurrent.Executors;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Future;
import org.json.JSONArray;
import org.json.JSONObject;

public final class UploadJob extends JobService {
    private static final int JOB = 5812;
    private static final int RECOVERY_JOB = 5813;
    private static final ExecutorService EXECUTOR = Executors.newSingleThreadExecutor();
    private final Map<Integer, Future<?>> running = new HashMap<>();

    static synchronized void schedule(Context context) {
        JobScheduler scheduler = context.getSystemService(JobScheduler.class);
        ComponentName service = new ComponentName(context, UploadJob.class);
        if (scheduler.getPendingJob(JOB) == null) {
            scheduler.schedule(new JobInfo.Builder(JOB, service)
                .setPersisted(true).setRequiredNetworkType(JobInfo.NETWORK_TYPE_ANY)
                .setBackoffCriteria(15000, JobInfo.BACKOFF_POLICY_EXPONENTIAL).build());
        }
        if (scheduler.getPendingJob(RECOVERY_JOB) == null) {
            scheduler.schedule(new JobInfo.Builder(RECOVERY_JOB, service)
                .setPersisted(true).setRequiredNetworkType(JobInfo.NETWORK_TYPE_ANY)
                .setPeriodic(15 * 60 * 1000).build());
        }
    }

    @Override public boolean onStartJob(JobParameters parameters) {
        running.put(parameters.getJobId(), EXECUTOR.submit(new Runnable() {
            @Override public void run() { jobFinished(parameters, flush()); }
        }));
        return true;
    }

    private boolean flush() {
        try {
            SecureStore store = new SecureStore(this);
            JSONArray profiles = store.profiles();
            boolean retry = false;
            for (int i = 0; i < profiles.length(); i++) {
                JSONObject session = profiles.getJSONObject(i);
                if ("device".equals(session.optString("role"))) retry |= flushProfile(store, session);
            }
            return retry;
        } catch (Exception ignored) { return true; }
    }

    // Use the same serialized uploader as both jobs. Keep a persisted retry even
    // if Android stops the process immediately after a bank broadcast.
    static void sendQueued(Context context, final SecureStore store, final String id) {
        try { schedule(context); } catch(RuntimeException ignored) { /* retry on next launch */ }
        EXECUTOR.execute(new Runnable() {
            @Override public void run() {
                try {
                    JSONObject current=store.profile(id);
                    if ("device".equals(current.optString("role"))) flushProfile(store,current);
                } catch(Exception ignored) { /* Encrypted queue remains intact. */ }
            }
        });
    }

    private static boolean flushProfile(SecureStore store, JSONObject session) {
        try {
            String token = session.getString("token"), profileId = session.getString("_id");
            JSONArray events = store.queue(profileId);
            for (int i = 0; i < events.length(); i++) {
                if (Thread.currentThread().isInterrupted() || !token.equals(store.profile(profileId).optString("token"))) return true;
                JSONObject event = events.getJSONObject(i);
                String id = event.getString("event_id");
                try {
                    JSONObject reply = Server.send(session.getString("host"), token, "POST",
                        BankAccess.receiverPath(session,"/signals"), event);
                    // A lost response or unexpected 2xx must not drop an event.
                    // Retry the same UUID which the panel handles idempotently.
                    if (!Boolean.TRUE.equals(reply.opt("accepted"))) {
                        store.syncNotice(profileId, token, "تأیید دریافت رویداد از پنل نرسید.");
                        return true;
                    }
                    store.acknowledge(profileId, token, id, "");
                    store.syncNotice(profileId, token, "");
                } catch (Server.Error e) {
                    if (!e.licenseMessage.isEmpty()) {
                        store.syncNotice(profileId, token, e.licenseMessage);
                        return e.status == 503;
                    }
                    if (e.status == 401 || e.status == 403) {
                        store.syncNotice(profileId, token, e.status == 401 ? "اعتبار اتصال پایان یافته یا لغو شده است."
                            : "دسترسی دستگاه و کارت را در پنل بررسی کنید.");
                        return false;
                    }
                    if (e.status == 409 || e.status == 422) {
                        store.acknowledge(profileId, token, id, "invalid_event");
                        store.syncNotice(profileId, token, "");
                    } else {
                        store.syncNotice(profileId, token, "ارسال اعلان به پنل موقتاً متوقف شده است.");
                        return true;
                    }
                } catch (java.io.IOException offline) {
                    store.syncNotice(profileId, token, "ارتباط با پنل برقرار نشد.");
                    return true;
                }
            }
            return store.queue(profileId).length() > 0;
        } catch (Exception ignored) { return true; }
    }

    @Override public boolean onStopJob(JobParameters parameters) {
        Future<?> stopped = running.remove(parameters.getJobId());
        if (stopped != null) stopped.cancel(true);
        return true;
    }
}
