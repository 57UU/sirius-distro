# 充电：双路硬件、PD/QC 协议与实测

> 2026-11-08 实机确认（kernel `7.3.0-sdm670+`，Wi-Fi SSH）。本文覆盖 PM660 SMB2 主充、SMB1355 并联从充、
> PD 与 QC3/HVDCP 的区别、电池 profile 现状，以及电池端/输入端的实测功率。
> Type-C/PD 栈本身见 [USB-TYPEC.md](USB-TYPEC.md)。

## 设置充电上限

默认沿用 PM660 的正常充满和回充策略。在 GNOME 48 的 **设置 → 电源 → 充电方式** 中，选择「延长电池寿命」开启限充，选择「充满电量」关闭限充。默认档位是 80% 停充、75% 恢复。桌面开关会保留自定义档位，方便下次开启。

GNOME 和 Server 均可使用以下命令。查看状态无需 root。

```sh
sirius-charge-limit
sirius-charge-limit status --json
sudo sirius-charge-limit enable
sudo sirius-charge-limit disable
sudo sirius-charge-limit set 80
sudo sirius-charge-limit set 80 --start 70
sudo sirius-charge-limit off
```

`set 80` 表示达到 80% 时暂停，降到 75% 时恢复。两者之间保持原来的充电决定，避免频繁启停。若设置时电量已高于上限，会暂停充电，保留 USB 供电和 PD 合约，不会主动放电到目标值。温控等其他限制仍然有效。

停充点可设为 2～99，恢复点至少为 1 且须低于停充点。未指定 `--start` 时，恢复点默认比停充点低 5 个百分点，最低为 1。命令行的 `off` 会关闭限充并清除自定义档位。`set` 和 `off` 均可加 `--temporary` 只改内核当前值，GNOME 仍显示已保存的开关状态。运行 `sudo sirius-charge-limit apply` 可立即恢复保存的设置。

### GNOME 和 Server 如何保存设置

- **GNOME** 使用 [UPower 的电池接口](https://upower.freedesktop.org/docs/Device.html)。桌面和命令行都通过 `EnableChargeThreshold` 保存开关。[`70-sirius-battery.rules`](../glue/udev/rules.d/70-sirius-battery.rules) 为 `qcom-battery` 提供默认的 `CHARGE_LIMIT=75,80`。自定义百分比保存在 `/etc/sirius/charge-limit.upower`。UPower 1.90.9 在识别电池时读取档位，命令行更换档位时会重新触发电池事件并重启一次 UPower 服务。切换同一档位的开关无需重启服务。
- **无 UPower 的 Server** 沿用 `/etc/sirius/charge-limit.json`。开机时 `sirius-charge-limit.service` 等待电源节点就绪，应用配置后退出。旧版系统升级后，若 UPower 支持限充，该服务会迁移旧配置。只有原生设置生效后才会删除旧 JSON，避免两套设置在开机时互相覆盖。

桌面程序可通过系统总线查询 `org.freedesktop.UPower` 的电池对象 `/org/freedesktop/UPower/devices/battery_qcom_battery`。在 `org.freedesktop.UPower.Device` 上，`ChargeThresholdSupported` 表示可用性，`ChargeThresholdEnabled` 表示开关，`ChargeStartThreshold` 和 `ChargeEndThreshold` 表示开启时使用的档位。查看内核当前生效的阈值和是否已停充可用 `sirius-charge-limit status --json`。

### 内核和 glue 接口

[`sirius-charge-limit`](../glue/scripts/sirius-charge-limit) 由 system 镜像提供，完整路径为 `/mnt/sysmod/glue/scripts/sirius-charge-limit`。内核根据电量计的变化通知和 30 秒温控轮询执行限充。电量计的电池配置尚未就绪时，暂时保留原有限充状态，读到有效电量后再判断。

内核节点位于 `/sys/class/power_supply/pm660-charger/`。`qcom-battery/` 也提供下表前两个节点，读写直接转发到同一个 PM660 充电器。直接写 sysfs 只影响当前驱动实例。

| 节点 | 用途 |
|---|---|
| `charge_control_end_threshold` | 停充百分比，默认 100 表示关闭限充 |
| `charge_control_start_threshold` | 恢复百分比，0 表示自动选择，须小于停充百分比 |
| `charge_limit_active` | 只读。1 表示已触发电量限制，0 表示当前未因电量限制停充 |

判断外部电源是否仍在供电可查看 `online`。连接电源且触发上限时，充电器状态为 `Not charging`。电量限制只控制电池充电开关，不调整 USB 输入电流上限、PD 档位或电池截止电压。

## 1. 硬件拓扑

板上有两路充电：

| 路 | 芯片 | 总线 | 作用 | 主线现状 |
| --- | --- | --- | --- | --- |
| 主充 | PM660 SMB2 | SPMI | USB 输入、Type-C/PD、OTG boost、电池主充电环路 | `qcom_smbx` 已支持 |
| 从充 | SMB1355 | i2c10（`a88000`），7-bit **0x0c** | 并联充电，与主充 50/50 分担 FCC | **无驱动、DT 注释掉、GPIO 未开** |

SMB1355 细节：

- 芯片 ID：寄存器 `0x01ff` 读回 `0xff`（SMB1355；`0x01` 是 SMB1354）。`0x08` 地址在板上是空的，
  安卓 DTS 里那两个 `smb1355@8` / `smb1355@c` 是参考设计抄下来的，实际只贴了 `0x0c` 这一颗。
- 使能：**PM660 物理 GPIO11，高有效**。主线当前没描述它，`/sys/kernel/debug/gpio` 显示 `gpio11: in low`，
  芯片处于 shutdown，i2c 不应答。
- 中断：TLMM GPIO54（低电平有效）。
- 测温：PM660 RRADC ch2/ch12（安卓 `xiaomi-sdm710-common.dtsi` 的接法；参考设计原本是 ch8/ch10）。
- 安卓的用法：`smb1355-charger.c` 注册名为 `"parallel"` 的 power_supply，`battery.c` 的 `get_fcc_split()`
  按 50/50 把总 FCC 分给主/从；总 FCC 由板级 `qcom,fcc-max-ua = 3000000` 封顶。

主线缺口：

- `sdm710-xiaomi-sirius.dts` 的 `&i2c10` 只有 `// smb1355@8` / `// smb1355@c` 两行注释；
- `drivers/power/supply/` 没有 smb1355 驱动；
- `qcom_smbx` 没有 parallel/从充分流逻辑；
- PM660 GPIO11、TLMM GPIO54、RRADC 测温都没描述。

### 1.1 实机确认方法

1. 找到 i2c10 的总线号：`ls -l /sys/bus/i2c/devices/ | grep a88000`（本机是 `/dev/i2c-2`；rootfs 默认没装
   `i2c-tools`，可用 i2c-dev ioctl 临时探测）。
2. PM660 GPIO11 是 **物理编号**，gpio chardev 的 **line 10**（PMIC debugfs 的 `gpioN` 是 1-based）。
   拉高前 `0x0c` NAK，拉高后 `0x0c` ACK。
3. 读 ID：16-bit 寄存器地址，`0x01ff` 返回 `0xff` 即 SMB1355。
4. 读状态：`0x1042`（CHGR_ENABLE）= `0x00`、`0x1061`（FCC）= `0x00`，说明芯片虽然上电但没有被配置充电。

## 2. 协议：PD 9V 是好的，QC3/HVDCP 没开

| 充电器 | 协议 | 主线行为 |
| --- | --- | --- |
| **PD 充电器**（支持 USB-PD） | USB-PD，CC 线，TCPM 谈 PDO | **9V/2A 合约**，实测输入 13–15W |
| **QC3 充电器**（HVDCP） | HVDCP/QC3，D+/D- 脉冲 | **停在 5V**：`qcom_smbx` 初始化把 `HVDCP_EN` 写 0；安卓是 `HVDCP_EN\|AUTH_ALG`，PD 不活跃时打开 |
| 普通 5V DCP/CDP | BC1.2 | ICL 由 APSD/硬件 override 决定；PC CDP 实测 850mA→1.075A。安卓对 DCP 额外投 2.7A，主线没有 |

注意：`pm660-charger/usb_type` 是 **APSD/BC1.2 的结果**，PD 充电器也可能显示 `DCP`。判断 PD 要看：

```sh
cat /sys/class/typec/port0-partner/supports_usb_power_delivery   # yes
cat /sys/class/power_supply/tcpm-source-psy-*/uevent             # USB_TYPE=PD, VOLTAGE_NOW=9000000
```

### 2.1 PD 实测（2026-11-08，屏幕最亮，Wi-Fi 待机）

| 项目 | 数值 |
| --- | --- |
| 合约 | 9V / 2A（`CURRENT_MAX=2000000`） |
| USBIN | 8.53–8.59V（线上压降约 0.4V），1.53–1.79A |
| 输入功率 | **13.1–15.3W** |
| 电池侧 | 4.397V × 2.53–2.83A = **11.1–12.5W** |
| 效率 | ~84% |
| 系统占用 | ~2–2.8W（屏幕最亮 + Wi-Fi） |
| 电池温度 | 38.5°C |

测试时 FG 报 73%，但电池端已经 4.4V、进入 CV，所以电流从 1.79A 往下掉。**这是 SOC 曲线问题（见 §3），
不是充电器功率不够**：9V×2A 的 18W 里，手机实际抽 15.3W、电池拿 12.5W，已经接近该合约的实际上限。

## 3. 电池 profile 与 SOC

主线 `qcom_fg` 现在会在 probe 后加载电池厂商的 224 字节 FG SRAM profile
（`qcom,fg-profile-data`），不再只用 OTP 默认曲线：

- DT 里放两套 profile：ATL（`qcom,batt-id-kohm = <68>`）和 Coslight（`<100>`），
  各 224 字节；FG 用 `<&pm660_rradc 0>` 读 batt-id（IIO 电阻通道）。
- probe 后 2s 加载：读 batt-id → 按 ±15% 选 profile → IMA word 24 写 224 字节
  → word 79/offset 3 置 `PROFILE_LOAD|HLOS_RESTART` → `BATT_SOC_RESTART(0x48).bit0`
  重启 FG → 等 SOC ready → `power_supply_changed`。
- 实测（2026-11-08）：batt-id ≈ 69 kΩ → 选中 ATL 68k profile 0；充满后
  `capacity=100%`。加载前充电中段的 73% 是当时确实没充满，不是坏读数；profile 的作用
  是让电量曲线和电池实际一致，不是把 73 硬改成 100。

顺带修了 RRADC 驱动的两个 batt-id 问题：batt_id 通道要声明
`IIO_CHAN_INFO_PROCESSED`，且 `rradc_read_raw()` 的 PROCESSED 分支原来把
`scale_fn` 的返回值（0）赋给 `*val`，会把算好的欧姆值冲掉（表现为
`iio_read_channel_processed()` 返回原始码或 0）。

安卓侧参考（数据和加载序列的来源）：

- `batterydata-e2-atl-3120mAh.dtsi`：ATL，`batt-id-kohm = 68`，3120mAh，4.4V，3A；
- `batterydata-e2-coslight-3120mAh.dtsi`：Coslight，`batt-id-kohm = 100`，其余相同；
- `qpnp-fg-gen3.c` 的 profile load 序列、`fg-memif.c` 的 IMA 读写。

风险：profile 选错会让 SOC 和充电终止判断异常，换电池/换批次时要确认 batt-id；
它修的是 SOC 曲线，不会让 2018 年的老电芯恢复 3120mAh。

## 4. 功耗实测（电池侧，无充电器）

| 场景 | 电池端功率 |
| --- | --- |
| 待机（亮屏 + Wi-Fi） | ~1.4–1.9W |
| CPU 8 核 + 8×vkcube | 3.5–3.9W |
| CPU 8 核 + glmark2 `refract` 离屏 1080p | 4.5–4.7W |
| 上述 + 屏幕最亮（1023/1023） | **5.1–5.3W** |
| PC USB-CDP 输入上限 | 4.25W（850mA）→ 5.4W（1075mA） |

- 电脑 CDP 口双烤 9 分钟：电量 100% 没掉；电池净电流 **-29mA（放）~ +4.4mA（充）**，基本为零。
  这个口的 ICL 会自己从 850mA 抬到 1075mA；换成 500mA 的口或更重的负载（相机/Modem）会开始掉。
- 带载时电池电压从空载 ~4.1V 掉到 3.8V 左右是内阻压降，功率按带载 V×I 算。

## 5. 待办（按收益排序）

1. **HVDCP/QC2/QC3**：让原装 QC3 头也能 9V（当前只 5V），小改动、收益直接。
2. **SMB1355 并联从充**：驱动 + DT + `qcom_smbx` 分流。总 FCC 3A 封顶，补它**不提高峰值**，
   主要降低单颗发热、维持长时间 3A；要突破 3A 才需要它。
3. 板级参数：DCP 2.7A、JEITA 表与安卓对齐。

## 6. 相关文档

- [USB-TYPEC.md](USB-TYPEC.md)：Type-C/PD 栈、角色切换、OTG、软件 JEITA
- [USB-HOST-FIX.md](USB-HOST-FIX.md)：OTG boost 与角色抖动历史
