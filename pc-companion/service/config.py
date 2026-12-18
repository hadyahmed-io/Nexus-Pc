import os
import json
import uuid
import secrets
import socket
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, Any, List, Optional

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
DEFAULT_SHARED_DIR = BASE_DIR / "shared_files"

DATA_DIR.mkdir(parents=True, exist_ok=True)
DEFAULT_SHARED_DIR.mkdir(parents=True, exist_ok=True)

WELCOME_FILE = DEFAULT_SHARED_DIR / "NexusPC_Shared_Readme.txt"
if not WELCOME_FILE.exists():
    WELCOME_FILE.write_text(
        "Welcome to NexusPC Shared Folder!\n"
        "=================================\n"
        "This folder is explicitly shared for secure file transfers between your smartphone and PC.\n"
        "Only folders explicitly listed in the Shared Folders configuration are accessible remotely.\n",
        encoding="utf-8",
    )

STATE_FILE = DATA_DIR / "companion_state.json"
DEVICES_FILE = DATA_DIR / "trusted_devices.json"
AUDIT_LOG_FILE = DATA_DIR / "security_audit.jsonl"


def get_primary_lan_ip() -> str:
    """Discover the primary local network IPv4 address of this PC."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.settimeout(0.5)
            s.connect(("8.8.8.8", 80))
            return s.getsockname()[0]
    except Exception:
        try:
            return socket.gethostbyname(socket.gethostname())
        except Exception:
            return "127.0.0.1"


class CompanionConfig:
    """Thread-safe configuration and state store for the Windows PC Companion."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self.state: Dict[str, Any] = {}
        self.trusted_devices: Dict[str, Dict[str, Any]] = {}
        self._load()

    def _load(self) -> None:
        with self._lock:
            if STATE_FILE.exists():
                try:
                    self.state = json.loads(STATE_FILE.read_text(encoding="utf-8"))
                except Exception:
                    self.state = {}

            changed = False
            if "pc_id" not in self.state:
                self.state["pc_id"] = str(uuid.uuid4())
                changed = True
            if "pc_name" not in self.state:
                self.state["pc_name"] = socket.gethostname()
                changed = True
            if "jwt_secret" not in self.state:
                self.state["jwt_secret"] = secrets.token_hex(32)
                changed = True
            if "http_port" not in self.state:
                self.state["http_port"] = 8765
                changed = True
            if "udp_discovery_port" not in self.state:
                self.state["udp_discovery_port"] = 48555
                changed = True
            if "wol_listener_port" not in self.state:
                self.state["wol_listener_port"] = 48556
                changed = True
            if "remote_access_paused" not in self.state:
                self.state["remote_access_paused"] = False
                changed = True
            if "require_pc_approval_on_pair" not in self.state:
                self.state["require_pc_approval_on_pair"] = True
                changed = True
            if "auto_start_windows" not in self.state:
                self.state["auto_start_windows"] = False
                changed = True
            if "last_intended_power_state" not in self.state:
                self.state["last_intended_power_state"] = "ONLINE_AWAKE"
                changed = True
            if "last_power_action_at" not in self.state:
                self.state["last_power_action_at"] = datetime.now(timezone.utc).isoformat()
                changed = True
            if "favorite_apps" not in self.state:
                self.state["favorite_apps"] = ["notepad", "calc", "explorer", "mspaint", "cmd"]
                changed = True
            if "recent_apps" not in self.state:
                self.state["recent_apps"] = []
                changed = True
            if "wol_saved_config" not in self.state:
                self.state["wol_saved_config"] = {}
                changed = True
            if "relay_config" not in self.state:
                self.state["relay_config"] = {
                    "enabled": True,
                    "relay_url": "ws://127.0.0.1:8766",
                    "relay_http_url": "http://127.0.0.1:8766",
                    "relay_secret": secrets.token_hex(24),
                    "connected": False,
                }
                changed = True
            if "shared_folders" not in self.state or not self.state["shared_folders"]:
                self.state["shared_folders"] = [
                    {
                        "folder_id": "default-shared",
                        "alias": "NexusPC Shared Vault",
                        "path": str(DEFAULT_SHARED_DIR),
                        "writable": True,
                    }
                ]
                changed = True

            if changed:
                self.save_state()

            if DEVICES_FILE.exists():
                try:
                    self.trusted_devices = json.loads(DEVICES_FILE.read_text(encoding="utf-8"))
                except Exception:
                    self.trusted_devices = {}
            else:
                self.save_devices()

    def save_state(self) -> None:
        with self._lock:
            STATE_FILE.write_text(json.dumps(self.state, indent=2), encoding="utf-8")

    def save_devices(self) -> None:
        with self._lock:
            DEVICES_FILE.write_text(json.dumps(self.trusted_devices, indent=2), encoding="utf-8")

    def append_audit_log(
        self,
        event_type: str,
        operation: str,
        status: str,
        device_id: Optional[str] = None,
        device_name: Optional[str] = None,
        ip_address: Optional[str] = None,
        details: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Append an entry to the security audit log without logging private user content."""
        entry = {
            "id": str(uuid.uuid4())[:8],
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "event_type": event_type,
            "operation": operation,
            "status": status,
            "device_id": device_id or "system",
            "device_name": device_name or "Local/System",
            "ip_address": ip_address or "127.0.0.1",
            "details": details or "",
        }
        with self._lock:
            with open(AUDIT_LOG_FILE, "a", encoding="utf-8") as f:
                f.write(json.dumps(entry) + "\n")
        return entry

    def get_audit_logs(self, limit: int = 100) -> List[Dict[str, Any]]:
        with self._lock:
            if not AUDIT_LOG_FILE.exists():
                return []
            lines = AUDIT_LOG_FILE.read_text(encoding="utf-8").strip().splitlines()
            entries = []
            for line in reversed(lines[-limit:]):
                try:
                    entries.append(json.loads(line))
                except Exception:
                    pass
            return entries

    def set_auto_start_windows(self, enable: bool) -> bool:
        """Configure Windows Registry CurrentVersion\\Run for automatic startup with explicit user consent."""
        import winreg

        key_path = r"Software\Microsoft\Windows\CurrentVersion\Run"
        app_name = "NexusPCCompanion"
        tray_exe = BASE_DIR / "native-tray" / "PCCompanionTray.exe"
        python_script = BASE_DIR / "service" / "main.py"
        cmd = f'"{tray_exe}"' if tray_exe.exists() else f'pythonw.exe "{python_script}"'

        try:
            with winreg.OpenKey(
                winreg.HKEY_CURRENT_USER, key_path, 0, winreg.KEY_SET_VALUE
            ) as key:
                if enable:
                    winreg.SetValueEx(key, app_name, 0, winreg.REG_SZ, cmd)
                else:
                    try:
                        winreg.DeleteValue(key, app_name)
                    except FileNotFoundError:
                        pass
            self.state["auto_start_windows"] = enable
            self.save_state()
            return True
        except Exception:
            return False


config = CompanionConfig()
