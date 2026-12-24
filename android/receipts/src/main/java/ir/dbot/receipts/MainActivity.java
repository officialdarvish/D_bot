package ir.dbot.receipts;

import android.app.Activity;
import android.content.Intent;
import android.graphics.Color;
import android.net.Uri;
import android.os.Bundle;
import android.provider.Settings;
import android.view.WindowManager;
import android.webkit.JavascriptInterface;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceRequest;
import android.webkit.WebResourceResponse;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import java.io.IOException;
import org.json.JSONObject;
import org.json.JSONArray;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

public final class MainActivity extends Activity {
    private WebView view;
    private SecureStore store;
    private final ExecutorService updates = Executors.newSingleThreadExecutor();
    private final ExecutorService requests = Executors.newSingleThreadExecutor();
    private static final String ASSET_ORIGIN = "https://appassets.androidplatform.net";
    private static final String PAGE = ASSET_ORIGIN + "/index.html";

    @Override public void onCreate(Bundle state) {
        super.onCreate(state);
        view = new WebView(this);
        store = new SecureStore(this);
        getWindow().setStatusBarColor(Color.rgb(3, 14, 31));
        getWindow().setNavigationBarColor(Color.rgb(3, 14, 31));
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_SECURE);
        view.setBackgroundColor(Color.rgb(3, 14, 31));
        WebSettings settings = view.getSettings();
        settings.setJavaScriptEnabled(true);
        settings.setDomStorageEnabled(false);
        settings.setAllowFileAccess(false);
        settings.setAllowContentAccess(false);
        settings.setMixedContentMode(WebSettings.MIXED_CONTENT_NEVER_ALLOW);
        settings.setTextZoom(Math.round(100 * getResources().getConfiguration().fontScale));
        view.setWebChromeClient(new WebChromeClient());
        view.setWebViewClient(new WebViewClient() {
            @Override public boolean shouldOverrideUrlLoading(WebView web, WebResourceRequest request) {
                return !PAGE.equals(request.getUrl().toString());
            }

            @Override public WebResourceResponse shouldInterceptRequest(WebView web, WebResourceRequest request) {
                String url = request.getUrl().toString();
                if (url.startsWith(ASSET_ORIGIN + "/")) {
                    String name = url.substring(ASSET_ORIGIN.length() + 1);
                    String mime;
                    switch (name) {
                        case "index.html": mime = "text/html"; break;
                        case "app.js": mime = "application/javascript"; break;
                        case "banks.css": mime = "text/css"; break;
                        case "card.svg": mime = "image/svg+xml"; break;
                        case "islands.css": mime = "text/css"; break;
                        case "Vazirmatn-Regular.woff2":
                        case "Vazirmatn-Bold.woff2": mime = "font/woff2"; break;
                        default: return new WebResourceResponse("text/plain", "UTF-8", null);
                    }
                    try {
                        return new WebResourceResponse(mime, name.endsWith(".woff2") ? null : "UTF-8",
                            getAssets().open(name));
                    } catch (IOException ignored) {
                        return new WebResourceResponse("text/plain", "UTF-8", null);
                    }
                }
                return new WebResourceResponse("text/plain", "UTF-8", null);
            }
        });
        view.addJavascriptInterface(new Bridge(), "ReceiptNative");
        setContentView(view);
        view.loadUrl(PAGE);
        if (!isPreview()) { UploadJob.schedule(this); HeartbeatJob.schedule(this); }
    }

    private boolean isPreview() {
        return "ir.dbot.receipts.preview".equals(getPackageName());
    }

    @Override protected void onResume() { super.onResume(); BankSetup.foreground(true); }
    @Override protected void onPause() { BankSetup.foreground(false); super.onPause(); }

    @Override protected void onDestroy() {
        updates.shutdownNow();
        requests.shutdownNow();
        view.removeJavascriptInterface("ReceiptNative");
        view.destroy();
        super.onDestroy();
    }

    @Override public void onBackPressed() {
        view.evaluateJavascript("window.backFromAndroid()", null);
    }

    private final class Bridge {
        @JavascriptInterface public void call(int id, String method, String serialized) {
            ("changes".equals(method) ? updates : requests).execute(new Runnable() {
                @Override public void run() {
                    String payload = JSONObject.quote(callSafely(method, serialized).toString());
                    evaluateWhenActive("window.nativeDone(" + id + "," + payload + ")");
                }
            });
        }
    }

    private JSONObject callSafely(String method, String serialized) {
        try {
            return new JSONObject().put("value", request(method, new JSONObject(serialized)));
        } catch (Server.Error e) {
            if (e.duplicate) return error(409, "این رسید در سفارش دیگری هم ثبت شده است. گردش حساب را بررسی کنید.");
            if (!e.licenseMessage.isEmpty()) return error(e.status, e.licenseMessage);
            return error(e.status, e.status == 401 ? "توکن یا اعتبار اتصال نامعتبر یا منقضی است."
                : e.status == 403 ? "اجازهٔ این عملیات را ندارید."
                : e.status == 404 ? "داده یا API مدیریت رسید در دسترس نیست."
                : e.status == 409 ? "وضعیت یا مبلغ رسید تغییر کرده است. جزئیات را دوباره باز کنید."
                : e.status == 503 ? "سرویس موقتاً در دسترس نیست. کمی بعد دوباره تلاش کنید."
                : "درخواست پذیرفته نشد.");
        } catch (IllegalArgumentException e) {
            return error(422, "توکن یا دادهٔ واردشده معتبر نیست.");
        } catch (IllegalStateException e) {
            return error(409, "این کارت یا نوع اتصال از قبل در یک پروژه متصل است. برای جلوگیری از تأیید تکراری، اتصال‌ها را بررسی کنید.");
        } catch (Exception e) {
            return error(0, "ارتباط با پنل برقرار نشد. اتصال اینترنت و در دسترس بودن پنل را بررسی کنید.");
        }
    }

    private void evaluateWhenActive(String script) {
        runOnUiThread(new Runnable() {
            @Override public void run() {
                if (!isDestroyed()) view.evaluateJavascript(script, null);
            }
        });
    }

    private void openFromUi(Intent intent) {
        runOnUiThread(new Runnable() {
            @Override public void run() {
                if (!isDestroyed()) startActivity(intent);
            }
        });
    }

    private JSONObject request(String method, JSONObject arg) throws Exception {
        if (isPreview()) {
            if ("session".equals(method)) return new JSONObject().put("preview", true);
            throw new Server.Error(403);
        }
        JSONObject session = store.session();
        String host = session.optString("host"), token = session.optString("token");
        switch (method) {
            case "session":
                JSONArray profiles = new JSONArray();
                JSONArray stored = store.profiles();
                for (int i = 0; i < stored.length(); i++) {
                    JSONObject profile = stored.getJSONObject(i);
                    JSONObject account = profile.optJSONObject("account");
                    profiles.put(new JSONObject().put("id", profile.optString("_id"))
                        .put("host", profile.optString("host")).put("project", profile.optString("project", "dbot"))
                        .put("role", profile.optString("role")).put("suffix", account == null ? "" : account.optString("suffix")));
                }
                return new JSONObject().put("connected", !token.isEmpty()).put("role", session.optString("role"))
                    .put("profile_id", session.optString("_id")).put("project", session.optString("project", "dbot"))
                    .put("host", host).put("profiles", profiles)
                    .put("account", session.optJSONObject("account")).put("queued", store.queue().length())
                    .put("syncNotice", store.syncNotice()).put("warning", store.warning()).put("live_approval", session.optBoolean("live_approval"));
            case "pair":
                Server.PanelToken panel = new Server.PanelToken(arg.getString("panel_token"));
                JSONObject pair = Server.send(panel.origin, "", "POST", "/pair", new JSONObject().put("code", panel.secret));
                store.connect(pair, panel.origin);
                if ("dbot".equals(pair.optString("project"))) HeartbeatJob.schedule(this);
                if ("device".equals(pair.optString("role"))) UploadJob.schedule(this);
                return new JSONObject().put("role", pair.getString("role"));
            case "selectProfile":
                BankSetup.clear();
                store.select(arg.getString("id"));
                return new JSONObject();
            case "disconnect":
                requireProfile(session, arg);
                BankSetup.clear();
                store.disconnect(session.optString("_id"));
                return new JSONObject();
            case "demo":
                // Keep FLAG_SECURE set when returning from demo to the pairing screen.
                return new JSONObject();
            default:
                break;
        }
        if (token.isEmpty()) throw new Server.Error(401);
        requireProfile(session, arg);
        String orderId = arg.optString("id", "");
        String encodedId = orderId.isEmpty() ? "" : safeId(orderId);
        switch (method) {
            case "learn": case "sample": case "cancelLearn": case "confirmSource": case "removeSource": case "bankSources":
                return BankSetup.sync(store, session, arg, method);
            case "notificationAccess":
                if (!"device".equals(session.optString("role"))) throw new Server.Error(403);
                openFromUi(new Intent(Settings.ACTION_NOTIFICATION_LISTENER_SETTINGS));
                return new JSONObject();
            case "retry":
                UploadJob.schedule(this);
                return new JSONObject().put("queued", store.queue().length()).put("warning", store.warning());
            case "changes":
                String cursor = arg.optString("cursor");
                if (!cursor.matches("[a-f0-9]{64}")) cursor = "";
                return Server.send(host, token, "GET", "/changes?cursor=" + cursor, null);
            case "heartbeat":
                return Server.send(host, token, "GET", "/heartbeat", null);
            case "orders":
                String query = "/orders?today=" + arg.optBoolean("today", true) + "&offset=" + arg.optInt("offset");
                String status = arg.optString("status");
                if (status.matches("confirmed|suggested|simulated|review|waiting|processing|queued|delivering") ||
                    "rejected".equals(status)) query += "&status=" + status;
                if (!encodedId.isEmpty()) query += "&order_id=" + encodedId;
                return Server.send(host, token, "GET", query, null);
            case "detail":
                return Server.send(host, token, "GET", "/orders/" + safeId(orderId), null);
            case "approve":
                return Server.send(host, token, "POST", "/orders/" + safeId(orderId) + "/approve",
                    new JSONObject().put("snapshot", arg.getString("snapshot")).put("amount", arg.getLong("amount")));
            case "reject":

                return Server.send(host, token, "POST", "/orders/" + safeId(orderId) + "/reject",
                    new JSONObject().put("snapshot", arg.getString("snapshot")).put("amount", arg.getLong("amount")));
            case "image":
                return Server.send(host, token, "GET", "/orders/" + safeId(orderId) + "/image", null);
            case "flag":
                return Server.send(host, token, "POST", "/orders/" + safeId(orderId) + "/case", new JSONObject().put("reason", arg.getString("reason")));
            case "accounts":
                return Server.send(host, token, "GET", "/accounts", null);
            case "settings":
                return Server.send(host, token, "PUT", "/accounts/" + safeId(orderId), arg.getJSONObject("settings"));
            case "bot":
                String link = arg.getString("link");
                if (!link.matches("https://t\\.me/[A-Za-z0-9_]{5,32}\\?start=rc_[A-Za-z0-9_-]{32}")) throw new IllegalArgumentException();
                openFromUi(new Intent(Intent.ACTION_VIEW, Uri.parse(link)));
                return new JSONObject();
            default:
                throw new IllegalArgumentException();
        }
    }

    private static void requireProfile(JSONObject session, JSONObject args) throws Exception {
        String active = session.optString("_id");
        if (active.isEmpty() || !active.equals(args.optString("profile_id"))) throw new Server.Error(409);
    }

    private static String safeId(String id) {
        if (!id.matches("[A-Za-z0-9_-]{1,64}")) throw new IllegalArgumentException("Invalid identifier");
        return Uri.encode(id);
    }

    private static JSONObject error(int status, String message) {
        try {
            return new JSONObject().put("status", status).put("error", message);
        } catch (org.json.JSONException impossible) {
            throw new IllegalStateException(impossible);
        }
    }
}
