import { Capacitor } from '@capacitor/core';
import { Haptics, ImpactStyle } from '@capacitor/haptics';
import { StatusBar, Style } from '@capacitor/status-bar';

export interface DiscoveredLanPC {
  pc_id: string;
  pc_name: string;
  ip: string;
  http_port: number;
  mac_address?: string;
  os?: string;
}

export interface SharedAndroidFilePayload {
  name: string;
  mimeType: string;
  base64: string;
}

interface NexusJavaBridge {
  hasNativeQrScanner?: () => boolean;
  startNativeQrScanner?: () => void;
  consumeScannedQrResult?: () => string;
  sendWakeOnLan?: (macAddress: string, broadcastIp: string, port: number) => string;
  discoverPcsJson?: (timeoutMs: number) => string;
  vibrateTap?: (durationMs: number) => void;
  getDeviceModel?: () => string;
  consumeSharedFileJson?: () => string;
}

export function hasNativeAndroidQrScanner(): boolean {
  const bridge = getJavaBridge();
  if (!bridge?.hasNativeQrScanner || !bridge?.startNativeQrScanner) return false;
  try {
    return Boolean(bridge.hasNativeQrScanner());
  } catch {
    return false;
  }
}

export function launchNativeAndroidQrScanner(): boolean {
  const bridge = getJavaBridge();
  if (!bridge?.startNativeQrScanner) return false;
  try {
    bridge.startNativeQrScanner();
    return true;
  } catch {
    return false;
  }
}

export function consumeNativeScannedQr(): string | null {
  const bridge = getJavaBridge();
  if (!bridge?.consumeScannedQrResult) return null;
  try {
    const raw = bridge.consumeScannedQrResult();
    return raw && raw.trim() ? raw.trim() : null;
  } catch {
    return null;
  }
}

function getJavaBridge(): NexusJavaBridge | null {
  const w = window as any;
  return w.NexusNative || null;
}

export function isNativeAndroidApp(): boolean {
  try {
    if (Capacitor.isNativePlatform() && Capacitor.getPlatform() === 'android') {
      return true;
    }
  } catch {
    // fallback
  }
  return Boolean(getJavaBridge());
}

export async function initNativeAndroidChrome(): Promise<void> {
  if (!isNativeAndroidApp()) return;
  try {
    await StatusBar.setOverlaysWebView({ overlay: false });
    await StatusBar.setStyle({ style: Style.Dark });
    await StatusBar.setBackgroundColor({ color: '#07090E' });
  } catch {
    // Ignore if running in standard browser
  }
}

export function triggerHapticTap(kind: 'light' | 'medium' | 'heavy' = 'light'): void {
  const bridge = getJavaBridge();
  if (bridge?.vibrateTap) {
    try {
      bridge.vibrateTap(kind === 'heavy' ? 28 : kind === 'medium' ? 18 : 10);
      return;
    } catch {
      // fall through
    }
  }
  if (isNativeAndroidApp()) {
    const style =
      kind === 'heavy'
        ? ImpactStyle.Heavy
        : kind === 'medium'
        ? ImpactStyle.Medium
        : ImpactStyle.Light;
    Haptics.impact({ style }).catch(() => {});
    return;
  }
  if (typeof navigator !== 'undefined' && navigator.vibrate) {
    try {
      navigator.vibrate(kind === 'heavy' ? 20 : 10);
    } catch {
      // ignore
    }
  }
}

export function getNativeAndroidDeviceName(): string | null {
  const bridge = getJavaBridge();
  if (bridge?.getDeviceModel) {
    try {
      const model = bridge.getDeviceModel();
      if (model && model.trim()) {
        return `${model.trim()} (NexusPC Android)`;
      }
    } catch {
      // ignore
    }
  }
  return null;
}

/**
 * Broadcasts an IEEE 802.3 102-byte UDP Wake-on-LAN Magic Packet directly from the Android
 * device's Wi-Fi socket, working even when the Windows PC is completely powered off (S5).
 */
export function sendNativeOfflineWakeOnLan(
  macAddress: string,
  broadcastIp: string = '255.255.255.255',
  udpPort: number = 9
): { ok: boolean; mac_address?: string; packet_size_bytes?: number; targets?: string[]; error?: string } {
  const bridge = getJavaBridge();
  if (!bridge?.sendWakeOnLan) {
    return { ok: false, error: 'Native Android UDP socket bridge not available in browser mode.' };
  }
  try {
    const raw = bridge.sendWakeOnLan(macAddress, broadcastIp || '255.255.255.255', udpPort || 9);
    return JSON.parse(raw);
  } catch (err: any) {
    return { ok: false, error: err?.message || 'Native UDP WoL failed' };
  }
}

/**
 * Broadcasts NEXUSPC_DISCOVER on UDP port 48555 across the local Wi-Fi subnet to automatically
 * find running Windows PCs without manual IP entry.
 */
export async function discoverPcsOnLocalWifi(timeoutMs: number = 2200): Promise<DiscoveredLanPC[]> {
  const bridge = getJavaBridge();
  if (!bridge?.discoverPcsJson) {
    return [];
  }
  return new Promise((resolve) => {
    setTimeout(() => {
      try {
        const raw = bridge.discoverPcsJson!(timeoutMs);
        const parsed = JSON.parse(raw);
        resolve(Array.isArray(parsed) ? parsed : []);
      } catch {
        resolve([]);
      }
    }, 20);
  });
}

/**
 * Checks if a file was shared to NexusPC from the Android system Share Sheet (Intent.ACTION_SEND)
 * and converts it into a standard Web File object ready for staged chunked upload.
 */
export function consumeSharedAndroidFile(): File | null {
  const bridge = getJavaBridge();
  if (!bridge?.consumeSharedFileJson) return null;
  try {
    const raw = bridge.consumeSharedFileJson();
    if (!raw) return null;
    const payload: SharedAndroidFilePayload = JSON.parse(raw);
    if (!payload?.base64 || !payload?.name) return null;
    const binStr = atob(payload.base64);
    const bytes = new Uint8Array(binStr.length);
    for (let i = 0; i < binStr.length; i++) {
      bytes[i] = binStr.charCodeAt(i);
    }
    return new File([bytes], payload.name, {
      type: payload.mimeType || 'application/octet-stream',
    });
  } catch {
    return null;
  }
}
