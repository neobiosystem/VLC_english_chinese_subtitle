#!/bin/sh
# 双击启动实时字幕（会打开一个终端窗口）。关闭窗口或按 Ctrl-C 即退出字幕。
cd "$(dirname "$0")"
./run.sh "$@" &
sub_pid=$!
.venv/bin/python -m livecaptions.control_window
kill "$sub_pid" 2>/dev/null
wait "$sub_pid" 2>/dev/null
