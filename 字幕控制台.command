#!/bin/sh
# 双击打开字幕调节窗口（字幕需已启动；打开后会自动连接）。
cd "$(dirname "$0")"
exec .venv/bin/python -m livecaptions.control_window
