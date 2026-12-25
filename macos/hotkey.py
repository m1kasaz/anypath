"""Global macOS hotkey listener using Carbon RegisterEventHotKey + on-demand CGEventTap.

Primary global hotkey registration uses macOS HIToolbox's Carbon `RegisterEventHotKey`
API (the same WindowServer-routed mechanism used by Raycast, Alfred, and Paste). Unlike
`CGEventTap`, Carbon hotkeys are NOT blocked when macOS Secure Keyboard Input is active
(e.g. when `loginwindow` holds Secure Input after lock/wake or in password fields).

`CGEventTap` is used only on demand during interactive shortcut recording (and as an
automatic fallback if Carbon hotkey registration fails).
"""

from __future__ import annotations

import ctypes
import threading
import time
from collections.abc import Callable

import Quartz
from AppKit import NSApplication
from ApplicationServices import (
    AXIsProcessTrusted,
    AXIsProcessTrustedWithOptions,
    kAXTrustedCheckOptionPrompt,
)
from PyObjCTools import AppHelper

from .config import (
    AnyPathConfig,
    ParsedShortcut,
    shortcut_from_event,
)

SYNTHETIC_EVENT_TAG = 0x41505448  # 'APTH'
KEYCODE_ESCAPE = 53

# Carbon HIToolbox constants
_CARBON_EVENT_CLASS_KEYBOARD = int.from_bytes(b"keyb", "big")
_CARBON_EVENT_HOTKEY_PRESSED = 5
_CARBON_EVENT_PARAM_DIRECT_OBJECT = int.from_bytes(b"----", "big")
_CARBON_TYPE_EVENT_HOTKEY_ID = int.from_bytes(b"hkid", "big")
_CARBON_HOTKEY_SIGNATURE = int.from_bytes(b"APTH", "big")
_CARBON_HOTKEY_ID = 1
_CARBON_EVENT_NOT_HANDLED_ERR = -9874

CARBON_MODIFIER_MASKS = {
    "command": 1 << 8,  # cmdKey (0x0100)
    "cmd": 1 << 8,
    "shift": 1 << 9,  # shiftKey (0x0200)
    "option": 1 << 11,  # optionKey (0x0800)
    "opt": 1 << 11,
    "alt": 1 << 11,
    "control": 1 << 12,  # controlKey (0x1000)
    "ctrl": 1 << 12,
}

MODIFIER_MASKS = {
    "command": Quartz.kCGEventFlagMaskCommand,
    "cmd": Quartz.kCGEventFlagMaskCommand,
    "option": Quartz.kCGEventFlagMaskAlternate,
    "opt": Quartz.kCGEventFlagMaskAlternate,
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


class _EventTypeSpec(ctypes.Structure):
    _fields_ = [("eventClass", ctypes.c_uint32), ("eventKind", ctypes.c_uint32)]


class _EventHotKeyID(ctypes.Structure):
    _fields_ = [("signature", ctypes.c_uint32), ("id", ctypes.c_uint32)]


_EventHandlerProc = ctypes.CFUNCTYPE(
    ctypes.c_int32, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p
)

_CARBON_LIB = None


def _get_carbon():
    """Lazily load and bind macOS Carbon HIToolbox hotkey symbols."""
    global _CARBON_LIB
    if _CARBON_LIB is not None:
        return _CARBON_LIB
    try:
        lib = ctypes.CDLL("/System/Library/Frameworks/Carbon.framework/Carbon")
        lib.GetApplicationEventTarget.restype = ctypes.c_void_p
        lib.GetApplicationEventTarget.argtypes = []

        lib.InstallEventHandler.restype = ctypes.c_int32
        lib.InstallEventHandler.argtypes = [
            ctypes.c_void_p,
            _EventHandlerProc,
            ctypes.c_uint32,
            ctypes.POINTER(_EventTypeSpec),
            ctypes.c_void_p,
            ctypes.POINTER(ctypes.c_void_p),
        ]

        lib.RemoveEventHandler.restype = ctypes.c_int32
        lib.RemoveEventHandler.argtypes = [ctypes.c_void_p]

        lib.RegisterEventHotKey.restype = ctypes.c_int32
        lib.RegisterEventHotKey.argtypes = [
            ctypes.c_uint32,
            ctypes.c_uint32,
            _EventHotKeyID,
            ctypes.c_void_p,
            ctypes.c_uint32,
            ctypes.POINTER(ctypes.c_void_p),
        ]

        lib.UnregisterEventHotKey.restype = ctypes.c_int32
        lib.UnregisterEventHotKey.argtypes = [ctypes.c_void_p]

        lib.GetEventParameter.restype = ctypes.c_int32
        lib.GetEventParameter.argtypes = [
            ctypes.c_void_p,
            ctypes.c_uint32,
            ctypes.c_uint32,
            ctypes.c_void_p,
            ctypes.c_uint32,
            ctypes.c_void_p,
            ctypes.c_void_p,
        ]

        lib.IsSecureEventInputEnabled.restype = ctypes.c_bool
        lib.IsSecureEventInputEnabled.argtypes = []

        _CARBON_LIB = lib
        return lib
    except Exception:
        return None


def is_secure_input_enabled() -> bool:
    """Return True if macOS Secure Keyboard Input is currently active."""
    carbon = _get_carbon()
    if carbon is None:
        return False
    try:
        return bool(carbon.IsSecureEventInputEnabled())
    except Exception:
        return False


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


def compute_carbon_modifier_mask(modifiers: list[str]) -> int:
    mask = 0
    for mod in modifiers:
        mask |= CARBON_MODIFIER_MASKS.get(mod.lower(), 0)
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


def _run_on_main_thread(fn: Callable[[], None]) -> None:
    """Execute a HIToolbox call on the main thread when the AppKit loop is active."""
    if threading.current_thread() is threading.main_thread():
        fn()
        return
    try:
        app = NSApplication.sharedApplication()
        if app is not None and app.isRunning():
            AppHelper.callAfter(fn)
            return
    except Exception:
        pass
    fn()


class GlobalHotkeyListener:
    """Global macOS shortcut listener backed by Carbon RegisterEventHotKey.

    Falls back to Quartz CGEventTap if Carbon registration fails, and opens a
    temporary CGEventTap only while the user is actively recording a new shortcut.
    """

    def __init__(
        self,
        config: AnyPathConfig,
        on_local_trigger: Callable[[], None],
    ) -> None:
        self.config = config
        self.on_local_trigger = on_local_trigger
        self._lock = threading.Lock()
        self._target_keycode = config.hotkey_keycode
        self._target_modifiers = list(config.hotkey_modifiers)
        self._target_mask = compute_modifier_mask(config.hotkey_modifiers)
        self._target_carbon_mask = compute_carbon_modifier_mask(config.hotkey_modifiers)

        # Carbon HIToolbox state
        self._carbon_handler_ref: ctypes.c_void_p | None = None
        self._carbon_hotkey_ref: ctypes.c_void_p | None = None
        self._carbon_callback = _EventHandlerProc(self._carbon_event_callback)
        self._carbon_active = False

        # Quartz CGEventTap state (used for shortcut recording or fallback)
        self._thread: threading.Thread | None = None
        self._run_loop = None
        self._tap = None
        self._tap_running = False
        self._tap_active = False
        self._fallback_tap_mode = False

        # Shortcut recording state
        self._recording = False
        self._record_deadline = 0.0
        self._last_trigger_ts = 0.0
        self._debounce_sec = 0.30
        self._on_recorded: Callable[[ParsedShortcut], None] | None = None
        self._on_record_cancel: Callable[[str], None] | None = None
        self._on_record_invalid: Callable[[str], None] | None = None

    @property
    def is_active(self) -> bool:
        return self._carbon_active or self._tap_active

    @property
    def backend(self) -> str:
        if self._carbon_active:
            return "carbon"
        if self._tap_active:
            return "cgeventtap"
        return "none"

    @property
    def is_recording(self) -> bool:
        with self._lock:
            return self._recording

    # ------------------------------------------------------------------
    # Carbon HIToolbox backend (immune to macOS Secure Keyboard Input)
    # ------------------------------------------------------------------

    def _carbon_event_callback(self, _next_handler, event, _user_data) -> int:
        carbon = _get_carbon()
        if carbon is None or not event:
            return _CARBON_EVENT_NOT_HANDLED_ERR

        hk_id = _EventHotKeyID()
        status = carbon.GetEventParameter(
            event,
            _CARBON_EVENT_PARAM_DIRECT_OBJECT,
            _CARBON_TYPE_EVENT_HOTKEY_ID,
            None,
            ctypes.sizeof(hk_id),
            None,
            ctypes.byref(hk_id),
        )
        if status != 0:
            return _CARBON_EVENT_NOT_HANDLED_ERR
        if hk_id.signature != _CARBON_HOTKEY_SIGNATURE or hk_id.id != _CARBON_HOTKEY_ID:
            return _CARBON_EVENT_NOT_HANDLED_ERR

        now = time.monotonic()
        with self._lock:
            if self._recording:
                return 0
            if now - self._last_trigger_ts < self._debounce_sec:
                return 0
            self._last_trigger_ts = now

        threading.Thread(
            target=self.on_local_trigger,
            name="AnyPathCapture",
            daemon=True,
        ).start()
        return 0

    def _install_carbon_handler(self) -> bool:
        carbon = _get_carbon()
        if carbon is None:
            return False
        if self._carbon_handler_ref is not None and self._carbon_handler_ref.value:
            return True
        target = carbon.GetApplicationEventTarget()
        if not target:
            return False
        spec = _EventTypeSpec(
            _CARBON_EVENT_CLASS_KEYBOARD, _CARBON_EVENT_HOTKEY_PRESSED
        )
        handler_ref = ctypes.c_void_p()
        status = carbon.InstallEventHandler(
            target,
            self._carbon_callback,
            1,
            ctypes.byref(spec),
            None,
            ctypes.byref(handler_ref),
        )
        if status != 0 or not handler_ref.value:
            return False
        self._carbon_handler_ref = handler_ref
        return True

    def _unregister_carbon_hotkey(self) -> None:
        carbon = _get_carbon()
        if carbon is None:
            return
        if self._carbon_hotkey_ref is not None and self._carbon_hotkey_ref.value:
            try:
                carbon.UnregisterEventHotKey(self._carbon_hotkey_ref)
            except Exception:
                pass
            self._carbon_hotkey_ref = None

    def _register_carbon_hotkey(self, keycode: int, carbon_mask: int) -> bool:
        carbon = _get_carbon()
        if carbon is None:
            return False
        if not self._install_carbon_handler():
            return False
        self._unregister_carbon_hotkey()
        target = carbon.GetApplicationEventTarget()
        if not target:
            return False
        hk_id = _EventHotKeyID(_CARBON_HOTKEY_SIGNATURE, _CARBON_HOTKEY_ID)
        hk_ref = ctypes.c_void_p()
        status = carbon.RegisterEventHotKey(
            int(keycode),
            int(carbon_mask),
            hk_id,
            target,
            0,
            ctypes.byref(hk_ref),
        )
        if status != 0 or not hk_ref.value:
            return False
        self._carbon_hotkey_ref = hk_ref
        return True

    def _teardown_carbon(self) -> None:
        self._unregister_carbon_hotkey()
        carbon = _get_carbon()
        if (
            carbon is not None
            and self._carbon_handler_ref is not None
            and self._carbon_handler_ref.value
        ):
            try:
                carbon.RemoveEventHandler(self._carbon_handler_ref)
            except Exception:
                pass
            self._carbon_handler_ref = None
        self._carbon_active = False

    # ------------------------------------------------------------------
    # Lifecycle & Shortcut Updates
    # ------------------------------------------------------------------

    def start(self) -> bool:
        """Register the global hotkey via Carbon, falling back to CGEventTap if needed."""
        if self.is_active:
            return True

        with self._lock:
            keycode = self._target_keycode
            carbon_mask = self._target_carbon_mask

        if self._register_carbon_hotkey(keycode, carbon_mask):
            self._carbon_active = True
            self._fallback_tap_mode = False
            return True

        # Fallback: start CGEventTap (requires Accessibility)
        self._fallback_tap_mode = True
        return self._start_event_tap()

    def stop(self) -> None:
        self._stop_event_tap()
        _run_on_main_thread(self._teardown_carbon)

    def update_shortcut(self, keycode: int, modifiers: list[str]) -> None:
        """Hot-update the active shortcut cleanly across Carbon / CGEventTap backends."""
        new_mask = compute_modifier_mask(modifiers)
        new_carbon_mask = compute_carbon_modifier_mask(modifiers)
        with self._lock:
            self._target_keycode = keycode
            self._target_modifiers = list(modifiers)
            self._target_mask = new_mask
            self._target_carbon_mask = new_carbon_mask
            is_recording = self._recording

        if is_recording:
            return

        def _apply_carbon() -> None:
            if self._register_carbon_hotkey(keycode, new_carbon_mask):
                self._carbon_active = True
                if self._fallback_tap_mode:
                    self._fallback_tap_mode = False
                    self._stop_event_tap()
            elif not self._tap_active:
                self._carbon_active = False
                self._fallback_tap_mode = True
                self._start_event_tap()

        _run_on_main_thread(_apply_carbon)

    # ------------------------------------------------------------------
    # Interactive Shortcut Recording (uses temporary CGEventTap)
    # ------------------------------------------------------------------

    def start_recording(
        self,
        on_recorded: Callable[[ParsedShortcut], None],
        on_cancel: Callable[[str], None],
        on_invalid: Callable[[str], None] | None = None,
        timeout_sec: float = 15.0,
    ) -> bool:
        """Capture the next valid key combination as the new shortcut."""
        if not self.is_active:
            return False

        # Ensure a CGEventTap is running so we can intercept arbitrary key combos + Escape.
        if not self._tap_active:
            if not self._start_event_tap():
                return False

        # Temporarily suspend Carbon hotkey so pressing the current shortcut can be re-recorded.
        if self._carbon_active:
            _run_on_main_thread(self._unregister_carbon_hotkey)

        with self._lock:
            self._recording = True
            self._record_deadline = time.monotonic() + timeout_sec
            self._on_recorded = on_recorded
            self._on_record_cancel = on_cancel
            self._on_record_invalid = on_invalid
        return True

    def _restore_after_recording(self, reregister_carbon: bool) -> None:
        if not self._fallback_tap_mode:
            self._stop_event_tap()
        if reregister_carbon and self._carbon_active:
            with self._lock:
                keycode = self._target_keycode
                carbon_mask = self._target_carbon_mask
            _run_on_main_thread(
                lambda: self._register_carbon_hotkey(keycode, carbon_mask)
            )

    def cancel_recording(self, reason: str = "已取消") -> None:
        cb = None
        was_recording = False
        with self._lock:
            if self._recording:
                was_recording = True
                self._recording = False
                cb = self._on_record_cancel
                self._on_recorded = None
                self._on_record_cancel = None
                self._on_record_invalid = None
        if was_recording:
            self._restore_after_recording(reregister_carbon=True)
        if cb is not None:
            threading.Thread(target=cb, args=(reason,), daemon=True).start()

    def check_recording_timeout(self) -> None:
        timed_out = False
        with self._lock:
            if self._recording and time.monotonic() >= self._record_deadline:
                timed_out = True
        if timed_out:
            self.cancel_recording("录制超时，已保持原快捷键")

    # ------------------------------------------------------------------
    # Quartz CGEventTap (temporary recorder + fallback)
    # ------------------------------------------------------------------

    def _start_event_tap(self) -> bool:
        if self._tap_running:
            return self._tap_active

        ready = threading.Event()
        self._tap_running = True
        self._thread = threading.Thread(
            target=self._run_tap,
            args=(ready,),
            name="AnyPathHotkeyTapThread",
            daemon=True,
        )
        self._thread.start()
        ready.wait(timeout=2.0)
        return self._tap_active

    def _stop_event_tap(self) -> None:
        self._tap_running = False
        if self._tap is not None:
            try:
                Quartz.CGEventTapEnable(self._tap, False)
            except Exception:
                pass
            self._tap = None
        if self._run_loop is not None:
            try:
                Quartz.CFRunLoopStop(self._run_loop)
            except Exception:
                pass
            self._run_loop = None
        self._tap_active = False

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

            # Stop temporary recording tap; `recorded_cb` calls `update_shortcut()` to register new key.
            self._restore_after_recording(reregister_carbon=False)
            if recorded_cb is not None:
                threading.Thread(
                    target=recorded_cb,
                    args=(parsed,),
                    name="AnyPathShortcutRecorded",
                    daemon=True,
                ).start()
            return None

        # Only trigger capture from CGEventTap when running in fallback mode (Carbon unavailable).
        if not self._fallback_tap_mode:
            return event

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

    def _run_tap(self, ready: threading.Event) -> None:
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
            self._tap_active = False
            self._tap_running = False
            ready.set()
            return

        source = Quartz.CFMachPortCreateRunLoopSource(None, self._tap, 0)
        self._run_loop = Quartz.CFRunLoopGetCurrent()
        Quartz.CFRunLoopAddSource(
            self._run_loop, source, Quartz.kCFRunLoopCommonModes
        )
        Quartz.CGEventTapEnable(self._tap, True)
        self._tap_active = True
        ready.set()

        Quartz.CFRunLoopRun()
        self._tap_active = False
