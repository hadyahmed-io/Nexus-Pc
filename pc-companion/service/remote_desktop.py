import io
import time
import base64
import ctypes
from concurrent.futures import ThreadPoolExecutor
from ctypes import wintypes
from typing import Dict, Any, List, Optional, Tuple

from PIL import Image, ImageGrab, ImageDraw


def _enable_dpi_awareness() -> None:
    """
    Ensure process uses Per-Monitor V2 physical pixel coordinates once at startup
    so GetCursorPos / SetCursorPos / GetSystemMetrics match ImageGrab physical pixels
    1:1 regardless of Windows display scaling (125%, 150%, 175%, etc.).
    """
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


_enable_dpi_awareness()

# Configure 64-bit safe Win32 / GDI handle signatures
try:
    _u32 = ctypes.windll.user32
    _g32 = ctypes.windll.gdi32
    _u32.OpenDesktopW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    _u32.OpenDesktopW.restype = wintypes.HANDLE
    _u32.SetThreadDesktop.argtypes = [wintypes.HANDLE]
    _u32.SetThreadDesktop.restype = wintypes.BOOL
    _u32.GetDC.argtypes = [wintypes.HWND]
    _u32.GetDC.restype = wintypes.HDC
    _u32.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
    _u32.ReleaseDC.restype = ctypes.c_int
    _g32.GetDeviceCaps.argtypes = [wintypes.HDC, ctypes.c_int]
    _g32.GetDeviceCaps.restype = ctypes.c_int
except Exception:
    pass


def _attach_thread_to_interactive_desktop() -> None:
    try:
        user32 = ctypes.windll.user32
        h_desk = user32.OpenDesktopW("Default", 0, False, 0x01FF)
        if h_desk:
            user32.SetThreadDesktop(h_desk)
    except Exception:
        pass

# Win32 SendInput Constants & Structures
INPUT_MOUSE = 0
INPUT_KEYBOARD = 1

MOUSEEVENTF_MOVE = 0x0001
MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004
MOUSEEVENTF_RIGHTDOWN = 0x0008
MOUSEEVENTF_RIGHTUP = 0x0010
MOUSEEVENTF_MIDDLEDOWN = 0x0020
MOUSEEVENTF_MIDDLEUP = 0x0040
MOUSEEVENTF_WHEEL = 0x0800
MOUSEEVENTF_HWHEEL = 0x01000
MOUSEEVENTF_ABSOLUTE = 0x8000

KEYEVENTF_EXTENDEDKEY = 0x0001
KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_UNICODE = 0x0004
KEYEVENTF_SCANCODE = 0x0008

ULONG_PTR = ctypes.c_uint64 if ctypes.sizeof(ctypes.c_void_p) == 8 else ctypes.c_uint32


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", wintypes.LONG),
        ("dy", wintypes.LONG),
        ("mouseData", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", wintypes.WORD),
        ("wScan", wintypes.WORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


class HARDWAREINPUT(ctypes.Structure):
    _fields_ = [
        ("uMsg", wintypes.DWORD),
        ("wParamL", wintypes.WORD),
        ("wParamH", wintypes.WORD),
    ]


class _INPUT_UNION(ctypes.Union):
    _fields_ = [
        ("mi", MOUSEINPUT),
        ("ki", KEYBDINPUT),
        ("hi", HARDWAREINPUT),
    ]


class INPUT(ctypes.Structure):
    _fields_ = [
        ("type", wintypes.DWORD),
        ("union", _INPUT_UNION),
    ]


class POINT(ctypes.Structure):
    _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]


# Virtual-Key Code Mapping for Windows
VK_MAP: Dict[str, int] = {
    "backspace": 0x08,
    "tab": 0x09,
    "enter": 0x0D,
    "return": 0x0D,
    "shift": 0x10,
    "ctrl": 0x11,
    "control": 0x11,
    "alt": 0x12,
    "pause": 0x13,
    "capslock": 0x14,
    "esc": 0x1B,
    "escape": 0x1B,
    "space": 0x20,
    "pageup": 0x21,
    "pagedown": 0x22,
    "end": 0x23,
    "home": 0x24,
    "left": 0x25,
    "up": 0x26,
    "right": 0x27,
    "down": 0x28,
    "printscreen": 0x2C,
    "insert": 0x2D,
    "delete": 0x2E,
    "del": 0x2E,
    "win": 0x5B,
    "lwin": 0x5B,
    "rwin": 0x5C,
    "apps": 0x5D,
    "f1": 0x70,
    "f2": 0x71,
    "f3": 0x72,
    "f4": 0x73,
    "f5": 0x74,
    "f6": 0x75,
    "f7": 0x76,
    "f8": 0x77,
    "f9": 0x78,
    "f10": 0x79,
    "f11": 0x7A,
    "f12": 0x7B,
    "numlock": 0x90,
    "scrolllock": 0x91,
    "volumemute": 0xAD,
    "volumedown": 0xAE,
    "volumeup": 0xAF,
    "medianext": 0xB0,
    "mediaprev": 0xB1,
    "mediastop": 0xB2,
    "mediaplaypause": 0xB3,
    ";": 0xBA,
    "=": 0xBB,
    ",": 0xBC,
    "-": 0xBD,
    ".": 0xBE,
    "/": 0xBF,
    "`": 0xC0,
    "[": 0xDB,
    "\\": 0xDC,
    "]": 0xDD,
    "'": 0xDE,
}

# Add alphanumeric keys 0-9 and A-Z
for ch_code in range(ord("0"), ord("9") + 1):
    VK_MAP[chr(ch_code)] = ch_code
for ch_code in range(ord("a"), ord("z") + 1):
    VK_MAP[chr(ch_code)] = ch_code - 32  # Windows VK uses uppercase ASCII codes


class RemoteDesktopManager:
    """
    Handles real-time Windows screen capture with cursor overlay, adaptive network quality,
    and genuine Win32 SendInput mouse & keyboard control.
    """

    def __init__(self) -> None:
        self.user32 = ctypes.windll.user32
        self.gdi32 = ctypes.windll.gdi32
        self._desktop_pool = ThreadPoolExecutor(
            max_workers=2, initializer=_attach_thread_to_interactive_desktop
        )
        self._last_capture_size: Optional[Tuple[int, int]] = None
        self.default_width = 1280
        self.default_quality = 65
        self.default_fps = 12

    def get_screen_dimensions(self) -> Tuple[int, int]:
        if self._last_capture_size and self._last_capture_size[0] > 0 and self._last_capture_size[1] > 0:
            return self._last_capture_size
        try:
            hdc = self.user32.GetDC(0)
            if hdc:
                try:
                    # DESKTOPHORZRES = 118, DESKTOPVERTRES = 117 (true physical pixels)
                    phys_w = int(self.gdi32.GetDeviceCaps(hdc, 118))
                    phys_h = int(self.gdi32.GetDeviceCaps(hdc, 117))
                    if phys_w > 0 and phys_h > 0:
                        return phys_w, phys_h
                finally:
                    self.user32.ReleaseDC(0, hdc)
        except Exception:
            pass
        try:
            w = int(self.user32.GetSystemMetrics(0))
            h = int(self.user32.GetSystemMetrics(1))
            if w > 0 and h > 0:
                return w, h
        except Exception:
            pass
        return 1920, 1080

    def get_cursor_position(self) -> Tuple[int, int]:
        pt = POINT()
        try:
            if self.user32.GetPhysicalCursorPos(ctypes.byref(pt)):
                return int(pt.x), int(pt.y)
        except Exception:
            pass
        try:
            if self.user32.GetCursorPos(ctypes.byref(pt)):
                return int(pt.x), int(pt.y)
        except Exception:
            pass
        return 0, 0

    def _set_cursor_position(self, cx: int, cy: int) -> None:
        try:
            self.user32.SetPhysicalCursorPos(int(cx), int(cy))
        except Exception:
            pass
        try:
            self.user32.SetCursorPos(int(cx), int(cy))
        except Exception:
            pass

    def capture_frame(
        self,
        max_width: int = 1280,
        quality: int = 65,
        draw_cursor: bool = True,
    ) -> Dict[str, Any]:
        return self._desktop_pool.submit(
            self._capture_frame_on_desktop, max_width, quality, draw_cursor
        ).result(timeout=3.0)

    def _capture_frame_on_desktop(
        self,
        max_width: int = 1280,
        quality: int = 65,
        draw_cursor: bool = True,
    ) -> Dict[str, Any]:
        """
        Capture the active Windows desktop screen, draw the live cursor position,
        scale to the requested resolution, and encode as a fast JPEG frame.
        """
        t0 = time.perf_counter()
        max_width = max(320, min(int(max_width), 2560))
        quality = max(15, min(int(quality), 95))

        try:
            img = ImageGrab.grab(all_screens=False)
            if img.size[0] > 0 and img.size[1] > 0:
                self._last_capture_size = img.size
        except Exception:
            # Fallback if running in a locked/session-0 desktop state: render an informative status frame
            screen_w, screen_h = self.get_screen_dimensions()
            img = Image.new("RGB", (screen_w, screen_h), color=(15, 20, 30))
            draw = ImageDraw.Draw(img)
            draw.text(
                (60, 60),
                "Windows Desktop Locked or Secure Desktop (UAC/Winlogon) Active",
                fill=(59, 130, 246),
            )

        orig_w, orig_h = img.size
        cx, cy = self.get_cursor_position()
        if orig_w > 0 and orig_h > 0:
            cx = max(0, min(orig_w - 1, cx))
            cy = max(0, min(orig_h - 1, cy))

        if orig_w > max_width:
            scale = max_width / float(orig_w)
            target_h = max(180, int(round(orig_h * scale)))
            img = img.resize((max_width, target_h), Image.Resampling.BILINEAR)

        if draw_cursor and orig_w > 0 and orig_h > 0:
            draw_x = int(round(cx * (img.width / float(orig_w))))
            draw_y = int(round(cy * (img.height / float(orig_h))))
            draw = ImageDraw.Draw(img)
            # Draw high-visibility cursor ring + pointer arrow with tip strictly at (draw_x, draw_y)
            r = max(5, int(round(img.width / 190.0)))
            draw.ellipse(
                (draw_x - r, draw_y - r, draw_x + r, draw_y + r),
                outline=(6, 182, 212),
                width=2,
            )
            draw.polygon(
                [
                    (draw_x, draw_y),
                    (draw_x, draw_y + int(r * 2.2)),
                    (draw_x + int(r * 0.65), draw_y + int(r * 1.65)),
                    (draw_x + int(r * 1.55), draw_y + int(r * 1.55)),
                ],
                fill=(255, 255, 255),
                outline=(15, 23, 42),
            )

        if img.mode != "RGB":
            img = img.convert("RGB")

        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=quality, optimize=False)
        frame_bytes = buf.getvalue()
        b64_data = base64.b64encode(frame_bytes).decode("ascii")
        capture_ms = round((time.perf_counter() - t0) * 1000, 1)

        return {
            "type": "DESKTOP_FRAME",
            "width": img.size[0],
            "height": img.size[1],
            "screen_width": orig_w,
            "screen_height": orig_h,
            "cursor_x": cx,
            "cursor_y": cy,
            "quality": quality,
            "size_bytes": len(frame_bytes),
            "capture_ms": capture_ms,
            "timestamp": int(time.time() * 1000),
            "image_base64": f"data:image/jpeg;base64,{b64_data}",
        }

    @staticmethod
    def compute_adaptive_stream_params(
        rtt_ms: float,
        base_width: int = 1280,
        base_quality: int = 65,
    ) -> Tuple[int, int, float]:
        """
        Adapt resolution, JPEG quality, and frame interval based on network latency (RTT).
        Returns (target_width, target_quality, frame_interval_sec).
        """
        if rtt_ms > 350:
            return min(base_width, 640), min(base_quality, 35), 0.18
        if rtt_ms > 180:
            return min(base_width, 960), min(base_quality, 50), 0.12
        if rtt_ms > 90:
            return min(base_width, 1280), min(base_quality, 65), 0.09
        return base_width, base_quality, 0.07

    def _send_mouse_flag(self, flags: int, mouse_data: int = 0) -> None:
        inp = INPUT(
            type=INPUT_MOUSE,
            union=_INPUT_UNION(
                mi=MOUSEINPUT(
                    dx=0,
                    dy=0,
                    mouseData=wintypes.DWORD(mouse_data & 0xFFFFFFFF),
                    dwFlags=flags,
                    time=0,
                    dwExtraInfo=0,
                )
            ),
        )
        self.user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT))

    def handle_mouse_event(self, payload: Dict[str, Any], dry_run: bool = False) -> Dict[str, Any]:
        return self._desktop_pool.submit(
            self._handle_mouse_event_on_desktop, payload, dry_run
        ).result(timeout=2.0)

    def _handle_mouse_event_on_desktop(self, payload: Dict[str, Any], dry_run: bool = False) -> Dict[str, Any]:
        """
        Execute genuine Win32 mouse input:
        - action: 'move_relative' (dx, dy)
        - action: 'move_absolute' (norm_x, norm_y in 0..1)
        - action: 'click' / 'left_click'
        - action: 'right_click'
        - action: 'middle_click'
        - action: 'double_click'
        - action: 'mouse_down' / 'mouse_up' (button='left'|'right')
        - action: 'scroll' (delta_y, delta_x)
        """
        action = str(payload.get("action", "move_relative")).lower()
        screen_w, screen_h = self.get_screen_dimensions()
        cx, cy = self.get_cursor_position()

        # Optional absolute position before click/action
        if "norm_x" in payload and "norm_y" in payload:
            nx = max(0.0, min(1.0, float(payload["norm_x"])))
            ny = max(0.0, min(1.0, float(payload["norm_y"])))
            cx = int(round(nx * (screen_w - 1)))
            cy = int(round(ny * (screen_h - 1)))
            if not dry_run:
                self._set_cursor_position(cx, cy)

        if action == "move_relative":
            dx = int(round(float(payload.get("dx", 0))))
            dy = int(round(float(payload.get("dy", 0))))
            cx = max(0, min(screen_w - 1, cx + dx))
            cy = max(0, min(screen_h - 1, cy + dy))
            if not dry_run:
                self._set_cursor_position(cx, cy)

        elif action == "move_absolute":
            pass  # Already positioned via norm_x/norm_y above

        elif action in ("click", "left_click"):
            if not dry_run:
                self._send_mouse_flag(MOUSEEVENTF_LEFTDOWN)
                self._send_mouse_flag(MOUSEEVENTF_LEFTUP)

        elif action == "right_click":
            if not dry_run:
                self._send_mouse_flag(MOUSEEVENTF_RIGHTDOWN)
                self._send_mouse_flag(MOUSEEVENTF_RIGHTUP)

        elif action == "middle_click":
            if not dry_run:
                self._send_mouse_flag(MOUSEEVENTF_MIDDLEDOWN)
                self._send_mouse_flag(MOUSEEVENTF_MIDDLEUP)

        elif action == "double_click":
            if not dry_run:
                self._send_mouse_flag(MOUSEEVENTF_LEFTDOWN)
                self._send_mouse_flag(MOUSEEVENTF_LEFTUP)
                time.sleep(0.04)
                self._send_mouse_flag(MOUSEEVENTF_LEFTDOWN)
                self._send_mouse_flag(MOUSEEVENTF_LEFTUP)

        elif action == "mouse_down":
            btn = str(payload.get("button", "left")).lower()
            if not dry_run:
                self._send_mouse_flag(
                    MOUSEEVENTF_RIGHTDOWN if btn == "right" else MOUSEEVENTF_LEFTDOWN
                )

        elif action == "mouse_up":
            btn = str(payload.get("button", "left")).lower()
            if not dry_run:
                self._send_mouse_flag(
                    MOUSEEVENTF_RIGHTUP if btn == "right" else MOUSEEVENTF_LEFTUP
                )

        elif action == "scroll":
            delta_y = int(float(payload.get("delta_y", 0)))
            delta_x = int(float(payload.get("delta_x", 0)))
            if not dry_run:
                if delta_y != 0:
                    self._send_mouse_flag(MOUSEEVENTF_WHEEL, delta_y)
                if delta_x != 0:
                    self._send_mouse_flag(MOUSEEVENTF_HWHEEL, delta_x)

        return {
            "success": True,
            "action": action,
            "cursor_x": cx,
            "cursor_y": cy,
        }

    def _send_vk(self, vk: int, key_up: bool = False) -> None:
        flags = KEYEVENTF_KEYUP if key_up else 0
        if vk in (0x21, 0x22, 0x23, 0x24, 0x25, 0x26, 0x27, 0x28, 0x2D, 0x2E, 0x5B, 0x5C):
            flags |= KEYEVENTF_EXTENDEDKEY
        inp = INPUT(
            type=INPUT_KEYBOARD,
            union=_INPUT_UNION(
                ki=KEYBDINPUT(
                    wVk=vk,
                    wScan=0,
                    dwFlags=flags,
                    time=0,
                    dwExtraInfo=0,
                )
            ),
        )
        self.user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT))

    def _send_unicode_char(self, ch: str) -> None:
        code = ord(ch)
        down = INPUT(
            type=INPUT_KEYBOARD,
            union=_INPUT_UNION(
                ki=KEYBDINPUT(wVk=0, wScan=code, dwFlags=KEYEVENTF_UNICODE, time=0, dwExtraInfo=0)
            ),
        )
        up = INPUT(
            type=INPUT_KEYBOARD,
            union=_INPUT_UNION(
                ki=KEYBDINPUT(
                    wVk=0,
                    wScan=code,
                    dwFlags=KEYEVENTF_UNICODE | KEYEVENTF_KEYUP,
                    time=0,
                    dwExtraInfo=0,
                )
            ),
        )
        self.user32.SendInput(1, ctypes.byref(down), ctypes.sizeof(INPUT))
        self.user32.SendInput(1, ctypes.byref(up), ctypes.sizeof(INPUT))

    def handle_keyboard_event(self, payload: Dict[str, Any], dry_run: bool = False) -> Dict[str, Any]:
        return self._desktop_pool.submit(
            self._handle_keyboard_event_on_desktop, payload, dry_run
        ).result(timeout=2.0)

    def _handle_keyboard_event_on_desktop(self, payload: Dict[str, Any], dry_run: bool = False) -> Dict[str, Any]:
        """
        Execute genuine Win32 keyboard input:
        - action='text': Injects a string of Unicode characters from the phone's native keyboard.
        - action='key': Presses a single virtual key (with optional modifiers ['ctrl', 'alt', 'shift', 'win']).
        - action='shortcut': Presses a combination of keys simultaneously, e.g. keys=['ctrl', 'shift', 'esc'].
        """
        action = str(payload.get("action", "key")).lower()

        if action == "text":
            text = str(payload.get("text", ""))
            if not dry_run:
                for ch in text:
                    if ch == "\n":
                        self._send_vk(VK_MAP["enter"], False)
                        self._send_vk(VK_MAP["enter"], True)
                    else:
                        self._send_unicode_char(ch)
            return {"success": True, "action": "text", "length": len(text)}

        elif action in ("key", "shortcut"):
            keys: List[str] = []
            if "keys" in payload and isinstance(payload["keys"], list):
                keys = [str(k).lower() for k in payload["keys"]]
            else:
                mods = [str(m).lower() for m in payload.get("modifiers", [])]
                main_key = str(payload.get("key", "")).lower()
                keys = mods + ([main_key] if main_key else [])

            vks = []
            for k in keys:
                if k in VK_MAP:
                    vks.append(VK_MAP[k])
                elif len(k) == 1:
                    # Single character fallback
                    if not dry_run:
                        self._send_unicode_char(k)
                    return {"success": True, "action": action, "keys": keys}
                else:
                    return {
                        "success": False,
                        "action": action,
                        "message": f"Unsupported key identifier: '{k}'",
                    }

            if not dry_run and vks:
                for vk in vks:
                    self._send_vk(vk, key_up=False)
                time.sleep(0.02)
                for vk in reversed(vks):
                    self._send_vk(vk, key_up=True)

            return {"success": True, "action": action, "keys": keys}

        return {"success": False, "message": f"Unknown keyboard action: {action}"}


remote_desktop = RemoteDesktopManager()
