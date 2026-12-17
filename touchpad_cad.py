import argparse
import atexit
import copy
import ctypes
from ctypes import wintypes
import json
import math
import os
import struct
import sys
import threading
import time
import uuid
import winreg
import winsound

from PIL import Image, ImageDraw
import pystray

# =============================================================================
# INBYGGDA CAD-PROFILER & STANDARDKONFIGURATION (skrivs till config.json)
# =============================================================================
VK_SHIFT = 0x10
VK_CONTROL = 0x11

PROFILES = {
    "inventor":   {"orbit_mod": VK_SHIFT,   "pan_mod": None},
    "creo":       {"orbit_mod": None,       "pan_mod": VK_SHIFT},
    "solidworks": {"orbit_mod": None,       "pan_mod": VK_CONTROL},
    "fusion":     {"orbit_mod": VK_SHIFT,   "pan_mod": None},
}
PROFILE_NAMES = list(PROFILES.keys())

DEFAULT_CONFIG = {
    "default_profile": "inventor",
    "hotkey": "ctrl+alt+t",
    "beep": True,
    "auto_gestures": True,
    "auto_focus": True,
    "restore_cursor_on_orbit": True,
    "sensitivity": {
        "orbit": 1800.0,
        "pan": 1400.0,
        "pinch_zoom": 16.0,
    },
    "deadzones": {
        "pan": 0.015,
        "pinch": 0.020,
        "orbit": 0.012,
        "motion": 0.0008,
    },
    "timing": {
        "finger_settle_sec": 0.045,
        "release_timeout_sec": 0.15,
    },
    "invert": {
        "x": False,
        "y": False,
        "zoom": True,
    },
    "cad_processes": {
        "inventor.exe": "inventor",
        "xtop.exe": "creo",
        "parametric.exe": "creo",
        "sldworks.exe": "solidworks",
        "fusion360.exe": "fusion",
        "fusion.exe": "fusion",
    },
}

# =============================================================================
# Windows API-definitioner (64-bitars säkra)
# =============================================================================
user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
hid = ctypes.WinDLL("hid", use_last_error=True)
ole32 = ctypes.WinDLL("ole32", use_last_error=True)

LRESULT = ctypes.c_ssize_t
ULONG_PTR = ctypes.c_size_t
WNDPROC = ctypes.WINFUNCTYPE(
    LRESULT, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM
)

WM_INPUT = 0x00FF
WM_TIMER = 0x0113
WM_HOTKEY = 0x0312
WM_ENDSESSION = 0x0016
WM_DESTROY = 0x0002
WM_APP_TOGGLE = 0x8001
WM_APP_EXIT = 0x8002
WM_APP_PROFILE = 0x8003
WM_APP_TOGGLE_AUTOFOCUS = 0x8004
WM_APP_RELOAD_CONFIG = 0x8005
HWND_MESSAGE = wintypes.HWND(-3)

HOTKEY_ID = 1
MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_SHIFT = 0x0004
MOD_WIN = 0x0008
MOD_NOREPEAT = 0x4000

PROCESS_QUERY_LIMITED_INFORMATION = 0x1000

SPECIAL_VKS = {
    "scrolllock": 0x91,
    "scroll": 0x91,
    "pause": 0x13,
    "insert": 0x2D,
    "home": 0x24,
    "end": 0x23,
    "pageup": 0x21,
    "pagedown": 0x22,
    **{f"f{i}": 0x6F + i for i in range(1, 13)},
}

SPI_GETTOUCHPADPARAMETERS = 0x00AE
SPI_SETTOUCHPADPARAMETERS = 0x00AF
SPIF_UPDATEINIFILE = 0x0001
SPIF_SENDCHANGE = 0x0002
TOUCHPAD_PARAMETERS_VERSION_1 = 1
FLAG2_PAN_ENABLED = 1 << 7
FLAG2_ZOOM_ENABLED = 1 << 8

PTP_REG_PATH = r"Software\Microsoft\Windows\CurrentVersion\PrecisionTouchPad"
COINIT_APARTMENTTHREADED = 0x2
CLSCTX_LOCAL_SERVER = 0x4
RPC_E_CHANGED_MODE = -2147417850

RID_INPUT = 0x10000003
RIM_TYPEHID = 2
RIDI_PREPARSEDDATA = 0x20000005
RIDEV_INPUTSINK = 0x00000100

HID_USAGE_PAGE_GENERIC = 0x01
HID_USAGE_PAGE_DIGITIZER = 0x0D
HID_USAGE_TOUCHPAD = 0x05
HID_USAGE_FINGER = 0x22
HID_USAGE_TIP_SWITCH = 0x42
HID_USAGE_CONTACT_ID = 0x51
HID_USAGE_CONTACT_COUNT = 0x54
HID_USAGE_X = 0x30
HID_USAGE_Y = 0x31

HIDP_INPUT = 0
HIDP_STATUS_SUCCESS = 0x00110000

INPUT_MOUSE = 0
INPUT_KEYBOARD = 1
MOUSEEVENTF_MOVE = 0x0001
MOUSEEVENTF_MIDDLEDOWN = 0x0020
MOUSEEVENTF_MIDDLEUP = 0x0040
MOUSEEVENTF_WHEEL = 0x0800
WHEEL_DELTA = 120
KEYEVENTF_KEYUP = 0x0002


class POINT(ctypes.Structure):
    _fields_ = [("x", wintypes.LONG), ("y", wintypes.LONG)]


class GUID(ctypes.Structure):
    _fields_ = [
        ("Data1", wintypes.DWORD),
        ("Data2", wintypes.WORD),
        ("Data3", wintypes.WORD),
        ("Data4", ctypes.c_ubyte * 8),
    ]

    @classmethod
    def from_str(cls, text: str) -> "GUID":
        return cls.from_buffer_copy(uuid.UUID(text).bytes_le)


CLSID_IMMERSIVE_SHELL = GUID.from_str("c2f03a33-21f5-47fa-b4bb-156362a2f239")
IID_ISERVICE_PROVIDER = GUID.from_str("6d5140c1-7436-11ce-8034-00aa006009fa")
SID_IMMERSIVE_SETTINGS_CACHE = GUID.from_str("a919ea73-490e-4d5c-9ba7-97cbc73119fe")
IID_IMMERSIVE_SETTINGS_CACHE = GUID.from_str("4214f6fa-eb36-4e2f-9ca2-23fdc1832df7")


class TOUCHPAD_PARAMETERS_V1(ctypes.Structure):
    _fields_ = [
        ("versionNumber", wintypes.UINT),
        ("maxSupportedContacts", wintypes.UINT),
        ("legacyTouchpadFeatures", wintypes.UINT),
        ("flags1", wintypes.UINT),
        ("flags2", wintypes.UINT),
        ("sensitivityLevel", wintypes.UINT),
        ("cursorSpeed", wintypes.UINT),
        ("feedbackIntensity", wintypes.UINT),
        ("clickForceSensitivity", wintypes.UINT),
        ("rightClickZoneWidth", wintypes.UINT),
        ("rightClickZoneHeight", wintypes.UINT),
    ]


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
    _fields_ = [("type", wintypes.DWORD), ("u", _INPUT_UNION)]


class WNDCLASSEXW(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.UINT),
        ("style", wintypes.UINT),
        ("lpfnWndProc", WNDPROC),
        ("cbClsExtra", ctypes.c_int),
        ("cbWndExtra", ctypes.c_int),
        ("hInstance", wintypes.HINSTANCE),
        ("hIcon", wintypes.HICON),
        ("hCursor", wintypes.HCURSOR),
        ("hbrBackground", wintypes.HBRUSH),
        ("lpszMenuName", wintypes.LPCWSTR),
        ("lpszClassName", wintypes.LPCWSTR),
        ("hIconSm", wintypes.HICON),
    ]


class RAWINPUTDEVICE(ctypes.Structure):
    _fields_ = [
        ("usUsagePage", wintypes.USHORT),
        ("usUsage", wintypes.USHORT),
        ("dwFlags", wintypes.DWORD),
        ("hwndTarget", wintypes.HWND),
    ]


class RAWINPUTHEADER(ctypes.Structure):
    _fields_ = [
        ("dwType", wintypes.DWORD),
        ("dwSize", wintypes.DWORD),
        ("hDevice", wintypes.HANDLE),
        ("wParam", wintypes.WPARAM),
    ]


class HIDP_CAPS(ctypes.Structure):
    _fields_ = [
        ("Usage", wintypes.USHORT),
        ("UsagePage", wintypes.USHORT),
        ("InputReportByteLength", wintypes.USHORT),
        ("OutputReportByteLength", wintypes.USHORT),
        ("FeatureReportByteLength", wintypes.USHORT),
        ("Reserved", wintypes.USHORT * 17),
        ("NumberLinkCollectionNodes", wintypes.USHORT),
        ("NumberInputButtonCaps", wintypes.USHORT),
        ("NumberInputValueCaps", wintypes.USHORT),
        ("NumberInputDataIndices", wintypes.USHORT),
        ("NumberOutputButtonCaps", wintypes.USHORT),
        ("NumberOutputValueCaps", wintypes.USHORT),
        ("NumberOutputDataIndices", wintypes.USHORT),
        ("NumberFeatureButtonCaps", wintypes.USHORT),
        ("NumberFeatureValueCaps", wintypes.USHORT),
        ("NumberFeatureDataIndices", wintypes.USHORT),
    ]


class HIDP_LINK_COLLECTION_NODE(ctypes.Structure):
    _fields_ = [
        ("LinkUsage", wintypes.USHORT),
        ("LinkUsagePage", wintypes.USHORT),
        ("Parent", wintypes.USHORT),
        ("NumberOfChildren", wintypes.USHORT),
        ("NextSibling", wintypes.USHORT),
        ("FirstChild", wintypes.USHORT),
        ("Bitfield", wintypes.ULONG),
        ("UserContext", ctypes.c_void_p),
    ]


class _HIDP_NOT_RANGE(ctypes.Structure):
    _fields_ = [
        ("Usage", wintypes.USHORT),
        ("Reserved1", wintypes.USHORT),
        ("StringIndex", wintypes.USHORT),
        ("Reserved2", wintypes.USHORT),
        ("DesignatorIndex", wintypes.USHORT),
        ("Reserved3", wintypes.USHORT),
        ("DataIndex", wintypes.USHORT),
        ("Reserved4", wintypes.USHORT),
    ]


class _HIDP_RANGE(ctypes.Structure):
    _fields_ = [
        ("UsageMin", wintypes.USHORT),
        ("UsageMax", wintypes.USHORT),
        ("StringMin", wintypes.USHORT),
        ("StringMax", wintypes.USHORT),
        ("DesignatorMin", wintypes.USHORT),
        ("DesignatorMax", wintypes.USHORT),
        ("DataIndexMin", wintypes.USHORT),
        ("DataIndexMax", wintypes.USHORT),
    ]


class _HIDP_VALUE_UNION(ctypes.Union):
    _fields_ = [("Range", _HIDP_RANGE), ("NotRange", _HIDP_NOT_RANGE)]


class HIDP_VALUE_CAPS(ctypes.Structure):
    _fields_ = [
        ("UsagePage", wintypes.USHORT),
        ("ReportID", ctypes.c_ubyte),
        ("IsAlias", ctypes.c_ubyte),
        ("BitField", wintypes.USHORT),
        ("LinkCollection", wintypes.USHORT),
        ("LinkUsage", wintypes.USHORT),
        ("LinkUsagePage", wintypes.USHORT),
        ("IsRange", ctypes.c_ubyte),
        ("IsStringRange", ctypes.c_ubyte),
        ("IsDesignatorRange", ctypes.c_ubyte),
        ("IsAbsolute", ctypes.c_ubyte),
        ("HasNull", ctypes.c_ubyte),
        ("Reserved", ctypes.c_ubyte),
        ("BitSize", wintypes.USHORT),
        ("ReportCount", wintypes.USHORT),
        ("Reserved2", wintypes.USHORT * 5),
        ("UnitsExp", wintypes.ULONG),
        ("Units", wintypes.ULONG),
        ("LogicalMin", wintypes.LONG),
        ("LogicalMax", wintypes.LONG),
        ("PhysicalMin", wintypes.LONG),
        ("PhysicalMax", wintypes.LONG),
        ("u", _HIDP_VALUE_UNION),
    ]


# Funktionssignaturer
kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
kernel32.GetModuleHandleW.restype = wintypes.HMODULE

kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
kernel32.OpenProcess.restype = wintypes.HANDLE

kernel32.QueryFullProcessImageNameW.argtypes = [
    wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)
]
kernel32.QueryFullProcessImageNameW.restype = wintypes.BOOL

kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
kernel32.CloseHandle.restype = wintypes.BOOL

user32.RegisterClassExW.argtypes = [ctypes.POINTER(WNDCLASSEXW)]
user32.RegisterClassExW.restype = wintypes.ATOM

user32.CreateWindowExW.argtypes = [
    wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
    ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
    wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID,
]
user32.CreateWindowExW.restype = wintypes.HWND

user32.DestroyWindow.argtypes = [wintypes.HWND]
user32.DestroyWindow.restype = wintypes.BOOL

user32.DefWindowProcW.argtypes = [
    wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM
]
user32.DefWindowProcW.restype = LRESULT

user32.PostMessageW.argtypes = [
    wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM
]
user32.PostMessageW.restype = wintypes.BOOL

user32.PostQuitMessage.argtypes = [ctypes.c_int]
user32.PostQuitMessage.restype = None

user32.MessageBoxW.argtypes = [
    wintypes.HWND, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.UINT
]
user32.MessageBoxW.restype = ctypes.c_int

user32.GetForegroundWindow.argtypes = []
user32.GetForegroundWindow.restype = wintypes.HWND

user32.GetWindowThreadProcessId.argtypes = [
    wintypes.HWND, ctypes.POINTER(wintypes.DWORD)
]
user32.GetWindowThreadProcessId.restype = wintypes.DWORD

user32.GetCursorPos.argtypes = [ctypes.POINTER(POINT)]
user32.GetCursorPos.restype = wintypes.BOOL

user32.SetCursorPos.argtypes = [ctypes.c_int, ctypes.c_int]
user32.SetCursorPos.restype = wintypes.BOOL

user32.SetTimer.argtypes = [wintypes.HWND, ctypes.c_size_t, wintypes.UINT, ctypes.c_void_p]
user32.SetTimer.restype = ctypes.c_size_t

user32.KillTimer.argtypes = [wintypes.HWND, ctypes.c_size_t]
user32.KillTimer.restype = wintypes.BOOL

user32.RegisterHotKey.argtypes = [
    wintypes.HWND, ctypes.c_int, wintypes.UINT, wintypes.UINT
]
user32.RegisterHotKey.restype = wintypes.BOOL

user32.UnregisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int]
user32.UnregisterHotKey.restype = wintypes.BOOL

user32.SystemParametersInfoW.argtypes = [
    wintypes.UINT, wintypes.UINT, ctypes.c_void_p, wintypes.UINT
]
user32.SystemParametersInfoW.restype = wintypes.BOOL

user32.RegisterRawInputDevices.argtypes = [
    ctypes.POINTER(RAWINPUTDEVICE), wintypes.UINT, wintypes.UINT
]
user32.RegisterRawInputDevices.restype = wintypes.BOOL

user32.GetRawInputData.argtypes = [
    wintypes.HANDLE, wintypes.UINT, ctypes.c_void_p,
    ctypes.POINTER(wintypes.UINT), wintypes.UINT,
]
user32.GetRawInputData.restype = wintypes.UINT

user32.GetRawInputDeviceInfoW.argtypes = [
    wintypes.HANDLE, wintypes.UINT, ctypes.c_void_p, ctypes.POINTER(wintypes.UINT)
]
user32.GetRawInputDeviceInfoW.restype = wintypes.UINT

user32.GetMessageW.argtypes = [
    ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT
]
user32.GetMessageW.restype = wintypes.BOOL

user32.TranslateMessage.argtypes = [ctypes.POINTER(wintypes.MSG)]
user32.TranslateMessage.restype = wintypes.BOOL

user32.DispatchMessageW.argtypes = [ctypes.POINTER(wintypes.MSG)]
user32.DispatchMessageW.restype = LRESULT

user32.SendInput.argtypes = [wintypes.UINT, ctypes.POINTER(INPUT), ctypes.c_int]
user32.SendInput.restype = wintypes.UINT

user32.MapVirtualKeyW.argtypes = [wintypes.UINT, wintypes.UINT]
user32.MapVirtualKeyW.restype = wintypes.UINT

hid.HidP_GetCaps.argtypes = [ctypes.c_void_p, ctypes.POINTER(HIDP_CAPS)]
hid.HidP_GetCaps.restype = ctypes.c_long

hid.HidP_GetLinkCollectionNodes.argtypes = [
    ctypes.POINTER(HIDP_LINK_COLLECTION_NODE),
    ctypes.POINTER(wintypes.ULONG),
    ctypes.c_void_p,
]
hid.HidP_GetLinkCollectionNodes.restype = ctypes.c_long

hid.HidP_GetValueCaps.argtypes = [
    ctypes.c_int, ctypes.POINTER(HIDP_VALUE_CAPS),
    ctypes.POINTER(wintypes.USHORT), ctypes.c_void_p,
]
hid.HidP_GetValueCaps.restype = ctypes.c_long

hid.HidP_GetUsageValue.argtypes = [
    ctypes.c_int, wintypes.USHORT, wintypes.USHORT, wintypes.USHORT,
    ctypes.POINTER(wintypes.ULONG), ctypes.c_void_p, ctypes.c_void_p, wintypes.ULONG,
]
hid.HidP_GetUsageValue.restype = ctypes.c_long

hid.HidP_GetUsages.argtypes = [
    ctypes.c_int, wintypes.USHORT, wintypes.USHORT,
    ctypes.POINTER(wintypes.USHORT), ctypes.POINTER(wintypes.ULONG),
    ctypes.c_void_p, ctypes.c_void_p, wintypes.ULONG,
]
hid.HidP_GetUsages.restype = ctypes.c_long

ole32.CoInitializeEx.argtypes = [ctypes.c_void_p, wintypes.DWORD]
ole32.CoInitializeEx.restype = ctypes.c_long

ole32.CoUninitialize.argtypes = []
ole32.CoUninitialize.restype = None

ole32.CoCreateInstance.argtypes = [
    ctypes.POINTER(GUID),
    ctypes.c_void_p,
    wintypes.DWORD,
    ctypes.POINTER(GUID),
    ctypes.POINTER(ctypes.c_void_p),
]
ole32.CoCreateInstance.restype = ctypes.c_long


# =============================================================================
# Sökvägar, config.json-hantering & debug-loggning
# =============================================================================
def _get_app_dir() -> str:
    if getattr(sys, "frozen", False):
        return os.path.dirname(os.path.abspath(sys.executable))
    return os.path.dirname(os.path.abspath(__file__))


def _get_config_path() -> str:
    return os.path.join(_get_app_dir(), "config.json")


def _show_warning(title: str, message: str):
    if sys.stdout is None:
        threading.Thread(
            target=lambda: user32.MessageBoxW(None, message, title, 0x30),
            daemon=True,
        ).start()
    else:
        print(f"[VARNING] {message}", flush=True)


def _merge_config(raw: dict) -> dict:
    """Slår ihop användarens config med standardvärden utan att tappa borttagna CAD-processer."""
    merged = copy.deepcopy(DEFAULT_CONFIG)
    if not isinstance(raw, dict):
        return merged

    for key in (
        "default_profile", "hotkey", "beep",
        "auto_gestures", "auto_focus", "restore_cursor_on_orbit",
    ):
        if key in raw:
            merged[key] = raw[key]

    for section in ("sensitivity", "deadzones", "timing", "invert"):
        if isinstance(raw.get(section), dict):
            for k, v in raw[section].items():
                if k in merged[section]:
                    merged[section][k] = v

    if isinstance(raw.get("cad_processes"), dict):
        merged["cad_processes"] = {
            str(exe).strip().lower(): str(prof).strip().lower()
            for exe, prof in raw["cad_processes"].items()
            if str(exe).strip()
        }

    return merged


def load_or_create_config(config_path: str) -> tuple[dict, bool, str | None]:
    """Returnerar (config_dict, created_new, error_message)."""
    if not os.path.exists(config_path):
        cfg = copy.deepcopy(DEFAULT_CONFIG)
        try:
            with open(config_path, "w", encoding="utf-8") as f:
                json.dump(cfg, f, indent=2, ensure_ascii=False)
                f.write("\n")
            return cfg, True, None
        except OSError as exc:
            return cfg, False, f"Kunde inte skapa {config_path}: {exc}"

    try:
        with open(config_path, "r", encoding="utf-8-sig") as f:
            raw = json.load(f)
        return _merge_config(raw), False, None
    except (OSError, json.JSONDecodeError) as exc:
        return (
            copy.deepcopy(DEFAULT_CONFIG),
            False,
            f"Fel vid inläsning av {config_path}: {exc}",
        )


class DebugLogger:
    def __init__(self, enabled: bool):
        self.enabled = enabled
        self.log_path = (
            os.path.join(_get_app_dir(), "touchpad_cad_debug.log")
            if enabled and sys.stdout is None
            else None
        )

    def log(self, message: str):
        if not self.enabled:
            return
        stamp = time.strftime("%H:%M:%S")
        line = f"[{stamp}] {message}"
        if sys.stdout is not None:
            print(line, flush=True)
        elif self.log_path:
            try:
                with open(self.log_path, "a", encoding="utf-8") as f:
                    f.write(line + "\n")
            except OSError:
                pass


# =============================================================================
# Automatisk växling av Windows 11 systemgester
# =============================================================================
class WindowsGestureManager:
    def __init__(self, enabled: bool, logger: DebugLogger):
        self.enabled = enabled
        self.logger = logger
        self.cad_mode_active = False
        self.saved_pan = True
        self.saved_zoom = True
        self.saved_three_finger = 1
        self.captured = False

        if self.enabled:
            self._capture_initial_state()

    def set_enabled(self, enabled: bool):
        if self.enabled == enabled:
            return
        if not enabled:
            self.restore()
            self.enabled = False
        else:
            self.enabled = True
            if not self.captured:
                self._capture_initial_state()

    def _get_touchpad_params(self) -> TOUCHPAD_PARAMETERS_V1 | None:
        params = TOUCHPAD_PARAMETERS_V1()
        params.versionNumber = TOUCHPAD_PARAMETERS_VERSION_1
        ok = user32.SystemParametersInfoW(
            SPI_GETTOUCHPADPARAMETERS, ctypes.sizeof(params), ctypes.byref(params), 0
        )
        return params if ok else None

    def _set_two_finger_gestures(self, pan: bool, zoom: bool) -> bool:
        params = self._get_touchpad_params()
        if params is None:
            self.logger.log("Windows-gester: SPI_GETTOUCHPADPARAMETERS saknas (kräver Win11 24H2+).")
            return False
        flags2 = params.flags2
        if pan:
            flags2 |= FLAG2_PAN_ENABLED
        else:
            flags2 &= ~FLAG2_PAN_ENABLED
        if zoom:
            flags2 |= FLAG2_ZOOM_ENABLED
        else:
            flags2 &= ~FLAG2_ZOOM_ENABLED

        params.flags2 = flags2
        params.versionNumber = TOUCHPAD_PARAMETERS_VERSION_1
        ok = bool(
            user32.SystemParametersInfoW(
                SPI_SETTOUCHPADPARAMETERS,
                ctypes.sizeof(params),
                ctypes.byref(params),
                SPIF_UPDATEINIFILE | SPIF_SENDCHANGE,
            )
        )
        self.logger.log(f"Windows-gester: 2-finger pan={pan}, zoom={zoom} (ok={ok})")
        return ok

    def _read_three_finger_reg(self) -> int:
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, PTP_REG_PATH) as key:
                val, _ = winreg.QueryValueEx(key, "ThreeFingerSlideEnabled")
                return int(val)
        except OSError:
            return 1

    def _write_three_finger_reg(self, value: int):
        try:
            with winreg.CreateKey(winreg.HKEY_CURRENT_USER, PTP_REG_PATH) as key:
                winreg.SetValueEx(
                    key, "ThreeFingerSlideEnabled", 0, winreg.REG_DWORD, int(value)
                )
        except OSError as exc:
            self.logger.log(f"Windows-gester: kunde inte skriva register ({exc})")
            return
        notified = self._notify_explorer_three_finger()
        self.logger.log(f"Windows-gester: ThreeFingerSlideEnabled={value} (explorer_ok={notified})")

    def _notify_explorer_three_finger(self) -> bool:
        hr_init = ole32.CoInitializeEx(None, COINIT_APARTMENTTHREADED)
        did_init = hr_init >= 0
        if not did_init and hr_init != RPC_E_CHANGED_MODE:
            return False

        sp_ptr = ctypes.c_void_p()
        cache_ptr = ctypes.c_void_p()
        try:
            hr = ole32.CoCreateInstance(
                ctypes.byref(CLSID_IMMERSIVE_SHELL),
                None,
                CLSCTX_LOCAL_SERVER,
                ctypes.byref(IID_ISERVICE_PROVIDER),
                ctypes.byref(sp_ptr),
            )
            if hr < 0 or not sp_ptr.value:
                return False

            sp_vtbl = ctypes.cast(
                sp_ptr, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))
            )[0]
            if not sp_vtbl or not sp_vtbl[3]:
                return False

            query_service = ctypes.WINFUNCTYPE(
                ctypes.c_long,
                ctypes.c_void_p,
                ctypes.POINTER(GUID),
                ctypes.POINTER(GUID),
                ctypes.POINTER(ctypes.c_void_p),
            )(sp_vtbl[3])

            hr = query_service(
                sp_ptr,
                ctypes.byref(SID_IMMERSIVE_SETTINGS_CACHE),
                ctypes.byref(IID_IMMERSIVE_SETTINGS_CACHE),
                ctypes.byref(cache_ptr),
            )
            if hr < 0 or not cache_ptr.value:
                return False

            cache_vtbl = ctypes.cast(
                cache_ptr, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))
            )[0]
            if not cache_vtbl or not cache_vtbl[3]:
                return False

            on_setting_changed = ctypes.WINFUNCTYPE(
                ctypes.c_long, ctypes.c_void_p, wintypes.UINT
            )(cache_vtbl[3])

            for setting_id in (0x11, 0x10):
                on_setting_changed(cache_ptr, setting_id)
            return True
        except Exception:
            return False
        finally:
            release_proto = ctypes.WINFUNCTYPE(wintypes.ULONG, ctypes.c_void_p)
            for ptr in (cache_ptr, sp_ptr):
                if ptr.value:
                    vtbl = ctypes.cast(
                        ptr, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))
                    )[0]
                    if vtbl and vtbl[2]:
                        release_proto(vtbl[2])(ptr)
            if did_init:
                ole32.CoUninitialize()

    def _capture_initial_state(self):
        params = self._get_touchpad_params()
        pan = bool(params.flags2 & FLAG2_PAN_ENABLED) if params else True
        zoom = bool(params.flags2 & FLAG2_ZOOM_ENABLED) if params else True
        three = self._read_three_finger_reg()

        if not pan and not zoom and three == 0:
            self.saved_pan = True
            self.saved_zoom = True
            self.saved_three_finger = 1
        else:
            self.saved_pan = pan
            self.saved_zoom = zoom
            self.saved_three_finger = three

        self.captured = True
        self.logger.log(
            f"Sparade Windows-gester: pan={self.saved_pan}, "
            f"zoom={self.saved_zoom}, 3-finger={self.saved_three_finger}"
        )

    def set_cad_mode(self, active: bool, force: bool = False):
        if not self.enabled or (not force and self.cad_mode_active == active):
            return
        if active:
            self._set_two_finger_gestures(pan=False, zoom=False)
            self._write_three_finger_reg(0)
            self.cad_mode_active = True
        else:
            self._set_two_finger_gestures(pan=self.saved_pan, zoom=self.saved_zoom)
            self._write_three_finger_reg(self.saved_three_finger)
            self.cad_mode_active = False

    def restore(self):
        self.set_cad_mode(False)


# =============================================================================
# Hjälpfunktioner: SendInput, pekare, aktiv process, snabbknapp, ljud & ikon
# =============================================================================
def _send_inputs(items: list[INPUT]):
    if not items:
        return
    arr = (INPUT * len(items))(*items)
    user32.SendInput(len(items), arr, ctypes.sizeof(INPUT))


def _key_event(vk: int, key_up: bool = False) -> INPUT:
    scan = user32.MapVirtualKeyW(vk, 0)
    flags = KEYEVENTF_KEYUP if key_up else 0
    return INPUT(type=INPUT_KEYBOARD, u=_INPUT_UNION(ki=KEYBDINPUT(vk, scan, flags, 0, 0)))


def _mouse_event(dx: int = 0, dy: int = 0, data: int = 0, flags: int = 0) -> INPUT:
    return INPUT(
        type=INPUT_MOUSE,
        u=_INPUT_UNION(mi=MOUSEINPUT(dx, dy, data & 0xFFFFFFFF, flags, 0, 0)),
    )


def _get_cursor_pos() -> tuple[int, int] | None:
    pt = POINT()
    if user32.GetCursorPos(ctypes.byref(pt)):
        return int(pt.x), int(pt.y)
    return None


def _set_cursor_pos(x: int, y: int):
    user32.SetCursorPos(int(x), int(y))


def _get_process_exe_for_hwnd(hwnd: int) -> str | None:
    if not hwnd:
        return None
    pid = wintypes.DWORD(0)
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    if not pid.value:
        return None

    hproc = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid.value)
    if not hproc:
        return None
    try:
        buf_len = wintypes.DWORD(1024)
        buf = ctypes.create_unicode_buffer(buf_len.value)
        if kernel32.QueryFullProcessImageNameW(hproc, 0, buf, ctypes.byref(buf_len)):
            return os.path.basename(buf.value).lower()
        return None
    finally:
        kernel32.CloseHandle(hproc)


def parse_hotkey(spec: str) -> tuple[int, int]:
    mods = 0
    vk = None
    for raw in spec.split("+"):
        token = raw.strip().lower()
        if not token:
            continue
        if token in ("ctrl", "control"):
            mods |= MOD_CONTROL
        elif token == "alt":
            mods |= MOD_ALT
        elif token == "shift":
            mods |= MOD_SHIFT
        elif token in ("win", "super"):
            mods |= MOD_WIN
        elif token in SPECIAL_VKS:
            vk = SPECIAL_VKS[token]
        elif len(token) == 1 and token.isalnum():
            vk = ord(token.upper())
        else:
            raise ValueError(f"Okänd tangent i snabbknapp: '{raw}'")

    if vk is None:
        raise ValueError(f"Ingen huvudtangent angiven i '{spec}'")
    return mods | MOD_NOREPEAT, vk


def _play_beep(freq: int, duration_ms: int):
    def _worker():
        try:
            winsound.Beep(freq, duration_ms)
        except RuntimeError:
            pass

    threading.Thread(target=_worker, daemon=True).start()


def _create_tray_icon(state: str) -> Image.Image:
    """state: 'active' (grön), 'standby' (blå), 'paused' (grå)."""
    img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    if state == "active":
        draw.ellipse((4, 4, 60, 60), fill=(22, 163, 74, 255))
        draw.ellipse((18, 18, 46, 46), outline=(255, 255, 255, 255), width=5)
        draw.ellipse((28, 28, 36, 36), fill=(255, 255, 255, 255))
    elif state == "standby":
        draw.ellipse((4, 4, 60, 60), fill=(37, 99, 235, 255))
        draw.ellipse((20, 20, 44, 44), outline=(255, 255, 255, 255), width=4)
    else:
        draw.ellipse((4, 4, 60, 60), fill=(107, 114, 128, 255))
        draw.rectangle((21, 18, 28, 46), fill=(255, 255, 255, 255))
        draw.rectangle((36, 18, 43, 46), fill=(255, 255, 255, 255))
    return img


# =============================================================================
# Avkodning av Windows Precision Touchpad
# =============================================================================
class TouchpadDevice:
    def __init__(self, hdevice: int):
        size = wintypes.UINT(0)
        user32.GetRawInputDeviceInfoW(hdevice, RIDI_PREPARSEDDATA, None, ctypes.byref(size))
        if size.value == 0:
            raise RuntimeError("Kunde inte läsa HID preparsed data.")

        self.preparsed_buf = ctypes.create_string_buffer(size.value)
        self.preparsed_ptr = ctypes.c_void_p(ctypes.addressof(self.preparsed_buf))
        user32.GetRawInputDeviceInfoW(
            hdevice, RIDI_PREPARSEDDATA, self.preparsed_ptr, ctypes.byref(size)
        )

        caps = HIDP_CAPS()
        if hid.HidP_GetCaps(self.preparsed_ptr, ctypes.byref(caps)) != HIDP_STATUS_SUCCESS:
            raise RuntimeError("HidP_GetCaps misslyckades.")

        node_count = wintypes.ULONG(caps.NumberLinkCollectionNodes)
        nodes = (HIDP_LINK_COLLECTION_NODE * node_count.value)()
        hid.HidP_GetLinkCollectionNodes(nodes, ctypes.byref(node_count), self.preparsed_ptr)

        self.finger_collections = [
            i for i in range(node_count.value)
            if nodes[i].LinkUsagePage == HID_USAGE_PAGE_DIGITIZER
            and nodes[i].LinkUsage == HID_USAGE_FINGER
        ]

        self.max_x = 1000.0
        self.max_y = 1000.0
        val_count = wintypes.USHORT(caps.NumberInputValueCaps)
        if val_count.value > 0:
            vcaps = (HIDP_VALUE_CAPS * val_count.value)()
            if hid.HidP_GetValueCaps(
                HIDP_INPUT, vcaps, ctypes.byref(val_count), self.preparsed_ptr
            ) == HIDP_STATUS_SUCCESS:
                for i in range(val_count.value):
                    vc = vcaps[i]
                    if vc.UsagePage == HID_USAGE_PAGE_GENERIC and not vc.IsRange:
                        if vc.u.NotRange.Usage == HID_USAGE_X and vc.LogicalMax > 0:
                            self.max_x = float(vc.LogicalMax)
                        elif vc.u.NotRange.Usage == HID_USAGE_Y and vc.LogicalMax > 0:
                            self.max_y = float(vc.LogicalMax)

        self.expected_contacts = 0
        self.seen_slots = 0
        self.frame_active: dict[int, tuple[float, float]] = {}

    def _get_value(self, page: int, lc: int, usage: int, ptr: int, length: int):
        val = wintypes.ULONG(0)
        st = hid.HidP_GetUsageValue(
            HIDP_INPUT, page, lc, usage,
            ctypes.byref(val), self.preparsed_ptr, ctypes.c_void_p(ptr), length,
        )
        return val.value if st == HIDP_STATUS_SUCCESS else None

    def _is_tip_down(self, lc: int, ptr: int, length: int) -> bool:
        usages = (wintypes.USHORT * 16)()
        ul = wintypes.ULONG(16)
        st = hid.HidP_GetUsages(
            HIDP_INPUT, HID_USAGE_PAGE_DIGITIZER, lc,
            usages, ctypes.byref(ul), self.preparsed_ptr, ctypes.c_void_p(ptr), length,
        )
        if st != HIDP_STATUS_SUCCESS:
            return False
        return any(usages[i] == HID_USAGE_TIP_SWITCH for i in range(ul.value))

    def parse_report(self, report_ptr: int, report_len: int):
        count = self._get_value(
            HID_USAGE_PAGE_DIGITIZER, 0, HID_USAGE_CONTACT_COUNT, report_ptr, report_len
        )
        if count is not None and count > 0:
            self.expected_contacts = count
            self.seen_slots = 0
            self.frame_active = {}
        elif count == 0 and self.expected_contacts == 0:
            return {}

        if self.expected_contacts == 0:
            return None

        for lc in self.finger_collections:
            if self.seen_slots >= self.expected_contacts:
                break
            cid = self._get_value(
                HID_USAGE_PAGE_DIGITIZER, lc, HID_USAGE_CONTACT_ID, report_ptr, report_len
            )
            x = self._get_value(HID_USAGE_PAGE_GENERIC, lc, HID_USAGE_X, report_ptr, report_len)
            y = self._get_value(HID_USAGE_PAGE_GENERIC, lc, HID_USAGE_Y, report_ptr, report_len)
            if cid is None or x is None or y is None:
                continue

            self.seen_slots += 1
            if self._is_tip_down(lc, report_ptr, report_len):
                self.frame_active[cid] = (x / self.max_x, y / self.max_y)

        if self.seen_slots >= self.expected_contacts:
            completed = dict(self.frame_active)
            self.expected_contacts = 0
            return completed

        return None


# =============================================================================
# Geststyrning med config.json, fokusdetektering, pivot-återställning & systemfält
# =============================================================================
class TouchpadCADController:
    def __init__(self, config_path: str, cli_args: argparse.Namespace):
        self.config_path = config_path
        self.cli_args = cli_args
        self.logger = DebugLogger(enabled=bool(cli_args.debug))

        self.hwnd = None
        self.tray = None
        self.icon_active = _create_tray_icon("active")
        self.icon_standby = _create_tray_icon("standby")
        self.icon_paused = _create_tray_icon("paused")

        self.manual_paused = False
        self.cad_in_focus = False
        self.effectively_active = False
        self.last_fg_hwnd = None
        self.last_fg_exe: str | None = None

        self.devices: dict[int, TouchpadDevice] = {}
        self.prev_contacts: dict[int, tuple[float, float]] = {}

        self.active_mode: str | None = None
        self.locked_2f_mode: str | None = None
        self.held_mod: int | None = None
        self.orbit_anchor_pos: tuple[int, int] | None = None

        self.stable_count = 0
        self.count_changed_at = 0.0
        self.last_active_time = 0.0

        self.anchor_mid: tuple[float, float] | None = None
        self.anchor_dist: float | None = None

        self.rem_x = 0.0
        self.rem_y = 0.0
        self.rem_z = 0.0

        # Standardtillstånd innan config.json läses in
        self.profile_name = "inventor"
        self.profile = PROFILES["inventor"]
        self.hotkey_spec = "ctrl+alt+t"
        self.hotkey_mods, self.hotkey_vk = parse_hotkey(self.hotkey_spec)
        self.beep = True
        self.auto_focus = True
        self.restore_cursor_on_orbit = True
        self.orbit_sensitivity = 1800.0
        self.pan_sensitivity = 1400.0
        self.pinch_zoom_sensitivity = 16.0
        self.pan_deadzone = 0.015
        self.pinch_deadzone = 0.020
        self.orbit_deadzone = 0.012
        self.motion_deadzone = 0.0008
        self.finger_settle_sec = 0.045
        self.release_timeout_sec = 0.15
        self.invert_x = False
        self.invert_y = False
        self.invert_zoom = False
        self.cad_process_map: dict[str, str] = {}

        self.gestures = WindowsGestureManager(enabled=False, logger=self.logger)
        atexit.register(self.gestures.restore)

        self._load_and_apply_config(is_reload=False)
        self._wndproc = WNDPROC(self._handle_msg)

    # --- Läs in / ladda om config.json ---
    def _load_and_apply_config(self, is_reload: bool):
        cfg, created, err = load_or_create_config(self.config_path)
        if created:
            self.logger.log(f"Skapade standardkonfiguration: {self.config_path}")
        if err:
            self.logger.log(err)
            _show_warning("TouchpadCAD – config.json", err)
            if is_reload:
                return

        # Låt explicita CLI-flaggor styra vid första starten
        if not is_reload:
            if self.cli_args.profile is not None:
                cfg["default_profile"] = self.cli_args.profile
            if self.cli_args.hotkey is not None:
                cfg["hotkey"] = self.cli_args.hotkey
            if self.cli_args.no_beep:
                cfg["beep"] = False
            if self.cli_args.no_auto_gestures:
                cfg["auto_gestures"] = False
            if self.cli_args.no_auto_focus:
                cfg["auto_focus"] = False

        # Validera profil
        default_prof = str(cfg.get("default_profile", "inventor")).strip().lower()
        if default_prof not in PROFILES:
            self.logger.log(f"Okänd profil '{default_prof}' i config.json, använder 'inventor'.")
            default_prof = "inventor"

        # Validera och uppdatera snabbknapp
        new_hotkey_spec = str(cfg.get("hotkey", "ctrl+alt+t")).strip()
        try:
            new_mods, new_vk = parse_hotkey(new_hotkey_spec)
        except ValueError as exc:
            self.logger.log(f"Ogiltig snabbknapp i config.json: {exc}")
            _show_warning("TouchpadCAD – config.json", f"Ogiltig snabbknapp: {exc}")
            new_hotkey_spec = self.hotkey_spec
            new_mods, new_vk = self.hotkey_mods, self.hotkey_vk

        if is_reload and self.hwnd and (
            new_mods != self.hotkey_mods or new_vk != self.hotkey_vk
        ):
            user32.UnregisterHotKey(self.hwnd, HOTKEY_ID)
            if user32.RegisterHotKey(self.hwnd, HOTKEY_ID, new_mods, new_vk):
                self.hotkey_spec = new_hotkey_spec
                self.hotkey_mods, self.hotkey_vk = new_mods, new_vk
                self.logger.log(f"Snabbknapp uppdaterad till: {self.hotkey_spec.upper()}")
            else:
                user32.RegisterHotKey(self.hwnd, HOTKEY_ID, self.hotkey_mods, self.hotkey_vk)
                msg = (
                    f"Kunde inte registrera snabbknappen '{new_hotkey_spec}' "
                    f"(behåller '{self.hotkey_spec}')."
                )
                self.logger.log(msg)
                _show_warning("TouchpadCAD – config.json", msg)
        elif not is_reload:
            self.hotkey_spec = new_hotkey_spec
            self.hotkey_mods, self.hotkey_vk = new_mods, new_vk

        # Tillämpa känslighet, dödzoner, timing och riktning
        sens = cfg["sensitivity"]
        dead = cfg["deadzones"]
        timing = cfg["timing"]
        inv = cfg["invert"]

        self.orbit_sensitivity = max(10.0, float(sens["orbit"]))
        self.pan_sensitivity = max(10.0, float(sens["pan"]))
        self.pinch_zoom_sensitivity = max(0.5, float(sens["pinch_zoom"]))

        self.pan_deadzone = max(0.0005, float(dead["pan"]))
        self.pinch_deadzone = max(0.0005, float(dead["pinch"]))
        self.orbit_deadzone = max(0.0005, float(dead["orbit"]))
        self.motion_deadzone = max(0.0, float(dead["motion"]))

        self.finger_settle_sec = max(0.0, float(timing["finger_settle_sec"]))
        self.release_timeout_sec = max(0.03, float(timing["release_timeout_sec"]))

        self.invert_x = bool(inv["x"])
        self.invert_y = bool(inv["y"])
        self.invert_zoom = bool(inv["zoom"])

        self.beep = bool(cfg["beep"])
        self.auto_focus = bool(cfg["auto_focus"])
        self.restore_cursor_on_orbit = bool(cfg["restore_cursor_on_orbit"])

        # Bygg processkarta (validera att varje profil finns)
        proc_map: dict[str, str] = {}
        for exe, prof in cfg["cad_processes"].items():
            if prof in PROFILES:
                proc_map[exe] = prof
            else:
                self.logger.log(
                    f"Okänd profil '{prof}' för '{exe}' i config.json – använder '{default_prof}'."
                )
                proc_map[exe] = default_prof

        for extra_exe in self.cli_args.cad_exe:
            clean = extra_exe.strip().lower()
            if clean:
                proc_map[clean] = default_prof
        self.cad_process_map = proc_map

        self.profile_name = default_prof
        self.profile = PROFILES[default_prof]
        self.gestures.set_enabled(bool(cfg["auto_gestures"]))

        self.logger.log(
            f"Konfiguration inläst (orbit={self.orbit_sensitivity}, pan={self.pan_sensitivity}, "
            f"zoom={self.pinch_zoom_sensitivity}, CAD-processer={len(self.cad_process_map)})"
        )

        if is_reload:
            self._reset_gesture(0)
            self._check_foreground_window(force=True)
            if self.beep:
                _play_beep(660, 50)

    # --- Systemfältsmeny ---
    def _on_tray_toggle(self, icon, item):
        if self.hwnd:
            user32.PostMessageW(self.hwnd, WM_APP_TOGGLE, 0, 0)

    def _on_tray_toggle_autofocus(self, icon, item):
        if self.hwnd:
            user32.PostMessageW(self.hwnd, WM_APP_TOGGLE_AUTOFOCUS, 0, 0)

    def _on_tray_open_config(self, icon, item):
        if not os.path.exists(self.config_path):
            load_or_create_config(self.config_path)
        try:
            os.startfile(self.config_path)
        except OSError as exc:
            _show_warning("TouchpadCAD – config.json", f"Kunde inte öppna filen: {exc}")

    def _on_tray_reload_config(self, icon, item):
        if self.hwnd:
            user32.PostMessageW(self.hwnd, WM_APP_RELOAD_CONFIG, 0, 0)

    def _on_tray_exit(self, icon, item):
        if self.hwnd:
            user32.PostMessageW(self.hwnd, WM_APP_EXIT, 0, 0)

    def _make_profile_handler(self, idx: int):
        def _handler(icon, item):
            if self.hwnd:
                user32.PostMessageW(self.hwnd, WM_APP_PROFILE, idx, 0)

        return _handler

    def _update_tray(self):
        if not self.tray:
            return
        if self.manual_paused:
            self.tray.icon = self.icon_paused
            state_txt = "Manuellt pausad"
        elif self.effectively_active:
            self.tray.icon = self.icon_active
            state_txt = "Aktiv (CAD-läge)"
        else:
            self.tray.icon = self.icon_standby
            state_txt = "Vänteläge (Windows-gester på)"

        self.tray.title = (
            f"Touchpad CAD – {self.profile_name.capitalize()} "
            f"[{state_txt} | {self.hotkey_spec.upper()}]"
        )
        self.tray.update_menu()

    def _start_tray(self):
        profile_items = [
            pystray.MenuItem(
                name.capitalize(),
                self._make_profile_handler(idx),
                checked=lambda item, n=name: self.profile_name == n,
                radio=True,
            )
            for idx, name in enumerate(PROFILE_NAMES)
        ]

        menu = pystray.Menu(
            pystray.MenuItem(
                lambda item: f"Återuppta ({self.hotkey_spec.upper()})"
                if self.manual_paused
                else f"Pausa ({self.hotkey_spec.upper()})",
                self._on_tray_toggle,
                default=True,
            ),
            pystray.MenuItem(
                "Endast aktiv i CAD-fönster",
                self._on_tray_toggle_autofocus,
                checked=lambda item: self.auto_focus,
            ),
            pystray.MenuItem("CAD-profil", pystray.Menu(*profile_items)),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Öppna config.json", self._on_tray_open_config),
            pystray.MenuItem("Ladda om config.json", self._on_tray_reload_config),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Avsluta", self._on_tray_exit),
        )

        initial_icon = (
            self.icon_active if self.effectively_active else self.icon_standby
        )
        self.tray = pystray.Icon("TouchpadCAD", initial_icon, "Touchpad CAD", menu)
        self._update_tray()
        self.tray.run_detached()

    # --- Fokusdetektering & tillstånd ---
    def _compute_effective_active(self) -> bool:
        if self.manual_paused:
            return False
        if self.auto_focus:
            return self.cad_in_focus
        return True

    def _sync_effective_state(self, force_gestures: bool = False):
        now_active = self._compute_effective_active()
        changed = now_active != self.effectively_active
        self.effectively_active = now_active

        if changed and not now_active:
            self._reset_gesture(0)
            self.prev_contacts = {}
            for dev in self.devices.values():
                dev.expected_contacts = 0

        if changed or force_gestures:
            self.gestures.set_cad_mode(now_active, force=force_gestures)

        self._update_tray()

    def _check_foreground_window(self, force: bool = False):
        fg = user32.GetForegroundWindow()
        if not force and fg == self.last_fg_hwnd:
            return
        self.last_fg_hwnd = fg

        exe = _get_process_exe_for_hwnd(fg)
        if not force and exe == self.last_fg_exe:
            return
        self.last_fg_exe = exe

        matched_profile = self.cad_process_map.get(exe) if exe else None
        self.cad_in_focus = matched_profile is not None

        if matched_profile and matched_profile != self.profile_name:
            self._reset_gesture(0)
            self.profile_name = matched_profile
            self.profile = PROFILES[matched_profile]
            self.logger.log(f"Auto-profil: {matched_profile} ({exe})")

        if self.auto_focus:
            status = f"CAD-läge ({self.profile_name})" if self.cad_in_focus else "Vänteläge"
            self.logger.log(f"Fokus: {exe or 'okänt'} -> {status}")

        self._sync_effective_state(force_gestures=force)

    def _set_profile(self, name: str):
        self._reset_gesture(0)
        self.profile_name = name
        self.profile = PROFILES[name]
        self._update_tray()
        self.logger.log(f"Profil bytt manuellt till: {name}")

    def _toggle_autofocus(self):
        self.auto_focus = not self.auto_focus
        self.logger.log(
            "Endast aktiv i CAD-fönster: PÅ"
            if self.auto_focus
            else "Endast aktiv i CAD-fönster: AV (alltid aktiv)"
        )
        self._check_foreground_window(force=True)

    def _toggle_pause(self):
        self.manual_paused = not self.manual_paused
        self._sync_effective_state()
        self.logger.log(
            "MANUELLT PAUSAD (Windows-gester på)"
            if self.manual_paused
            else (
                "ÅTERUPPTAGEN (CAD-läge aktivt)"
                if self.effectively_active
                else "ÅTERUPPTAGEN (Vänteläge – väntar på CAD-fönster)"
            )
        )
        if self.beep:
            _play_beep(440 if self.manual_paused else 880, 70)

    # --- Mus- och geststyrning ---
    def _begin_drag(self, mode: str):
        if self.active_mode == mode:
            return
        self._release_all()

        if mode == "orbit" and self.restore_cursor_on_orbit:
            self.orbit_anchor_pos = _get_cursor_pos()

        mod = self.profile["orbit_mod"] if mode == "orbit" else self.profile["pan_mod"]
        events = []
        if mod is not None:
            events.append(_key_event(mod, key_up=False))
            self.held_mod = mod
        events.append(_mouse_event(flags=MOUSEEVENTF_MIDDLEDOWN))
        _send_inputs(events)

        self.active_mode = mode
        self.rem_x = 0.0
        self.rem_y = 0.0
        if mode == "orbit" and self.orbit_anchor_pos:
            self.logger.log(f"Läge: ORBIT (pivot-pekare @ {self.orbit_anchor_pos})")
        else:
            self.logger.log(f"Läge: {mode.upper()}")

    def _release_all(self):
        if self.active_mode is None:
            return
        was_orbit = self.active_mode == "orbit"
        events = [_mouse_event(flags=MOUSEEVENTF_MIDDLEUP)]
        if self.held_mod is not None:
            events.append(_key_event(self.held_mod, key_up=True))
            self.held_mod = None
        _send_inputs(events)

        if was_orbit and self.restore_cursor_on_orbit and self.orbit_anchor_pos:
            _set_cursor_pos(*self.orbit_anchor_pos)
        self.orbit_anchor_pos = None

        self.active_mode = None
        self.rem_x = 0.0
        self.rem_y = 0.0
        self.logger.log("Släppt")

    def _reset_gesture(self, new_count: int = 0):
        was_zoom = self.locked_2f_mode == "zoom"
        self._release_all()
        if was_zoom:
            self.logger.log("Släppt")
        self.locked_2f_mode = None
        self.anchor_mid = None
        self.anchor_dist = None
        self.rem_z = 0.0
        self.stable_count = new_count

    def _send_drag_delta(self, dx: float, dy: float, sensitivity: float):
        if math.hypot(dx, dy) < self.motion_deadzone:
            return
        sx = -1.0 if self.invert_x else 1.0
        sy = -1.0 if self.invert_y else 1.0

        self.rem_x += dx * sensitivity * sx
        self.rem_y += dy * sensitivity * sy
        ix, iy = int(self.rem_x), int(self.rem_y)
        self.rem_x -= ix
        self.rem_y -= iy

        if ix != 0 or iy != 0:
            _send_inputs([_mouse_event(dx=ix, dy=iy, flags=MOUSEEVENTF_MOVE)])

    def _process_contacts(self, contacts: dict[int, tuple[float, float]]):
        n = len(contacts)
        now = time.perf_counter()

        if n not in (2, 3):
            if self.stable_count != n or self.active_mode or self.locked_2f_mode:
                self._reset_gesture(n)
            self.prev_contacts = dict(contacts)
            return

        self.last_active_time = now

        if n != self.stable_count:
            self._reset_gesture(n)
            self.count_changed_at = now
            self.prev_contacts = dict(contacts)
            return

        if (now - self.count_changed_at) < self.finger_settle_sec:
            self.prev_contacts = dict(contacts)
            return

        common = sorted(set(contacts) & set(self.prev_contacts))
        if len(common) != n:
            self.anchor_mid = None
            self.anchor_dist = None
            self.prev_contacts = dict(contacts)
            return

        if n == 3:
            mid_x = sum(contacts[i][0] for i in common) / 3.0
            mid_y = sum(contacts[i][1] for i in common) / 3.0

            if self.anchor_mid is None:
                self.anchor_mid = (mid_x, mid_y)
                self.prev_contacts = dict(contacts)
                return

            if self.active_mode != "orbit":
                travel = math.hypot(mid_x - self.anchor_mid[0], mid_y - self.anchor_mid[1])
                if travel < self.orbit_deadzone:
                    self.prev_contacts = dict(contacts)
                    return
                self._begin_drag("orbit")
                self.prev_contacts = dict(contacts)
                return

            dx = sum(contacts[i][0] - self.prev_contacts[i][0] for i in common) / 3.0
            dy = sum(contacts[i][1] - self.prev_contacts[i][1] for i in common) / 3.0
            self.prev_contacts = dict(contacts)
            self._send_drag_delta(dx, dy, self.orbit_sensitivity)
            return

        id1, id2 = common
        p1, p2 = self.prev_contacts[id1], self.prev_contacts[id2]
        c1, c2 = contacts[id1], contacts[id2]

        mid_x = (c1[0] + c2[0]) * 0.5
        mid_y = (c1[1] + c2[1]) * 0.5
        dist = math.hypot(c2[0] - c1[0], c2[1] - c1[1])

        if self.anchor_mid is None or self.anchor_dist is None:
            self.anchor_mid = (mid_x, mid_y)
            self.anchor_dist = dist
            self.prev_contacts = dict(contacts)
            return

        if self.locked_2f_mode is None:
            pan_travel = math.hypot(mid_x - self.anchor_mid[0], mid_y - self.anchor_mid[1])
            pinch_travel = abs(dist - self.anchor_dist)

            pan_ratio = pan_travel / self.pan_deadzone
            pinch_ratio = pinch_travel / self.pinch_deadzone

            if pan_ratio < 1.0 and pinch_ratio < 1.0:
                self.prev_contacts = dict(contacts)
                return

            if pinch_ratio >= pan_ratio:
                self.locked_2f_mode = "zoom"
                self.rem_z = 0.0
                self.logger.log("Läge: ZOOM (pinch)")
            else:
                self.locked_2f_mode = "pan"
                self._begin_drag("pan")

            self.prev_contacts = dict(contacts)
            return

        if self.locked_2f_mode == "pan":
            dx = ((c1[0] + c2[0]) - (p1[0] + p2[0])) * 0.5
            dy = ((c1[1] + c2[1]) - (p1[1] + p2[1])) * 0.5
            self.prev_contacts = dict(contacts)
            self._send_drag_delta(dx, dy, self.pan_sensitivity)
        elif self.locked_2f_mode == "zoom":
            d_prev = math.hypot(p2[0] - p1[0], p2[1] - p1[1])
            dd = dist - d_prev
            self.prev_contacts = dict(contacts)

            if abs(dd) < self.motion_deadzone:
                return

            sz = -1.0 if self.invert_zoom else 1.0
            self.rem_z += dd * self.pinch_zoom_sensitivity * sz
            steps = int(self.rem_z)
            if steps != 0:
                self.rem_z -= steps
                _send_inputs([_mouse_event(data=steps * WHEEL_DELTA, flags=MOUSEEVENTF_WHEEL)])

    def _handle_raw_input(self, lparam: int):
        if not self.effectively_active:
            return

        size = wintypes.UINT(0)
        hdr_size = ctypes.sizeof(RAWINPUTHEADER)
        user32.GetRawInputData(lparam, RID_INPUT, None, ctypes.byref(size), hdr_size)
        if size.value <= hdr_size + 8:
            return

        buf = ctypes.create_string_buffer(size.value)
        if user32.GetRawInputData(
            lparam, RID_INPUT, buf, ctypes.byref(size), hdr_size
        ) != size.value:
            return

        header = RAWINPUTHEADER.from_buffer_copy(buf)
        if header.dwType != RIM_TYPEHID:
            return

        hdev = header.hDevice
        if hdev not in self.devices:
            try:
                self.devices[hdev] = TouchpadDevice(hdev)
                self.logger.log(
                    f"Touchpad hittad (upplösning {int(self.devices[hdev].max_x)}x"
                    f"{int(self.devices[hdev].max_y)})"
                )
            except RuntimeError as exc:
                self.logger.log(f"Kunde inte öppna touchpad: {exc}")
                return

        dev = self.devices[hdev]
        dw_size_hid, dw_count = struct.unpack_from("<II", buf, hdr_size)
        base_addr = ctypes.addressof(buf) + hdr_size + 8

        for i in range(dw_count):
            contacts = dev.parse_report(base_addr + i * dw_size_hid, dw_size_hid)
            if contacts is not None:
                self._process_contacts(contacts)

    def _handle_msg(self, hwnd, msg, wparam, lparam):
        if msg == WM_INPUT:
            self._handle_raw_input(lparam)
            return 0
        if (msg == WM_HOTKEY and wparam == HOTKEY_ID) or msg == WM_APP_TOGGLE:
            self._toggle_pause()
            return 0
        if msg == WM_APP_TOGGLE_AUTOFOCUS:
            self._toggle_autofocus()
            return 0
        if msg == WM_APP_RELOAD_CONFIG:
            self._load_and_apply_config(is_reload=True)
            return 0
        if msg == WM_APP_PROFILE:
            idx = int(wparam)
            if 0 <= idx < len(PROFILE_NAMES):
                self._set_profile(PROFILE_NAMES[idx])
            return 0
        if msg == WM_APP_EXIT:
            self._reset_gesture(0)
            self.gestures.restore()
            user32.DestroyWindow(hwnd)
            user32.PostQuitMessage(0)
            return 0
        if msg == WM_ENDSESSION and wparam:
            self._reset_gesture(0)
            self.gestures.restore()
            return 0
        if msg == WM_TIMER:
            if self.auto_focus:
                self._check_foreground_window()
            if self.effectively_active and (self.active_mode or self.locked_2f_mode) and (
                time.perf_counter() - self.last_active_time
            ) > self.release_timeout_sec:
                self._reset_gesture(0)
                self.prev_contacts = {}
            return 0
        if msg == WM_DESTROY:
            user32.KillTimer(hwnd, 1)
            user32.UnregisterHotKey(hwnd, HOTKEY_ID)
            return 0
        return user32.DefWindowProcW(hwnd, msg, wparam, lparam)

    def run(self):
        hinstance = kernel32.GetModuleHandleW(None)
        class_name = "TouchpadCADTrayClass"

        wc = WNDCLASSEXW()
        wc.cbSize = ctypes.sizeof(WNDCLASSEXW)
        wc.lpfnWndProc = self._wndproc
        wc.hInstance = hinstance
        wc.lpszClassName = class_name

        if not user32.RegisterClassExW(ctypes.byref(wc)):
            raise ctypes.WinError(ctypes.get_last_error())

        self.hwnd = user32.CreateWindowExW(
            0, class_name, "TouchpadCAD", 0,
            0, 0, 0, 0, HWND_MESSAGE, None, hinstance, None,
        )
        if not self.hwnd:
            raise ctypes.WinError(ctypes.get_last_error())

        if not user32.RegisterHotKey(self.hwnd, HOTKEY_ID, self.hotkey_mods, self.hotkey_vk):
            raise RuntimeError(
                f"Kunde inte registrera snabbknappen '{self.hotkey_spec}' "
                f"(används redan av ett annat program)."
            )

        rid = RAWINPUTDEVICE(
            usUsagePage=HID_USAGE_PAGE_DIGITIZER,
            usUsage=HID_USAGE_TOUCHPAD,
            dwFlags=RIDEV_INPUTSINK,
            hwndTarget=self.hwnd,
        )
        if not user32.RegisterRawInputDevices(
            ctypes.byref(rid), 1, ctypes.sizeof(RAWINPUTDEVICE)
        ):
            user32.UnregisterHotKey(self.hwnd, HOTKEY_ID)
            raise ctypes.WinError(ctypes.get_last_error())

        user32.SetTimer(self.hwnd, 1, 20, None)
        self._check_foreground_window(force=True)
        self._start_tray()
        self.logger.log(
            f"Igång (config={self.config_path}, auto-fokus={'PÅ' if self.auto_focus else 'AV'}, "
            f"snabbknapp={self.hotkey_spec.upper()})."
        )

        msg = wintypes.MSG()
        try:
            while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                user32.TranslateMessage(ctypes.byref(msg))
                user32.DispatchMessageW(ctypes.byref(msg))
        except KeyboardInterrupt:
            self.logger.log("Avslutar via Ctrl+C...")
        finally:
            self._reset_gesture(0)
            self.gestures.restore()
            user32.UnregisterHotKey(self.hwnd, HOTKEY_ID)
            if self.tray:
                self.tray.stop()


def main():
    parser = argparse.ArgumentParser(description="Styr CAD-kamera direkt med Windows-styrplatta")
    parser.add_argument(
        "--config", default=None,
        help="Egen sökväg till config.json (standard: bredvid .exe/.py-filen)",
    )
    parser.add_argument(
        "--profile", choices=PROFILE_NAMES, default=None,
        help="Åsidosätt default_profile från config.json",
    )
    parser.add_argument(
        "--hotkey", default=None,
        help="Åsidosätt snabbknapp från config.json (t.ex. ctrl+alt+t eller scrolllock)",
    )
    parser.add_argument(
        "--no-beep", action="store_true",
        help="Stäng av ljudsignalen (åsidosätter config.json)",
    )
    parser.add_argument(
        "--no-auto-gestures", action="store_true",
        help="Ändra inte Windows styrplattegester automatiskt (åsidosätter config.json)",
    )
    parser.add_argument(
        "--no-auto-focus", action="store_true",
        help="Kör aktivt i alla fönster (åsidosätter config.json)",
    )
    parser.add_argument(
        "--cad-exe", action="append", default=[],
        help="Lägg till extra CAD-processnamn utöver config.json",
    )
    parser.add_argument(
        "--debug", action="store_true",
        help="Skriv ut live-status i terminalen (eller till touchpad_cad_debug.log i .exe-läge)",
    )
    args = parser.parse_args()

    config_path = os.path.abspath(args.config) if args.config else _get_config_path()

    try:
        TouchpadCADController(config_path=config_path, cli_args=args).run()
    except Exception as exc:
        if sys.stdout is None:
            user32.MessageBoxW(None, str(exc), "TouchpadCAD – Fel", 0x10)
        else:
            raise


if __name__ == "__main__":
    main()