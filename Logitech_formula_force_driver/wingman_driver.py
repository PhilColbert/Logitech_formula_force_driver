"""
WingMan Formula Force (USB 046D:C291) -> vJoy bridge, with force feedback.

Reads the wheel over USB (WinUSB driver installed with Zadig) and feeds a
vJoy virtual device that games can use. Constant-force effects that games
send to the vJoy device are passed on to the wheel's motor.

Requirements (Windows 11):
  1. Wheel set to WinUSB with Zadig (already done for the tests).
  2. vJoy 2.2.x (BrunnerInnovation fork) installed, device 1 configured with:
       axes X, Y, Z  |  6 buttons  |  0 POV hats
       Enable Effects ticked, with at least "Constant Force" ticked
  3. python -m pip install pyusb libusb-package pyvjoyffb
Run:  python wingman_driver.py     (Ctrl+C to stop; force feedback is turned off on exit)

vJoy mapping:
  X axis  = steering
  Y axis  = accelerator (or both pedals combined - see PEDAL_MODE)
  Z axis  = brake       (unused if PEDAL_MODE = "combined")
  Buttons 1-6 = left paddle, right paddle, top left, top right, bottom left, bottom right

Wheel protocol confirmed by our tests:
  input 0x03 packet: steering bytes 1-2 (signed, about -2048..2047),
                     accelerator byte 3, brake byte 4 (255 = released),
                     buttons byte 6 bits 01..20
  push = magnitude 127 + envelope level (sets strength) + direction 0x40 left / 0xC0 right
"""
import math
import sys
import threading
import time

import usb.core
import usb.util
import libusb_package
import pyvjoy

# ----------------------------------------------------------------- settings
VJOY_DEVICE = 1
PEDAL_MODE = "separate"     # "separate" = accel on Y, brake on Z; "combined" = both on Y
CENTRING_STRENGTH = 30      # wheel's own centring spring while running, 0..127 (0 = off)
FFB_MIN_LEVEL = 35          # weakest push level the wheel can feel (our test: 30 = nothing, 70 = weak)
FFB_DEADBAND = 0.02         # game forces below 2% are treated as zero
INVERT_FFB = False          # set True if forces come out the wrong way in a game
LOG_FFB_EVENTS = 300        # how many game FFB events to write to wingman_ffb_log.txt (0 = none)
DEBUG_FFB = True            # print every force command sent to the wheel (set False once it works)
# --------------------------------------------------------------------------

VID, PID = 0x046D, 0xC291
EFFECT_ID = 0
MAG_ADDR = 0x0000
ENV_ADDR = 0x0002
EFFECT_DURATION_MS = 10000    # 10 s - the tests that worked used 1-2 s; 0xFFFF did not work
REFRESH_SECONDS = 5           # re-start the push this often while a force is held
VJOY_MAX = 0x8000


def lo(v): return v & 0xFF
def hi(v): return (v >> 8) & 0xFF


# ============================================================== wheel (USB)
class Wheel:
    def __init__(self):
        dev = libusb_package.find(idVendor=VID, idProduct=PID)
        if dev is None:
            sys.exit("Wheel not found. Is it plugged in and set to WinUSB in Zadig?")
        dev.set_configuration()
        intf = dev.get_active_configuration()[(0, 0)]
        eps = list(intf)
        self.ep_in = next(e for e in eps if usb.util.endpoint_direction(e.bEndpointAddress) == usb.util.ENDPOINT_IN)
        self.ep_out = next(e for e in eps if usb.util.endpoint_direction(e.bEndpointAddress) == usb.util.ENDPOINT_OUT)
        self.dev = dev
        self.write_lock = threading.Lock()

    def send(self, cmd, *data):
        pkt = bytes([cmd, *data])
        if DEBUG_FFB:
            print("  ->", pkt.hex(" "))
        with self.write_lock:
            self.dev.write(self.ep_out.bEndpointAddress, pkt, timeout=500)

    def query(self, letter):
        try:
            return bytes(self.dev.ctrl_transfer(0xC1, ord(letter), 0, 0, 16, timeout=1000))
        except usb.core.USBError:
            return None

    def start_up(self):
        for _ in range(20):                       # wait for the wheel to answer, as the Linux driver does
            if self.query("O") is not None:
                break
            time.sleep(0.25)
        for letter in "MPBN":
            self.query(letter)

    def read(self):
        try:
            return bytes(self.dev.read(self.ep_in.bEndpointAddress, self.ep_in.wMaxPacketSize, timeout=100))
        except usb.core.USBTimeoutError:
            return None

    # --- force feedback commands (all confirmed in wingman_ffb_test.py)
    def ffb_enable(self, on):
        self.send(0x42, 0x04 if on else 0x01)

    def ffb_gain(self, g):
        self.send(0x43, g & 0x7F)

    def centring(self, strength):
        self.send(0x40, 0x04, 0x01)
        self.send(0x40, 0x03, strength & 0x7F)
        self.send(0x40, 0x04, 0x01)

    def set_push_strength(self, level):
        self.send(0x02, lo(ENV_ADDR), hi(ENV_ADDR), 0, 0, level & 0x7F, 0, 0, level & 0x7F)

    def upload_push(self, left, level):
        """Same order as the test that worked: magnitude, envelope, effect."""
        self.send(0x03, lo(MAG_ADDR), hi(MAG_ADDR), 0x7F)
        self.set_push_strength(level)
        self.send(0x01, EFFECT_ID, 0x00, 0x20,
                  lo(EFFECT_DURATION_MS), hi(EFFECT_DURATION_MS),
                  0x40 if left else 0xC0,
                  0, 0,
                  lo(MAG_ADDR), hi(MAG_ADDR),
                  lo(ENV_ADDR), hi(ENV_ADDR),
                  0, 0)

    def play(self):
        self.send(0x41, EFFECT_ID, 0x01, 0x01)

    def stop(self):
        self.send(0x41, EFFECT_ID, 0x00, 0x00)


# ===================================================== game force feedback
class FfbLog:
    def __init__(self, limit):
        self.left = limit
        self.f = open("wingman_ffb_log.txt", "w") if limit else None
        self.lock = threading.Lock()

    def write(self, *parts):
        if not self.f:
            return
        with self.lock:
            if self.left <= 0:
                return
            self.left -= 1
            self.f.write(f"{time.strftime('%H:%M:%S')} " + " ".join(str(p) for p in parts) + "\n")
            self.f.flush()


def field(obj, *names, default=None):
    """Read a value from vJoy FFB data - works for dicts and for the
    ctypes structures the pyvjoy library actually passes."""
    for n in names:
        if isinstance(obj, dict):
            if n in obj:
                return obj[n]
        elif hasattr(obj, n):
            return getattr(obj, n)
    return default


def direction_component(effect):
    """How much of an effect's direction lies along the wheel's axis (-1..1).
    DirectInput convention: direction = where the force comes FROM, so 90 deg (east)
    pushes the wheel left - which matches the wheel's own 0x40 = left.
    vJoy versions report direction in different units, so several are handled."""
    get = lambda *names: field(effect, *names)
    polar = get("Polar", "polar")
    dirx = get("DirX", "dirX", "dir_x")
    direction = get("Direction", "direction")
    if polar is not None and not polar and dirx is not None:      # cartesian
        if 127 < dirx < 256:
            dirx -= 256                                            # two's complement byte
        return 1.0 if dirx > 0 else -1.0 if dirx < 0 else 0.0
    if direction is None and dirx is not None:
        # vJoy 2.2 puts the polar direction in DirX, 0..32767 = 0..360 deg
        # (seen in our log: 8191 = 90 deg, 24575 = 270 deg)
        return math.sin(math.radians(dirx * 360.0 / 32768.0))
    if direction is None:
        return 1.0                                                 # no direction given: assume 90 deg
    if direction <= 255:
        deg = direction * 360.0 / 256.0
    elif direction <= 36000:
        deg = direction / 100.0
    else:
        deg = direction * 360.0 / 65536.0
    return math.sin(math.radians(deg))


class FfbState:
    """Collects what the game asks for; a worker thread turns it into wheel commands."""
    def __init__(self, log):
        self.lock = threading.Lock()
        self.changed = threading.Event()
        self.log = log
        self.magnitude = {}    # idx -> -10000..10000
        self.dircomp = {}      # idx -> -1..1
        self.effgain = {}      # idx -> 0..1
        self.playing = set()
        self.seen_op = set()   # effects we have seen a start/stop message for
        self.device_gain = 1.0
        self.enabled = True

    def force(self):
        """Total force, -1..1, positive = push left."""
        with self.lock:
            if not self.enabled:
                return 0.0
            total = 0.0
            for idx in self.playing:
                if idx in self.magnitude:
                    total += (self.magnitude[idx] / 10000.0) * self.dircomp.get(idx, 1.0) * self.effgain.get(idx, 1.0)
            total *= self.device_gain
        return max(-1.0, min(1.0, total))


def make_effect_manager(state):
    class EffMan(pyvjoy.FFB_Effect_Manager):
        def update_constant_cb(self, data, idx):
            state.log.write("constant", idx, data)
            with state.lock:
                state.magnitude[idx] = field(data, "Magnitude", default=0)
                # If this program was restarted mid-game, it missed the game's one-off
                # "start" message. Treat updates for an effect never seen start/stop as playing.
                if idx not in state.seen_op:
                    state.playing.add(idx)
            state.changed.set()

        def update_effect_cb(self, data, idx):
            state.log.write("effect", idx, data)
            with state.lock:
                state.dircomp[idx] = direction_component(data)
                g = field(data, "Gain", default=255)
                state.effgain[idx] = (g / 255.0) if g else 1.0
            state.changed.set()

        def update_effect_op_cb(self, enabled, idx):
            state.log.write("effect_op", idx, enabled)
            # may be a bool, or vJoy's operation code (1 start, 2 solo start, 3 stop)
            start = enabled in (1, 2) if isinstance(enabled, int) and not isinstance(enabled, bool) else bool(enabled)
            with state.lock:
                state.seen_op.add(idx)
                if start:
                    if enabled == 2:
                        state.playing.clear()
                    state.playing.add(idx)
                else:
                    state.playing.discard(idx)
            state.changed.set()

        def update_gain_cb(self, gain):
            state.log.write("gain", gain)
            with state.lock:
                state.device_gain = gain / 255.0
            state.changed.set()

        def update_ctrl_cb(self, ctrl):
            state.log.write("ctrl", ctrl)
            with state.lock:
                if ctrl == 1:                  # enable actuators
                    state.enabled = True
                elif ctrl == 2:                # disable actuators
                    state.enabled = False
                elif ctrl in (3, 4):           # stop all / reset
                    state.playing.clear()
                    if ctrl == 4:
                        state.seen_op.clear()
                        state.magnitude.clear()
                        state.dircomp.clear()
                        state.effgain.clear()
            state.changed.set()

    return EffMan()


def ffb_worker(wheel, state, stop_event):
    playing = False
    last_left = None
    last_level = None
    last_play = 0.0
    while not stop_event.is_set():
        state.changed.wait(0.5)
        state.changed.clear()
        f = state.force()
        if INVERT_FFB:
            f = -f
        try:
            if abs(f) < FFB_DEADBAND:
                if playing:
                    wheel.stop()
                    playing = False
                continue
            left = f > 0
            level = round(FFB_MIN_LEVEL + (127 - FFB_MIN_LEVEL) * abs(f))
            now = time.time()
            if not playing or left != last_left:
                wheel.upload_push(left, level)
                wheel.play()
                last_play = now
            elif level != last_level:
                wheel.set_push_strength(level)
                wheel.play()
                last_play = now
            elif now - last_play > REFRESH_SECONDS:
                wheel.play()
                last_play = now
            playing, last_left, last_level = True, left, level
        except Exception as e:
            print("Error sending force to the wheel:", repr(e))
        time.sleep(0.02)                       # at most ~50 updates a second


# ===================================================================== main
def scale(value, in_min, in_max):
    """Map value in in_min..in_max to vJoy's 1..0x8000."""
    value = max(in_min, min(in_max, value))
    return 1 + round((value - in_min) * (VJOY_MAX - 1) / (in_max - in_min))


def main():
    wheel = Wheel()
    wheel.start_up()
    try:
        j = pyvjoy.VJoyDevice(VJOY_DEVICE)
    except Exception as e:
        sys.exit(f"Could not open vJoy device {VJOY_DEVICE}: {e}\n"
                 "Is vJoy installed and device 1 enabled in 'Configure vJoy'?")

    log = FfbLog(LOG_FFB_EVENTS)
    state = FfbState(log)
    stop_event = threading.Event()
    ffb_on = False
    try:
        ffb_on = j.ffb_supported()
    except Exception as e:
        print("Could not check vJoy force feedback support:", e)

    if ffb_on:
        wheel.ffb_enable(True)
        wheel.ffb_gain(127)
        wheel.centring(CENTRING_STRENGTH)
        manager = make_effect_manager(state)
        manager.ffb_register_callback(j)
        threading.Thread(target=ffb_worker, args=(wheel, state, stop_event), daemon=True).start()
        print("Force feedback: ON (game forces are passed to the wheel).")
    else:
        print("Force feedback: OFF - vJoy device has no FFB enabled. "
              "Tick 'Enable Effects' in Configure vJoy to use it. The wheel keeps its own centring.")

    print("Running. The wheel is now vJoy device", VJOY_DEVICE, "- press Ctrl+C to stop.")
    try:
        while True:
            p = wheel.read()
            if not p or p[0] != 0x03 or len(p) < 7:
                continue
            steer = int.from_bytes(p[1:3], "little", signed=True)
            accel = 255 - p[3]           # 0 released .. 255 fully pressed
            brake = 255 - p[4]
            buttons = p[6] & 0x3F        # bits 01..20 -> vJoy buttons 1..6

            j.data.wAxisX = scale(steer, -2048, 2047)
            if PEDAL_MODE == "combined":
                j.data.wAxisY = scale(accel - brake, -255, 255)
                j.data.wAxisZ = VJOY_MAX // 2
            else:
                j.data.wAxisY = scale(accel, 0, 255)
                j.data.wAxisZ = scale(brake, 0, 255)
            j.data.lButtons = buttons
            j.update()
    except KeyboardInterrupt:
        print("\nStopping...")
    finally:
        stop_event.set()
        try:
            wheel.stop()
            wheel.centring(0)
            wheel.ffb_enable(False)      # wheel goes back to its own built-in centring
        except Exception as e:
            print("Could not turn force feedback off:", e, "- unplug the wheel to be sure.")
        try:
            j.reset()
        except Exception:
            pass


if __name__ == "__main__":
    main()
