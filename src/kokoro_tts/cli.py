"""AngeVoice command line interface.

``angevoice`` is the recommended executable name. ``kokoro-tts`` remains
available for scripts created before the project was branded as AngeVoice.
"""

import argparse
import logging
import sys
from pathlib import Path

from . import __version__


def _native_weight_providers():
    from .engines.cosyvoice3_assets import CosyVoice3Settings
    from .engines.ming_omni_assets import MingOmniSettings
    return {"cosyvoice3": CosyVoice3Settings, "ming-omni": MingOmniSettings}


def _help(zh: str, en: str) -> str:
    """Keep Chinese help unless the output stream cannot display it."""
    try:
        zh.encode(getattr(sys.stdout, "encoding", None) or "utf-8")
    except UnicodeEncodeError:
        return en
    return zh


def main():
    prog = Path(sys.argv[0]).name or "angevoice"
    parser = argparse.ArgumentParser(
        prog=prog,
        description=_help(
            "AngeVoice — 轻量级中文 TTS 服务，基于 Kokoro v1.1 模型构建",
            "AngeVoice - lightweight Chinese text-to-speech service",
        ),
    )
    parser.add_argument("--version", action="version", version=f"AngeVoice {__version__}")
    sub = parser.add_subparsers(dest="command", help=_help("子命令", "Subcommands"))

    serve_p = sub.add_parser("serve", help=_help("启动 HTTP 服务", "Start the HTTP service"))
    serve_p.add_argument("--host", default=None, help=_help("监听地址 (默认 0.0.0.0)", "Bind address (default: 0.0.0.0)"))
    serve_p.add_argument("--port", type=int, default=None, help=_help("端口 (默认 8000)", "Port (default: 8000)"))
    serve_p.add_argument("--device", choices=["auto", "cpu", "cuda"], default=None, help=_help("推理设备", "Inference device"))
    serve_p.add_argument("--model-dir", default=None, help=_help("模型目录路径", "Model directory"))
    serve_p.add_argument("--workers", type=int, default=None, help=_help("工作进程数", "Number of workers"))

    synth_p = sub.add_parser("synth", help=_help("合成语音到文件", "Synthesize speech to a file"))
    synth_p.add_argument("text", help=_help("要合成的文本", "Text to synthesize"))
    synth_p.add_argument("-o", "--output", default="output.wav", help=_help("输出文件路径", "Output file path"))
    synth_p.add_argument("-v", "--voice", default="zm_010", help=_help("音色名称", "Voice name"))
    synth_p.add_argument("-s", "--speed", type=float, default=1.0, help=_help("语速", "Speech speed"))
    synth_p.add_argument("--device", choices=["auto", "cpu", "cuda"], default=None, help=_help("推理设备", "Inference device"))
    synth_p.add_argument("--model-dir", default=None, help=_help("模型目录路径", "Model directory"))

    voices_p = sub.add_parser("voices", help=_help("列出可用音色", "List available voices"))
    voices_p.add_argument("--model-dir", default=None, help=_help("模型目录路径", "Model directory"))

    weights_p = sub.add_parser(
        "prepare-weights", help=_help("下载并校验可选模型的 GGUF 权重", "Download and verify optional GGUF model weights"),
    )
    weights_p.add_argument("model", choices=tuple(_native_weight_providers()), help=_help("模型 ID", "Model ID"))
    weights_p.add_argument(
        "-o", "--output", type=Path,
        help=_help("目标文件，默认使用该模型配置的权重路径", "Destination file (default: configured model weights path)"),
    )
    weights_p.add_argument(
        "--source", choices=("auto", "huggingface", "modelscope", "offline"),
        help=_help(
            "仅本次指定优先模型源；不改变服务设置或解除离线模式",
            "Preferred source for this run only; does not override offline mode or change service settings",
        ),
    )

    args = parser.parse_args()

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        datefmt="%H:%M:%S",
    )

    if args.command == "serve":
        from .config import load_config
        from .server import run_server

        config = load_config(
            model_dir=args.model_dir,
            device=args.device,
            host=args.host,
            port=args.port,
            workers=args.workers,
        )
        run_server(config)

    elif args.command == "synth":
        from .config import load_config
        from .engine import TTSEngine

        config = load_config(model_dir=args.model_dir, device=args.device)
        engine = TTSEngine(config)
        engine.load()
        path = engine.synthesize_file(
            text=args.text,
            output_path=args.output,
            voice=args.voice,
            speed=args.speed,
        )
        print(f"✅ 音频已保存: {path}")

    elif args.command == "voices":
        from .config import load_config

        config = load_config(model_dir=args.model_dir)
        voices = config.get_voices()
        if voices:
            print(f"可用音色 ({len(voices)} 个):")
            for v in voices:
                print(f"  - {v}")
        else:
            print("⚠️ 未找到音色文件，请检查模型目录")

    elif args.command == "prepare-weights":
        from .admin_config.schema import read_runtime_config_value
        from .config import TTSConfig, apply_env
        from .engines.native_weights import WeightPreparationError, prepare_weights

        provider = _native_weight_providers()[args.model]
        checkpoint = provider.weights_checkpoint
        configured = provider.from_env().weights
        destination = args.output or configured
        if destination is None:
            weights_p.error("请配置模型的权重路径，或用 --output 指定目标文件。")
        cfg = TTSConfig(model_dir=destination.expanduser().parent)
        apply_env(cfg)
        cfg.model_source = read_runtime_config_value(cfg, "model_source")
        if args.source and cfg.model_source != "offline":
            cfg.model_source = args.source
        try:
            prepared = prepare_weights(checkpoint, destination, config=cfg)
        except WeightPreparationError as exc:
            parser.exit(1, f"权重准备失败：{exc}\n")
        except KeyboardInterrupt:
            parser.exit(130, "下载已停止。可使用同一目标路径重试。\n")
        print(f"已校验权重：{prepared}")

    else:
        parser.print_help(sys.stderr)
        parser.exit(2, "\n错误：缺少子命令。\n")


if __name__ == "__main__":
    main()
