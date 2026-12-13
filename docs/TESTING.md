# 测试：一键硬件/迁移自检

`sudo /mnt/sysmod/glue/scripts/sirius-test` 会跑完一整套即时检查并给出 PASS/FAIL/SKIP
汇总。脚本本身随 glue 层打进 **system 分区**，升级只刷 system。默认**快速模式**只包含：现在就能得到
结果、且不依赖外部条件的检查。

```sh
sudo /mnt/sysmod/glue/scripts/sirius-test          # 快速模式（默认，约 30s）
sudo /mnt/sysmod/glue/scripts/sirius-test --full   # 增加 ISP 多分辨率、批处理、视频编解码和外设检查
sudo /mnt/sysmod/glue/scripts/sirius-test --no-wait # 不等开机就绪（已有代码会用这个）
sudo /mnt/sysmod/glue/scripts/sirius-test --vaapi   # 仅视频检查，跳过开机等待
sudo /mnt/sysmod/glue/scripts/sirius-test --vaapi --full  # 加测实际硬编硬解
```

脚本开头会做一次 **preflight**：如果刚开机、systemd/glue 服务还没起来，会先等
系统状态和关键 unit 就绪（最多 90s）；刚开机 180s 内还会等 WiFi phy、wlan0、
QRTR modem 和 uim-watch 就绪（最多 120s）。已就绪时零等待，避免把启动过程误判成
硬件失败。

退出码：全部通过（含 SKIP）为 0，有 FAIL 为 1。

## 相机专项检查

整机自检的两种模式都不会启动摄像头。只想确认 BPS 能否复用会话时，关闭相机应用后执行以下命令。它使用合成图，成功时会打印 `Streaming BPS frame updates, ownership and reopen OK`。第二条命令应显示 `stream=0`，且 `opened` 等于 `closed`。

```sh
sudo /mnt/sysmod/glue/scripts/sirius-isp verify-tuning
/mnt/sysmod/glue/scripts/sirius-isp status
```

实拍需要单独执行。检查传感器和连续对焦见[采集回归](CAMERA.md#6-回归验证)。检查全幅取景的帧率、GPU 与 CPU 输出是否一致，以及切回普通预览后硬件是否释放，见 [Photo 性能与复测](CAMERA-PERFORMANCE.md)。

## 快速模式覆盖

- **system 分区/迁移**：cmdline、ro 挂载、modules/firmware bind、glue ABI/manifest、
  生成器 unit 数量、`/etc` 无影子软链、无 failed unit
- **glue 服务**：常驻 unit active、oneshot `Result=success`、timer active、
  主守护进程确实从 `/mnt/sysmod/glue/bin` 运行
- **运行时配置**：`sirius-glue-setup` 执行结果、udev/modules-load/tmpfiles/network 软链、工厂 WiFi MAC drop-in（没有工厂数据或存在用户主 `.link` 时 SKIP）、`/dev/qrtr0`、ALSA UCM
- **模块/固件** 覆盖 WiFi、蓝牙、rmtfs、GPU、触屏、音频与管制数据库，检查原厂 vendor 和 bluetooth 分区的只读挂载、固件软链接及蓝牙 NVM 的内存副本。缺少可选的 TAS2557 本机校准时记为 SKIP。
- **传感器（SSC）**：`sirius-sensors`、runtime 树、加速度计（三轴合加速度≈9.8，不受摆放方向影响）、磁力计、指南针
- **音频/显示/输入/相机**：server 版 logind 的实际电源键短按策略为 ignore（交给 Orbital）、声卡、PipeWire sink、DSI connected、触摸/按键软链、CAMSS 的 `msm_vfe0_video0` 采集节点，以及 IMX363、S5K5E8YX、S5K2T7SP 三颗传感器的 V4L2 子设备
- **libcamera 预览** 检查原生工具、软件 ISP、调校服务和三颗相机的原厂配置标记、黑电平及色彩矩阵。另检查本机相机访问权限和主摄、前摄的校准缓存。旧系统缺少 IPA 模板时使用随镜像提供的模板。自检不会启动预览或拍照。实拍验证见[原厂调校拍照](CAMERA.md#8-原厂调校拍照)。
- **离线 ISP** 通过 `sirius-isp dma` 处理 4 张 640×480 合成图，逐样本检查 P010、帧顺序和 Unix socket 跨进程传递的 DMA-BUF。还会核对驱动的完成状态、硬件帧数和会话关闭情况。相机或 ISP 正被使用时记为 SKIP。缺少驱动或原厂固件、处理失败、回执异常或超时记为 FAIL。
- **Venus / VA-API** 检查 DRM 渲染节点、独立的 Venus 编解码节点、glue 驱动及别名、tmpfiles 规则和两个 DRI 入口。使用普通用户检查设备读写权限、加载驱动及其依赖。有 `vainfo` 时还会清除驱动路径覆盖，验证 libva 自动选中 Venus，并检查 H.264、HEVC Main/Main10、VP8、VP9 的预期编解码能力。
- **无线/蓝牙/Modem**：phy0/wlan0、WiFi 扫描（扫到 AP 为 PASS；扫描成功但 0 个 AP 为 SKIP；`iw scan` 本身失败为 FAIL）、hci0+蓝牙地址、QRTR modem 服务、SIM（没插卡则 SKIP）
- **电源/温度/zram** 检查电池电量、充电器节点、[充电上限及恢复阈值](CHARGING.md#设置充电上限)、Type-C PD 控制器、thermal zone 和 zram swap。自检只读对比电池与充电器的阈值，UPower 已运行时还会检查 `ChargeThresholdSupported`。主机运行 `python3 -B scripts/test-charge-limit.py` 可离线测试阈值、配置迁移和桌面开关。
- **其他**：系统时间（RTC 未同步则 SKIP）、USB RNDIS（非 gadget 模式 SKIP）

光感和距感尚未注册到 SSC，自检会显示 SKIP。`adsprpcd-audiopd` 应保持 active。

## --full 额外内容

- **VA-API** 用 FFmpeg 生成 640×480 测试画面，分别用 H.264 和 HEVC 硬编 8 帧，再硬解并检查读回的 NV12 数据量。编解码顺序执行，试片只保存在内存。并发转码、Busy 和逐帧画面对比另见 [专项测试](VENUS-NOTES.md#4-va-api)。
- 离线 ISP 改跑 `sirius-isp verify`，先用 `verify-tuning` 检查四份原厂调校表、黑电平、Gamma、BPS 矩阵切换、同一会话内连续更新图像、互斥和关闭后重新打开，再做快速模式的零拷贝检查，另测 640×480 和[三颗相机的五档原生尺寸](CAMERA.md#1-当前状态)的灰阶、彩条及 640×480 的 8 帧批处理。
- PD 快充：只在**实际协商到 >5.5V** 时 PASS，否则 SKIP（`usb_type` 只是能力表，
  不代表插着 PD 充电器）
- 光感/距感的实际返回（预期 UNKNOWN）
- 音频播放、PD 功率和摄像头实拍等交互类测试只 SKIP。实拍验证见[相机专项检查](#相机专项检查)。

### 视频检查的跳过条件

新构建的 GNOME 和 Server rootfs 默认安装 VA-API 运行库和 `vainfo`。旧系统可用
`sudo apt install --no-install-recommends vainfo` 补齐。运行 `--full` 的实际编解码检查还需要
`ffmpeg`，可用 `sudo apt install --no-install-recommends ffmpeg` 安装。
缺少工具时仅跳过依赖该工具的检查。硬件忙时相应编解码项为 SKIP。
系统 DRI 入口由其他驱动占用时保留该覆盖并提示 SKIP。入口缺失、断链、驱动无法加载、
能力缺失或实际编解码失败会计入 FAIL。

## 部署

脚本源码/内容在 `glue/scripts/sirius-test`，由 `./build.sh kernel` 打进 `kernel.img`
的 system 分区；rootfs 不建软链，直接运行上面的 system 路径。临时使用可：

```sh
scp glue/scripts/sirius-test u57u@172.16.42.1:/tmp/
ssh u57u@172.16.42.1 'sudo chmod 755 /tmp/sirius-test && sudo /tmp/sirius-test'
```
