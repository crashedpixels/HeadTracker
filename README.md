# Head Control

Look around in games by turning your head, using the VTube Studio app on an iPhone.
Made for Elite Dangerous. Runs on Linux (AppImage) and Windows (exe).

Your head can drive:

- a flight joystick (best for Elite's headlook axes)
- the left or right stick of a virtual Xbox 360 controller
- any keyboard keys or controller buttons, one per direction

## Use

1. In VTube Studio on the iPhone, turn on **3rd Party PC Clients** (bottom of the
   first settings tab). The phone and PC must be on the same network.
2. Open Head Control before the game, enter the iPhone's IP address and press **Connect**.
3. Follow the prompts, then follow the Elite steps shown in the window.

F8 pauses, F9 recentres.

**Linux** needs access to `/dev/uinput`. The app offers to set this up.
**Windows** needs [vJoy](https://github.com/BrunnerInnovation/vJoy/releases) for the flight
joystick and [ViGEmBus](https://github.com/nefarius/ViGEmBus/releases) for the controller.
Keyboard keys need no driver.

If the iPhone doesn't answer, allow incoming UDP port 21413 in your firewall.

## Status

Tested with a simulated iPhone, on a Linux kernel in a VM and under Wine. The Windows
driver modes were only tested with stand-in drivers.

## Build

Both scripts run on 64-bit Linux and write to the top folder:

```bash
src/build_linux.sh
```

```bash
src/build_windows.sh
```

The Windows build needs `wine64` and Python 3 with pip. It bundles `ViGEmClient.dll` (MIT
licence) from the [vgamepad](https://pypi.org/project/vgamepad/) package.

`head_control.py` is an older Windows command-line version that can also move the mouse.
