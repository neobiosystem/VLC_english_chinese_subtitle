"""Pipeline orchestration: VLC polling, stream lifecycle, and worker wiring."""

from __future__ import annotations

import itertools
import logging
import queue
import threading
import time
import urllib.parse
from concurrent.futures import ThreadPoolExecutor

from .events import Transcript
from .hls import PCMReader
from .scheduler import CaptionScheduler
from .stt import Transcriber, stt_worker
from .translate import TranslationUnavailable, Translator
from .vad import UtteranceSegmenter, make_vad
from .vlc import VLCClient, VLCError

log = logging.getLogger(__name__)


class Pipeline:
    def __init__(self, cfg, sink):
        self.cfg = cfg
        self.sink = sink
        self.stop_event = threading.Event()
        self.vlc = VLCClient(cfg.vlc_url, cfg.vlc_password)
        self.seq = itertools.count(1)
        self.current_gen = 0
        self.generation = 0
        self.stt_queue: queue.Queue = queue.Queue(maxsize=8)
        self.reader: PCMReader | None = None
        self.transcriber: Transcriber | None = None
        self.translator: Translator | None = None
        self.executor: ThreadPoolExecutor | None = None
        self.segmenter: UtteranceSegmenter | None = None
        self.scheduler = CaptionScheduler(sink, cfg, self.stop_event)
        self._stt_thread: threading.Thread | None = None
        self._supervisor_thread: threading.Thread | None = None

    # -- lifecycle -----------------------------------------------------------
    def _init_models(self) -> None:
        log.info("loading Whisper model: %s", self.cfg.model_path)
        self.transcriber = Transcriber(
            self.cfg.model_path,
            device=self.cfg.device,
            compute_type=self.cfg.compute_type,
            cpu_threads=self.cfg.cpu_threads,
        )
        log.info("Whisper ready")
        self.segmenter = UtteranceSegmenter(self.cfg, make_vad())

        if self.cfg.translate:
            import os

            key = os.environ.get("ANTHROPIC_API_KEY", "")
            base = os.environ.get("ANTHROPIC_BASE_URL", "")
            if key and base:
                translator = Translator(key, base, self.cfg.translate_models, self.cfg.translate_timeout)
                try:
                    translator.probe()
                    self.translator = translator
                    self.executor = ThreadPoolExecutor(max_workers=2)
                except TranslationUnavailable as exc:
                    log.warning("translation disabled: %s", exc)
            else:
                log.warning("translation disabled: missing ANTHROPIC_API_KEY/ANTHROPIC_BASE_URL")

    def _start_workers(self) -> None:
        self._init_models()
        self.scheduler.start()
        self._stt_thread = threading.Thread(
            target=stt_worker,
            args=(self.stt_queue, self.transcriber, self._on_transcript, self.stop_event,
                  lambda: self.current_gen),
            name="STT",
            daemon=True,
        )
        self._stt_thread.start()

    def start(self) -> None:
        self._start_workers()
        self._supervisor_thread = threading.Thread(
            target=self._supervisor_loop, name="Supervisor", daemon=True
        )
        self._supervisor_thread.start()

    def run_blocking(self) -> None:
        self._start_workers()
        try:
            self._supervisor_loop()
        except KeyboardInterrupt:
            log.info("interrupted")

    def request_stop(self) -> None:
        self.stop_event.set()

    def shutdown(self) -> None:
        self.stop_event.set()
        self._stop_stream()
        try:
            self.stt_queue.put_nowait(None)
        except queue.Full:
            pass
        if self.executor is not None:
            self.executor.shutdown(wait=False, cancel_futures=True)
        try:
            self.sink.clear()
        except Exception:  # noqa: BLE001
            pass
        for thread in (self._stt_thread, self._supervisor_thread, self.scheduler):
            if thread is not None and thread.is_alive() and thread is not threading.current_thread():
                thread.join(timeout=2.0)

    # -- result handling -----------------------------------------------------
    def _on_transcript(self, transcript: Transcript) -> None:
        if transcript.generation != self.current_gen:
            return
        log.debug("EN (%.0fms) %s", transcript.stt_ms, transcript.text)
        if self.translator is not None and self.executor is not None:
            # Translate first, then show English+Chinese together so a burst of
            # short captions can never race away the translation.
            if self.stop_event.is_set():
                return
            try:
                self.executor.submit(self._translate_and_submit, transcript)
            except RuntimeError:
                # Executor already shut down (Ctrl-C / quit raced with a result).
                return
        else:
            self.scheduler.submit_en(transcript)

    def _translate_and_submit(self, transcript: Transcript) -> None:
        chinese = ""
        try:
            if self.translator is not None:
                chinese = self.translator.translate(transcript.text) or ""
        except Exception as exc:  # noqa: BLE001
            log.debug("translation exception: %s", exc)
        if transcript.generation != self.current_gen:
            return
        self.scheduler.submit_caption(
            transcript.generation, transcript.seq, transcript.text, chinese, transcript.end_wall
        )

    # -- stream lifecycle ----------------------------------------------------
    def _start_stream(self, uri: str) -> None:
        if uri.startswith("file://"):
            uri = urllib.parse.unquote(uri[len("file://"):])
        self.generation += 1
        self.current_gen = self.generation
        self.scheduler.set_generation(self.current_gen)
        self.segmenter.reset()
        generation = self.current_gen

        def on_pcm(pcm) -> None:
            try:
                utterances = self.segmenter.push(pcm, generation, self.seq)
            except Exception:  # noqa: BLE001
                log.exception("segmenter failed")
                return
            for utterance in utterances:
                if utterance.generation != self.current_gen:
                    continue
                log.debug(
                    "utterance gen=%d seq=%d dur=%.2fs queue=%d",
                    utterance.generation, utterance.seq,
                    len(utterance.audio) / 16000.0, self.stt_queue.qsize(),
                )
                try:
                    self.stt_queue.put_nowait(utterance)
                except queue.Full:
                    try:
                        self.stt_queue.get_nowait()
                    except queue.Empty:
                        pass
                    try:
                        self.stt_queue.put_nowait(utterance)
                    except queue.Full:
                        pass

        self.reader = PCMReader(
            uri, self.cfg, on_pcm, self.segmenter.reset, generation, self.stop_event
        )
        self.reader.start()
        log.info("stream started: %s", uri[:100])

    def _stop_stream(self) -> None:
        if self.reader is not None:
            self.reader.stop()
            self.reader.join(timeout=2.0)
            self.reader = None

    def _clear(self) -> None:
        self.current_gen += 1
        self.scheduler.set_generation(self.current_gen)
        if self.segmenter is not None:
            self.segmenter.reset()
        self.scheduler.clear()
        try:
            while True:
                self.stt_queue.get_nowait()
        except queue.Empty:
            pass

    # -- supervisor ----------------------------------------------------------
    def _supervisor_loop(self) -> None:
        active_uri: str | None = None
        active_plid = None
        last_fullscreen = None
        tick = 0
        while not self.stop_event.is_set():
            try:
                status = self.vlc.status()
                state = status.get("state")
                plid = status.get("currentplid")
                fullscreen = bool(status.get("fullscreen"))
            except VLCError as exc:
                log.warning("VLC error: %s", exc)
                self._stop_stream()
                active_uri = active_plid = None
                self._clear()
                self.stop_event.wait(1.0)
                continue

            log.debug("tick state=%s plid=%s gen=%s active=%s", state, plid, self.current_gen, active_plid)

            if fullscreen != last_fullscreen:
                last_fullscreen = fullscreen
                self.sink.reassert()

            if state == "playing":
                if active_plid is None or plid != active_plid:
                    uri = self.vlc.current_uri(plid)
                    self._stop_stream()
                    self._clear()
                    active_plid = plid
                    active_uri = uri
                    if uri:
                        self._start_stream(uri)
                    else:
                        log.warning("playing but no URI for plid %s", plid)
                elif self.reader is not None and self.reader.stalled_for() > 12:
                    log.warning("reader stalled; restarting stream")
                    self._stop_stream()
                    self._clear()
                    if active_uri:
                        self._start_stream(active_uri)
                elif self.reader is not None:
                    if self.reader.paused_for() > 15:
                        self.reader.reset_to_live()
                    else:
                        self.reader.set_paused(False)
            elif state == "paused":
                if self.reader is not None:
                    self.reader.set_paused(True)
            else:  # stopped / ended / error
                if active_plid is not None:
                    self._stop_stream()
                    self._clear()
                    active_uri = active_plid = None

            tick += 1
            if tick % 5 == 0:
                self.sink.reassert()
            self.stop_event.wait(1.0)
        log.info("supervisor loop ended (stop=%s)", self.stop_event.is_set())
