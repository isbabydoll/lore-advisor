"""本地网页服务，浏览器里查设定、审文案，不用碰终端。

只用 Python 标准库，不装任何包。
启动：python scripts/web.py
打开：浏览器访问 http://127.0.0.1:8765
"""
import json
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent))

from audit import audit
from chat import chat, clear_history, load_history
from query import INDEX_FILE, build_bm25, cite, search

PAGE = ROOT / "web" / "index.html"
PORT = 8080

_chunks = None
_model = None


def get_index():
    global _chunks, _model
    if _chunks is None:
        if not INDEX_FILE.exists():
            return None, None
        _chunks = json.loads(INDEX_FILE.read_text(encoding="utf-8"))
        _model = build_bm25(_chunks)
    return _chunks, _model


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        pass

    def cors_headers(self):
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")

    def do_OPTIONS(self):
        self.send_response(204)
        self.cors_headers()
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_HEAD(self):
        self.send_response(200)
        self.cors_headers()
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.end_headers()

    def send_json(self, data, status=200):
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.cors_headers()
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def send_page(self):
        if not PAGE.exists():
            self.send_error(404, "页面文件缺失")
            return
        body = PAGE.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.cors_headers()
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        parsed = urlparse(self.path)
        if parsed.path == "/api/history":
            self.send_json({"items": load_history()})
        elif parsed.path == "/api/query":
            question = parse_qs(parsed.query).get("q", [""])[0]
            chunks, model = get_index()
            if chunks is None:
                self.send_json({"error": "索引还没建，先在终端跑一次 build_index.py"})
                return
            if not question.strip():
                self.send_json({"items": []})
                return
            hits = search(question, chunks, model, 5)
            items = [
                {"source": cite(chunk), "text": chunk["text"].strip()}
                for _, chunk in hits
            ]
            self.send_json({"items": items})
        else:
            self.send_page()

    def do_POST(self):
        parsed = urlparse(self.path)

        if parsed.path == "/api/chat":
            length = int(self.headers.get("Content-Length", 0))
            raw = self.rfile.read(length).decode("utf-8")
            try:
                payload = json.loads(raw)
                question = payload.get("question", "").strip()
            except (ValueError, KeyError):
                self.send_json({"error": "请求格式不对"}, 400)
                return
            if not question:
                self.send_json({"error": "先写点问题"}, 400)
                return
            self.send_json(chat(question))
            return

        if parsed.path == "/api/clear":
            clear_history()
            self.send_json({"ok": True})
            return

        if parsed.path != "/api/audit":
            self.send_error(404)
            return
        length = int(self.headers.get("Content-Length", 0))
        raw = self.rfile.read(length).decode("utf-8")
        try:
            payload = json.loads(raw)
            content = payload.get("text", "")
        except (ValueError, KeyError):
            self.send_json({"error": "请求格式不对"}, 400)
            return
        if not content.strip():
            self.send_json({"error": "先写点文案再检查"}, 400)
            return
        self.send_json(audit(content))


def main():
    server = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    print(f"网页已开，浏览器访问 http://127.0.0.1:{PORT}")
    print("关掉服务按 Ctrl+C")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n服务已关")
        server.shutdown()


if __name__ == "__main__":
    main()
