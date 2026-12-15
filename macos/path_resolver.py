"""Local file path resolution, auto-copy capture, and AX surrounding context extraction."""

from __future__ import annotations

import os
import re
import shlex
import subprocess
import threading
import time
import unicodedata
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from pathlib import Path
from urllib.parse import unquote, urlparse

import Quartz
from AppKit import (
    NSBitmapImageFileTypePNG,
    NSBitmapImageRep,
    NSPasteboard,
    NSPasteboardTypeHTML,
    NSPasteboardTypePNG,
    NSPasteboardTypeString,
    NSPasteboardTypeTIFF,
    NSPasteboardURLReadingFileURLsOnlyKey,
    NSURL,
    NSWorkspace,
)
from ApplicationServices import (
    AXUIElementCopyAttributeValue,
    AXUIElementCopyElementAtPosition,
    AXUIElementCreateApplication,
    kAXChildrenAttribute,
    kAXDescriptionAttribute,
    kAXDocumentAttribute,
    kAXFocusedUIElementAttribute,
    kAXFocusedWindowAttribute,
    kAXIdentifierAttribute,
    kAXParentAttribute,
    kAXRoleAttribute,
    kAXSelectedChildrenAttribute,
    kAXSelectedRowsAttribute,
    kAXTitleAttribute,
    kAXURLAttribute,
    kAXValueAttribute,
)

from .vault_store import CAPTURE_DIR, MEDIA_EXTS

FINDER_BUNDLE_ID = "com.apple.finder"
SYNTHETIC_EVENT_TAG = 0x41505448  # 'APTH'
KEYCODE_C = 8

MAX_CAPTURED_FILES = 200

FINDER_SELECTION_SCRIPT = """
tell application "Finder"
    set sel to selection
    if (count of sel) > 0 then
        set outLines to {}
        repeat with itemRef in sel
            set end of outLines to POSIX path of (itemRef as alias)
        end repeat
        set AppleScript's text item delimiters to linefeed
        return outLines as text
    else if (count of Finder windows) > 0 then
        return POSIX path of ((target of front Finder window) as alias)
    else
        return ""
    end if
end tell
"""

HTML_FILE_URI_RE = re.compile(r"""file://[^\s"'<>]+""", re.IGNORECASE)
HTML_QUOTED_FILE_URI_RE = re.compile(r"""["'](file://[^"'<>]+)["']""", re.IGNORECASE)
MEDIA_OPEN_EXTS = tuple(sorted(MEDIA_EXTS))
# Apps whose open media handles can be inspected when Cmd+C doesn't copy the active video
MEDIA_HANDLE_APPS: dict[str, str] = {
    "com.tencent.qq": "QQ",
    "com.tencent.xinWeChat": "WeChat",
    "com.apple.QuickTimePlayerX": "QuickTime",
    "com.colliderli.iina": "IINA",
    "org.videolan.vlc": "VLC",
}
CHAT_FILE_CARD_APPS = {"com.tencent.qq", "com.tencent.xinWeChat"}
CHAT_SIZE_RE = re.compile(
    r"(\d+(?:\.\d+)?)\s*(TB|GB|MB|KB|B|T|G|M|K)(?![a-zA-Z0-9])",
    re.IGNORECASE,
)
CHAT_UNAVAILABLE_STATUS_RE = re.compile(
    r"(?:未下载|已过期|已失效|已撤回|已清理|not\s+downloaded|expired)",
    re.IGNORECASE,
)
CHAT_CARD_NOISE_RE = re.compile(
    r"^(?:已下载|已发送|已接收|已查看|电脑端已保存|打开|在访达中显示|另存为|转发|下载|取消|sent|received|downloaded|open)$",
    re.IGNORECASE,
)
FILENAME_EXT_RE = re.compile(r"\.[a-zA-Z][a-zA-Z0-9]{0,7}$")
DUP_SUFFIX_RE = re.compile(r"(?:\s*\(\d+\)|_\d+|-\d+)$")
EXT_EQUIV_GROUPS: dict[str, str] = {
    ".jpeg": ".jpg",
    ".tiff": ".tif",
    ".html": ".htm",
}
SIZE_UNIT_POWERS: dict[str, int] = {
    "b": 0,
    "k": 1,
    "kb": 1,
    "m": 2,
    "mb": 2,
    "g": 3,
    "gb": 3,
    "t": 4,
    "tb": 4,
}
EMBEDDED_PATH_RE = re.compile(
    r"(?:/Users/|/Volumes/|/tmp/|/var/|/private/var/)[^\x00-\x1f\"'<>|*?]{3,400}"
)


@dataclass
class ResolvedResult:
    """Result of a local path capture operation."""

    paths: list[str]
    source: str
    formatted_text: str
    display_label: str = ""
    card_paths: list[str] = field(default_factory=list)
    original_paths: list[str] = field(default_factory=list)

    @property
    def summary(self) -> str:
        if self.display_label:
            return self.display_label
        if len(self.paths) == 1:
            name = os.path.basename(self.paths[0].rstrip("/")) or self.paths[0]
            return name
        return f"{len(self.paths)} 个路径"


def to_tilde_path(path: str | Path) -> str:
    """Shorten /Users/<name>/... to ~/... for clean display."""
    text = str(path)
    home = str(Path.home())
    if text == home:
        return "~"
    if text.startswith(home + "/"):
        return "~/" + text[len(home) + 1 :]
    return text


def _clean_card_slug(raw: str, max_len: int = 16, fallback: str = "item") -> str:
    """Create a clean, readable Chinese/English filename slug for captured files."""
    cleaned = re.sub(r"[\r\n\t/\\:*?\"<>|#]+", " ", str(raw or "")).strip()
    cleaned = re.sub(r"\s+", "_", cleaned)
    cleaned = cleaned.strip("._-")
    if not cleaned:
        return fallback
    return cleaned[:max_len].rstrip("._-") or fallback


def normalize_file_uri(raw: str) -> str | None:
    """Convert a file:// URI string into a clean decoded POSIX path."""
    text = raw.strip()
    if not text.startswith("file://"):
        return None
    parsed = urlparse(text)
    if parsed.scheme != "file":
        return None
    path = unquote(parsed.path)
    if parsed.fragment:
        candidate = f"{path}#{unquote(parsed.fragment)}"
        if os.path.exists(candidate):
            path = candidate
    if parsed.netloc and parsed.netloc not in ("", "localhost"):
        path = f"/{parsed.netloc}{path}"
    return path or None


def normalize_path_lines(raw_text: str) -> list[str]:
    """Normalize newline-separated paths or file:// URIs into clean POSIX paths."""
    results: list[str] = []
    for line in raw_text.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        if stripped.startswith("file://"):
            decoded = normalize_file_uri(stripped)
            if decoded:
                results.append(decoded)
        else:
            results.append(stripped)
    return results


def extract_existing_file_uris_from_html(html_text: str) -> list[str]:
    """Extract existing local file paths embedded inside clipboard HTML (WeChat/QQ/Feishu)."""
    if not html_text:
        return []
    found: list[str] = []
    seen: set[str] = set()
    raw_matches = list(HTML_QUOTED_FILE_URI_RE.findall(html_text)) + list(
        HTML_FILE_URI_RE.findall(html_text)
    )
    for match in raw_matches:
        cleaned = match.rstrip(");,")
        decoded = normalize_file_uri(cleaned)
        if decoded and decoded not in seen and os.path.exists(decoded):
            seen.add(decoded)
            found.append(decoded)
    return found


def _expand_if_tilde(text: str) -> str:
    if text.startswith("~/"):
        return str(Path.home() / text[2:])
    return text


def is_direct_path_or_url_lines(raw_text: str) -> list[str] | None:
    """If every non-empty line is already a file:// URI, existing path, or URL, return them."""
    lines = [line.strip() for line in raw_text.splitlines() if line.strip()]
    if not lines or len(lines) > 50:
        return None

    normalized: list[str] = []
    for line in lines:
        if line.startswith("file://"):
            decoded = normalize_file_uri(line)
            if not decoded:
                return None
            normalized.append(decoded)
        elif re.match(r"^https?://\S+$", line, re.IGNORECASE):
            normalized.append(line)
        elif line.startswith(("/", "~/")):
            expanded = _expand_if_tilde(line)
            if os.path.exists(expanded) or os.path.islink(expanded):
                normalized.append(expanded)
            else:
                return None
        else:
            return None
    return normalized


def format_paths(paths: list[str], quote_spaces: bool = False) -> str:
    """Format resolved paths as plain text lines suitable for pasting into AI tools."""
    cleaned: list[str] = []
    for path in paths:
        item = path.rstrip("/") if path != "/" else path
        if quote_spaces and (" " in item or any(ch in item for ch in "()[]'\"&;")):
            item = shlex.quote(item)
        cleaned.append(item)
    return "\n".join(cleaned)


def _prune_capture_dir(capture_dir: Path = CAPTURE_DIR, keep: int = MAX_CAPTURED_FILES) -> None:
    try:
        items = [
            p
            for p in capture_dir.iterdir()
            if not p.name.startswith(".") and (p.is_file() or p.is_symlink())
        ]
        items.sort(key=lambda p: p.lstat().st_mtime, reverse=True)
        for old in items[keep:]:
            try:
                old.unlink(missing_ok=True)
            except OSError:
                pass
    except OSError:
        pass


def _is_inside_dir(path: str | Path, base_dir: Path) -> bool:
    try:
        Path(os.path.abspath(str(path))).relative_to(base_dir.resolve())
        return True
    except Exception:
        return False


def _unique_capture_path(
    prefix: str,
    raw_slug: str,
    ext: str,
    capture_dir: Path = CAPTURE_DIR,
    *,
    max_len: int = 24,
    fallback: str = "item",
) -> Path:
    """Allocate a unique timestamped file path inside capture_dir."""
    capture_dir.mkdir(parents=True, exist_ok=True)
    ts = time.strftime("%Y%m%d_%H%M%S")
    safe_ext = ext.lstrip(".").lower() or "txt"
    slug = _clean_card_slug(raw_slug, max_len=max_len, fallback=fallback)
    target = capture_dir / f"{prefix}_{ts}_{slug}.{safe_ext}"
    suffix = 2
    while target.exists():
        target = capture_dir / f"{prefix}_{ts}_{slug}_{suffix}.{safe_ext}"
        suffix += 1
    return target


def save_captured_text(
    text: str,
    app_name: str = "app",
    window_title: str = "",
    surrounding_context: list[str] | None = None,
    capture_dir: Path = CAPTURE_DIR,
) -> Path:
    """Persist selected UI text (plus optional surrounding AX context) into a Markdown file."""
    target = _unique_capture_path("text", app_name, "md", capture_dir, max_len=24, fallback="text")

    header = (
        f"<!-- AnyPath Text | App: {app_name or 'Unknown'}"
        + (f" | Window: {window_title}" if window_title else "")
        + f" | Time: {time.strftime('%Y-%m-%d %H:%M:%S')} -->\n\n"
    )
    selected_body = text.rstrip()
    if surrounding_context:
        ctx_lines = "\n".join(f"- {line}" for line in surrounding_context)
        body = (
            f"## Selected\n\n{selected_body}\n\n"
            f"## Surrounding Context\n\n{ctx_lines}\n"
        )
    else:
        body = selected_body + "\n"

    target.write_text(header + body, encoding="utf-8")
    _prune_capture_dir(capture_dir)
    return target


def save_captured_image_bytes(
    image_bytes: bytes,
    ext: str = "png",
    app_name: str = "app",
    capture_dir: Path = CAPTURE_DIR,
) -> Path:
    """Persist clipboard image bytes into a readable timestamped image file."""
    target = _unique_capture_path("img", app_name, ext or "png", capture_dir, max_len=24, fallback="image")
    target.write_bytes(image_bytes)
    _prune_capture_dir(capture_dir)
    return target


def save_web_capture(
    content: str,
    label: str = "",
    capture_dir: Path = CAPTURE_DIR,
) -> Path:
    """Persist structured web element/highlight/media info into a readable timestamped file."""
    target = _unique_capture_path("web", label, "md", capture_dir, max_len=28, fallback="page")
    target.write_text(content.rstrip() + "\n", encoding="utf-8")
    _prune_capture_dir(capture_dir)
    return target


def get_frontmost_app() -> tuple[str, int]:
    """Return (bundle_id, pid) for the currently active macOS application."""
    app = NSWorkspace.sharedWorkspace().frontmostApplication()
    if app is None:
        return ("", -1)
    bundle_id = str(app.bundleIdentifier() or "")
    pid = int(app.processIdentifier())
    return (bundle_id, pid)


def get_frontmost_app_details() -> tuple[str, int, str]:
    """Return (bundle_id, pid, localized_name) for the active macOS application."""
    app = NSWorkspace.sharedWorkspace().frontmostApplication()
    if app is None:
        return ("", -1, "")
    bundle_id = str(app.bundleIdentifier() or "")
    pid = int(app.processIdentifier())
    name = str(app.localizedName() or bundle_id or "App")
    return (bundle_id, pid, name)


def simulate_cmd_c_and_wait(timeout_sec: float = 0.28) -> bool:
    """Send a clean synthetic Cmd+C to the active app and wait for pasteboard change."""
    pb = NSPasteboard.generalPasteboard()
    before_count = int(pb.changeCount())

    source = Quartz.CGEventSourceCreate(Quartz.kCGEventSourceStatePrivate)
    cmd_flag = Quartz.kCGEventFlagMaskCommand

    key_down = Quartz.CGEventCreateKeyboardEvent(source, KEYCODE_C, True)
    Quartz.CGEventSetFlags(key_down, cmd_flag)
    Quartz.CGEventSetIntegerValueField(
        key_down, Quartz.kCGEventSourceUserData, SYNTHETIC_EVENT_TAG
    )

    key_up = Quartz.CGEventCreateKeyboardEvent(source, KEYCODE_C, False)
    Quartz.CGEventSetFlags(key_up, cmd_flag)
    Quartz.CGEventSetIntegerValueField(
        key_up, Quartz.kCGEventSourceUserData, SYNTHETIC_EVENT_TAG
    )

    Quartz.CGEventPost(Quartz.kCGSessionEventTap, key_down)
    time.sleep(0.012)
    Quartz.CGEventPost(Quartz.kCGSessionEventTap, key_up)

    deadline = time.monotonic() + timeout_sec
    while time.monotonic() < deadline:
        if int(pb.changeCount()) != before_count:
            time.sleep(0.025)
            return True
        time.sleep(0.015)
    return int(pb.changeCount()) != before_count


def get_clipboard_file_paths() -> list[str]:
    """Extract real POSIX paths from file objects currently on the macOS pasteboard."""
    pb = NSPasteboard.generalPasteboard()
    urls = pb.readObjectsForClasses_options_(
        [NSURL],
        {NSPasteboardURLReadingFileURLsOnlyKey: True},
    )
    paths: list[str] = []
    if urls:
        for url in urls:
            file_url = url.filePathURL() if hasattr(url, "filePathURL") else url
            if file_url is None:
                continue
            path = file_url.path()
            if path:
                paths.append(str(path))
    if paths:
        return paths

    legacy_names = pb.propertyListForType_("NSFilenamesPboardType")
    if legacy_names:
        for item in legacy_names:
            text = str(item).strip()
            if text and os.path.exists(text):
                paths.append(text)
    return paths


def get_clipboard_html_file_paths() -> list[str]:
    """Extract existing local file paths hidden in clipboard HTML (common in WeChat/QQ)."""
    pb = NSPasteboard.generalPasteboard()
    html = pb.stringForType_(NSPasteboardTypeHTML)
    if not html:
        return []
    return extract_existing_file_uris_from_html(str(html))


def extract_existing_paths_from_blob(raw_bytes: bytes) -> list[str]:
    """Scan UTF-8 and UTF-16LE custom pasteboard payloads (e.g. Electron/NTQQ) for real local paths."""
    if not raw_bytes:
        return []
    candidates: list[str] = []
    seen: set[str] = set()
    for encoding in ("utf-8", "utf-16-le"):
        try:
            decoded = raw_bytes.decode(encoding, errors="ignore")
        except Exception:
            continue
        for match in HTML_FILE_URI_RE.findall(decoded):
            uri_path = normalize_file_uri(match.rstrip(");,"))
            if uri_path and uri_path not in seen and os.path.exists(uri_path):
                seen.add(uri_path)
                candidates.append(uri_path)
        for match in EMBEDDED_PATH_RE.findall(decoded):
            cleaned = match.rstrip(");,]}\\\r\n\t ")
            if cleaned and cleaned not in seen and os.path.exists(cleaned):
                seen.add(cleaned)
                candidates.append(cleaned)
    return candidates


def get_clipboard_custom_file_paths() -> list[str]:
    """Fallback scanner across non-standard pasteboard types (NTQQ/WeChat/Electron)."""
    pb = NSPasteboard.generalPasteboard()
    types = pb.types() or []
    found: list[str] = []
    seen: set[str] = set()
    skip = {
        NSPasteboardTypePNG,
        NSPasteboardTypeTIFF,
        "public.jpeg",
        "public.heic",
        "com.compuserve.gif",
    }
    for ptype in types:
        t_str = str(ptype)
        if t_str in skip:
            continue
        raw = pb.dataForType_(ptype)
        if raw is None or len(raw) == 0 or len(raw) > 512_000:
            continue
        for path in extract_existing_paths_from_blob(bytes(raw)):
            if path not in seen:
                seen.add(path)
                found.append(path)
    return found


def get_open_media_path_for_app(bundle_id: str) -> str | None:
    """Inspect open video/audio file handles for QQ, WeChat, or media players."""
    proc_prefix = MEDIA_HANDLE_APPS.get(bundle_id)
    if not proc_prefix:
        return None
    try:
        proc = subprocess.run(
            ["lsof", "-F", "n", "-c", proc_prefix],
            capture_output=True,
            text=True,
            timeout=2.0,
            check=False,
        )
    except Exception:
        return None

    if proc.returncode != 0 and not proc.stdout:
        return None

    candidates: list[tuple[float, str]] = []
    seen: set[str] = set()
    for line in proc.stdout.splitlines():
        if not line.startswith("n/"):
            continue
        path = line[1:].strip()
        if path in seen:
            continue
        if path.startswith(("/Applications/", "/System/", "/Library/", "/usr/")):
            continue
        if not path.lower().endswith(MEDIA_OPEN_EXTS):
            continue
        if not os.path.isfile(path):
            continue
        seen.add(path)
        try:
            st = os.stat(path)
            candidates.append((max(st.st_atime, st.st_mtime), path))
        except OSError:
            continue

    if candidates:
        candidates.sort(key=lambda item: item[0], reverse=True)
        return candidates[0][1]

    # Secondary fallback for QQ / WeChat when the video player buffers & closes the fd quickly:
    # check video cache folders for an original video accessed/modified in the last 90 seconds.
    return _find_recent_chat_video(bundle_id, max_age_sec=90.0)


def _find_recent_chat_video(bundle_id: str, max_age_sec: float = 90.0) -> str | None:
    """Find the most recently accessed/downloaded video in QQ or WeChat cache folders."""
    roots: list[Path] = []
    if bundle_id == "com.tencent.qq":
        qq_base = (
            Path.home()
            / "Library"
            / "Containers"
            / "com.tencent.qq"
            / "Data"
            / "Library"
            / "Application Support"
            / "QQ"
        )
        if qq_base.exists():
            roots.extend(qq_base.glob("nt_qq_*/nt_data/Video"))
    elif bundle_id == "com.tencent.xinWeChat":
        wx_base = (
            Path.home()
            / "Library"
            / "Containers"
            / "com.tencent.xinWeChat"
            / "Data"
            / "Library"
            / "Application Support"
            / "com.tencent.xinWeChat"
        )
        if wx_base.exists():
            roots.extend(wx_base.glob("*/*/Message/MessageTemp/*/Video"))
            roots.extend(wx_base.glob("*/*/Video"))

    if not roots:
        return None

    now = time.time()
    newest: tuple[float, str] | None = None
    for root in roots:
        if not root.is_dir():
            continue
        for dirpath, dirnames, filenames in os.walk(root):
            # Skip thumbnail directories
            dirnames[:] = [d for d in dirnames if d.lower() != "thumb"]
            for fname in filenames:
                if not fname.lower().endswith(MEDIA_OPEN_EXTS):
                    continue
                full = os.path.join(dirpath, fname)
                try:
                    st = os.stat(full)
                except OSError:
                    continue
                recent_ts = max(st.st_atime, st.st_mtime)
                if now - recent_ts <= max_age_sec:
                    if newest is None or recent_ts > newest[0]:
                        newest = (recent_ts, full)
    return newest[1] if newest else None


def _canonical_ext(filename: str) -> str:
    ext = Path(filename).suffix.lower()
    return EXT_EQUIV_GROUPS.get(ext, ext)


def _parse_size_badge(text: str) -> tuple[int, int] | None:
    """Parse a chat card size badge like '15.55 MB 已下载' into (binary_bytes, decimal_bytes)."""
    clean = " ".join(text.split()).strip()
    if not clean or len(clean) > 64:
        return None
    if FILENAME_EXT_RE.search(clean):
        return None
    match = CHAT_SIZE_RE.search(clean)
    if not match:
        return None
    # Reject prose sentences that merely mention a number + unit (only size + optional short status allowed)
    remainder = (clean[: match.start()] + " " + clean[match.end() :]).strip(" ·•|-/")
    if remainder and not CHAT_CARD_NOISE_RE.match(remainder):
        # Allow minor multi-word status tokens like "电脑端已保存 已下载"
        parts = [p for p in remainder.split() if p]
        if not all(CHAT_CARD_NOISE_RE.match(p) for p in parts):
            return None
    try:
        value = float(match.group(1))
    except ValueError:
        return None
    power = SIZE_UNIT_POWERS.get(match.group(2).lower())
    if power is None:
        return None
    return (int(round(value * (1024**power))), int(round(value * (1000**power))))


def parse_chat_file_card_texts(
    texts: list[str],
) -> tuple[list[str], int | None, int | None] | None:
    """Extract (candidate_filenames, binary_bytes, decimal_bytes) from a QQ/WeChat file card."""
    cleaned = [" ".join(str(t).split()).strip() for t in texts if str(t).strip()]
    if not cleaned:
        return None

    size_pair: tuple[int, int] | None = None
    name_parts: list[str] = []
    for item in cleaned:
        if CHAT_UNAVAILABLE_STATUS_RE.search(item):
            return None
        parsed_size = _parse_size_badge(item)
        if parsed_size is not None:
            if size_pair is None:
                size_pair = parsed_size
            continue
        if CHAT_CARD_NOISE_RE.match(item):
            continue
        if any(pat.match(item) for pat in META_PATTERNS):
            continue
        name_parts.append(item)

    if size_pair is None or not name_parts:
        return None

    candidates: list[str] = []
    seen: set[str] = set()

    def _add_candidate(raw: str) -> None:
        val = raw.strip()
        if not val or val in seen or len(val) < 3 or len(val) > 255 or "\n" in val:
            return
        if not FILENAME_EXT_RE.search(val):
            return
        if not Path(val).stem.strip(".… "):
            return
        seen.add(val)
        candidates.append(val)

    # Prefer full joined name first (handles NTQQ middle-ellipsis splits like
    # ['Screenshot_2026-12-08-20-01-56-695_com.taobao.i', 'dl.jpg']),
    # then fallback to standalone filename tokens (handles sender-name + filename in WeChat).
    if len(name_parts) >= 2:
        for i in range(len(name_parts) - 1, 0, -1):
            tail = name_parts[i]
            if re.search(r"\.[a-zA-Z][a-zA-Z0-9]{1,7}$", tail):
                _add_candidate("".join(name_parts[: i + 1]))
                _add_candidate(name_parts[i - 1] + tail)
                if len(Path(tail).stem.strip(".… ")) >= 3:
                    _add_candidate(tail)
    for part in reversed(name_parts):
        if re.search(r"\.[a-zA-Z][a-zA-Z0-9]{1,7}$", part):
            if not candidates or len(Path(part).stem.strip(".… ")) >= 3:
                _add_candidate(part)
    # Also allow 1-char extensions (e.g. main.c, util.h) when standalone
    if not candidates:
        for part in reversed(name_parts):
            _add_candidate(part)
        if len(name_parts) >= 2:
            _add_candidate("".join(name_parts))

    if not candidates:
        return None
    return (candidates, size_pair[0], size_pair[1])


def _size_matches(
    actual_bytes: int,
    binary_bytes: int | None,
    decimal_bytes: int | None,
) -> bool:
    for target in (binary_bytes, decimal_bytes):
        if target is None:
            continue
        tol = max(2048, int(target * 0.03))
        if abs(actual_bytes - target) <= tol:
            return True
    return False


def _score_chat_filename(
    candidate_name: str,
    target_name: str,
    *,
    size_ok: bool,
) -> int:
    """Score how closely a disk filename matches a chat file card title (0 = reject)."""
    cand_norm = unicodedata.normalize("NFC", candidate_name).strip().lower()
    targ_norm = unicodedata.normalize("NFC", target_name).strip().lower()
    if _canonical_ext(cand_norm) != _canonical_ext(targ_norm):
        return 0
    if cand_norm == targ_norm:
        return 100

    cand_stem = Path(cand_norm).stem
    targ_stem = Path(targ_norm).stem
    if DUP_SUFFIX_RE.sub("", cand_stem) == targ_stem:
        return 92

    # Middle-truncated ellipsis names like "Screenshot...dl.jpg" or "report…final.pdf"
    ellipsis_sep = "..." if "..." in targ_norm else ("…" if "…" in targ_norm else "")
    if ellipsis_sep:
        prefix, _, suffix = targ_norm.partition(ellipsis_sep)
        prefix = prefix.strip()
        suffix = suffix.strip()
        if cand_norm.startswith(prefix) and cand_norm.endswith(suffix):
            if len(prefix) + len(suffix) >= 5 and (size_ok or len(prefix) >= 6):
                return 88

    # High stem similarity (handles minor truncation/normalization differences when size matches)
    if size_ok and cand_stem and targ_stem:
        ratio = SequenceMatcher(None, cand_stem, targ_stem).ratio()
        common_prefix = len(os.path.commonprefix([cand_stem, targ_stem]))
        if ratio >= 0.85 or (
            len(targ_stem) >= 12 and common_prefix >= min(16, int(len(targ_stem) * 0.7))
        ):
            return 78

    return 0


def _chat_file_search_roots(bundle_id: str) -> list[tuple[Path, int]]:
    """Return (directory, max_walk_depth) roots where QQ/WeChat store downloaded files."""
    home = Path.home()
    roots: list[tuple[Path, int]] = []
    if bundle_id == "com.tencent.qq":
        roots.append((home / "Downloads", 2))
        roots.append((home / "Library" / "Containers" / "com.tencent.qq" / "Data" / "Downloads", 2))
        qq_base = (
            home
            / "Library"
            / "Containers"
            / "com.tencent.qq"
            / "Data"
            / "Library"
            / "Application Support"
            / "QQ"
        )
        if qq_base.exists():
            for p in qq_base.glob("nt_qq_*/nt_data/File"):
                roots.append((p, 3))
            for p in qq_base.glob("nt_qq_*/nt_data/Pic"):
                roots.append((p, 3))
    elif bundle_id == "com.tencent.xinWeChat":
        wx_docs = (
            home
            / "Library"
            / "Containers"
            / "com.tencent.xinWeChat"
            / "Data"
            / "Documents"
            / "xwechat_files"
        )
        if wx_docs.exists():
            for p in wx_docs.glob("*/msg/file"):
                roots.append((p, 2))
        wx_legacy = (
            home
            / "Library"
            / "Containers"
            / "com.tencent.xinWeChat"
            / "Data"
            / "Library"
            / "Application Support"
            / "com.tencent.xinWeChat"
        )
        if wx_legacy.exists():
            for p in wx_legacy.glob("*/*/Message/MessageTemp/*/File"):
                roots.append((p, 2))
        roots.append((home / "Downloads", 2))
    return roots


def find_chat_downloaded_file(
    bundle_id: str,
    filename: str,
    binary_bytes: int | None = None,
    decimal_bytes: int | None = None,
    search_roots: list[tuple[Path, int]] | None = None,
    timeout_sec: float = 0.35,
) -> str | None:
    """Locate the real local file on disk corresponding to a QQ/WeChat downloaded file card."""
    target_ext = _canonical_ext(filename)
    if not target_ext:
        return None
    roots = search_roots if search_roots is not None else _chat_file_search_roots(bundle_id)
    if not roots:
        return None

    deadline = time.monotonic() + timeout_sec
    best: tuple[int, int, float, str] | None = None  # (size_ok, score, mtime, path)
    skip_dirs = {"thumb", "thumbtemp", ".git", "node_modules"}

    for root, max_depth in roots:
        if time.monotonic() >= deadline:
            break
        if not root.is_dir():
            continue
        root_str = str(root)
        root_depth = root_str.rstrip(os.sep).count(os.sep)
        for dirpath, dirnames, filenames in os.walk(root_str):
            if time.monotonic() >= deadline:
                break
            cur_depth = dirpath.rstrip(os.sep).count(os.sep) - root_depth
            if cur_depth >= max_depth:
                dirnames[:] = []
            else:
                dirnames[:] = [
                    d for d in dirnames if not d.startswith(".") and d.lower() not in skip_dirs
                ]
            for fname in filenames:
                if fname.startswith("."):
                    continue
                if _canonical_ext(fname) != target_ext:
                    continue
                full = os.path.join(dirpath, fname)
                try:
                    st = os.stat(full)
                except OSError:
                    continue
                has_size = binary_bytes is not None or decimal_bytes is not None
                size_ok = _size_matches(st.st_size, binary_bytes, decimal_bytes) if has_size else False
                score = _score_chat_filename(fname, filename, size_ok=size_ok)
                if score <= 0:
                    continue
                if has_size and not size_ok and score < 88:
                    continue
                rank = (1 if size_ok else 0, score, st.st_mtime, full)
                if best is None or rank[:3] > best[:3]:
                    best = rank
    return best[3] if best else None


def _collect_small_card_texts(
    root_el,
    max_nodes: int = 40,
    max_texts: int = 16,
) -> list[str]:
    """Collect ordered text labels inside a compact AX container (file card)."""
    texts: list[str] = []
    stack = [root_el]
    visited = 0
    while stack and visited < max_nodes and len(texts) < max_texts:
        node = stack.pop()
        visited += 1
        for attr in (kAXValueAttribute, kAXTitleAttribute, kAXDescriptionAttribute):
            err, val = AXUIElementCopyAttributeValue(node, attr, None)
            if err == 0 and isinstance(val, str):
                stripped = val.strip()
                if stripped:
                    texts.append(stripped)
                    break
        ec, children = AXUIElementCopyAttributeValue(node, kAXChildrenAttribute, None)
        if ec == 0 and children:
            for ch in reversed(children[:20]):
                stack.append(ch)
    return texts


def get_hovered_chat_file_path(bundle_id: str, pid: int) -> str | None:
    """Resolve a downloaded file card under the cursor in QQ / WeChat to its real disk path."""
    if bundle_id not in CHAT_FILE_CARD_APPS or pid <= 0:
        return None
    try:
        ev = Quartz.CGEventCreate(None)
        if ev is None:
            return None
        pt = Quartz.CGEventGetLocation(ev)
        app_ref = AXUIElementCreateApplication(pid)
        err, hit_el = AXUIElementCopyElementAtPosition(
            app_ref, float(pt.x), float(pt.y), None
        )
        if err != 0 or hit_el is None:
            return None

        cur = hit_el
        for _ in range(5):
            if cur is None:
                break
            texts = _collect_small_card_texts(cur, max_nodes=40, max_texts=16)
            if len(texts) >= 16:
                break
            parsed = parse_chat_file_card_texts(texts)
            if parsed is not None:
                cand_names, bin_bytes, dec_bytes = parsed
                for fname in cand_names:
                    found = find_chat_downloaded_file(
                        bundle_id,
                        fname,
                        binary_bytes=bin_bytes,
                        decimal_bytes=dec_bytes,
                    )
                    if found:
                        return found
                return None
            ep, parent = AXUIElementCopyAttributeValue(cur, kAXParentAttribute, None)
            if ep != 0 or parent is None:
                break
            cur = parent
    except Exception:
        return None
    return None


def _is_anypath_capture_path(path: str) -> bool:
    expanded = _expand_if_tilde(path)
    return _is_inside_dir(expanded, CAPTURE_DIR)


def _clipboard_only_holds_anypath_output() -> bool:
    """Return True if the pasteboard currently only holds AnyPath's own capture artifact."""
    files = get_clipboard_file_paths()
    if files:
        return all(_is_anypath_capture_path(p) for p in files)
    plain = get_clipboard_plain_text().strip()
    if plain:
        lines = [ln.strip() for ln in plain.splitlines() if ln.strip()]
        if lines and all(
            ln.startswith(("~/", "/")) and _is_anypath_capture_path(ln)
            for ln in lines
        ):
            return True
    return False


def get_clipboard_image_payload() -> tuple[bytes, str] | None:
    """Read image binary data from macOS pasteboard and convert TIFF to clean PNG."""
    pb = NSPasteboard.generalPasteboard()

    png_data = pb.dataForType_(NSPasteboardTypePNG)
    if png_data is not None and len(png_data) > 0:
        return (bytes(png_data), "png")

    for ptype, ext in (
        ("public.jpeg", "jpg"),
        ("com.compuserve.gif", "gif"),
        ("org.webmproject.webp", "webp"),
        ("public.heic", "heic"),
    ):
        raw = pb.dataForType_(ptype)
        if raw is not None and len(raw) > 0:
            return (bytes(raw), ext)

    tiff_data = pb.dataForType_(NSPasteboardTypeTIFF)
    if tiff_data is not None and len(tiff_data) > 0:
        rep = NSBitmapImageRep.imageRepWithData_(tiff_data)
        if rep is not None:
            converted = rep.representationUsingType_properties_(
                NSBitmapImageFileTypePNG, None
            )
            if converted is not None and len(converted) > 0:
                return (bytes(converted), "png")
        return (bytes(tiff_data), "tiff")

    return None


def get_clipboard_plain_text() -> str:
    pb = NSPasteboard.generalPasteboard()
    text = pb.stringForType_(NSPasteboardTypeString)
    return str(text) if text else ""


def set_clipboard_plain_text(text: str) -> None:
    """Overwrite macOS pasteboard with pure plain text (strips file attachments)."""
    pb = NSPasteboard.generalPasteboard()
    pb.clearContents()
    pb.setString_forType_(text, NSPasteboardTypeString)


def get_finder_selected_paths() -> list[str]:
    """Read selected file/folder POSIX paths from Finder via AppleScript."""
    try:
        proc = subprocess.run(
            ["osascript", "-e", FINDER_SELECTION_SCRIPT],
            capture_output=True,
            text=True,
            timeout=3,
            check=False,
        )
    except (subprocess.TimeoutExpired, OSError):
        return []
    if proc.returncode != 0:
        return []
    return normalize_path_lines(proc.stdout)


def get_active_window_attrs(pid: int) -> tuple[str | None, str]:
    """Return (AXDocument path, AXTitle) from the focused window of the active app."""
    if pid <= 0:
        return (None, "")
    doc_path: str | None = None
    title = ""
    try:
        app_ref = AXUIElementCreateApplication(pid)
        err, window_ref = AXUIElementCopyAttributeValue(
            app_ref, kAXFocusedWindowAttribute, None
        )
        if err != 0 or window_ref is None:
            return (None, "")

        err_t, title_val = AXUIElementCopyAttributeValue(
            window_ref, kAXTitleAttribute, None
        )
        if err_t == 0 and title_val:
            title = str(title_val)

        err_d, doc_value = AXUIElementCopyAttributeValue(
            window_ref, kAXDocumentAttribute, None
        )
        if err_d == 0 and doc_value:
            doc_str = str(doc_value)
            if doc_str.startswith("file://"):
                doc_path = normalize_file_uri(doc_str)
            elif doc_str.startswith("/"):
                doc_path = doc_str
    except Exception:
        return (None, "")
    return (doc_path, title)


def get_active_window_document_path(pid: int) -> str | None:
    doc_path, _ = get_active_window_attrs(pid)
    return doc_path


FILE_DIALOG_IDENTIFIERS = {"open-panel", "save-panel"}


def resolve_ax_url_to_path(raw_url: object) -> str | None:
    """Resolve an AXURL (including macOS file:///.file/id=... NSURLs) to an existing POSIX path."""
    if raw_url is None:
        return None
    path: str | None = None
    if hasattr(raw_url, "filePathURL"):
        try:
            fp = raw_url.filePathURL()
            if fp is not None and fp.path():
                path = str(fp.path())
        except Exception:
            path = None
    if not path:
        text = str(raw_url).strip()
        if text.startswith("file:///.file/"):
            try:
                ns_url = NSURL.URLWithString_(text)
                fp = ns_url.filePathURL() if ns_url is not None else None
                if fp is not None and fp.path():
                    path = str(fp.path())
            except Exception:
                path = None
        elif text.startswith("file://"):
            path = normalize_file_uri(text)
    if path and os.path.exists(path):
        return path
    return None


def _get_active_file_dialog_window(pid: int):
    """Return the focused AXSheet/AXDialog if a macOS Open/Save file panel is active."""
    if pid <= 0:
        return None
    try:
        app_ref = AXUIElementCreateApplication(pid)
        err, win = AXUIElementCopyAttributeValue(app_ref, kAXFocusedWindowAttribute, None)
        if err != 0 or win is None:
            return None
        _, role = AXUIElementCopyAttributeValue(win, kAXRoleAttribute, None)
        _, ident = AXUIElementCopyAttributeValue(win, kAXIdentifierAttribute, None)
        ident_str = str(ident or "").lower()
        if ident_str in FILE_DIALOG_IDENTIFIERS:
            return win
        if str(role or "") in ("AXSheet", "AXDialog"):
            # Confirm sheet/dialog contains a file browser or standard Open/Save panel marker
            stack = [win]
            visited = 0
            while stack and visited < 80:
                node = stack.pop()
                visited += 1
                _, nid = AXUIElementCopyAttributeValue(node, kAXIdentifierAttribute, None)
                if str(nid or "").lower() in ("open-panel", "save-panel", "columnview", "where popup"):
                    return win
                _, nr = AXUIElementCopyAttributeValue(node, kAXRoleAttribute, None)
                if str(nr or "") == "AXBrowser":
                    return win
                ec, ch = AXUIElementCopyAttributeValue(node, kAXChildrenAttribute, None)
                if ec == 0 and ch:
                    for c in reversed(ch[:25]):
                        stack.append(c)
    except Exception:
        return None
    return None


def is_file_dialog_active(pid: int) -> bool:
    """Return True when the frontmost app has an active macOS Open/Save file panel."""
    return _get_active_file_dialog_window(pid) is not None


def _extract_ax_urls_from_element(el, max_depth: int = 3) -> list[str]:
    """Collect resolved existing POSIX paths from an AX item or its immediate children."""
    found: list[str] = []
    seen: set[str] = set()
    stack = [(el, 0)]
    while stack:
        node, depth = stack.pop()
        eu, raw_url = AXUIElementCopyAttributeValue(node, kAXURLAttribute, None)
        if eu == 0 and raw_url is not None:
            resolved = resolve_ax_url_to_path(raw_url)
            if resolved and resolved not in seen:
                seen.add(resolved)
                found.append(resolved)
                continue
        if depth < max_depth:
            ec, children = AXUIElementCopyAttributeValue(node, kAXChildrenAttribute, None)
            if ec == 0 and children:
                for ch in reversed(children[:12]):
                    stack.append((ch, depth + 1))
    return found


def _extract_selected_paths_from_container(container) -> list[str]:
    """Extract resolved file paths from AXSelectedChildren or AXSelectedRows of a view."""
    paths: list[str] = []
    seen: set[str] = set()
    for attr in (kAXSelectedChildrenAttribute, kAXSelectedRowsAttribute):
        err, items = AXUIElementCopyAttributeValue(container, attr, None)
        if err != 0 or not items:
            continue
        for item in items[:50]:
            for p in _extract_ax_urls_from_element(item, max_depth=3):
                if p not in seen:
                    seen.add(p)
                    paths.append(p)
        if paths:
            return paths
    return paths


def get_file_dialog_selected_paths(pid: int) -> list[str]:
    """Read selected file/folder POSIX paths from an active macOS NSOpenPanel / NSSavePanel."""
    dialog = _get_active_file_dialog_window(pid)
    if dialog is None:
        return []

    try:
        app_ref = AXUIElementCreateApplication(pid)
        # 1. Fastest & most accurate: inspect the currently focused list/outline/table in the dialog.
        ef, focused = AXUIElementCopyAttributeValue(app_ref, kAXFocusedUIElementAttribute, None)
        if ef == 0 and focused is not None:
            direct = _extract_selected_paths_from_container(focused)
            if direct:
                return direct
            # Check if focus itself is on a file row/cell/text field with AXURL
            focused_urls = _extract_ax_urls_from_element(focused, max_depth=2)
            if focused_urls:
                return focused_urls

        # 2. Fallback: walk the dialog to inspect AXBrowser columns (rightmost selected column wins)
        # or list/icon views (skipping sidebar outlines whose rows have no AXURL).
        browsers: list[object] = []
        fallback_views: list[object] = []
        stack = [dialog]
        visited = 0
        while stack and visited < 300:
            node = stack.pop()
            visited += 1
            _, role = AXUIElementCopyAttributeValue(node, kAXRoleAttribute, None)
            r_str = str(role or "")
            if r_str == "AXBrowser":
                browsers.append(node)
            elif r_str in ("AXList", "AXOutline", "AXTable"):
                fallback_views.append(node)
            ec, children = AXUIElementCopyAttributeValue(node, kAXChildrenAttribute, None)
            if ec == 0 and children:
                for ch in reversed(children[:40]):
                    stack.append(ch)

        # In Column View (AXBrowser), columns go left-to-right; the rightmost column with a selection
        # is the actual deepest selected file or folder.
        for browser in browsers:
            ec, cols = AXUIElementCopyAttributeValue(browser, "AXColumns", None)
            if ec != 0 or not cols:
                continue
            for col in reversed(cols):
                col_stack = [col]
                col_visited = 0
                while col_stack and col_visited < 40:
                    cn = col_stack.pop()
                    col_visited += 1
                    col_paths = _extract_selected_paths_from_container(cn)
                    if col_paths:
                        return col_paths
                    ecc, cch = AXUIElementCopyAttributeValue(cn, kAXChildrenAttribute, None)
                    if ecc == 0 and cch:
                        for c in reversed(cch[:20]):
                            col_stack.append(c)

        # List / Icon view fallback
        for view in reversed(fallback_views):
            view_paths = _extract_selected_paths_from_container(view)
            if view_paths:
                return view_paths
    except Exception:
        return []
    return []


def find_line_range_in_file(file_path: str, snippet: str, max_file_bytes: int = 2 * 1024 * 1024) -> tuple[int, int] | None:
    """Locate a selected code/text snippet inside a local UTF-8 file and return 1-based (start, end) lines."""
    if not file_path or not snippet or not os.path.isfile(file_path):
        return None
    try:
        if os.path.getsize(file_path) > max_file_bytes:
            return None
        content = Path(file_path).read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return None

    # Normalize CRLF to LF for reliable matching
    content_lf = content.replace("\r\n", "\n")
    needle = snippet.replace("\r\n", "\n").strip("\n")
    if not needle.strip():
        return None

    pos = content_lf.find(needle)
    if pos == -1:
        # Retry with leading/trailing horizontal whitespace stripped on single-line selections
        stripped = needle.strip()
        if len(stripped) >= 4:
            pos = content_lf.find(stripped)
            needle = stripped
    if pos == -1:
        return None

    start_line = content_lf.count("\n", 0, pos) + 1
    end_line = start_line + needle.count("\n")
    return (start_line, end_line)


def format_file_with_lines(file_path: str, line_range: tuple[int, int] | None) -> str:
    if not line_range:
        return file_path
    start, end = line_range
    if start == end:
        return f"{file_path}#L{start}"
    return f"{file_path}#L{start}-L{end}"


AX_SKIP_ROLES = {
    "AXButton",
    "AXPopUpButton",
    "AXMenuButton",
    "AXCheckBox",
    "AXRadioButton",
    "AXMenuItem",
    "AXMenuBar",
    "AXMenu",
    "AXToolbar",
    "AXTabGroup",
    "AXScrollBar",
    "AXImage",
    "AXSplitter",
    "AXListMarker",
}

AX_BLOCK_ROLES = {
    "AXList",
    "AXCell",
    "AXRow",
    "AXHeading",
    "AXArticle",
    "AXRegion",
    "AXScrollArea",
    "AXWebArea",
    "AXOutline",
    "AXGroup",
}

META_PATTERNS = (
    re.compile(r"^\d{4}[/-]\d{1,2}[/-]\d{1,2}(?:\s+\d{1,2}:\d{2}(?::\d{2})?)?$"),
    re.compile(r"^\d{1,2}[/-]\d{1,2}\s+\d{1,2}:\d{2}(?::\d{2})?$"),
    re.compile(r"^\d{1,2}:\d{2}(?::\d{2})?$"),
    re.compile(r"^(?:just now|\d+\s*[smhdw]\s+ago|yesterday|today|刚刚|\d+分钟前|\d+小时前)$", re.IGNORECASE),
    re.compile(r"^(?:You said|Agent said|Thought for .+|Thinking.*)$", re.IGNORECASE),
)

FILE_PATTERNS = (
    re.compile(
        r"^[^\n]{1,120}\.(?:mp4|mov|mkv|avi|webm|mp3|wav|m4a|flac|png|jpe?g|gif|webp|pdf|md|txt|py|js|ts|json|zip|dmg|docx?|xlsx?|pptx?)$",
        re.IGNORECASE,
    ),
    re.compile(r"^\d+(?:\.\d+)?\s*(?:B|KB|MB|GB|TB)(?:\s*(?:已发送|已接收|已下载|sent|received))?$", re.IGNORECASE),
    re.compile(r"^\d+\s+files?\s+changed$", re.IGNORECASE),
)

UI_NOISE_PATTERNS = (
    re.compile(r"^Message input$", re.IGNORECASE),
    re.compile(r"^Ask anything,?\s*@.*$", re.IGNORECASE),
    re.compile(r"^(?:Search|搜索)[….]*$", re.IGNORECASE),
)


@dataclass
class AxTextItem:
    """Text extracted from an AXUIElement along with its native role and parent block ID."""

    text: str
    role: str = "AXStaticText"
    block_id: int = 0


def classify_ax_tag(text: str, role: str = "AXStaticText") -> str:
    """Classify a collected UI text node into Heading / Meta / Link / File / Text."""
    clean = text.strip()
    if role == "AXHeading":
        return "Heading"
    if role == "AXLink" or re.match(r"^https?://\S+$", clean, re.IGNORECASE):
        return "Link"
    for pat in META_PATTERNS:
        if pat.match(clean):
            return "Meta"
    for pat in FILE_PATTERNS:
        if pat.match(clean):
            return "File"
    return "Text"


def _is_ui_noise(text: str, role: str, sel_clean: str) -> bool:
    clean = text.strip()
    if not clean:
        return True
    if clean in sel_clean or (len(sel_clean) >= 4 and sel_clean in clean):
        return False
    for pat in UI_NOISE_PATTERNS:
        if pat.match(clean):
            return True
    # Pure tiny numeric badges like diff counts ("35", "10") next to "2 files changed"
    if len(clean) <= 4 and clean.isdigit():
        return True
    return False


def _join_text_pieces(left: str, right: str) -> str:
    if not left:
        return right
    if not right:
        return left
    if ord(left[-1]) > 127 and ord(right[0]) > 127:
        return left + right
    if right[0] in ("。", "，", "、", "：", "；", "！", "？", "）", ")", "]", "”", ".", ",", ":", ";", "!", "?"):
        return left + right
    if left[-1] in ("（", "(", "[", "“", "/"):
        return left + right
    return left + " " + right


def _group_tagged_items(
    items: list[AxTextItem],
    max_line_len: int = 380,
) -> list[tuple[str, str]]:
    """Merge inline items sharing a block (or adjacent Meta/File pairs) into (tag, text) rows."""
    rows: list[tuple[str, str, int]] = []  # (tag, text, block_id)
    for item in items:
        tag = classify_ax_tag(item.text, item.role)
        piece = item.text.strip()
        if not piece:
            continue

        if rows:
            prev_tag, prev_text, prev_block = rows[-1]
            same_block = item.block_id == prev_block and item.block_id != 0

            # Merge inline fragments inside the same block (e.g. Text + bold/code/Link inside one <p>)
            if (
                same_block
                and prev_tag in ("Text", "Heading", "Link")
                and tag in ("Text", "Link")
                and len(prev_text) + len(piece) + 1 <= max_line_len
            ):
                rows[-1] = (prev_tag, _join_text_pieces(prev_text, piece), prev_block)
                continue

            # Combine adjacent Meta chips (e.g. "3m ago" + "You said") cleanly with " · "
            if prev_tag == "Meta" and tag == "Meta" and len(prev_text) + len(piece) <= 80:
                rows[-1] = ("Meta", f"{prev_text} · {piece}", item.block_id)
                continue

            # Combine filename + size/status (e.g. "秋招：心态.mp4" + "87.94 MB 已发送")
            if prev_tag == "File" and tag == "File" and len(prev_text) + len(piece) <= 140:
                rows[-1] = ("File", f"{prev_text} · {piece}", item.block_id)
                continue

            # Merge split filename fragments in chat bubbles (e.g. "秋招：" + "心态.mp4")
            if (
                tag == "File"
                and prev_tag == "Text"
                and len(prev_text) <= 24
                and not prev_text.endswith(("。", "！", "？", "!", "?"))
                and not re.match(r"^\d+(?:\.\d+)?\s*(?:B|KB|MB|GB|TB)", piece, re.IGNORECASE)
            ):
                rows[-1] = ("File", _join_text_pieces(prev_text, piece), item.block_id)
                continue

        rows.append((tag, piece, item.block_id))

    return [(tag, text) for tag, text, _ in rows]


def slice_surrounding_context(
    ordered_texts: list[AxTextItem] | list[str],
    selected_text: str,
    before_chars: int = 600,
    after_chars: int = 600,
    max_side_nodes: int = 40,
    max_total_chars: int = 3200,
) -> list[str]:
    """Deduplicate collected AX items and return tagged surrounding context lines."""
    sel_clean = " ".join(selected_text.split()).strip()
    sel_compact = re.sub(r"\s+", "", sel_clean)

    deduped: list[AxTextItem] = []
    synthetic_block = 100_000

    # Expand multi-line big AXTextArea blocks (Warp, Terminal, TextEdit, Notes) into line items
    # BEFORE length truncation so tail lines are never lost.
    expanded_items: list[AxTextItem] = []
    for idx, raw in enumerate(ordered_texts):
        if isinstance(raw, AxTextItem):
            item_text, item_role, item_block = raw.text, raw.role, raw.block_id
        else:
            item_text, item_role, item_block = str(raw), "AXStaticText", idx + 1

        if "\n" in item_text and (item_role == "AXTextArea" or len(item_text) > 180):
            for subline in item_text.splitlines():
                sub = subline.strip()
                if len(sub) >= 2:
                    synthetic_block += 1
                    expanded_items.append(AxTextItem(sub, "AXStaticText", synthetic_block))
        else:
            expanded_items.append(AxTextItem(item_text, item_role, item_block))

    for item in expanded_items:
        clean = " ".join(item.text.split()).strip()
        if len(clean) < 2:
            continue
        if _is_ui_noise(clean, item.role, sel_clean):
            continue
        if len(clean) > 2000:
            clean = clean[:1997] + "..."

        if deduped:
            prev = deduped[-1]
            if clean == prev.text or clean in prev.text:
                continue
            if prev.text in clean and len(clean) - len(prev.text) <= 40:
                deduped[-1] = AxTextItem(clean, item.role, item.block_id)
                continue
        deduped.append(AxTextItem(clean, item.role, item.block_id))

    if len(deduped) <= 1:
        return []

    chunk_anchors = [
        c.strip()
        for c in re.split(r"[\s→>|:：,，。;；]+", sel_clean)
        if len(c.strip()) >= 4
    ]
    chunk_anchors.sort(key=len, reverse=True)
    anchors = [
        a
        for a in (
            sel_clean[:40],
            sel_clean[:16],
            sel_clean[-16:],
            *chunk_anchors[:2],
        )
        if len(a) >= 4
    ]

    hit_start = -1
    hit_end = -1
    compact_lines = [re.sub(r"\s+", "", item.text) for item in deduped]

    # Pass 1: match selection across 1..14 adjacent nodes
    if len(sel_compact) >= 4:
        full_anchor = sel_compact[:120]
        for i in range(len(compact_lines) - 1, -1, -1):
            acc = ""
            max_j = min(len(compact_lines), i + 14)
            for j in range(i, max_j):
                acc += compact_lines[j]
                if full_anchor in acc:
                    hit_start = i
                    hit_end = j
                    break
                if len(acc) > len(full_anchor) + 240:
                    break
            if hit_start != -1:
                break

    # Pass 2: fallback single-node anchor match
    if hit_start == -1:
        for anchor in anchors:
            for i in range(len(deduped) - 1, -1, -1):
                line = deduped[i].text
                if anchor in line or (len(line) >= 6 and line in sel_clean):
                    hit_start = i
                    hit_end = i
                    break
            if hit_start != -1:
                break

    # Strict rule: if we couldn't locate selected_text in the AX tree, NEVER attach unrelated text.
    if hit_start == -1:
        return []

    # Expand hit_start / hit_end to include any sibling inline fragments in the same block
    start_block = deduped[hit_start].block_id
    if start_block != 0:
        while hit_start > 0 and deduped[hit_start - 1].block_id == start_block:
            hit_start -= 1
    end_block = deduped[hit_end].block_id
    if end_block != 0:
        while hit_end + 1 < len(deduped) and deduped[hit_end + 1].block_id == end_block:
            hit_end += 1

    # Collect preceding items up to before_chars
    before_items: list[AxTextItem] = []
    before_len = 0
    for i in range(hit_start - 1, max(-1, hit_start - 1 - max_side_nodes), -1):
        it = deduped[i]
        trimmed = it.text if len(it.text) <= 360 else it.text[:357] + "..."
        if before_items and before_len + len(trimmed) > before_chars:
            break
        before_items.append(AxTextItem(trimmed, it.role, it.block_id))
        before_len += len(trimmed)
    before_items.reverse()

    # Collect following items up to after_chars
    after_items: list[AxTextItem] = []
    after_len = 0
    for i in range(hit_end + 1, min(len(deduped), hit_end + 1 + max_side_nodes)):
        it = deduped[i]
        trimmed = it.text if len(it.text) <= 360 else it.text[:357] + "..."
        if after_items and after_len + len(trimmed) > after_chars:
            break
        after_items.append(AxTextItem(trimmed, it.role, it.block_id))
        after_len += len(trimmed)

    if not before_items and not after_items:
        return []

    selected_span_text = ""
    for it in deduped[hit_start : hit_end + 1]:
        selected_span_text = _join_text_pieces(selected_span_text, it.text)
    if len(selected_span_text) > 2000:
        selected_span_text = selected_span_text[:1997] + "..."

    before_rows = _group_tagged_items(before_items)
    after_rows = _group_tagged_items(after_items)

    combined: list[str] = [f"[{tag}] {txt}" for tag, txt in before_rows]
    combined.append(f"[Selected] {selected_span_text}")
    combined.extend(f"[{tag}] {txt}" for tag, txt in after_rows)

    result: list[str] = []
    total = 0
    for entry in combined:
        if not entry.startswith("[Selected]") and total + len(entry) > max_total_chars and result:
            continue
        result.append(entry)
        total += len(entry)
    return result


def _collect_ax_texts(
    root_el,
    max_nodes: int = 1600,
    max_texts: int = 260,
    deadline: float | None = None,
    reverse_order: bool = False,
) -> list[AxTextItem]:
    """Depth-first AX text collection preserving native role and logical block boundaries."""
    items: list[AxTextItem] = []
    visited = 0
    next_block_id = 1
    # Stack entries: (ax_element, inherited_block_id)
    stack: list[tuple[object, int]] = [(root_el, 0)]

    while stack and visited < max_nodes and len(items) < max_texts:
        if deadline is not None and time.monotonic() >= deadline:
            break
        node, block_id = stack.pop()
        visited += 1

        err_r, role_val = AXUIElementCopyAttributeValue(node, kAXRoleAttribute, None)
        role = str(role_val) if err_r == 0 and role_val else ""
        if role in AX_SKIP_ROLES:
            continue

        ec, children = AXUIElementCopyAttributeValue(node, kAXChildrenAttribute, None)
        has_children = bool(ec == 0 and children)
        child_count = len(children) if has_children else 0

        # Allocate a fresh block_id for real multi-child containers or semantic block roles,
        # while letting single-child inline wrappers (like <strong>/<code>) inherit parent block_id.
        effective_block = block_id
        if role in ("AXHeading", "AXCell", "AXRow", "AXArticle", "AXList"):
            effective_block = next_block_id
            next_block_id += 1
        elif role == "AXGroup" and child_count > 1:
            effective_block = next_block_id
            next_block_id += 1

        if role in ("AXStaticText", "AXTextArea", "AXTextField", "AXHeading", "AXLink") or not has_children:
            for attr in (kAXValueAttribute, kAXTitleAttribute, kAXDescriptionAttribute):
                e, val = AXUIElementCopyAttributeValue(node, attr, None)
                if e == 0 and isinstance(val, str):
                    stripped = val.strip()
                    if len(stripped) >= 2:
                        items.append(AxTextItem(stripped, role or "AXStaticText", effective_block))
                        break
            # Don't double-collect static children of AXLink/AXHeading if we already captured their text
            if role in ("AXLink", "AXHeading") and items and items[-1].block_id == effective_block:
                continue

        if has_children:
            if reverse_order:
                window_children = children[-120:] if child_count > 120 else children
                for ch in window_children:
                    stack.append((ch, effective_block))
            else:
                window_children = children[:120] if child_count > 120 else children
                for ch in reversed(window_children):
                    stack.append((ch, effective_block))

    if reverse_order:
        items.reverse()
    return items


def _extract_from_subtree(
    root_el,
    selected_text: str,
    max_nodes: int,
    max_texts: int,
    deadline: float,
) -> list[str]:
    """Try bottom-up first (hits recent chat messages), then top-down (hits document tops)."""
    for reverse_order in (True, False):
        if time.monotonic() >= deadline:
            break
        texts = _collect_ax_texts(
            root_el,
            max_nodes=max_nodes,
            max_texts=max_texts,
            deadline=deadline,
            reverse_order=reverse_order,
        )
        sliced = slice_surrounding_context(texts, selected_text)
        if sliced:
            return sliced
    return []


def extract_ax_surrounding_context(
    pid: int,
    selected_text: str,
    timeout_sec: float = 0.50,
) -> list[str]:
    """Best-effort surrounding text extraction from the focused app's AXUIElement tree."""
    if pid <= 0 or not selected_text.strip():
        return []

    now = time.monotonic()
    local_deadline = now + timeout_sec * 0.42
    total_deadline = now + timeout_sec
    try:
        app_ref = AXUIElementCreateApplication(pid)

        # 1. Start from the focused UI element and walk up to its local content container
        err_f, focused_el = AXUIElementCopyAttributeValue(
            app_ref, kAXFocusedUIElementAttribute, None
        )
        if err_f == 0 and focused_el is not None:
            container = focused_el
            for _ in range(6):
                if time.monotonic() >= local_deadline:
                    break
                ep, parent = AXUIElementCopyAttributeValue(
                    container, kAXParentAttribute, None
                )
                if ep != 0 or parent is None:
                    break
                er, role_val = AXUIElementCopyAttributeValue(
                    parent, kAXRoleAttribute, None
                )
                role = str(role_val) if er == 0 and role_val else ""
                container = parent
                if role in ("AXScrollArea", "AXList", "AXWebArea", "AXOutline"):
                    sliced = _extract_from_subtree(
                        container, selected_text, 1000, 180, local_deadline
                    )
                    if sliced:
                        return sliced

            if container is not focused_el and time.monotonic() < local_deadline:
                sliced = _extract_from_subtree(
                    container, selected_text, 1000, 180, local_deadline
                )
                if sliced:
                    return sliced

        # 2. Fallback to the focused window subtree (guaranteed reserved time budget)
        if time.monotonic() < total_deadline:
            err_w, win_el = AXUIElementCopyAttributeValue(
                app_ref, kAXFocusedWindowAttribute, None
            )
            if err_w == 0 and win_el is not None:
                return _extract_from_subtree(
                    win_el, selected_text, 2400, 320, total_deadline
                )
    except Exception:
        return []
    return []


def _resolve_from_clipboard(
    app_name: str,
    window_title: str,
    quote_spaces: bool,
    allow_text_snapshot: bool,
    pid: int = -1,
    doc_path: str | None = None,
) -> ResolvedResult | None:
    """Inspect macOS pasteboard and turn files, media, or text into full absolute paths."""
    clipboard_files = get_clipboard_file_paths()
    if clipboard_files:
        formatted = format_paths(clipboard_files, quote_spaces=quote_spaces)
        orig_name = (
            os.path.basename(clipboard_files[0].rstrip("/"))
            if len(clipboard_files) == 1
            else f"{len(clipboard_files)} 个文件"
        )
        return ResolvedResult(
            paths=clipboard_files,
            source="clipboard-file",
            formatted_text=formatted,
            display_label=orig_name,
            card_paths=clipboard_files,
            original_paths=clipboard_files,
        )

    html_files = get_clipboard_html_file_paths()
    if html_files:
        formatted = format_paths(html_files, quote_spaces=quote_spaces)
        return ResolvedResult(
            paths=html_files,
            source="clipboard-media-path",
            formatted_text=formatted,
            display_label=os.path.basename(html_files[0].rstrip("/")),
            card_paths=html_files,
            original_paths=html_files,
        )

    custom_files = get_clipboard_custom_file_paths()
    if custom_files:
        formatted = format_paths(custom_files, quote_spaces=quote_spaces)
        orig_name = os.path.basename(custom_files[0].rstrip("/"))
        return ResolvedResult(
            paths=custom_files,
            source="clipboard-file",
            formatted_text=formatted,
            display_label=orig_name,
            card_paths=custom_files,
            original_paths=custom_files,
        )

    plain_raw = get_clipboard_plain_text()
    plain = plain_raw.strip()

    # Prefer rich text over tiny inline images/icons when clipboard carries meaningful text
    pb = NSPasteboard.generalPasteboard()
    has_html = bool(pb.stringForType_(NSPasteboardTypeHTML))
    prefer_text_over_image = bool(plain and len(plain) >= 12 and has_html)

    if not prefer_text_over_image:
        img_payload = get_clipboard_image_payload()
        if img_payload is not None:
            raw_bytes, ext = img_payload
            saved = save_captured_image_bytes(raw_bytes, ext=ext, app_name=app_name)
            full_path = str(saved)
            return ResolvedResult(
                paths=[full_path],
                source="captured-image",
                formatted_text=full_path,
                display_label=saved.name,
                card_paths=[full_path],
                original_paths=[full_path],
            )

    if plain:
        direct = is_direct_path_or_url_lines(plain)
        if direct:
            formatted = format_paths(direct, quote_spaces=quote_spaces)
            return ResolvedResult(
                paths=direct,
                source="clipboard-file-url",
                formatted_text=formatted,
                card_paths=direct,
                original_paths=direct,
            )

        # In code/document editors (VS Code, Cursor, Xcode, TextEdit), map selected text back to
        # the real AXDocument file path + exact line numbers (#Lstart-Lend) instead of creating a temp .md!
        if doc_path and os.path.isfile(doc_path):
            line_range = find_line_range_in_file(doc_path, plain_raw)
            if line_range is not None:
                ref_path = format_file_with_lines(doc_path, line_range)
                base_name = os.path.basename(doc_path)
                label = (
                    f"{base_name}#L{line_range[0]}"
                    if line_range[0] == line_range[1]
                    else f"{base_name}#L{line_range[0]}-L{line_range[1]}"
                )
                return ResolvedResult(
                    paths=[ref_path],
                    source="active-document",
                    formatted_text=ref_path,
                    display_label=label,
                    card_paths=[doc_path],
                    original_paths=[doc_path],
                )

        if allow_text_snapshot:
            surrounding = (
                extract_ax_surrounding_context(pid, plain) if pid > 0 else []
            )
            saved = save_captured_text(
                plain,
                app_name=app_name,
                window_title=window_title,
                surrounding_context=surrounding,
            )
            full_path = str(saved)
            snippet = " ".join(plain.split())[:22]
            return ResolvedResult(
                paths=[full_path],
                source="captured-text",
                formatted_text=full_path,
                display_label=f"{snippet} ({saved.name})",
                card_paths=[full_path],
                original_paths=[full_path],
            )

    return None


def resolve_local_paths(
    quote_spaces: bool = False,
    auto_copy: bool = True,
) -> ResolvedResult | None:
    """Resolve local files, media assets, or selected UI text into full absolute paths."""
    bundle_id, pid, app_name = get_frontmost_app_details()

    if bundle_id == FINDER_BUNDLE_ID:
        finder_paths = get_finder_selected_paths()
        if finder_paths:
            formatted = format_paths(finder_paths, quote_spaces=quote_spaces)
            orig_name = (
                os.path.basename(finder_paths[0].rstrip("/"))
                if len(finder_paths) == 1
                else f"{len(finder_paths)} 个文件"
            )
            return ResolvedResult(
                paths=finder_paths,
                source="finder",
                formatted_text=formatted,
                display_label=orig_name,
                card_paths=finder_paths,
                original_paths=finder_paths,
            )

    # If a native macOS Open/Save file dialog (NSOpenPanel / NSSavePanel) is active on top of
    # any app (including Chrome/Safari/VS Code), resolve the selected file/folder paths directly.
    dialog_paths = get_file_dialog_selected_paths(pid)
    if dialog_paths:
        formatted = format_paths(dialog_paths, quote_spaces=quote_spaces)
        orig_name = (
            os.path.basename(dialog_paths[0].rstrip("/"))
            if len(dialog_paths) == 1
            else f"{len(dialog_paths)} 个文件"
        )
        return ResolvedResult(
            paths=dialog_paths,
            source="file-dialog",
            formatted_text=formatted,
            display_label=orig_name,
            card_paths=dialog_paths,
            original_paths=dialog_paths,
        )

    doc_path, window_title = get_active_window_attrs(pid)

    copied_fresh = False
    if auto_copy and bundle_id != FINDER_BUNDLE_ID:
        copied_fresh = simulate_cmd_c_and_wait()

    if copied_fresh:
        fresh_res = _resolve_from_clipboard(
            app_name=app_name,
            window_title=window_title,
            quote_spaces=quote_spaces,
            allow_text_snapshot=True,
            pid=pid,
            doc_path=doc_path,
        )
        if fresh_res is not None:
            return fresh_res

    # When Cmd+C produced nothing in QQ / WeChat, check if the cursor is over a downloaded file card.
    chat_file = get_hovered_chat_file_path(bundle_id, pid)
    if chat_file:
        return ResolvedResult(
            paths=[chat_file],
            source="chat-file",
            formatted_text=format_paths([chat_file], quote_spaces=quote_spaces),
            display_label=os.path.basename(chat_file),
            card_paths=[chat_file],
            original_paths=[chat_file],
        )

    # Next: inspect open media handles for QQ / WeChat / video players.
    open_media = get_open_media_path_for_app(bundle_id)
    if open_media:
        return ResolvedResult(
            paths=[open_media],
            source="active-media",
            formatted_text=open_media,
            display_label=os.path.basename(open_media),
            card_paths=[open_media],
            original_paths=[open_media],
        )

    if doc_path:
        return ResolvedResult(
            paths=[doc_path],
            source="active-document",
            formatted_text=doc_path,
            display_label=os.path.basename(doc_path.rstrip("/")),
            card_paths=[doc_path],
            original_paths=[doc_path],
        )

    # Never silently re-capture AnyPath's own previous ~/ap/ output when Cmd+C changed nothing.
    if _clipboard_only_holds_anypath_output():
        return None

    # Fallback: user may have manually right-clicked "Copy" in QQ/WeChat before pressing ⌘2.
    return _resolve_from_clipboard(
        app_name=app_name,
        window_title=window_title,
        quote_spaces=quote_spaces,
        allow_text_snapshot=True,
        pid=pid,
    )
