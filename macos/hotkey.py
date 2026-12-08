"""Global macOS hotkey listener using Quartz CGEventTap.

AnyPath acts as the single source of truth for the user's custom shortcut (default: ⌘2),
routing every trigger uniformly to the desktop capture handler (local apps, editors,
and Chromium/Safari AppleScript JS injection).
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable

import Quartz
from ApplicationServices import (
    AXIsProcessTrusted,
    AXIsProcessTrustedWithOptions,
    kAXTrustedCheckOptionPrompt,
)

from .config import (
    AnyPathConfig,
    ParsedShortcut,
    shortcut_from_event,
)

SYNTHETIC_EVENT_TAG = 0x41505448  # 'APTH'
KEYCODE_ESCAPE = 53

MODIFIER_MASKS = {
    "command": Quartz.kCGEventFlagMaskCommand,
    "cmd": Quartz.kCGEventFlagMaskCommand,
    "option": Quartz.kCGEventFlagMaskAlternate,
    "alt": Quartz.kCGEventFlagMaskAlternate,
    "shift": Quartz.kCGEventFlagMaskShift,
    "control": Quartz.kCGEventFlagMaskControl,
    "ctrl": Quartz.kCGEventFlagMaskControl,
}

ALL_RELEVANT_MODIFIERS = (
    Quartz.kCGEventFlagMaskCommand
    | Quartz.kCGEventFlagMaskAlternate
    | Quartz.kCGEventFlagMaskShift
    | Quartz.kCGEventFlagMaskControl
)


def has_accessibility_permission() -> bool:
    """Return True if this process has macOS Accessibility trust."""
    try:
        return bool(AXIsProcessTrusted())
    except Exception:
        return False


def request_accessibility_permission() -> bool:
    """Ask macOS to prompt and register this app in Privacy -> Accessibility."""
    try:
        return bool(
            AXIsProcessTrustedWithOptions({kAXTrustedCheckOptionPrompt: True})
        )
    except Exception:
        return has_accessibility_permission()


def compute_modifier_mask(modifiers: list[str]) -> int:
    mask = 0
    for mod in modifiers:
        mask |= MODIFIER_MASKS.get(mod.lower(), 0)
    return mask


def flags_to_modifiers(flags: int) -> list[str]:
    mods: list[str] = []
    if flags & Quartz.kCGEventFlagMaskControl:
        mods.append("control")
    if flags & Quartz.kCGEventFlagMaskAlternate:
        mods.append("option")
    if flags & Quartz.kCGEventFlagMaskShift:
        mods.append("shift")
    if flags & Quartz.kCGEventFlagMaskCommand:
        mods.append("command")
    return mods


class GlobalHotkeyListener:
    """Background Quartz event tap for the shared AnyPath hotkey."""

    def __init__(
        self,
        config: AnyPathConfig,
        on_local_trigger: Callable[[], None],
    ) -> None:
        self.config = config
        self.on_local_trigger = on_local_trigger
        self._lock = threading.Lock()
        self._target_mask = compute_modifier_mask(config.hotkey_modifiers)
        self._target_keycode = config.hotkey_keycode
        self._thread: threading.Thread | None = None
        self._run_loop = None
        self._tap = None
        self._running = False
        self._active = False
        self._recording = False
        self._record_deadline = 0.0
        self._last_trigger_ts = 0.0
        self._debounce_sec = 0.30
        self._on_recorded: Callable[[ParsedShortcut], None] | None = None
        self._on_record_cancel: Callable[[str], None] | None = None
        self._on_record_invalid: Callable[[str], None] | None = None

    @property
    def is_active(self) -> bool:
        return self._active

    @property
    def is_recording(self) -> bool:
        with self._lock:
            return self._recording

    def start_recording(
        self,
        on_recorded: Callable[[ParsedShortcut], None],
        on_cancel: Callable[[str], None],
        on_invalid: Callable[[str], None] | None = None,
        timeout_sec: float = 15.0,
    ) -> bool:
        """Capture the next valid key combination as the new shortcut."""
        if not self._active:
            return False
        with self._lock:
            self._recording = True
            self._record_deadline = time.monotonic() + timeout_sec
            self._on_recorded = on_recorded
            self._on_record_cancel = on_cancel
            self._on_record_invalid = on_invalid
        return True

    def cancel_recording(self, reason: str = "已取消") -> None:
        cb = None
        with self._lock:
            if self._recording:
                self._recording = False
                cb = self._on_record_cancel
                self._on_recorded = None
                self._on_record_cancel = None
                self._on_record_invalid = None
        if cb is not None:
            threading.Thread(target=cb, args=(reason,), daemon=True).start()

    def check_recording_timeout(self) -> None:
        timed_out = False
        with self._lock:
            if self._recording and time.monotonic() >= self._record_deadline:
                timed_out = True
        if timed_out:
            self.cancel_recording("录制超时，已保持原快捷键")

    def update_shortcut(self, keycode: int, modifiers: list[str]) -> None:
        """Hot-update the active shortcut without restarting the event tap."""
        new_mask = compute_modifier_mask(modifiers)
        with self._lock:
            self._target_keycode = keycode
            self._target_mask = new_mask

    def start(self) -> bool:
        """Start the event tap on a dedicated daemon thread."""
        if self._running:
            return self._active

        ready = threading.Event()
        self._running = True
        self._thread = threading.Thread(
            target=self._run,
            args=(ready,),
            name="AnyPathHotkeyThread",
            daemon=True,
        )
        self._thread.start()
        ready.wait(timeout=2.0)
        return self._active

    def stop(self) -> None:
        self._running = False
        if self._tap is not None:
            try:
                Quartz.CGEventTapEnable(self._tap, False)
            except Exception:
                pass
        if self._run_loop is not None:
            try:
                Quartz.CFRunLoopStop(self._run_loop)
            except Exception:
                pass
        self._active = False

    def _callback(self, proxy, event_type, event, refcon):
        if event_type in (
            Quartz.kCGEventTapDisabledByTimeout,
            Quartz.kCGEventTapDisabledByUserInput,
        ):
            if self._tap is not None:
                Quartz.CGEventTapEnable(self._tap, True)
            return event

        if event_type != Quartz.kCGEventKeyDown:
            return event

        if (
            Quartz.CGEventGetIntegerValueField(
                event, Quartz.kCGEventSourceUserData
            )
            == SYNTHETIC_EVENT_TAG
        ):
            return event

        if Quartz.CGEventGetIntegerValueField(
            event, Quartz.kCGKeyboardEventAutorepeat
        ):
            return event

        with self._lock:
            recording = self._recording
            target_keycode = self._target_keycode
            target_mask = self._target_mask

        keycode = Quartz.CGEventGetIntegerValueField(
            event, Quartz.kCGKeyboardEventKeycode
        )
        flags = Quartz.CGEventGetFlags(event) & ALL_RELEVANT_MODIFIERS

        if recording:
            if keycode == KEYCODE_ESCAPE and flags == 0:
                self.cancel_recording("已取消录制")
                return None
            mods = flags_to_modifiers(flags)
            try:
                parsed = shortcut_from_event(int(keycode), mods)
            except ValueError as err:
                invalid_cb = None
                with self._lock:
                    invalid_cb = self._on_record_invalid
                if invalid_cb is not None:
                    threading.Thread(
                        target=invalid_cb,
                        args=(str(err),),
                        daemon=True,
                    ).start()
                return None

            recorded_cb = None
            with self._lock:
                self._recording = False
                recorded_cb = self._on_recorded
                self._on_recorded = None
                self._on_record_cancel = None
                self._on_record_invalid = None
            if recorded_cb is not None:
                threading.Thread(
                    target=recorded_cb,
                    args=(parsed,),
                    name="AnyPathShortcutRecorded",
                    daemon=True,
                ).start()
            return None

        if keycode != target_keycode:
            return event

        if flags != target_mask:
            return event

        now = time.monotonic()
        with self._lock:
            if now - self._last_trigger_ts < self._debounce_sec:
                return None
            self._last_trigger_ts = now

        threading.Thread(
            target=self.on_local_trigger,
            name="AnyPathCapture",
            daemon=True,
        ).start()
        return None

    def _run(self, ready: threading.Event) -> None:
        mask = Quartz.CGEventMaskBit(Quartz.kCGEventKeyDown)
        self._tap = Quartz.CGEventTapCreate(
            Quartz.kCGSessionEventTap,
            Quartz.kCGHeadInsertEventTap,
            Quartz.kCGEventTapOptionDefault,
            mask,
            self._callback,
            None,
        )
        if self._tap is None:
            self._active = False
            self._running = False
            ready.set()
            return

        source = Quartz.CFMachPortCreateRunLoopSource(None, self._tap, 0)
        self._run_loop = Quartz.CFRunLoopGetCurrent()
        Quartz.CFRunLoopAddSource(
            self._run_loop, source, Quartz.kCFRunLoopCommonModes
        )
        Quartz.CGEventTapEnable(self._tap, True)
        self._active = True
        ready.set()

        Quartz.CFRunLoopRun()
        self._active = False
