package ir.dbot.receipts;

import android.app.Notification;
import android.os.Bundle;
import android.service.notification.NotificationListenerService;
import android.service.notification.StatusBarNotification;
import java.time.ZoneId;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import org.json.JSONObject;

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
            JSONObject session = store.session();
            if (!"device".equals(session.optString("role"))) return;
            JSONObject account = session.getJSONObject("account");
            if (!account.getString("package").equals(posted.getPackageName())
                || (posted.getNotification().flags & Notification.FLAG_GROUP_SUMMARY) != 0) return;
            Bundle extras = posted.getNotification().extras;
            CharSequence title = extras.getCharSequence(Notification.EXTRA_TITLE);
            if (title == null || !account.getString("title").equals(title.toString().trim())) return;
            CharSequence text = extras.getCharSequence(Notification.EXTRA_BIG_TEXT);
            if (text == null) text = extras.getCharSequence(Notification.EXTRA_TEXT);
            if (text == null) return;
            JSONObject event = NotificationParser.parse(posted.getPackageName(), text.toString(),
                account.getString("suffix"), ZoneId.of(session.getString("timezone")));
            if (event != null && store.append(event, session.getString("token"))) UploadJob.schedule(this);
        } catch (Exception ignored) {
            // Nothing from a notification or credential is written to logcat.
        }
    }

    @Override public void onDestroy() {
        background.shutdownNow();
        super.onDestroy();
    }
}
