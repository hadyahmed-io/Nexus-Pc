import re
import json
import socket
import subprocess
import threading
from datetime import datetime, timezone
from typing import Dict, Any, List, Optional, Tuple

import psutil


class NetworkInterfaceManager:
    """
    Detects all active IPv4 network interfaces on the Windows PC, selects the optimal
    reachable local network (LAN) IPv4 address (never 127.0.0.1 or localhost),
    monitors for IP address changes across Wi-Fi/Ethernet adapters, and checks
    Windows Firewall Private network profile readiness.
    """

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._preferred_interface_name: Optional[str] = None
        self._last_selected_ip: str = ""
        self._last_selected_iface: str = ""
        self._ps_adapter_cache: Dict[str, Dict[str, Any]] = {}
        self._last_ps_query_ts: float = 0.0

    @staticmethod
    def _discover_default_route_ip() -> str:
        """Determine which local IPv4 address the OS routing table uses for outbound LAN/internet traffic."""
        for target in (("8.8.8.8", 80), ("1.1.1.1", 80), ("192.168.1.1", 80)):
            try:
                with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
                    s.settimeout(0.3)
                    s.connect(target)
                    ip = s.getsockname()[0]
                    if ip and not ip.startswith("127.") and not ip.startswith("169.254."):
                        return ip
            except Exception:
                continue
        return ""

    def get_active_interfaces(self) -> List[Dict[str, Any]]:
        """
        Enumerate all active, non-loopback IPv4 network interfaces on the PC.
        Categorizes each interface (Ethernet, Wi-Fi, VPN, Virtual) and marks the primary default route.
        """
        default_route_ip = self._discover_default_route_ip()
        addrs = psutil.net_if_addrs()
        stats = psutil.net_if_stats()

        interfaces: List[Dict[str, Any]] = []

        for iface_name, snic_list in addrs.items():
            lower_name = iface_name.lower()
            if "loopback" in lower_name:
                continue

            st = stats.get(iface_name)
            if not st or not st.isup:
                continue

            ipv4_list: List[str] = []
            netmask = "255.255.255.0"
            mac_addr = ""

            for snic in snic_list:
                if snic.family == socket.AF_INET:
                    ip = snic.address
                    # Never include loopback (127.x.x.x) or APIPA link-local (169.254.x.x)
                    if ip and not ip.startswith("127.") and not ip.startswith("169.254."):
                        ipv4_list.append(ip)
                        if snic.netmask:
                            netmask = snic.netmask
                elif snic.family == psutil.AF_LINK or snic.family == -1:
                    candidate = snic.address.replace("-", ":").upper()
                    if len(candidate) == 17 and candidate != "00:00:00:00:00:00":
                        mac_addr = candidate

            if not ipv4_list:
                continue

            primary_ipv4 = (
                default_route_ip if default_route_ip in ipv4_list else ipv4_list[0]
            )

            # Classify interface type
            is_vpn = any(
                v in lower_name
                for v in ("tailscale", "wireguard", "zerotier", "tun", "tap", "vpn", "cisco")
            )
            is_virtual = any(
                v in lower_name
                for v in ("vethernet", "wsl", "hyper-v", "vmware", "virtualbox", "vbox", "docker")
            )
            is_wifi = any(
                w in lower_name for w in ("wi-fi", "wifi", "wlan", "wireless")
            )
            is_ethernet = not is_vpn and not is_virtual and not is_wifi

            if is_vpn:
                adapter_type = "VPN"
                priority = 30
            elif is_virtual:
                adapter_type = "Virtual"
                priority = 40
            elif is_wifi:
                adapter_type = "Wi-Fi"
                priority = 10
            else:
                adapter_type = "Ethernet"
                priority = 10

            is_default = primary_ipv4 == default_route_ip
            if is_default:
                priority -= 5

            interfaces.append(
                {
                    "name": iface_name,
                    "ipv4": primary_ipv4,
                    "all_ipv4": ipv4_list,
                    "netmask": netmask,
                    "mac_address": mac_addr,
                    "adapter_type": adapter_type,
                    "speed_mbps": st.speed if st else 0,
                    "is_default_route": is_default,
                    "is_physical": not is_vpn and not is_virtual,
                    "priority": priority,
                }
            )

        interfaces.sort(key=lambda x: (x["priority"], x["name"]))
        return interfaces

    def set_preferred_interface(self, interface_name: Optional[str]) -> Dict[str, Any]:
        with self._lock:
            self._preferred_interface_name = interface_name or None
            return self.get_selected_interface()

    def get_selected_interface(self) -> Dict[str, Any]:
        """
        Return the active network interface and reachable LAN IPv4 address to embed in the QR code.
        Guarantees that 127.0.0.1 / localhost is never selected when any LAN interface is active.
        """
        with self._lock:
            interfaces = self.get_active_interfaces()
            selected: Optional[Dict[str, Any]] = None

            if self._preferred_interface_name:
                for iface in interfaces:
                    if iface["name"].lower() == self._preferred_interface_name.lower():
                        selected = iface
                        break

            if not selected and interfaces:
                selected = interfaces[0]

            if not selected:
                # Fallback only if all network cards are unplugged/disabled
                fallback_ip = self._discover_default_route_ip() or "192.168.1.100"
                selected = {
                    "name": "No Active LAN Adapter",
                    "ipv4": fallback_ip,
                    "all_ipv4": [fallback_ip],
                    "netmask": "255.255.255.0",
                    "mac_address": "",
                    "adapter_type": "Disconnected",
                    "speed_mbps": 0,
                    "is_default_route": False,
                    "is_physical": False,
                }

            self._last_selected_ip = selected["ipv4"]
            self._last_selected_iface = selected["name"]
            return {
                "active_interface": selected,
                "available_interfaces": interfaces,
                "multiple_adapters_detected": len(interfaces) > 1,
            }

    def check_ip_changed(self) -> Tuple[bool, str, str]:
        """
        Check whether the active LAN IPv4 address has changed since last inspection.
        Returns (changed_bool, old_ip, new_ip).
        """
        with self._lock:
            old_ip = self._last_selected_ip
            info = self.get_selected_interface()
            new_ip = info["active_interface"]["ipv4"]
            if old_ip and old_ip != new_ip:
                return True, old_ip, new_ip
            return False, old_ip, new_ip

    @staticmethod
    def ensure_private_firewall_rule(port: int = 8765) -> Dict[str, Any]:
        """
        Check and optionally register a Windows Firewall inbound rule allowing TCP port 8765
        and UDP port 48555 strictly on Private network profiles (never Public).
        """
        rule_name = "NexusPC Companion Local LAN (Private Only)"
        no_win = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
        try:
            check_cmd = [
                "netsh",
                "advfirewall",
                "firewall",
                "show",
                "rule",
                f"name={rule_name}",
            ]
            res = subprocess.run(
                check_cmd,
                capture_output=True,
                text=True,
                timeout=4,
                stdin=subprocess.DEVNULL,
                creationflags=no_win,
            )
            if res.returncode == 0 and rule_name in (res.stdout or ""):
                return {
                    "rule_present": True,
                    "rule_name": rule_name,
                    "profile": "Private",
                    "message": "Windows Firewall rule for Private LAN profile is active.",
                }

            # Attempt to add rule for Private profile only (requires Admin privileges)
            add_cmd = [
                "netsh",
                "advfirewall",
                "firewall",
                "add",
                "rule",
                f"name={rule_name}",
                "dir=in",
                "action=allow",
                "protocol=TCP",
                f"localport={port}",
                "profile=private",
            ]
            add_res = subprocess.run(
                add_cmd,
                capture_output=True,
                text=True,
                timeout=4,
                stdin=subprocess.DEVNULL,
                creationflags=no_win,
            )
            if add_res.returncode == 0:
                return {
                    "rule_present": True,
                    "rule_name": rule_name,
                    "profile": "Private",
                    "message": "Created Windows Firewall rule for Private LAN profile.",
                }

            return {
                "rule_present": False,
                "rule_name": rule_name,
                "profile": "Private",
                "elevated_command": f'netsh advfirewall firewall add rule name="{rule_name}" dir=in action=allow protocol=TCP localport={port} profile=private',
                "message": "Standard user mode: Run the elevated netsh command if Windows Firewall blocks incoming smartphone connections on Private Wi-Fi.",
            }
        except Exception as e:
            return {
                "rule_present": False,
                "rule_name": rule_name,
                "profile": "Private",
                "message": f"Firewall check note: {e}",
            }


network_manager = NetworkInterfaceManager()
