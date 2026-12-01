# live-captions — 实时中英双语字幕（VLC 直播）

在 VLC 播放英文直播流时，把同一路音频旁路解码出来，本地做英文语音识别，再用文本接口翻成简体中文，最后用**透明、置顶、鼠标穿透**的悬浮窗在屏幕底部叠加两行字幕。

```
VLC 播放 ──HTTP 1Hz──► Supervisor ──► PyAV 解 HLS ──► Silero VAD 切句
                                                          │
                                         faster-whisper（本地）──► 英文
                                                          │
                                          翻译（Anthropic 兼容）──► 简体中文
                                                          │
                                              悬浮字幕窗（PyObjC）
```

- **音频不出本机**：识别全部在本地完成；只有识别出的**英文文本**会发到你配置的翻译接口。
- **不重启 VLC**、不装声卡驱动、不需要麦克风/录屏/辅助功能权限。
- 字幕会比画面略有延迟；用 `--sync-delay` 校准（见下）。

---

## 前置条件

1. VLC 已开启 HTTP 接口（`http://127.0.0.1:8080`，Basic 认证、用户名为空）。
   - 密码来源优先级：`VLC_HTTP_PASSWORD` 环境变量 → `~/Library/Preferences/org.videolan.vlc/vlcrc` 的 `http-password=` → `--mcp-json` 指向的 `.mcp.json`。
2. Python 3.12（Homebrew `python@3.12`）与 `uv`。
3. 翻译接口凭据（Anthropic 兼容）：`ANTHROPIC_API_KEY` 与 `ANTHROPIC_BASE_URL`。
4. macOS（悬浮窗依赖 AppKit / PyObjC）。

---

## 安装

```sh
cd /Users/applemima1111/ClaudePlayground/VLC_mcp/live-captions
uv venv --python /usr/local/bin/python3.12 .venv
uv pip install --python .venv/bin/python -r requirements.txt

# 预下载本地识别模型（走 hf-mirror，运行时不再联网）
HF_HUB_DISABLE_XET=1 HF_ENDPOINT=https://hf-mirror.com \
  .venv/bin/python -m livecaptions.download \
  --repo Systran/faster-whisper-base.en \
  --dest models/faster-whisper-base.en
```

凭据可写入本目录 `.env`（参考 `.env.example`，**不要提交**），或直接导出环境变量。

---

## 运行

```sh
# 悬浮字幕窗（默认）
.venv/bin/python -m livecaptions

# 仅终端打印英文/中文（无窗口，便于调试）
.venv/bin/python -m livecaptions --dry-run

# 指定频道在播时自动跟随；切换频道会自动重启音频管线
.venv/bin/python -m livecaptions --sync-delay 2.0 --srt /tmp/captions.srt
```

常用参数：

| 参数 | 说明 |
| --- | --- |
| `--sync-delay S` | 每条字幕延后 S 秒显示（默认 0）。见“同步校准” |
| `--model PATH` | 本地 faster-whisper 模型目录（默认 `models/faster-whisper-base.en`） |
| `--cpu-threads N` | 识别线程数（默认 4；若 VLC 卡顿可降到 3） |
| `--min-silence-ms N` | 尾静音多久算一句结束（默认 600） |
| `--no-translate` | 只出英文字幕（不调用翻译接口） |
| `--translate-model A,B` | 翻译模型候选（默认 `deepseek-flash,deepseek-v4-flash[1m],deepseek-v4-pro`） |
| `--font-en/--font-zh` | 英/中文字号 |
| `--variant-bitrate N` | 选择 HLS 变体码率（默认 0 = 最低码率） |
| `--dry-run` | 不开窗，仅打印 |
| `--srt PATH` | 另存 SRT 便于复核 |

按 `Ctrl-C` 退出并关闭悬浮窗。

---

## 同步校准（重要）

本机解码的是**直播边沿**，而 VLC 因自身缓冲通常会**落后**一点，因此字幕往往**偏早**。`--sync-delay` 只能把字幕**往后推**：

1. 先 `--sync-delay 0` 运行，留意字幕相对主播口型的提前/滞后。
2. 若字幕明显早于画面，逐步增大（如 1、2、3…，该频道清单 `HOLD-BACK` 为 15 s，极端情况可试到十几秒）。
3. 日志会打印每句的识别耗时，便于判断瓶颈。

若需要严格口型同步，可另装 BlackHole 虚拟声卡采集 VLC 实际输出（本机当前无输入设备），那是另一套方案。

---

## 隐私

- 语音识别：本机 `faster-whisper`，音频不离开本机。
- 翻译：仅把识别出的英文文本发送到 `ANTHROPIC_BASE_URL` 指向的服务（当前为 DeepSeek 的 Anthropic 兼容端点）。若不想外发文本，用 `--no-translate`。

---

## 排错

- **VLC 连不上**：确认 VLC 正在运行且 HTTP 接口已开；`curl -u ":"` 测试 `http://127.0.0.1:8080/requests/status.json`。
- **没声音/无字幕**：运行 `scripts/smoke_audio.py` 验证能否解码当前流。
- **切换频道后没字幕**：程序会每 1 s 轮询 `currentplid`，换台自动重启；若某频道 URL 为 DRM/加密则无法旁路解码。
- **翻译报错**：运行 `scripts/probe_translate.py` 检查模型/凭据；连续失败会降级为纯英文 60 s。
- **悬浮窗被全屏 VLC 挡住**：程序会周期性重申置顶；仍不行时，在 VLC 里改用非原生全屏（`macosx-nativefullscreenmode=0`）或关闭 Stage Manager。
- **识别跟不上**：改用更小模型 `--model models/faster-whisper-tiny.en`（需另行下载 `Systran/faster-whisper-tiny.en`）或降低 `--cpu-threads`。

---

## 目录

```
livecaptions/
  __main__.py   CLI 入口
  config.py     Config 与环境/密码解析
  vlc.py        VLC HTTP 客户端
  hls.py        HLS 解析与 PyAV → PCM
  vad.py        Silero 流式 VAD + 切句
  stt.py        faster-whisper 识别
  translate.py  EN→ZH 翻译（模型探测/断路器）
  scheduler.py  按 sync_delay 定时显示/升级
  sinks.py      Stdout / SRT / Overlay
  overlay.py    PyObjC 悬浮窗
  supervisor.py VLC 轮询与流生命周期
  download.py   模型预下载（hf-mirror）
scripts/
  smoke_audio.py     HLS→PCM 门禁测试
  probe_translate.py 翻译模型/延迟探测
```

`--partials` 为预留项，当前未实现部分结果。

## License

MIT — see [LICENSE](LICENSE).
