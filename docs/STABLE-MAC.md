# 稳定 MAC（WiFi / 蓝牙出厂地址与兜底）

主线默认读不到出厂 MAC（`ath10k_snoc` 随机地址、`btqca` 缺省 `00:00:00:00:5A:AD`），因此采用**「从 `persist` 读出厂地址 + 自编 LAA 兜底」**双层机制（LAA：`wlan0 = 02:57:55:08:5E:01`、`hci0 = 02:57:55:08:5E:02`；分发镜像给其他机器前须更换）。

> `sirius-glue-setup` 临时只读挂载 `persist`（默认 `mmcblk0p68`，备份 `p69`），从 `wlan_mac.bin` 和 `wlan_bt/bt.mac` 读取 Wi-Fi 和蓝牙地址。

## 1. WiFi（`wlan0`）

- **基础规则**：`glue/network/10-wlan0.link`（随 `kernel.img` 打包，定义匹配、命名与 LAA 备用地址）。
- **工厂 MAC 注入**：`sirius-glue-setup.service` 在 udev 与网络服务前只读挂载 `persist`，生成 `/run/systemd/network/10-wlan0.link.d/50-factory-mac.conf`（仅设置 `MACAddressPolicy=none` 与 `MACAddress=`；读不到时回落基础规则的 LAA）。
- **旧文件迁移与覆盖**：仅当 `/etc/systemd/network/10-wlan0.link` 与旧 initrd 按当前工厂地址生成的内容逐字一致时移除；用户修改的主文件或 `/etc/systemd/network/10-wlan0.link.d/90-user.conf` 保留并优先。
- **防扫描漂移**：`glue/run/NetworkManager/conf.d/sirius-server.conf`（开机链到 `/run`）配置 `wifi.scan-rand-mac-address=no`，防止 NM 扫描时随机改 MAC 导致 DHCP 拿错 IP。

## 2. 蓝牙（`hci0`）

- **启动时准备 NVM**。在 udev 和模块加载前，[`sirius-bt-nvm.py`](../glue/scripts/sirius-bt-nvm.py) 读取原厂 `bluetooth` 分区中的 `image/crnv21.bin`，确认第一个蓝牙标签为 6 字节的 BD_ADDR 后，把 `bt.mac` 的原始字节写到内存副本的偏移 `0x14`。地址缺失、长度不符、全零或全 FF 时用 `02:57:55:08:5E:02`。原厂分区和 system 均保持只读。
- **运行时校验**。驱动读取 `/run/sirius-glue/crnv21.bin`。开机和重新探测时，`sirius-bt-addr` 用 `/run/sirius-glue/bt.addr` 核对控制器地址，需要时用 `btmgmt --index 0 public-addr` 下发。两个临时文件均仅允许 root 读写。

## 3. 踩坑记录

- **`btmgmt` 卡死**：`stdin=/dev/null` 时 `btmgmt` 无视 `SIGTERM` 永久挂起，必须用 `timeout -s KILL` 包装。
- **蓝牙开关**。旧配置下直接执行 `btmgmt power off/on` 曾重置地址。使用原厂固件后，通过 BlueZ 连续开关三次均保留了本机地址。
- **时序窗口**：`public-addr` 仅在 pre-config 阶段有效（`power on` 后报 `0x0b Rejected`）；`bluetoothctl` 可能显示 BlueZ 缓存假象，以 `btmgmt info` / `hciconfig` 为准。
- **进程匹配**：`pkill -f btmgmt` 会误杀自身 shell，改用 `pkill -9 -x btmgmt`。
