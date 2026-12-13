#!/usr/bin/env python3
"""Test build paths and failure cleanup without apt, sudo privileges or mounts."""
import importlib.util
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import patch

REPO = Path(__file__).resolve().parents[1]
SCRATCH = REPO / "workspace/build/tmp"
KERNEL_SPEC = importlib.util.spec_from_file_location("sirius_build_kernel_img", REPO / "kernel/build-kernel-img.py")
kernel_build = importlib.util.module_from_spec(KERNEL_SPEC)
with patch.object(sys, "dont_write_bytecode", True):
    KERNEL_SPEC.loader.exec_module(kernel_build)

BUILD_STUB = '''#!/bin/bash
set -eu
flavor=${0##*build-}
flavor=${flavor%.sh}
mkdir -p "$SIRIUS_WORK/debian-trixie-$flavor"
echo "$SIRIUS_WORK" > "$TEST_TRACE/work"
echo "${TMPDIR-unset}" > "$TEST_TRACE/build-tmpdir"
echo "build-$flavor"
[ "${TEST_FAIL-}" != build ] || exit 42
'''
PACK_STUB = '''#!/bin/bash
set -eu
test -d "$1"
echo "$TMPDIR" > "$TEST_TRACE/pack-tmpdir"
echo "pack"
[ "${TEST_FAIL-}" != pack ] || exit 43
echo image > "$2/$3.simg"
'''
PACK_TOOL = '''#!/usr/bin/env python3
import json, os, sys
from pathlib import Path
name = Path(sys.argv[0]).name
args = sys.argv[1:]
trace = Path(os.environ['TEST_TRACE'])
with (trace / 'calls').open('a') as f:
    f.write(json.dumps([name, args]) + '\\n')
if name == 'truncate':
    Path(args[-1]).write_text('raw')
elif name == 'mount':
    (trace / 'mounted').write_text(args[-1])
elif name == 'umount':
    if os.environ.get('TEST_FAIL') == 'umount': sys.exit(9)
    (trace / 'mounted').unlink()
elif name == 'cp' and os.environ.get('TEST_FAIL') == 'copy':
    sys.exit(7)
elif name == 'img2simg':
    if os.environ.get('TEST_FAIL') == 'image': sys.exit(8)
    Path(args[1]).write_text('image')
'''


def executable(path, text):
    path.write_text(text)
    path.chmod(0o755)


class BuildTests(unittest.TestCase):
    def run_build(self, *args, fail='', mount='', as_root=False):
        with tempfile.TemporaryDirectory(prefix='build-cli-', dir=SCRATCH) as name:
            root = Path(name)
            bin_dir = root / 'bin'
            trace = root / 'trace'
            for d in (bin_dir, trace, root / 'rootfs', root / 'scratch/base'):
                d.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(REPO / 'build.sh', root / 'build.sh')
            for flavor in ('gnome', 'server'):
                executable(root / f'rootfs/build-{flavor}.sh', BUILD_STUB)
            executable(root / 'rootfs/pack-image.sh', PACK_STUB)
            executable(bin_dir / 'sudo', '#!/bin/sh\nexec "$@"\n')
            executable(bin_dir / 'uname', '#!/bin/sh\necho aarch64\n')
            executable(bin_dir / 'id', '''#!/bin/sh
if [ "$1" = -u ] && [ "$TEST_AS_ROOT" = 1 ]; then echo 0
else exec /usr/bin/id "$@"; fi
''')
            executable(bin_dir / 'findmnt', '''#!/bin/sh
case "$TEST_MOUNT" in
  child) echo "$SIRIUS_WORK/debian-trixie-gnome/dev" ;;
  root) echo "$SIRIUS_WORK" ;;
  error) exit 1 ;;
  *) echo / ;;
esac
''')
            env = dict(os.environ, PATH=f'{bin_dir}:{os.environ["PATH"]}',
                       SCRATCH=str(root / 'scratch'), OUT_DIR=str(root / 'images'),
                       SIRIUS_BASE=str(root / 'scratch/base'), TAG='test',
                       TEST_TRACE=str(trace), TEST_FAIL=fail, TEST_MOUNT=mount,
                       TEST_AS_ROOT=str(int(as_root)))
            for key in ('SIRIUS_WORK', 'TMPDIR', 'SUDO_UID', 'SUDO_GID'):
                env.pop(key, None)
            result = subprocess.run(['bash', str(root / 'build.sh'), *args], env=env,
                                    capture_output=True, text=True, timeout=10)
            work_file = trace / 'work'
            work = Path(work_file.read_text().strip()) if work_file.exists() else None
            log_files = list((root / 'scratch').glob('logs/*.log'))
            report = dict(result=result, work=work,
                          retained=work.exists() if work else False,
                          build_tmp=(trace / 'build-tmpdir').read_text().strip() if work else None,
                          pack_tmp=(trace / 'pack-tmpdir').read_text().strip()
                          if (trace / 'pack-tmpdir').exists() else None,
                          logs=[p.read_text() for p in log_files],
                          images=[p.name for p in (root / 'images').glob('*.simg')])
            # Failure/leftover-mount tests deliberately retain a directory;
            # mocks never mount anything, so only our own fixture is removed.
            if work and work.parent == Path('/tmp') and work.name.startswith('sirius-rootfs.'):
                if work.exists():
                    shutil.rmtree(work)
            return report

    def test_default_tmp_builds_both_flavors_and_cleans_work(self):
        for flavor in ('gnome', 'server'):
            with self.subTest(flavor=flavor):
                r = self.run_build(f'rootfs-{flavor}')
                self.assertEqual(r['result'].returncode, 0, r['result'].stderr)
                self.assertEqual(r['work'].parent, Path('/tmp'))
                self.assertFalse(r['retained'])
                self.assertEqual(r['build_tmp'], 'unset')
                self.assertEqual(r['pack_tmp'], str(r['work'] / 'tmp'))
                self.assertEqual(r['images'], [f'debian-trixie-sirius-{flavor}-test.simg'])
                self.assertIn('pack', r['logs'][0])

    def test_no_tmp_before_or_after_target_retains_workspace(self):
        for args in [('--no-tmp', 'rootfs-gnome'), ('rootfs-server', '--no-tmp')]:
            with self.subTest(args=args):
                r = self.run_build(*args)
                self.assertEqual(r['result'].returncode, 0, r['result'].stderr)
                self.assertEqual(r['work'].name, 'rootfs')
                self.assertEqual(r['work'].parent.name, 'scratch')
                self.assertTrue(r['retained'])

    def test_explicit_tmp_overrides_previous_option(self):
        r = self.run_build('--no-tmp', 'rootfs-gnome', '--tmp')
        self.assertEqual(r['result'].returncode, 0, r['result'].stderr)
        self.assertEqual(r['work'].parent, Path('/tmp'))
        self.assertFalse(r['retained'])

    def test_failure_retains_work_and_logs(self):
        for failure, code in [('build', 42), ('pack', 43)]:
            with self.subTest(failure=failure):
                r = self.run_build('rootfs-gnome', fail=failure)
                self.assertEqual(r['result'].returncode, code, r['result'].stderr)
                self.assertTrue(r['retained'])
                self.assertTrue(r['logs'])
                self.assertEqual(r['images'], [])
                self.assertIn(str(r['work']), r['result'].stderr)

    def test_mount_or_unreadable_mount_table_prevents_cleanup(self):
        for mount in ('child', 'root', 'error'):
            with self.subTest(mount=mount):
                r = self.run_build('rootfs-gnome', mount=mount)
                self.assertEqual(r['result'].returncode, 0, r['result'].stderr)
                self.assertTrue(r['retained'])
                self.assertIn('保留', r['result'].stderr)

    def test_sudo_entry_drops_host_tmpdir(self):
        r = self.run_build('rootfs-gnome', as_root=True)
        self.assertEqual(r['result'].returncode, 0, r['result'].stderr)
        self.assertEqual(r['build_tmp'], 'unset')

    def test_help_and_invalid_arguments_do_not_start_build(self):
        for args, code in [(('--help',), 0), (('--invalid',), 2),
                           (('rootfs-gnome', 'rootfs-server'), 2)]:
            with self.subTest(args=args):
                r = self.run_build(*args)
                self.assertEqual(r['result'].returncode, code)
                self.assertIsNone(r['work'])


class CameraRootfsTests(unittest.TestCase):
    def test_ipa_and_pipewire_packages_with_independent_backports(self):
        with tempfile.TemporaryDirectory(prefix='camera-apt-', dir=SCRATCH) as name:
            apt = Path(name) / 'etc/apt'
            (apt / 'sources.list.d').mkdir(parents=True)
            prefs = apt / 'preferences.d'
            for camera, mesa in ((1, 1), (0, 1), (1, 0), (0, 0)):
                with self.subTest(camera=camera, mesa=mesa):
                    env = dict(os.environ, R=name, SIRIUS_MESA_BACKPORTS=str(mesa),
                               SIRIUS_CAMERA_BACKPORTS=str(camera))
                    env.pop('SIRIUS_BASE_PKGS', None)
                    packages = subprocess.check_output([
                        'bash', '-ec', '. rootfs/sirius-device.sh; sirius_apt_mirror; '
                        'echo "$SIRIUS_BASE_PKGS"'
                    ], cwd=REPO, text=True, env=env).split()
                    self.assertIn('libcamera-ipa', packages)
                    self.assertIn('libspa-0.2-libcamera', packages)
                    self.assertIn('libvulkan1', packages)
                    self.assertEqual((apt / 'sources.list').read_text().count('trixie-backports'),
                                     int(camera or mesa))
                    self.assertEqual((prefs / 'sirius-mesa-backports').exists(), bool(mesa))
                    pin = prefs / 'sirius-camera-backports'
                    self.assertEqual(pin.exists(), bool(camera))
                    if camera:
                        self.assertIn('Package: src:libcamera src:pipewire', pin.read_text())

    def test_direct_libcamera_clients_find_generated_profiles(self):
        etc = REPO / 'rootfs/overlay/etc'
        for sensor in ('imx363', 's5k5e8yx', 's5k2t7sp'):
            profile = Path(f'libcamera/ipa/simple/{sensor}.yaml')
            self.assertEqual((etc / profile).readlink(), Path('/run/sirius-glue') / profile)


class KernelIspTests(unittest.TestCase):
    kernel = Path(os.environ.get('KERNEL_SRC') or REPO / 'kernel/linux-sirius').resolve()
    driver = kernel / 'drivers/media/platform/qcom/sirius-icp'

    def setUp(self):
        directory = tempfile.TemporaryDirectory(prefix='build-isp-', dir=SCRATCH)
        self.addCleanup(directory.cleanup)
        self.work = Path(directory.name)

    @unittest.skipUnless(shutil.which('cc'), 'requires a host C compiler')
    def test_icp_protocol_and_dma_geometry(self):
        if not self.driver.is_dir():
            self.skipTest('requires the linux-sirius submodule')
        test = self.work / 'test-protocol'
        # Use the host's exported Linux headers for common types.
        subprocess.run(['cc', '-idirafter', self.kernel / 'include/uapi',
                        '-Wall', '-Wextra', '-Werror', 'protocol.c', 'tests/protocol.c', '-o', test],
                       cwd=self.driver, check=True, env=dict(os.environ, TMPDIR=str(self.work)))
        subprocess.run([test], check=True)

    def test_modules_installed_in_one_kernel_pass(self):
        stage = self.work / 'tree'
        (stage / 'lib/modules/test-release').mkdir(parents=True)
        with patch.object(kernel_build, 'run') as run:
            kernel_build.stage_modules(stage, self.kernel, 'depmod')
        install, index = [c.args for c in run.call_args_list]
        self.assertIn(f'INSTALL_MOD_PATH={stage}', install)
        self.assertEqual(install[-1], 'modules_install')
        self.assertFalse(any(str(arg).startswith(('M=', 'MO=')) for arg in install))
        self.assertEqual(index, ('depmod', '-b', stage, '-a', 'test-release'))

    @unittest.skipUnless(shutil.which('modinfo'), 'requires kmod')
    def test_sirius_icp_is_an_in_tree_module(self):
        if not (self.kernel / 'modules.order').is_file():
            self.skipTest('requires the built Sirius kernel modules')
        module = self.driver / 'sirius_icp.ko'
        self.assertTrue(module.is_file())
        for key, value in [('intree', 'Y'), ('firmware', kernel_build.ICP_FIRMWARE)]:
            self.assertEqual(subprocess.check_output(
                ['modinfo', '-F', key, module], text=True).strip(), value)

    @unittest.skipUnless(shutil.which('modinfo'), 'requires kmod')
    def test_samsung_camera_module(self):
        if not (self.kernel / 'modules.order').is_file():
            self.skipTest('requires the built Sirius kernel modules')
        module = self.kernel / 'drivers/media/i2c/s5k-sirius.ko'
        aliases = subprocess.check_output(['modinfo', '-F', 'alias', module], text=True)
        for model in ('s5k2t7sp', 's5k5e8yx'):
            self.assertIn(f'Csamsung,{model}', aliases)
        self.assertEqual(subprocess.check_output(
            ['modinfo', '-F', 'firmware', module], text=True).strip(),
            'qcom/sdm710/sirius/s5k2t7sp.bin')

    def test_factory_firmware_links(self):
        firmware = self.work / 'firmware'
        kernel_build.stage_firmware(firmware)
        pyxis = kernel_build.PYXIS
        modem = Path('/mnt/sirius-modem/image')
        vendor = Path('/mnt/sirius-vendor')
        init = (REPO / 'boot/initrd/initramfs/init').read_text()
        self.assertIn('get_cmdline_param vendor_part', init)
        self.assertIn('mmcblk0p80', init)
        self.assertIn('get_cmdline_param bluetooth_part', init)
        self.assertIn('mmcblk0p36', init)
        self.assertIn('mount -t vfat -o ro,nodev,nosuid,noexec,shortname=lower "$_bt_dev" "$_root/mnt/sirius-bluetooth"', init)
        self.assertNotIn('remount,rw', (REPO / 'boot/initrd/initramfs/init_functions.sh').read_text())
        self.assertIn(f'mount -t ext4 -o ro,noload,nodev,nosuid,noexec "$_vendor_dev" "$_root{vendor}"', init)
        self.assertLess(init.index('mount -t ext4 -o ro,noload'), init.index('mount -o bind "$_root/mnt/sysmod/lib/firmware"'))
        expected = {
            'qca/crbtfw21.tlv': Path('/mnt/sirius-bluetooth/image/crbtfw21.tlv'),
            'qca/crnv21.bin': Path('/run/sirius-glue/crnv21.bin'),
            kernel_build.ICP_FIRMWARE: vendor / 'firmware/CAMERA_ICP.elf',
            'qcom/sdm710/sirius/s5k2t7sp.bin': vendor / 'lib/camera/com.qti.sensormodule.s5k2t7sp.bin',
            f'{pyxis}/ipa_fws.mbn': vendor / 'firmware/ipa_fws.mdt',
            f'{pyxis}/a615_zap.mbn': vendor / 'firmware/a615_zap.elf',
            'qcom/a630_gmu.bin': vendor / 'firmware/a630_gmu.bin',
            'tas2557_uCDSP.bin': vendor / 'firmware/tas2557_uCDSP_aac.bin',
            f'{pyxis}/Global_cal.acdb': vendor / 'etc/acdbdata/Forte/Forte_Global_cal.acdb',
            f'{pyxis}/adsp/adsp_avs_config.acdb': vendor / 'etc/acdbdata/adsp_avs_config.acdb',
            f'{kernel_build.ATH10K}/wlanmdsp.mbn': modem / 'wlanmdsp.mbn',
            f'{pyxis}/wlan_pd.jsn': modem / 'modemuw.jsn',
            f'{pyxis}/modem_root_pd.jsn': modem / 'modemr.jsn',
            f'{pyxis}/cdsp_root_pd.jsn': modem / 'cdspr.jsn',
            kernel_build.TAS_CAL: Path('/run/sirius-glue/tas2557_cal.bin'),
        }
        for i in range(5):
            name = f'ipa_fws.b{i:02}'
            expected[f'{pyxis}/{name}'] = vendor / 'firmware' / name
        for name in kernel_build.VENDOR_RFSA:
            expected[f'{pyxis}/adsp/{name}'] = vendor / 'lib/rfsa/adsp' / name
        for name in kernel_build.FACTORY_DSP_ADSP:
            expected[f'{pyxis}/adsp/{name}'] = Path('/mnt/sirius-dsp/adsp') / name
        # The ADSP search directory must contain only factory links.
        adsp = firmware / pyxis / 'adsp'
        self.assertEqual({p.name for p in adsp.iterdir()},
                         {Path(dest).name for dest in expected if dest.startswith(f'{pyxis}/adsp/')})
        for dest, target in expected.items():
            with self.subTest(dest=dest):
                self.assertEqual((firmware / dest).readlink(), target)
        self.assertEqual(len(list((firmware / 'qcom/sdm710/sirius').glob('Forte_*.acdb'))), 7)
        self.assertFalse((firmware / 'qcom/a630_sqe.fw').is_symlink())
        self.assertEqual({str(p.relative_to(firmware)) for p in firmware.rglob('*')
                          if not p.is_symlink() and p.is_file()}, set(kernel_build.FIRMWARE_FILES))

    @unittest.skipUnless(shutil.which('fdtget'), 'requires fdtget')
    def test_native_dtb_resolves_icp_providers_and_keeps_camss(self):
        output = self.kernel / 'arch/arm64/boot/dts/qcom' / kernel_build.DTB
        if not output.is_file():
            self.skipTest('requires the built Sirius DTB')

        def cells(dtb, node, prop):
            return subprocess.check_output(
                ['fdtget', '-t', 'x', dtb, '/soc@0/' + node, prop], text=True).split()

        icp = 'icp@ac10000'
        smmu, = cells(output, 'iommu@15000000', 'phandle')
        icp_streams = cells(output, icp, 'iommus')
        self.assertEqual(icp_streams[::3], [smmu] * 5)
        self.assertEqual(icp_streams[1::3], ['107a', '1020', '1040', '1030', '1050'])
        self.assertEqual(icp_streams[2::3], ['0', '8', '8', '0', '0'])
        self.assertEqual(cells(output, 'isp@acb3000', 'iommus')[1::3],
                         ['808', '810', 'c08', 'c10'])
        camcc, = cells(output, 'clock-controller@ad00000', 'phandle')
        self.assertEqual(cells(output, icp, 'power-domains')[::2], [camcc] * 4)
        self.assertEqual(len(cells(output, icp, 'clocks')), 38)
        name = subprocess.check_output(
            ['fdtget', output, '/soc@0/' + icp, 'firmware-name'], text=True).strip()
        self.assertEqual(name, kernel_build.ICP_FIRMWARE)

        cci0 = 'cci@ac4a000/i2c-bus@0/'
        cci1 = 'cci@ac4a000/i2c-bus@1/'
        for eeprom in (cci0 + 'eeprom@54', cci1 + 'eeprom@51'):
            self.assertEqual(cells(output, eeprom, 'read-only'), [])
        lens = cci0 + 'camera-lens@c'
        layout = cci0 + 'eeprom@54/nvmem-layout/'
        self.assertEqual(cells(output, cci0 + 'camera@10', 'lens-focus'),
                         cells(output, lens, 'phandle'))
        self.assertEqual(cells(output, lens, 'nvmem-cells'),
                         cells(output, layout + 'focus-range@44', 'phandle'))
        self.assertEqual(cells(output, layout + 'focus-range@44', 'reg'), ['44', '4'])
        self.assertEqual(cells(output, cci0 + 'camera@10', 'nvmem-cells'),
                         cells(output, layout + 'module-id@9', 'phandle'))
        self.assertEqual(cells(output, cci0 + 'camera@10', 'xiaomi,lens-module-id'), ['23'])

        for bus, addr, phy, lanes, reset in (
            (0, '10', 0, 4, 30), (1, '18', 1, 2, 23), (1, '2d', 2, 4, 9),
        ):
            with self.subTest(sensor=addr):
                node = f'cci@ac4a000/i2c-bus@{bus}/camera@{addr}'
                tx = node + '/port/endpoint'
                rx = f'isp@acb3000/ports/port@{phy}/endpoint'
                self.assertEqual(cells(output, node, 'reset-gpios')[1:], [f'{reset:x}', '1'])
                self.assertEqual(cells(output, node, 'clocks')[0], camcc)
                self.assertEqual(cells(output, node, 'assigned-clock-rates'), [f'{24000000:x}'])
                self.assertEqual(len(cells(output, tx, 'data-lanes')), lanes)
                self.assertEqual(cells(output, rx, 'data-lanes'), list(map(str, range(lanes))))
                for a, b in ((tx, rx), (rx, tx)):
                    self.assertEqual(cells(output, a, 'remote-endpoint'), cells(output, b, 'phandle'))


class KernelArchiveTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(prefix='build-kernel-', dir=SCRATCH)
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)

    def test_bionic_runtime_layout(self):
        runtime = self.root / 'glue/bionic'
        runtime.parent.mkdir()
        kernel_build.stage_bionic(runtime)
        self.assertEqual({p.name for p in runtime.iterdir()}, {'bin', 'lib', 'notices', 'vendor'})
        self.assertEqual({p.name for p in (runtime / 'bin').iterdir()}, {'linker'})
        self.assertTrue(os.access(runtime / 'bin/linker', os.X_OK))
        for name in ('libc.so', 'libdl.so', 'libm.so', 'libc++.so', 'libprotobuf-cpp-full.so'):
            self.assertTrue((runtime / 'lib' / name).is_file(), name)
        for name in ('runtime.html.gz', 'vndk.current.html.gz', 'libprotobuf-cpp-full.so.txt'):
            self.assertTrue((runtime / 'notices' / name).is_file(), name)
        self.assertEqual((runtime / 'vendor').readlink(), Path('/mnt/sirius-vendor'))

    def test_archive_replaces_previous_file_and_contains_only_image(self):
        for directory, image_name, archive_name in (
            ('build', 'kernel-3.1+.img', 'kernel-3.1+.tar.xz'),
            ('custom output', 'sirius test.img', 'sirius test.tar.xz'),
        ):
            with self.subTest(image=image_name):
                output = self.root / directory
                output.mkdir()
                image = output / image_name
                archive = output / archive_name
                payload = b'kernel image\0\xff'
                image.write_bytes(payload)
                archive.write_bytes(b'previous archive')
                with (patch.dict(os.environ, {'SUDO_UID': '1234', 'SUDO_GID': '5678'}),
                      patch.object(kernel_build.os, 'geteuid', return_value=0),
                      patch.object(kernel_build.os, 'chown') as chown):
                    self.assertEqual(kernel_build.export_archive(image), archive)
                chown.assert_called_once()
                temporary, uid, gid = chown.call_args.args
                self.assertEqual((temporary.parent, uid, gid), (output, 1234, 5678))
                self.assertNotEqual(temporary, archive)
                self.assertEqual(stat.S_IMODE(archive.stat().st_mode), 0o644)
                self.assertEqual(set(output.iterdir()), {image, archive})
                with tarfile.open(archive, 'r:xz') as tar:
                    member, = tar.getmembers()
                    self.assertEqual(member.name, image_name)
                    self.assertTrue(member.isfile())
                    with tar.extractfile(member) as archived_image:
                        self.assertEqual(archived_image.read(), payload)

    def test_failed_compression_cleans_temporary_file_and_keeps_previous_archive(self):
        image = self.root / 'kernel-3.1.img'
        archive = self.root / 'kernel-3.1.tar.xz'
        image.write_bytes(b'kernel image')
        archive.write_bytes(b'previous archive')

        def fail_compression(*args, stdout):
            stdout.write(b'partial archive')
            raise subprocess.CalledProcessError(2, args)

        with (patch.object(kernel_build, 'run', side_effect=fail_compression),
              self.assertRaises(subprocess.CalledProcessError)):
            kernel_build.export_archive(image)
        self.assertEqual(archive.read_bytes(), b'previous archive')
        self.assertEqual(set(self.root.iterdir()), {image, archive})


class PackTests(unittest.TestCase):
    def test_pack_paths_and_cleanup_on_failures(self):
        for failure, code in [('', 0), ('copy', 7), ('image', 8), ('umount', 9)]:
            with self.subTest(failure=failure), tempfile.TemporaryDirectory(
                    prefix='build-pack-', dir=SCRATCH) as name:
                root = Path(name)
                for d in ('bin', 'tree', 'output', 'tmp', 'trace'):
                    (root / d).mkdir()
                for tool in ('truncate', 'mkfs.f2fs', 'mount', 'umount', 'cp',
                             'fsck.f2fs', 'img2simg'):
                    executable(root / 'bin' / tool, PACK_TOOL)
                executable(root / 'bin/sudo', '#!/bin/sh\nexec "$@"\n')
                env = dict(os.environ, PATH=f'{root / "bin"}:{os.environ["PATH"]}',
                           TMPDIR=str(root / 'tmp'), TEST_TRACE=str(root / 'trace'),
                           TEST_FAIL=failure)
                result = subprocess.run(['bash', str(REPO / 'rootfs/pack-image.sh'),
                                         str(root / 'tree'), str(root / 'output'), 'test'],
                                        env=env, capture_output=True, text=True, timeout=10)
                self.assertEqual(result.returncode, code, result.stderr)
                calls = [json.loads(line) for line in (root / 'trace/calls').read_text().splitlines()]
                raw = Path(next(args[-1] for cmd, args in calls if cmd == 'truncate'))
                self.assertEqual(raw.parent.parent, root / 'tmp')
                self.assertEqual((root / 'output/test.simg').exists(), not failure)
                if failure == 'umount':
                    self.assertTrue(raw.exists())
                    self.assertTrue((root / 'trace/mounted').exists())
                else:
                    self.assertFalse(raw.parent.exists())
                    self.assertFalse((root / 'trace/mounted').exists())


if __name__ == '__main__':
    SCRATCH.mkdir(parents=True, exist_ok=True)
    unittest.main()
