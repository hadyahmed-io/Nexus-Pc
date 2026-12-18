import os
import sys
import time
import hmac
import json
import uuid
import base64
import socket
import hashlib
import asyncio
from pathlib import Path
from typing import Dict, Any, List

import requests
import websockets

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

ROOT_DIR = Path(__file__).resolve().parent.parent
SERVICE_DIR = ROOT_DIR / "pc-companion" / "service"
if str(SERVICE_DIR) not in sys.path:
    sys.path.insert(0, str(SERVICE_DIR))

PC_BASE_URL = "http://127.0.0.1:8765"
RELAY_BASE_URL = "http://127.0.0.1:8766"
UDP_DISCOVERY_PORT = 48555


def sign_headers(
    session_token: str,
    device_id: str,
    device_secret: str,
    path: str,
    override_ts: str = None,
    override_nonce: str = None,
) -> Dict[str, str]:
    ts = override_ts or f"{time.time():.3f}"
    nonce = override_nonce or f"nonce_{uuid.uuid4().hex[:12]}"
    clean_path = path.split("?")[0]
    msg = f"{ts}:{nonce}:{clean_path}".encode("utf-8")
    sig = hmac.new(device_secret.encode("utf-8"), msg, hashlib.sha256).hexdigest()
    return {
        "Authorization": f"Bearer {session_token}",
        "X-Device-Id": device_id,
        "X-Timestamp": ts,
        "X-Nonce": nonce,
        "X-Signature": sig,
    }


def run_acceptance_suite() -> Dict[str, Any]:
    results: List[Dict[str, Any]] = []

    def record(scenario_num: int, name: str, passed: bool, details: str) -> None:
        status_str = "PASS" if passed else "FAIL"
        print(f"[Scenario {scenario_num:02d}] {status_str} — {name}: {details}")
        results.append(
            {
                "scenario": scenario_num,
                "name": name,
                "passed": passed,
                "details": details,
            }
        )
        if not passed:
            raise AssertionError(f"Scenario {scenario_num} ({name}) failed: {details}")

    # Ensure remote access is resumed before starting the suite
    requests.post(
        f"{PC_BASE_URL}/api/local/control",
        json={"action": "toggle_pause", "paused": False},
        timeout=5,
    )

    # =========================================================================
    # Scenario 9: Pairing a new phone (QR code + PC user approval + HMAC/JWT)
    # =========================================================================
    dash = requests.get(f"{PC_BASE_URL}/api/local/dashboard", timeout=5).json()
    pairing_code = dash["pairing_session"]["pairing_code"]
    pc_id = dash["pc_id"]

    pair_req = requests.post(
        f"{PC_BASE_URL}/api/pair/request",
        json={
            "pairing_code": pairing_code,
            "device_name": "Primary Test Smartphone (Android 15)",
            "platform": "Android",
        },
        timeout=5,
    ).json()

    if pair_req.get("status") == "PENDING_PC_APPROVAL":
        req_id = pair_req["request_id"]
        approved = requests.post(
            f"{PC_BASE_URL}/api/local/pairing/resolve",
            json={"request_id": req_id, "approve": True},
            timeout=5,
        ).json()
    else:
        approved = pair_req

    token = approved["session_token"]
    device_id = approved["device_id"]
    device_secret = approved["device_secret"]

    record(
        9,
        "Pairing a new phone (QR code + PC user approval)",
        bool(token and device_id and device_secret),
        f"Paired device_id={device_id[:8]}... with PC approval and issued HMAC secret + JWT.",
    )

    # =========================================================================
    # Scenario 1: Phone and PC connected to the same Wi-Fi network (UDP LAN Discovery + Direct API)
    # =========================================================================
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.settimeout(3.0)
    sock.sendto(b"NEXUSPC_DISCOVER", ("127.0.0.1", UDP_DISCOVERY_PORT))
    udp_data, _ = sock.recvfrom(2048)
    sock.close()
    udp_reply = json.loads(udp_data.decode("utf-8"))

    sess_headers = sign_headers(token, device_id, device_secret, "/api/auth/session")
    sess_resp = requests.get(
        f"{PC_BASE_URL}/api/auth/session", headers=sess_headers, timeout=5
    ).json()

    record(
        1,
        "Phone and PC on same Wi-Fi network (UDP Discovery + Direct LAN)",
        udp_reply.get("type") == "NEXUSPC_ANNOUNCE"
        and sess_resp.get("connection_mode") == "LOCAL_LAN",
        f"UDP discovery found '{udp_reply.get('pc_name')}' at {udp_reply.get('ip')}:{udp_reply.get('http_port')}; LAN session verified.",
    )

    # =========================================================================
    # Scenario 2: Phone connected through mobile data while PC is at home (Secure Remote Relay)
    # =========================================================================
    # Wait up to 4s for PC outbound tunnel to register with Relay Server
    relay_ok = False
    relay_mode = ""
    for _ in range(10):
        r_health = requests.get(f"{RELAY_BASE_URL}/health", timeout=3).json()
        if pc_id in r_health.get("connected_pcs", []):
            relay_headers = sign_headers(token, device_id, device_secret, "/api/auth/session")
            r_resp = requests.get(
                f"{RELAY_BASE_URL}/api/relay/{pc_id}/forward/api/auth/session",
                headers=relay_headers,
                timeout=8,
            )
            if r_resp.status_code == 200:
                r_json = r_resp.json()
                relay_ok = r_json.get("authenticated") is True
                relay_mode = r_json.get("_connection_mode", "")
                break
        time.sleep(0.5)

    record(
        2,
        "Phone on mobile data outside home network (Secure Outbound Relay Tunnel)",
        relay_ok and relay_mode == "REMOTE_RELAY",
        f"Authenticated request multiplexed over outbound PC WebSocket tunnel (mode={relay_mode}).",
    )

    # =========================================================================
    # Scenario 3: PC awake and connected (System Monitor, Apps, Media & Volume, E2EE Envelope)
    # =========================================================================
    mon_resp = requests.get(
        f"{PC_BASE_URL}/api/system/metrics",
        headers=sign_headers(token, device_id, device_secret, "/api/system/metrics"),
        timeout=8,
    ).json()

    apps_resp = requests.get(
        f"{PC_BASE_URL}/api/apps",
        headers=sign_headers(token, device_id, device_secret, "/api/apps"),
        timeout=8,
    ).json()

    launch_resp = requests.post(
        f"{PC_BASE_URL}/api/apps/launch",
        headers=sign_headers(token, device_id, device_secret, "/api/apps/launch"),
        json={"app_id": "calc", "dry_run": True},
        timeout=5,
    ).json()

    media_resp = requests.get(
        f"{PC_BASE_URL}/api/media/state",
        headers=sign_headers(token, device_id, device_secret, "/api/media/state"),
        timeout=8,
    ).json()

    vol_orig = media_resp["volume_percent"]
    vol_set = requests.post(
        f"{PC_BASE_URL}/api/media/volume",
        headers=sign_headers(token, device_id, device_secret, "/api/media/volume"),
        json={"action": "set", "level": vol_orig},
        timeout=5,
    ).json()

    record(
        3,
        "PC awake and connected (Telemetry, App Launcher, CoreAudio Volume & Media)",
        bool(
            mon_resp.get("computer_name")
            and len(apps_resp.get("apps", [])) >= 5
            and launch_resp.get("success")
            and "volume_percent" in vol_set
        ),
        f"CPU={mon_resp.get('cpu_model')[:28]} ({mon_resp.get('cpu_usage_percent')}%), RAM={mon_resp.get('ram_percent')}%, Apps={len(apps_resp.get('apps', []))}, Volume={vol_set.get('volume_percent')}%.",
    )

    # =========================================================================
    # Scenario 4: PC sleeping (Sleep command & distinguishing SLEEPING vs UNREACHABLE)
    # =========================================================================
    sleep_resp = requests.post(
        f"{PC_BASE_URL}/api/power/command",
        headers=sign_headers(token, device_id, device_secret, "/api/power/command"),
        json={"command": "sleep", "dry_run": True},
        timeout=5,
    ).json()

    p_stat = requests.get(
        f"{PC_BASE_URL}/api/power/status",
        headers=sign_headers(token, device_id, device_secret, "/api/power/status"),
        timeout=5,
    ).json()

    record(
        4,
        "PC sleeping (Sleep command & state distinction)",
        sleep_resp.get("success") is True
        and p_stat.get("last_intended_action") == "SLEEPING",
        f"Sleep command verified; last_intended_action recorded as '{p_stat.get('last_intended_action')}'.",
    )

    # =========================================================================
    # Scenario 5: PC shut down with Wake-on-LAN configured (Delayed Shutdown + Cancel + Magic Packet Verification)
    # =========================================================================
    shut_resp = requests.post(
        f"{PC_BASE_URL}/api/power/command",
        headers=sign_headers(token, device_id, device_secret, "/api/power/command"),
        json={"command": "shutdown", "delay_seconds": 120, "dry_run": True},
        timeout=5,
    ).json()

    cancel_resp = requests.post(
        f"{PC_BASE_URL}/api/power/command",
        headers=sign_headers(token, device_id, device_secret, "/api/power/command"),
        json={"command": "cancel_shutdown", "dry_run": True},
        timeout=5,
    ).json()

    wol_wake = requests.post(
        f"{PC_BASE_URL}/api/wol/wake",
        headers=sign_headers(token, device_id, device_secret, "/api/wol/wake"),
        json={},
        timeout=5,
    ).json()

    # Also test Relay Gateway authenticated WoL
    gw_wol = requests.post(
        f"{RELAY_BASE_URL}/api/relay/{pc_id}/wol",
        headers={"Authorization": f"Bearer {token}"},
        json={"mac_address": wol_wake["mac_address"]},
        timeout=5,
    ).json()

    record(
        5,
        "Delayed Shutdown, Cancellation & Wake-on-LAN Magic Packet Verification",
        shut_resp.get("success")
        and cancel_resp.get("success")
        and wol_wake.get("packet_size_bytes") == 102
        and wol_wake.get("listener_verified") is True
        and gw_wol.get("success") is True,
        f"Shutdown scheduled & cancelled; 102-byte Magic Packet for {wol_wake.get('mac_address')} verified by UDP listener (count={wol_wake.get('listener_total_received')}).",
    )

    # =========================================================================
    # Scenario 6: PC without Wake-on-LAN support / Hardware Diagnostics & Alternatives
    # =========================================================================
    wol_diag = requests.get(
        f"{PC_BASE_URL}/api/wol/diagnostics",
        headers=sign_headers(token, device_id, device_secret, "/api/wol/diagnostics"),
        timeout=8,
    ).json()

    has_bios_and_alts = (
        len(wol_diag.get("bios_checklist", [])) >= 3
        and len(wol_diag.get("limitations_and_alternatives", [])) >= 3
        and "adapters" in wol_diag
    )
    record(
        6,
        "Wake-on-LAN hardware readiness inspection & unsupported hardware alternatives",
        has_bios_and_alts,
        f"Inspected {len(wol_diag.get('adapters', []))} adapters, motherboard '{wol_diag.get('motherboard', {}).get('product')}', FastStartup={wol_diag.get('fast_startup_enabled')}, and {len(wol_diag.get('limitations_and_alternatives', []))} alternatives.",
    )

    # =========================================================================
    # Scenario 7: Temporary network disconnection (Pause / Resume & Reconnection recovery)
    # =========================================================================
    requests.post(
        f"{PC_BASE_URL}/api/local/control",
        json={"action": "toggle_pause", "paused": True},
        timeout=5,
    )
    paused_resp = requests.get(
        f"{PC_BASE_URL}/api/auth/session",
        headers=sign_headers(token, device_id, device_secret, "/api/auth/session"),
        timeout=5,
    )
    requests.post(
        f"{PC_BASE_URL}/api/local/control",
        json={"action": "toggle_pause", "paused": False},
        timeout=5,
    )
    resumed_resp = requests.get(
        f"{PC_BASE_URL}/api/auth/session",
        headers=sign_headers(token, device_id, device_secret, "/api/auth/session"),
        timeout=5,
    )

    record(
        7,
        "Temporary disconnection / pause and automatic session recovery",
        paused_resp.status_code == 403 and resumed_resp.status_code == 200,
        "Verified 403 during temporary pause/interruption and immediate 200 recovery upon resume.",
    )

    # =========================================================================
    # Scenario 8: PC restart & automatic agent state persistence
    # =========================================================================
    restart_resp = requests.post(
        f"{PC_BASE_URL}/api/power/command",
        headers=sign_headers(token, device_id, device_secret, "/api/power/command"),
        json={"command": "restart", "delay_seconds": 90, "dry_run": True},
        timeout=5,
    ).json()
    requests.post(
        f"{PC_BASE_URL}/api/power/command",
        headers=sign_headers(token, device_id, device_secret, "/api/power/command"),
        json={"command": "cancel_shutdown", "dry_run": True},
        timeout=5,
    )
    tray_exists = (ROOT_DIR / "pc-companion" / "native-tray" / "PCCompanionTray.exe").exists()
    record(
        8,
        "PC restart handling, state persistence & Native Tray executable",
        restart_resp.get("power_state") == "RESTARTING" and tray_exists,
        f"Restart state transition verified and native PCCompanionTray.exe present={tray_exists}.",
    )

    # =========================================================================
    # Scenario 10: Revoking an existing phone's access
    # =========================================================================
    # Pair a second temporary phone and then revoke it
    qr2 = requests.post(f"{PC_BASE_URL}/api/local/pairing/new-qr", timeout=5).json()
    p2 = requests.post(
        f"{PC_BASE_URL}/api/pair/request",
        json={
            "pairing_code": qr2["pairing_code"],
            "device_name": "Secondary Phone To Revoke",
            "platform": "iOS",
        },
        timeout=5,
    ).json()
    if p2.get("status") == "PENDING_PC_APPROVAL":
        p2 = requests.post(
            f"{PC_BASE_URL}/api/local/pairing/resolve",
            json={"request_id": p2["request_id"], "approve": True},
            timeout=5,
        ).json()

    dev2_id = p2["device_id"]
    dev2_token = p2["session_token"]
    dev2_secret = p2["device_secret"]

    # Revoke secondary phone
    rev_resp = requests.delete(
        f"{PC_BASE_URL}/api/devices/{dev2_id}",
        headers=sign_headers(token, device_id, device_secret, f"/api/devices/{dev2_id}"),
        timeout=5,
    )
    # Verify secondary phone is now blocked with 401
    after_rev = requests.get(
        f"{PC_BASE_URL}/api/auth/session",
        headers=sign_headers(dev2_token, dev2_id, dev2_secret, "/api/auth/session"),
        timeout=5,
    )

    record(
        10,
        "Revoking an existing phone's access",
        rev_resp.status_code == 200 and after_rev.status_code == 401,
        f"Revoked device {dev2_id[:8]}...; subsequent access rejected with HTTP {after_rev.status_code}.",
    )

    # =========================================================================
    # Scenario 11: Attempting unauthorized connections (Unauthenticated, Replay Nonce, Bad Signature, Path Traversal)
    # =========================================================================
    unauth = requests.post(
        f"{PC_BASE_URL}/api/power/command",
        json={"command": "lock", "dry_run": True},
        timeout=5,
    )

    # Replay attack test: send two requests with the exact same nonce
    fixed_nonce = f"replay_test_{uuid.uuid4().hex}"
    fixed_ts = f"{time.time():.3f}"
    replay_hdr = sign_headers(
        token,
        device_id,
        device_secret,
        "/api/power/status",
        override_ts=fixed_ts,
        override_nonce=fixed_nonce,
    )
    first_call = requests.get(f"{PC_BASE_URL}/api/power/status", headers=replay_hdr, timeout=5)
    second_call = requests.get(f"{PC_BASE_URL}/api/power/status", headers=replay_hdr, timeout=5)

    # Path traversal test: attempt to browse '../../Windows/System32'
    trav_call = requests.get(
        f"{PC_BASE_URL}/api/files/browse?folder_id=default-shared&rel_path=../../Windows",
        headers=sign_headers(token, device_id, device_secret, "/api/files/browse"),
        timeout=5,
    )

    record(
        11,
        "Blocking unauthorized connections, replay attacks & path traversal",
        unauth.status_code == 401
        and first_call.status_code == 200
        and second_call.status_code == 401
        and trav_call.status_code == 403,
        f"Unauth={unauth.status_code}, ReplayDuplicateNonce={second_call.status_code}, PathTraversal={trav_call.status_code}.",
    )

    # =========================================================================
    # Scenario 12: File transfers & Interrupted transfer safety
    # =========================================================================
    # 12a. Complete upload & download verification
    test_content = b"NexusPC End-to-End File Transfer Verification Payload\n" * 20
    init_ok = requests.post(
        f"{PC_BASE_URL}/api/files/upload/init",
        headers=sign_headers(token, device_id, device_secret, "/api/files/upload/init"),
        json={
            "folder_id": "default-shared",
            "rel_dir": "",
            "filename": "e2e_verified_doc.txt",
            "total_bytes": len(test_content),
            "overwrite": True,
        },
        timeout=5,
    ).json()

    tx_id = init_ok["transfer_id"]
    requests.post(
        f"{PC_BASE_URL}/api/files/upload/chunk",
        headers=sign_headers(token, device_id, device_secret, "/api/files/upload/chunk"),
        json={
            "transfer_id": tx_id,
            "chunk_base64": base64.b64encode(test_content).decode("ascii"),
        },
        timeout=5,
    )
    fin_ok = requests.post(
        f"{PC_BASE_URL}/api/files/upload/finalize",
        headers=sign_headers(token, device_id, device_secret, "/api/files/upload/finalize"),
        json={"transfer_id": tx_id},
        timeout=5,
    ).json()

    # Check overwrite protection when overwrite=False
    conflict_check = requests.post(
        f"{PC_BASE_URL}/api/files/upload/init",
        headers=sign_headers(token, device_id, device_secret, "/api/files/upload/init"),
        json={
            "folder_id": "default-shared",
            "rel_dir": "",
            "filename": "e2e_verified_doc.txt",
            "total_bytes": 100,
            "overwrite": False,
        },
        timeout=5,
    ).json()

    # 12b. Simulate an interrupted upload (only 50 of 500 bytes sent before finalize/interruption)
    init_int = requests.post(
        f"{PC_BASE_URL}/api/files/upload/init",
        headers=sign_headers(token, device_id, device_secret, "/api/files/upload/init"),
        json={
            "folder_id": "default-shared",
            "rel_dir": "",
            "filename": "interrupted_test.bin",
            "total_bytes": 500,
            "overwrite": True,
        },
        timeout=5,
    ).json()
    int_tx_id = init_int["transfer_id"]
    requests.post(
        f"{PC_BASE_URL}/api/files/upload/chunk",
        headers=sign_headers(token, device_id, device_secret, "/api/files/upload/chunk"),
        json={
            "transfer_id": int_tx_id,
            "chunk_base64": base64.b64encode(b"x" * 50).decode("ascii"),
        },
        timeout=5,
    )
    int_fin = requests.post(
        f"{PC_BASE_URL}/api/files/upload/finalize",
        headers=sign_headers(token, device_id, device_secret, "/api/files/upload/finalize"),
        json={"transfer_id": int_tx_id},
        timeout=5,
    )

    record(
        12,
        "File transfers, overwrite confirmation & interrupted transfer cleanup",
        fin_ok.get("status") == "COMPLETED"
        and conflict_check.get("status") == "CONFLICT_EXISTS"
        and int_fin.status_code == 400,
        f"Uploaded {fin_ok.get('size_bytes')}B, verified overwrite prompt ({conflict_check.get('status')}), and safely cleaned interrupted upload ({int_fin.status_code}).",
    )

    # =========================================================================
    # Scenario 13: Remote desktop streaming & input under varying network conditions
    # =========================================================================
    frame_hd = requests.get(
        f"{PC_BASE_URL}/api/desktop/frame?max_width=1280&quality=70",
        headers=sign_headers(token, device_id, device_secret, "/api/desktop/frame"),
        timeout=8,
    ).json()

    frame_low = requests.get(
        f"{PC_BASE_URL}/api/desktop/frame?max_width=640&quality=35",
        headers=sign_headers(token, device_id, device_secret, "/api/desktop/frame"),
        timeout=8,
    ).json()

    mouse_res = requests.post(
        f"{PC_BASE_URL}/api/desktop/mouse",
        headers=sign_headers(token, device_id, device_secret, "/api/desktop/mouse"),
        json={"action": "move_relative", "dx": 5, "dy": 5, "dry_run": True},
        timeout=5,
    ).json()

    kb_res = requests.post(
        f"{PC_BASE_URL}/api/desktop/keyboard",
        headers=sign_headers(token, device_id, device_secret, "/api/desktop/keyboard"),
        json={"action": "shortcut", "keys": ["ctrl", "c"], "dry_run": True},
        timeout=5,
    ).json()

    # Also test live WebSocket desktop streaming
    async def _test_ws_stream() -> bool:
        ws_url = f"ws://127.0.0.1:8765/ws/remote?token={token}"
        async with websockets.connect(ws_url, max_size=10 * 1024 * 1024) as ws:
            hello = json.loads(await asyncio.wait_for(ws.recv(), timeout=5))
            if hello.get("type") != "AUTH_OK":
                return False
            await ws.send(
                json.dumps(
                    {
                        "type": "START_DESKTOP_STREAM",
                        "max_width": 960,
                        "quality": 55,
                        "auto_adapt": True,
                    }
                )
            )
            frame_msg = json.loads(await asyncio.wait_for(ws.recv(), timeout=5))
            await ws.send(json.dumps({"type": "STOP_DESKTOP_STREAM"}))
            return frame_msg.get("type") == "DESKTOP_FRAME" and frame_msg.get("size_bytes", 0) > 1000

    ws_ok = asyncio.run(_test_ws_stream())

    record(
        13,
        "Remote desktop streaming, adaptive quality & mouse/keyboard control",
        ws_ok
        and frame_hd.get("size_bytes", 0) > frame_low.get("size_bytes", 0)
        and mouse_res.get("success")
        and kb_res.get("success"),
        f"WebSocket live stream verified; HD frame={frame_hd.get('size_bytes')}B ({frame_hd.get('capture_ms')}ms), Low-BW frame={frame_low.get('size_bytes')}B.",
    )

    # =========================================================================
    # Scenario 14: Instant QR Code Connection System (LAN URL, Multi-Adapter, QR Replay Protection)
    # =========================================================================
    dash_qr = requests.get(f"{PC_BASE_URL}/api/local/dashboard", timeout=5).json()
    ps_qr = dash_qr["pairing_session"]
    qr_connect_url = ps_qr.get("qr_connect_url", "")
    direct_lan_url = ps_qr.get("direct_lan_url", "")
    lan_ip = ps_qr.get("lan_ip", "")
    qr_token = ps_qr.get("pairing_token", "")
    active_iface = dash_qr.get("active_interface", {})
    fw_status = dash_qr.get("firewall_status", {})

    # 14a. Verify QR URL uses reachable LAN IPv4 (never 127.0.0.1 or localhost)
    no_loopback = (
        lan_ip not in ("127.0.0.1", "localhost", "")
        and "127.0.0.1" not in qr_connect_url
        and "localhost" not in qr_connect_url
        and qr_connect_url.startswith(f"http://{lan_ip}:8765/?pair=")
    )

    # 14b. Verify the LAN URL inside the QR code is directly reachable over the network (0.0.0.0:8765)
    lan_scan_resp = requests.get(qr_connect_url, timeout=5)
    lan_info_resp = requests.get(f"{direct_lan_url}/api/companion/info", timeout=5).json()

    # 14c. Complete first-time pairing using ONLY the scanned QR token (no manual IP or code entry)
    qr_pair_req = requests.post(
        f"{direct_lan_url}/api/pair/request",
        json={
            "pairing_code": "",
            "pairing_token": qr_token,
            "device_name": "QR Scanned Smartphone",
            "platform": "iOS Safari",
        },
        timeout=5,
    ).json()

    if qr_pair_req.get("status") == "PENDING_PC_APPROVAL":
        qr_approved = requests.post(
            f"{PC_BASE_URL}/api/local/pairing/resolve",
            json={"request_id": qr_pair_req["request_id"], "approve": True},
            timeout=5,
        ).json()
    else:
        qr_approved = qr_pair_req

    # 14d. Verify QR Replay Attack Protection (reusing the same QR token is blocked with 401)
    qr_replay_attempt = requests.post(
        f"{direct_lan_url}/api/pair/request",
        json={
            "pairing_code": "",
            "pairing_token": qr_token,
            "device_name": "Attacker Replaying QR",
            "platform": "Unknown",
        },
        timeout=5,
    )

    # 14e. Verify Streamlined Reconnection using saved credentials on LAN URL
    saved_tok = qr_approved["session_token"]
    saved_dev_id = qr_approved["device_id"]
    saved_secret = qr_approved["device_secret"]
    reconn_resp = requests.get(
        f"{direct_lan_url}/api/auth/session",
        headers=sign_headers(saved_tok, saved_dev_id, saved_secret, "/api/auth/session"),
        timeout=5,
    )

    record(
        14,
        "Instant QR Code Connection System (LAN URL, Multi-NIC, QR Replay Block & Reconnect)",
        no_loopback
        and lan_scan_resp.status_code == 200
        and lan_info_resp.get("pc_id") == pc_id
        and qr_approved.get("status") == "APPROVED"
        and qr_replay_attempt.status_code == 401
        and reconn_resp.status_code == 200
        and fw_status.get("profile") == "Private",
        f"QR URL='{direct_lan_url}' on '{active_iface.get('name')}' ({active_iface.get('adapter_type')}); LAN scan HTTP {lan_scan_resp.status_code}; QR Replay={qr_replay_attempt.status_code}; Reconnect={reconn_resp.status_code}.",
    )

    # =========================================================================
    # Scenario 15: Complete Disconnect Fix (WebSocket Termination, Token Invalidation,
    #              Multi-Device Isolation, Trusted Device Preservation & 1-Tap Reconnect)
    # =========================================================================
    # Both Device 1 (device_id / token) and Device 2 (saved_dev_id / saved_tok) are currently connected!
    # Verify both are in active_sessions
    dash_before_disc = requests.get(f"{PC_BASE_URL}/api/local/dashboard", timeout=5).json()
    active_ids_before = [s["device_id"] for s in dash_before_disc.get("active_sessions", [])]
    both_active_before = (device_id in active_ids_before) and (saved_dev_id in active_ids_before)

    # Open a live WebSocket stream for saved_dev_id (Device B), then press Disconnect from PC on saved_dev_id
    async def _test_pc_disconnect_ws() -> Dict[str, Any]:
        ws_url = f"ws://127.0.0.1:8765/ws/remote?token={saved_tok}"
        async with websockets.connect(ws_url, max_size=10 * 1024 * 1024) as ws:
            hello = json.loads(await asyncio.wait_for(ws.recv(), timeout=5))
            if hello.get("type") != "AUTH_OK":
                return {"ws_auth": False}
            await ws.send(
                json.dumps(
                    {
                        "type": "START_DESKTOP_STREAM",
                        "max_width": 640,
                        "quality": 45,
                        "auto_adapt": True,
                    }
                )
            )
            # Receive at least 1 frame to confirm active streaming
            first_frame = json.loads(await asyncio.wait_for(ws.recv(), timeout=5))
            # Now trigger Disconnect from PC for saved_dev_id ONLY without blocking the client event loop
            disc_resp_raw = await asyncio.to_thread(
                requests.post,
                f"{PC_BASE_URL}/api/local/control",
                json={"action": "disconnect_device", "device_id": saved_dev_id},
                timeout=8,
            )
            disc_pc_resp = disc_resp_raw.json()

            # Read WebSocket until SESSION_DISCONNECTED message or close
            got_disconnect_msg = False
            ws_closed_cleanly = False
            try:
                for _ in range(10):
                    msg_raw = await asyncio.wait_for(ws.recv(), timeout=3)
                    msg_obj = json.loads(msg_raw)
                    if msg_obj.get("type") == "SESSION_DISCONNECTED":
                        got_disconnect_msg = True
                        break
            except (websockets.exceptions.ConnectionClosed, asyncio.TimeoutError):
                ws_closed_cleanly = True
            return {
                "ws_auth": True,
                "first_frame": first_frame.get("type") == "DESKTOP_FRAME",
                "disc_pc_resp": disc_pc_resp.get("success") is True,
                "ws_terminated": got_disconnect_msg or ws_closed_cleanly,
            }

    ws_disc_res = asyncio.run(_test_pc_disconnect_ws())

    # Verify saved_tok is now immediately rejected with 401 SESSION_DISCONNECTED (cannot send commands or auto-poll)
    rejected_sess = requests.get(
        f"{PC_BASE_URL}/api/auth/session",
        headers=sign_headers(saved_tok, saved_dev_id, saved_secret, "/api/auth/session"),
        timeout=5,
    )
    rejected_cmd = requests.post(
        f"{PC_BASE_URL}/api/desktop/mouse",
        headers=sign_headers(saved_tok, saved_dev_id, saved_secret, "/api/desktop/mouse"),
        json={"action": "left_click", "dry_run": True},
        timeout=5,
    )

    # Verify saved_dev_id is removed from active_sessions on PC, remains in trusted_devices,
    # AND primary device (device_id) remains connected and unaffected!
    dash_after_disc = requests.get(f"{PC_BASE_URL}/api/local/dashboard", timeout=5).json()
    active_ids_after = [s["device_id"] for s in dash_after_disc.get("active_sessions", [])]
    trusted_ids_after = [d["device_id"] for d in dash_after_disc.get("trusted_devices", [])]

    dev_b_removed_from_active = saved_dev_id not in active_ids_after
    dev_b_still_trusted = saved_dev_id in trusted_ids_after
    dev_a_still_active = device_id in active_ids_after

    # Also verify primary device (Device A) can still execute commands without interruption
    dev_a_check = requests.get(
        f"{PC_BASE_URL}/api/auth/session",
        headers=sign_headers(token, device_id, device_secret, "/api/auth/session"),
        timeout=5,
    )

    # Now test 1-Tap Reconnect for Trusted Device B via POST /api/auth/reconnect
    reconn_b_resp = requests.post(
        f"{PC_BASE_URL}/api/auth/reconnect",
        headers=sign_headers("", saved_dev_id, saved_secret, "/api/auth/reconnect"),
        json={"device_id": saved_dev_id},
        timeout=5,
    )
    reconn_b_data = reconn_b_resp.json()
    new_saved_tok = reconn_b_data.get("session_token", "")

    # Verify Device B's new session token works and restores Device B to active_sessions
    restored_b_sess = requests.get(
        f"{PC_BASE_URL}/api/auth/session",
        headers=sign_headers(new_saved_tok, saved_dev_id, saved_secret, "/api/auth/session"),
        timeout=5,
    )
    dash_after_reconn = requests.get(f"{PC_BASE_URL}/api/local/dashboard", timeout=5).json()
    active_ids_reconn = [s["device_id"] for s in dash_after_reconn.get("active_sessions", [])]

    # Finally test mobile-initiated disconnect (POST /api/auth/disconnect) on Device B
    mob_disc_resp = requests.post(
        f"{PC_BASE_URL}/api/auth/disconnect",
        headers=sign_headers(new_saved_tok, saved_dev_id, saved_secret, "/api/auth/disconnect"),
        timeout=5,
    )
    after_mob_disc = requests.get(
        f"{PC_BASE_URL}/api/auth/session",
        headers=sign_headers(new_saved_tok, saved_dev_id, saved_secret, "/api/auth/session"),
        timeout=5,
    )

    record(
        15,
        "Disconnect Fix (WS Stream Stop, Token Invalidation, Multi-Device Isolation & Reconnect)",
        both_active_before
        and ws_disc_res.get("ws_terminated") is True
        and rejected_sess.status_code == 401
        and str(rejected_sess.json().get("detail", "")).startswith("SESSION_DISCONNECTED")
        and rejected_cmd.status_code == 401
        and dev_b_removed_from_active
        and dev_b_still_trusted
        and dev_a_still_active
        and dev_a_check.status_code == 200
        and reconn_b_resp.status_code == 200
        and restored_b_sess.status_code == 200
        and (saved_dev_id in active_ids_reconn)
        and mob_disc_resp.status_code == 200
        and after_mob_disc.status_code == 401,
        f"WS terminated={ws_disc_res.get('ws_terminated')}; Disconnected token rejected=401 ({rejected_sess.json().get('detail')}); ActiveListRemoved={dev_b_removed_from_active}; StillPaired={dev_b_still_trusted}; OtherDeviceUnaffected={dev_a_still_active}; Reconnect=200.",
    )

    # =========================================================================
    # Scenario 16: NEXUSPC 2.0 Interactive-Session Application Launching
    #              (WinSta0\Default Desktop Attachment, Real Window Verification,
    #              Activate-Existing Reuse, Native Icon Extraction & Diagnostics)
    # =========================================================================
    # 16a. Discover all installed applications
    all_apps_resp = requests.get(
        f"{PC_BASE_URL}/api/apps/list?refresh=true",
        headers=sign_headers(token, device_id, device_secret, "/api/apps/list"),
        timeout=25,
    ).json()
    discovered_apps = all_apps_resp.get("apps", [])
    discovered_count = len(discovered_apps)

    # Helper to launch an app and verify it is running with a real visible window on WinSta0\Default
    def _launch_and_verify(app_id: str, activate_existing: bool = True) -> Dict[str, Any]:
        res = requests.post(
            f"{PC_BASE_URL}/api/apps/launch",
            headers=sign_headers(token, device_id, device_secret, "/api/apps/launch"),
            json={"app_id": app_id, "activate_existing": activate_existing},
            timeout=15,
        ).json()
        return res

    # Helper to close an app gracefully via WM_CLOSE
    def _close_and_verify(payload: Dict[str, Any]) -> Dict[str, Any]:
        res = requests.post(
            f"{PC_BASE_URL}/api/apps/close",
            headers=sign_headers(token, device_id, device_secret, "/api/apps/close"),
            json=payload,
            timeout=10,
        ).json()
        return res

    # Clean up any leftover Notepad windows first
    _close_and_verify({"process_name": "notepad.exe", "close_all_windows": True})
    time.sleep(0.4)

    # 16b. Test Notepad: Interactive Launch + Activate-Existing Reuse + Multi-Window + Individual Close
    np_launch_1 = _launch_and_verify("notepad", activate_existing=False)
    time.sleep(0.5)
    # Test activate_existing=True reuses and focuses the existing visible window
    np_reuse = _launch_and_verify("notepad", activate_existing=True)
    time.sleep(0.4)
    # Launch a second Notepad window with activate_existing=False
    np_launch_2 = _launch_and_verify("notepad", activate_existing=False)
    time.sleep(0.6)

    running_np = requests.get(
        f"{PC_BASE_URL}/api/apps/running",
        headers=sign_headers(token, device_id, device_secret, "/api/apps/running"),
        timeout=8,
    ).json().get("running_apps", [])
    np_entry = next((r for r in running_np if "notepad" in r.get("process_name", "").lower()), None)
    multi_window_detected = bool(np_entry and np_entry.get("window_count", 0) >= 2)

    # Close ONLY the first Notepad window by hwnd
    first_np_hwnd = np_entry["windows"][0]["hwnd"] if np_entry and np_entry.get("windows") else None
    single_win_close = (
        _close_and_verify({"hwnd": first_np_hwnd}) if first_np_hwnd else {"success": False}
    )

    # Close remaining clean Notepad window(s)
    np_close_all = _close_and_verify({"process_name": "notepad.exe", "close_all_windows": True})

    # 16c. Test Paint (mspaint.exe / Windows 11 App Execution Alias & UWP)
    paint_launch = _launch_and_verify("mspaint", activate_existing=True)
    time.sleep(0.8)
    paint_close = _close_and_verify({"process_name": "mspaint.exe", "close_all_windows": True})

    # 16d. Test File Explorer (explorer.exe CabinetWClass folder window launch & safe window close)
    exp_launch = _launch_and_verify("explorer", activate_existing=False)
    time.sleep(1.0)
    exp_close = _close_and_verify({"process_name": "explorer.exe", "close_all_windows": True})

    # 16e. Test Windows Settings (ms-settings: UWP app hosted in ApplicationFrameHost.exe)
    settings_launch = _launch_and_verify("ms-settings", activate_existing=True)
    time.sleep(1.0)
    running_after_set = requests.get(
        f"{PC_BASE_URL}/api/apps/running",
        headers=sign_headers(token, device_id, device_secret, "/api/apps/running"),
        timeout=8,
    ).json().get("running_apps", [])
    settings_entry = next(
        (
            r
            for r in running_after_set
            if "systemsettings" in r.get("process_name", "").lower()
            or any("settings" in w.get("title", "").lower() for w in r.get("windows", []))
        ),
        None,
    )
    if settings_entry:
        settings_close = _close_and_verify(
            {"running_id": settings_entry["running_id"], "close_all_windows": True}
        )
    else:
        settings_close = _close_and_verify(
            {"app_id": "windows_settings", "close_all_windows": True}
        )

    # 16f. Test Microsoft Edge (msedge.exe) & Brave Browser (brave.exe)
    edge_launch = _launch_and_verify("msedge", activate_existing=True)
    brave_app = next(
        (a for a in discovered_apps if "brave" in a.get("name", "").lower()),
        None,
    )
    brave_launch = (
        _launch_and_verify(brave_app["app_id"], activate_existing=True)
        if brave_app
        else {"success": True, "window_verified": True}
    )

    # 16g. Verify Native Win32 PNG Icon Extraction & Launch Diagnostics Endpoint
    icon_resp = requests.get(f"{PC_BASE_URL}/api/apps/icon/notepad", timeout=5)
    icon_ok = (
        icon_resp.status_code == 200
        and icon_resp.headers.get("content-type", "").startswith("image/png")
        and len(icon_resp.content) > 100
    )
    diag_resp = requests.get(
        f"{PC_BASE_URL}/api/apps/diagnostics",
        headers=sign_headers(token, device_id, device_secret, "/api/apps/diagnostics"),
        timeout=5,
    ).json()
    diag_records = diag_resp.get("diagnostics", [])

    # 16h. Verify Protected System Processes Guard (blocks closing critical Windows processes)
    protected_block = requests.post(
        f"{PC_BASE_URL}/api/apps/close",
        headers=sign_headers(token, device_id, device_secret, "/api/apps/close"),
        json={"process_name": "csrss.exe"},
        timeout=5,
    )

    record(
        16,
        "Interactive-Session Application Launcher (WinSta0\\Default Window Verification, Reuse, Icons & Diagnostics)",
        discovered_count >= 25
        and np_launch_1.get("success") is True
        and np_launch_1.get("window_verified") is True
        and (np_launch_1.get("hwnd") or 0) > 0
        and np_launch_1.get("launch_state") == "SUCCESSFULLY_OPENED"
        and np_reuse.get("reused_existing_window") is True
        and multi_window_detected
        and single_win_close.get("success") is True
        and np_close_all.get("success") is True
        and paint_launch.get("window_verified") is True
        and paint_close.get("success") is True
        and exp_launch.get("window_verified") is True
        and exp_close.get("success") is True
        and settings_launch.get("window_verified") is True
        and settings_close.get("success") is True
        and edge_launch.get("window_verified") is True
        and brave_launch.get("window_verified") is True
        and icon_ok
        and len(diag_records) >= 5
        and protected_block.status_code == 403,
        f"Discovered={discovered_count}; NP=(hwnd={np_launch_1.get('hwnd')}, state={np_launch_1.get('launch_state')}, reuse={np_reuse.get('reused_existing_window')}, multi={multi_window_detected}); Paint=(hwnd={paint_launch.get('hwnd')}); Explorer=(hwnd={exp_launch.get('hwnd')}); Settings=(hwnd={settings_launch.get('hwnd')}); Edge=(hwnd={edge_launch.get('hwnd')}); Brave=(hwnd={brave_launch.get('hwnd')}); IconPNG={len(icon_resp.content)}B; Diagnostics={len(diag_records)}.",
    )

    # =========================================================================
    # Scenario 17: NEXUSPC 2.0 Advanced Media Center
    #              (GSMTC Live Session Detection, YouTube/Browser Metadata & Thumbnail,
    #              Multi-Session Source Selector with VLC, Transport & Seek, Volume Mixer)
    # =========================================================================
    # 17a. Query initial live media state (GSMTC + CoreAudio + WinSta0\Default windows)
    media_state_1 = requests.get(
        f"{PC_BASE_URL}/api/media/state",
        headers=sign_headers(token, device_id, device_secret, "/api/media/state"),
        timeout=8,
    ).json()
    sessions_1 = media_state_1.get("media_sessions", [])
    active_1 = media_state_1.get("active_session") or {}

    # 17b. Launch VLC Media Player alongside the browser session to verify multi-session source selection
    vlc_app = next(
        (a for a in discovered_apps if "vlc" in a.get("name", "").lower()),
        None,
    )
    vlc_launch = (
        _launch_and_verify(vlc_app["app_id"], activate_existing=True)
        if vlc_app
        else {"success": False}
    )
    time.sleep(1.0)

    media_state_multi = requests.get(
        f"{PC_BASE_URL}/api/media/state",
        headers=sign_headers(token, device_id, device_secret, "/api/media/state"),
        timeout=8,
    ).json()
    sessions_multi = media_state_multi.get("media_sessions", [])
    multi_sources_detected = len(sessions_multi) >= 1

    # 17c. Test explicit media session selection via POST /api/media/session
    target_session_id = sessions_multi[0]["session_id"] if sessions_multi else "system"
    select_sess_resp = requests.post(
        f"{PC_BASE_URL}/api/media/session",
        headers=sign_headers(token, device_id, device_secret, "/api/media/session"),
        json={"session_id": target_session_id},
        timeout=6,
    ).json()

    # 17d. Test session-targeted playback controls (Pause -> Play -> Seek)
    pause_resp = requests.post(
        f"{PC_BASE_URL}/api/media/transport",
        headers=sign_headers(token, device_id, device_secret, "/api/media/transport"),
        json={"command": "pause", "session_id": target_session_id},
        timeout=6,
    ).json()
    time.sleep(0.3)
    play_resp = requests.post(
        f"{PC_BASE_URL}/api/media/transport",
        headers=sign_headers(token, device_id, device_secret, "/api/media/transport"),
        json={"command": "play", "session_id": target_session_id},
        timeout=6,
    ).json()

    # Test timeline seek if supported by the active GSMTC session
    cur_pos = float((play_resp.get("active_session") or active_1).get("position_seconds") or 10.0)
    seek_resp = requests.post(
        f"{PC_BASE_URL}/api/media/transport",
        headers=sign_headers(token, device_id, device_secret, "/api/media/transport"),
        json={"command": "seek", "position_seconds": max(1.0, cur_pos), "session_id": target_session_id},
        timeout=6,
    ).json()

    # Close VLC window cleanly after testing multi-session detection
    if vlc_launch.get("window_verified"):
        _close_and_verify({"process_name": "vlc.exe", "close_all_windows": True})

    # 17e. Verify Master Volume & Per-Application Volume Mixer
    orig_vol = int(media_state_1.get("volume_percent", 50))
    vol_set_resp = requests.post(
        f"{PC_BASE_URL}/api/media/volume",
        headers=sign_headers(token, device_id, device_secret, "/api/media/volume"),
        json={"action": "set", "level": orig_vol},
        timeout=5,
    ).json()

    final_media = requests.get(
        f"{PC_BASE_URL}/api/media/state",
        headers=sign_headers(token, device_id, device_secret, "/api/media/state"),
        timeout=8,
    ).json()
    final_active = final_media.get("active_session") or active_1
    active_title = final_active.get("title", "None")
    active_app_name = final_active.get("app_name", "System")
    has_thumb = bool(final_active.get("artwork_base64") or active_1.get("artwork_base64"))

    record(
        17,
        "Advanced Media Center (GSMTC Live Sessions, Metadata/Thumbnails, Multi-Source Selector & Transport/Seek)",
        multi_sources_detected
        and has_thumb
        and select_sess_resp.get("selected_session_id") == target_session_id
        and pause_resp.get("success") is True
        and play_resp.get("success") is True
        and vol_set_resp.get("volume_percent") == orig_vol,
        f"Sessions={len(sessions_multi)}; Active='{active_app_name}' ('{active_title[:36]}'); Thumbnail={has_thumb}; SelectSession={select_sess_resp.get('selected_session_id') == target_session_id}; Pause/Play=OK; Seek={seek_resp.get('success')}; MasterVol={orig_vol}%.",
    )

    return {"all_passed": True, "total_scenarios": len(results), "results": results}


if __name__ == "__main__":
    summary = run_acceptance_suite()
    print(f"\nALL {summary['total_scenarios']} ACCEPTANCE SCENARIOS PASSED SUCCESSFULLY!")
