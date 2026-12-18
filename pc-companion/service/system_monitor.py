import time
import socket
import platform
import subprocess
import json
import winreg
from datetime import datetime, timezone
from typing import Dict, Any, List, Optional

import psutil
from config import get_primary_lan_ip


class SystemMonitorManager:
    """
    Collects real-time hardware and operating system telemetry with low CPU overhead.
    Caches static hardware metadata (CPU model, OS build, GPU adapter info) and computes
    live network throughput deltas.
    """

    def __init__(self) -> None:
        self._cpu_model = self._query_cpu_model()
        self._os_info = self._query_os_info()
        self._gpus = self._query_gpu_info()
        self._last_net_io = psutil.net_io_counters()
        self._last_net_ts = time.time()
        # Prime psutil cpu_percent so subsequent non-blocking calls return accurate readings
        psutil.cpu_percent(interval=None)

    def _query_cpu_model(self) -> str:
        try:
            key_path = r"HARDWARE\Description\System\CentralProcessor\0"
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, key_path, 0, winreg.KEY_READ) as key:
                val, _ = winreg.QueryValueEx(key, "ProcessorNameString")
                return str(val).strip()
        except Exception:
            return platform.processor() or "x86_64 Processor"

    def _query_os_info(self) -> Dict[str, str]:
        product_name = f"Windows {platform.release()}"
        display_version = ""
        build_number = platform.version()
        try:
            key_path = r"SOFTWARE\Microsoft\Windows NT\CurrentVersion"
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, key_path, 0, winreg.KEY_READ) as key:
                pname, _ = winreg.QueryValueEx(key, "ProductName")
                cb, _ = winreg.QueryValueEx(key, "CurrentBuild")
                try:
                    dv, _ = winreg.QueryValueEx(key, "DisplayVersion")
                    display_version = str(dv)
                except Exception:
                    pass
                build_int = int(str(cb)) if str(cb).isdigit() else 0
                if build_int >= 22000 and "10" in str(pname):
                    pname = str(pname).replace("Windows 10", "Windows 11")
                product_name = str(pname)
                build_number = str(cb)
        except Exception:
            pass
        return {
            "os_name": product_name,
            "os_version": display_version or platform.release(),
            "os_build": build_number,
        }

    def _query_gpu_info(self) -> List[Dict[str, Any]]:
        try:
            ps_cmd = (
                "Get-CimInstance Win32_VideoController | "
                "Select-Object Name, AdapterRAM, DriverVersion, VideoProcessor | ConvertTo-Json -Compress"
            )
            no_win = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
            res = subprocess.run(
                ["powershell", "-NoProfile", "-NonInteractive", "-Command", ps_cmd],
                capture_output=True,
                text=True,
                timeout=5,
                stdin=subprocess.DEVNULL,
                creationflags=no_win,
            )
            if res.returncode == 0 and res.stdout.strip():
                raw = json.loads(res.stdout.strip())
                if isinstance(raw, dict):
                    raw = [raw]
                gpus = []
                for g in raw:
                    ram_bytes = g.get("AdapterRAM") or 0
                    vram_mb = int(int(ram_bytes) / (1024 * 1024)) if ram_bytes else 0
                    gpus.append(
                        {
                            "name": str(g.get("Name") or "Integrated Graphics"),
                            "vram_mb": max(0, vram_mb),
                            "driver_version": str(g.get("DriverVersion") or "Standard"),
                        }
                    )
                if gpus:
                    return gpus
        except Exception:
            pass
        return [{"name": "Windows Display Adapter", "vram_mb": 0, "driver_version": "WDDM"}]

    @staticmethod
    def _format_uptime(seconds: int) -> str:
        days, rem = divmod(int(seconds), 86400)
        hours, rem = divmod(rem, 3600)
        minutes, _ = divmod(rem, 60)
        parts = []
        if days > 0:
            parts.append(f"{days}d")
        if hours > 0 or days > 0:
            parts.append(f"{hours}h")
        parts.append(f"{minutes}m")
        return " ".join(parts)

    def get_metrics(self) -> Dict[str, Any]:
        now = time.time()
        cpu_total = psutil.cpu_percent(interval=None)
        cpu_per_core = psutil.cpu_percent(interval=None, percpu=True)
        cpu_freq = psutil.cpu_freq()
        freq_mhz = int(cpu_freq.current) if cpu_freq else 0

        vm = psutil.virtual_memory()
        ram_total_gb = round(vm.total / (1024**3), 2)
        ram_used_gb = round((vm.total - vm.available) / (1024**3), 2)
        ram_avail_gb = round(vm.available / (1024**3), 2)

        disks = []
        for part in psutil.disk_partitions(all=False):
            if "cdrom" in part.opts or not part.fstype:
                continue
            try:
                usage = psutil.disk_usage(part.mountpoint)
                disks.append(
                    {
                        "device": part.device,
                        "mountpoint": part.mountpoint,
                        "fstype": part.fstype,
                        "total_gb": round(usage.total / (1024**3), 1),
                        "used_gb": round(usage.used / (1024**3), 1),
                        "free_gb": round(usage.free / (1024**3), 1),
                        "percent": round(usage.percent, 1),
                    }
                )
            except Exception:
                continue

        # Network throughput & VPN detection
        net_io = psutil.net_io_counters()
        dt = max(0.1, now - self._last_net_ts)
        up_kbps = round(((net_io.bytes_sent - self._last_net_io.bytes_sent) / 1024.0) / dt, 1)
        down_kbps = round(((net_io.bytes_recv - self._last_net_io.bytes_recv) / 1024.0) / dt, 1)
        self._last_net_io = net_io
        self._last_net_ts = now

        vpn_iface = None
        for iface_name, st in psutil.net_if_stats().items():
            if st.isup and any(
                v in iface_name.lower() for v in ("tailscale", "wireguard", "zerotier", "vpn", "tun")
            ):
                vpn_iface = iface_name
                break

        uptime_sec = int(now - psutil.boot_time())

        batt = psutil.sensors_battery()
        if batt is not None:
            secs_left = (
                int(batt.secsleft)
                if batt.secsleft not in (psutil.POWER_TIME_UNLIMITED, psutil.POWER_TIME_UNKNOWN)
                and batt.secsleft >= 0
                else None
            )
            battery_info = {
                "present": True,
                "percent": round(float(batt.percent), 1),
                "power_plugged": bool(batt.power_plugged),
                "secs_left": secs_left,
            }
        else:
            battery_info = {
                "present": False,
                "percent": None,
                "power_plugged": True,
                "secs_left": None,
            }

        primary_ip = get_primary_lan_ip()
        boot_dt = datetime.fromtimestamp(psutil.boot_time()).strftime("%Y-%m-%d %H:%M")
        logical_cores = psutil.cpu_count(logical=True) or 1
        physical_cores = psutil.cpu_count(logical=False) or 1
        cpu_pct = round(cpu_total, 1)
        ram_pct = round(vm.percent, 1)

        return {
            "computer_name": socket.gethostname(),
            "os_name": self._os_info["os_name"],
            "os_version": self._os_info["os_version"],
            "os_build": self._os_info["os_build"],
            "architecture": platform.machine(),
            "cpu_model": self._cpu_model,
            "cpu_cores_physical": physical_cores,
            "cpu_cores_logical": logical_cores,
            "cpu_usage_percent": cpu_pct,
            "cpu_per_core": [round(x, 1) for x in cpu_per_core],
            "cpu_freq_mhz": freq_mhz,
            "ram_total_gb": ram_total_gb,
            "ram_used_gb": ram_used_gb,
            "ram_available_gb": ram_avail_gb,
            "ram_percent": ram_pct,
            "os": {
                "hostname": socket.gethostname(),
                "os_Caption": f"{self._os_info['os_name']} (Build {self._os_info['os_build']})",
                "system": self._os_info["os_name"],
                "release": self._os_info["os_version"],
                "version": self._os_info["os_build"],
            },
            "cpu": {
                "name": self._cpu_model,
                "usage_percent": cpu_pct,
                "Logical_cores": logical_cores,
                "physical_cores": physical_cores,
                "frequency_mhz": freq_mhz,
            },
            "ram": {
                "percent": ram_pct,
                "used_gb": ram_used_gb,
                "total_gb": ram_total_gb,
                "available_gb": ram_avail_gb,
            },
            "uptime": {
                "seconds": uptime_sec,
                "formatted": self._format_uptime(uptime_sec),
                "boot_time": boot_dt,
            },
            "disks": disks,
            "gpus": [
                {
                    **g,
                    "memory_total_mb": g.get("vram_mb", 0),
                    "load_percent": None,
                }
                for g in self._gpus
            ],
            "network": {
                "is_connected": primary_ip != "127.0.0.1",
                "primary_ip": primary_ip,
                "vpn_detected": vpn_iface is not None,
                "vpn_interface": vpn_iface,
                "bytes_sent_mb": round(net_io.bytes_sent / (1024 * 1024), 1),
                "bytes_recv_mb": round(net_io.bytes_recv / (1024 * 1024), 1),
                "total_sent_gb": round(net_io.bytes_sent / (1024**3), 2),
                "total_recv_gb": round(net_io.bytes_recv / (1024**3), 2),
                "upload_kbps": max(0.0, up_kbps),
                "download_kbps": max(0.0, down_kbps),
                "up_kbps": max(0.0, up_kbps),
                "down_kbps": max(0.0, down_kbps),
            },
            "uptime_seconds": uptime_sec,
            "uptime_formatted": self._format_uptime(uptime_sec),
            "battery": {
                **battery_info,
                "has_battery": battery_info["present"],
            },
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }


system_monitor = SystemMonitorManager()
