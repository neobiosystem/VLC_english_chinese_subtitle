"""Shared dataclasses passed between pipeline stages."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np


@dataclass
class Utterance:
    """A VAD-segmented span of speech (mono float32 @ 16 kHz)."""

    generation: int
    seq: int
    audio: np.ndarray
    t0: float
    t1: float
    end_wall: float


@dataclass
class Transcript:
    generation: int
    seq: int
    text: str
    end_wall: float
    stt_ms: float
