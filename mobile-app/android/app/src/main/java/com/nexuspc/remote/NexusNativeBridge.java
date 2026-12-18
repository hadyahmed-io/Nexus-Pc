package com.nexuspc.remote;

import android.app.Activity;
import android.content.ContentResolver;
import android.content.Context;
import android.content.Intent;
import android.database.Cursor;
import android.net.Uri;
import android.net.wifi.WifiInfo;
import android.net.wifi.WifiManager;
import android.os.Build;
import android.os.VibrationEffect;
import android.os.Vibrator;
import android.provider.OpenableColumns;
import android.util.Base64;
import android.webkit.JavascriptInterface;
import android.webkit.WebView;

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.ByteArrayOutputStream;
import java.io.InputStream;
import java.net.DatagramPacket;
import java.net.DatagramSocket;
import java.net.HttpURLConnection;
import java.net.Inet4Address;
import java.net.InetAddress;
import java.net.InetSocketAddress;
import java.net.InterfaceAddress;
import java.net.NetworkInterface;
import java.net.Socket;
import java.net.SocketTimeoutException;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.Collections;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Set;
import java.util.concurrent.Callable;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.Future;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicReference;

/**
 * Native Android hardware & UDP/TCP networking bridge exposed to WebView as window.NexusNative.
 * Provides:
 * 1. Native hardware camera QR scanner via ZXing (ScanContract) without WebView HTTP getUserMedia limits.
 * 2. Offline UDP Wake-on-LAN IEEE 802.3 102-byte Magic Packet broadcasting (even when PC is off).
 * 3. Hybrid 3-layer LAN discovery (UDP Broadcast + /24 Unicast UDP Sweep + Parallel TCP/HTTP fallback).
 * 4. Native Android Haptic feedback.
 * 5. System Share Sheet (Intent.ACTION_SEND) file & text staging for 1-tap upload to Windows PC.
 */
public class NexusNativeBridge {

    private static final int DISCOVERY_PORT = 48555;
    private static final int COMPANION_HTTP_PORT = 8765;
    private static final int WOL_DIAGNOSTIC_PORT = 48556;
    private static final int MAX_SHARE_BYTES = 30 * 1024 * 1024; // 30 MB direct share buffer

    private static final AtomicReference<String> pendingScannedQr = new AtomicReference<>(null);

    private final Activity activity;
    private final ExecutorService ioPool = Executors.newCachedThreadPool();
    private final AtomicReference<String> pendingSharedFileJson = new AtomicReference<>(null);

    public NexusNativeBridge(Activity activity) {
        this.activity = activity;
    }

    public static void onNativeQrScanFinished(Activity activity, String contents, WebView webView) {
        if (contents != null && !contents.trim().isEmpty()) {
            pendingScannedQr.set(contents.trim());
            if (webView != null) {
                final String js = "window.dispatchEvent(new CustomEvent('nexuspc:qr-scanned'));";
                webView.post(() -> webView.evaluateJavascript(js, null));
                webView.postDelayed(() -> webView.evaluateJavascript(js, null), 140);
            }
        } else {
            if (webView != null) {
                final String js = "window.dispatchEvent(new CustomEvent('nexuspc:qr-cancelled'));";
                webView.post(() -> webView.evaluateJavascript(js, null));
            }
        }
    }

    @JavascriptInterface
    public boolean hasNativeQrScanner() {
        return activity instanceof MainActivity;
    }

    @JavascriptInterface
    public void startNativeQrScanner() {
        if (activity instanceof MainActivity) {
            ((MainActivity) activity).launchNativeQrScanner();
        }
    }

    @JavascriptInterface
    public String consumeScannedQrResult() {
        return pendingScannedQr.getAndSet(null);
    }

    @JavascriptInterface
    public String getDeviceModel() {
        String manufacturer = Build.MANUFACTURER != null ? Build.MANUFACTURER.trim() : "";
        String model = Build.MODEL != null ? Build.MODEL.trim() : "Android Phone";
        if (model.toLowerCase(Locale.ROOT).startsWith(manufacturer.toLowerCase(Locale.ROOT))) {
            return capitalizeWords(model);
        }
        return (capitalizeWords(manufacturer) + " " + model).trim();
    }

    @JavascriptInterface
    public void vibrateTap(int durationMs) {
        try {
            int clamped = Math.max(5, Math.min(durationMs, 80));
            Vibrator vibrator = (Vibrator) activity.getSystemService(Context.VIBRATOR_SERVICE);
            if (vibrator == null || !vibrator.hasVibrator()) {
                return;
            }
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
                vibrator.vibrate(VibrationEffect.createOneShot(clamped, VibrationEffect.DEFAULT_AMPLITUDE));
            } else {
                //noinspection deprecation
                vibrator.vibrate(clamped);
            }
        } catch (Exception ignored) {
        }
    }

    @JavascriptInterface
    public String sendWakeOnLan(final String macAddress, final String broadcastIp, final int port) {
        Callable<String> task = () -> {
            JSONObject res = new JSONObject();
            byte[] macBytes = parseMacBytes(macAddress);
            if (macBytes == null) {
                res.put("ok", false);
                res.put("error", "Invalid MAC address format. Expected XX:XX:XX:XX:XX:XX.");
                return res.toString();
            }

            // Build 102-byte IEEE 802.3 Magic Packet: 6x 0xFF + 16x 6-byte MAC
            byte[] packetBytes = new byte[102];
            for (int i = 0; i < 6; i++) {
                packetBytes[i] = (byte) 0xFF;
            }
            for (int rep = 0; rep < 16; rep++) {
                System.arraycopy(macBytes, 0, packetBytes, 6 + (rep * 6), 6);
            }

            Set<String> targetIps = collectSubnetBroadcastAddresses();
            if (broadcastIp != null && !broadcastIp.trim().isEmpty()) {
                targetIps.add(broadcastIp.trim());
            }
            targetIps.add("255.255.255.255");

            int primaryPort = (port > 0 && port <= 65535) ? port : 9;
            int[] ports = new int[]{primaryPort, 7, WOL_DIAGNOSTIC_PORT};

            JSONArray sentTargets = new JSONArray();
            WifiManager.MulticastLock lock = acquireMulticastLock("NexusPC_WoL");
            try (DatagramSocket socket = new DatagramSocket()) {
                socket.setBroadcast(true);
                for (String ipStr : targetIps) {
                    try {
                        InetAddress addr = InetAddress.getByName(ipStr);
                        for (int p : ports) {
                            DatagramPacket pkt = new DatagramPacket(packetBytes, packetBytes.length, addr, p);
                            socket.send(pkt);
                        }
                        sentTargets.put(ipStr + ":" + primaryPort);
                    } catch (Exception ignored) {
                    }
                }
            } finally {
                releaseMulticastLock(lock);
            }

            res.put("ok", sentTargets.length() > 0);
            res.put("mac_address", formatMac(macBytes));
            res.put("packet_size_bytes", packetBytes.length);
            res.put("targets", sentTargets);
            if (sentTargets.length() == 0) {
                res.put("error", "Unable to send UDP broadcast on current network interface.");
            }
            return res.toString();
        };

        try {
            Future<String> future = ioPool.submit(task);
            return future.get(2500, TimeUnit.MILLISECONDS);
        } catch (Exception e) {
            try {
                JSONObject err = new JSONObject();
                err.put("ok", false);
                err.put("error", e.getMessage() != null ? e.getMessage() : "UDP Wake-on-LAN failed");
                return err.toString();
            } catch (Exception ignored) {
                return "{\"ok\":false,\"error\":\"UDP Wake-on-LAN failed\"}";
            }
        }
    }

    @JavascriptInterface
    public String discoverPcsJson(final int timeoutMs) {
        final int waitMs = Math.max(600, Math.min(timeoutMs, 3800));
        Callable<String> task = () -> {
            Map<String, JSONObject> discoveredById = new ConcurrentHashMap<>();
            Set<String> prefixes = collectLocalPrivateIpv4Prefixes();
            WifiManager.MulticastLock lock = acquireMulticastLock("NexusPC_Discovery");

            // Phase A: UDP Broadcast + /24 Unicast UDP Sweep (defeats Wi-Fi<->Ethernet broadcast isolation)
            try (DatagramSocket socket = new DatagramSocket()) {
                socket.setBroadcast(true);
                socket.setSoTimeout(140);

                byte[] probe = "NEXUSPC_DISCOVER".getBytes(StandardCharsets.UTF_8);
                Set<String> targets = collectSubnetBroadcastAddresses();
                targets.add("255.255.255.255");
                targets.add("10.0.2.2"); // Android Emulator -> Windows host bridge

                for (String target : targets) {
                    try {
                        InetAddress addr = InetAddress.getByName(target);
                        socket.send(new DatagramPacket(probe, probe.length, addr, DISCOVERY_PORT));
                    } catch (Exception ignored) {
                    }
                }

                int prefixCount = 0;
                for (String prefix : prefixes) {
                    if (prefixCount >= 2) break;
                    prefixCount++;
                    for (int host = 1; host <= 254; host++) {
                        try {
                            InetAddress addr = InetAddress.getByName(prefix + host);
                            socket.send(new DatagramPacket(probe, probe.length, addr, DISCOVERY_PORT));
                        } catch (Exception ignored) {
                        }
                    }
                }

                long udpDeadline = System.currentTimeMillis() + Math.min(waitMs, 750);
                byte[] buf = new byte[4096];
                while (System.currentTimeMillis() < udpDeadline) {
                    try {
                        DatagramPacket resp = new DatagramPacket(buf, buf.length);
                        socket.receive(resp);
                        String raw = new String(resp.getData(), resp.getOffset(), resp.getLength(), StandardCharsets.UTF_8).trim();
                        JSONObject json = new JSONObject(raw);
                        if (!"NEXUSPC_ANNOUNCE".equals(json.optString("type"))) {
                            continue;
                        }
                        String senderIp = resp.getAddress() != null ? resp.getAddress().getHostAddress() : "";
                        String announcedIp = json.optString("ip", senderIp);
                        if ("10.0.2.2".equals(senderIp) || announcedIp.isEmpty() || "127.0.0.1".equals(announcedIp)) {
                            announcedIp = senderIp;
                        }

                        JSONObject item = new JSONObject();
                        String pcId = json.optString("pc_id", announcedIp);
                        item.put("pc_id", pcId);
                        item.put("pc_name", json.optString("pc_name", "Windows PC"));
                        item.put("ip", announcedIp);
                        item.put("http_port", json.optInt("http_port", COMPANION_HTTP_PORT));
                        String mac = json.optString("mac_address", json.optString("mac", ""));
                        if (!mac.isEmpty()) {
                            item.put("mac_address", mac);
                        }
                        discoveredById.put(pcId, item);
                    } catch (SocketTimeoutException ignored) {
                        // Continue polling until deadline
                    } catch (Exception ignored) {
                    }
                }
            } catch (Exception ignored) {
            } finally {
                releaseMulticastLock(lock);
            }

            // Phase B: Parallel TCP/HTTP port 8765 fallback if router blocks all LAN UDP
            if (discoveredById.isEmpty() && !prefixes.isEmpty()) {
                String primaryPrefix = prefixes.iterator().next();
                ExecutorService tcpPool = Executors.newFixedThreadPool(36);
                try {
                    for (int host = 1; host <= 254; host++) {
                        final String candidateIp = primaryPrefix + host;
                        tcpPool.execute(() -> {
                            try (Socket tcpSock = new Socket()) {
                                tcpSock.connect(new InetSocketAddress(candidateIp, COMPANION_HTTP_PORT), 180);
                            } catch (Exception ignored) {
                                return;
                            }
                            HttpURLConnection conn = null;
                            try {
                                URL infoUrl = new URL("http://" + candidateIp + ":" + COMPANION_HTTP_PORT + "/api/companion/info");
                                conn = (HttpURLConnection) infoUrl.openConnection();
                                conn.setConnectTimeout(400);
                                conn.setReadTimeout(500);
                                conn.setRequestMethod("GET");
                                if (conn.getResponseCode() == 200) {
                                    String body = readSmallHttpStream(conn.getInputStream());
                                    JSONObject info = new JSONObject(body);
                                    String pcId = info.optString("pc_id", candidateIp);
                                    JSONObject item = new JSONObject();
                                    item.put("pc_id", pcId);
                                    item.put("pc_name", info.optString("pc_name", "Windows PC"));
                                    String announcedIp = info.optString("lan_ip", candidateIp);
                                    if (announcedIp.isEmpty() || "127.0.0.1".equals(announcedIp)) {
                                        announcedIp = candidateIp;
                                    }
                                    item.put("ip", announcedIp);
                                    item.put("http_port", info.optInt("http_port", COMPANION_HTTP_PORT));
                                    JSONObject activeIface = info.optJSONObject("active_interface");
                                    if (activeIface != null) {
                                        String mac = activeIface.optString("mac_address", "");
                                        if (!mac.isEmpty()) {
                                            item.put("mac_address", mac);
                                        }
                                    }
                                    discoveredById.put(pcId, item);
                                }
                            } catch (Exception ignored) {
                            } finally {
                                if (conn != null) {
                                    conn.disconnect();
                                }
                            }
                        });
                    }
                    tcpPool.shutdown();
                    tcpPool.awaitTermination(Math.max(1400, waitMs - 500), TimeUnit.MILLISECONDS);
                } catch (Exception ignored) {
                } finally {
                    tcpPool.shutdownNow();
                }
            }

            JSONArray arr = new JSONArray();
            for (JSONObject pc : discoveredById.values()) {
                arr.put(pc);
            }
            return arr.toString();
        };

        try {
            Future<String> future = ioPool.submit(task);
            return future.get(waitMs + 1500L, TimeUnit.MILLISECONDS);
        } catch (Exception e) {
            return "[]";
        }
    }

    @JavascriptInterface
    public String consumeSharedFileJson() {
        return pendingSharedFileJson.getAndSet(null);
    }

    public void captureShareIntent(final Intent intent, final WebView webView) {
        if (intent == null || !Intent.ACTION_SEND.equals(intent.getAction())) {
            return;
        }
        if (intent.getBooleanExtra("__nexuspc_consumed", false)) {
            return;
        }
        intent.putExtra("__nexuspc_consumed", true);

        final Uri streamUri = intent.getParcelableExtra(Intent.EXTRA_STREAM);
        final String sharedText = intent.getStringExtra(Intent.EXTRA_TEXT);
        final String intentMime = intent.getType() != null ? intent.getType() : "application/octet-stream";

        ioPool.execute(() -> {
            try {
                JSONObject payload = null;
                if (streamUri != null) {
                    ContentResolver resolver = activity.getContentResolver();
                    String fileName = queryDisplayName(resolver, streamUri);
                    String mimeType = resolver.getType(streamUri);
                    if (mimeType == null || mimeType.isEmpty()) {
                        mimeType = intentMime;
                    }
                    byte[] bytes = readUriBytes(resolver, streamUri, MAX_SHARE_BYTES);
                    if (bytes != null && bytes.length > 0) {
                        payload = new JSONObject();
                        payload.put("name", fileName);
                        payload.put("mimeType", mimeType);
                        payload.put("base64", Base64.encodeToString(bytes, Base64.NO_WRAP));
                    }
                } else if (sharedText != null && !sharedText.trim().isEmpty()) {
                    byte[] bytes = sharedText.getBytes(StandardCharsets.UTF_8);
                    payload = new JSONObject();
                    payload.put("name", "shared-note-" + (System.currentTimeMillis() % 100000) + ".txt");
                    payload.put("mimeType", "text/plain");
                    payload.put("base64", Base64.encodeToString(bytes, Base64.NO_WRAP));
                }

                if (payload != null) {
                    pendingSharedFileJson.set(payload.toString());
                    if (webView != null) {
                        activity.runOnUiThread(() ->
                            webView.evaluateJavascript(
                                "window.dispatchEvent(new CustomEvent('nexuspc:shared-file'));",
                                null
                            )
                        );
                    }
                }
            } catch (Exception ignored) {
            }
        });
    }

    private static String readSmallHttpStream(InputStream in) throws Exception {
        try (InputStream stream = in;
             ByteArrayOutputStream out = new ByteArrayOutputStream()) {
            byte[] buf = new byte[4096];
            int total = 0;
            int n;
            while ((n = stream.read(buf)) != -1) {
                total += n;
                if (total > 262144) break;
                out.write(buf, 0, n);
            }
            return new String(out.toByteArray(), StandardCharsets.UTF_8);
        }
    }

    private Set<String> collectLocalPrivateIpv4Prefixes() {
        Set<String> prefixes = new LinkedHashSet<>();
        try {
            WifiManager wifi = (WifiManager) activity.getApplicationContext().getSystemService(Context.WIFI_SERVICE);
            if (wifi != null) {
                WifiInfo wifiInfo = wifi.getConnectionInfo();
                if (wifiInfo != null) {
                    int ipInt = wifiInfo.getIpAddress();
                    if (ipInt != 0) {
                        String wifiIp = String.format(
                            Locale.US,
                            "%d.%d.%d.%d",
                            (ipInt & 0xff),
                            (ipInt >> 8) & 0xff,
                            (ipInt >> 16) & 0xff,
                            (ipInt >> 24) & 0xff
                        );
                        String prefix = extractPrivateSlash24Prefix(wifiIp);
                        if (prefix != null) {
                            prefixes.add(prefix);
                        }
                    }
                }
            }
        } catch (Exception ignored) {
        }

        try {
            List<NetworkInterface> interfaces = Collections.list(NetworkInterface.getNetworkInterfaces());
            for (NetworkInterface nif : interfaces) {
                if (!nif.isUp() || nif.isLoopback()) continue;
                for (InterfaceAddress ia : nif.getInterfaceAddresses()) {
                    InetAddress addr = ia.getAddress();
                    if (addr instanceof Inet4Address) {
                        String prefix = extractPrivateSlash24Prefix(addr.getHostAddress());
                        if (prefix != null) {
                            prefixes.add(prefix);
                        }
                    }
                }
            }
        } catch (Exception ignored) {
        }
        return prefixes;
    }

    private static String extractPrivateSlash24Prefix(String ipv4) {
        if (ipv4 == null) return null;
        String[] parts = ipv4.split("\\.");
        if (parts.length != 4) return null;
        try {
            int p0 = Integer.parseInt(parts[0]);
            int p1 = Integer.parseInt(parts[1]);
            boolean isPrivate =
                p0 == 10 ||
                (p0 == 192 && p1 == 168) ||
                (p0 == 172 && p1 >= 16 && p1 <= 31);
            if (!isPrivate) return null;
            return parts[0] + "." + parts[1] + "." + parts[2] + ".";
        } catch (NumberFormatException e) {
            return null;
        }
    }

    private static String queryDisplayName(ContentResolver resolver, Uri uri) {
        try (Cursor cursor = resolver.query(uri, null, null, null, null)) {
            if (cursor != null && cursor.moveToFirst()) {
                int idx = cursor.getColumnIndex(OpenableColumns.DISPLAY_NAME);
                if (idx >= 0) {
                    String name = cursor.getString(idx);
                    if (name != null && !name.trim().isEmpty()) {
                        return name.trim();
                    }
                }
            }
        } catch (Exception ignored) {
        }
        String last = uri.getLastPathSegment();
        if (last != null && !last.trim().isEmpty()) {
            int slash = last.lastIndexOf('/');
            return slash >= 0 ? last.substring(slash + 1) : last;
        }
        return "shared-file-" + (System.currentTimeMillis() % 100000);
    }

    private static byte[] readUriBytes(ContentResolver resolver, Uri uri, int maxBytes) throws Exception {
        try (InputStream in = resolver.openInputStream(uri);
             ByteArrayOutputStream out = new ByteArrayOutputStream()) {
            if (in == null) return null;
            byte[] buffer = new byte[16384];
            int total = 0;
            int read;
            while ((read = in.read(buffer)) != -1) {
                total += read;
                if (total > maxBytes) {
                    throw new IllegalArgumentException("Shared file exceeds 30 MB direct buffer");
                }
                out.write(buffer, 0, read);
            }
            return out.toByteArray();
        }
    }

    private WifiManager.MulticastLock acquireMulticastLock(String tag) {
        try {
            WifiManager wifi = (WifiManager) activity.getApplicationContext().getSystemService(Context.WIFI_SERVICE);
            if (wifi != null) {
                WifiManager.MulticastLock lock = wifi.createMulticastLock(tag);
                lock.setReferenceCounted(false);
                lock.acquire();
                return lock;
            }
        } catch (Exception ignored) {
        }
        return null;
    }

    private static void releaseMulticastLock(WifiManager.MulticastLock lock) {
        try {
            if (lock != null && lock.isHeld()) {
                lock.release();
            }
        } catch (Exception ignored) {
        }
    }

    private static Set<String> collectSubnetBroadcastAddresses() {
        Set<String> result = new LinkedHashSet<>();
        try {
            List<NetworkInterface> interfaces = Collections.list(NetworkInterface.getNetworkInterfaces());
            for (NetworkInterface nif : interfaces) {
                if (!nif.isUp() || nif.isLoopback()) continue;
                for (InterfaceAddress ia : nif.getInterfaceAddresses()) {
                    InetAddress addr = ia.getAddress();
                    InetAddress bcast = ia.getBroadcast();
                    if (addr instanceof Inet4Address && bcast != null) {
                        result.add(bcast.getHostAddress());
                    }
                }
            }
        } catch (Exception ignored) {
        }
        return result;
    }

    private static byte[] parseMacBytes(String mac) {
        if (mac == null) return null;
        String clean = mac.replaceAll("[^0-9A-Fa-f]", "");
        if (clean.length() != 12) return null;
        byte[] bytes = new byte[6];
        for (int i = 0; i < 6; i++) {
            int idx = i * 2;
            bytes[i] = (byte) Integer.parseInt(clean.substring(idx, idx + 2), 16);
        }
        return bytes;
    }

    private static String formatMac(byte[] macBytes) {
        List<String> parts = new ArrayList<>(6);
        for (byte b : macBytes) {
            parts.add(String.format(Locale.US, "%02X", b & 0xFF));
        }
        return String.join(":", parts);
    }

    private static String capitalizeWords(String input) {
        if (input == null || input.isEmpty()) return "";
        return Character.toUpperCase(input.charAt(0)) + input.substring(1);
    }
}
