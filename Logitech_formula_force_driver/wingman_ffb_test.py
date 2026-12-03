"""
WingMan Formula Force (USB 046D:C291) - force feedback test.

Menu-driven test of two force-feedback features:
  - the wheel's built-in centring spring, at different strengths
  - a short constant push to the left or right

SAFETY: the wheel can move on its own. Hold it lightly, keep fingers and
cables clear of the spokes, and start with the weakest settings.
The wheel's power adapter must be plugged in for force feedback.
Quitting (q or Ctrl+C) turns force feedback off again.

Requirements: same as wingman_test.py (WinUSB via Zadig, pyusb, libusb-package).
Run:  python wingman_ffb_test.py

Commands are taken from the Linux 'iforce' driver (not yet confirmed on this wheel):
  every OUT packet = [command id] + data
  0x42 enable/disable FF  : 04 = enable, 01 = disable
  0x43 overall gain       : 0..127
  0x40 centring spring    : 04 01 (select), then 03 <strength 0..127>
  0x03 magnitude          : addr lo, addr hi, level
  0x02 envelope           : addr lo, addr hi, attack/fade times and levels
  0x01 effect             : id, type, axes, duration, direction, ...
  0x41 play               : id, 01 01 = play once, 00 00 = stop
"""
import sys
import time
import usb.core
import usb.util
import libusb_package

VID, PID = 0x046D, 0xC291
EFFECT_ID = 0
MAG_ADDR = 0x0000        # where the magnitude data is stored in the wheel's memory
ENV_ADDR = 0x0002        # where the envelope data is stored (same place the Linux driver uses)


def lo(v): return v & 0xFF
def hi(v): return (v >> 8) & 0xFF


def open_wheel():
    dev = libusb_package.find(idVendor=VID, idProduct=PID)
    if dev is None:
        sys.exit("Wheel not found. Is it plugged in and set to WinUSB in Zadig?")
    dev.set_configuration()
    intf = dev.get_active_configuration()[(0, 0)]
    eps = list(intf)
    ep_in = next((e for e in eps if usb.util.endpoint_direction(e.bEndpointAddress) == usb.util.ENDPOINT_IN), None)
    ep_out = next((e for e in eps if usb.util.endpoint_direction(e.bEndpointAddress) == usb.util.ENDPOINT_OUT), None)
    print("Endpoints found:", ", ".join(f"0x{e.bEndpointAddress:02X}" for e in eps))
    if ep_out is None:
        sys.exit("No OUT endpoint found - please send me this output.")
    return dev, ep_in, ep_out


class Wheel:
    def __init__(self):
        self.dev, self.ep_in, self.ep_out = open_wheel()

    def send(self, cmd, *data):
        pkt = bytes([cmd, *data])
        print(f"    -> {pkt.hex(' ')}")
        self.dev.write(self.ep_out.bEndpointAddress, pkt, timeout=500)
        time.sleep(0.02)

    def drain(self, seconds=0.25):
        """Read and show anything the wheel has sent back (other than position/idle status).
        Listens for a fixed time - the wheel sends status packets continuously."""
        end = time.time() + seconds
        try:
            while time.time() < end:
                d = bytes(self.dev.read(self.ep_in.bEndpointAddress, self.ep_in.wMaxPacketSize, timeout=50))
                if not d or d[0] == 0x03:
                    continue
                if d[0] == 0x02:
                    # normal idle status is "02 03 <0..9> 00"; show anything else,
                    # e.g. bit 0x80 in byte 2 = "effect started" in the Linux driver
                    if len(d) > 2 and (d[1] != 0x03 or d[2] > 0x09 or any(d[3:])):
                        print(f"    <- status {d.hex(' ')}")
                    continue
                print(f"    <- {d.hex(' ')}")
        except usb.core.USBTimeoutError:
            pass

    def query(self, letter):
        """Vendor control request the Linux driver sends at start-up ('O','M','P','B','N')."""
        try:
            r = bytes(self.dev.ctrl_transfer(0xC1, ord(letter), 0, 0, 16, timeout=1000))
            print(f"    query '{letter}' <- {r.hex(' ')}")
            return r
        except usb.core.USBError as e:
            print(f"    query '{letter}' failed: {e}")
            return None

    def enable(self, on=True):
        self.send(0x42, 0x04 if on else 0x01)

    def gain(self, g):
        self.send(0x43, g & 0x7F)

    def centring(self, strength):
        self.send(0x40, 0x04, 0x01)
        self.send(0x40, 0x03, strength & 0x7F)
        self.send(0x40, 0x04, 0x01)   # Linux driver repeats this after setting strength

    def push(self, right, level, duration_ms, dir_byte=None, env_level=0):
        """Upload and play a constant force once. level 0..127.
        dir_byte overrides the direction byte (0x00-0xFF = full circle);
        env_level sets the envelope start/end levels (0 = as before)."""
        direction = 0xC000 if right else 0x4000
        if dir_byte is not None:
            direction = dir_byte << 8
        # magnitude
        self.send(0x03, lo(MAG_ADDR), hi(MAG_ADDR), level & 0x7F)
        # envelope: no fade-in or fade-out
        self.send(0x02, lo(ENV_ADDR), hi(ENV_ADDR), 0, 0, env_level & 0x7F, 0, 0, env_level & 0x7F)
        # effect: type 0x00 = constant, axes 0x20 = use direction
        self.send(0x01,
                  EFFECT_ID, 0x00, 0x20,
                  lo(duration_ms), hi(duration_ms),
                  hi(direction),
                  0, 0,                          # retrigger interval
                  lo(MAG_ADDR), hi(MAG_ADDR),
                  lo(ENV_ADDR), hi(ENV_ADDR),
                  0, 0)                          # start delay
        self.send(0x41, EFFECT_ID, 0x01, 0x01)   # play once

    def stop_effect(self):
        self.send(0x41, EFFECT_ID, 0x00, 0x00)


MENU = """
  1  centring spring OFF
  2  centring spring WEAK    (20)
  3  centring spring MEDIUM  (60)
  4  centring spring STRONG  (127)
  5  push LEFT,  weak  (30), 1 second
  6  push RIGHT, weak  (30), 1 second
  7  push LEFT,  medium (70), 1 second
  8  push RIGHT, medium (70), 1 second
  9  push LEFT,  FULL (127), 2 seconds   - hold the wheel firmly
  0  push RIGHT, FULL (127), 2 seconds   - hold the wheel firmly
  s  SWEEP: tries 8 direction/envelope combinations, full strength,
     asks after each whether the wheel moved - hold the wheel firmly
  t  STRENGTH TEST: 6 left pushes with different settings, rate each 0-5
  g  overall gain 100%  (starts at 50%)
  h  overall gain 50%
  q  quit (turns force feedback off)
"""


def sweep(w):
    """Try each direction byte with envelope levels 0 and 127, full strength, 1.5 s."""
    results = []
    for env in (0, 127):
        for d in (0x00, 0x40, 0x80, 0xC0):
            label = f"direction 0x{d:02X} ({d * 360 // 256} deg), envelope level {env}"
            input(f"\n  Next: {label}. Hold the wheel, press Enter to play...")
            w.push(False, 127, 1500, dir_byte=d, env_level=env)
            time.sleep(1.8)   # let it play; status lines not shown here to keep the output readable
            ans = input("  Did the wheel push? (n / left / right / other): ").strip()
            results.append((label, ans or "n"))
    print("\n  ===== SWEEP RESULTS - please send me these =====")
    for label, ans in results:
        print(f"  {label:45s} -> {ans}")


def strength_test(w):
    """Push LEFT with different magnitude / envelope combinations; user rates each 0-5."""
    combos = [(127, 127), (30, 127), (127, 30), (30, 30), (70, 127), (127, 70)]
    results = []
    for mag, env in combos:
        label = f"magnitude {mag:3d}, envelope level {env:3d}"
        input(f"\n  Next: push LEFT, {label}. Hold the wheel, press Enter to play...")
        w.push(False, mag, 1500, env_level=env)
        time.sleep(1.8)
        ans = input("  How strong? 0 = nothing, 5 = as strong as the first one: ").strip()
        results.append((label, ans or "?"))
    print("\n  ===== STRENGTH RESULTS - please send me these =====")
    for label, ans in results:
        print(f"  {label}  -> {ans}")


def main():
    w = Wheel()
    print("\nStart-up queries (as the Linux driver does - waits for the wheel to answer 'O'):")
    for _ in range(20):
        if w.query("O") is not None:
            break
        time.sleep(0.25)
    for letter in "MPBN":
        w.query(letter)
    print("\nEnabling force feedback, overall gain 50%:")
    w.enable(True)
    w.gain(64)
    w.drain()

    actions = {
        "1": lambda: w.centring(0),
        "2": lambda: w.centring(20),
        "3": lambda: w.centring(60),
        "4": lambda: w.centring(127),
        "5": lambda: w.push(False, 30, 1000, env_level=127),
        "6": lambda: w.push(True, 30, 1000, env_level=127),
        "7": lambda: w.push(False, 70, 1000, env_level=127),
        "8": lambda: w.push(True, 70, 1000, env_level=127),
        "9": lambda: w.push(False, 127, 2000, env_level=127),
        "0": lambda: w.push(True, 127, 2000, env_level=127),
        "s": lambda: sweep(w),
        "t": lambda: strength_test(w),
        "g": lambda: w.gain(127),
        "h": lambda: w.gain(64),
    }
    try:
        while True:
            print(MENU)
            choice = input("Choice: ").strip().lower()
            if choice == "q":
                break
            if choice in actions:
                actions[choice]()
                # listen longer after a push, to catch "effect started/stopped" status
                w.drain(2.5 if choice in "56789" or choice == "0" else 0.25)
                print("  What did the wheel do? (note it down for me)")
            else:
                print("  Unknown choice.")
    except KeyboardInterrupt:
        print()
    finally:
        print("Turning force feedback off:")
        try:
            w.stop_effect()
            w.centring(0)
            w.enable(False)
        except Exception as e:
            print("  could not send off commands:", e, "- unplug the wheel to be sure.")


if __name__ == "__main__":
    main()
