# -*- coding: utf-8 -*-
"""一个极简的 OpenAI 兼容接口，用来离线测试大模型兜底逻辑。

启动：python tests/mock_llm.py
默认监听 http://127.0.0.1:8899/v1
- GET  /v1/models            返回模型列表
- POST /v1/chat/completions  固定返回 {"answer":["B"],"reason":"mock 大模型作答"}
- GET  /count                返回被调用次数（便于确认“没搜到才调用”）
"""
import json
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PORT = int(sys.argv[1]) if len(sys.argv) > 1 else 8899
STATE = {"count": 0, "last_question": ""}
LOCK = threading.Lock()


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):
        pass

    def _json(self, obj, status=200):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):  # noqa: N802
        if self.path.startswith("/v1/models"):
            self._json({"object": "list", "data": [{"id": "mock-chat", "object": "model"}]})
            return
        if self.path.startswith("/count"):
            self._json(dict(STATE))
            return
        self._json({"error": "not found"}, 404)

    def do_POST(self):  # noqa: N802
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length) if length else b"{}"
        try:
            payload = json.loads(raw.decode("utf-8", "ignore"))
        except json.JSONDecodeError:
            payload = {}
        if self.path.startswith("/v1/chat/completions"):
            messages = payload.get("messages") or []
            question = ""
            for message in messages:
                if message.get("role") == "user":
                    question = str(message.get("content") or "")
            with LOCK:
                STATE["count"] += 1
                STATE["last_question"] = question[:200]
            content = json.dumps(
                {"answer": ["B"], "reason": "mock 大模型作答"}, ensure_ascii=False
            )
            self._json(
                {
                    "id": "mock-1",
                    "object": "chat.completion",
                    "model": payload.get("model") or "mock-chat",
                    "choices": [
                        {
                            "index": 0,
                            "message": {"role": "assistant", "content": content},
                            "finish_reason": "stop",
                        }
                    ],
                    "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
                }
            )
            return
        self._json({"error": "not found"}, 404)


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        try:
            sys.stdout.reconfigure(encoding="utf-8")
        except Exception:  # noqa: BLE001
            pass
    server = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    print(f"mock LLM listening on http://127.0.0.1:{PORT}/v1")
    server.serve_forever()
