import io
import time
import hmac
import json
import uuid
import base64
import hashlib
import secrets
import threading
from datetime import datetime, timezone
from typing import Dict, Any, Optional, Tuple

import qrcode
from jose import jwt, JWTError
from cryptography.fernet import Fernet
from fastapi import Request, HTTPException, status

from config import config, get_primary_lan_ip
from network_qr import network_manager

DEFAULT_PAIRING_TTL_SECONDS = 300
SESSION_TTL_SECONDS = 30 * 24 * 3600  # 30 days
REPLAY_WINDOW_SECONDS = 60


class SecurityManager:
    """
    Handles Instant QR URL pairing, PC user approval workflow, JWT session tokens,
    HMAC-SHA256 request signing, replay protection (nonces + timestamps + consumed QR tokens),
    rate limiting, and device permission enforcement.
    """

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self.active_pairing: Optional[Dict[str, Any]] = None
        self.pending_approvals: Dict[str, Dict[str, Any]] = {}
        self.seen_nonces: Dict[str, float] = {}
        self.consumed_qr_tokens: Dict[str, float] = {}
        self.invalidated_session_tokens: Dict[str, float] = {}
        self.rate_buckets: Dict[str, list] = {}
        key_digest = hashlib.sha256(config.state["jwt_secret"].encode("utf-8")).digest()
        self.fernet = Fernet(base64.urlsafe_b64encode(key_digest))

    def _cleanup_expired(self) -> None:
        now = time.time()
        with self._lock:
            expired_nonces = [
                n for n, ts in self.seen_nonces.items() if now - ts > REPLAY_WINDOW_SECONDS * 2
            ]
            for n in expired_nonces:
                self.seen_nonces.pop(n, None)

            expired_qr = [
                t for t, ts in self.consumed_qr_tokens.items() if now - ts > 3600
            ]
            for t in expired_qr:
                self.consumed_qr_tokens.pop(t, None)

            expired_inv = [
                h for h, ts in self.invalidated_session_tokens.items() if now - ts > 86400
            ]
            for h in expired_inv:
                self.invalidated_session_tokens.pop(h, None)

            expired_req = [
                rid
                for rid, req in self.pending_approvals.items()
                if now > req.get("expires_at", 0) and req.get("status") == "PENDING"
            ]
            for rid in expired_req:
                self.pending_approvals[rid]["status"] = "EXPIRED"

    def check_rate_limit(self, key: str, max_requests: int = 240, window_sec: int = 60) -> None:
        """Enforce sliding-window rate limit."""
        now = time.time()
        with self._lock:
            bucket = self.rate_buckets.setdefault(key, [])
            bucket[:] = [ts for ts in bucket if now - ts < window_sec]
            if len(bucket) >= max_requests:
                config.append_audit_log(
                    event_type="SECURITY_ALERT",
                    operation="RATE_LIMIT_EXCEEDED",
                    status="BLOCKED",
                    ip_address=key,
                    details=f"Rate limit exceeded ({max_requests}/{window_sec}s)",
                )
                raise HTTPException(
                    status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                    detail="Rate limit exceeded. Please wait before retrying.",
                )
            bucket.append(now)

    def generate_pairing_session(
        self, mac_address: str = "", reason: str = "manual_or_startup"
    ) -> Dict[str, Any]:
        """
        Generate an Instant QR Code Connection session.
        The QR code encodes the PC's reachable LAN URL:
          http://<LAN_IP>:<PORT>/?pair=<TEMPORARY_TOKEN>&code=<6_DIGIT_CODE>&pc_id=<PC_ID>
        Never uses 127.0.0.1 or localhost, and never embeds permanent credentials.
        """
        with self._lock:
            now = time.time()
            ttl_cfg = int(config.state.get("pairing_ttl_seconds", DEFAULT_PAIRING_TTL_SECONDS))
            ttl_cfg = max(60, min(ttl_cfg, 1800))

            net_info = network_manager.get_selected_interface()
            active_iface = net_info["active_interface"]
            lan_ip = active_iface["ipv4"]
            if not lan_ip or lan_ip in ("127.0.0.1", "localhost"):
                lan_ip = get_primary_lan_ip()
                if lan_ip in ("127.0.0.1", "localhost"):
                    lan_ip = "192.168.1.100"

            port = int(config.state.get("http_port", 8765))
            effective_mac = mac_address or active_iface.get("mac_address", "")

            pairing_code = f"{secrets.randbelow(900000) + 100000}"
            pairing_token = secrets.token_urlsafe(18)
            expires_at = now + ttl_cfg

            direct_lan_url = f"http://{lan_ip}:{port}"
            qr_connect_url = (
                f"{direct_lan_url}/?pair={pairing_token}"
                f"&code={pairing_code}"
                f"&pc_id={config.state['pc_id']}"
            )

            qr_payload = {
                "v": 2,
                "url": qr_connect_url,
                "direct_url": direct_lan_url,
                "pc_id": config.state["pc_id"],
                "pc_name": config.state["pc_name"],
                "ip": lan_ip,
                "port": port,
                "mac": effective_mac,
                "interface_name": active_iface["name"],
                "interface_type": active_iface["adapter_type"],
                "code": pairing_code,
                "token": pairing_token,
                "relay_url": config.state.get("relay_config", {}).get("relay_http_url", ""),
                "exp": int(expires_at),
            }

            # Encode the direct clickable HTTP URL into the QR code so native smartphone cameras open the browser immediately
            qr = qrcode.QRCode(
                version=None,
                error_correction=qrcode.constants.ERROR_CORRECT_M,
                box_size=10,
                border=2,
            )
            qr.add_data(qr_connect_url)
            qr.make(fit=True)
            img = qr.make_image(fill_color="#60A5FA", back_color="#0B0D13")
            buf = io.BytesIO()
            img.save(buf, format="PNG")
            qr_base64 = "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode("ascii")

            self.active_pairing = {
                "pairing_code": pairing_code,
                "pairing_token": pairing_token,
                "qr_connect_url": qr_connect_url,
                "direct_lan_url": direct_lan_url,
                "lan_ip": lan_ip,
                "http_port": port,
                "active_interface": active_iface,
                "available_interfaces": net_info["available_interfaces"],
                "multiple_adapters_detected": net_info["multiple_adapters_detected"],
                "created_at": now,
                "expires_at": expires_at,
                "qr_payload": qr_payload,
                "qr_image_base64": qr_base64,
            }
            config.append_audit_log(
                event_type="PAIRING",
                operation="GENERATE_QR_CODE",
                status="SUCCESS",
                details=f"Generated QR URL {direct_lan_url} on {active_iface['name']} ({reason})",
            )
            return self._format_pairing_response(now)

    def _format_pairing_response(self, now: Optional[float] = None) -> Dict[str, Any]:
        now = now or time.time()
        ap = self.active_pairing
        if not ap:
            return {}
        return {
            "pairing_code": ap["pairing_code"],
            "pairing_token": ap["pairing_token"],
            "qr_connect_url": ap["qr_connect_url"],
            "direct_lan_url": ap["direct_lan_url"],
            "lan_ip": ap["lan_ip"],
            "http_port": ap["http_port"],
            "active_interface": ap["active_interface"],
            "available_interfaces": ap["available_interfaces"],
            "multiple_adapters_detected": ap["multiple_adapters_detected"],
            "expires_at": int(ap["expires_at"]),
            "ttl_seconds": max(0, int(ap["expires_at"] - now)),
            "qr_payload": ap["qr_payload"],
            "qr_image_base64": ap["qr_image_base64"],
        }

    def get_or_create_pairing_session(self, mac_address: str = "") -> Dict[str, Any]:
        """
        Return the current valid QR pairing session, or automatically regenerate if:
        1. No session exists or it expires within 10 seconds, OR
        2. The PC's active LAN IPv4 address or preferred network adapter changed!
        """
        with self._lock:
            now = time.time()
            net_info = network_manager.get_selected_interface()
            current_ip = net_info["active_interface"]["ipv4"]

            if self.active_pairing:
                ip_changed = (
                    current_ip
                    and current_ip not in ("127.0.0.1", "localhost")
                    and self.active_pairing.get("lan_ip") != current_ip
                )
                if ip_changed:
                    return self.generate_pairing_session(
                        mac_address=mac_address,
                        reason=f"ip_changed_{self.active_pairing.get('lan_ip')}_to_{current_ip}",
                    )
                if self.active_pairing["expires_at"] - now > 10:
                    # Keep available_interfaces fresh
                    self.active_pairing["active_interface"] = net_info["active_interface"]
                    self.active_pairing["available_interfaces"] = net_info["available_interfaces"]
                    self.active_pairing["multiple_adapters_detected"] = net_info[
                        "multiple_adapters_detected"
                    ]
                    return self._format_pairing_response(now)

            return self.generate_pairing_session(mac_address=mac_address, reason="auto_refresh")

    def submit_pairing_request(
        self,
        pairing_code: str,
        device_name: str,
        platform: str,
        client_ip: str,
        pairing_token: Optional[str] = None,
        auto_approve_override: bool = False,
    ) -> Dict[str, Any]:
        """Step 2 & 3: Mobile submits QR pairing token or 6-digit code; verifies and queues for PC approval."""
        self.check_rate_limit(f"pair:{client_ip}", max_requests=15, window_sec=60)
        self._cleanup_expired()

        with self._lock:
            now = time.time()

            # Check if this QR token was already consumed (prevent QR replay attacks!)
            if pairing_token and pairing_token in self.consumed_qr_tokens:
                config.append_audit_log(
                    event_type="SECURITY_ALERT",
                    operation="QR_REPLAY_BLOCKED",
                    status="BLOCKED",
                    device_name=device_name,
                    ip_address=client_ip,
                    details="Attempted to reuse an already-consumed QR pairing token",
                )
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail="This QR pairing token has already been used (QR Replay Protection). Please scan the new QR code on your PC.",
                )

            if not self.active_pairing or now > self.active_pairing["expires_at"]:
                config.append_audit_log(
                    event_type="PAIRING",
                    operation="PAIR_REQUEST",
                    status="FAILED_EXPIRED",
                    device_name=device_name,
                    ip_address=client_ip,
                    details="No active or non-expired pairing code",
                )
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Pairing QR code has expired. A fresh QR code has been generated on the PC.",
                )

            code_match = bool(
                pairing_code
                and hmac.compare_digest(
                    str(pairing_code).strip(), str(self.active_pairing["pairing_code"])
                )
            )
            token_match = bool(
                pairing_token
                and hmac.compare_digest(
                    str(pairing_token).strip(), str(self.active_pairing["pairing_token"])
                )
            )

            if not (code_match or token_match):
                config.append_audit_log(
                    event_type="PAIRING",
                    operation="PAIR_REQUEST",
                    status="FAILED_INVALID_CODE",
                    device_name=device_name,
                    ip_address=client_ip,
                    details="Invalid pairing code or QR token submitted",
                )
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail="Invalid or outdated QR pairing code. Please scan the current QR code displayed on your PC.",
                )

            request_id = str(uuid.uuid4())
            verification_pin = f"{secrets.randbelow(9000) + 1000}"
            used_token_val = self.active_pairing["pairing_token"]
            req_record = {
                "request_id": request_id,
                "device_name": device_name or "Smartphone Remote",
                "platform": platform or "Mobile",
                "ip_address": client_ip,
                "verification_pin": verification_pin,
                "pairing_token_used": used_token_val,
                "created_at": now,
                "expires_at": now + 180,
                "status": "PENDING",
                "credentials": None,
            }
            self.pending_approvals[request_id] = req_record

            require_pc_approval = config.state.get("require_pc_approval_on_pair", True)
            if not require_pc_approval or auto_approve_override:
                return self.resolve_pairing_request(request_id, approve=True)

            config.append_audit_log(
                event_type="PAIRING",
                operation="PAIR_AWAITING_PC_APPROVAL",
                status="PENDING",
                device_name=device_name,
                ip_address=client_ip,
                details=f"Request {request_id[:8]} (PIN {verification_pin}) awaiting approval on PC",
            )
            return {
                "status": "PENDING_PC_APPROVAL",
                "request_id": request_id,
                "verification_pin": verification_pin,
                "pc_id": config.state["pc_id"],
                "pc_name": config.state["pc_name"],
                "lan_ip": self.active_pairing["lan_ip"],
                "http_port": self.active_pairing["http_port"],
                "message": "Please approve the pairing request on your PC (System Tray or PC Companion QR Section).",
            }

    def resolve_pairing_request(
        self,
        request_id: str,
        approve: bool,
        custom_permissions: Optional[Dict[str, bool]] = None,
    ) -> Dict[str, Any]:
        """Step 4, 5 & 6: User approves or rejects the pairing request on the PC."""
        with self._lock:
            req = self.pending_approvals.get(request_id)
            if not req:
                raise HTTPException(status_code=404, detail="Pairing request not found.")
            if req["status"] not in ("PENDING", "APPROVED"):
                raise HTTPException(
                    status_code=400, detail=f"Request is already {req['status']}."
                )

            used_tok = req.get("pairing_token_used")
            if used_tok:
                self.consumed_qr_tokens[used_tok] = time.time()

            if not approve:
                req["status"] = "REJECTED"
                # Rotate QR code after rejection
                self.generate_pairing_session(reason="rotated_after_rejection")
                config.append_audit_log(
                    event_type="PAIRING",
                    operation="PAIR_REJECTED_ON_PC",
                    status="REJECTED",
                    device_name=req["device_name"],
                    ip_address=req["ip_address"],
                    details="User rejected pairing request on PC",
                )
                return {"status": "REJECTED", "request_id": request_id}

            if req["status"] == "APPROVED" and req["credentials"]:
                return req["credentials"]

            device_id = str(uuid.uuid4())
            device_secret = secrets.token_hex(32)
            now_iso = datetime.now(timezone.utc).isoformat()
            exp_ts = int(time.time()) + SESSION_TTL_SECONDS

            default_permissions = {
                "power_control": True,
                "remote_desktop": True,
                "input_control": True,
                "app_launcher": True,
                "media_control": True,
                "system_monitor": True,
                "file_transfer": True,
            }
            if custom_permissions:
                default_permissions.update(custom_permissions)

            token_payload = {
                "sub": device_id,
                "name": req["device_name"],
                "pc_id": config.state["pc_id"],
                "iat": int(time.time()),
                "exp": exp_ts,
                "jti": secrets.token_hex(8),
            }
            session_token = jwt.encode(
                token_payload, config.state["jwt_secret"], algorithm="HS256"
            )
            token_hash = hashlib.sha256(session_token.encode("utf-8")).hexdigest()

            device_record = {
                "device_id": device_id,
                "device_name": req["device_name"],
                "platform": req["platform"],
                "ip_address": req["ip_address"],
                "paired_at": now_iso,
                "last_seen": now_iso,
                "session_started_at": now_iso,
                "session_active": True,
                "device_secret": device_secret,
                "token_hash": token_hash,
                "expires_at": exp_ts,
                "permissions": default_permissions,
            }
            config.trusted_devices[device_id] = device_record
            config.save_devices()

            net_info = network_manager.get_selected_interface()
            active_iface = net_info["active_interface"]
            lan_ip = active_iface["ipv4"]

            # Rotate the one-time QR pairing code so the consumed QR cannot be replayed
            self.generate_pairing_session(reason="rotated_after_successful_pair")

            credentials = {
                "status": "APPROVED",
                "request_id": request_id,
                "device_id": device_id,
                "device_name": req["device_name"],
                "session_token": session_token,
                "device_secret": device_secret,
                "expires_at": exp_ts,
                "pc_info": {
                    "pc_id": config.state["pc_id"],
                    "pc_name": config.state["pc_name"],
                    "lan_ip": lan_ip,
                    "http_port": config.state["http_port"],
                    "mac_address": active_iface.get("mac_address", ""),
                    "interface_name": active_iface.get("name", ""),
                    "relay_url": config.state.get("relay_config", {}).get("relay_http_url", ""),
                },
                "permissions": default_permissions,
            }
            req["status"] = "APPROVED"
            req["credentials"] = credentials

            config.append_audit_log(
                event_type="PAIRING",
                operation="DEVICE_PAIRED",
                status="SUCCESS",
                device_id=device_id,
                device_name=req["device_name"],
                ip_address=req["ip_address"],
                details=f"Paired trusted device ({req['platform']}) via Instant QR",
            )
            return credentials

    def get_pairing_request_status(self, request_id: str) -> Dict[str, Any]:
        self._cleanup_expired()
        with self._lock:
            req = self.pending_approvals.get(request_id)
            if not req:
                raise HTTPException(status_code=404, detail="Pairing request not found.")
            if req["status"] == "APPROVED" and req["credentials"]:
                return req["credentials"]
            return {
                "status": req["status"],
                "request_id": request_id,
                "device_name": req["device_name"],
                "verification_pin": req["verification_pin"],
            }

    def list_pending_approvals(self) -> list:
        self._cleanup_expired()
        with self._lock:
            return [
                {
                    "request_id": r["request_id"],
                    "device_name": r["device_name"],
                    "platform": r["platform"],
                    "ip_address": r["ip_address"],
                    "verification_pin": r["verification_pin"],
                    "created_at": r["created_at"],
                    "status": r["status"],
                }
                for r in self.pending_approvals.values()
                if r["status"] == "PENDING"
            ]

    def verify_replay_and_signature(
        self,
        device_record: Dict[str, Any],
        timestamp_str: Optional[str],
        nonce: Optional[str],
        signature: Optional[str],
        action_context: str = "",
        require_signature: bool = False,
    ) -> None:
        self._cleanup_expired()
        now = time.time()

        if timestamp_str is not None or nonce is not None or require_signature:
            if not timestamp_str or not nonce:
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail="Missing X-Timestamp or X-Nonce security headers.",
                )
            try:
                req_ts = float(timestamp_str)
            except ValueError:
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail="Invalid X-Timestamp header format.",
                )

            if abs(now - req_ts) > REPLAY_WINDOW_SECONDS:
                config.append_audit_log(
                    event_type="SECURITY_ALERT",
                    operation="REPLAY_TIMESTAMP_SKEW",
                    status="BLOCKED",
                    device_id=device_record["device_id"],
                    device_name=device_record["device_name"],
                    details=f"Timestamp outside {REPLAY_WINDOW_SECONDS}s window",
                )
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail="Request timestamp expired or skewed (Replay protection).",
                )

            nonce_key = f"{device_record['device_id']}:{nonce}"
            with self._lock:
                if nonce_key in self.seen_nonces:
                    config.append_audit_log(
                        event_type="SECURITY_ALERT",
                        operation="REPLAY_NONCE_REUSED",
                        status="BLOCKED",
                        device_id=device_record["device_id"],
                        device_name=device_record["device_name"],
                        details=f"Duplicate nonce rejected: {nonce[:16]}",
                    )
                    raise HTTPException(
                        status_code=status.HTTP_401_UNAUTHORIZED,
                        detail="Replay attack detected: Nonce has already been used.",
                    )
                self.seen_nonces[nonce_key] = now

            if signature or require_signature:
                if not signature:
                    raise HTTPException(
                        status_code=status.HTTP_401_UNAUTHORIZED,
                        detail="Missing X-Signature HMAC header.",
                    )
                msg = f"{timestamp_str}:{nonce}:{action_context}".encode("utf-8")
                expected_sig = hmac.new(
                    device_record["device_secret"].encode("utf-8"),
                    msg,
                    hashlib.sha256,
                ).hexdigest()
                if not hmac.compare_digest(expected_sig, signature):
                    config.append_audit_log(
                        event_type="SECURITY_ALERT",
                        operation="INVALID_HMAC_SIGNATURE",
                        status="BLOCKED",
                        device_id=device_record["device_id"],
                        device_name=device_record["device_name"],
                        details="HMAC-SHA256 signature verification failed",
                    )
                    raise HTTPException(
                        status_code=status.HTTP_401_UNAUTHORIZED,
                        detail="Invalid cryptographic request signature.",
                    )

    def authenticate_token(
        self,
        token: str,
        required_permission: Optional[str] = None,
        client_ip: str = "127.0.0.1",
        timestamp_str: Optional[str] = None,
        nonce: Optional[str] = None,
        signature: Optional[str] = None,
        action_context: str = "",
    ) -> Dict[str, Any]:
        self.check_rate_limit(f"api:{client_ip}", max_requests=2400, window_sec=60)

        if config.state.get("remote_access_paused", False):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Remote access is currently paused by the PC user.",
            )

        if not token:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Authentication token required.",
            )

        try:
            payload = jwt.decode(
                token, config.state["jwt_secret"], algorithms=["HS256"]
            )
        except JWTError as e:
            config.append_audit_log(
                event_type="AUTH",
                operation="TOKEN_VERIFY",
                status="FAILED_JWT",
                ip_address=client_ip,
                details=str(e),
            )
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid or expired session token.",
            )

        device_id = payload.get("sub")
        with self._lock:
            device = config.trusted_devices.get(device_id)
            if not device:
                config.append_audit_log(
                    event_type="AUTH",
                    operation="DEVICE_LOOKUP",
                    status="REVOKED_OR_UNKNOWN",
                    device_id=device_id,
                    ip_address=client_ip,
                    details="Attempted access from revoked or unpaired device",
                )
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail="DEVICE_REVOKED: Device access has been revoked or forgotten on the PC.",
                )

            token_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()
            if (
                token_hash in self.invalidated_session_tokens
                or not device.get("session_active", True)
                or not device.get("token_hash")
            ):
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail="SESSION_DISCONNECTED: Active session was terminated. Tap Reconnect to start a new session.",
                )

            if not hmac.compare_digest(device.get("token_hash", ""), token_hash):
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail="SESSION_DISCONNECTED: Session token has been superseded or disconnected.",
                )

            self.verify_replay_and_signature(
                device_record=device,
                timestamp_str=timestamp_str,
                nonce=nonce,
                signature=signature,
                action_context=action_context,
            )

            if required_permission:
                perms = device.get("permissions", {})
                if not perms.get(required_permission, False):
                    config.append_audit_log(
                        event_type="PERMISSION_DENIED",
                        operation=required_permission,
                        status="FORBIDDEN",
                        device_id=device_id,
                        device_name=device["device_name"],
                        ip_address=client_ip,
                        details=f"Missing permission: {required_permission}",
                    )
                    raise HTTPException(
                        status_code=status.HTTP_403_FORBIDDEN,
                        detail=f"Device does not have '{required_permission}' permission on this PC.",
                    )

            device["last_seen"] = datetime.now(timezone.utc).isoformat()
            device["ip_address"] = client_ip
            return device

    def authenticate_request(
        self, request: Request, required_permission: Optional[str] = None
    ) -> Dict[str, Any]:
        auth_header = request.headers.get("Authorization", "")
        token = ""
        if auth_header.startswith("Bearer "):
            token = auth_header[7:].strip()
        elif "token" in request.query_params:
            token = request.query_params["token"]

        client_ip = request.client.host if request.client else "127.0.0.1"
        timestamp_str = request.headers.get("X-Timestamp")
        nonce = request.headers.get("X-Nonce")
        signature = request.headers.get("X-Signature")
        action_context = request.url.path

        return self.authenticate_token(
            token=token,
            required_permission=required_permission,
            client_ip=client_ip,
            timestamp_str=timestamp_str,
            nonce=nonce,
            signature=signature,
            action_context=action_context,
        )

    def disconnect_device_session(
        self, device_id: str, reason: str = "Session disconnected by user"
    ) -> bool:
        """
        Terminate the active session for a specific device and invalidate its current session_token,
        while preserving the trusted pairing (device_id + device_secret) for future Reconnect.
        """
        with self._lock:
            dev = config.trusted_devices.get(device_id)
            if not dev:
                return False
            old_hash = dev.get("token_hash", "")
            if old_hash:
                self.invalidated_session_tokens[old_hash] = time.time()
            dev["token_hash"] = ""
            dev["session_active"] = False
            dev["last_disconnected_at"] = datetime.now(timezone.utc).isoformat()
            config.save_devices()
            config.append_audit_log(
                event_type="SESSION",
                operation="DISCONNECT_SESSION",
                status="DISCONNECTED",
                device_id=device_id,
                device_name=dev.get("device_name"),
                details=reason,
            )
            return True

    def disconnect_all_sessions(
        self, reason: str = "All active sessions disconnected from PC"
    ) -> list:
        """
        Invalidate active sessions for all currently connected devices without deleting their trusted pairings.
        """
        disconnected_ids = []
        with self._lock:
            for did, dev in config.trusted_devices.items():
                if dev.get("session_active", True) and dev.get("token_hash"):
                    old_hash = dev.get("token_hash", "")
                    if old_hash:
                        self.invalidated_session_tokens[old_hash] = time.time()
                    dev["token_hash"] = ""
                    dev["session_active"] = False
                    dev["last_disconnected_at"] = datetime.now(timezone.utc).isoformat()
                    disconnected_ids.append(did)
            if disconnected_ids:
                config.save_devices()
        return disconnected_ids

    def reconnect_trusted_device(
        self,
        device_id: str,
        timestamp_str: Optional[str],
        nonce: Optional[str],
        signature: Optional[str],
        client_ip: str = "127.0.0.1",
    ) -> Dict[str, Any]:
        """
        Establish a fresh authenticated session for a previously paired & trusted device
        using its long-term HMAC-SHA256 device_secret without requiring QR re-pairing.
        """
        self.check_rate_limit(f"reconnect:{client_ip}", max_requests=30, window_sec=60)
        if config.state.get("remote_access_paused", False):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Remote access is currently paused by the PC user.",
            )

        with self._lock:
            device = config.trusted_devices.get(device_id)
            if not device:
                config.append_audit_log(
                    event_type="AUTH",
                    operation="RECONNECT_ATTEMPT",
                    status="REVOKED_OR_UNKNOWN",
                    device_id=device_id,
                    ip_address=client_ip,
                    details="Reconnect rejected: device is not paired or was revoked",
                )
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail="DEVICE_REVOKED: Device is no longer paired with this PC. Please scan the QR code to pair.",
                )

            # Verify cryptographic HMAC signature proving possession of device_secret
            self.verify_replay_and_signature(
                device_record=device,
                timestamp_str=timestamp_str,
                nonce=nonce,
                signature=signature,
                action_context="/api/auth/reconnect",
                require_signature=True,
            )

            now_ts = int(time.time())
            exp_ts = now_ts + SESSION_TTL_SECONDS
            now_iso = datetime.now(timezone.utc).isoformat()

            old_hash = device.get("token_hash", "")
            if old_hash:
                self.invalidated_session_tokens[old_hash] = time.time()

            token_payload = {
                "sub": device_id,
                "name": device["device_name"],
                "pc_id": config.state["pc_id"],
                "iat": now_ts,
                "exp": exp_ts,
                "jti": secrets.token_hex(8),
            }
            new_session_token = jwt.encode(
                token_payload, config.state["jwt_secret"], algorithm="HS256"
            )
            new_token_hash = hashlib.sha256(new_session_token.encode("utf-8")).hexdigest()

            device["token_hash"] = new_token_hash
            device["session_active"] = True
            device["session_started_at"] = now_iso
            device["last_seen"] = now_iso
            device["ip_address"] = client_ip
            device["expires_at"] = exp_ts
            config.save_devices()

            config.append_audit_log(
                event_type="SESSION",
                operation="RECONNECT_SESSION",
                status="SUCCESS",
                device_id=device_id,
                device_name=device["device_name"],
                ip_address=client_ip,
                details="Trusted device reconnected and issued fresh session token",
            )
            return {
                "device": device,
                "session_token": new_session_token,
                "expires_at": exp_ts,
                "session_started_at": now_iso,
            }

    def revoke_device(self, device_id: str) -> bool:
        with self._lock:
            dev = config.trusted_devices.pop(device_id, None)
            if not dev:
                return False
            old_hash = dev.get("token_hash", "")
            if old_hash:
                self.invalidated_session_tokens[old_hash] = time.time()
            config.save_devices()
            config.append_audit_log(
                event_type="SECURITY",
                operation="REVOKE_DEVICE",
                status="SUCCESS",
                device_id=device_id,
                device_name=dev.get("device_name"),
                details="Device access revoked by user",
            )
            return True

    def update_device_permissions(
        self, device_id: str, permissions: Dict[str, bool]
    ) -> Optional[Dict[str, Any]]:
        with self._lock:
            dev = config.trusted_devices.get(device_id)
            if not dev:
                return None
            dev["permissions"].update(permissions)
            config.save_devices()
            config.append_audit_log(
                event_type="SECURITY",
                operation="UPDATE_PERMISSIONS",
                status="SUCCESS",
                device_id=device_id,
                device_name=dev.get("device_name"),
                details=json.dumps(permissions),
            )
            return dev

    def issue_local_host_session(self) -> Dict[str, Any]:
        """
        Issue or refresh an authenticated session strictly for the local Windows host console
        (127.0.0.1 / ::1). Allows local PC Companion browser sessions to use File Upload,
        Application Library, and System Telemetry directly with full cryptographic signing.
        """
        with self._lock:
            device_id = "local_host_console"
            existing = config.trusted_devices.get(device_id)
            device_secret = (
                existing["device_secret"] if existing and existing.get("device_secret") else secrets.token_hex(32)
            )
            now_ts = int(time.time())
            exp_ts = now_ts + SESSION_TTL_SECONDS
            now_iso = datetime.now(timezone.utc).isoformat()

            default_permissions = {
                "power_control": True,
                "remote_desktop": True,
                "input_control": True,
                "app_launcher": True,
                "media_control": True,
                "system_monitor": True,
                "file_transfer": True,
            }
            perms = existing.get("permissions", default_permissions) if existing else default_permissions

            token_payload = {
                "sub": device_id,
                "name": "PC Local Console",
                "pc_id": config.state["pc_id"],
                "iat": now_ts,
                "exp": exp_ts,
                "jti": secrets.token_hex(8),
            }
            session_token = jwt.encode(
                token_payload, config.state["jwt_secret"], algorithm="HS256"
            )
            token_hash = hashlib.sha256(session_token.encode("utf-8")).hexdigest()

            device_record = {
                "device_id": device_id,
                "device_name": "PC Local Console",
                "platform": "Windows Local Host",
                "ip_address": "127.0.0.1",
                "paired_at": existing["paired_at"] if existing and existing.get("paired_at") else now_iso,
                "last_seen": now_iso,
                "session_started_at": now_iso,
                "session_active": True,
                "device_secret": device_secret,
                "token_hash": token_hash,
                "expires_at": exp_ts,
                "permissions": perms,
            }
            config.trusted_devices[device_id] = device_record
            config.save_devices()

            net_info = network_manager.get_selected_interface()
            active_iface = net_info["active_interface"]
            lan_ip = active_iface["ipv4"]

            return {
                "status": "APPROVED",
                "device_id": device_id,
                "device_name": "PC Local Console",
                "session_token": session_token,
                "device_secret": device_secret,
                "expires_at": exp_ts,
                "pc_info": {
                    "pc_id": config.state["pc_id"],
                    "pc_name": config.state["pc_name"],
                    "lan_ip": lan_ip,
                    "http_port": config.state["http_port"],
                    "mac_address": active_iface.get("mac_address", ""),
                    "interface_name": active_iface.get("name", ""),
                    "relay_url": config.state.get("relay_config", {}).get("relay_http_url", ""),
                },
                "permissions": perms,
            }

    def encrypt_envelope(self, payload: Dict[str, Any]) -> str:
        raw = json.dumps(payload).encode("utf-8")
        return self.fernet.encrypt(raw).decode("ascii")

    def decrypt_envelope(self, token_str: str) -> Dict[str, Any]:
        raw = self.fernet.decrypt(token_str.encode("ascii"), ttl=120)
        return json.loads(raw.decode("utf-8"))


security = SecurityManager()
