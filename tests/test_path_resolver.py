"""Unit tests for AnyPath macOS path resolver, config, and local bridge."""

from __future__ import annotations

import json
import tempfile
import threading
import unittest
from pathlib import Path
from urllib.request import Request, urlopen

from macos.config import AnyPathConfig, parse_shortcut, shortcut_from_event
from macos.hotkey import (
    GlobalHotkeyListener,
    compute_carbon_modifier_mask,
    compute_modifier_mask,
)
from macos.local_bridge import LocalBridgeServer
from macos.path_resolver import (
    AxTextItem,
    extract_existing_file_uris_from_html,
    extract_existing_paths_from_blob,
    find_chat_downloaded_file,
    find_line_range_in_file,
    format_file_with_lines,
    format_paths,
    is_direct_path_or_url_lines,
    normalize_file_uri,
    normalize_path_lines,
    parse_chat_file_card_texts,
    resolve_ax_url_to_path,
    save_captured_image_bytes,
    save_captured_text,
    save_web_capture,
    slice_surrounding_context,
)


class PathResolverTests(unittest.TestCase):
    def test_normalize_file_uri_with_spaces_and_unicode(self) -> None:
        uri = "file:///Users/m1kasaz/Downloads/%E6%BC%94%E7%A4%BA%20video%201.mp4"
        self.assertEqual(
            normalize_file_uri(uri),
            "/Users/m1kasaz/Downloads/演示 video 1.mp4",
        )

    def test_normalize_file_uri_localhost(self) -> None:
        uri = "file://localhost/Volumes/NAS/share/pic.png"
        self.assertEqual(
            normalize_file_uri(uri),
            "/Volumes/NAS/share/pic.png",
        )

    def test_normalize_file_uri_non_file_returns_none(self) -> None:
        self.assertIsNone(normalize_file_uri("https://example.com/a.png"))

    def test_normalize_path_lines_mixed(self) -> None:
        raw = "\nfile:///Users/a/1.png\n/Users/a/2.mp4\n  \n"
        self.assertEqual(
            normalize_path_lines(raw),
            ["/Users/a/1.png", "/Users/a/2.mp4"],
        )

    def test_format_paths_plain_and_quoted(self) -> None:
        paths = ["/Users/a/demo.mp4", "/Users/a/my video (1).mp4"]
        self.assertEqual(
            format_paths(paths, quote_spaces=False),
            "/Users/a/demo.mp4\n/Users/a/my video (1).mp4",
        )
        self.assertEqual(
            format_paths(paths, quote_spaces=True),
            "/Users/a/demo.mp4\n'/Users/a/my video (1).mp4'",
        )

    def test_extract_existing_file_uris_from_html(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            img = Path(tmp) / "wechat pic.png"
            img.write_bytes(b"png")
            html = (
                f'<meta charset="utf-8"><img src="file://{tmp}/wechat%20pic.png">'
                f'<img src="file://{tmp}/missing.png">'
            )
            self.assertEqual(
                extract_existing_file_uris_from_html(html),
                [str(img)],
            )

            # Unencoded spaces and '#' in quoted HTML file:// src
            tricky = Path(tmp) / "report #1 final.pdf"
            tricky.write_bytes(b"%PDF")
            html_unencoded = f'<a href="file://{tmp}/report #1 final.pdf">doc</a>'
            self.assertEqual(
                extract_existing_file_uris_from_html(html_unencoded),
                [str(tricky)],
            )

    def test_find_line_range_in_file_for_vscode(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            code_file = Path(tmp) / "demo.py"
            code_file.write_text(
                "import os\n\ndef add(a, b):\n    return a + b\n\nprint(add(1, 2))\n",
                encoding="utf-8",
            )
            r_single = find_line_range_in_file(str(code_file), "    return a + b\n")
            self.assertEqual(r_single, (4, 4))
            self.assertEqual(format_file_with_lines(str(code_file), r_single), f"{code_file}#L4")

            r_multi = find_line_range_in_file(str(code_file), "def add(a, b):\n    return a + b")
            self.assertEqual(r_multi, (3, 4))
            self.assertEqual(format_file_with_lines(str(code_file), r_multi), f"{code_file}#L3-L4")

    def test_single_huge_ax_textarea_split(self) -> None:
        lines = [f"2026-12-07 23:{i:02d}:00 INFO worker-{i} job ok" for i in range(120)]
        blob = "\n".join(lines)  # ~5000+ chars in one AXTextArea (Warp/Terminal/Notes)
        ctx = slice_surrounding_context(
            [AxTextItem(blob, "AXTextArea", 1)],
            "worker-115 job ok",
            before_chars=180,
            after_chars=180,
        )
        self.assertTrue(any("[Selected]" in row and "worker-115" in row for row in ctx))
        self.assertTrue(any("worker-114" in row for row in ctx))
        self.assertTrue(any("worker-116" in row for row in ctx))

    def test_extract_existing_paths_from_custom_blob(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            vid = Path(tmp) / "qq_video.mp4"
            vid.write_bytes(b"mp4")
            # Simulate Electron/NTQQ UTF-16LE custom pasteboard blob
            blob = f'\x00\x01{{"videoPath":"{vid}"}}\x00'.encode("utf-16-le")
            self.assertEqual(extract_existing_paths_from_blob(blob), [str(vid)])

    def test_is_direct_path_or_url_lines(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp) / "a.txt"
            f.write_text("hi", encoding="utf-8")
            self.assertEqual(
                is_direct_path_or_url_lines(f"{f}\nhttps://example.com/a"),
                [str(f), "https://example.com/a"],
            )
            self.assertIsNone(is_direct_path_or_url_lines("普通选中聊天文本，不是路径"))

    def test_save_captured_text_and_image(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cap_dir = Path(tmp)
            text_path = save_captured_text(
                "一段来自 Antigravity 的对话文本",
                app_name="Antigravity",
                window_title="Chat",
                capture_dir=cap_dir,
            )
            self.assertTrue(text_path.exists())
            content = text_path.read_text(encoding="utf-8")
            self.assertIn("App: Antigravity", content)
            self.assertIn("一段来自 Antigravity 的对话文本", content)

            img_path = save_captured_image_bytes(
                b"\x89PNG\r\n\x1a\nfake",
                ext="png",
                app_name="WeChat",
                capture_dir=cap_dir,
            )
            self.assertTrue(img_path.exists())
            self.assertRegex(img_path.name, r"^img_\d{8}_\d{6}_WeChat\.png$")

            web_path = save_web_capture(
                "[Web Element Path]\nURL: https://example.com",
                label="GitHub CrossPaste",
                capture_dir=cap_dir,
            )
            self.assertTrue(web_path.exists())
            self.assertRegex(web_path.name, r"^web_\d{8}_\d{6}_GitHub_CrossPaste\.md$")

    def test_slice_surrounding_context_and_save(self) -> None:
        ordered = [
            "消息1：明天开会",
            "消息2：几点开始？",
            "消息2：几点开始？",  # duplicate should be collapsed
            "消息3：下午三点在会议室A",
            "消息4：收到，我会带上方案",
            "消息5：顺便把PPT也发群里",
        ]
        ctx = slice_surrounding_context(ordered, "下午三点在会议室A", before_chars=12, after_chars=15)
        self.assertEqual(
            ctx,
            [
                "[Text] 消息2：几点开始？",
                "[Selected] 消息3：下午三点在会议室A",
                "[Text] 消息4：收到，我会带上方案",
            ],
        )

        # Unmatched selection must return empty list rather than polluting with stale text
        self.assertEqual(slice_surrounding_context(ordered, "完全不存在的另一段话"), [])

        # Tagged AX items should distinguish Heading / Meta / File / Link / Text and filter UI noise
        structured = [
            AxTextItem("核心结论", "AXHeading", 1),
            AxTextItem("3m ago", "AXStaticText", 2),
            AxTextItem("You said", "AXStaticText", 3),
            AxTextItem("秋招：心态.mp4", "AXStaticText", 4),
            AxTextItem("87.94 MB 已发送", "AXStaticText", 5),
            AxTextItem("刚刚做了实测：改用", "AXStaticText", 6),
            AxTextItem("倒序优先", "AXStaticText", 6),
            AxTextItem("https://github.com/example/repo", "AXLink", 7),
            AxTextItem("Ask anything, @ to mention", "AXTextArea", 8),
        ]
        tagged_ctx = slice_surrounding_context(
            structured, "测：改用倒序优先", before_chars=300, after_chars=300
        )
        self.assertIn("[Heading] 核心结论", tagged_ctx)
        self.assertIn("[Meta] 3m ago · You said", tagged_ctx)
        self.assertIn("[File] 秋招：心态.mp4 · 87.94 MB 已发送", tagged_ctx)
        self.assertIn("[Selected] 刚刚做了实测：改用倒序优先", tagged_ctx)
        self.assertIn("[Link] https://github.com/example/repo", tagged_ctx)
        self.assertFalse(any("Ask anything" in line for line in tagged_ctx))

        with tempfile.TemporaryDirectory() as tmp:
            saved = save_captured_text(
                "下午三点在会议室A",
                app_name="QQ",
                window_title="项目群",
                surrounding_context=ctx,
                capture_dir=Path(tmp),
            )
            content = saved.read_text(encoding="utf-8")
            self.assertIn("## Selected", content)
            self.assertIn("## Surrounding Context", content)
            self.assertIn("消息2：几点开始？", content)
            self.assertIn("消息4：收到，我会带上方案", content)

    def test_parse_and_find_chat_file_card(self) -> None:
        # 1. NTQQ split filename with thin space + 已下载
        parsed = parse_chat_file_card_texts([
            "Screenshot_2026-12-08-20-01-56-695_com.taobao.i",
            "dl.jpg",
            "15.55\u2009MB 已下载",
        ])
        self.assertIsNotNone(parsed)
        assert parsed is not None
        names, bin_b, dec_b = parsed
        self.assertEqual(names[0], "Screenshot_2026-12-08-20-01-56-695_com.taobao.idl.jpg")
        self.assertGreater(bin_b or 0, 16_000_000)

        # 2. Not-downloaded card must be ignored
        self.assertIsNone(
            parse_chat_file_card_texts(["archive.zip", "12.4 MB 未下载"])
        )

        # 3. Ordinary chat sentence mentioning MB must not be mistaken for a file card
        self.assertIsNone(
            parse_chat_file_card_texts(["这个视频有 15.5 MB 太大了", "demo.mp4"])
        )

        # 4. WeChat sender + filename + compact size
        wx_parsed = parse_chat_file_card_texts(["产品经理", "架构设计方案.pdf", "2.5M"])
        self.assertIsNotNone(wx_parsed)
        assert wx_parsed is not None
        self.assertIn("架构设计方案.pdf", wx_parsed[0])

        # 5. Disk matching: exact, duplicate suffix (1), ellipsis, and minor stem truncation with matching size
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            exact = root / "架构设计方案.pdf"
            exact.write_bytes(b"x" * (2 * 1024 * 1024 + 512 * 1024))
            hit_exact = find_chat_downloaded_file(
                "com.tencent.xinWeChat",
                "架构设计方案.pdf",
                binary_bytes=wx_parsed[1],
                decimal_bytes=wx_parsed[2],
                search_roots=[(root, 1)],
            )
            self.assertEqual(hit_exact, str(exact))

            # Duplicate download suffix: report(1).pdf
            dup = root / "report(1).pdf"
            dup.write_bytes(b"y" * 50_000)
            hit_dup = find_chat_downloaded_file(
                "com.tencent.qq",
                "report.pdf",
                binary_bytes=50_000,
                decimal_bytes=50_000,
                search_roots=[(root, 1)],
            )
            self.assertEqual(hit_dup, str(dup))

            # Slight stem difference (idl vs id) when file size matches closely
            long_img = root / "Screenshot_2026-12-08-20-01-56-695_com.taobao.id.jpg"
            long_img.write_bytes(b"z" * 16_309_385)
            # Decoy with similar prefix but completely different size must NOT beat real match
            decoy = root / "Screenshot_2026-12-08-20-01-56-695_com.taobao.id2.jpg"
            decoy.write_bytes(b"z" * 160_000)
            hit_long = find_chat_downloaded_file(
                "com.tencent.qq",
                names[0],
                binary_bytes=bin_b,
                decimal_bytes=dec_b,
                search_roots=[(root, 1)],
            )
            self.assertEqual(hit_long, str(long_img))

            # Ellipsis middle truncation
            hit_ellipsis = find_chat_downloaded_file(
                "com.tencent.qq",
                "Screenshot...id.jpg",
                binary_bytes=bin_b,
                decimal_bytes=dec_b,
                search_roots=[(root, 1)],
            )
            self.assertEqual(hit_ellipsis, str(long_img))

    def test_resolve_ax_url_to_path(self) -> None:
        from AppKit import NSURL

        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "封面 4x3.png"
            target.write_bytes(b"png")
            expected = target.resolve()
            file_url = NSURL.fileURLWithPath_(str(target))
            # Standard NSURL and file-reference NSURL (file:///.file/id=...) must both resolve cleanly
            res_plain = resolve_ax_url_to_path(file_url)
            self.assertIsNotNone(res_plain)
            self.assertEqual(Path(res_plain).resolve(), expected)
            ref_url = file_url.fileReferenceURL()
            if ref_url is not None:
                res_ref = resolve_ax_url_to_path(ref_url)
                res_ref_str = resolve_ax_url_to_path(str(ref_url))
                self.assertIsNotNone(res_ref)
                self.assertIsNotNone(res_ref_str)
                self.assertEqual(Path(res_ref).resolve(), expected)
                self.assertEqual(Path(res_ref_str).resolve(), expected)

            # Standard file:// string with percent-encoded Chinese/spaces
            uri = f"file://{expected.as_posix().replace(' ', '%20')}"
            self.assertEqual(resolve_ax_url_to_path(uri), str(expected))

            # Non-existent file must return None
            self.assertIsNone(resolve_ax_url_to_path(f"file://{tmp}/does_not_exist.png"))


class HotkeyAndConfigTests(unittest.TestCase):
    def test_default_config(self) -> None:
        cfg = AnyPathConfig()
        self.assertEqual(cfg.hotkey_spec, "cmd+2")
        self.assertEqual(cfg.hotkey_keycode, 19)
        self.assertEqual(cfg.hotkey_modifiers, ["command"])
        self.assertEqual(cfg.hotkey_label, "⌘2")
        self.assertGreater(compute_modifier_mask(cfg.hotkey_modifiers), 0)
        self.assertEqual(compute_carbon_modifier_mask(["command"]), 0x0100)
        self.assertEqual(
            compute_carbon_modifier_mask(["cmd", "shift", "opt", "ctrl"]),
            0x0100 | 0x0200 | 0x0800 | 0x1000,
        )

    def test_carbon_hotkey_register_update_and_stop(self) -> None:
        cfg = AnyPathConfig()
        listener = GlobalHotkeyListener(config=cfg, on_local_trigger=lambda: None)
        try:
            ok = listener.start()
            self.assertTrue(ok)
            self.assertEqual(listener.backend, "carbon")
            self.assertTrue(listener.is_active)

            # Hot-update to another shortcut (Option+Shift+C -> keycode 8)
            listener.update_shortcut(8, ["option", "shift"])
            self.assertEqual(listener.backend, "carbon")
            self.assertTrue(listener.is_active)
        finally:
            listener.stop()
        self.assertFalse(listener.is_active)

    def test_parse_shortcut_variants(self) -> None:
        p1 = parse_shortcut("cmd+2")
        self.assertEqual((p1.keycode, p1.modifiers, p1.label, p1.spec), (19, ["command"], "⌘2", "cmd+2"))

        p2 = parse_shortcut("⌥⇧C")
        self.assertEqual((p2.keycode, p2.modifiers, p2.label, p2.spec), (8, ["option", "shift"], "⌥⇧C", "opt+shift+c"))

        p3 = parse_shortcut("Command + Shift + P")
        self.assertEqual((p3.keycode, p3.modifiers, p3.label, p3.spec), (35, ["shift", "command"], "⇧⌘P", "shift+cmd+p"))

        p4 = parse_shortcut("f6")
        self.assertEqual((p4.keycode, p4.modifiers, p4.label), (97, [], "F6"))

    def test_parse_shortcut_invalid(self) -> None:
        with self.assertRaises(ValueError):
            parse_shortcut("2")
        with self.assertRaises(ValueError):
            parse_shortcut("cmd+unknownkey")
        with self.assertRaises(ValueError):
            parse_shortcut("")

    def test_shortcut_from_event(self) -> None:
        p = shortcut_from_event(19, ["option"])
        self.assertEqual((p.spec, p.label, p.keycode), ("opt+2", "⌥2", 19))

        p_fn = shortcut_from_event(97, [])
        self.assertEqual((p_fn.spec, p_fn.label), ("f6", "F6"))

        with self.assertRaises(ValueError):
            shortcut_from_event(0, [])  # plain 'a' without modifier rejected


class LocalBridgeTests(unittest.TestCase):
    def test_bridge_health_config_and_capture(self) -> None:
        received: list[dict] = []
        done = threading.Event()

        def on_capture(payload: dict) -> dict:
            received.append(payload)
            done.set()
            return {"short_path": "~/ap/w1.md"}

        server = LocalBridgeServer(
            "127.0.0.1",
            0,
            on_capture,
            get_config_payload=lambda: {"hotkey_spec": "cmd+2", "hotkey_label": "⌘2"},
        )
        self.assertTrue(server.start())
        assert server._server is not None
        port = server._server.server_address[1]
        try:
            with urlopen(f"http://127.0.0.1:{port}/health", timeout=2) as resp:
                self.assertEqual(resp.status, 200)
                self.assertTrue(json.loads(resp.read())["ok"])

            with urlopen(f"http://127.0.0.1:{port}/config", timeout=2) as resp:
                self.assertEqual(resp.status, 200)
                self.assertEqual(json.loads(resp.read())["hotkey_label"], "⌘2")

            req = Request(
                f"http://127.0.0.1:{port}/capture",
                data=json.dumps(
                    {
                        "text": "[Web Highlight Path]\nURL: https://example.com#:~:text=hi",
                        "source": "web-selection",
                        "label": "Example",
                    }
                ).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urlopen(req, timeout=2) as resp:
                self.assertEqual(resp.status, 200)
                resp_data = json.loads(resp.read())
                self.assertEqual(resp_data["short_path"], "~/ap/w1.md")
            self.assertTrue(done.wait(timeout=2))
            self.assertEqual(received[0]["source"], "web-selection")
        finally:
            server.stop()


if __name__ == "__main__":
    unittest.main()
