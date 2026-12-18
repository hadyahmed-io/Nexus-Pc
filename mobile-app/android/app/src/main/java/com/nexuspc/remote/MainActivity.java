package com.nexuspc.remote;

import android.os.Bundle;
import android.webkit.WebView;

import androidx.activity.result.ActivityResultLauncher;

import com.getcapacitor.BridgeActivity;
import com.journeyapps.barcodescanner.ScanContract;
import com.journeyapps.barcodescanner.ScanOptions;

public class MainActivity extends BridgeActivity {

    private ActivityResultLauncher<ScanOptions> qrScannerLauncher;

    @Override
    public void onCreate(Bundle savedInstanceState) {
        // Register ActivityResultLauncher unconditionally before STARTED state
        qrScannerLauncher = registerForActivityResult(
            new ScanContract(),
            result -> {
                WebView webView = (getBridge() != null) ? getBridge().getWebView() : null;
                String contents = (result != null) ? result.getContents() : null;
                NexusNativeBridge.onNativeQrScanFinished(this, contents, webView);
            }
        );

        registerPlugin(NexusNativePlugin.class);
        super.onCreate(savedInstanceState);
    }

    public void launchNativeQrScanner() {
        runOnUiThread(() -> {
            if (qrScannerLauncher == null) return;
            ScanOptions options = new ScanOptions();
            options.setDesiredBarcodeFormats(ScanOptions.QR_CODE);
            options.setPrompt("Point camera at the NexusPC QR Code on your Windows PC");
            options.setCameraId(0);
            options.setBeepEnabled(false);
            options.setBarcodeImageEnabled(false);
            options.setOrientationLocked(false);
            options.setCaptureActivity(PortraitCaptureActivity.class);
            qrScannerLauncher.launch(options);
        });
    }
}
