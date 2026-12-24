package ir.dbot.receipts;

import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.provider.Telephony;
import android.telephony.SmsMessage;
import org.json.JSONObject;
import org.json.JSONArray;
import java.util.concurrent.Executors;
import java.util.concurrent.ExecutorService;

/** New deliveries only. No inbox queries, contact lookup, notification or raw message storage. */
public final class BankSmsReceiver extends BroadcastReceiver {
    private static final ExecutorService HANDLER=Executors.newSingleThreadExecutor();
    private static boolean acceptsSms(SecureStore store,String sender,long time) throws Exception {
        JSONArray rows=store.profiles();
        for(int i=0;i<rows.length();i++){
            JSONObject row=rows.getJSONObject(i);
            if(!"device".equals(row.optString("role"))) continue;
            if(BankSetup.waitingSms(row.getString("_id"))) return true;
            JSONArray sources=row.getJSONObject("account").optJSONArray("sources");
            if(sources==null) continue;
            for(int n=0;n<sources.length();n++){
                JSONObject src=sources.getJSONObject(n);
                if(BankSetup.DIRECT.equals(src.optString("app_package")) && "bank_sms".equals(src.optString("source_kind"))
                    && time/1000<src.optLong("valid_until") && (sender==null || sender.equals(src.optString("notification_title"))))
                    return true;
            }
        }
        return false;
    }

    @Override public void onReceive(Context context, Intent intent) {
        if (!Telephony.Sms.Intents.SMS_RECEIVED_ACTION.equals(intent.getAction())
            || !"ir.dbot.receipts".equals(context.getPackageName())
            || context.checkSelfPermission(android.Manifest.permission.RECEIVE_SMS)
                != android.content.pm.PackageManager.PERMISSION_GRANTED) return;
        final PendingResult pending=goAsync();
        final long received=System.currentTimeMillis();
        HANDLER.execute(new Runnable(){ @Override public void run() {
            try {
                SecureStore store=new SecureStore(context);
                if (!acceptsSms(store,null,received)) return;
                SmsMessage[] parts=Telephony.Sms.Intents.getMessagesFromIntent(intent);
                if (parts==null || parts.length==0 || parts.length>32) return;
                String from=parts[0].getOriginatingAddress();
                if (from==null || from.length()>64 || !acceptsSms(store,from,received)) return;
                StringBuilder body=new StringBuilder();
                for(SmsMessage part:parts) {
                    if (part==null || !from.equals(part.getOriginatingAddress()) || part.getMessageBody()==null) return;
                    body.append(part.getMessageBody());
                    if(body.length()>2000) return;
                }
                DepositListener.route(context,store,BankSetup.DIRECT,from,body.toString(),received);
            } catch(Exception ignored) { /* Never log SMS contents. */ }
            finally { pending.finish(); }
        }});
    }
}
