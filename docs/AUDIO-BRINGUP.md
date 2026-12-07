# 音频 bringup（ADSP + 声卡 + 喇叭，2026-10-03 可出声）

状态：ADSP 稳定（无 DOG），card0 正常，TAS2557 经 PRI_MI2S_RX 出声，PipeWire 软音量。

## 2. 启动链路（音频视角）

```
fastboot [boot: Image.gz + sirius dtb + initrd] [system: kernel.img] [userdata: rootfs]
  |  (内核/Image/dtb/initrd 全在 system 分区 /boot，随 kernel.img 镜像一起刷)
  v
kernel (cmdline root=mmcblk0p81)
  +-- initrd：RNDIS 早联网（ssh 172.16.42.1）+ 挂 rootfs + switch_root
  +-- userdata rootfs：udev/systemd
  |     /usr/lib/modules/<ver>  <- bind /mnt/sysmod（mmcblk0p79，ro）
  |     /usr/lib/firmware       <- 同上（modules + firmware 全在 system 分区）
  +-- remoteproc 起 ADSP（/lib/firmware/qcom/sdm710/pyxis/adsp.mbn）
  +-- adsprpcd x3（After qrtr-ns/pd-mapper，ADSP_LIBRARY_PATH=pyxis/adsp）推送用户 PD 的 so
  +-- APR 音频服务齐（q6core/AFE/ASM/ADM）-> 声卡 probe 出 card0（ADSP 没好会 defer/重试）
        +-- tas2557 probe：拉 tas2557_uCDSP.bin + ti/tas2557/tas2557_cal.bin
  +-- sirius-audio-init.service（After sound.target）：alsaucm 挂 Speaker 路由
  +-- 用户 session：pipewire + wireplumber（preset 自启），wpctl 控音量
```

- /tmp 重启清空（散模块放 /home/u57u）；vendor 只读，改文件先 remount rw，改完 ro 或重打镜像。

## 3. ADSP（Phase A，已完成）

现象（修前）：no soundcards；q6core 报 Global_cal.acdb -2；每 40s USER-PD DOG 复位。

根因三条（独立）：
1. Global_cal.acdb 缺失：DT 点名 qcom/sdm710/pyxis/Global_cal.acdb，库里只有 sirius/Forte 版（md5 相同），改名装机即解。
2. 缺 adsprpcd 三 daemon：ADSP 用户态不走 TFTP（inotify 铁证：4 启动周期零打开），用户 PD 的 so 靠 APPS 侧 adsprpcd 经 FastRPC 推。自编译 qualcomm/fastrpc，三 unit（rootpd/audiopd/sensorspd），ADSP_LIBRARY_PATH=pyxis/adsp。
3. 缺 stock rfsa 件：sensor PD 要 libSuperSensor_skel 等 23 个，dsp 分区没有，从 AndroidBlobs sirius-user-9-9.8.22 取回。

验证：干净 reboot 后 140s+ 零 DOG，APR 齐（q6core/AFE/ASM/ADM/voice）。

Audio PD 通过 ADSP FastRPC 节点的 `memory-region` 使用独立的 8 MiB 远端堆。缺少该预留区时，FastRPC 创建静态 Audio PD 返回 `ENOMEM`，`adsprpcd-audiopd` 随后反复退出。Sirius 设备树预留这块内存并将访问权交给原厂配置中的 LPASS 和 ADSP heap VMID。

## 4. 声卡与喇叭（Phase B，已完成）

- 机器驱动：移植 sdm670-mainline 的 sdm660-internal.c（只改 7.x API 名 + remove 改 void），compatible qcom,sdm660-internal-sndcard。DT 修三处：sound 去 cdc_pdm_default（gpio18-20 被相机 CCI 占，pinctrl 静默失败是之前最大坑）、删第 6 条 DMIC 路由（widget 不存在）、spk_amp 改 ti,tas2557 + 真供电。
- 功放 = TI TAS2557（I2C 0x4C，reset gpio95，irq gpio96，I2S 16bit）：出厂 dtbo 的 sirius overlay fragment@65 原样；出厂 vendor 有 tas2557_uCDSP_aac/goer.bin（md5 相同，即本库文件）。
- 弯路（勿重走）：SEC_TDM_RX_0 + DSP_A/B 全死寂 —— 总线没接喇叭，驱动全绿零报错是常态。根因：出厂一致 SND_DEVICE_OUT_SPEAKER -> PRI_MI2S_RX（MIUI stock + crDroid DT）；FW 内 PLL 按 BCLK 1.536M 调、ti,i2s-bits=16 互证。修法：DT 加 pri-mi2s-rx-link + q6afedai dai@16（qcom,sd-lines=<0>，否则 AFE 报 no line is assigned）；机器驱动照抄上游 sdm845 PRIMARY_MI2S_RX（MCLK_1 9.6M + PRI IBIT 1.536M，cpu BP_FP，codec BC_FC|NB_NF）。
- 喇叭单颗：整机一颗扬声器，左右声道都混经它出声（2026-10-20 实测，立体声素材两边都听得到）。出厂 dtbo `mono_speaker=right` 只是混音策略，非通路限制。
- S16 硬约束（PipeWire 静音案）：机器驱动 startup 约束 S16_LE。LPASS 总线 16bit，FE 通告 S24，PipeWire 开 S24，ASM->AFE 不转换 = 跑着无声；aplay 默认 S16 所以一直好。偏方存档：asound.conf 包 plug + WP 改 api.alsa.path（ACP 只要 hw 路径，sink 消失）。

## 5. 固件现状（firmware/）

- dsp-adsp/：36 文件 + adsp_avs_config.acdb = DSP 点名的 31 音频/语音模块 + 6 系统 skel + CHRE/sensor 全套 + aptX + fastrpc_shell_0 + cellinfo。已剔除 map_*.txt×4、相机/计算/lowi/testapp 8 个。手机 vendor 仍完整 72 件，下次重打 vendor 自动精简。
- rfsa-adsp/：23 件，sensor PD 必需（缺则 DOG），不动。
- acdb/：Forte 全套 + Global_cal（改名装机 pyxis/Global_cal.acdb）。
- tas2557/：uCDSP.bin（PPC SmartAmp，3 programs/6 configs，48k 固定 PRG0 Tuning Mode + CFG0，解析见 workspace/fwscan.py）+ 本机出厂校准 tas2557_cal.bin.sirius（persist/audio 原样，AAC 喇叭 Re=6.69，换机器要换；装机 ti/tas2557/tas2557_cal.bin，缺省也能响）+ 报告 txt。

## 6. 用户态：UCM + PipeWire（pipewire-only）

- UCM：`glue/alsa/ucm2/SE/{SE.conf,HiFi.conf}`（随 kernel.img 打包；运行时由 glue 的 tmpfiles `L+` 软链到 `/usr/share/alsa/ucm2/SE`，alsaucm/WirePlumber/ACP 走标准路径），单 Speaker（hw:SE,0，cset 开 PRI_MI2S_RX MM1，需 cdev 声明；目录名与 conf 文件名必须一致；${CardId} 本机未定义，写死）。
- 开机路由：`glue/units/sirius-audio-init.service`（alsaucm 挂 Speaker，随 kernel.img；两 flavor 都由 system 分区 glue 提供）。
- PipeWire：两 flavor 均装 pipewire + wireplumber（gnome 无 pulse 层，wpctl 原生调音量）；alsa-utils 均装（server 镜像 2026-10-03 前只有 alsa-ucm-conf，无 aplay/amixer/alsaucm，已补）。功放 DSP 固定增益，音量 = 软音量（同原厂）；Digital RX1/2/3 只属耳机通路，别动。已知：WirePlumber/ACP 不吃这份 UCM（sink 名 stereo-fallback），路由靠上面服务保证。
- 开机只剩 Dummy Output（2026-11-08 定位）：WirePlumber 在 card0 出现的瞬间（约 109 s）就建 ACP device，
  此时 `PRI_MI2S_RX Audio Mixer MultiMedia1` 还没由 audio-init 打开，`snd_pcm_open("hw:SE,0")` 直接
  -EINVAL（machine driver startup 依赖该路由），ACP 探测失败后把唯一的 `output:stereo-fallback` profile
  丢掉，只剩 off / pro-audio；WirePlumber 的 find-best-profile 又会跳过 pro-audio，于是选中 off ——
  设备在、sink 没有，GNOME 就显示 Dummy Output。ACP 不会自己重探，重启用户 wireplumber 才能重建设备。
  修法：audio-init 末尾加 `ExecStartPost=/mnt/sysmod/glue/scripts/sirius-audio-refresh`（无硬件 sink 时重启
  wireplumber 让它重探）。验证手法：`wpctl status` 看 Audio→Sinks 是否只有 auto_null；route 关掉后
  `systemctl --user restart wireplumber` 必现 Dummy，route 打开后再 restart 即出现 stereo-fallback。

## 7. 排查备忘

- strings adsp.mbn 找 statichashes：拿 DSP 期望 so 清单，反推缺件。
- journalctl 看 apps_std_fopen_with_env failed：第一个报的就是缺件。
- ADSP 重启不用整机：recovery 先 enabled，再 stop/start（crashed 直接 start 无效正常）。
- inotify 在 ro vendor 分区收不到事件（tmpfs 对照正常）。
- DAPM：/sys/kernel/debug/asoc/.../tas2557.1-004c/dapm/ 看 ASI1/DAC/ClassD/OUT 全 On；单次抓五个 widget（分开抓有时序假象）。
- regmap：先 mount debugfs，/sys/kernel/debug/regmap/1-004c/registers 是 live 读数（REGCACHE_NONE），只反映当前 book/page（enable 后停 book100，小心误读）。
- 用户态无声先看组：`aplay -l` 报 no soundcards found，`sudo aplay -l` 有 SE，`/dev/snd/*` 属主 root:audio 660 → 用户不在 audio 组。2026-10-03 server 实测 `getent group audio` 为空。修法 `sudo usermod -aG audio u57u` 后重连 ssh（新会话生效）；构建侧两 flavor usermod 已加 audio。
- 新服务等硬件写 device 单元，别写 target：`After=sound.target` 不保证卡在位（实测只排在 alsa-state/alsa-restore 后），写 `After= + Requires=dev-snd-controlC0.device`（磁盘挂载同款）+ `Restart=on-failure` 兜底。
- server 重启后路由回到 [off]：2026-10-03 前 server 没 enable sirius-audio-init，dmesg 刷 `no backend DAIs enabled for MultiMedia1`。构建已补 enable；存量机手动 `alsaucm -c SE set _verb HiFi set _enadev Speaker`。
- pkill -f 会杀自己：`pkill -f "aplay.*camp-test"` 的 pattern 含在自己 ssh 那行 bash 里，连自己一起杀，表现为 ssh 空输出 exit 1。改用 `pkill -x aplay` 或 bracket 写法 `pkill -f "[a]play"`（btmgmt 同理，见 STABLE-MAC §5）。
- wpctl 连不上看 socket：`Could not connect to PipeWire` 时查 `/run/user/1000/pipewire-0` 是否存在（只剩 .lock 说明 daemon 掉过）。aplay 直播不依赖 PipeWire，可先用它验硬件链。
- 手机播 mp3 先转码：本机无解码器，PC 侧 `ffmpeg -ac 2 -ar 48000 -sample_fmt s16` 转 wav 再 scp 到 /home/u57u（/tmp 重启清空），遵守 S16/48k 硬约束。
- 出厂对照：stock vendor.img（sparse，simg2img 解）+ dtbo.img（52 overlay 逐个拆，sirius 是含 tas2557 的那两个）+ mixer/platform_info（speaker 后端以 intcodec 的 backend 表为准）。
