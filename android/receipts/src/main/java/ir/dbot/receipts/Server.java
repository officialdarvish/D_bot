package ir.dbot.receipts;

import org.json.JSONObject;
import android.util.Base64;
import java.io.ByteArrayOutputStream;
import java.io.InputStream;
import java.net.URI;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import javax.net.ssl.HttpsURLConnection;

final class Server {
    static final class Error extends Exception {
        final int status;
        final String licenseMessage;
        boolean duplicate;
        Error(int status) { this(status, null); }
        Error(int status, String reason) {
            this.status = status;
            // Do not display or store free-form responses from the network.
            switch (reason == null ? "" : reason) {
                case "revoked": licenseMessage = "لایسنس اپ رسید باطل شده است."; break;
                case "suspended": licenseMessage = "لایسنس اپ رسید معلق است."; break;
                case "expired": licenseMessage = "لایسنس اپ رسید منقضی شده است."; break;
                case "unused": case "unconfigured": licenseMessage = "لایسنس را در پنل فعال کنید."; break;
                case "binding_mismatch": case "invalid_panel_url":
                    licenseMessage = "دامنه، سرور یا ربات با لایسنس مطابقت ندارد."; break;
                case "signature_invalid": case "signature_replayed":
                    licenseMessage = "اعتبار نصب تأیید نشد. کلید و ساعت سرور را بررسی کنید."; break;
                case "rate_limited": case "unavailable": case "telegram_unavailable":
                    licenseMessage = "بررسی لایسنس موقتاً ممکن نیست. کمی بعد دوباره تلاش کنید."; break;
                default: licenseMessage = "";
            }
        }
    }

    static String serverOrigin(String value) throws Exception {
        URI url = new URI(value.trim());
        String path = url.getPath();
        if (!"https".equals(url.getScheme()) || url.getHost() == null || url.getUserInfo() != null
            || url.getRawQuery() != null || url.getFragment() != null || !(path.isEmpty() || "/".equals(path))) {
            throw new IllegalArgumentException("HTTPS origin required");
        }
        return new URI("https", null, url.getHost(), url.getPort(), null, null, null).toASCIIString();
    }

    static final class PanelToken {
        final String origin;
        final String secret;

        PanelToken(String encoded) throws Exception {
            if (encoded.startsWith("https://")) {
                URI link = new URI(encoded);
                if (!"/api/receipts/v1/pair".equals(link.getRawPath()) || link.getRawQuery() != null
                    || link.getRawFragment() == null || !link.getRawFragment().matches("[A-Za-z0-9_-]{32}"))
                    throw new IllegalArgumentException("Invalid licence link");
                origin = serverOrigin("https://" + link.getRawAuthority());
                secret = link.getRawFragment();
                return;
            }
            String[] parts = encoded.trim().split("\\.", -1);
            if (parts.length != 3 || !"dbot1".equals(parts[0])
                || !parts[1].matches("[A-Za-z0-9_-]{1,360}") || !parts[2].matches("[A-Za-z0-9_-]{32}")) {
                throw new IllegalArgumentException("Invalid panel token");
            }
            byte[] decoded = Base64.decode(parts[1], Base64.URL_SAFE | Base64.NO_WRAP | Base64.NO_PADDING);
            if (!Base64.encodeToString(decoded, Base64.URL_SAFE | Base64.NO_WRAP | Base64.NO_PADDING).equals(parts[1])) {
                throw new IllegalArgumentException("Invalid panel origin");
            }
            origin = serverOrigin(new String(decoded, StandardCharsets.US_ASCII));
            secret = parts[2];
        }
    }

    static JSONObject send(String host, String token, String method, String path, JSONObject body) throws Exception {
        boolean image = path.endsWith("/image");
        URL url = new URL(serverOrigin(host) + "/api/receipts/v1" + path);
        HttpsURLConnection connection = (HttpsURLConnection) url.openConnection();
        try {
            connection.setInstanceFollowRedirects(false);
            connection.setUseCaches(false);
            connection.setConnectTimeout(8000);
            connection.setReadTimeout(18000);
            connection.setRequestMethod(method);
            connection.setRequestProperty("Accept", image ? "image/jpeg" : "application/json");
            if (!token.isEmpty()) connection.setRequestProperty("Authorization", "Bearer " + token);
            byte[] payload = body == null ? new byte[0] : body.toString().getBytes(StandardCharsets.UTF_8);
            DeviceProof.sign(connection, host, token.isEmpty() ? body.getString("code") : token, method, path, payload);
            if (body != null) {
                connection.setRequestProperty("Content-Type", "application/json");
                connection.setFixedLengthStreamingMode(payload.length);
                connection.setDoOutput(true);
                try (java.io.OutputStream stream = connection.getOutputStream()) { stream.write(payload); }
            }
            int status = connection.getResponseCode();
            if (status != 200) {
                Error failure = new Error(status, connection.getHeaderField("X-Receipt-License"));
                failure.duplicate = status == 409 && "duplicate".equals(connection.getHeaderField("X-Receipt-Conflict"));
                throw failure;
            }
            if (image && !"image/jpeg".equalsIgnoreCase(connection.getContentType())) throw new Error(422);
            try (InputStream stream = connection.getInputStream()) {
                ByteArrayOutputStream out = new ByteArrayOutputStream();
                byte[] buffer = new byte[8192];
                int limit = image ? 6 * 1024 * 1024 : 512 * 1024;
                for (int n; (n = stream.read(buffer)) != -1;) {
                    if (out.size() + n > limit) throw new Error(413);
                    out.write(buffer, 0, n);
                }
                if (image) return new JSONObject().put("image", "data:image/jpeg;base64," + Base64.encodeToString(out.toByteArray(), Base64.NO_WRAP));
                return new JSONObject(new String(out.toByteArray(), StandardCharsets.UTF_8));
            }
        } finally {
            connection.disconnect();
        }
    }
}
