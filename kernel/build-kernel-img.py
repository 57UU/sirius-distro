#!/usr/bin/env python3
"""Assemble the Sirius system image and its release archive.

The build entry point is ``./build.sh kernel``. KERNEL_SRC, INITRD, GLUE,
OUT, OUT_DIR, IMG_SIZE, IMG_LABEL, ARCH, CROSS_COMPILE, DEPMOD and MKFS
can override their usual build defaults.
"""

import hashlib
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import sys
from tempfile import NamedTemporaryFile, TemporaryDirectory


DISTRO = Path(__file__).resolve().parent.parent
FIRMWARE = DISTRO / "firmware"
PYXIS = "qcom/sdm710/pyxis"
ATH10K = "ath10k/WCN3990/hw1.0"
FACTORY_MODEM = Path("/mnt/sirius-modem/image")
FACTORY_DSP = Path("/mnt/sirius-dsp/adsp")
ICP_FIRMWARE = "qcom/sdm710/sirius/CAMERA_ICP.elf"
FACTORY_VENDOR = Path("/run/sirius/isp/vendor")
DTB = "sdm710-xiaomi-sirius.dtb"

FIRMWARE_FILES = {
    f"{PYXIS}/a615_zap.mbn": "gpu/a615_zap.mbn",
    "qcom/a630_sqe.fw": "gpu/a630_sqe.fw",
    "qcom/a630_gmu.bin": "gpu/a630_gmu.bin",
    f"{PYXIS}/ipa_fws.mbn": "ipa-sirius/ipa_fws.mbn",
    f"{PYXIS}/cdspr.jsn": "cdsp-sirius/cdspr.jsn",
    "st_fts_v521.ftb": "touch/st_fts_v521.ftb",
    f"{PYXIS}/Global_cal.acdb": "acdb/Forte_Global_cal.acdb",
    "tas2557_uCDSP.bin": "tas2557/tas2557_uCDSP.bin",
    "ti/tas2557/tas2557_cal.bin": "tas2557/tas2557_cal.bin.sirius",
    f"{ATH10K}/firmware-5.bin": "ath10k/firmware-5.bin.WCN3990",
    f"{ATH10K}/wlanmdsp.mbn": "ath10k/wlanmdsp.mbn.WCN3990",
    "qca/crbtfw21.tlv": "qca/ubuntu25-crbtfw21.tlv",
    "qca/crnv21.bin": "qca/crnv21.bin.sirius",
    "regulatory.db": "regdb/regulatory.db",
    "regulatory.db.p7s": "regdb/regulatory.db.p7s",
}

FACTORY_SEGMENTS = {
    "modem": (*range(13), *range(14, 18), *range(19, 30)),
    "adsp": range(30),
    "cdsp": (*range(7), 8, 10),
    "venus": range(5),
}

FACTORY_DSP_ADSP = (
    "AlacDecoderModule.so.1",
    "ApeDecoderModule.so.1",
    "AudioSphereModule.so.1",
    "CFCMModule.so.1",
    "CeltModule.so.1",
    "EtsiAmrWbPlusDecModule.so.1",
    "EtsiEaacPlusEncAndCmnModule.so.1",
    "FlacDecoderModule.so.1",
    "HeaacDecoderModule.so.1",
    "LdacModule.so.1",
    "MIC2AMBModule.so.1",
    "SAPlusCmnModule.so.1",
    "VorbisDecoderModule.so.1",
    "WmaProDecoderModule.so.1",
    "WmaStdDecoderModule.so.1",
    "capi_v2_voice_imc_rx.so.1",
    "capi_v2_voice_imc_tx.so.1",
    "cellinfo_tools.so",
    "chre_app_coverage.so",
    "chre_app_coverage2.so",
    "chre_app_oem.so",
    "chre_app_sensor_cfg.so",
    "chre_drv_bt.so",
    "chre_drv_gf.so",
    "chre_drv_loc.so",
    "chre_drv_modem.so",
    "chre_drv_wifi.so",
    "chre_pal.so",
    "fastrpc_shell_0",
    "fluence_voiceplus_module.so.1",
    "libFastRPC_UTF_Forward_skel.so",
    "libchre_slpi_skel.so",
    "libstabilitydomain_skel.so",
    "libsysmon_skel.so",
    "libsysmondomain_skel.so",
    "mmecns_module.so.1",
)

FIRMWARE_MD5 = {
    f"{ATH10K}/firmware-5.bin": "d16e3444f68ee48c548a891b9f9279e1",
    f"{ATH10K}/wlanmdsp.mbn": "259b4f9e4aef57a5051f27a201653262",
    "qcom/a630_sqe.fw": "9f2540d789d9fd4699a566d97fcabded",
    "qcom/a630_gmu.bin": "ab20135f7adf48e0f344282a37da80e4",
    "qca/crbtfw21.tlv": "a590087df8f7ba34053956e9b5243bc9",
    f"{PYXIS}/ipa_fws.mbn": "4f3c8cac8e681948b1a3235163a3fa9f",
    "qca/crnv21.bin": "3947c734ced07630d9c2c4ba48f72157",
}


def image_version(changelog: Path) -> str:
    text = re.sub(r"<!--.*?(?:-->|\Z)", "", changelog.read_text(), flags=re.DOTALL)
    sections = re.split(r"(?m)^[ \t]*##[ \t]+", text)[1:]
    release = None
    pending = False
    for section in sections:
        title, _, body = section.partition("\n")
        words = title.split()
        if not words:
            continue
        heading = words[0].removeprefix("[").split("]", 1)[0]
        if heading.lower() == "unreleased":
            pending |= any(
                line.strip(" \t_*+-") and not re.match(r"\s*#+(?:\s|$)", line)
                for line in body.splitlines()
            )
        elif release is None:
            match = re.fullmatch(r"[vV]?(\d+\.\d+(?:\.\d+)?(?:[-+][A-Za-z0-9][A-Za-z0-9.+-]*)?)", heading)
            if match:
                release = match[1]
    if release is None:
        raise ValueError(f"{changelog}: no numbered release heading")
    return release + ("+" if pending else "")


def run(*args, **kwargs):
    return subprocess.run(args, check=True, **kwargs)


def install(source, destination):
    destination.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(source, destination)
    destination.chmod(0o644)


def stage_modules(stage, kernel, depmod):
    arch = os.environ.get("ARCH") or "arm64"
    default_cross = "" if platform.machine() in ("aarch64", "arm64") else "aarch64-linux-gnu-"
    cross = os.environ.get("CROSS_COMPILE", default_cross)
    print(f"=== modules_install from {kernel} ===", flush=True)
    run("make", "-C", kernel, f"ARCH={arch}", f"CROSS_COMPILE={cross}",
        f"INSTALL_MOD_PATH={stage}", "modules_install")
    versions = list((stage / "lib/modules").iterdir())
    if len(versions) != 1 or not versions[0].is_dir():
        raise ValueError("expected one kernel version from modules_install")
    print(f"=== depmod {versions[0].name} ===", flush=True)
    run(depmod, "-b", stage, "-a", versions[0].name)


def stage_firmware(firmware):
    print("=== firmware ===", flush=True)
    for destination, source in FIRMWARE_FILES.items():
        install(FIRMWARE / source, firmware / destination)

    # glue's automount supplies the stock ELF only on the target.
    icp = firmware / ICP_FIRMWARE
    icp.parent.mkdir(parents=True, exist_ok=True)
    icp.symlink_to(FACTORY_VENDOR / "firmware" / icp.name)

    pyxis = firmware / PYXIS
    for index in range(5):
        name = f"ipa_fws.b{index:02}"
        install(FIRMWARE / "ipa-sirius" / name, pyxis / name)

    # Linux and the device daemons keep their existing firmware paths.
    for name, segments in FACTORY_SEGMENTS.items():
        (pyxis / f"{name}.mbn").symlink_to(FACTORY_MODEM / f"{name}.mdt")
        for index in segments:
            segment = f"{name}.b{index:02}"
            (pyxis / segment).symlink_to(FACTORY_MODEM / segment)
    for name in ("mba.mbn", "wlanmdsp.mbn", "qdsp6m.qdb", "modem_pr"):
        (pyxis / name).symlink_to(FACTORY_MODEM / name)
    (firmware / ATH10K / "board.bin").symlink_to(FACTORY_MODEM / "bdf_e2.bin")

    for pattern, destination in (("pyxis-phone/*.jsn", pyxis),
                                 ("acdb/Forte/*.acdb", firmware / "qcom/sdm710/sirius")):
        sources = sorted(FIRMWARE.glob(pattern))
        if not sources:
            raise ValueError(f"missing firmware matching {pattern}")
        for source in sources:
            install(source, destination / source.name)
    adsp_dir = pyxis / "adsp"
    shutil.copytree(FIRMWARE / "rfsa-adsp", adsp_dir, symlinks=True, dirs_exist_ok=True)
    install(FIRMWARE / "acdb/adsp_avs_config.acdb", adsp_dir / "adsp_avs_config.acdb")
    for name in FACTORY_DSP_ADSP:
        (adsp_dir / name).symlink_to(FACTORY_DSP / name)

    for name, expected in FIRMWARE_MD5.items():
        if hashlib.md5((firmware / name).read_bytes(), usedforsecurity=False).hexdigest() != expected:
            raise ValueError(f"md5 mismatch: {name}")


def stage_glue(source, glue):
    print("=== glue: kernel-coupled userspace layer ===", flush=True)
    shutil.copytree(source, glue, symlinks=True,
                    ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    for pattern, mode in (
        ("bin/*", 0o755),
        ("scripts/*", 0o755),
        ("isp/*.py", 0o644),
        ("lib/*.so.*", 0o644),
        ("bin/README.md", 0o644),
        ("run/NetworkManager/system-connections/*.nmconnection", 0o600),
        ("units/*.service", 0o644),
        ("units/*.timer", 0o644),
        ("units/*.d/*.conf", 0o644),
        ("ABI", 0o644),
    ):
        for path in glue.glob(pattern):
            if not path.is_symlink():
                path.chmod(mode)

    patched = 0
    for directory, rpath in (("bin", "$ORIGIN/../lib"), ("lib", "$ORIGIN")):
        for path in sorted((glue / directory).iterdir()):
            if path.is_symlink() or not path.is_file():
                continue
            with path.open("rb") as binary:
                if binary.read(4) != b"\x7fELF":
                    continue
            run("patchelf", "--set-rpath", rpath, path)
            patched += 1
    if not patched:
        raise ValueError("glue contains no ELF files to patch")
    print(f"glue RPATH: patched {patched} ELF files", flush=True)
    manifest = glue / "manifest"
    run("bash", DISTRO / "kernel/gen-glue-manifest.sh", source, manifest)


def stage_boot(boot, kernel, initrd, version):
    print(f"=== boot payload for Sirius {version} ===", flush=True)
    install(kernel / "arch/arm64/boot/Image", boot / "Image")
    install(kernel / "arch/arm64/boot/dts/qcom" / DTB, boot / "dtb" / DTB)
    install(initrd, boot / "initrd.cpio.gz")
    # The same ARM64 Image serves EFI and extlinux.
    (boot / "efi").mkdir()
    os.link(boot / "Image", boot / "efi/BOOTAA64.EFI")
    (boot / "sirius-version").write_text(version + "\n")

    bootargs = (DISTRO / "boot/bootargs").read_text().rstrip("\n")
    template = (DISTRO / "boot/extlinux.conf").read_text()
    (boot / "extlinux").mkdir()
    (boot / "extlinux/extlinux.conf").write_text(template.replace("@BOOTARGS@", bootargs))
    (boot / "sirius-version").chmod(0o644)
    (boot / "extlinux/extlinux.conf").chmod(0o644)


def set_output_permissions(path):
    uid = os.environ.get("SUDO_UID")
    if os.geteuid() == 0 and uid:
        gid = os.environ.get("SUDO_GID") or uid
        os.chown(path, int(uid), int(gid))
    path.chmod(0o644)


def export_image(stage, image, output, root, mkfs):
    size = os.environ.get("IMG_SIZE")
    label = os.environ.get("IMG_LABEL") or "sirius_vendor"
    # The 4 KiB layout and small journal let resize2fs trim the read-only store.
    options = [] if size else ["-b", "4096", "-T", "default", "-J", "size=4"]
    print(f"=== mkfs {output} ({size or '384M'} before export) ===", flush=True)
    output.parent.mkdir(parents=True, exist_ok=True)
    image.touch(mode=0o600)
    try:
        # The image needs root-owned files, including NetworkManager keyfiles.
        run(*root, "chown", "-hR", "0:0", stage)
        run(*root, mkfs, *options, "-d", stage, "-L", label, image, size or "384M",
            stdout=subprocess.DEVNULL)
        if not size:
            run(*root, "resize2fs", "-M", image)
        run(*root, "e2fsck", "-n", "-f", image, stdout=subprocess.DEVNULL)
    finally:
        if root:
            run(*root, "rm", "-rf", "--", stage)

    if root:
        run(*root, "chown", f"{os.getuid()}:{os.getgid()}", image)
    set_output_permissions(image)
    run("mv", "-fT", "--", image, output)


def export_archive(image):
    archive = image.with_suffix(".tar.xz")
    print(f"=== archive {archive} ===", flush=True)
    # Keeping the temporary file beside the archive makes replacement atomic.
    compressed = NamedTemporaryFile(prefix=".kernel-archive.", dir=archive.parent, delete=False)
    temporary = Path(compressed.name)
    try:
        with compressed:
            run("tar", "-I", "xz -T0", "-cf", "-", "-C", image.parent, "--", image.name,
                stdout=compressed)
        set_output_permissions(temporary)
        os.replace(temporary, archive)
    finally:
        temporary.unlink(missing_ok=True)
    return archive


def main():
    os.environ["PATH"] = "/usr/sbin:/sbin:" + os.environ.get("PATH", "")
    version = image_version(DISTRO / "CHANGELOG.md")
    out_dir = Path(os.environ.get("OUT_DIR") or DISTRO / "build")
    output = Path(os.environ.get("OUT") or out_dir / f"kernel-{version}.img")
    scratch = Path(os.environ.get("SCRATCH") or DISTRO / "workspace/build")
    tmp_dir = Path(os.environ.get("TMPDIR") or scratch / "tmp")
    kernel = Path(os.environ.get("KERNEL_SRC") or DISTRO / "kernel/linux-sirius")
    initrd = Path(os.environ.get("INITRD") or scratch / "initrd.cpio.gz")
    glue = Path(os.environ.get("GLUE") or DISTRO / "glue")
    depmod = os.environ.get("DEPMOD") or "depmod"
    mkfs = os.environ.get("MKFS") or "mkfs.ext4"
    for directory in (kernel, FIRMWARE, glue):
        if not directory.is_dir():
            raise ValueError(f"missing directory: {directory}")
    if not initrd.is_file():
        raise ValueError(f"missing initrd {initrd} (run ./build.sh initrd first)")
    for tool in (depmod, mkfs, "patchelf", "e2fsck", "tar", "xz"):
        if shutil.which(tool) is None:
            raise ValueError(f"missing build tool: {tool}")
    if not os.environ.get("IMG_SIZE") and shutil.which("resize2fs") is None:
        raise ValueError("missing build tool: resize2fs")

    root = [] if os.geteuid() == 0 else ["sudo", "-n"]
    if root and subprocess.run([*root, "true"], stderr=subprocess.DEVNULL).returncode:
        raise ValueError("kernel image needs root: rerun as 'sudo ./build.sh kernel' or use passwordless sudo")
    tmp_dir.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix="kernel-image.", dir=tmp_dir) as work:
        work = Path(work).resolve()
        stage = work / "tree"
        stage.mkdir()
        stage_modules(stage, kernel, depmod)
        stage_firmware(stage / "lib/firmware")
        stage_glue(glue, stage / "glue")
        stage_boot(stage / "boot", kernel, initrd, f"v{version}")
        export_image(stage, work / "kernel.img", output, root, mkfs)

    archive = export_archive(output)
    run("ls", "-lh", "--", output, archive)
    print("KERNEL-IMG-DONE")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        sys.exit(f"build-kernel-img: {error}")
