# firmware canonical store (2026-09-15整理)

旧目录 firmware-out/ 保留不动(兼容历史路径),以后新文件放这里。

基带、ADSP、CDSP、Venus、`qdsp6m.qdb`、`wlanmdsp.mbn` 和 `modem_pr/` 由 initrd 从原厂 `modem` 分区的 `image/` 只读提供；ADSP 用户态库（原 `dsp-adsp/` 的 36 个文件）由 initrd 从原厂 `dsp` 分区（`mmcblk0p65`）只读挂载到 `/mnt/sirius-dsp/adsp/` 提供。设备树继续使用 `/lib/firmware/qcom/sdm710/pyxis/` 下的 `.mbn` 名字，镜像中的链接将其映射到对应的 `.mdt`、`.bXX` 和 `/mnt/sirius-dsp/adsp/`。设备端需要保留与原厂 V12.5.1.0 兼容的 `modem` 与 `dsp` 固件。

| 目录 | 内容 | 手机目标路径 | 来源 |
|---|---|---|---|
| touch/st_fts_v521.ftb | 触屏固件 97K | initramfs /lib/firmware/st_fts_v521.ftb (调试用);rootfs同名亦可 | vendor 4.9树 firmware/转制,见HANDOFF第2节 |
| gpu/a615_zap.mbn | GPU zap 14K, sha256 207b07c4... | /lib/firmware/qcom/sdm710/pyxis/a615_zap.mbn (rootfs,已装机验证GPU init成功) | ellyq/firmware-mainline-pyxis f2e4f88 dsp_fw/a615_zap.mbn |
| gpu/a630_sqe.fw | GPU SQE 34K, md5 9f2540d7... | /lib/firmware/qcom/a630_sqe.fw (Adreno 616 必需,server/gnome通用) | Debian trixie firmware-qcom-soc 20250410-2 (gnome树实测GPU正常) |
| gpu/a630_gmu.bin | GPU GMU 32K, md5 ab20135f... | /lib/firmware/qcom/a630_gmu.bin (Adreno 616 必需,server/gnome通用) | 同上 |
| ipa-sirius/ipa_fws.mbn + ipa_fws.b00-b04 | IPA数据通道固件 26K (mbn由mdt改名,md5 4f3c8cac) | /lib/firmware/qcom/sdm710/pyxis/ipa_fws.{mbn,b00-b04} (DT firmware-name点名,已装机验证setup completed + rmnet_ipa0出现) | stock vendor.img firmware/原样 (V12.5.1.0),qcm6490版-22不兼容 |
| cdsp-sirius/cdspr.jsn | CDSP 进程域描述 | /lib/firmware/qcom/sdm710/pyxis/cdspr.jsn | 原厂 `modem` 分区 |
| pyxis-dsp/ | adsp/cdsp/venus/ipa/mba/modem/qdsp6m/wlanmdsp | 待定,先别装(仅GPU已验证) | 同上pyxis包,供音频/视频/modem立项用 |
| ath10k/board-2.bin.pyxis | pyxis校准BDF 26K | 暂不装!上游注释说装了WiFi崩 | 同上pyxis包calib_data,仅参考 |

校验：暂无集中清单（MANIFEST.sha256 已删除），今后固件增减直接改本表。
| ath10k/board-2.bin.sirius | sirius自制board-2.bin 704K(28条目) | /lib/firmware/ath10k/WCN3990/hw1.0/board-2.bin (已装机,原文件备份为board-2.bin.debian-orig) | ath10k-bdencoder(qca-swiss-army-knife)用modem分区原厂bdwlan生成,含variant=xiaomi_sirius,2026-09-18 |
| ath10k/firmware-5.bin.WCN3990 | WCN3990主固件索引 60B, md5 d16e3444... | /lib/firmware/ath10k/WCN3990/hw1.0/firmware-5.bin (缺它则ath10k_snoc bind后无wlan0) | Debian trixie firmware-atheros 20250410-2 |
| ath10k/wlanmdsp.mbn.WCN3990 | WCN3990主固件 3.7M, md5 259b4f9e... | /lib/firmware/ath10k/WCN3990/hw1.0/wlanmdsp.mbn | 同上 |
| qca/crnv21.bin.sirius | QCA BT NVM 4587B，tag2烤BD 02:57:55:08:5E:02，md5 3947c734... | /lib/firmware/qca/crnv21.bin（此前rm掉，缺省地址5A:AD且mgmt写不上；此NVM开机即带地址） | linux-firmware原版crnv21改tag2字节 |
| ath10k/sirius-bdwlan/ | 原厂WLAN校准35个(bdwlan.*/bdf_*.bin) | 同上生成用料,不直接装机 | 手机modem分区image/原样拷出,2026-09-18 |
| acdb/Forte_Global_cal.acdb | 音频全局校准 26K | /lib/firmware/qcom/sdm710/pyxis/Global_cal.acdb (DT qcom,acdb-name 指定, q6core必需) | stock vendor V11.0.1.0 / AndroidBlobs sirius-user-9-9.8.22 |
| acdb/Forte/ | 原厂ACDB全套 (含Speaker/Handset/Headset) | /lib/firmware/qcom/sdm710/sirius/ (预留) | stock vendor etc/acdbdata/Forte/ 原样 |
| acdb/adsp_avs_config.acdb | AVS配置 700B | /lib/firmware/qcom/sdm710/pyxis/adsp/adsp_avs_config.acdb | stock vendor etc/acdbdata/ 原样 |
| rfsa-adsp/ | stock rfsa sensor/BT音频 23文件 | /lib/firmware/qcom/sdm710/pyxis/adsp/ (与 `/mnt/sirius-dsp/adsp/` 36个软链联合装机共60文件) | vendor/lib/rfsa/adsp/ 原样 |
| tas2557/tas2557_uCDSP.bin | 功放DSP固件 23K (PPC SmartAmp) | /lib/firmware/tas2557_uCDSP.bin (缺则enable失败) | stock vendor V12.5.1.0 aac/goer版md5相同 |
| tas2557/tas2557_cal.bin.sirius | 本机喇叭出厂校准 442B (AAC, Re=6.69) | /lib/firmware/ti/tas2557/tas2557_cal.bin (可选) | 手机persist分区audio/原样 |
| tas2557/tas2557_cal.txt.sirius + tas2557_chk.txt.sirius | 出厂校准报告 (F0=875.43/Q=1.49) | 参考不装机 | 同上persist原样 |
