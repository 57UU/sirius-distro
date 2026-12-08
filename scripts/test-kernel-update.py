#!/usr/bin/env python3
"""Offline tests for the kernel updater. Mounts and reboots are mocked."""

import contextlib
import fcntl
import gzip
import importlib.util
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, call, patch


REPO = Path(__file__).resolve().parents[1]
UPDATER = REPO / "glue/scripts/sirius-kernel-update.py"
SCRATCH = REPO / "workspace/build/tmp"
SPEC = importlib.util.spec_from_file_location("sirius_kernel_update", UPDATER)
update = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = update
with patch.object(sys, "dont_write_bytecode", True):
    SPEC.loader.exec_module(update)


def write_tar(path, mode, names):
    with tarfile.open(path, mode) as archive:
        for name in names:
            entry = tarfile.TarInfo(name)
            entry.size = 5
            archive.addfile(entry, io.BytesIO(b"image"))


def newc_entry(name, data=b""):
    name += b"\0"
    fields = (0, 0o100755, 0, 0, 1, 0, len(data), 0, 0, 0, 0, len(name), 0)
    header = b"070701" + b"".join(f"{field:08x}".encode() for field in fields) + name
    return header + bytes(-len(header) % 4) + data + bytes(-len(data) % 4)


class UpdaterTests(unittest.TestCase):
    def setUp(self):
        SCRATCH.mkdir(parents=True, exist_ok=True)
        directory = tempfile.TemporaryDirectory(prefix="test-kernel-update.", dir=SCRATCH)
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)

    def test_cli_forms_on_real_ext4(self):
        if not all(shutil.which(tool) for tool in ("mkfs.ext4", "blkid", "debugfs")):
            self.skipTest("mkfs.ext4, blkid and debugfs are required")
        filesystem = self.root / "filesystem"
        boot = filesystem / "boot"
        boot.mkdir(parents=True)
        (boot / "sirius-version").write_text("v3.1+\n")
        image = self.root / "kernel.img"
        subprocess.run(("mkfs.ext4", "-q", "-d", filesystem, image, "4096"), check=True)
        for arguments in ((image,), ("-f", image)):
            with self.subTest(arguments=arguments):
                result = subprocess.run((UPDATER, *arguments), input="\n", capture_output=True, text=True)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn("Image version: v3.1+", result.stdout)
        for arguments, status in ((["-h"], 0), (["--help"], 0), (["-f"], 2)):
            result = subprocess.run((UPDATER, *arguments), capture_output=True, text=True)
            self.assertEqual(result.returncode, status)
            self.assertIn(UPDATER.name, result.stdout + result.stderr)

    def test_version_normalisation(self):
        self.assertEqual(str(update.Version.parse("v3.1")), "3.1.0")
        self.assertEqual(str(update.Version.parse("3.0+")), "3.0.0+")
        self.assertIsNone(update.Version.parse("unknown"))
        for left, right in (("v3.1", "3.1.0"), ("3.1", "v3.1"), ("3.1.0", "3.1")):
            with self.subTest(left=left, right=right):
                self.assertTrue(update.Version.matches(left, right))
        for left, right in (("3.1", "3.1+"), ("3.1", "3.2"), ("unknown", "3.1"), ("unknown", "unknown")):
            with self.subTest(left=left, right=right):
                self.assertEqual(update.Version.matches(left, right), left == right)

    def test_release_selection(self):
        base = "https://github.com/57UU/sirius-distro/releases/download/v3.1/"
        cases = [
            (("kernel-3.1.img", "kernel-3.1.tar.gz", "kernel.tar.xz", "kernel-3.1.tar.xz"), "kernel-3.1.tar.xz"),
            (("kernel-legacy.img", "kernel.img", "kernel-3.1.img"), "kernel-3.1.img"),
            (("kernel-3.1.img", "kernel-3.1.0.tar.xz"), "kernel-3.1.0.tar.xz"),
        ]
        for suffix in (".tar.gz", ".tgz", ".tar.bz2", ".tar.zst", ".tar"):
            name = f"kernel-3.1{suffix}"
            cases.append((("kernel-3.1.img", name), name))
        for names, expected in cases:
            assets = [dict(name=name, size=5, browser_download_url=base + name) for name in names]
            body = json.dumps(dict(tag_name="v3.1", assets=assets)).encode()
            with (self.subTest(expected=expected),
                  patch.object(update, "request", return_value=io.BytesIO(body)) as request):
                self.assertEqual(update.latest_release(), ("v3.1", update.Asset(expected, 5, base + expected)))
                request.assert_called_once_with("https://api.github.com/repos/57UU/sirius-distro/releases/latest")

    def test_no_arguments_when_current(self):
        for current, tag in (("v3.1", "v3.1"), ("v3.1", "v3.1.0"), ("3.1.0", "v3.1")):
            with (self.subTest(current=current, tag=tag),
                  patch.object(update, "read_version", return_value=current),
                  patch.object(update, "latest_release", return_value=(tag, None)),
                  patch.object(update, "confirm") as confirm,
                  contextlib.redirect_stdout(io.StringIO()) as output):
                self.assertEqual(update.main([]), 0)
            confirm.assert_not_called()
            self.assertIn("This version is already installed.", output.getvalue())

    def test_download_checks_size(self):
        asset = update.Asset("kernel.img", 5, "https://example.invalid/kernel.img")
        destination = self.root / "download"
        output = io.StringIO()
        with (patch.object(update, "request", return_value=io.BytesIO(b"image")),
              contextlib.redirect_stdout(output)):
            update.download(asset, destination)
        self.assertEqual(destination.read_bytes(), b"image")
        self.assertIn("100% 5B/5B at ", output.getvalue())
        self.assertIn("/s", output.getvalue())
        for body, message in ((b"img", "ended early"), (b"images", "exceeded")):
            with (self.subTest(body=body), patch.object(update, "request", return_value=io.BytesIO(body)),
                  contextlib.redirect_stdout(io.StringIO()),
                  self.assertRaisesRegex(update.UpdateError, message)):
                update.download(asset, destination)

    def test_target_requires_root_system_label_and_expected_mount(self):
        target = Mock(spec=Path)
        target.is_block_device.return_value = True
        target.stat.return_value = SimpleNamespace(st_rdev=os.makedev(179, 79))
        with patch.object(update, "TARGET", target), patch.object(update.os, "geteuid", return_value=1000):
            with self.assertRaisesRegex(update.UpdateError, "with sudo"):
                update.validate_target()
        with (patch.object(update, "TARGET", target), patch.object(update.os, "geteuid", return_value=0),
              patch.object(update, "command_output", return_value="persist")):
            with self.assertRaisesRegex(update.UpdateError, "partition not found"):
                update.validate_target()
        with (patch.object(update, "TARGET", target), patch.object(update.os, "geteuid", return_value=0),
              patch.object(update, "command_output", return_value="system"),
              patch.object(update.subprocess, "run", return_value=SimpleNamespace(returncode=0, stdout="179:81\n"))):
            with self.assertRaisesRegex(update.UpdateError, "not mounted from the expected partition"):
                update.validate_target()

    def test_standard_tar_formats(self):
        for suffix, mode in ((".tar", "w"), (".tar.xz", "w:xz"), (".tar.gz", "w:gz"),
                             (".tgz", "w:gz"), (".tar.bz2", "w:bz2")):
            with self.subTest(suffix=suffix):
                archive = self.root / f"kernel{suffix}"
                destination = self.root / "output.img"
                write_tar(archive, mode, ("README", "build/kernel-3.1.img"))
                update.extract_image(archive, suffix, destination, 5)
                self.assertEqual(destination.read_bytes(), b"image")

    def test_zstandard_tar_and_fallback(self):
        if not all(shutil.which(tool) for tool in ("tar", "zstd")):
            self.skipTest("GNU tar and zstd are required for the fallback test")
        archive = self.root / "kernel.tar"
        compressed = archive.with_suffix(".tar.zst")
        destination = self.root / "output.img"
        write_tar(archive, "w", ("build/kernel\\3.1.img",))
        subprocess.run(("zstd", "-q", archive, "-o", compressed), check=True)
        update.extract_image(compressed, ".tar.zst", destination, 5)
        self.assertEqual(destination.read_bytes(), b"image")
        update.extract_with_tar(compressed, destination, 5)
        self.assertEqual(destination.read_bytes(), b"image")
        with self.assertRaisesRegex(update.UpdateError, "does not fit"):
            update.extract_with_tar(compressed, destination, 4)

    def test_archive_rejects_ambiguous_missing_and_oversized_images(self):
        archive = self.root / "kernel.tar.xz"
        destination = self.root / "output.img"
        for names, limit, message in (
            (("kernel.img", "nested/kernel-old.img"), 5, "exactly one"),
            (("notes.txt",), 5, "exactly one"),
            (("kernel.img",), 4, "does not fit"),
        ):
            with self.subTest(names=names, limit=limit):
                write_tar(archive, "w:xz", names)
                with self.assertRaisesRegex(update.UpdateError, message):
                    update.extract_image(archive, ".tar.xz", destination, limit)


class StagingTests(unittest.TestCase):
    def setUp(self):
        SCRATCH.mkdir(parents=True, exist_ok=True)
        directory = tempfile.TemporaryDirectory(prefix="test-kernel-staging.", dir=SCRATCH)
        self.addCleanup(directory.cleanup)
        root = Path(directory.name)
        self.run_dir = root / "run"
        self.store = root / "store"
        self.exitrd = self.run_dir / "initramfs"
        self.lock = self.run_dir / "lock"
        self.source = root / "kernel.img"
        self.source.write_bytes(b"image")
        self.run_dir.mkdir()
        (self.store / "boot").mkdir(parents=True)
        (self.store / update.INITRD_PATH).write_bytes(gzip.compress(
            newc_entry(b"./bin/busybox", b"busybox") + newc_entry(b"TRAILER!!!")
        ))
        self.commands = []
        self.fail_reboot = False
        self.version = "v3.1"
        self.missing_file = None
        self.manifest = None
        self.output = io.StringIO()
        patches = contextlib.ExitStack()
        self.addCleanup(patches.close)
        patches.enter_context(patch.multiple(update, RUN=self.run_dir, STORE=self.store,
                                             EXITRD=self.exitrd, LOCK=self.lock))
        patches.enter_context(patch.object(update, "validate_target"))
        patches.enter_context(patch.object(update, "command_output", return_value="4096"))
        patches.enter_context(patch.object(update, "is_ext4", return_value=True))
        patches.enter_context(patch.object(update.subprocess, "run", side_effect=self.run_command))
        patches.enter_context(contextlib.redirect_stdout(self.output))

    def run_command(self, argv, **kwargs):
        self.commands.append(argv)
        if argv[0] == "mount":
            mountpoint = argv[-1]
            for relative in update.REQUIRED_FILES:
                if relative != self.missing_file:
                    path = mountpoint / relative
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_bytes(self.manifest.encode() if relative == "glue/manifest" and self.manifest
                                     else b"fixture")
            for relative in ("lib/modules", "lib/firmware"):
                (mountpoint / relative).mkdir(parents=True)
            (mountpoint / update.VERSION_PATH).write_text(self.version)
        elif argv[0] == "umount":
            for child in argv[-1].iterdir():
                shutil.rmtree(child)
        elif argv[0] == "systemctl" and self.fail_reboot:
            raise subprocess.CalledProcessError(1, argv)

    def stage(self, choice="l", release_tag=None):
        update.prepare_update(self.source, update.Asset(self.source.name, 5), "", release_tag, choice)

    def test_later_and_immediate_reboot(self):
        for choice in ("l", "y"):
            with self.subTest(choice=choice):
                self.stage(choice)
                self.assertEqual((self.exitrd / "kernel.img").read_bytes(), b"image")
                self.assertEqual((self.exitrd / "bin/busybox").stat().st_mode & 0o777, 0o755)
                self.assertEqual((self.exitrd / "shutdown").stat().st_mode & 0o777, 0o755)
                self.assertIn("ro,noload,loop,nodev,nosuid,noexec", self.commands[0])
                self.assertEqual(self.commands[1][0], "umount")
                self.assertEqual(("systemctl", "reboot") in self.commands, choice == "y")
                shutil.rmtree(self.exitrd)
                self.commands.clear()

    def test_equivalent_release_tag_is_accepted(self):
        self.stage(release_tag="v3.1.0")
        self.assertEqual((self.exitrd / "kernel.img").read_bytes(), b"image")

    def test_glue_abi_mismatch_only_warns(self):
        (self.store / "glue").mkdir()
        (self.store / "glue/manifest").write_text("abi 1\n")
        self.manifest = "abi 1\n"
        self.stage()
        self.assertNotIn("glue ABI", self.output.getvalue())
        shutil.rmtree(self.exitrd)

        self.manifest = "abi 2\n"
        self.stage()
        self.assertIn("glue ABI 1 but the image ships 2", self.output.getvalue())
        self.assertTrue((self.exitrd / "kernel.img").is_file())
        shutil.rmtree(self.exitrd)

        (self.store / "glue/manifest").unlink()
        self.manifest = "abi 1\n"
        self.stage()
        self.assertIn("not a v3.x system store", self.output.getvalue())

    def test_rejections_unmount_and_clean_stage(self):
        self.missing_file = "boot/Image"
        with self.assertRaisesRegex(update.UpdateError, "missing boot/Image"):
            self.stage()
        self.assertEqual([argv[0] for argv in self.commands], ["mount", "umount"])
        self.assertEqual(list(self.run_dir.iterdir()), [self.lock])

        self.missing_file = None
        self.commands.clear()
        with self.assertRaisesRegex(update.UpdateError, "does not match GitHub release v3.2"):
            self.stage(release_tag="v3.2")
        self.assertEqual([argv[0] for argv in self.commands], ["mount", "umount"])
        self.assertEqual(list(self.run_dir.iterdir()), [self.lock])

    def test_failed_reboot_cleans_published_stage(self):
        self.fail_reboot = True
        with self.assertRaises(subprocess.CalledProcessError):
            self.stage("y")
        self.assertEqual(list(self.run_dir.iterdir()), [self.lock])

    def test_downloaded_archive_is_extracted_and_only_the_image_is_published(self):
        archive = self.source.with_suffix(".tar.xz")
        write_tar(archive, "w:xz", ("kernel-3.1.img",))
        payload = archive.read_bytes()
        url = "https://github.com/57UU/sirius-distro/releases/download/v3.1/kernel-3.1.tar.xz"
        asset = dict(name="kernel-3.1.tar.xz", size=len(payload), browser_download_url=url)
        release = json.dumps(dict(tag_name="v3.1", assets=[asset])).encode()
        api = "https://api.github.com/repos/57UU/sirius-distro/releases/latest"
        for args, download_url in (([], url), (["-p"], "https://gh-proxy.org/" + url)):
            with (self.subTest(args=args), patch.object(update, "confirm", return_value="l"),
                  patch.object(update, "request", side_effect=[io.BytesIO(release), io.BytesIO(payload)]) as request):
                self.assertEqual(update.main(args), 0)
                self.assertEqual(request.call_args_list, [call(api), call(download_url)])
                self.assertEqual((self.exitrd / "kernel.img").read_bytes(), b"image")
                self.assertEqual({path.name for path in self.exitrd.iterdir()}, {"kernel.img", "bin", "shutdown"})
                shutil.rmtree(self.exitrd)

    def test_partition_and_space_limits_are_checked_before_staging(self):
        with patch.object(update, "command_output", return_value="4"):
            with self.assertRaisesRegex(update.UpdateError, "does not fit the system partition"):
                self.stage()
        with patch.object(update.os, "statvfs", return_value=SimpleNamespace(f_bavail=1, f_frsize=4096)):
            with self.assertRaisesRegex(update.UpdateError, "Insufficient space in /run"):
                self.stage()
        self.assertEqual(list(self.run_dir.iterdir()), [self.lock])
        self.assertEqual(self.commands, [])

    def test_atomic_publish_preserves_concurrent_exitrd(self):
        publish = update.publish_stage

        def collide(stage):
            self.exitrd.mkdir()
            publish(stage)

        with patch.object(update, "publish_stage", side_effect=collide):
            with self.assertRaisesRegex(update.UpdateError, "already exists"):
                self.stage()
        self.assertTrue(self.exitrd.is_dir())
        self.assertEqual(list(self.exitrd.iterdir()), [])
        self.assertEqual(set(self.run_dir.iterdir()), {self.lock, self.exitrd})

    def test_existing_exitrd_symlink_and_lock_refuse_update(self):
        self.exitrd.symlink_to("missing")
        with self.assertRaisesRegex(update.UpdateError, "already exists"):
            self.stage()
        self.assertTrue(self.exitrd.is_symlink())
        self.exitrd.unlink()

        with self.lock.open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            with self.assertRaisesRegex(update.UpdateError, "Another kernel update"):
                self.stage()
        self.assertEqual(self.commands, [])


if __name__ == "__main__":
    unittest.main()
