# Venus VA-API 驱动

`./build.sh kernel` 随 system 镜像分发这里的 arm64 预编译件和 MIT 许可证。对应源码在
[`src/venus-vaapi-driver`](../../src/venus-vaapi-driver)，构建选项为 `-Dsirius=true`。

这是由应用进程加载的插件。它使用 Debian 提供的 libva、libdrm、libstdc++、libgcc 和 glibc，
不与 `glue/bin` 的私有运行库混用。内核模块 `venus-core.ko` 仍由 `modules_install` 打包。

开机时 [sirius-vaapi.conf](../tmpfiles.d/sirius-vaapi.conf) 在 Debian arm64 的 DRI 目录中创建
`msm_drv_video.so` 和 `venus_drv_video.so` 两个入口。已有同名文件或链接会保留。
本目录的相对软链接也支持直接指定 `LIBVA_DRIVERS_PATH=/mnt/sysmod/glue/vaapi` 试用。

## 更新预编译件

在仓库根目录重新编译，先在手机上用 `scripts/test-vaapi.sh` 测试 `build/vaapi/`。
验收后再更新此目录，保持 `msm_drv_video.so` 为相对软链接。

```bash
./build.sh vaapi
install -m 0644 build/vaapi/{venus_drv_video.so,LICENSE} glue/vaapi/
./build.sh kernel
```

构建依赖、回退开关和并发测试见 [Venus 笔记](../../docs/VENUS-NOTES.md#4-va-api)。
