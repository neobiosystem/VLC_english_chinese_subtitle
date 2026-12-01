"""Minimal VLC HTTP client (status + playlist), mirroring vlc-mcp's client."""

from __future__ import annotations

import base64
import json
import logging
import time
import urllib.error
import urllib.parse
import urllib.request

log = logging.getLogger(__name__)


class VLCError(RuntimeError):
    pass


class VLCClient:
    def __init__(self, base_url: str, password: str, username: str = "", timeout: float = 2.5):
        self.base = base_url.rstrip("/")
        token = base64.b64encode(f"{username}:{password}".encode()).decode()
        self._auth = f"Basic {token}"
        self.timeout = timeout
        self._pl_cache: list[dict] | None = None
        self._pl_ts = 0.0

    def _get(self, path: str, params: dict | None = None) -> dict:
        url = self.base + path
        if params:
            url += "?" + urllib.parse.urlencode(params)
        request = urllib.request.Request(
            url, headers={"Authorization": self._auth, "Accept": "application/json"}
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                return json.loads(response.read().decode("utf-8", "replace"))
        except urllib.error.HTTPError as exc:
            if exc.code in (401, 403):
                raise VLCError("VLC rejected the password") from exc
            raise VLCError(f"VLC returned HTTP {exc.code}") from exc
        except Exception as exc:  # noqa: BLE001 - surface a single friendly error
            raise VLCError(f"VLC unreachable ({exc})") from exc

    def status(self) -> dict:
        return self._get("/requests/status.json")

    def playlist(self) -> list[dict]:
        now = time.monotonic()
        if self._pl_cache is not None and now - self._pl_ts < 5.0:
            return self._pl_cache
        data = self._get("/requests/playlist.json")
        items: list[dict] = []

        def visit(nodes) -> None:
            if not isinstance(nodes, list):
                return
            for node in nodes:
                if not isinstance(node, dict):
                    continue
                if isinstance(node.get("children"), list):
                    visit(node["children"])
                elif node.get("id") is not None:
                    items.append(node)

        visit(data.get("children"))
        self._pl_cache = items
        self._pl_ts = time.monotonic()
        return items

    def current_uri(self, plid) -> str | None:
        if plid is None:
            return None
        items = self.playlist()
        for item in items:
            if str(item.get("id")) == str(plid) and item.get("uri"):
                return item["uri"]
        for item in items:
            if item.get("current") == "current" and item.get("uri"):
                return item["uri"]
        return None
