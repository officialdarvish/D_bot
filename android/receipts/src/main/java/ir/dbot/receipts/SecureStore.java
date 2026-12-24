package ir.dbot.receipts;

import android.content.Context;
import android.content.SharedPreferences;
import android.security.keystore.KeyGenParameterSpec;
import android.security.keystore.KeyProperties;
import android.util.Base64;
import org.json.JSONArray;
import org.json.JSONObject;
import java.nio.charset.StandardCharsets;
import java.security.KeyStore;
import javax.crypto.Cipher;
import javax.crypto.KeyGenerator;
import javax.crypto.SecretKey;
import javax.crypto.spec.GCMParameterSpec;

final class SecureStore {
    private static final String KEY = "dbot-receipts-test";
    private static final Object LOCK = new Object();
    private final SharedPreferences preferences;

    SecureStore(Context context) {
        preferences = context.getApplicationContext().getSharedPreferences("receipt_lab", Context.MODE_PRIVATE);
    }

    private static SecretKey key() throws Exception {
        KeyStore store = KeyStore.getInstance("AndroidKeyStore");
        store.load(null);
        if (!store.containsAlias(KEY)) {
            KeyGenerator generator = KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES, "AndroidKeyStore");
            generator.init(new KeyGenParameterSpec.Builder(KEY, KeyProperties.PURPOSE_ENCRYPT | KeyProperties.PURPOSE_DECRYPT)
                .setBlockModes(KeyProperties.BLOCK_MODE_GCM).setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE)
                .setKeySize(256).build());
            return generator.generateKey();
        }
        return (SecretKey) store.getKey(KEY, null);
    }

    private String seal(String name, String value) throws Exception {
        Cipher cipher = Cipher.getInstance("AES/GCM/NoPadding");
        cipher.init(Cipher.ENCRYPT_MODE, key());
        cipher.updateAAD(name.getBytes(StandardCharsets.UTF_8));
        return Base64.encodeToString(cipher.getIV(), Base64.NO_WRAP) + "."
            + Base64.encodeToString(cipher.doFinal(value.getBytes(StandardCharsets.UTF_8)), Base64.NO_WRAP);
    }

    private String read(String name, String fallback) throws Exception {
        String stored = preferences.getString(name, null);
        if (stored == null) return fallback;
        String[] parts = stored.split("\\.", 2);
        Cipher cipher = Cipher.getInstance("AES/GCM/NoPadding");
        cipher.init(Cipher.DECRYPT_MODE, key(), new GCMParameterSpec(128, Base64.decode(parts[0], Base64.NO_WRAP)));
        cipher.updateAAD(name.getBytes(StandardCharsets.UTF_8));
        return new String(cipher.doFinal(Base64.decode(parts[1], Base64.NO_WRAP)), StandardCharsets.UTF_8);
    }

    private void save(String name, String value) throws Exception {
        if (!preferences.edit().putString(name, seal(name, value)).commit()) throw new IllegalStateException("write failed");
    }

    // Atomic encrypted profile collection. The old single-session queue migrates
    // once, keeping the original host and token; no event ever changes owner.
    private JSONObject state() throws Exception {
        String stored = read("profiles_v2", "");
        if (!stored.isEmpty()) return new JSONObject(stored);
        JSONArray profiles = new JSONArray();
        JSONObject old = new JSONObject(read("session", "{}"));
        String active = "";
        if (old.has("token")) {
            active = java.util.UUID.randomUUID().toString();
            old.put("_id", active).put("_queue", new JSONArray(read("queue", "[]")))
                .put("_warning", read("queue_error", "")).put("_sync", read("sync_notice", ""));
            profiles.put(old);
        }
        JSONObject next = new JSONObject().put("active", active).put("profiles", profiles);
        save("profiles_v2", next.toString());
        preferences.edit().remove("session").remove("queue").remove("queue_error").remove("sync_notice").commit();
        return next;
    }

    private JSONObject find(JSONObject state, String id) throws Exception {
        JSONArray profiles = state.getJSONArray("profiles");
        for (int i = 0; i < profiles.length(); i++) {
            JSONObject profile = profiles.getJSONObject(i);
            if (id.equals(profile.optString("_id"))) return profile;
        }
        return new JSONObject();
    }

    private void saveState(JSONObject state) throws Exception { save("profiles_v2", state.toString()); }

    JSONObject session() throws Exception {
        synchronized (LOCK) {
            JSONObject state = state();
            return find(state, state.optString("active"));
        }
    }

    JSONArray profiles() throws Exception {
        synchronized (LOCK) { return state().getJSONArray("profiles"); }
    }

    JSONObject profile(String id) throws Exception {
        synchronized (LOCK) { return find(state(), id); }
    }

    void select(String id) throws Exception {
        synchronized (LOCK) {
            JSONObject state = state();
            if (!find(state, id).has("token")) throw new IllegalArgumentException("Invalid profile");
            state.put("active", id);
            saveState(state);
        }
    }

    void updateSources(String id, JSONArray sources) throws Exception {
        synchronized (LOCK) {
            JSONObject state=state();
            JSONObject profile=find(state,id);
            profile.getJSONObject("account").put("sources",sources);
            saveState(state);
        }
    }

    void connect(JSONObject details, String host) throws Exception {
        synchronized (LOCK) {
            JSONObject state = state();
            JSONArray profiles = state.getJSONArray("profiles");
            if (profiles.length() >= 20 || !details.optString("token").matches("[A-Za-z0-9_-]{43}")
                || !details.optString("role").matches("review|device")) throw new IllegalArgumentException("Invalid profile");
            JSONObject account = details.optJSONObject("account");
            boolean device = "device".equals(details.optString("role"));
            if (device && (account == null || !account.optString("suffix").matches("[0-9]{4}")))
                throw new IllegalArgumentException("Invalid account");
            for (int i = 0; i < profiles.length(); i++) {
                JSONObject previous = profiles.getJSONObject(i);
                boolean sameHost = host.equals(previous.optString("host"));
                if (!device && sameHost && "review".equals(previous.optString("role")))
                    throw new IllegalStateException("Review connection already exists");
                JSONObject existing = previous.optJSONObject("account");
                if (!device || existing == null || !"device".equals(previous.optString("role"))) continue;
                if (account.getString("suffix").equals(existing.optString("suffix"))) {
                    if (BankParser.conflicts(host,details.optString("project","dbot"),account,
                            previous.optString("host"),previous.optString("project","dbot"),existing))
                        throw new IllegalStateException("A destination suffix already belongs to another project or card");
                    if (account.has("bank_id") || existing.has("bank_id") || account.optString("source_kind", "bank_notification").equals(existing.optString("source_kind", "bank_notification"))
                        || !account.optString("sms_package").isEmpty() || !existing.optString("sms_package").isEmpty())
                        throw new IllegalStateException("Notification source already connected");
                }
            }
            String id = java.util.UUID.randomUUID().toString();
            details.put("host", host).put("_id", id).put("_queue", new JSONArray())
                .put("_warning", "").put("_sync", "");
            profiles.put(details);
            state.put("active", id);
            saveState(state);
        }
    }

    JSONArray queue() throws Exception { return queue(session().optString("_id")); }
    JSONArray queue(String profileId) throws Exception {
        synchronized (LOCK) {
            JSONArray queue = profile(profileId).optJSONArray("_queue");
            return queue == null ? new JSONArray() : queue;
        }
    }

    boolean append(JSONObject item, String profileId, String expectedToken) throws Exception {
        synchronized (LOCK) {
            JSONObject state = state();
            JSONObject profile = find(state, profileId);
            if (!expectedToken.equals(profile.optString("token")) || expectedToken.isEmpty()) return false;
            JSONArray items = profile.getJSONArray("_queue");
            if (items.length() >= 500) {
                profile.put("_warning", "full");
                saveState(state);
                return false;
            }
            items.put(item);
            saveState(state);
            return true;
        }
    }

    void acknowledge(String profileId, String expectedToken, String key, String failure) throws Exception {
        synchronized (LOCK) {
            JSONObject state = state();
            JSONObject profile = find(state, profileId);
            if (!expectedToken.equals(profile.optString("token")) || expectedToken.isEmpty()) return;
            JSONArray items = profile.getJSONArray("_queue");
            JSONArray next = new JSONArray();
            for (int i = 0; i < items.length(); i++) {
                JSONObject item = items.getJSONObject(i);
                if (!item.optString("event_id").equals(key)) next.put(item);
            }
            profile.put("_queue", next);
            if (!failure.isEmpty()) profile.put("_warning", failure);
            saveState(state);
        }
    }

    void syncNotice(String profileId, String expectedToken, String text) throws Exception {
        synchronized (LOCK) {
            JSONObject state = state();
            JSONObject profile = find(state, profileId);
            if (expectedToken.equals(profile.optString("token")) && !expectedToken.isEmpty()
                    && !text.equals(profile.optString("_sync"))) {
                profile.put("_sync", text);
                saveState(state);
            }
        }
    }

    String syncNotice() throws Exception { return session().optString("_sync"); }
    String warning() throws Exception { return session().optString("_warning"); }

    void disconnect(String profileId) throws Exception {
        synchronized (LOCK) {
            JSONObject state = state();
            JSONArray profiles = state.getJSONArray("profiles");
            JSONArray next = new JSONArray();
            for (int i = 0; i < profiles.length(); i++) {
                JSONObject profile = profiles.getJSONObject(i);
                if (!profileId.equals(profile.optString("_id"))) next.put(profile);
            }
            state.put("profiles", next);
            if (profileId.equals(state.optString("active")))
                state.put("active", next.length() == 0 ? "" : next.getJSONObject(0).getString("_id"));
            saveState(state);
        }
    }
}
