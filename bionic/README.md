# ARM32 Bionic 运行库

`./build.sh kernel` 将 `bionic-arm32.tar.xz` 直接解包到 system 镜像的 `/glue/bionic/`。手机启动后从 `/mnt/sysmod/glue/bionic/` 访问。源码树的 `glue/` 保持原样，镜像里只保留解包后的文件。

- `bin/linker` 和 `lib/` 中的 32 位运行库来自小米 8 SE 的 PixelExperience Plus Android 13 镜像（2023-11-30），包括 Android Runtime、VNDK、liblog、libsync 和 libvndksupport。
- `lib/libprotobuf-cpp-full.so` 来自 Android 10 的 `/system/lib/vndk-29/`，用于匹配原厂相机库的依赖。
- `notices/` 保留提取时附带的许可说明。
- `vendor` 由构建脚本创建，指向 `/mnt/sirius-vendor`。原厂分区保持只读和 `noexec`，链接可用于读取数据。归档不包含厂商分区文件或相机探测程序。

在手机上运行兼容的 ARM32 Android 程序时，显式指定链接器和该进程的库路径。将 `app` 设为程序的绝对路径。

```sh
base=/mnt/sysmod/glue/bionic
LD_LIBRARY_PATH="$base/lib" "$base/bin/linker" "$app"
```

运行库不会修改系统的全局库搜索路径。缺少 Android 的 `/linkerconfig/ld.config.txt` 时，linker 会打印警告，仍可按上面的路径加载私有库。这个版本的 32 位 libc 要求进程 PID 不超过 65535，在高 PID 的主机上用 QEMU 测试时可使用独立的 PID 命名空间。

现有 `sirius-isp` 继续使用 Linux 原生接口。
