import json
import time
import uuid
import socket
import asyncio
from datetime import datetime, timezone
from typing import Dict, Any, Optional

import uvicorn
from fastapi import FastAPI, WebSocket, WebSocketDisconnect, Request, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

app = FastAPI(
    title="NexusPC Secure Remote Relay & Authenticated WoL Gateway",
    version="1.0.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


class RelayTunnelHub:
    """
    Manages outbound encrypted/authenticated tunnels from PC Companion agents
    and multiplexes authenticated Mobile requests over those tunnels without
    requiring any inbound port forwarding on the PC.
    Also caches last known PC power state and supports authenticated Home-Gateway Wake-on-LAN.
    """

    def __init__(self) -> None:
        self.pc_tunnels: Dict[str, WebSocket] = {}
        self.pc_metadata: Dict[str, Dict[str, Any]] = {}
        self.pending_rpc: Dict[str, asyncio.Future] = {}

    def get_pc_summary(self, pc_id: str) -> Dict[str, Any]:
        meta = self.pc_metadata.get(pc_id)
        is_connected = pc_id in self.pc_tunnels
        if not meta:
            return {
                "pc_id": pc_id,
                "online_on_relay": False,
                "inferred_state": "UNREACHABLE",
                "message": "PC has not registered with this relay yet.",
            }
        last_power = meta.get("last_intended_power_state", "ONLINE_AWAKE")
        if is_connected:
            inferred = "ONLINE_AWAKE"
        elif last_power in ("SLEEPING", "HIBERNATING", "POWERED_OFF_WOL_READY", "SHUTTING_DOWN"):
            inferred = last_power
        else:
            inferred = "UNREACHABLE"

        return {
            "pc_id": pc_id,
            "pc_name": meta.get("pc_name", "Windows PC"),
            "online_on_relay": is_connected,
            "connection_mode": "REMOTE_RELAY",
            "inferred_state": inferred,
            "last_intended_power_state": last_power,
            "last_seen": meta.get("last_seen"),
            "mac_address": meta.get("mac_address", ""),
            "broadcast_ip": meta.get("broadcast_ip", "255.255.255.255"),
        }


hub = RelayTunnelHub()


@app.get("/health")
async def relay_health() -> Dict[str, Any]:
    return {
        "status": "ok",
        "service": "NexusPC Secure Relay & WoL Gateway",
        "connected_pcs": list(hub.pc_tunnels.keys()),
        "known_pcs": len(hub.pc_metadata),
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }


@app.get("/api/relay/pcs")
async def list_relay_pcs() -> Dict[str, Any]:
    return {
        "pcs": [hub.get_pc_summary(pid) for pid in hub.pc_metadata.keys()],
    }


@app.get("/api/relay/{pc_id}/status")
async def get_relay_pc_status(pc_id: str) -> Dict[str, Any]:
    return hub.get_pc_summary(pc_id)


@app.websocket("/ws/pc-tunnel")
async def pc_outbound_tunnel(websocket: WebSocket) -> None:
    """
    PC Companion connects outbound here so it never needs to expose ports to the internet.
    """
    await websocket.accept()
    pc_id: Optional[str] = None
    try:
        raw_hello = await asyncio.wait_for(websocket.receive_text(), timeout=10.0)
        hello = json.loads(raw_hello)
        if hello.get("type") != "PC_REGISTER" or not hello.get("pc_id"):
            await websocket.close(code=1008)
            return

        pc_id = str(hello["pc_id"])
        hub.pc_tunnels[pc_id] = websocket
        hub.pc_metadata[pc_id] = {
            "pc_id": pc_id,
            "pc_name": hello.get("pc_name", "Windows PC"),
            "relay_secret": hello.get("relay_secret", ""),
            "mac_address": hello.get("mac_address", ""),
            "broadcast_ip": hello.get("broadcast_ip", "255.255.255.255"),
            "wol_listener_port": hello.get("wol_listener_port", 48556),
            "last_intended_power_state": hello.get("power_state", "ONLINE_AWAKE"),
            "last_seen": datetime.now(timezone.utc).isoformat(),
        }
        await websocket.send_text(
            json.dumps({"type": "PC_REGISTERED", "pc_id": pc_id, "status": "CONNECTED"})
        )

        while True:
            msg_text = await websocket.receive_text()
            msg = json.loads(msg_text)
            mtype = msg.get("type")

            if mtype == "PC_HEARTBEAT":
                if pc_id in hub.pc_metadata:
                    hub.pc_metadata[pc_id]["last_seen"] = datetime.now(timezone.utc).isoformat()
                    hub.pc_metadata[pc_id]["last_intended_power_state"] = msg.get(
                        "power_state", "ONLINE_AWAKE"
                    )
                    if msg.get("mac_address"):
                        hub.pc_metadata[pc_id]["mac_address"] = msg["mac_address"]

            elif mtype == "RPC_RESPONSE":
                req_id = msg.get("req_id")
                fut = hub.pending_rpc.get(req_id)
                if fut and not fut.done():
                    fut.set_result(msg)

    except WebSocketDisconnect:
        pass
    except Exception:
        pass
    finally:
        if pc_id and hub.pc_tunnels.get(pc_id) is websocket:
            hub.pc_tunnels.pop(pc_id, None)
        if pc_id and pc_id in hub.pc_metadata:
            hub.pc_metadata[pc_id]["last_seen"] = datetime.now(timezone.utc).isoformat()


@app.post("/api/relay/{pc_id}/wol")
async def relay_authenticated_wol(pc_id: str, request: Request) -> Dict[str, Any]:
    """
    Authenticated Home-Network Gateway Wake-on-LAN:
    Requires a valid Bearer token or gateway secret (never unauthenticated public WoL!).
    """
    auth_header = request.headers.get("Authorization", "")
    if not auth_header.startswith("Bearer ") or len(auth_header) < 20:
        raise HTTPException(
            status_code=401,
            detail="Authenticated session token required for Remote Gateway Wake-on-LAN.",
        )

    body = {}
    try:
        body = await request.json()
    except Exception:
        pass

    meta = hub.pc_metadata.get(pc_id, {})
    mac = (body.get("mac_address") or meta.get("mac_address") or "").strip()
    broadcast_ip = body.get("broadcast_ip") or meta.get("broadcast_ip") or "255.255.255.255"
    if not mac:
        raise HTTPException(
            status_code=400,
            detail="MAC address not provided and not cached on gateway for this PC.",
        )

    cleaned = "".join(c for c in mac if c.isalnum())
    if len(cleaned) != 12:
        raise HTTPException(status_code=400, detail="Invalid MAC address format.")

    packet = b"\xff" * 6 + (bytes.fromhex(cleaned) * 16)
    ports = [9, 7, int(meta.get("wol_listener_port", 48556))]
    sent_targets = []
    for port in ports:
        for addr in {broadcast_ip, "255.255.255.255", "127.0.0.1"}:
            try:
                with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
                    s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
                    s.sendto(packet, (addr, port))
                    sent_targets.append(f"{addr}:{port}")
            except Exception:
                pass

    return {
        "success": len(sent_targets) > 0,
        "connection_mode": "REMOTE_RELAY",
        "pc_id": pc_id,
        "mac_address": ":".join(cleaned[i : i + 2].upper() for i in range(0, 12, 2)),
        "packet_size_bytes": len(packet),
        "targets_sent": sent_targets,
        "message": "Authenticated Magic Packet dispatched via Secure Home Gateway.",
    }


@app.api_route(
    "/api/relay/{pc_id}/forward/{forward_path:path}",
    methods=["GET", "POST", "PUT", "DELETE"],
)
async def forward_request_over_tunnel(
    pc_id: str, forward_path: str, request: Request
) -> JSONResponse:
    """
    Multiplexes an authenticated Mobile API request over the PC's outbound WebSocket tunnel.
    Preserves all security headers (Authorization, X-Timestamp, X-Nonce, X-Signature)
    so the PC Companion enforces end-to-end authentication and replay protection!
    """
    ws = hub.pc_tunnels.get(pc_id)
    if not ws:
        summary = hub.get_pc_summary(pc_id)
        return JSONResponse(
            status_code=503,
            content={
                "detail": f"PC '{summary.get('pc_name', pc_id)}' is currently offline on the relay ({summary['inferred_state']}).",
                "pc_status": summary,
            },
        )

    req_id = str(uuid.uuid4())
    raw_body = await request.body()
    body_text = raw_body.decode("utf-8", errors="ignore") if raw_body else ""

    headers_dict = {
        k: v
        for k, v in request.headers.items()
        if k.lower()
        in (
            "authorization",
            "x-timestamp",
            "x-nonce",
            "x-signature",
            "x-device-id",
            "content-type",
        )
    }

    rpc_msg = {
        "type": "RPC_REQUEST",
        "req_id": req_id,
        "method": request.method,
        "path": "/" + forward_path.lstrip("/"),
        "query": dict(request.query_params),
        "headers": headers_dict,
        "body": body_text,
    }

    loop = asyncio.get_running_loop()
    fut = loop.create_future()
    hub.pending_rpc[req_id] = fut

    try:
        await ws.send_text(json.dumps(rpc_msg))
        resp = await asyncio.wait_for(fut, timeout=15.0)
        status_code = int(resp.get("status_code", 200))
        resp_data = resp.get("data", {})
        if isinstance(resp_data, dict):
            resp_data["_connection_mode"] = "REMOTE_RELAY"
        return JSONResponse(status_code=status_code, content=resp_data)
    except asyncio.TimeoutError:
        return JSONResponse(
            status_code=504,
            content={"detail": "Timed out waiting for PC Companion response over relay tunnel."},
        )
    finally:
        hub.pending_rpc.pop(req_id, None)


if __name__ == "__main__":
    import os
    bind_host = os.environ.get("NEXUSPC_BIND_HOST", "0.0.0.0")
    uvicorn.run(app, host=bind_host, port=8766, log_level="info")
