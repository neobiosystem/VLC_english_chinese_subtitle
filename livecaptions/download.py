"""Prefetch a faster-whisper CT2 model through the hf-mirror."""

from __future__ import annotations

import argparse
import os


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Download a faster-whisper model via hf-mirror.")
    parser.add_argument("--repo", default="Systran/faster-whisper-base.en")
    parser.add_argument("--dest", default="models/faster-whisper-base.en")
    args = parser.parse_args(argv)

    os.environ.setdefault("HF_HUB_DISABLE_XET", "1")
    endpoint = os.environ.setdefault("HF_ENDPOINT", "https://hf-mirror.com")
    os.makedirs(args.dest, exist_ok=True)

    from huggingface_hub import snapshot_download

    kwargs = dict(
        repo_id=args.repo,
        local_dir=args.dest,
        allow_patterns=["config.json", "model.bin", "tokenizer.json", "vocabulary.txt"],
        max_workers=2,
    )
    try:
        path = snapshot_download(endpoint=endpoint, **kwargs)
    except TypeError:
        path = snapshot_download(**kwargs)
    print("downloaded:", path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
