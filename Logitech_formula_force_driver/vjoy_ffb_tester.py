"""
Force-feedback tester for the vJoy device - acts like a game sending forces.

Lists force-feedback devices, opens the vJoy one, and sends a constant force
left and then right, so we can see whether forces travel
game -> vJoy -> wingman_driver.py -> wheel.

Keep wingman_driver.py RUNNING in another window while this runs.
Requirements:  py -m pip install pysdl2 pysdl2-dll
Run:           py vjoy_ffb_tester.py
"""
import ctypes
import sys
import time

try:
    import sdl2
except ImportError:
    sys.exit("Missing library - run:  py -m pip install pysdl2 pysdl2-dll")

if sdl2.SDL_Init(sdl2.SDL_INIT_JOYSTICK | sdl2.SDL_INIT_HAPTIC) != 0:
    sys.exit(f"SDL could not start: {sdl2.SDL_GetError().decode(errors='replace')}")

n = sdl2.SDL_NumHaptics()
print(f"Force-feedback devices found: {n}")
names = []
for i in range(n):
    name = (sdl2.SDL_HapticName(i) or b"?").decode(errors="replace")
    names.append(name)
    print(f"  {i}: {name}")
if n == 0:
    sys.exit("No force-feedback devices. Is 'Enable Effects' ticked for vJoy device 1 in Configure vJoy?")

index = next((i for i, nm in enumerate(names) if "vjoy" in nm.lower()), None)
if index is None:
    index = int(input("No device named vJoy - type the number to use: "))
print(f"\nUsing device {index}: {names[index]}")

h = sdl2.SDL_HapticOpen(index)
if not h:
    sys.exit(f"Could not open it: {sdl2.SDL_GetError().decode(errors='replace')}")

caps = sdl2.SDL_HapticQuery(h)
print("Supports constant force:", bool(caps & sdl2.SDL_HAPTIC_CONSTANT))
if caps & sdl2.SDL_HAPTIC_GAIN:
    sdl2.SDL_HapticSetGain(h, 100)


def push(direction_x, label):
    eff = sdl2.SDL_HapticEffect()
    eff.type = sdl2.SDL_HAPTIC_CONSTANT
    eff.constant.type = sdl2.SDL_HAPTIC_CONSTANT
    eff.constant.direction.type = sdl2.SDL_HAPTIC_CARTESIAN
    eff.constant.direction.dir[0] = direction_x
    eff.constant.length = 2000           # ms
    eff.constant.level = 20000           # of 32767
    eid = sdl2.SDL_HapticNewEffect(h, ctypes.byref(eff))
    if eid < 0:
        print(f"  {label}: could not create effect: {sdl2.SDL_GetError().decode(errors='replace')}")
        return
    input(f"\nHold the wheel, press Enter to send a force ({label})...")
    if sdl2.SDL_HapticRunEffect(h, eid, 1) != 0:
        print(f"  could not play: {sdl2.SDL_GetError().decode(errors='replace')}")
    time.sleep(2.5)
    sdl2.SDL_HapticDestroyEffect(h, eid)
    print("  sent. Did the wheel move?")


push(1, "direction +1")
push(-1, "direction -1")

sdl2.SDL_HapticClose(h)
sdl2.SDL_Quit()
print("\nDone. Now send me wingman_ffb_log.txt (from the folder wingman_driver.py runs in).")
