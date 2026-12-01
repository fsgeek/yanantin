"""The Tessera pilot key must reach only the API host, never a redirect target.

Tessera answers a receipt download with a 303 to a presigned S3 link; urllib follows it.
Reported by Tessera via levadura, 2026-12-01 (docs/requests/2026-12-01-from-levadura-*).
"""

import importlib.util
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _load():
    spec = importlib.util.spec_from_file_location("tessera_receipt", ROOT / "deploy/tessera_receipt.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _serve(handler):
    srv = HTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


def test_key_not_forwarded_across_redirect(tmp_path):
    seen = {}

    class Target(BaseHTTPRequestHandler):
        def do_GET(self):
            seen["target_key"] = self.headers.get("x-api-key")
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"receipt")

        def log_message(self, *a):
            pass

    target = _serve(Target)

    class Api(BaseHTTPRequestHandler):
        def do_GET(self):
            seen["api_key"] = self.headers.get("x-api-key")
            self.send_response(303)
            self.send_header("Location", f"http://127.0.0.1:{target.server_port}/receipt")
            self.end_headers()

        def log_message(self, *a):
            pass

    api = _serve(Api)
    mod = _load()
    key = tmp_path / "key"
    key.write_text("fake-key\n")
    mod.KEY_FILE = key
    try:
        code, body = mod._call(f"http://127.0.0.1:{api.server_port}/r")
    finally:
        api.shutdown()
        target.shutdown()

    assert (code, body) == (200, b"receipt")
    assert seen["api_key"] == "fake-key"
    assert seen["target_key"] is None
