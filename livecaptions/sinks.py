"""Output sinks: stdout (debug), SRT dump, and the PyObjC overlay."""

from __future__ import annotations

import sys
import time


class StdoutSink:
    def __init__(self):
        self.t0 = time.time()

    def show(self, en: str, zh: str) -> None:
        stamp = time.strftime("%H:%M:%S", time.localtime())
        print(f"[{stamp}] EN {en}", flush=True)
        if zh:
            print(f"[{stamp}] ZH {zh}", flush=True)

    def show_translation(self, en: str, zh: str) -> None:
        if zh:
            stamp = time.strftime("%H:%M:%S", time.localtime())
            print(f"[{stamp}] ZH {zh}", flush=True)

    def clear(self) -> None:
        pass

    def reassert(self) -> None:
        pass


class OverlaySink:
    def __init__(self, overlay):
        self.overlay = overlay

    def show(self, en: str, zh: str) -> None:
        self.overlay.show(en, zh)

    def clear(self) -> None:
        self.overlay.clear()

    def reassert(self) -> None:
        self.overlay.reassert()


class SrtSink:
    """Wraps another sink and appends an SRT cue per displayed caption."""

    def __init__(self, path: str, inner):
        self.inner = inner
        self.handle = open(path, "w", encoding="utf-8")
        self.index = 0
        self.start_wall = time.time()

    @staticmethod
    def _fmt(seconds: float) -> str:
        seconds = max(0.0, seconds)
        hours = int(seconds // 3600)
        minutes = int((seconds % 3600) // 60)
        secs = int(seconds % 60)
        millis = int(round((seconds - int(seconds)) * 1000))
        if millis == 1000:
            secs += 1
            millis = 0
        return f"{hours:02d}:{minutes:02d}:{secs:02d},{millis:03d}"

    def show(self, en: str, zh: str) -> None:
        self.inner.show(en, zh)
        now = time.time() - self.start_wall
        start = max(0.0, now - 3.0)
        end = max(start + 1.0, now)
        self.index += 1
        text = en + (f"\n{zh}" if zh else "")
        self.handle.write(
            f"{self.index}\n{self._fmt(start)} --> {self._fmt(end)}\n{text}\n\n"
        )
        self.handle.flush()

    def clear(self) -> None:
        self.inner.clear()

    def reassert(self) -> None:
        if hasattr(self.inner, "reassert"):
            self.inner.reassert()
