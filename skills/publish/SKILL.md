---
name: publish
description: >-
  Guide and execute releasing a new version of sirius-distro, covering CHANGELOG.md
  versioning, kernel/boot/rootfs image builds, compatibility and validation rules
  required by the on-device auto-updater (sirius-kernel-update.py), Git tagging,
  and GitHub Release publishing. Use when the user asks to publish, release, cut
  a new version, prepare an OTA kernel release, or troubleshoot why an uploaded
  release is rejected by the updater.
---

# sirius-distro 发版流程（结合自动更新器）

本技能描述如何在 `sirius-distro` 仓库准备、构建、校验并发布正式版本，确保产物与手机端自动更新器 [sirius-kernel-update.py](../../glue/scripts/sirius-kernel-update.py) 完全兼容。

> [!IMPORTANT]
> 遵循仓库 `AGENTS.md` 约定：**除非用户明确要求 commit / tag / push / 创建 Release，否则只停留在本地修改 `CHANGELOG.md`、构建和校验产物阶段，不私自提交或推送。**

## 1. 确定发版范围与兼容策略

发版前先确认本次变更涉及的分区：

| 变更范围 | 发布产物 | 手机端升级方式 |
|---|---|---|
| 仅 `kernel/`、`firmware/`、`boot/initrd/`、`glue/`（且 `glue/ABI` 未变） | `build/kernel-<版本>.tar.xz` | 就地 OTA：`sudo /mnt/sysmod/glue/scripts/sirius-kernel-update.py` |
| 含 `boot`（U-Boot / `bootargs`）或 `rootfs/`（GNOME / Server）变更 | 额外附带 `build/boot.img`、`debian-trixie-sirius-{gnome,server}-<TAG>.simg.7z` | 全量 Fastboot 刷机（仅内核部分仍可由更新器 OTA，除非 `glue/ABI` 变更） |
| 变更了 `glue/ABI` 或跨层契约（见 [docs/KERNEL-IMG-STORE.md](../../docs/KERNEL-IMG-STORE.md) §2） | `kernel-<版本>.tar.xz` + `rootfs` 镜像 | **必须通知用户同批 Fastboot 重刷 `rootfs + system`**（`新 rootfs + 旧 system` 会启动失败） |

## 2. 自动更新器（`sirius-kernel-update.py`）强约束

发布端**必须**同时满足以下规则，否则手机端无参在线升级会报错或跳过：

1. **GitHub Release 必须是正式且最新的 Release**：
   - 更新器请求 `https://api.github.com/repos/57UU/sirius-distro/releases/latest`。
   - **禁止**标记为 Draft 或 `--prerelease`，否则 API 不会返回该版本。
2. **Tag 与镜像内 `/boot/sirius-version` 必须匹配**：
   - 更新器用 `Version.parse()` 归一化版本号（`v?(\d+)(?:\.(\d+))?(?:\.(\d+))?(suffix)?`），例如 `v3.1`、`3.1`、`3.1.0` 视为相等，但 **`3.1+` 不等于 `3.1`**。
   - 更新器挂载下载镜像后会读取 `/boot/sirius-version`，若与 Release `tag_name` 不匹配（且不为 `unknown`），直接中止更新：`Image version ... does not match GitHub release ...`。
   - 镜像版本号由 [kernel/build-kernel-img.py](../../kernel/build-kernel-img.py) 的 `image_version()` 从 `CHANGELOG.md` 推导：**只要 `## [Unreleased]` 下存在非空变更条目，版本号就会自动追加 `+`（如 `3.0+`）**。因此正式构建前必须清空 `Unreleased`。
3. **资产筛选与命名规则**：
   - 更新器先过滤文件名包含 `kernel`（不区分大小写）的资产。
   - 按后缀优先级依次匹配：`.tar.xz` > `.tar.gz` > `.tgz` > `.tar.bz2` > `.tar.zst` > `.tar` > `.img`（**不支持 `.7z`**）。
   - 在命中的最高优先级后缀中，优先选 `kernel-<版本><后缀>`（与 tag 匹配），其次 `kernel<后缀>`，且最终候选必须**唯一**。
   - **避坑**：若同时上传 `boot.img` 或压缩后的 `rootfs` 镜像，文件名中**绝对不要**包含 `kernel` 字样（例如不要命名为 `rootfs-with-kernel.tar.xz`），否则会被误判为多内核资产而报错。
4. **压缩包与 ext4 镜像结构要求**：
   - 压缩包内必须包含**唯一**匹配 `(?:^|/)[^/]*kernel[^/]*\.img$` 的普通文件。`./build.sh kernel` 自动生成的 `build/kernel-<版本>.tar.xz` 仅包含顶层 `kernel-<版本>.img`，天然满足要求。
   - 镜像必须是原始 ext4，且非空包含 `boot/Image`、`boot/efi/BOOTAA64.EFI`、`boot/initrd.cpio.gz`、`boot/dtb/sdm710-xiaomi-sirius.dtb`、`boot/extlinux/extlinux.conf`、`glue/manifest` 及目录 `lib/modules`、`lib/firmware`。
   - 解压后的镜像大小不能超过 `/dev/mmcblk0p79` 分区上限及手机 `/run` 可用内存（预留 16 MiB）。`./build.sh kernel` 默认使用 `resize2fs -M` 缩容导出。

## 3. 发版执行步骤

### Step 1: 前置状态检查

1. 检查仓库与子模块状态，确认所有待发版改动已就绪：
   ```bash
   git status
   git submodule status
   ```
2. 若本次包含内核源码更新，先确认 `kernel/linux-sirius/` 已完成编译且产出了 `arch/arm64/boot/Image` 与 `arch/arm64/boot/dts/qcom/sdm710-xiaomi-sirius.dtb`。

### Step 2: 整理 `CHANGELOG.md`

1. 按 [CHANGELOG.md](../../CHANGELOG.md) 顶部约定，将 `## [Unreleased]` 下的条目归入新版本标题（格式：`## [3.1](https://github.com/57UU/sirius-distro/compare/v3.0...v3.1) - YYYY-MM-DD`），条目按 `boot` / `kernel` / `rootfs` / `system` 分类，面向用户描述显著变更（勿直接搬运 `git log`）。
2. 将 `## [Unreleased]` 的对比链接更新为 `compare/v<新版本>...HEAD`，并清空其下的列表条目（不留任何非空正文，避免版本号带 `+`）。
3. 校验版本号解析结果无 `+`：
   ```bash
   python3 -c '
   import importlib.util
   from pathlib import Path
   spec = importlib.util.spec_from_file_location("b", "kernel/build-kernel-img.py")
   m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
   print(m.image_version(Path("CHANGELOG.md")))
   '
   ```

### Step 3: 构建发布产物

1. 构建 `initrd` 与 `kernel`（`system` 分区镜像及 `.tar.xz` 归档，默认这个）：
   ```bash
   ./build.sh initrd
   ./build.sh kernel   # 需要 root 或免密 sudo
   ```
   确认产出 `build/kernel-<版本>.img` 与 `build/kernel-<版本>.tar.xz`。
2. 仅当用户点明全量发版（需同时提供 `boot` 或 `rootfs`）时，按需构建其余目标：
   ```bash
   ./build.sh boot
   ./build.sh rootfs-gnome   # 需提前准备 SIRIUS_BASE
   ./build.sh rootfs-server
   ```
   若要压缩 rootfs `.simg` 上传（如 `debian-trixie-sirius-gnome-<TAG>.simg.7z`），确保归档名中不含 `kernel`。

### Step 4: 离线回归测试与产物验收

1. 运行仓库离线测试套件：
   ```bash
   bash scripts/test-glue.sh
   python3 -B scripts/test-kernel-update.py
   python3 -B scripts/test-build.py
   ```
2. 校验镜像内部版本号与目标 Tag（`v<版本>`）一致，并检查归档顶层结构：
   ```bash
   debugfs -R "cat /boot/sirius-version" build/kernel-<版本>.img
   tar -tf build/kernel-<版本>.tar.xz
   ```
3. （推荐）正式发版前在手边设备通过本地升级测试：
   - 将 `build/kernel-<版本>.tar.xz` 传到手机（如 `scp ... u57u@172.16.42.1:~/`）。
   - 在手机执行：
     ```bash
     sudo /mnt/sysmod/glue/scripts/sirius-kernel-update.py -f ~/kernel-<版本>.tar.xz
     ```
   - 确认输出 `Image version: v<版本>` 且无 `glue ABI` 意外告警；选 `y` 重启后，运行 `sudo /mnt/sysmod/glue/scripts/sirius-test` 验收硬件与服务。

### Step 5: 提交、打 Tag 与发布 GitHub Release

> [!CAUTION]
> 仅在用户明确同意或要求发版时执行以下推送和发布命令。

1. 提交变更并推送 tag（tag 名必须为 `v<版本>`，与 `/boot/sirius-version` 一致）：
   ```bash
   git add CHANGELOG.md
   git commit -m "chore: release v<版本>"
   git tag -a v<版本> -m "Release v<版本>"
   git push origin HEAD v<版本>
   ```
2. 生成中英文 Release Notes，保存到 `workspace/build/release-v<版本>-notes.md`。按本次 CHANGELOG 撰写更新说明，在中文、英文说明末尾分别保留「📦 下载与刷机方式」和「📦 Downloads & Flashing」。仅发布 system OTA 时也要保留这两节。
   - 列出本版附件。如果首次安装还需旧版的 `boot.img` 和 rootfs，给出兼容版本的下载链接。按本次兼容范围写明手机端在线及本地升级、Fastboot 单刷 system、全新安装或跨版本全量刷机的方法。
   - 中文在线升级示例用 `sudo /mnt/sysmod/glue/scripts/sirius-kernel-update.py -p`，英文用 `sudo /mnt/sysmod/glue/scripts/sirius-kernel-update.py`。若旧系统缺少脚本或相应选项，给出当前发布标签下的脚本下载地址，首次运行也遵循同一语言约定。离线升级使用 `-f`。
3. 使用 `gh` 创建正式 Release（必须为正式版，不加 `--prerelease` / `--draft`）：
   - 仅发内核 / system OTA 更新时：
     ```bash
     gh release create v<版本> \
       --repo 57UU/sirius-distro \
       --title "v<版本>" \
       --notes-file workspace/build/release-v<版本>-notes.md \
       build/kernel-<版本>.tar.xz
     ```
   - 全量发版时，附带 `build/boot.img` 与压缩后的 rootfs 镜像（例如 `*.simg.7z`），并在 Release Notes 顶部注明是否需要重新刷写 `boot` / `rootfs`（若 `glue/ABI` 变更需加粗提示使用 Fastboot 同批重刷）。

### Step 6: 线上 OTA 链路最终确认

1. 检查 GitHub `releases/latest` 接口是否已指向新版本且包含 `kernel-<版本>.tar.xz`：
   ```bash
   gh release view v<版本> -R 57UU/sirius-distro
   curl -fsSL https://api.github.com/repos/57UU/sirius-distro/releases/latest | python3 -m json.tool | head -n 40
   ```
2. 在运行旧版本（如 `v3.0`）的设备上执行无参在线更新，确认能正确识别、下载并校验：
   ```bash
   sudo /mnt/sysmod/glue/scripts/sirius-kernel-update.py
   ```
   确认终端显示 `GitHub release: v<版本>` 与 `File: kernel-<版本>.tar.xz (...)`，完成重启后检查 `cat /mnt/sysmod/boot/sirius-version` 与 `sudo /mnt/sysmod/glue/scripts/sirius-test`。

## 4. 常见发布故障排查

| 现象 | 原因 | 处理方法 |
|---|---|---|
| 更新器报 `Image version v3.0+ does not match GitHub release v3.1` | 构建 `kernel` 前 `CHANGELOG.md` 未清空 `Unreleased`，或尚未将新版本标题写入 `CHANGELOG.md` | 更新 `CHANGELOG.md` 后重新 `./build.sh kernel`，并替换 Release 中的 `kernel-<版本>.tar.xz` |
| 更新器报 `has multiple kernel images` | Release 上传了多个文件名含 `kernel` 的同后缀文件（如旧版与新版并存） | 删除多余含 `kernel` 的同优先级资产，只保留单一 `kernel-<版本>.tar.xz` |
| 更新器仍拉取旧版本 Release | 新建 Release 被标为 Pre-release / Draft，或存在版本号格式异常 | 在 GitHub 取消 Pre-release 并设为 Latest Release |
| 更新器提示 `The latest release has no supported kernel image or tar archive` | 仅上传了 `.7z` 归档（如早期 `kernel.7z`） | 补传 `./build.sh kernel` 产出的 `kernel-<版本>.tar.xz` |
| 更新器提示 `glue ABI ...` 警告 | 本次调整了 `glue/ABI`，旧 rootfs 不兼容新 glue | 在 Release Notes 明确告知用户需通过 Fastboot 重刷 `rootfs + system` |
