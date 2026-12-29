"""Checks the Windows path from a simulated iPhone to real key presses."""
import ctypes
import ctypes.wintypes
import json
import socket
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
import engine  # noqa: E402

KEYS = {"up": 0x26, "down": 0x28, "left": 0x25, "right": 0x27}
head = {"x": 0.0, "y": 0.0, "found": True}


def phone():
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.bind(("127.0.0.1", 21412))
    request, sender = sock.recvfrom(65535)
    port = json.loads(request)["ports"][0]
    while True:
        sock.sendto(json.dumps({
            "FaceFound": head["found"],
            "Rotation": {"x": head["x"] % 360, "y": head["y"] % 360, "z": 0},
        }).encode(), (sender[0], port))
        time.sleep(1 / 60)


def held():
    state = engine.system.user32.GetAsyncKeyState
    return {name for name, vk in KEYS.items() if state(vk) & 0x8000}


def check(what, expected):
    time.sleep(1)
    got = held()
    print(f"{what}: {sorted(got)}")
    if got != expected:
        sys.exit(f"{what}: expected {sorted(expected)}")


threading.Thread(target=phone, daemon=True).start()
settings = engine.load_settings()
settings.update(output="keys", signs=[1, 1])
app = engine.Engine(settings)
app.open_output()
app.start()
app.connect("127.0.0.1", 21412)
deadline = time.time() + 15
while app.status()[0] != "Tracking":
    if time.time() > deadline:
        sys.exit(f"Never started tracking: {app.status()}")
    time.sleep(0.1)
try:
    check("centre", set())
    head["x"] = 20
    check("right", {"right"})
    head.update(x=-20, y=15)
    check("left and up", {"left", "up"})
    head.update(x=0, y=-15)
    check("down", {"down"})
    head["found"] = False
    check("face lost", set())
    # The mouse: Windows moves the pointer, so see where it went
    head.update(x=0, y=0, found=True)
    settings["output"] = "mouse"
    app.open_output()
    time.sleep(1)
    point = ctypes.wintypes.POINT()
    user32 = engine.system.user32
    user32.SetCursorPos(300, 300)
    head["x"] = 12
    time.sleep(0.5)
    head["x"] = 0
    user32.GetCursorPos(ctypes.byref(point))
    print(f"mouse: {point.x}, {point.y}")
    if point.x <= 300 or abs(point.y - 300) > 5:
        sys.exit("mouse: expected it to the right")
finally:
    app.stop()
print("ok")
