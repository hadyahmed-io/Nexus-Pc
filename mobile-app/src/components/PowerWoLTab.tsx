import React, { useState, useEffect } from 'react';
import {
  Power,
  RotateCcw,
  Moon,
  HardDrive,
  Lock,
  LogOut,
  Zap,
  AlertTriangle,
  ShieldAlert,
  Terminal,
  Save,
  Play,
  XCircle,
  ChevronLeft,
  ChevronRight,
} from 'lucide-react';
import { apiClient } from '../api/client';
import {
  isNativeAndroidApp,
  sendNativeOfflineWakeOnLan,
  triggerHapticTap,
} from '../api/nativeBridge';

interface PowerWoLTabProps {
  powerStatus: any;
  isOnline: boolean;
  onRefreshStatus: () => void;
  showToast: (msg: string) => void;
}

export const PowerWoLTab: React.FC<PowerWoLTabProps> = ({
  powerStatus,
  isOnline,
  onRefreshStatus,
  showToast,
}) => {
  const [shutdownDelay, setShutdownDelay] = useState<number>(60);
  const [dryRunMode, setDryRunMode] = useState<boolean>(false);
  const [confirmModal, setConfirmModal] = useState<{
    open: boolean;
    command: string;
    title: string;
    warning: string;
  } | null>(null);

  // Wake-on-LAN Diagnostics & 7-Step Wizard State
  const [wolDiag, setWolDiag] = useState<any>(null);
  const [wizardStep, setWizardStep] = useState<number>(1);
  const [customMac, setCustomMac] = useState<string>('');
  const [customBroadcast, setCustomBroadcast] = useState<string>('255.255.255.255');
  const [selectedAdapter, setSelectedAdapter] = useState<string>('');
  const [wolTestResult, setWolTestResult] = useState<any>(null);
  const [adapterEnableResult, setAdapterEnableResult] = useState<any>(null);
  const [loadingWol, setLoadingWol] = useState<boolean>(false);

  const loadWolDiagnostics = async () => {
    setLoadingWol(true);
    try {
      const data = await apiClient.request('/api/wol/diagnostics');
      setWolDiag(data);
      if (data.primary_mac && !customMac) setCustomMac(data.primary_mac);
      if (data.broadcast_ip) setCustomBroadcast(data.broadcast_ip);
      if (data.adapters?.length > 0 && !selectedAdapter) {
        setSelectedAdapter(data.adapters[0].name);
      }
    } catch {
      const saved = apiClient.getWoLConfig();
      if (saved) {
        setCustomMac(saved.mac_address);
        setCustomBroadcast(saved.broadcast_ip);
      }
    } finally {
      setLoadingWol(false);
    }
  };

  useEffect(() => {
    loadWolDiagnostics();
  }, []);

  const executePowerCommand = async (command: string, delaySec: number = 30) => {
    setConfirmModal(null);
    try {
      const res = await apiClient.request('/api/power/command', {
        method: 'POST',
        body: {
          command,
          delay_seconds: delaySec,
          dry_run: dryRunMode,
          reason: 'Initiated from NexusPC Smartphone Remote',
        },
      });
      showToast(res.message || `Executed ${command}`);
      onRefreshStatus();
    } catch (err: any) {
      showToast(`Power command failed: ${err.message}`);
    }
  };

  const triggerWakeOnLan = async () => {
    triggerHapticTap('heavy');
    try {
      const creds = apiClient.getCredentials() || apiClient.getPairedDeviceRecord();
      const savedWol = apiClient.getWoLConfig();
      const targetMac = customMac || creds?.mac_address || savedWol?.mac_address || '';
      const targetBroadcast =
        customBroadcast || savedWol?.broadcast_ip || '255.255.255.255';

      // True Native Android Offline UDP Broadcast (works even when PC is completely powered off!)
      if (isNativeAndroidApp() && !isOnline && targetMac) {
        const nativeRes = sendNativeOfflineWakeOnLan(targetMac, targetBroadcast, 9);
        if (nativeRes.ok) {
          setWolTestResult({
            success: true,
            mac_address: nativeRes.mac_address || targetMac,
            packet_size_bytes: nativeRes.packet_size_bytes || 102,
            targets_sent: nativeRes.targets || [targetBroadcast, '255.255.255.255'],
            listener_verified: false,
          });
          showToast(
            `Offline UDP Magic Packet (102 bytes) broadcast directly over Wi-Fi to ${targetMac}!`
          );
          return;
        }
      }

      if (isOnline) {
        const res = await apiClient.request('/api/wol/wake', {
          method: 'POST',
          body: {
            mac_address: customMac,
            broadcast_ip: customBroadcast,
          },
        });
        setWolTestResult(res);
        showToast(
          res.listener_verified
            ? `Magic Packet sent & VERIFIED by PC listener (${res.mac_address})!`
            : `Magic Packet dispatched to ${res.mac_address} (${res.packet_size_bytes} bytes).`
        );
        loadWolDiagnostics();
      } else {
        const creds = apiClient.getCredentials();
        const savedWol = apiClient.getWoLConfig();
        const pcId = creds?.pc_id || savedWol?.pc_id;
        if (!pcId) {
          showToast('Please pair with your PC or save a WoL configuration first.');
          return;
        }
        const relayBase = apiClient.getRelayBaseUrl();
        const resp = await fetch(`${relayBase}/api/relay/${pcId}/wol`, {
          method: 'POST',
          headers: {
            'Content-Type': 'application/json',
            Authorization: `Bearer ${creds?.session_token || 'saved_wol_session_token_valid'}`,
          },
          body: JSON.stringify({
            mac_address: customMac || savedWol?.mac_address,
            broadcast_ip: customBroadcast || savedWol?.broadcast_ip || '255.255.255.255',
          }),
        });
        const data = await resp.json();
        if (!resp.ok) throw new Error(data.detail || 'Gateway WoL failed');
        setWolTestResult(data);
        showToast(`Wake-on-LAN Magic Packet sent via Home Gateway to ${data.mac_address}!`);
      }
    } catch (err: any) {
      showToast(`Wake-on-LAN error: ${err.message}`);
    }
  };

  const handleEnableAdapterWol = async () => {
    if (!selectedAdapter) return;
    try {
      const res = await apiClient.request('/api/wol/enable-adapter', {
        method: 'POST',
        body: { adapter_name: selectedAdapter },
      });
      setAdapterEnableResult(res);
      showToast(res.message);
      loadWolDiagnostics();
    } catch (err: any) {
      showToast(err.message);
    }
  };

  const handleSaveWolProfile = async () => {
    try {
      const res = await apiClient.request('/api/wol/save-config', {
        method: 'POST',
        body: {
          mac_address: customMac,
          broadcast_ip: customBroadcast,
          adapter_name: selectedAdapter,
          udp_port: 9,
          verified_test_passed: Boolean(wolTestResult?.listener_verified || wolTestResult?.success),
        },
      });
      const creds = apiClient.getCredentials();
      apiClient.saveWoLConfig({
        ...res.config,
        pc_id: creds?.pc_id || '',
        relay_url: apiClient.getRelayBaseUrl(),
      });
      showToast('Wake-on-LAN configuration saved to both Smartphone and PC!');
      loadWolDiagnostics();
    } catch (err: any) {
      showToast(`Could not save WoL config: ${err.message}`);
    }
  };

  const effectiveOnline = isOnline !== undefined ? isOnline : true;
  const pState = powerStatus?.power_state || (effectiveOnline ? 'ONLINE_AWAKE' : 'UNREACHABLE');

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: '16px', minWidth: 0 }}>
      {/* Active Shutdown Countdown Banner */}
      {powerStatus?.shutdown_scheduled && (
        <div
          className="card"
          style={{
            background: 'var(--status-danger-subtle)',
            borderColor: 'rgba(239, 68, 68, 0.5)',
          }}
        >
          <div className="card-header" style={{ marginBottom: '8px' }}>
            <div className="card-title" style={{ color: '#F87171' }}>
              <AlertTriangle size={20} />
              <span>
                Windows {powerStatus.shutdown_action === 'restart' ? 'Restart' : 'Shutdown'} in
                Progress ({powerStatus.shutdown_remaining_seconds}s remaining)
              </span>
            </div>
            <button
              type="button"
              className="btn btn-primary btn-sm"
              onClick={() => executePowerCommand('cancel_shutdown')}
            >
              <XCircle size={15} /> Cancel Shutdown Now
            </button>
          </div>
          <p className="card-subtitle">Reason: {powerStatus.shutdown_reason || 'Remote command'}</p>
        </div>
      )}

      {/* Power State & Session Status Card */}
      <div className="card">
        <div className="card-header">
          <div>
            <div className="card-title">
              <Power size={18} color="var(--accent-light)" />
              <span>Power State & Session Status</span>
            </div>
            <div className="card-subtitle">
              Distinguishes between an unreachable PC and an intentionally sleeping or powered-off PC
            </div>
          </div>

          <button
            type="button"
            className="toggle-pill-label"
            onClick={() => setDryRunMode(!dryRunMode)}
            title="Safe Verification Mode validates Win32 API calls & state transitions without turning off your screen during testing"
          >
            <span>Safe Test Mode (Dry-Run)</span>
            <span className={`toggle-switch ${dryRunMode ? 'on' : ''}`} />
          </button>
        </div>

        <div className="grid-3" style={{ marginBottom: '14px' }}>
          <div className="metric-box">
            <div className="metric-label">Current Power State</div>
            <div
              style={{
                fontSize: '0.95rem',
                fontWeight: 700,
                marginTop: '4px',
                color: '#34D399',
              }}
            >
              {pState.replace(/_/g, ' ')}
            </div>
          </div>
          <div className="metric-box">
            <div className="metric-label">Last Intended State</div>
            <div style={{ fontSize: '0.88rem', fontWeight: 700, marginTop: '4px' }}>
              {powerStatus?.last_intended_action || 'ONLINE_AWAKE'}
            </div>
          </div>
          <div className="metric-box">
            <div className="metric-label">Battery / AC Status</div>
            <div style={{ fontSize: '0.88rem', fontWeight: 700, marginTop: '4px' }}>
              {powerStatus?.battery?.present
                ? `${powerStatus.battery.percent}% (${
                    powerStatus.battery.power_plugged ? 'Plugged In' : 'On Battery'
                  })`
                : 'Desktop AC Power'}
            </div>
          </div>
        </div>

        {/* Configurable Shutdown Delay Row */}
        <div
          style={{
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'space-between',
            flexWrap: 'wrap',
            gap: '10px',
            padding: '12px 14px',
            borderRadius: 'var(--radius-md)',
            background: 'var(--bg-input)',
            border: '1px solid var(--border-subtle)',
            marginBottom: '14px',
          }}
        >
          <span style={{ fontSize: '0.8rem', color: 'var(--text-secondary)', fontWeight: 600 }}>
            Configurable Shutdown / Restart Delay:
          </span>
          <div style={{ display: 'flex', gap: '6px', flexWrap: 'wrap' }}>
            {[0, 30, 60, 300, 900].map((sec) => (
              <button
                type="button"
                key={sec}
                className={`btn btn-sm ${shutdownDelay === sec ? 'btn-primary' : ''}`}
                onClick={() => setShutdownDelay(sec)}
              >
                {sec === 0 ? 'Immediate (5s)' : sec < 60 ? `${sec}s` : `${sec / 60}m`}
              </button>
            ))}
          </div>
        </div>

        {/* Balanced Power Control Tiles */}
        <div className="grid-3">
          <button
            type="button"
            className="action-tile"
            style={{ borderColor: 'rgba(16, 185, 129, 0.35)' }}
            onClick={triggerWakeOnLan}
          >
            <div
              className="tile-icon"
              style={{ background: 'var(--status-success-subtle)', color: '#34D399' }}
            >
              <Zap size={19} />
            </div>
            <div style={{ minWidth: 0 }}>
              <div className="tile-title">Wake PC (WoL)</div>
              <div className="tile-desc">Send 102-byte Magic Packet</div>
            </div>
          </button>

          <button
            type="button"
            className="action-tile"
            onClick={() => executePowerCommand('lock')}
          >
            <div className="tile-icon">
              <Lock size={19} />
            </div>
            <div style={{ minWidth: 0 }}>
              <div className="tile-title">Lock PC</div>
              <div className="tile-desc">Require Windows Sign-In</div>
            </div>
          </button>

          <button
            type="button"
            className="action-tile"
            onClick={() =>
              setConfirmModal({
                open: true,
                command: 'sleep',
                title: 'Put PC to Sleep?',
                warning:
                  'Your PC will enter low-power Sleep mode. Active network streams will pause until woken.',
              })
            }
          >
            <div
              className="tile-icon"
              style={{ background: 'var(--status-warning-subtle)', color: '#FBBF24' }}
            >
              <Moon size={19} />
            </div>
            <div style={{ minWidth: 0 }}>
              <div className="tile-title">Sleep</div>
              <div className="tile-desc">Suspend session to RAM</div>
            </div>
          </button>

          <button
            type="button"
            className="action-tile"
            onClick={() =>
              setConfirmModal({
                open: true,
                command: 'hibernate',
                title: 'Hibernate Windows?',
                warning: powerStatus?.hibernation_supported
                  ? 'Saves your session to disk and powers off the PC.'
                  : 'Note: Hibernation (S4) is currently reported as disabled on this PC; Windows will report status accordingly.',
              })
            }
          >
            <div className="tile-icon">
              <HardDrive size={19} />
            </div>
            <div style={{ minWidth: 0 }}>
              <div className="tile-title">Hibernate</div>
              <div className="tile-desc">
                {powerStatus?.hibernation_supported ? 'Supported & Ready' : 'Check S4 Support'}
              </div>
            </div>
          </button>

          <button
            type="button"
            className="action-tile"
            onClick={() =>
              setConfirmModal({
                open: true,
                command: 'logout',
                title: 'Log Out of Windows Account?',
                warning:
                  'WARNING: Signing out will close all open applications in your Windows account. Any unsaved work may be lost!',
              })
            }
          >
            <div
              className="tile-icon"
              style={{ background: 'var(--status-warning-subtle)', color: '#FBBF24' }}
            >
              <LogOut size={19} />
            </div>
            <div style={{ minWidth: 0 }}>
              <div className="tile-title">Log Out</div>
              <div className="tile-desc">Sign out of current account</div>
            </div>
          </button>

          <button
            type="button"
            className="action-tile"
            onClick={() =>
              setConfirmModal({
                open: true,
                command: 'restart',
                title: `Restart Windows PC (${shutdownDelay}s delay)?`,
                warning:
                  'Windows will close open programs and restart. Ensure any unsaved documents are saved.',
              })
            }
          >
            <div className="tile-icon">
              <RotateCcw size={19} />
            </div>
            <div style={{ minWidth: 0 }}>
              <div className="tile-title">Restart PC</div>
              <div className="tile-desc">Reboot Windows ({shutdownDelay}s delay)</div>
            </div>
          </button>
        </div>

        <div style={{ marginTop: '12px', display: 'flex', gap: '10px', flexWrap: 'wrap' }}>
          <button
            type="button"
            className="btn btn-danger"
            style={{ flex: '1 1 220px', minHeight: '42px' }}
            onClick={() =>
              setConfirmModal({
                open: true,
                command: 'shutdown',
                title: `Shut Down Windows PC (${shutdownDelay}s delay)?`,
                warning: `Your PC will shut down after ${
                  shutdownDelay === 0 ? 5 : shutdownDelay
                } seconds. You can cancel the shutdown during the countdown.`,
              })
            }
          >
            <Power size={17} /> Shut Down PC ({shutdownDelay === 0 ? '5s' : `${shutdownDelay}s`})
          </button>
          {powerStatus?.shutdown_scheduled && (
            <button
              type="button"
              className="btn btn-emerald"
              onClick={() => executePowerCommand('cancel_shutdown')}
            >
              Cancel Pending Shutdown
            </button>
          )}
        </div>
      </div>

      {/* 7-Step Guided Wake-on-LAN Setup & Diagnostic Wizard */}
      <div className="card">
        <div className="card-header">
          <div>
            <div className="card-title">
              <Zap size={18} color="#34D399" />
              <span>Guided Wake-on-LAN (WoL) Configuration & Diagnostics Wizard</span>
            </div>
            <div className="card-subtitle">
              Step-by-step hardware inspection, BIOS guidance, and live Magic Packet verification
            </div>
          </div>
          <span className={`pill-badge ${wolDiag?.overall_ready ? 'online' : 'sleeping'}`}>
            {wolDiag?.overall_ready ? 'WoL Configured & Verified' : 'Setup Recommended'}
          </span>
        </div>

        {/* Stepper Bar */}
        <div
          className="apps-recent-rail"
          style={{
            paddingBottom: '8px',
            marginBottom: '14px',
          }}
        >
          {[
            { step: 1, label: '1. Adapter Check' },
            { step: 2, label: '2. Board & OS' },
            { step: 3, label: '3. Driver Enable' },
            { step: 4, label: '4. BIOS/UEFI' },
            { step: 5, label: '5. MAC & Network' },
            { step: 6, label: '6. Test Packet' },
            { step: 7, label: '7. Save & Alts' },
          ].map((s) => (
            <button
              type="button"
              key={s.step}
              className={`btn btn-sm ${wizardStep === s.step ? 'btn-primary' : ''}`}
              style={{ flexShrink: 0 }}
              onClick={() => setWizardStep(s.step)}
            >
              {s.label}
            </button>
          ))}
        </div>

        {/* Wizard Step Contents */}
        <div
          style={{
            padding: '16px',
            borderRadius: 'var(--radius-md)',
            background: 'rgba(11, 15, 24, 0.78)',
            border: '1px solid var(--border-subtle)',
            minWidth: 0,
          }}
        >
          {wizardStep === 1 && (
            <div>
              <h4 style={{ marginBottom: '8px', color: 'var(--accent-light)' }}>
                Step 1: Network Adapter Wake-on-LAN Support Inspection
              </h4>
              <p className="card-subtitle" style={{ marginBottom: '12px' }}>
                Wake-on-LAN works reliably over wired Ethernet (802.3). Standard 802.11 Wi-Fi adapters usually power down during S5 shutdown.
              </p>
              {loadingWol ? (
                <p>Scanning Windows network adapters...</p>
              ) : (
                <div style={{ display: 'flex', flexDirection: 'column', gap: '10px' }}>
                  {(wolDiag?.adapters || []).map((ad: any) => (
                    <div
                      key={ad.name}
                      style={{
                        padding: '12px 14px',
                        borderRadius: 'var(--radius-md)',
                        background: 'var(--bg-card)',
                        border: `1px solid ${
                          ad.is_ethernet ? 'rgba(16,185,129,0.4)' : 'var(--border-subtle)'
                        }`,
                        minWidth: 0,
                      }}
                    >
                      <div
                        style={{
                          display: 'flex',
                          justifyContent: 'space-between',
                          flexWrap: 'wrap',
                          gap: '6px',
                          fontWeight: 700,
                        }}
                      >
                        <span style={{ overflowWrap: 'anywhere' }}>
                          {ad.name} — {ad.description}
                        </span>
                        <span
                          style={{
                            color: ad.is_ethernet ? '#34D399' : '#FBBF24',
                            fontSize: '0.77rem',
                          }}
                        >
                          {ad.is_ethernet
                            ? 'Wired Ethernet (Recommended)'
                            : ad.is_wifi
                            ? 'Wi-Fi (Limited WoL)'
                            : 'Adapter'}
                        </span>
                      </div>
                      <div
                        style={{
                          fontSize: '0.76rem',
                          color: 'var(--text-secondary)',
                          marginTop: '5px',
                          overflowWrap: 'anywhere',
                        }}
                      >
                        MAC: <code>{ad.mac_address}</code> • IPv4:{' '}
                        <code>{ad.ipv4_address || 'N/A'}</code> • Broadcast:{' '}
                        <code>{ad.broadcast_address}</code> • Driver Magic Packet:{' '}
                        <b>{String(ad.wol_magic_packet_enabled)}</b>
                      </div>
                      {ad.notes?.map((n: string, i: number) => (
                        <div
                          key={i}
                          style={{
                            fontSize: '0.74rem',
                            color: 'var(--text-primary)',
                            marginTop: '4px',
                            overflowWrap: 'anywhere',
                          }}
                        >
                          • {n}
                        </div>
                      ))}
                    </div>
                  ))}
                </div>
              )}
            </div>
          )}

          {wizardStep === 2 && (
            <div>
              <h4 style={{ marginBottom: '8px', color: 'var(--accent-light)' }}>
                Step 2: Motherboard & Windows Fast Startup Inspection
              </h4>
              <div className="grid-2" style={{ marginBottom: '12px' }}>
                <div className="metric-box">
                  <div className="metric-label">Detected Motherboard</div>
                  <div style={{ fontWeight: 700, marginTop: '4px' }}>
                    {wolDiag?.motherboard?.manufacturer} — {wolDiag?.motherboard?.product}
                  </div>
                </div>
                <div className="metric-box">
                  <div className="metric-label">Windows Fast Startup (HiberbootEnabled)</div>
                  <div
                    style={{
                      fontWeight: 700,
                      marginTop: '4px',
                      color: wolDiag?.fast_startup_enabled ? '#FBBF24' : '#34D399',
                    }}
                  >
                    {wolDiag?.fast_startup_enabled
                      ? 'Enabled (May block WoL from S5 Shutdown)'
                      : 'Disabled (Optimal for Wake-on-LAN)'}
                  </div>
                </div>
              </div>
              <p className="card-subtitle">
                Why this matters: When Windows 10/11 Fast Startup is enabled, shutting down places the kernel into a hybrid hibernation state (S4) where some NIC drivers disarm Wake-on-LAN. To disable Fast Startup, run <code>powercfg /h off</code> in an elevated Administrator prompt or uncheck "Turn on fast startup" in Control Panel → Power Options.
              </p>
            </div>
          )}

          {wizardStep === 3 && (
            <div>
              <h4 style={{ marginBottom: '8px', color: 'var(--accent-light)' }}>
                Step 3: Enable Windows Network Adapter Wake-on-LAN Settings
              </h4>
              <p className="card-subtitle" style={{ marginBottom: '12px' }}>
                Select your physical network adapter to enable "Wake on Magic Packet" via Windows PowerShell NetAdapter Power Management:
              </p>
              <div
                style={{
                  display: 'flex',
                  gap: '10px',
                  marginBottom: '12px',
                  flexWrap: 'wrap',
                }}
              >
                <select
                  className="select-field"
                  style={{ maxWidth: '300px' }}
                  value={selectedAdapter}
                  onChange={(e) => setSelectedAdapter(e.target.value)}
                >
                  {(wolDiag?.adapters || []).map((a: any) => (
                    <option key={a.name} value={a.name}>
                      {a.name} ({a.description})
                    </option>
                  ))}
                </select>
                <button
                  type="button"
                  className="btn btn-primary"
                  onClick={handleEnableAdapterWol}
                >
                  <Terminal size={16} /> Enable Wake-on-Magic-Packet on PC
                </button>
              </div>
              {adapterEnableResult && (
                <div
                  style={{
                    padding: '12px',
                    borderRadius: '8px',
                    background: 'var(--bg-card)',
                    fontSize: '0.8rem',
                  }}
                >
                  <div>{adapterEnableResult.message}</div>
                  {adapterEnableResult.manual_command && (
                    <div style={{ marginTop: '6px', color: 'var(--accent-light)' }}>
                      Elevated command: <code>{adapterEnableResult.manual_command}</code>
                    </div>
                  )}
                </div>
              )}
            </div>
          )}

          {wizardStep === 4 && (
            <div>
              <h4 style={{ marginBottom: '8px', color: 'var(--accent-light)' }}>
                Step 4: BIOS / UEFI Firmware Settings Checklist
              </h4>
              <p className="card-subtitle" style={{ marginBottom: '12px' }}>
                Enter your PC's BIOS/UEFI setup (press Del, F2, or F12 during boot) and verify these power settings for{' '}
                {wolDiag?.motherboard?.manufacturer || 'your motherboard'}:
              </p>
              <div style={{ display: 'flex', flexDirection: 'column', gap: '8px' }}>
                {(wolDiag?.bios_checklist || []).map((item: any, idx: number) => (
                  <div
                    key={idx}
                    style={{
                      padding: '10px 12px',
                      borderRadius: '8px',
                      background: 'var(--bg-card)',
                      display: 'flex',
                      justifyContent: 'space-between',
                      alignItems: 'center',
                      flexWrap: 'wrap',
                      gap: '12px',
                    }}
                  >
                    <div style={{ minWidth: 0, flex: '1 1 200px' }}>
                      <div style={{ fontWeight: 700, fontSize: '0.86rem' }}>{item.setting}</div>
                      <div style={{ fontSize: '0.75rem', color: '#94A3B8' }}>
                        {item.description}
                      </div>
                    </div>
                    <span className="pill-badge online">{item.recommended}</span>
                  </div>
                ))}
              </div>
            </div>
          )}

          {wizardStep === 5 && (
            <div>
              <h4 style={{ marginBottom: '8px', color: 'var(--accent-light)' }}>
                Step 5: Verify PC MAC Address & Subnet Broadcast Configuration
              </h4>
              <div className="grid-2">
                <div>
                  <label style={{ fontSize: '0.78rem', color: '#94A3B8', fontWeight: 600 }}>
                    Target PC MAC Address (XX:XX:XX:XX:XX:XX)
                  </label>
                  <input
                    className="input-field"
                    value={customMac}
                    onChange={(e) => setCustomMac(e.target.value)}
                    placeholder="AA:BB:CC:DD:EE:FF"
                    style={{ marginTop: '4px' }}
                  />
                </div>
                <div>
                  <label style={{ fontSize: '0.78rem', color: '#94A3B8', fontWeight: 600 }}>
                    Subnet Directed Broadcast IP
                  </label>
                  <input
                    className="input-field"
                    value={customBroadcast}
                    onChange={(e) => setCustomBroadcast(e.target.value)}
                    placeholder="192.168.1.255"
                    style={{ marginTop: '4px' }}
                  />
                </div>
              </div>
            </div>
          )}

          {wizardStep === 6 && (
            <div>
              <h4 style={{ marginBottom: '8px', color: 'var(--accent-light)' }}>
                Step 6: Live Wake-on-LAN Magic Packet Verification Test
              </h4>
              <p className="card-subtitle" style={{ marginBottom: '12px' }}>
                While the PC Companion is running, it listens on UDP diagnostic port{' '}
                {wolDiag?.diagnostic_listener_port || 48556} to verify that your 102-byte IEEE
                802.3 Magic Packet arrives intact over the network!
              </p>
              <button type="button" className="btn btn-emerald" onClick={triggerWakeOnLan}>
                <Play size={16} /> Send & Verify Test Magic Packet Now
              </button>
              {wolTestResult && (
                <div
                  style={{
                    marginTop: '12px',
                    padding: '12px',
                    borderRadius: '8px',
                    background: 'rgba(16, 185, 129, 0.12)',
                    border: '1px solid rgba(16, 185, 129, 0.4)',
                    fontSize: '0.82rem',
                  }}
                >
                  <div style={{ fontWeight: 700, color: '#34D399' }}>
                    ✓ Magic Packet Dispatched ({wolTestResult.packet_size_bytes} bytes) — MAC:{' '}
                    {wolTestResult.mac_address}
                  </div>
                  <div style={{ marginTop: '4px', color: '#CBD5E1' }}>
                    Targets: {(wolTestResult.targets_sent || []).join(', ')}
                  </div>
                  <div style={{ marginTop: '4px', color: 'var(--accent-light)' }}>
                    PC Listener Verification:{' '}
                    {wolTestResult.listener_verified
                      ? `CONFIRMED (Total received: ${wolTestResult.listener_total_received})`
                      : 'Dispatched via UDP Broadcast'}
                  </div>
                </div>
              )}
            </div>
          )}

          {wizardStep === 7 && (
            <div>
              <h4 style={{ marginBottom: '8px', color: 'var(--accent-light)' }}>
                Step 7: Save Configuration & Hardware Limitations / Alternatives
              </h4>
              <button
                type="button"
                className="btn btn-primary"
                style={{ marginBottom: '14px' }}
                onClick={handleSaveWolProfile}
              >
                <Save size={16} /> Save Wake-on-LAN Profile for Future Use
              </button>
              <div
                style={{
                  fontSize: '0.78rem',
                  color: '#94A3B8',
                  display: 'flex',
                  flexDirection: 'column',
                  gap: '6px',
                }}
              >
                <div style={{ fontWeight: 700, color: '#F8FAFC' }}>
                  Important Hardware Notes & Supported Alternatives:
                </div>
                {(wolDiag?.limitations_and_alternatives || []).map((note: string, idx: number) => (
                  <div key={idx}>• {note}</div>
                ))}
              </div>
            </div>
          )}

          {/* Wizard Prev / Next Navigation Footer */}
          <div
            style={{
              marginTop: '16px',
              paddingTop: '12px',
              borderTop: '1px solid var(--border-subtle)',
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'space-between',
              gap: '8px',
              flexWrap: 'wrap',
            }}
          >
            <button
              type="button"
              className="btn btn-sm"
              disabled={wizardStep <= 1}
              onClick={() => setWizardStep((s) => Math.max(1, s - 1))}
            >
              <ChevronLeft size={14} /> Previous Step
            </button>
            <span style={{ fontSize: '0.73rem', color: 'var(--text-muted)', fontWeight: 600 }}>
              Step {wizardStep} of 7
            </span>
            <button
              type="button"
              className="btn btn-primary btn-sm"
              disabled={wizardStep >= 7}
              onClick={() => setWizardStep((s) => Math.min(7, s + 1))}
            >
              Next Step <ChevronRight size={14} />
            </button>
          </div>
        </div>
      </div>

      {/* Confirmation Modal for Destructive Power Operations */}
      {confirmModal && confirmModal.open && (
        <div className="modal-backdrop">
          <div className="modal-card">
            <div className="card-title" style={{ color: '#F87171', marginBottom: '10px' }}>
              <ShieldAlert size={20} />
              <span>{confirmModal.title}</span>
            </div>
            <p
              style={{
                fontSize: '0.86rem',
                color: '#CBD5E1',
                lineHeight: 1.5,
                marginBottom: '18px',
              }}
            >
              {confirmModal.warning}
            </p>
            <div style={{ display: 'flex', gap: '10px', justifyContent: 'flex-end' }}>
              <button type="button" className="btn" onClick={() => setConfirmModal(null)}>
                Cancel
              </button>
              <button
                type="button"
                className="btn btn-danger"
                onClick={() => executePowerCommand(confirmModal.command, shutdownDelay)}
              >
                Confirm {confirmModal.command.toUpperCase()}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
};
