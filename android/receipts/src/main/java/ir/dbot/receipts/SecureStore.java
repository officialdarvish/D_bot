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

    JSONObject session() throws Exception {
        synchronized (LOCK) { return new JSONObject(read("session", "{}")); }
    }

    void connect(JSONObject details, String host) throws Exception {
        synchronized (LOCK) {
            if (session().has("token")) throw new IllegalStateException("disconnect previous device first");
            details.put("host", host);
            save("session", details.toString());
        }
    }

    JSONArray queue() throws Exception {
        synchronized (LOCK) { return new JSONArray(read("queue", "[]")); }
    }

    boolean append(JSONObject item, String expectedToken) throws Exception {
        synchronized (LOCK) {
            if (!expectedToken.equals(session().optString("token")) || expectedToken.isEmpty()) return false;
            JSONArray items = queue();
            if (items.length() >= 500) {
                save("queue_error", "full");
                return false;
            }
            items.put(item);
            save("queue", items.toString());
            return true;
        }
    }

    void acknowledge(String key, String failure) throws Exception {
        synchronized (LOCK) {
            JSONArray items = queue();
            JSONArray next = new JSONArray();
            for (int i = 0; i < items.length(); i++) {
                JSONObject item = items.getJSONObject(i);
                if (!item.optString("event_id").equals(key)) next.put(item);
            }
            save("queue", next.toString());
            if (!failure.isEmpty()) save("queue_error", failure);
        }
    }

    void syncNotice(String expectedToken, String text) throws Exception {
        synchronized (LOCK) {
            if (expectedToken.equals(session().optString("token")) && !text.equals(syncNotice())) {
                save("sync_notice", text);
            }
        }
    }

    String syncNotice() throws Exception {
        synchronized (LOCK) { return read("sync_notice", ""); }
    }

    String warning() throws Exception {
        synchronized (LOCK) { return read("queue_error", ""); }
    }

    void disconnect() {
        synchronized (LOCK) { preferences.edit().clear().commit(); }
    }
}
