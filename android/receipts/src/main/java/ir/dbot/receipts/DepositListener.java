package ir.dbot.receipts;

import android.app.Notification;
import android.os.Bundle;
import android.service.notification.NotificationListenerService;
import android.service.notification.StatusBarNotification;
import java.time.ZoneId;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import org.json.JSONObject;
import org.json.JSONArray;

public final class DepositListener extends NotificationListenerService {
    private final ExecutorService background = Executors.newSingleThreadExecutor();

    @Override public void onNotificationPosted(StatusBarNotification posted) {
        if (posted != null) background.execute(new Runnable() {
            @Override public void run() { capture(posted); }
        });
    }

    private void capture(StatusBarNotification posted) {
        try {
            SecureStore store = new SecureStore(this);
            if ((posted.getNotification().flags & Notification.FLAG_GROUP_SUMMARY) != 0) return;
            Bundle extras = posted.getNotification().extras;
            CharSequence rawTitle = extras.getCharSequence(Notification.EXTRA_TITLE);
            if (rawTitle == null) return;
            String title = rawTitle.toString();
            CharSequence text = extras.getCharSequence(Notification.EXTRA_BIG_TEXT);
            if (text == null) text = extras.getCharSequence(Notification.EXTRA_TEXT);
            if (text == null) return;
            JSONArray profiles = store.profiles();
            JSONObject selected = null, selectedEvent = null;
            for (int i = 0; i < profiles.length(); i++) {
                JSONObject session = profiles.getJSONObject(i);
                if (!"device".equals(session.optString("role"))) continue;
                JSONObject account = session.getJSONObject("account");
                String pkg = posted.getPackageName();
                if (account.has("bank_id")) {
                    if (BankSetup.waiting(session.getString("_id"))) {
                        BankSetup.observe(this,session,pkg,title,text.toString(),posted.getPostTime());
                        continue;
                    }
                    JSONObject result=BankSetup.match(this,session,pkg,title,text.toString());
                    if (result==null) continue;
                    if (selected!=null) return;
                    selected=session;
                    selectedEvent=result;
                    continue;
                }
                boolean primary = pkg.equals(account.optString("package")) && title.equals(account.optString("title"));
                boolean sms = pkg.equals(account.optString("sms_package")) && title.equals(account.optString("sms_title"));
                if (primary == sms) continue; // unmatched or ambiguous source
                String kind = sms ? "bank_sms" : account.optString("source_kind", "bank_notification");
                if (!kind.matches("bank_notification|bank_sms")) continue;
                JSONObject event = NotificationParser.parse(pkg, text.toString(), account.getString("suffix"),
                    ZoneId.of(session.getString("timezone")));
                if (event == null) continue;
                // Even if profiles were restored from a stale or mixed setup,
                // never fan out one notification to multiple project credentials.
                if (selected != null) return;
                selected = session;
                selectedEvent = session.has("project") ? event.put("source_kind", kind).put("source_title", title) : event;
            }
            if (selected != null && store.append(selectedEvent, selected.getString("_id"), selected.getString("token")))
                UploadJob.schedule(this);
        } catch (Exception ignored) {
            // Nothing from a notification or credential is written to logcat.
        }
    }

    @Override public void onDestroy() {
        background.shutdownNow();
        super.onDestroy();
    }
}
