"""App trên Mac: trang chat chỉ mở trên chính máy này (127.0.0.1)."""
import json
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from . import cv, finds, images, products
from . import tasks as task_module
from .app import MAX_TEXT, TOO_LONG

PAGE = Path(__file__).with_name("app.html")
CSP = ("default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; connect-src 'self'; "
       "img-src 'self' data: blob:; frame-src 'self'; frame-ancestors 'none'")
CV_CSP = "default-src 'none'; style-src 'unsafe-inline'; frame-ancestors 'self'"  # chỉ app được nhúng để xem trước


def make_server(app, port):
    class Handler(BaseHTTPRequestHandler):
        def _allowed(self):
            # Chặn DNS rebinding và trang web khác gọi vào cổng này.
            port_now = self.server.server_port
            hosts = {f"127.0.0.1:{port_now}", f"localhost:{port_now}"}
            origin = self.headers.get("Origin")
            return self.headers.get("Host") in hosts and \
                (origin is None or origin in {f"http://{h}" for h in hosts})

        def _send(self, code, body, content_type="application/json; charset=utf-8", csp=CSP):
            data = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False).encode()
            self.send_response(code)
            for name, value in (("Content-Type", content_type), ("Content-Length", str(len(data))),
                                ("Content-Security-Policy", csp), ("X-Content-Type-Options", "nosniff"),
                                ("Cross-Origin-Resource-Policy", "same-origin"),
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
            query = {k: v[0] for k, v in parse_qs(url.query).items()}
            if url.path == "/api/conversations":
                return self._send(200, {"conversations": app.store.conversations(query.get("q", "")[:200]),
                                        "current": app.current_conversation()})
            if url.path.startswith("/api/image/"):
                file = images.path(url.path.rsplit("/", 1)[1])
                if not file or not file.exists():
                    return self._send(404, {"error": "image"})
                return self._send(200, file.read_bytes(), images.TYPES[file.suffix[1:]])
            if url.path.startswith("/cv/"):
                page = cv.page(app.store, url.path[4:])
                return self._send(200, page.encode(), "text/html; charset=utf-8", CV_CSP) if page else \
                    self._send(404, {"error": "cv"})
            if url.path == "/api/cv":
                return self._send(200, cv.overview(app.store, app.cv_busy))
            if url.path == "/api/finds":
                return self._send(200, {"jobs": finds.jobs(app.store), "apps": finds.applications(app.store), "cvs": cv.by_job(app.store), "deals": {**finds.deals(), "search": products.overview(app.store, app.product_busy)}})
            if url.path == "/api/state":
                try:
                    after = int(query.get("after", 0))
                    conversation = int(query["conversation"]) if "conversation" in query else None
                except ValueError:
                    return self._send(400, {"error": "query"})
                if conversation and not app.store.conversation(conversation):
                    return self._send(404, {"error": "conversation"})
                try:
                    tasks = [{"id": t["id"], "name": t.get("name", t["id"]), "enabled": bool(t.get("enabled")),
                              "running": t["id"] in app.running}
                             for t in task_module.load_tasks()]
                except task_module.TaskConfigError:
                    tasks = []
                app.web_seen = time.time()
                # Đọc trạng thái bận trước tin nhắn để không báo xong khi câu trả lời chưa kịp hiện.
                live = app.live(conversation)
                busy = app.pending[conversation] > 0 if conversation else bool(app.running)
                return self._send(200, {"messages": app.store.messages_after(after, conversation), "tasks": tasks,
                                        "live": live, "busy": busy, "status": app.status_text(), "usage": app.usage()})
            self._send(404, {"error": "not found"})

        def do_POST(self):
            if not self._allowed() or self.headers.get("X-Aura") != "1":
                return self._send(403, {"error": "forbidden"})
            try:
                length = int(self.headers.get("Content-Length", 0))
                if not 0 < length <= (50_000_000 if self.path == "/api/send" else 1_000_000):
                    raise ValueError
                body = json.loads(self.rfile.read(length))
                conversation, text = body.get("conversation"), body.get("text", "")
                if not isinstance(text, str) or not (conversation is None or type(conversation) is int):
                    raise ValueError
            except (ValueError, AttributeError):
                return self._send(400, {"error": "body"})
            if conversation is not None and not app.store.conversation(conversation):
                return self._send(404, {"error": "conversation"})
            if self.path in ("/api/job", "/api/apply", "/api/deal", "/api/product", "/api/sites"):
                try:
                    if self.path == "/api/job":
                        finds.mark_job(app.store, text, body.get("mark"))
                    elif self.path == "/api/apply":
                        finds.change_application(app.store, body)
                    elif self.path == "/api/sites":
                        finds.choose_sites(body.get("sites"))
                    elif self.path == "/api/product":
                        if body.get("action") == "search":
                            app.search_products(body)
                        elif body.get("action") == "track":
                            products.track(app.store, body.get("links"))
                        elif not app.product_busy:
                            products.clear(app.store)
                    else:
                        finds.change_deal(body)
                except finds.FindError as e:
                    return self._send(422, {"error": str(e)})
                return self._send(200, {"ok": True})
            if self.path == "/api/cv":
                try:
                    if body.get("action") == "analyze":
                        return self._send(200, {"id": app.analyze_cv(body.get("id"))})
                    return self._send(200, {"id": cv.change(app.store, body)})
                except cv.CvError as e:
                    return self._send(422, {"error": str(e)})
            if self.path == "/api/stop":
                return self._send(200, {"stopped": app.cancel(lambda turn: turn.conversation == conversation)})
            if self.path == "/api/send" and len(text.strip()) > MAX_TEXT:
                return self._send(413, {"error": TOO_LONG})
            if self.path == "/api/send" and (text.strip() or body.get("images")):
                try:
                    names = images.save(images.decode(body.get("images") or []))
                except images.ImageError as e:
                    return self._send(422, {"error": str(e)})
                return self._send(200, {"conversation": app.handle_text(text, "mac", conversation, names)})
            if self.path == "/api/model" and app.set_model(text):
                return self._send(200, {"ok": True})
            if self.path == "/api/rename" and conversation and text.strip():
                app.store.rename_conversation(conversation, text)
                return self._send(200, {"ok": True})
            if self.path == "/api/delete" and conversation:
                if app.pending[conversation] > 0:
                    return self._send(409, {"error": "busy"})
                app.delete_conversation(conversation)
                return self._send(200, {"ok": True})
            self._send(400, {"error": "request"})

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    server.daemon_threads = True
    return server
