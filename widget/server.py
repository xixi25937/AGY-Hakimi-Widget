"""Localhost HTTP control & hook event server (127.0.0.1:19487)."""

from __future__ import annotations

import json
import sys
import threading
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Callable

from PySide6.QtCore import QObject, Signal

from .ledger import get_status_snapshot
from .paths import SERVER_BASE_URL, SERVER_HOST, SERVER_PORT


def notify_existing_instance(path: str = "/show", payload: dict[str, Any] | None = None, timeout: float = 0.6) -> bool:
    """Return True if an existing widget instance answered the HTTP call."""
    url = f"{SERVER_BASE_URL}{path}"
    data = json.dumps(payload or {}).encode("utf-8") if path not in ("/health", "/status") else None
    headers = {"Content-Type": "application/json"} if data is not None else {}
    method = "POST" if data is not None else "GET"
    try:
        req = urllib.request.Request(f"{SERVER_BASE_URL}/health", method="GET")
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            info = json.loads(resp.read().decode("utf-8", errors="replace"))
            if not (isinstance(info, dict) and info.get("service") == "agy-gemini-widget"):
                return False
    except Exception:
        return False
    if path == "/health":
        return True
    try:
        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return 200 <= resp.status < 300
    except Exception:
        return False


class _QuietHTTPServer(ThreadingHTTPServer):
    allow_reuse_address = sys.platform != "win32"
    daemon_threads = True


class WidgetControlServer(QObject):
    event_received = Signal(dict)
    command_received = Signal(str, dict)

    def __init__(
        self,
        host: str = SERVER_HOST,
        port: int = SERVER_PORT,
        get_geometry: Callable[[], dict[str, Any]] | None = None,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self.host = host
        self.port = port
        self._get_geometry = get_geometry
        self._server: _QuietHTTPServer | None = None
        self._thread: threading.Thread | None = None
        self.bound_ok = False

    def start(self) -> bool:
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, _fmt: str, *_args: Any) -> None:
                return

            def _send_json(self, code: int, obj: dict[str, Any]) -> None:
                body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def _read_json(self) -> dict[str, Any]:
                try:
                    length = int(self.headers.get("Content-Length") or "0")
                except ValueError:
                    length = 0
                if length <= 0 or length > 262144:
                    return {}
                raw = self.rfile.read(length)
                try:
                    val = json.loads(raw.decode("utf-8", errors="replace"))
                    return val if isinstance(val, dict) else {}
                except Exception:
                    return {}

            def do_GET(self) -> None:
                path = self.path.split("?", 1)[0]
                if path == "/health":
                    info: dict[str, Any] = {"ok": True, "service": "agy-gemini-widget"}
                    if outer._get_geometry is not None:
                        try:
                            info.update(outer._get_geometry())
                        except Exception:
                            pass
                    self._send_json(200, info)
                elif path == "/status":
                    self._send_json(200, {"ok": True, **get_status_snapshot()})
                elif path == "/show":
                    outer.command_received.emit("show", {})
                    self._send_json(200, {"ok": True})
                else:
                    self._send_json(404, {"ok": False, "error": "not found"})

            def do_POST(self) -> None:
                path = self.path.split("?", 1)[0]
                payload = self._read_json()
                if path == "/event":
                    outer.event_received.emit(payload)
                    self._send_json(200, {"ok": True})
                elif path in ("/show", "/hide", "/toggle", "/refresh", "/quote", "/party", "/mascot", "/patrol", "/state", "/quit"):
                    outer.command_received.emit(path.lstrip("/"), payload)
                    self._send_json(200, {"ok": True})
                else:
                    self._send_json(404, {"ok": False, "error": "not found"})

        try:
            self._server = _QuietHTTPServer((self.host, self.port), Handler)
            self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
            self._thread.start()
            self.bound_ok = True
            return True
        except OSError:
            self.bound_ok = False
            return False

    def stop(self) -> None:
        if self._server is not None:
            try:
                self._server.shutdown()
                self._server.server_close()
            except Exception:
                pass
            self._server = None
