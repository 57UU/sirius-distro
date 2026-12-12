# SPDX-License-Identifier: GPL-2.0-only
"""Native Sirius BPS batch interface. No files containing pixels are created."""

import ctypes as ct
import errno
import fcntl
import resource
import struct
import time

BPS_PROCESS = 0x40205301
BATCH = struct.Struct("=IIIIQQ")


def stride(width):
    return (width * 5 // 4 + 63) & ~63


def submit_copy(raw, width, height, count):
    if len(raw) != stride(width) * height * count:
        raise ValueError("RAW10 buffer size")
    output = bytearray(width * height * 3 * count)
    a = ct.c_ubyte.from_buffer(raw)
    b = ct.c_ubyte.from_buffer(output)
    req = BATCH.pack(width, height, count, 0, ct.addressof(a), ct.addressof(b))
    with open("/dev/sirius-bps", "rb+", buffering=0) as dev:
        start = time.monotonic_ns()
        fcntl.ioctl(dev, BPS_PROCESS, req)
        usec = (time.monotonic_ns() - start) // 1000
    return output, usec


def process(raw, width, height, count):
    output, usec = submit_copy(raw, width, height, count)
    # Low 6 bits of each little-endian P010 sample must be zero. Also
    # detects any whole words left unwritten (driver prefill is 0xa5).
    if output[::2].translate(None, b"\x00\x40\x80\xc0"):
        raise RuntimeError("P010 contains unwritten or malformed samples")
    print(
        f"RAW10 -> P010  {width}x{height} x {count}  bytes={len(output)}  "
        f"ioctl_ms={usec / 1000:.1f}"
    )
    return memoryview(output).cast("H")


def test():
    width, height, n = 640, 480, 8
    with open("/dev/sirius-bps", "rb+", buffering=0) as dev:
        for fields in [
            (0, height, 1, 0),
            (width, height, 0, 0),
            (width, height, n + 1, 0),
            (4032, 3024, 2, 0),
            (width, height, 1, 1),
        ]:
            try:
                fcntl.ioctl(dev, BPS_PROCESS, BATCH.pack(*fields, 0, 0))
            except OSError as exc:
                if exc.errno != errno.EINVAL:
                    raise
            else:
                raise RuntimeError("invalid geometry accepted")
    raw = bytearray()
    for i in range(n):
        v = 16 + 28 * i
        line = bytes((v, v, v, v, (i % 4) * 0x55)) * (width // 4)
        raw.extend(line.ljust(stride(width), b"\x00") * height)
    out = process(raw, width, height, n)
    area = width * height
    for i in range(n):
        pos = i * area * 3 // 2
        y = out[pos : pos + area]
        uv = out[pos + area : pos + area * 3 // 2]
        if y.tobytes() != struct.pack("<H", ((16 + 28 * i) * 4 + i % 4) << 6) * area:
            raise RuntimeError(f"frame {i} luma mismatch")
        if uv.tobytes() != b"\x00\x80" * (area // 2):
            raise RuntimeError(f"frame {i} chroma mismatch")
    print("Batch order, all luma/chroma samples and 5 invalid requests passed")


if __name__ == "__main__":
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    test()
