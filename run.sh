#!/bin/sh
# Convenience launcher: ensures venv + model exist, then runs live captions.
set -e
cd "$(dirname "$0")"

if [ ! -x .venv/bin/python ]; then
  uv venv --python /usr/local/bin/python3.12 .venv
  uv pip install --python .venv/bin/python -r requirements.txt
fi

if [ ! -f models/faster-whisper-base.en/model.bin ]; then
  HF_HUB_DISABLE_XET=1 HF_ENDPOINT=https://hf-mirror.com \
    .venv/bin/python -m livecaptions.download \
    --repo Systran/faster-whisper-base.en \
    --dest models/faster-whisper-base.en
fi

if [ -f .last-sync-delay ]; then
  case " $* " in
    *" --sync-delay "*) ;;
    *) set -- --sync-delay "$(cat .last-sync-delay)" "$@" ;;
  esac
fi

exec .venv/bin/python -m livecaptions "$@"
