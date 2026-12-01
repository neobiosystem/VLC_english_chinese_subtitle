"""Streaming speech segmentation using the Silero VAD bundled with faster-whisper."""

from __future__ import annotations

import logging
import os
import time

import numpy as np

from .events import Utterance

log = logging.getLogger(__name__)

SAMPLE_RATE = 16000
FRAME = 512  # 32 ms at 16 kHz
CONTEXT = 64


def find_vad_asset() -> str | None:
    try:
        import faster_whisper

        assets = os.path.join(os.path.dirname(faster_whisper.__file__), "assets")
        for name in sorted(os.listdir(assets)):
            if name.startswith("silero") and name.endswith(".onnx"):
                return os.path.join(assets, name)
    except Exception:  # noqa: BLE001
        pass
    return None


class SileroVAD:
    """Streaming Silero VAD with persistent LSTM state."""

    def __init__(self):
        import onnxruntime as ort

        path = find_vad_asset()
        if not path:
            raise RuntimeError("silero_vad onnx asset not found")
        self.session = ort.InferenceSession(path, providers=["CPUExecutionProvider"])
        self.reset()

    def reset(self) -> None:
        self.h = np.zeros((1, 1, 128), np.float32)
        self.c = np.zeros((1, 1, 128), np.float32)
        self.tail = np.zeros((1, CONTEXT), np.float32)

    def prob(self, frame: np.ndarray) -> float:
        x = np.concatenate([self.tail, frame.reshape(1, -1)], axis=1).astype(np.float32)
        outputs = self.session.run(None, {"input": x, "h": self.h, "c": self.c})
        prob = float(np.asarray(outputs[0]).reshape(-1)[0])
        self.h = np.asarray(outputs[1], np.float32)
        self.c = np.asarray(outputs[2], np.float32)
        self.tail = frame[-CONTEXT:].reshape(1, -1).astype(np.float32)
        return prob


class EnergyVAD:
    """Fallback VAD when the ONNX model is unavailable."""

    def __init__(self):
        self.reset()

    def reset(self) -> None:
        self.avg = 1e-4

    def prob(self, frame: np.ndarray) -> float:
        rms = float(np.sqrt(np.mean(frame.astype(np.float32) ** 2)))
        self.avg = 0.95 * self.avg + 0.05 * rms
        return 1.0 if rms > max(self.avg * 1.6, 0.006) else 0.0


def make_vad():
    try:
        return SileroVAD()
    except Exception as exc:  # noqa: BLE001
        log.warning("Silero VAD unavailable (%s); falling back to energy VAD", exc)
        return EnergyVAD()


class UtteranceSegmenter:
    def __init__(self, cfg, vad=None):
        self.cfg = cfg
        self.vad = vad
        self._frames_per_second = SAMPLE_RATE / FRAME
        self.min_silence_frames = max(1, int(cfg.min_silence_ms / 1000 * self._frames_per_second))
        self.min_frames = max(1, int(cfg.min_utterance_ms / 1000 * self._frames_per_second))
        self.max_frames = max(1, int(cfg.max_utterance_s * self._frames_per_second))
        self.pre_roll_frames = 10  # ~320 ms
        self.reset()

    def reset(self) -> None:
        self.buf = np.zeros(0, np.float32)
        self.pre: list[np.ndarray] = []
        self.utt: list[np.ndarray] = []
        self.in_speech = False
        self.silence_frames = 0
        if self.vad is not None:
            self.vad.reset()

    def push(self, pcm: np.ndarray, generation: int, seq_counter) -> list[Utterance]:
        emitted: list[Utterance] = []
        if pcm.size:
            self.buf = np.concatenate([self.buf, pcm.astype(np.float32)])
        while self.buf.size >= FRAME:
            frame = self.buf[:FRAME]
            self.buf = self.buf[FRAME:]
            prob = self.vad.prob(frame) if self.vad is not None else 0.0

            if not self.in_speech:
                self.pre.append(frame)
                if len(self.pre) > self.pre_roll_frames:
                    self.pre.pop(0)
                if prob >= self.cfg.vad_threshold:
                    self.in_speech = True
                    self.utt = list(self.pre)
                    self.silence_frames = 0
            else:
                self.utt.append(frame)
                if prob < self.cfg.vad_neg_threshold:
                    self.silence_frames += 1
                else:
                    self.silence_frames = 0
                if self.silence_frames >= self.min_silence_frames or len(self.utt) >= self.max_frames:
                    utterance = self._finalize(generation, seq_counter)
                    if utterance is not None:
                        emitted.append(utterance)
        return emitted

    def _finalize(self, generation: int, seq_counter) -> Utterance | None:
        frames = self.utt
        self.in_speech = False
        self.utt = []
        self.pre = []
        self.silence_frames = 0
        if len(frames) < self.min_frames:
            return None
        audio = np.concatenate(frames)
        seq = next(seq_counter)
        end_wall = time.time()
        duration = len(audio) / SAMPLE_RATE
        return Utterance(
            generation=generation,
            seq=seq,
            audio=audio,
            t0=end_wall - duration,
            t1=end_wall,
            end_wall=end_wall,
        )
