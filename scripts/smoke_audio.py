#!/usr/bin/env python
"""Gate test: confirm the live HLS stream decodes into 16 kHz mono PCM.

Usage:
  python scripts/smoke_audio.py [--url URL] [--seconds 15]
"""

from __future__ import annotations

import argparse
import logging
import os
import sys
import threading
import time

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from livecaptions.config import Config, default_mcp_json, resolve_vlc_password  # noqa: E402
from livecaptions.hls import PCMReader  # noqa: E402
from livecaptions.vlc import VLCClient  # noqa: E402


def main(argv=None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", default=None)
    parser.add_argument("--seconds", type=float, default=15.0)
    parser.add_argument("--vlc-url", default="http://127.0.0.1:8080")
    parser.add_argument("--variant-bitrate", type=int, default=0)
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

    url = args.url
    if not url:
        client = VLCClient(args.vlc_url, resolve_vlc_password(default_mcp_json()))
        url = client.current_uri(client.status().get("currentplid"))
        print("current VLC uri:", url)
    if not url:
        print("No URL (is VLC playing?)", file=sys.stderr)
        return 2

    cfg = Config(model_path="unused", variant_bitrate=args.variant_bitrate)
    stop = threading.Event()
    collected: list[np.ndarray] = []
    total = [0]
    done = threading.Event()
    target = int(args.seconds * 16000)
    first_audio = [None]

    def on_pcm(pcm):
        if first_audio[0] is None:
            first_audio[0] = time.time()
        collected.append(pcm)
        total[0] += pcm.size
        if total[0] >= target:
            done.set()

    reader = PCMReader(url, cfg, on_pcm, lambda: None, 1, stop)
    started = time.time()
    reader.start()
    done.wait(args.seconds + 15)
    stop.set()
    reader.join(timeout=3)

    if not collected:
        print("No PCM received", file=sys.stderr)
        return 3
    pcm = np.concatenate(collected)
    rms = float(np.sqrt(np.mean(pcm**2)))
    print(
        f"collected {pcm.size / 16000:.1f}s rms={rms:.4f} "
        f"first_audio_after={0.0 if first_audio[0] is None else first_audio[0] - started:.2f}s "
        f"elapsed={time.time() - started:.1f}s"
    )
    assert rms > 1e-3, "audio is silent"
    print("SMOKE OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
