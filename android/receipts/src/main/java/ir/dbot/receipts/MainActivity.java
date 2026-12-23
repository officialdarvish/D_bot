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
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

public final class MainActivity extends Activity {
    private WebView view;
    private SecureStore store;
    private final ExecutorService requests = Executors.newSingleThreadExecutor();
    private static final String ASSET_ORIGIN = "https://appassets.androidplatform.net";
    private static final String PAGE = ASSET_ORIGIN + "/index.html";

    @Override public void onCreate(Bundle state) {
        super.onCreate(state);
        view = new WebView(this);
        store = new SecureStore(this);
        getWindow().setStatusBarColor(Color.rgb(3, 8, 20));
        getWindow().setNavigationBarColor(Color.rgb(3, 8, 20));
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_SECURE);
        view.setBackgroundColor(Color.rgb(3, 8, 20));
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
        if (!isPreview()) UploadJob.schedule(this);
    }

    private boolean isPreview() {
        return "ir.dbot.receipts.preview".equals(getPackageName());
    }

    @Override protected void onDestroy() {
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
            requests.execute(new Runnable() {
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
                return new JSONObject().put("connected", !token.isEmpty()).put("role", session.optString("role"))
                    .put("account", session.optJSONObject("account")).put("queued", store.queue().length())
                    .put("syncNotice", store.syncNotice()).put("warning", store.warning()).put("live_approval", session.optBoolean("live_approval"));
            case "pair":
                if (!token.isEmpty()) throw new IllegalArgumentException();
                Server.PanelToken panel = new Server.PanelToken(arg.getString("panel_token"));
                JSONObject pair = Server.send(panel.origin, "", "POST", "/pair", new JSONObject().put("code", panel.secret));
                store.connect(pair, panel.origin);
                return new JSONObject().put("role", pair.getString("role"));
            case "disconnect":
                store.disconnect();
                return new JSONObject();
            case "demo":
                // Keep FLAG_SECURE set when returning from demo to the pairing screen.
                return new JSONObject();
            default:
                break;
        }
        if (token.isEmpty()) throw new Server.Error(401);
        long number = arg.optLong("id");
        switch (method) {
            case "notificationAccess":
                if (!"device".equals(session.optString("role"))) throw new Server.Error(403);
                openFromUi(new Intent(Settings.ACTION_NOTIFICATION_LISTENER_SETTINGS));
                return new JSONObject();
            case "retry":
                UploadJob.schedule(this);
                return new JSONObject().put("queued", store.queue().length()).put("warning", store.warning());
            case "orders":
                String query = "/orders?today=" + arg.optBoolean("today", true) + "&offset=" + arg.optInt("offset");
                String status = arg.optString("status");
                if (status.matches("confirmed|suggested|simulated|review|waiting|processing|queued|delivering")) query += "&status=" + status;
                if (number > 0) query += "&order_id=" + number;
                return Server.send(host, token, "GET", query, null);
            case "detail":
                return Server.send(host, token, "GET", "/orders/" + number, null);
            case "approve":
                return Server.send(host, token, "POST", "/orders/" + number + "/approve",
                    new JSONObject().put("snapshot", arg.getString("snapshot")).put("amount", arg.getLong("amount")));
            case "image":
                return Server.send(host, token, "GET", "/orders/" + number + "/image", null);
            case "flag":
                return Server.send(host, token, "POST", "/orders/" + number + "/case", new JSONObject().put("reason", arg.getString("reason")));
            case "accounts":
                return Server.send(host, token, "GET", "/accounts", null);
            case "settings":
                return Server.send(host, token, "PUT", "/accounts/" + number, arg.getJSONObject("settings"));
            case "bot":
                String link = arg.getString("link");
                if (!link.matches("https://t\\.me/[A-Za-z0-9_]{5,32}\\?start=rc_[A-Za-z0-9_-]{32}")) throw new IllegalArgumentException();
                openFromUi(new Intent(Intent.ACTION_VIEW, Uri.parse(link)));
                return new JSONObject();
            default:
                throw new IllegalArgumentException();
        }
    }

    private static JSONObject error(int status, String message) {
        try {
            return new JSONObject().put("status", status).put("error", message);
        } catch (org.json.JSONException impossible) {
            throw new IllegalStateException(impossible);
        }
    }
}
