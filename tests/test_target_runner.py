"""Unit tests for the generic per-target Docker runner & HTTP probe."""
from __future__ import annotations

from http.server import BaseHTTPRequestHandler, HTTPServer
import threading

from adapt.sandbox.target_runner import (
    _detect_entrypoint,
    discover_routes_and_params,
    probe_live_target,
)


def test_detect_entrypoint_python_and_node(tmp_path):
    (tmp_path / "app.py").write_text("from flask import Flask\napp = Flask(__name__)\napp.run(port=5050)\n", encoding="utf-8")
    cmd, port = _detect_entrypoint(str(tmp_path), "python")
    assert cmd == "python app.py"
    assert port == 5050

    node_dir = tmp_path / "node_app"
    node_dir.mkdir()
    (node_dir / "package.json").write_text('{"name":"demo"}', encoding="utf-8")
    ncmd, nport = _detect_entrypoint(str(node_dir), "node")
    assert "npm start" in (ncmd or "")
    assert nport == 3000


def test_discover_routes_and_params(tmp_path):
    (tmp_path / "app.py").write_text(
        "@app.route('/search')\ndef search():\n    q = request.args.get('q')\n    return q\n",
        encoding="utf-8",
    )
    routes, params = discover_routes_and_params(str(tmp_path))
    assert "/search" in routes
    assert "q" in params


def test_probe_live_target_detects_xss(tmp_path):
    import urllib.parse as up

    (tmp_path / "app.py").write_text("@app.route('/echo')\ndef echo(): q = request.args.get('q')\n", encoding="utf-8")

    class RawEchoHandler(BaseHTTPRequestHandler):
        def do_GET(self):
            if not self.path.startswith("/echo"):
                self.send_response(404)
                self.end_headers()
                return
            self.send_response(200)
            self.end_headers()
            self.wfile.write(up.unquote(self.path).encode("utf-8"))

        def log_message(self, *args):
            pass

    srv2 = HTTPServer(("127.0.0.1", 0), RawEchoHandler)
    t2 = threading.Thread(target=srv2.serve_forever, daemon=True)
    t2.start()
    try:
        res = probe_live_target(f"http://127.0.0.1:{srv2.server_address[1]}", str(tmp_path), "cross-site scripting")
        assert res["exploited"] is True
        assert res["kind"] == "xss"
        assert res["route"] == "/echo"
        assert res["param"] == "q"
    finally:
        srv2.shutdown()
        srv2.server_close()
