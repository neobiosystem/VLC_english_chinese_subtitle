"""Speech-to-text worker backed by faster-whisper (local, int8 CPU)."""

from __future__ import annotations

import logging
import queue
import time

import numpy as np

from .events import Transcript

log = logging.getLogger(__name__)


class Transcriber:
    def __init__(self, model_path, device="cpu", compute_type="int8", cpu_threads=4):
        from faster_whisper import WhisperModel

        self.model = WhisperModel(
            model_path,
            device=device,
            compute_type=compute_type,
            cpu_threads=cpu_threads,
            local_files_only=True,
        )

    def transcribe(self, audio: np.ndarray) -> str:
        segments, _info = self.model.transcribe(
            audio,
            language="en",
            task="transcribe",
            beam_size=1,
            best_of=1,
            temperature=0.0,
            condition_on_previous_text=False,
            vad_filter=False,
            without_timestamps=True,
            word_timestamps=False,
            no_speech_threshold=0.6,
            log_prob_threshold=-1.0,
            compression_ratio_threshold=2.4,
        )
        parts = [segment.text.strip() for segment in segments]
        return " ".join(part for part in parts if part).strip()


def stt_worker(stt_queue, transcriber, on_transcript, stop_event, current_gen_fn) -> None:
    last_text = ""
    last_ts = 0.0
    while not stop_event.is_set():
        try:
            utterance = stt_queue.get(timeout=0.5)
        except queue.Empty:
            continue
        if utterance is None:
            break
        if utterance.generation != current_gen_fn():
            continue  # stale audio from a previous stream
        started = time.monotonic()
        try:
            text = transcriber.transcribe(utterance.audio)
        except Exception as exc:  # noqa: BLE001
            log.warning("STT failed: %s", exc)
            continue
        stt_ms = (time.monotonic() - started) * 1000.0
        log.debug("stt gen=%d seq=%d %.0fms -> %r", utterance.generation, utterance.seq, stt_ms, text)
        if not text or utterance.generation != current_gen_fn():
            continue
        if text == last_text and utterance.end_wall - last_ts < 10.0:
            continue  # drop hallucinated repeats
        last_text = text
        last_ts = utterance.end_wall
        on_transcript(
            Transcript(
                generation=utterance.generation,
                seq=utterance.seq,
                text=text,
                end_wall=utterance.end_wall,
                stt_ms=stt_ms,
            )
        )
