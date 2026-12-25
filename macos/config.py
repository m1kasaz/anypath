"""Configuration loader and macOS shortcut parser for AnyPath."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path

CONFIG_DIR = Path.home() / ".config" / "anypath"
CONFIG_FILE = CONFIG_DIR / "config.json"

DEFAULT_HOTKEY_SPEC = "cmd+2"

# ANSI macOS virtual keycodes (independent of IME/keyboard layout)
KEY_NAME_TO_CODE: dict[str, int] = {
    "a": 0,
    "s": 1,
    "d": 2,
    "f": 3,
    "h": 4,
    "g": 5,
    "z": 6,
    "x": 7,
    "c": 8,
    "v": 9,
    "b": 11,
    "q": 12,
    "w": 13,
    "e": 14,
    "r": 15,
    "y": 16,
    "t": 17,
    "1": 18,
    "2": 19,
    "3": 20,
    "4": 21,
    "6": 22,
    "5": 23,
    "equal": 24,
    "=": 24,
    "9": 25,
    "7": 26,
    "minus": 27,
    "-": 27,
    "8": 28,
    "0": 29,
    "]": 30,
    "rightbracket": 30,
    "o": 31,
    "u": 32,
    "[": 33,
    "leftbracket": 33,
    "i": 34,
    "p": 35,
    "return": 36,
    "enter": 36,
    "l": 37,
    "j": 38,
    "'": 39,
    "quote": 39,
    "k": 40,
    ";": 41,
    "semicolon": 41,
    "\\": 42,
    "backslash": 42,
    ",": 43,
    "comma": 43,
    "/": 44,
    "slash": 44,
    "n": 45,
    "m": 46,
    ".": 47,
    "period": 47,
    "tab": 48,
    "space": 49,
    "`": 50,
    "grave": 50,
    "escape": 53,
    "esc": 53,
    "f1": 122,
    "f2": 120,
    "f3": 99,
    "f4": 118,
    "f5": 96,
    "f6": 97,
    "f7": 98,
    "f8": 100,
    "f9": 101,
    "f10": 109,
    "f11": 103,
    "f12": 111,
}

MODIFIER_ALIASES: dict[str, str] = {
    "cmd": "command",
    "command": "command",
    "meta": "command",
    "super": "command",
    "⌘": "command",
    "opt": "option",
    "option": "option",
    "alt": "option",
    "⌥": "option",
    "shift": "shift",
    "⇧": "shift",
    "ctrl": "control",
    "control": "control",
    "⌃": "control",
}

MODIFIER_ORDER = ["control", "option", "shift", "command"]
MODIFIER_SYMBOLS = {
    "control": "⌃",
    "option": "⌥",
    "shift": "⇧",
    "command": "⌘",
}
MODIFIER_CANONICAL_SHORT = {
    "control": "ctrl",
    "option": "opt",
    "shift": "shift",
    "command": "cmd",
}

# Preferred reverse lookup from macOS virtual keycode -> canonical key name
CODE_TO_KEY_NAME: dict[int, str] = {}
for _name, _code in KEY_NAME_TO_CODE.items():
    if _code not in CODE_TO_KEY_NAME:
        CODE_TO_KEY_NAME[_code] = _name


def shortcut_from_event(keycode: int, modifiers: list[str]) -> ParsedShortcut:
    """Build and validate a ParsedShortcut directly from a captured Quartz key event."""
    key_name = CODE_TO_KEY_NAME.get(keycode)
    if key_name is None:
        raise ValueError(f"暂不支持该按键 (keycode={keycode})")
    ordered = [m for m in MODIFIER_ORDER if m in set(modifiers)]
    raw_spec = "+".join([MODIFIER_CANONICAL_SHORT[m] for m in ordered] + [key_name])
    return parse_shortcut(raw_spec)


@dataclass(frozen=True)
class ParsedShortcut:
    """Validated macOS keyboard shortcut."""

    spec: str
    keycode: int
    modifiers: list[str]
    label: str
    key_name: str


def parse_shortcut(raw_spec: str) -> ParsedShortcut:
    """Parse a human-friendly shortcut like 'cmd+2', 'opt+shift+c', or '⌘2'."""
    text = raw_spec.strip()
    if not text:
        raise ValueError("快捷键不能为空，例如 cmd+2 或 opt+shift+c")

    # Expand leading Unicode macOS symbols (e.g. "⌘2" or "⌥⇧C")
    tokens: list[str] = []
    symbol_prefix = ""
    rest = text
    while rest and rest[0] in ("⌘", "⌥", "⇧", "⌃"):
        symbol_prefix += rest[0]
        rest = rest[1:].lstrip("+ ")
    for sym in symbol_prefix:
        tokens.append(sym)

    if rest:
        split_tokens = [tok for tok in re.split(r"[\s+]+", rest) if tok]
        tokens.extend(split_tokens)

    modifiers_set: set[str] = set()
    key_token: str | None = None

    for tok in tokens:
        lower = tok.lower()
        if lower in MODIFIER_ALIASES:
            modifiers_set.add(MODIFIER_ALIASES[lower])
        elif tok in MODIFIER_ALIASES:
            modifiers_set.add(MODIFIER_ALIASES[tok])
        else:
            if key_token is not None:
                raise ValueError(f"快捷键包含多个主键: '{key_token}' 和 '{tok}'")
            key_token = lower

    if key_token is None:
        raise ValueError("缺少主键，例如 cmd+2 或 opt+shift+c")

    if key_token not in KEY_NAME_TO_CODE:
        raise ValueError(
            f"不支持的按键 '{key_token}'，支持 a-z、0-9、f1-f12、space 等"
        )

    is_function_key = bool(re.fullmatch(r"f([1-9]|1[0-2])", key_token))
    if not modifiers_set and not is_function_key:
        raise ValueError("普通按键必须搭配修饰键（cmd / opt / ctrl / shift），例如 cmd+2")

    ordered_mods = [m for m in MODIFIER_ORDER if m in modifiers_set]
    keycode = KEY_NAME_TO_CODE[key_token]
    display_key = key_token.upper() if len(key_token) <= 3 else key_token.capitalize()
    label = "".join(MODIFIER_SYMBOLS[m] for m in ordered_mods) + display_key
    canonical_spec = "+".join(
        [MODIFIER_CANONICAL_SHORT[m] for m in ordered_mods] + [key_token]
    )

    return ParsedShortcut(
        spec=canonical_spec,
        keycode=keycode,
        modifiers=ordered_mods,
        label=label,
        key_name=key_token,
    )


@dataclass
class AnyPathConfig:
    """Runtime settings for AnyPath."""

    hotkey_spec: str = DEFAULT_HOTKEY_SPEC
    hotkey_keycode: int = 19  # kVK_ANSI_2
    hotkey_modifiers: list[str] = field(default_factory=lambda: ["command"])
    hotkey_label: str = "⌘2"
    bridge_host: str = "127.0.0.1"
    bridge_port: int = 17321
    max_history: int = 20
    quote_paths_with_spaces: bool = False
    enable_notifications: bool = True
    auto_check_updates: bool = True

    def apply_shortcut(self, raw_spec: str) -> ParsedShortcut:
        """Validate and apply a new shortcut specification in place."""
        parsed = parse_shortcut(raw_spec)
        self.hotkey_spec = parsed.spec
        self.hotkey_keycode = parsed.keycode
        self.hotkey_modifiers = list(parsed.modifiers)
        self.hotkey_label = parsed.label
        return parsed

    @classmethod
    def load(cls) -> "AnyPathConfig":
        if not CONFIG_FILE.exists():
            return cls()
        try:
            data = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return cls()

        defaults = cls()
        cfg = cls(
            bridge_host=str(data.get("bridge_host", defaults.bridge_host)),
            bridge_port=int(data.get("bridge_port", defaults.bridge_port)),
            max_history=int(data.get("max_history", defaults.max_history)),
            quote_paths_with_spaces=bool(
                data.get("quote_paths_with_spaces", defaults.quote_paths_with_spaces)
            ),
            enable_notifications=bool(
                data.get("enable_notifications", defaults.enable_notifications)
            ),
            auto_check_updates=bool(
                data.get("auto_check_updates", defaults.auto_check_updates)
            ),
        )

        if "hotkey_spec" in data and isinstance(data["hotkey_spec"], str):
            try:
                cfg.apply_shortcut(data["hotkey_spec"])
                return cfg
            except ValueError:
                pass

        if "hotkey_keycode" in data and "hotkey_modifiers" in data:
            cfg.hotkey_keycode = int(data["hotkey_keycode"])
            cfg.hotkey_modifiers = list(data["hotkey_modifiers"])
            cfg.hotkey_label = str(data.get("hotkey_label", defaults.hotkey_label))
            cfg.hotkey_spec = str(data.get("hotkey_spec", defaults.hotkey_spec))

        return cfg

    def save(self) -> None:
        CONFIG_DIR.mkdir(parents=True, exist_ok=True)
        payload = {
            "hotkey_spec": self.hotkey_spec,
            "hotkey_keycode": self.hotkey_keycode,
            "hotkey_modifiers": self.hotkey_modifiers,
            "hotkey_label": self.hotkey_label,
            "bridge_host": self.bridge_host,
            "bridge_port": self.bridge_port,
            "max_history": self.max_history,
            "quote_paths_with_spaces": self.quote_paths_with_spaces,
            "enable_notifications": self.enable_notifications,
            "auto_check_updates": self.auto_check_updates,
        }
        CONFIG_FILE.write_text(
            json.dumps(payload, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
