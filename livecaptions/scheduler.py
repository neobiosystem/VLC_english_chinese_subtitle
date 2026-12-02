"""Time-ordered caption scheduler with in-place translation upgrades."""

from __future__ import annotations

import heapq
import logging
import threading
import time

log = logging.getLogger(__name__)


class CaptionScheduler(threading.Thread):
    def __init__(self, sink, cfg, stop_event):
        super().__init__(name="Scheduler", daemon=True)
        self.sink = sink
        self.cfg = cfg
        self.stop_event = stop_event
        self._heap: list[tuple[float, int]] = []
        self._captions: dict[int, dict] = {}
        self._last_shown: int | None = None
        self._lock = threading.Lock()
        self._generation = 0

    def set_generation(self, generation: int) -> None:
        with self._lock:
            self._generation = generation

    def submit_caption(self, generation: int, seq: int, english: str, chinese: str,
                       end_wall: float) -> None:
        with self._lock:
            if generation != self._generation:
                return
            self._captions[seq] = {
                "en": english,
                "zh": chinese or "",
                "shown": False,
                "gen": generation,
                "en_at": time.time(),
            }
            heapq.heappush(self._heap, (end_wall + self.cfg.sync_delay, seq))

    def submit_en(self, transcript) -> None:
        self.submit_caption(
            transcript.generation, transcript.seq, transcript.text, "", transcript.end_wall
        )

    def set_translation(self, generation: int, seq: int, zh: str) -> None:
        if not zh:
            return
        with self._lock:
            if generation != self._generation:
                return
            caption = self._captions.get(seq)
            if caption is None:
                return
            caption["zh"] = zh
            if self._last_shown == seq:
                if hasattr(self.sink, "show_translation"):
                    self.sink.show_translation(caption["en"], zh)
                else:
                    self.sink.show(caption["en"], zh)

    def adjust_delay(self, delta: float) -> None:
        """Shift captions that are still waiting to be shown by ``delta`` seconds."""
        if not delta:
            return
        with self._lock:
            self._heap = [(due + delta, seq) for due, seq in self._heap]
            heapq.heapify(self._heap)

    def clear(self) -> None:
        with self._lock:
            self._heap = []
            self._captions = {}
            self._last_shown = None
        try:
            self.sink.clear()
        except Exception:  # noqa: BLE001
            log.debug("sink clear failed", exc_info=True)

    def run(self) -> None:
        while not self.stop_event.is_set():
            now = time.time()
            to_show = []
            with self._lock:
                while self._heap and self._heap[0][0] <= now:
                    _due, seq = heapq.heappop(self._heap)
                    caption = self._captions.get(seq)
                    if caption is None:
                        continue
                    caption["shown"] = True
                    self._last_shown = seq
                    to_show.append((caption["en"], caption["zh"]))
            for en, zh in to_show:
                try:
                    self.sink.show(en, zh)
                except Exception:  # noqa: BLE001
                    log.debug("sink show failed", exc_info=True)
            time.sleep(0.05)
