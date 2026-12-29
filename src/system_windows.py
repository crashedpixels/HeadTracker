"""The Windows side of Head Control: SendInput keys, ViGEmBus controller, vJoy joystick."""
import ctypes
import os
import sys
import webbrowser
from ctypes import wintypes
from pathlib import Path

ALWAYS_OPEN = ("keys",)   # the others need drivers, so only when chosen
DEFAULT_OUTPUT = "keys"    # works without installing a driver
FONT = "Segoe UI"
FIX_NOTE = ". Waiting for you to install it"
EXTENDED = 0x400          # added to the scan code of keys like the arrows
KEYBOARD_CODES = frozenset(range(1, 0x80)) | frozenset(range(EXTENDED + 1, EXTENDED + 0x80))
DEFAULT_BUTTONS = {"up": [EXTENDED + 0x48, "Up"], "down": [EXTENDED + 0x50, "Down"],
                   "left": [EXTENDED + 0x4B, "Left"], "right": [EXTENDED + 0x4D, "Right"]}
EV_KEY = 1

DRIVERS = {
    "ViGEmBus": ("The virtual controller needs the free ViGEmBus driver",
                 "https://github.com/nefarius/ViGEmBus/releases/latest"),
    "vJoy": ("The flight joystick needs the free vJoy driver",
             "https://github.com/BrunnerInnovation/vJoy/releases/latest"),
}

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)


def driver_missing(key):
    from engine import DriverMissing
    return DriverMissing(key)


# ---------- keyboard ----------

class MOUSEINPUT(ctypes.Structure):
    _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG), ("data", wintypes.DWORD),
                ("flags", wintypes.DWORD), ("time", wintypes.DWORD),
                ("extra", ctypes.c_size_t)]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [("vk", wintypes.WORD), ("scan", wintypes.WORD), ("flags", wintypes.DWORD),
                ("time", wintypes.DWORD), ("extra", ctypes.c_size_t)]


class INPUTUNION(ctypes.Union):
    _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT)]


class INPUT(ctypes.Structure):
    _fields_ = [("type", wintypes.DWORD), ("u", INPUTUNION)]


class Keyboard:
    def send(self, events):
        for _, code, down in events:
            flags = 0x0008 | (0x0001 if code & EXTENDED else 0) | (0 if down else 0x0002)
            scan = code & 0xFF
            # Windows goes by the scan code; Wine also needs the virtual key.
            vk = user32.MapVirtualKeyW(scan | (0xE000 if code & EXTENDED else 0), 3)
            item = INPUT(1, INPUTUNION(ki=KEYBDINPUT(vk, scan, flags, 0, 0)))
            # Windows refuses this while an administrator's window has focus. That
            # must not stop the app, so the result is not checked.
            user32.SendInput(1, ctypes.byref(item), ctypes.sizeof(INPUT))

    def close(self):
        pass


class Mouse:
    def send(self, events):
        moved = {axis: value for _, axis, value in events}
        item = INPUT(0, INPUTUNION(mi=MOUSEINPUT(moved.get(0, 0), moved.get(1, 0), 0, 0x0001, 0, 0)))
        user32.SendInput(1, ctypes.byref(item), ctypes.sizeof(INPUT))

    def close(self):
        pass


# ---------- Xbox 360 controller ----------

class XUSB_REPORT(ctypes.Structure):
    _fields_ = [("buttons", ctypes.c_uint16), ("lt", ctypes.c_uint8), ("rt", ctypes.c_uint8),
                ("lx", ctypes.c_int16), ("ly", ctypes.c_int16),
                ("rx", ctypes.c_int16), ("ry", ctypes.c_int16)]


class Pad:
    OK = 0x20000000
    BUTTONS = {0x130: 0x1000, 0x131: 0x2000, 0x133: 0x4000, 0x134: 0x8000,
               0x136: 0x0100, 0x137: 0x0200, 0x13A: 0x0020, 0x13B: 0x0010,
               0x13D: 0x0040, 0x13E: 0x0080}
    # D-pad axis -> (bit for -1, bit for +1)
    DPAD = {0x10: (0x0004, 0x0008), 0x11: (0x0001, 0x0002)}
    STICKS = {0: ("lx", 1), 1: ("ly", -1), 3: ("rx", 1), 4: ("ry", -1)}

    def __init__(self):
        folder = Path(getattr(sys, "_MEIPASS", Path(__file__).parent))
        d = self.dll = ctypes.CDLL(str(folder / "ViGEmClient.dll"))
        for name in ("vigem_alloc", "vigem_target_x360_alloc"):
            getattr(d, name).restype = ctypes.c_void_p
        pointer = ctypes.c_void_p
        for name, args in (("vigem_connect", [pointer]),
                           ("vigem_target_add", [pointer, pointer]),
                           ("vigem_target_remove", [pointer, pointer]),
                           ("vigem_target_x360_update", [pointer, pointer, XUSB_REPORT])):
            getattr(d, name).argtypes = args
            getattr(d, name).restype = ctypes.c_uint32
        for name in ("vigem_free", "vigem_disconnect", "vigem_target_free"):
            getattr(d, name).argtypes = [pointer]
            getattr(d, name).restype = None
        self.client = d.vigem_alloc()
        if d.vigem_connect(self.client) != self.OK:
            d.vigem_free(self.client)
            raise driver_missing("ViGEmBus")
        self.target = d.vigem_target_x360_alloc()
        self.report = XUSB_REPORT()
        result = d.vigem_target_add(self.client, self.target)
        if result != self.OK:
            d.vigem_target_free(self.target)
            d.vigem_disconnect(self.client)
            d.vigem_free(self.client)
            raise OSError(f"Couldn't plug in the virtual controller (ViGEm {result:#x})")

    def send(self, events):
        r = self.report
        for kind, code, value in events:
            if kind == EV_KEY:
                bit = self.BUTTONS[code]
                r.buttons = r.buttons | bit if value else r.buttons & ~bit
            elif code in self.DPAD:
                low, high = self.DPAD[code]
                r.buttons = r.buttons & ~(low | high) | {-1: low, 0: 0, 1: high}[value]
            else:
                name, sign = self.STICKS[code]
                setattr(r, name, value * sign)
        # A result other than OK can mean the PC is still setting the controller up.
        self.dll.vigem_target_x360_update(self.client, self.target, r)

    def close(self):
        self.dll.vigem_target_remove(self.client, self.target)
        self.dll.vigem_target_free(self.target)
        self.dll.vigem_disconnect(self.client)
        self.dll.vigem_free(self.client)


# ---------- flight joystick ----------

class Joystick:
    AXES = {0: 0x30, 1: 0x31}   # X and Y
    DEVICE = 1

    def __init__(self):
        path = Path(os.environ.get("ProgramFiles", r"C:\Program Files"),
                    "vJoy", "x64", "vJoyInterface.dll")
        try:
            self.dll = ctypes.CDLL(str(path))
        except OSError:
            raise driver_missing("vJoy") from None
        self.dll.SetAxis.argtypes = [wintypes.LONG, wintypes.UINT, wintypes.UINT]
        if not self.dll.vJoyEnabled():
            raise driver_missing("vJoy")
        if not self.dll.AcquireVJD(self.DEVICE):
            raise OSError("vJoy device 1 is off or used by another program")
        self.send([(3, 0, 0), (3, 1, 0)])

    def send(self, events):
        for _, axis, value in events:
            self.dll.SetAxis((value + 32767) // 2 + 1, self.DEVICE, self.AXES[axis])

    def close(self):
        self.dll.RelinquishVJD(self.DEVICE)


def open_device(kind):
    return {"keys": Keyboard, "mouse": Mouse, "pad": Pad, "joystick": Joystick}[kind]()


# ---------- everything else ----------

RIGHT_KEYS = {"Control_R": EXTENDED + 0x1D, "Alt_R": EXTENDED + 0x38, "Shift_R": 0x36}
# Virtual keys that share a scan code with the numpad: Page Up..Down arrow, Insert,
# Delete, the Windows and menu keys, and numpad divide.
EXTENDED_KEYS = {*range(0x21, 0x29), 0x2D, 0x2E, 0x5B, 0x5C, 0x5D, 0x6F}


def key_code(event):
    """Key code for a Tk key event."""
    if event.keysym in RIGHT_KEYS:
        return RIGHT_KEYS[event.keysym]
    scan = user32.MapVirtualKeyW(event.keycode, 0) & 0xFF
    return scan + EXTENDED if scan and event.keycode in EXTENDED_KEYS else scan


def config_folder():
    return Path(os.environ.get("APPDATA") or Path.home()) / "Head Control"


def only_copy():
    """False if Head Control is already running."""
    kernel32.CreateMutexW(None, False, "HeadControlRunning")
    return ctypes.get_last_error() != 183   # ERROR_ALREADY_EXISTS


def prepare_window():
    try:
        ctypes.WinDLL("shcore").SetProcessDpiAwareness(1)   # sharp text on 4K screens
    except (OSError, AttributeError):
        pass


def explain(error):
    key = getattr(error, "key", None)
    return DRIVERS[key][0] if key else str(error)


def fix_label(error):
    key = getattr(error, "key", None)
    return f"Open the {key} download page" if key else "Try again"


def fix(error):
    key = getattr(error, "key", None)
    if key and not webbrowser.open(DRIVERS[key][1]):
        return "open " + DRIVERS[key][1]
    return ""


class Hotkeys:
    """Reads F8/F9 while the game has focus."""
    KEYS = {"F8": 0x77, "F9": 0x78}

    def __init__(self):
        self.down = set()

    def pressed(self):
        """Names of hotkeys that went down since the last call."""
        down = {n for n, vk in self.KEYS.items() if user32.GetAsyncKeyState(vk) & 0x8000}
        new, self.down = down - self.down, down
        return new
