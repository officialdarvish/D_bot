package ir.dbot.receipts;

import android.security.keystore.KeyGenParameterSpec;
import android.security.keystore.KeyProperties;
import android.util.Base64;
import java.nio.charset.StandardCharsets;
import java.security.*;
import java.security.spec.ECGenParameterSpec;
import java.util.UUID;
import javax.net.ssl.HttpsURLConnection;

final class DeviceProof {
    private static String hash(byte[] bytes) throws Exception {
        StringBuilder text = new StringBuilder();
        for (byte b : MessageDigest.getInstance("SHA-256").digest(bytes))
            text.append(Integer.toHexString((b & 255) + 256).substring(1));
        return text.toString();
    }

    static synchronized void sign(HttpsURLConnection connection, String host, String secret,
                                 String method, String path, byte[] payload) throws Exception {
        String alias = "dbot.device." + hash(host.getBytes(StandardCharsets.UTF_8));
        KeyStore keys = KeyStore.getInstance("AndroidKeyStore");
        keys.load(null);
        if (!keys.containsAlias(alias)) {
            KeyPairGenerator generator = KeyPairGenerator.getInstance("EC", "AndroidKeyStore");
            generator.initialize(new KeyGenParameterSpec.Builder(alias, KeyProperties.PURPOSE_SIGN)
                .setAlgorithmParameterSpec(new ECGenParameterSpec("secp256r1"))
                .setDigests(KeyProperties.DIGEST_SHA256).build());
            generator.generateKeyPair();
        }
        String stamp = Long.toString(System.currentTimeMillis() / 1000);
        String nonce = UUID.randomUUID().toString().replace("-", "");
        String message = String.join("\n", "dbot-apk-v1", method, path, stamp, nonce,
            hash(secret.getBytes(StandardCharsets.UTF_8)), hash(payload));
        Signature signature = Signature.getInstance("SHA256withECDSA");
        signature.initSign((PrivateKey) keys.getKey(alias, null));
        signature.update(message.getBytes(StandardCharsets.UTF_8));
        connection.setRequestProperty("X-Apk-Key", Base64.encodeToString(
            keys.getCertificate(alias).getPublicKey().getEncoded(), Base64.NO_WRAP));
        connection.setRequestProperty("X-Apk-Time", stamp);
        connection.setRequestProperty("X-Apk-Nonce", nonce);
        connection.setRequestProperty("X-Apk-Signature", Base64.encodeToString(signature.sign(), Base64.NO_WRAP));
    }
}
