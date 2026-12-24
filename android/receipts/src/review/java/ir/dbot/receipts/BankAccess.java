package ir.dbot.receipts;

import org.json.JSONObject;

/** Panel review only. No local collection, source registration or signal uploads. */
final class BankAccess {
    static final boolean ENABLED=false;
    static boolean known(String bank) { return false; }
    static boolean conflicts(String host,String project,JSONObject card,String otherHost,String otherProject,JSONObject other) {
        return true;
    }
    static void foreground(boolean active) {}
    static void clear() {}
    static void schedule(android.content.Context app) {}
    static JSONObject permissions(MainActivity app) { return new JSONObject(); }
    static JSONObject request(MainActivity app, SecureStore store, JSONObject session, JSONObject arg, String method) throws Exception {
        throw new Server.Error(403);
    }
}
