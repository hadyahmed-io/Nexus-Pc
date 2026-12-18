// Pure TypeScript SHA-256 & HMAC-SHA256 so cryptographic signing works in
// Capacitor Android APK, HTTPS/localhost, and LAN HTTP (http://192.168.x.x).
import { getNativeAndroidDeviceName, isNativeAndroidApp } from './nativeBridge';

function rightRotate(value: number, amount: number): number {
  return (value >>> amount) | (value << (32 - amount));
}

function sha256Bytes(ascii: Uint8Array): Uint8Array {
  const k = [
    0x428a2f98, 0x71374491, 0xb5c0fbcf, 0xe9b5dba5, 0x3956c25b, 0x59f111f1, 0x923f82a4, 0xab1c5ed5,
    0xd807aa98, 0x12835b01, 0x243185be, 0x550c7dc3, 0x72be5d74, 0x80deb1fe, 0x9bdc06a7, 0xc19bf174,
    0xe49b69c1, 0xefbe4786, 0x0fc19dc6, 0x240ca1cc, 0x2de92c6f, 0x4a7484aa, 0x5cb0a9dc, 0x76f988da,
    0x983e5152, 0xa831c66d, 0xb00327c8, 0xbf597fc7, 0xc6e00bf3, 0xd5a79147, 0x06ca6351, 0x14292967,
    0x27b70a85, 0x2e1b2138, 0x4d2c6dfc, 0x53380d13, 0x650a7354, 0x766a0abb, 0x81c2c92e, 0x92722c85,
    0xa2bfe8a1, 0xa81a664b, 0xc24b8b70, 0xc76c51a3, 0xd192e819, 0xd6990624, 0xf40e3585, 0x106aa070,
    0x19a4c116, 0x1e376c08, 0x2748774c, 0x34b0bcb5, 0x391c0cb3, 0x4ed8aa4a, 0x5b9cca4f, 0x682e6ff3,
    0x748f82ee, 0x78a5636f, 0x84c87814, 0x8cc70208, 0x90befffa, 0xa4506ceb, 0xbef9a3f7, 0xc67178f2,
  ];
  const h = [
    0x6a09e667, 0xbb67ae85, 0x3c6ef372, 0xa54ff53a,
    0x510e527f, 0x9b05688c, 0x1f83d9ab, 0x5be0cd19,
  ];

  const bitLen = ascii.length * 8;
  const padLen = ((ascii.length + 8) >>> 6) * 64 + 64;
  const padded = new Uint8Array(padLen);
  padded.set(ascii);
  padded[ascii.length] = 0x80;
  const dv = new DataView(padded.buffer);
  dv.setUint32(padLen - 4, bitLen >>> 0, false);
  dv.setUint32(padLen - 8, Math.floor(bitLen / 0x100000000), false);

  const w = new Int32Array(64);
  for (let chunk = 0; chunk < padLen; chunk += 64) {
    for (let i = 0; i < 16; i++) {
      w[i] = dv.getInt32(chunk + i * 4, false);
    }
    for (let i = 16; i < 64; i++) {
      const s0 = rightRotate(w[i - 15], 7) ^ rightRotate(w[i - 15], 18) ^ (w[i - 15] >>> 3);
      const s1 = rightRotate(w[i - 2], 17) ^ rightRotate(w[i - 2], 19) ^ (w[i - 2] >>> 10);
      w[i] = (w[i - 16] + s0 + w[i - 7] + s1) | 0;
    }
    let [a, b, c, d, e, f, g, hh] = h;
    for (let i = 0; i < 64; i++) {
      const S1 = rightRotate(e, 6) ^ rightRotate(e, 11) ^ rightRotate(e, 25);
      const ch = (e & f) ^ (~e & g);
      const temp1 = (hh + S1 + ch + k[i] + w[i]) | 0;
      const S0 = rightRotate(a, 2) ^ rightRotate(a, 13) ^ rightRotate(a, 22);
      const maj = (a & b) ^ (a & c) ^ (b & c);
      const temp2 = (S0 + maj) | 0;

      hh = g;
      g = f;
      f = e;
      e = (d + temp1) | 0;
      d = c;
      c = b;
      b = a;
      a = (temp1 + temp2) | 0;
    }
    h[0] = (h[0] + a) | 0;
    h[1] = (h[1] + b) | 0;
    h[2] = (h[2] + c) | 0;
    h[3] = (h[3] + d) | 0;
    h[4] = (h[4] + e) | 0;
    h[5] = (h[5] + f) | 0;
    h[6] = (h[6] + g) | 0;
    h[7] = (h[7] + hh) | 0;
  }

  const out = new Uint8Array(32);
  const outDv = new DataView(out.buffer);
  for (let i = 0; i < 8; i++) {
    outDv.setInt32(i * 4, h[i], false);
  }
  return out;
}

export function hmacSha256Hex(keyStr: string, messageStr: string): string {
  const enc = new TextEncoder();
  let keyBytes: Uint8Array = enc.encode(keyStr);
  const blockSize = 64;
  if (keyBytes.length > blockSize) {
    keyBytes = sha256Bytes(keyBytes);
  }
  const oKeyPad = new Uint8Array(blockSize);
  const iKeyPad = new Uint8Array(blockSize);
  for (let i = 0; i < blockSize; i++) {
    const kb = i < keyBytes.length ? keyBytes[i] : 0;
    oKeyPad[i] = kb ^ 0x5c;
    iKeyPad[i] = kb ^ 0x36;
  }
  const msgBytes = enc.encode(msgStrOrEmpty(messageStr));
  const innerInput = new Uint8Array(blockSize + msgBytes.length);
  innerInput.set(iKeyPad);
  innerInput.set(msgBytes, blockSize);
  const innerHash = sha256Bytes(innerInput);

  const outerInput = new Uint8Array(blockSize + innerHash.length);
  outerInput.set(oKeyPad);
  outerInput.set(innerHash, blockSize);
  const finalHash = sha256Bytes(outerInput);

  return Array.from(finalHash)
    .map((b) => b.toString(16).padStart(2, '0'))
    .join('');
}

function msgStrOrEmpty(s: string): string {
  return s || '';
}

export interface StoredCredentials {
  device_id: string;
  device_name: string;
  session_token: string;
  device_secret: string;
  pc_id: string;
  pc_name: string;
  lan_ip: string;
  http_port: number;
  mac_address?: string;
  interface_name?: string;
  relay_url: string;
  permissions: Record<string, boolean>;
  last_connected_at?: string;
  session_disconnected?: boolean;
}

export interface SavedWoLConfig {
  mac_address: string;
  broadcast_ip: string;
  adapter_name: string;
  udp_port: number;
  pc_ip: string;
  pc_name: string;
  pc_id: string;
  relay_url: string;
  verified_test_passed: boolean;
}

export interface TargetHostConfig {
  lan_ip: string;
  http_port: number;
}

const CREDS_KEY = 'nexuspc_credentials_v1';
const SAVED_PCS_KEY = 'nexuspc_saved_pcs_v1';
const ACTIVE_PC_ID_KEY = 'nexuspc_active_pc_id_v1';
const WOL_KEY = 'nexuspc_wol_profile_v1';
const PREF_KEY = 'nexuspc_conn_pref_v1';
const TARGET_HOST_KEY = 'nexuspc_target_host_v1';

export type ConnectionPreference = 'AUTO' | 'LOCAL_LAN' | 'REMOTE_RELAY';

export function detectSmartphoneName(): string {
  const nativeModel = getNativeAndroidDeviceName();
  if (nativeModel) return nativeModel;

  const ua = navigator.userAgent || '';
  if (/iPhone/i.test(ua)) return 'iPhone (Safari Mobile)';
  if (/iPad/i.test(ua)) return 'iPad (Safari Mobile)';
  if (/Android/i.test(ua)) {
    const match = ua.match(/Android\s+[\d.]+;\s*([^;)]+)/i);
    if (match && match[1]) {
      return `${match[1].trim()} (Android)`;
    }
    return isNativeAndroidApp() ? 'NexusPC Android App' : 'Android Smartphone';
  }
  return 'Smartphone Browser Remote';
}

class NexusApiClient {
  private creds: StoredCredentials | null = null;
  private savedPCs: Record<string, StoredCredentials> = {};
  private wolConfig: SavedWoLConfig | null = null;
  private targetHost: TargetHostConfig | null = null;
  private connPref: ConnectionPreference = 'AUTO';
  public lastActiveMode: 'LOCAL_LAN' | 'REMOTE_RELAY' | 'VPN_MESH' | 'OFFLINE' = 'LOCAL_LAN';

  constructor() {
    this.loadFromStorage();
  }

  public isNativeApp(): boolean {
    return isNativeAndroidApp();
  }

  public loadFromStorage(): void {
    try {
      const rawTarget = localStorage.getItem(TARGET_HOST_KEY);
      if (rawTarget) {
        this.targetHost = JSON.parse(rawTarget);
      }
      const rawSaved = localStorage.getItem(SAVED_PCS_KEY);
      if (rawSaved) {
        this.savedPCs = JSON.parse(rawSaved) || {};
      }
      const rawCreds = localStorage.getItem(CREDS_KEY);
      if (rawCreds) {
        const parsed: StoredCredentials = JSON.parse(rawCreds);
        this.creds = parsed;
        if (parsed?.pc_id) {
          this.savedPCs[parsed.pc_id] = parsed;
        }
      }
      const activePcId = localStorage.getItem(ACTIVE_PC_ID_KEY);
      if (activePcId && this.savedPCs[activePcId]) {
        this.creds = this.savedPCs[activePcId];
      } else if (!this.creds && Object.keys(this.savedPCs).length > 0) {
        const firstId = Object.keys(this.savedPCs)[0];
        this.creds = this.savedPCs[firstId];
      }

      if (this.creds?.lan_ip && !this.targetHost) {
        this.targetHost = {
          lan_ip: this.creds.lan_ip,
          http_port: this.creds.http_port || 8765,
        };
      }

      const rawWol = localStorage.getItem(WOL_KEY);
      if (rawWol) this.wolConfig = JSON.parse(rawWol);
      const pref = localStorage.getItem(PREF_KEY) as ConnectionPreference;
      if (pref) this.connPref = pref;
    } catch {
      // ignore storage errors
    }
  }

  public setTargetHost(lanIp: string, httpPort: number = 8765): void {
    const cleanIp = lanIp.trim();
    if (!cleanIp) return;
    this.targetHost = { lan_ip: cleanIp, http_port: Number(httpPort) || 8765 };
    localStorage.setItem(TARGET_HOST_KEY, JSON.stringify(this.targetHost));
  }

  public getTargetHost(): TargetHostConfig | null {
    if (this.creds?.lan_ip) {
      return { lan_ip: this.creds.lan_ip, http_port: this.creds.http_port || 8765 };
    }
    if (this.targetHost?.lan_ip) {
      return this.targetHost;
    }
    if (this.wolConfig?.pc_ip) {
      return { lan_ip: this.wolConfig.pc_ip, http_port: 8765 };
    }
    return null;
  }

  public getCredentials(): StoredCredentials | null {
    if (!this.creds || this.creds.session_disconnected || !this.creds.session_token) {
      return null;
    }
    return this.creds;
  }

  public getPairedDeviceRecord(): StoredCredentials | null {
    return this.creds;
  }

  public isSessionDisconnected(): boolean {
    return Boolean(this.creds && (this.creds.session_disconnected || !this.creds.session_token));
  }

  public getSavedPCs(): StoredCredentials[] {
    return Object.values(this.savedPCs).sort((a, b) =>
      (b.last_connected_at || '').localeCompare(a.last_connected_at || '')
    );
  }

  public getSavedPCById(pcId: string): StoredCredentials | null {
    return this.savedPCs[pcId] || null;
  }

  public saveCredentials(c: StoredCredentials): void {
    const enriched: StoredCredentials = {
      ...c,
      session_disconnected: false,
      last_connected_at: new Date().toISOString(),
    };
    this.creds = enriched;
    if (enriched.lan_ip) {
      this.setTargetHost(enriched.lan_ip, enriched.http_port || 8765);
    }
    if (enriched.pc_id) {
      this.savedPCs[enriched.pc_id] = enriched;
      localStorage.setItem(SAVED_PCS_KEY, JSON.stringify(this.savedPCs));
      localStorage.setItem(ACTIVE_PC_ID_KEY, enriched.pc_id);
    }
    localStorage.setItem(CREDS_KEY, JSON.stringify(enriched));
  }

  public switchActivePC(pcId: string): StoredCredentials | null {
    const target = this.savedPCs[pcId];
    if (!target) return null;
    this.creds = target;
    if (target.lan_ip) {
      this.setTargetHost(target.lan_ip, target.http_port || 8765);
    }
    localStorage.setItem(ACTIVE_PC_ID_KEY, pcId);
    localStorage.setItem(CREDS_KEY, JSON.stringify(target));
    return target;
  }

  public markSessionDisconnectedFromServer(): void {
    if (!this.creds) return;
    const updated: StoredCredentials = {
      ...this.creds,
      session_token: '',
      session_disconnected: true,
    };
    this.creds = updated;
    if (updated.pc_id) {
      this.savedPCs[updated.pc_id] = updated;
      localStorage.setItem(SAVED_PCS_KEY, JSON.stringify(this.savedPCs));
    }
    localStorage.setItem(CREDS_KEY, JSON.stringify(updated));
  }

  public async disconnectActiveSession(): Promise<void> {
    if (this.creds && this.creds.session_token && !this.creds.session_disconnected) {
      try {
        await this.request('/api/auth/disconnect', { method: 'POST', body: {}, timeoutMs: 3500 });
      } catch {
        // Proceed with local session invalidation even if network was unreachable
      }
    }
    this.markSessionDisconnectedFromServer();
  }

  public async disconnectCurrentSession(): Promise<void> {
    return this.disconnectActiveSession();
  }

  public async bootstrapLocalHostSession(): Promise<StoredCredentials | null> {
    // Never bootstrap PC localhost session when running inside the standalone Android APK!
    if (this.isNativeApp()) {
      return null;
    }
    const host = window.location.hostname;
    if (host !== '127.0.0.1' && host !== 'localhost' && host !== '::1') {
      return null;
    }
    try {
      const resp = await fetch('/api/local/host-session', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
      });
      if (!resp.ok) return null;
      const data = await resp.json();
      if (!data?.session_token || !data?.device_secret) return null;
      const stored: StoredCredentials = {
        device_id: data.device_id,
        device_name: data.device_name,
        session_token: data.session_token,
        device_secret: data.device_secret,
        pc_id: data.pc_info.pc_id,
        pc_name: data.pc_info.pc_name,
        lan_ip: data.pc_info.lan_ip,
        http_port: data.pc_info.http_port,
        mac_address: data.pc_info.mac_address,
        interface_name: data.pc_info.interface_name,
        relay_url: data.pc_info.relay_url,
        permissions: data.permissions,
        session_disconnected: false,
      };
      this.saveCredentials(stored);
      return stored;
    } catch {
      return null;
    }
  }

  public async reconnectTrustedPC(targetPcId?: string): Promise<any> {
    const pcId = targetPcId || this.creds?.pc_id || Object.keys(this.savedPCs)[0];
    if (!pcId || !this.savedPCs[pcId]) {
      throw new Error('No paired PC credentials found to reconnect.');
    }
    const target = this.savedPCs[pcId];
    this.creds = target;
    if (target.lan_ip) {
      this.setTargetHost(target.lan_ip, target.http_port || 8765);
    }

    const cleanPath = '/api/auth/reconnect';
    const ts = (Date.now() / 1000).toFixed(3);
    const nonce =
      Math.random().toString(36).substring(2, 12) + '_' + Date.now().toString(36);
    const sig = hmacSha256Hex(target.device_secret, `${ts}:${nonce}:${cleanPath}`);
    const originPrefix = this.getDirectOriginUrl();

    const resp = await fetch(`${originPrefix}${cleanPath}`, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        'X-Device-Id': target.device_id,
        'X-Timestamp': ts,
        'X-Nonce': nonce,
        'X-Signature': sig,
      },
      body: JSON.stringify({ device_id: target.device_id }),
    });
    const data = await resp.json().catch(() => ({}));
    if (!resp.ok) {
      const detail = String(data.detail || `HTTP ${resp.status}`);
      const err: any = new Error(detail);
      err.status = resp.status;
      err.isDeviceRevoked = detail.includes('DEVICE_REVOKED');
      throw err;
    }

    const updated: StoredCredentials = {
      ...target,
      session_token: data.session_token,
      session_disconnected: false,
      lan_ip: data.pc_info?.lan_ip || target.lan_ip,
      http_port: data.pc_info?.http_port || target.http_port,
      permissions: data.permissions || target.permissions,
      last_connected_at: new Date().toISOString(),
    };
    this.saveCredentials(updated);
    return data;
  }

  public disconnectCurrentSessionOnly(): void {
    this.markSessionDisconnectedFromServer();
  }

  public forgetSavedPC(pcId: string): void {
    delete this.savedPCs[pcId];
    localStorage.setItem(SAVED_PCS_KEY, JSON.stringify(this.savedPCs));
    if (this.creds?.pc_id === pcId) {
      const remaining = this.getSavedPCs();
      if (remaining.length > 0) {
        this.switchActivePC(remaining[0].pc_id);
      } else {
        this.creds = null;
        localStorage.removeItem(CREDS_KEY);
        localStorage.removeItem(ACTIVE_PC_ID_KEY);
      }
    }
  }

  public clearCredentials(): void {
    this.disconnectCurrentSessionOnly();
  }

  public getWoLConfig(): SavedWoLConfig | null {
    return this.wolConfig;
  }

  public saveWoLConfig(w: SavedWoLConfig): void {
    this.wolConfig = w;
    localStorage.setItem(WOL_KEY, JSON.stringify(w));
  }

  public getConnectionPreference(): ConnectionPreference {
    return this.connPref;
  }

  public setConnectionPreference(pref: ConnectionPreference): void {
    this.connPref = pref;
    localStorage.setItem(PREF_KEY, pref);
  }

  public getDirectOriginUrl(): string {
    const th = this.getTargetHost();
    if (this.isNativeApp()) {
      if (th?.lan_ip) {
        return `http://${th.lan_ip}:${th.http_port || 8765}`;
      }
      return '';
    }

    const currentHost = window.location.hostname;
    if (
      this.creds?.lan_ip &&
      currentHost !== this.creds.lan_ip &&
      currentHost !== '127.0.0.1' &&
      currentHost !== 'localhost'
    ) {
      return `http://${this.creds.lan_ip}:${this.creds.http_port || 8765}`;
    }
    return '';
  }

  /**
   * Resolves relative API or asset paths (such as `/api/apps/icon/calc` or `/api/companion/info`)
   * so they work identically inside both the standalone Android APK and browser views.
   */
  public resolveUrl(path: string): string {
    if (!path) return '';
    if (path.startsWith('http://') || path.startsWith('https://') || path.startsWith('data:')) {
      return path;
    }
    const cleanPath = path.startsWith('/') ? path : `/${path}`;
    const originPrefix = this.getDirectOriginUrl();
    return `${originPrefix}${cleanPath}`;
  }

  public getWebSocketUrl(sessionToken: string): string {
    const encoded = encodeURIComponent(sessionToken);
    if (this.isNativeApp()) {
      const th = this.getTargetHost();
      if (th?.lan_ip) {
        return `ws://${th.lan_ip}:${th.http_port || 8765}/ws/remote?token=${encoded}`;
      }
    }
    const directOrigin = this.getDirectOriginUrl();
    if (directOrigin.startsWith('http://')) {
      return `${directOrigin.replace(/^http:/, 'ws:')}/ws/remote?token=${encoded}`;
    }
    if (directOrigin.startsWith('https://')) {
      return `${directOrigin.replace(/^https:/, 'wss:')}/ws/remote?token=${encoded}`;
    }
    const proto = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
    return `${proto}//${window.location.host}/ws/remote?token=${encoded}`;
  }

  public getRelayBaseUrl(): string {
    if (this.creds?.relay_url) return this.creds.relay_url.replace(/\/$/, '');
    if (this.wolConfig?.relay_url) return this.wolConfig.relay_url.replace(/\/$/, '');
    const th = this.getTargetHost();
    if (this.isNativeApp() && th?.lan_ip) {
      return `http://${th.lan_ip}:8766`;
    }
    const host = window.location.hostname || '127.0.0.1';
    return `http://${host}:8766`;
  }

  private buildSecurityHeaders(pathForSignature: string): Record<string, string> {
    const headers: Record<string, string> = {
      'Content-Type': 'application/json',
    };
    const activeCreds = this.getCredentials();
    if (activeCreds) {
      const ts = (Date.now() / 1000).toFixed(3);
      const nonce =
        Math.random().toString(36).substring(2, 12) +
        '_' +
        Date.now().toString(36);
      const cleanPath = pathForSignature.split('?')[0];
      const sig = hmacSha256Hex(
        activeCreds.device_secret,
        `${ts}:${nonce}:${cleanPath}`
      );
      headers['Authorization'] = `Bearer ${activeCreds.session_token}`;
      headers['X-Device-Id'] = activeCreds.device_id;
      headers['X-Timestamp'] = ts;
      headers['X-Nonce'] = nonce;
      headers['X-Signature'] = sig;
    }
    return headers;
  }

  public async downloadBlob(path: string, timeoutMs: number = 30000): Promise<Blob> {
    const cleanPath = path.startsWith('/') ? path : `/${path}`;
    const pathWithoutQuery = cleanPath.split('?')[0];
    const headers = this.buildSecurityHeaders(pathWithoutQuery);
    delete headers['Content-Type'];

    const ctrl = new AbortController();
    const timer = setTimeout(() => ctrl.abort(), timeoutMs);
    const originPrefix = this.getDirectOriginUrl();
    try {
      const resp = await fetch(`${originPrefix}${cleanPath}`, {
        method: 'GET',
        headers,
        signal: ctrl.signal,
      });
      if (!resp.ok) {
        const errData = await resp.json().catch(() => ({}));
        throw new Error(errData.detail || `Download failed (HTTP ${resp.status})`);
      }
      return await resp.blob();
    } finally {
      clearTimeout(timer);
    }
  }

  public async request<T = any>(
    path: string,
    options: {
      method?: string;
      body?: any;
      useRelayOverride?: boolean;
      timeoutMs?: number;
    } = {}
  ): Promise<T> {
    const method = options.method || 'GET';
    const cleanPath = path.startsWith('/') ? path : `/${path}`;
    const pathWithoutQuery = cleanPath.split('?')[0];
    const headers = this.buildSecurityHeaders(pathWithoutQuery);
    const bodyStr = options.body !== undefined ? JSON.stringify(options.body) : undefined;
    const timeoutMs = options.timeoutMs || 7000;

    const tryDirect = async (): Promise<T> => {
      const originPrefix = this.getDirectOriginUrl();
      if (this.isNativeApp() && !originPrefix) {
        throw new Error('No PC connected yet. Discover your PC on Wi-Fi or scan its QR code.');
      }
      const ctrl = new AbortController();
      const timer = setTimeout(() => ctrl.abort(), timeoutMs);
      try {
        const resp = await fetch(`${originPrefix}${cleanPath}`, {
          method,
          headers,
          body: bodyStr,
          signal: ctrl.signal,
        });
        const data = await resp.json().catch(() => ({}));
        if (!resp.ok) {
          const detailStr = String(data.detail || `HTTP ${resp.status}`);
          const err: any = new Error(detailStr);
          err.status = resp.status;
          err.data = data;
          err.isSessionDisconnected = detailStr.includes('SESSION_DISCONNECTED');
          err.isDeviceRevoked = detailStr.includes('DEVICE_REVOKED');
          throw err;
        }
        this.lastActiveMode = data._connection_mode || 'LOCAL_LAN';
        return data as T;
      } finally {
        clearTimeout(timer);
      }
    };

    const tryRelay = async (): Promise<T> => {
      const pcId = this.creds?.pc_id || this.wolConfig?.pc_id;
      if (!pcId) {
        throw new Error('No PC ID configured for Remote Relay access.');
      }
      const relayBase = this.getRelayBaseUrl();
      const relayUrl = `${relayBase}/api/relay/${pcId}/forward${cleanPath}`;
      const ctrl = new AbortController();
      const timer = setTimeout(() => ctrl.abort(), timeoutMs + 3000);
      try {
        const resp = await fetch(relayUrl, {
          method,
          headers,
          body: bodyStr,
          signal: ctrl.signal,
        });
        const data = await resp.json().catch(() => ({}));
        if (!resp.ok) {
          const detailStr = String(data.detail || `Relay HTTP ${resp.status}`);
          const err: any = new Error(detailStr);
          err.status = resp.status;
          err.data = data;
          err.isSessionDisconnected = detailStr.includes('SESSION_DISCONNECTED');
          err.isDeviceRevoked = detailStr.includes('DEVICE_REVOKED');
          throw err;
        }
        this.lastActiveMode = 'REMOTE_RELAY';
        return data as T;
      } finally {
        clearTimeout(timer);
      }
    };

    if (options.useRelayOverride || this.connPref === 'REMOTE_RELAY') {
      return await tryRelay();
    }

    if (this.connPref === 'LOCAL_LAN') {
      return await tryDirect();
    }

    try {
      return await tryDirect();
    } catch (err: any) {
      if (err && typeof err.status === 'number' && err.status >= 400 && err.status < 500) {
        throw err;
      }
      if (this.creds?.pc_id) {
        return await tryRelay();
      }
      throw err;
    }
  }
}

export const apiClient = new NexusApiClient();
