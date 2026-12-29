"""Tests the engine on any computer, from a simulated iPhone to the devices it would move."""
import json
import socket
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
import engine  # noqa: E402

UP, DOWN, LEFT, RIGHT = (engine.system.DEFAULT_BUTTONS[d][0] for d in ("up", "down", "left", "right"))
PAD_A, DPAD_UP = 0x130, 0x220


class Device:
    """Remembers what was sent to it."""

    def __init__(self):
        self.now, self.closed, self.moved = {}, False, [0, 0]

    def send(self, events):
        self.now.update({(kind, code): value for kind, code, value in events})
        for kind, axis, value in events:
            if kind == engine.EV_REL:
                self.moved[axis] += value

    def held(self):
        return {code for (kind, code), value in self.now.items() if kind == engine.EV_KEY and value}

    def close(self):
        self.closed = True


class Phone:
    """Stands in for engine.Phone."""

    def __init__(self, x=0.0, y=0.0):
        self.pose = (x, y)

    def current(self):
        return self.pose

    def connected(self):
        return True

    def close(self):
        pass


class EngineTests(unittest.TestCase):
    def setUp(self):
        self.devices = {}

        def open_device(kind):
            self.devices[kind] = Device()
            return self.devices[kind]

        patch = mock.patch.object(engine.system, "open_device", open_device)
        patch.start()
        self.addCleanup(patch.stop)
        self.clock = 0.0

    def engine(self, **settings):
        app = engine.Engine({**engine.DEFAULTS, "signs": [1, 1], **settings})
        app.open_output()
        self.assertIsNone(app.output_error)
        app.phone, app.center = Phone(), (0.0, 0.0)
        return app

    def run_for(self, app, seconds):
        for _ in range(round(seconds / 0.01)):
            self.clock += 0.01
            app.tick(self.clock, 0.01)

    def look(self, app, x, y):
        app.phone.pose = (x, y)
        self.run_for(app, 2)

    def test_joystick_follows_the_head(self):
        app = self.engine(output="joystick")
        stick = self.devices["joystick"].now
        self.look(app, 90, 0)  # further than the range
        self.assertEqual((stick[3, 0], stick.get((3, 1), 0)), (engine.AXIS_MAX, 0))
        self.look(app, 0, 16)  # halfway between the dead zone and the range; up is minus
        self.assertAlmostEqual(stick[3, 1], -engine.AXIS_MAX / 2, delta=100)
        self.look(app, 1, -1)  # inside the dead zone
        self.assertEqual((stick[3, 0], stick[3, 1]), (0, 0))

    def test_right_stick_uses_its_own_axes(self):
        app = self.engine(output="pad_right")
        self.look(app, -90, 0)
        self.assertEqual(self.devices["pad"].now[3, 3], -engine.AXIS_MAX)
        self.assertNotIn((3, 0), self.devices["pad"].now)

    def test_mouse_turns_faster_the_further_the_head_does(self):
        app = self.engine(output="mouse", mouse_speed=1000.0)
        mouse = self.devices["mouse"]

        def moved_in_a_second(x, y):
            self.look(app, x, y)
            mouse.moved = [0, 0]
            self.run_for(app, 1)
            return mouse.moved

        self.assertEqual(moved_in_a_second(1, -1), [0, 0])  # in the dead zone
        x, y = moved_in_a_second(90, 0)
        self.assertAlmostEqual(x, 1000, delta=3)
        self.assertEqual(y, 0)
        x, y = moved_in_a_second(0, 16)  # halfway, and up is minus
        self.assertAlmostEqual(y, -1000 * 0.5 ** 1.5, delta=3)
        self.assertAlmostEqual(moved_in_a_second(-3, 0)[0], -1000 * (1 / 28) ** 1.5, delta=1.5)  # slow, but not lost
        app.toggle_pause()
        self.run_for(app, 1)
        mouse.moved = [0, 0]
        self.run_for(app, 1)
        self.assertEqual(mouse.moved, [0, 0])

    def test_leaving_the_joystick_for_the_mouse_centres_it(self):
        app = self.engine(output="joystick")
        self.look(app, 90, 0)
        app.settings["output"] = "mouse"
        self.run_for(app, 0.1)
        self.assertEqual(self.devices["joystick"].now[3, 0], 0)

    def test_turning_past_360_degrees(self):
        app = self.engine(output="keys")
        app.center = (359.0, 0.0)
        self.look(app, 14, 0)  # 15 degrees to the right, not 345 to the left
        self.assertEqual(self.devices["keys"].held(), {RIGHT})

    def test_keys_let_go_later_than_they_press(self):
        app = self.engine(output="keys", key_angle=10.0)
        keys = self.devices["keys"]
        self.look(app, -9, 0)
        self.assertEqual(keys.held(), set())
        self.look(app, -20, 20)
        self.assertEqual(keys.held(), {LEFT, UP})
        self.look(app, -8, -20)
        self.assertEqual(keys.held(), {LEFT, DOWN})
        self.look(app, -6, 0)
        self.assertEqual(keys.held(), set())

    def test_keys_can_be_controller_buttons(self):
        buttons = {**engine.DEFAULTS["buttons"], "right": [PAD_A, "A"], "up": [DPAD_UP, "D-pad up"]}
        app = self.engine(output="keys", buttons=buttons)
        self.look(app, 20, 20)
        self.assertEqual(self.devices["pad"].held(), {PAD_A})
        self.assertEqual(self.devices["pad"].now[3, 0x11], -1)

    def test_pause_and_a_lost_face_return_to_centre(self):
        app = self.engine(output="keys")
        for stop in (app.toggle_pause, lambda: setattr(app.phone, "pose", None)):
            self.look(app, 20, 0)
            self.assertEqual(self.devices["keys"].held(), {RIGHT})
            stop()
            self.run_for(app, 2)
            self.assertEqual(self.devices["keys"].held(), set())
            app.paused = False

    def test_calibration_learns_which_way_the_phone_counts(self):
        app = self.engine(output="keys", signs=None)
        learned = mock.Mock()
        app.on_calibrated = learned
        app.phone.pose = (5.0, 5.0)
        with mock.patch.object(engine.time, "perf_counter", lambda: self.clock):
            app.calibrate(full=True)
        self.run_for(app, 4.2)
        self.assertEqual(app.steps, ["right", "up"])
        app.phone.pose = (7.0, 5.0)  # too small to tell
        self.run_for(app, 4.2)
        self.assertEqual(app.steps, ["right", "up"])
        app.phone.pose = (-15.0, 5.0)
        self.run_for(app, 4.2)
        app.phone.pose = (5.0, 25.0)
        self.run_for(app, 4.2)
        self.assertEqual((app.steps, app.settings["signs"]), ([], [-1, 1]))
        learned.assert_called_once()
        self.look(app, -15, 5)  # which is to the right on this phone
        self.assertEqual(self.devices["keys"].held(), {RIGHT})

    def test_a_missing_driver_is_reported(self):
        with mock.patch.object(engine.system, "open_device", side_effect=PermissionError("no")):
            app = engine.Engine(dict(engine.DEFAULTS))
            app.open_output()
        self.assertIsNone(app.output)
        self.assertEqual(app.status()[1], "bad")


class PhoneTests(unittest.TestCase):
    def test_asks_for_and_reads_tracking_data(self):
        server = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.addCleanup(server.close)
        server.bind(("127.0.0.1", 0))
        server.settimeout(5)
        phone = engine.Phone("127.0.0.1", server.getsockname()[1])
        self.addCleanup(phone.close)
        request, sender = server.recvfrom(65535)
        request = json.loads(request)
        self.assertEqual((request["messageType"], request["ports"]), ("iOSTrackingDataRequest", [sender[1]]))

        def say(found, x):
            server.sendto(json.dumps({"FaceFound": found, "Rotation": {"x": x, "y": -3, "z": 0}}).encode(), ("127.0.0.1", sender[1]))

        def wait_for(what):
            end = time.time() + 5
            while not what() and time.time() < end:
                time.sleep(0.01)
            self.assertTrue(what())

        server.sendto(b"not JSON", ("127.0.0.1", sender[1]))
        say(True, 12)
        wait_for(lambda: phone.current() == (12.0, -3.0))
        say(False, 40)
        time.sleep(engine.STALE_AFTER + 0.2)
        self.assertIsNone(phone.current())
        self.assertTrue(phone.connected())


class SettingsTests(unittest.TestCase):
    def test_profiles_keep_their_own_settings(self):
        s = engine.clean({"output": "joystick", "range": 40, "ip": "10.0.0.5", "signs": [1, -1]})
        engine.use_profile(s, "Shooter")
        self.assertEqual((s["output"], s["range"]), ("joystick", 40.0))  # starts as a copy
        s.update(output="mouse", range=20.0, buttons={**s["buttons"], "up": [30, "A"]})
        engine.use_profile(s, "Default")
        self.assertEqual((s["output"], s["range"], s["ip"], s["signs"]), ("joystick", 40.0, "10.0.0.5", [1, -1]))
        self.assertEqual(s["buttons"], engine.DEFAULTS["buttons"])
        s = engine.clean(json.loads(json.dumps(s)))
        engine.use_profile(s, "Shooter")
        self.assertEqual((s["output"], s["range"], s["buttons"]["up"], list(s["profiles"])), ("mouse", 20.0, [30, "A"], ["Default"]))

    def test_settings_go_to_a_file_and_back(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder, "s.json")
            s = engine.clean({"range": 40, "ip": "10.0.0.5"})
            engine.use_profile(s, "Shooter")
            engine.export_settings(s, path)
            self.assertEqual(engine.import_settings(path), s)
            for text in ("{broken", "[]", '{"app": "DummyDeck", "settings": {}}'):
                path.write_text(text)
                with self.assertRaises(ValueError):
                    engine.import_settings(path)
            path.write_text('{"app": "Head Control", "settings": {"range": NaN, "profiles": {"A": 5, "B": {"output": "mouse", "range": "x"}}}}')
            s = engine.import_settings(path)
            self.assertEqual(s["range"], 30.0)
            self.assertEqual([(p["output"], p["range"]) for p in s["profiles"].values()], [(engine.DEFAULTS["output"], 30.0), ("mouse", 30.0)])

    def test_bad_values_are_replaced_and_good_ones_kept(self):
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(engine.system, "config_folder", lambda: Path(folder)):
            self.assertEqual(engine.load_settings(), engine.DEFAULTS)
            engine.save_settings({**engine.DEFAULTS, "ip": "10.0.0.5", "range": 45.0, "signs": [-1, 1]})
            saved = engine.load_settings()
            self.assertEqual((saved["ip"], saved["range"], saved["signs"]), ("10.0.0.5", 45.0, [-1, 1]))
            engine.settings_path().write_text('{"output": "laser", "range": "wide", "signs": [2, 0], "buttons": {"up": [1]}}')
            self.assertEqual(engine.load_settings(), engine.DEFAULTS)
            engine.settings_path().write_text("{broken")
            self.assertEqual(engine.load_settings(), engine.DEFAULTS)


if __name__ == "__main__":
    unittest.main()
