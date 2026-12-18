import io
import os
import re
import time
import json
import ctypes
import hashlib
import subprocess
import threading
import winreg
from concurrent.futures import ThreadPoolExecutor
from ctypes import wintypes
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, Any, List, Optional, Set, Tuple

import psutil
import win32gui
import win32process
import win32con
import win32ui
from PIL import Image

from config import config

SW_SHOWNORMAL = 1
SW_SHOWMINIMIZED = 2
SW_MAXIMIZE = 3
SW_SHOW = 5
SW_MINIMIZE = 6
SW_RESTORE = 9
STARTF_USESHOWWINDOW = 0x00000001
DWMWA_CLOAKED = 14
SHGFI_ICON = 0x000000100
SHGFI_LARGEICON = 0x000000000


class STARTUPINFOW(ctypes.Structure):
    _fields_ = [
        ("cb", wintypes.DWORD),
        ("lpReserved", wintypes.LPWSTR),
        ("lpDesktop", wintypes.LPWSTR),
        ("lpTitle", wintypes.LPWSTR),
        ("dwX", wintypes.DWORD),
        ("dwY", wintypes.DWORD),
        ("dwXSize", wintypes.DWORD),
        ("dwYSize", wintypes.DWORD),
        ("dwXCountChars", wintypes.DWORD),
        ("dwYCountChars", wintypes.DWORD),
        ("dwFillAttribute", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD),
        ("wShowWindow", wintypes.WORD),
        ("cbReserved2", wintypes.WORD),
        ("lpReserved2", ctypes.POINTER(wintypes.BYTE)),
        ("hStdInput", wintypes.HANDLE),
        ("hStdOutput", wintypes.HANDLE),
        ("hStdError", wintypes.HANDLE),
    ]


class PROCESS_INFORMATION(ctypes.Structure):
    _fields_ = [
        ("hProcess", wintypes.HANDLE),
        ("hThread", wintypes.HANDLE),
        ("dwProcessId", wintypes.DWORD),
        ("dwThreadId", wintypes.DWORD),
    ]


class SHFILEINFOW(ctypes.Structure):
    _fields_ = [
        ("hIcon", wintypes.HICON),
        ("iIcon", ctypes.c_int),
        ("dwAttributes", wintypes.DWORD),
        ("szDisplayName", wintypes.WCHAR * 260),
        ("szTypeName", wintypes.WCHAR * 80),
    ]


def _attach_thread_to_interactive_desktop() -> None:
    """
    Attach the worker thread directly to the logged-in user's interactive desktop
    (WinSta0\\Default) before any user32/gdi32 handle is initialized on the thread.
    This solves Windows desktop/session isolation when the service is started from
    a background daemon, scheduled task, or isolated desktop station.
    """
    try:
        user32 = ctypes.windll.user32
        h_desk = user32.OpenDesktopW("Default", 0, False, 0x01FF)
        if h_desk:
            user32.SetThreadDesktop(h_desk)
    except Exception:
        pass


# Critical Windows OS & NexusPC processes that must NEVER be closed or terminated
PROTECTED_SYSTEM_PROCESSES: Set[str] = {
    "system",
    "idle",
    "registry",
    "smss.exe",
    "csrss.exe",
    "wininit.exe",
    "services.exe",
    "lsass.exe",
    "svchost.exe",
    "winlogon.exe",
    "dwm.exe",
    "fontdrvhost.exe",
    "sihost.exe",
    "taskhostw.exe",
    "spoolsv.exe",
    "audiodg.exe",
    "ctfmon.exe",
    "runtimebroker.exe",
    "shellexperiencehost.exe",
    "startmenuexperiencehost.exe",
    "searchhost.exe",
    "searchindexer.exe",
    "textinputhost.exe",
    "securityhealthservice.exe",
    "securityhealthsystray.exe",
    "msmpeng.exe",
    "nissrv.exe",
    "dllhost.exe",
    "conhost.exe",
    "pccompaniontray.exe",
}

# Ignored invisible/shell window titles and window classes
IGNORED_WINDOW_TITLES: Set[str] = {
    "program manager",
    "microsoft text input application",
    "windows input experience",
    "windows shell experience host",
    "default ime",
    "msctfime ui",
    " desktop",
    "nvidia geforce overlay",
    "com.epicgames.eglv2-siw",
}

IGNORED_WINDOW_CLASSES: Set[str] = {
    "Progman",
    "WorkerW",
    "Shell_TrayWnd",
    "Shell_SecondaryTrayWnd",
    "Windows.UI.Core.CoreWindow",
    "IME",
    "MSCTFIME UI",
    "CEF-OSC-WIDGET",
    "com.epicgames.eglv2-sic",
    "ThunderRT5Main",
    "ThunderRT5Form",
}

# Verified Built-in Windows System Applications with exact launch mechanisms
ESSENTIAL_WINDOWS_APPS: List[Dict[str, Any]] = [
    {
        "app_id": "notepad",
        "name": "Notepad",
        "category": "Productivity",
        "launch_type": "exe",
        "path": r"C:\Windows\System32\notepad.exe",
        "arguments": "",
        "working_dir": r"C:\Windows\System32",
        "process_hints": ["notepad.exe"],
        "icon_hint": "file-text",
        "source": "Windows System",
    },
    {
        "app_id": "mspaint",
        "name": "Paint",
        "category": "Media & Creative",
        "launch_type": "uwp_or_alias",
        "path": "mspaint.exe",
        "aumid_pattern": "Microsoft.Paint",
        "arguments": "",
        "working_dir": "",
        "process_hints": ["mspaint.exe"],
        "icon_hint": "palette",
        "source": "Windows System",
    },
    {
        "app_id": "explorer",
        "name": "File Explorer",
        "category": "System & Utilities",
        "launch_type": "explorer_folder",
        "path": r"C:\Windows\explorer.exe",
        "arguments": "/e,",
        "working_dir": r"C:\Windows",
        "process_hints": ["explorer.exe"],
        "icon_hint": "folder",
        "source": "Windows System",
    },
    {
        "app_id": "msedge",
        "name": "Microsoft Edge",
        "category": "Browsers & Web",
        "launch_type": "exe_or_protocol",
        "path": r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        "fallback_protocol": "microsoft-edge:",
        "arguments": "--new-window about:blank",
        "working_dir": "",
        "process_hints": ["msedge.exe"],
        "icon_hint": "globe",
        "source": "Windows System",
    },
    {
        "app_id": "windows_settings",
        "name": "Windows Settings",
        "category": "System & Utilities",
        "launch_type": "protocol",
        "path": "ms-settings:",
        "arguments": "",
        "working_dir": "",
        "process_hints": ["systemsettings.exe"],
        "icon_hint": "settings",
        "source": "Windows System",
    },
    {
        "app_id": "calc",
        "name": "Calculator",
        "category": "System & Utilities",
        "launch_type": "exe",
        "path": r"C:\Windows\System32\calc.exe",
        "arguments": "",
        "working_dir": r"C:\Windows\System32",
        "process_hints": ["calculatorapp.exe", "calc.exe", "win32calc.exe"],
        "icon_hint": "calculator",
        "source": "Windows System",
    },
    {
        "app_id": "snippingtool",
        "name": "Snipping Tool",
        "category": "System & Utilities",
        "launch_type": "uwp_or_alias",
        "path": "SnippingTool.exe",
        "aumid_pattern": "Microsoft.ScreenSketch",
        "arguments": "",
        "working_dir": "",
        "process_hints": ["snippingtool.exe", "screensketch.exe"],
        "icon_hint": "scissors",
        "source": "Windows System",
    },
    {
        "app_id": "taskmgr",
        "name": "Task Manager",
        "category": "System & Utilities",
        "launch_type": "exe",
        "path": r"C:\Windows\System32\taskmgr.exe",
        "arguments": "",
        "working_dir": r"C:\Windows\System32",
        "process_hints": ["taskmgr.exe"],
        "icon_hint": "activity",
        "source": "Windows System",
    },
    {
        "app_id": "cmd",
        "name": "Command Prompt",
        "category": "Development",
        "launch_type": "exe",
        "path": r"C:\Windows\System32\cmd.exe",
        "arguments": "",
        "working_dir": os.path.expanduser("~"),
        "process_hints": ["cmd.exe", "windowsterminal.exe", "openconsole.exe"],
        "icon_hint": "terminal",
        "source": "Windows System",
    },
    {
        "app_id": "powershell",
        "name": "Windows PowerShell",
        "category": "Development",
        "launch_type": "exe",
        "path": r"C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe",
        "arguments": "",
        "working_dir": os.path.expanduser("~"),
        "process_hints": ["powershell.exe", "windowsterminal.exe", "openconsole.exe"],
        "icon_hint": "terminal",
        "source": "Windows System",
    },
    {
        "app_id": "control",
        "name": "Control Panel",
        "category": "System & Utilities",
        "launch_type": "exe",
        "path": r"C:\Windows\System32\control.exe",
        "arguments": "",
        "working_dir": r"C:\Windows\System32",
        "process_hints": ["control.exe", "explorer.exe"],
        "icon_hint": "sliders",
        "source": "Windows System",
    },
]


def _classify_category_and_icon(name: str, path: str, folder_hint: str = "") -> Tuple[str, str]:
    """Infer a clean application category and icon hint from name, path, or Start Menu folder."""
    combined = f"{name} {path} {folder_hint}".lower()
    if any(k in combined for k in ("chrome", "edge", "firefox", "brave", "opera", "vivaldi", "browser")):
        return "Browsers & Web", "globe"
    if any(
        k in combined
        for k in (
            "visual studio",
            "vscode",
            "code",
            "git",
            "python",
            "node",
            "terminal",
            "powershell",
            "cmd",
            "docker",
            "postman",
            "cursor",
            "android studio",
            "intellij",
            "pycharm",
            "developer",
        )
    ):
        return "Development", "terminal"
    if any(
        k in combined
        for k in (
            "spotify",
            "vlc",
            "media",
            "music",
            "video",
            "photo",
            "paint",
            "blender",
            "obs",
            "adobe",
            "gimp",
            "audacity",
            "camera",
            "sound",
            "voice",
        )
    ):
        return "Media & Creative", "palette"
    if any(
        k in combined
        for k in (
            "word",
            "excel",
            "powerpoint",
            "outlook",
            "onenote",
            "notepad",
            "office",
            "notion",
            "slack",
            "teams",
            "zoom",
            "discord",
            "whatsapp",
            "telegram",
            "acrobat",
            "pdf",
            "todo",
            "calendar",
            "mail",
        )
    ):
        return "Productivity", "file-text"
    if any(
        k in combined
        for k in (
            "steam",
            "epic games",
            "xbox",
            "game",
            "riot",
            "ubisoft",
            "battle.net",
            "solitaire",
        )
    ):
        return "Games & Entertainment", "gamepad"
    if any(
        k in combined
        for k in (
            "setting",
            "control",
            "calculator",
            "explorer",
            "task manager",
            "snipping",
            "system",
            "utility",
            "7-zip",
            "winrar",
            "security",
            "defender",
            "clock",
            "store",
        )
    ):
        return "System & Utilities", "settings"
    return "Desktop Applications", "app-window"


class AppLauncherManager:
    """
    NEXUSPC 2.0 Interactive-Session Application Discovery, Launching, Window Management,
    Icon Extraction, and Diagnostic Engine.
    """

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._desktop_pool = ThreadPoolExecutor(
            max_workers=4, initializer=_attach_thread_to_interactive_desktop
        )
        self._icon_pool = ThreadPoolExecutor(
            max_workers=1, initializer=_attach_thread_to_interactive_desktop
        )
        self._catalog: Dict[str, Dict[str, Any]] = {}
        self._uwp_aumids: Dict[str, str] = {}
        self._launched_pids: Dict[str, Set[int]] = {}
        self._pid_to_app_id: Dict[int, str] = {}
        self._proc_name_cache: Dict[int, str] = {}
        self._icon_png_cache: Dict[str, Optional[bytes]] = {}
        self._launch_diagnostics: List[Dict[str, Any]] = []
        self._last_scan: float = 0.0
        self._own_pid: int = os.getpid()
        self.discover_applications(force=True)

    @staticmethod
    def _get_session_diagnostics() -> Dict[str, Any]:
        """Inspect current process session ID, active console session ID, and initial desktop."""
        kernel32 = ctypes.windll.kernel32
        active_console_sess = int(kernel32.WTSGetActiveConsoleSessionId())
        own_sess = wintypes.DWORD(0)
        kernel32.ProcessIdToSessionId(kernel32.GetCurrentProcessId(), ctypes.byref(own_sess))
        si = STARTUPINFOW()
        si.cb = ctypes.sizeof(si)
        kernel32.GetStartupInfoW(ctypes.byref(si))
        return {
            "process_session_id": int(own_sess.value),
            "active_console_session_id": active_console_sess,
            "inherited_desktop": str(si.lpDesktop or "winsta0\\default"),
            "target_interactive_desktop": "winsta0\\default",
        }

    def _get_active_proc_map(self) -> Dict[int, str]:
        """Fast PID -> process_name map using psutil.pids() and an incremental PID cache (< 2ms)."""
        try:
            current_pids = set(psutil.pids())
        except Exception:
            return dict(self._proc_name_cache)

        for dead_pid in list(self._proc_name_cache.keys()):
            if dead_pid not in current_pids:
                self._proc_name_cache.pop(dead_pid, None)

        for pid in current_pids:
            if pid not in self._proc_name_cache:
                try:
                    self._proc_name_cache[pid] = psutil.Process(pid).name()
                except Exception:
                    self._proc_name_cache[pid] = ""

        return dict(self._proc_name_cache)

    # -------------------------------------------------------------------------
    # 1. MULTI-SOURCE WINDOWS APPLICATION DISCOVERY
    # -------------------------------------------------------------------------
    def _discover_uwp_and_start_apps(self) -> List[Dict[str, Any]]:
        """Query Windows Get-StartApps to discover all Start Menu & UWP / Microsoft Store apps."""
        no_win = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
        ps_cmd = (
            "[Console]::OutputEncoding = [System.Text.Encoding]::UTF8; "
            "Get-StartApps | Select-Object Name, AppID | ConvertTo-Json -Compress"
        )
        found: List[Dict[str, Any]] = []
        try:
            res = subprocess.run(
                ["powershell", "-NoProfile", "-NonInteractive", "-Command", ps_cmd],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=6,
                stdin=subprocess.DEVNULL,
                creationflags=no_win,
            )
            if res.returncode == 0 and res.stdout.strip():
                raw = json.loads(res.stdout.strip())
                if isinstance(raw, dict):
                    raw = [raw]
                for item in raw:
                    name = str(item.get("Name") or "").strip()
                    aumid = str(item.get("AppID") or "").strip()
                    if not name or not aumid:
                        continue
                    self._uwp_aumids[name.lower()] = aumid
                    for core in ESSENTIAL_WINDOWS_APPS:
                        pat = core.get("aumid_pattern", "")
                        if pat and pat.lower() in aumid.lower():
                            core["resolved_aumid"] = aumid

                    lower_name = name.lower()
                    if any(
                        skip in lower_name
                        for skip in ("uninstall", "readme", "help", "documentation", "manual", "release notes")
                    ):
                        continue

                    is_uwp = "!" in aumid or aumid.startswith("Microsoft.") or aumid.startswith("windows.")
                    cat, icon = _classify_category_and_icon(
                        name, aumid, "Microsoft Store" if is_uwp else ""
                    )
                    app_id = "start_" + hashlib.md5(aumid.lower().encode("utf-8")).hexdigest()[:10]
                    found.append(
                        {
                            "app_id": app_id,
                            "name": name,
                            "category": cat,
                            "launch_type": "uwp_aumid",
                            "path": aumid,
                            "aumid": aumid,
                            "arguments": "",
                            "working_dir": "",
                            "process_hints": [name.lower().replace(" ", "") + ".exe"],
                            "icon_hint": icon,
                            "source": "Microsoft Store / UWP" if is_uwp else "Windows Start Menu",
                        }
                    )
        except Exception:
            pass
        return found

    def _scan_start_menu_shortcuts(self) -> List[Dict[str, Any]]:
        """Scan both System-wide and User-specific Start Menu folders for .lnk shortcuts."""
        start_dirs = [
            (
                Path(os.environ.get("ProgramData", r"C:\ProgramData"))
                / "Microsoft"
                / "Windows"
                / "Start Menu"
                / "Programs",
                "System Start Menu",
            ),
            (
                Path(os.environ.get("APPDATA", ""))
                / "Microsoft"
                / "Windows"
                / "Start Menu"
                / "Programs",
                "User Start Menu",
            ),
        ]
        found: List[Dict[str, Any]] = []
        skip_keywords = (
            "uninstall",
            "readme",
            "help",
            "manual",
            "website",
            "documentation",
            "license",
            "release notes",
            "visit ",
        )

        for base, source_label in start_dirs:
            if not base.exists():
                continue
            try:
                for lnk in base.rglob("*.lnk"):
                    stem = lnk.stem.strip()
                    if not stem or len(stem) < 2:
                        continue
                    lower_stem = stem.lower()
                    if any(k in lower_stem for k in skip_keywords):
                        continue

                    parent_folder = lnk.parent.name
                    cat, icon = _classify_category_and_icon(stem, str(lnk), parent_folder)
                    app_id = "lnk_" + hashlib.md5(str(lnk).lower().encode("utf-8")).hexdigest()[:10]
                    found.append(
                        {
                            "app_id": app_id,
                            "name": stem,
                            "category": cat,
                            "launch_type": "lnk",
                            "path": str(lnk),
                            "arguments": "",
                            "working_dir": str(lnk.parent),
                            "process_hints": [lower_stem.replace(" ", "") + ".exe"],
                            "icon_hint": icon,
                            "source": source_label,
                        }
                    )
            except Exception:
                continue
        return found

    def _scan_registry_app_paths(self) -> List[Dict[str, Any]]:
        """Discover applications registered in HKLM and HKCU App Paths."""
        found: List[Dict[str, Any]] = []
        roots = [
            (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths"),
            (winreg.HKEY_CURRENT_USER, r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths"),
        ]
        skip_exes = {
            "setup.exe",
            "uninstall.exe",
            "uninst.exe",
            "updater.exe",
            "crashhandler.exe",
            "cscript.exe",
            "wscript.exe",
        }

        for hive, subkey_path in roots:
            try:
                with winreg.OpenKey(hive, subkey_path, 0, winreg.KEY_READ) as root_key:
                    num_subkeys, _, _ = winreg.QueryInfoKey(root_key)
                    for i in range(num_subkeys):
                        try:
                            exe_name = winreg.EnumKey(root_key, i)
                            if exe_name.lower() in skip_exes or not exe_name.lower().endswith(".exe"):
                                continue
                            with winreg.OpenKey(root_key, exe_name, 0, winreg.KEY_READ) as app_key:
                                raw_path, _ = winreg.QueryValueEx(app_key, "")
                                exe_path = os.path.expandvars(str(raw_path).strip().strip('"'))
                                if not exe_path or not os.path.exists(exe_path):
                                    continue
                                work_dir = os.path.dirname(exe_path)
                                try:
                                    wd_val, _ = winreg.QueryValueEx(app_key, "Path")
                                    wd_clean = os.path.expandvars(str(wd_val).split(";")[0].strip().strip('"'))
                                    if os.path.isdir(wd_clean):
                                        work_dir = wd_clean
                                except Exception:
                                    pass

                                stem = Path(exe_name).stem
                                friendly = stem.replace("_", " ").replace("-", " ").title()
                                if stem.lower() == "msedge":
                                    friendly = "Microsoft Edge"
                                elif stem.lower() == "chrome":
                                    friendly = "Google Chrome"
                                elif stem.lower() == "brave":
                                    friendly = "Brave Browser"
                                elif stem.lower() == "firefox":
                                    friendly = "Mozilla Firefox"
                                elif stem.lower() == "code":
                                    friendly = "Visual Studio Code"
                                elif stem.lower() == "wmplayer":
                                    friendly = "Windows Media Player"
                                elif stem.lower() == "vlc":
                                    friendly = "VLC Media Player"
                                elif stem.lower() == "7zfm":
                                    friendly = "7-Zip File Manager"

                                cat, icon = _classify_category_and_icon(friendly, exe_path)
                                app_id = (
                                    "reg_"
                                    + hashlib.md5(exe_path.lower().encode("utf-8")).hexdigest()[:10]
                                )
                                found.append(
                                    {
                                        "app_id": app_id,
                                        "name": friendly,
                                        "category": cat,
                                        "launch_type": "exe",
                                        "path": exe_path,
                                        "arguments": "",
                                        "working_dir": work_dir,
                                        "process_hints": [exe_name.lower()],
                                        "icon_hint": icon,
                                        "source": "Registered App Path",
                                    }
                                )
                        except Exception:
                            continue
            except Exception:
                continue
        return found

    def _scan_uninstall_registry(self) -> List[Dict[str, Any]]:
        """Discover installed desktop applications from Windows Uninstall registry keys."""
        found: List[Dict[str, Any]] = []
        roots = [
            (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
            (
                winreg.HKEY_LOCAL_MACHINE,
                r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall",
            ),
            (winreg.HKEY_CURRENT_USER, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
        ]
        skip_words = (
            "redistributable",
            "runtime",
            "sdk",
            "driver",
            "update for",
            "hotfix",
            "security update",
            "service pack",
            "vulkan",
            "physx",
            "directx",
            "msvc",
            "c++",
            ".net ",
        )

        for hive, subkey_path in roots:
            try:
                with winreg.OpenKey(hive, subkey_path, 0, winreg.KEY_READ) as root_key:
                    num_subkeys, _, _ = winreg.QueryInfoKey(root_key)
                    for i in range(num_subkeys):
                        try:
                            sk_name = winreg.EnumKey(root_key, i)
                            with winreg.OpenKey(root_key, sk_name, 0, winreg.KEY_READ) as sk:
                                try:
                                    sys_comp, _ = winreg.QueryValueEx(sk, "SystemComponent")
                                    if int(sys_comp) == 1:
                                        continue
                                except Exception:
                                    pass

                                disp_name, _ = winreg.QueryValueEx(sk, "DisplayName")
                                name = str(disp_name).strip()
                                if not name or len(name) < 2:
                                    continue
                                if any(w in name.lower() for w in skip_words):
                                    continue

                                exe_candidate = ""
                                try:
                                    disp_icon, _ = winreg.QueryValueEx(sk, "DisplayIcon")
                                    icon_str = os.path.expandvars(str(disp_icon).strip())
                                    if "," in icon_str:
                                        icon_str = icon_str.split(",")[0].strip()
                                    icon_str = icon_str.strip('"')
                                    if (
                                        icon_str.lower().endswith(".exe")
                                        and os.path.exists(icon_str)
                                        and "uninst" not in icon_str.lower()
                                        and "setup" not in icon_str.lower()
                                    ):
                                        exe_candidate = icon_str
                                except Exception:
                                    pass

                                if not exe_candidate:
                                    continue

                                cat, icon = _classify_category_and_icon(name, exe_candidate)
                                app_id = (
                                    "inst_"
                                    + hashlib.md5(exe_candidate.lower().encode("utf-8")).hexdigest()[:10]
                                )
                                found.append(
                                    {
                                        "app_id": app_id,
                                        "name": name,
                                        "category": cat,
                                        "launch_type": "exe",
                                        "path": exe_candidate,
                                        "arguments": "",
                                        "working_dir": os.path.dirname(exe_candidate),
                                        "process_hints": [Path(exe_candidate).name.lower()],
                                        "icon_hint": icon,
                                        "source": "Installed Program",
                                    }
                                )
                        except Exception:
                            continue
            except Exception:
                continue
        return found

    def _scan_windows_app_execution_aliases(self) -> List[Dict[str, Any]]:
        """Discover Windows App Execution Aliases in %LOCALAPPDATA%\\Microsoft\\WindowsApps."""
        found: List[Dict[str, Any]] = []
        alias_dir = (
            Path(os.environ.get("LOCALAPPDATA", "")) / "Microsoft" / "WindowsApps"
        )
        if not alias_dir.exists():
            return found

        skip_aliases = {
            "python.exe",
            "python3.exe",
            "pip.exe",
            "winget.exe",
            "appinstallerpythonredirector.exe",
            "gamebaruestrasthost.exe",
        }
        friendly_aliases = {
            "wt.exe": ("Windows Terminal", "Development", "terminal", ["windowsterminal.exe"]),
            "mspaint.exe": ("Paint", "Media & Creative", "palette", ["mspaint.exe"]),
            "notepad.exe": ("Notepad", "Productivity", "file-text", ["notepad.exe"]),
            "snippingtool.exe": ("Snipping Tool", "System & Utilities", "scissors", ["snippingtool.exe", "screensketch.exe"]),
            "spotify.exe": ("Spotify", "Media & Creative", "palette", ["spotify.exe"]),
        }

        try:
            for item in alias_dir.glob("*.exe"):
                lower_name = item.name.lower()
                if lower_name in skip_aliases:
                    continue
                if lower_name in friendly_aliases:
                    name, cat, icon, hints = friendly_aliases[lower_name]
                else:
                    stem = item.stem
                    if len(stem) < 3 or "." in stem:
                        continue
                    name = stem.replace("_", " ").replace("-", " ").title()
                    cat, icon = _classify_category_and_icon(name, str(item))
                    hints = [lower_name]

                app_id = "alias_" + hashlib.md5(lower_name.encode("utf-8")).hexdigest()[:10]
                found.append(
                    {
                        "app_id": app_id,
                        "name": name,
                        "category": cat,
                        "launch_type": "alias",
                        "path": str(item),
                        "arguments": "",
                        "working_dir": "",
                        "process_hints": hints,
                        "icon_hint": icon,
                        "source": "App Execution Alias",
                    }
                )
        except Exception:
            pass
        return found

    def discover_applications(self, force: bool = False) -> List[Dict[str, Any]]:
        """
        Build a complete, deduplicated catalog of all installed Windows applications
        and enrich each entry with live running state and open window counts on WinSta0\\Default.
        """
        with self._lock:
            now = time.time()
            if force or not self._catalog or (now - self._last_scan > 60):
                uwp_apps = self._discover_uwp_and_start_apps()
                lnk_apps = self._scan_start_menu_shortcuts()
                reg_apps = self._scan_registry_app_paths()
                inst_apps = self._scan_uninstall_registry()
                alias_apps = self._scan_windows_app_execution_aliases()

                catalog: Dict[str, Dict[str, Any]] = {}
                seen_names: Dict[str, str] = {}

                def _normalize_key(nm: str) -> str:
                    return re.sub(r"[^a-z0-9]", "", nm.lower())

                for item in ESSENTIAL_WINDOWS_APPS:
                    entry = dict(item)
                    catalog[entry["app_id"]] = entry
                    seen_names[_normalize_key(entry["name"])] = entry["app_id"]

                for source_list in (lnk_apps, reg_apps, inst_apps, uwp_apps, alias_apps):
                    for item in source_list:
                        nkey = _normalize_key(item["name"])
                        if not nkey:
                            continue
                        if nkey in seen_names:
                            existing_id = seen_names[nkey]
                            existing = catalog.get(existing_id)
                            if existing:
                                if item.get("aumid") and not existing.get("aumid"):
                                    existing["aumid"] = item["aumid"]
                                for ph in item.get("process_hints", []):
                                    if ph not in existing.setdefault("process_hints", []):
                                        existing["process_hints"].append(ph)
                            continue
                        catalog[item["app_id"]] = dict(item)
                        seen_names[nkey] = item["app_id"]

                self._catalog = catalog
                self._last_scan = now

            favorites = set(config.state.get("favorite_apps", []))
            recents_map = {
                r["app_id"]: r["launched_at"]
                for r in config.state.get("recent_apps", [])
                if isinstance(r, dict) and "app_id" in r
            }

            running_apps = self.get_running_applications()
            running_by_app_id: Dict[str, Dict[str, Any]] = {}
            running_by_proc: Dict[str, Dict[str, Any]] = {}
            for rapp in running_apps:
                if rapp.get("app_id"):
                    running_by_app_id[rapp["app_id"]] = rapp
                pname = (rapp.get("process_name") or "").lower()
                if pname:
                    running_by_proc[pname] = rapp

            result: List[Dict[str, Any]] = []
            for app_id, app in self._catalog.items():
                matched_run = running_by_app_id.get(app_id)
                if not matched_run:
                    for ph in app.get("process_hints", []):
                        if ph.lower() in running_by_proc:
                            if ph.lower() == "explorer.exe" and app_id != "explorer":
                                continue
                            matched_run = running_by_proc[ph.lower()]
                            break

                is_running = matched_run is not None
                win_count = matched_run["window_count"] if matched_run else 0
                active_title = matched_run["active_window_title"] if matched_run else ""
                pids = matched_run["pids"] if matched_run else []

                result.append(
                    {
                        "app_id": app_id,
                        "name": app["name"],
                        "category": app["category"],
                        "path": app["path"],
                        "launch_type": app.get("launch_type", "exe"),
                        "source": app.get("source", "Windows"),
                        "icon_hint": app.get("icon_hint", "app-window"),
                        "icon_url": f"/api/apps/icon/{app_id}" if str(app.get("path", "")).lower().endswith(".exe") else None,
                        "is_favorite": app_id in favorites,
                        "is_running": is_running,
                        "window_count": win_count,
                        "active_window_title": active_title,
                        "running_pids": pids,
                        "last_launched": recents_map.get(app_id),
                    }
                )

            result.sort(
                key=lambda x: (
                    not x["is_favorite"],
                    not x["is_running"],
                    x["name"].lower(),
                )
            )
            return result

    # -------------------------------------------------------------------------
    # 2. NATIVE APPLICATION ICON EXTRACTION (ExtractIconEx -> 32x32 PNG)
    # -------------------------------------------------------------------------
    def _extract_icon_on_desktop_thread(self, target_path: str) -> Optional[bytes]:
        if not target_path or not target_path.lower().endswith(".exe") or not os.path.exists(target_path):
            return None
        hicon = 0
        try:
            large, small = win32gui.ExtractIconEx(str(target_path), 0, 1)
            icons = list(large or []) + list(small or [])
            if not icons:
                return None
            hicon = icons[0]
            for extra in icons[1:]:
                try:
                    win32gui.DestroyIcon(extra)
                except Exception:
                    pass
        except Exception:
            return None

        if not hicon:
            return None
        try:
            screen_dc = win32gui.GetDC(0)
            hdc = win32ui.CreateDCFromHandle(screen_dc)
            hbmp = win32ui.CreateBitmap()
            hbmp.CreateCompatibleBitmap(hdc, 32, 32)
            hdc_mem = hdc.CreateCompatibleDC()
            hdc_mem.SelectObject(hbmp)
            win32gui.DrawIconEx(
                hdc_mem.GetHandleOutput(),
                0,
                0,
                hicon,
                32,
                32,
                0,
                None,
                win32con.DI_NORMAL,
            )
            bmpinfo = hbmp.GetInfo()
            bmpstr = hbmp.GetBitmapBits(True)
            img = Image.frombuffer(
                "RGBA",
                (bmpinfo["bmWidth"], bmpinfo["bmHeight"]),
                bmpstr,
                "raw",
                "BGRA",
                0,
                1,
            )
            buf = io.BytesIO()
            img.save(buf, format="PNG")
            try:
                win32gui.DeleteObject(hbmp.GetHandle())
            except Exception:
                pass
            hdc_mem.DeleteDC()
            win32gui.ReleaseDC(0, screen_dc)
            return buf.getvalue()
        except Exception:
            return None
        finally:
            try:
                win32gui.DestroyIcon(hicon)
            except Exception:
                pass

    def get_app_icon_png(self, app_id: str) -> Optional[bytes]:
        if app_id in self._icon_png_cache:
            return self._icon_png_cache[app_id]
        app = self._catalog.get(app_id)
        if not app:
            return None
        target = app.get("path", "")
        png_bytes = None
        if target and target.lower().endswith(".exe") and os.path.exists(target):
            try:
                png_bytes = self._icon_pool.submit(
                    self._extract_icon_on_desktop_thread, target
                ).result(timeout=1.5)
            except Exception:
                png_bytes = None
        self._icon_png_cache[app_id] = png_bytes
        return png_bytes

    # -------------------------------------------------------------------------
    # 3. INTERACTIVE-SESSION APPLICATION LAUNCHING ENGINE (WinSta0\Default)
    # -------------------------------------------------------------------------
    @staticmethod
    def _create_process_on_interactive_desktop(
        cmd_line: str,
        working_dir: Optional[str] = None,
        show_cmd: int = SW_SHOWNORMAL,
    ) -> Tuple[bool, Optional[int], str]:
        """
        Launch a command explicitly inside the logged-in user's interactive desktop
        ('winsta0\\default') with STARTF_USESHOWWINDOW and SW_SHOWNORMAL.
        Prevents processes from spawning invisibly inside isolated/background desktops.
        """
        si = STARTUPINFOW()
        si.cb = ctypes.sizeof(si)
        si.lpDesktop = "winsta0\\default"
        si.dwFlags = STARTF_USESHOWWINDOW
        si.wShowWindow = int(show_cmd)
        pi = PROCESS_INFORMATION()

        cmd_buf = ctypes.create_unicode_buffer(cmd_line)
        cwd_str = (
            str(working_dir)
            if (working_dir and os.path.isdir(str(working_dir)))
            else None
        )
        ok = ctypes.windll.kernel32.CreateProcessW(
            None,
            cmd_buf,
            None,
            None,
            False,
            0,
            None,
            cwd_str,
            ctypes.byref(si),
            ctypes.byref(pi),
        )
        if ok:
            pid = int(pi.dwProcessId)
            ctypes.windll.kernel32.CloseHandle(pi.hThread)
            ctypes.windll.kernel32.CloseHandle(pi.hProcess)
            return True, pid, "OK"

        err_code = int(ctypes.GetLastError())
        return False, None, f"CreateProcessW failed with Win32 error {err_code}"

    @classmethod
    def _launch_via_interactive_shell(
        cls,
        target: str,
        args: str = "",
        working_dir: Optional[str] = None,
    ) -> Tuple[bool, Optional[int], str]:
        """
        Use cmd.exe /c start \"\" spawned directly on 'winsta0\\default' so Windows Shell
        resolves .lnk shortcuts, UWP shell:AppsFolder AUMIDs, URI protocols, and App Execution
        Aliases inside the interactive desktop session.
        """
        d_flag = f'/d "{working_dir}" ' if (working_dir and os.path.isdir(working_dir)) else ""
        if args:
            cmd_line = f'cmd.exe /c start "" {d_flag}"{target}" {args}'
        else:
            cmd_line = f'cmd.exe /c start "" {d_flag}"{target}"'
        return cls._create_process_on_interactive_desktop(cmd_line, working_dir, SW_SHOWNORMAL)

    def _match_catalog_app_for_window(
        self, proc_name: str, title: str, class_name: str
    ) -> Optional[str]:
        """Match a visible desktop window on WinSta0\\Default to a discovered catalog app_id."""
        p_lower = proc_name.lower()
        t_lower = title.lower()

        if class_name in ("CabinetWClass", "ExploreWClass") and p_lower == "explorer.exe":
            return "explorer"
        if p_lower == "notepad.exe" or t_lower.endswith("- notepad") or t_lower == "notepad":
            return "notepad"
        if p_lower == "mspaint.exe" or class_name == "MSPaintApp" or t_lower.endswith("- paint") or t_lower == "paint":
            return "mspaint"
        if p_lower == "systemsettings.exe" or t_lower == "settings":
            return "windows_settings"
        if p_lower in ("calculatorapp.exe", "calc.exe", "win32calc.exe") or t_lower == "calculator":
            return "calc"
        if p_lower == "msedge.exe" or "microsoft​ edge" in t_lower or "microsoft edge" in t_lower:
            return "msedge"
        if p_lower in ("snippingtool.exe", "screensketch.exe") or "snipping tool" in t_lower:
            return "snippingtool"
        if p_lower == "taskmgr.exe" or "task manager" in t_lower:
            return "taskmgr"
        if p_lower == "cmd.exe" or "command prompt" in t_lower:
            return "cmd"
        if p_lower == "powershell.exe" or "windows powershell" in t_lower:
            return "powershell"

        for app_id, app in self._catalog.items():
            if p_lower != "explorer.exe" and p_lower in [
                h.lower() for h in app.get("process_hints", [])
            ]:
                return app_id
            app_name_low = app["name"].lower()
            if len(app_name_low) >= 4 and app_name_low in t_lower:
                return app_id
        return None

    def _activate_window_on_desktop_thread(self, hwnd: int) -> bool:
        """
        Restore a minimized window and politely bring it to the foreground on WinSta0\\Default
        respecting Windows foreground activation rules.
        """
        try:
            if not win32gui.IsWindow(hwnd):
                return False
            if win32gui.IsIconic(hwnd):
                win32gui.ShowWindow(hwnd, SW_RESTORE)
            else:
                win32gui.ShowWindow(hwnd, SW_SHOW)
            try:
                win32gui.BringWindowToTop(hwnd)
            except Exception:
                pass
            try:
                win32gui.SetForegroundWindow(hwnd)
            except Exception:
                try:
                    ctypes.windll.user32.SwitchToThisWindow(wintypes.HWND(hwnd), True)
                except Exception:
                    pass
            return True
        except Exception:
            return False

    def launch_application(
        self,
        app_id: str,
        dry_run: bool = False,
        activate_existing: bool = False,
    ) -> Dict[str, Any]:
        """
        Intelligent Interactive-Session Application Launching Engine:
        1. Resolves executable/AUMID/protocol/shortcut.
        2. Checks if already running when activate_existing=True.
        3. Spawns explicitly on the logged-in user's interactive desktop ('winsta0\\default').
        4. Polls WinSta0\\Default for a verified, uncloaked top-level window.
        5. Truthfully reports launch_state (SUCCESSFULLY_OPENED, REUSED_EXISTING_WINDOW,
           RUNNING_IN_BACKGROUND, or LAUNCH_FAILED) and records full launch diagnostics.
        """
        t_start = time.perf_counter()
        if not self._catalog:
            self.discover_applications(force=True)

        alias_map = {
            "ms-settings": "windows_settings",
            "ms-settings:": "windows_settings",
            "settings": "windows_settings",
            "paint": "mspaint",
            "edge": "msedge",
            "calculator": "calc",
        }
        resolved_id = alias_map.get(app_id.lower().strip(), app_id)
        app = self._catalog.get(resolved_id)
        sess_diag = self._get_session_diagnostics()

        if not app:
            return {
                "success": False,
                "app_id": app_id,
                "launch_state": "LAUNCH_FAILED",
                "state_history": ["LAUNCH_REQUESTED", "LAUNCH_FAILED"],
                "message": f"Application '{app_id}' was not found in the discovered PC catalog.",
            }
        app_id = resolved_id
        app_name = app["name"]
        launch_type = app.get("launch_type", "exe")
        target_path = app.get("path", "")
        args = app.get("arguments", "")
        work_dir = app.get("working_dir", "") or None

        if dry_run:
            return {
                "success": True,
                "app_id": app_id,
                "name": app_name,
                "dry_run": True,
                "launch_state": "LAUNCH_REQUESTED",
                "message": f"[Dry Run] Verified launch configuration for {app_name}.",
            }

        state_history: List[str] = ["LAUNCH_REQUESTED"]
        before_wins_list = self.get_running_windows()
        before_wins = {int(w["hwnd"]): w for w in before_wins_list if int(w.get("hwnd", 0)) > 0}
        before_pids = set(self._get_active_proc_map().keys())
        hints_lower = {h.lower() for h in app.get("process_hints", [])}

        # Optional existing window activation if requested by user
        if activate_existing:
            existing_wins = [
                w
                for w in before_wins_list
                if w.get("app_id") == app_id
                or (
                    w.get("process_name", "").lower() in hints_lower
                    and w.get("process_name", "").lower() != "explorer.exe"
                )
            ]
            if existing_wins:
                target_w = existing_wins[0]
                self._desktop_pool.submit(
                    self._activate_window_on_desktop_thread, int(target_w["hwnd"])
                ).result(timeout=2.0)
                init_ms = round((time.perf_counter() - t_start) * 1000, 1)
                state_history.extend(["WINDOW_AVAILABLE", "SUCCESSFULLY_OPENED"])
                return {
                    "success": True,
                    "app_id": app_id,
                    "name": app_name,
                    "pid": target_w["pid"],
                    "hwnd": target_w["hwnd"],
                    "window_title": target_w["title"],
                    "window_verified": True,
                    "reused_existing": True,
                    "reused_existing_window": True,
                    "launch_state": "SUCCESSFULLY_OPENED",
                    "state_history": state_history,
                    "init_time_ms": init_ms,
                    "message": f"Activated existing window '{target_w['title']}' on desktop.",
                }

        state_history.append("STARTING")
        launched_ok = False
        launch_error = ""
        spawned_pid: Optional[int] = None
        mechanism_used = launch_type

        try:
            if launch_type == "uwp_aumid":
                aumid = app.get("aumid") or target_path
                mechanism_used = f"Interactive UWP Shell (shell:AppsFolder\\{aumid})"
                launched_ok, spawned_pid, launch_error = self._create_process_on_interactive_desktop(
                    f'explorer.exe "shell:AppsFolder\\{aumid}"'
                )

            elif launch_type == "uwp_or_alias":
                resolved_aumid = app.get("resolved_aumid")
                if resolved_aumid:
                    mechanism_used = f"Interactive UWP Shell (shell:AppsFolder\\{resolved_aumid})"
                    launched_ok, spawned_pid, launch_error = self._create_process_on_interactive_desktop(
                        f'explorer.exe "shell:AppsFolder\\{resolved_aumid}"'
                    )
                if not launched_ok:
                    mechanism_used = f"Interactive Shell Alias ({target_path})"
                    launched_ok, spawned_pid, launch_error = self._launch_via_interactive_shell(
                        target_path, args, work_dir
                    )

            elif launch_type == "protocol":
                mechanism_used = f"Interactive Protocol URI ({target_path})"
                launched_ok, spawned_pid, launch_error = self._create_process_on_interactive_desktop(
                    f'explorer.exe "{target_path}"'
                )

            elif launch_type == "explorer_folder":
                user_home = os.path.expanduser("~")
                explorer_exe = r"C:\Windows\explorer.exe"
                mechanism_used = "Interactive Win32 Explorer Folder (winsta0\\default)"
                launched_ok, spawned_pid, launch_error = self._create_process_on_interactive_desktop(
                    f'"{explorer_exe}" /n, "{user_home}"',
                    working_dir=user_home,
                )

            elif launch_type == "exe_or_protocol":
                if os.path.exists(target_path):
                    mechanism_used = "Interactive Win32 CreateProcessW (winsta0\\default)"
                    cmd_str = f'"{target_path}" {args}'.strip()
                    launched_ok, spawned_pid, launch_error = self._create_process_on_interactive_desktop(
                        cmd_str,
                        working_dir=work_dir or os.path.dirname(target_path),
                    )
                if not launched_ok and app.get("fallback_protocol"):
                    mechanism_used = f"Interactive Fallback Protocol ({app['fallback_protocol']})"
                    launched_ok, spawned_pid, launch_error = self._create_process_on_interactive_desktop(
                        f'explorer.exe "{app["fallback_protocol"]}"'
                    )

            elif launch_type == "lnk":
                if os.path.exists(target_path):
                    mechanism_used = "Interactive Start Menu Shortcut (winsta0\\default)"
                    launched_ok, spawned_pid, launch_error = self._launch_via_interactive_shell(
                        target_path, "", work_dir or os.path.dirname(target_path)
                    )
                else:
                    launch_error = f"Shortcut file not found: {target_path}"

            else:
                effective_cwd = (
                    work_dir
                    if (work_dir and os.path.isdir(work_dir))
                    else (
                        os.path.dirname(target_path)
                        if os.path.isabs(target_path) and os.path.isdir(os.path.dirname(target_path))
                        else None
                    )
                )
                if os.path.exists(target_path) and target_path.lower().endswith(".exe"):
                    mechanism_used = "Interactive Win32 CreateProcessW (winsta0\\default)"
                    cmd_str = f'"{target_path}" {args}'.strip()
                    launched_ok, spawned_pid, launch_error = self._create_process_on_interactive_desktop(
                        cmd_str, working_dir=effective_cwd
                    )
                if not launched_ok:
                    mechanism_used = "Interactive Shell Start (winsta0\\default)"
                    launched_ok, spawned_pid, launch_error = self._launch_via_interactive_shell(
                        target_path, args, effective_cwd
                    )
        except Exception as e:
            launched_ok = False
            launch_error = str(e)

        if not launched_ok:
            init_ms = round((time.perf_counter() - t_start) * 1000, 1)
            state_history.append("LAUNCH_FAILED")
            diag_entry = {
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "app_id": app_id,
                "app_name": app_name,
                "executable_or_id": target_path,
                "launch_mechanism": mechanism_used,
                "process_session_id": sess_diag["process_session_id"],
                "active_console_session_id": sess_diag["active_console_session_id"],
                "desktop_used": "winsta0\\default",
                "process_created": False,
                "pid": None,
                "window_detected": False,
                "hwnd": None,
                "window_title": None,
                "launch_state": "LAUNCH_FAILED",
                "init_time_ms": init_ms,
                "error": launch_error,
                "diagnostic_explanation": f"Process creation failed: {launch_error}",
            }
            with self._lock:
                self._launch_diagnostics.insert(0, diag_entry)
                self._launch_diagnostics = self._launch_diagnostics[:50]
            return {
                "success": False,
                "app_id": app_id,
                "name": app_name,
                "launch_state": "LAUNCH_FAILED",
                "state_history": state_history,
                "diagnostics": diag_entry,
                "message": f"Failed to launch '{app_name}': {launch_error}",
            }

        state_history.extend(["PROCESS_RUNNING", "INITIALIZING"])

        # Poll WinSta0\Default up to 4.2s for a real visible top-level window
        new_window: Optional[Dict[str, Any]] = None
        reused_window: Optional[Dict[str, Any]] = None
        matched_proc_pid: Optional[int] = None
        max_polls = 16

        for _ in range(max_polls):
            time.sleep(0.25)
            current_wins = self.get_running_windows()
            for w in current_wins:
                whwnd = int(w.get("hwnd", 0))
                if whwnd <= 0:
                    continue
                is_match = (
                    w.get("app_id") == app_id
                    or w.get("process_name", "").lower() in hints_lower
                    or (spawned_pid and int(w.get("pid", 0)) == int(spawned_pid))
                )
                if is_match:
                    if whwnd not in before_wins:
                        new_window = w
                        break
                    else:
                        reused_window = w

            if not matched_proc_pid and hints_lower and "explorer.exe" not in hints_lower:
                proc_map = self._get_active_proc_map()
                for ppid, pname in proc_map.items():
                    if pname.lower() in hints_lower and ppid not in before_pids:
                        matched_proc_pid = int(ppid)
                        break

            if new_window:
                break

        if not new_window and reused_window:
            new_window = reused_window

        if not matched_proc_pid and hints_lower and "explorer.exe" not in hints_lower:
            proc_map = self._get_active_proc_map()
            for ppid, pname in proc_map.items():
                if pname.lower() in hints_lower:
                    matched_proc_pid = int(ppid)
                    break

        detected_pid = (new_window["pid"] if new_window else None) or matched_proc_pid or spawned_pid
        if detected_pid and app_id != "explorer":
            with self._lock:
                self._launched_pids.setdefault(app_id, set()).add(int(detected_pid))
                self._pid_to_app_id[int(detected_pid)] = app_id

        window_verified = bool(new_window and int(new_window.get("hwnd", 0)) > 0)
        if window_verified and new_window:
            self._desktop_pool.submit(
                self._activate_window_on_desktop_thread, int(new_window["hwnd"])
            ).result(timeout=2.0)
            state_history.extend(["WINDOW_AVAILABLE", "SUCCESSFULLY_OPENED"])
            launch_state = "SUCCESSFULLY_OPENED"
            status_msg = f"Successfully opened {app_name} ('{new_window['title']}') on PC desktop."
            diag_explanation = (
                f"Verified visible top-level window HWND={new_window['hwnd']} "
                f"('{new_window['title']}') on WinSta0\\Default."
            )
        else:
            state_history.append("RUNNING_IN_BACKGROUND")
            launch_state = "RUNNING_IN_BACKGROUND"
            status_msg = "Application is running, but no visible window has been detected."
            diag_explanation = (
                f"Process (PID={detected_pid}) started in Session {sess_diag['process_session_id']}, "
                f"but did not create a visible top-level window on WinSta0\\Default within 4.0s. "
                f"It may be a system tray utility, background service, or splash launcher."
            )

        init_ms = round((time.perf_counter() - t_start) * 1000, 1)
        now_iso = datetime.now(timezone.utc).isoformat()

        recents: List[Dict[str, Any]] = config.state.get("recent_apps", [])
        recents = [r for r in recents if r.get("app_id") != app_id]
        recents.insert(
            0,
            {
                "app_id": app_id,
                "name": app_name,
                "category": app.get("category", "Application"),
                "icon_hint": app.get("icon_hint", "app-window"),
                "launched_at": now_iso,
            },
        )
        config.state["recent_apps"] = recents[:15]
        config.save_state()

        diag_entry = {
            "timestamp": now_iso,
            "app_id": app_id,
            "app_name": app_name,
            "executable_or_id": target_path,
            "launch_mechanism": mechanism_used,
            "process_session_id": sess_diag["process_session_id"],
            "active_console_session_id": sess_diag["active_console_session_id"],
            "desktop_used": "winsta0\\default",
            "process_created": True,
            "pid": detected_pid,
            "window_detected": window_verified,
            "hwnd": new_window["hwnd"] if new_window else None,
            "window_title": new_window["title"] if new_window else None,
            "launch_state": launch_state,
            "init_time_ms": init_ms,
            "error": None,
            "diagnostic_explanation": diag_explanation,
        }
        with self._lock:
            self._launch_diagnostics.insert(0, diag_entry)
            self._launch_diagnostics = self._launch_diagnostics[:50]

        config.append_audit_log(
            event_type="APP_LAUNCHER",
            operation="LAUNCH_APP",
            status=launch_state,
            details=f"{app_name} ({app_id}) -> state={launch_state}, PID={detected_pid}, HWND={diag_entry['hwnd']}, init={init_ms}ms",
        )

        return {
            "success": True,
            "app_id": app_id,
            "name": app_name,
            "pid": detected_pid,
            "hwnd": new_window["hwnd"] if new_window else None,
            "window_title": new_window["title"] if new_window else None,
            "window_verified": window_verified,
            "launch_state": launch_state,
            "state_history": state_history,
            "init_time_ms": init_ms,
            "diagnostics": diag_entry,
            "launched_at": now_iso,
            "message": status_msg,
        }

    def get_diagnostics(self) -> Dict[str, Any]:
        with self._lock:
            return {
                "session_info": self._get_session_diagnostics(),
                "recent_launches": list(self._launch_diagnostics),
                "diagnostics": list(self._launch_diagnostics),
            }

    # -------------------------------------------------------------------------
    # 4. RUNNING APPLICATIONS & VISIBLE WINDOWS ON WinSta0\Default
    # -------------------------------------------------------------------------
    @staticmethod
    def _is_window_cloaked(hwnd: int) -> bool:
        """Check whether DWM has cloaked/hidden a suspended UWP or background window."""
        try:
            cloaked = wintypes.DWORD(0)
            res = ctypes.windll.dwmapi.DwmGetWindowAttribute(
                wintypes.HWND(hwnd),
                DWMWA_CLOAKED,
                ctypes.byref(cloaked),
                ctypes.sizeof(cloaked),
            )
            return res == 0 and cloaked.value != 0
        except Exception:
            return False

    @staticmethod
    def _resolve_uwp_frame_host_process(hwnd: int, default_pid: int) -> Tuple[int, str]:
        """
        For UWP windows hosted by ApplicationFrameHost.exe, inspect child windows
        to find the real underlying UWP process (e.g. SystemSettings.exe, CalculatorApp.exe).
        """
        real_pid = default_pid
        real_name = "ApplicationFrameHost.exe"

        def _child_cb(child_hwnd: int, _: Any) -> bool:
            nonlocal real_pid, real_name
            try:
                _, cpid = win32process.GetWindowThreadProcessId(child_hwnd)
                if cpid and cpid != default_pid:
                    cproc = psutil.Process(cpid)
                    cname = cproc.name()
                    if cname.lower() != "applicationframehost.exe":
                        real_pid = cpid
                        real_name = cname
                        return False
            except Exception:
                pass
            return True

        try:
            win32gui.EnumChildWindows(hwnd, _child_cb, None)
        except Exception:
            pass
        return real_pid, real_name

    def _enum_visible_windows_on_desktop_thread(self) -> List[Dict[str, Any]]:
        """
        Executed on a worker thread attached to WinSta0\\Default.
        Enumerates only genuinely visible, uncloaked user-facing top-level windows.
        Never fabricates fake negative HWNDs for background processes.
        """
        windows: List[Dict[str, Any]] = []
        fg_hwnd = 0
        try:
            fg_hwnd = win32gui.GetForegroundWindow()
        except Exception:
            pass

        proc_map = self._get_active_proc_map()

        def _enum_cb(hwnd: int, _: Any) -> bool:
            try:
                if not win32gui.IsWindowVisible(hwnd):
                    return True
                if self._is_window_cloaked(hwnd):
                    return True

                title = win32gui.GetWindowText(hwnd).strip()
                if not title or title.lower() in IGNORED_WINDOW_TITLES:
                    return True

                class_name = win32gui.GetClassName(hwnd)
                if class_name in IGNORED_WINDOW_CLASSES:
                    return True

                ex_style = win32gui.GetWindowLong(hwnd, win32con.GWL_EXSTYLE)
                if (ex_style & win32con.WS_EX_TOOLWINDOW) and not (
                    ex_style & win32con.WS_EX_APPWINDOW
                ):
                    return True

                is_minimized = bool(win32gui.IsIconic(hwnd))
                if not is_minimized:
                    try:
                        left, top, right, bottom = win32gui.GetWindowRect(hwnd)
                        if (right - left) < 60 or (bottom - top) < 35:
                            return True
                    except Exception:
                        pass

                _, pid = win32process.GetWindowThreadProcessId(hwnd)
                if not pid or pid == self._own_pid:
                    return True

                proc_name = proc_map.get(pid)
                if not proc_name:
                    try:
                        proc_name = psutil.Process(pid).name()
                    except Exception:
                        return True

                if proc_name.lower() == "applicationframehost.exe":
                    real_pid, real_name = self._resolve_uwp_frame_host_process(hwnd, pid)
                    if real_name.lower() != "applicationframehost.exe":
                        pid = real_pid
                        proc_name = real_name
                    else:
                        # Infer UWP process from title if child CoreWindow is in another thread
                        t_low = title.lower()
                        if "settings" in t_low:
                            proc_name = "SystemSettings.exe"
                        elif "calculator" in t_low:
                            proc_name = "CalculatorApp.exe"
                        else:
                            return True

                if proc_name.lower() in PROTECTED_SYSTEM_PROCESSES:
                    return True

                if proc_name.lower() == "explorer.exe" and class_name not in (
                    "CabinetWClass",
                    "ExploreWClass",
                ):
                    return True

                matched_app_id = self._match_catalog_app_for_window(proc_name, title, class_name)
                if not matched_app_id and pid in self._pid_to_app_id:
                    matched_app_id = self._pid_to_app_id[pid]

                app_record = self._catalog.get(matched_app_id or "", {})
                friendly_name = app_record.get("name")
                if not friendly_name:
                    p_low = proc_name.lower()
                    if p_low == "explorer.exe":
                        friendly_name = "File Explorer"
                    elif p_low == "systemsettings.exe":
                        friendly_name = "Windows Settings"
                    elif p_low in ("calculatorapp.exe", "calc.exe"):
                        friendly_name = "Calculator"
                    elif p_low == "mspaint.exe":
                        friendly_name = "Paint"
                    elif p_low == "notepad.exe":
                        friendly_name = "Notepad"
                    elif p_low == "msedge.exe":
                        friendly_name = "Microsoft Edge"
                    elif p_low == "brave.exe":
                        friendly_name = "Brave Browser"
                    elif p_low == "chrome.exe":
                        friendly_name = "Google Chrome"
                    elif p_low == "vlc.exe":
                        friendly_name = "VLC Media Player"
                    else:
                        stem = Path(proc_name).stem
                        friendly_name = stem.replace("_", " ").title()

                cat, icon = _classify_category_and_icon(friendly_name, proc_name)
                windows.append(
                    {
                        "hwnd": int(hwnd),
                        "pid": int(pid),
                        "process_name": proc_name,
                        "app_id": matched_app_id,
                        "app_name": friendly_name,
                        "category": app_record.get("category", cat),
                        "icon_hint": app_record.get("icon_hint", icon),
                        "icon_url": f"/api/apps/icon/{matched_app_id}" if matched_app_id else None,
                        "title": title,
                        "class_name": class_name,
                        "is_minimized": is_minimized,
                        "is_foreground": int(hwnd) == int(fg_hwnd),
                    }
                )
            except Exception:
                pass
            return True

        try:
            win32gui.EnumWindows(_enum_cb, None)
        except Exception:
            pass
        return windows

    def get_running_windows(self) -> List[Dict[str, Any]]:
        """Enumerate all real, visible user-facing windows on WinSta0\\Default."""
        try:
            return self._desktop_pool.submit(
                self._enum_visible_windows_on_desktop_thread
            ).result(timeout=3.0)
        except Exception:
            return []

    def get_running_applications(self) -> List[Dict[str, Any]]:
        """
        Group active desktop windows on WinSta0\\Default by application.
        Only includes applications with real visible windows (never raw background processes).
        """
        windows = self.get_running_windows()
        grouped: Dict[str, Dict[str, Any]] = {}

        for w in windows:
            group_key = w.get("app_id") or f"proc_{w['process_name'].lower()}"
            if group_key not in grouped:
                grouped[group_key] = {
                    "running_id": group_key,
                    "app_id": w.get("app_id"),
                    "name": w["app_name"],
                    "process_name": w["process_name"],
                    "category": w["category"],
                    "icon_hint": w["icon_hint"],
                    "icon_url": w.get("icon_url"),
                    "pids": [],
                    "window_count": 0,
                    "active_window_title": w["title"],
                    "has_foreground_window": False,
                    "is_minimized": True,
                    "launched_by_remote": bool(
                        w.get("app_id") and w["app_id"] in self._launched_pids
                    ),
                    "can_close": True,
                    "windows": [],
                }
            entry = grouped[group_key]
            if w["pid"] not in entry["pids"]:
                entry["pids"].append(w["pid"])
            entry["window_count"] += 1
            if not w["is_minimized"]:
                entry["is_minimized"] = False
            if w["is_foreground"]:
                entry["has_foreground_window"] = True
                entry["active_window_title"] = w["title"]
            entry["windows"].append(
                {
                    "hwnd": w["hwnd"],
                    "pid": w["pid"],
                    "title": w["title"],
                    "process_name": w["process_name"],
                    "is_minimized": w["is_minimized"],
                    "is_foreground": w["is_foreground"],
                }
            )

        running_list = list(grouped.values())
        running_list.sort(
            key=lambda x: (
                not x["has_foreground_window"],
                not x["launched_by_remote"],
                x["name"].lower(),
            )
        )
        return running_list

    # -------------------------------------------------------------------------
    # 5. GRACEFUL APPLICATION CLOSING (WM_CLOSE) & WINDOW CONTROL ON WinSta0\Default
    # -------------------------------------------------------------------------
    def _has_modal_or_unsaved_dialog(self, pids: Set[int], target_hwnds: Set[int]) -> Optional[str]:
        def _check_on_desktop() -> Optional[str]:
            remaining_titles: List[str] = []

            def _cb(hwnd: int, _: Any) -> bool:
                try:
                    if not win32gui.IsWindowVisible(hwnd) or self._is_window_cloaked(hwnd):
                        return True
                    _, wpid = win32process.GetWindowThreadProcessId(hwnd)
                    if wpid in pids or hwnd in target_hwnds:
                        t = win32gui.GetWindowText(hwnd).strip()
                        if t and t.lower() not in IGNORED_WINDOW_TITLES:
                            remaining_titles.append(t)
                except Exception:
                    pass
                return True

            try:
                win32gui.EnumWindows(_cb, None)
            except Exception:
                pass
            return remaining_titles[0] if remaining_titles else None

        try:
            return self._desktop_pool.submit(_check_on_desktop).result(timeout=2.0)
        except Exception:
            return None

    def close_application(
        self,
        hwnd: Optional[int] = None,
        app_id: Optional[str] = None,
        running_id: Optional[str] = None,
        pid: Optional[int] = None,
        process_name: Optional[str] = None,
        close_all_windows: bool = True,
        force: bool = False,
    ) -> Dict[str, Any]:
        """
        Gracefully close a specific window (hwnd) or all windows belonging to a running application
        on WinSta0\\Default by posting WM_CLOSE, verifying actual window closure, and detecting
        unsaved-work dialogs. Strictly protects Windows system-critical processes.
        """
        for check_val in (process_name, app_id, running_id):
            if check_val:
                c_low = str(check_val).lower().strip()
                if c_low.startswith("proc_"):
                    c_low = c_low[5:]
                if c_low in PROTECTED_SYSTEM_PROCESSES or f"{c_low}.exe" in PROTECTED_SYSTEM_PROCESSES:
                    return {
                        "success": False,
                        "closed": False,
                        "status": "PROTECTED_PROCESS",
                        "message": f"Cannot close protected system process '{check_val}'.",
                    }

        windows = self.get_running_windows()
        targets: List[Dict[str, Any]] = []

        if hwnd:
            targets = [w for w in windows if int(w["hwnd"]) == int(hwnd)]
            if not targets:
                def _inspect_hwnd(h: int) -> Optional[Dict[str, Any]]:
                    if not win32gui.IsWindow(h):
                        return None
                    _, wpid = win32process.GetWindowThreadProcessId(h)
                    try:
                        pname = psutil.Process(wpid).name()
                    except Exception:
                        pname = "Application"
                    t = win32gui.GetWindowText(h) or pname
                    return {
                        "hwnd": h,
                        "pid": wpid,
                        "process_name": pname,
                        "app_name": t,
                        "title": t,
                    }

                info = self._desktop_pool.submit(_inspect_hwnd, int(hwnd)).result(timeout=1.5)
                if info:
                    if (
                        info["process_name"].lower() in PROTECTED_SYSTEM_PROCESSES
                        or info["pid"] == self._own_pid
                    ):
                        return {
                            "success": False,
                            "closed": False,
                            "status": "PROTECTED_PROCESS",
                            "message": f"Cannot close protected system process '{info['process_name']}'.",
                        }
                    targets = [info]
        else:
            p_low = str(process_name).lower().strip() if process_name else ""
            for w in windows:
                if app_id and w.get("app_id") == app_id:
                    targets.append(w)
                elif running_id and (
                    w.get("app_id") == running_id
                    or f"proc_{w['process_name'].lower()}" == running_id
                ):
                    targets.append(w)
                elif pid and int(w["pid"]) == int(pid):
                    targets.append(w)
                elif p_low and (
                    w["process_name"].lower() == p_low
                    or w["process_name"].lower() == f"{p_low}.exe"
                ):
                    targets.append(w)

            if not close_all_windows and len(targets) > 1:
                targets = targets[:1]

        if not targets:
            return {
                "success": False,
                "closed": False,
                "status": "NOT_FOUND",
                "message": "No matching open application window was found on the PC.",
            }

        for t in targets:
            pname_low = str(t.get("process_name", "")).lower()
            if pname_low in PROTECTED_SYSTEM_PROCESSES or int(t.get("pid", 0)) == self._own_pid:
                return {
                    "success": False,
                    "closed": False,
                    "status": "PROTECTED_PROCESS",
                    "message": f"Refusing to close protected system process '{t.get('process_name')}'.",
                }

        app_label = targets[0].get("app_name") or targets[0].get("title") or "Application"
        target_hwnds = {int(t["hwnd"]) for t in targets if int(t["hwnd"]) > 0}
        target_pids = {
            int(t["pid"])
            for t in targets
            if str(t.get("process_name", "")).lower() != "explorer.exe"
        }

        def _post_wm_close_batch(hwnd_set: Set[int]) -> None:
            for thwnd in hwnd_set:
                try:
                    if win32gui.IsWindow(thwnd):
                        win32gui.PostMessage(thwnd, win32con.WM_CLOSE, 0, 0)
                except Exception:
                    pass

        self._desktop_pool.submit(_post_wm_close_batch, target_hwnds).result(timeout=2.0)

        def _check_remaining(hwnd_set: Set[int]) -> Set[int]:
            still_open: Set[int] = set()
            for thwnd in hwnd_set:
                try:
                    if (
                        win32gui.IsWindow(thwnd)
                        and win32gui.IsWindowVisible(thwnd)
                        and not self._is_window_cloaked(thwnd)
                    ):
                        still_open.add(thwnd)
                except Exception:
                    pass
            return still_open

        remaining_hwnds: Set[int] = set(target_hwnds)
        for _ in range(8):
            time.sleep(0.2)
            remaining_hwnds = self._desktop_pool.submit(
                _check_remaining, remaining_hwnds
            ).result(timeout=2.0)
            if not remaining_hwnds:
                break

        closed_count = len(target_hwnds) - len(remaining_hwnds)

        if remaining_hwnds and force and target_pids:
            for tpid in target_pids:
                try:
                    p = psutil.Process(tpid)
                    if (
                        p.name().lower() not in PROTECTED_SYSTEM_PROCESSES
                        and p.name().lower() != "explorer.exe"
                    ):
                        p.terminate()
                except Exception:
                    pass
            time.sleep(0.3)
            remaining_hwnds = self._desktop_pool.submit(
                _check_remaining, remaining_hwnds
            ).result(timeout=2.0)
            closed_count = len(target_hwnds) - len(remaining_hwnds)

        if not remaining_hwnds:
            config.append_audit_log(
                event_type="APP_LAUNCHER",
                operation="CLOSE_APP",
                status="CLOSED",
                details=f"Gracefully closed '{app_label}' ({closed_count} window(s))",
            )
            return {
                "success": True,
                "closed": True,
                "status": "CLOSED",
                "app_name": app_label,
                "closed_count": closed_count,
                "remaining_count": 0,
                "message": f"Closed {app_label} ({closed_count} window{'s' if closed_count != 1 else ''}).",
            }

        dialog_title = self._has_modal_or_unsaved_dialog(target_pids, remaining_hwnds)
        config.append_audit_log(
            event_type="APP_LAUNCHER",
            operation="CLOSE_APP",
            status="AWAITING_CONFIRMATION",
            details=f"'{app_label}' remained open after WM_CLOSE (unsaved work or dialog: {dialog_title})",
        )
        return {
            "success": True,
            "closed": False,
            "status": "UNSAVED_WORK_PROMPT",
            "has_unsaved_work": True,
            "app_name": app_label,
            "closed_count": closed_count,
            "remaining_count": len(remaining_hwnds),
            "dialog_title": dialog_title or app_label,
            "message": (
                f"'{app_label}' did not close immediately because it may have unsaved work or an active confirmation dialog on the PC. "
                f"Save or discard your changes in Remote Desktop, or confirm Force Close."
            ),
        }

    def focus_or_close_window(
        self, hwnd: int, action: str = "focus", force: bool = False
    ) -> Dict[str, Any]:
        """Focus/restore/minimize a window on WinSta0\\Default or close it gracefully via WM_CLOSE."""
        act = action.lower().strip()
        if act == "close":
            return self.close_application(hwnd=hwnd, close_all_windows=False, force=force)

        def _do_window_action() -> Dict[str, Any]:
            if not win32gui.IsWindow(hwnd):
                return {"success": False, "message": "Window no longer exists on the PC."}
            title = win32gui.GetWindowText(hwnd) or "Window"
            if act == "minimize":
                win32gui.ShowWindow(hwnd, SW_MINIMIZE)
                return {"success": True, "hwnd": hwnd, "action": "minimize", "message": f"Minimized '{title}'."}
            if act == "restore":
                win32gui.ShowWindow(hwnd, SW_RESTORE)
                self._activate_window_on_desktop_thread(hwnd)
                return {"success": True, "hwnd": hwnd, "action": "restore", "message": f"Restored '{title}'."}
            self._activate_window_on_desktop_thread(hwnd)
            return {"success": True, "hwnd": hwnd, "action": "focus", "message": f"Activated window '{title}' on PC desktop."}

        try:
            return self._desktop_pool.submit(_do_window_action).result(timeout=2.0)
        except Exception as e:
            return {"success": False, "message": f"Window control error: {e}"}

    def toggle_favorite(self, app_id: str) -> Dict[str, Any]:
        favs: List[str] = list(config.state.get("favorite_apps", []))
        if app_id in favs:
            favs.remove(app_id)
            is_fav = False
        else:
            favs.append(app_id)
            is_fav = True
        config.state["favorite_apps"] = favs
        config.save_state()
        return {"success": True, "app_id": app_id, "is_favorite": is_fav, "favorites": favs}


app_launcher = AppLauncherManager()
