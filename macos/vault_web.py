"""Built-in local history Web UI server for AnyPath."""

from __future__ import annotations

import json
import mimetypes
import os
import subprocess
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, unquote, urlparse

from .config import AnyPathConfig
from .vault_store import (
    HISTORY_FILE,
    clear_all_records,
    delete_record_by_id,
    list_enriched_items,
    resolve_item_ref,
)

STATIC_INDEX = Path(__file__).resolve().parent / "static" / "index.html"


def _copy_item_to_clipboard(item: dict[str, Any]) -> bool:
    """Copy an item's pure path (preserving #L line refs if present) to the macOS pasteboard."""
    from .path_resolver import set_clipboard_plain_text

    target = item.get("short_path") or item.get("real_path") or item.get("url") or ""
    if not target:
        return False
    set_clipboard_plain_text(target)
    return True


def make_vault_handler(history_file: Path = HISTORY_FILE):
    """Build an HTTP request handler serving the Vault Web UI & JSON APIs."""

    class VaultRequestHandler(BaseHTTPRequestHandler):
        def _send_cors(self) -> None:
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Access-Control-Allow-Methods", "GET, POST, DELETE, OPTIONS")
            self.send_header("Access-Control-Allow-Headers", "Content-Type")

        def _send_bytes(self, code: int, content_type: str, data: bytes) -> None:
            self.send_response(code)
            self._send_cors()
            self.send_header("Content-Type", content_type)
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def _send_json(self, code: int, data: dict[str, Any]) -> None:
            body = json.dumps(data, ensure_ascii=False).encode("utf-8")
            self._send_bytes(code, "application/json; charset=utf-8", body)

        def do_OPTIONS(self) -> None:
            self.send_response(204)
            self._send_cors()
            self.end_headers()

        def do_GET(self) -> None:
            parsed = urlparse(self.path)
            path = parsed.path
            qs = parse_qs(parsed.query)

            if path in ("/", "/index.html"):
                if STATIC_INDEX.exists():
                    self._send_bytes(
                        200,
                        "text/html; charset=utf-8",
                        STATIC_INDEX.read_bytes(),
                    )
                else:
                    self._send_bytes(404, "text/plain; charset=utf-8", b"index.html missing")
                return

            if path == "/health":
                self._send_json(200, {"ok": True, "service": "anypath-vault-ui"})
                return

            if path == "/api/items":
                category = (qs.get("category") or ["all"])[0]
                query = (qs.get("q") or [""])[0]
                cfg = AnyPathConfig.load()
                all_items = list_enriched_items(history_file=history_file, limit=100)
                counts = {
                    "all": len(all_items),
                    "web": sum(1 for i in all_items if i["category"] == "web"),
                    "image": sum(1 for i in all_items if i["category"] == "image"),
                    "media": sum(1 for i in all_items if i.get("is_media")),
                    "text": sum(1 for i in all_items if i["category"] == "text"),
                    "file": sum(1 for i in all_items if i["category"] == "file"),
                }
                filtered = list_enriched_items(
                    history_file=history_file,
                    limit=100,
                    category=category,
                    query=query,
                )
                # Strip heavy full_content from list payload for fast polling
                compact = []
                for item in filtered:
                    row = {k: v for k, v in item.items() if k != "full_content"}
                    row["has_detail"] = bool(
                        item.get("full_content")
                        or item.get("selector")
                        or item.get("url")
                        or item.get("real_path")
                    )
                    compact.append(row)
                self._send_json(
                    200,
                    {
                        "ok": True,
                        "hotkey_label": cfg.hotkey_label,
                        "counts": counts,
                        "items": compact,
                    },
                )
                return

            if path.startswith("/api/item/"):
                ref = unquote(path[len("/api/item/") :])
                item = resolve_item_ref(ref, history_file=history_file)
                if item is None:
                    self._send_json(404, {"ok": False, "error": "not found"})
                    return
                self._send_json(200, {"ok": True, "item": item})
                return

            if path.startswith("/api/media/"):
                ref = unquote(path[len("/api/media/") :])
                item = resolve_item_ref(ref, history_file=history_file)
                if not item or not item.get("image_path"):
                    self.send_response(404)
                    self.end_headers()
                    return
                img_file = Path(item["image_path"])
                if not img_file.is_file():
                    self.send_response(404)
                    self.end_headers()
                    return
                ctype, _ = mimetypes.guess_type(str(img_file))
                try:
                    self._send_bytes(
                        200,
                        ctype or "application/octet-stream",
                        img_file.read_bytes(),
                    )
                except OSError:
                    self.send_response(500)
                    self.end_headers()
                return

            self._send_json(404, {"ok": False, "error": "not found"})

        def do_POST(self) -> None:
            parsed = urlparse(self.path)
            path = parsed.path

            if path == "/api/clear":
                clear_all_records(history_file=history_file)
                self._send_json(200, {"ok": True})
                return

            if path.startswith("/api/copy/"):
                ref = unquote(path[len("/api/copy/") :])
                item = resolve_item_ref(ref, history_file=history_file)
                if item is None:
                    self._send_json(404, {"ok": False, "error": "not found"})
                    return
                ok = _copy_item_to_clipboard(item)
                self._send_json(200, {"ok": ok})
                return

            if path.startswith("/api/reveal/"):
                ref = unquote(path[len("/api/reveal/") :])
                item = resolve_item_ref(ref, history_file=history_file)
                if item is None:
                    self._send_json(404, {"ok": False, "error": "not found"})
                    return
                target = item.get("real_path") or item.get("card_path")
                if target and os.path.exists(target):
                    subprocess.Popen(["open", "-R", target])
                    self._send_json(200, {"ok": True})
                    return
                self._send_json(404, {"ok": False, "error": "file missing"})
                return

            self._send_json(404, {"ok": False, "error": "not found"})

        def do_DELETE(self) -> None:
            parsed = urlparse(self.path)
            path = parsed.path
            if path.startswith("/api/item/"):
                rec_id = unquote(path[len("/api/item/") :])
                ok = delete_record_by_id(rec_id, history_file=history_file)
                self._send_json(200 if ok else 404, {"ok": ok})
                return
            self._send_json(404, {"ok": False, "error": "not found"})

        def log_message(self, format: str, *args: Any) -> None:
            return

    return VaultRequestHandler


def main() -> None:
    import argparse

    parser = argparse.ArgumentParser(description="AnyPath Vault Web UI server")
    parser.add_argument("--host", default=os.environ.get("HOST", "127.0.0.1"))
    parser.add_argument("--port", type=int, default=None)
    args, _ = parser.parse_known_args()

    port = args.port
    if port is None:
        val = os.environ.get("PORT")
        port = int(val) if (val and val.isdigit()) else 17321

    server = ThreadingHTTPServer((args.host, port), make_vault_handler())
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
