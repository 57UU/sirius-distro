# Sirius 固件来源

保留小米 8 SE 原厂 `vendor`、`modem`、`dsp` 和 `persist` 分区。参考版本为 MIUI V12.5.1.0.QEBCNXM。构建机无需 Android 镜像，也无需连接手机。打包清单在 [kernel/build-kernel-img.py](../kernel/build-kernel-img.py)，[initrd](../boot/initrd/initramfs/init) 在切换根文件系统前挂载原厂分区，驱动仍按原有 `/lib/firmware/` 路径读文件。

## 设备端来源

| 来源 | 挂载位置 | 取用内容 |
|---|---|---|
| vendor，默认 mmcblk0p80 | `/mnt/sirius-vendor` | 41 个链接。前摄微码、ICP、Adreno GMU 和 ZAP、IPA、TAS2557 功放、ACDB 和 21 个 RFSA 文件 |
| modem，默认 mmcblk0p76 | `/mnt/sirius-modem/image` | 88 个链接。基带、ADSP、CDSP、Venus、WLAN、Wi-Fi 板级配置、进程域描述及配套文件 |
| dsp，默认 mmcblk0p65 | `/mnt/sirius-dsp/adsp` | 36 个 ADSP 库和程序 |
| persist，默认 mmcblk0p68 | 只读临时挂载 | `sirius-glue-setup` 将本机的 `audio/tas2557_cal.bin` 暂存到 `/run/sirius-glue/`，只允许 root 读取。未校准的设备使用驱动默认参数 |

前三个分区保持只读挂载。内核参数 `vendor_part=`、`modem_part=`、`dsp_part=` 和 `persist_part=` 可覆盖设备名。vendor 使用 `ro,noload,nodev,nosuid,noexec`。功放校准、蓝牙地址和 Wi-Fi 地址按设备读取，禁止向原厂分区写入固件。

### 路径映射

- `qcom/sdm710/pyxis/a615_zap.mbn` 指向 vendor 的完整 `firmware/a615_zap.elf`。IPA 使用 `firmware/ipa_fws.mdt` 和配套的 `.b00` 至 `.b04`。
- `qcom/a630_gmu.bin`、`qcom/sdm710/sirius/CAMERA_ICP.elf` 和 `tas2557_uCDSP.bin` 分别对应 vendor 的 `firmware/a630_gmu.bin`、`firmware/CAMERA_ICP.elf` 和 `firmware/tas2557_uCDSP_aac.bin`。
- `qcom/sdm710/sirius/s5k2t7sp.bin` 指向 vendor 的 `lib/camera/com.qti.sensormodule.s5k2t7sp.bin`。前摄每次开流时从中读取传感器 RAM 补丁，镜像不携带厂商容器或微码副本。
- `sirius-isp` 和 libcamera 配置生成器直接读取只读 vendor 的 `lib/camera/com.qti.tuned.*.bin`。每台手机的主摄和前摄校准从只读 EEPROM 读取。详见[原厂调校拍照](../docs/CAMERA.md#8-原厂调校拍照)。
- `qcom/sdm710/sirius/Forte_*.acdb` 与 `qcom/sdm710/pyxis/Global_cal.acdb` 来自 `etc/acdbdata/Forte/`。保留两个全局校准入口。ADSP 的 AVS 配置来自 `etc/acdbdata/adsp_avs_config.acdb`，RFSA 文件来自 `lib/rfsa/adsp/`。
- `ath10k/WCN3990/hw1.0/` 和 `qcom/sdm710/pyxis/` 的 `wlanmdsp.mbn` 共用原厂 modem 文件。进程域文件 `wlan_pd.jsn`、`modem_root_pd.jsn` 和 `cdsp_root_pd.jsn` 分别映射到 `modemuw.jsn`、`modemr.jsn` 和 `cdspr.jsn`。

## 镜像仍携带的文件

| 文件 | 保留原因 |
|---|---|
| `gpu/a630_sqe.fw` | MIUI 版本为 0x187，未满足主线 Adreno 的版本检查。保留 Debian firmware-qcom-soc 的 0x207 |
| `ath10k/firmware-5.bin.WCN3990` | Linux ath10k 的 60 字节功能索引 |
| `qca/ubuntu25-crbtfw21.tlv`、`qca/crnv21.bin.sirius` | WCN3990 蓝牙补丁及初始化数据。initrd 需要可独立修改的 NVM 副本来应用本机地址 |
| `touch/st_fts_v521.ftb` | Linux 触控驱动所需的固件。原厂 vendor 只有产测参数表 |
| `rfsa-adsp/libSuperSensor_skel.so`、`rfsa-adsp/nuance.scd` | 旧版 Sirius RFSA 兼容文件，当前三个原厂固件分区没有同名文件，保留现有 ADSP 搜索路径 |
| `regdb/regulatory.db`、`regdb/regulatory.db.p7s` | Linux 无线管制数据库与签名，见 [regdb](regdb/README.md) |

## 维护与排查

在仓库根运行 `./build.sh initrd` 和 `./build.sh kernel`。手机升级后用 `findmnt /mnt/sirius-vendor`、`sudo /mnt/sysmod/glue/scripts/sirius-test` 检查挂载与固件。缺失时先看 `sudo dmesg | grep -E 'sysmod:|firmware'`。不要将本机校准或原厂分区文件复制回仓库。
