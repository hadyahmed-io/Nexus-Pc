import React, { useState, useEffect, useRef } from 'react';
import jsQR from 'jsqr';
import {
  QrCode,
  Wifi,
  Camera,
  RefreshCw,
  Monitor,
  KeyRound,
  X,
  CheckCircle2,
  Zap,
} from 'lucide-react';
import { apiClient, detectSmartphoneName } from '../api/client';
import {
  consumeNativeScannedQr,
  discoverPcsOnLocalWifi,
  DiscoveredLanPC,
  hasNativeAndroidQrScanner,
  isNativeAndroidApp,
  launchNativeAndroidQrScanner,
  triggerHapticTap,
} from '../api/nativeBridge';

interface AndroidConnectModalProps {
  open: boolean;
  onClose: () => void;
  onPairedSuccess: (pcName: string) => void;
  onPendingApproval: (pending: {
    request_id: string;
    verification_pin: string;
    pc_name: string;
    device_name: string;
  }) => void;
  showToast: (msg: string) => void;
}

export const AndroidConnectModal: React.FC<AndroidConnectModalProps> = ({
  open,
  onClose,
  onPairedSuccess,
  onPendingApproval,
  showToast,
}) => {
  const [mode, setMode] = useState<'discover' | 'qr' | 'manual'>('discover');
  const [scanningWifi, setScanningWifi] = useState<boolean>(false);
  const [discovered, setDiscovered] = useState<DiscoveredLanPC[]>([]);
  const [selectedUnpairedPc, setSelectedUnpairedPc] = useState<DiscoveredLanPC | null>(null);

  // Manual IP + Port + 6-digit code
  const existingHost = apiClient.getTargetHost();
  const [hostIp, setHostIp] = useState<string>(existingHost?.lan_ip || '');
  const [hostPort, setHostPort] = useState<string>(String(existingHost?.http_port || 8765));
  const [pairingCode, setPairingCode] = useState<string>('');
  const [connecting, setConnecting] = useState<boolean>(false);

  // Camera QR Scanner state (Native ZXing + Browser WebRTC fallback)
  const videoRef = useRef<HTMLVideoElement | null>(null);
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const [cameraError, setCameraError] = useState<string | null>(null);
  const [nativeScanNote, setNativeScanNote] = useState<string>(
    'Tap below to open the native camera scanner and point it at the QR code on your PC.'
  );
  const usingNativeQrScanner = hasNativeAndroidQrScanner();

  const runWifiDiscovery = async () => {
    setScanningWifi(true);
    setSelectedUnpairedPc(null);
    triggerHapticTap('light');
    try {
      const pcs = await discoverPcsOnLocalWifi(2200);
      setDiscovered(pcs);
      if (pcs.length > 0 && !hostIp) {
        setHostIp(pcs[0].ip);
        setHostPort(String(pcs[0].http_port || 8765));
      }
    } finally {
      setScanningWifi(false);
    }
  };

  useEffect(() => {
    if (!open) {
      setSelectedUnpairedPc(null);
      return;
    }
    if (isNativeAndroidApp()) {
      runWifiDiscovery();
    }
  }, [open]);

  // Listen for native ZXing QR scan results when returning from camera activity
  useEffect(() => {
    if (!open) return;

    const tryConsumeNativeQr = () => {
      const scanned = consumeNativeScannedQr();
      if (scanned) {
        triggerHapticTap('heavy');
        handleScannedQrUrl(scanned);
      }
    };

    const onQrScanned = () => tryConsumeNativeQr();
    const onQrCancelled = () => {
      setNativeScanNote(
        'Camera scan cancelled. Tap Open Camera QR Scanner to try again, or choose Wi-Fi Scan / IP & Code.'
      );
    };
    const onFocusOrVisible = () => {
      if (document.visibilityState !== 'hidden') {
        tryConsumeNativeQr();
      }
    };

    window.addEventListener('nexuspc:qr-scanned', onQrScanned);
    window.addEventListener('nexuspc:qr-cancelled', onQrCancelled);
    window.addEventListener('focus', onFocusOrVisible);
    document.addEventListener('visibilitychange', onFocusOrVisible);
    tryConsumeNativeQr();

    return () => {
      window.removeEventListener('nexuspc:qr-scanned', onQrScanned);
      window.removeEventListener('nexuspc:qr-cancelled', onQrCancelled);
      window.removeEventListener('focus', onFocusOrVisible);
      document.removeEventListener('visibilitychange', onFocusOrVisible);
    };
  }, [open]);

  // Manage QR scanning when mode === 'qr' (Native Android ZXing vs Web Browser getUserMedia)
  useEffect(() => {
    if (!open || mode !== 'qr') return;

    if (usingNativeQrScanner) {
      setCameraError(null);
      setNativeScanNote(
        'Opening native Android QR camera scanner... Point at the QR code on your Windows PC.'
      );
      launchNativeAndroidQrScanner();
      return;
    }

    let stream: MediaStream | null = null;
    let rafId = 0;
    let stopped = false;

    const startCamera = async () => {
      setCameraError(null);
      if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
        setCameraError(
          'Browser camera API unavailable on insecure HTTP. Use Wi-Fi Auto-Discovery or IP & 6-Digit Code.'
        );
        return;
      }
      try {
        stream = await navigator.mediaDevices.getUserMedia({
          video: { facingMode: { ideal: 'environment' } },
          audio: false,
        });
        if (stopped) {
          stream.getTracks().forEach((t) => t.stop());
          return;
        }
        if (videoRef.current) {
          videoRef.current.srcObject = stream;
          await videoRef.current.play().catch(() => {});
        }

        const scanFrame = () => {
          if (stopped) return;
          const video = videoRef.current;
          const canvas = canvasRef.current;
          if (video && canvas && video.readyState === video.HAVE_ENOUGH_DATA) {
            const w = video.videoWidth;
            const h = video.videoHeight;
            if (w > 0 && h > 0) {
              canvas.width = w;
              canvas.height = h;
              const ctx = canvas.getContext('2d', { willReadFrequently: true });
              if (ctx) {
                ctx.drawImage(video, 0, 0, w, h);
                const imgData = ctx.getImageData(0, 0, w, h);
                const qr = jsQR(imgData.data, imgData.width, imgData.height, {
                  inversionAttempts: 'attemptBoth',
                });
                if (qr?.data) {
                  stopped = true;
                  triggerHapticTap('heavy');
                  handleScannedQrUrl(qr.data);
                  return;
                }
              }
            }
          }
          rafId = requestAnimationFrame(scanFrame);
        };

        rafId = requestAnimationFrame(scanFrame);
      } catch (err: any) {
        setCameraError(
          err?.message ||
            'Camera access denied. Grant camera permission or use Wi-Fi Auto-Discovery / 6-Digit Code.'
        );
      }
    };

    startCamera();

    return () => {
      stopped = true;
      cancelAnimationFrame(rafId);
      if (stream) {
        stream.getTracks().forEach((t) => t.stop());
      }
    };
  }, [open, mode, usingNativeQrScanner]);

  if (!open) return null;

  const submitPairRequest = async (params: {
    ip: string;
    port: number;
    pairingToken?: string;
    code?: string;
    pcId?: string;
  }) => {
    setConnecting(true);
    try {
      apiClient.setTargetHost(params.ip, params.port);

      // If this PC is already saved as trusted on this phone, try 1-tap HMAC reconnect first!
      if (params.pcId) {
        const existing = apiClient.getSavedPCById(params.pcId);
        if (existing) {
          existing.lan_ip = params.ip;
          existing.http_port = params.port;
          apiClient.saveCredentials(existing);
          try {
            const rec = await apiClient.reconnectTrustedPC(params.pcId);
            triggerHapticTap('heavy');
            onPairedSuccess(rec.pc_name || existing.pc_name);
            onClose();
            return;
          } catch {
            // Fall through to fresh pairing
          }
        }
      }

      const deviceName = detectSmartphoneName();
      const resp = await fetch(`http://${params.ip}:${params.port}/api/pair/request`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          pairing_code: params.code || '',
          pairing_token: params.pairingToken || undefined,
          device_name: deviceName,
          platform: isNativeAndroidApp() ? 'NexusPC Android App' : 'Android / Mobile',
        }),
      });
      const data = await resp.json().catch(() => ({}));
      if (!resp.ok) {
        throw new Error(data.detail || `Pairing rejected (HTTP ${resp.status})`);
      }

      if (data.status === 'APPROVED' && data.session_token) {
        apiClient.saveCredentials({
          device_id: data.device_id,
          device_name: data.device_name,
          session_token: data.session_token,
          device_secret: data.device_secret,
          pc_id: data.pc_info.pc_id,
          pc_name: data.pc_info.pc_name,
          lan_ip: data.pc_info.lan_ip || params.ip,
          http_port: data.pc_info.http_port || params.port,
          mac_address: data.pc_info.mac_address,
          interface_name: data.pc_info.interface_name,
          relay_url: data.pc_info.relay_url,
          permissions: data.permissions,
          session_disconnected: false,
        });
        triggerHapticTap('heavy');
        onPairedSuccess(data.pc_info.pc_name);
        onClose();
      } else if (data.status === 'PENDING_PC_APPROVAL') {
        onPendingApproval({
          request_id: data.request_id,
          verification_pin: data.verification_pin,
          pc_name: data.pc_name || 'Windows PC',
          device_name: deviceName,
        });
        showToast(
          `Approve connection on '${data.pc_name}' (PIN: ${data.verification_pin})`
        );
        onClose();
      }
    } catch (err: any) {
      showToast(`Connection failed: ${err.message}`);
    } finally {
      setConnecting(false);
    }
  };

  const handleScannedQrUrl = (rawText: string) => {
    try {
      const trimmed = rawText.trim();
      const parsed = new URL(trimmed.startsWith('http') ? trimmed : `http://${trimmed}`);
      const ip = parsed.hostname;
      const port = Number(parsed.port || 8765);
      const token = parsed.searchParams.get('pair') || parsed.searchParams.get('pair_token') || '';
      const code = parsed.searchParams.get('code') || '';
      const pcId = parsed.searchParams.get('pc_id') || '';
      if (!ip) {
        throw new Error('QR code does not contain a valid NexusPC LAN URL.');
      }
      setHostIp(ip);
      setHostPort(String(port));
      apiClient.setTargetHost(ip, port);

      if (!token && !code && !pcId) {
        setMode('manual');
        showToast(`Detected PC at ${ip}:${port}. Enter the 6-digit pairing code shown on your PC.`);
        return;
      }
      submitPairRequest({
        ip,
        port,
        pairingToken: token || undefined,
        code: code || undefined,
        pcId: pcId || undefined,
      });
    } catch {
      showToast('Invalid QR code. Scan the Instant QR code shown in NexusPC on your Windows PC.');
      setMode('discover');
    }
  };

  const handleSelectDiscoveredPc = async (pc: DiscoveredLanPC) => {
    triggerHapticTap('medium');
    setHostIp(pc.ip);
    setHostPort(String(pc.http_port || 8765));
    apiClient.setTargetHost(pc.ip, pc.http_port || 8765);

    const saved = apiClient.getSavedPCById(pc.pc_id);
    if (saved) {
      saved.lan_ip = pc.ip;
      saved.http_port = pc.http_port || 8765;
      apiClient.saveCredentials(saved);
      try {
        setConnecting(true);
        const rec = await apiClient.reconnectTrustedPC(pc.pc_id);
        onPairedSuccess(rec.pc_name || pc.pc_name);
        onClose();
        return;
      } catch {
        // Needs fresh pairing code or QR scan
      } finally {
        setConnecting(false);
      }
    }
    setSelectedUnpairedPc(pc);
    showToast(`Selected ${pc.pc_name} (${pc.ip}). Choose Scan QR or Enter 6-Digit Code.`);
  };

  return (
    <div className="modal-backdrop" onClick={onClose}>
      <div
        className="modal-card"
        style={{ maxWidth: '500px' }}
        onClick={(e) => e.stopPropagation()}
      >
        <div
          style={{
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'space-between',
            gap: '10px',
            marginBottom: '14px',
          }}
        >
          <div className="card-title">
            <QrCode size={19} color="var(--accent-light)" />
            <span>Connect to Windows PC</span>
          </div>
          <button
            type="button"
            className="icon-btn"
            style={{ width: '32px', height: '32px' }}
            onClick={onClose}
          >
            <X size={15} />
          </button>
        </div>

        {/* Mode Switcher */}
        <div
          className="segmented-control"
          style={{ width: '100%', display: 'grid', gridTemplateColumns: 'repeat(3, 1fr)', marginBottom: '16px' }}
        >
          <button
            type="button"
            className={`segment-btn ${mode === 'discover' ? 'active' : ''}`}
            style={{ justifyContent: 'center' }}
            onClick={() => setMode('discover')}
          >
            <Wifi size={14} />
            <span>Wi-Fi Scan</span>
          </button>
          <button
            type="button"
            className={`segment-btn ${mode === 'qr' ? 'active' : ''}`}
            style={{ justifyContent: 'center' }}
            onClick={() => setMode('qr')}
          >
            <Camera size={14} />
            <span>Scan QR</span>
          </button>
          <button
            type="button"
            className={`segment-btn ${mode === 'manual' ? 'active' : ''}`}
            style={{ justifyContent: 'center' }}
            onClick={() => setMode('manual')}
          >
            <KeyRound size={14} />
            <span>IP & Code</span>
          </button>
        </div>

        {/* TAB 1: AUTOMATIC UDP WI-FI PC DISCOVERY */}
        {mode === 'discover' && (
          <div style={{ display: 'flex', flexDirection: 'column', gap: '12px' }}>
            <div
              style={{
                display: 'flex',
                alignItems: 'center',
                justifyContent: 'space-between',
                gap: '8px',
                flexWrap: 'wrap',
              }}
            >
              <span style={{ fontSize: '0.79rem', color: 'var(--text-secondary)' }}>
                Automatically finds PCs running NexusPC on your Wi-Fi
              </span>
              <button
                type="button"
                className="btn btn-sm"
                disabled={scanningWifi}
                onClick={runWifiDiscovery}
              >
                <RefreshCw size={13} className={scanningWifi ? 'spin' : ''} />
                <span>{scanningWifi ? 'Scanning...' : 'Scan Wi-Fi'}</span>
              </button>
            </div>

            {discovered.length === 0 ? (
              <div
                style={{
                  padding: '22px 14px',
                  borderRadius: 'var(--radius-md)',
                  background: 'var(--bg-input)',
                  border: '1px solid var(--border-subtle)',
                  textAlign: 'center',
                  color: 'var(--text-secondary)',
                  fontSize: '0.81rem',
                }}
              >
                {scanningWifi
                  ? 'Scanning local Wi-Fi & Ethernet subnet for NexusPC...'
                  : 'No PC responded on LAN yet. Tap Scan QR below to pair with your camera, or enter IP & 6-digit code.'}
              </div>
            ) : (
              <div style={{ display: 'flex', flexDirection: 'column', gap: '8px' }}>
                {discovered.map((pc) => {
                  const isSaved = Boolean(apiClient.getSavedPCById(pc.pc_id));
                  const isSelectedUnpaired = selectedUnpairedPc?.pc_id === pc.pc_id;
                  return (
                    <div key={pc.pc_id || pc.ip} style={{ display: 'flex', flexDirection: 'column', gap: '8px' }}>
                      <button
                        type="button"
                        className="action-tile"
                        style={
                          isSelectedUnpaired
                            ? { borderColor: 'var(--accent-border)', background: 'var(--accent-subtle)' }
                            : undefined
                        }
                        disabled={connecting}
                        onClick={() => handleSelectDiscoveredPc(pc)}
                      >
                        <div className="tile-icon">
                          <Monitor size={19} />
                        </div>
                        <div style={{ minWidth: 0, flex: 1 }}>
                          <div
                            style={{
                              display: 'flex',
                              alignItems: 'center',
                              gap: '7px',
                              flexWrap: 'wrap',
                            }}
                          >
                            <span className="tile-title">{pc.pc_name}</span>
                            {isSaved && (
                              <span className="pill-badge online">
                                <CheckCircle2 size={11} /> Paired
                              </span>
                            )}
                          </div>
                          <div className="tile-desc">
                            {pc.ip}:{pc.http_port || 8765}
                            {pc.mac_address ? ` • ${pc.mac_address}` : ''}
                          </div>
                        </div>
                        <Zap size={16} color="var(--accent-light)" />
                      </button>

                      {isSelectedUnpaired && (
                        <div
                          className="grid-2"
                          style={{
                            padding: '10px',
                            borderRadius: 'var(--radius-md)',
                            background: 'var(--bg-input)',
                            border: '1px solid var(--accent-border)',
                          }}
                        >
                          <button
                            type="button"
                            className="btn btn-primary btn-sm"
                            style={{ width: '100%' }}
                            onClick={() => setMode('qr')}
                          >
                            <Camera size={14} /> Scan QR Code
                          </button>
                          <button
                            type="button"
                            className="btn btn-sm"
                            style={{ width: '100%' }}
                            onClick={() => setMode('manual')}
                          >
                            <KeyRound size={14} /> Enter 6-Digit Code
                          </button>
                        </div>
                      )}
                    </div>
                  );
                })}
              </div>
            )}

            <button
              type="button"
              className="btn btn-primary"
              style={{ width: '100%' }}
              onClick={() => setMode('qr')}
            >
              <Camera size={16} /> Scan PC QR Code with Camera
            </button>
          </div>
        )}

        {/* TAB 2: IN-APP LIVE CAMERA QR SCANNER */}
        {mode === 'qr' && (
          <div style={{ display: 'flex', flexDirection: 'column', gap: '12px', alignItems: 'center' }}>
            {usingNativeQrScanner ? (
              <div
                style={{
                  width: '100%',
                  padding: '22px 16px',
                  borderRadius: '18px',
                  background: 'var(--bg-input)',
                  border: '1px solid var(--accent-border)',
                  display: 'flex',
                  flexDirection: 'column',
                  alignItems: 'center',
                  textAlign: 'center',
                  gap: '12px',
                }}
              >
                <div
                  style={{
                    width: '56px',
                    height: '56px',
                    borderRadius: '16px',
                    background: 'var(--accent-subtle)',
                    border: '1px solid var(--accent-border)',
                    display: 'flex',
                    alignItems: 'center',
                    justifyContent: 'center',
                    color: 'var(--accent-light)',
                  }}
                >
                  <Camera size={26} />
                </div>
                <div style={{ fontSize: '0.88rem', fontWeight: 700, color: 'var(--text-primary)' }}>
                  Native Hardware QR Scanner Ready
                </div>
                <div style={{ fontSize: '0.78rem', color: 'var(--text-secondary)', lineHeight: 1.45 }}>
                  {nativeScanNote}
                </div>
                <button
                  type="button"
                  className="btn btn-primary"
                  style={{ width: '100%' }}
                  disabled={connecting}
                  onClick={() => {
                    triggerHapticTap('medium');
                    launchNativeAndroidQrScanner();
                  }}
                >
                  <Camera size={16} />
                  <span>{connecting ? 'Connecting to PC...' : 'Open Camera QR Scanner'}</span>
                </button>
                <button
                  type="button"
                  className="btn btn-sm"
                  style={{ width: '100%' }}
                  onClick={() => setMode('manual')}
                >
                  <KeyRound size={14} /> Or Enter IP & 6-Digit Code Manually
                </button>
              </div>
            ) : (
              <>
                <div
                  style={{
                    position: 'relative',
                    width: '100%',
                    maxWidth: '320px',
                    aspectRatio: '1 / 1',
                    borderRadius: '18px',
                    overflow: 'hidden',
                    background: '#05070C',
                    border: '2px solid var(--accent-border)',
                    display: 'flex',
                    alignItems: 'center',
                    justifyContent: 'center',
                  }}
                >
                  <video
                    ref={videoRef}
                    autoPlay
                    playsInline
                    muted
                    style={{ width: '100%', height: '100%', objectFit: 'cover' }}
                  />
                  <canvas ref={canvasRef} style={{ display: 'none' }} />
                  {cameraError && (
                    <div
                      style={{
                        position: 'absolute',
                        inset: 0,
                        padding: '18px',
                        display: 'flex',
                        alignItems: 'center',
                        justifyContent: 'center',
                        textAlign: 'center',
                        fontSize: '0.8rem',
                        color: '#F87171',
                        background: 'rgba(7, 9, 14, 0.92)',
                      }}
                    >
                      {cameraError}
                    </div>
                  )}
                </div>
                <div style={{ fontSize: '0.78rem', color: 'var(--text-secondary)', textAlign: 'center' }}>
                  Point your phone camera at the QR code in the NexusPC Windows tray window.
                </div>
              </>
            )}
          </div>
        )}

        {/* TAB 3: MANUAL PC IP & 6-DIGIT PAIRING CODE */}
        {mode === 'manual' && (
          <form
            onSubmit={(e) => {
              e.preventDefault();
              if (!hostIp.trim()) {
                showToast('Enter your PC LAN IPv4 address (e.g. 192.168.1.100)');
                return;
              }
              submitPairRequest({
                ip: hostIp.trim(),
                port: Number(hostPort) || 8765,
                code: pairingCode.trim(),
              });
            }}
            style={{ display: 'flex', flexDirection: 'column', gap: '12px' }}
          >
            <div className="grid-2">
              <div>
                <label style={{ fontSize: '0.75rem', color: 'var(--text-secondary)', fontWeight: 600 }}>
                  PC LAN IPv4 Address
                </label>
                <input
                  className="input-field"
                  style={{ marginTop: '4px', fontFamily: 'var(--font-mono)' }}
                  placeholder="192.168.1.100"
                  value={hostIp}
                  onChange={(e) => setHostIp(e.target.value)}
                />
              </div>
              <div>
                <label style={{ fontSize: '0.75rem', color: 'var(--text-secondary)', fontWeight: 600 }}>
                  Port
                </label>
                <input
                  className="input-field"
                  style={{ marginTop: '4px', fontFamily: 'var(--font-mono)' }}
                  placeholder="8765"
                  value={hostPort}
                  onChange={(e) => setHostPort(e.target.value)}
                />
              </div>
            </div>

            <div>
              <label style={{ fontSize: '0.75rem', color: 'var(--text-secondary)', fontWeight: 600 }}>
                6-Digit Pairing Code (Shown on PC)
              </label>
              <input
                className="input-field"
                style={{
                  marginTop: '4px',
                  fontFamily: 'var(--font-mono)',
                  fontSize: '1rem',
                  letterSpacing: '2px',
                }}
                placeholder="123456"
                value={pairingCode}
                onChange={(e) => setPairingCode(e.target.value)}
              />
            </div>

            <button
              type="submit"
              className="btn btn-primary"
              disabled={connecting}
              style={{ width: '100%' }}
            >
              <KeyRound size={15} />
              <span>{connecting ? 'Connecting to PC...' : 'Pair & Connect'}</span>
            </button>
          </form>
        )}
      </div>
    </div>
  );
};
