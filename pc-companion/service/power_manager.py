import os
import time
import ctypes
import subprocess
import threading
from datetime import datetime, timezone
from typing import Dict, Any, Optional

import psutil
from config import config


class SYSTEM_POWER_CAPABILITIES(ctypes.Structure):
    _fields_ = [
        ("PowerButtonPresent", ctypes.c_ubyte),
        ("SleepButtonPresent", ctypes.c_ubyte),
        ("LidPresent", ctypes.c_ubyte),
        ("SystemS1", ctypes.c_ubyte),
        ("SystemS2", ctypes.c_ubyte),
        ("SystemS3", ctypes.c_ubyte),
        ("SystemS4", ctypes.c_ubyte),
        ("SystemS5", ctypes.c_ubyte),
        ("HiberFilePresent", ctypes.c_ubyte),
        ("FullWake", ctypes.c_ubyte),
        ("VideoDimPresent", ctypes.c_ubyte),
        ("ApmPresent", ctypes.c_ubyte),
        ("UpsPresent", ctypes.c_ubyte),
        ("ThermalControl", ctypes.c_ubyte),
        ("ProcessorThrottle", ctypes.c_ubyte),
        ("ProcessorMinThrottle", ctypes.c_ubyte),
        ("ProcessorMaxThrottle", ctypes.c_ubyte),
        ("FastSystemS4", ctypes.c_ubyte),
        ("Hiberboot", ctypes.c_ubyte),
        ("WakeAlarmPresent", ctypes.c_ubyte),
        ("AoAc", ctypes.c_ubyte),
        ("DiskSpinDown", ctypes.c_ubyte),
        ("HiberFileType", ctypes.c_ubyte),
        ("AoAcConnectivitySupported", ctypes.c_ubyte),
        ("spare3", ctypes.c_ubyte * 6),
        ("SystemBatteriesPresent", ctypes.c_ubyte),
        ("BatteriesAreShortTerm", ctypes.c_ubyte),
        ("BatteryScale", ctypes.c_ulong * 3),
        ("AcOnLineWake", ctypes.c_ulong),
        ("SoftLidWake", ctypes.c_ulong),
        ("RtcWake", ctypes.c_ulong),
        ("MinDeviceWakeState", ctypes.c_ulong),
        ("DefaultLowLatencyWake", ctypes.c_ulong),
    ]


class PowerManager:
    """
    Executes genuine Windows 10/11 power management operations using Win32 APIs
    (user32.dll, powrprof.dll, advapi32.dll, and shutdown.exe) and tracks power state.
    """

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self.current_state: str = "ONLINE_AWAKE"
        self.shutdown_scheduled: bool = False
        self.shutdown_target_ts: Optional[float] = None
        self.shutdown_action: Optional[str] = None  # "shutdown" or "restart"
        self.shutdown_reason: Optional[str] = None
        self._os_shutdown_invoked: bool = False
        self._capabilities = self._query_power_capabilities()

        # On startup, mark PC as ONLINE_AWAKE while preserving previous intended state history
        self.previous_intended_state = config.state.get("last_intended_power_state", "ONLINE_AWAKE")
        config.state["last_intended_power_state"] = "ONLINE_AWAKE"
        config.save_state()

    def _query_power_capabilities(self) -> Dict[str, bool]:
        """Use powrprof.GetPwrCapabilities to inspect S3/S0ix sleep and S4 hibernate support."""
        caps = SYSTEM_POWER_CAPABILITIES()
        try:
            res = ctypes.windll.powrprof.GetPwrCapabilities(ctypes.byref(caps))
            if res:
                sleep_ok = bool(caps.SystemS1 or caps.SystemS2 or caps.SystemS3 or caps.AoAc)
                hiber_ok = bool(caps.SystemS4 and caps.HiberFilePresent)
                return {
                    "sleep_supported": sleep_ok,
                    "hibernation_supported": hiber_ok,
                    "hiberboot_fast_startup": bool(caps.Hiberboot),
                    "wake_alarm_present": bool(caps.WakeAlarmPresent),
                    "modern_standby_aoac": bool(caps.AoAc),
                }
        except Exception:
            pass
        hiber_file = os.path.exists(r"C:\hiberfil.sys")
        return {
            "sleep_supported": True,
            "hibernation_supported": hiber_file,
            "hiberboot_fast_startup": False,
            "wake_alarm_present": True,
            "modern_standby_aoac": False,
        }

    def get_battery_status(self) -> Dict[str, Any]:
        try:
            batt = psutil.sensors_battery()
            if batt is None:
                return {
                    "present": False,
                    "percent": None,
                    "power_plugged": True,
                    "secs_left": None,
                }
            secs_left = (
                int(batt.secsleft)
                if batt.secsleft not in (psutil.POWER_TIME_UNLIMITED, psutil.POWER_TIME_UNKNOWN)
                and batt.secsleft >= 0
                else None
            )
            return {
                "present": True,
                "percent": round(float(batt.percent), 1),
                "power_plugged": bool(batt.power_plugged),
                "secs_left": secs_left,
            }
        except Exception:
            return {
                "present": False,
                "percent": None,
                "power_plugged": True,
                "secs_left": None,
            }

    def get_status(self) -> Dict[str, Any]:
        with self._lock:
            now = time.time()
            remaining = 0
            if self.shutdown_scheduled and self.shutdown_target_ts:
                remaining = max(0, int(self.shutdown_target_ts - now))
                if remaining == 0:
                    self.shutdown_scheduled = False

            state = self.current_state
            if self.shutdown_scheduled:
                state = "RESTARTING" if self.shutdown_action == "restart" else "SHUTTING_DOWN"

            return {
                "power_state": state,
                "previous_intended_state": self.previous_intended_state,
                "last_intended_action": config.state.get("last_intended_power_state"),
                "last_intended_timestamp": config.state.get("last_power_action_at"),
                "shutdown_scheduled": self.shutdown_scheduled,
                "shutdown_action": self.shutdown_action,
                "shutdown_remaining_seconds": remaining,
                "shutdown_reason": self.shutdown_reason,
                "sleep_supported": self._capabilities["sleep_supported"],
                "hibernation_supported": self._capabilities["hibernation_supported"],
                "modern_standby_aoac": self._capabilities["modern_standby_aoac"],
                "battery": self.get_battery_status(),
            }

    def _record_intended_state(self, intended: str) -> None:
        now_iso = datetime.now(timezone.utc).isoformat()
        self.previous_intended_state = intended
        config.state["last_intended_power_state"] = intended
        config.state["last_power_action_at"] = now_iso
        config.save_state()

    def lock_workstation(self, dry_run: bool = False) -> Dict[str, Any]:
        """Immediately lock the Windows session using Win32 user32.LockWorkStation()."""
        if not dry_run:
            res = ctypes.windll.user32.LockWorkStation()
            if res == 0:
                return {
                    "success": False,
                    "operation": "lock",
                    "message": "Windows LockWorkStation() returned 0 (session may already be locked or headless).",
                }
        return {
            "success": True,
            "operation": "lock",
            "power_state": "ONLINE_AWAKE",
            "message": "Windows session locked. Standard Windows sign-in is required to unlock.",
        }

    def schedule_shutdown_or_restart(
        self,
        restart: bool = False,
        delay_seconds: int = 30,
        reason: str = "Initiated from NexusPC Smartphone Remote",
        dry_run: bool = False,
    ) -> Dict[str, Any]:
        """
        Schedule a Windows shutdown or restart with configurable delay.
        Uses genuine Windows shutdown.exe /s or /r /t <delay> so it can also be cancelled via shutdown /a.
        """
        delay_seconds = max(0, min(int(delay_seconds), 86400))
        action_name = "restart" if restart else "shutdown"
        intended_state = "RESTARTING" if restart else "SHUTTING_DOWN"

        with self._lock:
            # If an existing shutdown is scheduled, cancel it first
            if self.shutdown_scheduled and self._os_shutdown_invoked:
                subprocess.run(["shutdown", "/a"], capture_output=True)

            if not dry_run:
                flag = "/r" if restart else "/s"
                # Enforce a minimum of 5 seconds when invoked remotely so the HTTP response & status reach the phone
                effective_delay = max(5, delay_seconds) if delay_seconds == 0 else delay_seconds
                cmd = ["shutdown", flag, "/t", str(effective_delay), "/c", reason]
                proc = subprocess.run(cmd, capture_output=True, text=True)
                if proc.returncode != 0 and "1190" not in (proc.stderr or ""):
                    return {
                        "success": False,
                        "operation": action_name,
                        "message": f"Windows rejected {action_name} command: {(proc.stderr or proc.stdout).strip()}",
                    }
                self._os_shutdown_invoked = True
                delay_seconds = effective_delay
            else:
                self._os_shutdown_invoked = False

            self.shutdown_scheduled = True
            self.shutdown_action = action_name
            self.shutdown_target_ts = time.time() + max(5, delay_seconds)
            self.shutdown_reason = reason
            self.current_state = intended_state
            self._record_intended_state(
                "POWERED_OFF_WOL_READY" if not restart else "RESTARTING"
            )

            return {
                "success": True,
                "operation": action_name,
                "power_state": intended_state,
                "delay_seconds": delay_seconds,
                "cancellable": True,
                "message": f"Windows {action_name} scheduled in {delay_seconds} seconds.",
            }

    def cancel_shutdown(self, dry_run: bool = False) -> Dict[str, Any]:
        """Cancel a pending shutdown or restart using Windows shutdown /a (AbortSystemShutdown)."""
        with self._lock:
            if not self.shutdown_scheduled and not self._os_shutdown_invoked:
                return {
                    "success": False,
                    "operation": "cancel_shutdown",
                    "message": "No active shutdown or restart is currently scheduled.",
                }

            if not dry_run and self._os_shutdown_invoked:
                subprocess.run(["shutdown", "/a"], capture_output=True, text=True)

            self.shutdown_scheduled = False
            self.shutdown_target_ts = None
            self.shutdown_action = None
            self.shutdown_reason = None
            self._os_shutdown_invoked = False
            self.current_state = "ONLINE_AWAKE"
            self._record_intended_state("ONLINE_AWAKE")

            return {
                "success": True,
                "operation": "cancel_shutdown",
                "power_state": "ONLINE_AWAKE",
                "message": "Scheduled Windows shutdown/restart has been cancelled.",
            }

    def sleep_pc(self, dry_run: bool = False) -> Dict[str, Any]:
        """Put Windows into Sleep mode using powrprof.SetSuspendState(0, 0, 0)."""
        if not self._capabilities["sleep_supported"]:
            return {
                "success": False,
                "operation": "sleep",
                "message": "Sleep state (S3/S0ix) is not reported as supported by this PC's firmware.",
            }

        self._record_intended_state("SLEEPING")
        if not dry_run:
            # Delay 1.2s in a background thread so HTTP response returns cleanly to the mobile app first
            def _do_sleep() -> None:
                time.sleep(1.2)
                ctypes.windll.powrprof.SetSuspendState(0, 0, 0)

            threading.Thread(target=_do_sleep, daemon=True).start()

        return {
            "success": True,
            "operation": "sleep",
            "power_state": "SLEEPING",
            "message": "PC is entering Sleep mode. Last known status saved as SLEEPING.",
        }

    def hibernate_pc(self, dry_run: bool = False) -> Dict[str, Any]:
        """Put Windows into Hibernate mode (S4) when supported and enabled."""
        self._capabilities = self._query_power_capabilities()
        if not self._capabilities["hibernation_supported"]:
            return {
                "success": False,
                "operation": "hibernate",
                "supported": False,
                "message": (
                    "Hibernation (S4) is currently disabled or unsupported on this PC "
                    "(hiberfil.sys not present). Enable it via 'powercfg /hibernate on' in an elevated prompt."
                ),
            }

        self._record_intended_state("HIBERNATING")
        if not dry_run:
            def _do_hibernate() -> None:
                time.sleep(1.2)
                ctypes.windll.powrprof.SetSuspendState(1, 0, 0)

            threading.Thread(target=_do_hibernate, daemon=True).start()

        return {
            "success": True,
            "operation": "hibernate",
            "supported": True,
            "power_state": "HIBERNATING",
            "message": "PC is entering Hibernate mode.",
        }

    def logout_session(self, dry_run: bool = False) -> Dict[str, Any]:
        """Sign out of the current Windows account using ExitWindowsEx(EWX_LOGOFF, 0)."""
        self._record_intended_state("ONLINE_AWAKE")
        if not dry_run:
            def _do_logoff() -> None:
                time.sleep(1.2)
                ctypes.windll.user32.ExitWindowsEx(0, 0)

            threading.Thread(target=_do_logoff, daemon=True).start()

        return {
            "success": True,
            "operation": "logout",
            "power_state": "ONLINE_AWAKE",
            "message": "Signing out of the current Windows user session.",
        }


power_manager = PowerManager()
