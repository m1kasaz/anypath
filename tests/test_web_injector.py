"""Unit tests for pure-desktop browser injection and CSP clipboard fallback."""

from __future__ import annotations

import json
import subprocess
import tempfile
import unittest
from pathlib import Path

from macos.web_injector import (
    CLIPBOARD_MAGIC_PREFIX,
    _is_js_disabled_error,
    build_injected_js,
    build_text_fragment_url,
    is_supported_browser,
    parse_clipboard_web_payload,
)


class WebInjectorTests(unittest.TestCase):
    def test_supported_browsers(self) -> None:
        self.assertTrue(is_supported_browser("com.google.Chrome"))
        self.assertTrue(is_supported_browser("com.apple.Safari"))
        self.assertTrue(is_supported_browser("company.thebrowser.Browser"))
        self.assertFalse(is_supported_browser("com.tencent.qq"))

    def test_build_text_fragment_url(self) -> None:
        u1 = build_text_fragment_url("https://example.com/post#old", "hello-world, test")
        self.assertEqual(
            u1,
            "https://example.com/post#:~:text=hello%2Dworld%2C%20test",
        )
        long_text = (
            "alpha beta gamma delta epsilon zeta eta theta iota kappa lambda mu nu xi"
        )
        u2 = build_text_fragment_url("https://example.com/a", long_text)
        self.assertEqual(
            u2,
            "https://example.com/a#:~:text=alpha%20beta%20gamma%20delta,lambda%20mu%20nu%20xi",
        )

    def test_parse_clipboard_web_payload(self) -> None:
        payload = {"text": "[Web Element Path]\nURL: https://github.com", "source": "web-element", "label": "GitHub"}
        envelope = CLIPBOARD_MAGIC_PREFIX + json.dumps(payload)
        parsed = parse_clipboard_web_payload(envelope)
        self.assertEqual(parsed, payload)
        self.assertIsNone(parse_clipboard_web_payload("ordinary clipboard text"))

    def test_chinese_and_english_js_disabled_detection(self) -> None:
        self.assertTrue(
            _is_js_disabled_error(
                "“Google Chrome”遇到一个错误：通过 AppleScript 执行 JavaScript 的功能已关闭。"
            )
        )
        self.assertTrue(
            _is_js_disabled_error(
                "Executing JavaScript through AppleScript is turned off."
            )
        )
        self.assertFalse(_is_js_disabled_error("Application isn't running"))

    def test_generated_injected_js_passes_node_syntax_check(self) -> None:
        js_code = build_injected_js("http://127.0.0.1:17321/capture", "⌘2")
        self.assertIn('!u.startsWith("blob:")', js_code)
        self.assertIn("el.shadowRoot", js_code)
        # Wrap inside a function because top-level `return "ok";` is used by AppleScript execute
        wrapped = f"function __verify__() {{\n{js_code}\n}}\n"
        with tempfile.TemporaryDirectory() as tmp:
            js_file = Path(tmp) / "injected.js"
            js_file.write_text(wrapped, encoding="utf-8")
            proc = subprocess.run(
                ["node", "--check", str(js_file)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc.returncode, 0, msg=proc.stderr)


if __name__ == "__main__":
    unittest.main()
