"""CLI entry point: wire configuration, sinks, overlay, and the pipeline."""

from __future__ import annotations

import argparse
import logging
import os
import threading

from .config import Config, default_model_path, load_dotenv, resolve_vlc_password

log = logging.getLogger(__name__)

DEFAULT_TRANSLATE_MODELS = ["deepseek-flash", "deepseek-v4-flash[1m]", "deepseek-v4-pro"]


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="livecaptions", description="Real-time EN->ZH captions for VLC live streams."
    )
    parser.add_argument("--model", default=None, help="Path to a local faster-whisper model dir.")
    parser.add_argument("--device", default="cpu")
    parser.add_argument("--compute-type", default="int8")
    parser.add_argument("--cpu-threads", type=int, default=4)

    parser.add_argument("--min-silence-ms", type=int, default=600)
    parser.add_argument("--max-utterance-s", type=float, default=8.0)
    parser.add_argument("--min-utterance-ms", type=int, default=300)
    parser.add_argument("--vad-threshold", type=float, default=0.5)
    parser.add_argument("--vad-neg-threshold", type=float, default=0.35)
    parser.add_argument("--partials", action="store_true", help="(reserved) show interim text")

    parser.add_argument("--translate", dest="translate", action="store_true", default=True)
    parser.add_argument("--no-translate", dest="translate", action="store_false")
    parser.add_argument("--translate-model", default=os.environ.get("TRANSLATE_MODEL"))
    parser.add_argument("--translate-timeout", type=float, default=8.0)

    parser.add_argument("--sync-delay", type=float, default=0.0)
    parser.add_argument("--stale-after", type=float, default=8.0)
    parser.add_argument("--font-en", type=int, default=24)
    parser.add_argument("--font-zh", type=int, default=28)
    parser.add_argument("--width-frac", type=float, default=0.8)
    parser.add_argument("--bottom-margin", type=int, default=48)

    parser.add_argument("--vlc-url", default=os.environ.get("VLC_BASE_URL", "http://127.0.0.1:8080"))
    parser.add_argument("--vlc-password", default=None)
    parser.add_argument("--mcp-json", default=None)
    parser.add_argument("--variant-bitrate", type=int, default=0)
    parser.add_argument("--live-start-index", type=int, default=-1)

    parser.add_argument("--dry-run", action="store_true", help="Print captions; no overlay.")
    parser.add_argument("--no-overlay", action="store_true")
    parser.add_argument("--duration", type=float, default=None, help="Auto-exit after N seconds.")
    parser.add_argument("--srt", default=None, help="Write an SRT file for debugging.")
    parser.add_argument(
        "--control-port",
        type=int,
        default=int(os.environ.get("CAPTIONS_CONTROL_PORT", "8765")),
        help="UDP port for the control window (0 disables).",
    )
    parser.add_argument("--log-level", default="INFO")
    return parser


def _build_config(args) -> Config:
    model_path = args.model or default_model_path()
    password = args.vlc_password or resolve_vlc_password(args.mcp_json)
    if args.translate_model:
        models = [m.strip() for m in args.translate_model.split(",") if m.strip()]
    else:
        models = DEFAULT_TRANSLATE_MODELS
    return Config(
        model_path=model_path,
        device=args.device,
        compute_type=args.compute_type,
        cpu_threads=args.cpu_threads,
        min_silence_ms=args.min_silence_ms,
        max_utterance_s=args.max_utterance_s,
        min_utterance_ms=args.min_utterance_ms,
        vad_threshold=args.vad_threshold,
        vad_neg_threshold=args.vad_neg_threshold,
        partials=args.partials,
        translate=args.translate,
        translate_models=models,
        translate_timeout=args.translate_timeout,
        sync_delay=args.sync_delay,
        stale_after=args.stale_after,
        font_en=args.font_en,
        font_zh=args.font_zh,
        width_frac=args.width_frac,
        bottom_margin=args.bottom_margin,
        vlc_url=args.vlc_url,
        vlc_password=password,
        variant_bitrate=args.variant_bitrate,
        live_start_index=args.live_start_index,
        dry_run=args.dry_run,
        srt_path=args.srt,
        log_level=args.log_level,
        duration=args.duration,
    )


def main(argv=None) -> int:
    load_dotenv()
    args = build_parser().parse_args(argv)
    logging.basicConfig(
        level=getattr(logging, args.log_level.upper(), logging.INFO),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    cfg = _build_config(args)

    from .supervisor import Pipeline

    use_overlay = not cfg.dry_run and not args.no_overlay

    if use_overlay:
        from .overlay import OverlayController
        from .sinks import OverlaySink, SrtSink

        overlay = OverlayController(cfg)
        sink = OverlaySink(overlay)
        if cfg.srt_path:
            sink = SrtSink(cfg.srt_path, sink)
        pipeline = Pipeline(cfg, sink)

        if cfg.duration:
            def _auto_stop():
                import time

                time.sleep(cfg.duration)
                pipeline.request_stop()
                overlay.stop()

            threading.Thread(target=_auto_stop, daemon=True).start()

        control = None
        if args.control_port:
            from .control import ControlServer

            try:
                control = ControlServer(cfg, pipeline, overlay, port=args.control_port)
                control.start()
            except OSError as exc:
                log.warning("control server disabled: %s", exc)

        pipeline.start()
        try:
            overlay.run()  # blocks the main thread until Ctrl-C / stop
        finally:
            if control is not None:
                control.stop()
            pipeline.shutdown()
            overlay.close()
        return 0

    from .sinks import SrtSink, StdoutSink

    sink = StdoutSink()
    if cfg.srt_path:
        sink = SrtSink(cfg.srt_path, sink)
    pipeline = Pipeline(cfg, sink)
    if cfg.duration:
        def _auto_stop_dry():
            import time

            time.sleep(cfg.duration)
            pipeline.request_stop()

        threading.Thread(target=_auto_stop_dry, daemon=True).start()
    try:
        pipeline.run_blocking()
    finally:
        pipeline.shutdown()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
