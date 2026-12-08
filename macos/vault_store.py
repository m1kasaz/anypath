"""Shared atomic history store and rich metadata parser for AnyPath app and built-in Web UI."""

from __future__ import annotations

import json
import os
import re
import time
from collections import deque
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

HISTORY_FILE = Path.home() / ".cache" / "anypath" / "history.json"
CAPTURE_DIR = Path.home() / ".cache" / "anypath" / "captures"
IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".heic", ".tiff", ".svg"}
MEDIA_EXTS = {".mp4", ".mov", ".mkv", ".avi", ".webm", ".m4v", ".flv", ".mp3", ".wav", ".m4a", ".flac", ".aac"}
TEXT_PREVIEW_EXTS = {
    ".md", ".txt", ".json", ".py", ".js", ".ts", ".tsx", ".jsx", ".yaml", ".yml",
    ".log", ".go", ".rs", ".java", ".c", ".h", ".cpp", ".hpp", ".sh", ".zsh",
    ".css", ".scss", ".html", ".xml", ".toml", ".ini", ".conf", ".sql", ".rb",
    ".php", ".swift", ".kt", ".csv",
}
MAX_LINE_EXCERPT_BYTES = 2 * 1024 * 1024

POINTER_PATH_RE = re.compile(r"-\s*\*\*Path\*\*:\s*`([^`]+)`")
LINE_ANCHOR_RE = re.compile(r"#L(\d+)(?:-L?(\d+))?$")
TEXT_META_RE = re.compile(
    r"<!--\s*AnyPath Text\s*\|\s*App:\s*(?P<app>[^|]+?)(?:\s*\|\s*Window:\s*(?P<window>[^|]+?))?(?:\s*\|\s*Time:\s*(?P<time>[^>]+?))?\s*-->"
)


@dataclass
class HistoryRecord:
    """Single persisted item in ~/.cache/anypath/history.json."""

    id: str
    label: str
    text: str
    source: str
    timestamp: str
    card_paths: list[str] | None = None
    original_paths: list[str] | None = None


def human_size(num_bytes: int) -> str:
    size = float(num_bytes)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if size < 1024.0 or unit == "TB":
            return f"{size:.1f} {unit}" if unit != "B" else f"{int(size)} B"
        size /= 1024.0
    return f"{num_bytes} B"


def strip_line_anchor(raw: str) -> str:
    return LINE_ANCHOR_RE.sub("", raw)


def extract_line_anchor(raw: str) -> tuple[str, int | None, int | None]:
    """Return ('#L25' or '#L10-L20', start_line, end_line) from a path string."""
    m = LINE_ANCHOR_RE.search(raw.strip())
    if not m:
        return "", None, None
    start = int(m.group(1))
    end = int(m.group(2)) if m.group(2) else start
    if end < start:
        start, end = end, start
    return m.group(0), start, end


def expand_path(raw: str) -> str:
    clean = strip_line_anchor(raw)
    if clean.startswith("~/"):
        return str(Path.home() / clean[2:])
    return clean


def load_raw_records(
    history_file: Path = HISTORY_FILE, limit: int = 100
) -> list[HistoryRecord]:
    if not history_file.exists():
        return []
    try:
        data = json.loads(history_file.read_text(encoding="utf-8"))
        if not isinstance(data, list):
            return []
    except (OSError, json.JSONDecodeError):
        return []

    records: list[HistoryRecord] = []
    for idx, item in enumerate(data[:limit]):
        if not isinstance(item, dict) or not item.get("text"):
            continue
        raw_cards = item.get("card_paths")
        raw_orig = item.get("original_paths")
        rec_id = str(item.get("id") or f"item-{idx + 1}")
        records.append(
            HistoryRecord(
                id=rec_id,
                label=str(item.get("label") or ""),
                text=str(item.get("text") or ""),
                source=str(item.get("source") or "finder"),
                timestamp=str(item.get("timestamp") or ""),
                card_paths=[str(p) for p in raw_cards] if isinstance(raw_cards, list) else None,
                original_paths=[str(p) for p in raw_orig] if isinstance(raw_orig, list) else None,
            )
        )
    return records


def save_raw_records(
    records: list[HistoryRecord], history_file: Path = HISTORY_FILE
) -> None:
    history_file.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = history_file.with_suffix(f".tmp.{os.getpid()}.{time.time_ns()}")
    payload = [asdict(r) for r in records]
    tmp_path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    os.replace(tmp_path, history_file)


def delete_record_by_id(record_id: str, history_file: Path = HISTORY_FILE) -> bool:
    records = load_raw_records(history_file=history_file, limit=200)
    remaining = [r for r in records if r.id != record_id]
    if len(remaining) == len(records):
        return False
    save_raw_records(remaining, history_file=history_file)
    return True


def clear_all_records(history_file: Path = HISTORY_FILE) -> None:
    save_raw_records([], history_file=history_file)


def extract_selected_text(raw_txt: str) -> tuple[str, str, str, str]:
    """Parse captured-text markdown, always stripping the HTML meta header first.

    Returns (app_name, window_title, body_without_header, selected_only).
    """
    body = raw_txt
    app_name = ""
    win_title = ""
    m = TEXT_META_RE.search(raw_txt)
    if m:
        app_name = (m.group("app") or "").strip()
        win_title = (m.group("window") or "").strip()
        body = raw_txt[m.end() :].lstrip()

    selected = body
    if body.startswith("## Selected"):
        after_sel = body[len("## Selected") :].lstrip()
        if "\n## Surrounding Context" in after_sel:
            selected = after_sel.split("\n## Surrounding Context", 1)[0].strip()
        else:
            selected = after_sel.strip()
    return app_name, win_title, body, selected


def captured_text_signature(path_str: str) -> str:
    """Return normalized signature of a captured-text file's selected body (ignoring timestamp header)."""
    if not path_str:
        return ""
    try:
        p = Path(expand_path(path_str))
        if not p.is_file() or p.stat().st_size > 256_000:
            return ""
        raw = p.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return ""
    _, _, _, selected = extract_selected_text(raw)
    return " ".join(selected.split())[:2000]


def deduplicate_history_insert(
    history: deque[HistoryRecord],
    entry: HistoryRecord,
    *,
    capture_dir: Path = CAPTURE_DIR,
) -> list[Path]:
    """Insert entry at front of history, removing older duplicates across the full deque.

    Returns obsolete capture file paths (inside capture_dir) that can be safely unlinked.
    """
    obsolete_files: list[Path] = []
    entry_sig = (
        captured_text_signature(entry.text)
        if entry.source == "captured-text"
        else ""
    )
    entry_real = expand_path(entry.text)
    kept: list[HistoryRecord] = []
    for existing in history:
        is_dup = existing.text == entry.text
        if (
            not is_dup
            and entry_sig
            and existing.source == "captured-text"
            and captured_text_signature(existing.text) == entry_sig
        ):
            is_dup = True
            old_path = Path(expand_path(existing.text))
            try:
                if (
                    str(old_path) != entry_real
                    and old_path.is_file()
                    and old_path.resolve().parent == capture_dir.resolve()
                ):
                    obsolete_files.append(old_path)
            except OSError:
                pass
        if not is_dup:
            kept.append(existing)

    history.clear()
    history.append(entry)
    for item in kept:
        if len(history) >= (history.maxlen or 20):
            break
        history.append(item)
    return obsolete_files


def _classify_category(source: str, real_path: str, *, is_multi: bool = False) -> str:
    if is_multi:
        return "file"
    if source.startswith("web-"):
        return "web"
    if source == "captured-text":
        return "text"
    ext = Path(real_path).suffix.lower() if real_path else ""
    if source == "active-media" or ext in MEDIA_EXTS:
        return "media"
    if source in ("captured-image", "clipboard-media-path") or ext in IMAGE_EXTS:
        return "image"
    return "file"


def _parse_web_markdown(raw_md: str) -> dict[str, Any]:
    parsed: dict[str, Any] = {
        "kind": "",
        "url": "",
        "domain": "",
        "web_title": "",
        "selector": "",
        "xpath": "",
        "media_urls": [],
        "excerpt": "",
    }
    for line in raw_md.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        if stripped.startswith("[") and stripped.endswith("]") and not parsed["kind"]:
            parsed["kind"] = stripped[1:-1]
        elif stripped.startswith("URL:"):
            url = stripped[4:].strip()
            parsed["url"] = url
            try:
                parsed["domain"] = urlparse(url).netloc
            except Exception:
                pass
        elif stripped.startswith("Title:"):
            parsed["web_title"] = stripped[6:].strip()
        elif stripped.startswith("Selector:"):
            parsed["selector"] = stripped[9:].strip()
        elif stripped.startswith("XPath:"):
            parsed["xpath"] = stripped[6:].strip()
        elif stripped.startswith("Media:"):
            parsed["media_urls"].append(stripped[6:].strip())
        elif stripped.startswith("Text:"):
            parsed["excerpt"] = stripped[5:].strip()
    return parsed


def enrich_record(rec: HistoryRecord, index: int) -> dict[str, Any]:
    """Hydrate a HistoryRecord with live parsed content, real paths, sizes, and preview info."""
    first_card = expand_path(rec.card_paths[0]) if rec.card_paths else ""
    first_orig = expand_path(rec.original_paths[0]) if rec.original_paths else ""
    raw_first_line = rec.text.splitlines()[0].strip() if rec.text else ""
    line_anchor, line_start, line_end = extract_line_anchor(raw_first_line)
    first_text_line = expand_path(raw_first_line)

    real_path = first_orig
    if not real_path and first_card and os.path.exists(first_card):
        # Unwrap lightweight pointer cards back to their true target path
        if Path(first_card).name.startswith("路径_") and first_card.endswith(".md"):
            try:
                m = POINTER_PATH_RE.search(Path(first_card).read_text(encoding="utf-8", errors="ignore"))
                if m:
                    real_path = m.group(1).strip()
            except OSError:
                pass
        if not real_path:
            real_path = os.path.realpath(first_card)
    if not real_path and first_text_line.startswith("/"):
        real_path = (
            os.path.realpath(first_text_line)
            if os.path.exists(first_text_line)
            else first_text_line
        )

    all_orig = [expand_path(p) for p in (rec.original_paths or []) if p]
    if not all_orig and rec.text and "\n" in rec.text.strip():
        cand_lines = [expand_path(ln.strip()) for ln in rec.text.splitlines() if ln.strip().startswith(("/", "~/"))]
        if len(cand_lines) > 1:
            all_orig = cand_lines

    is_multi = len(all_orig) > 1
    category = _classify_category(rec.source, real_path, is_multi=is_multi)

    missing_count = (
        sum(1 for p in all_orig if not os.path.exists(p))
        if is_multi
        else (0 if (not real_path or os.path.exists(real_path)) else 1)
    )

    info: dict[str, Any] = {
        "index": index,
        "ref": f"#{index}",
        "id": rec.id,
        "category": category,
        "source": rec.source,
        "timestamp": rec.timestamp,
        "label": rec.label,
        "short_path": rec.text,
        "card_path": first_card,
        "card_paths": rec.card_paths or ([first_card] if first_card else []),
        "real_path": real_path,
        "original_paths": all_orig or ([real_path] if real_path else []),
        "file_count": len(all_orig) if all_orig else (1 if real_path else 0),
        "missing_count": missing_count,
        "line_anchor": line_anchor,
        "line_start": line_start,
        "line_end": line_end,
        "title": rec.label or (os.path.basename(real_path) if real_path else rec.text),
        "subtitle": "",
        "excerpt": "",
        "full_content": "",
        "url": "",
        "domain": "",
        "selector": "",
        "xpath": "",
        "media_urls": [],
        "size_human": "",
        "exists": bool(all_orig) and missing_count == 0 if is_multi else bool(real_path and os.path.exists(real_path)),
        "is_image": False,
        "is_media": category == "media" or rec.source == "web-media",
        "image_path": "",
    }

    # Inspect backing file for rich metadata
    content_file = first_card if (first_card and os.path.isfile(first_card)) else (
        real_path if (real_path and os.path.isfile(real_path)) else ""
    )

    if category == "web" and content_file and content_file.endswith(".md"):
        try:
            raw_md = Path(content_file).read_text(encoding="utf-8", errors="ignore")
            web = _parse_web_markdown(raw_md)
            info["full_content"] = raw_md
            info["url"] = web["url"]
            info["domain"] = web["domain"]
            info["selector"] = web["selector"]
            info["xpath"] = web["xpath"]
            info["media_urls"] = web["media_urls"]
            info["title"] = web["web_title"] or web["domain"] or rec.label
            info["subtitle"] = web["domain"] or web["url"]
            info["excerpt"] = web["excerpt"] or web["selector"] or web["url"]
        except OSError:
            pass
    elif category == "text" and content_file:
        try:
            raw_txt = Path(content_file).read_text(encoding="utf-8", errors="ignore")
            app_name, win_title, body, preview_source = extract_selected_text(raw_txt)
            info["full_content"] = body
            clean_excerpt = " ".join(preview_source.split())
            info["title"] = clean_excerpt[:44] or rec.label
            info["subtitle"] = f"{app_name}" + (f" · {win_title}" if win_title else "")
            info["excerpt"] = clean_excerpt[:180]
        except OSError:
            pass
    elif category == "image" and not is_multi:
        img_candidate = real_path if (real_path and os.path.isfile(real_path)) else content_file
        if img_candidate and os.path.isfile(img_candidate):
            info["is_image"] = True
            info["image_path"] = img_candidate
            info["exists"] = True
            info["title"] = os.path.basename(img_candidate)
            info["subtitle"] = os.path.dirname(img_candidate)
            try:
                info["size_human"] = human_size(os.path.getsize(img_candidate))
            except OSError:
                pass
    else:
        target = real_path or content_file
        if is_multi:
            base_title = os.path.basename(all_orig[0].rstrip("/")) or all_orig[0]
            info["title"] = rec.label or f"{base_title} 等 {len(all_orig)} 个文件"
            info["subtitle"] = f"{len(all_orig)} 个文件 · {os.path.dirname(all_orig[0])}"
            info["size_human"] = f"{len(all_orig)} 项"
            info["excerpt"] = ", ".join(os.path.basename(p.rstrip("/")) or p for p in all_orig[:6])
        elif target:
            base_title = os.path.basename(target.rstrip("/")) or target
            info["title"] = f"{base_title}{line_anchor}" if line_anchor else base_title
            info["subtitle"] = os.path.dirname(target)
            if os.path.isdir(target):
                info["size_human"] = "文件夹"
                info["exists"] = True
            elif os.path.isfile(target):
                info["exists"] = True
                try:
                    file_size = os.path.getsize(target)
                    info["size_human"] = human_size(file_size)
                except OSError:
                    file_size = 0
                ext = Path(target).suffix.lower()
                if line_start is not None and 0 < file_size <= MAX_LINE_EXCERPT_BYTES:
                    try:
                        raw_bytes = Path(target).read_bytes()
                        if b"\x00" not in raw_bytes[:4096]:
                            text_data = raw_bytes.decode("utf-8", errors="ignore")
                            if file_size <= 64_000:
                                info["full_content"] = text_data
                            file_lines = text_data.splitlines()
                            lo = max(0, line_start - 1)
                            hi = min(len(file_lines), (line_end or line_start))
                            focused = " ".join(l.strip() for l in file_lines[lo:hi] if l.strip())
                            info["excerpt"] = (focused or " ".join(text_data.split()))[:160]
                    except OSError:
                        pass
                elif ext in TEXT_PREVIEW_EXTS and 0 < file_size <= 64_000:
                    try:
                        preview = Path(target).read_text(encoding="utf-8", errors="ignore")
                        info["full_content"] = preview
                        info["excerpt"] = " ".join(preview.split())[:160]
                    except OSError:
                        pass

    return info


def list_enriched_items(
    history_file: Path = HISTORY_FILE,
    limit: int = 50,
    category: str = "all",
    query: str = "",
) -> list[dict[str, Any]]:
    records = load_raw_records(history_file=history_file, limit=200)
    enriched = [enrich_record(rec, idx + 1) for idx, rec in enumerate(records)]

    if category and category != "all":
        if category == "media":
            enriched = [item for item in enriched if item.get("is_media")]
        else:
            enriched = [item for item in enriched if item["category"] == category]

    q = query.strip().lower()
    if q:
        filtered: list[dict[str, Any]] = []
        for item in enriched:
            haystack = " ".join(
                [
                    item.get("ref", ""),
                    item.get("title", ""),
                    item.get("subtitle", ""),
                    item.get("excerpt", ""),
                    item.get("real_path", ""),
                    " ".join(item.get("original_paths") or []),
                    item.get("url", ""),
                    item.get("selector", ""),
                    item.get("short_path", ""),
                    item.get("full_content", ""),
                ]
            ).lower()
            if q in haystack:
                filtered.append(item)
        enriched = filtered

    return enriched[:limit]


def resolve_item_ref(
    ref: str, history_file: Path = HISTORY_FILE
) -> dict[str, Any] | None:
    """Resolve '#1', '1', an item id, or a keyword query to the best matching enriched item."""
    items = list_enriched_items(history_file=history_file, limit=200)
    if not items:
        return None

    clean = ref.strip()
    if not clean or clean.lower() in ("latest", "last", "recent"):
        return items[0]

    # Exact #N or numeric index
    m = re.fullmatch(r"#?(\d+)", clean)
    if m:
        idx = int(m.group(1))
        for item in items:
            if item["index"] == idx:
                return item
        return None

    # Exact record ID
    for item in items:
        if item["id"] == clean:
            return item

    # Substring fallback
    matches = list_enriched_items(history_file=history_file, limit=1, query=clean)
    return matches[0] if matches else None
