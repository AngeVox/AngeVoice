# 克隆参考音频目录说明

小智宿主机目录：

```text
xiaozhi-server/data/angevoice_prompts/
```

默认参考音频文件：

```text
reference.wav
```

容器内路径：

```text
/opt/xiaozhi-esp32-server/data/angevoice_prompts/reference.wav
```

更换克隆声音可替换此文件，需使用真实 WAV，不能只改扩展名。选择清晰单人声音，MOSS 默认裁剪至 8 秒；ZipVoice 建议少于 3 秒，服务最长允许 15 秒。

ZipVoice 临时克隆时将 `voice` 留空，还需要在小智智控台或 `.config.yaml` 中填写 `prompt_text`，内容必须和参考音频实际朗读文本一致。
