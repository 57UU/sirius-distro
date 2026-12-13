# 蓝牙（WCN3990 over UART）bringup 与故障恢复

状态：**可用**。控制器 WCN3990（QCA SoC `0x40010214`），走 UART6 @3.2M，固件 `crbtfw21.tlv` + `crnv21.bin`（`/lib/firmware/qca/`）。检查：`btmgmt info | head -3`（`0 items` 说明控制器未设地址而隐形）。

## 1. 启动链路

initrd 把原厂 `bluetooth` 分区（默认 `mmcblk0p36`，可用 `bluetooth_part=` 覆盖）只读挂到 `/mnt/sirius-bluetooth`。驱动通过软链接直接读取 `image/crbtfw21.tlv`。加载驱动前，`sirius-glue-setup` 从 `image/crnv21.bin` 生成[本机 NVM 副本](STABLE-MAC.md#2-蓝牙hci0)。内核镜像只携带这两个文件的链接。

小米 8 SE 使用 MIUI V12.5.1.0.QEBCNXM 实测，控制器报告 HCI 和 LMP 5.0，支持 LE 2M、LE Coded、扩展广播及周期广播。读取 LE 发射功率范围（`0x204B`）返回 −30 至 +9 dBm。可运行 `hciconfig hci0 version` 和 `sudo btmgmt phy` 查看本机报告的版本及物理层能力。

```text
DT &uart6 (898000.serial) → qcom,wcn3990-bt (3.2M)
  └─ hci_uart_qca / btqca：115200 握手 → 3.2M → 下发 crbtfw21.tlv + crnv21.bin
       └─ hci0（默认 HCI_UNCONFIGURED）
            ├─ bt-addr.service 读取 /run/sirius-glue/bt.addr，校验并按需下发地址
            ├─ udev 70-sirius-bt.rules：hci0 re-probe 时拉起 sirius-bt-reprobe 重设地址
            └─ bluetooth.service → sirius-bt-auto（上电）+ sirius-bt-watch（崩溃硬复位）
```

## 2. 已知特性与坑

- **`Frame reassembly failed (-84)`** 在实机手动重绑和恢复脚本重绑时各出现一次，随后均完成固件加载并恢复原地址，普通蓝牙开关三轮未复现。排查时应同时查看后续的 `QCA setup on UART is completed`、控制器电源状态和地址。
- **`QCA preshutdown_cmd failed (-56)`**：`hci0` 以 unconfigured 起来后内核立刻关回时，pre-shutdown 私有命令发送失败的开机噪音，无害。
- **`unexpected event for opcode 0x0000`**：WCN3990 固件伪 Command Complete 伴生现象，内核已有 `QCA_DROP_VENDOR_EVENT` 处理。
- **重 probe 后控制器隐形**：`unbind/rebind` 后新控制器回到 `HCI_UNCONFIGURED`，`Read Index List` 不显示；必须重跑 `bt-addr`。
- **设地址窗口期**：从 `hci0` 出现到 setup 完成（~3s）期间 `btmgmt --index 0` 报 `Invalid Index (0x11)`，且 `btmgmt info` 对空列表也返回 0。`sirius-bt-addr` 以 `public-addr` 本身循环重试作为探针，设完后再等 ~12s 完成二次 setup。
- **内核 SSR 自救会失败（硬件边界）**：`sirius.dts` 无 `enable-gpios`（小米硬件拉高 `bt_en`），芯片崩溃后只能暖重启；若暖重启挂死，驱动的 `Retry BT power ON`（不碰电源）三次 `-110` 超时救不回来，**唯一冷复位手段是 `unbind/bind` 断掉 L9A/L6A/L19A 供电**（`vddio` 接常供电轨 `vph_pwr`，不影响复位）。安卓 4.9 内核同样无 `bt_en` GPIO，靠用户态 HAL 掉 regulator 实现冷复位。

## 3. 故障恢复

串口驱动解绑时，`hci_uart_unregister_device()` 先注销 HCI 设备，等协议关闭和串口清理完成后再释放设备引用。这样 `qca_close()` 清理 `ibs` 调试目录时，父目录仍然有效。旧内核在这一步可能触发内核异常，请先升级到包含修复的内核再测试重新绑定。

**自动恢复**。监测到 `Retry BT power ON` 或 `Opcode 0x0c03 failed` 后，`sirius-bt-watch` 会等待驱动自行恢复。若仍未完成初始化，脚本会重新绑定驱动、恢复地址并上电。用 `journalctl -t sirius-bt-watch` 查看日志。手动复测可执行 `sudo /mnt/sysmod/glue/scripts/sirius-bt-watch recover`，会中断现有蓝牙连接。

自动化失效时手工处理（先看 `sudo dmesg | grep -iE 'bluetooth|qca'`）：

```sh
# 情形 A：有 memdump（/sys/class/devcoredump/devcd*）+ 一串 -110 超时 → 断电硬复位
echo serial0-0 | sudo tee /sys/bus/serial/drivers/hci_uart_qca/unbind
sleep 3
echo serial0-0 | sudo tee /sys/bus/serial/drivers/hci_uart_qca/bind
# 等 ~3s dmesg 出现 "QCA setup on UART is completed"，再重设地址并上电：
sudo systemctl restart bt-addr.service
bluetoothctl power on && bluetoothctl show | grep Powered

# 情形 B：控制器在但 power on 失败（地址未设）
sudo systemctl restart bt-addr.service && bluetoothctl power on
```

> 留档取证：`sudo cp /sys/class/devcoredump/devcd1/data /tmp/bt-memdump.bin` 或抓包 `sudo btmon -w /tmp/bt.log &`。
