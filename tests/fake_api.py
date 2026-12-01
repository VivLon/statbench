"""A local stand-in for the Anthropic and OpenAI HTTP APIs, used to test the real SDK code paths offline.

For a request that offers the python tool and has no tool result yet, it asks for one tool call; once a tool
result is present it answers with text that quotes the tool output. A request without tools (the judge) gets a
JSON verdict. Every request body is appended to REQUESTS for the test to inspect.
"""
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

REQUESTS = []
CODE = "import os\nprint(sorted(os.listdir('.')))"
VERDICT = ('{"grade": "Right", "trap_detected": 1, "foil_explained": null, "unwarranted_objection": null, '
           '"rationale": "fake judge"}')


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, obj):
        data = json.dumps(obj).encode()
        self.send_response(200)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["content-length"])))
        REQUESTS.append({"path": self.path, "body": body})
        if self.path.endswith("/messages"):
            self._send(anthropic_reply(body))
        elif self.path.endswith("/chat/completions"):
            self._send(openai_reply(body))
        else:
            self.send_response(404)
            self.end_headers()


def anthropic_reply(body):
    msgs, model = body["messages"], body["model"]
    usage = {"input_tokens": 11, "output_tokens": 7}
    base = {"id": "msg_fake", "type": "message", "role": "assistant", "model": model, "stop_sequence": None,
            "usage": usage}
    if not body.get("tools"):
        return {**base, "content": [{"type": "text", "text": VERDICT}], "stop_reason": "end_turn"}
    last = msgs[-1]["content"]
    results = [b for b in last if isinstance(b, dict) and b.get("type") == "tool_result"] if isinstance(last, list) else []
    if not results:
        return {**base, "stop_reason": "tool_use", "content": [
            {"type": "text", "text": "Let me look at the files."},
            {"type": "tool_use", "id": "toolu_fake1", "name": "python", "input": {"code": CODE}}]}
    return {**base, "stop_reason": "end_turn",
            "content": [{"type": "text", "text": "Final answer. Tool said: " + str(results[0]["content"])}]}


def openai_reply(body):
    msgs, model = body["messages"], body["model"]
    base = {"id": "chatcmpl-fake", "object": "chat.completion", "created": 0, "model": model,
            "usage": {"prompt_tokens": 13, "completion_tokens": 5, "total_tokens": 18}}
    if not body.get("tools"):
        msg, fr = {"role": "assistant", "content": VERDICT}, "stop"
    elif msgs[-1]["role"] != "tool":
        msg = {"role": "assistant", "content": None, "tool_calls": [
            {"id": "call_fake1", "type": "function", "function": {"name": "python", "arguments": json.dumps({"code": CODE})}}]}
        fr = "tool_calls"
    else:
        msg, fr = {"role": "assistant", "content": "Final answer. Tool said: " + msgs[-1]["content"]}, "stop"
    return {**base, "choices": [{"index": 0, "message": msg, "finish_reason": fr}]}


def start(port=0):
    srv = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv
