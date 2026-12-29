# Head Control

Look around in games by turning your head, using the VTube Studio app on an iPhone.
Made for Elite Dangerous. Runs on Linux (AppImage) and Windows (exe).

Your head can drive:

- a flight joystick (best for Elite's headlook axes)
- the left or right stick of a virtual Xbox 360 controller
- the mouse, for games where the mouse turns the view
- any keyboard keys or controller buttons, one per direction

## Download

Get `HeadControl.exe` (Windows) or `HeadControl-x86_64.AppImage` (Linux) from the
[releases page](https://github.com/crashedpixels/HeadTracker/releases).

## Use

1. In VTube Studio on the iPhone, turn on **3rd Party PC Clients** (bottom of the
   first settings tab). The phone and PC must be on the same network.
2. Open Head Control before the game, enter the iPhone's IP address and press **Connect**.
3. Follow the prompts, then follow the Elite steps shown in the window.

F8 pauses, F9 recentres.

**Profiles** keep separate controls for each game: open the menu next to **Profile** and choose
**New, from this one**. **Save settings** and **Load settings** back everything up to a file.

**Linux** needs access to `/dev/uinput`. The app offers to set this up.
**Windows** needs [vJoy](https://github.com/BrunnerInnovation/vJoy/releases) for the flight
joystick and [ViGEmBus](https://github.com/nefarius/ViGEmBus/releases) for the controller.
Keyboard keys need no driver.

If the iPhone doesn't answer, allow incoming UDP port 21413 in your firewall.

## Status

Works on Linux with a real iPhone. On Windows it was tested with a simulated one. The Windows
driver modes were only tested with stand-in drivers.

## Build

GitHub builds both apps on every push to `main`. To publish a release, open
[Build and release](https://github.com/crashedpixels/HeadTracker/actions/workflows/release.yml),
press **Run workflow** and enter a new version such as `v0.1.0`. Pushing a version tag also works.

Versions starting with `v0.` are marked as pre-releases. To build by hand, run
`src/build_linux.sh` on Linux, or `src/build_windows.sh` in Git Bash on Windows (or on Linux
with `wine64`). The exe bundles `ViGEmClient.dll` (MIT license) from the
[vgamepad](https://pypi.org/project/vgamepad/) package.

## License

[GNU General Public License v3.0](LICENSE). The apps also contain Python, Tcl/Tk and, on
Windows, ViGEmClient, which keep their own licenses.
