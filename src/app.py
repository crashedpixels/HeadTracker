"""Head Control: window for the engine."""
import ipaddress
import signal
import sys
import threading
import time
import tkinter as tk
from tkinter import filedialog, messagebox, simpledialog, ttk

import engine as eng
from engine import system

BG, PANEL, FG, DIM = "#14161a", "#1e2127", "#e8e6e3", "#a0a4ab"
ACCENT, GOOD, BAD = "#ff8a1f", "#5fd38d", "#ff6b6b"

HELP_START = """1. Open Head Control BEFORE Elite, every time. If a device is missing when Elite starts, Elite can drop its bindings.
2. In Elite: Options > Controls. Find the Headlook section.
"""
HELP_END = "5. In the cockpit, switch headlook on with its key or button."
HELP_AXIS = HELP_START + """3. Click the slot for the left/right look axis, then press "Move left/right" here. Do the same for up/down.
4. Set the headlook axis mode to Direct, so the view follows your head.
""" + HELP_END
HELP = {
    "joystick": HELP_AXIS,
    "pad_left": HELP_AXIS + "\n\nElite's controller presets fly the ship with the sticks. "
                            "Unbind this stick there first.",
    "keys": HELP_START + """3. Click the slot for looking up, then press "Up" here. Do the same for the others.
4. Make sure those buttons aren't used for anything else.
""" + HELP_END,
}
HELP["pad_right"] = HELP["pad_left"]
HELP["mouse"] = """For games where the mouse turns the view.
The further you turn your head, the faster the view turns. Face the screen and it stops.
The mouse moves outside the game too, so press F8 to pause it for menus and the desktop."""


class App:
    def __init__(self, root):
        self.root = root
        scale = root.winfo_fpixels("1i") / 96
        self.px = lambda n: round(n * scale)
        self.settings = eng.load_settings()
        self.engine = eng.Engine(self.settings, self.save_soon)
        self.save_job = None
        self.sliders = {}
        self.fix_result = None   # "" once done, or what went wrong
        self.next_try = 0
        self.fixing = self.need_save = False
        root.title("Head Control")
        root.configure(bg=BG, padx=20, pady=16)
        root.resizable(False, False)
        self._style()
        self._build()
        self.engine.open_output()
        self.engine.start()
        root.protocol("WM_DELETE_WINDOW", self.quit)
        self.refresh()

    def _style(self):
        s = ttk.Style()
        s.theme_use("clam")
        s.configure(".", background=BG, foreground=FG, fieldbackground=PANEL,
                    bordercolor="#3a3f48", lightcolor=PANEL, darkcolor=PANEL,
                    troughcolor=PANEL, font=(system.FONT, 10), focuscolor=ACCENT)
        s.configure("TButton", background="#2b2f37", padding=(12, 6))
        s.map("TButton", background=[("disabled", BG), ("active", "#3a3f48")],
              foreground=[("disabled", "#6b7078")])
        s.configure("TMenubutton", background="#2b2f37", padding=(10, 6), arrowcolor=FG)
        s.map("TMenubutton", background=[("active", "#3a3f48")])
        s.configure("Go.TButton", background=ACCENT, foreground="#14161a")
        s.map("Go.TButton", background=[("active", "#ffa14d")],
              foreground=[("active", "#14161a")])
        s.configure("Dim.TLabel", foreground=DIM)
        s.configure("Head.TLabel", font=(system.FONT, 11, "bold"))
        s.configure("Status.TLabel", font=(system.FONT, 13, "bold"))
        s.configure("Horizontal.TScale", background="#59606c")
        for w in ("TRadiobutton", "TCheckbutton"):
            s.configure(w, indicatorbackground=PANEL, indicatorforeground=ACCENT)
            s.map(w, background=[("active", BG)],
                  indicatorbackground=[("selected", PANEL)])

    def _build(self):
        r = self.root
        self.status = ttk.Label(r, style="Status.TLabel", width=58)
        self.status.grid(row=0, column=0, columnspan=2, sticky="w", pady=(0, 12))
        self.fix_button = ttk.Button(r, style="Go.TButton", command=self.fix_permission)
        self.fix_button.grid(row=1, column=0, columnspan=2, sticky="w", pady=(0, 12))

        left = ttk.Frame(r)
        left.grid(row=2, column=0, sticky="n", padx=(0, 28))
        right = ttk.Frame(r)
        right.grid(row=2, column=1, sticky="n")

        ttk.Label(left, text="iPhone", style="Head.TLabel").pack(anchor="w")
        ttk.Label(left, style="Dim.TLabel", wraplength=self.px(300), text=(
            "In VTube Studio, turn on 3rd Party PC Clients (bottom of the first "
            "settings tab). Find the IP in iOS Settings > Wi-Fi > \u24d8.")
        ).pack(anchor="w", pady=(2, 8))
        row = ttk.Frame(left)
        row.pack(anchor="w")
        self.ip = tk.StringVar(value=self.settings["ip"])
        entry = ttk.Entry(row, textvariable=self.ip, width=17)
        entry.pack(side="left", ipady=4)
        entry.bind("<Return>", lambda e: self.toggle_connection())
        self.connect_button = ttk.Button(row, style="Go.TButton",
                                         command=self.toggle_connection)
        self.connect_button.pack(side="left", padx=(8, 0))
        self.ip_error = ttk.Label(left, foreground=BAD)
        self.ip_error.pack(anchor="w")

        w, h = self.px(300), self.px(190)
        self.canvas = tk.Canvas(left, width=w, height=h, bg=PANEL, highlightthickness=0)
        self.canvas.pack(pady=(4, 8))
        self.canvas.create_line(w / 2, 0, w / 2, h, fill="#3a3f48")
        self.canvas.create_line(0, h / 2, w, h / 2, fill="#3a3f48")
        self.dot = self.canvas.create_oval(0, 0, 0, 0, fill=ACCENT, outline="")
        row = ttk.Frame(left)
        row.pack(anchor="w")
        self.phone_buttons = []
        for text, action in (("Centre (F9)", lambda: self.engine.calibrate(False)),
                             ("Learn directions", lambda: self.engine.calibrate(True))):
            b = ttk.Button(row, text=text, command=action)
            b.pack(side="left", padx=(0, 8))
            self.phone_buttons.append(b)
        row = ttk.Frame(left)
        row.pack(anchor="w", side="bottom", pady=(14, 0))
        for text, action in (("Save settings\u2026", self.export), ("Load settings\u2026", self.load)):
            ttk.Button(row, text=text, command=action).pack(side="left", padx=(0, 8))
        self.pause_button = ttk.Button(left, command=self.engine.toggle_pause, width=14)
        self.pause_button.pack(anchor="w", pady=(8, 0))
        self.phone_buttons.append(self.pause_button)

        row = ttk.Frame(right)
        row.pack(anchor="w", pady=(0, 12))
        ttk.Label(row, text="Profile", style="Head.TLabel").pack(side="left", padx=(0, 10))
        self.profile = ttk.Menubutton(row, width=22)
        self.profile.pack(side="left")
        self.profile_menu = tk.Menu(self.profile, tearoff=False, bg=PANEL, fg=FG,
                                    activebackground=ACCENT, activeforeground="#14161a")
        self.profile.configure(menu=self.profile_menu)
        self.show_profiles()

        ttk.Label(right, text="Control", style="Head.TLabel").pack(anchor="w")
        self.output = tk.StringVar(value=self.settings["output"])
        for value, text in (("joystick", "Flight joystick (best for Elite)"),
                            ("pad_left", "Controller: left stick"),
                            ("pad_right", "Controller: right stick"),
                            ("mouse", "Mouse: turns the view while your head is turned"),
                            ("keys", "Buttons: held while your head is turned")):
            ttk.Radiobutton(right, text=text, value=value, variable=self.output,
                            command=self.change_output
                            ).pack(anchor="w", pady=(4, 0))

        grid = ttk.Frame(right)
        grid.pack(anchor="w", pady=(12, 0))
        self.button_frame = ttk.Frame(grid)
        self.button_frame.grid(row=5, column=0, columnspan=3, sticky="w")
        self._button_pickers(self.button_frame)
        self._slider(grid, 0, "range", "Head turn for full look", 10, 60, "{:.0f}\u00b0")
        self._slider(grid, 1, "deadzone", "Ignore small movement", 0, 8, "{:.1f}\u00b0")
        self._slider(grid, 2, "smoothing", "Smoothing", 0, 0.4, "{:.2f} s")
        self._slider(grid, 3, "key_angle", "Head turn to press", 4, 30, "{:.0f}\u00b0")
        self._slider(grid, 4, "mouse_speed", "Top speed", 200, 4000, "{:.0f}")
        row = ttk.Frame(right)
        row.pack(anchor="w", pady=(6, 14))
        for key, text in (("invert_x", "Flip left/right"), ("invert_y", "Flip up/down")):
            var = tk.BooleanVar(value=self.settings[key])
            ttk.Checkbutton(row, text=text, variable=var,
                            command=lambda k=key, v=var: self.change(k, v.get())
                            ).pack(side="left", padx=(0, 14))
            setattr(self, key, var)

        self.help_title = ttk.Label(right, style="Head.TLabel")
        self.help_title.pack(anchor="w")
        self.help = ttk.Label(right, style="Dim.TLabel", wraplength=self.px(400))
        self.help.pack(anchor="w", pady=(4, 8))
        self.sweep_buttons = []
        self.axis_row, self.press_row = ttk.Frame(right), ttk.Frame(right)
        for row, targets, note in (
                (self.axis_row, (("x", "Move left/right"), ("y", "Move up/down")), "moves"),
                (self.press_row, [(d, d.capitalize()) for d in eng.DIRECTIONS], "presses")):
            for target, text in targets:
                b = ttk.Button(row, text=text, width=max(len(text), 5),
                               command=lambda t=target: self.engine.start_sweep(t))
                b.pack(side="left", padx=(0, 6))
                self.sweep_buttons.append(b)
            ttk.Label(row, text=f"{note} after 5 s", style="Dim.TLabel").pack(side="left")
        self.show_mode()

    def _button_pickers(self, parent):
        """For each direction: press a key to choose it, or pick a controller button."""
        self.pickers = {}
        for i, name in enumerate(eng.DIRECTIONS):
            ttk.Label(parent, text=name.capitalize()).grid(
                row=i, column=0, sticky="w", padx=(0, 10), pady=2)
            key = ttk.Button(parent, width=22, command=lambda n=name: self.capture(n))
            key.grid(row=i, column=1, pady=2)
            pad = ttk.Menubutton(parent, text="Controller button")
            menu = tk.Menu(pad, tearoff=False, bg=PANEL, fg=FG, activebackground=ACCENT,
                           activeforeground="#14161a")
            for code, label in eng.PAD_BUTTONS.items():
                menu.add_command(label=label, command=lambda n=name, c=code, t=label:
                                 self.set_button(n, c, "Controller " + t))
            pad.configure(menu=menu)
            pad.grid(row=i, column=2, padx=(8, 0), pady=2)
            self.pickers[name] = key
        self.capturing = None
        self.show_buttons()

    def _slider(self, parent, row, key, text, low, high, fmt):
        label = ttk.Label(parent, text=text)
        label.grid(row=row, column=0, sticky="w", pady=4)
        shown = ttk.Label(parent, width=7, anchor="e", text=fmt.format(self.settings[key]))

        def moved(value):
            shown.configure(text=fmt.format(float(value)))
            self.change(key, float(value))
        scale = ttk.Scale(parent, from_=low, to=high, length=self.px(170),
                          value=self.settings[key], command=moved)
        scale.grid(row=row, column=1, padx=10)
        shown.grid(row=row, column=2)
        self.sliders[key] = (label, scale, shown)

    # -- actions --

    def change(self, key, value):
        self.settings[key] = value
        if self.save_job:
            self.root.after_cancel(self.save_job)
        self.save_job = self.root.after(500, self.save)

    def change_output(self):
        self.stop_capture()
        self.change("output", self.output.get())
        self.fix_result = None
        self.engine.open_output()   # in case the last choice failed
        self.show_mode()

    def show_mode(self):
        """Show only what the chosen output uses."""
        keys, mouse = (self.settings["output"] == o for o in ("keys", "mouse"))
        for key, wanted in (("range", not keys), ("deadzone", not keys), ("key_angle", keys),
                            ("mouse_speed", mouse)):
            for widget in self.sliders[key]:
                widget.grid() if wanted else widget.grid_remove()
        self.button_frame.grid() if keys else self.button_frame.grid_remove()
        self.help_title.configure(text="Mouse" if mouse else "Set up Elite Dangerous")
        self.help.configure(text=HELP[self.settings["output"]])
        for row, wanted in ((self.axis_row, not keys and not mouse), (self.press_row, keys)):
            row.pack(anchor="w") if wanted else row.pack_forget()

    # -- profiles and files --

    def show_profiles(self):
        now, menu = self.settings["profile"], self.profile_menu
        self.profile.configure(text=now)
        menu.delete(0, "end")
        for name in sorted([now, *self.settings["profiles"]], key=str.casefold):
            menu.add_command(label=("\u2713  " if name == now else "    ") + name,
                             command=lambda n=name: self.use_profile(n))
        menu.add_separator()
        menu.add_command(label="New, from this one\u2026", command=self.new_profile)
        menu.add_command(label="Rename\u2026", command=self.rename_profile)
        menu.add_command(label="Delete", command=self.delete_profile,
                         state="normal" if self.settings["profiles"] else "disabled")

    def ask_name(self, title, name=""):
        name = simpledialog.askstring("Head Control", title, initialvalue=name, parent=self.root)
        name = (name or "").strip()[:40]
        if name and (name == self.settings["profile"] or name in self.settings["profiles"]):
            messagebox.showinfo("Head Control", f"There already is a profile called {name}.")
            return ""
        return name

    def new_profile(self):
        name = self.ask_name("Name of the game:")
        if name:
            self.use_profile(name)

    def rename_profile(self):
        name = self.ask_name("New name:", self.settings["profile"])
        if name:
            self.change("profile", name)
            self.show_profiles()

    def delete_profile(self):
        name = self.settings["profile"]
        if messagebox.askokcancel("Head Control", f"Delete the profile {name}?"):
            self.use_profile(min(self.settings["profiles"], key=str.casefold))
            others = self.settings["profiles"]
            self.change("profiles", {n: p for n, p in others.items() if n != name})
            self.show_profiles()

    def use_profile(self, name):
        with self.engine.lock:
            eng.use_profile(self.settings, name)
        self.show_settings()

    def show_settings(self):
        """After many settings changed at once."""
        self.stop_capture()
        self.show_profiles()
        self.output.set(self.settings["output"])
        for key, (_, scale, _) in self.sliders.items():
            scale.set(self.settings[key])
        self.invert_x.set(self.settings["invert_x"])
        self.invert_y.set(self.settings["invert_y"])
        self.change_output()

    def export(self):
        path = filedialog.asksaveasfilename(
            parent=self.root, initialfile="head-control-settings.json",
            defaultextension=".json", filetypes=[("Settings", "*.json")])
        if path:
            try:
                eng.export_settings(self.settings, path)
            except OSError as e:
                messagebox.showerror("Head Control", f"The file couldn't be saved: {e.strerror}")

    def load(self):
        path = filedialog.askopenfilename(parent=self.root, filetypes=[("Settings", "*.json")])
        if not path:
            return
        try:
            loaded = eng.import_settings(path)
        except (OSError, ValueError):
            messagebox.showerror("Head Control", "That isn't a Head Control settings file.")
            return
        with self.engine.lock:
            self.settings.update(loaded)
        self.ip.set(self.settings["ip"])
        self.show_settings()

    def show_buttons(self):
        for name, picker in self.pickers.items():
            picker.configure(text="Press a key (Esc cancels)" if name == self.capturing
                             else self.settings["buttons"][name][1])

    def capture(self, name):
        self.capturing = None if self.capturing == name else name
        self.show_buttons()
        if self.capturing:
            self.root.focus_set()
            self.root.bind("<KeyPress>", self.captured)
        else:
            self.stop_capture()

    def stop_capture(self):
        self.capturing = None
        self.root.unbind("<KeyPress>")
        self.show_buttons()

    def captured(self, event):
        name, code = self.capturing, system.key_code(event)
        if event.keysym in ("F8", "F9"):
            self.pickers[name].configure(text=f"{event.keysym} is taken, try another")
        elif event.keysym == "Escape":
            self.stop_capture()
        elif code in system.KEYBOARD_CODES:
            label = event.keysym.replace("_", " ")
            self.set_button(name, code, label.upper() if len(label) == 1 else label)
        return "break"

    def set_button(self, name, code, label):
        # A new dict, because the engine reads this from another thread.
        self.change("buttons", {**self.settings["buttons"], name: [code, label]})
        self.engine.open_output()
        self.stop_capture()

    def save_soon(self):
        """Called from the engine's thread; refresh() does the saving."""
        self.need_save = True

    def save(self):
        self.save_job = None
        try:
            eng.save_settings(self.settings)
        except OSError as e:
            print("Could not save settings:", e, file=sys.stderr)

    def toggle_connection(self):
        self.ip_error.configure(text="")
        if self.engine.phone:
            self.engine.disconnect()
            return
        text = self.ip.get().strip()
        try:
            ipaddress.IPv4Address(text)
        except ValueError:
            self.ip_error.configure(text="Enter an address like 192.168.1.23")
            return
        self.change("ip", text)
        self.engine.connect(text, self.settings["port"])
        self.connected_at = self.root.tk.call("clock", "seconds")

    def fix_permission(self):
        self.fixing = True

        error = self.engine.output_error

        def work():
            self.fix_result = system.fix(error)
            self.fixing = False
        self.fix_result = None
        threading.Thread(target=work, daemon=True).start()

    # -- screen updates --

    def refresh(self):
        e = self.engine
        if self.need_save:
            self.need_save = False
            self.save()
        text, kind = e.status()
        if e.output_error:
            if self.fixing:
                text = "Working on it..."
            elif self.fix_result is not None:
                if self.fix_result:
                    text = "Couldn't fix it: " + self.fix_result
                elif time.monotonic() > self.next_try:   # until the driver is there
                    self.next_try = time.monotonic() + 1
                    e.open_output()
                if not self.fix_result:
                    if e.output_error:
                        text = system.explain(e.output_error) + system.FIX_NOTE
            self.fix_button.configure(text=system.fix_label(e.output_error))
            self.fix_button.grid()
            self.fix_button.state(["disabled" if self.fixing else "!disabled"])
        else:
            self.fix_button.grid_remove()
            waiting = self.root.tk.call("clock", "seconds") - getattr(self, "connected_at", 0)
            if e.phone and not e.phone.connected() and waiting > 5:
                text = "No reply. Check the IP, Wi-Fi and firewall (UDP 21413)"
                kind = "bad"
        self.status.configure(text=text,
                              foreground={"ok": GOOD, "busy": ACCENT, "bad": BAD}[kind])
        self.connect_button.configure(text="Disconnect" if e.phone else "Connect")
        self.pause_button.configure(text="Resume (F8)" if e.paused else "Pause (F8)")
        for b in self.phone_buttons:
            b.state(["!disabled" if e.phone else "disabled"])
        for b in self.sweep_buttons:
            b.state(["!disabled" if e.output and not e.sweep else "disabled"])
        x, y = e.view()
        cx, cy, r = self.px(150 + x * 138), self.px(95 - y * 83), self.px(9)
        self.canvas.coords(self.dot, cx - r, cy - r, cx + r, cy + r)
        self.root.after(33, self.refresh)

    def quit(self):
        self.save()
        self.engine.stop()
        self.root.destroy()


def main():
    system.prepare_window()
    try:
        root = tk.Tk(className="head-control")
    except tk.TclError as e:
        sys.exit(f"Can't open a window: {e}")
    # Two copies would create two joysticks and confuse the game.
    if not system.only_copy():
        root.withdraw()
        messagebox.showinfo("Head Control", "Head Control is already running.")
        return
    app = App(root)
    for s in (signal.SIGINT, signal.SIGTERM):
        signal.signal(s, lambda *_: root.after(0, app.quit))
    root.mainloop()


if __name__ == "__main__":
    main()
