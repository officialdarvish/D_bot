package ir.dbot.receipts;

import android.content.Context;
import android.content.pm.*;
import android.os.Build;
import android.os.SystemClock;
import android.provider.Telephony;
import java.security.MessageDigest;
import java.time.ZoneId;
import java.util.UUID;
import org.json.*;

/** One foreground, five-minute sample. No notification text in preferences, bridge or network. */
final class BankSetup {
    private static volatile boolean visible;
    private static String profile="", kind="";
    private static long until, started;
    private static JSONObject sample;

    static synchronized void foreground(boolean active) {
        visible=active;
        if (!active) clear();
    }
    static synchronized void clear() { profile=""; sample=null; until=0; }
    static synchronized boolean waiting(String id) {
        if (!visible) return false;
        if (SystemClock.elapsedRealtime()>=until) clear();
        return visible && !profile.isEmpty() && profile.equals(id);
    }
    static synchronized boolean waitingSms(String id) { return waiting(id) && "direct_sms".equals(kind); }
    static synchronized JSONObject begin(JSONObject session,String type) throws Exception {
        if (!visible || !type.matches("direct_sms|bank_sms|bank_notification")) throw new Server.Error(422);
        clear();
        profile=session.getString("_id");
        kind=type;
        started=System.currentTimeMillis();
        until=SystemClock.elapsedRealtime()+300000;
        return status(profile);
    }
    static synchronized JSONObject status(String id) throws Exception {
        boolean active=waiting(id);
        return new JSONObject().put("waiting",active).put("sample",active ? sample : null);
    }

    static final String DIRECT="android.telephony.sms";
    static String cert(Context ctx,String pkg) {
        if (DIRECT.equals(pkg)) return "";
        try {
            PackageManager pm=ctx.getPackageManager();
            Signature[] signatures;
            if (Build.VERSION.SDK_INT>=28) {
                SigningInfo signing=pm.getPackageInfo(pkg,PackageManager.GET_SIGNING_CERTIFICATES).signingInfo;
                signatures=signing.getApkContentsSigners();
            } else signatures=pm.getPackageInfo(pkg,PackageManager.GET_SIGNATURES).signatures;
            if (signatures.length!=1) return "";
            byte[] hash=MessageDigest.getInstance("SHA-256").digest(signatures[0].toByteArray());
            StringBuilder out=new StringBuilder();
            for(byte b:hash) out.append(String.format(java.util.Locale.ROOT,"%02x",b&255));
            return out.toString();
        } catch(Exception unavailable) { return ""; }
    }

    private static boolean contains(JSONArray values,String value) {
        if(values!=null) for(int i=0;i<values.length();i++) if(value.equals(values.optString(i))) return true;
        return false;
    }

    static synchronized void observe(Context ctx,JSONObject session,String pkg,String title,String body,long posted) throws Exception {
        if (!waiting(session.getString("_id")) || sample!=null || posted<started) return;
        JSONObject a=session.getJSONObject("account");
        if (!title.matches("[+\\p{L}\\p{N}_ .()‌-]{1,64}") || !title.matches(".*[\\p{L}\\p{N}].*")
            || title.matches("(?i).*(رمز|ورود|تایید|تأیید|otp|password|https?|تومان|ریال|مبلغ|مانده|balance|passcode|verification|\\p{N}{13}).*")
            || !BankParser.candidate(a.getString("bank_id"),body)) return;
        if (DIRECT.equals(pkg)!=kind.equals("direct_sms")) return;
        if (!DIRECT.equals(pkg)) {
            String sms=Telephony.Sms.getDefaultSmsPackage(ctx);
            if (sms!=null && pkg.equals(sms)!=kind.equals("bank_sms")) return;
            if (kind.equals("bank_sms") && sms==null) return;
        }
        JSONObject parsed=NotificationParser.parse(pkg,body,a.getString("suffix"),ZoneId.of(session.getString("timezone")));
        sample=new JSONObject().put("id",UUID.randomUUID().toString()).put("source_kind",DIRECT.equals(pkg)?"bank_sms":kind)
            .put("app_package",pkg).put("notification_title",title).put("signing_cert",cert(ctx,pkg))
            .put("reported",contains(a.optJSONArray("candidates"),BankParser.senderHint(title))||contains(a.optJSONArray("candidate_packages"),pkg))
            .put("complete",parsed!=null && parsed.has("reference"));
        if(parsed!=null) sample.put("amount_irt",parsed.getLong("amount_irt")).put("time",parsed.getString("transaction_at"));
    }
    static synchronized JSONObject approved(JSONObject session,JSONObject args) throws Exception {
        if(!waiting(session.getString("_id")) || sample==null || !args.optBoolean("confirmed")
            || !sample.getString("id").equals(args.optString("sample_id"))) throw new Server.Error(409);
        JSONObject request=new JSONObject().put("action","add").put("confirmed",true).put("sample_complete",sample.getBoolean("complete"));
        for(String key:new String[]{"source_kind","app_package","notification_title","signing_cert"})
            request.put(key,sample.getString(key));
        return request;
    }
    static JSONObject sync(SecureStore store,JSONObject session,JSONObject args,String method) throws Exception {
        JSONObject account=session.getJSONObject("account");
        String id=session.getString("_id");
        if(!"device".equals(session.optString("role")) || !BankParser.known(account.optString("bank_id")))
            throw new Server.Error(403);
        if(method.equals("learn")) return begin(session,args.optString("kind"));
        if(method.equals("sample")) return status(id);
        if(method.equals("cancelLearn")) { clear(); return new JSONObject(); }
        JSONObject change=null;
        if(method.equals("confirmSource")) change=approved(session,args);
        if(method.equals("removeSource")) change=new JSONObject().put("action","remove").put("source_id",args.getString("source_id"));
        if(change!=null) change.put("bank_id",account.getString("bank_id")).put("registry_version",account.getInt("registry_version"));
        JSONObject reply=Server.send(session.getString("host"),session.getString("token"),
            change==null?"GET":"POST",BankAccess.receiverPath(session,"/bank-sources"),change);
        if(!reply.getString("bank_id").equals(account.getString("bank_id")) || reply.getInt("registry_version")!=1)
            throw new Server.Error(409);
        store.updateSources(id,reply.getJSONArray("sources"));
        if(change!=null) clear();
        return reply;
    }

    static JSONObject match(Context ctx,JSONObject session,String pkg,String title,String body) throws Exception {
        JSONObject account=session.getJSONObject("account");
        JSONArray sources=account.optJSONArray("sources");
        if(sources==null) return null;
        long now=System.currentTimeMillis()/1000;
        JSONObject found=null;
        for(int i=0;i<sources.length();i++) {
            JSONObject row=sources.getJSONObject(i);
            if(DIRECT.equals(pkg) && !"bank_sms".equals(row.optString("source_kind"))) continue;
            if(!pkg.equals(row.optString("app_package")) || !title.equals(row.optString("notification_title"))
                || !account.getString("bank_id").equals(row.optString("bank_id")) || row.optInt("registry_version")!=1
                || !"manual_only".equals(row.optString("approval_status")) || now>=row.optLong("valid_until") || !cert(ctx,pkg).equals(row.optString("signing_cert"))) continue;
            if(found!=null) return null;
            found=row;
        }
        if(found==null) return null;
        if(!DIRECT.equals(pkg)) {
            String sms=Telephony.Sms.getDefaultSmsPackage(ctx);
            if ("bank_sms".equals(found.getString("source_kind")) != pkg.equals(sms)) return null;
        }
        JSONObject event=BankParser.event(account.getString("bank_id"),pkg,body,account.getString("suffix"),
                ZoneId.of(session.getString("timezone")));
        return event==null ? null : event.put("source_kind",found.getString("source_kind")).put("source_title",title)
                .put("signing_cert",found.getString("signing_cert"));
    }
}
