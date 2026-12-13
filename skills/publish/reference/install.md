## 📦 下载与刷机方式

### 升级

v3.x 的系统都支持直接升级

通过cat /mnt/sysmod/boot/sirius-version` 能查看当前版本，如果显示找不到文件代表系统是v3.0。（也能直接升级）

#### 升级：无线升级
**v3.1.1 及以上**　在手机上运行以下命令。脚本直连 GitHub API 查询最新正式版，-p 表示自动使用代理加速

```sh
sudo /mnt/sysmod/glue/scripts/sirius-kernel-update.py -p
```

**从 v3.1 及以前**　先下载支持自动代理新版脚本，再运行：

```sh
curl -fSLO https://raw.githubusercontent.com/57UU/sirius-distro/v3.1.1/glue/scripts/sirius-kernel-update.py && sudo python3 ./sirius-kernel-update.py -p
```

离线安装本版时，可以运行 `sudo python3 ./sirius-kernel-update.py -f kernel-3.1.1.tar.xz` 指定文件

#### 升级：Fastboot 升级

手机进入 Fastboot 后，在电脑上运行：

```sh
fastboot flash system kernel-3.1.1.img && fastboot reboot
```

无线升级 与 Fastboot 升级是等价的。

### 全新安装或从 v2.x 升级

全新安装需下载 v3.0 的 [boot.img](https://github.com/57UU/sirius-distro/releases/download/v3.0/boot.img)

下载当前Release提供的 kernel-3.1.1.img

并任选一个 rootfs：
- GNOME [debian-trixie-sirius-gnome-20261122-1412.simg.7z](https://github.com/57UU/sirius-distro/releases/download/v3.0/debian-trixie-sirius-gnome-20261122-1412.simg.7z)
- Server [debian-trixie-sirius-server-20261122-1412.simg.7z](https://github.com/57UU/sirius-distro/releases/download/v3.0/debian-trixie-sirius-server-20261122-1412.simg.7z)

刷写 userdata 会 **清空用户数据**，请先备份。解压并刷入这三个镜像：

```sh
fastboot erase dtbo 
fastboot flash boot boot.img 
fastboot flash system kernel-3.1.1.img 
fastboot flash userdata debian-trixie-sirius-*.simg 
fastboot reboot
```

写入 userdata 可能需要十几分钟，请等待自动重启。默认登录为 `u57u` / `1234`。