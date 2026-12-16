# CosyVoice 3 和 Ming-Omni 合成速度

**只用 CPU 时：建议离线合成。** 在工作台关闭「边生成边播放」，等整段生成完成后再听或下载。这里的「离线」只指不边播边生成，不用关网络。需要即时对话时先试 Kokoro。使用 GPU 仍请先在管理后台确认模型实际运行在 CUDA，没有回退到 CPU。

## 怎么测的

实测日期：2026-12-13。以下是两款引擎的短文本对比，不是五模型发行镜像的验收结果。

- 同一段 42 个汉字的中文播报（含标点共 47 字符），同一段约 3.48 秒的清晰参考录音和对应原文。用共用音色库，缓存关闭；每组一条冷请求、三条热请求，记录中位数。
- CosyVoice 3 使用 Fun-CosyVoice3-0.5B-2512 Q8_0、种子 1986；Ming-Omni 使用 0.5B orig、种子 42。走 AngeVoice HTTP 接口、整段 WAV，分别为 24 kHz 和 44.1 kHz。只计合成请求至完整 WAV 返回，不计下载模型、启动 HTTP 服务、首个可播放包或浏览器播放。
- **RTF（实时系数）＝等待秒数 ÷ 生成的音频秒数**，越小越快。0.5 表示每秒音频耗时约 0.5 秒；2.0 表示每秒音频耗时约 2 秒。冷请求是该模型未加载时的第一次合成，不一定是完全冷盘。
- 这些是短文本、单请求下的速度，不保证长文吞吐、并发性能、流式稳定性或主观音质。不同电脑的散热、线程、驱动和参考录音都会影响结果。运行方式不一致的结果单独标注，不混排。

## 实测结果

<!-- BENCH_TABLE_START -->

| 设备 / Device | 后端 / Backend | 模型 / Model | 冷请求 / Cold (s) | 热请求 / Warm (s) | 热音频 / Audio (s) | 热 RTF / Warm RTF |
| --- | --- | --- | ---: | ---: | ---: | ---: |
| Core i3-9100T NAS | CPU | CosyVoice 3 | 83.98 | 96.74 | 10.08 | 9.60 |
| Core i3-9100T NAS | CPU | Ming-Omni | 66.03 | 61.14 | 10.24 | 5.97 |
| Core i5-10200H | CPU | CosyVoice 3 | 63.36 | 60.03 | 10.08 | 5.96 |
| Core i5-10200H | CPU | Ming-Omni | 40.50 | 37.31 | 10.24 | 3.64 |
| Ryzen 5 5600X · WSL2 | CPU | CosyVoice 3 | 44.96 | 33.70 | 10.08 | 3.34 |
| Ryzen 5 5600X · WSL2 | CPU | Ming-Omni | 63.33 | 50.76 | 10.24 | 4.96 |
| Tesla P4 · i3-9100T NAS | CUDA | CosyVoice 3 | 14.92 | 5.06 | 9.72 | 0.52 |
| Tesla P4 · i3-9100T NAS | CUDA | Ming-Omni | 12.00 | 8.09 | 10.88 | 0.74 |
| RTX 3070 · Ryzen 5 5600X · WSL2 | CUDA | CosyVoice 3 | 10.05 | 2.20 | 10.04 | 0.22 |
| RTX 3070 · Ryzen 5 5600X · WSL2 | CUDA | Ming-Omni | 12.54 | 2.34 | 11.20 | 0.21 |

<!-- BENCH_TABLE_END -->

CPU 组限制在最多 4 个 CPU（WSL2 用四个物理核心绑核）；模型运行库内部线程数不一定相同。i3-9100T NAS 在日常负载下测试，CosyVoice 3 有一轮明显变慢；没有删掉慢样本。这里不做通用 CPU 性能排名。

平台使用匹配的运行库；架构和编译选项不完全相同。两台 NAS 用 Linux 容器，5600X / RTX 3070 用 Windows 上的 WSL2，不是 Windows 原生或裸机 Linux 测试。

测试使用各设备匹配的验证库；编译目标和运行环境见 [CUDA 运行库构建指南](NATIVE_CUDA_RELEASE.md)。

## A311D / ARM64 真机实测

设备是 Amlogic A311D（OneThing Cloud OES），可用物理内存总量约 3.58 GiB，另有约 1.19 GiB zram swap。用全部 6 个在线 CPU 核心，不限制 CPU 或内存；测试期间暂停 Miloco。走 audio.cpp 原生 C API 做冷启动参考音色克隆，不经过 AngeVoice HTTP。这组结果不与上面的 x86 HTTP 热测混比。

| 模型 | ARM64 CPU 实测结果 |
| --- | --- |
| CosyVoice 3（Q8_0） | 短句生成有效的 24 kHz 单声道 WAV，3.84 秒音频等了 150.04 秒（含加载）；仅渲染约 139.17 秒，RTF 36.24，进程峰值内存约 2.42 GiB。 |
| Ming-Omni 0.5B（原始精度） | 短句约 11.74 秒建立 CPU 会话，275 秒内未出音；改用 Bookworm 构建时，首次「你好。」在 210 秒内未出音；延长窗口复测后，352.68 秒生成 1.60 秒、44.1 kHz 单声道 WAV，正常退出，无内核 OOM。仅渲染 333.78 秒（RTF 208.61），进程峰值 RSS 约 2.63 GiB。 |

在这台 4 GiB 级设备上，需要快速交互先试 Kokoro；CosyVoice 3 只适合能接受较长等待的离线合成，不推荐用这台设备跑 Ming-Omni（长测期间可用内存最低约 89 MiB，交换空间几乎耗尽）。这里验证的是原生 ARM64 库，不代表完整 Docker / 飞牛安装包已验收，也不代表其他 ARM64 设备速度相同。

[五模型发布验收](RELEASE_GATE.md)另行核对相同版本的镜像、运行库、设备和音频结果。

## English summary

These short prompts compare two engines, not all five release engines. The Ryzen 5600X and RTX 3070 measurements used WSL2 on Windows, not native Windows or bare-metal Linux.

For CPU-only systems, prefer full-clip synthesis for CosyVoice 3 and Ming-Omni: turn off live playback and wait for the clip before listening or downloading. Use Kokoro for interactive speech. **RTF** is wall seconds per second of generated audio; lower is faster. Cold includes the first request's model loading, warm is the median of three requests with caching disabled, and these measurements do not describe streaming time-to-first-audio.

On the 4 GiB-class A311D test unit, native ARM64 CosyVoice 3 produced 3.84 seconds of audio in about 150 seconds. Ming-Omni completed after the initial test windows were extended: 352.68 seconds for 1.60 seconds of audio, with no kernel OOM but nearly exhausted swap. This was a native-reference-cloning probe, not a packaged ARM64 acceptance test or a result for all ARM hardware.
