import React, { useState, useEffect, useRef, useCallback } from 'react';
import {
  Home,
  Power,
  Monitor,
  Grid,
  Volume2,
  Activity,
  Folder,
  Settings,
  Zap,
  Lock,
  Moon,
  RotateCcw,
  HardDrive,
  CheckCircle2,
  AlertTriangle,
  Smartphone,
  ShieldCheck,
  Cpu,
  QrCode,
  RefreshCw,
  Unplug,
  AppWindow,
  Bell,
  Play,
  Pause,
  SkipBack,
  SkipForward,
  MoreHorizontal,
  Radio,
  ChevronLeft,
  ChevronRight,
  LogOut,
  Clock,
  Upload,
  Search,
  Palette,
  X,
  Wifi,
} from 'lucide-react';
import { apiClient, detectSmartphoneName, StoredCredentials } from './api/client';
import {
  initNativeAndroidChrome,
  isNativeAndroidApp,
  sendNativeOfflineWakeOnLan,
  triggerHapticTap,
} from './api/nativeBridge';
import { AndroidConnectModal } from './components/AndroidConnectModal';
import { PowerWoLTab } from './components/PowerWoLTab';
import { RemoteDesktopTab } from './components/RemoteDesktopTab';
import { AppsTab, MediaTab, MonitorTab } from './components/AppsMediaMonitorTab';
import { FilesTab, SettingsTab } from './components/FilesAndSettingsTab';
import { InstantQRSection } from './components/InstantQRSection';

type StudioTheme = 'cobalt' | 'emerald' | 'violet' | 'amber';

const STUDIO_THEMES: { id: StudioTheme; label: string }[] = [
  { id: 'cobalt', label: 'Electric Cobalt' },
  { id: 'emerald', label: 'Cyber Emerald' },
  { id: 'violet', label: 'Titanium Violet' },
  { id: 'amber', label: 'Solar Gold' },
];

const RadialRing: React.FC<{ pct: number; color: string }> = ({ pct, color }) => {
  const clamped = Math.max(0, Math.min(100, Number.isFinite(pct) ? pct : 0));
  const dash = Math.round((clamped / 100) * 88);
  return (
    <svg width="28" height="28" viewBox="0 0 36 36" aria-hidden="true">
      <circle
        cx="18"
        cy="18"
        r="14"
        fill="none"
        stroke="rgba(255,255,255,0.08)"
        strokeWidth="4"
      />
      <circle
        cx="18"
        cy="18"
        r="14"
        fill="none"
        stroke={color}
        strokeWidth="4"
        strokeDasharray={`${dash} 88`}
        strokeLinecap="round"
        transform="rotate(-90 18 18)"
      />
    </svg>
  );
};

interface HorizontalScrollRailProps {
  label: string;
  railId?: string;
  actionButton?: React.ReactNode;
  children: React.ReactNode;
}

const HorizontalScrollRail: React.FC<HorizontalScrollRailProps> = ({
  label,
  railId,
  actionButton,
  children,
}) => {
  const trackRef = useRef<HTMLDivElement | null>(null);
  const [canScrollLeft, setCanScrollLeft] = useState(false);
  const [canScrollRight, setCanScrollRight] = useState(false);
  const [hasOverflow, setHasOverflow] = useState(false);
  const [isDragging, setIsDragging] = useState(false);

  const dragStateRef = useRef<{
    active: boolean;
    startX: number;
    startScrollLeft: number;
    moved: boolean;
  }>({
    active: false,
    startX: 0,
    startScrollLeft: 0,
    moved: false,
  });

  const updateScrollBounds = useCallback(() => {
    const el = trackRef.current;
    if (!el) return;
    const maxScroll = el.scrollWidth - el.clientWidth;
    setHasOverflow(maxScroll > 3);
    setCanScrollLeft(el.scrollLeft > 3);
    setCanScrollRight(el.scrollLeft < maxScroll - 3);
  }, []);

  useEffect(() => {
    const el = trackRef.current;
    if (!el) return;

    const rafId = requestAnimationFrame(updateScrollBounds);
    let ro: ResizeObserver | null = null;
    if (typeof ResizeObserver !== 'undefined') {
      ro = new ResizeObserver(() => updateScrollBounds());
      ro.observe(el);
      Array.from(el.children).forEach((child) => ro?.observe(child));
    }
    window.addEventListener('resize', updateScrollBounds);

    const handleWheel = (e: WheelEvent) => {
      const maxScroll = el.scrollWidth - el.clientWidth;
      if (maxScroll <= 3) return;
      if (Math.abs(e.deltaX) >= Math.abs(e.deltaY)) return;
      if (
        (e.deltaY > 0 && el.scrollLeft < maxScroll - 2) ||
        (e.deltaY < 0 && el.scrollLeft > 2)
      ) {
        e.preventDefault();
        el.scrollLeft += e.deltaY;
        updateScrollBounds();
      }
    };

    el.addEventListener('wheel', handleWheel, { passive: false });

    return () => {
      cancelAnimationFrame(rafId);
      ro?.disconnect();
      window.removeEventListener('resize', updateScrollBounds);
      el.removeEventListener('wheel', handleWheel);
    };
  }, [updateScrollBounds]);

  useEffect(() => {
    const handleMouseMove = (e: MouseEvent) => {
      const st = dragStateRef.current;
      const el = trackRef.current;
      if (!st.active || !el) return;
      const dx = e.clientX - st.startX;
      if (!st.moved && Math.abs(dx) > 6) {
        st.moved = true;
        setIsDragging(true);
      }
      if (st.moved) {
        el.scrollLeft = st.startScrollLeft - dx;
        updateScrollBounds();
      }
    };

    const handleMouseUp = () => {
      if (!dragStateRef.current.active) return;
      dragStateRef.current.active = false;
      setIsDragging(false);
    };

    window.addEventListener('mousemove', handleMouseMove);
    window.addEventListener('mouseup', handleMouseUp);
    return () => {
      window.removeEventListener('mousemove', handleMouseMove);
      window.removeEventListener('mouseup', handleMouseUp);
    };
  }, [updateScrollBounds]);

  const handleMouseDown = (e: React.MouseEvent<HTMLDivElement>) => {
    if (e.button !== 0) return;
    const el = trackRef.current;
    if (!el) return;
    dragStateRef.current = {
      active: true,
      startX: e.clientX,
      startScrollLeft: el.scrollLeft,
      moved: false,
    };
  };

  const handleClickCapture = (e: React.MouseEvent<HTMLDivElement>) => {
    if (dragStateRef.current.moved) {
      e.preventDefault();
      e.stopPropagation();
      dragStateRef.current.moved = false;
    }
  };

  const scrollByDirection = (direction: -1 | 1) => {
    const el = trackRef.current;
    if (!el) return;
    const step = Math.max(220, Math.round(el.clientWidth * 0.72));
    el.scrollBy({ left: direction * step, behavior: 'smooth' });
  };

  return (
    <div className="section-block">
      <div className="section-header-row">
        <span className="section-label">{label}</span>
        <div style={{ display: 'flex', alignItems: 'center', gap: '8px', flexWrap: 'wrap' }}>
          {actionButton}
          {hasOverflow && (
            <div className="h-scroll-controls">
              <button
                type="button"
                className="h-scroll-arrow-btn"
                aria-label={`Scroll ${label} left`}
                disabled={!canScrollLeft}
                onClick={() => scrollByDirection(-1)}
              >
                <ChevronLeft size={15} />
              </button>
              <button
                type="button"
                className="h-scroll-arrow-btn"
                aria-label={`Scroll ${label} right`}
                disabled={!canScrollRight}
                onClick={() => scrollByDirection(1)}
              >
                <ChevronRight size={15} />
              </button>
            </div>
          )}
        </div>
      </div>

      <div className="h-scroll-shell">
        <div
          id={railId}
          ref={trackRef}
          className={`h-scroll-track ${isDragging ? 'is-dragging' : ''}`}
          onScroll={updateScrollBounds}
          onMouseDown={handleMouseDown}
          onClickCapture={handleClickCapture}
        >
          {children}
        </div>
      </div>
    </div>
  );
};

type TabId =
  | 'dashboard'
  | 'power'
  | 'desktop'
  | 'apps'
  | 'media'
  | 'monitor'
  | 'files'
  | 'settings'
  | 'more';

const TAB_TITLES: Record<TabId, string> = {
  dashboard: 'Home Overview',
  apps: 'Applications & Windows',
  desktop: 'Live Remote Desktop',
  media: 'Universal Media Center',
  files: 'File Manager & Upload',
  monitor: 'System Telemetry',
  power: 'Power & Wake-on-LAN',
  settings: 'Devices, QR & Security',
  more: 'System Utilities Hub',
};

export const App: React.FC = () => {
  const urlParams = new URLSearchParams(window.location.search);
  const rawTabParam = urlParams.get('tab') as TabId | null;
  const initialTab: TabId = rawTabParam || 'dashboard';
  const initialSection =
    urlParams.get('section') === 'running' ? 'running' : 'installed';

  const [activeTab, setActiveTab] = useState<TabId>(initialTab);
  const [moreSubTab, setMoreSubTab] = useState<'files' | 'monitor' | 'power' | 'settings'>(
    rawTabParam === 'monitor'
      ? 'monitor'
      : rawTabParam === 'power'
      ? 'power'
      : rawTabParam === 'settings'
      ? 'settings'
      : 'files'
  );
  const [appsInitialSection, setAppsInitialSection] = useState<'installed' | 'running'>(
    initialSection
  );
  const [toastMsg, setToastMsg] = useState<string | null>(null);

  // Studio Theme Personalization
  const [studioTheme, setStudioTheme] = useState<StudioTheme>(() => {
    const saved = localStorage.getItem('nexuspc_studio_theme') as StudioTheme | null;
    return saved && STUDIO_THEMES.some((t) => t.id === saved) ? saved : 'cobalt';
  });

  useEffect(() => {
    document.documentElement.setAttribute('data-theme', studioTheme);
    localStorage.setItem('nexuspc_studio_theme', studioTheme);
  }, [studioTheme]);

  const cycleStudioTheme = () => {
    const idx = STUDIO_THEMES.findIndex((t) => t.id === studioTheme);
    const next = STUDIO_THEMES[(idx + 1) % STUDIO_THEMES.length];
    setStudioTheme(next.id);
    showToast(`Theme switched to ${next.label}`);
  };

  // Command Palette (⌘K / Ctrl+K) & Native Android Connection Modal State
  const [cmdOpen, setCmdOpen] = useState<boolean>(false);
  const [connectModalOpen, setConnectModalOpen] = useState<boolean>(false);
  const [cmdQuery, setCmdQuery] = useState<string>('');
  const [cmdApps, setCmdApps] = useState<any[]>([]);
  const cmdInputRef = useRef<HTMLInputElement | null>(null);

  const initialCreds = apiClient.getCredentials();
  const [isAuthenticated, setIsAuthenticated] = useState<boolean>(
    Boolean(initialCreds && initialCreds.session_token && !initialCreds.session_disconnected)
  );
  const [isSessionDisconnected, setIsSessionDisconnected] = useState<boolean>(
    Boolean(initialCreds?.session_disconnected)
  );
  const [savedPCs, setSavedPCs] = useState<StoredCredentials[]>(apiClient.getSavedPCs());
  const [isOnline, setIsOnline] = useState<boolean>(false);
  const [connectionMode, setConnectionMode] = useState<string>('LOCAL_LAN');
  const [pcInfo, setPcInfo] = useState<any>(null);
  const [powerStatus, setPowerStatus] = useState<any>(null);
  const [quickMetrics, setQuickMetrics] = useState<any>(null);
  const [liveMedia, setLiveMedia] = useState<any>(null);
  const [localDashboard, setLocalDashboard] = useState<any>(null);
  const [showQrOnDashboard, setShowQrOnDashboard] = useState<boolean>(false);
  const [lastSeenTime, setLastSeenTime] = useState<string>('Just now');
  const [sessionDurationSec, setSessionDurationSec] = useState<number>(0);
  const [networkErrorMsg, setNetworkErrorMsg] = useState<string | null>(null);

  // Quick Power Confirmation Modal on Home Dashboard
  const [homePowerModal, setHomePowerModal] = useState<{
    command: 'shutdown' | 'restart' | 'sleep' | 'hibernate' | 'logout';
    title: string;
    description: string;
    delaySeconds: number;
  } | null>(null);

  // Instant QR Auto-Pairing State
  const [qrPendingApproval, setQrPendingApproval] = useState<{
    request_id: string;
    verification_pin: string;
    pc_name: string;
    device_name: string;
  } | null>(null);
  const qrHandledRef = useRef<boolean>(false);

  const showToast = (msg: string) => {
    setToastMsg(msg);
  };

  useEffect(() => {
    if (!toastMsg) return;
    const t = setTimeout(() => setToastMsg(null), 4200);
    return () => clearTimeout(t);
  }, [toastMsg]);

  // Global Ctrl+K / ⌘K Listener for Command Palette
  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k') {
        e.preventDefault();
        setCmdOpen((prev) => !prev);
      } else if (e.key === 'Escape' && cmdOpen) {
        setCmdOpen(false);
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [cmdOpen]);

  useEffect(() => {
    if (!cmdOpen) return;
    setCmdQuery('');
    setTimeout(() => cmdInputRef.current?.focus(), 40);
    if (isAuthenticated && cmdApps.length === 0) {
      apiClient
        .request('/api/apps/list')
        .then((res) => setCmdApps(res.apps || []))
        .catch(() => {});
    }
  }, [cmdOpen, isAuthenticated]);

  // Live 1-second connection duration ticker when authenticated
  useEffect(() => {
    if (!isAuthenticated) {
      setSessionDurationSec(0);
      return;
    }
    const t = setInterval(() => {
      setSessionDurationSec((prev) => prev + 1);
    }, 1000);
    return () => clearInterval(t);
  }, [isAuthenticated]);

  const formatDuration = (sec: number) => {
    if (!sec || sec < 0) return '00m 00s';
    const hrs = Math.floor(sec / 3600);
    const mins = Math.floor((sec % 3600) / 60);
    const s = sec % 60;
    if (hrs > 0) {
      return `${hrs}h ${mins.toString().padStart(2, '0')}m ${s.toString().padStart(2, '0')}s`;
    }
    return `${mins.toString().padStart(2, '0')}m ${s.toString().padStart(2, '0')}s`;
  };

  useEffect(() => {
    initNativeAndroidChrome();
    const onSharedFile = () => {
      setActiveTab('files');
    };
    window.addEventListener('nexuspc:shared-file', onSharedFile);
    return () => window.removeEventListener('nexuspc:shared-file', onSharedFile);
  }, []);

  const loadLocalHostDashboard = async () => {
    if (apiClient.isNativeApp()) return;
    try {
      const resp = await fetch('/api/local/dashboard');
      if (resp.ok) {
        const dash = await resp.json();
        setLocalDashboard(dash);
      }
    } catch {
      // Not on localhost
    }
  };

  // Handle Instant QR Scan URL (?pair=<token>&code=<code>&pc_id=<pc_id>) or Auto-Reconnect on Startup
  useEffect(() => {
    if (qrHandledRef.current) return;
    qrHandledRef.current = true;

    const handleStartupAndQrScan = async () => {
      const params = new URLSearchParams(window.location.search);
      const scannedToken = params.get('pair') || params.get('pair_token');
      const scannedCode = params.get('code') || '';
      const scannedPcId = params.get('pc_id') || '';

      let pubInfo: any = null;
      if (!apiClient.isNativeApp() || apiClient.getDirectOriginUrl()) {
        try {
          const resp = await fetch(apiClient.resolveUrl('/api/companion/info'));
          if (resp.ok) {
            pubInfo = await resp.json();
            setPcInfo(pubInfo);
            setIsOnline(true);
            setNetworkErrorMsg(null);
          }
        } catch {
          if (!apiClient.isNativeApp()) {
            setNetworkErrorMsg(
              'Cannot reach PC over the current network. Verify that your phone and PC are on the same Wi-Fi subnet and Windows Firewall allows Private LAN connections.'
            );
          }
        }
      }

      const targetPcId = scannedPcId || pubInfo?.pc_id || '';

      if (targetPcId) {
        const existingSaved = apiClient.getSavedPCById(targetPcId);
        if (existingSaved) {
          if (pubInfo?.lan_ip && existingSaved.lan_ip !== pubInfo.lan_ip) {
            existingSaved.lan_ip = pubInfo.lan_ip;
            existingSaved.http_port = pubInfo.http_port || 8765;
          }
          apiClient.saveCredentials(existingSaved);
          setSavedPCs(apiClient.getSavedPCs());

          if (scannedToken && (existingSaved.session_disconnected || !existingSaved.session_token)) {
            try {
              const reconnected = await apiClient.reconnectTrustedPC(targetPcId);
              setIsAuthenticated(true);
              setIsSessionDisconnected(false);
              setSavedPCs(apiClient.getSavedPCs());
              window.history.replaceState({}, document.title, window.location.pathname);
              showToast(`Reconnected to trusted PC '${reconnected.pc_name}'!`);
              refreshAllStatus();
              return;
            } catch {
              // Fall through to QR pairing if device was revoked
            }
          }

          if (!existingSaved.session_disconnected && existingSaved.session_token) {
            try {
              const sess = await apiClient.request('/api/auth/session');
              setIsAuthenticated(true);
              setIsSessionDisconnected(false);
              setPcInfo(sess.pc_info);
              setPowerStatus(sess.power_status);
              if (sess.duration_seconds !== undefined) {
                setSessionDurationSec(sess.duration_seconds);
              }
              if (scannedToken) {
                window.history.replaceState({}, document.title, window.location.pathname);
                showToast(`Automatically reconnected to trusted PC '${sess.pc_info.pc_name}'!`);
              }
              return;
            } catch (err: any) {
              if (err?.isSessionDisconnected) {
                setIsAuthenticated(false);
                setIsSessionDisconnected(true);
                setSavedPCs(apiClient.getSavedPCs());
                if (!scannedToken) return;
              }
            }
          } else if (!scannedToken) {
            setIsAuthenticated(false);
            setIsSessionDisconnected(true);
            return;
          }
        }
      }

      if (scannedToken || scannedCode) {
        window.history.replaceState({}, document.title, window.location.pathname);
        const autoDeviceName = detectSmartphoneName();
        try {
          const resp = await fetch(apiClient.resolveUrl('/api/pair/request'), {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
              pairing_code: scannedCode,
              pairing_token: scannedToken,
              device_name: autoDeviceName,
              platform: navigator.platform || 'Smartphone Browser',
            }),
          });
          const data = await resp.json();
          if (!resp.ok) {
            showToast(data.detail || 'QR code expired. Scan the refreshed QR code on your PC.');
            return;
          }

          if (data.status === 'APPROVED' && data.session_token) {
            apiClient.saveCredentials({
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
            });
            setSavedPCs(apiClient.getSavedPCs());
            setIsAuthenticated(true);
            setIsSessionDisconnected(false);
            showToast(`Instant QR Connected & Paired with ${data.pc_info.pc_name}!`);
            refreshAllStatus();
          } else if (data.status === 'PENDING_PC_APPROVAL') {
            setQrPendingApproval({
              request_id: data.request_id,
              verification_pin: data.verification_pin,
              pc_name: data.pc_name || pubInfo?.pc_name || 'Windows PC',
              device_name: autoDeviceName,
            });
            showToast(
              `QR Code Scanned! Approve connection on '${data.pc_name}' (PIN: ${data.verification_pin}).`
            );
            loadLocalHostDashboard();
          }
        } catch (err: any) {
          showToast(`QR connection error: ${err.message}`);
        }
      } else if (apiClient.getSavedPCs().length === 0) {
        if (apiClient.isNativeApp()) {
          setConnectModalOpen(true);
          return;
        }
        const boot = await apiClient.bootstrapLocalHostSession();
        if (boot) {
          setSavedPCs(apiClient.getSavedPCs());
          setIsAuthenticated(true);
          setIsSessionDisconnected(false);
          refreshAllStatus();
        }
      }
    };

    handleStartupAndQrScan();
  }, []);

  // Poll QR Pending Approval status
  useEffect(() => {
    if (!qrPendingApproval) return;
    const timer = setInterval(async () => {
      try {
        const resp = await fetch(
          apiClient.resolveUrl(`/api/pair/status/${qrPendingApproval.request_id}`)
        );
        if (!resp.ok) return;
        const data = await resp.json();
        if (data.status === 'APPROVED' && data.session_token) {
          clearInterval(timer);
          apiClient.saveCredentials({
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
          });
          setSavedPCs(apiClient.getSavedPCs());
          setQrPendingApproval(null);
          setIsAuthenticated(true);
          setIsSessionDisconnected(false);
          setSessionDurationSec(0);
          showToast(`Approved & Connected to ${data.pc_info.pc_name}!`);
          refreshAllStatus();
        } else if (data.status === 'REJECTED' || data.status === 'EXPIRED') {
          clearInterval(timer);
          setQrPendingApproval(null);
          showToast(`Pairing ${data.status.toLowerCase()}. Scan the refreshed QR code to retry.`);
        }
      } catch {
        // ignore network hiccup
      }
    }, 1500);
    return () => clearInterval(timer);
  }, [qrPendingApproval]);

  const handleServerSideSessionDisconnect = (reason?: string) => {
    apiClient.markSessionDisconnectedFromServer();
    setIsAuthenticated(false);
    setIsSessionDisconnected(true);
    setSavedPCs(apiClient.getSavedPCs());
    loadLocalHostDashboard();
    if (reason) {
      showToast(reason);
    }
  };

  const refreshAllStatus = async () => {
    loadLocalHostDashboard();

    if (!apiClient.isNativeApp() || apiClient.getDirectOriginUrl()) {
      try {
        const pubResp = await fetch(apiClient.resolveUrl('/api/companion/info'));
        if (pubResp.ok) {
          const pub = await pubResp.json();
          setPcInfo(pub);
          setIsOnline(true);
          setNetworkErrorMsg(null);
          setLastSeenTime(new Date().toLocaleTimeString());
        }
      } catch {
        setIsOnline(false);
      }
    }

    const currentCreds = apiClient.getCredentials();
    if (!currentCreds || currentCreds.session_disconnected || !currentCreds.session_token) {
      setIsAuthenticated(false);
      setIsSessionDisconnected(apiClient.isSessionDisconnected());
      return;
    }

    try {
      const [pStatus, mData, mediaRes] = await Promise.all([
        apiClient.request('/api/power/status'),
        apiClient.request('/api/system/metrics'),
        apiClient.request('/api/media/state'),
      ]);
      setPowerStatus(pStatus);
      setQuickMetrics(mData);
      setLiveMedia(mediaRes);
      setIsOnline(true);
      setIsAuthenticated(true);
      setIsSessionDisconnected(false);
      setConnectionMode(
        pStatus._connection_mode || apiClient.lastActiveMode || 'LOCAL_LAN'
      );
      setLastSeenTime(new Date().toLocaleTimeString());
    } catch (err: any) {
      if (err?.isSessionDisconnected) {
        handleServerSideSessionDisconnect(
          'Session disconnected. Tap Reconnect to start a new session.'
        );
      } else if (err?.isDeviceRevoked) {
        setIsAuthenticated(false);
        setIsSessionDisconnected(false);
        setSavedPCs(apiClient.getSavedPCs());
        showToast('Device authorization was revoked on the PC. Please pair again.');
      }
    }
  };

  useEffect(() => {
    refreshAllStatus();
    const interval = setInterval(refreshAllStatus, 3500);
    return () => clearInterval(interval);
  }, [isAuthenticated]);

  const handleDisconnectCurrentSession = async () => {
    await apiClient.disconnectCurrentSession();
    setIsAuthenticated(false);
    setIsSessionDisconnected(true);
    setSavedPCs(apiClient.getSavedPCs());
    await loadLocalHostDashboard();
    showToast(
      'Active session terminated. Your device remains paired — tap Reconnect anytime!'
    );
  };

  const handleOneTapReconnect = async (targetPcId?: string) => {
    const list = apiClient.getSavedPCs();
    const chosenId = targetPcId || apiClient.getCredentials()?.pc_id || list[0]?.pc_id;
    if (chosenId) {
      try {
        const updated = await apiClient.reconnectTrustedPC(chosenId);
        setIsAuthenticated(true);
        setIsSessionDisconnected(false);
        setSessionDurationSec(0);
        setSavedPCs(apiClient.getSavedPCs());
        await refreshAllStatus();
        showToast(`Reconnected to trusted PC '${updated.pc_name}'!`);
        return;
      } catch (err: any) {
        if (err?.isDeviceRevoked) {
          setSavedPCs(apiClient.getSavedPCs());
          showToast('Device was revoked on PC. Starting fresh pairing...');
        } else {
          showToast(`Reconnect notice: ${err.message}`);
          return;
        }
      }
    }
    handleQuickPair();
  };

  const handleQuickPair = async () => {
    if (apiClient.isNativeApp()) {
      setConnectModalOpen(true);
      return;
    }
    try {
      const dashResp = await fetch('/api/local/dashboard');
      if (!dashResp.ok) {
        setActiveTab('settings');
        return;
      }
      const dash = await dashResp.json();
      const code = dash.pairing_session?.pairing_code;
      const token = dash.pairing_session?.pairing_token;
      const pairResp = await fetch('/api/pair/request', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          pairing_code: code,
          pairing_token: token,
          device_name: detectSmartphoneName(),
          platform: 'Android / iOS Mobile',
        }),
      });
      const pairData = await pairResp.json();
      if (pairData.status === 'PENDING_PC_APPROVAL') {
        setQrPendingApproval({
          request_id: pairData.request_id,
          verification_pin: pairData.verification_pin,
          pc_name: dash.pc_name,
          device_name: detectSmartphoneName(),
        });
        loadLocalHostDashboard();
        showToast(`Approve pairing request (PIN ${pairData.verification_pin}) below!`);
      } else if (pairData.session_token) {
        apiClient.saveCredentials({
          device_id: pairData.device_id,
          device_name: pairData.device_name,
          session_token: pairData.session_token,
          device_secret: pairData.device_secret,
          pc_id: pairData.pc_info.pc_id,
          pc_name: pairData.pc_info.pc_name,
          lan_ip: pairData.pc_info.lan_ip,
          http_port: pairData.pc_info.http_port,
          mac_address: pairData.pc_info.mac_address,
          interface_name: pairData.pc_info.interface_name,
          relay_url: pairData.pc_info.relay_url,
          permissions: pairData.permissions,
          session_disconnected: false,
        });
        setSavedPCs(apiClient.getSavedPCs());
        setIsAuthenticated(true);
        setIsSessionDisconnected(false);
        setSessionDurationSec(0);
        showToast(`Paired & Authenticated with ${pairData.pc_info.pc_name}!`);
        refreshAllStatus();
      }
    } catch {
      setActiveTab('settings');
    }
  };

  const handleQuickPower = async (command: string) => {
    triggerHapticTap('medium');
    if (command === 'wake') {
      const paired = apiClient.getPairedDeviceRecord();
      const wolSaved = apiClient.getWoLConfig();
      const targetMac = paired?.mac_address || wolSaved?.mac_address || pcInfo?.mac_address || '';
      if (isNativeAndroidApp() && !isOnline && targetMac) {
        const res = sendNativeOfflineWakeOnLan(
          targetMac,
          wolSaved?.broadcast_ip || '255.255.255.255',
          9
        );
        if (res.ok) {
          showToast(`Offline Wi-Fi Magic Packet sent to ${targetMac}!`);
          return;
        }
      }
      try {
        const res = await apiClient.request('/api/wol/wake', {
          method: 'POST',
          body: {},
        });
        showToast(`Magic Packet sent to ${res.mac_address} (${res.packet_size_bytes} bytes)!`);
      } catch (err: any) {
        if (isNativeAndroidApp() && targetMac) {
          const fallback = sendNativeOfflineWakeOnLan(targetMac, '255.255.255.255', 9);
          if (fallback.ok) {
            showToast(`Offline Wi-Fi Magic Packet broadcast to ${targetMac}!`);
            return;
          }
        }
        showToast(err.message);
      }
      return;
    }

    if (!isAuthenticated) {
      showToast('Session is disconnected. Tap Reconnect first to send power commands.');
      return;
    }

    if (command === 'lock') {
      try {
        const res = await apiClient.request('/api/power/command', {
          method: 'POST',
          body: { command: 'lock' },
        });
        showToast(res.message);
      } catch (err: any) {
        showToast(err.message);
      }
      return;
    }

    if (command === 'sleep') {
      setHomePowerModal({
        command: 'sleep',
        title: 'Put PC into Sleep Mode?',
        description:
          'Your Windows PC will immediately enter low-power Sleep mode. You can wake it up remotely using Wake-on-LAN.',
        delaySeconds: 0,
      });
    } else if (command === 'hibernate') {
      setHomePowerModal({
        command: 'hibernate',
        title: 'Hibernate Windows PC?',
        description:
          'Windows will save your session to disk and power down completely.',
        delaySeconds: 0,
      });
    } else if (command === 'restart') {
      setHomePowerModal({
        command: 'restart',
        title: 'Restart Windows PC?',
        description:
          'Windows will close all running applications and reboot.',
        delaySeconds: 5,
      });
    } else if (command === 'shutdown') {
      setHomePowerModal({
        command: 'shutdown',
        title: 'Shut Down Windows PC?',
        description:
          'Windows will shut down after the configured countdown. You can cancel a delayed shutdown from the Power screen.',
        delaySeconds: 30,
      });
    } else if (command === 'logout') {
      setHomePowerModal({
        command: 'logout',
        title: 'Sign Out of Windows Session?',
        description:
          'Windows will close running user applications and sign out of the current desktop account.',
        delaySeconds: 0,
      });
    }
  };

  const executeConfirmedHomePower = async () => {
    if (!homePowerModal) return;
    const { command, delaySeconds } = homePowerModal;
    setHomePowerModal(null);
    try {
      const res = await apiClient.request('/api/power/command', {
        method: 'POST',
        body: {
          command,
          delay_seconds: delaySeconds,
          force_close_apps: false,
        },
      });
      showToast(res.message);
      refreshAllStatus();
    } catch (err: any) {
      showToast(err.message);
    }
  };

  const handleQuickMediaTransport = async (
    e: React.MouseEvent,
    command: 'previous' | 'play_pause' | 'pause' | 'next'
  ) => {
    e.stopPropagation();
    const act = liveMedia?.active_session;
    try {
      const res = await apiClient.request('/api/media/transport', {
        method: 'POST',
        body: {
          command,
          session_id: act?.session_id,
        },
      });
      if (res.state) setLiveMedia(res.state);
    } catch (err: any) {
      showToast(err.message);
    }
  };

  const handleCommandLaunchApp = async (appId: string, appName: string) => {
    setCmdOpen(false);
    try {
      const res = await apiClient.request('/api/apps/launch', {
        method: 'POST',
        body: { app_id: appId, activate_existing: false },
      });
      showToast(res.message || `Launched ${appName} on PC`);
    } catch (err: any) {
      showToast(`Launch failed: ${err.message}`);
    }
  };

  const displayPcName =
    pcInfo?.pc_name ||
    apiClient.getPairedDeviceRecord()?.pc_name ||
    localDashboard?.pc_name ||
    'Windows PC';

  const displayOsName =
    quickMetrics?.os?.os_Caption ||
    (quickMetrics?.os?.system
      ? `${quickMetrics.os.system} ${quickMetrics.os.release} (${quickMetrics.os.version})`
      : 'Windows 10 / 11 Workstation');

  const cpuPct = Number(quickMetrics?.cpu?.usage_percent ?? 0);
  const ramPct = Number(quickMetrics?.ram?.percent ?? 0);
  const primaryDisk = quickMetrics?.disks?.[0];
  const diskPct = Number(primaryDisk?.percent ?? 0);

  const isMoreActive =
    activeTab === 'more' ||
    activeTab === 'files' ||
    activeTab === 'monitor' ||
    activeTab === 'power' ||
    activeTab === 'settings';

  const activeMediaSession = liveMedia?.active_session;
  const showMiniPlayer =
    isAuthenticated &&
    activeMediaSession &&
    activeMediaSession.title &&
    activeTab !== 'dashboard' &&
    activeTab !== 'media' &&
    activeTab !== 'desktop';

  // Build Command Palette filtered items
  const normalizedCmd = cmdQuery.trim().toLowerCase();
  const cmdBaseItems = [
    {
      id: 'nav_home',
      label: 'Go to Home Overview',
      hint: 'Navigation',
      run: () => setActiveTab('dashboard'),
    },
    {
      id: 'nav_remote',
      label: 'Open Live Remote Desktop & Trackpad',
      hint: 'Navigation',
      run: () => setActiveTab('desktop'),
    },
    {
      id: 'nav_apps',
      label: 'Browse Installed PC Applications',
      hint: 'Navigation',
      run: () => {
        setAppsInitialSection('installed');
        setActiveTab('apps');
      },
    },
    {
      id: 'nav_wins',
      label: 'Manage Active Desktop Windows',
      hint: 'Navigation',
      run: () => {
        setAppsInitialSection('running');
        setActiveTab('apps');
      },
    },
    {
      id: 'nav_media',
      label: 'Open Universal Media Center & Mixer',
      hint: 'Navigation',
      run: () => setActiveTab('media'),
    },
    {
      id: 'nav_files',
      label: 'Upload & Transfer Shared Files',
      hint: 'Navigation',
      run: () => setActiveTab('files'),
    },
    {
      id: 'nav_mon',
      label: 'Inspect Hardware & System Telemetry',
      hint: 'Navigation',
      run: () => setActiveTab('monitor'),
    },
    {
      id: 'act_lock',
      label: 'Lock Windows Workstation Immediately',
      hint: 'Power Action',
      run: () => handleQuickPower('lock'),
    },
    {
      id: 'act_wake',
      label: 'Send Wake-on-LAN Magic Packet',
      hint: 'Power Action',
      run: () => handleQuickPower('wake'),
    },
    {
      id: 'act_sleep',
      label: 'Put Windows PC to Sleep',
      hint: 'Power Action',
      run: () => handleQuickPower('sleep'),
    },
    {
      id: 'act_theme',
      label: 'Cycle Studio Accent Theme',
      hint: 'Appearance',
      run: () => cycleStudioTheme(),
    },
  ].filter(
    (item) =>
      !normalizedCmd ||
      item.label.toLowerCase().includes(normalizedCmd) ||
      item.hint.toLowerCase().includes(normalizedCmd)
  );

  const cmdMatchingApps = cmdApps
    .filter((a) =>
      normalizedCmd
        ? a.name.toLowerCase().includes(normalizedCmd) ||
          (a.category || '').toLowerCase().includes(normalizedCmd)
        : Boolean(a.is_favorite)
    )
    .slice(0, 6);

  return (
    <div className="nexus-shell">
      {/* STUDIO LEFT SIDEBAR FOR TABLET & DESKTOP (>= 900px) */}
      <aside className="nexus-sidebar">
        <div className="sidebar-brand">
          <div className="brand-mark">
            <Smartphone size={19} />
          </div>
          <div style={{ minWidth: 0, flex: 1 }}>
            <div
              style={{
                fontWeight: 800,
                fontSize: '0.98rem',
                letterSpacing: '-0.02em',
                display: 'flex',
                alignItems: 'center',
                gap: '6px',
              }}
            >
              <span>NexusPC</span>
              <span
                style={{
                  fontSize: '0.62rem',
                  fontWeight: 700,
                  padding: '1px 6px',
                  borderRadius: '999px',
                  background: 'var(--accent-subtle)',
                  color: 'var(--accent-light)',
                  border: '1px solid var(--accent-border)',
                }}
              >
                STUDIO
              </span>
            </div>
            <div
              style={{
                fontSize: '0.72rem',
                color: 'var(--text-secondary)',
                whiteSpace: 'nowrap',
                overflow: 'hidden',
                textOverflow: 'ellipsis',
              }}
            >
              {displayPcName} • {pcInfo?.lan_ip || 'LAN'}
            </div>
          </div>
        </div>

        <button
          type="button"
          className="sidebar-cmd-trigger"
          onClick={() => setCmdOpen(true)}
        >
          <span style={{ display: 'inline-flex', alignItems: 'center', gap: '7px' }}>
            <Search size={14} />
            <span>Quick Command...</span>
          </span>
          <span className="kbd-shortcut">Ctrl K</span>
        </button>

        <div className="sidebar-nav-list">
          <div className="sidebar-nav-section-label">Primary Control</div>
          <button
            className={`sidebar-nav-item ${activeTab === 'dashboard' ? 'active' : ''}`}
            onClick={() => setActiveTab('dashboard')}
          >
            <Home size={17} />
            <span>Home Overview</span>
          </button>
          <button
            className={`sidebar-nav-item ${activeTab === 'apps' ? 'active' : ''}`}
            onClick={() => {
              setAppsInitialSection('installed');
              setActiveTab('apps');
            }}
          >
            <Grid size={17} />
            <span>Applications</span>
          </button>
          <button
            className={`sidebar-nav-item ${activeTab === 'desktop' ? 'active' : ''}`}
            onClick={() => setActiveTab('desktop')}
          >
            <Monitor size={17} />
            <span>Remote Desktop</span>
          </button>
          <button
            className={`sidebar-nav-item ${activeTab === 'media' ? 'active' : ''}`}
            onClick={() => setActiveTab('media')}
          >
            <Volume2 size={17} />
            <span>Media Center</span>
            {activeMediaSession?.is_playing && (
              <span className="eq-bars" style={{ color: '#34D399' }}>
                <span />
                <span />
                <span />
              </span>
            )}
          </button>

          <div className="sidebar-nav-section-label">System & Management</div>
          <button
            className={`sidebar-nav-item ${
              activeTab === 'files' || (activeTab === 'more' && moreSubTab === 'files')
                ? 'active'
                : ''
            }`}
            onClick={() => setActiveTab('files')}
          >
            <Folder size={17} />
            <span>File Manager</span>
          </button>
          <button
            className={`sidebar-nav-item ${
              activeTab === 'monitor' || (activeTab === 'more' && moreSubTab === 'monitor')
                ? 'active'
                : ''
            }`}
            onClick={() => setActiveTab('monitor')}
          >
            <Activity size={17} />
            <span>System Monitor</span>
          </button>
          <button
            className={`sidebar-nav-item ${
              activeTab === 'power' || (activeTab === 'more' && moreSubTab === 'power')
                ? 'active'
                : ''
            }`}
            onClick={() => setActiveTab('power')}
          >
            <Power size={17} />
            <span>Power & Wake-on-LAN</span>
          </button>
          <button
            className={`sidebar-nav-item ${
              activeTab === 'settings' || (activeTab === 'more' && moreSubTab === 'settings')
                ? 'active'
                : ''
            }`}
            onClick={() => setActiveTab('settings')}
          >
            <Settings size={17} />
            <span>Devices, QR & Security</span>
          </button>
        </div>

        {/* Live Compact Hardware Telemetry Footer */}
        <div className="sidebar-telemetry-card">
          <div
            style={{
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'space-between',
              fontSize: '0.73rem',
            }}
          >
            <span style={{ color: 'var(--text-secondary)', fontWeight: 600 }}>Session</span>
            <span
              style={{
                color: isAuthenticated ? '#34D399' : '#FBBF24',
                fontWeight: 700,
              }}
            >
              {isAuthenticated ? '● Connected' : '○ Standby'}
            </span>
          </div>

          {isAuthenticated && quickMetrics && (
            <div style={{ display: 'flex', flexDirection: 'column', gap: '6px' }}>
              <div>
                <div
                  style={{
                    display: 'flex',
                    justifyContent: 'space-between',
                    fontSize: '0.68rem',
                    color: 'var(--text-muted)',
                    marginBottom: '3px',
                  }}
                >
                  <span>CPU</span>
                  <span style={{ fontFamily: 'var(--font-mono)', color: 'var(--text-primary)' }}>
                    {cpuPct}%
                  </span>
                </div>
                <div className="progress-track" style={{ height: '4px' }}>
                  <div className="progress-fill" style={{ width: `${cpuPct}%` }} />
                </div>
              </div>

              <div>
                <div
                  style={{
                    display: 'flex',
                    justifyContent: 'space-between',
                    fontSize: '0.68rem',
                    color: 'var(--text-muted)',
                    marginBottom: '3px',
                  }}
                >
                  <span>RAM</span>
                  <span style={{ fontFamily: 'var(--font-mono)', color: 'var(--text-primary)' }}>
                    {ramPct}%
                  </span>
                </div>
                <div className="progress-track" style={{ height: '4px' }}>
                  <div className="progress-fill emerald" style={{ width: `${ramPct}%` }} />
                </div>
              </div>
            </div>
          )}

          <div
            style={{
              fontFamily: 'var(--font-mono)',
              fontSize: '0.67rem',
              color: 'var(--text-muted)',
            }}
          >
            Sync: {lastSeenTime}
          </div>
        </div>
      </aside>

      {/* MAIN WORKSPACE COLUMN */}
      <div className={`nexus-workspace ${showMiniPlayer ? 'has-mini-player' : ''}`}>
        {/* CONTEXTUAL TOP HEADER */}
        <header className="top-header">
          <div className="header-left">
            {/* Mobile Brand Lockup (< 900px) */}
            <div className="header-mobile-brand">
              <div className="brand-mark">
                <Smartphone size={18} />
              </div>
              <div className="header-titles">
                <div className="header-app-name">
                  <span>NexusPC</span>
                  <span
                    className={`pill-badge ${
                      isAuthenticated && isOnline
                        ? 'online'
                        : isSessionDisconnected
                        ? 'disconnected'
                        : 'offline'
                    }`}
                  >
                    <span className="status-dot" />
                    {isAuthenticated && isOnline
                      ? 'Connected'
                      : isSessionDisconnected
                      ? 'Disconnected'
                      : 'Offline'}
                  </span>
                </div>
                <div className="header-pc-sub">
                  <span>{displayPcName}</span>
                  <span>•</span>
                  <span>
                    {connectionMode === 'REMOTE_RELAY' ? 'Remote Relay' : 'Local LAN'}
                  </span>
                </div>
              </div>
            </div>

            {/* Desktop Contextual Breadcrumb (>= 900px) */}
            <div className="header-desktop-context">
              <div className="header-titles">
                <div className="header-app-name">
                  <span style={{ color: 'var(--text-muted)', fontWeight: 500 }}>
                    {displayPcName}
                  </span>
                  <span style={{ color: 'var(--text-muted)' }}>/</span>
                  <span>{TAB_TITLES[activeTab]}</span>
                  <span
                    className={`pill-badge ${
                      isAuthenticated && isOnline
                        ? 'online'
                        : isSessionDisconnected
                        ? 'disconnected'
                        : 'offline'
                    }`}
                  >
                    <span className="status-dot" />
                    {isAuthenticated && isOnline
                      ? 'Connected'
                      : isSessionDisconnected
                      ? 'Disconnected'
                      : 'Offline'}
                  </span>
                  {isAuthenticated && (
                    <span className="pill-badge lan">
                      <Wifi size={11} />
                      {connectionMode === 'REMOTE_RELAY' ? 'Relay Tunnel' : 'Direct LAN'} •{' '}
                      {formatDuration(sessionDurationSec)}
                    </span>
                  )}
                </div>
              </div>
            </div>
          </div>

          <div className="header-actions">
            <button
              type="button"
              className="icon-btn"
              title="Quick Command & App Search (Ctrl+K)"
              onClick={() => setCmdOpen(true)}
            >
              <Search size={16} />
            </button>

            <button
              type="button"
              className="icon-btn"
              title="Switch Studio Accent Theme"
              onClick={cycleStudioTheme}
            >
              <span className="theme-swatch-dot" />
            </button>

            {localDashboard ? (
              <button
                type="button"
                className={`icon-btn ${showQrOnDashboard ? 'active' : ''}`}
                title="Toggle Instant QR Pairing Card"
                onClick={() => {
                  setShowQrOnDashboard(!showQrOnDashboard);
                  setActiveTab('dashboard');
                }}
              >
                <QrCode size={16} />
              </button>
            ) : (
              <button
                type="button"
                className="icon-btn"
                title="Scan PC QR Code or Discover PC on Wi-Fi"
                onClick={() => setConnectModalOpen(true)}
              >
                <QrCode size={16} />
              </button>
            )}

            <button
              type="button"
              className="icon-btn hide-on-xs"
              title="System Activity & Notifications"
              onClick={() =>
                showToast(
                  isAuthenticated
                    ? `Connected to ${displayPcName} (${formatDuration(sessionDurationSec)}) • Last sync ${lastSeenTime}`
                    : 'Session is currently disconnected.'
                )
              }
            >
              <Bell size={16} />
            </button>

            <button
              type="button"
              className={`icon-btn ${activeTab === 'settings' ? 'active' : ''}`}
              title="Devices, QR Pairing & Security Settings"
              onClick={() => setActiveTab('settings')}
            >
              <Settings size={16} />
            </button>
          </div>
        </header>

        {/* Toast Notification */}
        {toastMsg && (
          <div className="toast-banner">
            <span>{toastMsg}</span>
            <button
              type="button"
              className="btn btn-sm"
              onClick={() => setToastMsg(null)}
            >
              Dismiss
            </button>
          </div>
        )}

        {/* Main Screen Content */}
        <main className="main-content view-animate" key={activeTab}>
          {/* Network Error Diagnostic */}
          {networkErrorMsg && (
            <div
              className="card"
              style={{
                background: 'var(--status-danger-subtle)',
                borderColor: 'rgba(239, 68, 68, 0.35)',
              }}
            >
              <div className="card-header" style={{ marginBottom: '6px' }}>
                <div className="card-title" style={{ color: '#F87171' }}>
                  <AlertTriangle size={18} />
                  <span>Network Communication Diagnostic</span>
                </div>
                <button
                  type="button"
                  className="btn btn-primary btn-sm"
                  onClick={() => handleOneTapReconnect()}
                >
                  <RefreshCw size={14} /> Retry
                </button>
              </div>
              <p className="card-subtitle" style={{ color: 'var(--text-primary)' }}>
                {networkErrorMsg}
              </p>
            </div>
          )}

          {/* QR Scan Pending PC Approval Banner */}
          {qrPendingApproval && (
            <div
              className="card"
              style={{
                background: 'var(--status-warning-subtle)',
                borderColor: 'rgba(245, 158, 11, 0.45)',
              }}
            >
              <div className="card-header" style={{ marginBottom: '6px' }}>
                <div className="card-title" style={{ color: '#FBBF24' }}>
                  <QrCode size={18} />
                  <span>
                    Approve Connection on '{qrPendingApproval.pc_name}' (PIN:{' '}
                    {qrPendingApproval.verification_pin})
                  </span>
                </div>
                {localDashboard && (
                  <button
                    type="button"
                    className="btn btn-emerald btn-sm"
                    onClick={async () => {
                      await fetch('/api/local/pairing/resolve', {
                        method: 'POST',
                        headers: { 'Content-Type': 'application/json' },
                        body: JSON.stringify({
                          request_id: qrPendingApproval.request_id,
                          approve: true,
                        }),
                      });
                      loadLocalHostDashboard();
                    }}
                  >
                    <CheckCircle2 size={14} /> Approve Now on PC
                  </button>
                )}
              </div>
              <p className="card-subtitle" style={{ color: 'var(--text-primary)' }}>
                Smartphone <b>{qrPendingApproval.device_name}</b> requested pairing with{' '}
                <b>{qrPendingApproval.pc_name}</b>.
              </p>
            </div>
          )}

          {/* Disconnected / Unpaired Banner */}
          {!isAuthenticated && !qrPendingApproval && (
            <div className="card card-elevated">
              <div
                style={{
                  display: 'flex',
                  alignItems: 'center',
                  justifyContent: 'space-between',
                  flexWrap: 'wrap',
                  gap: '12px',
                }}
              >
                <div style={{ minWidth: 0, flex: '1 1 220px' }}>
                  <div className="card-title">
                    {isSessionDisconnected ? (
                      <Unplug size={18} color="#FBBF24" />
                    ) : (
                      <ShieldCheck size={18} color="var(--accent-light)" />
                    )}
                    <span>
                      {isSessionDisconnected && savedPCs.length > 0
                        ? `Session Disconnected — '${savedPCs[0].pc_name}' Remains Paired`
                        : savedPCs.length > 0
                        ? `Saved PC Ready (${savedPCs[0].pc_name})`
                        : 'Pair Your Smartphone to Begin'}
                    </span>
                  </div>
                  <p className="card-subtitle">
                    {isSessionDisconnected
                      ? 'Your active session ended cleanly. Tap Reconnect Session to resume without re-scanning the QR code.'
                      : `Scan the PC QR code or tap Pair Device to connect to ${displayPcName}.`}
                  </p>
                </div>

                <div style={{ display: 'flex', gap: '8px', flexWrap: 'wrap' }}>
                  {savedPCs.length > 0 && (
                    <button
                      type="button"
                      className="btn btn-emerald"
                      onClick={() => handleOneTapReconnect(savedPCs[0].pc_id)}
                    >
                      <RefreshCw size={14} /> Reconnect ({savedPCs[0].pc_name})
                    </button>
                  )}
                  <button type="button" className="btn btn-primary" onClick={handleQuickPair}>
                    <Zap size={14} /> Pair Device
                  </button>
                </div>
              </div>
            </div>
          )}

          {/* ================================================================
              SCREEN 1: STUDIO HOME OVERVIEW
             ================================================================ */}
          {activeTab === 'dashboard' && (
            <>
              {localDashboard && showQrOnDashboard && (
                <InstantQRSection
                  localDashboard={localDashboard}
                  onRefreshDashboard={loadLocalHostDashboard}
                  showToast={showToast}
                />
              )}

              {/* FLAGSHIP WORKSTATION HERO CARD */}
              <div
                className={`hero-pc-card ${
                  !isAuthenticated || !isOnline ? 'is-disconnected' : ''
                }`}
              >
                <div className="hero-top-row">
                  <div className="hero-pc-identity">
                    <div className="hero-pc-icon">
                      <Monitor size={25} />
                    </div>
                    <div style={{ minWidth: 0 }}>
                      <div className="hero-pc-name">
                        <span>{displayPcName}</span>
                        <span
                          className={`pill-badge ${
                            isAuthenticated && isOnline
                              ? 'online'
                              : isSessionDisconnected
                              ? 'disconnected'
                              : 'offline'
                          }`}
                        >
                          <span className="status-dot" />
                          {isAuthenticated && isOnline
                            ? 'Online'
                            : isSessionDisconnected
                            ? 'Session Disconnected'
                            : 'Offline'}
                        </span>
                      </div>
                      <div className="hero-pc-os">{displayOsName}</div>
                    </div>
                  </div>

                  <div style={{ display: 'flex', alignItems: 'center', gap: '8px', flexWrap: 'wrap' }}>
                    <button
                      type="button"
                      className="btn btn-primary"
                      onClick={() => setActiveTab('desktop')}
                    >
                      <Monitor size={14} /> Open Screen
                    </button>
                    {isAuthenticated ? (
                      <button
                        type="button"
                        className="btn btn-amber"
                        onClick={handleDisconnectCurrentSession}
                        title="End active session while keeping device paired"
                      >
                        <Unplug size={14} /> Disconnect
                      </button>
                    ) : (
                      savedPCs.length > 0 && (
                        <button
                          type="button"
                          className="btn btn-emerald"
                          onClick={() => handleOneTapReconnect(savedPCs[0].pc_id)}
                        >
                          <RefreshCw size={14} /> Reconnect
                        </button>
                      )
                    )}
                    <button type="button" className="btn" onClick={refreshAllStatus}>
                      <RefreshCw size={14} /> Sync
                    </button>
                  </div>
                </div>

                <div className="hero-meta-grid">
                  <div className="hero-meta-item">
                    <div className="hero-meta-label">
                      <Zap size={11} /> Power State
                    </div>
                    <div className="hero-meta-val" style={{ color: '#34D399' }}>
                      {isOnline
                        ? (powerStatus?.power_state || 'ONLINE_AWAKE').replace(/_/g, ' ')
                        : 'OFFLINE / SLEEP'}
                    </div>
                  </div>

                  <div className="hero-meta-item">
                    <div className="hero-meta-label">
                      <Wifi size={11} /> Connection Mode
                    </div>
                    <div className="hero-meta-val" style={{ color: 'var(--accent-light)' }}>
                      {connectionMode === 'REMOTE_RELAY'
                        ? 'Remote Relay'
                        : `Local LAN${pcInfo?.lan_ip ? ` (${pcInfo.lan_ip})` : ''}`}
                    </div>
                  </div>

                  <div className="hero-meta-item">
                    <div className="hero-meta-label">
                      <Clock size={11} /> Session Duration
                    </div>
                    <div className="hero-meta-val">
                      {isAuthenticated ? formatDuration(sessionDurationSec) : 'Inactive'}
                    </div>
                  </div>

                  <div className="hero-meta-item">
                    <div className="hero-meta-label">
                      <RefreshCw size={11} /> Last Sync
                    </div>
                    <div className="hero-meta-val">{lastSeenTime}</div>
                  </div>
                </div>
              </div>

              {/* LIVE NOW-PLAYING GLANCE BANNER ON HOME (when media is active) */}
              {isAuthenticated && activeMediaSession && activeMediaSession.title && (
                <div className="card home-media-glance" onClick={() => setActiveTab('media')} style={{ cursor: 'pointer' }}>
                  <div
                    style={{
                      display: 'flex',
                      alignItems: 'center',
                      gap: '12px',
                      minWidth: 0,
                      flex: '1 1 220px',
                    }}
                  >
                    <div className="mini-player-thumb" style={{ width: '46px', height: '46px' }}>
                      {activeMediaSession.artwork_base64 ? (
                        <img src={activeMediaSession.artwork_base64} alt="" />
                      ) : (
                        <Radio size={20} />
                      )}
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
                        <span className="pill-badge lan" style={{ padding: '1px 7px', fontSize: '0.66rem' }}>
                          {activeMediaSession.source_platform || activeMediaSession.app_name}
                        </span>
                        {activeMediaSession.is_playing && (
                          <span className="eq-bars" style={{ color: '#34D399' }}>
                            <span />
                            <span />
                            <span />
                          </span>
                        )}
                      </div>
                      <div
                        style={{
                          fontWeight: 700,
                          fontSize: '0.88rem',
                          marginTop: '3px',
                          whiteSpace: 'nowrap',
                          overflow: 'hidden',
                          textOverflow: 'ellipsis',
                        }}
                      >
                        {activeMediaSession.title}
                      </div>
                    </div>
                  </div>

                  <div
                    style={{ display: 'flex', alignItems: 'center', gap: '6px', flexShrink: 0 }}
                    onClick={(e) => e.stopPropagation()}
                  >
                    <button
                      type="button"
                      className="icon-btn"
                      title="Previous"
                      onClick={(e) => handleQuickMediaTransport(e, 'previous')}
                    >
                      <SkipBack size={15} />
                    </button>
                    <button
                      type="button"
                      className="icon-btn active"
                      title={activeMediaSession.is_playing ? 'Pause' : 'Play'}
                      onClick={(e) =>
                        handleQuickMediaTransport(
                          e,
                          activeMediaSession.is_playing ? 'pause' : 'play_pause'
                        )
                      }
                    >
                      {activeMediaSession.is_playing ? <Pause size={15} /> : <Play size={15} />}
                    </button>
                    <button
                      type="button"
                      className="icon-btn"
                      title="Next"
                      onClick={(e) => handleQuickMediaTransport(e, 'next')}
                    >
                      <SkipForward size={15} />
                    </button>
                  </div>
                </div>
              )}

              {/* SYSTEM RESOURCE OVERVIEW (CPU, RAM, STORAGE WITH RADIAL RINGS) */}
              <div className="section-block">
                <div className="section-header-row">
                  <span className="section-label">System Resource Overview</span>
                  <button
                    type="button"
                    className="btn btn-sm"
                    onClick={() => setActiveTab('monitor')}
                  >
                    Detailed Telemetry <ChevronRight size={13} />
                  </button>
                </div>

                <div className="resource-overview-grid">
                  {/* CPU Card */}
                  <div className="resource-card">
                    <div className="resource-card-top">
                      <div className="resource-title">
                        <Cpu size={16} color="var(--accent-light)" />
                        <span>CPU Load</span>
                      </div>
                      <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
                        <RadialRing
                          pct={cpuPct}
                          color={cpuPct > 85 ? '#EF4444' : 'var(--accent)'}
                        />
                        <span className="resource-pct">{cpuPct}%</span>
                      </div>
                    </div>
                    <div className="progress-track">
                      <div
                        className={`progress-fill ${cpuPct > 85 ? 'danger' : ''}`}
                        style={{ width: `${cpuPct}%` }}
                      />
                    </div>
                    <div className="resource-sub">
                      <span>{quickMetrics?.cpu?.Logical_cores ?? '—'} Threads</span>
                      <span>
                        {quickMetrics?.cpu?.frequency_mhz
                          ? `${(quickMetrics.cpu.frequency_mhz / 1000).toFixed(2)} GHz`
                          : 'Active'}
                      </span>
                    </div>
                  </div>

                  {/* RAM Card */}
                  <div className="resource-card">
                    <div className="resource-card-top">
                      <div className="resource-title">
                        <Activity size={16} color="#34D399" />
                        <span>Memory (RAM)</span>
                      </div>
                      <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
                        <RadialRing
                          pct={ramPct}
                          color={ramPct > 85 ? '#F59E0B' : '#10B981'}
                        />
                        <span className="resource-pct">{ramPct}%</span>
                      </div>
                    </div>
                    <div className="progress-track">
                      <div
                        className={`progress-fill ${ramPct > 85 ? 'amber' : 'emerald'}`}
                        style={{ width: `${ramPct}%` }}
                      />
                    </div>
                    <div className="resource-sub">
                      <span>
                        {quickMetrics?.ram
                          ? `${quickMetrics.ram.used_gb} / ${quickMetrics.ram.total_gb} GB`
                          : '—'}
                      </span>
                      <span>
                        {quickMetrics?.ram ? `${quickMetrics.ram.available_gb} GB Free` : ''}
                      </span>
                    </div>
                  </div>

                  {/* Storage Card */}
                  <div className="resource-card">
                    <div className="resource-card-top">
                      <div className="resource-title">
                        <HardDrive size={16} color="var(--accent-light)" />
                        <span>Primary Storage</span>
                      </div>
                      <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
                        <RadialRing
                          pct={diskPct}
                          color={diskPct > 90 ? '#EF4444' : 'var(--accent-light)'}
                        />
                        <span className="resource-pct">{diskPct}%</span>
                      </div>
                    </div>
                    <div className="progress-track">
                      <div
                        className={`progress-fill ${diskPct > 90 ? 'danger' : ''}`}
                        style={{ width: `${diskPct}%` }}
                      />
                    </div>
                    <div className="resource-sub">
                      <span>{primaryDisk ? `${primaryDisk.free_gb} GB Free` : '—'}</span>
                      <span>{primaryDisk ? `${primaryDisk.total_gb} GB Capacity` : ''}</span>
                    </div>
                  </div>
                </div>
              </div>

              {/* QUICK POWER & SESSION CONTROLS (HORIZONTAL SCROLL RAIL) */}
              <HorizontalScrollRail
                label="Quick Power & Session Controls"
                railId="home-power-rail"
                actionButton={
                  <button
                    type="button"
                    className="btn btn-sm"
                    onClick={() => setActiveTab('power')}
                  >
                    Power & WoL Suite <ChevronRight size={13} />
                  </button>
                }
              >
                <button
                  type="button"
                  className="h-power-option-card danger"
                  disabled={!isAuthenticated}
                  onClick={() => handleQuickPower('shutdown')}
                >
                  <div className="power-tile-icon">
                    <Power size={18} />
                  </div>
                  <div>
                    <div className="power-tile-label">Shutdown</div>
                    <div className="power-tile-sub">30s safety timer</div>
                  </div>
                </button>

                <button
                  type="button"
                  className="h-power-option-card warning"
                  disabled={!isAuthenticated}
                  onClick={() => handleQuickPower('restart')}
                >
                  <div className="power-tile-icon">
                    <RotateCcw size={18} />
                  </div>
                  <div>
                    <div className="power-tile-label">Restart</div>
                    <div className="power-tile-sub">Reboot Windows</div>
                  </div>
                </button>

                <button
                  type="button"
                  className="h-power-option-card warning"
                  disabled={!isAuthenticated}
                  onClick={() => handleQuickPower('sleep')}
                >
                  <div className="power-tile-icon">
                    <Moon size={18} />
                  </div>
                  <div>
                    <div className="power-tile-label">Sleep</div>
                    <div className="power-tile-sub">Low-power standby</div>
                  </div>
                </button>

                <button
                  type="button"
                  className="h-power-option-card accent"
                  disabled={!isAuthenticated}
                  onClick={() => handleQuickPower('hibernate')}
                >
                  <div className="power-tile-icon">
                    <HardDrive size={18} />
                  </div>
                  <div>
                    <div className="power-tile-label">Hibernate</div>
                    <div className="power-tile-sub">Save state to disk</div>
                  </div>
                </button>

                <button
                  type="button"
                  className="h-power-option-card success"
                  onClick={() => handleQuickPower('wake')}
                >
                  <div className="power-tile-icon">
                    <Zap size={18} />
                  </div>
                  <div>
                    <div className="power-tile-label">Wake PC</div>
                    <div className="power-tile-sub">Magic Packet (WoL)</div>
                  </div>
                </button>

                <button
                  type="button"
                  className="h-power-option-card accent"
                  disabled={!isAuthenticated}
                  onClick={() => handleQuickPower('lock')}
                >
                  <div className="power-tile-icon">
                    <Lock size={18} />
                  </div>
                  <div>
                    <div className="power-tile-label">Lock PC</div>
                    <div className="power-tile-sub">Secure workstation</div>
                  </div>
                </button>

                <button
                  type="button"
                  className="h-power-option-card warning"
                  disabled={!isAuthenticated}
                  onClick={() => handleQuickPower('logout')}
                >
                  <div className="power-tile-icon">
                    <LogOut size={18} />
                  </div>
                  <div>
                    <div className="power-tile-label">Sign Out</div>
                    <div className="power-tile-sub">End user session</div>
                  </div>
                </button>

                <button
                  type="button"
                  className="h-power-option-card accent"
                  onClick={() => setActiveTab('power')}
                >
                  <div className="power-tile-icon">
                    <Clock size={18} />
                  </div>
                  <div>
                    <div className="power-tile-label">Power Timer</div>
                    <div className="power-tile-sub">Scheduled countdown</div>
                  </div>
                </button>

                <button
                  type="button"
                  className="h-power-option-card success"
                  onClick={() => setActiveTab('power')}
                >
                  <div className="power-tile-icon">
                    <ShieldCheck size={18} />
                  </div>
                  <div>
                    <div className="power-tile-label">WoL Readiness</div>
                    <div className="power-tile-sub">Adapter & BIOS check</div>
                  </div>
                </button>
              </HorizontalScrollRail>

              {/* QUICK ACCESS WORKSPACE OPTIONS (HORIZONTAL SCROLL RAIL) */}
              <HorizontalScrollRail
                label="Quick Access Workspace Options"
                railId="home-quick-access-rail"
              >
                <button
                  type="button"
                  className="h-quick-option-card"
                  onClick={() => setActiveTab('desktop')}
                >
                  <div className="quick-access-icon">
                    <Monitor size={19} />
                  </div>
                  <div className="quick-access-info">
                    <div className="quick-access-title">Remote Desktop</div>
                    <div className="quick-access-desc">Live screen & precision touchpad</div>
                  </div>
                  <ChevronRight size={15} color="#64748B" />
                </button>

                <button
                  type="button"
                  className="h-quick-option-card"
                  onClick={() => {
                    setAppsInitialSection('installed');
                    setActiveTab('apps');
                  }}
                >
                  <div className="quick-access-icon">
                    <Grid size={19} />
                  </div>
                  <div className="quick-access-info">
                    <div className="quick-access-title">Applications</div>
                    <div className="quick-access-desc">Browse & launch installed PC apps</div>
                  </div>
                  <ChevronRight size={15} color="#64748B" />
                </button>

                <button
                  type="button"
                  className="h-quick-option-card"
                  onClick={() => {
                    setAppsInitialSection('running');
                    setActiveTab('apps');
                  }}
                >
                  <div className="quick-access-icon">
                    <AppWindow size={19} />
                  </div>
                  <div className="quick-access-info">
                    <div className="quick-access-title">Running Windows</div>
                    <div className="quick-access-desc">Activate, switch & close windows</div>
                  </div>
                  <ChevronRight size={15} color="#64748B" />
                </button>

                <button
                  type="button"
                  className="h-quick-option-card"
                  onClick={() => setActiveTab('media')}
                >
                  <div className="quick-access-icon">
                    <Radio size={19} />
                  </div>
                  <div className="quick-access-info">
                    <div className="quick-access-title">Media Center</div>
                    <div className="quick-access-desc">YouTube, Spotify, VLC & audio mixer</div>
                  </div>
                  <ChevronRight size={15} color="#64748B" />
                </button>

                <button
                  type="button"
                  className="h-quick-option-card"
                  onClick={() => setActiveTab('files')}
                >
                  <div className="quick-access-icon">
                    <Upload size={19} />
                  </div>
                  <div className="quick-access-info">
                    <div className="quick-access-title">Upload & Files</div>
                    <div className="quick-access-desc">Upload, stage & download shared files</div>
                  </div>
                  <ChevronRight size={15} color="#64748B" />
                </button>

                <button
                  type="button"
                  className="h-quick-option-card"
                  onClick={() => setActiveTab('monitor')}
                >
                  <div className="quick-access-icon">
                    <Activity size={19} />
                  </div>
                  <div className="quick-access-info">
                    <div className="quick-access-title">System Monitor</div>
                    <div className="quick-access-desc">CPU, GPU, RAM, disks & network</div>
                  </div>
                  <ChevronRight size={15} color="#64748B" />
                </button>

                <button
                  type="button"
                  className="h-quick-option-card"
                  onClick={() => setActiveTab('power')}
                >
                  <div className="quick-access-icon">
                    <Power size={19} />
                  </div>
                  <div className="quick-access-info">
                    <div className="quick-access-title">Power & WoL</div>
                    <div className="quick-access-desc">Timers, Wake-on-LAN & diagnostics</div>
                  </div>
                  <ChevronRight size={15} color="#64748B" />
                </button>

                <button
                  type="button"
                  className="h-quick-option-card"
                  onClick={() => setActiveTab('settings')}
                >
                  <div className="quick-access-icon">
                    <QrCode size={19} />
                  </div>
                  <div className="quick-access-info">
                    <div className="quick-access-title">QR & Security</div>
                    <div className="quick-access-desc">Trusted phones, QR & audit logs</div>
                  </div>
                  <ChevronRight size={15} color="#64748B" />
                </button>
              </HorizontalScrollRail>
            </>
          )}

          {/* ================================================================
              OTHER PRIMARY & SECONDARY SCREENS
             ================================================================ */}
          {activeTab === 'apps' && (
            <AppsTab showToast={showToast} initialSection={appsInitialSection} />
          )}

          {activeTab === 'desktop' && (
            <RemoteDesktopTab
              showToast={showToast}
              onSessionDisconnected={handleServerSideSessionDisconnect}
            />
          )}

          {activeTab === 'media' && (
            <MediaTab
              showToast={showToast}
              onMediaStateUpdate={(st) => setLiveMedia(st)}
            />
          )}

          {activeTab === 'files' && (
            <FilesTab
              showToast={showToast}
              onSessionRestored={() => {
                setIsAuthenticated(true);
                setIsSessionDisconnected(false);
                setSavedPCs(apiClient.getSavedPCs());
                refreshAllStatus();
              }}
            />
          )}
          {activeTab === 'monitor' && <MonitorTab showToast={showToast} />}
          {activeTab === 'power' && (
            <PowerWoLTab
              powerStatus={powerStatus}
              isOnline={isOnline}
              onRefreshStatus={refreshAllStatus}
              showToast={showToast}
            />
          )}
          {activeTab === 'settings' && (
            <SettingsTab
              showToast={showToast}
              onAuthChange={(authState) => {
                setIsAuthenticated(authState);
                setIsSessionDisconnected(apiClient.isSessionDisconnected());
                setSavedPCs(apiClient.getSavedPCs());
                refreshAllStatus();
              }}
            />
          )}

          {/* UNIFIED "MORE" HUB */}
          {activeTab === 'more' && (
            <div className="more-hub-page">
              <div className="card">
                <div className="card-header">
                  <div style={{ minWidth: 0 }}>
                    <div className="card-title">
                      <MoreHorizontal size={18} color="var(--accent-light)" />
                      <span>System Management & Utilities</span>
                    </div>
                    <p className="card-subtitle">
                      Access file transfers, live hardware telemetry, power automation, and device security controls.
                    </p>
                  </div>
                </div>

                <div className="more-hub-grid">
                  <button
                    type="button"
                    className={`more-nav-card ${moreSubTab === 'files' ? 'active' : ''}`}
                    onClick={() => setMoreSubTab('files')}
                  >
                    <div className="more-nav-icon">
                      <Folder size={18} />
                    </div>
                    <div className="more-nav-body">
                      <div className="more-nav-title">File Manager & Upload</div>
                      <div className="more-nav-desc">
                        Upload files to PC, stage transfers & browse shared folders
                      </div>
                    </div>
                  </button>

                  <button
                    type="button"
                    className={`more-nav-card ${moreSubTab === 'monitor' ? 'active' : ''}`}
                    onClick={() => setMoreSubTab('monitor')}
                  >
                    <div className="more-nav-icon">
                      <Activity size={18} />
                    </div>
                    <div className="more-nav-body">
                      <div className="more-nav-title">System Monitor</div>
                      <div className="more-nav-desc">
                        Real-time CPU, GPU, RAM, storage & network telemetry
                      </div>
                    </div>
                  </button>

                  <button
                    type="button"
                    className={`more-nav-card ${moreSubTab === 'power' ? 'active' : ''}`}
                    onClick={() => setMoreSubTab('power')}
                  >
                    <div className="more-nav-icon">
                      <Power size={18} />
                    </div>
                    <div className="more-nav-body">
                      <div className="more-nav-title">Power & Wake-on-LAN</div>
                      <div className="more-nav-desc">
                        Shutdown timers, sleep/hibernate & Magic Packet wizard
                      </div>
                    </div>
                  </button>

                  <button
                    type="button"
                    className={`more-nav-card ${moreSubTab === 'settings' ? 'active' : ''}`}
                    onClick={() => setMoreSubTab('settings')}
                  >
                    <div className="more-nav-icon">
                      <Settings size={18} />
                    </div>
                    <div className="more-nav-body">
                      <div className="more-nav-title">Devices, QR & Security</div>
                      <div className="more-nav-desc">
                        Instant QR pairing, trusted phones, relay & audit log
                      </div>
                    </div>
                  </button>
                </div>
              </div>

              {moreSubTab === 'files' && (
                <FilesTab
                  showToast={showToast}
                  onSessionRestored={() => {
                    setIsAuthenticated(true);
                    setIsSessionDisconnected(false);
                    setSavedPCs(apiClient.getSavedPCs());
                    refreshAllStatus();
                  }}
                />
              )}
              {moreSubTab === 'monitor' && <MonitorTab showToast={showToast} />}
              {moreSubTab === 'power' && (
                <PowerWoLTab
                  powerStatus={powerStatus}
                  isOnline={isOnline}
                  onRefreshStatus={refreshAllStatus}
                  showToast={showToast}
                />
              )}
              {moreSubTab === 'settings' && (
                <SettingsTab
                  showToast={showToast}
                  onAuthChange={(authState) => {
                    setIsAuthenticated(authState);
                    setIsSessionDisconnected(apiClient.isSessionDisconnected());
                    setSavedPCs(apiClient.getSavedPCs());
                    refreshAllStatus();
                  }}
                />
              )}
            </div>
          )}
        </main>
      </div>

      {/* PERSISTENT FROSTED GLASS MINI MEDIA PLAYER */}
      {showMiniPlayer && (
        <div
          className="mini-player-bar"
          onClick={() => setActiveTab('media')}
          title="Tap to open Universal Media Center"
        >
          <div className="mini-player-left">
            <div className="mini-player-thumb">
              {activeMediaSession.artwork_base64 ? (
                <img src={activeMediaSession.artwork_base64} alt="" />
              ) : (
                <Radio size={18} />
              )}
            </div>
            <div style={{ minWidth: 0, flex: 1 }}>
              <div
                style={{
                  fontWeight: 700,
                  fontSize: '0.82rem',
                  whiteSpace: 'nowrap',
                  overflow: 'hidden',
                  textOverflow: 'ellipsis',
                }}
              >
                {activeMediaSession.title}
              </div>
              <div
                style={{
                  fontSize: '0.7rem',
                  color: 'var(--text-secondary)',
                  display: 'flex',
                  alignItems: 'center',
                  gap: '6px',
                  whiteSpace: 'nowrap',
                  overflow: 'hidden',
                  textOverflow: 'ellipsis',
                }}
              >
                {activeMediaSession.is_playing && (
                  <span className="eq-bars" style={{ color: '#34D399' }}>
                    <span />
                    <span />
                    <span />
                  </span>
                )}
                <span>
                  {activeMediaSession.source_platform || activeMediaSession.app_name} •{' '}
                  {activeMediaSession.playback_status}
                </span>
              </div>
            </div>
          </div>

          <div
            style={{ display: 'flex', alignItems: 'center', gap: '6px', flexShrink: 0 }}
            onClick={(e) => e.stopPropagation()}
          >
            <button
              type="button"
              className="icon-btn"
              style={{ width: '32px', height: '32px' }}
              onClick={(e) => handleQuickMediaTransport(e, 'previous')}
              title="Previous"
            >
              <SkipBack size={14} />
            </button>
            <button
              type="button"
              className="icon-btn active"
              style={{ width: '34px', height: '34px' }}
              onClick={(e) =>
                handleQuickMediaTransport(
                  e,
                  activeMediaSession.is_playing ? 'pause' : 'play_pause'
                )
              }
              title={activeMediaSession.is_playing ? 'Pause' : 'Play'}
            >
              {activeMediaSession.is_playing ? <Pause size={15} /> : <Play size={15} />}
            </button>
            <button
              type="button"
              className="icon-btn"
              style={{ width: '32px', height: '32px' }}
              onClick={(e) => handleQuickMediaTransport(e, 'next')}
              title="Next"
            >
              <SkipForward size={14} />
            </button>
          </div>
        </div>
      )}

      {/* COMMAND & QUICK-LAUNCH PALETTE MODAL (⌘K / Ctrl+K) */}
      {cmdOpen && (
        <div className="modal-backdrop" onClick={() => setCmdOpen(false)}>
          <div className="cmd-palette-card" onClick={(e) => e.stopPropagation()}>
            <div className="cmd-search-row">
              <Search size={18} color="var(--accent-light)" />
              <input
                ref={cmdInputRef}
                className="cmd-search-input"
                placeholder="Type an app, power command, or screen name..."
                value={cmdQuery}
                onChange={(e) => setCmdQuery(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === 'Enter') {
                    if (cmdMatchingApps.length > 0 && normalizedCmd) {
                      handleCommandLaunchApp(cmdMatchingApps[0].app_id, cmdMatchingApps[0].name);
                    } else if (cmdBaseItems.length > 0) {
                      cmdBaseItems[0].run();
                      setCmdOpen(false);
                    }
                  }
                }}
              />
              <button
                type="button"
                className="icon-btn"
                style={{ width: '30px', height: '30px' }}
                onClick={() => setCmdOpen(false)}
              >
                <X size={15} />
              </button>
            </div>

            <div className="cmd-results-list">
              {/* Theme Swatch Quick Bar */}
              <div
                style={{
                  display: 'flex',
                  alignItems: 'center',
                  justifyContent: 'space-between',
                  gap: '8px',
                  flexWrap: 'wrap',
                  padding: '6px 10px 10px',
                  borderBottom: '1px solid var(--border-subtle)',
                  marginBottom: '4px',
                }}
              >
                <span
                  style={{
                    fontSize: '0.7rem',
                    fontWeight: 700,
                    color: 'var(--text-muted)',
                    textTransform: 'uppercase',
                    letterSpacing: '0.06em',
                    display: 'inline-flex',
                    alignItems: 'center',
                    gap: '5px',
                  }}
                >
                  <Palette size={13} /> Studio Theme
                </span>
                <div style={{ display: 'flex', gap: '6px', flexWrap: 'wrap' }}>
                  {STUDIO_THEMES.map((t) => (
                    <button
                      key={t.id}
                      type="button"
                      className={`filter-chip ${studioTheme === t.id ? 'active' : ''}`}
                      onClick={() => setStudioTheme(t.id)}
                    >
                      {t.label}
                    </button>
                  ))}
                </div>
              </div>

              {cmdMatchingApps.length > 0 && (
                <>
                  <div
                    style={{
                      fontSize: '0.68rem',
                      fontWeight: 700,
                      textTransform: 'uppercase',
                      letterSpacing: '0.07em',
                      color: 'var(--text-muted)',
                      padding: '6px 10px 2px',
                    }}
                  >
                    {normalizedCmd ? 'Matching PC Applications' : 'Pinned PC Applications'}
                  </div>
                  {cmdMatchingApps.map((app) => (
                    <button
                      key={app.app_id}
                      type="button"
                      className="cmd-item-btn"
                      onClick={() => handleCommandLaunchApp(app.app_id, app.name)}
                    >
                      <span style={{ display: 'flex', alignItems: 'center', gap: '9px', minWidth: 0 }}>
                        <Play size={13} color="var(--accent-light)" />
                        <span style={{ fontWeight: 600 }}>{app.name}</span>
                      </span>
                      <span className="kbd-shortcut">Launch</span>
                    </button>
                  ))}
                </>
              )}

              <div
                style={{
                  fontSize: '0.68rem',
                  fontWeight: 700,
                  textTransform: 'uppercase',
                  letterSpacing: '0.07em',
                  color: 'var(--text-muted)',
                  padding: '8px 10px 2px',
                }}
              >
                Workspace & Actions
              </div>
              {cmdBaseItems.map((item) => (
                <button
                  key={item.id}
                  type="button"
                  className="cmd-item-btn"
                  onClick={() => {
                    item.run();
                    setCmdOpen(false);
                  }}
                >
                  <span style={{ fontWeight: 500 }}>{item.label}</span>
                  <span className="kbd-shortcut">{item.hint}</span>
                </button>
              ))}
            </div>
          </div>
        </div>
      )}

      {/* Android Wi-Fi Discovery, Live Camera QR Scanner & Manual IP Modal */}
      <AndroidConnectModal
        open={connectModalOpen}
        onClose={() => setConnectModalOpen(false)}
        onPairedSuccess={(pcName) => {
          setSavedPCs(apiClient.getSavedPCs());
          setIsAuthenticated(true);
          setIsSessionDisconnected(false);
          setSessionDurationSec(0);
          showToast(`Connected to ${pcName}!`);
          refreshAllStatus();
        }}
        onPendingApproval={(pending) => {
          setQrPendingApproval(pending);
        }}
        showToast={showToast}
      />

      {/* Quick Power Confirmation Modal */}
      {homePowerModal && (
        <div className="modal-backdrop">
          <div className="modal-card">
            <div className="card-title" style={{ color: '#F87171', marginBottom: '10px' }}>
              <AlertTriangle size={20} />
              <span>{homePowerModal.title}</span>
            </div>
            <p className="card-subtitle" style={{ color: 'var(--text-primary)', marginBottom: '18px' }}>
              {homePowerModal.description}
            </p>
            <div style={{ display: 'flex', justifyContent: 'flex-end', gap: '8px' }}>
              <button type="button" className="btn" onClick={() => setHomePowerModal(null)}>
                Cancel
              </button>
              <button
                type="button"
                className="btn btn-danger"
                onClick={executeConfirmedHomePower}
              >
                Confirm {homePowerModal.command.toUpperCase()}
              </button>
            </div>
          </div>
        </div>
      )}

      {/* 5-ITEM UNIFIED MOBILE FROSTED BOTTOM NAVIGATION BAR */}
      <nav className="bottom-nav">
        <button
          type="button"
          className={`nav-item ${activeTab === 'dashboard' ? 'active' : ''}`}
          onClick={() => setActiveTab('dashboard')}
        >
          <Home size={19} />
          <span>Home</span>
        </button>
        <button
          type="button"
          className={`nav-item ${activeTab === 'apps' ? 'active' : ''}`}
          onClick={() => {
            setAppsInitialSection('installed');
            setActiveTab('apps');
          }}
        >
          <Grid size={19} />
          <span>Apps</span>
        </button>
        <button
          type="button"
          className={`nav-item ${activeTab === 'desktop' ? 'active' : ''}`}
          onClick={() => setActiveTab('desktop')}
        >
          <Monitor size={19} />
          <span>Remote</span>
        </button>
        <button
          type="button"
          className={`nav-item ${activeTab === 'media' ? 'active' : ''}`}
          onClick={() => setActiveTab('media')}
        >
          <Volume2 size={19} />
          <span>Media</span>
        </button>
        <button
          type="button"
          className={`nav-item ${isMoreActive ? 'active' : ''}`}
          onClick={() => setActiveTab('more')}
        >
          <MoreHorizontal size={19} />
          <span>More</span>
        </button>
      </nav>
    </div>
  );
};
