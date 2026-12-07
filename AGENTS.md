# AI Policy
如果用户没有明确说明commit push，请不要私自commit，用户可能会自己验收。

无需sha校验码，不用校验文件。

## Forbidden

禁止write手机persist、modem 等不可恢复分区，只允许只读挂载。但允许ext4的自动恢复。

# Fastboot 刷机

如果当前在系统中，使用sudo reboot bootloader命令可以进入fastboot模式。

使用flash,reboot命令时设备可能在写emmc，很慢，假死是正常现象。等待十几分钟就好，不要强制停止(只有写userdata分区会这样)。

刷机的时候使用形如如下的命令，在最后面接上fastboot reboot放入后台shell执行。不需要busy waiting。
```sh
fastboot flash boot xxx.img && fastboot flash userdata xxx.simg && fastboot reboot
```

# locations

- boot、system、rootfs 打包的最终产物（`.img`、`.simg`、内核 `.tar.xz`）统一放在 `build/` 下。
- 中间产物（initrd、U-Boot 构建目录、rootfs 工作树、SIRIUS_BASE 原始树、临时目录）统一放 workspace/build/ 下；构建走仓库根 ./build.sh <target>，不要在别处新建临时目录

工作区：如果当前目录存在workspace/ 文件夹，直接去里面工作，如果不存在，则自行创建文件夹。.gitignore已经加入了，不用担心污染git仓库。

# 内核发布与升级

完整发版步骤见 [skills/publish/SKILL.md](skills/publish/SKILL.md)。

## 版本约定

- 基础版本号取 `CHANGELOG.md` 最新的数字版本标题（例如 `3.1` 对应 Release tag `v3.1` 与镜像内 `/boot/sirius-version`）；缺少版本文件的旧镜像显示 `unknown`。
- `Unreleased` 仍有变更条目时，文件名与镜像内版本自动加 `+`（如 `kernel-3.0+.img`、`kernel-3.0+.tar.xz` 和 `v3.0+`）。
- 正式发布前，先将 `Unreleased` 变更归入新版本标题，再运行 `./build.sh kernel`。

## 打包与 Release

- `./build.sh kernel` 直接产出原始 ext4 镜像 `build/kernel-<版本>.img` 和仅包含该镜像的归档 `build/kernel-<版本>.tar.xz`。指定 `OUT` 时，归档随镜像输出到同一目录。
- 正式 Release 默认上传 `kernel-<版本>.tar.xz`。

## 设备端升级（`sirius-kernel-update.py`）

- **在线升级**：无参数运行时，自动查询 `57UU/sirius-distro` 最新正式 Release，优先选择 `.tar.xz`，其次是其他 tar 归档，最后是 `.img`。
- **本地升级**：通过 `-f <镜像或 tar 归档>` 指定本地文件。
- **交互确认**：显示当前与候选版本，输入 `n` 取消（默认）、`y` 准备后立即重启、`l` 准备后等待手动重启。

# SSH 连手机

- USB 直连：ssh u57u@172.16.42.1；（默认密码 1234）或让用户链接wifi后告知ip地址
- 首次/重刷后先铺 key，以后免密码：WSL 里跑 ./scripts/sirius-ssh-init.sh user@host pubkey（需 sshpass）
- 重刷后 host key 会变，连不上先清旧 key，再重连
