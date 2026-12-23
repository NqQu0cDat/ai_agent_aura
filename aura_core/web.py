"""App trên Mac: trang chat chỉ mở trên chính máy này (127.0.0.1)."""
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from . import tasks as task_module

PAGE = Path(__file__).with_name("app.html")
CSP = "default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; connect-src 'self'; frame-ancestors 'none'"


def make_server(app, port):
    class Handler(BaseHTTPRequestHandler):
        def _allowed(self):
            # Chặn DNS rebinding và trang web khác gọi vào cổng này.
            port_now = self.server.server_port
            hosts = {f"127.0.0.1:{port_now}", f"localhost:{port_now}"}
            origin = self.headers.get("Origin")
            return self.headers.get("Host") in hosts and \
                (origin is None or origin in {f"http://{h}" for h in hosts})

        def _send(self, code, body, content_type="application/json; charset=utf-8"):
            data = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False).encode()
            self.send_response(code)
            for name, value in (("Content-Type", content_type), ("Content-Length", str(len(data))),
                                ("Content-Security-Policy", CSP), ("X-Content-Type-Options", "nosniff"),
                                ("Cache-Control", "no-store")):
                self.send_header(name, value)
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            url = urlparse(self.path)
            if not self._allowed():
                return self._send(403, {"error": "forbidden"})
            if url.path == "/":
                return self._send(200, PAGE.read_bytes(), "text/html; charset=utf-8")
            if url.path == "/api/state":
                try:
                    after = int(parse_qs(url.query).get("after", ["0"])[0])
                except ValueError:
                    return self._send(400, {"error": "after"})
                try:
                    tasks = [{"id": t["id"], "name": t.get("name", t["id"]), "enabled": bool(t.get("enabled"))}
                             for t in task_module.load_tasks()]
                except task_module.TaskConfigError:
                    tasks = []
                return self._send(200, {"messages": app.store.messages_after(after), "tasks": tasks,
                                        "busy": app.busy or not app.jobs.empty(), "status": app.status_text()})
            self._send(404, {"error": "not found"})

        def do_POST(self):
            if not self._allowed() or self.headers.get("X-Aura") != "1":
                return self._send(403, {"error": "forbidden"})
            if self.path != "/api/send":
                return self._send(404, {"error": "not found"})
            try:
                length = int(self.headers.get("Content-Length", 0))
                if not 0 < length <= 65536:
                    raise ValueError
                text = json.loads(self.rfile.read(length))["text"]
                if not isinstance(text, str):
                    raise ValueError
            except (ValueError, KeyError, TypeError):
                return self._send(400, {"error": "text"})
            app.handle_text(text, "mac")
            self._send(200, {"ok": True})

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    server.daemon_threads = True
    return server
