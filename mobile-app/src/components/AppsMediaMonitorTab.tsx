import React, { useState, useEffect } from 'react';
import {
  Play,
  Pause,
  SkipForward,
  SkipBack,
  Square,
  Volume2,
  VolumeX,
  Search,
  Star,
  Cpu,
  HardDrive,
  Activity,
  Clock,
  RefreshCw,
  Globe,
  Terminal,
  Palette,
  FileText,
  Gamepad2,
  Settings,
  AppWindow,
  Folder,
  Calculator,
  Scissors,
  Sliders,
  XCircle,
  Eye,
  AlertTriangle,
  Layers,
  Minimize2,
  Maximize2,
  Disc,
  Film,
  Music,
  RotateCcw,
  RotateCw,
  Stethoscope,
  CheckCircle2,
  Radio,
  Speaker,
  BatteryCharging,
  Wifi,
} from 'lucide-react';
import { apiClient } from '../api/client';

const AppCategoryIcon: React.FC<{ hint?: string; size?: number }> = ({
  hint,
  size = 18,
}) => {
  switch (hint) {
    case 'globe':
      return <Globe size={size} />;
    case 'terminal':
      return <Terminal size={size} />;
    case 'palette':
      return <Palette size={size} />;
    case 'file-text':
      return <FileText size={size} />;
    case 'gamepad':
      return <Gamepad2 size={size} />;
    case 'settings':
      return <Settings size={size} />;
    case 'folder':
      return <Folder size={size} />;
    case 'calculator':
      return <Calculator size={size} />;
    case 'scissors':
      return <Scissors size={size} />;
    case 'activity':
      return <Activity size={size} />;
    case 'sliders':
      return <Sliders size={size} />;
    case 'disc':
      return <Disc size={size} />;
    case 'film':
      return <Film size={size} />;
    case 'music':
      return <Music size={size} />;
    default:
      return <AppWindow size={size} />;
  }
};

const NativeAppIcon: React.FC<{
  iconUrl?: string | null;
  iconHint?: string;
  size?: number;
}> = ({ iconUrl, iconHint, size = 20 }) => {
  const [imgFailed, setImgFailed] = useState(false);
  if (!iconUrl || imgFailed) {
    return <AppCategoryIcon hint={iconHint} size={size} />;
  }
  return (
    <img
      src={apiClient.resolveUrl(iconUrl)}
      alt=""
      loading="lazy"
      onError={() => setImgFailed(true)}
    />
  );
};

const TelemetrySparkline: React.FC<{
  samples: number[];
  stroke: string;
  fillId: string;
}> = ({ samples, stroke, fillId }) => {
  const pts = samples.length >= 2 ? samples : [samples[0] || 0, samples[0] || 0];
  const w = 240;
  const h = 54;
  const pad = 4;
  const stepX = w / Math.max(1, pts.length - 1);

  const coords = pts.map((v, idx) => {
    const clamped = Math.max(0, Math.min(100, Number(v) || 0));
    const x = +(idx * stepX).toFixed(1);
    const y = +(h - pad - (clamped / 100) * (h - pad * 2)).toFixed(1);
    return `${x},${y}`;
  });

  const linePath = `M ${coords.join(' L ')}`;
  const areaPath = `${linePath} L ${w},${h} L 0,${h} Z`;

  return (
    <svg
      className="sparkline-svg"
      viewBox={`0 0 ${w} ${h}`}
      preserveAspectRatio="none"
      aria-hidden="true"
    >
      <defs>
        <linearGradient id={fillId} x1="0" y1="0" x2="0" y2="1">
          <stop offset="0%" stopColor={stroke} stopOpacity="0.32" />
          <stop offset="100%" stopColor={stroke} stopOpacity="0.0" />
        </linearGradient>
      </defs>
      <path d={areaPath} fill={`url(#${fillId})`} />
      <path
        d={linePath}
        fill="none"
        stroke={stroke}
        strokeWidth="2"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
    </svg>
  );
};

// ============================================================================
// 1. STUDIO WINDOWS APPLICATION & WINDOW MANAGER
// ============================================================================
export const AppsTab: React.FC<{
  showToast: (msg: string) => void;
  initialSection?: 'installed' | 'running';
}> = ({ showToast, initialSection = 'installed' }) => {
  const [activeSection, setActiveSection] = useState<'installed' | 'running'>(
    initialSection
  );
  const [showDiagnostics, setShowDiagnostics] = useState<boolean>(false);
  const [diagnosticsData, setDiagnosticsData] = useState<any>(null);

  const [apps, setApps] = useState<any[]>([]);
  const [runningApps, setRunningApps] = useState<any[]>([]);
  const [recentApps, setRecentApps] = useState<any[]>([]);
  const [search, setSearch] = useState<string>('');
  const [selectedCategory, setSelectedCategory] = useState<string>('ALL');
  const [sortBy, setSortBy] = useState<'default' | 'name' | 'category'>('default');
  const [loading, setLoading] = useState<boolean>(false);

  const [launchingMap, setLaunchingMap] = useState<Record<string, string>>({});
  const [closingMap, setClosingMap] = useState<Record<string, boolean>>({});
  const [expandedRunningId, setExpandedRunningId] = useState<string | null>(null);

  const [unsavedPrompt, setUnsavedPrompt] = useState<{
    appName: string;
    dialogTitle: string;
    message: string;
    payload: Record<string, any>;
  } | null>(null);

  useEffect(() => {
    setActiveSection(initialSection);
  }, [initialSection]);

  const loadApps = async (forceRefresh: boolean = false) => {
    setLoading(true);
    try {
      const res = await apiClient.request(
        `/api/apps/list${forceRefresh ? '?refresh=true' : ''}`
      );
      setApps(res.apps || []);
      setRunningApps(res.running_apps || []);
      setRecentApps(res.recent_apps || []);
    } catch (err: any) {
      showToast(`App catalog error: ${err.message}`);
    } finally {
      setLoading(false);
    }
  };

  const refreshRunningOnly = async () => {
    try {
      const res = await apiClient.request('/api/apps/running');
      setRunningApps(res.running_apps || []);
    } catch {
      // silent background poll
    }
  };

  const loadDiagnostics = async () => {
    try {
      const res = await apiClient.request('/api/apps/diagnostics');
      setDiagnosticsData(res);
    } catch (err: any) {
      showToast(`Diagnostics error: ${err.message}`);
    }
  };

  useEffect(() => {
    loadApps(false);
    const interval = setInterval(() => {
      refreshRunningOnly();
    }, 4000);
    return () => clearInterval(interval);
  }, []);

  const handleLaunch = async (
    appId: string,
    appName: string,
    activateExisting: boolean = false
  ) => {
    setLaunchingMap((prev) => ({
      ...prev,
      [appId]: activateExisting ? 'Activating...' : 'Launching...',
    }));
    try {
      const res = await apiClient.request('/api/apps/launch', {
        method: 'POST',
        body: { app_id: appId, activate_existing: activateExisting },
      });
      const lstate = res.launch_state || 'SUCCESSFULLY_OPENED';
      if (lstate === 'RUNNING_IN_BACKGROUND') {
        setLaunchingMap((prev) => ({ ...prev, [appId]: 'Background' }));
        showToast(
          `${appName}: Application is running, but no visible window has been detected.`
        );
      } else {
        setLaunchingMap((prev) => ({ ...prev, [appId]: 'Window Open' }));
        showToast(res.message || `Opened ${appName} on PC desktop`);
      }
      await loadApps(false);
      if (showDiagnostics) loadDiagnostics();
      setTimeout(() => {
        setLaunchingMap((prev) => {
          const next = { ...prev };
          delete next[appId];
          return next;
        });
      }, 2400);
    } catch (err: any) {
      setLaunchingMap((prev) => ({ ...prev, [appId]: 'Launch Failed' }));
      showToast(`Launch failed: ${err.message}`);
      if (showDiagnostics) loadDiagnostics();
      setTimeout(() => {
        setLaunchingMap((prev) => {
          const next = { ...prev };
          delete next[appId];
          return next;
        });
      }, 3000);
    }
  };

  const handleToggleFavorite = async (appId: string) => {
    try {
      await apiClient.request('/api/apps/favorite', {
        method: 'POST',
        body: { app_id: appId },
      });
      loadApps(false);
    } catch (err: any) {
      showToast(err.message);
    }
  };

  const handleCloseApplication = async (
    payload: {
      hwnd?: number;
      app_id?: string;
      running_id?: string;
      pid?: number;
      process_name?: string;
      close_all_windows?: boolean;
      force?: boolean;
    },
    keyId: string
  ) => {
    setClosingMap((prev) => ({ ...prev, [keyId]: true }));
    try {
      const res = await apiClient.request('/api/apps/close', {
        method: 'POST',
        body: payload,
      });
      if (res.status === 'UNSAVED_WORK_PROMPT' || res.has_unsaved_work) {
        setUnsavedPrompt({
          appName: res.app_name || 'Application',
          dialogTitle: res.dialog_title || res.app_name || 'Unsaved Work Prompt',
          message: res.message,
          payload,
        });
      } else {
        showToast(res.message || 'Closed application on PC');
        setUnsavedPrompt(null);
      }
      await loadApps(false);
    } catch (err: any) {
      showToast(`Close notice: ${err.message}`);
    } finally {
      setClosingMap((prev) => {
        const next = { ...prev };
        delete next[keyId];
        return next;
      });
    }
  };

  const handleWindowAction = async (
    hwnd: number,
    action: 'focus' | 'restore' | 'minimize' | 'close',
    force: boolean = false
  ) => {
    if (action === 'close') {
      await handleCloseApplication(
        { hwnd, close_all_windows: false, force },
        `win_${hwnd}`
      );
      return;
    }
    try {
      const res = await apiClient.request('/api/apps/window-action', {
        method: 'POST',
        body: { hwnd, action, force },
      });
      showToast(res.message);
      refreshRunningOnly();
    } catch (err: any) {
      showToast(err.message);
    }
  };

  const categories = [
    'ALL',
    ...Array.from(new Set(apps.map((a) => a.category || 'Desktop Applications'))).sort(),
  ];

  const filteredApps = apps
    .filter((a) => {
      const matchesSearch =
        !search.trim() ||
        a.name.toLowerCase().includes(search.toLowerCase()) ||
        (a.category || '').toLowerCase().includes(search.toLowerCase());
      const matchesCat =
        selectedCategory === 'ALL' || a.category === selectedCategory;
      return matchesSearch && matchesCat;
    })
    .sort((a, b) => {
      if (sortBy === 'name') return a.name.localeCompare(b.name);
      if (sortBy === 'category') {
        const c = (a.category || '').localeCompare(b.category || '');
        return c !== 0 ? c : a.name.localeCompare(b.name);
      }
      if (a.is_favorite !== b.is_favorite) return a.is_favorite ? -1 : 1;
      if (a.is_running !== b.is_running) return a.is_running ? -1 : 1;
      return a.name.localeCompare(b.name);
    });

  const favorites = apps.filter((a) => a.is_favorite);

  const renderInstalledAppCard = (app: any, keyPrefix: string) => {
    const statusLabel = launchingMap[app.app_id];
    const isClosing = Boolean(closingMap[app.app_id]);
    const winCount = Number(app.window_count || 1);

    return (
      <div
        key={`${keyPrefix}_${app.app_id}`}
        className={`app-card-v2 ${app.is_running ? 'is-running' : ''}`}
      >
        <div className="app-card-header">
          <div className="app-card-identity">
            <div className="app-icon-box">
              <NativeAppIcon iconUrl={app.icon_url} iconHint={app.icon_hint} size={22} />
            </div>
            <div className="app-card-meta">
              <div className="app-card-title" title={app.name}>
                {app.name}
              </div>
              <div className="app-card-desc">
                {app.category || 'Desktop Application'}
                {app.source ? ` • ${app.source}` : ''}
              </div>
            </div>
          </div>

          <button
            type="button"
            className="icon-btn"
            style={{
              width: '32px',
              height: '32px',
              color: app.is_favorite ? '#F59E0B' : '#64748B',
              borderColor: app.is_favorite ? 'rgba(245, 158, 11, 0.35)' : undefined,
              background: app.is_favorite ? 'rgba(245, 158, 11, 0.1)' : undefined,
            }}
            title={app.is_favorite ? 'Unpin Favorite' : 'Pin to Favorites'}
            onClick={() => handleToggleFavorite(app.app_id)}
          >
            <Star size={14} fill={app.is_favorite ? '#F59E0B' : 'transparent'} />
          </button>
        </div>

        <div className="app-card-footer">
          <div className="app-card-status">
            {app.is_running ? (
              <span
                className="pill-badge online"
                style={{ padding: '2px 8px', fontSize: '0.68rem' }}
              >
                <span className="status-dot" />
                Running ({winCount} {winCount === 1 ? 'win' : 'wins'})
              </span>
            ) : (
              <span>Ready to launch</span>
            )}
          </div>

          <div className="app-card-actions">
            {app.is_running && (
              <>
                <button
                  type="button"
                  className="btn btn-sm"
                  title="Activate existing window on desktop"
                  onClick={() => handleLaunch(app.app_id, app.name, true)}
                >
                  <Eye size={13} />
                  <span>Focus</span>
                </button>
                <button
                  type="button"
                  className="btn btn-danger btn-sm"
                  disabled={isClosing}
                  title="Gracefully close running window(s)"
                  onClick={() =>
                    handleCloseApplication(
                      { app_id: app.app_id, close_all_windows: true },
                      app.app_id
                    )
                  }
                >
                  <XCircle size={13} />
                  <span>{isClosing ? 'Closing' : 'Close'}</span>
                </button>
              </>
            )}

            <button
              type="button"
              className="btn btn-primary btn-sm"
              disabled={Boolean(statusLabel)}
              onClick={() => handleLaunch(app.app_id, app.name, false)}
            >
              <Play size={12} />
              <span>{statusLabel || 'Launch'}</span>
            </button>
          </div>
        </div>
      </div>
    );
  };

  return (
    <div className="apps-page">
      {/* Top Bar: Segmented View Switcher + Actions */}
      <div className="card" style={{ padding: '16px 18px' }}>
        <div className="apps-header-bar">
          <div style={{ minWidth: 0, flex: '1 1 240px' }}>
            <div className="card-title">
              <Layers size={18} color="var(--accent-light)" />
              <span>Application Library & Window Manager</span>
            </div>
            <div className="card-subtitle">
              {apps.length} installed Windows applications • {runningApps.length} active desktop window
              {runningApps.length === 1 ? '' : 's'}
            </div>
          </div>

          <div className="apps-header-actions">
            <div className="segmented-control">
              <button
                type="button"
                className={`segment-btn ${activeSection === 'installed' ? 'active' : ''}`}
                onClick={() => setActiveSection('installed')}
              >
                <AppWindow size={14} />
                <span>Installed ({apps.length})</span>
              </button>
              <button
                type="button"
                className={`segment-btn ${activeSection === 'running' ? 'active' : ''}`}
                onClick={() => {
                  setActiveSection('running');
                  refreshRunningOnly();
                }}
              >
                <Layers size={14} />
                <span>Running ({runningApps.length})</span>
              </button>
            </div>

            <button
              type="button"
              className={`icon-btn ${showDiagnostics ? 'active' : ''}`}
              title="Application Launch Diagnostics"
              onClick={() => {
                const next = !showDiagnostics;
                setShowDiagnostics(next);
                if (next) loadDiagnostics();
              }}
            >
              <Stethoscope size={15} />
            </button>

            <button
              type="button"
              className="icon-btn"
              title="Rescan Installed & Running Applications"
              onClick={() => loadApps(true)}
            >
              <RefreshCw size={15} className={loading ? 'spin' : ''} />
            </button>
          </div>
        </div>

        {/* Optional Application Launcher Diagnostics Drawer */}
        {showDiagnostics && (
          <div
            style={{
              marginTop: '14px',
              paddingTop: '14px',
              borderTop: '1px solid var(--border-subtle)',
            }}
          >
            <div
              style={{
                display: 'flex',
                justifyContent: 'space-between',
                alignItems: 'center',
                flexWrap: 'wrap',
                gap: '8px',
                marginBottom: '8px',
              }}
            >
              <span className="section-label" style={{ color: 'var(--accent-light)' }}>
                Interactive Desktop Launcher Diagnostics (WinSta0\Default)
              </span>
              <button type="button" className="btn btn-sm" onClick={loadDiagnostics}>
                Refresh Report
              </button>
            </div>

            {diagnosticsData?.session_info && (
              <div
                style={{
                  fontSize: '0.75rem',
                  color: 'var(--text-secondary)',
                  fontFamily: 'var(--font-mono)',
                  marginBottom: '10px',
                  overflowWrap: 'anywhere',
                }}
              >
                Session ID: {diagnosticsData.session_info.process_session_id} (Console:{' '}
                {diagnosticsData.session_info.active_console_session_id}) • Target Desktop:{' '}
                {diagnosticsData.session_info.target_interactive_desktop}
              </div>
            )}

            {!diagnosticsData?.recent_launches || diagnosticsData.recent_launches.length === 0 ? (
              <p className="card-subtitle">
                No launch diagnostics recorded yet in this session. Launch any application below to inspect its session ID, mechanism, PID, HWND, and initialization time.
              </p>
            ) : (
              <div
                style={{
                  display: 'flex',
                  flexDirection: 'column',
                  gap: '6px',
                  maxHeight: '200px',
                  overflowY: 'auto',
                }}
              >
                {diagnosticsData.recent_launches.slice(0, 8).map((d: any, idx: number) => (
                  <div
                    key={idx}
                    style={{
                      background: 'var(--bg-input)',
                      border: '1px solid var(--border-subtle)',
                      borderRadius: '8px',
                      padding: '8px 11px',
                      fontSize: '0.75rem',
                      minWidth: 0,
                    }}
                  >
                    <div
                      style={{
                        display: 'flex',
                        justifyContent: 'space-between',
                        flexWrap: 'wrap',
                        gap: '8px',
                        fontWeight: 600,
                      }}
                    >
                      <span style={{ overflowWrap: 'anywhere' }}>
                        {d.app_name} ({d.launch_state})
                      </span>
                      <span style={{ fontFamily: 'var(--font-mono)', color: 'var(--text-muted)' }}>
                        {d.init_time_ms} ms
                      </span>
                    </div>
                    <div
                      style={{
                        color: 'var(--text-secondary)',
                        marginTop: '2px',
                        fontFamily: 'var(--font-mono)',
                        fontSize: '0.7rem',
                        overflowWrap: 'anywhere',
                      }}
                    >
                      PID: {d.pid ?? 'N/A'} • HWND: {d.hwnd ?? 'None'} • Session:{' '}
                      {d.process_session_id} • {d.launch_mechanism}
                    </div>
                    <div
                      style={{
                        color: 'var(--text-muted)',
                        marginTop: '2px',
                        overflowWrap: 'anywhere',
                      }}
                    >
                      {d.diagnostic_explanation}
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>
        )}
      </div>

      {/* SECTION A: INSTALLED APPLICATIONS */}
      {activeSection === 'installed' && (
        <>
          {/* Pinned Favorites */}
          {favorites.length > 0 && !search.trim() && selectedCategory === 'ALL' && (
            <div className="section-block">
              <div className="section-header-row">
                <span className="section-label">Pinned Favorites</span>
                <span style={{ fontSize: '0.73rem', color: 'var(--text-muted)' }}>
                  {favorites.length} pinned
                </span>
              </div>
              <div className="app-library-grid">
                {favorites.map((app) => renderInstalledAppCard(app, 'fav'))}
              </div>
            </div>
          )}

          {/* Recently Used Strip */}
          {recentApps.length > 0 && !search.trim() && (
            <div className="apps-recent-rail">
              <span className="section-label" style={{ flexShrink: 0 }}>
                Recent:
              </span>
              {recentApps.slice(0, 6).map((r) => (
                <button
                  key={r.app_id}
                  type="button"
                  className="btn btn-sm"
                  style={{ flexShrink: 0 }}
                  onClick={() => handleLaunch(r.app_id, r.name, false)}
                >
                  <Play size={11} color="var(--accent-light)" />
                  <span>{r.name}</span>
                </button>
              ))}
            </div>
          )}

          {/* Search, Category Filter Chips & Sort Controls */}
          <div className="card">
            <div className="apps-filter-toolbar">
              <div className="apps-search-box">
                <Search size={15} color="#64748B" />
                <input
                  className="input-field"
                  style={{ paddingLeft: '36px' }}
                  placeholder="Search applications (Notepad, Paint, Edge, Settings...)"
                  value={search}
                  onChange={(e) => setSearch(e.target.value)}
                />
              </div>

              <select
                className="select-field"
                aria-label="Filter by category"
                value={selectedCategory}
                onChange={(e) => setSelectedCategory(e.target.value)}
              >
                {categories.map((cat) => (
                  <option key={cat} value={cat}>
                    {cat === 'ALL' ? 'All Categories' : cat}
                  </option>
                ))}
              </select>

              <select
                className="select-field"
                aria-label="Sort applications"
                value={sortBy}
                onChange={(e) => setSortBy(e.target.value as any)}
              >
                <option value="default">Sort: Pinned & Active</option>
                <option value="name">Sort: A – Z</option>
                <option value="category">Sort: Category</option>
              </select>
            </div>

            {/* One-Tap Category Pill Rail */}
            {categories.length > 2 && (
              <div className="apps-recent-rail" style={{ marginBottom: '14px' }}>
                {categories.map((cat) => (
                  <button
                    key={cat}
                    type="button"
                    className={`filter-chip ${selectedCategory === cat ? 'active' : ''}`}
                    onClick={() => setSelectedCategory(cat)}
                  >
                    {cat === 'ALL' ? 'All Apps' : cat}
                  </button>
                ))}
              </div>
            )}

            <div
              style={{
                display: 'flex',
                alignItems: 'center',
                justifyContent: 'space-between',
                flexWrap: 'wrap',
                gap: '8px',
                marginBottom: '12px',
              }}
            >
              <span className="section-label">
                {selectedCategory === 'ALL' ? 'Installed Applications' : selectedCategory} (
                {filteredApps.length})
              </span>
              {(search.trim() || selectedCategory !== 'ALL') && (
                <button
                  type="button"
                  className="btn btn-sm"
                  onClick={() => {
                    setSearch('');
                    setSelectedCategory('ALL');
                  }}
                >
                  Reset Filters
                </button>
              )}
            </div>

            {loading && apps.length === 0 ? (
              <div
                style={{
                  textAlign: 'center',
                  padding: '32px 12px',
                  color: 'var(--text-secondary)',
                  display: 'flex',
                  flexDirection: 'column',
                  alignItems: 'center',
                  gap: '8px',
                }}
              >
                <RefreshCw size={20} color="var(--accent-light)" className="spin" />
                <span>Scanning installed Windows applications...</span>
              </div>
            ) : filteredApps.length === 0 ? (
              <div
                style={{
                  textAlign: 'center',
                  padding: '28px 12px',
                  color: 'var(--text-secondary)',
                }}
              >
                No applications match "{search}".
              </div>
            ) : (
              <div className="app-library-grid">
                {filteredApps.map((app) => renderInstalledAppCard(app, 'lib'))}
              </div>
            )}
          </div>
        </>
      )}

      {/* SECTION B: RUNNING APPLICATIONS */}
      {activeSection === 'running' && (
        <div className="card">
          <div className="card-header">
            <div style={{ minWidth: 0, flex: '1 1 220px' }}>
              <div className="card-title">
                <Layers size={18} color="#10B981" />
                <span>Active Desktop Applications ({runningApps.length})</span>
              </div>
              <p className="card-subtitle">
                Verified visible user-facing windows on your interactive Windows desktop. Expand any card to switch or close individual windows.
              </p>
            </div>
            <button type="button" className="btn btn-sm" onClick={() => loadApps(false)}>
              <RefreshCw size={14} /> Refresh
            </button>
          </div>

          {runningApps.length === 0 ? (
            <div
              style={{
                textAlign: 'center',
                padding: '32px 16px',
                color: 'var(--text-secondary)',
              }}
            >
              No user-facing application windows are currently open on the desktop.
            </div>
          ) : (
            <div style={{ display: 'flex', flexDirection: 'column', gap: '10px', minWidth: 0 }}>
              {runningApps.map((rapp) => {
                const rKey = rapp.running_id;
                const isExpanded = expandedRunningId === rKey;
                const isClosing = Boolean(closingMap[rKey]);
                const firstHwnd = rapp.windows?.[0]?.hwnd;

                return (
                  <div
                    key={rKey}
                    className={`running-app-card ${
                      rapp.has_foreground_window ? 'is-foreground' : ''
                    }`}
                  >
                    <div
                      style={{
                        display: 'flex',
                        alignItems: 'center',
                        justifyContent: 'space-between',
                        gap: '12px',
                        flexWrap: 'wrap',
                        minWidth: 0,
                      }}
                    >
                      <div
                        style={{
                          display: 'flex',
                          alignItems: 'center',
                          gap: '12px',
                          minWidth: 0,
                          flex: '1 1 220px',
                        }}
                      >
                        <div className="app-icon-box">
                          <NativeAppIcon
                            iconUrl={rapp.icon_url}
                            iconHint={rapp.icon_hint}
                            size={20}
                          />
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
                            <span
                              style={{
                                fontWeight: 700,
                                fontSize: '0.91rem',
                                overflowWrap: 'anywhere',
                              }}
                            >
                              {rapp.name}
                            </span>
                            <span
                              className="pill-badge online"
                              style={{ padding: '2px 7px', fontSize: '0.66rem' }}
                            >
                              Running
                            </span>
                            {rapp.has_foreground_window && (
                              <span
                                className="pill-badge lan"
                                style={{ padding: '2px 7px', fontSize: '0.66rem' }}
                              >
                                Active Window
                              </span>
                            )}
                            <span style={{ fontSize: '0.72rem', color: 'var(--text-muted)' }}>
                              {rapp.window_count} {rapp.window_count === 1 ? 'Window' : 'Windows'}
                            </span>
                          </div>
                          <div
                            style={{
                              fontSize: '0.78rem',
                              color: 'var(--text-secondary)',
                              marginTop: '3px',
                              display: '-webkit-box',
                              WebkitLineClamp: 2,
                              WebkitBoxOrient: 'vertical',
                              overflow: 'hidden',
                              overflowWrap: 'anywhere',
                            }}
                          >
                            {rapp.active_window_title}
                          </div>
                        </div>
                      </div>

                      <div
                        style={{
                          display: 'flex',
                          alignItems: 'center',
                          gap: '7px',
                          flexWrap: 'wrap',
                          maxWidth: '100%',
                        }}
                      >
                        {firstHwnd && (
                          <button
                            type="button"
                            className="btn btn-sm"
                            onClick={() => handleWindowAction(firstHwnd, 'focus')}
                          >
                            <Eye size={13} /> Activate
                          </button>
                        )}
                        {rapp.window_count > 1 && (
                          <button
                            type="button"
                            className="btn btn-sm"
                            onClick={() => setExpandedRunningId(isExpanded ? null : rKey)}
                          >
                            <Layers size={13} />{' '}
                            {isExpanded ? 'Hide Windows' : `Windows (${rapp.window_count})`}
                          </button>
                        )}
                        <button
                          type="button"
                          className="btn btn-danger btn-sm"
                          disabled={isClosing}
                          onClick={() =>
                            handleCloseApplication(
                              {
                                app_id: rapp.app_id,
                                running_id: rapp.running_id,
                                process_name: rapp.process_name,
                                close_all_windows: true,
                              },
                              rKey
                            )
                          }
                        >
                          <XCircle size={13} />
                          <span>
                            {isClosing
                              ? 'Closing...'
                              : rapp.window_count > 1
                              ? `Close All (${rapp.window_count})`
                              : 'Close'}
                          </span>
                        </button>
                      </div>
                    </div>

                    {(isExpanded || rapp.window_count > 1) && rapp.windows?.length > 0 && (
                      <div
                        style={{
                          marginTop: '11px',
                          paddingTop: '10px',
                          borderTop: '1px solid var(--border-subtle)',
                          display: 'flex',
                          flexDirection: 'column',
                          gap: '6px',
                          minWidth: 0,
                        }}
                      >
                        {rapp.windows.map((win: any) => (
                          <div key={win.hwnd} className="running-window-row">
                            <div style={{ minWidth: 0, flex: '1 1 180px' }}>
                              <div
                                style={{
                                  fontSize: '0.79rem',
                                  fontWeight: 600,
                                  display: '-webkit-box',
                                  WebkitLineClamp: 2,
                                  WebkitBoxOrient: 'vertical',
                                  overflow: 'hidden',
                                  overflowWrap: 'anywhere',
                                }}
                              >
                                {win.title}
                              </div>
                              <div
                                style={{
                                  fontSize: '0.68rem',
                                  color: 'var(--text-muted)',
                                  fontFamily: 'var(--font-mono)',
                                  overflowWrap: 'anywhere',
                                }}
                              >
                                HWND {win.hwnd} • PID {win.pid}
                                {win.is_minimized ? ' • Minimized' : ''}
                              </div>
                            </div>

                            <div
                              style={{
                                display: 'flex',
                                gap: '6px',
                                flexWrap: 'wrap',
                                maxWidth: '100%',
                              }}
                            >
                              <button
                                type="button"
                                className="btn btn-sm"
                                onClick={() =>
                                  handleWindowAction(
                                    win.hwnd,
                                    win.is_minimized ? 'restore' : 'focus'
                                  )
                                }
                              >
                                {win.is_minimized ? <Maximize2 size={12} /> : <Eye size={12} />}
                                <span>{win.is_minimized ? 'Restore' : 'Focus'}</span>
                              </button>
                              <button
                                type="button"
                                className="btn btn-sm"
                                title="Minimize window"
                                onClick={() => handleWindowAction(win.hwnd, 'minimize')}
                              >
                                <Minimize2 size={12} />
                              </button>
                              <button
                                type="button"
                                className="btn btn-danger btn-sm"
                                onClick={() => handleWindowAction(win.hwnd, 'close')}
                              >
                                Close
                              </button>
                            </div>
                          </div>
                        ))}
                      </div>
                    )}
                  </div>
                );
              })}
            </div>
          )}
        </div>
      )}

      {/* Unsaved Work Modal */}
      {unsavedPrompt && (
        <div className="modal-backdrop">
          <div className="modal-card">
            <div className="card-title" style={{ color: '#FBBF24', marginBottom: '10px' }}>
              <AlertTriangle size={20} />
              <span>Unsaved Work Detected — {unsavedPrompt.appName}</span>
            </div>
            <p
              className="card-subtitle"
              style={{ color: 'var(--text-primary)', marginBottom: '16px' }}
            >
              {unsavedPrompt.message}
            </p>
            <div style={{ display: 'flex', justifyContent: 'flex-end', gap: '8px' }}>
              <button type="button" className="btn" onClick={() => setUnsavedPrompt(null)}>
                Keep Open
              </button>
              <button
                type="button"
                className="btn btn-danger"
                onClick={() =>
                  handleCloseApplication(
                    { ...unsavedPrompt.payload, force: true },
                    'force_close'
                  )
                }
              >
                Force Close Anyway
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
};

// ============================================================================
// 2. STUDIO UNIVERSAL MEDIA CENTER
// ============================================================================
export const MediaTab: React.FC<{
  showToast: (msg: string) => void;
  onMediaStateUpdate?: (state: any) => void;
}> = ({ showToast, onMediaStateUpdate }) => {
  const [mediaState, setMediaState] = useState<any>(null);
  const [volume, setVolume] = useState<number>(50);
  const [seekPreview, setSeekPreview] = useState<number | null>(null);
  const [showAppMixer, setShowAppMixer] = useState<boolean>(false);

  const loadMedia = async () => {
    try {
      const res = await apiClient.request('/api/media/state');
      setMediaState(res);
      setVolume(res.volume_percent ?? 50);
      if (onMediaStateUpdate) onMediaStateUpdate(res);
    } catch {
      // ignore background poll error
    }
  };

  useEffect(() => {
    loadMedia();
    const id = setInterval(loadMedia, 2000);
    return () => clearInterval(id);
  }, []);

  const formatTime = (sec: number) => {
    if (!sec || sec < 0 || !Number.isFinite(sec)) return '0:00';
    const total = Math.floor(sec);
    const hrs = Math.floor(total / 3600);
    const mins = Math.floor((total % 3600) / 60);
    const s = total % 60;
    if (hrs > 0) {
      return `${hrs}:${mins.toString().padStart(2, '0')}:${s.toString().padStart(2, '0')}`;
    }
    return `${mins}:${s.toString().padStart(2, '0')}`;
  };

  const activeSession = mediaState?.active_session || null;
  const allSessions: any[] = mediaState?.media_sessions || [];
  const caps = activeSession?.capabilities || {
    can_play: true,
    can_pause: true,
    can_play_pause: true,
    can_next: true,
    can_previous: true,
    can_stop: true,
    can_seek: false,
  };

  const handleTransport = async (
    command: string,
    extra?: { session_id?: string; position_seconds?: number; delta_seconds?: number }
  ) => {
    try {
      const res = await apiClient.request('/api/media/transport', {
        method: 'POST',
        body: {
          command,
          session_id: extra?.session_id ?? activeSession?.session_id,
          position_seconds: extra?.position_seconds,
          delta_seconds: extra?.delta_seconds,
        },
      });
      if (res.state) {
        setMediaState(res.state);
        setVolume(res.state.volume_percent ?? volume);
        if (onMediaStateUpdate) onMediaStateUpdate(res.state);
      }
    } catch (err: any) {
      showToast(err.message);
    }
  };

  const handleSelectSession = async (sessionId: string) => {
    try {
      const res = await apiClient.request('/api/media/session', {
        method: 'POST',
        body: { session_id: sessionId },
      });
      setMediaState(res);
      if (onMediaStateUpdate) onMediaStateUpdate(res);
      showToast(`Controlling media source: ${res.active_media_platform || res.active_media_app}`);
    } catch (err: any) {
      showToast(err.message);
    }
  };

  const handleSetVolume = async (val: number) => {
    setVolume(val);
    try {
      const res = await apiClient.request('/api/media/volume', {
        method: 'POST',
        body: { action: 'set', level: val },
      });
      setMediaState((prev: any) => ({ ...prev, ...res }));
    } catch (err: any) {
      showToast(err.message);
    }
  };

  const handleMuteToggle = async () => {
    try {
      const res = await apiClient.request('/api/media/volume', {
        method: 'POST',
        body: { action: 'mute' },
      });
      setMediaState((prev: any) => ({ ...prev, ...res }));
    } catch (err: any) {
      showToast(err.message);
    }
  };

  const handleAppVolume = async (pid: number, val: number) => {
    try {
      const res = await apiClient.request('/api/media/volume', {
        method: 'POST',
        body: { action: 'app_session', pid, level: val },
      });
      setMediaState((prev: any) => ({ ...prev, ...res }));
    } catch (err: any) {
      showToast(err.message);
    }
  };

  const handleSelectDevice = async (deviceId: string) => {
    try {
      const res = await apiClient.request('/api/media/volume', {
        method: 'POST',
        body: { action: 'select_device', device_id: deviceId },
      });
      setMediaState((prev: any) => ({ ...prev, ...res }));
      showToast('Updated audio output device');
    } catch (err: any) {
      showToast(err.message);
    }
  };

  const currentPos =
    seekPreview !== null ? seekPreview : Number(activeSession?.position_seconds || 0);
  const totalDur = Number(activeSession?.duration_seconds || 0);
  const seekPct = totalDur > 0 ? Math.min(100, Math.max(0, (currentPos / totalDur) * 100)) : 0;
  const isPlaying = Boolean(activeSession?.is_playing);
  const statusLabel = activeSession?.playback_status || 'No Media Detected';

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: '16px', minWidth: 0 }}>
      {/* ATMOSPHERIC NOW PLAYING STUDIO STAGE */}
      <div className="now-playing-stage">
        {activeSession?.artwork_base64 && (
          <div
            className="now-playing-backdrop"
            style={{ backgroundImage: `url(${activeSession.artwork_base64})` }}
          />
        )}

        <div
          style={{
            position: 'relative',
            zIndex: 1,
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'space-between',
            flexWrap: 'wrap',
            gap: '10px',
            paddingBottom: '16px',
            marginBottom: '18px',
            borderBottom: '1px solid rgba(255, 255, 255, 0.08)',
          }}
        >
          <div style={{ display: 'flex', alignItems: 'center', gap: '8px', minWidth: 0 }}>
            <Radio size={17} color="var(--accent-light)" />
            <span style={{ fontWeight: 700, fontSize: '0.92rem' }}>Universal PC Media Stage</span>
          </div>

          <div style={{ display: 'flex', alignItems: 'center', gap: '8px', flexWrap: 'wrap' }}>
            <span
              className={`pill-badge ${
                isPlaying ? 'online' : activeSession ? 'sleeping' : 'offline'
              }`}
            >
              {isPlaying ? (
                <span className="eq-bars">
                  <span />
                  <span />
                  <span />
                </span>
              ) : (
                <span className="status-dot" />
              )}
              {statusLabel.toUpperCase()}
            </span>
            {activeSession && (
              <span className="pill-badge lan">
                <AppCategoryIcon hint={activeSession.icon_hint} size={12} />
                <span>{activeSession.source_platform || activeSession.app_name}</span>
              </span>
            )}
          </div>
        </div>

        <div className="now-playing-layout">
          {/* Media Artwork / Thumbnail Centerpiece */}
          <div className="media-artwork-frame">
            {activeSession?.artwork_base64 ? (
              <img
                src={activeSession.artwork_base64}
                alt={activeSession.title || 'Media Artwork'}
              />
            ) : (
              <div className="media-fallback-art">
                <AppCategoryIcon hint={activeSession?.icon_hint || 'music'} size={44} />
                <div
                  style={{
                    fontSize: '0.78rem',
                    fontWeight: 700,
                    color: 'var(--text-primary)',
                  }}
                >
                  {activeSession?.app_name || 'No Active Media'}
                </div>
                <div style={{ fontSize: '0.68rem', color: 'var(--text-muted)' }}>
                  {activeSession
                    ? activeSession.source_platform
                    : 'Play a YouTube video, Spotify track, or VLC media on your PC'}
                </div>
              </div>
            )}
          </div>

          {/* Track / Video Metadata & Transport Controls */}
          <div style={{ minWidth: 0 }}>
            <div
              style={{
                display: 'flex',
                alignItems: 'center',
                gap: '8px',
                flexWrap: 'wrap',
                marginBottom: '8px',
              }}
            >
              <span className="pill-badge lan">
                {activeSession?.source_platform || 'Windows System Audio'}
              </span>
              {activeSession?.capabilities?.provider && (
                <span style={{ fontSize: '0.7rem', color: 'var(--text-muted)' }}>
                  via {activeSession.capabilities.provider}
                </span>
              )}
            </div>

            <div className="media-track-title">
              {activeSession?.title || 'No Media Detected on PC'}
            </div>
            <div className="media-track-artist">
              {activeSession?.artist ||
                'Start playback in Chrome, Edge, Brave, Spotify, or VLC to control it from your phone'}
              {activeSession?.album ? ` — ${activeSession.album}` : ''}
            </div>

            {/* Interactive Filled Gradient Timeline Bar */}
            {totalDur > 0 && (
              <div className="media-timeline-wrap">
                <input
                  type="range"
                  min={0}
                  max={Math.max(1, Math.floor(totalDur))}
                  value={Math.min(Math.floor(totalDur), Math.floor(currentPos))}
                  disabled={!caps.can_seek}
                  className="media-Range-slider"
                  style={{ '--fill-pct': `${seekPct.toFixed(1)}%` } as React.CSSProperties}
                  onChange={(e) => setSeekPreview(Number(e.target.value))}
                  onMouseUp={() => {
                    if (seekPreview !== null) {
                      handleTransport('seek', { position_seconds: seekPreview });
                      setSeekPreview(null);
                    }
                  }}
                  onTouchEnd={() => {
                    if (seekPreview !== null) {
                      handleTransport('seek', { position_seconds: seekPreview });
                      setSeekPreview(null);
                    }
                  }}
                />
                <div className="media-time-labels">
                  <span>{formatTime(currentPos)}</span>
                  <span>
                    {caps.can_seek ? 'Interactive Seek Enabled' : 'Live Stream / Fixed Timeline'}
                  </span>
                  <span>{formatTime(totalDur)}</span>
                </div>
              </div>
            )}

            {/* Studio Playback Transport Controls */}
            <div className="media-transport-row">
              {caps.can_seek && (
                <button
                  type="button"
                  className="media-ctrl-btn"
                  title="Seek Backward 10s"
                  onClick={() => handleTransport('seek_relative', { delta_seconds: -10 })}
                >
                  <RotateCcw size={17} />
                </button>
              )}

              <button
                type="button"
                className="media-ctrl-btn"
                title="Previous Track"
                disabled={activeSession ? !caps.can_previous : false}
                onClick={() => handleTransport('previous')}
              >
                <SkipBack size={18} />
              </button>

              <button
                type="button"
                className="media-play-hero-btn"
                title={isPlaying ? 'Pause' : 'Play'}
                onClick={() => handleTransport(isPlaying ? 'pause' : 'play_pause')}
              >
                {isPlaying ? (
                  <Pause size={24} />
                ) : (
                  <Play size={24} style={{ marginLeft: '2px' }} />
                )}
              </button>

              <button
                type="button"
                className="media-ctrl-btn"
                title="Next Track"
                disabled={activeSession ? !caps.can_next : false}
                onClick={() => handleTransport('next')}
              >
                <SkipForward size={18} />
              </button>

              {caps.can_seek ? (
                <button
                  type="button"
                  className="media-ctrl-btn"
                  title="Seek Forward 10s"
                  onClick={() => handleTransport('seek_relative', { delta_seconds: 10 })}
                >
                  <RotateCw size={17} />
                </button>
              ) : (
                <button
                  type="button"
                  className="media-ctrl-btn"
                  title="Stop Playback"
                  disabled={activeSession ? !caps.can_stop : false}
                  onClick={() => handleTransport('stop')}
                >
                  <Square size={16} />
                </button>
              )}
            </div>

            {activeSession?.capabilities?.limitation_note && (
              <div
                style={{
                  marginTop: '12px',
                  fontSize: '0.73rem',
                  color: 'var(--text-muted)',
                  textAlign: 'center',
                }}
              >
                {activeSession.capabilities.limitation_note}
              </div>
            )}
          </div>
        </div>
      </div>

      {/* MULTIPLE MEDIA SESSIONS SELECTOR */}
      <div className="card">
        <div className="card-header">
          <div>
            <div className="card-title">
              <Layers size={18} color="var(--accent-light)" />
              <span>Active Media Sources ({allSessions.length})</span>
            </div>
            <p className="card-subtitle">
              Select which PC application receives your playback commands
            </p>
          </div>
          <button type="button" className="btn btn-sm" onClick={loadMedia}>
            <RefreshCw size={14} /> Sync Sessions
          </button>
        </div>

        {allSessions.length === 0 ? (
          <div
            style={{
              padding: '16px',
              textAlign: 'center',
              color: 'var(--text-secondary)',
              fontSize: '0.82rem',
            }}
          >
            No active media sessions detected right now. Start playing audio or video on your PC and it will appear here automatically.
          </div>
        ) : (
          <div className="media-sources-grid">
            {allSessions.map((sess) => (
              <button
                type="button"
                key={sess.session_id}
                className={`media-source-card ${sess.is_selected ? 'selected' : ''}`}
                onClick={() => handleSelectSession(sess.session_id)}
              >
                <div
                  style={{
                    display: 'flex',
                    alignItems: 'center',
                    gap: '11px',
                    minWidth: 0,
                    flex: 1,
                  }}
                >
                  <div className="app-icon-box">
                    <AppCategoryIcon hint={sess.icon_hint} size={18} />
                  </div>
                  <div style={{ minWidth: 0, flex: 1 }}>
                    <div style={{ display: 'flex', alignItems: 'center', gap: '6px' }}>
                      <span
                        style={{
                          fontWeight: 700,
                          fontSize: '0.84rem',
                          color: 'var(--text-primary)',
                        }}
                      >
                        {sess.source_platform || sess.app_name}
                      </span>
                      {sess.is_selected && (
                        <CheckCircle2 size={14} color="var(--accent-light)" />
                      )}
                    </div>
                    <div
                      style={{
                        fontSize: '0.76rem',
                        color: 'var(--text-secondary)',
                        whiteSpace: 'nowrap',
                        overflow: 'hidden',
                        textOverflow: 'ellipsis',
                      }}
                    >
                      {sess.title}
                    </div>
                  </div>
                </div>

                <span
                  className={`pill-badge ${sess.is_playing ? 'online' : 'sleeping'}`}
                  style={{ flexShrink: 0 }}
                >
                  {sess.playback_status}
                </span>
              </button>
            ))}
          </div>
        )}
      </div>

      {/* AUDIO OUTPUT & MASTER / PER-APP VOLUME MIXER */}
      <div className="card">
        <div className="card-header">
          <div>
            <div className="card-title">
              <Speaker size={18} color="var(--accent-light)" />
              <span>System Audio & Output Control</span>
            </div>
            <p className="card-subtitle">
              Windows CoreAudio master volume, output device routing, and per-application mixer
            </p>
          </div>
          <button
            type="button"
            className={`btn btn-sm ${mediaState?.is_muted ? 'btn-danger' : ''}`}
            onClick={handleMuteToggle}
          >
            {mediaState?.is_muted ? <VolumeX size={15} /> : <Volume2 size={15} />}
            <span>{mediaState?.is_muted ? 'Unmute PC' : 'Mute PC'}</span>
          </button>
        </div>

        {/* Master Volume Slider */}
        <div
          style={{
            background: 'rgba(11, 15, 24, 0.75)',
            border: '1px solid var(--border-subtle)',
            borderRadius: '14px',
            padding: '15px 16px',
            marginBottom: '14px',
          }}
        >
          <div style={{ display: 'flex', justifyContent: 'space-between', marginBottom: '9px' }}>
            <span style={{ fontSize: '0.83rem', fontWeight: 700 }}>Master System Volume</span>
            <span
              style={{
                fontFamily: 'var(--font-mono)',
                fontWeight: 700,
                color: mediaState?.is_muted ? '#F87171' : 'var(--accent-light)',
              }}
            >
              {mediaState?.is_muted ? 'MUTED' : `${volume}%`}
            </span>
          </div>
          <input
            type="range"
            min={0}
            max={100}
            value={volume}
            onChange={(e) => handleSetVolume(Number(e.target.value))}
            className="media-Range-slider"
            style={{ '--fill-pct': `${volume}%` } as React.CSSProperties}
          />
          <div
            style={{
              display: 'flex',
              justifyContent: 'space-between',
              gap: '8px',
              marginTop: '12px',
              flexWrap: 'wrap',
            }}
          >
            {[0, 25, 50, 75, 100].map((preset) => (
              <button
                type="button"
                key={preset}
                className={`btn btn-sm ${volume === preset ? 'btn-primary' : ''}`}
                style={{ flex: '1 1 50px' }}
                onClick={() => handleSetVolume(preset)}
              >
                {preset}%
              </button>
            ))}
          </div>
        </div>

        {/* Audio Output Device Selector */}
        {mediaState?.output_devices?.length > 0 && (
          <div style={{ marginBottom: '14px' }}>
            <div className="section-label" style={{ marginBottom: '8px' }}>
              Audio Output Device
            </div>
            <div style={{ display: 'flex', flexDirection: 'column', gap: '6px' }}>
              {mediaState.output_devices.map((dev: any) => (
                <div
                  key={dev.id}
                  onClick={() => handleSelectDevice(dev.id)}
                  style={{
                    display: 'flex',
                    alignItems: 'center',
                    justifyContent: 'space-between',
                    flexWrap: 'wrap',
                    gap: '8px',
                    padding: '10px 12px',
                    borderRadius: '10px',
                    cursor: 'pointer',
                    background: dev.is_default
                      ? 'var(--accent-subtle)'
                      : 'rgba(11, 15, 24, 0.72)',
                    border: `1px solid ${
                      dev.is_default ? 'var(--accent-border)' : 'var(--border-subtle)'
                    }`,
                  }}
                >
                  <span
                    style={{
                      fontSize: '0.83rem',
                      fontWeight: 600,
                      overflowWrap: 'anywhere',
                    }}
                  >
                    {dev.name}
                  </span>
                  <span className={`pill-badge ${dev.is_default ? 'lan' : 'online'}`}>
                    {dev.is_default ? 'Selected Output' : 'Available'}
                  </span>
                </div>
              ))}
            </div>
          </div>
        )}

        {/* Per-Application Audio Mixer */}
        {mediaState?.app_sessions?.length > 0 && (
          <div>
            <div
              style={{
                display: 'flex',
                alignItems: 'center',
                justifyContent: 'space-between',
                flexWrap: 'wrap',
                gap: '8px',
                marginBottom: '8px',
              }}
            >
              <span className="section-label">
                Individual Application Volume ({mediaState.app_sessions.length})
              </span>
              <button
                type="button"
                className="btn btn-sm"
                onClick={() => setShowAppMixer(!showAppMixer)}
              >
                {showAppMixer ? 'Hide Mixer' : 'Expand App Mixer'}
              </button>
            </div>

            {showAppMixer && (
              <div style={{ display: 'flex', flexDirection: 'column', gap: '8px' }}>
                {mediaState.app_sessions.map((s: any) => (
                  <div
                    key={s.pid}
                    style={{
                      background: 'rgba(11, 15, 24, 0.75)',
                      border: '1px solid var(--border-subtle)',
                      borderRadius: '10px',
                      padding: '10px 12px',
                    }}
                  >
                    <div
                      style={{
                        display: 'flex',
                        justifyContent: 'space-between',
                        marginBottom: '6px',
                        gap: '8px',
                      }}
                    >
                      <span
                        style={{
                          fontSize: '0.81rem',
                          fontWeight: 600,
                          overflowWrap: 'anywhere',
                        }}
                      >
                        {s.friendly_name || s.name}{' '}
                        <span style={{ color: 'var(--text-muted)', fontWeight: 400 }}>
                          (PID {s.pid})
                        </span>
                      </span>
                      <span
                        style={{
                          fontFamily: 'var(--font-mono)',
                          fontSize: '0.78rem',
                          color: '#34D399',
                        }}
                      >
                        {s.volume_percent}%
                      </span>
                    </div>
                    <input
                      type="range"
                      min={0}
                      max={100}
                      defaultValue={s.volume_percent}
                      onMouseUp={(e) =>
                        handleAppVolume(s.pid, Number((e.target as HTMLInputElement).value))
                      }
                      onTouchEnd={(e) =>
                        handleAppVolume(s.pid, Number((e.target as HTMLInputElement).value))
                      }
                      className="media-Range-slider"
                      style={
                        { '--fill-pct': `${s.volume_percent ?? 100}%` } as React.CSSProperties
                      }
                    />
                  </div>
                ))}
              </div>
            )}
          </div>
        )}
      </div>
    </div>
  );
};

// ============================================================================
// 3. SYSTEM TELEMETRY COCKPIT WITH LIVE ROLLING SPARKLINES
// ============================================================================
export const MonitorTab: React.FC<{ showToast: (msg: string) => void }> = ({
  showToast,
}) => {
  const [metrics, setMetrics] = useState<any>(null);
  const [cpuHistory, setCpuHistory] = useState<number[]>([]);
  const [ramHistory, setRamHistory] = useState<number[]>([]);

  const loadMetrics = async () => {
    try {
      const res = await apiClient.request('/api/system/metrics');
      setMetrics(res);
      const cVal = Number(res?.cpu?.usage_percent ?? 0);
      const rVal = Number(res?.ram?.percent ?? 0);
      setCpuHistory((prev) => [...prev.slice(-23), cVal]);
      setRamHistory((prev) => [...prev.slice(-23), rVal]);
    } catch (err: any) {
      showToast(err.message);
    }
  };

  useEffect(() => {
    loadMetrics();
    const id = setInterval(loadMetrics, 2500);
    return () => clearInterval(id);
  }, []);

  if (!metrics) {
    return (
      <div className="card">
        <div className="card-title">
          <Activity size={18} color="var(--accent-light)" />
          <span>Loading Live System Telemetry...</span>
        </div>
      </div>
    );
  }

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: '16px', minWidth: 0 }}>
      {/* OS & Real-Time CPU/RAM Sparkline Cockpit */}
      <div className="card">
        <div className="card-header">
          <div>
            <div className="card-title">
              <Cpu size={18} color="var(--accent-light)" />
              <span>{metrics.os?.hostname} — Hardware & System Telemetry</span>
            </div>
            <p className="card-subtitle">
              {metrics.os?.os_Caption ||
                `${metrics.os?.system} ${metrics.os?.release} (${metrics.os?.version})`}
            </p>
          </div>
          <span className="pill-badge online">
            <Clock size={12} /> Uptime: {metrics.uptime?.formatted}
          </span>
        </div>

        <div className="grid-2">
          <div className="metric-box">
            <div
              style={{
                display: 'flex',
                justifyContent: 'space-between',
                alignItems: 'baseline',
                gap: '8px',
              }}
            >
              <div className="metric-label">CPU Utilization</div>
              <div className="metric-value" style={{ marginTop: 0 }}>
                {metrics.cpu?.usage_percent}%
              </div>
            </div>
            <TelemetrySparkline
              samples={cpuHistory}
              stroke="#3B82F6"
              fillId="cpuSparkGrad"
            />
            <div className="progress-track" style={{ marginTop: '8px' }}>
              <div
                className={`progress-fill ${
                  metrics.cpu?.usage_percent > 85 ? 'danger' : ''
                }`}
                style={{ width: `${metrics.cpu?.usage_percent || 0}%` }}
              />
            </div>
            <div className="metric-sub">
              {metrics.cpu?.name} • {metrics.cpu?.Logical_cores} Threads @{' '}
              {(metrics.cpu?.frequency_mhz / 1000).toFixed(2)} GHz
            </div>
          </div>

          <div className="metric-box">
            <div
              style={{
                display: 'flex',
                justifyContent: 'space-between',
                alignItems: 'baseline',
                gap: '8px',
              }}
            >
              <div className="metric-label">Memory (RAM)</div>
              <div className="metric-value" style={{ marginTop: 0 }}>
                {metrics.ram?.percent}%
              </div>
            </div>
            <TelemetrySparkline
              samples={ramHistory}
              stroke="#10B981"
              fillId="ramSparkGrad"
            />
            <div className="progress-track" style={{ marginTop: '8px' }}>
              <div
                className={`progress-fill ${
                  metrics.ram?.percent > 85 ? 'amber' : 'emerald'
                }`}
                style={{ width: `${metrics.ram?.percent || 0}%` }}
              />
            </div>
            <div className="metric-sub">
              {metrics.ram?.used_gb} GB used / {metrics.ram?.total_gb} GB total (
              {metrics.ram?.available_gb} GB free)
            </div>
          </div>
        </div>

        {/* Network & Power Status */}
        <div className="grid-2" style={{ marginTop: '12px' }}>
          <div className="metric-box">
            <div className="metric-label" style={{ display: 'flex', alignItems: 'center', gap: '6px' }}>
              <Wifi size={13} color="var(--accent-light)" /> Network Throughput
            </div>
            <div className="metric-value" style={{ fontSize: '0.98rem' }}>
              ↓ {metrics.network?.down_kbps} KB/s • ↑ {metrics.network?.up_kbps} KB/s
            </div>
            <div className="metric-sub">
              Total Received: {metrics.network?.total_recv_gb} GB • Sent:{' '}
              {metrics.network?.total_sent_gb} GB
            </div>
          </div>

          <div className="metric-box">
            <div className="metric-label">Power & Battery</div>
            <div
              className="metric-value"
              style={{
                fontSize: '0.98rem',
                display: 'flex',
                alignItems: 'center',
                gap: '6px',
              }}
            >
              <BatteryCharging size={16} color="#34D399" />
              <span>
                {metrics.battery?.has_battery
                  ? `${metrics.battery.percent}% (${
                      metrics.battery.power_plugged ? 'Charging' : 'On Battery'
                    })`
                  : 'AC Desktop Power'}
              </span>
            </div>
            <div className="metric-sub">Boot Time: {metrics.uptime?.boot_time}</div>
          </div>
        </div>
      </div>

      {/* GPU Telemetry */}
      {metrics.gpus?.length > 0 && (
        <div className="card">
          <div className="card-header">
            <div className="card-title">
              <Activity size={18} color="var(--accent-light)" />
              <span>Graphics Processors (GPU)</span>
            </div>
          </div>
          <div style={{ display: 'flex', flexDirection: 'column', gap: '10px' }}>
            {metrics.gpus.map((g: any, i: number) => (
              <div key={i} className="metric-box">
                <div
                  style={{
                    display: 'flex',
                    justifyContent: 'space-between',
                    alignItems: 'center',
                    flexWrap: 'wrap',
                    gap: '8px',
                  }}
                >
                  <span
                    style={{
                      fontWeight: 700,
                      fontSize: '0.88rem',
                      overflowWrap: 'anywhere',
                    }}
                  >
                    {g.name}
                  </span>
                  <span className="pill-badge lan">
                    {g.load_percent !== null ? `${g.load_percent}% Load` : 'Active'}
                  </span>
                </div>
                <div className="metric-sub" style={{ marginTop: '4px', overflowWrap: 'anywhere' }}>
                  VRAM: {g.memory_total_mb ? `${Math.round(g.memory_total_mb)} MB` : 'Shared'}
                  {g.temperature_c ? ` • Temp: ${g.temperature_c}°C` : ''}
                  {g.driver_version ? ` • Driver: ${g.driver_version}` : ''}
                </div>
              </div>
            ))}
          </div>
        </div>
      )}

      {/* Storage Volumes */}
      <div className="card">
        <div className="card-header">
          <div className="card-title">
            <HardDrive size={18} color="var(--accent-light)" />
            <span>Storage Volumes</span>
          </div>
        </div>
        <div style={{ display: 'flex', flexDirection: 'column', gap: '10px' }}>
          {metrics.disks?.map((d: any) => (
            <div key={d.mountpoint} className="metric-box">
              <div
                style={{
                  display: 'flex',
                  justifyContent: 'space-between',
                  flexWrap: 'wrap',
                  gap: '6px',
                  marginBottom: '6px',
                }}
              >
                <span style={{ fontWeight: 700, overflowWrap: 'anywhere' }}>
                  Drive {d.device} ({d.fstype})
                </span>
                <span
                  style={{
                    fontFamily: 'var(--font-mono)',
                    fontSize: '0.8rem',
                    color: 'var(--text-secondary)',
                  }}
                >
                  {d.free_gb} GB free of {d.total_gb} GB ({d.percent}%)
                </span>
              </div>
              <div className="progress-track">
                <div
                  className={`progress-fill ${d.percent > 90 ? 'danger' : ''}`}
                  style={{ width: `${d.percent}%` }}
                />
              </div>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
};
