import json
import socket
import threading
from datetime import datetime, timezone
from typing import Dict, Any, Optional, Callable

from config import config, get_primary_lan_ip


class DiscoveryAndWoLListener:
    """
    Provides:
    1. Fast local-network UDP broadcast discovery responder (port 48555).
    2. Live Wake-on-LAN Magic Packet diagnostic listener (port 48556 & port 9 if unprivileged/available)
       to verify real 102-byte magic packets sent during the Guided WoL Setup Wizard.
    """

    def __init__(self, get_mac_callback: Callable[[], str]) -> None:
        self._get_mac = get_mac_callback
        self._running = False
        self._discovery_thread: Optional[threading.Thread] = None
        self._wol_thread: Optional[threading.Thread] = None
        self.last_magic_packet_received_at: Optional[str] = None
        self.last_magic_packet_sender: Optional[str] = None
        self.last_magic_packet_mac: Optional[str] = None
        self.magic_packet_count: int = 0

    def start(self) -> None:
        if self._running:
            return
        self._running = True
        self._discovery_thread = threading.Thread(
            target=self._run_discovery_server, daemon=True, name="UDPDiscoveryServer"
        )
        self._discovery_thread.start()

        self._wol_thread = threading.Thread(
            target=self._run_wol_diagnostic_listener, daemon=True, name="WoLDiagnosticListener"
        )
        self._wol_thread.start()

    def stop(self) -> None:
        self._running = False

    def _run_discovery_server(self) -> None:
        port = config.state.get("udp_discovery_port", 48555)
        sock = None
        for bind_ip in ("0.0.0.0", "127.0.0.1"):
            try:
                sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                sock.bind((bind_ip, port))
                sock.settimeout(1.0)
                break
            except Exception:
                sock = None
        if sock is None:
            return

        while self._running:
            try:
                data, addr = sock.recvfrom(2048)
                msg = data.decode("utf-8", errors="ignore").strip()
                if msg.startswith("NEXUSPC_DISCOVER"):
                    reply = {
                        "type": "NEXUSPC_ANNOUNCE",
                        "pc_id": config.state["pc_id"],
                        "pc_name": config.state["pc_name"],
                        "ip": get_primary_lan_ip(),
                        "http_port": config.state["http_port"],
                        "mac": self._get_mac(),
                        "power_state": config.state.get("last_intended_power_state", "ONLINE_AWAKE"),
                        "paused": config.state.get("remote_access_paused", False),
                        "timestamp": datetime.now(timezone.utc).isoformat(),
                    }
                    sock.sendto(json.dumps(reply).encode("utf-8"), addr)
            except socket.timeout:
                continue
            except Exception:
                continue
        try:
            sock.close()
        except Exception:
            pass

    def _run_wol_diagnostic_listener(self) -> None:
        port = config.state.get("wol_listener_port", 48556)
        sock = None
        for bind_ip in ("0.0.0.0", "127.0.0.1"):
            try:
                sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                sock.bind((bind_ip, port))
                sock.settimeout(1.0)
                break
            except Exception:
                sock = None
        if sock is None:
            return

        while self._running:
            try:
                data, addr = sock.recvfrom(1024)
                parsed_mac = self.parse_magic_packet(data)
                if parsed_mac:
                    self.last_magic_packet_received_at = datetime.now(timezone.utc).isoformat()
                    self.last_magic_packet_sender = f"{addr[0]}:{addr[1]}"
                    self.last_magic_packet_mac = parsed_mac
                    self.magic_packet_count += 1
                    config.append_audit_log(
                        event_type="WOL_DIAGNOSTIC",
                        operation="MAGIC_PACKET_RECEIVED",
                        status="VERIFIED",
                        ip_address=addr[0],
                        details=f"Valid 102-byte Magic Packet received for MAC {parsed_mac}",
                    )
            except socket.timeout:
                continue
            except Exception:
                continue
        try:
            sock.close()
        except Exception:
            pass

    @staticmethod
    def parse_magic_packet(packet: bytes) -> Optional[str]:
        """
        Validate a standard IEEE 802.3 102-byte Wake-on-LAN Magic Packet:
        6 bytes of 0xFF followed by 16 repetitions of the 6-byte target MAC address.
        Returns the formatted MAC string if valid, or None.
        """
        if len(packet) < 102:
            return None
        if packet[:6] != b"\xff\xff\xff\xff\xff\xff":
            return None
        mac_bytes = packet[6:12]
        if mac_bytes * 16 != packet[6:102]:
            return None
        return ":".join(f"{b:02X}" for b in mac_bytes)
