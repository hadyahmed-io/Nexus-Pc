package com.nexuspc.remote;

import android.annotation.SuppressLint;
import android.content.Intent;
import android.webkit.WebSettings;
import android.webkit.WebView;

import com.getcapacitor.Plugin;
import com.getcapacitor.annotation.CapacitorPlugin;

/**
 * Attaches window.NexusNative BEFORE the initial Capacitor WebView page load so
 * native Android detection, offline Wake-on-LAN, UDP Wi-Fi discovery, and Share Sheet
 * file payloads are immediately available on cold boot without race conditions.
 */
@CapacitorPlugin(name = "NexusNativePlugin")
public class NexusNativePlugin extends Plugin {

    private NexusNativeBridge nativeBridge;

    @SuppressLint("SetJavaScriptEnabled")
    @Override
    public void load() {
        super.load();
        WebView webView = getBridge().getWebView();
        nativeBridge = new NexusNativeBridge(getActivity());
        webView.addJavascriptInterface(nativeBridge, "NexusNative");

        WebSettings settings = webView.getSettings();
        settings.setJavaScriptEnabled(true);
        settings.setDomStorageEnabled(true);
        settings.setMediaPlaybackRequiresUserGesture(false);
        settings.setMixedContentMode(WebSettings.MIXED_CONTENT_ALWAYS_ALLOW);

        if (getActivity() != null && getActivity().getIntent() != null) {
            nativeBridge.captureShareIntent(getActivity().getIntent(), webView);
        }
    }

    @Override
    protected void handleOnNewIntent(Intent intent) {
        super.handleOnNewIntent(intent);
        if (nativeBridge != null && getBridge() != null) {
            nativeBridge.captureShareIntent(intent, getBridge().getWebView());
        }
    }
}
