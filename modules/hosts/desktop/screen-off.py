"""Switch every output of the graphics card off until a key or mouse button is pressed.

Holds DRM master meanwhile: the kernel's console switches its outputs back on, without being
unblanked, when the last program using the card closes it and when a monitor reconnects.
"""

import ctypes
import fcntl
import glob
import os
import select
import struct


def iowr(number, size):
    return 3 << 30 | size << 16 | ord("d") << 8 | number


SET_MASTER = ord("d") << 8 | 0x1E
GET_RESOURCES = iowr(0xA0, 64)
SET_CRTC = iowr(0xA2, 104)
EVENT = struct.Struct("qqHHi")
EV_KEY = 1
MAX_IDS = 32


def outputs_off(card):
    fcntl.ioctl(card, SET_MASTER)
    lists = [(ctypes.c_uint32 * MAX_IDS)() for _ in range(4)]
    fbs, crtcs, connectors, encoders = map(ctypes.addressof, lists)
    pointers = fbs, crtcs, connectors, encoders
    resources = bytearray(struct.pack("4Q8I", *pointers, *[MAX_IDS] * 4, 0, 0, 0, 0))
    fcntl.ioctl(card, GET_RESOURCES, resources)
    crtc_count = struct.unpack("4Q8I", resources)[5]
    for crtc in lists[1][:crtc_count]:
        fcntl.ioctl(card, SET_CRTC, bytearray(struct.pack("Q7I68x", 0, 0, crtc, 0, 0, 0, 0, 0)))


def wait_for_press():
    devices = {}
    while True:
        # A keyboard can be plugged in, or come back under a new name, while the screens are off.
        for path in set(glob.glob("/dev/input/event*")) - set(devices.values()):
            try:
                devices[os.open(path, os.O_RDONLY | os.O_NONBLOCK)] = path
            except OSError:
                pass
        for device in select.select(list(devices), [], [], 2)[0]:
            try:
                data = os.read(device, EVENT.size * 64)
            except OSError:
                del devices[device]
                os.close(device)
                continue
            for *_, kind, _, value in EVENT.iter_unpack(data):
                if kind == EV_KEY and value == 1:
                    return


cards = [os.open(path, os.O_RDWR) for path in glob.glob("/dev/dri/card*")]
for card in cards:
    outputs_off(card)
wait_for_press()
