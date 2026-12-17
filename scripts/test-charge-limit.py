#!/usr/bin/env python3
"""Offline PM660 policy and glue tests. No live sysfs or system configuration."""

import contextlib
import importlib.machinery
import importlib.util
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch


REPO = Path(__file__).resolve().parents[1]
SCRATCH = REPO / "workspace/build/tmp"
CLI = REPO / "glue/scripts/sirius-charge-limit"
loader = importlib.machinery.SourceFileLoader("charge_limit", str(CLI))
limit = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
with patch.object(sys, "dont_write_bytecode", True):
    loader.exec_module(limit)


class ChargeLimitTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(prefix="charge-limit-", dir=SCRATCH)
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.charger = self.root / "pm660-charger"
        self.charger.mkdir()
        (self.root / "qcom-battery").mkdir()
        (self.root / "qcom-battery/capacity").write_text("85")
        for name, value in ((limit.START, "0"), (limit.END, "100"),
                            ("status", "Full"), ("online", "1"), ("charge_limit_active", "0")):
            (self.charger / name).write_text(value)
        self.enterContext(patch.multiple(limit, POWER=self.root, CHARGER=self.charger,
                                       CONFIG=self.root / "etc/charge-limit.json",
                                       UPOWER_SERVICE=self.root / "upower.service",
                                       LOCK=self.root / "lock"))

    def cli(self, *args, uid=0):
        output = io.StringIO()
        with patch.object(sys, "argv", [str(CLI), *args]), patch.object(limit.os, "geteuid", return_value=uid), \
                contextlib.redirect_stdout(output):
            limit.main()
        return output.getvalue()

    def test_driver_hysteresis(self):
        binary = self.root / "test-policy"
        source = r"""
#include <assert.h>
#include <stdbool.h>
#include "qcom_smbx_charge.h"
int main(void) {
    bool held = false;
    assert(smb_thresholds_valid(0, 100));
    assert(smb_thresholds_valid(1, 2));
    assert(!smb_thresholds_valid(-1, 80));
    assert(!smb_thresholds_valid(80, 80));
    assert(!smb_thresholds_valid(81, 80));
    assert(!smb_thresholds_valid(0, 101));
    assert(!smb_thresholds_valid(0, 1));
    for (int end = 2; end < 100; end++) {
        for (int start = 1; start < end; start++) {
            assert(smb_thresholds_valid(start, end));
            for (int soc = 1; soc <= 100; soc++) {
                held = smb_should_hold(start, end, soc, held);
                assert(held == (soc >= end));
            }
            assert(smb_should_hold(start, end, -11, held));
            assert(smb_should_hold(start, end, 101, held));
            for (int soc = 100; soc >= 1; soc--) {
                held = smb_should_hold(start, end, soc, held);
                assert(held == (soc > start));
            }
            assert(!smb_should_hold(start, end, -11, held));
        }
    }
    assert(!smb_should_hold(0, 100, 100, true));
    assert(!smb_should_hold(0, 100, -11, true));
    assert(smb_should_hold(0, 80, 76, true));
    assert(!smb_should_hold(0, 80, 75, true));
    assert(!smb_should_hold(0, 2, 1, true));
}
"""
        subprocess.run(["cc", "-std=c11", "-Wall", "-Werror", "-I",
                        REPO / "kernel/linux-sirius/drivers/power/supply",
                        "-x", "c", "-", "-o", binary], input=source, text=True, check=True)
        subprocess.run([binary], check=True)

    def test_restore_temporary_and_off(self):
        self.cli("set", "80")
        self.assertEqual(limit.current(), (75, 80))
        self.assertEqual(limit.load_config(), (75, 80))
        self.cli("set", "60", "--start", "50", "--temporary")
        self.assertEqual(limit.current(), (50, 60))
        self.cli("off", "--temporary")
        self.assertEqual(limit.current(), limit.OFF)
        self.cli("apply")
        self.assertEqual(limit.current(), (75, 80))
        self.cli("off")
        self.assertFalse(limit.CONFIG.exists())
        self.assertEqual(limit.current(), limit.OFF)

    def test_non_overlapping_move_keeps_every_write_valid(self):
        write = Path.write_text
        def checked(path, value):
            result = write(path, value)
            self.assertLess(*limit.current())
            return result
        with patch.object(Path, "write_text", checked):
            for pair in ((75, 80), (90, 95), (30, 40), (0, 100)):
                limit.write_pair(pair)
                self.assertEqual(limit.current(), pair)

    def test_invalid_input_preserves_settings(self):
        self.cli("set", "80")
        for args in (("0",), ("1",), ("100",), ("101",), ("70", "--start", "70"),
                     ("70", "--start", "90"), ("50", "--start", "0")):
            with self.assertRaises(ValueError):
                self.cli("set", *args)
        self.assertEqual(limit.current(), (75, 80))
        self.assertEqual(limit.load_config(), (75, 80))
        limit.CONFIG.write_text('{"start": 90, "end": 80}')
        with self.assertRaises(ValueError):
            self.cli("apply")
        self.assertEqual(limit.current(), (75, 80))

    def test_partial_failure_rolls_back(self):
        write = Path.write_text
        def reject(path, value):
            if path.name == limit.END:
                raise OSError("mock write failed")
            return write(path, value)
        with patch.object(Path, "write_text", reject), self.assertRaises(OSError):
            self.cli("set", "80")
        self.assertEqual(limit.current(), limit.OFF)
        self.assertFalse(limit.CONFIG.exists())
        with patch.object(limit, "save_config", side_effect=OSError), self.assertRaises(OSError):
            self.cli("set", "80")
        self.assertEqual(limit.current(), limit.OFF)

    def test_status_and_permissions(self):
        with self.assertRaises(PermissionError):
            self.cli("set", "80", uid=1000)
        self.cli("set", "80")
        (self.charger / "charge_limit_active").write_text("1")
        (self.charger / "status").write_text("Not charging")
        data = json.loads(self.cli("status", "--json", uid=1000))
        self.assertEqual(data, dict(start=75, end=80, active=True, enabled=True,
                                    online=True, capacity=85, status="Not charging"))
        self.assertIn("paused at limit", self.cli(uid=1000))

    def test_enable_disable(self):
        self.cli("enable")
        self.assertEqual(limit.current(), (75, 80))
        self.assertEqual(limit.load_config(), (75, 80))
        self.cli("disable")
        self.assertEqual(limit.current(), limit.OFF)
        self.assertFalse(limit.CONFIG.exists())

    def mock_desktop(self):
        limit.UPOWER_SERVICE.touch()
        battery = self.root / "qcom-battery"
        for name in (limit.START, limit.END):
            (battery / name).symlink_to(self.charger / name)
        self.preset = (75, 80)
        self.enabled = False
        self.restarts = 0

        def run(*args):
            if args[:3] == ("busctl", "--system", "get-property"):
                return (f"b true\nb {str(self.enabled).lower()}\n"
                        f"u {self.preset[0]}\nu {self.preset[1]}")
            if args[:3] == ("busctl", "--system", "call"):
                self.assertEqual(args[-3:-1], ("EnableChargeThreshold", "b"))
                self.enabled = args[-1] == "true"
                start, end = self.preset if self.enabled else limit.OFF
                # The native daemon always writes the start threshold first.
                self.assertLess(start, limit.current()[1])
                (battery / limit.START).write_text(str(start))
                (battery / limit.END).write_text(str(end))
            elif args[0] == "udevadm":
                self.assertEqual(args[-1], str(battery))
            elif args == ("systemctl", "restart", "upower.service"):
                self.restarts += 1
                path = limit.CONFIG.with_suffix(".upower")
                text = path.read_text() if path.exists() else "CHARGE_LIMIT=75,80"
                self.preset = tuple(map(int, text.removeprefix("CHARGE_LIMIT=").split(",")))
                if self.enabled:
                    limit.upower_toggle(True)
            else:
                self.fail(args)

        self.enterContext(patch.object(limit, "run", run))

    def test_native_switch_and_temporary_override(self):
        self.mock_desktop()
        self.cli("set", "80")
        self.assertTrue(self.enabled)
        self.assertFalse(limit.CONFIG.exists())
        self.assertEqual(limit.current(), (75, 80))
        self.cli("off", "--temporary")
        self.assertTrue(self.enabled)
        self.assertEqual(limit.current(), limit.OFF)
        self.cli("apply")
        self.assertEqual(limit.current(), (75, 80))
        self.cli("off")
        self.assertFalse(self.enabled)
        self.assertEqual(limit.current(), limit.OFF)
        self.assertEqual(self.restarts, 0)

    def test_native_custom_preset_and_migration(self):
        self.cli("set", "60", "--start", "55")
        self.mock_desktop()
        self.cli("apply")
        self.assertTrue(self.enabled)
        self.assertFalse(limit.CONFIG.exists())
        self.assertEqual(self.preset, (55, 60))
        self.cli("set", "90")
        self.assertEqual(self.preset, (85, 90))
        self.assertEqual(limit.current(), (85, 90))
        limit.upower_toggle(False)  # GNOME selects full charging.
        self.cli("apply")
        self.assertEqual(limit.current(), limit.OFF)
        self.cli("off")
        self.assertFalse(limit.CONFIG.with_suffix(".upower").exists())
        self.assertEqual(self.preset, (75, 80))

    def test_native_write_error_keeps_legacy_config(self):
        self.cli("set", "80")
        self.mock_desktop()
        with patch.object(limit, "upower_toggle", side_effect=OSError("denied")), \
                self.assertRaises(OSError):
            self.cli("apply")
        self.assertEqual(limit.load_config(), (75, 80))
        self.assertEqual(limit.current(), (75, 80))

    def test_disable_low_preset_before_resetting_defaults(self):
        self.mock_desktop()
        self.cli("set", "65")
        self.cli("off")
        self.assertEqual(self.preset, (75, 80))
        self.assertFalse(self.enabled)
        self.assertEqual(limit.current(), limit.OFF)


if __name__ == "__main__":
    SCRATCH.mkdir(parents=True, exist_ok=True)
    unittest.main()
