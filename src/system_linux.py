"""The Linux side of Head Control: virtual devices, hotkeys, permission fix."""
import ctypes
import fcntl
import os
import struct
import subprocess
from pathlib import Path

ALWAYS_OPEN = ("joystick", "keys")   # there before the game starts
DEFAULT_OUTPUT = "joystick"
FONT = "sans-serif"
FIX_NOTE = ". Restart your PC to finish"
EV_SYN, EV_KEY, EV_REL, EV_ABS = 0, 1, 2, 3
UI_SET_EVBIT, UI_SET_KEYBIT, UI_SET_RELBIT, UI_SET_ABSBIT = 0x40045564, 0x40045565, 0x40045566, 0x40045567
UI_DEV_CREATE, UI_DEV_DESTROY = 0x5501, 0x5502
UI_DEV_SETUP, UI_ABS_SETUP = 0x405C5503, 0x401C5504
BTN_TRIGGER, BTN_THUMB = 0x120, 0x121
MOUSE_BUTTONS = (0x110, 0x111, 0x112)   # never pressed, but without them it is no mouse
KEYBOARD_CODES = range(1, 249)
DEFAULT_BUTTONS = {"up": [103, "Up"], "down": [108, "Down"],
                   "left": [105, "Left"], "right": [106, "Right"]}
AXIS_MAX = 32767
STICK = (-AXIS_MAX, AXIS_MAX)
PAD_KEYS = (0x130, 0x131, 0x133, 0x134, 0x136, 0x137, 0x13A, 0x13B, 0x13C, 0x13D, 0x13E)


class Device:
    def __init__(self, name, ids, keys, axes=None, wheels=()):
        axes = axes or {}
        self.fd = os.open("/dev/uinput", os.O_WRONLY | os.O_NONBLOCK)
        try:
            fcntl.ioctl(self.fd, UI_SET_EVBIT, EV_KEY)
            for key in keys:
                fcntl.ioctl(self.fd, UI_SET_KEYBIT, key)
            if wheels:
                fcntl.ioctl(self.fd, UI_SET_EVBIT, EV_REL)
            for axis in wheels:
                fcntl.ioctl(self.fd, UI_SET_RELBIT, axis)
            if axes:
                fcntl.ioctl(self.fd, UI_SET_EVBIT, EV_ABS)
            for axis, (low, high) in axes.items():
                fcntl.ioctl(self.fd, UI_SET_ABSBIT, axis)
                # code, value, min, max, fuzz, flat, resolution
                fcntl.ioctl(self.fd, UI_ABS_SETUP, struct.pack(
                    "H2x6i", axis, 0, low, high, 0, 0, 0))
            # The ids stay the same so the game remembers its bindings.
            fcntl.ioctl(self.fd, UI_DEV_SETUP, struct.pack(
                "4H80sI", 3, *ids, name.encode(), 0))
            fcntl.ioctl(self.fd, UI_DEV_CREATE)
        except OSError:
            os.close(self.fd)
            raise

    def send(self, events):
        data = b"".join(struct.pack("llHHi", 0, 0, *e)
                        for e in [*events, (EV_SYN, 0, 0)])
        os.write(self.fd, data)

    def close(self):
        try:
            fcntl.ioctl(self.fd, UI_DEV_DESTROY)
        finally:
            os.close(self.fd)


def open_device(kind):
    if kind == "joystick":
        return Device("Head Control Joystick", (0x1209, 0x0001, 1),
                      (BTN_TRIGGER, BTN_THUMB), {0: STICK, 1: STICK})
    if kind == "keys":
        return Device("Head Control Keys", (0x1209, 0x0002, 1), KEYBOARD_CODES)
    if kind == "mouse":
        return Device("Head Control Mouse", (0x1209, 0x0003, 1), MOUSE_BUTTONS, wheels=(0, 1))
    # Same ids and layout as a wired Xbox 360 controller, so games know it.
    return Device("Head Control Gamepad", (0x045E, 0x028E, 0x0110), PAD_KEYS,
                  {0: STICK, 1: STICK, 2: (0, 255), 3: STICK, 4: STICK, 5: (0, 255),
                   0x10: (-1, 1), 0x11: (-1, 1)})


def key_code(event):
    """Key code for a Tk key event: X11 codes are Linux codes + 8."""
    return event.keycode - 8


def config_folder():
    base = os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config"
    return Path(base) / "head-control"


def only_copy():
    """False if Head Control is already running."""
    global _lock
    folder = Path(os.environ.get("XDG_RUNTIME_DIR") or config_folder())
    folder.mkdir(parents=True, exist_ok=True)
    _lock = open(folder / "head-control.lock", "w")
    try:
        fcntl.flock(_lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return True
    except OSError:
        return False


def prepare_window():
    pass


# ---------- permission ----------

RULE = 'KERNEL=="uinput", SUBSYSTEM=="misc", TAG+="uaccess", OPTIONS+="static_node=uinput"'
FIX = f"""set -e
echo uinput > /etc/modules-load.d/head-control.conf
echo '{RULE}' > /etc/udev/rules.d/60-head-control.rules
modprobe uinput
udevadm control --reload
udevadm trigger --action=add --sysname-match=uinput
udevadm settle"""


def explain(error):
    return "No permission to create the virtual joystick"


def fix_label(error):
    return "Fix permission (asks for your password)"


def fix(error):
    """Returns an empty string, or what went wrong."""
    try:
        done = subprocess.run(["pkexec", "/bin/sh", "-c", FIX], capture_output=True, text=True)
    except OSError:
        return "pkexec is not installed"
    if done.returncode:
        return (done.stderr.strip().splitlines() or ["cancelled"])[-1]
    return ""


# ---------- global hotkeys ----------

class Hotkeys:
    """Reads F8/F9 while the game has focus (Proton games run under X11/XWayland)."""
    KEYSYMS = {"F8": 0xFFC5, "F9": 0xFFC6}

    def __init__(self):
        self.display = None
        self.down = set()
        try:
            self.x = ctypes.CDLL("libX11.so.6")
        except OSError:
            return
        self.x.XOpenDisplay.restype = ctypes.c_void_p
        self.x.XQueryKeymap.argtypes = [ctypes.c_void_p, ctypes.c_char_p]
        self.x.XKeysymToKeycode.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
        self.x.XKeysymToKeycode.restype = ctypes.c_ubyte
        self.display = self.x.XOpenDisplay(None)
        if self.display:
            self.codes = {n: self.x.XKeysymToKeycode(self.display, s)
                          for n, s in self.KEYSYMS.items()}

    def pressed(self):
        """Names of hotkeys that went down since the last call."""
        if not self.display:
            return set()
        keymap = ctypes.create_string_buffer(32)
        self.x.XQueryKeymap(self.display, keymap)
        down = {n for n, c in self.codes.items()
                if c and keymap.raw[c // 8] & (1 << (c % 8))}
        new, self.down = down - self.down, down
        return new
