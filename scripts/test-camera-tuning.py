#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Exercise the native ISP with synthetic profiles and RAW10 data on a host."""

import ctypes as ct
import math
import os
import shutil
import struct
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FORK = ROOT / "src/libcamera"
SCRATCH = ROOT / "workspace/build/tmp"


def fixture():
    """Minimal ParameterParser container. No proprietary data required."""
    entries = bytearray()
    data = bytearray()

    def add(name, blob):
        index = len(entries) // 64 + 1
        entries.extend(struct.pack("<I32s8xI8xII", index, name.encode(), 0, len(data), len(blob)))
        data.extend(blob)
        return index

    def link(name, size, child, count=1):
        return add(name, struct.pack(f"<{size - 8}xII", count, child))

    def tree(module, payload):
        key = "mod_" + module.split("_")[0] + "_"
        cct = add(key + "cct_data", struct.pack("<ff", 2000, 6500) + payload)
        count = 2 if module == "cc13_ipe" else 1
        aec = add(key + "aec_data", struct.pack("<4fII", 0, 100, 1, 2, 1, cct) * count)
        led = link(key + "led_idx_data", 12, aec, count)
        hdr = link(key + "hdr_aec_data", 24, led)
        drc = link(key.replace("linearization", "line-ization") + "drc_gain_data", 16, hdr)
        if module == "lsc34_bps":
            lens = link(key + "lens_position_data", 16, drc)
            golden = add(key + "golden_cct_data", struct.pack("<8x884f", *([512] * 884)))
            add(module, struct.pack("<56x4I", 1, lens, 1, golden))
        else:
            link(module, 64 if module == "cc13_ipe" else 60, drc)

    knees = list(range(0, 16000, 2000))
    tree("linearization34_bps", struct.pack("<17f", *knees, 0, *knees) * 4)
    tree("bls12_bps", struct.pack("<f16x", 1024))
    tree("lsc34_bps", struct.pack("<884f", *([1] * 884)))
    tree("cc13_ipe", struct.pack("<9f12x", 1, 0, 0, 0, 1, 0, 0, 0, 1))
    gamma = struct.pack("<257f", *(min(1023, i * 4) for i in range(257)))
    channels = add("mod_gamma15_channel_data", b"".join(struct.pack("<I", i) + gamma for i in range(3)))
    tree("gamma15_ipe", struct.pack("<II", 3, channels))
    add("sensorCalV1", struct.pack("<52xff112x", 0.5, 0.5))
    add("initDataV1", struct.pack("<24x4f4x", 2, 1, 2, 5000))
    add("refPtV1", struct.pack("<24x20f40x", *([0.5, 0.75, 0.75, 0.5] * 5)))
    zones = add("luxLumaTargetZone", struct.pack("<3f", 0, 1000, 45))
    add("Metering", struct.pack("<56x256f1056xII312x", *([1] * 256), 1, zones))
    exposure = [(1, 40000, 0), (2, 10000000, 240), (16, 40000000, 340)]
    points = add("expKneeEntries", b"".join(struct.pack("<fI8xf", *k) for k in exposure))
    tables = add("expTables", struct.pack("<4xII4x", len(exposure), points))
    add("Arbitration", struct.pack("<12xII64x", 1, tables))
    header = bytearray(196)
    header[:20] = b"QTI Chromatix Header"
    struct.pack_into("<8I", header, 152, 160, 3, 0, 196, len(entries), 1, 196 + len(entries), len(data))
    return header + entries + data


def u16(values):
    return (ct.c_uint16 * len(values))(*values)


@unittest.skipUnless(shutil.which("c++"), "requires a C++20 compiler")
class ProfileTests(unittest.TestCase):
    def test_continuous_autofocus(self):
        SCRATCH.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=SCRATCH) as name:
            d = Path(name)
            src = FORK / "src/libcamera/pipeline/simple/sirius"
            subprocess.run([
                "c++", "-std=c++20", "-Wall", "-Wextra", "-Werror", "-I", src,
                FORK / "test/sirius_af.cpp", src / "autofocus.cpp", "-o", d / "test",
            ], env=dict(os.environ, TMPDIR=name), check=True)
            subprocess.run([d / "test"], cwd=d, check=True)

    def test_native_ipa(self):
        SCRATCH.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=SCRATCH) as name:
            d = Path(name)
            src = FORK / "src/ipa/simple/sirius"
            subprocess.run([
                "c++", "-std=c++20", "-Wall", "-Wextra", "-Werror", "-I", src,
                FORK / "test/sirius.cpp", src / "chromatix.cpp", src / "meter.cpp", "-o", d / "test",
            ], env=dict(os.environ, TMPDIR=name), check=True)
            data = fixture()
            for model in ("ofilm_imx363", "ofilm_imx363_ii", "ofilm_s5k5e8yx", "sunny_s5k2t7sp"):
                (d / f"com.qti.tuned.{model}.bin").write_bytes(data)
            (d / "sirius-rear0").mkdir()
            eeprom = bytearray(0x87)
            eeprom[9] = 0x23
            eeprom[24:32] = b"private!"
            struct.pack_into(">3H", eeprom, 0x5A, 576, 512, 1024)
            eeprom.extend(struct.pack(">4H", 512, 512, 512, 640) * 221)
            (d / "sirius-rear0/nvmem").write_bytes(eeprom)
            invalid = d / "invalid"
            invalid.mkdir()
            (invalid / "short").write_bytes(data[:-1])
            for pos, value in [(0, 0), (160, 3), (168, 127), (196 + 56, 2**32 - 1), (260, 1)]:
                bad = data.copy()
                struct.pack_into("<I", bad, pos, value)
                (invalid / str(pos)).write_bytes(bad)
            subprocess.run([d / "test", d], cwd=d, check=True)


@unittest.skipUnless(shutil.which("cc"), "requires a host compiler")
class NativeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        scratch = ROOT / "workspace/build/tmp"
        scratch.mkdir(parents=True, exist_ok=True)
        tmp = tempfile.TemporaryDirectory(dir=scratch)
        cls.addClassCleanup(tmp.cleanup)
        so = Path(tmp.name) / "tuning.so"
        subprocess.run(
            [
                "cc",
                "-std=c11",
                "-O2",
                "-Wall",
                "-Wextra",
                "-Werror",
                "-ffreestanding",
                "-shared",
                "-fPIC",
                "-nostdlib",
                "-Wl,-z,defs",
                FORK / "src/libcamera/pipeline/simple/sirius/pixels.c",
                "-o",
                so,
            ],
            env=dict(os.environ, TMPDIR=tmp.name),
            check=True,
        )
        cls.lib = ct.CDLL(str(so))

    def test_motion_and_mesh(self):
        def tile(v):
            return bytes([v, v, v, v, 0]) * 16 + bytes(16)

        src = [ct.create_string_buffer(tile(v) * 48) for v in (24, 25, 27)]
        output = ct.create_string_buffer(96 * 48)
        lut = u16([i * 16 for i in range(1024)] * 4)
        mesh = u16([1024] * 221 + [2048] * 221 + [3072] * 221 + [4096] * 221)
        self.lib.correct_raw(*src, output, 64, 48, 96, lut, mesh, 10)
        self.assertEqual(output.raw[:5], bytes([25, 50, 25, 50, 0x99]))
        self.assertEqual(output.raw[96:101], bytes([75, 101, 75, 101, 0x33]))
        self.lib.correct_raw(*src, output, 64, 48, 96, lut, mesh, 2)
        self.assertEqual(output.raw[:5], bytes([25, 50, 25, 50, 0]))
        self.assertEqual(output.raw[-16:], bytes(16))

    def test_gamma_neutral_ramp(self):
        image = u16([v << 6 for v in range(1024)] + [512 << 6] * 512)
        curve = u16([round(1023 * math.sqrt(v / 1023)) for v in range(1024)])
        self.lib.gamma_p010(image, 32, 32, curve)
        self.assertEqual(list(image[:1024]), [v << 6 for v in curve])
        self.assertEqual(list(image[1024:]), [512 << 6] * 512)

    def test_photo_rgb(self):
        # Red and blue BT.601 full-range patches, each two pixels wide.
        image = u16([v << 6 for v in [306, 306, 117, 117] * 2 + [339, 1023, 1023, 429]])
        dst = ct.create_string_buffer(36)
        self.lib.p010_to_rgb(image, 4, 2, dst, 4, 2, 18, 4, 1, 0)
        red, blue = bytes([255, 0, 0, 255]), bytes([0, 0, 255, 255])
        self.assertEqual(dst.raw, (red * 2 + blue * 2 + bytes(2)) * 2)
        self.lib.p010_to_rgb(image, 4, 2, dst, 4, 2, 18, 4, 1, 1)
        self.assertEqual(dst.raw, (blue * 2 + red * 2 + bytes(2)) * 2)
        # Square crop should retain exactly one column of each colour.
        dst = ct.create_string_buffer(12)
        self.lib.p010_to_rgb(image, 4, 2, dst, 2, 2, 6, 3, 0, 0)
        self.assertEqual(dst.raw, (blue[:3] + red[:3]) * 2)

    def test_photo_strips(self):
        # Exercise non-uniform shading, non-aligned rows and the last
        # partial strip. Data is synthetic and never leaves the host.
        w, h, pitch = 68, 50, 96
        ranges = [(0, 12), (12, 24), (24, 36), (36, 50)]
        raw = [ct.create_string_buffer(bytes((i * 19 + k + i // 13) % 256
                                              for i in range(pitch * h))) for k in range(3)]
        lut = u16([(i % 1024) * 16 for i in range(4096)])
        mesh = u16([800 + (i * 13) % 1024 for i in range(4 * 221)])
        columns = u16([x * 16384 // (w - 1) for x in range(w)])
        expected = ct.create_string_buffer(pitch * h)
        actual = ct.create_string_buffer(pitch * h)
        self.lib.correct_raw(*raw, expected, w, h, pitch, lut, mesh, 20)
        for start, stop in reversed(ranges):
            self.lib.correct_raw_rows(*raw, actual, w, h, pitch, lut, mesh, 20,
                                      columns, start, stop)
        self.assertEqual(actual.raw, expected.raw)

        pixels = [(i * 17 % 1024) << 6 for i in range(w * h * 3 // 2)]
        src, processed = u16(pixels), u16(pixels)
        curve = u16([round(1023 * math.sqrt(v / 1023)) for v in range(1024)])
        self.lib.gamma_p010(processed, w, h, curve)
        for rotate in (0, 1):
            expected = ct.create_string_buffer(w * h * 4)
            actual = ct.create_string_buffer(w * h * 4)
            self.lib.p010_to_rgb(processed, w, h, expected, w, h, w * 4, 4, 1, rotate)
            for start, stop in reversed(ranges):
                self.lib.photo_rgba_rows(src, w, h, curve, actual, rotate, start, stop)
            self.assertEqual(actual.raw, expected.raw)
            self.assertEqual(list(src), pixels)


if __name__ == "__main__":
    unittest.main()
