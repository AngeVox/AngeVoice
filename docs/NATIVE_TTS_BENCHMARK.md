# CosyVoice 3 和 Ming-Omni 跑起来有多快？

**只用 CPU，想快速听到语音，先试 Kokoro。** 如果想用 CosyVoice 3 或 Ming-Omni，建议关掉「边生成边播放」，等整段生成后再听。这不会断开网络。

下面的数字是**生成 1 秒音频大约要等几秒**。例如 0.5 表示生成 10 秒音频约等 5 秒。结果取模型加载后的短文本测试，不包含首次加载、模型下载或开始播放前的等待。你的机器、参考录音和文本不同，时间也会不同。

| 设备 | 使用方式 | CosyVoice 3 | Ming-Omni |
| --- | --- | ---: | ---: |
| Core i3-9100T | CPU | 9.60 秒 | 5.97 秒 |
| Core i5-10200H | CPU | 5.96 秒 | 3.64 秒 |
| Ryzen 5 5600X | CPU，Windows 上的 WSL2 | 3.34 秒 | 4.96 秒 |
| Tesla P4 | CUDA | 0.52 秒 | 0.74 秒 |
| RTX 3070 | CUDA，Windows 上的 WSL2 | 0.22 秒 | 0.21 秒 |

**4 GB 级 ARM64 小主机：** 在一台 A311D 设备上，CosyVoice 3 从冷启动到生成约 4 秒音频用了约 150 秒，Ming-Omni 生成不到 2 秒音频用了约 353 秒。这是直接运行 ARM64 原生库的结果，和上表的热机测试不能直接比较，也不代表 Docker 或飞牛整包的表现。这类机器日常使用建议选 Kokoro。

**用 NVIDIA 显卡：** 优先试标准 GPU 模式；驱动或运行库不兼容时，再试 Legacy。合成一句后，到管理后台看实际设备是不是 CUDA。为减小体积，两种 GPU 镜像都没另带 CosyVoice 3 和 Ming-Omni 的 CPU 运行库，不会自动改跑 CPU。想用纯 CPU 就选 CPU 镜像。

[Docker 安装与设备选择](DEPLOYMENT_PROFILES.md) · [模型选择与使用](MODEL_RUNTIME.md) · [故障排查](TROUBLESHOOTING.md)

## English: how fast is it?

The table shows **seconds spent generating one second of audio**, using short requests after the model was loaded. For example, 0.5 means about five seconds of synthesis for a ten-second clip. The table does not include downloading the model, loading it for the first time, or the wait before playback starts. The Ryzen 5 5600X and RTX 3070 tests used WSL2 on Windows.

On a 4 GB-class A311D device, a cold run took about 150 seconds to make nearly four seconds of CosyVoice 3 audio; Ming-Omni took about 353 seconds for less than two seconds of audio. These runs used the native ARM64 library directly, so they are not comparable with the warm results above or with a full Docker or fnOS installation.

On CPU-only machines, try Kokoro first for interactive speech. If you use CosyVoice 3 or Ming-Omni, turn off live playback and wait for the clip to finish. On NVIDIA hardware, try the standard GPU profile first, then Legacy if the driver or runtime is incompatible. Check the actual device in the admin console after generating a clip. To save space, both GPU images omit the additional CPU libraries for CosyVoice 3 and Ming-Omni. Neither engine switches to CPU automatically. Use the CPU image for CPU-only synthesis.
