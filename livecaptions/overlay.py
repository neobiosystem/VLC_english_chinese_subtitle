"""Transparent, click-through, always-on-top caption window (PyObjC)."""

from __future__ import annotations

import logging

log = logging.getLogger(__name__)


class OverlayController:
    def __init__(self, cfg):
        import warnings

        import objc
        from AppKit import NSApplication

        from PyObjCTools import AppHelper

        warnings.filterwarnings("ignore", category=objc.ObjCPointerWarning)
        self._AppHelper = AppHelper
        self.cfg = cfg
        self._running = False
        self._app = NSApplication.sharedApplication()
        self._build()

    def _build(self) -> None:
        from AppKit import (
            NSApplicationActivationPolicyAccessory,
            NSBackingStoreBuffered,
            NSColor,
            NSFont,
            NSMakeRect,
            NSMutableParagraphStyle,
            NSScreen,
            NSScreenSaverWindowLevel,
            NSShadow,
            NSTextAlignmentCenter,
            NSTextField,
            NSView,
            NSWindow,
            NSWindowCollectionBehaviorCanJoinAllSpaces,
            NSWindowCollectionBehaviorFullScreenAuxiliary,
            NSWindowCollectionBehaviorIgnoresCycle,
            NSWindowCollectionBehaviorStationary,
            NSWindowStyleMaskBorderless,
            NSMakeSize,
            NSAttributedString,
            NSFontAttributeName,
            NSForegroundColorAttributeName,
            NSShadowAttributeName,
            NSParagraphStyleAttributeName,
        )

        # Cache the classes/constants used on the main thread.
        self._NSColor = NSColor
        self._NSFontAttributeName = NSFontAttributeName
        self._NSForegroundColorAttributeName = NSForegroundColorAttributeName
        self._NSShadowAttributeName = NSShadowAttributeName
        self._NSParagraphStyleAttributeName = NSParagraphStyleAttributeName
        self._NSAttributedString = NSAttributedString
        self._NSMutableParagraphStyle = NSMutableParagraphStyle
        self._NSShadow = NSShadow
        self._NSTextAlignmentCenter = NSTextAlignmentCenter
        self._NSMakeSize = NSMakeSize

        self._app.setActivationPolicy_(NSApplicationActivationPolicyAccessory)

        screen = NSScreen.mainScreen()
        frame = screen.frame()
        screen_w = frame.size.width
        width = min(screen_w * self.cfg.width_frac, 1600.0)
        height = 170.0
        x = (screen_w - width) / 2.0
        y = float(self.cfg.bottom_margin)

        window = NSWindow.alloc().initWithContentRect_styleMask_backing_defer_(
            NSMakeRect(x, y, width, height),
            NSWindowStyleMaskBorderless,
            NSBackingStoreBuffered,
            False,
        )
        window.setLevel_(NSScreenSaverWindowLevel)
        window.setOpaque_(False)
        window.setBackgroundColor_(NSColor.clearColor())
        window.setHasShadow_(False)
        window.setIgnoresMouseEvents_(True)
        window.setReleasedWhenClosed_(False)
        window.setCanHide_(False)
        window.setHidesOnDeactivate_(False)
        window.setCollectionBehavior_(
            NSWindowCollectionBehaviorCanJoinAllSpaces
            | NSWindowCollectionBehaviorFullScreenAuxiliary
            | NSWindowCollectionBehaviorStationary
            | NSWindowCollectionBehaviorIgnoresCycle
        )

        panel = NSView.alloc().initWithFrame_(NSMakeRect(0, 0, width, height))
        panel.setWantsLayer_(True)
        layer = panel.layer()
        layer.setBackgroundColor_(NSColor.colorWithCalibratedWhite_alpha_(0.0, 0.35).CGColor())
        layer.setCornerRadius_(12.0)
        layer.setMasksToBounds_(True)
        window.setContentView_(panel)

        self._font_en = self._pick_font(["HelveticaNeue-Medium", "HelveticaNeue"], self.cfg.font_en)
        self._font_zh = self._pick_font(
            ["PingFangSC-Regular", "HiraginoSansGB-W3", "STHeitiSC-Light"], self.cfg.font_zh
        )

        self._en_field = self._make_field(NSMakeRect(16, 92, width - 32, 68), 3)
        self._zh_field = self._make_field(NSMakeRect(16, 12, width - 32, 72), 2)
        panel.addSubview_(self._en_field)
        panel.addSubview_(self._zh_field)

        window.orderFrontRegardless()
        self._window = window

    @staticmethod
    def _pick_font(names, size):
        from AppKit import NSFont

        for name in names:
            font = NSFont.fontWithName_size_(name, size)
            if font is not None:
                return font
        return NSFont.systemFontOfSize_(size)

    @staticmethod
    def _make_field(rect, max_lines=2):
        from AppKit import NSTextAlignmentCenter, NSTextField

        field = NSTextField.alloc().initWithFrame_(rect)
        field.setBezeled_(False)
        field.setDrawsBackground_(False)
        field.setEditable_(False)
        field.setSelectable_(False)
        field.setAlignment_(NSTextAlignmentCenter)
        field.setUsesSingleLineMode_(False)
        cell = field.cell()
        cell.setWraps_(True)
        cell.setLineBreakMode_(0)  # word wrapping
        field.setMaximumNumberOfLines_(max_lines)
        return field

    def _attributed(self, text: str, font, color):
        paragraph = self._NSMutableParagraphStyle.alloc().init()
        paragraph.setAlignment_(self._NSTextAlignmentCenter)
        shadow = self._NSShadow.alloc().init()
        shadow.setShadowBlurRadius_(4.0)
        shadow.setShadowColor_(self._NSColor.blackColor())
        shadow.setShadowOffset_(self._NSMakeSize(0, -1))
        attrs = {
            self._NSFontAttributeName: font,
            self._NSForegroundColorAttributeName: color,
            self._NSShadowAttributeName: shadow,
            self._NSParagraphStyleAttributeName: paragraph,
        }
        return self._NSAttributedString.alloc().initWithString_attributes_(text or "", attrs)

    # -- thread-safe API -----------------------------------------------------
    def show(self, en: str, zh: str) -> None:
        self._AppHelper.callAfter(self._show, en, zh)

    def clear(self) -> None:
        self._AppHelper.callAfter(self._clear)

    def reassert(self) -> None:
        self._AppHelper.callAfter(self._reassert)

    def _show(self, en: str, zh: str) -> None:
        self._en_field.setAttributedStringValue_(
            self._attributed(en, self._font_en, self._NSColor.whiteColor())
        )
        yellow = self._NSColor.colorWithCalibratedRed_green_blue_alpha_(1.0, 0.85, 0.2, 1.0)
        self._zh_field.setAttributedStringValue_(self._attributed(zh, self._font_zh, yellow))
        self._window.orderFrontRegardless()

    def _clear(self) -> None:
        self._en_field.setStringValue_("")
        self._zh_field.setStringValue_("")

    def _reassert(self) -> None:
        self._window.orderFrontRegardless()

    def run(self) -> None:
        # Pump the AppKit event loop from Python so stop() can return cleanly
        # (NSApplicationMain/runEventLoop terminate the process abruptly).
        import signal

        from AppKit import NSDate, NSDefaultRunLoopMode, NSEventMaskAny

        self._app.finishLaunching()

        def _on_sigint(_signum, _frame):
            self._running = False

        previous = signal.signal(signal.SIGINT, _on_sigint)
        self._running = True
        try:
            while self._running:
                event = self._app.nextEventMatchingMask_untilDate_inMode_dequeue_(
                    NSEventMaskAny,
                    NSDate.dateWithTimeIntervalSinceNow_(0.05),
                    NSDefaultRunLoopMode,
                    True,
                )
                if event is not None:
                    self._app.sendEvent_(event)
                self._app.updateWindows()
        except KeyboardInterrupt:
            pass
        finally:
            signal.signal(signal.SIGINT, previous)

    def stop(self) -> None:
        self._running = False

    def close(self) -> None:
        self._AppHelper.callAfter(self._close)

    def _close(self) -> None:
        try:
            self._window.orderOut_(None)
            self._window.close()
        except Exception:  # noqa: BLE001
            log.debug("overlay close failed", exc_info=True)
