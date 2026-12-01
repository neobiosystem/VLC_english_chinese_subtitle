"""HLS acquisition and PCM decoding via PyAV (bundled FFmpeg).

FFmpeg's HLS demuxer can block for tens of seconds before opening on some live
CDNs, so we poll the media playlist ourselves and decode each short segment with
PyAV over a keep-alive session. Individual segments decode in ~20 ms.
"""

from __future__ import annotations

import io
import logging
import threading
import time
import urllib.request
from urllib.parse import urljoin, urlsplit

import av
import numpy as np
import requests

log = logging.getLogger(__name__)

SAMPLE_RATE = 16000
USER_AGENT = "VLC/3.0.24 LibVLC/3.0.24"


def _fetch_text_urllib(url: str, timeout: float) -> tuple[str, str]:
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return response.read().decode("utf-8", "replace"), response.geturl()


def resolve_media_url(master_url: str, prefer_bitrate: int = 0, timeout: float = 10.0,
                      session: requests.Session | None = None) -> str:
    """Return a media-playlist URL: lowest-bandwidth variant (or nearest bitrate).

    The master may redirect across hosts, so relative variant URLs are resolved
    against the *final* URL after redirects (this is what VLC does too).
    """
    try:
        if session is not None:
            response = session.get(master_url, timeout=timeout)
            response.raise_for_status()
            text = response.text
            final_url = response.url
        else:
            text, final_url = _fetch_text_urllib(master_url, timeout)
    except Exception as exc:  # noqa: BLE001
        log.warning("master playlist fetch failed (%s); using URL as-is", exc)
        return master_url

    if "#EXT-X-STREAM-INF" not in text:
        return final_url

    lines = [line.strip() for line in text.splitlines()]
    variants: list[tuple[int, str]] = []
    for index, line in enumerate(lines):
        if not line.startswith("#EXT-X-STREAM-INF"):
            continue
        bandwidth = None
        for part in line.split(":", 1)[-1].split(","):
            if part.startswith("BANDWIDTH="):
                try:
                    bandwidth = int(part.split("=", 1)[1])
                except ValueError:
                    pass
        cursor = index + 1
        while cursor < len(lines) and (not lines[cursor] or lines[cursor].startswith("#")):
            cursor += 1
        if bandwidth is not None and cursor < len(lines):
            variants.append((bandwidth, urljoin(final_url, lines[cursor])))

    if not variants:
        return final_url

    if prefer_bitrate and prefer_bitrate > 0:
        bandwidth, url = min(variants, key=lambda item: abs(item[0] - prefer_bitrate))
    else:
        bandwidth, url = min(variants, key=lambda item: item[0])
    log.info("selected variant %d bps", bandwidth)
    return url


def parse_segment_urls(text: str, base_url: str) -> list[str]:
    urls = []
    for line in text.splitlines():
        line = line.strip()
        if line and not line.startswith("#"):
            urls.append(urljoin(base_url, line))
    return urls


class PCMReader(threading.Thread):
    """Polls the live media playlist and decodes new TS segments to 16 kHz mono."""

    def __init__(self, master_url, cfg, on_pcm, on_reset, generation, stop_event):
        super().__init__(name="PCMReader", daemon=True)
        self.master_url = master_url
        self.cfg = cfg
        self.on_pcm = on_pcm
        self.on_reset = on_reset
        self.generation = generation
        self.stop_event = stop_event
        self._stop_evt = threading.Event()
        self._paused = threading.Event()
        self._reset_to_live = threading.Event()
        self._last_pcm = 0.0
        self._start_ts = time.monotonic()
        self._paused_since = 0.0
        self._session = requests.Session()
        self._session.headers.update({"User-Agent": USER_AGENT})

    # -- supervisor controls -------------------------------------------------
    def set_paused(self, paused: bool) -> None:
        if paused and not self._paused.is_set():
            self._paused_since = time.monotonic()
            self._paused.set()
            try:
                self.on_reset()
            except Exception:  # noqa: BLE001
                log.exception("reader reset callback failed")
        elif not paused and self._paused.is_set():
            self._paused.clear()
            self._paused_since = 0.0

    def paused_for(self) -> float:
        return time.monotonic() - self._paused_since if self._paused.is_set() else 0.0

    def stalled_for(self) -> float:
        if self._paused.is_set():
            return 0.0
        reference = self._last_pcm or self._start_ts
        return time.monotonic() - reference

    def reset_to_live(self) -> None:
        self._reset_to_live.set()

    def stop(self) -> None:
        self._stop_evt.set()

    # -- internals -----------------------------------------------------------
    def _fetch(self, url: str) -> bytes:
        response = self._session.get(url, timeout=8.0)
        response.raise_for_status()
        return response.content

    def _fetch_text(self, url: str) -> tuple[str, str]:
        response = self._session.get(url, timeout=8.0)
        response.raise_for_status()
        return response.text, response.url

    @staticmethod
    def _as_list(value):
        if value is None:
            return []
        return value if isinstance(value, (list, tuple)) else [value]

    def _decode(self, data: bytes) -> np.ndarray | None:
        chunks: list[np.ndarray] = []
        try:
            with av.open(io.BytesIO(data)) as container:
                if not container.streams.audio:
                    return None
                stream = container.streams.audio[0]
                resampler = av.AudioResampler(format="s16", layout="mono", rate=SAMPLE_RATE)
                for packet in container.demux(stream):
                    if packet.size == 0:
                        continue
                    try:
                        frames = packet.decode()
                    except Exception:  # noqa: BLE001 - skip a corrupt packet
                        continue
                    for frame in frames:
                        for rf in self._as_list(resampler.resample(frame)):
                            chunks.append(
                                rf.to_ndarray().reshape(-1).astype(np.float32) / 32768.0
                            )
        except Exception as exc:  # noqa: BLE001
            log.debug("segment decode failed: %s", exc)
            return None
        if not chunks:
            return None
        return np.concatenate(chunks)

    def run(self) -> None:
        media_url: str | None = None
        last_url: str | None = None
        backoff = 1.0
        while not self._stop_evt.is_set() and not self.stop_event.is_set():
            if self._reset_to_live.is_set():
                self._reset_to_live.clear()
                last_url = None
            try:
                if media_url is None:
                    media_url = resolve_media_url(
                        self.master_url, self.cfg.variant_bitrate, session=self._session
                    )
                text, final_url = self._fetch_text(media_url)
                urls = parse_segment_urls(text, final_url)
                if not urls:
                    raise RuntimeError("media playlist has no segments")

                if last_url is None:
                    new = urls[-2:] if len(urls) >= 2 else urls[-1:]
                elif last_url in urls:
                    new = urls[urls.index(last_url) + 1:]
                else:
                    new = urls[-1:]  # playlist rolled past our position; jump to live
                if len(new) > 2:
                    new = new[-2:]  # drop backlog, stay near live edge

                if self._paused.is_set():
                    last_url = urls[-1]
                    backoff = 1.0
                    self._stop_evt.wait(0.6)
                    continue

                for url in new:
                    if self._stop_evt.is_set() or self.stop_event.is_set():
                        return
                    data = self._fetch(url)
                    pcm = self._decode(data)
                    last_url = url
                    if pcm is None or pcm.size == 0:
                        continue
                    self._last_pcm = time.monotonic()
                    try:
                        self.on_pcm(pcm)
                    except Exception:  # noqa: BLE001
                        log.exception("on_pcm callback failed")

                backoff = 1.0
                self._stop_evt.wait(0.35)
            except Exception as exc:  # noqa: BLE001
                if self._stop_evt.is_set() or self.stop_event.is_set():
                    return
                log.warning("HLS segment error: %s; retry in %.1fs", exc, backoff)
                media_url = None  # re-resolve master on error
                self._stop_evt.wait(backoff)
                backoff = min(15.0, backoff * 2)
