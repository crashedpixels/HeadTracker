"""Control a Windows game with your head, using the VTube Studio iPhone app.

  python head_control.py 192.168.1.23                 head moves the mouse (camera)
  python head_control.py 192.168.1.23 --mode keys     head presses the arrow keys
  python head_control.py 192.168.1.23 --dry-run       only print, press nothing

F8 = pause/resume   F9 = recenter   Ctrl+C = quit
"""
import argparse
import ctypes
import json
import math
import os
import socket
import sys
import threading
import time
from pathlib import Path

DIRECTIONS_FILE = Path(__file__).with_name("directions.json")
STALE_AFTER = 0.5  # seconds without tracking before everything is released

# name: (scan code, is extended key)
KEYS = {
    "up": (0x48, 1), "down": (0x50, 1), "left": (0x4B, 1), "right": (0x4D, 1),
    "num8": (0x48, 0), "num2": (0x50, 0), "num4": (0x4B, 0), "num6": (0x4D, 0),
    "space": (0x39, 0), "shift": (0x2A, 0), "ctrl": (0x1D, 0), "tab": (0x0F, 0),
}
for first, row in ((0x10, "qwertyuiop"), (0x1E, "asdfghjkl"), (0x2C, "zxcvbnm"),
                   (0x02, "1234567890")):
    KEYS.update({c: (first + i, 0) for i, c in enumerate(row)})


# ---------- Windows input ----------

class MOUSEINPUT(ctypes.Structure):
    _fields_ = [("dx", ctypes.c_int32), ("dy", ctypes.c_int32),
                ("mouseData", ctypes.c_uint32), ("dwFlags", ctypes.c_uint32),
                ("time", ctypes.c_uint32), ("dwExtraInfo", ctypes.c_size_t)]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", ctypes.c_uint16), ("wScan", ctypes.c_uint16),
                ("dwFlags", ctypes.c_uint32), ("time", ctypes.c_uint32),
                ("dwExtraInfo", ctypes.c_size_t)]


class INPUTUNION(ctypes.Union):
    _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT)]


class INPUT(ctypes.Structure):
    _fields_ = [("type", ctypes.c_uint32), ("u", INPUTUNION)]


class WindowsOutput:
    def __init__(self):
        self.user32 = ctypes.WinDLL("user32", use_last_error=True)
        self.was_down = {}

    def _send(self, item):
        if self.user32.SendInput(1, ctypes.byref(item), ctypes.sizeof(INPUT)) != 1:
            raise ctypes.WinError(ctypes.get_last_error())

    def move(self, dx, dy):
        self._send(INPUT(0, INPUTUNION(mi=MOUSEINPUT(dx, dy, 0, 0x0001, 0, 0))))

    def key(self, name, down):
        scan, extended = KEYS[name]
        flags = 0x0008 | (0x0001 if extended else 0) | (0 if down else 0x0002)
        self._send(INPUT(1, INPUTUNION(ki=KEYBDINPUT(0, scan, flags, 0, 0))))

    def pressed(self, vk):
        """True once each time the hotkey goes down."""
        down = bool(self.user32.GetAsyncKeyState(vk) & 0x8000)
        new = down and not self.was_down.get(vk, False)
        self.was_down[vk] = down
        return new


class DryOutput:
    def __init__(self):
        self.x = self.y = 0
        self.last = 0

    def move(self, dx, dy):
        self.x += dx
        self.y += dy
        if time.monotonic() - self.last > 0.25:
            self.last = time.monotonic()
            print(f"mouse moved so far: x={self.x} y={self.y}")

    def key(self, name, down):
        print(f"{name} {'DOWN' if down else 'up'}")

    def pressed(self, vk):
        return False


# ---------- iPhone tracking ----------

class Phone:
    """Asks the iPhone for tracking data and keeps the newest head pose."""

    def __init__(self, ip, port):
        self.address = (ip, port)
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.bind(("0.0.0.0", 0))
        self.sock.settimeout(0.2)
        self.request = json.dumps({
            "messageType": "iOSTrackingDataRequest", "time": 5,
            "sentBy": "HeadControl", "ports": [self.sock.getsockname()[1]],
        }).encode()
        self.pose = None        # (yaw, pitch) in degrees
        self.pose_time = 0.0
        self.packet_time = 0.0
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self):
        next_request = 0
        while True:
            if time.monotonic() >= next_request:
                next_request = time.monotonic() + 1
                try:
                    self.sock.sendto(self.request, self.address)
                except OSError:
                    pass  # network briefly down: try again next second
            try:
                data, sender = self.sock.recvfrom(65535)
            except OSError:  # includes timeout, and Windows' "port unreachable"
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
            self.packet_time = time.monotonic()
            if found and all(map(math.isfinite, pose)):
                self.pose = pose
                self.pose_time = self.packet_time

    def current(self):
        fresh = time.monotonic() - self.pose_time < STALE_AFTER
        return self.pose if fresh else None

    def wait(self):
        started = last_hint = time.monotonic()
        while self.current() is None:
            time.sleep(0.05)
            now = time.monotonic()
            if now - last_hint > 5:
                last_hint = now
                if self.packet_time > started:
                    print("Connected, but the phone can't see your face.")
                else:
                    print("Nothing from the iPhone yet. Check: VTube Studio is open, "
                          "'3rd Party PC Clients' is on,\n  the IP is right, same Wi-Fi, "
                          "and Windows Firewall allows Python.")


def angle_diff(a, b):
    return (a - b + 180) % 360 - 180


def sample(phone, seconds=1.0):
    """Average (yaw, pitch) over a moment."""
    phone.wait()
    first = phone.current() or phone.pose
    total, count, end = [0.0, 0.0], 0, time.monotonic() + seconds
    while time.monotonic() < end or not count:
        pose = phone.current()
        if pose:
            total[0] += angle_diff(pose[0], first[0])
            total[1] += angle_diff(pose[1], first[1])
            count += 1
        time.sleep(0.01)
    return first[0] + total[0] / count, first[1] + total[1] / count


def ask_pose(phone, text):
    print(text, end=" ", flush=True)
    for n in (3, 2, 1):
        print(n, end="... ", flush=True)
        time.sleep(1)
    pose = sample(phone)
    print("ok")
    return pose


def learn_directions(phone, center):
    """Find which way the phone counts as right and up."""
    signs = []
    for axis, text in ((0, "Turn your head to YOUR RIGHT and hold."),
                       (1, "Tilt your head UP and hold.")):
        while True:
            moved = angle_diff(ask_pose(phone, text)[axis], center[axis])
            if abs(moved) >= 6:
                signs.append(1 if moved > 0 else -1)
                break
            print("That was too small to read. Turn a bit further.")
    DIRECTIONS_FILE.write_text(json.dumps(signs))
    return signs


def load_directions():
    try:
        signs = json.loads(DIRECTIONS_FILE.read_text())
        if len(signs) == 2 and all(s in (1, -1) for s in signs):
            return signs
    except (OSError, ValueError, TypeError):
        pass
    return None


# ---------- head pose -> game input ----------

class MouseControl:
    """Head works like a thumbstick: the further you turn, the faster it looks."""

    def __init__(self, out, args):
        self.out, self.args = out, args
        self.release()

    def update(self, right, up, dt):
        self.rest_x += self._speed(right) * dt
        self.rest_y -= self._speed(up) * dt
        dx, dy = int(self.rest_x), int(self.rest_y)
        self.rest_x -= dx
        self.rest_y -= dy
        if dx or dy:
            self.out.move(dx, dy)

    def _speed(self, angle):
        a = self.args
        amount = (abs(angle) - a.deadzone) / (a.full - a.deadzone)
        amount = min(max(amount, 0), 1) ** 1.5
        return math.copysign(amount * a.speed, angle)

    def release(self):
        self.rest_x = self.rest_y = 0.0


class KeyControl:
    def __init__(self, out, args):
        self.out, self.args = out, args
        self.held = set()

    def update(self, right, up, dt):
        for name, angle in zip(self.args.keys, (up, -up, -right, right)):
            # Let go a little later than we press, so the key doesn't flicker.
            limit = self.args.deadzone * (0.7 if name in self.held else 1)
            if angle > limit and name not in self.held:
                self.held.add(name)
                self.out.key(name, True)
            elif angle <= limit and name in self.held:
                self.out.key(name, False)
                self.held.discard(name)

    def release(self):
        for name in list(self.held):
            self.out.key(name, False)
            self.held.discard(name)


def key_list(text):
    names = text.lower().split(",")
    if len(names) != 4 or len(set(names)) != 4 or any(n not in KEYS for n in names):
        raise argparse.ArgumentTypeError(
            "give 4 different keys as up,down,left,right from: " + " ".join(KEYS))
    return names


def parse_args():
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("ip", help="iPhone IP address")
    p.add_argument("--port", type=int, default=21412, help="port shown in the app")
    p.add_argument("--mode", choices=("mouse", "keys"), default="mouse")
    p.add_argument("--keys", type=key_list, default="up,down,left,right",
                   help="keys for up,down,left,right (example: w,s,a,d)")
    p.add_argument("--deadzone", type=float,
                   help="degrees of turn that are ignored (mouse 5, keys 10)")
    p.add_argument("--full", type=float, default=25,
                   help="degrees of turn for top mouse speed (default 25)")
    p.add_argument("--speed", type=float, default=1200,
                   help="top mouse speed (default 1200)")
    p.add_argument("--recalibrate", action="store_true",
                   help="learn the directions again")
    p.add_argument("--dry-run", action="store_true", help="print instead of pressing")
    args = p.parse_args()
    if args.deadzone is None:
        args.deadzone = 5 if args.mode == "mouse" else 10
    if not 0 <= args.deadzone < args.full and args.mode == "mouse":
        p.error("--deadzone must be at least 0 and smaller than --full")
    if args.deadzone < 0:
        p.error("--deadzone can't be negative")
    if not args.dry_run and os.name != "nt":
        p.error("controlling games only works on Windows (use --dry-run elsewhere)")
    try:
        args.ip = socket.gethostbyname(args.ip)
    except OSError:
        p.error(f"can't find an iPhone at '{args.ip}'")
    return args


def main():
    args = parse_args()
    out = DryOutput() if args.dry_run else WindowsOutput()
    phone = Phone(args.ip, args.port)
    print("Waiting for the iPhone...")
    phone.wait()
    center = ask_pose(phone, "Look straight at your game.")
    signs = None if args.recalibrate else load_directions()
    if signs is None:
        signs = learn_directions(phone, center)
    print("Running. F8 pause, F9 recenter, Ctrl+C quit.")

    control = (MouseControl if args.mode == "mouse" else KeyControl)(out, args)
    paused, right, up = False, 0.0, 0.0
    last = time.monotonic()
    try:
        while True:
            time.sleep(0.008)
            now = time.monotonic()
            dt, last = min(now - last, 0.05), now
            if out.pressed(0x77):  # F8
                paused = not paused
                print("Paused" if paused else "Running")
            pose = phone.current()
            if out.pressed(0x78) and pose:  # F9
                center, right, up = pose, 0.0, 0.0
                print("Recentered")
            if paused or pose is None:
                control.release()
                right = up = 0.0
                continue
            smooth = 1 - math.exp(-dt / 0.05)
            right += (angle_diff(pose[0], center[0]) * signs[0] - right) * smooth
            up += (angle_diff(pose[1], center[1]) * signs[1] - up) * smooth
            control.update(right, up, dt)
    except KeyboardInterrupt:
        pass
    finally:
        control.release()
        print("Stopped.")


if __name__ == "__main__":
    sys.exit(main())
