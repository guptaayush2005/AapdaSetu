package com.apdasetu.app;

import android.Manifest;
import android.annotation.SuppressLint;
import android.content.ActivityNotFoundException;
import android.content.Context;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.graphics.Bitmap;
import android.net.ConnectivityManager;
import android.net.Network;
import android.net.NetworkCapabilities;
import android.net.NetworkRequest;
import android.net.Uri;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.view.View;
import android.webkit.CookieManager;
import android.webkit.GeolocationPermissions;
import android.webkit.JavascriptInterface;
import android.webkit.ValueCallback;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceError;
import android.webkit.WebResourceRequest;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.Button;
import android.widget.LinearLayout;
import android.widget.ProgressBar;
import android.widget.TextView;
import android.widget.Toast;

import androidx.activity.OnBackPressedCallback;
import androidx.activity.result.ActivityResultLauncher;
import androidx.activity.result.contract.ActivityResultContracts;
import androidx.annotation.NonNull;
import androidx.appcompat.app.AppCompatActivity;
import androidx.browser.customtabs.CustomTabsIntent;
import androidx.core.content.ContextCompat;
import androidx.core.splashscreen.SplashScreen;
import androidx.swiperefreshlayout.widget.SwipeRefreshLayout;

public class MainActivity extends AppCompatActivity {

    private static final String APP_HOST = "aapda-setu-one.vercel.app";

    private WebView webView;
    private SwipeRefreshLayout swipeRefresh;
    private ProgressBar loadingProgress;
    private LinearLayout initialLoader;
    private LinearLayout offlineOverlay;
    private TextView offlineMessage;

    private boolean hasLoadedOnce = false;
    private boolean backPressedOnce = false;
    private final Handler handler = new Handler(Looper.getMainLooper());

    private GeolocationPermissions.Callback pendingGeoCallback;
    private String pendingGeoOrigin;
    private ValueCallback<Uri[]> pendingFileCallback;

    private ConnectivityManager connectivityManager;
    private ConnectivityManager.NetworkCallback networkCallback;

    private final ActivityResultLauncher<String[]> locationPermissionLauncher =
            registerForActivityResult(new ActivityResultContracts.RequestMultiplePermissions(), result -> {
                boolean granted = Boolean.TRUE.equals(result.get(Manifest.permission.ACCESS_FINE_LOCATION))
                        || Boolean.TRUE.equals(result.get(Manifest.permission.ACCESS_COARSE_LOCATION));
                if (pendingGeoCallback != null && pendingGeoOrigin != null) {
                    pendingGeoCallback.invoke(pendingGeoOrigin, granted, false);
                }
                pendingGeoCallback = null;
                pendingGeoOrigin = null;
            });

    private final ActivityResultLauncher<Intent> fileChooserLauncher =
            registerForActivityResult(new ActivityResultContracts.StartActivityForResult(), result -> {
                if (pendingFileCallback == null) return;
                Uri[] uris = WebChromeClient.FileChooserParams.parseResult(
                        result.getResultCode(), result.getData());
                pendingFileCallback.onReceiveValue(uris);
                pendingFileCallback = null;
            });

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        SplashScreen.installSplashScreen(this);
        super.onCreate(savedInstanceState);
        setContentView(R.layout.activity_main);

        webView = findViewById(R.id.webView);
        swipeRefresh = findViewById(R.id.swipeRefresh);
        loadingProgress = findViewById(R.id.loadingProgress);
        initialLoader = findViewById(R.id.initialLoader);
        offlineOverlay = findViewById(R.id.offlineOverlay);
        offlineMessage = findViewById(R.id.offlineMessage);

        Button retryButton = findViewById(R.id.retryButton);
        Button call112Button = findViewById(R.id.call112Button);

        retryButton.setOnClickListener(v -> {
            if (isInternetAvailable()) {
                hideOfflineOverlay();
                String current = webView.getUrl();
                if (current == null || current.isEmpty() || "about:blank".equals(current)) {
                    webView.loadUrl(resolveStartUrl(getIntent()));
                } else {
                    webView.reload();
                }
            } else {
                Toast.makeText(this, "Still offline. Please enable mobile data or Wi-Fi.", Toast.LENGTH_SHORT).show();
            }
        });

        call112Button.setOnClickListener(v -> openExternalUri(Uri.parse("tel:112")));

        setupWebView();
        setupSwipeRefresh();
        setupBackNavigation();
        registerNetworkMonitor();

        String startUrl = resolveStartUrl(getIntent());
        if (isInternetAvailable()) {
            webView.loadUrl(startUrl);
        } else {
            showOfflineOverlay(getString(R.string.offline_subtitle));
        }
    }

    @Override
    protected void onNewIntent(@NonNull Intent intent) {
        super.onNewIntent(intent);
        setIntent(intent);
        Uri data = intent.getData();
        if (data != null && "https".equalsIgnoreCase(data.getScheme())
                && APP_HOST.equalsIgnoreCase(data.getHost())) {
            webView.loadUrl(data.toString());
        }
    }

    private String resolveStartUrl(Intent intent) {
        if (intent != null && intent.getData() != null) {
            Uri data = intent.getData();
            if ("https".equalsIgnoreCase(data.getScheme())
                    && APP_HOST.equalsIgnoreCase(data.getHost())) {
                return data.toString();
            }
        }
        return BuildConfig.APP_URL;
    }

    @SuppressLint("SetJavaScriptEnabled")
    private void setupWebView() {
        WebSettings settings = webView.getSettings();
        settings.setJavaScriptEnabled(true);
        settings.setDomStorageEnabled(true);
        settings.setDatabaseEnabled(true);
        settings.setGeolocationEnabled(true);
        settings.setAllowFileAccess(false);
        settings.setAllowContentAccess(true);
        settings.setLoadWithOverviewMode(true);
        settings.setUseWideViewPort(true);
        settings.setBuiltInZoomControls(true);
        settings.setDisplayZoomControls(false);
        settings.setMediaPlaybackRequiresUserGesture(false);
        settings.setMixedContentMode(WebSettings.MIXED_CONTENT_NEVER_ALLOW);
        settings.setCacheMode(WebSettings.LOAD_DEFAULT);
        settings.setUserAgentString(settings.getUserAgentString() + " APDASETUAndroid/1.0");

        // Enable persistent cookies (crucial for HttpOnly JWT + Refresh session persistence)
        CookieManager cookieManager = CookieManager.getInstance();
        cookieManager.setAcceptCookie(true);
        cookieManager.setAcceptThirdPartyCookies(webView, true);

        // Native bridge for secure external OAuth / browser handoff
        webView.addJavascriptInterface(new AndroidBridge(), "AndroidBridge");

        webView.setWebViewClient(new WebViewClient() {
            @Override
            public boolean shouldOverrideUrlLoading(@NonNull WebView view, @NonNull WebResourceRequest request) {
                Uri uri = request.getUrl();
                String scheme = uri.getScheme() == null ? "" : uri.getScheme().toLowerCase();

                // Native intents for phone calls (112/1078/108), SMS, email, maps, WhatsApp
                if ("tel".equals(scheme) || "sms".equals(scheme) || "mailto".equals(scheme)
                        || "geo".equals(scheme) || "whatsapp".equals(scheme) || "upi".equals(scheme)) {
                    openExternalUri(uri);
                    return true;
                }

                String host = uri.getHost() == null ? "" : uri.getHost().toLowerCase();
                if ("https".equals(scheme) && (host.equals(APP_HOST) || host.endsWith(".vercel.app")
                        || host.equals("accounts.google.com") || host.equals("oauth2.googleapis.com"))) {
                    return false;
                }

                // Open third-party links (Google Maps Directions, WhatsApp share, etc.) externally
                if ("https".equals(scheme) || "http".equals(scheme)) {
                    openExternalUri(uri);
                    return true;
                }
                return true;
            }

            @Override
            public void onPageStarted(WebView view, String url, Bitmap favicon) {
                loadingProgress.setVisibility(View.VISIBLE);
            }

            @Override
            public void onPageFinished(WebView view, String url) {
                loadingProgress.setVisibility(View.GONE);
                swipeRefresh.setRefreshing(false);
                if (!hasLoadedOnce) {
                    hasLoadedOnce = true;
                    initialLoader.animate().alpha(0f).setDuration(220)
                            .withEndAction(() -> initialLoader.setVisibility(View.GONE)).start();
                }
                CookieManager.getInstance().flush();
            }

            @Override
            public void onReceivedError(WebView view, WebResourceRequest request, WebResourceError error) {
                if (request.isForMainFrame()) {
                    swipeRefresh.setRefreshing(false);
                    loadingProgress.setVisibility(View.GONE);
                    showOfflineOverlay("Unable to reach APDASETU servers right now. Check your internet connection and tap Retry.");
                }
            }
        });

        webView.setWebChromeClient(new WebChromeClient() {
            @Override
            public void onProgressChanged(WebView view, int newProgress) {
                loadingProgress.setProgress(newProgress);
                loadingProgress.setVisibility(newProgress >= 100 ? View.GONE : View.VISIBLE);
            }

            @Override
            public void onGeolocationPermissionsShowPrompt(String origin, GeolocationPermissions.Callback callback) {
                boolean hasFine = ContextCompat.checkSelfPermission(MainActivity.this,
                        Manifest.permission.ACCESS_FINE_LOCATION) == PackageManager.PERMISSION_GRANTED;
                boolean hasCoarse = ContextCompat.checkSelfPermission(MainActivity.this,
                        Manifest.permission.ACCESS_COARSE_LOCATION) == PackageManager.PERMISSION_GRANTED;
                if (hasFine || hasCoarse) {
                    callback.invoke(origin, true, false);
                } else {
                    pendingGeoOrigin = origin;
                    pendingGeoCallback = callback;
                    locationPermissionLauncher.launch(new String[]{
                            Manifest.permission.ACCESS_FINE_LOCATION,
                            Manifest.permission.ACCESS_COARSE_LOCATION
                    });
                }
            }

            @Override
            public boolean onShowFileChooser(WebView webView, ValueCallback<Uri[]> filePathCallback,
                                             FileChooserParams fileChooserParams) {
                if (pendingFileCallback != null) {
                    pendingFileCallback.onReceiveValue(null);
                }
                pendingFileCallback = filePathCallback;
                try {
                    fileChooserLauncher.launch(fileChooserParams.createIntent());
                    return true;
                } catch (ActivityNotFoundException e) {
                    pendingFileCallback = null;
                    return false;
                }
            }
        });
    }

    private void setupSwipeRefresh() {
        swipeRefresh.setColorSchemeResources(R.color.brand_blue, R.color.brand_teal, R.color.brand_red);
        swipeRefresh.setOnRefreshListener(() -> {
            if (isInternetAvailable()) {
                webView.reload();
            } else {
                swipeRefresh.setRefreshing(false);
                showOfflineOverlay(getString(R.string.offline_subtitle));
            }
        });
        // Prevent pull-to-refresh from hijacking map pans or scrolled pages
        swipeRefresh.setOnChildScrollUpCallback((parent, child) -> webView.getScrollY() > 0);
    }

    private void setupBackNavigation() {
        getOnBackPressedDispatcher().addCallback(this, new OnBackPressedCallback(true) {
            @Override
            public void handleOnBackPressed() {
                if (offlineOverlay.getVisibility() == View.VISIBLE && hasLoadedOnce) {
                    hideOfflineOverlay();
                    return;
                }
                if (webView.canGoBack()) {
                    webView.goBack();
                    return;
                }
                if (backPressedOnce) {
                    finish();
                    return;
                }
                backPressedOnce = true;
                Toast.makeText(MainActivity.this, R.string.exit_prompt, Toast.LENGTH_SHORT).show();
                handler.postDelayed(() -> backPressedOnce = false, 2000);
            }
        });
    }

    private void registerNetworkMonitor() {
        connectivityManager = (ConnectivityManager) getSystemService(Context.CONNECTIVITY_SERVICE);
        if (connectivityManager == null) return;

        networkCallback = new ConnectivityManager.NetworkCallback() {
            @Override
            public void onAvailable(@NonNull Network network) {
                runOnUiThread(() -> {
                    if (offlineOverlay.getVisibility() == View.VISIBLE) {
                        hideOfflineOverlay();
                        if (!hasLoadedOnce) {
                            webView.loadUrl(BuildConfig.APP_URL);
                        } else {
                            webView.reload();
                        }
                    }
                });
            }
        };
        try {
            NetworkRequest request = new NetworkRequest.Builder()
                    .addCapability(NetworkCapabilities.NET_CAPABILITY_INTERNET)
                    .build();
            connectivityManager.registerNetworkCallback(request, networkCallback);
        } catch (Exception ignored) {
        }
    }

    private boolean isInternetAvailable() {
        if (connectivityManager == null) return false;
        Network active = connectivityManager.getActiveNetwork();
        if (active == null) return false;
        NetworkCapabilities caps = connectivityManager.getNetworkCapabilities(active);
        return caps != null && caps.hasCapability(NetworkCapabilities.NET_CAPABILITY_INTERNET);
    }

    private void showOfflineOverlay(String msg) {
        initialLoader.setVisibility(View.GONE);
        offlineMessage.setText(msg);
        offlineOverlay.setVisibility(View.VISIBLE);
    }

    private void hideOfflineOverlay() {
        offlineOverlay.setVisibility(View.GONE);
    }

    private void openExternalUri(Uri uri) {
        try {
            Intent intent = new Intent(Intent.ACTION_VIEW, uri);
            intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
            startActivity(intent);
        } catch (ActivityNotFoundException e) {
            Toast.makeText(this, "No app available to open this link.", Toast.LENGTH_SHORT).show();
        }
    }

    public class AndroidBridge {
        private static final String PREF_NAME = "apdasetu_auth_prefs";
        private static final String KEY_SESSION = "saved_session_json";

        @JavascriptInterface
        public void openExternalUrl(String url) {
            if (url == null || url.isEmpty()) return;
            runOnUiThread(() -> {
                try {
                    Uri uri = Uri.parse(url);
                    CustomTabsIntent customTabsIntent = new CustomTabsIntent.Builder().build();
                    customTabsIntent.launchUrl(MainActivity.this, uri);
                } catch (Exception e) {
                    openExternalUri(Uri.parse(url));
                }
            });
        }

        @JavascriptInterface
        public void saveSession(String sessionJson) {
            if (sessionJson == null || sessionJson.isEmpty()) return;
            getSharedPreferences(PREF_NAME, Context.MODE_PRIVATE)
                    .edit()
                    .putString(KEY_SESSION, sessionJson)
                    .apply();
            CookieManager.getInstance().flush();
        }

        @JavascriptInterface
        public String getSavedSession() {
            return getSharedPreferences(PREF_NAME, Context.MODE_PRIVATE)
                    .getString(KEY_SESSION, "");
        }

        @JavascriptInterface
        public void clearSession() {
            getSharedPreferences(PREF_NAME, Context.MODE_PRIVATE)
                    .edit()
                    .remove(KEY_SESSION)
                    .apply();
            CookieManager.getInstance().flush();
        }

        @JavascriptInterface
        public boolean isAndroidApp() {
            return true;
        }
    }

    @Override
    protected void onPause() {
        super.onPause();
        CookieManager.getInstance().flush();
    }

    @Override
    protected void onStop() {
        super.onStop();
        CookieManager.getInstance().flush();
    }

    @Override
    protected void onDestroy() {
        CookieManager.getInstance().flush();
        if (connectivityManager != null && networkCallback != null) {
            try {
                connectivityManager.unregisterNetworkCallback(networkCallback);
            } catch (Exception ignored) {
            }
        }
        handler.removeCallbacksAndMessages(null);
        super.onDestroy();
    }
}
