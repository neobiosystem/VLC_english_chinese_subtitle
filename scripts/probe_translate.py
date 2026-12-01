#!/usr/bin/env python
"""Probe the translation relay: pick a working model and time real translations."""

from __future__ import annotations

import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from livecaptions.translate import Translator  # noqa: E402


def main() -> int:
    key = os.environ.get("ANTHROPIC_API_KEY", "")
    base = os.environ.get("ANTHROPIC_BASE_URL", "")
    if not key or not base:
        print("ANTHROPIC_API_KEY / ANTHROPIC_BASE_URL not set", file=sys.stderr)
        return 2
    models = [
        m.strip()
        for m in os.environ.get("TRANSLATE_MODEL", "deepseek-flash,claude-haiku-5-5").split(",")
        if m.strip()
    ]
    translator = Translator(key, base, models, timeout=8.0)
    model = translator.probe()
    print("model:", model)

    samples = [
        "Good evening, and welcome to tonight's BBC News.",
        "The government announced new measures to tackle inflation today.",
        "Police say the suspect is still at large.",
    ]
    for sample in samples:
        started = time.time()
        zh = translator.translate(sample)
        print(f"{time.time() - started:.2f}s  {sample!r} -> {zh!r}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
