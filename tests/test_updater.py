"""Unit tests for AnyPath auto-updater (version parsing, manifest, redirect fallback, SHA-256)."""

from __future__ import annotations

import hashlib
import json
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

from macos.updater import (
    check_for_updates,
    download_dmg,
    extract_sha256_from_notes,
    is_newer_version,
    is_standalone_bundle,
    parse_semver,
    verify_file_sha256,
)


class UpdaterTests(unittest.TestCase):
    def test_semver_comparison(self) -> None:
        self.assertEqual(parse_semver("v0.2.0"), (0, 2, 0, 1))
        self.assertEqual(parse_semver("0.2.0-rc1"), (0, 2, 0, 0))
        self.assertTrue(is_newer_version("v0.2.0", "0.1.0"))
        self.assertTrue(is_newer_version("0.2.0", "0.2.0-rc1"))
        self.assertTrue(is_newer_version("v1.0.0", "0.9.9"))
        self.assertFalse(is_newer_version("0.2.0", "v0.2.0"))
        self.assertFalse(is_newer_version("0.1.9", "0.2.0"))

    def test_extract_sha256_from_notes(self) -> None:
        digest = "a" * 64
        self.assertEqual(extract_sha256_from_notes(f"SHA-256: `sha256:{digest}`"), digest)
        self.assertEqual(extract_sha256_from_notes(f"Checksum `{digest}`"), digest)
        self.assertEqual(extract_sha256_from_notes("no hash here"), "")

    def test_is_standalone_bundle_detection(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            app = Path(tmp) / "AnyPath.app"
            (app / "Contents" / "MacOS").mkdir(parents=True)
            self.assertFalse(is_standalone_bundle(app))
            (app / "Contents" / "Resources" / "app" / "macos").mkdir(parents=True)
            self.assertTrue(is_standalone_bundle(app))

    def test_manifest_check_and_dmg_download_with_sha256(self) -> None:
        dmg_bytes = b"fake-dmg-payload-for-anypath-v0.2.0"
        dmg_sha = hashlib.sha256(dmg_bytes).hexdigest()

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, format, *args):
                return

            def do_GET(self):
                if self.path == "/update.json":
                    host = self.headers.get("Host")
                    payload = {
                        "version": "0.2.0",
                        "tag": "v0.2.0",
                        "html_url": f"http://{host}/releases/tag/v0.2.0",
                        "notes": "Carbon hotkey + QQ file card + OpenPanel + Auto-update",
                        "assets": {
                            "arm64": {
                                "name": "AnyPath-0.2.0-arm64.dmg",
                                "url": f"http://{host}/AnyPath-0.2.0-arm64.dmg",
                                "size": len(dmg_bytes),
                                "sha256": dmg_sha,
                            }
                        },
                    }
                    body = json.dumps(payload).encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                elif self.path == "/AnyPath-0.2.0-arm64.dmg":
                    self.send_response(200)
                    self.send_header("Content-Type", "application/octet-stream")
                    self.send_header("Content-Length", str(len(dmg_bytes)))
                    self.end_headers()
                    self.wfile.write(dmg_bytes)
                else:
                    self.send_response(404)
                    self.end_headers()

            def do_HEAD(self):
                if self.path == "/releases/latest":
                    self.send_response(302)
                    self.send_header("Location", "/releases/tag/v0.3.0")
                    self.end_headers()
                elif self.path == "/releases/tag/v0.3.0":
                    self.send_response(200)
                    self.end_headers()
                else:
                    self.send_response(404)
                    self.end_headers()

        srv = HTTPServer(("127.0.0.1", 0), Handler)
        port = srv.server_address[1]
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()
        try:
            base = f"http://127.0.0.1:{port}"
            # 1. Manifest reports update available
            res = check_for_updates(
                current_version="0.1.0",
                arch="arm64",
                manifest_url=f"{base}/update.json",
                releases_url=f"{base}/releases/latest",
            )
            self.assertEqual(res.status, "update_available")
            self.assertIsNotNone(res.update)
            assert res.update is not None
            self.assertEqual(res.update.latest_version, "0.2.0")
            self.assertEqual(res.update.expected_sha256, dmg_sha)

            # 2. Manifest reports up-to-date when already on 0.2.0
            res_same = check_for_updates(
                current_version="0.2.0",
                arch="arm64",
                manifest_url=f"{base}/update.json",
                releases_url=f"{base}/releases/latest",
            )
            self.assertEqual(res_same.status, "up_to_date")

            # 3. Download + SHA-256 verification succeeds
            with tempfile.TemporaryDirectory() as tmp:
                downloaded = download_dmg(res.update, dest_dir=Path(tmp))
                self.assertTrue(downloaded.exists())
                self.assertTrue(verify_file_sha256(downloaded, dmg_sha))
                self.assertFalse(verify_file_sha256(downloaded, "0" * 64))

            # 4. Fallback to /releases/latest redirect when manifest is 404
            res_fb = check_for_updates(
                current_version="0.2.0",
                arch="arm64",
                manifest_url=f"{base}/missing.json",
                releases_url=f"{base}/releases/latest",
            )
            self.assertEqual(res_fb.status, "update_available")
            self.assertIsNotNone(res_fb.update)
            assert res_fb.update is not None
            self.assertEqual(res_fb.update.tag_name, "v0.3.0")
        finally:
            srv.shutdown()
            srv.server_close()


if __name__ == "__main__":
    unittest.main()
