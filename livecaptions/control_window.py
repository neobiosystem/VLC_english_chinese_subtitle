"""Small always-on-top control panel for live-captions.

Buttons adjust the caption sync delay at runtime (via the subtitle process's
UDP control port) and can close the captions entirely.
"""

from __future__ import annotations

import socket

import objc
from Foundation import NSObject
from AppKit import (
    NSApplication,
    NSApplicationActivationPolicyAccessory,
    NSBackingStoreBuffered,
    NSButton,
    NSColor,
    NSFont,
    NSFloatingWindowLevel,
    NSMakeRect,
    NSScreen,
    NSTextField,
    NSTimer,
    NSWindow,
    NSWindowCollectionBehaviorCanJoinAllSpaces,
    NSWindowCollectionBehaviorFullScreenAuxiliary,
    NSWindowCollectionBehaviorIgnoresCycle,
    NSWindowCollectionBehaviorStationary,
    NSWindowStyleMaskClosable,
    NSWindowStyleMaskMiniaturizable,
    NSWindowStyleMaskTitled,
)
from PyObjCTools import AppHelper

HOST = "127.0.0.1"
PORT = 8765


def _request(message: str, timeout: float = 0.5) -> str | None:
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.settimeout(timeout)
        try:
            sock.sendto(message.encode(), (HOST, PORT))
            data, _ = sock.recvfrom(256)
            return data.decode("utf-8", "replace").strip()
        except (socket.timeout, OSError):
            return None


class ControlWindow(NSObject):
    def init(self):
        self = objc.super(ControlWindow, self).init()
        if self is None:
            return None
        self.delay: float | None = None
        self._build()
        return self

    # -- UI construction -----------------------------------------------------
    @objc.python_method
    def _label(self, rect, text: str, size: float, bold: bool = False, color=None):
        field = NSTextField.alloc().initWithFrame_(rect)
        field.setBezeled_(False)
        field.setDrawsBackground_(False)
        field.setEditable_(False)
        field.setSelectable_(False)
        field.setFont_(
            NSFont.boldSystemFontOfSize_(size) if bold else NSFont.systemFontOfSize_(size)
        )
        if color is not None:
            field.setTextColor_(color)
        field.setStringValue_(text)
        return field

    @objc.python_method
    def _button(self, rect, title: str, tag: int, selector: str):
        button = NSButton.alloc().initWithFrame_(rect)
        button.setTitle_(title)
        button.setBezelStyle_(1)  # NSBezelStyleRounded
        button.setFont_(NSFont.systemFontOfSize_(14))
        button.setTarget_(self)
        button.setAction_(selector)
        button.setTag_(tag)
        return button

    @objc.python_method
    def _build(self) -> None:
        visible = NSScreen.mainScreen().visibleFrame()
        width, height = 440.0, 152.0
        x = visible.origin.x + visible.size.width - width - 24.0
        y = visible.origin.y + visible.size.height - height - 16.0

        style = (
            NSWindowStyleMaskTitled
            | NSWindowStyleMaskClosable
            | NSWindowStyleMaskMiniaturizable
        )
        window = NSWindow.alloc().initWithContentRect_styleMask_backing_defer_(
            NSMakeRect(x, y, width, height), style, NSBackingStoreBuffered, False
        )
        window.setTitle_("字幕控制")
        window.setLevel_(NSFloatingWindowLevel)
        window.setReleasedWhenClosed_(False)
        window.setHidesOnDeactivate_(False)
        window.setCollectionBehavior_(
            NSWindowCollectionBehaviorCanJoinAllSpaces
            | NSWindowCollectionBehaviorFullScreenAuxiliary
            | NSWindowCollectionBehaviorStationary
            | NSWindowCollectionBehaviorIgnoresCycle
        )
        window.setDelegate_(self)

        content = window.contentView()

        self.delay_label = self._label(
            NSMakeRect(16.0, 104.0, width - 32.0, 26.0), "同步延迟：-- 秒", 18.0, bold=True
        )
        content.addSubview_(self.delay_label)

        self.status_label = self._label(
            NSMakeRect(16.0, 82.0, width - 32.0, 18.0),
            "正在连接字幕…", 12.0,
            color=NSColor.secondaryLabelColor(),
        )
        content.addSubview_(self.status_label)

        specs = [("-1.0 秒", -100), ("-0.1 秒", -10), ("+0.1 秒", 10), ("+1.0 秒", 100)]
        button_w, button_h, gap = 94.0, 34.0, 8.0
        total = len(specs) * button_w + (len(specs) - 1) * gap
        start_x = (width - total) / 2.0
        for index, (title, tag) in enumerate(specs):
            button = self._button(
                NSMakeRect(start_x + index * (button_w + gap), 40.0, button_w, button_h),
                title,
                tag,
                "adjust:",
            )
            content.addSubview_(button)

        close_button = self._button(
            NSMakeRect((width - 150.0) / 2.0, 8.0, 150.0, 26.0), "关闭字幕", 0, "quitCaptions:"
        )
        content.addSubview_(close_button)

        self.window = window
        window.orderFrontRegardless()

        self._apply_reply(_request("get", timeout=0.4), success="已连接")
        NSTimer.scheduledTimerWithTimeInterval_target_selector_userInfo_repeats_(
            2.0, self, "refreshTimer:", None, True
        )

    # -- actions -------------------------------------------------------------
    def adjust_(self, sender):
        delta = sender.tag() / 100.0
        reply = _request(f"add {delta:+.2f}")
        self._apply_reply(reply, success=f"已调整 {delta:+.1f} 秒")

    def quitCaptions_(self, sender):
        _request("quit", timeout=0.5)
        self._set_status("正在关闭字幕…")
        NSTimer.scheduledTimerWithTimeInterval_target_selector_userInfo_repeats_(
            0.4, self, "finishQuit:", None, False
        )

    def finishQuit_(self, timer):
        NSApplication.sharedApplication().terminate_(None)

    def refreshTimer_(self, timer):
        reply = _request("get", timeout=0.3)
        self._apply_reply(reply, success="已连接")

    # -- state ---------------------------------------------------------------
    @objc.python_method
    def _apply_reply(self, reply: str | None, success: str) -> None:
        if reply and reply.startswith("delay="):
            try:
                self.delay = float(reply.split("=", 1)[1])
            except ValueError:
                self.delay = None
            self._set_status(success)
        else:
            self.delay = None
            self._set_status("未连接字幕（字幕未运行？）", error=True)
        self._render()

    @objc.python_method
    def _set_status(self, text: str, error: bool = False) -> None:
        self.status_label.setStringValue_(text)
        color = NSColor.systemRedColor() if error else NSColor.secondaryLabelColor()
        self.status_label.setTextColor_(color)

    @objc.python_method
    def _render(self) -> None:
        if self.delay is None:
            self.delay_label.setStringValue_("同步延迟：-- 秒")
        else:
            self.delay_label.setStringValue_(f"同步延迟：{self.delay:.1f} 秒")

    # -- window / app delegate ----------------------------------------------
    def windowShouldClose_(self, sender):
        return True

    def windowWillClose_(self, notification):
        NSApplication.sharedApplication().terminate_(None)


def main() -> int:
    app = NSApplication.sharedApplication()
    app.setActivationPolicy_(NSApplicationActivationPolicyAccessory)
    controller = ControlWindow.alloc().init()
    app.setDelegate_(controller)
    AppHelper.runEventLoop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
