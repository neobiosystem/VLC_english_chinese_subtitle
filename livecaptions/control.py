"""UDP control channel: adjust sync delay and quit the overlay at runtime."""

from __future__ import annotations

import logging
import os
import socket
import threading

log = logging.getLogger(__name__)

_PERSIST = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".last-sync-delay"
)


def persist_delay(delay: float) -> None:
    try:
        with open(_PERSIST, "w", encoding="utf-8") as handle:
            handle.write(f"{delay:.2f}\n")
    except OSError:
        log.debug("could not persist sync delay", exc_info=True)


class ControlServer(threading.Thread):
    """Listens on 127.0.0.1:<port> for tiny text commands.

    Commands:
      get              -> delay=<seconds>
      add <delta>      -> delay=<seconds>   (shift pending captions too)
      set <seconds>    -> delay=<seconds>
      quit             -> bye               (stops captions and overlay)
    """

    def __init__(self, cfg, pipeline, overlay, host: str = "127.0.0.1", port: int = 8765):
        super().__init__(name="Control", daemon=True)
        self.cfg = cfg
        self.pipeline = pipeline
        self.overlay = overlay
        self.host = host
        self.port = port
        self._stopped = threading.Event()
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            self.sock.bind((host, port))
        except OSError:
            self.sock.close()
            raise
        self.sock.settimeout(0.2)
        persist_delay(self.cfg.sync_delay)
        log.info("control listening on udp://%s:%d", host, port)

    # -- server loop ---------------------------------------------------------
    def run(self) -> None:
        while not self._stopped.is_set():
            try:
                data, addr = self.sock.recvfrom(256)
            except socket.timeout:
                continue
            except OSError:
                break
            try:
                self._handle(data.decode("utf-8", "replace").strip(), addr)
            except Exception:  # noqa: BLE001
                log.exception("control command failed")
        try:
            self.sock.close()
        except OSError:
            pass

    def stop(self) -> None:
        self._stopped.set()

    # -- commands ------------------------------------------------------------
    def _handle(self, command: str, addr) -> None:
        parts = command.split()
        if not parts:
            return
        op = parts[0].lower()
        if op == "get":
            self._reply(addr, f"delay={self.cfg.sync_delay:.2f}")
        elif op == "add" and len(parts) == 2:
            self._shift(float(parts[1]))
            self._reply(addr, f"delay={self.cfg.sync_delay:.2f}")
        elif op == "set" and len(parts) == 2:
            delta = float(parts[1]) - self.cfg.sync_delay
            self._shift(delta)
            self._reply(addr, f"delay={self.cfg.sync_delay:.2f}")
        elif op == "quit":
            log.info("control: quit requested")
            self._reply(addr, "bye")
            self.pipeline.request_stop()
            self.overlay.stop()
        else:
            self._reply(addr, "err")

    def _shift(self, delta: float) -> None:
        new_delay = max(0.0, self.cfg.sync_delay + delta)
        delta = new_delay - self.cfg.sync_delay
        self.cfg.sync_delay = new_delay
        if delta:
            try:
                self.pipeline.scheduler.adjust_delay(delta)
            except Exception:  # noqa: BLE001
                log.debug("scheduler shift failed", exc_info=True)
            persist_delay(new_delay)
        log.info("sync_delay -> %.2fs", self.cfg.sync_delay)

    def _reply(self, addr, text: str) -> None:
        try:
            self.sock.sendto(text.encode(), addr)
        except OSError:
            pass
