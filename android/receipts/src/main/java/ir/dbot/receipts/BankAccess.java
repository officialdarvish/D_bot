package ir.dbot.receipts;

import org.json.JSONObject;
import android.app.NotificationManager;
import android.content.ComponentName;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.os.Build;
import android.provider.Settings;

/** Only bank-enabled source sets compile the local input and event upload services. */
final class BankAccess {
    static final boolean ENABLED=true;
    static boolean known(String bank) { return BankParser.known(bank); }
    static boolean conflicts(String host,String project,JSONObject card,String otherHost,String otherProject,JSONObject other) {
        return BankParser.conflicts(host,project,card,otherHost,otherProject,other);
    }
    static String receiverPath(JSONObject session,String path) throws Exception {
        if (!session.has("_parent")) return path;
        if (!path.equals("/signals") && !path.equals("/bank-sources")) throw new Server.Error(403);
        return path+"?receiver="+session.getLong("_receiver");
    }

    static void foreground(boolean active) { BankSetup.foreground(active); }
    static void clear() { BankSetup.clear(); }
    static void schedule(android.content.Context app) { UploadJob.schedule(app); }

    private static boolean supportsDirectSms(MainActivity app) {
        PackageManager pm=app.getPackageManager();
        if(!pm.hasSystemFeature(PackageManager.FEATURE_TELEPHONY)) return false;
        try {
            String[] requested=pm.getPackageInfo(app.getPackageName(),PackageManager.GET_PERMISSIONS).requestedPermissions;
            return requested!=null && java.util.Arrays.asList(requested).contains(android.Manifest.permission.RECEIVE_SMS);
        } catch(PackageManager.NameNotFoundException | SecurityException unavailable) {
            return false;
        }
    }

    static JSONObject permissions(MainActivity app) throws Exception {
        NotificationManager notifications=app.getSystemService(NotificationManager.class);
        ComponentName service=new ComponentName(app,DepositListener.class);
        boolean listener=false;
        try {
            listener=Build.VERSION.SDK_INT>=27 ? notifications.isNotificationListenerAccessGranted(service)
                : java.util.Arrays.asList(String.valueOf(Settings.Secure.getString(app.getContentResolver(),
                    "enabled_notification_listeners")).split(":")).contains(service.flattenToString());
        } catch(SecurityException ignored) { /* A restricted setting must not block session restoration. */ }
        boolean direct=supportsDirectSms(app);
        return new JSONObject().put("listener",listener)
            .put("sms",direct && app.checkSelfPermission(android.Manifest.permission.RECEIVE_SMS)==PackageManager.PERMISSION_GRANTED)
            .put("telephony",direct);
    }

    static JSONObject request(MainActivity app, SecureStore store, JSONObject session, JSONObject arg, String method) throws Exception {
        String host=session.optString("host"), token=session.optString("token");
        switch (method) {
            case "receiver":
                if (!"review".equals(session.optString("role")) || !"dbot".equals(session.optString("project")))
                    throw new Server.Error(403);
                long card=arg.getLong("card_id");
                String suffix=arg.getString("suffix"), bank=arg.getString("bank_id");
                if(!BankParser.known(bank)) throw new IllegalArgumentException();
                store.checkDestination(session.getString("_id"),card,suffix);
                JSONObject data=Server.send(host,token,"POST","/accounts/"+card+"/receiver",
                    new JSONObject().put("bank_id",bank).put("suffix",suffix));
                String profile=store.attach(session,card,suffix,bank,data);
                try { UploadJob.schedule(app); } catch(RuntimeException ignored) { /* Retry at launch. */ }
                return new JSONObject().put("local_id",profile);
            case "receiverSession":
                if(!session.has("_parent")) throw new Server.Error(403);
                return new JSONObject().put("profile_id",session.getString("_parent"))
                    .put("account",session.getJSONObject("account")).put("queued",session.getJSONArray("_queue").length())
                    .put("syncNotice",session.optString("_sync")).put("warning",session.optString("_warning"));
            case "smsAccess":
                if(!supportsDirectSms(app) || !"device".equals(session.optString("role")) || !session.getJSONObject("account").has("bank_id"))
                    throw new Server.Error(403);
                app.ask(android.Manifest.permission.RECEIVE_SMS);
                return new JSONObject();
            case "learn":
                if("direct_sms".equals(arg.optString("kind")) &&
                    (!supportsDirectSms(app) || app.checkSelfPermission(android.Manifest.permission.RECEIVE_SMS)!=PackageManager.PERMISSION_GRANTED)) throw new Server.Error(403);
                return BankSetup.sync(store, session, arg, method);
            case "sample": case "cancelLearn": case "confirmSource": case "removeSource": case "bankSources":
                return BankSetup.sync(store, session, arg, method);
            case "notificationAccess":
                if (!"device".equals(session.optString("role"))) throw new Server.Error(403);
                app.openFromUi(new Intent(Settings.ACTION_NOTIFICATION_LISTENER_SETTINGS));
                return new JSONObject();
            case "retry":
                if ("device".equals(session.optString("role"))) UploadJob.sendQueued(app,store,session.getString("_id"));
                else UploadJob.schedule(app);
                return new JSONObject().put("queued", store.queue().length()).put("warning", store.warning());
            default:
                throw new IllegalArgumentException();
        }
    }
}
