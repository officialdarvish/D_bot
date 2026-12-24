package ir.dbot.receipts;

import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.provider.Telephony;
import android.telephony.SmsMessage;
import java.util.concurrent.Executors;
import java.util.concurrent.ExecutorService;

/** New deliveries only. No inbox queries, contact lookup, notification or raw message storage. */
public final class BankSmsReceiver extends BroadcastReceiver {
    private static final ExecutorService HANDLER=Executors.newSingleThreadExecutor();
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
                if (!store.acceptsSms(null,received)) return;
                SmsMessage[] parts=Telephony.Sms.Intents.getMessagesFromIntent(intent);
                if (parts==null || parts.length==0 || parts.length>32) return;
                String from=parts[0].getOriginatingAddress();
                if (from==null || from.length()>64 || !store.acceptsSms(from,received)) return;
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
