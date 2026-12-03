"""
WingMan Formula Force - raw monitor.

Prints every message the wheel sends that is different from the last one of
its type, with changed bytes marked by ^. The wheel's regular status message
(02 .. counter ..) is shown only when something other than its counter changes.
Read-only: sends nothing to the wheel.

Close wingman_driver.py first - only one program can use the wheel at a time.
Run:  py wingman_monitor.py      (Ctrl+C to stop)
"""
import sys
import time
import usb.core
import usb.util
import libusb_package

VID, PID = 0x046D, 0xC291

dev = libusb_package.find(idVendor=VID, idProduct=PID)
if dev is None:
    sys.exit("Wheel not found. Is it plugged in, set to WinUSB, and wingman_driver.py closed?")
dev.set_configuration()
intf = dev.get_active_configuration()[(0, 0)]
ep = usb.util.find_descriptor(
    intf, custom_match=lambda e: usb.util.endpoint_direction(e.bEndpointAddress) == usb.util.ENDPOINT_IN)

print("Watching everything the wheel sends. Pull the right paddle (and anything else). Ctrl+C to stop.\n")
last = {}
start = time.time()
try:
    while True:
        try:
            d = bytes(dev.read(ep.bEndpointAddress, ep.wMaxPacketSize, timeout=500))
        except usb.core.USBTimeoutError:
            continue
        if not d:
            continue
        key = d[0]
        cmp = d
        if key == 0x02 and len(d) > 2:          # ignore the status counter byte
            cmp = d[:2] + b"\x00" + d[3:]
        prev = last.get(key)
        if prev == cmp:
            continue
        marks = ""
        if prev is not None:
            marks = " ".join("^^" if i >= len(prev) or prev[i] != b else "  " for i, b in enumerate(cmp))
        last[key] = cmp
        print(f"{time.time() - start:7.2f}s  {d.hex(' ')}")
        if marks.strip():
            print(f"{'':9}{marks}")
except KeyboardInterrupt:
    print("\nStopped.")
