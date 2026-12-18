import re
import json
import socket
import struct
import ipaddress
import subprocess
import winreg
from datetime import datetime, timezone
from typing import Dict, Any, List, Optional

import psutil
from config import config, get_primary_lan_ip


class WoLManager:
    """
    Complete Wake-on-LAN (WoL) inspection, configuration, magic packet generator,
    and 7-step setup wizard backend.
    """

    def __init__(self) -> None:
        self._cached_diagnostics: Optional[Dict[str, Any]] = None
        self._cached_board_info: Optional[Dict[str, str]] = None
        self._cached_ps_adapters: Optional[Dict[str, Dict[str, Any]]] = None
        self._last_scan_ts: float = 0.0

    @staticmethod
    def normalize_mac(mac: str) -> str:
        """Normalize MAC address to XX:XX:XX:XX:XX:XX uppercase format and validate."""
        cleaned = re.sub(r"[^0-9A-Fa-f]", "", mac or "")
        if len(cleaned) != 12:
            raise ValueError(f"Invalid MAC address '{mac}'. Expected 12 hex digits (6 bytes).")
        return ":".join(cleaned[i : i + 2].upper() for i in range(0, 12, 2))

    @classmethod
    def build_magic_packet(cls, mac: str) -> bytes:
        """
        Construct a standard 102-byte IEEE 802.3 Wake-on-LAN Magic Packet:
        6 bytes of 0xFF synchronization stream followed by 16 repetitions of the 6-byte MAC address.
        """
        norm = cls.normalize_mac(mac)
        mac_bytes = bytes.fromhex(norm.replace(":", ""))
        return b"\xff" * 6 + (mac_bytes * 16)

    @classmethod
    def send_magic_packet(
        cls,
        mac: str,
        broadcast_ip: str = "255.255.255.255",
        ports: Optional[List[int]] = None,
        include_diagnostic_port: bool = True,
    ) -> Dict[str, Any]:
        """Transmit Wake-on-LAN Magic Packet over UDP broadcast to standard WoL ports (9, 7) and diagnostic port."""
        packet = cls.build_magic_packet(mac)
        norm_mac = cls.normalize_mac(mac)
        target_ports = list(ports or [9, 7])
        diag_port = config.state.get("wol_listener_port", 48556)
        if include_diagnostic_port and diag_port not in target_ports:
            target_ports.append(diag_port)

        targets_sent = []
        errors = []

        # Send to both specified subnet broadcast IP and local loopback/LAN IP for diagnostic verification
        addresses = [broadcast_ip]
        if broadcast_ip != "255.255.255.255":
            addresses.append("255.255.255.255")

        for addr in addresses:
            for port in target_ports:
                try:
                    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
                        sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
                        sock.settimeout(1.0)
                        sock.sendto(packet, (addr, int(port)))
                        targets_sent.append(f"{addr}:{port}")
                except Exception as e:
                    errors.append(f"{addr}:{port} -> {e}")

        # Also send to 127.0.0.1:diag_port if testing locally so the diagnostic listener can confirm packet integrity
        if include_diagnostic_port:
            try:
                with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
                    sock.sendto(packet, ("127.0.0.1", int(diag_port)))
            except Exception:
                pass

        config.append_audit_log(
            event_type="WOL",
            operation="SEND_MAGIC_PACKET",
            status="SUCCESS" if targets_sent else "FAILED",
            details=f"MAC={norm_mac}, Targets={', '.join(targets_sent[:4])}",
        )

        return {
            "success": len(targets_sent) > 0,
            "mac_address": norm_mac,
            "packet_size_bytes": len(packet),
            "packet_header_hex": packet[:12].hex().upper(),
            "targets_sent": targets_sent,
            "errors": errors,
            "sent_at": datetime.now(timezone.utc).isoformat(),
        }

    def _check_fast_startup(self) -> Optional[bool]:
        """Inspect Windows Registry HiberbootEnabled (Fast Startup)."""
        try:
            key_path = r"SYSTEM\CurrentControlSet\Control\Session Manager\Power"
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, key_path, 0, winreg.KEY_READ) as key:
                val, _ = winreg.QueryValueEx(key, "HiberbootEnabled")
                return bool(val == 1)
        except Exception:
            return None

    def _query_motherboard_info(self) -> Dict[str, str]:
        """Query motherboard manufacturer and product via PowerShell / CIM."""
        if self._cached_board_info is not None:
            return self._cached_board_info
        no_win = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
        try:
            cmd = [
                "powershell",
                "-NoProfile",
                "-NonInteractive",
                "-Command",
                "Get-CimInstance Win32_BaseBoard | Select-Object Manufacturer, Product, Version | ConvertTo-Json -Compress",
            ]
            res = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=4,
                stdin=subprocess.DEVNULL,
                creationflags=no_win,
            )
            if res.returncode == 0 and res.stdout.strip():
                data = json.loads(res.stdout.strip())
                if isinstance(data, list):
                    data = data[0]
                self._cached_board_info = {
                    "manufacturer": str(data.get("Manufacturer") or "Unknown"),
                    "product": str(data.get("Product") or "Unknown"),
                    "version": str(data.get("Version") or ""),
                }
                return self._cached_board_info
        except Exception:
            pass
        self._cached_board_info = {"manufacturer": "Generic PC", "product": "System Board", "version": ""}
        return self._cached_board_info

    def _query_windows_net_adapters_ps(self) -> Dict[str, Dict[str, Any]]:
        """Query Windows Get-NetAdapter and Get-NetAdapterPowerManagement for real WoL driver state."""
        import time as _time
        now = _time.time()
        if self._cached_ps_adapters is not None and (now - self._last_scan_ts) < 30.0:
            return self._cached_ps_adapters
        no_win = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
        ps_script = r"""
        $adapters = Get-NetAdapter -IncludeHidden:$false -ErrorAction SilentlyContinue
        $result = @()
        foreach ($a in $adapters) {
            $pm = Get-NetAdapterPowerManagement -Name $a.Name -ErrorAction SilentlyContinue
            $result += [PSCustomObject]@{
                Name = $a.Name
                InterfaceDescription = $a.InterfaceDescription
                Status = [string]$a.Status
                MacAddress = $a.MacAddress
                PhysicalMediaType = [string]$a.PhysicalMediaType
                MediaType = [string]$a.MediaType
                NdisPhysicalMedium = [string]$a.NdisPhysicalMedium
                WakeOnMagicPacket = if ($pm) { [string]$pm.WakeOnMagicPacket } else { "Unknown" }
                WakeOnPattern = if ($pm) { [string]$pm.WakeOnPattern } else { "Unknown" }
                DeviceSleepOnDisconnect = if ($pm) { [string]$pm.DeviceSleepOnDisconnect } else { "Unknown" }
            }
        }
        $result | ConvertTo-Json -Compress
        """
        try:
            res = subprocess.run(
                ["powershell", "-NoProfile", "-NonInteractive", "-Command", ps_script],
                capture_output=True,
                text=True,
                timeout=6,
                stdin=subprocess.DEVNULL,
                creationflags=no_win,
            )
            if res.returncode == 0 and res.stdout.strip():
                raw = json.loads(res.stdout.strip())
                if isinstance(raw, dict):
                    raw = [raw]
                self._cached_ps_adapters = {item["Name"]: item for item in raw if "Name" in item}
                self._last_scan_ts = now
                return self._cached_ps_adapters
        except Exception:
            pass
        return self._cached_ps_adapters or {}

    def inspect_hardware_and_config(self, discovery_listener: Any = None) -> Dict[str, Any]:
        """
        Comprehensive hardware & OS inspection for Wake-on-LAN:
        - Enumerates all network interfaces, MACs, IPv4s, and subnet broadcast addresses.
        - Checks Ethernet vs Wi-Fi media types.
        - Checks Windows driver 'WakeOnMagicPacket' setting.
        - Checks Windows Fast Startup ('HiberbootEnabled').
        - Retrieves motherboard model and builds vendor-specific BIOS/UEFI instructions.
        """
        addrs = psutil.net_if_addrs()
        stats = psutil.net_if_stats()
        ps_adapters = self._query_windows_net_adapters_ps()
        fast_startup = self._check_fast_startup()
        board = self._query_motherboard_info()
        primary_ip = get_primary_lan_ip()

        adapters_list: List[Dict[str, Any]] = []
        primary_mac = ""
        primary_broadcast = "255.255.255.255"
        any_ethernet_wol_ready = False
        any_physical_adapter = False

        for iface_name, addr_list in addrs.items():
            # Skip loopback and virtual tunnel pseudo-interfaces
            lower_name = iface_name.lower()
            if "loopback" in lower_name:
                continue

            mac_addr = ""
            ipv4_addr = ""
            netmask = ""
            broadcast_addr = "255.255.255.255"

            for snic in addr_list:
                if snic.family == psutil.AF_LINK or snic.family == -1:
                    candidate = snic.address.replace("-", ":").upper()
                    if len(candidate) == 17 and candidate != "00:00:00:00:00:00":
                        mac_addr = candidate
                elif snic.family == socket.AF_INET:
                    if not snic.address.startswith("127."):
                        ipv4_addr = snic.address
                        netmask = snic.netmask or "255.255.255.0"
                        try:
                            net = ipaddress.IPv4Network(f"{ipv4_addr}/{netmask}", strict=False)
                            broadcast_addr = str(net.broadcast_address)
                        except Exception:
                            broadcast_addr = "255.255.255.255"

            if not mac_addr:
                continue

            st = stats.get(iface_name)
            is_up = bool(st and st.isup)
            ps_info = ps_adapters.get(iface_name, {})
            desc = ps_info.get("InterfaceDescription") or iface_name
            media_str = (
                f"{ps_info.get('PhysicalMediaType', '')} {ps_info.get('MediaType', '')} {desc} {iface_name}"
            ).lower()

            is_virtual = any(
                v in media_str
                for v in ("virtual", "vmware", "vbox", "hyper-v", "wsl", "bluetooth", "tap", "tun", "tailscale", "wireguard")
            )
            is_wifi = any(w in media_str for w in ("wi-fi", "wifi", "wireless", "802.11", "wlan"))
            is_ethernet = (
                not is_virtual
                and not is_wifi
                and any(e in media_str for e in ("802.3", "ethernet", "realtek", "intel", "killer", "broadcom", "gbefamily", "lan"))
            )
            is_physical = not is_virtual

            wol_magic_state = ps_info.get("WakeOnMagicPacket", "Unknown")
            wol_enabled_bool = str(wol_magic_state).lower() in ("enabled", "true", "1")

            notes: List[str] = []
            supports_wol = False

            if is_virtual:
                notes.append("Virtual network adapter — cannot wake physical hardware.")
            elif is_wifi:
                notes.append(
                    "Wireless (802.11 Wi-Fi) adapter — Most Wi-Fi cards power down during PC sleep/shutdown and do not support Wake-on-LAN from S5 shutdown. A wired Ethernet connection is strongly recommended."
                )
                if wol_enabled_bool:
                    supports_wol = True
                    notes.append("WoWLAN (Wake on Wireless LAN) is reported enabled for Sleep states.")
            elif is_ethernet:
                supports_wol = True
                any_physical_adapter = True
                if wol_enabled_bool:
                    any_ethernet_wol_ready = True
                    notes.append("Wired Ethernet adapter with 'Wake on Magic Packet' enabled.")
                else:
                    notes.append(
                        f"Wired Ethernet adapter supports WoL, but 'Wake on Magic Packet' is currently '{wol_magic_state}'. Enable it in Step 3 of the Wizard."
                    )
            else:
                any_physical_adapter = True
                if wol_enabled_bool:
                    supports_wol = True

            if ipv4_addr == primary_ip or (not primary_mac and is_up and is_physical):
                primary_mac = mac_addr
                primary_broadcast = broadcast_addr

            adapters_list.append(
                {
                    "name": iface_name,
                    "description": desc,
                    "mac_address": mac_addr,
                    "ipv4_address": ipv4_addr,
                    "subnet_mask": netmask,
                    "broadcast_address": broadcast_addr,
                    "is_up": is_up,
                    "is_physical": is_physical,
                    "is_ethernet": is_ethernet,
                    "is_wifi": is_wifi,
                    "status": "Up" if is_up else "Down",
                    "wol_magic_packet_enabled": wol_magic_state,
                    "device_wake_enabled": wol_enabled_bool,
                    "supports_wol": supports_wol,
                    "notes": notes,
                }
            )

        # Fallback if primary_mac still empty
        if not primary_mac and adapters_list:
            primary_mac = adapters_list[0]["mac_address"]
            primary_broadcast = adapters_list[0]["broadcast_address"]

        bios_checklist = [
            {
                "setting": "Wake on LAN / Power On By PCI-E / Integrated NIC",
                "recommended": "Enabled",
                "description": "Allows the motherboard PCIe/LAN controller to trigger system power-on when a Magic Packet arrives.",
            },
            {
                "setting": "ErP Ready / EuP 2013 Lot 6 (Energy Saving)",
                "recommended": "Disabled",
                "description": "ErP mode cuts 5V standby power to the network card when the PC is shut down (S5), which blocks Wake-on-LAN.",
            },
            {
                "setting": "Deep Sleep Control",
                "recommended": "Disabled",
                "description": "Prevents the chipset from removing auxiliary power from the Ethernet controller in S4/S5 states.",
            },
            {
                "setting": "Windows Fast Startup (Hybrid Boot)",
                "recommended": "Disabled (Recommended for S5 WoL)",
                "description": (
                    f"Currently {'ENABLED' if fast_startup else 'DISABLED'}. "
                    "Windows Fast Startup places the PC in a hybrid hibernation state that stops many network drivers from arming Wake-on-LAN on shutdown."
                ),
            },
        ]

        limitations_and_alternatives = [
            "Wake-on-LAN requires hardware support from both the network adapter (preferably wired Ethernet) and motherboard BIOS/UEFI standby power rails (+5VSB).",
            "If your PC is connected only via Wi-Fi and your wireless chipset does not support 802.11 WoWLAN from S3/S5, Magic Packets cannot power on the PC when fully shut down.",
            "Supported Firmware Alternative: Enable 'RTC Alarm Power On' (Scheduled Power-On by Date/Time) or 'Restore on AC/Power Loss' in your BIOS/UEFI Power Management menu.",
            "Advanced Out-of-Band Alternative: On Intel vPro business systems, Intel Active Management Technology (AMT) supports out-of-band power control independent of OS state.",
            "Safety Notice: Never use a smart plug power-cut/restore cycle as a default shutdown mechanism while Windows is running, as abrupt power loss risks filesystem corruption.",
        ]

        saved_cfg = config.state.get("wol_saved_config") or {}
        overall_ready = bool(primary_mac and (any_ethernet_wol_ready or saved_cfg.get("verified_test_passed")))

        diag = {
            "overall_ready": overall_ready,
            "any_ethernet_wol_ready": any_ethernet_wol_ready,
            "any_physical_adapter": any_physical_adapter,
            "primary_mac": saved_cfg.get("mac_address") or primary_mac,
            "primary_ip": primary_ip,
            "broadcast_ip": saved_cfg.get("broadcast_ip") or primary_broadcast,
            "udp_ports": [9, 7, config.state.get("wol_listener_port", 48556)],
            "fast_startup_enabled": fast_startup,
            "motherboard": board,
            "adapters": adapters_list,
            "bios_checklist": bios_checklist,
            "limitations_and_alternatives": limitations_and_alternatives,
            "saved_config": saved_cfg,
            "diagnostic_listener_port": config.state.get("wol_listener_port", 48556),
            "last_magic_packet_received_at": (
                discovery_listener.last_magic_packet_received_at if discovery_listener else None
            ),
            "magic_packet_verified_count": (
                discovery_listener.magic_packet_count if discovery_listener else 0
            ),
        }
        return diag

    def enable_adapter_wol_settings(self, adapter_name: str) -> Dict[str, Any]:
        """
        Attempt to enable Wake-on-Magic-Packet on the specified Windows network adapter
        using PowerShell Enable-NetAdapterPowerManagement.
        """
        safe_name = re.sub(r"[^a-zA-Z0-9 _\-()]", "", adapter_name)
        ps_cmd = (
            f"Enable-NetAdapterPowerManagement -Name '{safe_name}' -WakeOnMagicPacket -PassThru -ErrorAction Stop | "
            "Select-Object Name, WakeOnMagicPacket | ConvertTo-Json -Compress"
        )
        no_win = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
        try:
            res = subprocess.run(
                ["powershell", "-NoProfile", "-NonInteractive", "-Command", ps_cmd],
                capture_output=True,
                text=True,
                timeout=6,
                stdin=subprocess.DEVNULL,
                creationflags=no_win,
            )
            if res.returncode == 0:
                config.append_audit_log(
                    event_type="WOL_CONFIG",
                    operation="ENABLE_ADAPTER_WOL",
                    status="SUCCESS",
                    details=f"Enabled WakeOnMagicPacket on {safe_name}",
                )
                return {
                    "success": True,
                    "adapter_name": safe_name,
                    "message": f"Successfully enabled Wake-on-Magic-Packet on '{safe_name}'.",
                }
            err_text = (res.stderr or res.stdout or "").strip()
            return {
                "success": False,
                "adapter_name": safe_name,
                "requires_elevation": "access is denied" in err_text.lower() or "permission" in err_text.lower(),
                "manual_command": f'Enable-NetAdapterPowerManagement -Name "{safe_name}" -WakeOnMagicPacket',
                "message": (
                    f"Could not automatically modify driver power settings for '{safe_name}' "
                    f"(Administrator elevation required or unsupported by Wi-Fi driver). "
                    f"Run PowerShell as Administrator: Enable-NetAdapterPowerManagement -Name \"{safe_name}\" -WakeOnMagicPacket"
                ),
                "raw_error": err_text[:300],
            }
        except Exception as e:
            return {
                "success": False,
                "adapter_name": safe_name,
                "message": f"Adapter configuration check completed with note: {e}",
            }

    def save_wol_configuration(
        self,
        mac_address: str,
        broadcast_ip: str,
        adapter_name: str = "",
        udp_port: int = 9,
        relay_gateway_enabled: bool = True,
        verified_test_passed: bool = False,
    ) -> Dict[str, Any]:
        norm_mac = self.normalize_mac(mac_address)
        saved = {
            "mac_address": norm_mac,
            "broadcast_ip": broadcast_ip or "255.255.255.255",
            "adapter_name": adapter_name,
            "udp_port": int(udp_port),
            "pc_ip": get_primary_lan_ip(),
            "pc_name": config.state["pc_name"],
            "relay_gateway_enabled": bool(relay_gateway_enabled),
            "verified_test_passed": bool(verified_test_passed),
            "saved_at": datetime.now(timezone.utc).isoformat(),
        }
        config.state["wol_saved_config"] = saved
        config.save_state()
        config.append_audit_log(
            event_type="WOL_CONFIG",
            operation="SAVE_WOL_PROFILE",
            status="SUCCESS",
            details=f"Saved WoL profile for MAC {norm_mac} (Broadcast {broadcast_ip})",
        )
        return saved


wol_manager = WoLManager()
