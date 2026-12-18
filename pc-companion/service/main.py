import os
import sys

# Ensure loopback traffic (e.g. local relay tunnel on 127.0.0.1:8766) bypasses system HTTP proxies
_existing_no_proxy = os.environ.get("NO_PROXY") or os.environ.get("no_proxy") or ""
if "127.0.0.1" not in _existing_no_proxy:
    os.environ["NO_PROXY"] = (f"{_existing_no_proxy},127.0.0.1,localhost").strip(",")
    os.environ["no_proxy"] = os.environ["NO_PROXY"]

sys.coinit_flags = 0  # Force COM Multi-Threaded Apartment before comtypes/pycaw import
import json
import time
import base64
import asyncio
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, Any, List, Optional
from contextlib import asynccontextmanager

import uvicorn
import websockets
from fastapi import (
    FastAPI,
    Request,
    WebSocket,
    WebSocketDisconnect,
    HTTPException,
    UploadFile,
    File,
    Form,
)
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, HTMLResponse, Response
from fastapi.staticfiles import StaticFiles

# Ensure service directory is on sys.path
SERVICE_DIR = Path(__file__).resolve().parent
if str(SERVICE_DIR) not in sys.path:
    sys.path.insert(0, str(SERVICE_DIR))

from config import config, get_primary_lan_ip, BASE_DIR
from network_qr import network_manager
from auth_security import security
from discovery import DiscoveryAndWoLListener
from power_manager import power_manager
from wol_manager import wol_manager
from remote_desktop import remote_desktop
from app_launcher import app_launcher
from media_audio import media_audio
from system_monitor import system_monitor
from file_manager import file_manager


class ActiveSessionTracker:
    """Tracks currently connected mobile sessions for the PC Active-Session Indicator and Tray."""

    def __init__(self) -> None:
        self.ws_clients: Dict[str, WebSocket] = {}
        self.active_sessions: Dict[str, Dict[str, Any]] = {}

    def touch_session(
        self,
        device: Dict[str, Any],
        mode: str = "LOCAL_LAN",
        streaming_desktop: bool = False,
    ) -> None:
        did = device["device_id"]
        if not device.get("session_active", True):
            return
        now = time.time()
        now_iso = datetime.now(timezone.utc).isoformat()
        existing = self.active_sessions.get(did, {})
        started_ts = existing.get("connected_since_ts", now)
        started_iso = existing.get("connected_since_iso") or device.get(
            "session_started_at", now_iso
        )
        is_str = streaming_desktop or existing.get("streaming_desktop", False)
        self.active_sessions[did] = {
            "device_id": did,
            "device_name": device.get("device_name", "Smartphone"),
            "platform": device.get("platform", "Mobile"),
            "ip_address": device.get("ip_address", "127.0.0.1"),
            "mode": mode,
            "connection_mode": mode,
            "ws_streaming": is_str,
            "streaming_desktop": is_str,
            "last_command": existing.get("last_command", "Session Active"),
            "connected_since_ts": started_ts,
            "connected_since_iso": started_iso,
            "duration_seconds": max(0, int(now - started_ts)),
            "last_activity_ts": now,
            "last_activity_iso": now_iso,
        }

    def set_streaming(self, device_id: str, streaming: bool) -> None:
        if device_id in self.active_sessions:
            self.active_sessions[device_id]["streaming_desktop"] = streaming
            self.active_sessions[device_id]["ws_streaming"] = streaming
            self.active_sessions[device_id]["last_activity_ts"] = time.time()

    def get_active_list(self) -> List[Dict[str, Any]]:
        now = time.time()
        active = []
        for did, sess in list(self.active_sessions.items()):
            dev_rec = config.trusted_devices.get(did)
            if not dev_rec or not dev_rec.get("session_active", True):
                self.active_sessions.pop(did, None)
                continue
            if did in self.ws_clients or (now - sess.get("last_activity_ts", 0) < 45):
                sess["has_live_ws"] = did in self.ws_clients
                sess["duration_seconds"] = max(
                    0, int(now - sess.get("connected_since_ts", now))
                )
                active.append(sess)
            else:
                self.active_sessions.pop(did, None)
        return active

    @staticmethod
    async def _notify_and_close_ws(
        ws: WebSocket, device_id: str, reason: str, event_type: str
    ) -> None:
        try:
            await asyncio.wait_for(
                ws.send_text(
                    json.dumps(
                        {
                            "type": event_type,
                            "device_id": device_id,
                            "reason": reason,
                        }
                    )
                ),
                timeout=0.5,
            )
        except Exception:
            pass
        try:
            await asyncio.wait_for(ws.close(code=4001, reason=reason), timeout=0.5)
        except Exception:
            pass

    async def disconnect_all(
        self,
        reason: str = "Disconnected by PC user",
        event_type: str = "SESSION_DISCONNECTED",
    ) -> int:
        all_ids = set(self.ws_clients.keys()) | set(self.active_sessions.keys())
        count = len(all_ids)
        ws_items = list(self.ws_clients.items())
        self.ws_clients.clear()
        self.active_sessions.clear()
        for did, ws in ws_items:
            asyncio.create_task(self._notify_and_close_ws(ws, did, reason, event_type))
        return count

    async def disconnect_device(
        self,
        device_id: str,
        reason: str = "Session disconnected",
        event_type: str = "SESSION_DISCONNECTED",
    ) -> None:
        self.active_sessions.pop(device_id, None)
        ws = self.ws_clients.pop(device_id, None)
        if ws:
            asyncio.create_task(
                self._notify_and_close_ws(ws, device_id, reason, event_type)
            )


session_tracker = ActiveSessionTracker()


def _get_primary_mac() -> str:
    saved = config.state.get("wol_saved_config", {}).get("mac_address")
    if saved:
        return saved
    try:
        diag = wol_manager.inspect_hardware_and_config()
        return diag.get("primary_mac", "")
    except Exception:
        return ""


discovery_listener = DiscoveryAndWoLListener(get_mac_callback=_get_primary_mac)
_relay_task: Optional[asyncio.Task] = None
_relay_connected: bool = False


async def _execute_internal_http(
    app_instance: FastAPI,
    method: str,
    path: str,
    query: Dict[str, str],
    headers: Dict[str, str],
    body_text: str,
) -> Dict[str, Any]:
    """Execute an incoming RPC request from the Secure Relay Tunnel against the local Companion server."""
    import requests as req_lib

    port = int(config.state.get("http_port", 8765))
    url = f"http://127.0.0.1:{port}{path}"
    req_headers = dict(headers or {})
    req_headers["X-Connection-Mode"] = "REMOTE_RELAY"

    def _do_req() -> Dict[str, Any]:
        resp = req_lib.request(
            method=method,
            url=url,
            params=query,
            headers=req_headers,
            data=body_text.encode("utf-8") if body_text else None,
            timeout=10,
        )
        try:
            data = resp.json()
        except Exception:
            data = {"raw": resp.text}
        return {"status_code": resp.status_code, "data": data}

    return await asyncio.to_thread(_do_req)


async def _relay_tunnel_worker(app_instance: FastAPI) -> None:
    """
    Maintains a persistent outbound WebSocket tunnel to the Secure Relay Server
    with automatic reconnection and state synchronization.
    """
    global _relay_connected
    while True:
        relay_cfg = config.state.get("relay_config", {})
        if not relay_cfg.get("enabled", True):
            _relay_connected = False
            await asyncio.sleep(5.0)
            continue

        ws_url = relay_cfg.get("relay_url", "ws://127.0.0.1:8766").rstrip("/") + "/ws/pc-tunnel"
        try:
            async with websockets.connect(ws_url, ping_interval=15, ping_timeout=10) as ws:
                mac = _get_primary_mac()
                p_status = power_manager.get_status()
                reg_msg = {
                    "type": "PC_REGISTER",
                    "pc_id": config.state["pc_id"],
                    "pc_name": config.state["pc_name"],
                    "relay_secret": relay_cfg.get("relay_secret", ""),
                    "mac_address": mac,
                    "broadcast_ip": config.state.get("wol_saved_config", {}).get(
                        "broadcast_ip", "255.255.255.255"
                    ),
                    "wol_listener_port": config.state.get("wol_listener_port", 48556),
                    "power_state": p_status["power_state"],
                }
                await ws.send(json.dumps(reg_msg))
                _relay_connected = True
                config.state["relay_config"]["connected"] = True

                async def _heartbeat() -> None:
                    while True:
                        await asyncio.sleep(10.0)
                        st = power_manager.get_status()
                        await ws.send(
                            json.dumps(
                                {
                                    "type": "PC_HEARTBEAT",
                                    "pc_id": config.state["pc_id"],
                                    "power_state": st["power_state"],
                                    "mac_address": _get_primary_mac(),
                                }
                            )
                        )

                hb_task = asyncio.create_task(_heartbeat())
                try:
                    async for raw_msg in ws:
                        msg = json.loads(raw_msg)
                        if msg.get("type") == "RPC_REQUEST":
                            req_id = msg.get("req_id")
                            res = await _execute_internal_http(
                                app_instance=app_instance,
                                method=msg.get("method", "GET"),
                                path=msg.get("path", "/"),
                                query=msg.get("query", {}),
                                headers=msg.get("headers", {}),
                                body_text=msg.get("body", ""),
                            )
                            await ws.send(
                                json.dumps(
                                    {
                                        "type": "RPC_RESPONSE",
                                        "req_id": req_id,
                                        "status_code": res["status_code"],
                                        "data": res["data"],
                                    }
                                )
                            )
                finally:
                    hb_task.cancel()
        except Exception:
            _relay_connected = False
            config.state["relay_config"]["connected"] = False
            await asyncio.sleep(3.0)


_ip_watcher_task: Optional[asyncio.Task] = None
_firewall_status: Dict[str, Any] = {}


async def _network_ip_watcher_worker() -> None:
    """
    Monitors active network interfaces every 3 seconds and automatically regenerates
    the QR code if the PC's LAN IPv4 address changes across Wi-Fi or Ethernet.
    """
    while True:
        await asyncio.sleep(3.0)
        try:
            changed, old_ip, new_ip = network_manager.check_ip_changed()
            if changed:
                security.generate_pairing_session(
                    mac_address=_get_primary_mac(),
                    reason=f"ip_auto_refresh_{old_ip}_to_{new_ip}",
                )
        except Exception:
            pass


@asynccontextmanager
async def lifespan(app_instance: FastAPI):
    global _relay_task, _ip_watcher_task, _firewall_status
    if config.state.get("remote_access_paused"):
        config.state["remote_access_paused"] = False
        config.save_state()
    discovery_listener.start()
    # 1. Ensure Private-profile Windows Firewall check
    _firewall_status = network_manager.ensure_private_firewall_rule(
        int(config.state.get("http_port", 8765))
    )
    # 2. Automatically generate the Instant QR Code on startup
    pairing_init = security.generate_pairing_session(
        mac_address=_get_primary_mac(), reason="companion_startup"
    )
    _relay_task = asyncio.create_task(_relay_tunnel_worker(app_instance))
    _ip_watcher_task = asyncio.create_task(_network_ip_watcher_worker())
    config.append_audit_log(
        event_type="SYSTEM",
        operation="COMPANION_STARTED",
        status="ONLINE",
        details=f"PC Companion started at {pairing_init.get('direct_lan_url')} (QR Ready)",
    )
    yield
    if _relay_task:
        _relay_task.cancel()
    if _ip_watcher_task:
        _ip_watcher_task.cancel()
    discovery_listener.stop()


app = FastAPI(
    title="NexusPC Windows Companion Service",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


def _require_localhost(request: Request) -> None:
    host = request.client.host if request.client else ""
    if host not in ("127.0.0.1", "::1", "localhost"):
        raise HTTPException(
            status_code=403,
            detail="This administrative endpoint is restricted to the local PC user (localhost).",
        )


def _detect_connection_mode(request: Request) -> str:
    if request.headers.get("X-Connection-Mode") == "REMOTE_RELAY":
        return "REMOTE_RELAY"
    client_ip = request.client.host if request.client else "127.0.0.1"
    if client_ip.startswith("100."):  # Tailscale CGNAT range 100.64.0.0/10
        return "VPN_MESH"
    return "LOCAL_LAN"


# ============================================================================
# 1. PUBLIC DISCOVERY & HEALTH
# ============================================================================
@app.get("/api/companion/info")
async def get_companion_public_info(request: Request) -> Dict[str, Any]:
    p_status = power_manager.get_status()
    active_list = session_tracker.get_active_list()
    net_info = network_manager.get_selected_interface()
    active_iface = net_info["active_interface"]
    lan_ip = active_iface["ipv4"]
    port = int(config.state["http_port"])
    return {
        "pc_id": config.state["pc_id"],
        "pc_name": config.state["pc_name"],
        "lan_ip": lan_ip,
        "http_port": port,
        "direct_lan_url": f"http://{lan_ip}:{port}",
        "active_interface": active_iface,
        "available_interfaces": net_info["available_interfaces"],
        "multiple_adapters_detected": net_info["multiple_adapters_detected"],
        "udp_discovery_port": config.state["udp_discovery_port"],
        "power_state": p_status["power_state"],
        "remote_access_paused": config.state.get("remote_access_paused", False),
        "relay_connected": _relay_connected,
        "relay_url": config.state.get("relay_config", {}).get("relay_http_url", ""),
        "connection_mode": _detect_connection_mode(request),
        "active_sessions_count": len(active_list),
        "active_sessions": [
            {
                "device_name": s["device_name"],
                "connection_mode": s["connection_mode"],
                "streaming_desktop": s["streaming_desktop"],
            }
            for s in active_list
        ],
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }


# ============================================================================
# 2. LOCAL PC TRAY & COMPANION MANAGEMENT (Localhost Only)
# ============================================================================
@app.get("/api/local/dashboard")
async def get_local_companion_dashboard(request: Request) -> Dict[str, Any]:
    _require_localhost(request)
    mac = _get_primary_mac()
    pairing = security.get_or_create_pairing_session(mac_address=mac)
    pending = security.list_pending_approvals()
    active = session_tracker.get_active_list()
    net_info = network_manager.get_selected_interface()
    active_iface = net_info["active_interface"]
    active_ids = {s["device_id"] for s in active}
    devices = [
        {
            "device_id": d["device_id"],
            "device_name": d["device_name"],
            "platform": d["platform"],
            "ip_address": d.get("ip_address", ""),
            "paired_at": d["paired_at"],
            "last_seen": d["last_seen"],
            "session_active": bool(d.get("session_active", True)),
            "is_online": (d["device_id"] in active_ids) and bool(d.get("session_active", True)),
            "permissions": d["permissions"],
        }
        for d in config.trusted_devices.values()
    ]
    return {
        "pc_id": config.state["pc_id"],
        "pc_name": config.state["pc_name"],
        "lan_ip": active_iface["ipv4"],
        "http_port": config.state["http_port"],
        "direct_lan_url": pairing.get("direct_lan_url", f"http://{active_iface['ipv4']}:{config.state['http_port']}"),
        "qr_connect_url": pairing.get("qr_connect_url", ""),
        "active_interface": active_iface,
        "available_interfaces": net_info["available_interfaces"],
        "multiple_adapters_detected": net_info["multiple_adapters_detected"],
        "firewall_status": _firewall_status,
        "mac_address": mac or active_iface.get("mac_address", ""),
        "remote_access_paused": config.state.get("remote_access_paused", False),
        "hide_session_banner": bool(config.state.get("hide_session_banner", False)),
        "require_pc_approval_on_pair": config.state.get("require_pc_approval_on_pair", True),
        "pairing_ttl_seconds": int(config.state.get("pairing_ttl_seconds", 300)),
        "auto_start_windows": config.state.get("auto_start_windows", False),
        "relay_connected": _relay_connected,
        "relay_config": config.state.get("relay_config", {}),
        "pairing_session": pairing,
        "pending_approvals": pending,
        "active_sessions": active,
        "trusted_devices": devices,
        "shared_folders": file_manager.list_shared_folders(),
        "power_status": power_manager.get_status(),
        "recent_audit_logs": config.get_audit_logs(limit=25),
    }


@app.post("/api/local/pairing/new-qr")
async def local_generate_new_qr(request: Request) -> Dict[str, Any]:
    _require_localhost(request)
    return security.generate_pairing_session(
        mac_address=_get_primary_mac(), reason="manual_refresh"
    )


@app.post("/api/local/pairing/resolve")
async def local_resolve_pairing(request: Request, body: Dict[str, Any]) -> Dict[str, Any]:
    _require_localhost(request)
    req_id = str(body.get("request_id", ""))
    approve = bool(body.get("approve", False))
    perms = body.get("permissions")
    return security.resolve_pairing_request(req_id, approve=approve, custom_permissions=perms)


@app.post("/api/local/host-session")
async def local_host_bootstrap_session(request: Request) -> Dict[str, Any]:
    _require_localhost(request)
    creds = security.issue_local_host_session()
    dev = config.trusted_devices.get(creds["device_id"])
    if dev:
        session_tracker.touch_session(dev, mode="LOCAL_LAN")
    return creds


@app.post("/api/local/control")
async def local_companion_control(request: Request, body: Dict[str, Any]) -> Dict[str, Any]:
    _require_localhost(request)
    action = str(body.get("action", "")).lower()

    if action == "toggle_pause":
        paused = body.get("paused")
        if paused is None:
            paused = not config.state.get("remote_access_paused", False)
        config.state["remote_access_paused"] = bool(paused)
        config.save_state()
        if paused:
            await session_tracker.disconnect_all("Remote access paused by PC user")
        config.append_audit_log(
            event_type="COMPANION_CONTROL",
            operation="SET_PAUSE_STATE",
            status="PAUSED" if paused else "RESUMED",
            details=f"Remote access {'paused' if paused else 'resumed'} from PC",
        )
        return {"success": True, "remote_access_paused": bool(paused)}

    elif action == "disconnect_device":
        did = str(body.get("device_id", "")).strip()
        if not did:
            raise HTTPException(status_code=400, detail="device_id is required.")
        security.disconnect_device_session(did, "Session disconnected by PC user")
        await session_tracker.disconnect_device(
            did,
            reason="Session disconnected by PC user",
            event_type="SESSION_DISCONNECTED",
        )
        return {
            "success": True,
            "disconnected_device_id": did,
            "active_sessions": session_tracker.get_active_list(),
        }

    elif action == "disconnect_all":
        disconnected_ids = security.disconnect_all_sessions(
            "Disconnected all active sessions from PC"
        )
        count = await session_tracker.disconnect_all(
            "Session disconnected by PC user", event_type="SESSION_DISCONNECTED"
        )
        config.append_audit_log(
            event_type="COMPANION_CONTROL",
            operation="DISCONNECT_ALL_SESSIONS",
            status="SUCCESS",
            details=f"Disconnected {max(count, len(disconnected_ids))} active session(s)",
        )
        return {
            "success": True,
            "disconnected_count": max(count, len(disconnected_ids)),
            "disconnected_device_ids": disconnected_ids,
            "active_sessions": session_tracker.get_active_list(),
        }

    elif action == "restart_service":
        new_qr = security.generate_pairing_session(
            mac_address=_get_primary_mac(), reason="service_restarted_from_pc"
        )
        app_launcher.discover_applications(force=True)
        config.append_audit_log(
            event_type="COMPANION_CONTROL",
            operation="RESTART_COMPANION_SUBSYSTEMS",
            status="SUCCESS",
            details="Reloaded companion subsystems, network interfaces, and QR session",
        )
        return {
            "success": True,
            "message": "NexusPC Companion subsystems reloaded and QR refreshed.",
            "pairing_session": new_qr,
        }

    elif action == "select_interface":
        iface_name = str(body.get("interface_name", "")).strip()
        net_manager_res = network_manager.set_preferred_interface(iface_name or None)
        new_qr = security.generate_pairing_session(
            mac_address=_get_primary_mac(),
            reason=f"selected_interface_{iface_name or 'auto'}",
        )
        return {
            "success": True,
            "active_interface": net_manager_res["active_interface"],
            "pairing_session": new_qr,
        }

    elif action == "set_pairing_ttl":
        ttl = max(60, min(1800, int(body.get("ttl_seconds", 300))))
        config.state["pairing_ttl_seconds"] = ttl
        config.save_state()
        new_qr = security.generate_pairing_session(
            mac_address=_get_primary_mac(),
            reason=f"updated_ttl_{ttl}s",
        )
        return {"success": True, "pairing_ttl_seconds": ttl, "pairing_session": new_qr}

    elif action == "set_require_approval":
        req_app = bool(body.get("require_approval", True))
        config.state["require_pc_approval_on_pair"] = req_app
        config.save_state()
        return {"success": True, "require_pc_approval_on_pair": req_app}

    elif action == "set_auto_start":
        enable = bool(body.get("enable", False))
        ok = config.set_auto_start_windows(enable)
        return {"success": ok, "auto_start_windows": config.state["auto_start_windows"]}

    elif action == "toggle_session_banner":
        hidden = body.get("hidden")
        if hidden is None:
            hidden = not config.state.get("hide_session_banner", False)
        config.state["hide_session_banner"] = bool(hidden)
        config.save_state()
        return {"success": True, "hide_session_banner": bool(hidden)}

    elif action == "revoke_device":
        did = str(body.get("device_id", ""))
        await session_tracker.disconnect_device(
            did, "Access revoked on PC", event_type="SECURITY_REVOKED"
        )
        ok = security.revoke_device(did)
        return {
            "success": ok,
            "device_id": did,
            "active_sessions": session_tracker.get_active_list(),
        }

    elif action == "update_relay":
        rcfg = config.state.get("relay_config", {})
        if "enabled" in body:
            rcfg["enabled"] = bool(body["enabled"])
        if "relay_url" in body:
            rcfg["relay_url"] = str(body["relay_url"])
        if "relay_http_url" in body:
            rcfg["relay_http_url"] = str(body["relay_http_url"])
        config.state["relay_config"] = rcfg
        config.save_state()
        return {"success": True, "relay_config": rcfg}

    raise HTTPException(status_code=400, detail=f"Unknown local control action: {action}")


# ============================================================================
# 3. PAIRING & DEVICE SECURITY ENDPOINTS
# ============================================================================
@app.post("/api/pair/request")
async def pair_request_endpoint(request: Request, body: Dict[str, Any]) -> Dict[str, Any]:
    client_ip = request.client.host if request.client else "127.0.0.1"
    code = str(body.get("pairing_code", "")).strip()
    token = body.get("pairing_token")
    device_name = str(body.get("device_name", "Smartphone Remote")).strip()
    platform = str(body.get("platform", "Android / iOS")).strip()
    return security.submit_pairing_request(
        pairing_code=code,
        device_name=device_name,
        platform=platform,
        client_ip=client_ip,
        pairing_token=token,
    )


@app.get("/api/pair/status/{request_id}")
async def pair_status_endpoint(request_id: str) -> Dict[str, Any]:
    return security.get_pairing_request_status(request_id)


@app.get("/api/auth/session")
async def verify_session_endpoint(request: Request) -> Dict[str, Any]:
    dev = security.authenticate_request(request)
    mode = _detect_connection_mode(request)
    session_tracker.touch_session(dev, mode=mode)
    active_sess = session_tracker.active_sessions.get(dev["device_id"], {})
    return {
        "authenticated": True,
        "connection_mode": mode,
        "session_started_at": active_sess.get("connected_since_iso")
        or dev.get("session_started_at"),
        "duration_seconds": active_sess.get("duration_seconds", 0),
        "device": {
            "device_id": dev["device_id"],
            "device_name": dev["device_name"],
            "platform": dev["platform"],
            "permissions": dev["permissions"],
        },
        "pc_info": {
            "pc_id": config.state["pc_id"],
            "pc_name": config.state["pc_name"],
            "lan_ip": get_primary_lan_ip(),
            "http_port": config.state["http_port"],
            "mac_address": _get_primary_mac(),
            "relay_connected": _relay_connected,
        },
        "power_status": power_manager.get_status(),
    }


@app.post("/api/auth/disconnect")
async def disconnect_own_session_endpoint(request: Request) -> Dict[str, Any]:
    """
    Terminates the calling mobile device's current active session and invalidates its session_token,
    while keeping the device paired in trusted_devices for future Reconnect.
    """
    dev = security.authenticate_request(request)
    did = dev["device_id"]
    security.disconnect_device_session(did, reason="Disconnected from smartphone")
    await session_tracker.disconnect_device(
        did, reason="Disconnected from smartphone", event_type="SESSION_DISCONNECTED"
    )
    return {
        "success": True,
        "status": "DISCONNECTED",
        "device_id": did,
        "message": "Active session terminated. Device remains paired for future reconnection.",
    }


@app.post("/api/auth/reconnect")
async def reconnect_trusted_device_endpoint(
    request: Request, body: Optional[Dict[str, Any]] = None
) -> Dict[str, Any]:
    """
    Establishes a new authenticated session for a previously paired & trusted device
    using its HMAC-SHA256 device_secret signature, issuing a fresh session_token.
    """
    client_ip = request.client.host if request.client else "127.0.0.1"
    device_id = (
        request.headers.get("X-Device-Id")
        or (body.get("device_id") if isinstance(body, dict) else "")
        or ""
    ).strip()
    timestamp_str = request.headers.get("X-Timestamp")
    nonce = request.headers.get("X-Nonce")
    signature = request.headers.get("X-Signature")

    res = security.reconnect_trusted_device(
        device_id=device_id,
        timestamp_str=timestamp_str,
        nonce=nonce,
        signature=signature,
        client_ip=client_ip,
    )
    dev = res["device"]
    mode = _detect_connection_mode(request)
    session_tracker.touch_session(dev, mode=mode)
    return {
        "authenticated": True,
        "status": "RECONNECTED",
        "connection_mode": mode,
        "device_id": dev["device_id"],
        "device_name": dev["device_name"],
        "session_token": res["session_token"],
        "expires_at": res["expires_at"],
        "session_started_at": res["session_started_at"],
        "permissions": dev["permissions"],
        "pc_info": {
            "pc_id": config.state["pc_id"],
            "pc_name": config.state["pc_name"],
            "lan_ip": get_primary_lan_ip(),
            "http_port": config.state["http_port"],
            "mac_address": _get_primary_mac(),
            "relay_connected": _relay_connected,
        },
        "power_status": power_manager.get_status(),
    }


@app.get("/api/devices")
async def list_trusted_devices(request: Request) -> Dict[str, Any]:
    dev = security.authenticate_request(request)
    session_tracker.touch_session(dev, mode=_detect_connection_mode(request))
    active_list = session_tracker.get_active_list()
    active_ids = {s["device_id"] for s in active_list}
    devices = [
        {
            "device_id": d["device_id"],
            "device_name": d["device_name"],
            "platform": d["platform"],
            "paired_at": d["paired_at"],
            "last_seen": d["last_seen"],
            "ip_address": d.get("ip_address", ""),
            "permissions": d["permissions"],
            "session_active": bool(d.get("session_active", True)),
            "is_current_device": d["device_id"] == dev["device_id"],
            "is_online": (d["device_id"] in active_ids) and bool(d.get("session_active", True)),
        }
        for d in config.trusted_devices.values()
    ]
    return {"devices": devices, "active_sessions": active_list}


@app.post("/api/devices/{device_id}/disconnect")
async def disconnect_specific_device_endpoint(
    device_id: str, request: Request
) -> Dict[str, Any]:
    """Disconnect a specific device's active session without revoking its trusted pairing."""
    security.authenticate_request(request)
    ok = security.disconnect_device_session(
        device_id, reason="Session disconnected remotely"
    )
    if not ok:
        raise HTTPException(status_code=404, detail="Device not found.")
    await session_tracker.disconnect_device(
        device_id,
        reason="Session disconnected",
        event_type="SESSION_DISCONNECTED",
    )
    return {
        "success": True,
        "disconnected_device_id": device_id,
        "active_sessions": session_tracker.get_active_list(),
    }


@app.delete("/api/devices/{device_id}")
async def revoke_trusted_device(device_id: str, request: Request) -> Dict[str, Any]:
    security.authenticate_request(request)
    await session_tracker.disconnect_device(
        device_id, "Device access revoked", event_type="SECURITY_REVOKED"
    )
    ok = security.revoke_device(device_id)
    if not ok:
        raise HTTPException(status_code=404, detail="Device not found.")
    return {"success": True, "revoked_device_id": device_id}


@app.put("/api/devices/{device_id}/permissions")
async def update_device_perms(
    device_id: str, request: Request, body: Dict[str, Any]
) -> Dict[str, Any]:
    security.authenticate_request(request)
    perms = body.get("permissions", {})
    updated = security.update_device_permissions(device_id, perms)
    if not updated:
        raise HTTPException(status_code=404, detail="Device not found.")
    return {"success": True, "device_id": device_id, "permissions": updated["permissions"]}


@app.get("/api/security/audit-logs")
async def get_security_audit_logs(request: Request, limit: int = 80) -> Dict[str, Any]:
    security.authenticate_request(request)
    return {"logs": config.get_audit_logs(limit=limit)}


@app.post("/api/e2ee/command")
async def encrypted_envelope_endpoint(request: Request, body: Dict[str, Any]) -> Dict[str, Any]:
    """
    Executes an authenticated-encryption (Fernet AES-128-CBC + HMAC-SHA256) envelope command
    and returns an encrypted response envelope.
    """
    dev = security.authenticate_request(request)
    session_tracker.touch_session(dev, mode=_detect_connection_mode(request))
    ciphertext = str(body.get("ciphertext", ""))
    if not ciphertext:
        raise HTTPException(status_code=400, detail="Missing ciphertext envelope.")
    try:
        decrypted = security.decrypt_envelope(ciphertext)
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Envelope decryption failed: {e}")

    resp_payload = {
        "status": "OK",
        "echo_action": decrypted.get("action"),
        "device_id": dev["device_id"],
        "server_timestamp": datetime.now(timezone.utc).isoformat(),
    }
    return {"ciphertext": security.encrypt_envelope(resp_payload)}


# ============================================================================
# 4. POWER MANAGEMENT ENDPOINTS
# ============================================================================
@app.get("/api/power/status")
async def get_power_status_endpoint(request: Request) -> Dict[str, Any]:
    dev = security.authenticate_request(request)
    session_tracker.touch_session(dev, mode=_detect_connection_mode(request))
    return power_manager.get_status()


@app.post("/api/power/command")
async def execute_power_command(request: Request, body: Dict[str, Any]) -> Dict[str, Any]:
    dev = security.authenticate_request(request, required_permission="power_control")
    session_tracker.touch_session(dev, mode=_detect_connection_mode(request))

    command = str(body.get("command", "")).lower().strip()
    delay_seconds = int(body.get("delay_seconds", 30))
    reason = str(body.get("reason") or f"Requested by {dev['device_name']}")
    dry_run = bool(body.get("dry_run", False))

    if command == "shutdown":
        res = power_manager.schedule_shutdown_or_restart(
            restart=False, delay_seconds=delay_seconds, reason=reason, dry_run=dry_run
        )
    elif command == "restart":
        res = power_manager.schedule_shutdown_or_restart(
            restart=True, delay_seconds=delay_seconds, reason=reason, dry_run=dry_run
        )
    elif command == "cancel_shutdown":
        res = power_manager.cancel_shutdown(dry_run=dry_run)
    elif command == "sleep":
        res = power_manager.sleep_pc(dry_run=dry_run)
    elif command == "hibernate":
        res = power_manager.hibernate_pc(dry_run=dry_run)
    elif command == "lock":
        res = power_manager.lock_workstation(dry_run=dry_run)
    elif command == "logout":
        res = power_manager.logout_session(dry_run=dry_run)
    else:
        raise HTTPException(status_code=400, detail=f"Unsupported power command: '{command}'")

    config.append_audit_log(
        event_type="POWER_CONTROL",
        operation=f"POWER_{command.upper()}",
        status="SUCCESS" if res.get("success") else "FAILED",
        device_id=dev["device_id"],
        device_name=dev["device_name"],
        ip_address=dev.get("ip_address"),
        details=f"{res.get('message', '')} (dry_run={dry_run})",
    )
    res["status_snapshot"] = power_manager.get_status()
    return res


# ============================================================================
# 5. WAKE-ON-LAN & SETUP WIZARD ENDPOINTS
# ============================================================================
@app.get("/api/wol/diagnostics")
async def get_wol_diagnostics(request: Request) -> Dict[str, Any]:
    dev = security.authenticate_request(request)
    session_tracker.touch_session(dev, mode=_detect_connection_mode(request))
    return wol_manager.inspect_hardware_and_config(discovery_listener=discovery_listener)


@app.post("/api/wol/enable-adapter")
async def enable_wol_adapter_endpoint(request: Request, body: Dict[str, Any]) -> Dict[str, Any]:
    dev = security.authenticate_request(request, required_permission="power_control")
    adapter_name = str(body.get("adapter_name", "")).strip()
    if not adapter_name:
        raise HTTPException(status_code=400, detail="adapter_name is required.")
    return wol_manager.enable_adapter_wol_settings(adapter_name)


@app.post("/api/wol/wake")
async def trigger_wol_magic_packet(request: Request, body: Dict[str, Any]) -> Dict[str, Any]:
    dev = security.authenticate_request(request, required_permission="power_control")
    session_tracker.touch_session(dev, mode=_detect_connection_mode(request))

    saved = config.state.get("wol_saved_config", {})
    mac = str(body.get("mac_address") or saved.get("mac_address") or _get_primary_mac()).strip()
    broadcast_ip = str(
        body.get("broadcast_ip") or saved.get("broadcast_ip") or "255.255.255.255"
    ).strip()

    if not mac:
        raise HTTPException(
            status_code=400,
            detail="No MAC address specified or discovered. Run the Wake-on-LAN Setup Wizard first.",
        )

    before_count = discovery_listener.magic_packet_count
    try:
        res = wol_manager.send_magic_packet(mac=mac, broadcast_ip=broadcast_ip)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    # Wait up to 350ms to verify whether the local diagnostic listener captured the magic packet
    for _ in range(7):
        if discovery_listener.magic_packet_count > before_count:
            break
        await asyncio.sleep(0.05)

    verified = discovery_listener.magic_packet_count > before_count
    res["listener_verified"] = verified
    res["listener_total_received"] = discovery_listener.magic_packet_count
    res["last_received_at"] = discovery_listener.last_magic_packet_received_at
    return res


@app.post("/api/wol/save-config")
async def save_wol_config_endpoint(request: Request, body: Dict[str, Any]) -> Dict[str, Any]:
    security.authenticate_request(request, required_permission="power_control")
    mac = str(body.get("mac_address") or _get_primary_mac()).strip()
    broadcast_ip = str(body.get("broadcast_ip") or "255.255.255.255").strip()
    adapter_name = str(body.get("adapter_name") or "").strip()
    udp_port = int(body.get("udp_port", 9))
    verified = bool(body.get("verified_test_passed", False))
    try:
        saved = wol_manager.save_wol_configuration(
            mac_address=mac,
            broadcast_ip=broadcast_ip,
            adapter_name=adapter_name,
            udp_port=udp_port,
            verified_test_passed=verified,
        )
        return {"success": True, "config": saved}
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


# ============================================================================
# 6. REMOTE DESKTOP, MOUSE & KEYBOARD ENDPOINTS
# ============================================================================
@app.get("/api/desktop/frame")
async def get_desktop_frame_http(
    request: Request,
    max_width: int = 1280,
    quality: int = 65,
    draw_cursor: bool = True,
) -> Dict[str, Any]:
    dev = security.authenticate_request(request, required_permission="remote_desktop")
    session_tracker.touch_session(
        dev, mode=_detect_connection_mode(request), streaming_desktop=True
    )
    return remote_desktop.capture_frame(
        max_width=max_width, quality=quality, draw_cursor=draw_cursor
    )


@app.post("/api/desktop/mouse")
async def post_desktop_mouse(request: Request, body: Dict[str, Any]) -> Dict[str, Any]:
    dev = security.authenticate_request(request, required_permission="input_control")
    session_tracker.touch_session(dev, mode=_detect_connection_mode(request))
    dry_run = bool(body.get("dry_run", False))
    return remote_desktop.handle_mouse_event(body, dry_run=dry_run)


@app.post("/api/desktop/keyboard")
async def post_desktop_keyboard(request: Request, body: Dict[str, Any]) -> Dict[str, Any]:
    dev = security.authenticate_request(request, required_permission="input_control")
    session_tracker.touch_session(dev, mode=_detect_connection_mode(request))
    dry_run = bool(body.get("dry_run", False))
    return remote_desktop.handle_keyboard_event(body, dry_run=dry_run)


@app.get("/api/desktop/banner")
async def get_desktop_banner_state(request: Request) -> Dict[str, Any]:
    security.authenticate_request(request)
    return {"hide_session_banner": bool(config.state.get("hide_session_banner", False))}


@app.post("/api/desktop/banner")
async def set_desktop_banner_state(request: Request, body: Dict[str, Any]) -> Dict[str, Any]:
    security.authenticate_request(request)
    hidden = body.get("hidden")
    if hidden is None:
        hidden = not config.state.get("hide_session_banner", False)
    config.state["hide_session_banner"] = bool(hidden)
    config.save_state()
    return {"success": True, "hide_session_banner": bool(hidden)}


@app.websocket("/ws/remote")
async def websocket_remote_session(websocket: WebSocket) -> None:
    """
    Real-time authenticated WebSocket session for low-latency desktop streaming,
    adaptive bitrate/resolution based on client RTT, and interactive mouse/keyboard input.
    """
    await websocket.accept()
    token = websocket.query_params.get("token", "")
    client_ip = websocket.client.host if websocket.client else "127.0.0.1"

    try:
        dev = security.authenticate_token(token=token, client_ip=client_ip)
    except HTTPException as e:
        await websocket.send_text(
            json.dumps({"type": "AUTH_ERROR", "detail": e.detail})
        )
        await websocket.close(code=1008)
        return

    device_id = dev["device_id"]
    session_tracker.ws_clients[device_id] = websocket
    session_tracker.touch_session(dev, mode="LOCAL_LAN", streaming_desktop=False)

    await websocket.send_text(
        json.dumps(
            {
                "type": "AUTH_OK",
                "device_id": device_id,
                "pc_name": config.state["pc_name"],
                "permissions": dev["permissions"],
            }
        )
    )

    streaming = False
    base_width = 1280
    base_quality = 65
    auto_adapt = True
    rtt_ms = 35.0
    last_frame_sent_ts = 0.0

    async def _stream_loop() -> None:
        nonlocal last_frame_sent_ts, rtt_ms
        while True:
            if (
                device_id not in config.trusted_devices
                or not dev.get("session_active", True)
                or not dev.get("token_hash")
            ):
                break
            if not streaming or config.state.get("remote_access_paused", False):
                await asyncio.sleep(0.15)
                continue
            if not dev.get("permissions", {}).get("remote_desktop", False):
                await asyncio.sleep(0.5)
                continue

            if auto_adapt:
                w, q, interval = remote_desktop.compute_adaptive_stream_params(
                    rtt_ms=rtt_ms, base_width=base_width, base_quality=base_quality
                )
            else:
                w, q, interval = base_width, base_quality, 0.08

            frame = await asyncio.to_thread(
                remote_desktop.capture_frame, w, q, True
            )
            frame["rtt_ms"] = round(rtt_ms, 1)
            frame["auto_adapted"] = auto_adapt
            last_frame_sent_ts = time.perf_counter()
            try:
                await websocket.send_text(json.dumps(frame))
            except Exception:
                break
            await asyncio.sleep(interval)

    stream_task = asyncio.create_task(_stream_loop())
    try:
        while True:
            raw = await websocket.receive_text()
            if (
                device_id not in config.trusted_devices
                or not dev.get("session_active", True)
                or not dev.get("token_hash")
            ):
                await websocket.send_text(
                    json.dumps(
                        {
                            "type": "SESSION_DISCONNECTED",
                            "device_id": device_id,
                            "reason": "Session has been disconnected.",
                        }
                    )
                )
                await websocket.close(code=4001)
                break
            msg = json.loads(raw)
            mtype = msg.get("type", "")
            session_tracker.touch_session(dev, streaming_desktop=streaming)

            if mtype == "PING":
                await websocket.send_text(
                    json.dumps({"type": "PONG", "ts": msg.get("ts")})
                )

            elif mtype == "START_DESKTOP_STREAM":
                base_width = int(msg.get("max_width", 1280))
                base_quality = int(msg.get("quality", 65))
                auto_adapt = bool(msg.get("auto_adapt", True))
                streaming = True
                session_tracker.set_streaming(device_id, True)

            elif mtype == "STOP_DESKTOP_STREAM":
                streaming = False
                session_tracker.set_streaming(device_id, False)

            elif mtype == "UPDATE_STREAM_CONFIG":
                if "max_width" in msg:
                    base_width = int(msg["max_width"])
                if "quality" in msg:
                    base_quality = int(msg["quality"])
                if "auto_adapt" in msg:
                    auto_adapt = bool(msg["auto_adapt"])

            elif mtype == "FRAME_ACK":
                if last_frame_sent_ts > 0:
                    measured = (time.perf_counter() - last_frame_sent_ts) * 1000.0
                    rtt_ms = (rtt_ms * 0.7) + (measured * 0.3)

            elif mtype == "MOUSE_EVENT":
                if dev.get("permissions", {}).get("input_control", False):
                    remote_desktop.handle_mouse_event(msg)

            elif mtype == "KEYBOARD_EVENT":
                if dev.get("permissions", {}).get("input_control", False):
                    remote_desktop.handle_keyboard_event(msg)

    except WebSocketDisconnect:
        pass
    except Exception:
        pass
    finally:
        stream_task.cancel()
        session_tracker.set_streaming(device_id, False)
        if session_tracker.ws_clients.get(device_id) is websocket:
            session_tracker.ws_clients.pop(device_id, None)


# ============================================================================
# 7. APPLICATION LAUNCHER & RUNNING APPLICATIONS ENDPOINTS
# ============================================================================
@app.get("/api/apps")
@app.get("/api/apps/list")
async def get_applications_endpoint(
    request: Request, refresh: bool = False
) -> Dict[str, Any]:
    dev = security.authenticate_request(request, required_permission="app_launcher")
    session_tracker.touch_session(dev, mode=_detect_connection_mode(request))
    apps = app_launcher.discover_applications(force=refresh)
    running_apps = app_launcher.get_running_applications()
    return {
        "apps": apps,
        "running_apps": running_apps,
        "recent_apps": config.state.get("recent_apps", []),
        "running_windows": app_launcher.get_running_windows(),
    }


@app.get("/api/apps/icon/{app_id}")
async def get_application_icon_endpoint(app_id: str) -> Response:
    png_bytes = app_launcher.get_app_icon_png(app_id)
    if not png_bytes:
        raise HTTPException(status_code=404, detail="No native icon available")
    return Response(
        content=png_bytes,
        media_type="image/png",
        headers={"Cache-Control": "public, max-age=3600"},
    )


@app.get("/api/apps/diagnostics")
async def get_application_diagnostics_endpoint(request: Request) -> Dict[str, Any]:
    dev = security.authenticate_request(request, required_permission="app_launcher")
    session_tracker.touch_session(dev, mode=_detect_connection_mode(request))
    return app_launcher.get_diagnostics()


@app.get("/api/apps/running")
async def get_running_applications_endpoint(request: Request) -> Dict[str, Any]:
    dev = security.authenticate_request(request, required_permission="app_launcher")
    session_tracker.touch_session(dev, mode=_detect_connection_mode(request))
    return {
        "running_apps": app_launcher.get_running_applications(),
        "running_windows": app_launcher.get_running_windows(),
    }


@app.post("/api/apps/launch")
async def launch_application_endpoint(
    request: Request, body: Dict[str, Any]
) -> Dict[str, Any]:
    dev = security.authenticate_request(request, required_permission="app_launcher")
    session_tracker.touch_session(dev, mode=_detect_connection_mode(request))
    app_id = str(body.get("app_id", "")).strip()
    dry_run = bool(body.get("dry_run", False))
    activate_existing = bool(body.get("activate_existing", False))
    res = app_launcher.launch_application(
        app_id, dry_run=dry_run, activate_existing=activate_existing
    )
    if not res.get("success"):
        raise HTTPException(status_code=400, detail=res.get("message", "Launch failed"))
    return res


@app.post("/api/apps/close")
async def close_application_endpoint(
    request: Request, body: Dict[str, Any]
) -> Dict[str, Any]:
    dev = security.authenticate_request(request, required_permission="app_launcher")
    session_tracker.touch_session(dev, mode=_detect_connection_mode(request))
    hwnd = body.get("hwnd")
    app_id = body.get("app_id")
    running_id = body.get("running_id")
    pid = body.get("pid")
    process_name = body.get("process_name")
    close_all_windows = bool(body.get("close_all_windows", True))
    force = bool(body.get("force", False))
    res = app_launcher.close_application(
        hwnd=int(hwnd) if hwnd else None,
        app_id=str(app_id) if app_id else None,
        running_id=str(running_id) if running_id else None,
        pid=int(pid) if pid else None,
        process_name=str(process_name) if process_name else None,
        close_all_windows=close_all_windows,
        force=force,
    )
    if not res.get("success"):
        status_code = 403 if res.get("status") == "PROTECTED_PROCESS" else 400
        raise HTTPException(
            status_code=status_code,
            detail=res.get("message", "Failed to close application."),
        )
    return res


@app.post("/api/apps/favorite")
async def toggle_favorite_app_endpoint(
    request: Request, body: Dict[str, Any]
) -> Dict[str, Any]:
    security.authenticate_request(request, required_permission="app_launcher")
    app_id = str(body.get("app_id", "")).strip()
    return app_launcher.toggle_favorite(app_id)


@app.post("/api/apps/window-action")
async def window_action_endpoint(
    request: Request, body: Dict[str, Any]
) -> Dict[str, Any]:
    security.authenticate_request(request, required_permission="app_launcher")
    hwnd = int(body.get("hwnd", 0))
    action = str(body.get("action", "focus")).lower()
    force = bool(body.get("force", False))
    return app_launcher.focus_or_close_window(hwnd=hwnd, action=action, force=force)


# ============================================================================
# 8. MEDIA & VOLUME CONTROL ENDPOINTS
# ============================================================================
@app.get("/api/media/state")
async def get_media_state_endpoint(request: Request) -> Dict[str, Any]:
    dev = security.authenticate_request(request, required_permission="media_control")
    session_tracker.touch_session(dev, mode=_detect_connection_mode(request))
    return media_audio.get_state()


@app.post("/api/media/session")
async def select_media_session_endpoint(
    request: Request, body: Dict[str, Any]
) -> Dict[str, Any]:
    dev = security.authenticate_request(request, required_permission="media_control")
    session_tracker.touch_session(dev, mode=_detect_connection_mode(request))
    session_id = body.get("session_id")
    return media_audio.select_media_session(str(session_id) if session_id else None)


@app.post("/api/media/transport")
async def media_transport_endpoint(
    request: Request, body: Dict[str, Any]
) -> Dict[str, Any]:
    dev = security.authenticate_request(request, required_permission="media_control")
    session_tracker.touch_session(dev, mode=_detect_connection_mode(request))
    command = str(body.get("command", "")).strip()
    session_id = body.get("session_id")
    position_seconds = body.get("position_seconds")
    delta_seconds = body.get("delta_seconds")
    res = media_audio.send_media_transport(
        command=command,
        session_id=str(session_id) if session_id else None,
        position_seconds=float(position_seconds) if position_seconds is not None else None,
        delta_seconds=float(delta_seconds) if delta_seconds is not None else None,
    )
    if not res.get("success"):
        raise HTTPException(status_code=400, detail=res.get("message"))
    return res


@app.post("/api/media/volume")
async def media_volume_endpoint(
    request: Request, body: Dict[str, Any]
) -> Dict[str, Any]:
    dev = security.authenticate_request(request, required_permission="media_control")
    session_tracker.touch_session(dev, mode=_detect_connection_mode(request))
    action = str(body.get("action", "set")).lower()

    if action == "set":
        level = int(body.get("level", 50))
        return media_audio.set_volume(level)
    elif action == "delta":
        delta = int(body.get("delta", 5))
        return media_audio.adjust_volume(delta)
    elif action == "mute":
        mute = body.get("mute")
        return media_audio.set_mute(mute)
    elif action == "app_session":
        pid = int(body.get("pid", 0))
        level = int(body.get("level", 100))
        mute = body.get("mute")
        return media_audio.set_app_session_volume(pid=pid, volume_percent=level, mute=mute)
    elif action == "select_device":
        device_id = str(body.get("device_id", ""))
        return media_audio.select_output_device(device_id)

    raise HTTPException(status_code=400, detail=f"Unknown volume action: {action}")


# ============================================================================
# 9. SYSTEM MONITORING ENDPOINTS
# ============================================================================
@app.get("/api/system/metrics")
async def get_system_metrics_endpoint(request: Request) -> Dict[str, Any]:
    dev = security.authenticate_request(request, required_permission="system_monitor")
    session_tracker.touch_session(dev, mode=_detect_connection_mode(request))
    return system_monitor.get_metrics()


# ============================================================================
# 10. FILE MANAGEMENT & TRANSFER ENDPOINTS
# ============================================================================
@app.get("/api/files/shares")
async def get_shared_folders_endpoint(request: Request) -> Dict[str, Any]:
    dev = security.authenticate_request(request, required_permission="file_transfer")
    session_tracker.touch_session(dev, mode=_detect_connection_mode(request))
    return {"shares": file_manager.list_shared_folders()}


@app.post("/api/files/shares")
async def add_shared_folder_endpoint(
    request: Request, body: Dict[str, Any]
) -> Dict[str, Any]:
    security.authenticate_request(request, required_permission="file_transfer")
    alias = str(body.get("alias", "")).strip()
    path = str(body.get("path", "")).strip()
    writable = bool(body.get("writable", True))
    entry = file_manager.add_shared_folder(alias=alias, folder_path=path, writable=writable)
    return {"success": True, "share": entry}


@app.delete("/api/files/shares/{folder_id}")
async def remove_shared_folder_endpoint(
    folder_id: str, request: Request
) -> Dict[str, Any]:
    security.authenticate_request(request, required_permission="file_transfer")
    ok = file_manager.remove_shared_folder(folder_id)
    if not ok:
        raise HTTPException(status_code=404, detail="Shared folder not found.")
    return {"success": True, "folder_id": folder_id}


@app.get("/api/files/browse")
async def browse_shared_folder_endpoint(
    request: Request, folder_id: str = "default-shared", rel_path: str = ""
) -> Dict[str, Any]:
    dev = security.authenticate_request(request, required_permission="file_transfer")
    session_tracker.touch_session(dev, mode=_detect_connection_mode(request))
    return file_manager.browse_directory(folder_id=folder_id, rel_path=rel_path)


@app.post("/api/files/mkdir")
async def create_subfolder_endpoint(
    request: Request, body: Dict[str, Any]
) -> Dict[str, Any]:
    security.authenticate_request(request, required_permission="file_transfer")
    folder_id = str(body.get("folder_id", "default-shared"))
    rel_path = str(body.get("rel_path", ""))
    dir_name = str(body.get("dir_name", ""))
    return file_manager.create_subdirectory(
        folder_id=folder_id, rel_path=rel_path, dir_name=dir_name
    )


@app.post("/api/files/upload/init")
async def init_file_upload_endpoint(
    request: Request, body: Dict[str, Any]
) -> Dict[str, Any]:
    dev = security.authenticate_request(request, required_permission="file_transfer")
    session_tracker.touch_session(dev, mode=_detect_connection_mode(request))
    folder_id = str(body.get("folder_id", "default-shared"))
    rel_dir = str(body.get("rel_dir", ""))
    filename = str(body.get("filename", ""))
    total_bytes = int(body.get("total_bytes", 0))
    overwrite = bool(body.get("overwrite", False))
    return file_manager.init_chunked_upload(
        folder_id=folder_id,
        rel_dir=rel_dir,
        filename=filename,
        total_bytes=total_bytes,
        overwrite=overwrite,
        device_name=dev["device_name"],
    )


@app.post("/api/files/upload/chunk")
async def upload_file_chunk_endpoint(
    request: Request, body: Dict[str, Any]
) -> Dict[str, Any]:
    security.authenticate_request(request, required_permission="file_transfer")
    transfer_id = str(body.get("transfer_id", ""))
    chunk_b64 = str(body.get("chunk_base64", ""))
    chunk_bytes = base64.b64decode(chunk_b64) if chunk_b64 else b""
    return file_manager.write_upload_chunk(transfer_id=transfer_id, chunk_bytes=chunk_bytes)


@app.post("/api/files/upload/finalize")
async def finalize_file_upload_endpoint(
    request: Request, body: Dict[str, Any]
) -> Dict[str, Any]:
    security.authenticate_request(request, required_permission="file_transfer")
    transfer_id = str(body.get("transfer_id", ""))
    return file_manager.finalize_upload(transfer_id=transfer_id)


@app.post("/api/files/upload/cancel")
async def cancel_file_upload_endpoint(
    request: Request, body: Dict[str, Any]
) -> Dict[str, Any]:
    security.authenticate_request(request, required_permission="file_transfer")
    transfer_id = str(body.get("transfer_id", ""))
    return file_manager.cancel_upload(transfer_id=transfer_id)


@app.get("/api/files/download")
async def download_shared_file_endpoint(
    request: Request, folder_id: str, rel_path: str
):
    dev = security.authenticate_request(request, required_permission="file_transfer")
    session_tracker.touch_session(dev, mode=_detect_connection_mode(request))
    _, target, _ = file_manager.resolve_safe_path(
        folder_id=folder_id, rel_path=rel_path, require_writable=False
    )
    if not target.exists() or not target.is_file():
        raise HTTPException(status_code=404, detail="Requested file does not exist.")

    config.append_audit_log(
        event_type="FILE_TRANSFER",
        operation="DOWNLOAD_FILE",
        status="SUCCESS",
        device_id=dev["device_id"],
        device_name=dev["device_name"],
        details=f"Downloaded {target.name} ({target.stat().st_size} bytes)",
    )
    return FileResponse(
        path=str(target),
        filename=target.name,
        media_type="application/octet-stream",
    )


# ============================================================================
# 11. SERVE ANDROID APK DOWNLOAD & MOBILE APPLICATION (BUILT SPA / PWA)
# ============================================================================
def _resolve_android_apk_path() -> Optional[Path]:
    candidates = [
        BASE_DIR.parent / "NexusPC-Android.apk",
        BASE_DIR.parent
        / "mobile-app"
        / "android"
        / "app"
        / "build"
        / "outputs"
        / "apk"
        / "debug"
        / "app-debug.apk",
    ]
    for p in candidates:
        if p.exists() and p.is_file():
            return p
    return None


@app.get("/api/android/apk-status")
async def get_android_apk_status() -> Dict[str, Any]:
    apk_path = _resolve_android_apk_path()
    if not apk_path:
        return {"available": False}
    return {
        "available": True,
        "filename": "NexusPC-Android.apk",
        "size_bytes": apk_path.stat().st_size,
        "download_url": "/download/NexusPC.apk",
        "short_url": "/apk",
    }


def _serve_apk_file_response() -> FileResponse:
    apk_path = _resolve_android_apk_path()
    if not apk_path:
        raise HTTPException(
            status_code=404,
            detail="NexusPC-Android.apk has not been built yet.",
        )
    return FileResponse(
        path=str(apk_path),
        filename="NexusPC-Android.apk",
        media_type="application/vnd.android.package-archive",
        headers={"Cache-Control": "no-store, no-cache, must-revalidate, max-age=0"},
    )


@app.get("/apk")
async def download_android_apk_short():
    return _serve_apk_file_response()


@app.get("/download/{apk_name}")
async def download_android_apk(apk_name: str):
    if not apk_name.lower().endswith(".apk"):
        raise HTTPException(status_code=404, detail="Endpoint not found")
    return _serve_apk_file_response()


MOBILE_DIST_DIR = BASE_DIR.parent / "mobile-app" / "dist"
if MOBILE_DIST_DIR.exists():
    app.mount(
        "/assets",
        StaticFiles(directory=str(MOBILE_DIST_DIR / "assets"), check_dir=False),
        name="mobile_assets",
    )


@app.get("/{full_path:path}")
async def serve_mobile_app_spa(full_path: str):
    if full_path.startswith("api/") or full_path.startswith("ws/") or full_path.lower().endswith(".apk"):
        raise HTTPException(status_code=404, detail="Endpoint not found")
    dist_dir = BASE_DIR.parent / "mobile-app" / "dist"
    target_file = (dist_dir / full_path).resolve()
    if dist_dir.exists() and target_file.exists() and target_file.is_file():
        return FileResponse(str(target_file))
    index_file = dist_dir / "index.html"
    if index_file.exists():
        return FileResponse(str(index_file))
    return HTMLResponse(
        "<html><body style='background:#0B0E14;color:#F8FAFC;font-family:sans-serif;padding:40px;'>"
        "<h2>NexusPC Windows Companion Service is Online</h2>"
        "<p>Mobile UI build is being prepared...</p></body></html>"
    )


if __name__ == "__main__":
    port = int(config.state.get("http_port", 8765))
    bind_host = os.environ.get("NEXUSPC_BIND_HOST", "0.0.0.0")
    uvicorn.run(app, host=bind_host, port=port, log_level="info")
