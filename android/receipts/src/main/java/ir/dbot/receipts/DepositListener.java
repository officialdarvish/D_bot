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
            String pkg=posted.getPackageName();
            if (pkg==null || BankSetup.DIRECT.equals(pkg) || getPackageName().equals(pkg)
                || !eligible(store.profiles(),pkg,title,System.currentTimeMillis()/1000)) return;
            CharSequence text = extras.getCharSequence(Notification.EXTRA_BIG_TEXT);
            if (text == null) text = extras.getCharSequence(Notification.EXTRA_TEXT);
            if (text == null) return;

            route(this,store,pkg,title.toString(),text.toString(),posted.getPostTime());
        } catch(Exception ignored) { /* No notification or credential logs. */ }
    }

    // Pre-filter before reading the body. Routing still verifies source identity,
    // certificate, profile and ambiguity after parsing.
    static boolean eligible(JSONArray profiles,String pkg,String title,long now) throws Exception {
        for(int i=0;i<profiles.length();i++) {
            JSONObject profile=profiles.getJSONObject(i);
            if(!"device".equals(profile.optString("role"))) continue;
            JSONObject account=profile.getJSONObject("account");
            if(!account.has("bank_id")) {
                if((pkg.equals(account.optString("package")) && title.equals(account.optString("title")))
                    || (pkg.equals(account.optString("sms_package")) && title.equals(account.optString("sms_title")))) return true;
                continue;
            }
            String id=profile.getString("_id");
            if(BankSetup.waiting(id) && !BankSetup.waitingSms(id)) return true;
            JSONArray sources=account.optJSONArray("sources");
            if(sources==null) continue;
            for(int n=0;n<sources.length();n++) {
                JSONObject source=sources.getJSONObject(n);
                if(pkg.equals(source.optString("app_package")) && title.equals(source.optString("notification_title"))
                    && now<source.optLong("valid_until")) return true;
            }
        }
        return false;
    }

    static void route(android.content.Context ctx, SecureStore store, String pkg, String title,
                      String text, long postedAt) {
        try {
            if (text==null || text.length()>2000 || title==null || title.length()>100) return;
            JSONArray profiles = store.profiles();
            JSONObject selected = null, selectedEvent = null;
            for (int i = 0; i < profiles.length(); i++) {
                JSONObject session = profiles.getJSONObject(i);
                if (!"device".equals(session.optString("role"))) continue;
                JSONObject account = session.getJSONObject("account");

                if (account.has("bank_id")) {
                    if (BankSetup.waiting(session.getString("_id"))) {
                        BankSetup.observe(ctx,session,pkg,title,text,postedAt);
                        continue;
                    }
                    JSONObject result=BankSetup.match(ctx,session,pkg,title,text);
                    if (result==null) continue;
                    if (selected!=null) return;
                    selected=session;
                    selectedEvent=result;
                    continue;
                }
                if (BankSetup.DIRECT.equals(pkg)) continue;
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
                UploadJob.sendQueued(ctx,store,selected.getString("_id"));
        } catch (Exception ignored) {
            // Nothing from a notification or credential is written to logcat.
        }
    }

    @Override public void onDestroy() {
        background.shutdownNow();
        super.onDestroy();
    }
}
