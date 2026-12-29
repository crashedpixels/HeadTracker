"""Tracking and virtual input devices for Head Control (no GUI code here)."""
import copy
import json
import math
import socket
import sys
import threading
import time
from pathlib import Path

if sys.platform == "win32":
    import system_windows as system
else:
    import system_linux as system

STALE_AFTER = 0.5     # seconds without a face before the view returns to centre
LISTEN_PORT = 21413   # fixed, so it can be allowed in a firewall
AXIS_MAX = 32767

OUTPUTS = ("joystick", "pad_left", "pad_right", "mouse", "keys")
DIRECTIONS = ("up", "down", "left", "right")

DEFAULTS = {
    "ip": "", "port": 21412, "output": system.DEFAULT_OUTPUT,
    "range": 30.0,        # degrees of head turn for full deflection
    "deadzone": 2.0, "smoothing": 0.08, "key_angle": 10.0,
    "mouse_speed": 1200.0,   # points per second at full deflection
    # key code and shown name of the button for each direction
    "buttons": system.DEFAULT_BUTTONS,
    "invert_x": False, "invert_y": False,
    "signs": None,        # which way the phone counts right / up
    # The settings above are those of the chosen profile. The others wait in "profiles".
    "profile": "Default", "profiles": {},
}
# What each game can have its own of
PROFILE_KEYS = ("output", "range", "deadzone", "smoothing", "key_angle", "mouse_speed",
                "buttons", "invert_x", "invert_y")


def settings_path():
    return system.config_folder() / "settings.json"


def good_button(value):
    return (isinstance(value, list) and len(value) == 2 and type(value[0]) is int
            and (value[0] in system.KEYBOARD_CODES or value[0] in PAD_BUTTONS)
            and isinstance(value[1], str))


def clean(saved, keys=tuple(DEFAULTS)):
    """Whatever was saved, give back settings that work."""
    settings = {key: copy.deepcopy(DEFAULTS[key]) for key in keys}
    if not isinstance(saved, dict):
        return settings
    for key, default in settings.items():
        value = saved.get(key, default)
        if key == "signs":
            if value in ([1, 1], [1, -1], [-1, 1], [-1, -1]):
                settings[key] = value
        elif key == "buttons":
            for name in DIRECTIONS:
                if isinstance(value, dict) and good_button(value.get(name)):
                    settings[key][name] = value[name]
        elif key == "profiles":
            if isinstance(value, dict):
                settings[key] = {name: clean(p, PROFILE_KEYS) for name, p in value.items()}
        elif key == "output":
            if value in OUTPUTS:
                settings[key] = value
        elif isinstance(default, float):
            if type(value) in (int, float) and math.isfinite(value):
                settings[key] = float(value)
        elif type(value) is type(default):
            settings[key] = value
    return settings


def load_settings():
    try:
        return clean(json.loads(settings_path().read_text()))
    except (OSError, ValueError):
        return clean(None)


def use_profile(settings, name):
    """Put the current profile away and take out this one. A new one starts as a copy."""
    if name == settings["profile"]:
        return
    now = {key: copy.deepcopy(settings[key]) for key in PROFILE_KEYS}
    others = {**settings["profiles"], settings["profile"]: now}
    settings.update(copy.deepcopy(others.pop(name, now)))
    settings.update(profile=name, profiles=others)


def export_settings(settings, path):
    Path(path).write_text(json.dumps({"app": "Head Control", "settings": settings}, indent=2))


def import_settings(path):
    """The settings in this file. ValueError if it isn't one of ours."""
    data = json.loads(Path(path).read_text())
    if not isinstance(data, dict) or data.get("app") != "Head Control":
        raise ValueError("That isn't a Head Control settings file.")
    return clean(data.get("settings"))


def save_settings(settings):
    path = settings_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(settings, indent=2))
    temp.replace(path)


# ---------- virtual devices ----------

# Events use Linux's numbering; system_windows.py translates them.
EV_KEY, EV_REL, EV_ABS = 1, 2, 3
PAD_BUTTONS = {
    0x130: "A", 0x131: "B", 0x133: "X", 0x134: "Y",
    0x136: "Left bumper", 0x137: "Right bumper", 0x13A: "Back", 0x13B: "Start",
    0x13D: "Left stick click", 0x13E: "Right stick click",
    0x220: "D-pad up", 0x221: "D-pad down", 0x222: "D-pad left", 0x223: "D-pad right",
}
# Controllers report the D-pad as two axes: code -> (axis, value)
DPAD = {0x220: (0x11, -1), 0x221: (0x11, 1), 0x222: (0x10, -1), 0x223: (0x10, 1)}
STICK_AXES = {"joystick": (0, 1), "pad_left": (0, 1), "pad_right": (3, 4)}


class DriverMissing(OSError):
    """A virtual device needs a driver that isn't installed. key names it for the GUI."""

    def __init__(self, key):
        super().__init__(f"{key} is not installed")
        self.key = key


class Output:
    """Up to four virtual devices: a joystick, a keyboard, a controller and a mouse.

    The controller is only plugged in once it is needed, because games switch to
    controller mode when they see one.
    """

    def __init__(self, open_device=None):
        self.open_device = open_device or system.open_device
        self.devices = {}
        self.sticks = {}      # output name -> last position sent
        self.held = set()     # codes of buttons held down
        try:
            for kind in system.ALWAYS_OPEN:
                self.need(kind)
        except OSError:
            self.close()
            raise

    def need(self, kind):
        """The "joystick", "keys", "pad" or "mouse" device, opened on first use."""
        if kind not in self.devices:
            self.devices[kind] = self.open_device(kind)
        return self.devices[kind]

    def set(self, output=None, x=0.0, y=0.0, codes=frozenset()):
        """Put one stick at x, y (-1..1, right/up positive) and hold these buttons.

        Everything else goes back to centre or is let go.
        """
        for name in STICK_AXES:
            if name == output:
                self._stick(name, round(x * AXIS_MAX), round(-y * AXIS_MAX))
            elif self.sticks.get(name, (0, 0)) != (0, 0):
                self._stick(name, 0, 0)
        self._buttons(set(codes))

    def move(self, x, y):
        """Move the mouse by this many points, right/down positive."""
        if x or y:
            self.need("mouse").send([(EV_REL, 0, x), (EV_REL, 1, y)])

    def _stick(self, name, x, y):
        if self.sticks.get(name, (0, 0)) == (x, y):
            return
        ax, ay = STICK_AXES[name]
        self.need("joystick" if name == "joystick" else "pad").send(
            [(EV_ABS, ax, x), (EV_ABS, ay, y)])
        self.sticks[name] = (x, y)

    def _buttons(self, codes):
        if codes == self.held:
            return
        changes = [(c, 0) for c in self.held - codes] + [(c, 1) for c in codes - self.held]
        keys = [(EV_KEY, c, v) for c, v in changes if c not in PAD_BUTTONS]
        pad = [(EV_KEY, c, v) for c, v in changes if c in PAD_BUTTONS and c not in DPAD]
        for axis in (0x10, 0x11):
            if any(c in DPAD and DPAD[c][0] == axis for c, _ in changes):
                value = sum(DPAD[c][1] for c in codes if c in DPAD and DPAD[c][0] == axis)
                pad.append((EV_ABS, axis, value))
        self.held = codes
        if keys:
            self.need("keys").send(keys)
        if pad:
            self.need("pad").send(pad)

    def close(self):
        for step in (self.set, *(d.close for d in self.devices.values())):
            try:
                step()
            except OSError:
                pass


# ---------- iPhone ----------

def angle_diff(a, b):
    return (a - b + 180) % 360 - 180


class Phone:
    """Asks the VTube Studio iPhone app for tracking data over Wi-Fi."""

    def __init__(self, ip, port):
        self.address = (ip, port)
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            self.sock.bind(("0.0.0.0", LISTEN_PORT))
        except OSError:
            self.sock.bind(("0.0.0.0", 0))
        self.sock.settimeout(0.2)
        self.request = json.dumps({
            "messageType": "iOSTrackingDataRequest", "time": 5,
            "sentBy": "HeadControl", "ports": [self.sock.getsockname()[1]],
        }).encode()
        self.pose = (0.0, 0.0)
        self.pose_time = self.packet_time = -1e9
        self.stopping = False
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()

    def _run(self):
        next_request = 0
        while not self.stopping:
            if time.perf_counter() >= next_request:
                next_request = time.perf_counter() + 1
                try:
                    self.sock.sendto(self.request, self.address)
                except OSError:
                    pass  # network briefly down: try again next second
            try:
                data, sender = self.sock.recvfrom(65535)
            except OSError:
                continue
            if sender[0] != self.address[0]:
                continue
            try:
                packet = json.loads(data)
                rotation = packet["Rotation"]
                pose = float(rotation["x"]), float(rotation["y"])
                found = packet["FaceFound"]
            except (ValueError, KeyError, TypeError):
                continue
            self.packet_time = time.perf_counter()
            if found and all(map(math.isfinite, pose)):
                self.pose, self.pose_time = pose, self.packet_time
        self.sock.close()

    def connected(self):
        return time.perf_counter() - self.packet_time < 2

    def current(self):
        return self.pose if time.perf_counter() - self.pose_time < STALE_AFTER else None

    def close(self):
        self.stopping = True
        self.thread.join(1)


# ---------- engine ----------

class Engine:
    """Runs in the background: phone pose in, virtual joystick, controller or keys out."""

    COUNTDOWN, SAMPLE = 3.0, 1.0
    STEPS = {"center": "Look straight at your screen",
             "right": "Turn your head to YOUR RIGHT and hold",
             "up": "Tilt your head UP and hold"}

    def __init__(self, settings, on_calibrated=lambda: None):
        self.settings = settings
        self.on_calibrated = on_calibrated
        self.lock = threading.RLock()
        self.output = self.phone = None
        self.output_error = None
        self.center = None
        self.paused = False
        self.x = self.y = 0.0
        self.owed = (0.0, 0.0)   # parts of a point the mouse still has to move
        self.turned = set()      # directions whose button is held
        self.steps = []          # calibration steps still to do
        self.step_time = 0.0
        self.samples = []
        self.note = ""
        self.sweep = None        # ("x", "y" or a direction, start time) while binding
        self.stopping = False
        self.thread = None

    # -- called by the GUI --

    def start(self):
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()

    def open_output(self):
        with self.lock:
            if self.output:
                return
            try:
                self.output, self.output_error = Output(), None
                self.plug_in()
            except OSError as e:
                self.output_error = e

    def plug_in(self):
        """Open the devices that the current settings use."""
        with self.lock:
            mode = self.settings["output"]
            if mode == "keys":
                kinds = {"pad" if b[0] in PAD_BUTTONS else "keys"
                         for b in self.settings["buttons"].values()}
            else:
                kinds = {mode if mode in ("joystick", "mouse") else "pad"}
            if self.output:
                try:
                    for kind in kinds:
                        self.output.need(kind)
                except OSError as e:
                    self.output.close()
                    self.output, self.output_error = None, e

    def connect(self, ip, port):
        phone = Phone(ip, port)
        with self.lock:
            self.phone, self.center = phone, None
            self._begin(["center"] if self.settings["signs"]
                        else ["center", "right", "up"])

    def disconnect(self):
        with self.lock:
            phone, self.phone = self.phone, None
            self.steps, self.center = [], None
        if phone:
            phone.close()

    def calibrate(self, full):
        with self.lock:
            if self.phone:
                self._begin(["center", "right", "up"] if full else ["center"])

    def toggle_pause(self):
        with self.lock:
            self.paused = not self.paused

    def start_sweep(self, target, delay=5.0):
        with self.lock:
            self.sweep = (target, time.perf_counter() + delay)

    def stop(self):
        self.stopping = True
        if self.thread:
            self.thread.join(2)
        self.disconnect()
        with self.lock:
            if self.output:
                self.output.close()
                self.output = None

    def status(self):
        """(message, kind) where kind is ok, busy or bad."""
        with self.lock:
            now = time.perf_counter()
            if self.output_error:
                return system.explain(self.output_error), "bad"
            if self.sweep:
                wait = self.sweep[1] - now
                doing = "Moving the stick" if self.sweep[0] in "xy" else "Pressing the button"
                return (f"{doing} in {math.ceil(wait)}... click the slot in Elite"
                        if wait > 0 else f"{doing} now"), "busy"
            if not self.phone:
                return "Not connected", "busy"
            if not self.phone.connected():
                return "Waiting for the iPhone...", "busy"
            if not self.phone.current():
                return "Connected, but the phone can't see your face", "bad"
            if self.steps:
                left = self.COUNTDOWN - (now - self.step_time)
                count = f"{math.ceil(left)}..." if left > 0 else "hold it"
                return f"{self.note}{self.STEPS[self.steps[0]]}: {count}", "busy"
            if self.paused:
                return "Paused (F8 to resume)", "busy"
            return "Tracking", "ok"

    # -- background --

    def _begin(self, steps):
        self.steps, self.samples, self.note = steps, [], ""
        self.step_time = time.perf_counter()

    def _run(self):
        hotkeys = system.Hotkeys()
        last = time.perf_counter()
        while not self.stopping:
            time.sleep(0.008)
            now = time.perf_counter()
            for key in hotkeys.pressed():
                if key == "F8":
                    self.toggle_pause()
                elif not self.steps:
                    self.recenter_now()
            self.tick(now, min(now - last, 0.05))
            last = now

    def recenter_now(self):
        with self.lock:
            pose = self.phone and self.phone.current()
            if pose:
                self.center = pose

    def tick(self, now, dt):
        with self.lock:
            pose = self.phone.current() if self.phone else None
            if self.steps:
                self._calibrate(pose, now)
            target = (0.0, 0.0)
            if pose and self.center and not self.steps and not self.paused:
                target = self._head(pose)
            blend = 1 - math.exp(-dt / max(self.settings["smoothing"], 0.001))
            self.x += (target[0] - self.x) * blend
            self.y += (target[1] - self.y) * blend
            if self.output:
                try:
                    self._send(now, dt)
                except OSError as e:
                    self.output.close()
                    self.output, self.output_error = None, e

    def _head(self, pose):
        """Degrees right and up from centre."""
        s, signs = self.settings, self.settings["signs"] or (1, 1)
        return (angle_diff(pose[0], self.center[0]) * signs[0] * (-1 if s["invert_x"] else 1),
                angle_diff(pose[1], self.center[1]) * signs[1] * (-1 if s["invert_y"] else 1))

    def view(self):
        """Joystick position -1..1 for the current head pose."""
        dead = self.settings["deadzone"]
        span = max(self.settings["range"] - dead, 1)
        return tuple(math.copysign(min(max(abs(a) - dead, 0) / span, 1), a)
                     for a in (self.x, self.y))

    def _send(self, now, dt):
        mode, buttons = self.settings["output"], self.settings["buttons"]
        if self.sweep:
            target, start = self.sweep
            t = now - start
            if target in "xy":
                value = math.sin(math.pi * t / 2) if 0 < t < 2 else 0.0
                self.output.set(mode, *((value, 0) if target == "x" else (0, value)))
                done = t >= 2
            else:
                self.output.set(codes={buttons[target][0]} if 0 < t < 0.3 else ())
                done = t >= 0.3
            if done:
                self.sweep = None
            return
        if mode == "mouse":
            self.turned = set()
            self.output.set()
            self._move_mouse(dt)
            return
        if mode != "keys":
            self.turned = set()
            self.output.set(mode, *self.view())
            return
        limit, turned = self.settings["key_angle"], set()
        for name, angle in (("right", self.x), ("left", -self.x),
                            ("up", self.y), ("down", -self.y)):
            # Let go a little later than we press, so the button doesn't flicker.
            if angle > limit * (0.7 if name in self.turned else 1):
                turned.add(name)
        self.turned = turned
        self.output.set(codes={buttons[name][0] for name in turned})

    def _move_mouse(self, dt):
        """The further the head is turned, the faster the view turns, as with a thumbstick."""
        speed = self.settings["mouse_speed"]
        right, up = (math.copysign(abs(v) ** 1.5, v) * speed * dt for v in self.view())
        x, y = self.owed[0] + right, self.owed[1] - up
        self.owed = (x - int(x), y - int(y))
        self.output.move(int(x), int(y))

    def _calibrate(self, pose, now):
        if not pose:
            self.step_time, self.samples = now, []   # restart this step
            return
        elapsed = now - self.step_time
        if elapsed < self.COUNTDOWN:
            return
        self.samples.append(pose)
        if elapsed < self.COUNTDOWN + self.SAMPLE:
            return
        first = self.samples[0]
        mean = tuple(first[i] + sum(angle_diff(p[i], first[i]) for p in self.samples)
                     / len(self.samples) for i in (0, 1))
        self.samples, self.step_time, self.note = [], now, ""
        step = self.steps[0]
        if step == "center":
            self.center = mean
        else:
            axis = 0 if step == "right" else 1
            moved = angle_diff(mean[axis], self.center[axis])
            if abs(moved) < 6:
                self.note = "Too small, turn further. "
                return
            signs = list(self.settings["signs"] or (1, 1))
            signs[axis] = 1 if moved > 0 else -1
            self.settings["signs"] = signs
            if step == "up":
                self.on_calibrated()
        self.steps = self.steps[1:]
