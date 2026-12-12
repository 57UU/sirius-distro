# SPDX-License-Identifier: GPL-2.0-only
"""Sirius CAMSS RAW10 stream checks and DMA-BUF capture to BPS."""

import ctypes as ct
import errno
import fcntl
import mmap
import os
import resource
import select
import struct
import sys
from contextlib import ExitStack
from itertools import pairwise
from pathlib import Path

from bps import process, stride
from fd_bps import MODES, cpu_access, exchange, worker


def ioctl(fd, api, num, data, direction=3):
    fcntl.ioctl(fd, direction << 30 | len(data) << 16 | ord(api) << 8 | num, data)
    return data


def record(size, fmt, *fields):
    data = bytearray(size)
    struct.pack_into(fmt, data, 0, *fields)
    return data


def node(name):
    return stack.enter_context(open("/dev/" + name, "r+b", buffering=0))


def topology():
    nodes = {}
    links = {}
    n = 0
    while True:
        try:
            ent = ioctl(media, "|", 1, record(256, "I", n | (1 << 31)))
        except OSError as exc:
            if exc.errno == errno.EINVAL:
                break
            raise
        n, label = struct.unpack_from("I32s", ent)
        name = label.split(b"\0")[0].decode()
        nodes[name] = n
        _pad_count, link_count = struct.unpack_from("HH", ent, 52)
        table = ct.create_string_buffer(52 * link_count)
        ioctl(media, "|", 2, record(40, "I4xQQ", n, 0, ct.addressof(table)))
        for off in range(0, len(table), 52):
            link = bytearray(table[off : off + 52])
            src, sp, dst, dp, _flags = struct.unpack_from("IH14xIH14xI", link)
            links[src, sp, dst, dp] = link
    return nodes, links


def getpad(fd, pad):
    return ioctl(fd, "V", 4, record(88, "II", 1, pad))


def describe(fmt):
    w, h, code, field = struct.unpack_from("IIII", fmt, 8)
    return w, h, hex(code), field


def check():
    if b"xiaomi-sirius" not in Path("/sys/firmware/devicetree/base/model").read_bytes():
        raise RuntimeError("Unexpected board")
    if struct.calcsize("P") != 8:
        raise RuntimeError("Expected arm64")
    for status in Path("/sys/class/drm").glob("card*-DSI-1/dpms"):
        print("DPMS", status.read_text().strip())


def compare(raw, out, pitch, f, base=0, offset=0):
    e = n = chroma = 0
    for y in range(4, height - 4, 16):
        for x in range(4, width - 4, 16):
            # Estimate Y from a single 2x2 Bayer cell. Hardware interpolation
            # legitimately differs at edges and in noisy regions.
            p = base + y * pitch + x * 5 // 4
            # GRBG is BGGR with the two rows exchanged.
            top, bottom = (p + pitch, p) if grbg else (p, p + pitch)
            b = raw[top] * 4 + (raw[top + 4] & 3)
            g0 = raw[top + 1] * 4 + ((raw[top + 4] >> 2) & 3)
            g1 = raw[bottom] * 4 + (raw[bottom + 4] & 3)
            r = raw[bottom + 1] * 4 + ((raw[bottom + 4] >> 2) & 3)
            estimate = (601 * (g0 + g1) + 234 * b + 612 * r + 1024) // 2048
            i = offset + y * width + x
            luma = (out[i] + out[i + 1] + out[i + width] + out[i + width + 1]) // 256
            uv = offset + area + (y // 2) * width + x
            chroma += out[uv] != 32768 or out[uv + 1] != 32768
            e += abs(estimate - luma)
            n += 1
    print(
        f"frame {f + 1} valid_words={area * 3 // 2} sampled_cells={n} "
        f"mean_abs_Y_error={e / n:.2f}/1023 nonneutral_UV={chroma}"
    )
    if e > n * 48:
        raise RuntimeError("Luma differs from the corresponding Bayer cells")


def exchange_and_check(stack, sock, raw_fds, src_pitch):
    outputs = exchange(stack, sock, width, height, src_pitch, raw_fds)
    # Only the verifier touches pixel memory, after the worker has completed.
    for f, (src, dst) in enumerate(zip(raw_fds, outputs, strict=True)):
        with (
            cpu_access(src, src_pitch * height) as source,
            cpu_access(dst, area * 3) as output,
            memoryview(output).cast("H") as samples,
        ):
            if any(v & 63 for v in samples):
                raise RuntimeError("invalid P010 padding")
            compare(source, samples, src_pitch, f)


resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
# Sensor, CSIPHY and native CAMSS size. Preserve the original IMX363
# command names for both DMA-BUF and staging capture.
camera_modes = {
    "main": ("imx363", 0, 4032, 3024),
    "main-binned": ("imx363", 0, 2016, 1512),
    "aux": ("s5k5e8yx", 1, 2592, 1944),
    "front": ("s5k2t7sp", 2, 5184, 3880),
    "front-binned": ("s5k2t7sp", 2, 2592, 1940),
}
mode = sys.argv[1] if len(sys.argv) == 2 else ""
kind, _, camera = mode.partition("-")
if mode in ("live", "live-full", "dma-full"):
    camera = "main"
elif mode in ("live-binned", "dma-binned"):
    camera = "main-binned"
elif kind not in ("raw", "dma") or camera not in camera_modes:
    raise SystemExit("Expected a RAW, live or DMA camera mode")
model, phy_id, width, height = camera_modes[camera]
expected = (width, height)
if mode == "live":
    width, height = 640, 480
bayer, count = MODES[width, height]
grbg = bayer == b"pgAA"
metadata_only = kind == "raw"
if metadata_only:
    count = 60
pitch = stride(width)
area = width * height
direct = kind == "dma"
raw = None if direct or metadata_only else bytearray(pitch * height * count)
with ExitStack() as stack:
    check()
    sock = stack.enter_context(worker()) if direct else None
    camss = Path("/sys/bus/platform/devices/acb3000.isp")
    media_nodes = list(camss.glob("media[0-9]*"))
    if len(media_nodes) != 1:
        raise RuntimeError("Expected one CAMSS media controller")
    media = node(media_nodes[0].name)
    ids, links = topology()
    dev = {
        f.read_text().strip(): f.parent.name
        for f in Path("/sys/class/video4linux").glob("*/name")
    }
    matches = [n for n in dev if n.startswith(model + " ") and n in ids]
    if len(matches) != 1:
        raise RuntimeError(f"Expected one {model} sensor on CAMSS")
    path = [matches[0], f"msm_csiphy{phy_id}", "msm_csid0", "msm_vfe0_rdi0", "msm_vfe0_video0"]
    edges = [(ids[s], int(i > 0), ids[d], 0) for i, (s, d) in enumerate(pairwise(path))]
    pads = [node(dev[n]) for n in path[:-1]]
    sensor, phy, csid, vfe = pads

    def restore(fd, api, num, data):
        ioctl(fd, api, num, bytearray(data))

    def set_link(edge, enable):
        old = links[edge]
        if bool(old[40] & 1) == enable:
            return
        link = old.copy()
        link[40] ^= 1
        ioctl(media, "|", 3, link)
        stack.callback(restore, media, "|", 3, old)

    # libcamera leaves its route configured after closing all descriptors.
    # The wrapper checks for outstanding CAMSS users. Only switch the idle
    # CSID0 input, and restore it after closing our video node.
    inputs = {(ids[f"msm_csiphy{i}"], 1, ids["msm_csid0"], 0) for i in range(3)}
    for edge, link in links.items():
        if link[40] & 1 and not link[40] & 2 and edge not in edges:
            if edge not in inputs:
                raise RuntimeError("Another camera route is configured")
            set_link(edge, False)
    video = node(dev[path[-1]])

    def release():
        ioctl(video, "V", 8, record(20, "III", 0, 9, 1))

    def buf_op(num, index=0, src_pitch=0):
        plane = ct.create_string_buffer(64)
        b = record(88, "II52xIQI", index, 9, 1, ct.addressof(plane), 1)
        ioctl(video, "V", num, b)
        if num == 17 and (direct or metadata_only):
            used = struct.unpack_from("I", plane)[0]
            data_offset = struct.unpack_from("I", plane, 16)[0]
            if data_offset != 0 or used < height * src_pitch:
                raise RuntimeError("Incomplete or offset CAMSS plane")
        return b

    def capture():
        if not metadata_only and model == "imx363":
            # BPS expects BGGR. libcamera can leave IMX363 in native RGGB.
            for cid in (0x980914, 0x980915):  # hflip, vflip
                old = ioctl(sensor, "V", 27, record(8, "I", cid))
                if not struct.unpack_from("i", old, 4)[0]:
                    ioctl(sensor, "V", 28, record(8, "Ii", cid, 1))
                    stack.callback(restore, sensor, "V", 28, old)
        sensorfmt = getpad(sensor, 0)
        if describe(sensorfmt)[:2] != expected:
            for cid in (0x980911, 0x9E0901):  # exposure, vblank
                stack.callback(
                    restore,
                    sensor,
                    "V",
                    28,
                    ioctl(sensor, "V", 27, record(8, "I", cid)),
                )
            stack.callback(restore, sensor, "V", 5, sensorfmt)
            sensorfmt = sensorfmt.copy()
            struct.pack_into("II", sensorfmt, 8, *expected)
            ioctl(sensor, "V", 5, sensorfmt)
        w, h, code, field = struct.unpack_from("IIII", sensorfmt, 8)
        fourcc = {0x3007: b"pBAA", 0x300F: b"pRAA", 0x300E: b"pGAA", 0x300A: b"pgAA"}[
            code
        ]
        # RAW statistics also work with a flipped main-camera mosaic.
        allow_flip = metadata_only and model == "imx363"
        if (w, h) != expected or (fourcc != bayer and not allow_flip):
            raise RuntimeError(f"Unexpected {model} mode")
        for edge in edges:
            set_link(edge, True)
        for fd in [phy, csid, vfe]:
            old = getpad(fd, 0)
            if describe(old) != describe(getpad(fd, 1)):
                raise RuntimeError("pad formats already changed")
            stack.callback(restore, fd, "V", 5, old)
            ioctl(fd, "V", 5, sensorfmt.copy())
            for pad in (0, 1):
                fmt = getpad(fd, pad)
                if fmt[8:24] != sensorfmt[8:24]:
                    raise RuntimeError(("unexpected pad format", describe(fmt)))
        old = ioctl(video, "V", 4, record(208, "I", 9))
        stack.callback(restore, video, "V", 5, old)
        fmt = ioctl(video, "V", 5, record(208, "I4xII4sI", 9, w, h, fourcc, field))
        print("configured video", struct.unpack_from("II4s", fmt, 8))
        if fmt[16:20] != fourcc:
            raise RuntimeError("unexpected video format")
        os.set_blocking(video.fileno(), False)
        req = ioctl(video, "V", 8, record(20, "III", count + 4 if direct else 5, 9, 1))
        stack.callback(release)
        src_pitch = struct.unpack_from("I", fmt, 32)[0]
        if struct.unpack_from("II", fmt, 8) != (w, h) or src_pitch < w * 5 // 4:
            raise RuntimeError("Unexpected stride or sensor size")
        print("CAMSS RAW stride", src_pitch)
        raw_fds = []
        buffers = []
        for i in range(struct.unpack_from("I", req)[0]):
            pl = ct.create_string_buffer(64)
            ioctl(video, "V", 9, record(88, "II52xIQI", i, 9, 1, ct.addressof(pl), 1))
            length, offset = struct.unpack_from("II", pl, 4)
            if length < h * src_pitch:
                raise RuntimeError("short plane")
            if raw is not None:
                buffers.append(
                    stack.enter_context(
                        mmap.mmap(
                            video.fileno(),
                            length,
                            flags=mmap.MAP_SHARED,
                            prot=mmap.PROT_READ,
                            offset=offset,
                        )
                    )
                )
            buf_op(15, i)
        ioctl(video, "V", 18, record(4, "I", 9), 1)
        try:
            if metadata_only:
                check_stream(src_pitch)
                return
            start = ((h - height) // 2) * src_pitch + (w - width) // 8 * 5
            line = width * 5 // 4
            for f in range(4 + count):
                if not select.select([video], [], [], 1)[0]:
                    raise RuntimeError(f"{model} timeout")
                b = buf_op(17, src_pitch=src_pitch)
                idx = struct.unpack_from("I", b)[0]
                if struct.unpack_from("I", b, 12)[0] & 64:
                    raise RuntimeError("bad frame")
                if f >= 4 and direct:
                    # Hold this dequeued buffer. Do not let the VFE overwrite it.
                    exp = ioctl(
                        video,
                        "V",
                        16,
                        record(64, "IIII", 9, idx, 0, os.O_RDONLY | os.O_CLOEXEC),
                    )
                    fd = struct.unpack_from("i", exp, 16)[0]
                    stack.callback(os.close, fd)
                    raw_fds.append(fd)
                    continue
                if f >= 4:
                    for y in range(height):
                        src = start + y * src_pitch
                        dst = ((f - 4) * height + y) * pitch
                        raw[dst : dst + line] = buffers[idx][src : src + line]
                buf_op(15, idx)

        finally:
            ioctl(video, "V", 19, record(4, "I", 9), 1)
        if direct:
            print("STREAMOFF, exported", len(raw_fds), "CAMSS DMA-BUFs")
            exchange_and_check(stack, sock, raw_fds, src_pitch)

    def check_stream(src_pitch):
        timestamps = []
        for i in range(count):
            if not select.select([video], [], [], 2)[0]:
                raise RuntimeError(f"{model} timeout after {i} frames")
            b = buf_op(17, src_pitch=src_pitch)
            index, _, _, flags = struct.unpack_from("IIII", b)
            sec, usec = struct.unpack_from("ll", b, 24)
            seq = struct.unpack_from("I", b, 56)[0]
            if i == 0:
                first_seq = seq
            if flags & 64 or seq != first_seq + i:
                raise RuntimeError(f"{model} dropped or invalid frame at sequence {seq}")
            timestamps.append(sec * 1000000 + usec)
            buf_op(15, index)
        intervals = [b - a for a, b in pairwise(timestamps)]
        if min(intervals) <= 0:
            raise RuntimeError("Non-monotonic frame timestamps")
        fps = len(intervals) * 1000000 / sum(intervals)
        print(
            f"{model} {width}x{height} frames={count} fps={fps:.3f} "
            f"max_interval_ms={max(intervals) / 1000:.3f}"
        )

    capture()

print("Sensor stopped, graph restored")
if raw is not None:
    out = process(raw, width, height, count)
    for f in range(count):
        compare(raw, out, pitch, f, f * pitch * height, f * area * 3 // 2)
