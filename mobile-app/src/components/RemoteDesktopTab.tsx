import React, { useState, useEffect, useRef } from 'react';
import {
  Monitor,
  Maximize2,
  Minimize2,
  MousePointer,
  Play,
  Square,
  Wifi,
  Activity,
  Eye,
  EyeOff,
  ChevronUp,
  ChevronDown,
  Crosshair,
} from 'lucide-react';
import { apiClient } from '../api/client';
import { triggerHapticTap } from '../api/nativeBridge';

interface RemoteDesktopTabProps {
  showToast: (msg: string) => void;
  onSessionDisconnected?: (reason?: string) => void;
}

export const RemoteDesktopTab: React.FC<RemoteDesktopTabProps> = ({
  showToast,
  onSessionDisconnected,
}) => {
  const [streaming, setStreaming] = useState<boolean>(true);
  const [maxWidth, setMaxWidth] = useState<number>(1280);
  const [quality, setQuality] = useState<number>(65);
  const [autoAdapt, setAutoAdapt] = useState<boolean>(true);
  const [isFullscreen, setIsFullscreen] = useState<boolean>(false);
  const [inputMode, setInputMode] = useState<'trackpad' | 'direct'>('trackpad');
  const [pointerSpeed, setPointerSpeed] = useState<number>(1.85);
  const [dragHold, setDragHold] = useState<boolean>(false);
  const [wsConnected, setWsConnected] = useState<boolean>(false);
  const [hideSessionBanner, setHideSessionBanner] = useState<boolean>(false);

  const [frameData, setFrameData] = useState<any>(null);
  const [fps, setFps] = useState<number>(0);
  const [touchGlow, setTouchGlow] = useState<{ x: number; y: number } | null>(null);
  const [isStripScrolling, setIsStripScrolling] = useState<boolean>(false);

  const wsRef = useRef<WebSocket | null>(null);
  const imgRef = useRef<HTMLImageElement | null>(null);
  const trackpadTouchRef = useRef<{ x: number; y: number; time: number; moved: boolean } | null>(
    null
  );
  const scrollStripRef = useRef<{ y: number } | null>(null);
  const frameCountRef = useRef<number>(0);

  // Load initial PC top session banner visibility state
  useEffect(() => {
    apiClient
      .request('/api/desktop/banner')
      .then((res) => {
        if (res && typeof res.hide_session_banner === 'boolean') {
          setHideSessionBanner(res.hide_session_banner);
        }
      })
      .catch(() => {});
  }, []);

  const handleToggleSessionBanner = async () => {
    const next = !hideSessionBanner;
    try {
      const res = await apiClient.request('/api/desktop/banner', {
        method: 'POST',
        body: { hidden: next },
      });
      setHideSessionBanner(Boolean(res.hide_session_banner));
      showToast(
        res.hide_session_banner
          ? 'Hidden ACTIVE REMOTE SESSION banner on PC screen.'
          : 'Restored ACTIVE REMOTE SESSION banner on PC screen.'
      );
    } catch (err: any) {
      showToast(`Banner toggle error: ${err.message}`);
    }
  };

  // FPS counter
  useEffect(() => {
    const timer = setInterval(() => {
      setFps(frameCountRef.current);
      frameCountRef.current = 0;
    }, 1000);
    return () => clearInterval(timer);
  }, []);

  // Connect WebSocket or fallback to HTTP polling when streaming
  useEffect(() => {
    const creds = apiClient.getCredentials();
    if (!creds || creds.session_disconnected || !creds.session_token || !streaming) {
      if (wsRef.current) {
        wsRef.current.close();
        wsRef.current = null;
      }
      setWsConnected(false);
      return;
    }

    let fallbackTimer: any = null;
    let cancelled = false;

    const handleDisconnectNotice = (reason?: string) => {
      cancelled = true;
      if (fallbackTimer) clearTimeout(fallbackTimer);
      setStreaming(false);
      setWsConnected(false);
      setFrameData(null);
      apiClient.markSessionDisconnectedFromServer();
      if (onSessionDisconnected) {
        onSessionDisconnected(reason || 'Remote session was disconnected.');
      } else {
        showToast(reason || 'Remote session was disconnected.');
      }
    };

    const startHttpFallback = () => {
      if (cancelled) return;
      const poll = async () => {
        if (cancelled || !streaming) return;
        const latestCreds = apiClient.getCredentials();
        if (!latestCreds || latestCreds.session_disconnected || !latestCreds.session_token) {
          handleDisconnectNotice('Session disconnected.');
          return;
        }
        try {
          const frame = await apiClient.request(
            `/api/desktop/frame?max_width=${maxWidth}&quality=${quality}`
          );
          if (!cancelled) {
            setFrameData(frame);
            frameCountRef.current += 1;
          }
        } catch (err: any) {
          if (err?.isSessionDisconnected || err?.isDeviceRevoked || err?.status === 401) {
            handleDisconnectNotice(err?.message);
            return;
          }
        }
        if (!cancelled && streaming) {
          fallbackTimer = setTimeout(poll, 220);
        }
      };
      poll();
    };

    if (apiClient.getConnectionPreference() === 'REMOTE_RELAY') {
      startHttpFallback();
      return () => {
        cancelled = true;
        if (fallbackTimer) clearTimeout(fallbackTimer);
      };
    }

    const wsUrl = apiClient.getWebSocketUrl(creds.session_token);

    try {
      const ws = new WebSocket(wsUrl);
      wsRef.current = ws;

      ws.onopen = () => {
        setWsConnected(true);
        ws.send(
          JSON.stringify({
            type: 'START_DESKTOP_STREAM',
            max_width: maxWidth,
            quality,
            auto_adapt: autoAdapt,
          })
        );
      };

      ws.onmessage = (ev) => {
        try {
          const msg = JSON.parse(ev.data);
          if (msg.type === 'SESSION_DISCONNECTED' || msg.type === 'SECURITY_REVOKED') {
            ws.close();
            handleDisconnectNotice(msg.reason || 'Disconnected by PC.');
            return;
          }
          if (msg.type === 'DESKTOP_FRAME') {
            setFrameData(msg);
            frameCountRef.current += 1;
            ws.send(JSON.stringify({ type: 'FRAME_ACK', ts: msg.timestamp }));
          }
        } catch {
          // ignore parse error
        }
      };

      ws.onclose = (ev) => {
        setWsConnected(false);
        if (ev.code === 4001 || ev.code === 4003) {
          handleDisconnectNotice(ev.reason || 'Remote session terminated.');
        }
      };

      ws.onerror = () => {
        setWsConnected(false);
        ws.close();
        if (!cancelled) {
          startHttpFallback();
        }
      };
    } catch {
      startHttpFallback();
    }

    return () => {
      cancelled = true;
      if (fallbackTimer) clearTimeout(fallbackTimer);
      if (wsRef.current) {
        wsRef.current.close();
        wsRef.current = null;
      }
      setWsConnected(false);
    };
  }, [streaming]);

  // Update stream parameters dynamically
  useEffect(() => {
    if (wsRef.current && wsRef.current.readyState === WebSocket.OPEN) {
      wsRef.current.send(
        JSON.stringify({
          type: 'UPDATE_STREAM_CONFIG',
          max_width: maxWidth,
          quality,
          auto_adapt: autoAdapt,
        })
      );
    }
  }, [maxWidth, quality, autoAdapt]);

  const sendMouse = async (payload: any) => {
    if (
      payload?.action &&
      payload.action !== 'move_relative' &&
      payload.action !== 'scroll'
    ) {
      triggerHapticTap('light');
    }
    if (wsRef.current && wsRef.current.readyState === WebSocket.OPEN) {
      wsRef.current.send(JSON.stringify({ type: 'MOUSE_EVENT', ...payload }));
      return;
    }
    try {
      await apiClient.request('/api/desktop/mouse', {
        method: 'POST',
        body: payload,
      });
    } catch (err: any) {
      if (err?.isSessionDisconnected && onSessionDisconnected) {
        onSessionDisconnected(err.message);
        return;
      }
      showToast(`Mouse error: ${err.message}`);
    }
  };

  const handleViewportClick = (e: React.MouseEvent<HTMLDivElement>) => {
    if (inputMode !== 'direct') return;
    const targetEl = imgRef.current || e.currentTarget;
    const rect = targetEl.getBoundingClientRect();
    if (rect.width <= 0 || rect.height <= 0) return;
    const norm_x = Math.max(0, Math.min(1, (e.clientX - rect.left) / rect.width));
    const norm_y = Math.max(0, Math.min(1, (e.clientY - rect.top) / rect.height));
    sendMouse({ action: 'left_click', norm_x, norm_y });
  };

  const handleTrackpadPointerDown = (e: React.PointerEvent<HTMLDivElement>) => {
    e.currentTarget.setPointerCapture?.(e.pointerId);
    const rect = e.currentTarget.getBoundingClientRect();
    setTouchGlow({ x: e.clientX - rect.left, y: e.clientY - rect.top });
    trackpadTouchRef.current = {
      x: e.clientX,
      y: e.clientY,
      time: Date.now(),
      moved: false,
    };
  };

  const handleTrackpadPointerMove = (e: React.PointerEvent<HTMLDivElement>) => {
    if (!trackpadTouchRef.current) return;
    const rect = e.currentTarget.getBoundingClientRect();
    setTouchGlow({ x: e.clientX - rect.left, y: e.clientY - rect.top });
    const dx = (e.clientX - trackpadTouchRef.current.x) * pointerSpeed;
    const dy = (e.clientY - trackpadTouchRef.current.y) * pointerSpeed;
    if (Math.abs(dx) > 1.8 || Math.abs(dy) > 1.8) {
      trackpadTouchRef.current.moved = true;
      trackpadTouchRef.current.x = e.clientX;
      trackpadTouchRef.current.y = e.clientY;
      sendMouse({ action: 'move_relative', dx: Math.round(dx), dy: Math.round(dy) });
    }
  };

  const handleTrackpadPointerUp = () => {
    setTouchGlow(null);
    if (!trackpadTouchRef.current) return;
    const elapsed = Date.now() - trackpadTouchRef.current.time;
    if (!trackpadTouchRef.current.moved && elapsed < 260) {
      sendMouse({ action: 'left_click' });
    } else if (!trackpadTouchRef.current.moved && elapsed >= 500) {
      sendMouse({ action: 'right_click' });
    }
    trackpadTouchRef.current = null;
  };

  // Dedicated Right-Edge Vertical Scroll Strip Handlers
  const handleScrollStripDown = (e: React.PointerEvent<HTMLDivElement>) => {
    e.currentTarget.setPointerCapture?.(e.pointerId);
    scrollStripRef.current = { y: e.clientY };
    setIsStripScrolling(true);
  };

  const handleScrollStripMove = (e: React.PointerEvent<HTMLDivElement>) => {
    if (!scrollStripRef.current) return;
    const dy = e.clientY - scrollStripRef.current.y;
    if (Math.abs(dy) >= 14) {
      scrollStripRef.current.y = e.clientY;
      sendMouse({ action: 'scroll', delta_y: dy > 0 ? -120 : 120 });
    }
  };

  const handleScrollStripUp = () => {
    scrollStripRef.current = null;
    setIsStripScrolling(false);
  };

  const toggleDragHold = () => {
    const next = !dragHold;
    setDragHold(next);
    sendMouse({ action: next ? 'mouse_down' : 'mouse_up', button: 'left' });
  };

  const rttMs = frameData?.rtt_ms ?? 0;
  const qualityGrade = !streaming
    ? 'Paused'
    : rttMs < 40
    ? 'Excellent'
    : rttMs < 110
    ? 'Good'
    : 'Adaptive';

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: '16px', minWidth: 0 }}>
      {/* STUDIO STREAM HUD & TELEMETRY BAR */}
      <div className="card" style={{ padding: '15px 18px' }}>
        <div
          style={{
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'space-between',
            flexWrap: 'wrap',
            gap: '10px',
          }}
        >
          <div style={{ display: 'flex', alignItems: 'center', gap: '8px', flexWrap: 'wrap', minWidth: 0 }}>
            <Monitor size={18} color="var(--accent-light)" />
            <span style={{ fontWeight: 700, fontSize: '0.96rem' }}>Live Remote Desktop</span>

            <span className={`pill-badge ${streaming ? 'online' : 'disconnected'}`}>
              <span className="status-dot" />
              {streaming ? (wsConnected ? 'Live WebSocket' : 'Live Stream') : 'Stream Paused'}
            </span>

            <span className="pill-badge lan">
              <Activity size={12} /> {fps} FPS {rttMs ? `• ${rttMs}ms` : ''} • {qualityGrade}
            </span>

            {frameData?.width && frameData?.height && (
              <span
                style={{
                  fontSize: '0.71rem',
                  color: 'var(--text-secondary)',
                  fontFamily: 'var(--font-mono)',
                  padding: '2px 8px',
                  borderRadius: '6px',
                  background: 'var(--bg-input)',
                  border: '1px solid var(--border-subtle)',
                }}
              >
                {frameData.width}×{frameData.height}
              </span>
            )}
          </div>

          <div style={{ display: 'flex', alignItems: 'center', gap: '7px', flexWrap: 'wrap' }}>
            <button
              type="button"
              className="btn btn-sm"
              onClick={handleToggleSessionBanner}
              title="Show or hide the floating ACTIVE REMOTE SESSION bar on your PC monitor"
            >
              {hideSessionBanner ? <Eye size={14} /> : <EyeOff size={14} />}
              <span>{hideSessionBanner ? 'Show PC Banner' : 'Hide PC Banner'}</span>
            </button>

            <button
              type="button"
              className={`btn btn-sm ${streaming ? 'btn-danger' : 'btn-emerald'}`}
              onClick={() => setStreaming(!streaming)}
            >
              {streaming ? <Square size={13} /> : <Play size={13} />}
              <span>{streaming ? 'Stop Stream' : 'Start Stream'}</span>
            </button>

            <button
              type="button"
              className="icon-btn"
              style={{ width: '32px', height: '32px' }}
              onClick={() => setIsFullscreen(!isFullscreen)}
              title="Toggle Fullscreen Cinema Mode"
            >
              {isFullscreen ? <Minimize2 size={15} /> : <Maximize2 size={15} />}
            </button>
          </div>
        </div>

        {/* Stream Preset Strip (Segmented Pills + Custom Auto-Adapt Toggle) */}
        <div
          style={{
            marginTop: '12px',
            paddingTop: '12px',
            borderTop: '1px solid var(--border-subtle)',
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'space-between',
            flexWrap: 'wrap',
            gap: '10px',
          }}
        >
          <div style={{ display: 'flex', alignItems: 'center', gap: '8px', flexWrap: 'wrap', maxWidth: '100%' }}>
            <div className="segmented-control">
              {[
                { w: 640, label: '640p' },
                { w: 960, label: '960p' },
                { w: 1280, label: '1280p' },
                { w: 1920, label: '1080p' },
              ].map((opt) => (
                <button
                  key={opt.w}
                  type="button"
                  className={`segment-btn ${maxWidth === opt.w ? 'active' : ''}`}
                  onClick={() => setMaxWidth(opt.w)}
                >
                  {opt.label}
                </button>
              ))}
            </div>

            <div className="segmented-control">
              {[
                { q: 35, label: 'Eco' },
                { q: 65, label: 'Balanced' },
                { q: 85, label: 'Ultra' },
              ].map((opt) => (
                <button
                  key={opt.q}
                  type="button"
                  className={`segment-btn ${quality === opt.q ? 'active' : ''}`}
                  onClick={() => setQuality(opt.q)}
                >
                  {opt.label}
                </button>
              ))}
            </div>
          </div>

          <button
            type="button"
            className="toggle-pill-label"
            onClick={() => setAutoAdapt(!autoAdapt)}
          >
            <span>Auto-Adapt Latency</span>
            <span className={`toggle-switch ${autoAdapt ? 'on' : ''}`} />
          </button>
        </div>
      </div>

      {/* LIVE CINEMA DESKTOP VIEWPORT */}
      <div
        className={`rdp-viewport ${isFullscreen ? 'fullscreen' : ''} ${
          inputMode === 'direct' ? 'direct-mode' : ''
        }`}
        onClick={handleViewportClick}
      >
        {inputMode === 'direct' && !isFullscreen && frameData?.image_base64 && (
          <div
            style={{
              position: 'absolute',
              top: '10px',
              left: '12px',
              zIndex: 10,
              pointerEvents: 'none',
            }}
          >
            <span className="pill-badge lan" style={{ background: 'rgba(9, 12, 20, 0.85)' }}>
              <Crosshair size={11} /> Tap Anywhere on Screen to Click
            </span>
          </div>
        )}

        {isFullscreen && (
          <div
            style={{
              position: 'absolute',
              top: '16px',
              right: '16px',
              zIndex: 95,
              display: 'flex',
              gap: '8px',
              flexWrap: 'wrap',
            }}
            onClick={(e) => e.stopPropagation()}
          >
            <button
              type="button"
              className="btn btn-sm"
              style={{ background: 'rgba(11, 15, 24, 0.88)' }}
              onClick={() => sendMouse({ action: 'left_click' })}
            >
              Left Click
            </button>
            <button
              type="button"
              className="btn btn-sm"
              style={{ background: 'rgba(11, 15, 24, 0.88)' }}
              onClick={() => sendMouse({ action: 'right_click' })}
            >
              Right Click
            </button>
            <button
              type="button"
              className="btn btn-primary btn-sm"
              onClick={() => setIsFullscreen(false)}
            >
              <Minimize2 size={14} /> Exit Fullscreen
            </button>
          </div>
        )}

        {frameData?.image_base64 ? (
          <img
            ref={imgRef}
            src={frameData.image_base64}
            alt="Windows Remote Desktop Stream"
            className="rdp-image"
          />
        ) : (
          <div style={{ padding: '48px 20px', textAlign: 'center', color: '#94A3B8' }}>
            <Wifi
              size={30}
              color="var(--accent-light)"
              style={{ opacity: 0.7, marginBottom: '10px' }}
            />
            <div style={{ fontWeight: 700, color: '#F1F5F9', fontSize: '0.92rem' }}>
              {streaming
                ? 'Connecting to live Windows desktop stream...'
                : 'Desktop stream is paused. Tap Start Stream above to view your PC screen.'}
            </div>
          </div>
        )}
      </div>

      {/* PRECISION HARDWARE TOUCHPAD & SCROLL STRIP DECK */}
      <div className="card">
        <div className="card-header">
          <div>
            <div className="card-title">
              <MousePointer size={18} color="var(--accent-light)" />
              <span>Precision Glass Touchpad & Scroll Deck</span>
            </div>
            <div className="card-subtitle">
              Slide to move • Tap = Left Click • Hold = Right Click • Right strip = Smooth Scroll
            </div>
          </div>

          <div style={{ display: 'flex', alignItems: 'center', gap: '8px', flexWrap: 'wrap' }}>
            <div className="segmented-control">
              <button
                type="button"
                className={`segment-btn ${inputMode === 'trackpad' ? 'active' : ''}`}
                onClick={() => setInputMode('trackpad')}
              >
                Trackpad
              </button>
              <button
                type="button"
                className={`segment-btn ${inputMode === 'direct' ? 'active' : ''}`}
                onClick={() => setInputMode('direct')}
              >
                Direct Touch
              </button>
            </div>

            <div className="segmented-control" title="Pointer Speed Sensitivity">
              {[
                { s: 1.15, label: '1×' },
                { s: 1.85, label: '1.8×' },
                { s: 2.65, label: '2.6×' },
              ].map((sp) => (
                <button
                  key={sp.label}
                  type="button"
                  className={`segment-btn ${pointerSpeed === sp.s ? 'active' : ''}`}
                  onClick={() => setPointerSpeed(sp.s)}
                >
                  {sp.label}
                </button>
              ))}
            </div>
          </div>
        </div>

        {/* Precision Surface + Dedicated Right-Edge Vertical Scroll Strip */}
        <div className="trackpad-deck-layout">
          <div
            className={`trackpad-surface ${touchGlow ? 'is-active' : ''} ${
              dragHold ? 'drag-locked' : ''
            }`}
            onPointerDown={handleTrackpadPointerDown}
            onPointerMove={handleTrackpadPointerMove}
            onPointerUp={handleTrackpadPointerUp}
            onPointerCancel={handleTrackpadPointerUp}
          >
            {touchGlow && (
              <div
                className="trackpad-touch-glow"
                style={{ left: `${touchGlow.x}px`, top: `${touchGlow.y}px` }}
              />
            )}
            <MousePointer
              size={26}
              color="var(--accent-light)"
              style={{ opacity: 0.72, marginBottom: '6px' }}
            />
            <div
              style={{
                fontSize: '0.86rem',
                fontWeight: 700,
                color: '#F1F5F9',
                textAlign: 'center',
                padding: '0 12px',
              }}
            >
              {dragHold
                ? 'DRAG LOCK ENGAGED — Slide to drag window or selection'
                : 'Touch & Slide Precision Surface'}
            </div>
            <div
              style={{
                fontSize: '0.72rem',
                color: 'var(--text-muted)',
                marginTop: '4px',
                fontFamily: 'var(--font-mono)',
              }}
            >
              Cursor X: {frameData?.cursor_x ?? 0} • Y: {frameData?.cursor_y ?? 0}
            </div>
          </div>

          <div
            className={`trackpad-scroll-strip ${isStripScrolling ? 'is-scrolling' : ''}`}
            onPointerDown={handleScrollStripDown}
            onPointerMove={handleScrollStripMove}
            onPointerUp={handleScrollStripUp}
            onPointerCancel={handleScrollStripUp}
            title="Slide finger up or down to scroll active PC window"
          >
            <ChevronUp size={16} />
            <span style={{ writingMode: 'vertical-rl', textOrientation: 'mixed' }}>
              Scroll
            </span>
            <ChevronDown size={16} />
          </div>
        </div>

        {/* Hardware 3-Button Click Bar */}
        <div className="hardware-click-bar">
          <button
            type="button"
            className="hw-click-btn"
            onClick={() => sendMouse({ action: 'left_click' })}
          >
            Left Click
          </button>
          <button
            type="button"
            className="hw-click-btn"
            onClick={() => sendMouse({ action: 'middle_click' })}
          >
            Middle
          </button>
          <button
            type="button"
            className="hw-click-btn"
            onClick={() => sendMouse({ action: 'right_click' })}
          >
            Right Click
          </button>
        </div>

        {/* Balanced 4-Button Utility Row (Zero Orphans) */}
        <div className="mouse-utility-grid">
          <button
            type="button"
            className="btn"
            onClick={() => sendMouse({ action: 'double_click' })}
          >
            Double Click
          </button>
          <button
            type="button"
            className={`btn ${dragHold ? 'btn-primary' : ''}`}
            onClick={toggleDragHold}
          >
            {dragHold ? 'Release Drag' : 'Drag Lock'}
          </button>
          <button
            type="button"
            className="btn"
            onClick={() => sendMouse({ action: 'scroll', delta_y: 240 })}
          >
            Scroll Up ▲
          </button>
          <button
            type="button"
            className="btn"
            onClick={() => sendMouse({ action: 'scroll', delta_y: -240 })}
          >
            Scroll Dn ▼
          </button>
        </div>
      </div>
    </div>
  );
};
