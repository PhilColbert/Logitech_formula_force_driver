[README.md](https://github.com/user-attachments/files/35830803/README.md)
# Logitech WingMan Formula Force – Windows 10/11 driver (via vJoy)

Gets the original **Logitech WingMan Formula Force** USB wheel (USB ID `046D:C291`) working on 64-bit Windows 10/11 – steering, pedals, buttons **and force feedback** – where Logitech's old XP-era drivers no longer install.

It works as a small Python program that talks to the wheel directly over USB and presents it to games as a **vJoy** virtual wheel. Force-feedback commands that games send to vJoy are translated into the wheel's own I-Force protocol.

> Not the **Formula Force GP** – that is a different model (`046D:C293`) with a different protocol.

## What works

| | |
|---|---|
| Steering | ✅ about −2048 … +2047, mapped to vJoy X |
| Accelerator / brake | ✅ separate axes (Y, Z) or combined on Y |
| Buttons | ✅ 4 wheel buttons + 2 paddles → vJoy buttons 1–6 |
| Centring spring | ✅ adjustable |
| Force feedback | ✅ constant-force effects (what most racing games use for road feel, cornering and bumps) |
| Spring / damper / periodic effects from games | ❌ not yet (logged, but ignored) |

Tested with a racing game sending constant-force FFB (bumps and cornering felt through the wheel).
**Forza Horizon 6** sees the wheel and its controls, but does not send any force feedback to the vJoy device, so FFB does not work in that game.

## Requirements

- Windows 10 or 11 (64-bit)
- Python 3.8 or newer (from python.org or the Microsoft Store)
- The wheel's **power adapter plugged in** (needed for force feedback)

## Setup (once)

### 1. Give the wheel a USB driver with Zadig

1. Download **Zadig** from <https://zadig.akeo.ie>.
2. Plug the wheel in. **Options → List All Devices**.
3. Select **WingMan Formula Force** and check the USB ID shows **046D C291** (choosing the wrong device replaces *that* device's driver).
4. Choose **WinUSB** and click **Install Driver**.

To undo: Device Manager → right-click the wheel → *Uninstall device* → tick *delete the driver*.

### 2. Install vJoy

Install the **signed vJoy 2.2.x** from the BrunnerInnovation fork's Releases page: <https://github.com/BrunnerInnovation/vJoy> (run the installer as administrator, then restart). Older vJoy builds often don't load on Windows 11.

Open **Configure vJoy** and set up **device 1**:

- Axes: **X, Y, Z**
- Buttons: **6**
- POV hat switches: **0**
- **Enable Effects** ticked, with at least **Constant Force** ticked

Click **Apply**.

### 3. Install the Python libraries

```
py -m pip install pyusb libusb-package pyvjoyffb
```

(`pyvjoyffb` is imported as `pyvjoy`.)

## Running

```
py wingman_driver.py
```

Leave the window open while you play; **Ctrl+C** stops it and hands the wheel back its own built-in centring.

Start the driver **before** the game where possible. (It also copes with being restarted while a game is running.)

To check it's working, run `joy.cpl` – a **vJoy Device** should move with the wheel, pedals and buttons.

## Settings

At the top of `wingman_driver.py`:

| Setting | Default | Meaning |
|---|---|---|
| `VJOY_DEVICE` | `1` | vJoy device number to feed |
| `PEDAL_MODE` | `"separate"` | `"separate"` = accelerator on Y, brake on Z; `"combined"` = both on Y (older games) |
| `CENTRING_STRENGTH` | `30` | wheel's own centring spring while running, 0–127 (0 = off) |
| `FFB_MIN_LEVEL` | `35` | weakest push the wheel can feel; game forces are scaled from here up to 127 |
| `FFB_DEADBAND` | `0.02` | game forces below 2% are treated as zero |
| `INVERT_FFB` | `False` | set `True` if forces push the wrong way |
| `LOG_FFB_EVENTS` | `300` | number of game FFB events written to `wingman_ffb_log.txt` (0 = none) |
| `DEBUG_FFB` | `True` | print every command sent to the wheel – set `False` once it works |

## Troubleshooting

- **"Wheel not found"** – wheel unplugged, Zadig/WinUSB not installed, or another script (e.g. a test script) already has the wheel open. Only one program can use the wheel at a time.
- **Force feedback: OFF** – tick *Enable Effects* for device 1 in Configure vJoy.
- **No force feedback in a game** – check `wingman_ffb_log.txt` after driving. Empty = the game isn't sending FFB to vJoy. Run `vjoy_ffb_tester.py` (below) to check the rest of the chain.
- **Game sends FFB to the wrong device** – some games only use the first game controller. Make sure vJoy is the only controller in `joy.cpl`. Virtual controllers installed by other software (for example 3Dconnexion's "KMJ emulator", installed with SpaceMouse drivers) can take the first slot.
- **Wheel limp or odd after a crash** – unplug and replug the wheel.

## Test and diagnostic scripts

All need the wheel on WinUSB and `pyusb` + `libusb-package`. Close `wingman_driver.py` first (except for `vjoy_ffb_tester.py`).

| Script | Purpose |
|---|---|
| `wingman_test.py` | Guided read-only test: prompts you to move each control and reports which bytes change. `py wingman_test.py paddles` tests just the paddles. |
| `wingman_monitor.py` | Live read-only view of everything the wheel sends, with changed bytes marked. |
| `wingman_ffb_test.py` | Menu-driven force-feedback test: centring spring, left/right pushes, direction sweep and strength test. **The wheel can move on its own – hold it lightly.** |
| `vjoy_ffb_tester.py` | Acts like a game: sends constant forces to the vJoy device so you can check game → vJoy → driver → wheel. Run it *with* `wingman_driver.py` running. Needs `py -m pip install pysdl2 pysdl2-dll`. |

## Protocol notes

The wheel uses Immersion's **I-Force** protocol. The Linux kernel's `iforce` driver and its protocol notes were the starting point; the details below were confirmed on real hardware.

**Input** (interrupt IN, packet type `0x03`):

| Byte | Meaning |
|---|---|
| 0 | `0x03` = wheel position (`0x02` = status, sent continuously) |
| 1–2 | steering, signed 16-bit little-endian, about −2048 (left) … +2047 (right) |
| 3 | accelerator, 255 released → 0 fully pressed |
| 4 | brake, 255 released → 0 fully pressed |
| 6 | buttons: `01` left paddle, `02` right paddle, `04` top left, `08` top right, `10` bottom left, `20` bottom right |
| 7 | always `f0` (no hat) |

**Start-up:** vendor control IN requests `'O'`, `'M'`, `'P'`, `'B'`, `'N'` (as the Linux driver does). The wheel answers with vendor 046D, product C291, 200 bytes of effect memory and 10 effect slots.

**Force feedback** (interrupt OUT, `[command] + data`):

| Command | Data | Effect |
|---|---|---|
| `42` | `04` / `01` | enable FF (disables the wheel's own centring) / disable |
| `43` | gain 0–127 | overall gain |
| `40` | `04 01`, `03 <0–127>`, `04 01` | built-in centring spring strength |
| `03` | addr lo, addr hi, level | magnitude block |
| `02` | addr lo, addr hi, attack time (2), **attack level**, fade time (2), **fade level** | envelope block |
| `01` | id, type `00` (constant), axes `20`, duration lo/hi (ms), direction, interval (2), magnitude addr (2), envelope addr (2), delay (2) | effect |
| `41` | id, `01 01` / `00 00` | play once / stop |

Findings from testing:

- **Direction byte:** `40` (90°) pushes **left**, `C0` (270°) pushes **right**; `00` and `80` do nothing on a wheel.
- **Strength is set by the envelope levels**, not the magnitude block. With envelope levels of 0 there is no force at all; below about 30–35 the push is too weak to overcome the wheel's friction.
- **Duration `FFFF` does not work** – use a finite duration (the driver uses 10 s and restarts the effect while a force is held).
- Status packets `02 07 80 xx` / `02 07 00 xx` report effect slot 0 playing / stopped.

## Known issues

- The right paddle on the test wheel was not detected at all by the wheel's electronics (hardware fault); it should appear as vJoy button 2 on a working wheel.
- Only constant-force effects are passed to the wheel.
- No force feedback in Forza Horizon 6 (the game sends none to vJoy).

## Credits

- Linux kernel `iforce` driver and *I-Force protocol* documentation, for the protocol groundwork.
- [vJoy](https://github.com/BrunnerInnovation/vJoy) (BrunnerInnovation fork) for the signed virtual joystick driver.
- [pyvjoyffb](https://pypi.org/project/pyvjoyffb/) for Python vJoy bindings with force-feedback callbacks.
