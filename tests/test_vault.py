"""Tests for AnyPath vault store, deduplication, and Vault Web UI APIs."""

from __future__ import annotations

import json
import subprocess
import tempfile
import threading
import unittest
from collections import deque
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch
from urllib.parse import quote
from urllib.request import Request, urlopen

from macos.path_resolver import get_finder_selected_paths, save_captured_text, save_web_capture
from macos.vault_store import (
    HistoryRecord,
    deduplicate_history_insert,
    delete_record_by_id,
    list_enriched_items,
    resolve_item_ref,
    save_raw_records,
)
from macos.vault_web import make_vault_handler


class VaultStoreAndWebTests(unittest.TestCase):
    def _seed_vault(self, tmp: str) -> Path:
        root = Path(tmp)
        cap_dir = root / "captures"
        cap_dir.mkdir()
        hist = root / "history.json"

        web_file = save_web_capture(
            "[Web Element Path]\n"
            "URL: https://github.com/example/repo#:~:text=hello\n"
            "Title: Example Repo\n"
            "Selector: #main > div.card\n"
            "XPath: //*[@id=\"main\"]/div[1]\n"
            "Text: hello world from web",
            label="Example Repo",
            capture_dir=cap_dir,
        )
        txt_file = save_captured_text(
            "这是一段微信选中的讨论内容",
            app_name="WeChat",
            window_title="产品群",
            capture_dir=cap_dir,
        )
        video_file = root / "demo_video.mp4"
        video_file.write_bytes(b"fakevideo")
        ptr_file = cap_dir / "路径_demo_video.mp4_1.md"
        ptr_file.write_text(f"# Ref\n- **Path**: `{video_file}`\n", encoding="utf-8")

        img_file = cap_dir / "img_WeChat_9.png"
        img_file.write_bytes(b"\x89PNG\r\n\x1a\nfakeimg")

        records = [
            HistoryRecord(
                id="rec-web",
                label=web_file.name,
                text=str(web_file),
                source="web-element",
                timestamp="2026-12-08 14:40:01",
                card_paths=[str(web_file)],
                original_paths=[str(web_file)],
            ),
            HistoryRecord(
                id="rec-img",
                label=img_file.name,
                text=str(img_file),
                source="captured-image",
                timestamp="2026-12-08 14:39:00",
                card_paths=[str(img_file)],
                original_paths=[str(img_file)],
            ),
            HistoryRecord(
                id="rec-txt",
                label=txt_file.name,
                text=str(txt_file),
                source="captured-text",
                timestamp="2026-12-08 14:38:00",
                card_paths=[str(txt_file)],
                original_paths=[str(txt_file)],
            ),
            HistoryRecord(
                id="rec-vid",
                label="demo_video.mp4",
                text=str(video_file),
                source="finder",
                timestamp="2026-12-08 14:37:00",
                card_paths=[str(ptr_file)],
                original_paths=None,
            ),
        ]
        save_raw_records(records, history_file=hist)
        return hist

    def test_enriched_items_and_pointer_unwrapping(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            hist = self._seed_vault(tmp)
            items = list_enriched_items(history_file=hist)
            self.assertEqual(len(items), 4)
            self.assertEqual([i["category"] for i in items], ["web", "image", "text", "media"])
            self.assertEqual(items[0]["domain"], "github.com")
            self.assertEqual(items[0]["selector"], "#main > div.card")
            self.assertTrue(items[1]["is_image"])
            self.assertIn("WeChat", items[2]["subtitle"])
            self.assertTrue(items[3]["real_path"].endswith("demo_video.mp4"))
            self.assertTrue(items[3]["is_media"])

            resolved = resolve_item_ref("#1", history_file=hist)
            self.assertIsNotNone(resolved)
            assert resolved is not None
            self.assertEqual(resolved["id"], "rec-web")

            self.assertTrue(delete_record_by_id("rec-txt", history_file=hist))
            self.assertEqual(len(list_enriched_items(history_file=hist)), 3)

    def test_vault_web_http_endpoints(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            hist = self._seed_vault(tmp)
            server = ThreadingHTTPServer(("127.0.0.1", 0), make_vault_handler(hist))
            port = server.server_address[1]
            t = threading.Thread(target=server.serve_forever, daemon=True)
            t.start()
            try:
                with urlopen(f"http://127.0.0.1:{port}/", timeout=2) as r:
                    self.assertEqual(r.status, 200)
                    self.assertIn("AnyPath", r.read().decode("utf-8"))

                with urlopen(f"http://127.0.0.1:{port}/api/items", timeout=2) as r:
                    data = json.loads(r.read())
                    self.assertEqual(data["counts"]["all"], 4)
                    self.assertEqual(data["counts"]["web"], 1)
                    self.assertEqual(data["counts"]["media"], 1)

                with urlopen(f"http://127.0.0.1:{port}/api/media/rec-img", timeout=2) as r:
                    self.assertEqual(r.status, 200)
                    self.assertTrue(r.read().startswith(b"\x89PNG"))

                req = Request(f"http://127.0.0.1:{port}/api/item/rec-txt", method="DELETE")
                with urlopen(req, timeout=2) as r:
                    self.assertEqual(r.status, 200)
                with urlopen(f"http://127.0.0.1:{port}/api/items", timeout=2) as r:
                    self.assertEqual(json.loads(r.read())["counts"]["all"], 3)

                special_hist = Path(tmp) / "special_hist.json"
                save_raw_records(
                    [
                        HistoryRecord(
                            id="id with 中文 & space",
                            label="test",
                            text="/tmp/demo.py#L10-L20",
                            source="active-document",
                            timestamp="2026-12-08 23:59:00",
                        )
                    ],
                    history_file=special_hist,
                )
                srv2 = ThreadingHTTPServer(("127.0.0.1", 0), make_vault_handler(special_hist))
                p2 = srv2.server_address[1]
                threading.Thread(target=srv2.serve_forever, daemon=True).start()
                try:
                    enc = quote("id with 中文 & space", safe="")
                    with urlopen(f"http://127.0.0.1:{p2}/api/item/{enc}", timeout=2) as r:
                        self.assertEqual(r.status, 200)
                finally:
                    srv2.shutdown()
                    srv2.server_close()
            finally:
                server.shutdown()
                server.server_close()

    def test_fulltext_search_dedup_multifile_missing_media_and_timeout(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cap_dir = root / "captures"
            cap_dir.mkdir()
            hist = root / "history.json"

            # 1. WeChat/no-AX text dedup strips HTML Time header even without ## Selected
            w1 = cap_dir / "text_20261208_110001_WeChat.md"
            w2 = cap_dir / "text_20261208_110005_WeChat.md"
            long_body = ("前缀内容填充" * 60) + "关键词_优绩主义_反内卷"
            w1.write_text(
                f"<!-- AnyPath Text | App: WeChat | Time: 2026-12-08 11:00:01 -->\n\n{long_body}\n",
                encoding="utf-8",
            )
            w2.write_text(
                f"<!-- AnyPath Text | App: WeChat | Time: 2026-12-08 11:00:05 -->\n\n{long_body}\n",
                encoding="utf-8",
            )
            dq: deque[HistoryRecord] = deque(maxlen=10)
            dq.append(HistoryRecord("w1", "微信", str(w1), "captured-text", "2026-12-08 11:00:01"))
            obsolete = deduplicate_history_insert(
                dq,
                HistoryRecord("w2", "微信", str(w2), "captured-text", "2026-12-08 11:00:05"),
                capture_dir=cap_dir,
            )
            self.assertEqual(len(dq), 1)
            self.assertEqual(dq[0].id, "w2")
            self.assertEqual([p.resolve() for p in obsolete], [w1.resolve()])

            # 2. Multi-file selection starting with an image keeps multi-file title & partial missing count
            img1 = root / "cover.png"
            img1.write_bytes(b"\x89PNG\r\n\x1a\n")
            missing2 = root / "deleted_doc.pdf"

            # 3. Large >64KB .tsx file with #L1500 gets focused excerpt
            big_tsx = root / "Dashboard.tsx"
            big_tsx.write_text(
                "\n".join(f"export const item{i} = 'tsx_focus_token_{i}' + '{'x'*50}';" for i in range(1, 2001)),
                encoding="utf-8",
            )

            # 4. Deleted single file WITHOUT original_paths still resolves real_path & exists=False
            gone_only_text = root / "never_existed.py"

            # 5. Video with source='clipboard-media-path' is media, NOT image
            clip_vid = root / "chat_clip.mp4"
            clip_vid.write_bytes(b"mp4")

            save_raw_records(
                [
                    HistoryRecord(
                        id="r-multi-img",
                        label="2 个文件 (cover.png 等)",
                        text=f"{img1}\n{missing2}",
                        source="finder",
                        timestamp="2026-12-08 11:30:01",
                        card_paths=[str(img1), str(missing2)],
                        original_paths=[str(img1), str(missing2)],
                    ),
                    HistoryRecord(
                        id="r-big-tsx",
                        label="Dashboard.tsx#L1500",
                        text=f"{big_tsx}#L1500",
                        source="active-document",
                        timestamp="2026-12-08 11:30:02",
                        card_paths=[str(big_tsx)],
                        original_paths=[str(big_tsx)],
                    ),
                    HistoryRecord(
                        id="r-gone-no-orig",
                        label="never_existed.py",
                        text=str(gone_only_text),
                        source="finder",
                        timestamp="2026-12-08 11:30:03",
                    ),
                    HistoryRecord(
                        id="r-clip-vid",
                        label="chat_clip.mp4",
                        text=str(clip_vid),
                        source="clipboard-media-path",
                        timestamp="2026-12-08 11:30:04",
                        card_paths=[str(clip_vid)],
                        original_paths=[str(clip_vid)],
                    ),
                    HistoryRecord(
                        id="r-long-txt",
                        label="微信长文",
                        text=str(w2),
                        source="captured-text",
                        timestamp="2026-12-08 11:30:05",
                        card_paths=[str(w2)],
                        original_paths=[str(w2)],
                    ),
                ],
                history_file=hist,
            )

            items = list_enriched_items(history_file=hist)
            self.assertEqual(items[0]["category"], "file")
            self.assertEqual(items[0]["title"], "2 个文件 (cover.png 等)")
            self.assertEqual(items[0]["missing_count"], 1)

            self.assertIn("tsx_focus_token_1500", items[1]["excerpt"])
            self.assertEqual(items[1]["title"], "Dashboard.tsx#L1500")

            self.assertEqual(items[2]["real_path"], str(gone_only_text))
            self.assertFalse(items[2]["exists"])

            self.assertEqual(items[3]["category"], "media")
            self.assertFalse(items[3]["is_image"])
            self.assertTrue(items[3]["is_media"])

            # Full-text search hits deep body text past 160 chars
            hits = list_enriched_items(history_file=hist, query="优绩主义")
            self.assertEqual(len(hits), 1)
            self.assertEqual(hits[0]["id"], "r-long-txt")

            # File category filter excludes media items
            file_only = list_enriched_items(history_file=hist, category="file")
            self.assertNotIn("r-clip-vid", [i["id"] for i in file_only])

            # Finder AppleScript timeout is caught cleanly
            with patch(
                "macos.path_resolver.subprocess.run",
                side_effect=subprocess.TimeoutExpired(cmd="osascript", timeout=3),
            ):
                self.assertEqual(get_finder_selected_paths(), [])


if __name__ == "__main__":
    unittest.main()
