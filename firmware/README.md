# Sirius 固件来源

保留小米 8 SE 原厂 `vendor`、`modem`、`dsp`、`bluetooth` 和 `persist` 分区。参考版本为 MIUI V12.5.1.0.QEBCNXM。构建机无需 Android 镜像，也无需连接手机。打包清单在 [kernel/build-kernel-img.py](../kernel/build-kernel-img.py)，[initrd](../boot/initrd/initramfs/init) 在切换根文件系统前挂载原厂分区，驱动仍按原有 `/lib/firmware/` 路径读文件。

## 设备端来源

| 来源 | 挂载位置 | 取用内容 |
|---|---|---|
| vendor，默认 mmcblk0p80 | `/mnt/sirius-vendor` | 41 个链接。前摄微码、ICP、Adreno GMU 和 ZAP、IPA、TAS2557 功放、ACDB 和 21 个 RFSA 文件 |
| modem，默认 mmcblk0p76 | `/mnt/sirius-modem/image` | 88 个链接。基带、ADSP、CDSP、Venus、WLAN、Wi-Fi 板级配置、进程域描述及配套文件 |
| dsp，默认 mmcblk0p65 | `/mnt/sirius-dsp/adsp` | 36 个 ADSP 库和程序 |
| bluetooth，默认 mmcblk0p36 | `/mnt/sirius-bluetooth` | WCN3990 补丁 `image/crbtfw21.tlv` 和 NVM 模板 `image/crnv21.bin` |
| persist，默认 mmcblk0p68 | 只读临时挂载 | 蓝牙和 Wi-Fi 出厂地址、扬声器校准及传感器配置。未校准的功放使用驱动默认参数 |

前四个分区保持只读挂载。内核参数 `vendor_part=`、`modem_part=`、`dsp_part=`、`bluetooth_part=` 和 `persist_part=` 可覆盖设备名。vendor 使用 `ro,noload,nodev,nosuid,noexec`。功放校准、蓝牙地址和 Wi-Fi 地址按设备读取，禁止向原厂分区写入固件。

### 路径映射

- `qca/crbtfw21.tlv` 直接链接到原厂补丁。`qca/crnv21.bin` 指向 `/run/sirius-glue/crnv21.bin`，由 `sirius-glue-setup` 在加载驱动前用原厂模板和本机地址生成。详见[蓝牙启动链路](../docs/BLUETOOTH.md)。
- `qcom/sdm710/pyxis/a615_zap.mbn` 指向 vendor 的完整 `firmware/a615_zap.elf`。IPA 使用 `firmware/ipa_fws.mdt` 和配套的 `.b00` 至 `.b04`。
- `qcom/a630_gmu.bin`、`qcom/sdm710/sirius/CAMERA_ICP.elf` 和 `tas2557_uCDSP.bin` 分别对应 vendor 的 `firmware/a630_gmu.bin`、`firmware/CAMERA_ICP.elf` 和 `firmware/tas2557_uCDSP_aac.bin`。
- `qcom/sdm710/sirius/s5k2t7sp.bin` 指向 vendor 的 `lib/camera/com.qti.sensormodule.s5k2t7sp.bin`。前摄每次开流时从中读取传感器 RAM 补丁，镜像不携带厂商容器或微码副本。
- `sirius-isp` 和 libcamera 配置生成器直接读取只读 vendor 的 `lib/camera/com.qti.tuned.*.bin`。每台手机的主摄和前摄校准从只读 EEPROM 读取。详见[原厂调校拍照](../docs/CAMERA.md#8-原厂调校拍照)。
- `qcom/sdm710/sirius/Forte_*.acdb` 与 `qcom/sdm710/pyxis/Global_cal.acdb` 来自 `etc/acdbdata/Forte/`。保留两个全局校准入口。
- `qcom/sdm710/pyxis/adsp/` 只包含指向原厂分区的软链接。36 个库和程序来自 `dsp/adsp/`，21 个 RFSA 文件来自 `vendor/lib/rfsa/adsp/`，AVS 配置来自 `vendor/etc/acdbdata/adsp_avs_config.acdb`。
- `ath10k/WCN3990/hw1.0/` 和 `qcom/sdm710/pyxis/` 的 `wlanmdsp.mbn` 共用原厂 modem 文件。进程域文件 `wlan_pd.jsn`、`modem_root_pd.jsn` 和 `cdsp_root_pd.jsn` 分别映射到 `modemuw.jsn`、`modemr.jsn` 和 `cdspr.jsn`。

## 镜像仍携带的文件

| 文件 | 保留原因 |
|---|---|
| `gpu/a630_sqe.fw` | MIUI 版本为 0x187，未满足主线 Adreno 的版本检查。保留 Debian firmware-qcom-soc 的 0x207 |
| `ath10k/firmware-5.bin.WCN3990` | Linux ath10k 的 60 字节功能索引 |
| `touch/st_fts_v521.ftb` | Linux 触控驱动所需的固件。原厂 vendor 只有产测参数表 |
| `regdb/regulatory.db`、`regdb/regulatory.db.p7s` | Linux 无线管制数据库与签名，见 [regdb](regdb/README.md) |

## 维护与排查

在仓库根运行 `./build.sh initrd` 和 `./build.sh kernel`。手机升级后用 `findmnt /mnt/sirius-vendor`、`sudo /mnt/sysmod/glue/scripts/sirius-test` 检查挂载与固件。缺失时先看 `sudo dmesg | grep -E 'sysmod:|firmware'`。不要将本机校准或原厂分区文件复制回仓库。
