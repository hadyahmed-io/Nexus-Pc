import os
import sys
sys.coinit_flags = 0  # Force COM MTA before importing comtypes/pycaw
import gc
import json
import time
import ctypes
import subprocess
import threading
from concurrent.futures import ThreadPoolExecutor
from ctypes import cast, POINTER
from pathlib import Path
from typing import Dict, Any, List, Optional, Tuple

import comtypes
from comtypes import CLSCTX_ALL
from pycaw.pycaw import AudioUtilities, IAudioEndpointVolume, IAudioMeterInformation
import win32gui
import win32process
import win32con
import psutil

VK_VOLUME_MUTE = 0xAD
VK_VOLUME_DOWN = 0xAE
VK_VOLUME_UP = 0xAF
VK_MEDIA_NEXT_TRACK = 0xB0
VK_MEDIA_PREV_TRACK = 0xB1
VK_MEDIA_STOP = 0xB2
VK_MEDIA_PLAY_PAUSE = 0xB3

WM_APPCOMMAND = 0x0319
APPCOMMAND_MEDIA_NEXTTRACK = 11
APPCOMMAND_MEDIA_PREVIOUSTRACK = 12
APPCOMMAND_MEDIA_STOP = 13
APPCOMMAND_MEDIA_PLAY_PAUSE = 14
APPCOMMAND_MEDIA_PLAY = 46
APPCOMMAND_MEDIA_PAUSE = 47


def _init_com_mta() -> None:
    """Initialize COM in Multi-Threaded Apartment (MTA) so pycaw COM pointers never crash GC across threads."""
    try:
        comtypes.CoInitializeEx(getattr(comtypes, "COINIT_MULTITHREADED", 0x0))
    except OSError:
        # Already initialized on this thread in another mode
        pass
    except Exception:
        pass


_init_com_mta()


def _attach_thread_to_interactive_desktop() -> None:
    try:
        user32 = ctypes.windll.user32
        h_desk = user32.OpenDesktopW("Default", 0, False, 0x01FF)
        if h_desk:
            user32.SetThreadDesktop(h_desk)
    except Exception:
        pass


def _resolve_friendly_media_app(raw_id: str, title: str = "", window_title: str = "") -> Tuple[str, str, str]:
    """
    Map a GSMTC SourceAppUserModelId or Win32 process name to:
    (friendly_app_name, source_platform, icon_hint)
    """
    low = (raw_id or "").lower()
    wt_low = (window_title or "").lower()
    t_low = (title or "").lower()

    app_name = raw_id or "System Media"
    icon_hint = "music"
    if "brave" in low:
        app_name = "Brave Browser"
        icon_hint = "globe"
    elif "msedge" in low or "edge" in low:
        app_name = "Microsoft Edge"
        icon_hint = "globe"
    elif "chrome" in low:
        app_name = "Google Chrome"
        icon_hint = "globe"
    elif "firefox" in low or "mozilla" in low:
        app_name = "Mozilla Firefox"
        icon_hint = "globe"
    elif "spotify" in low:
        app_name = "Spotify"
        icon_hint = "disc"
    elif "vlc" in low:
        app_name = "VLC Media Player"
        icon_hint = "film"
    elif "zunemusic" in low or "wmplayer" in low or "music.ui" in low or "mediaplayer" in low:
        app_name = "Windows Media Player"
        icon_hint = "music"
    elif "foobar" in low:
        app_name = "foobar2000"
        icon_hint = "music"
    elif "itunes" in low or "applemusic" in low:
        app_name = "Apple Music"
        icon_hint = "music"
    elif "!" in raw_id:
        pkg = raw_id.split("!")[0].split("_")[0].replace("Microsoft.", "")
        app_name = pkg

    # Infer streaming source / platform
    platform = app_name
    if "youtube" in wt_low or "youtube" in t_low:
        platform = f"YouTube ({app_name})"
    elif "spotify" in low or "spotify" in wt_low:
        platform = "Spotify"
    elif "soundcloud" in wt_low:
        platform = f"SoundCloud ({app_name})"
    elif "twitch" in wt_low:
        platform = f"Twitch ({app_name})"
    elif "netflix" in wt_low:
        platform = f"Netflix ({app_name})"
    elif "vlc" in low:
        platform = "VLC Media Player"

    return app_name, platform, icon_hint


class MediaAudioManager:
    """
    NEXUSPC 2.0 Universal Media Center & CoreAudio Controller.
    Integrates:
    1. Windows GlobalSystemMediaTransportControlsSessionManager (GSMTC / SMTC) via persistent
       WinRT bridge for browser media (YouTube in Chrome/Edge/Brave/Firefox), Spotify, and UWP players,
       providing live artwork thumbnails, track/channel metadata, timeline position/duration,
       interactive seeking, and per-session playback routing.
    2. Interactive Desktop (WinSta0\\Default) Media Window + CoreAudio Session & Peak Meter
       integration for classic Win32 media players (VLC Media Player, Windows Media Player)
       that do not expose a WinRT GSMTC session.
    3. Windows CoreAudio (pycaw) Master Volume, Mute, Output Device Selection, and
       Per-Application Audio Mixer.
    """

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._gsmtc_lock = threading.Lock()
        self._com_pool = ThreadPoolExecutor(
            max_workers=1, initializer=_init_com_mta
        )
        self._desktop_pool = ThreadPoolExecutor(
            max_workers=2, initializer=_attach_thread_to_interactive_desktop
        )
        self._fallback_volume: int = 50
        self._fallback_muted: bool = False
        self._selected_device_id: Optional[str] = None
        self._selected_session_id: Optional[str] = None
        self._gsmtc_proc: Optional[subprocess.Popen] = None
        self._bridge_script = Path(__file__).parent / "gsmtc_bridge.ps1"
        self._cached_output_devices: List[Dict[str, Any]] = self._query_sound_devices()

    def _ensure_gsmtc_bridge(self) -> Optional[subprocess.Popen]:
        if self._gsmtc_proc is not None and self._gsmtc_proc.poll() is None:
            return self._gsmtc_proc
        if not self._bridge_script.exists():
            return None
        no_win = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
        try:
            self._gsmtc_proc = subprocess.Popen(
                [
                    "powershell",
                    "-NoProfile",
                    "-NonInteractive",
                    "-ExecutionPolicy",
                    "Bypass",
                    "-File",
                    str(self._bridge_script),
                ],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                errors="replace",
                bufsize=1,
                creationflags=no_win,
            )
            return self._gsmtc_proc
        except Exception:
            self._gsmtc_proc = None
            return None

    def _call_gsmtc_bridge(self, payload: Dict[str, Any], timeout_sec: float = 2.5) -> Dict[str, Any]:
        with self._gsmtc_lock:
            proc = self._ensure_gsmtc_bridge()
            if not proc or not proc.stdin or not proc.stdout:
                return {"ok": False, "sessions": []}
            try:
                proc.stdin.write(json.dumps(payload) + "\n")
                proc.stdin.flush()
                line = proc.stdout.readline()
                if not line:
                    self._gsmtc_proc = None
                    return {"ok": False, "sessions": []}
                return json.loads(line.strip())
            except Exception as e:
                try:
                    proc.kill()
                except Exception:
                    pass
                self._gsmtc_proc = None
                return {"ok": False, "sessions": [], "error": str(e)}

    def _query_sound_devices(self) -> List[Dict[str, Any]]:
        """Safely query Windows audio output hardware."""
        devices: List[Dict[str, Any]] = []
        no_win = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
        try:
            ps_cmd = (
                "[Console]::OutputEncoding = [System.Text.Encoding]::UTF8; "
                "Get-CimInstance Win32_SoundDevice | "
                "Select-Object DeviceID, Name, Status | ConvertTo-Json -Compress"
            )
            res = subprocess.run(
                ["powershell", "-NoProfile", "-NonInteractive", "-Command", ps_cmd],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=4,
                stdin=subprocess.DEVNULL,
                creationflags=no_win,
            )
            if res.returncode == 0 and res.stdout.strip():
                raw = json.loads(res.stdout.strip())
                if isinstance(raw, dict):
                    raw = [raw]
                for idx, d in enumerate(raw):
                    name = str(d.get("Name") or "").strip()
                    if name:
                        devices.append(
                            {
                                "id": f"audio_out_{idx}",
                                "name": name,
                                "is_default": idx == 0,
                                "state": "Active",
                            }
                        )
        except Exception:
            pass
        if not devices:
            devices.append(
                {
                    "id": "default_speakers",
                    "name": "Default Windows Audio Output",
                    "is_default": True,
                    "state": "Active",
                }
            )
        return devices

    def _get_endpoint_volume(self):
        _init_com_mta()
        devices = AudioUtilities.GetSpeakers()
        if hasattr(devices, "EndpointVolume"):
            return devices.EndpointVolume
        interface = devices.Activate(IAudioEndpointVolume._iid_, CLSCTX_ALL, None)
        return interface.QueryInterface(IAudioEndpointVolume)

    def _scan_desktop_media_windows_on_desktop(self) -> List[Dict[str, Any]]:
        """
        Inspect visible media player and browser windows on WinSta0\\Default.
        Provides window title enrichment for browsers (e.g. detecting '- YouTube')
        and direct window session discovery for desktop players like VLC.
        """
        media_procs = {
            "spotify.exe": "Spotify",
            "vlc.exe": "VLC Media Player",
            "wmplayer.exe": "Windows Media Player",
            "music.ui.exe": "Windows Media Player",
            "foobar2000.exe": "foobar2000",
            "musicbee.exe": "MusicBee",
            "itunes.exe": "Apple Music",
            "chrome.exe": "Google Chrome",
            "msedge.exe": "Microsoft Edge",
            "firefox.exe": "Mozilla Firefox",
            "brave.exe": "Brave Browser",
        }
        found: List[Dict[str, Any]] = []

        def _enum_cb(hwnd: int, _: Any) -> bool:
            try:
                if not win32gui.IsWindowVisible(hwnd):
                    return True
                title = win32gui.GetWindowText(hwnd).strip()
                if not title:
                    return True
                _, pid = win32process.GetWindowThreadProcessId(hwnd)
                pname = psutil.Process(pid).name().lower()
                if pname in media_procs:
                    found.append(
                        {
                            "hwnd": int(hwnd),
                            "pid": int(pid),
                            "process_name": pname,
                            "app_name": media_procs[pname],
                            "window_title": title,
                        }
                    )
            except Exception:
                pass
            return True

        try:
            win32gui.EnumWindows(_enum_cb, None)
        except Exception:
            pass
        return found

    def _read_coreaudio_on_com_thread(self) -> Tuple[int, bool, List[Dict[str, Any]], Dict[str, float]]:
        _init_com_mta()
        vol_pct = self._fallback_volume
        is_muted = self._fallback_muted
        app_sessions: List[Dict[str, Any]] = []
        proc_peaks: Dict[str, float] = {}

        ep = None
        sessions = None
        try:
            ep = self._get_endpoint_volume()
            vol_scalar = float(ep.GetMasterVolumeLevelScalar())
            vol_pct = int(round(vol_scalar * 100))
            is_muted = bool(ep.GetMute())
            self._fallback_volume = vol_pct
            self._fallback_muted = is_muted
        except Exception:
            pass
        finally:
            ep = None

        try:
            sessions = AudioUtilities.GetAllSessions()
            for s in sessions:
                if s.Process:
                    try:
                        pname = s.Process.name()
                        svol = s.SimpleAudioVolume
                        peak_val = 0.0
                        meter = None
                        try:
                            meter = s._ctl.QueryInterface(IAudioMeterInformation)
                            peak_val = float(meter.GetPeakValue())
                        except Exception:
                            pass
                        finally:
                            meter = None
                        proc_peaks[pname.lower()] = max(proc_peaks.get(pname.lower(), 0.0), peak_val)
                        friendly_name, _, _ = _resolve_friendly_media_app(pname)
                        app_sessions.append(
                            {
                                "pid": int(s.Process.pid),
                                "name": str(pname),
                                "friendly_name": str(friendly_name),
                                "volume_percent": int(round(float(svol.GetMasterVolume()) * 100)),
                                "is_muted": bool(svol.GetMute()),
                                "peak_level": round(peak_val, 3),
                            }
                        )
                        svol = None
                    except Exception:
                        pass
        except Exception:
            pass
        finally:
            sessions = None
            gc.collect()

        return vol_pct, is_muted, app_sessions, proc_peaks

    def get_state(self, include_thumbnails: bool = True) -> Dict[str, Any]:
        with self._lock:
            try:
                vol_pct, is_muted, app_sessions, proc_peaks = self._com_pool.submit(
                    self._read_coreaudio_on_com_thread
                ).result(timeout=2.5)
            except Exception:
                vol_pct = self._fallback_volume
                is_muted = self._fallback_muted
                app_sessions = []
                proc_peaks = {}

            # Inspect desktop media windows on WinSta0\Default
            try:
                desktop_media_wins = self._desktop_pool.submit(
                    self._scan_desktop_media_windows_on_desktop
                ).result(timeout=1.5)
            except Exception:
                desktop_media_wins = []

            win_by_proc: Dict[str, Dict[str, Any]] = {}
            for w in desktop_media_wins:
                win_by_proc.setdefault(w["process_name"].lower(), w)

            # Query Windows GSMTC sessions
            gsmtc_data = self._call_gsmtc_bridge({"cmd": "query", "include_thumbnails": include_thumbnails})
            raw_gsmtc = gsmtc_data.get("sessions") or []
            if isinstance(raw_gsmtc, dict):
                raw_gsmtc = [raw_gsmtc]

            media_sessions: List[Dict[str, Any]] = []
            seen_app_keys = set()

            for gs in raw_gsmtc:
                sid = str(gs.get("session_id") or "").strip()
                if not sid:
                    continue
                title = str(gs.get("title") or "").strip()
                artist = str(gs.get("artist") or "").strip()
                album = str(gs.get("album") or "").strip()
                status = str(gs.get("playback_status") or "Stopped")

                # Match browser/app window title for richer source detection (e.g. YouTube)
                matched_win_title = ""
                sid_low = sid.lower()
                for pkey, winfo in win_by_proc.items():
                    if pkey.replace(".exe", "") in sid_low or sid_low in pkey:
                        matched_win_title = winfo["window_title"]
                        break

                app_name, platform_source, icon_hint = _resolve_friendly_media_app(
                    sid, title, matched_win_title
                )
                seen_app_keys.add(app_name.lower())

                media_sessions.append(
                    {
                        "session_id": sid,
                        "app_name": app_name,
                        "source_platform": platform_source,
                        "icon_hint": icon_hint,
                        "title": title or f"{app_name} Media",
                        "artist": artist or platform_source,
                        "album": album,
                        "playback_status": status,
                        "is_playing": status.lower() == "playing",
                        "position_seconds": float(gs.get("position_seconds") or 0.0),
                        "duration_seconds": float(gs.get("duration_seconds") or 0.0),
                        "artwork_base64": str(gs.get("artwork_base64") or ""),
                        "is_system_current": bool(gs.get("is_current")),
                        "capabilities": gs.get("capabilities")
                        or {
                            "can_play": True,
                            "can_pause": True,
                            "can_play_pause": True,
                            "can_next": False,
                            "can_previous": False,
                            "can_stop": False,
                            "can_seek": False,
                            "provider": "Windows GSMTC",
                        },
                    }
                )

            # Supplement with desktop media players (e.g. VLC, Windows Media Player, Spotify Desktop)
            # that have a visible window on WinSta0\Default but did not register with GSMTC
            dedicated_players = ("vlc.exe", "wmplayer.exe", "foobar2000.exe", "musicbee.exe", "spotify.exe")
            for w in desktop_media_wins:
                pname = w["process_name"].lower()
                if pname not in dedicated_players:
                    continue
                app_name = w["app_name"]
                if app_name.lower() in seen_app_keys:
                    continue
                seen_app_keys.add(app_name.lower())

                raw_wt = w["window_title"]
                clean_title = raw_wt
                artist_label = app_name
                has_media_loaded = False

                if pname == "vlc.exe":
                    if raw_wt.lower().endswith(" - vlc media player"):
                        clean_title = raw_wt[: -len(" - vlc media player")].strip()
                        has_media_loaded = True
                    elif raw_wt.lower() == "vlc media player":
                        clean_title = "VLC Media Player (Ready)"
                        has_media_loaded = False
                elif pname == "spotify.exe":
                    if " - " in raw_wt and raw_wt.lower() not in ("spotify", "spotify free", "spotify premium"):
                        parts = raw_wt.split(" - ", 1)
                        artist_label = parts[0].strip()
                        clean_title = parts[1].strip()
                        has_media_loaded = True
                    else:
                        clean_title = "Spotify (Paused / Ready)"

                peak = proc_peaks.get(pname, 0.0)
                if peak > 0.0005:
                    status = "Playing"
                elif has_media_loaded:
                    status = "Paused"
                else:
                    status = "Stopped"

                _, platform_source, icon_hint = _resolve_friendly_media_app(pname, clean_title, raw_wt)
                media_sessions.append(
                    {
                        "session_id": f"win32_{pname}_{w['hwnd']}",
                        "hwnd": w["hwnd"],
                        "pid": w["pid"],
                        "app_name": app_name,
                        "source_platform": platform_source,
                        "icon_hint": icon_hint,
                        "title": clean_title,
                        "artist": artist_label,
                        "album": "",
                        "playback_status": status,
                        "is_playing": status == "Playing",
                        "position_seconds": 0.0,
                        "duration_seconds": 0.0,
                        "artwork_base64": "",
                        "is_system_current": False,
                        "capabilities": {
                            "can_play": True,
                            "can_pause": True,
                            "can_play_pause": True,
                            "can_next": True,
                            "can_previous": True,
                            "can_stop": True,
                            "can_seek": False,
                            "provider": "Win32 Window + CoreAudio (WM_APPCOMMAND)",
                            "limitation_note": f"{app_name} does not expose a WinRT GSMTC timeline session; transport controls work via direct Win32 WM_APPCOMMAND.",
                        },
                    }
                )

            # Determine active / selected session
            active_session: Optional[Dict[str, Any]] = None
            if self._selected_session_id:
                for ms in media_sessions:
                    if ms["session_id"] == self._selected_session_id:
                        active_session = ms
                        break

            # Automatically prioritize a Playing session if no session is manually selected (or selected session disappeared)
            if not active_session:
                playing_sessions = [ms for ms in media_sessions if ms["is_playing"]]
                if playing_sessions:
                    active_session = playing_sessions[0]
                elif media_sessions:
                    current_sys = [ms for ms in media_sessions if ms.get("is_system_current")]
                    active_session = current_sys[0] if current_sys else media_sessions[0]

            for ms in media_sessions:
                ms["is_selected"] = bool(active_session and ms["session_id"] == active_session["session_id"])

            output_devices: List[Dict[str, Any]] = []
            for idx, d in enumerate(self._cached_output_devices):
                did = d["id"]
                is_def = (
                    (self._selected_device_id == did)
                    if self._selected_device_id
                    else (idx == 0)
                )
                output_devices.append(
                    {
                        "id": did,
                        "name": d["name"],
                        "is_default": is_def,
                        "state": "Active",
                    }
                )

            return {
                "volume_percent": vol_pct,
                "is_muted": is_muted,
                "active_media_title": active_session["title"] if active_session else "No Media Detected",
                "active_media_artist": active_session["artist"] if active_session else "",
                "active_media_album": active_session["album"] if active_session else "",
                "active_media_app": active_session["app_name"] if active_session else "Windows System Audio",
                "active_media_platform": active_session["source_platform"] if active_session else "Idle",
                "playback_status": active_session["playback_status"] if active_session else "No Media Detected",
                "is_playing_estimated": bool(active_session and active_session["is_playing"]),
                "selected_session_id": active_session["session_id"] if active_session else None,
                "active_session": active_session,
                "media_sessions": media_sessions,
                "output_devices": output_devices[:10],
                "app_sessions": app_sessions[:15],
                "timestamp": int(time.time() * 1000),
            }

    def select_media_session(self, session_id: Optional[str]) -> Dict[str, Any]:
        with self._lock:
            self._selected_session_id = session_id if session_id else None
            return self.get_state()

    def set_volume(self, level_percent: int) -> Dict[str, Any]:
        level_percent = max(0, min(100, int(level_percent)))
        self._fallback_volume = level_percent

        def _do_set() -> None:
            _init_com_mta()
            ep = None
            try:
                ep = self._get_endpoint_volume()
                ep.SetMasterVolumeLevelScalar(float(level_percent) / 100.0, None)
                if level_percent > 0 and bool(ep.GetMute()):
                    ep.SetMute(0, None)
                    self._fallback_muted = False
            finally:
                ep = None
                gc.collect()

        try:
            self._com_pool.submit(_do_set).result(timeout=2.0)
        except Exception:
            pass
        return self.get_state(include_thumbnails=False)

    def adjust_volume(self, delta: int) -> Dict[str, Any]:
        st = self.get_state(include_thumbnails=False)
        target = max(0, min(100, st["volume_percent"] + int(delta)))
        return self.set_volume(target)

    def set_mute(self, mute: Optional[bool] = None) -> Dict[str, Any]:
        def _do_mute() -> None:
            _init_com_mta()
            ep = None
            try:
                ep = self._get_endpoint_volume()
                current_mute = bool(ep.GetMute())
                new_mute = (not current_mute) if mute is None else bool(mute)
                ep.SetMute(1 if new_mute else 0, None)
                self._fallback_muted = new_mute
            finally:
                ep = None
                gc.collect()

        try:
            self._com_pool.submit(_do_mute).result(timeout=2.0)
        except Exception:
            self._fallback_muted = (not self._fallback_muted) if mute is None else bool(mute)
        return self.get_state(include_thumbnails=False)

    def set_app_session_volume(
        self, pid: int, volume_percent: int, mute: Optional[bool] = None
    ) -> Dict[str, Any]:
        volume_percent = max(0, min(100, int(volume_percent)))

        def _do_app_vol() -> None:
            _init_com_mta()
            sessions = None
            try:
                sessions = AudioUtilities.GetAllSessions()
                for s in sessions:
                    if s.Process and s.Process.pid == int(pid):
                        svol = s.SimpleAudioVolume
                        svol.SetMasterVolume(float(volume_percent) / 100.0, None)
                        if mute is not None:
                            svol.SetMute(1 if mute else 0, None)
                        svol = None
                        break
            finally:
                sessions = None
                gc.collect()

        try:
            self._com_pool.submit(_do_app_vol).result(timeout=2.0)
        except Exception:
            pass
        return self.get_state(include_thumbnails=False)

    def select_output_device(self, device_id: str) -> Dict[str, Any]:
        self._selected_device_id = device_id
        st = self.get_state(include_thumbnails=False)
        for dev in st["output_devices"]:
            dev["is_default"] = dev["id"] == device_id
        return st

    def _send_win32_window_appcommand(self, hwnd: int, cmd: str) -> bool:
        """Send WM_APPCOMMAND directly to a specific Win32 media player window (e.g. VLC)."""
        appcmd_map = {
            "play": APPCOMMAND_MEDIA_PLAY,
            "pause": APPCOMMAND_MEDIA_PAUSE,
            "play_pause": APPCOMMAND_MEDIA_PLAY_PAUSE,
            "next": APPCOMMAND_MEDIA_NEXTTRACK,
            "previous": APPCOMMAND_MEDIA_PREVIOUSTRACK,
            "prev": APPCOMMAND_MEDIA_PREVIOUSTRACK,
            "stop": APPCOMMAND_MEDIA_STOP,
        }
        ac = appcmd_map.get(cmd, APPCOMMAND_MEDIA_PLAY_PAUSE)

        def _post_on_desktop() -> bool:
            if not win32gui.IsWindow(hwnd):
                return False
            lparam = ac << 16
            win32gui.PostMessage(hwnd, WM_APPCOMMAND, hwnd, lparam)
            return True

        try:
            return self._desktop_pool.submit(_post_on_desktop).result(timeout=1.5)
        except Exception:
            return False

    def send_media_transport(
        self,
        command: str,
        session_id: Optional[str] = None,
        position_seconds: Optional[float] = None,
        delta_seconds: Optional[float] = None,
    ) -> Dict[str, Any]:
        """
        Execute session-targeted or system-wide media playback & seek commands:
        - command: 'play' | 'pause' | 'play_pause' | 'next' | 'previous' | 'stop' | 'seek' | 'seek_relative'
        - session_id: optional target media session ID (prevents sending commands to the wrong app)
        """
        cmd = command.lower().strip()
        if cmd in ("volume_up", "volume_down", "mute"):
            vk_map = {
                "volume_up": VK_VOLUME_UP,
                "volume_down": VK_VOLUME_DOWN,
                "mute": VK_VOLUME_MUTE,
            }
            vk = vk_map[cmd]
            ctypes.windll.user32.keybd_event(vk, 0, 0, 0)
            ctypes.windll.user32.keybd_event(vk, 0, 2, 0)
            return {"success": True, "command": cmd, "state": self.get_state()}

        target_sid = session_id or self._selected_session_id or ""
        if session_id:
            self._selected_session_id = session_id

        # Handle relative seek (+10s / -10s) by computing target position from current state
        if cmd == "seek_relative" and delta_seconds is not None:
            cur_st = self.get_state(include_thumbnails=False)
            act_sess = cur_st.get("active_session") or {}
            cur_pos = float(act_sess.get("position_seconds") or 0.0)
            dur = float(act_sess.get("duration_seconds") or 0.0)
            new_pos = max(0.0, cur_pos + float(delta_seconds))
            if dur > 0:
                new_pos = min(dur, new_pos)
            position_seconds = new_pos
            cmd = "seek"

        # 1. If targeting a Win32 desktop media window session (e.g. win32_vlc.exe_<hwnd>)
        if target_sid.startswith("win32_"):
            parts = target_sid.split("_")
            try:
                hwnd = int(parts[-1])
                ok = self._send_win32_window_appcommand(hwnd, cmd)
                time.sleep(0.12)
                return {
                    "success": ok,
                    "command": cmd,
                    "session_id": target_sid,
                    "state": self.get_state(),
                }
            except Exception as e:
                return {"success": False, "message": str(e)}

        # 2. Target specific GSMTC session via persistent WinRT bridge
        gsmtc_res = self._call_gsmtc_bridge(
            {
                "cmd": "control",
                "session_id": target_sid,
                "action": cmd,
                "position_seconds": float(position_seconds or 0.0),
            }
        )
        if gsmtc_res.get("ok"):
            time.sleep(0.15)
            return {
                "success": True,
                "command": cmd,
                "session_id": gsmtc_res.get("session_id") or target_sid,
                "state": self.get_state(),
            }

        # 3. Fallback to Win32 hardware media keys if no GSMTC session matched (only for transport commands, not seek)
        vk_fallback = {
            "play": VK_MEDIA_PLAY_PAUSE,
            "pause": VK_MEDIA_PLAY_PAUSE,
            "play_pause": VK_MEDIA_PLAY_PAUSE,
            "next": VK_MEDIA_NEXT_TRACK,
            "previous": VK_MEDIA_PREV_TRACK,
            "prev": VK_MEDIA_PREV_TRACK,
            "stop": VK_MEDIA_STOP,
        }
        vk = vk_fallback.get(cmd)
        if vk:
            try:
                ctypes.windll.user32.keybd_event(vk, 0, 0, 0)
                ctypes.windll.user32.keybd_event(vk, 0, 2, 0)
                time.sleep(0.12)
                return {
                    "success": True,
                    "command": cmd,
                    "session_id": target_sid or "system_vk",
                    "state": self.get_state(),
                }
            except Exception as e:
                return {"success": False, "message": str(e)}

        return {
            "success": False,
            "command": cmd,
            "message": gsmtc_res.get("error") or f"Command '{cmd}' is not supported by the current media source.",
            "state": self.get_state(),
        }


media_audio = MediaAudioManager()
