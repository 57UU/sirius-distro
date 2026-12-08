#!/usr/bin/env python3
"""Stage a Sirius kernel store update for installation during shutdown."""

import ctypes
from dataclasses import dataclass
import errno
import fcntl
import gzip
from http.client import HTTPException
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
import tarfile
import tempfile
import time
from urllib.request import Request, urlopen


PROGRAM = "sirius-kernel-update.py"
REPOSITORY = "57UU/sirius-distro"
GITHUB_PROXY_PREFIX = "https://gh-proxy.org/"
STORE = Path("/mnt/sysmod")
TARGET = Path("/dev/mmcblk0p79")
RUN = Path("/run")
EXITRD = RUN / "initramfs"
LOCK = RUN / "lock/sirius-kernel-update.lock"
VERSION_PATH = "boot/sirius-version"
INITRD_PATH = "boot/initrd.cpio.gz"
ARCHIVE_SUFFIXES = (".tar.xz", ".tar.gz", ".tgz", ".tar.bz2", ".tar.zst", ".tar")
REQUIRED_FILES = (
    "boot/Image",
    "boot/efi/BOOTAA64.EFI",
    INITRD_PATH,
    "boot/dtb/sdm710-xiaomi-sirius.dtb",
    "boot/extlinux/extlinux.conf",
    "glue/manifest",
)
KERNEL_MEMBER = re.compile(r"(?:^|/)[^/]*kernel[^/]*\.img$", re.IGNORECASE)
VERSION_PATTERN = re.compile(r"v?(\d+)(?:\.(\d+))?(?:\.(\d+))?(?P<suffix>[^\d\s][\w.+/-]*)?")
CHUNK_SIZE = 1024 * 1024
RUN_RESERVE = 16 * CHUNK_SIZE

SHUTDOWN = r"""#!/bin/busybox sh

log() { printf 'sirius-kernel-update.py: %s\n' "$*" > /dev/console; }
reboot_now() { exec /bin/busybox reboot -f; }

case "$1" in
  reboot) ;;
  halt) exec /bin/busybox halt -f ;;
  *) exec /bin/busybox poweroff -f ;;
esac

target=/dev/mmcblk0p79
device=$(/bin/busybox cat /sys/class/block/mmcblk0p79/dev) || reboot_now
if [ ! -b "$target" ] || [ ! -r /proc/self/mountinfo ] || [ ! -s /kernel.img ]; then
  log 'The target or staged image is unavailable. Skipping update.'
  reboot_now
fi
# The system store also supplies bind mounts for firmware and modules.
# A matching device number at any mountpoint means it is still in use.
if ! /bin/busybox awk -v device="$device" '$3 == device { in_use = 1 } END { exit in_use }' /proc/self/mountinfo; then
  log 'The system partition is still mounted. Skipping update.'
  reboot_now
fi

log 'Writing system image. Keep the device powered on.'
if /bin/busybox dd if=/kernel.img of="$target" bs=4M conv=fsync; then
  log 'System image written. Rebooting.'
else
  log 'Writing system failed. Fastboot recovery may be required.'
fi
reboot_now
"""


class UpdateError(Exception):
    pass


@dataclass(frozen=True)
class Asset:
    name: str
    size: int
    url: str = ""


@dataclass(frozen=True)
class Version:
    """A release version normalised to d.d.d plus an optional suffix, so 3.1 equals 3.1.0."""

    numbers: tuple[int, int, int]
    suffix: str = ""

    @classmethod
    def parse(cls, label):
        match = VERSION_PATTERN.fullmatch(label)
        if match is None:
            return None
        return cls(tuple(int(part or 0) for part in match.groups()[:3]), match.group("suffix") or "")

    @classmethod
    def matches(cls, left, right):
        """Compare two labels; unparsable ones such as "unknown" fall back to exact text."""
        parsed = (cls.parse(left), cls.parse(right))
        if parsed[0] is None or parsed[1] is None:
            return left == right
        return parsed[0] == parsed[1]

    def __str__(self):
        return ".".join(str(number) for number in self.numbers) + self.suffix


def archive_suffix(name):
    name = name.lower()
    return next((suffix for suffix in ARCHIVE_SUFFIXES if name.endswith(suffix)), "")


def asset_version(name, suffix):
    """The version part of a kernel-<version><suffix> asset name, or None."""
    stem = name.lower()[: -len(suffix)]
    return stem[len("kernel-"):] if stem.startswith("kernel-") else None


def version_label(raw):
    version = os.fsdecode(raw).rstrip("\n")
    if len(version) <= 128 and re.fullmatch(r"[^\W_][\w.+/-]*", version):
        return version
    return "unknown"


def read_version(path):
    try:
        if path.is_file():
            with path.open("rb") as version:
                return version_label(version.read(129))
    except OSError:
        pass
    return "unknown"


def image_version(image):
    with subprocess.Popen(
        ("debugfs", "-R", f"cat /{VERSION_PATH}", image),
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
    ) as command:
        return version_label(command.stdout.read(129))


def request(url):
    return urlopen(Request(url, headers={"User-Agent": PROGRAM}), timeout=30)


def latest_release():
    with request(f"https://api.github.com/repos/{REPOSITORY}/releases/latest") as response:
        release = json.load(response)
    tag = release["tag_name"]
    if not isinstance(tag, str) or not tag.isprintable():
        raise UpdateError("Invalid GitHub release tag.")
    version = tag.lower().removeprefix("v")
    assets = [asset for asset in release["assets"] if "kernel" in asset["name"].lower()]
    for suffix in (*ARCHIVE_SUFFIXES, ".img"):
        images = [asset for asset in assets if asset["name"].lower().endswith(suffix)]
        if not images:
            continue
        versioned = [asset for asset in images
                     if (label := asset_version(asset["name"], suffix)) and Version.matches(label, version)]
        plain = [asset for asset in images if asset["name"].lower() == f"kernel{suffix}"]
        candidates = versioned or plain or images
        if len(candidates) != 1:
            raise UpdateError(f"GitHub release {tag} has multiple kernel images. Choose one with -f.")
        asset = candidates[0]
        name, size, url = asset["name"], asset["size"], asset["browser_download_url"]
        if not name.isprintable() or not url.startswith(f"https://github.com/{REPOSITORY}/releases/download/"):
            raise UpdateError("Invalid GitHub kernel image asset.")
        return tag, Asset(name, size, url)
    return tag, None


def download(asset, destination, use_proxy=False):
    remaining = asset.size
    started = time.monotonic()
    interactive = sys.stdout.isatty()
    decile = 0
    url = GITHUB_PROXY_PREFIX + asset.url if use_proxy else asset.url
    with request(url) as response, destination.open("wb") as output:
        while remaining:
            chunk = response.read(min(remaining, CHUNK_SIZE))
            if not chunk:
                raise UpdateError("The kernel image download ended early.")
            output.write(chunk)
            remaining -= len(chunk)
            done = asset.size - remaining
            elapsed = time.monotonic() - started
            speed = int(done / elapsed) if elapsed else 0
            line = (f"{done * 100 // asset.size:3d}% {display_size(done)}/{display_size(asset.size)} "
                    f"at {display_size(speed)}/s")
            if interactive:
                print(f"\r{line}", end="", flush=True)
            elif done * 10 // asset.size > decile:
                print(line, flush=True)
            decile = done * 10 // asset.size
        if response.read(1):
            raise UpdateError("The kernel image download exceeded its expected size.")
    if interactive:
        print(flush=True)


def copy_image(source, destination, limit):
    size = 0
    zeros = bytes(CHUNK_SIZE)
    with destination.open("wb") as output:
        while chunk := source.read(min(CHUNK_SIZE, limit - size + 1)):
            size += len(chunk)
            if size > limit:
                raise UpdateError("The staged image does not fit the system partition or /run.")
            if chunk == zeros[:len(chunk)]:
                output.seek(len(chunk), os.SEEK_CUR)
            else:
                output.write(chunk)
        output.truncate(size)


def extract_with_tar(archive, destination, limit):
    # Debian trixie's Python 3.13 lacks Zstandard support in tarfile.
    if not shutil.which("tar") or not shutil.which("zstd"):
        raise UpdateError("Install tar and zstd to unpack this archive.")
    env = dict(os.environ, LC_ALL="C")
    env.pop("TAR_OPTIONS", None)
    member = None
    with subprocess.Popen(
        ("tar", "--zstd", "--absolute-names", "--quoting-style=escape", "-tf", archive),
        stdout=subprocess.PIPE,
        env=env,
    ) as command:
        for line in command.stdout:
            name = os.fsdecode(line.rstrip(b"\n"))
            if KERNEL_MEMBER.search(name):
                if member is not None:
                    raise UpdateError("The archive must contain exactly one kernel .img file.")
                member = name
        if command.wait() != 0:
            raise UpdateError("Could not read the kernel archive.")
    if member is None:
        raise UpdateError("The archive must contain exactly one kernel .img file.")

    # GNU tar reverses the escaping from the listing when reading the argument.
    with subprocess.Popen(
        ("tar", "--zstd", "--absolute-names", "--no-wildcards", "--no-recursion",
         "--unquote", "-xOf", archive, "--", member),
        stdout=subprocess.PIPE,
        env=env,
    ) as command:
        copy_image(command.stdout, destination, limit)
        if command.wait() != 0:
            raise UpdateError("Could not extract the kernel image.")


def extract_image(archive, suffix, destination, limit):
    try:
        if suffix == ".tar.zst" and not hasattr(tarfile.TarFile, "zstopen"):
            extract_with_tar(archive, destination, limit)
            return
        with tarfile.open(archive, mode="r|*") as contents:
            found = False
            for member in contents:
                if not KERNEL_MEMBER.search(member.name):
                    continue
                if found or not member.isfile():
                    raise UpdateError("The archive must contain exactly one regular kernel .img file.")
                if member.size > limit:
                    raise UpdateError("The staged image does not fit the system partition or /run.")
                with contents.extractfile(member) as image:
                    copy_image(image, destination, limit)
                found = True
            if not found:
                raise UpdateError("The archive must contain exactly one kernel .img file.")
    except tarfile.CompressionError as error:
        if suffix == ".tar.zst":
            extract_with_tar(archive, destination, limit)
        else:
            raise UpdateError(f"Could not read the kernel archive: {error}") from error


def extract_busybox(initrd, destination):
    # The installed initrd is a gzip-compressed newc archive (boot/initrd/build.sh).
    with gzip.open(initrd, "rb") as archive:
        found = False
        while True:
            header = archive.read(110)
            if len(header) != 110 or header[:6] not in (b"070701", b"070702"):
                raise UpdateError("Invalid cpio header in the installed initramfs.")
            mode = int(header[14:22], 16)
            size = int(header[54:62], 16)
            name_size = int(header[94:102], 16)
            if not 0 < name_size <= 4096:
                raise UpdateError("Invalid cpio filename in the installed initramfs.")
            name = archive.read(name_size)
            if not name.endswith(b"\0") or len(name) != name_size:
                raise UpdateError("Invalid cpio filename in the installed initramfs.")
            if name == b"TRAILER!!!\0":
                break
            archive.seek(-(110 + name_size) % 4, os.SEEK_CUR)
            end = archive.tell() + size + (-size % 4)
            if name in (b"bin/busybox\0", b"./bin/busybox\0"):
                if found or not stat.S_ISREG(mode) or not 0 < size <= RUN_RESERVE:
                    raise UpdateError("Invalid BusyBox entry in the installed initramfs.")
                busybox = archive.read(size)
                if len(busybox) != size:
                    raise UpdateError("Truncated BusyBox entry in the installed initramfs.")
                destination.write_bytes(busybox)
                destination.chmod(0o755)
                found = True
            if archive.seek(end) != end:
                raise UpdateError("Truncated cpio archive in the installed initramfs.")
        while archive.read(CHUNK_SIZE):
            pass  # Read through the gzip checksum.
    if not found:
        raise UpdateError("Could not find BusyBox in the installed initramfs.")


def command_output(*args):
    return subprocess.check_output(args, text=True).strip()


def is_ext4(image):
    result = subprocess.run(
        ("blkid", "-p", "-o", "value", "-s", "TYPE", image),
        capture_output=True,
        text=True,
    )
    return result.returncode == 0 and result.stdout.strip() == "ext4"


def validate_target():
    if os.geteuid() != 0:
        raise UpdateError("Run this script with sudo.")
    if not TARGET.is_block_device() or command_output("lsblk", "-dnro", "PARTLABEL", TARGET) != "system":
        raise UpdateError("Sirius system partition not found.")
    device = TARGET.stat().st_rdev
    mounted = subprocess.run(
        ("findmnt", "-nro", "MAJ:MIN", "--mountpoint", STORE),
        capture_output=True,
        text=True,
    )
    if mounted.returncode != 0 or mounted.stdout.strip() != f"{os.major(device)}:{os.minor(device)}":
        raise UpdateError("The system store is not mounted from the expected partition.")
    if not os.access(STORE / INITRD_PATH, os.R_OK):
        raise UpdateError("The installed system store is missing its initramfs.")


def manifest_abi(manifest):
    """The glue ABI recorded in a manifest (schema v1), or None when it is absent."""
    try:
        with manifest.open("rb") as records:
            for line in records:
                fields = line.split()
                if fields[:1] == [b"abi"] and len(fields) == 2 and fields[1].isdigit():
                    return int(fields[1])
    except OSError:
        pass
    return None


def validate_image(image, mountpoint, release_tag):
    if not is_ext4(image):
        raise UpdateError("Expected a raw ext4 kernel image.")
    mountpoint.mkdir()
    subprocess.run(
        ("mount", "-t", "ext4", "-o", "ro,noload,loop,nodev,nosuid,noexec", image, mountpoint),
        check=True,
    )
    try:
        for relative in REQUIRED_FILES:
            path = mountpoint / relative
            if not path.resolve().is_relative_to(mountpoint) or not path.is_file() or not path.stat().st_size:
                raise UpdateError(f"Not a Sirius kernel store: missing {relative}.")
        for relative in ("lib/modules", "lib/firmware"):
            path = mountpoint / relative
            if not path.resolve().is_relative_to(mountpoint) or not path.is_dir():
                raise UpdateError("The kernel store is missing modules or firmware.")
        installed = manifest_abi(STORE / "glue/manifest")
        staged = manifest_abi(mountpoint / "glue/manifest")
        if installed is None:
            print("Warning: the installed store is not a v3.x system store (no glue manifest), so this "
                  "in-place update is unsupported. Device services may not start after the update; SSH "
                  "stays available. Reflash rootfs and system with fastboot.", flush=True)
        elif installed != staged:
            shipped = "none" if staged is None else staged
            print(f"Warning: the installed store has glue ABI {installed} but the image ships {shipped}. "
                  "Device services may not start after the update; SSH stays available. "
                  "Reflash rootfs and system with fastboot if the device degrades.", flush=True)
        version_path = mountpoint / VERSION_PATH
        if not version_path.resolve().is_relative_to(mountpoint):
            raise UpdateError("The staged version file points outside the kernel store.")
        version = read_version(version_path)
        if release_tag and version != "unknown" and not Version.matches(version, release_tag):
            raise UpdateError(f"Image version {version} does not match GitHub release {release_tag}.")
    finally:
        subprocess.run(("umount", mountpoint), check=True)
    mountpoint.rmdir()
    return version


def publish_stage(stage):
    # rename() would replace an empty directory created after the initial check.
    at_fdcwd = -100
    rename_noreplace = 1
    rename = ctypes.CDLL(None, use_errno=True).renameat2
    rename.argtypes = (ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint)
    rename.restype = ctypes.c_int
    if rename(at_fdcwd, os.fsencode(stage), at_fdcwd, os.fsencode(EXITRD), rename_noreplace) != 0:
        error = ctypes.get_errno()
        if error == errno.EEXIST:
            raise UpdateError("A shutdown initramfs already exists.")
        raise OSError(error, os.strerror(error), EXITRD)


def prepare_update(source, asset, suffix, release_tag, choice, use_proxy=False):
    validate_target()
    with LOCK.open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as error:
            raise UpdateError("Another kernel update is being prepared.") from error
        if os.path.lexists(EXITRD):
            raise UpdateError("A shutdown initramfs already exists.")

        filesystem = os.statvfs(RUN)
        available = filesystem.f_bavail * filesystem.f_frsize - RUN_RESERVE
        if suffix and asset.url:
            available -= asset.size
        if available <= 0:
            raise UpdateError("Insufficient space in /run for the shutdown image.")
        limit = min(available, int(command_output("blockdev", "--getsize64", TARGET)))
        if not suffix and asset.size > limit:
            raise UpdateError("Image does not fit the system partition or the available space in /run.")

        stage = Path(tempfile.mkdtemp(prefix="sirius-kernel-update.", dir=RUN))
        try:
            image = stage / "kernel.img"
            payload = source
            if asset.url:
                payload = stage / "release.tar" if suffix else image
                print(f"Downloading {asset.name}...", flush=True)
                download(asset, payload, use_proxy)
            if suffix:
                print("Extracting the kernel image...", flush=True)
                extract_image(payload, suffix, image, limit)
                if asset.url:
                    payload.unlink()
            elif source is not None:
                with source.open("rb") as raw_image:
                    copy_image(raw_image, image, limit)

            size = image.stat().st_size
            if not 0 < size <= limit:
                raise UpdateError("The staged image does not fit the system partition or /run.")
            if not suffix and size != asset.size:
                raise UpdateError("The staged image size changed.")
            version = validate_image(image, stage / "check", release_tag)
            if suffix and source is not None:
                print(f"Image version: {version}")

            busybox = stage / "bin/busybox"
            busybox.parent.mkdir()
            extract_busybox(STORE / INITRD_PATH, busybox)
            subprocess.run((busybox, "true"), check=True)
            shutdown = stage / "shutdown"
            shutdown.write_text(SHUTDOWN, encoding="utf-8")
            shutdown.chmod(0o755)

            publish_stage(stage)
            stage = EXITRD
            if choice == "y":
                print("Kernel update staged. Rebooting to install it on system.", flush=True)
                subprocess.run(("systemctl", "reboot"), check=True)
            else:
                print("Kernel update staged. Run sudo reboot when ready to install it.")
        except BaseException:
            mountpoint = stage / "check"
            if mountpoint.is_mount():
                subprocess.run(("umount", mountpoint), check=True)
            shutil.rmtree(stage)
            raise


def confirm():
    while True:
        try:
            choice = input("Update? [n] No, [y] Reboot now, [l] Reboot later (default n): ").lower()
        except EOFError:
            return "n"
        if choice in ("", "n", "y", "l"):
            return choice or "n"


def display_size(size):
    if size < 1024:
        return f"{size}B"
    for unit in ("KiB", "MiB", "GiB", "TiB"):
        size /= 1024
        if size < 1024:
            break
    return f"{size:.1f}{unit}"


def main(args):
    usage = f"Usage: sudo {PROGRAM} [-p | -f FILE | FILE]"
    filename = None
    use_proxy = args == ["-p"]
    if args in (["-h"], ["--help"]):
        print(usage)
        print("Without FILE, check the latest GitHub release. FILE can be an ext4 image or a tar archive.")
        print(f"-p downloads the release asset via {GITHUB_PROXY_PREFIX} and queries the GitHub API directly.")
        return 0
    if len(args) == 1 and args[0] and not args[0].startswith("-"):
        filename = args[0]  # Legacy positional form.
    elif len(args) == 2 and args[0] == "-f" and args[1]:
        filename = args[1]
    elif args and not use_proxy:
        print(usage, file=sys.stderr)
        return 2

    current = read_version(STORE / VERSION_PATH)
    print(f"Current version: {current}")
    source = None
    tag = None
    if filename is not None:
        source = Path(filename).resolve()
        if not source.is_file() or not os.access(source, os.R_OK):
            raise UpdateError("The input must be a readable image file.")
        asset = Asset(source.name, source.stat().st_size)
    else:
        try:
            tag, asset = latest_release()
        except (UpdateError, OSError, HTTPException, ValueError, KeyError, TypeError, AttributeError) as error:
            raise UpdateError(f"GitHub release lookup failed. Use -f for a local image. {error}") from error
        print(f"GitHub release: {tag}")
        if current != "unknown" and Version.matches(current, tag):
            print("This version is already installed.")
            return 0
        if asset is None:
            raise UpdateError("The latest release has no supported kernel image or tar archive. "
                              "Extract legacy archives and use -f.")

    suffix = archive_suffix(asset.name)
    if source is not None and not suffix:
        if not is_ext4(source):
            raise UpdateError("Expected the raw ext4 kernel image or a supported tar archive.")
        print(f"Image version: {image_version(source)}")
    if type(asset.size) is not int or asset.size <= 0:
        raise UpdateError("Invalid kernel update file size.")
    print(f"File: {asset.name} ({display_size(asset.size)})")
    choice = confirm()
    if choice != "n":
        prepare_update(source, asset, suffix, tag, choice, use_proxy=use_proxy)
    return 0


if __name__ == "__main__":
    os.environ["PATH"] = "/usr/sbin:/usr/bin:/sbin:/bin"
    os.umask(0o077)
    try:
        sys.exit(main(sys.argv[1:]))
    except KeyboardInterrupt:
        sys.exit(130)
    except (UpdateError, OSError, HTTPException, subprocess.CalledProcessError,
            tarfile.TarError, EOFError, ValueError, RuntimeError) as error:
        sys.exit(f"{PROGRAM}: {error}")
