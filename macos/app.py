"""AnyPath minimal history-first macOS menu bar application."""

from __future__ import annotations

import math
import os
import plistlib
import subprocess
import threading
import time
import unicodedata
from collections import deque
from pathlib import Path
from typing import Any

import objc
import rumps
from AppKit import (
    NSAlert,
    NSAlertFirstButtonReturn,
    NSAlertSecondButtonReturn,
    NSAlertStyleInformational,
    NSAlertStyleWarning,
    NSApplication,
    NSAttributedString,
    NSBezierPath,
    NSBitmapImageRep,
    NSCalibratedRGBColorSpace,
    NSColor,
    NSDragOperationCopy,
    NSDragOperationNone,
    NSDraggingItem,
    NSFont,
    NSFontAttributeName,
    NSForegroundColorAttributeName,
    NSGraphicsContext,
    NSImage,
    NSImageScaleProportionallyDown,
    NSImageSymbolConfiguration,
    NSImageView,
    NSLineBreakByTruncatingTail,
    NSMakePoint,
    NSMakeRect,
    NSPasteboardItem,
    NSPasteboardTypeString,
    NSPointInRect,
    NSTextAlignmentLeft,
    NSTextAlignmentRight,
    NSTextField,
    NSTrackingActiveAlways,
    NSTrackingArea,
    NSTrackingInVisibleRect,
    NSTrackingMouseEnteredAndExited,
    NSView,
    NSViewMinXMargin,
    NSViewWidthSizable,
)

from .config import DEFAULT_HOTKEY_SPEC, AnyPathConfig, ParsedShortcut
from .hotkey import (
    GlobalHotkeyListener,
    has_accessibility_permission,
    is_secure_input_enabled,
    request_accessibility_permission,
)
from .local_bridge import LocalBridgeServer
from .path_resolver import (
    get_clipboard_plain_text,
    get_frontmost_app,
    is_file_dialog_active,
    resolve_local_paths,
    save_web_capture,
    set_clipboard_plain_text,
)
from .updater import (
    RELEASES_LATEST_URL,
    UpdateCheckResult,
    UpdateInfo,
    check_for_updates,
    get_current_version,
    is_standalone_bundle,
    prepare_and_launch_inplace_update,
)
from .vault_store import (
    CAPTURE_DIR,
    HISTORY_FILE,
    IMAGE_EXTS,
    MEDIA_EXTS,
    HistoryRecord,
    clear_all_records,
    deduplicate_history_insert,
    expand_path,
    load_raw_records,
    save_raw_records,
)
from .web_injector import (
    is_supported_browser,
    parse_clipboard_web_payload,
    trigger_browser_capture,
)

LAUNCH_AGENT_LABEL = "com.m1kasaz.anypath"
LAUNCH_AGENT_PLIST = (
    Path.home() / "Library" / "LaunchAgents" / f"{LAUNCH_AGENT_LABEL}.plist"
)
APP_BUNDLE_PATH = Path("/Applications/AnyPath.app")
MENUBAR_ICON = Path(__file__).resolve().parent / "assets" / "menubar_icon.pdf"

MAX_VISIBLE_HISTORY = 12
MENU_ROW_WIDTH = 400.0
MENU_ROW_HEIGHT = 24.0

SOURCE_SYMBOLS = {
    "finder": "doc",
    "file-dialog": "doc",
    "clipboard-file": "doc",
    "chat-file": "doc",
    "clipboard-media-path": "photo",
    "captured-image": "photo",
    "captured-text": "doc.plaintext",
    "active-media": "film",
    "active-document": "doc.text",
    "clipboard-file-url": "link",
    "web-selection": "globe",
    "web-element": "globe",
    "web-media": "film",
    "web-page": "globe",
}

_SYMBOL_CACHE: dict[str, Any] = {}


def _sf_symbol(name: str, point_size: float = 13.5) -> Any | None:
    """Return a monochrome macOS SF Symbol NSImage matching system menu bar aesthetics."""
    key = f"{name}:{point_size}"
    if key in _SYMBOL_CACHE:
        return _SYMBOL_CACHE[key]
    img = NSImage.imageWithSystemSymbolName_accessibilityDescription_(name, None)
    if img is None:
        return None
    cfg = NSImageSymbolConfiguration.configurationWithPointSize_weight_(point_size, 0.0)
    styled = img.imageWithSymbolConfiguration_(cfg) or img
    styled.setTemplate_(True)
    _SYMBOL_CACHE[key] = styled
    return styled


def _symbol_for_record(item: HistoryRecord) -> str:
    """Pick the most accurate modern SF Symbol for a history record."""
    if item.source.startswith("web-"):
        return "film" if item.source == "web-media" else "globe"
    if item.source in ("captured-image", "clipboard-media-path"):
        return "photo"
    if item.source == "captured-text":
        return "doc.plaintext"
    if item.source == "active-media":
        return "film"

    # Inspect real file extension / directory status for Finder & file captures
    candidate = ""
    if item.original_paths:
        candidate = expand_path(item.original_paths[0])
    elif item.text:
        candidate = expand_path(item.text.splitlines()[0].strip())
    if candidate:
        ext = Path(candidate).suffix.lower()
        if ext in MEDIA_EXTS:
            return "film"
        if ext in IMAGE_EXTS:
            return "photo"
        if os.path.isdir(candidate):
            return "folder"
    return SOURCE_SYMBOLS.get(item.source, "doc")


def _truncate_display_width(text: str, max_cols: int = 30) -> str:
    """Truncate mixed CJK/ASCII text by visual column width so right-aligned tabs never wrap."""
    clean = " ".join(text.split())
    cols = 0
    out: list[str] = []
    for ch in clean:
        w = 2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1
        if cols + w > max_cols:
            return "".join(out).rstrip() + "…"
        out.append(ch)
        cols += w
    return "".join(out)


def _make_label_field(
    frame,
    text: str,
    font,
    color,
    alignment=NSTextAlignmentLeft,
    autoresizing: int = 0,
):
    tf = NSTextField.labelWithString_(text)
    tf.setFrame_(frame)
    tf.setFont_(font)
    tf.setTextColor_(color)
    tf.setAlignment_(alignment)
    tf.setLineBreakMode_(NSLineBreakByTruncatingTail)
    tf.setMaximumNumberOfLines_(1)
    if autoresizing:
        tf.setAutoresizingMask_(autoresizing)
    return tf


NSDraggingSource = objc.protocolNamed("NSDraggingSource")
DRAG_THRESHOLD_PT = 5.0


def _render_drag_pill_image(symbol: str, title: str):
    """Render a crisp 2x Retina floating pill preview while dragging a path out of the menu."""
    clean = _truncate_display_width(title, max_cols=26)
    font = NSFont.systemFontOfSize_weight_(12.5, 0.15)
    attr = NSAttributedString.alloc().initWithString_attributes_(
        clean,
        {
            NSFontAttributeName: font,
            NSForegroundColorAttributeName: NSColor.whiteColor(),
        },
    )
    text_sz = attr.size()
    has_icon = bool(symbol)
    pill_h = 28.0
    left_pad = 10.0
    icon_slot = 20.0 if has_icon else 0.0
    right_pad = 12.0
    pill_w = max(96.0, min(280.0, math.ceil(left_pad + icon_slot + text_sz.width + right_pad)))

    scale = 2
    rep = NSBitmapImageRep.alloc().initWithBitmapDataPlanes_pixelsWide_pixelsHigh_bitsPerSample_samplesPerPixel_hasAlpha_isPlanar_colorSpaceName_bytesPerRow_bitsPerPixel_(
        None, int(pill_w * scale), int(pill_h * scale), 8, 4, True, False, NSCalibratedRGBColorSpace, 0, 0
    )
    rep.setSize_((pill_w, pill_h))

    ctx = NSGraphicsContext.graphicsContextWithBitmapImageRep_(rep)
    NSGraphicsContext.saveGraphicsState()
    NSGraphicsContext.setCurrentContext_(ctx)

    bg = NSColor.selectedContentBackgroundColor().colorWithAlphaComponent_(0.94)
    bg.setFill()
    path = NSBezierPath.bezierPathWithRoundedRect_xRadius_yRadius_(
        NSMakeRect(0.5, 0.5, pill_w - 1.0, pill_h - 1.0), 8.0, 8.0
    )
    path.fill()
    NSColor.whiteColor().colorWithAlphaComponent_(0.28).setStroke()
    path.setLineWidth_(1.0)
    path.stroke()

    if has_icon:
        sym_img = NSImage.imageWithSystemSymbolName_accessibilityDescription_(symbol, None)
        if sym_img is not None:
            cfg = NSImageSymbolConfiguration.configurationWithPointSize_weight_(12.5, 0.1).configurationByApplyingConfiguration_(
                NSImageSymbolConfiguration.configurationWithHierarchicalColor_(NSColor.whiteColor())
            )
            styled = sym_img.imageWithSymbolConfiguration_(cfg) or sym_img
            sz = styled.size()
            sc = min(15.0 / max(sz.width, 1.0), 15.0 / max(sz.height, 1.0))
            dw, dh = sz.width * sc, sz.height * sc
            styled.drawInRect_(
                NSMakeRect(left_pad + (15.0 - dw) / 2.0, (pill_h - dh) / 2.0, dw, dh)
            )

    attr.drawAtPoint_(NSMakePoint(left_pad + icon_slot, (pill_h - text_sz.height) / 2.0))
    NSGraphicsContext.restoreGraphicsState()

    img = NSImage.alloc().initWithSize_((pill_w, pill_h))
    img.addRepresentation_(rep)
    return img


class _HistoryMenuRowView(NSView, protocols=[NSDraggingSource]):
    """Full-width native macOS menu row supporting both click-to-copy and drag-out pure text."""

    def initWithIndex_symbol_title_timestamp_payload_callback_onDragDone_(
        self, idx: int, symbol: str, title: str, ts_text: str, payload_text: str, callback, on_drag_done=None
    ):
        self = objc.super(_HistoryMenuRowView, self).initWithFrame_(
            NSMakeRect(0.0, 0.0, MENU_ROW_WIDTH, MENU_ROW_HEIGHT)
        )
        if self is None:
            return None

        self._hovered = False
        self._dragging = False
        self._mouse_down_pt = None
        self._mouse_down_event = None
        self._drag_window = None
        self._symbol = symbol
        self._title_text = " ".join(title.split())
        self._payload_text = payload_text
        self._callback = callback
        self._on_drag_done = on_drag_done
        self.setAutoresizingMask_(NSViewWidthSizable)

        w = MENU_ROW_WIDTH
        h = MENU_ROW_HEIGHT
        pad_x = 14.0
        idx_font = NSFont.monospacedDigitSystemFontOfSize_weight_(11.5, 0.0)
        main_font = NSFont.menuFontOfSize_(13.0)
        time_font = NSFont.monospacedDigitSystemFontOfSize_weight_(11.0, 0.0)

        self._time_field = _make_label_field(
            NSMakeRect(0.0, 4.5, 120.0, 15.0),
            ts_text,
            time_font,
            NSColor.secondaryLabelColor(),
            alignment=NSTextAlignmentRight,
            autoresizing=NSViewMinXMargin,
        )
        time_w = max(114.0, float(int(self._time_field.fittingSize().width) + 6))
        idx_x = pad_x
        idx_w = 20.0
        icon_x = idx_x + idx_w + 2.0
        icon_w = 16.0
        title_x = icon_x + icon_w + 7.0
        time_x = w - pad_x - time_w
        title_w = max(80.0, time_x - title_x - 10.0)
        self._time_field.setFrame_(NSMakeRect(time_x, 4.5, time_w, 15.0))

        self._idx_field = _make_label_field(
            NSMakeRect(idx_x, 4.5, idx_w, 15.0),
            str(idx),
            idx_font,
            NSColor.secondaryLabelColor(),
            alignment=NSTextAlignmentLeft,
        )
        self.addSubview_(self._idx_field)

        self._icon_view = None
        img = _sf_symbol(symbol, point_size=13.0) if symbol else None
        if img is not None:
            iv = NSImageView.alloc().initWithFrame_(NSMakeRect(icon_x, 4.0, icon_w, 16.0))
            iv.setImage_(img)
            iv.setImageScaling_(NSImageScaleProportionallyDown)
            iv.setContentTintColor_(NSColor.labelColor())
            self._icon_view = iv
            self.addSubview_(iv)

        self._title_field = _make_label_field(
            NSMakeRect(title_x, 3.5, title_w, 17.0),
            self._title_text,
            main_font,
            NSColor.labelColor(),
            alignment=NSTextAlignmentLeft,
            autoresizing=NSViewWidthSizable,
        )
        self.addSubview_(self._title_field)
        self.addSubview_(self._time_field)

        area = NSTrackingArea.alloc().initWithRect_options_owner_userInfo_(
            self.bounds(),
            NSTrackingMouseEnteredAndExited
            | NSTrackingActiveAlways
            | NSTrackingInVisibleRect,
            self,
            None,
        )
        self.addTrackingArea_(area)
        return self

    def hitTest_(self, point):
        if NSPointInRect(point, self.frame()):
            return self
        return None

    def _set_hovered(self, hovered: bool) -> None:
        if self._hovered == hovered:
            return
        self._hovered = hovered
        if hovered:
            white = NSColor.whiteColor()
            self._idx_field.setTextColor_(white)
            self._title_field.setTextColor_(white)
            self._time_field.setTextColor_(white)
            if self._icon_view is not None:
                self._icon_view.setContentTintColor_(white)
        else:
            self._idx_field.setTextColor_(NSColor.secondaryLabelColor())
            self._title_field.setTextColor_(NSColor.labelColor())
            self._time_field.setTextColor_(NSColor.secondaryLabelColor())
            if self._icon_view is not None:
                self._icon_view.setContentTintColor_(NSColor.labelColor())
        self.setNeedsDisplay_(True)

    def viewDidMoveToWindow(self) -> None:
        self._set_hovered(False)
        self._dragging = False
        self._mouse_down_pt = None
        self._mouse_down_event = None

    def mouseEntered_(self, _event) -> None:
        self._set_hovered(True)

    def mouseExited_(self, _event) -> None:
        if not self._dragging:
            self._set_hovered(False)

    def mouseDown_(self, event) -> None:
        self._set_hovered(True)
        self._dragging = False
        self._mouse_down_event = event
        self._mouse_down_pt = self.convertPoint_fromView_(event.locationInWindow(), None)

    def mouseDragged_(self, event) -> None:
        if self._dragging or not self._payload_text:
            return
        cur = self.convertPoint_fromView_(event.locationInWindow(), None)
        if self._mouse_down_pt is None:
            self._mouse_down_pt = cur
            return
        dist = math.hypot(cur.x - self._mouse_down_pt.x, cur.y - self._mouse_down_pt.y)
        if dist < DRAG_THRESHOLD_PT:
            return

        self._dragging = True
        pb_item = NSPasteboardItem.alloc().init()
        pb_item.setString_forType_(self._payload_text, NSPasteboardTypeString)
        drag_item = NSDraggingItem.alloc().initWithPasteboardWriter_(pb_item)

        pill_img = _render_drag_pill_image(self._symbol, self._title_text)
        psz = pill_img.size()
        frame = NSMakeRect(cur.x - psz.width / 2.0, cur.y - psz.height / 2.0, psz.width, psz.height)
        drag_item.setDraggingFrame_contents_(frame, pill_img)

        self.beginDraggingSessionWithItems_event_source_(
            [drag_item], self._mouse_down_event or event, self
        )

    def mouseUp_(self, _event) -> None:
        was_dragging = self._dragging
        self._dragging = False
        self._mouse_down_pt = None
        self._mouse_down_event = None
        self._set_hovered(False)
        if was_dragging:
            return
        mi = self.enclosingMenuItem()
        if mi is not None and mi.menu() is not None:
            mi.menu().cancelTracking()
        if self._callback is not None:
            self._callback(None)

    def draggingSession_sourceOperationMaskForDraggingContext_(self, _session, _context):
        return NSDragOperationCopy

    def draggingSession_willBeginAtPoint_(self, _session, _screen_point) -> None:
        win = self.window()
        self._drag_window = win
        if win is not None:
            win.setAlphaValue_(0.0)
            win.setIgnoresMouseEvents_(True)

    def draggingSession_endedAtPoint_operation_(self, _session, _screen_point, operation) -> None:
        win = self._drag_window or self.window()
        self._drag_window = None
        if win is not None:
            win.setAlphaValue_(1.0)
            win.setIgnoresMouseEvents_(False)
        self._dragging = False
        self._mouse_down_pt = None
        self._mouse_down_event = None
        self._set_hovered(False)
        mi = self.enclosingMenuItem()
        if mi is not None and mi.menu() is not None:
            mi.menu().cancelTrackingWithoutAnimation()
        if operation != NSDragOperationNone and self._on_drag_done is not None:
            self._on_drag_done()

    def drawRect_(self, _dirty_rect) -> None:
        if self._hovered:
            b = self.bounds()
            pill = NSBezierPath.bezierPathWithRoundedRect_xRadius_yRadius_(
                NSMakeRect(5.0, 0.0, b.size.width - 10.0, b.size.height),
                4.5,
                4.5,
            )
            NSColor.selectedContentBackgroundColor().setFill()
            pill.fill()


def _make_styled_menu_item(
    title: str,
    symbol: str | None = None,
    callback=None,
    custom_view=None,
) -> rumps.MenuItem:
    item = rumps.MenuItem(title, callback=callback)
    ns_item = item._menuitem
    if symbol:
        img = _sf_symbol(symbol)
        if img is not None:
            ns_item.setImage_(img)
    if custom_view is not None:
        ns_item.setView_(custom_view)
    return item


def _format_menu_timestamp(item: HistoryRecord) -> str:
    """Return compact full date+time ('YYYY-MM-DD HH:MM') for menu bar display."""
    ts = (item.timestamp or "").strip()
    if len(ts) >= 16 and ts[4] == "-" and ts[7] == "-":
        return ts[:16]
    if item.id.startswith("ap-"):
        raw_ns = item.id[3:]
        if raw_ns.isdigit():
            try:
                sec = int(raw_ns) / 1_000_000_000
                return time.strftime("%Y-%m-%d %H:%M", time.localtime(sec))
            except (OSError, OverflowError, ValueError):
                pass
    return ts[:5] if len(ts) >= 5 else ts

SOURCE_LABELS = {
    "finder": "访达",
    "file-dialog": "文件",
    "clipboard-file": "文件",
    "chat-file": "文件",
    "clipboard-media-path": "图片",
    "captured-image": "图片",
    "captured-text": "文本",
    "active-media": "音视频",
    "active-document": "文档",
    "clipboard-file-url": "路径",
    "web-selection": "网页文字",
    "web-element": "网页元素",
    "web-media": "网页媒体",
    "web-page": "网页",
}


def send_macos_notification(title: str, subtitle: str, message: str) -> None:
    """Send a lightweight macOS notification without requiring a signed .app bundle."""
    def _escape(val: str) -> str:
        return val.replace("\\", "\\\\").replace('"', '\\"').replace("\n", " ")

    script = (
        f'display notification "{_escape(message[:140])}" '
        f'with title "{_escape(title)}" '
        f'subtitle "{_escape(subtitle)}"'
    )
    subprocess.Popen(
        ["osascript", "-e", script],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


def _load_persisted_history(limit: int) -> list[HistoryRecord]:
    return load_raw_records(history_file=HISTORY_FILE, limit=limit)


def _save_persisted_history(entries: list[HistoryRecord]) -> None:
    try:
        save_raw_records(entries, history_file=HISTORY_FILE)
    except OSError:
        pass


class AnyPathMenuApp(rumps.App):
    """Minimal history-first menu bar controller for AnyPath."""

    def __init__(self) -> None:
        self.config = AnyPathConfig.load()
        self.history: deque[HistoryRecord] = deque(
            _load_persisted_history(self.config.max_history),
            maxlen=self.config.max_history,
        )
        self._last_history_mtime = self._get_history_mtime()
        self._flash_until = 0.0
        self._csp_watch_until = 0.0
        self._js_hint_shown = False
        self._menu_dirty = False
        self._pending_flash = False
        self._lock = threading.Lock()
        self._capture_busy_lock = threading.Lock()

        # Auto-updater state
        self._app_version = get_current_version()
        self._available_update: UpdateInfo | None = None
        self._notified_update_tag = ""
        self._checking_update = False
        self._updating = False
        self._next_update_check_ts = (
            time.monotonic() + 6.0 if self.config.auto_check_updates else 0.0
        )
        self._pending_update_dialog: UpdateCheckResult | None = None
        self._pending_update_error: str | None = None
        self._pending_quit_for_update = False

        icon_path = str(MENUBAR_ICON) if MENUBAR_ICON.exists() else None
        super().__init__(
            name="AnyPath",
            title="" if icon_path else "⌘P",
            icon=icon_path,
            template=True,
            quit_button=None,
        )
        self._has_icon = icon_path is not None

        self.hotkey_listener = GlobalHotkeyListener(
            config=self.config,
            on_local_trigger=self.handle_local_hotkey,
        )
        self.bridge = LocalBridgeServer(
            host=self.config.bridge_host,
            port=self.config.bridge_port,
            on_web_capture=self.handle_web_bridge_capture,
            get_config_payload=self._get_bridge_config,
        )

        self._start_services()
        self._rebuild_menu()

        self._ui_timer = rumps.Timer(self._tick_ui, 0.25)
        self._ui_timer.start()

    def _start_services(self) -> None:
        self.bridge.start()
        if not has_accessibility_permission():
            request_accessibility_permission()
        ok = self.hotkey_listener.start()
        self._set_idle_title(ok)

    def _set_idle_title(self, hotkey_ok: bool) -> None:
        if self._has_icon:
            self.title = "" if hotkey_ok else "!"
        else:
            self.title = "⌘P" if hotkey_ok else "⌘P!"

    def _flash_success(self) -> None:
        with self._lock:
            self._pending_flash = True

    def _get_history_mtime(self) -> float:
        try:
            return HISTORY_FILE.stat().st_mtime
        except OSError:
            return 0.0

    def _tick_ui(self, _sender) -> None:
        with self._lock:
            do_flash = self._pending_flash
            self._pending_flash = False
            dirty = self._menu_dirty
            self._menu_dirty = False
            pending_dialog = self._pending_update_dialog
            self._pending_update_dialog = None
            pending_upd_err = self._pending_update_error
            self._pending_update_error = None
            quit_for_update = self._pending_quit_for_update
            self._pending_quit_for_update = False

        if quit_for_update:
            self._on_quit(None)
            return

        if (
            self.config.auto_check_updates
            and self._next_update_check_ts > 0
            and time.monotonic() >= self._next_update_check_ts
            and not self._checking_update
            and not self._updating
        ):
            self._next_update_check_ts = time.monotonic() + 24 * 3600.0
            self._trigger_update_check(manual=False)

        # Sync if the Web UI deleted/cleared items in history.json
        cur_mtime = self._get_history_mtime()
        if cur_mtime != self._last_history_mtime:
            self._last_history_mtime = cur_mtime
            reloaded = _load_persisted_history(self.config.max_history)
            with self._lock:
                self.history = deque(reloaded, maxlen=self.config.max_history)
            dirty = True

        self.hotkey_listener.check_recording_timeout()

        # Catch CSP-fallback web payloads delivered via clipboard after JS injection
        if self._csp_watch_until > 0:
            if time.monotonic() >= self._csp_watch_until:
                self._csp_watch_until = 0.0
            else:
                clip = get_clipboard_plain_text()
                web_payload = parse_clipboard_web_payload(clip)
                if web_payload is not None:
                    self._csp_watch_until = 0.0
                    self.handle_web_bridge_capture(web_payload)

        if self.hotkey_listener.is_recording:
            self.title = " ● 请按键…"
        elif do_flash:
            self._flash_until = time.monotonic() + 1.4
            self.title = " ✓" if self._has_icon else "✓"
        elif self._flash_until > 0 and time.monotonic() >= self._flash_until:
            self._flash_until = 0.0
            self._set_idle_title(self.hotkey_listener.is_active)
        elif not self.hotkey_listener.is_recording and self.title == " ● 请按键…":
            self._set_idle_title(self.hotkey_listener.is_active)

        # Auto-activate hotkey once user grants Accessibility permission.
        if not self.hotkey_listener.is_active and has_accessibility_permission():
            ok = self.hotkey_listener.start()
            if ok:
                self._set_idle_title(True)
                dirty = True

        if dirty:
            self._rebuild_menu()

        if pending_dialog is not None:
            self._show_update_check_dialog(pending_dialog)
        if pending_upd_err is not None:
            self._show_update_error_dialog(pending_upd_err)

    def _rebuild_menu(self) -> None:
        with self._lock:
            entries = list(self.history)[:MAX_VISIBLE_HISTORY]

        self.menu.clear()

        # Header / Permission banner
        if self.hotkey_listener.is_recording:
            self.menu.add(
                _make_styled_menu_item(
                    "正在录制快捷键（按 Esc 或点此取消）",
                    symbol="keyboard",
                    callback=self._on_cancel_recording,
                )
            )
        elif self.hotkey_listener.is_active:
            self.menu.add(
                rumps.MenuItem(f"AnyPath v{self._app_version}  ·  {self.config.hotkey_label}")
            )
        else:
            self.menu.add(
                _make_styled_menu_item(
                    "需要辅助功能权限…",
                    symbol="hand.raised",
                    callback=self._on_open_accessibility,
                )
            )

        if self._updating:
            self.menu.add(
                _make_styled_menu_item(
                    "正在下载并校验更新…",
                    symbol="arrow.down.circle",
                )
            )
        elif self._available_update is not None:
            self.menu.add(
                _make_styled_menu_item(
                    f"更新可用：v{self._available_update.latest_version}…",
                    symbol="arrow.down.circle",
                    callback=self._on_show_available_update,
                )
            )

        self.menu.add(None)

        # History directly on top-level menu with SF Symbols + right-aligned timestamps
        if not entries:
            self.menu.add(rumps.MenuItem("暂无记录"))
        else:
            for idx, item in enumerate(entries, start=1):
                symbol = _symbol_for_record(item)
                ts_short = _format_menu_timestamp(item)
                cb = self._make_history_callback(item.text, item.card_paths)
                row_view = _HistoryMenuRowView.alloc().initWithIndex_symbol_title_timestamp_payload_callback_onDragDone_(
                    idx, symbol, item.label, ts_short, item.text, cb, self._flash_success
                )
                plain_fallback = f"{idx} {item.label} {ts_short}"
                self.menu.add(
                    _make_styled_menu_item(
                        plain_fallback,
                        symbol=None,
                        callback=cb,
                        custom_view=row_view,
                    )
                )

        self.menu.add(None)

        # Clean footer with unified SF Symbols
        self.menu.add(
            _make_styled_menu_item(
                "历史面板…",
                symbol="rectangle.stack",
                callback=self._on_open_vault_ui,
            )
        )
        if entries:
            self.menu.add(
                _make_styled_menu_item(
                    "清空记录",
                    symbol="trash",
                    callback=self._on_clear_history,
                )
            )

        settings_menu = _make_styled_menu_item("偏好设置", symbol="gearshape")
        settings_menu.add(
            _make_styled_menu_item(
                f"录制快捷键 ({self.config.hotkey_label})",
                symbol="keyboard",
                callback=self._on_start_record_shortcut,
            )
        )
        if self.config.hotkey_spec != DEFAULT_HOTKEY_SPEC:
            settings_menu.add(
                _make_styled_menu_item(
                    "重置快捷键",
                    symbol="arrow.counterclockwise",
                    callback=self._on_reset_shortcut,
                )
            )

        login_item = _make_styled_menu_item(
            "登录时启动",
            symbol="power",
            callback=self._on_toggle_launch_at_login,
        )
        login_item.state = int(LAUNCH_AGENT_PLIST.exists())
        settings_menu.add(login_item)

        auto_upd_item = _make_styled_menu_item(
            "自动检查更新",
            symbol="arrow.down.circle",
            callback=self._on_toggle_auto_check_updates,
        )
        auto_upd_item.state = int(self.config.auto_check_updates)
        settings_menu.add(auto_upd_item)

        settings_menu.add(
            _make_styled_menu_item(
                "正在检查更新…" if self._checking_update else "检查更新…",
                symbol="arrow.triangle.2.circlepath",
                callback=self._on_manual_check_updates,
            )
        )

        settings_menu.add(None)
        settings_menu.add(
            _make_styled_menu_item(
                "打开缓存文件夹",
                symbol="folder",
                callback=self._on_open_captures,
            )
        )
        settings_menu.add(
            _make_styled_menu_item(
                "辅助功能权限…",
                symbol="hand.raised",
                callback=self._on_open_accessibility,
            )
        )

        self.menu.add(settings_menu)
        self.menu.add(
            _make_styled_menu_item(
                "退出",
                symbol="rectangle.portrait.and.arrow.right",
                callback=self._on_quit,
            )
        )

    def _write_clipboard(self, text: str) -> None:
        # Always write pure plain-text path so pasting never triggers whole-file uploads.
        set_clipboard_plain_text(text)

    def _record_history(
        self,
        label: str,
        text: str,
        source: str,
        card_paths: list[str] | None = None,
        original_paths: list[str] | None = None,
    ) -> None:
        entry = HistoryRecord(
            id=f"ap-{time.time_ns()}",
            label=label,
            text=text,
            source=source,
            timestamp=time.strftime("%Y-%m-%d %H:%M:%S"),
            card_paths=card_paths,
            original_paths=original_paths,
        )
        with self._lock:
            obsolete_files = deduplicate_history_insert(self.history, entry)
            snapshot = list(self.history)
            self._menu_dirty = True

        for old_file in obsolete_files:
            try:
                old_file.unlink(missing_ok=True)
            except OSError:
                pass

        _save_persisted_history(snapshot)
        self._last_history_mtime = self._get_history_mtime()

    def _make_history_callback(
        self, text: str, card_paths: list[str] | None = None
    ):
        def _copy(_sender) -> None:
            self._write_clipboard(text)
            self._flash_success()

        return _copy

    def handle_local_hotkey(self) -> None:
        if not self._capture_busy_lock.acquire(blocking=False):
            return
        try:
            self._handle_hotkey_locked()
        except Exception as exc:
            import sys
            import traceback

            print(f"[AnyPath] hotkey capture error: {exc}", file=sys.stderr, flush=True)
            traceback.print_exc(file=sys.stderr)
            if self.config.enable_notifications:
                send_macos_notification("获取失败", "", str(exc)[:100])
        finally:
            self._capture_busy_lock.release()

    def _handle_hotkey_locked(self) -> None:
        bundle_id, pid = get_frontmost_app()
        if is_supported_browser(bundle_id) and not is_file_dialog_active(pid):
            bridge_url = f"http://{self.config.bridge_host}:{self.config.bridge_port}/capture"
            outcome = trigger_browser_capture(
                bundle_id=bundle_id,
                pid=pid,
                bridge_url=bridge_url,
                hotkey_label=self.config.hotkey_label,
            )
            if outcome.status == "injected":
                # Watch briefly for CSP-blocked sites that return via clipboard envelope
                self._csp_watch_until = time.monotonic() + 25.0
                return
            if outcome.status == "fallback_captured" and outcome.saved_path:
                card_paths = [outcome.saved_path]
                self._write_clipboard(outcome.saved_path)
                self._flash_success()
                self._record_history(
                    outcome.label,
                    outcome.saved_path,
                    outcome.source,
                    card_paths=card_paths,
                    original_paths=card_paths,
                )
                if self.config.enable_notifications:
                    if outcome.needs_js_permission and not self._js_hint_shown:
                        self._js_hint_shown = True
                        send_macos_notification(
                            "已复制网页（基础模式）",
                            f"如需点选元素，在 {outcome.browser_name} 勾选",
                            "查看 → 开发者 → 允许 Apple 事件中的 JavaScript",
                        )
                    else:
                        source_label = SOURCE_LABELS.get(outcome.source, "网页")
                        send_macos_notification("已复制", source_label, outcome.saved_path)
                return

        result = resolve_local_paths(
            quote_spaces=self.config.quote_paths_with_spaces
        )
        if result is None:
            if self.config.enable_notifications:
                send_macos_notification(
                    "未获取到路径",
                    "",
                    "先选中内容，或在 QQ/微信点开视频后再试",
                )
            return

        self._write_clipboard(result.formatted_text)
        self._flash_success()
        self._record_history(
            result.summary,
            result.formatted_text,
            result.source,
            card_paths=result.card_paths,
            original_paths=result.original_paths,
        )
        if self.config.enable_notifications:
            source_label = SOURCE_LABELS.get(result.source, result.source)
            send_macos_notification("已复制", source_label, result.formatted_text)

    def handle_web_bridge_capture(self, payload: dict[str, Any]) -> dict[str, Any]:
        text = str(payload.get("text", "")).strip()
        if not text:
            return {}
        raw_label = str(payload.get("label") or text.splitlines()[0]).strip()
        source = str(payload.get("source") or "web-element")

        saved = save_web_capture(text, label=raw_label)
        full_path = str(saved)
        card_paths = [full_path]
        self._write_clipboard(full_path)

        display_label = f"{raw_label[:24]} ({saved.name})" if raw_label else saved.name
        self._flash_success()
        self._record_history(
            display_label,
            full_path,
            source,
            card_paths=card_paths,
            original_paths=card_paths,
        )
        return {
            "short_path": full_path,
            "card_name": saved.name,
            "clipboard_set": True,
        }

    def _get_bridge_config(self) -> dict[str, Any]:
        return {
            "hotkey_spec": self.config.hotkey_spec,
            "hotkey_label": self.config.hotkey_label,
        }

    def _apply_new_shortcut(self, raw_spec: str) -> None:
        parsed = self.config.apply_shortcut(raw_spec)
        self.config.save()
        self.hotkey_listener.update_shortcut(parsed.keycode, parsed.modifiers)
        with self._lock:
            self._menu_dirty = True
        self._flash_success()
        if self.config.enable_notifications:
            send_macos_notification(
                "快捷键已更新",
                parsed.label,
                "已生效",
            )

    def _on_start_record_shortcut(self, _sender) -> None:
        if not self.hotkey_listener.is_active:
            self._on_open_accessibility(None)
            return
        if is_secure_input_enabled():
            if self.config.enable_notifications:
                send_macos_notification(
                    "暂时无法录制快捷键",
                    "检测到系统安全键盘输入",
                    "请先退出密码框，或锁屏解锁后再试",
                )
            return

        started = self.hotkey_listener.start_recording(
            on_recorded=self._handle_shortcut_recorded,
            on_cancel=self._handle_shortcut_record_cancelled,
            on_invalid=self._handle_shortcut_record_invalid,
            timeout_sec=15.0,
        )
        if not started:
            if not has_accessibility_permission():
                self._on_open_accessibility(None)
            return
        with self._lock:
            self._menu_dirty = True
        self.title = " ● 请按键…"
        if self.config.enable_notifications:
            send_macos_notification(
                "请按下新的快捷键",
                "例如 ⌘2、⌥2、⌥⇧C",
                "按 Esc 取消",
            )

    def _handle_shortcut_recorded(self, parsed: ParsedShortcut) -> None:
        self._apply_new_shortcut(parsed.spec)

    def _handle_shortcut_record_cancelled(self, reason: str) -> None:
        with self._lock:
            self._menu_dirty = True
        if self.config.enable_notifications:
            send_macos_notification("已取消", "", reason)

    def _handle_shortcut_record_invalid(self, reason: str) -> None:
        if self.config.enable_notifications:
            send_macos_notification("按键无效", reason, "请重新按下组合键，或按 Esc 取消")

    def _on_cancel_recording(self, _sender) -> None:
        self.hotkey_listener.cancel_recording("已保持原快捷键")

    def _on_reset_shortcut(self, _sender) -> None:
        self._apply_new_shortcut(DEFAULT_HOTKEY_SPEC)

    def _on_clear_history(self, _sender) -> None:
        with self._lock:
            self.history.clear()
            self._menu_dirty = True
        clear_all_records(HISTORY_FILE)
        self._last_history_mtime = self._get_history_mtime()

    def _on_toggle_launch_at_login(self, sender) -> None:
        if LAUNCH_AGENT_PLIST.exists():
            try:
                LAUNCH_AGENT_PLIST.unlink()
            except OSError:
                pass
            sender.state = 0
            return

        LAUNCH_AGENT_PLIST.parent.mkdir(parents=True, exist_ok=True)
        program_args = (
            [str(APP_BUNDLE_PATH / "Contents" / "MacOS" / "AnyPath")]
            if APP_BUNDLE_PATH.exists()
            else [
                str(Path(__file__).resolve().parents[1] / ".venv" / "bin" / "python"),
                "-m",
                "macos.app",
            ]
        )
        plist_data = {
            "Label": LAUNCH_AGENT_LABEL,
            "ProgramArguments": program_args,
            "RunAtLoad": True,
            "KeepAlive": False,
        }
        with LAUNCH_AGENT_PLIST.open("wb") as f:
            plistlib.dump(plist_data, f)
        sender.state = 1

    def _on_toggle_auto_check_updates(self, sender) -> None:
        self.config.auto_check_updates = not self.config.auto_check_updates
        self.config.save()
        sender.state = int(self.config.auto_check_updates)
        self._next_update_check_ts = (
            time.monotonic() + 24 * 3600.0 if self.config.auto_check_updates else 0.0
        )

    def _on_manual_check_updates(self, _sender) -> None:
        if self._updating:
            return
        self._trigger_update_check(manual=True)

    def _on_show_available_update(self, _sender) -> None:
        with self._lock:
            info = self._available_update
        if info is None:
            return
        self._show_update_check_dialog(
            UpdateCheckResult(
                status="update_available",
                current_version=self._app_version,
                update=info,
            )
        )

    def _trigger_update_check(self, manual: bool) -> None:
        if self._checking_update:
            return
        self._checking_update = True
        with self._lock:
            self._menu_dirty = True

        def _worker() -> None:
            try:
                res = check_for_updates(current_version=self._app_version)
                with self._lock:
                    if res.status == "update_available" and res.update is not None:
                        self._available_update = res.update
                        self._menu_dirty = True
                        if not manual and res.update.tag_name != self._notified_update_tag:
                            self._notified_update_tag = res.update.tag_name
                            if self.config.enable_notifications:
                                send_macos_notification(
                                    f"发现 AnyPath 新版本 {res.update.tag_name}",
                                    f"当前 v{self._app_version}",
                                    "打开顶部菜单栏点击「更新可用」即可升级",
                                )
                    elif res.status == "up_to_date":
                        self._available_update = None
                        self._menu_dirty = True
                    if manual:
                        self._pending_update_dialog = res
            finally:
                self._checking_update = False
                with self._lock:
                    self._menu_dirty = True

        threading.Thread(target=_worker, name="AnyPathUpdateCheck", daemon=True).start()

    def _show_update_check_dialog(self, res: UpdateCheckResult) -> None:
        app = NSApplication.sharedApplication()
        if app is not None:
            app.activateIgnoringOtherApps_(True)

        alert = NSAlert.alloc().init()
        if res.status == "up_to_date":
            alert.setAlertStyle_(NSAlertStyleInformational)
            alert.setMessageText_("当前已是最新版本")
            alert.setInformativeText_(f"AnyPath v{res.current_version} 已是最新发行版。")
            alert.addButtonWithTitle_("好")
            alert.runModal()
            return

        if res.status != "update_available" or res.update is None:
            alert.setAlertStyle_(NSAlertStyleWarning)
            alert.setMessageText_("检查更新失败")
            alert.setInformativeText_(res.error or "请检查网络连接后重试。")
            alert.addButtonWithTitle_("前往 Releases")
            alert.addButtonWithTitle_("关闭")
            if alert.runModal() == NSAlertFirstButtonReturn:
                subprocess.Popen(["open", RELEASES_LATEST_URL])
            return

        info = res.update
        can_inplace = is_standalone_bundle() and bool(info.asset_url)
        alert.setAlertStyle_(NSAlertStyleInformational)
        alert.setMessageText_(f"发现新版本 AnyPath {info.tag_name}")

        notes_preview = (info.release_notes or "").strip()
        if len(notes_preview) > 420:
            notes_preview = notes_preview[:417] + "..."
        lines = [f"当前版本：v{info.current_version}  →  最新版本：{info.tag_name}"]
        if info.asset_size > 0:
            lines.append(f"安装包大小：{info.asset_size / (1024 * 1024):.1f} MB")
        if notes_preview:
            lines.append("")
            lines.append(notes_preview)
        if not can_inplace:
            lines.append("")
            if not is_standalone_bundle():
                lines.append("当前为源码开发版，可在仓库执行 git pull && ./build_app.sh 更新。")
            else:
                lines.append("当前芯片架构暂无预构建 .dmg，请前往 Releases 查看源码构建方式。")
        alert.setInformativeText_("\n".join(lines))

        if can_inplace:
            alert.addButtonWithTitle_("立即更新并重启")
            alert.addButtonWithTitle_("前往 Releases")
            alert.addButtonWithTitle_("稍后")
            choice = alert.runModal()
            if choice == NSAlertFirstButtonReturn:
                self._start_inplace_update(info)
            elif choice == NSAlertSecondButtonReturn:
                subprocess.Popen(["open", info.html_url or RELEASES_LATEST_URL])
        else:
            alert.addButtonWithTitle_("前往 Releases")
            alert.addButtonWithTitle_("稍后")
            if alert.runModal() == NSAlertFirstButtonReturn:
                subprocess.Popen(["open", info.html_url or RELEASES_LATEST_URL])

    def _start_inplace_update(self, info: UpdateInfo) -> None:
        if self._updating:
            return
        self._updating = True
        with self._lock:
            self._menu_dirty = True
        if self.config.enable_notifications:
            send_macos_notification(
                f"正在更新到 {info.tag_name}",
                "下载并校验安装包中…",
                "完成后将自动重启 AnyPath",
            )

        def _worker() -> None:
            try:
                prepare_and_launch_inplace_update(info)
                with self._lock:
                    self._pending_quit_for_update = True
            except Exception as exc:
                self._updating = False
                with self._lock:
                    self._menu_dirty = True
                    self._pending_update_error = str(exc)

        threading.Thread(target=_worker, name="AnyPathInplaceUpdate", daemon=True).start()

    def _show_update_error_dialog(self, message: str) -> None:
        app = NSApplication.sharedApplication()
        if app is not None:
            app.activateIgnoringOtherApps_(True)
        alert = NSAlert.alloc().init()
        alert.setAlertStyle_(NSAlertStyleWarning)
        alert.setMessageText_("自动更新未完成")
        alert.setInformativeText_(f"{message}\n\n也可以前往 GitHub Releases 手动下载最新安装包。")
        alert.addButtonWithTitle_("前往 Releases")
        alert.addButtonWithTitle_("关闭")
        if alert.runModal() == NSAlertFirstButtonReturn:
            url = (
                self._available_update.html_url
                if self._available_update is not None and self._available_update.html_url
                else RELEASES_LATEST_URL
            )
            subprocess.Popen(["open", url])

    def _on_open_vault_ui(self, _sender) -> None:
        url = f"http://{self.config.bridge_host}:{self.config.bridge_port}/"
        subprocess.Popen(["open", url])

    def _on_open_captures(self, _sender) -> None:
        CAPTURE_DIR.mkdir(parents=True, exist_ok=True)
        subprocess.Popen(["open", str(CAPTURE_DIR)])

    def _on_open_accessibility(self, _sender) -> None:
        request_accessibility_permission()
        subprocess.Popen(
            [
                "open",
                "x-apple.systempreferences:com.apple.preference.security?Privacy_Accessibility",
            ]
        )

    def _on_quit(self, _sender) -> None:
        self.hotkey_listener.stop()
        self.bridge.stop()
        rumps.quit_application()


def main() -> None:
    app = AnyPathMenuApp()
    app.run()


if __name__ == "__main__":
    main()
