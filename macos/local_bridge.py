"""Lightweight localhost bridge for browser capture sync + built-in history Web UI."""

from __future__ import annotations

import json
import threading
from collections.abc import Callable
from http.server import ThreadingHTTPServer
from typing import Any

from .vault_web import make_vault_handler


class LocalBridgeServer:
    """Loopback HTTP server on 127.0.0.1 serving browser sync AND the Vault Web UI."""

    def __init__(
        self,
        host: str,
        port: int,
        on_web_capture: Callable[[dict[str, Any]], Any],
        get_config_payload: Callable[[], dict[str, Any]] | None = None,
    ) -> None:
        self.host = host
        self.port = port
        self.on_web_capture = on_web_capture
        self.get_config_payload = get_config_payload or (lambda: {})
        self._server: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None

    def start(self) -> bool:
        on_web_capture = self.on_web_capture
        get_config_payload = self.get_config_payload
        BaseVaultHandler = make_vault_handler()

        class BridgeHandler(BaseVaultHandler):
            def do_GET(self) -> None:
                if self.path == "/health":
                    self._send_json(200, {"ok": True, "service": "anypath"})
                    return
                if self.path == "/config":
                    self._send_json(200, get_config_payload())
                    return
                super().do_GET()

            def do_POST(self) -> None:
                if self.path == "/capture":
                    try:
                        length = int(self.headers.get("Content-Length", "0"))
                        raw = self.rfile.read(min(length, 256_000))
                        payload = json.loads(raw.decode("utf-8"))
                        extra: dict[str, Any] = {}
                        if isinstance(payload, dict) and payload.get("text"):
                            res = on_web_capture(payload)
                            if isinstance(res, dict):
                                extra = res
                        self._send_json(200, {"ok": True, **extra})
                    except Exception:
                        self._send_json(400, {"ok": False})
                    return
                super().do_POST()

        try:
            self._server = ThreadingHTTPServer((self.host, self.port), BridgeHandler)
        except OSError:
            return False

        self._thread = threading.Thread(
            target=self._server.serve_forever,
            name="AnyPathBridgeThread",
            daemon=True,
        )
        self._thread.start()
        return True

    def stop(self) -> None:
        if self._server is not None:
            try:
                self._server.shutdown()
                self._server.server_close()
            except Exception:
                pass
            self._server = None
