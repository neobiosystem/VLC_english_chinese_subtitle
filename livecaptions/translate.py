"""English -> Simplified Chinese translation over the Anthropic-compatible relay."""

from __future__ import annotations

import logging
import re
import time

log = logging.getLogger(__name__)

CJK = re.compile(r"[一-鿿]")
SYSTEM = (
    "You are a live subtitle translator. Translate the English TV dialogue into "
    "Simplified Chinese. Output only the translation, one line, no quotes, no "
    "explanations, no romanization. Preserve names and numbers. If the input is "
    "not meaningful speech, output an empty string."
)


class TranslationUnavailable(RuntimeError):
    pass


class Translator:
    def __init__(self, api_key: str, base_url: str, models: list[str], timeout: float = 8.0):
        self.api_key = api_key
        self.base_url = base_url
        self.models = models
        self.timeout = timeout
        self.model: str | None = None
        self._fails = 0
        self._open_until = 0.0

    def _call(self, model: str, system: str, text: str, max_tokens: int) -> str:
        import anthropic

        client = anthropic.Anthropic(
            api_key=self.api_key,
            base_url=self.base_url,
            max_retries=1,
            timeout=self.timeout,
        )
        response = client.messages.create(
            model=model,
            max_tokens=max_tokens,
            system=system,
            messages=[{"role": "user", "content": text}],
            stop_sequences=["\n"],
            thinking={"type": "disabled"},
        )
        return "".join(
            block.text for block in response.content if getattr(block, "type", None) == "text"
        )

    def probe(self) -> str:
        for model in self.models:
            try:
                text = self._call(
                    model,
                    "Translate to Simplified Chinese. Output only the translation.",
                    "Hello world",
                    32,
                )
                if CJK.search(text):
                    self.model = model
                    log.info("translation model ready: %s", model)
                    return model
            except Exception as exc:  # noqa: BLE001
                log.warning("translation probe failed for %s: %s", model, exc)
        raise TranslationUnavailable("no working translation model")

    def translate(self, english: str) -> str | None:
        if not self.model:
            return None
        if time.monotonic() < self._open_until:
            return None
        try:
            text = self._call(self.model, SYSTEM, english, 512)
            zh = self._sanitize(text, english)
            if zh is None:
                raise RuntimeError("unusable translation output")
            self._fails = 0
            return zh
        except Exception as exc:  # noqa: BLE001
            self._fails += 1
            log.warning("translation failed (%d): %s", self._fails, exc)
            if self._fails >= 3:
                self._open_until = time.monotonic() + 60.0
                self._fails = 0
                log.warning("translator circuit opened for 60s (English-only)")
            return None

    @staticmethod
    def _sanitize(text: str, english: str) -> str | None:
        if not text:
            return None
        line = text.strip().splitlines()[0].strip()
        line = re.sub(r"^(翻译|译文|Translation|Chinese)\s*[:：]\s*", "", line, flags=re.I)
        line = line.strip("\"“”'` ")
        if not line or line == english.strip():
            return None
        if not CJK.search(line):
            return None
        return line
