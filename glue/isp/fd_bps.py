# SPDX-License-Identifier: GPL-2.0-only
"""Synchronous, two-process RAW10 -> P010 demonstration on Sirius."""

import array
import errno
import fcntl
import mmap
import os
import resource
import socket
import struct
import sys
import time
import traceback
from contextlib import ExitStack, contextmanager
from statistics import median

from bps import stride, submit_copy

HEAP_ALLOC = 0xC0184800
DMA_SYNC = 0x40086200
BPS_DMABUF = 0x40305302
MAX_FDS = 4
REQUEST = struct.Struct("=IIII4i4i")
PACKET = struct.Struct("=4sIIIII")
# The kernel ABI fixes both the Bayer phase and batch limit per geometry.
MODES = {
    (640, 480): (b"pBAA", 4),
    (2016, 1512): (b"pBAA", 4),
    (4032, 3024): (b"pBAA", 1),
    (2592, 1944): (b"pgAA", 1),
    (2592, 1940): (b"pgAA", 1),
    (5184, 3880): (b"pgAA", 1),
}


def allocate(stack, length):
    req = bytearray(struct.pack("=QIIQ", length, 0, os.O_RDWR | os.O_CLOEXEC, 0))
    with open("/dev/dma_heap/system", "rb", buffering=0) as heap:
        fcntl.ioctl(heap, HEAP_ALLOC, req)
    fd = struct.unpack_from("=I", req, 8)[0]
    stack.callback(os.close, fd)
    return fd


@contextmanager
def cpu_access(fd, length, write=False, readwrite=False):
    # Only used to generate fixtures or verify the result after device use.
    flags = 3 if readwrite else 2 if write else 1
    prot = mmap.PROT_READ | (mmap.PROT_WRITE if write or readwrite else 0)
    with mmap.mmap(fd, length, flags=mmap.MAP_SHARED, prot=prot) as buf:
        fcntl.ioctl(fd, DMA_SYNC, struct.pack("=Q", flags))
        try:
            yield buf
        finally:
            fcntl.ioctl(fd, DMA_SYNC, struct.pack("=Q", flags | 4))


def submit(width, height, pitch, raw, p010):
    if not 1 <= len(raw) == len(p010) <= MAX_FDS:
        raise ValueError("invalid buffers")
    pad = [-1] * (MAX_FDS - len(raw))
    request = REQUEST.pack(width, height, pitch, len(raw), *raw, *pad, *p010, *pad)
    with open("/dev/sirius-bps", "rb+", buffering=0) as dev:
        start = time.monotonic_ns()
        fcntl.ioctl(dev, BPS_DMABUF, request)
        return (time.monotonic_ns() - start) // 1000


def send_packet(sock, kind, width, height, pitch, fds, usec=0):
    header = PACKET.pack(kind, width, height, pitch, len(fds), usec)
    sent = sock.sendmsg(
        [header], [(socket.SOL_SOCKET, socket.SCM_RIGHTS, array.array("i", fds))]
    )
    if sent != len(header):
        raise RuntimeError("short packet")


def recv_packet(stack, sock):
    fds = array.array("i")
    data, control, flags, _ = sock.recvmsg(
        PACKET.size, socket.CMSG_SPACE(MAX_FDS * fds.itemsize), socket.MSG_CMSG_CLOEXEC
    )
    for level, kind, payload in control:
        if level == socket.SOL_SOCKET and kind == socket.SCM_RIGHTS:
            arrived = array.array("i", payload)
            for fd in arrived:
                stack.callback(os.close, fd)
            fds.extend(arrived)
    if not data:
        raise EOFError("peer closed the socket")
    if len(data) != PACKET.size or flags & (socket.MSG_TRUNC | socket.MSG_CTRUNC):
        raise ValueError("truncated packet")
    kind, width, height, pitch, n, usec = PACKET.unpack(data)
    _, limit = MODES.get((width, height), (None, 0))
    if not 1 <= n == len(fds) <= limit:
        raise ValueError("unsupported packet geometry or fd count")
    return kind, width, height, pitch, list(fds), usec


def serve(sock):
    # One private transaction. The worker is forked before the camera or
    # heap is opened, so all frame handles must cross the socket.
    with ExitStack() as stack:
        kind, width, height, pitch, raw, _ = recv_packet(stack, sock)
        if kind != MODES[width, height][0]:
            raise ValueError("unexpected Bayer order for this RAW10 mode")
        p010 = [allocate(stack, width * height * 3) for _ in raw]
        usec = submit(width, height, pitch, raw, p010)
        send_packet(sock, b"P010", width, height, 2 * width, p010, usec)


@contextmanager
def worker():
    parent, child = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
    parent.settimeout(15)
    child.settimeout(15)
    pid = os.fork()
    if pid == 0:
        parent.close()
        status = 1
        try:
            with child:
                serve(child)
            status = 0
        except EOFError:
            # Capture failed before any camera buffers were submitted.
            status = 0
        except (OSError, ValueError, RuntimeError, struct.error):
            traceback.print_exc()
        finally:
            os._exit(status)
    child.close()
    try:
        with parent:
            yield parent
    finally:
        _, status = os.waitpid(pid, 0)
    if status:
        raise RuntimeError(f"BPS worker status {status}")


def exchange(stack, sock, width, height, pitch, raw):
    start = time.monotonic_ns()
    send_packet(sock, MODES[width, height][0], width, height, pitch, raw)
    kind, w, h, row, outputs, usec = recv_packet(stack, sock)
    elapsed = (time.monotonic_ns() - start) / 1e6
    if (kind, w, h, row, len(outputs)) != (b"P010", width, height, width * 2, len(raw)):
        raise ValueError("wrong response")
    print(
        f"SCM_RIGHTS {width}x{height} stride={pitch} input_fds={len(raw)} "
        f"output_fds={len(outputs)} header_bytes={2 * PACKET.size} "
        f"ioctl_ms={usec / 1000:.3f} roundtrip_ms={elapsed:.3f}"
    )
    return outputs


def test():
    width, height, pitch = 640, 480, 832
    with worker() as sock, ExitStack() as stack:
        raw = []
        for i in range(MAX_FDS):
            fd = allocate(stack, pitch * height)
            raw.append(fd)
            line = (bytes([32 + 48 * i] * 4 + [i * 85]) * (width // 4)).ljust(
                pitch, b"\0"
            )
            with cpu_access(fd, pitch * height, write=True) as buf:
                for y in range(height):
                    buf[y * pitch : (y + 1) * pitch] = line
        out = allocate(stack, width * height * 3)
        small = allocate(stack, 4096)
        alias = os.dup(raw[0])
        stack.callback(os.close, alias)
        for bad_pitch, inputs, outputs, expected in [
            (pitch, [small], [out], errno.EMSGSIZE),
            (pitch, [raw[0]], [small], errno.EMSGSIZE),
            (pitch, [raw[0]], [alias], errno.EINVAL),
            (pitch, raw[:2], [out, out], errno.EINVAL),
            (pitch, [-1], [out], errno.EBADF),
            (pitch - 1, [raw[0]], [out], errno.EINVAL),
        ]:
            try:
                submit(width, height, bad_pitch, inputs, outputs)
            except OSError as exc:
                if exc.errno != expected:
                    raise
            else:
                raise RuntimeError("invalid request accepted")
        outputs = exchange(stack, sock, width, height, pitch, raw)
        area = width * height
        for i, fd in enumerate(outputs):
            with cpu_access(fd, area * 3) as buf, memoryview(buf).cast("H") as samples:
                target = ((32 + i * 48) * 4 + i) << 6
                if any(v != target for v in samples[:area]) or any(
                    v != 32768 for v in samples[area:]
                ):
                    raise RuntimeError("DMA-BUF pixel or order mismatch")
        print(
            "Passed all 10-bit Y/UV words, frame order and 6 invalid DMA-BUF requests"
        )


def compare_paths():
    """Alternate ioctl order on the same synthetic BGGR image and compare every byte."""
    width, height = 4032, 3024
    pitch = stride(width)
    raw_bytes, output_bytes = pitch * height, width * height * 3
    legacy, direct = [], []
    with ExitStack() as stack:
        src = allocate(stack, raw_bytes)
        dst = allocate(stack, output_bytes)
        # Vary all ten bits, both axes, color sites, and frame content.
        lines = [
            bytes(
                (x * 13 + x // 5 + y * 37) & 255 for x in range(width * 5 // 4)
            ).ljust(pitch, b"\0")
            for y in range(64)
        ]
        for trial in range(5):
            with cpu_access(src, raw_bytes, write=True) as plane:
                for y in range(height):
                    plane[pitch * y : pitch * (y + 1)] = lines[
                        (y + trial * 7) % len(lines)
                    ]
            for mode in ("copy", "dma") if trial % 2 == 0 else ("dma", "copy"):
                if mode == "copy":
                    with cpu_access(src, raw_bytes, readwrite=True) as raw:
                        output, usec = submit_copy(raw, width, height, 1)
                    legacy.append(usec)
                else:
                    direct.append(submit(width, height, pitch, [src], [dst]))
            with cpu_access(dst, output_bytes) as result, memoryview(result) as view:
                if view != output:
                    raise RuntimeError("P010 output differs between the two paths")
            print(
                f"pair={trial + 1} equal_bytes={output_bytes} copy_us={legacy[-1]} dma_us={direct[-1]}"
            )
            del output
        print(
            f"4032x3024 ioctl medians copy_ms={median(legacy) / 1000:.3f} "
            f"dma_ms={median(direct) / 1000:.3f} reduction={1 - median(direct) / median(legacy):.1%}"
        )


if __name__ == "__main__":
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    if sys.argv[1:] == ["compare"]:
        compare_paths()
    elif not sys.argv[1:]:
        test()
    else:
        raise SystemExit("Expected zero arguments or compare")
