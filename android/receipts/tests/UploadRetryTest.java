package ir.dbot.receipts;

import java.lang.reflect.Method;
import java.io.IOException;
import org.json.JSONArray;
import org.json.JSONObject;

// JVM test. Compile separately with UploadJob.java, android.jar and org.json.
// No Android, network, SMS or keystore access.
public final class UploadRetryTest {
    public static void main(String[] args) throws Exception {
        Method flush = UploadJob.class.getDeclaredMethod("flushProfile", SecureStore.class, JSONObject.class);
        flush.setAccessible(true);
        SecureStore store = new SecureStore();
        JSONObject first = store.profile("bot"), second = store.profile("shop");
        for (int failure : new int[]{0, 200, 429, 503}) {
            Server.result = failure;
            assert Boolean.TRUE.equals(flush.invoke(null, store, first));
            assert store.queue("bot").length() == 1;
        }
        Server.result = 401;
        assert Boolean.FALSE.equals(flush.invoke(null, store, first));
        assert store.queue("bot").length() == 1;
        Server.result = 201;
        assert Boolean.FALSE.equals(flush.invoke(null, store, second));
        assert store.queue("shop").length() == 0 && store.queue("bot").length() == 1;
        assert Boolean.FALSE.equals(flush.invoke(null, store, first));
        assert store.queue("bot").length() == 0;
        assert Server.calls == 7;
        System.out.println("PASS: offline, unconfirmed 2xx, rate limit, outage, authorization and isolated retry");
    }
}

final class SecureStore {
    private final JSONArray bot = event("bot"), shop = event("shop");
    SecureStore() {}
    SecureStore(android.content.Context unused) {}
    JSONArray profiles() { throw new AssertionError(); }
    JSONObject profile(String id) { return new JSONObject().put("_id",id).put("host",id).put("token",id); }
    private static JSONArray event(String id) {
        return new JSONArray().put(new JSONObject().put("event_id",id+"-event"));
    }
    JSONArray queue(String id) { return id.equals("bot") ? bot : shop; }
    void acknowledge(String id, String token, String event, String reason) {
        assert id.equals(token) && event.equals(id+"-event") && reason.isEmpty();
        queue(id).remove(0);
    }
    void syncNotice(String id,String token,String text) {}
}
final class BankAccess {
    static String receiverPath(JSONObject session,String path) { return path; }
}
final class Server {
    static int result, calls;
    static final class Error extends Exception {
        int status;
        String licenseMessage = "";
        Error(int code) { status = code; }
    }
    static JSONObject send(String host,String token,String method,String path,JSONObject event) throws Error, IOException {
        calls++;
        assert token.equals(host) && method.equals("POST") && path.equals("/signals");
        assert event.getString("event_id").equals(host+"-event");
        if (result == 0) throw new IOException();
        if (result == 200) return new JSONObject();
        if (result == 201) return new JSONObject().put("accepted",true).put("new",false);
        throw new Error(result);
    }
}
