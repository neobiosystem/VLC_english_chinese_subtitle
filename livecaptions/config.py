"""Configuration object plus credential/path resolution helpers."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field


@dataclass
class Config:
    model_path: str
    device: str = "cpu"
    compute_type: str = "int8"
    cpu_threads: int = 4

    # segmentation
    min_silence_ms: int = 600
    max_utterance_s: float = 8.0
    min_utterance_ms: int = 300
    vad_threshold: float = 0.5
    vad_neg_threshold: float = 0.35
    partials: bool = False

    # translation
    translate: bool = True
    translate_models: list[str] = field(
        default_factory=lambda: ["deepseek-flash", "deepseek-v4-flash[1m]", "deepseek-v4-pro"]
    )
    translate_timeout: float = 8.0

    # display
    sync_delay: float = 0.0
    stale_after: float = 8.0
    font_en: int = 24
    font_zh: int = 28
    width_frac: float = 0.8
    bottom_margin: int = 48

    # vlc / source
    vlc_url: str = "http://127.0.0.1:8080"
    vlc_password: str = ""
    variant_bitrate: int = 0
    live_start_index: int = -1

    # modes
    dry_run: bool = False
    srt_path: str | None = None
    log_level: str = "INFO"
    duration: float | None = None


def _package_dir() -> str:
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def load_dotenv(path: str | None = None) -> None:
    """Load simple KEY=VALUE lines from .env without overriding real env vars."""
    path = path or os.path.join(_package_dir(), ".env")
    if not os.path.isfile(path):
        return
    try:
        with open(path, encoding="utf-8") as handle:
            for line in handle:
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                key, value = line.split("=", 1)
                key = key.strip()
                value = value.strip().strip('"').strip("'")
                if key and key not in os.environ:
                    os.environ[key] = value
    except OSError:
        pass


def default_model_path() -> str:
    return os.path.join(_package_dir(), "models", "faster-whisper-base.en")


def default_mcp_json() -> str:
    return os.path.join(
        _package_dir(), "..", "extracted", "vlc-mcp-main", ".mcp.json"
    )


def resolve_vlc_password(mcp_json: str | None = None) -> str:
    """Password precedence: env -> vlcrc -> .mcp.json. Never logged."""
    password = os.environ.get("VLC_HTTP_PASSWORD")
    if password:
        return password

    vlcrc = os.path.expanduser("~/Library/Preferences/org.videolan.vlc/vlcrc")
    try:
        with open(vlcrc, encoding="utf-8", errors="replace") as handle:
            for line in handle:
                if line.startswith("http-password="):
                    return line.split("=", 1)[1].strip()
    except OSError:
        pass

    path = mcp_json or default_mcp_json()
    try:
        with open(path, encoding="utf-8") as handle:
            data = json.load(handle)
        servers = data.get("mcpServers") or {}
        for server in servers.values():
            env = (server or {}).get("env") or {}
            value = env.get("VLC_HTTP_PASSWORD")
            if value:
                return value
    except (OSError, ValueError):
        pass
    return ""
