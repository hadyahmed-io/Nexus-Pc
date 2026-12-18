import React, { useState, useEffect } from 'react';
import {
  QrCode,
  RefreshCw,
  Network,
  CheckCircle2,
  Clock,
  HelpCircle,
  Copy,
  Smartphone,
  Download,
} from 'lucide-react';
import { isNativeAndroidApp } from '../api/nativeBridge';

interface InstantQRSectionProps {
  localDashboard: any;
  onRefreshDashboard: () => void;
  showToast: (msg: string) => void;
}

export const InstantQRSection: React.FC<InstantQRSectionProps> = ({
  localDashboard,
  onRefreshDashboard,
  showToast,
}) => {
  const [countdown, setCountdown] = useState<number>(
    localDashboard?.pairing_session?.ttl_seconds ?? 300
  );
  const [showNetworkHelp, setShowNetworkHelp] = useState<boolean>(false);
  const [apkStatus, setApkStatus] = useState<{
    available: boolean;
    size_bytes?: number;
    download_url?: string;
  }>({ available: false });

  useEffect(() => {
    if (isNativeAndroidApp()) return;
    fetch('/api/android/apk-status')
      .then((r) => (r.ok ? r.json() : { available: false }))
      .then((data) => setApkStatus(data))
      .catch(() => {});
  }, []);

  useEffect(() => {
    if (localDashboard?.pairing_session?.ttl_seconds !== undefined) {
      setCountdown(localDashboard.pairing_session.ttl_seconds);
    }
  }, [
    localDashboard?.pairing_session?.pairing_token,
    localDashboard?.pairing_session?.ttl_seconds,
  ]);

  // Live 1-second countdown timer with automatic refresh at 0
  useEffect(() => {
    const timer = setInterval(() => {
      setCountdown((prev) => {
        if (prev <= 1) {
          fetch('/api/local/pairing/new-qr', { method: 'POST' })
            .then(() => onRefreshDashboard())
            .catch(() => {});
          return 300;
        }
        return prev - 1;
      });
    }, 1000);
    return () => clearInterval(timer);
  }, []);

  if (!localDashboard) return null;

  const ps = localDashboard.pairing_session || {};
  const activeIface = localDashboard.active_interface || ps.active_interface || {};
  const availableIfaces: any[] =
    localDashboard.available_interfaces || ps.available_interfaces || [];
  const pendingApprovals: any[] = localDashboard.pending_approvals || [];
  const totalTtl = localDashboard.pairing_ttl_seconds || 300;
  const pctRemaining = Math.max(0, Math.min(100, Math.round((countdown / totalTtl) * 100)));
  const directUrl =
    ps.direct_lan_url || `http://${localDashboard.lan_ip}:${localDashboard.http_port}`;

  const formatCountdown = (sec: number) => {
    const m = Math.floor(sec / 60);
    const s = sec % 60;
    return `${m}:${s.toString().padStart(2, '0')}`;
  };

  const handleRefreshQr = async () => {
    try {
      await fetch('/api/local/pairing/new-qr', { method: 'POST' });
      onRefreshDashboard();
      showToast('Generated a fresh Instant QR Code!');
    } catch (err: any) {
      showToast(err.message);
    }
  };

  const handleCopyUrl = async () => {
    try {
      await navigator.clipboard.writeText(directUrl);
      showToast(`Copied ${directUrl} to clipboard`);
    } catch {
      showToast(`LAN URL: ${directUrl}`);
    }
  };

  const handleSelectInterface = async (ifaceName: string) => {
    try {
      await fetch('/api/local/control', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          action: 'select_interface',
          interface_name: ifaceName,
        }),
      });
      onRefreshDashboard();
      showToast(`Switched QR network interface to ${ifaceName} and regenerated QR code!`);
    } catch (err: any) {
      showToast(err.message);
    }
  };

  const handleChangeTtl = async (ttlSec: number) => {
    try {
      await fetch('/api/local/control', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          action: 'set_pairing_ttl',
          ttl_seconds: ttlSec,
        }),
      });
      onRefreshDashboard();
      showToast(`Updated QR expiration period to ${ttlSec / 60} minutes.`);
    } catch (err: any) {
      showToast(err.message);
    }
  };

  const handleResolveApproval = async (reqId: string, approve: boolean, devName: string) => {
    try {
      await fetch('/api/local/pairing/resolve', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ request_id: reqId, approve }),
      });
      onRefreshDashboard();
      showToast(
        approve
          ? `Approved pairing for '${devName}'! Device is now trusted.`
          : `Rejected pairing request from '${devName}'.`
      );
    } catch (err: any) {
      showToast(err.message);
    }
  };

  return (
    <div
      className="card"
      style={{
        border: '1px solid var(--accent-border)',
        background:
          'radial-gradient(ellipse 65% 80% at 0% 0%, var(--accent-glow), transparent 65%), linear-gradient(155deg, #172033 0%, #0F1422 100%)',
      }}
    >
      <div className="card-header">
        <div>
          <div className="card-title">
            <QrCode size={19} color="var(--accent-light)" />
            <span>Instant QR Code Smartphone Connection</span>
          </div>
          <div className="card-subtitle">
            Scan with your smartphone camera to open the NexusPC control dashboard automatically—no manual IP typing required
          </div>
        </div>

          <div style={{ display: 'flex', gap: '8px', alignItems: 'center', flexWrap: 'wrap' }}>
            {!isNativeAndroidApp() && apkStatus.available && (
              <a
                href={apkStatus.download_url || '/download/NexusPC.apk'}
                download="NexusPC-Android.apk"
                className="btn btn-sm"
                style={{
                  textDecoration: 'none',
                  background: 'rgba(16, 185, 129, 0.14)',
                  borderColor: 'rgba(16, 185, 129, 0.38)',
                  color: '#34D399',
                }}
              >
                <Smartphone size={14} />
                <Download size={13} />
                <span>
                  Download Android APK
                  {apkStatus.size_bytes
                    ? ` (${(apkStatus.size_bytes / (1024 * 1024)).toFixed(1)} MB)`
                    : ''}
                </span>
              </a>
            )}
            <button type="button" className="btn btn-primary btn-sm" onClick={handleRefreshQr}>
              <RefreshCw size={14} /> Refresh QR Code
            </button>
          <button
            type="button"
            className={`icon-btn ${showNetworkHelp ? 'active' : ''}`}
            onClick={() => setShowNetworkHelp(!showNetworkHelp)}
            title="Network & Firewall Troubleshooting"
          >
            <HelpCircle size={16} />
          </button>
        </div>
      </div>

      {/* Main QR + Network Metadata Split Grid */}
      <div
        style={{
          display: 'grid',
          gridTemplateColumns: 'repeat(auto-fit, minmax(min(100%, 260px), 1fr))',
          gap: '16px',
          alignItems: 'stretch',
          minWidth: 0,
        }}
      >
        {/* Left Column: Prominent Scannable QR Code & Countdown */}
        <div
          style={{
            display: 'flex',
            flexDirection: 'column',
            alignItems: 'center',
            justifyContent: 'center',
            padding: '20px 16px',
            borderRadius: 'var(--radius-md)',
            background: 'rgba(9, 12, 20, 0.78)',
            border: '1px solid var(--border-subtle)',
            minWidth: 0,
          }}
        >
          <div className="qr-scanner-pedestal">
            {ps.qr_image_base64 ? (
              <img
                src={ps.qr_image_base64}
                alt="Scan to open NexusPC on your Smartphone"
                style={{
                  width: '196px',
                  height: '196px',
                  maxWidth: '100%',
                  borderRadius: '10px',
                  display: 'block',
                }}
              />
            ) : (
              <div
                style={{
                  width: '196px',
                  height: '196px',
                  display: 'flex',
                  alignItems: 'center',
                  justifyContent: 'center',
                }}
              >
                Generating QR...
              </div>
            )}
          </div>

          {/* Direct LAN URL + Copy Button */}
          <div
            style={{
              marginTop: '14px',
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'center',
              gap: '6px',
              flexWrap: 'wrap',
              maxWidth: '100%',
            }}
          >
            <span
              style={{
                padding: '5px 12px',
                borderRadius: '999px',
                background: 'var(--accent-subtle)',
                border: '1px solid var(--accent-border)',
                color: 'var(--accent-light)',
                fontFamily: 'var(--font-mono)',
                fontWeight: 700,
                fontSize: '0.8rem',
                maxWidth: '100%',
                overflowWrap: 'anywhere',
                textAlign: 'center',
              }}
            >
              {directUrl}
            </span>
            <button
              type="button"
              className="icon-btn"
              style={{ width: '30px', height: '30px' }}
              title="Copy LAN URL"
              onClick={handleCopyUrl}
            >
              <Copy size={13} />
            </button>
          </div>

          {/* Live QR Expiration Countdown Bar */}
          <div style={{ width: '100%', maxWidth: '240px', marginTop: '12px' }}>
            <div
              style={{
                display: 'flex',
                justifyContent: 'space-between',
                fontSize: '0.74rem',
                color: 'var(--text-secondary)',
                marginBottom: '4px',
              }}
            >
              <span style={{ display: 'flex', alignItems: 'center', gap: '4px' }}>
                <Clock size={12} color="var(--accent-light)" /> QR Expiration
              </span>
              <span
                style={{
                  fontWeight: 700,
                  color: countdown < 30 ? '#FBBF24' : 'var(--text-primary)',
                }}
              >
                {formatCountdown(countdown)} ({countdown}s)
              </span>
            </div>
            <div className="progress-track" style={{ height: '6px' }}>
              <div
                className={`progress-fill ${countdown < 30 ? 'amber' : ''}`}
                style={{ width: `${pctRemaining}%` }}
              />
            </div>
          </div>
        </div>

        {/* Right Column: PC Metadata, Active Network Interface & Approval Indicator */}
        <div style={{ display: 'flex', flexDirection: 'column', gap: '12px', minWidth: 0 }}>
          <div className="grid-2">
            <div className="metric-box">
              <div className="metric-label">PC Name</div>
              <div style={{ fontWeight: 700, fontSize: '0.94rem', marginTop: '3px' }}>
                {localDashboard.pc_name}
              </div>
            </div>

            <div className="metric-box">
              <div className="metric-label">Connection Status</div>
              <div
                style={{
                  fontWeight: 700,
                  fontSize: '0.86rem',
                  marginTop: '3px',
                  color: localDashboard.remote_access_paused ? '#FBBF24' : '#34D399',
                }}
              >
                {localDashboard.remote_access_paused
                  ? '⏸ Paused by User'
                  : '● Online (0.0.0.0:8765)'}
              </div>
            </div>

            <div className="metric-box">
              <div className="metric-label">Current LAN IPv4 & Port</div>
              <div
                style={{
                  fontWeight: 700,
                  fontSize: '0.9rem',
                  marginTop: '3px',
                  color: 'var(--accent-light)',
                  fontFamily: 'var(--font-mono)',
                }}
              >
                {localDashboard.lan_ip}:{localDashboard.http_port}
              </div>
            </div>

            <div className="metric-box">
              <div className="metric-label">Fallback 6-Digit Pairing Code</div>
              <div
                style={{
                  fontWeight: 800,
                  fontSize: '1.04rem',
                  marginTop: '3px',
                  color: '#34D399',
                  fontFamily: 'var(--font-mono)',
                  letterSpacing: '2px',
                }}
              >
                {ps.pairing_code || '------'}
              </div>
            </div>
          </div>

          {/* Active Network Adapter Indicator & Multi-Adapter Switcher */}
          <div
            style={{
              padding: '12px 14px',
              borderRadius: 'var(--radius-md)',
              background: 'var(--bg-input)',
              border: '1px solid var(--border-subtle)',
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'space-between',
              flexWrap: 'wrap',
              gap: '10px',
              minWidth: 0,
            }}
          >
            <div style={{ minWidth: 0, flex: '1 1 180px' }}>
              <div
                style={{
                  fontSize: '0.72rem',
                  color: 'var(--text-secondary)',
                  display: 'flex',
                  alignItems: 'center',
                  gap: '5px',
                }}
              >
                <Network size={13} color="var(--accent-light)" />
                <span>Active Network Interface:</span>
              </div>
              <div
                style={{
                  fontSize: '0.84rem',
                  fontWeight: 700,
                  marginTop: '2px',
                  overflowWrap: 'anywhere',
                }}
              >
                {activeIface.name || 'LAN'} ({activeIface.adapter_type || 'Network'} •{' '}
                {activeIface.ipv4 || localDashboard.lan_ip})
              </div>
            </div>

            <div
              style={{
                display: 'flex',
                gap: '8px',
                alignItems: 'center',
                flexWrap: 'wrap',
                maxWidth: '100%',
              }}
            >
              {availableIfaces.length > 1 && (
                <select
                  className="select-field"
                  style={{
                    width: 'auto',
                    maxWidth: '100%',
                    padding: '6px 10px',
                    fontSize: '0.76rem',
                  }}
                  value={activeIface.name || ''}
                  onChange={(e) => handleSelectInterface(e.target.value)}
                  title="Switch active network adapter for QR code"
                >
                  {availableIfaces.map((iface: any) => (
                    <option key={iface.name} value={iface.name}>
                      {iface.name} ({iface.adapter_type}: {iface.ipv4})
                    </option>
                  ))}
                </select>
              )}

              <select
                className="select-field"
                style={{
                  width: 'auto',
                  maxWidth: '100%',
                  padding: '6px 10px',
                  fontSize: '0.76rem',
                }}
                value={totalTtl}
                onChange={(e) => handleChangeTtl(Number(e.target.value))}
                title="Configure QR Expiration Period"
              >
                <option value={120}>TTL: 2m</option>
                <option value={300}>TTL: 5m</option>
                <option value={600}>TTL: 10m</option>
                <option value={900}>TTL: 15m</option>
              </select>
            </div>
          </div>

          {/* Pairing Approval Indicator */}
          {pendingApprovals.length === 0 ? (
            <div
              style={{
                padding: '12px 14px',
                borderRadius: 'var(--radius-md)',
                background: 'var(--status-success-subtle)',
                border: '1px solid rgba(16, 185, 129, 0.32)',
                display: 'flex',
                alignItems: 'flex-start',
                gap: '10px',
                minWidth: 0,
              }}
            >
              <CheckCircle2
                size={17}
                color="#34D399"
                style={{ flexShrink: 0, marginTop: '2px' }}
              />
              <div style={{ fontSize: '0.8rem', lineHeight: 1.45, overflowWrap: 'anywhere' }}>
                <b style={{ color: '#34D399' }}>Pairing Approval Indicator: Ready</b> — Point your smartphone camera at the QR code. First-time devices prompt here and in the PC System Tray for approval.
              </div>
            </div>
          ) : (
            <div style={{ display: 'flex', flexDirection: 'column', gap: '8px' }}>
              {pendingApprovals.map((req: any) => (
                <div
                  key={req.request_id}
                  style={{
                    padding: '12px 14px',
                    borderRadius: 'var(--radius-md)',
                    background: 'var(--status-warning-subtle)',
                    border: '1px solid rgba(245, 158, 11, 0.45)',
                    display: 'flex',
                    alignItems: 'center',
                    justifyContent: 'space-between',
                    flexWrap: 'wrap',
                    gap: '10px',
                    minWidth: 0,
                  }}
                >
                  <div style={{ minWidth: 0, flex: '1 1 200px' }}>
                    <div style={{ fontWeight: 700, fontSize: '0.86rem', color: '#FBBF24' }}>
                      Incoming QR Scan Request: {req.device_name}
                    </div>
                    <div
                      style={{
                        fontSize: '0.75rem',
                        color: 'var(--text-primary)',
                        marginTop: '2px',
                      }}
                    >
                      Platform: {req.platform} • IP: <code>{req.ip_address}</code> • PIN:{' '}
                      <b style={{ color: 'var(--accent-light)', fontFamily: 'var(--font-mono)' }}>
                        {req.verification_pin}
                      </b>
                    </div>
                  </div>
                  <div style={{ display: 'flex', gap: '8px', flexWrap: 'wrap' }}>
                    <button
                      type="button"
                      className="btn btn-emerald btn-sm"
                      onClick={() =>
                        handleResolveApproval(req.request_id, true, req.device_name)
                      }
                    >
                      Approve on PC
                    </button>
                    <button
                      type="button"
                      className="btn btn-danger btn-sm"
                      onClick={() =>
                        handleResolveApproval(req.request_id, false, req.device_name)
                      }
                    >
                      Reject
                    </button>
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      </div>

      {/* Helpful Network Troubleshooting Panel */}
      {showNetworkHelp && (
        <div
          style={{
            marginTop: '14px',
            padding: '14px',
            borderRadius: '10px',
            background: '#090C14',
            border: '1px solid var(--border-subtle)',
            fontSize: '0.8rem',
            color: '#CBD5E1',
            display: 'flex',
            flexDirection: 'column',
            gap: '6px',
          }}
        >
          <div style={{ fontWeight: 700, color: 'var(--accent-light)' }}>
            Troubleshooting Smartphone-to-PC Local Network Connectivity:
          </div>
          <div>
            1. <b>Same Local Network:</b> Ensure your smartphone is connected to the same Wi-Fi router/subnet as this PC (<code>{localDashboard.lan_ip}</code>), not a Guest Wi-Fi with AP Client Isolation enabled.
          </div>
          <div>
            2. <b>Multiple Network Adapters:</b> If your PC has both Ethernet, Wi-Fi, or virtual/VPN adapters active, use the adapter selector above to choose the interface matching your phone's subnet.
          </div>
          <div>
            3. <b>Windows Firewall (Private Profile Only):</b> Ensure your Windows network profile is set to <b>Private</b> (Settings → Network & Internet → Properties → Private network).
            {localDashboard.firewall_status?.elevated_command && (
              <div style={{ marginTop: '4px', color: '#94A3B8' }}>
                Private Firewall Rule Command:{' '}
                <code>{localDashboard.firewall_status.elevated_command}</code>
              </div>
            )}
          </div>
        </div>
      )}
    </div>
  );
};
