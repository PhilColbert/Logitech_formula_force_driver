"""
WingMan Formula Force (USB 046D:C291) - guided read-only test.

Walks you through each control one at a time, records which bytes change,
then prints a summary and saves it to wingman_results.txt.
Sends nothing to the wheel (no force feedback yet).

Requirements (Windows 11):
  1. The wheel set to the WinUSB driver with Zadig.
  2. Python 3, then:  python -m pip install pyusb libusb-package
Run:  python wingman_test.py

Packet layout (from the Linux 'iforce' driver, being confirmed by this test):
  byte 0      = packet type (0x03 = wheel position, 0x02 = status - ignored)
  bytes 1-2   = steering, signed 16-bit little-endian
  byte 3      = accelerator (inverted: 255 = released)
  byte 4      = brake       (inverted: 255 = released)
  byte 5+     = buttons / hat
"""
import sys
import time
import usb.core
import usb.util
import libusb_package

VID, PID = 0x046D, 0xC291
CAPTURE_SECONDS = 5

STEPS = [
    ("baseline",    "Let go of everything - hands off the wheel, feet off the pedals."),
    ("wheel",       "Turn the wheel slowly FULL LEFT, then FULL RIGHT, then back to the centre."),
    ("accelerator", "Press the ACCELERATOR slowly all the way down, then let it up."),
    ("brake",       "Press the BRAKE slowly all the way down, then let it up."),
    ("top left",    "Press and HOLD the TOP LEFT button."),
    ("top right",   "Press and HOLD the TOP RIGHT button."),
    ("bottom left", "Press and HOLD the BOTTOM LEFT button."),
    ("bottom right","Press and HOLD the BOTTOM RIGHT button."),
    ("left paddle", "Pull and HOLD the LEFT paddle."),
    ("right paddle","Pull and HOLD the RIGHT paddle."),
]


def open_wheel():
    dev = libusb_package.find(idVendor=VID, idProduct=PID)
    if dev is None:
        sys.exit("Wheel not found. Is it plugged in and set to WinUSB in Zadig?")
    dev.set_configuration()
    intf = dev.get_active_configuration()[(0, 0)]
    ep = usb.util.find_descriptor(
        intf,
        custom_match=lambda e: usb.util.endpoint_direction(e.bEndpointAddress) == usb.util.ENDPOINT_IN,
    )
    if ep is None:
        sys.exit("No input endpoint found - please send me this message.")
    return dev, ep


def capture(dev, ep, seconds, others=None):
    """Return every wheel-position (0x03) packet seen in the time window.
    If 'others' is a list, every other packet is appended to it as well."""
    packets = []
    end = time.time() + seconds
    while time.time() < end:
        remaining = end - time.time()
        print(f"\r  recording... {remaining:4.1f}s ", end="", flush=True)
        try:
            data = bytes(dev.read(ep.bEndpointAddress, ep.wMaxPacketSize, timeout=100))
        except usb.core.USBTimeoutError:
            continue
        if data and data[0] == 0x03:
            packets.append(data)
        elif data and others is not None:
            others.append(data)
    print("\r  done.               ")
    return packets


def steer(p):
    return int.from_bytes(p[1:3], "little", signed=True)


def main():
    dev, ep = open_wheel()
    print(f"Wheel found (endpoint 0x{ep.bEndpointAddress:02X}).")
    print(f"Each step records for {CAPTURE_SECONDS} seconds after you press Enter.\n")

    # "python wingman_test.py paddles" runs only the baseline and paddle steps
    steps = STEPS
    if len(sys.argv) > 1 and sys.argv[1].lower() == "paddles":
        steps = [s for s in STEPS if s[0] in ("baseline", "left paddle", "right paddle")]

    results = {}
    other_pkts = {}
    for name, instruction in steps:
        print(f"--- {name.upper()} ---")
        print(f"  {instruction}")
        input("  Get ready, then press Enter to start recording... ")
        other_pkts[name] = []
        results[name] = capture(dev, ep, CAPTURE_SECONDS, other_pkts[name])

    lines = []
    base = results["baseline"]
    if not base:
        lines.append("WARNING: no wheel packets during baseline - the wheel only reports on change.")
        lines.append("Using all-default baseline (pedals 255, buttons 0).")
        base_pkt = bytes([0x03, 0, 0, 0xFF, 0xFF, 0, 0, 0])
    else:
        base_pkt = base[-1]
    lines.append(f"baseline packet: {base_pkt.hex(' ')}")

    # other packet types (e.g. 0x02 status): show distinct contents per step,
    # ignoring the counter in byte 2 of 0x02 packets
    lines.append("\nOther packet types (distinct contents, 0x02 counter byte ignored):")
    for name, _ in steps:
        distinct = set()
        for p in other_pkts.get(name, []):
            if p[0] == 0x02 and len(p) > 2:
                p = p[:2] + b"\x00" + p[3:]
            distinct.add(p.hex(" "))
        lines.append(f"  [{name}] " + (", ".join(sorted(distinct)) if distinct else "none"))

    for name, _ in steps[1:]:
        pkts = results[name]
        lines.append(f"\n[{name}]  {len(pkts)} packets")
        if not pkts:
            lines.append("  NOTHING RECEIVED - control may not be working or not connected.")
            continue
        if name == "wheel":
            vals = [steer(p) for p in pkts]
            lines.append(f"  steering min={min(vals)}  max={max(vals)}")
        # which byte positions changed vs baseline, and their range
        n = min(len(base_pkt), min(len(p) for p in pkts))
        for i in range(1, n):
            seen = sorted({p[i] for p in pkts})
            if seen != [base_pkt[i]]:
                bits = 0
                for p in pkts:
                    bits |= p[i] ^ base_pkt[i]
                lines.append(
                    f"  byte {i}: baseline {base_pkt[i]:3d}  min {min(seen):3d}  max {max(seen):3d}"
                    f"  bits changed 0x{bits:02X}"
                )
        lines.append(f"  first: {pkts[0].hex(' ')}   last: {pkts[-1].hex(' ')}")

    report = "\n".join(lines)
    print("\n================ RESULTS ================")
    print(report)
    with open("wingman_results.txt", "w") as f:
        f.write(report + "\n")
    print("\nSaved to wingman_results.txt - please send me that file or paste the results.")


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\nStopped.")
