"""A local stand-in for the model: it keeps every request the command line sends and answers
from a script. Nothing leaves the computer and nothing is billed, so what arrives here is the
effective manifest of a run: the prompts, tool catalog and listings the model would have seen."""

import http.server
import json
import threading

# Not a credential: it only tells this endpoint's requests apart from a real sign-in's.
API_KEY = "offline-trial-no-account"


def reply_events(model, number, reply):
    """One scripted reply as the server-sent events of the Messages API."""
    usage = {"input_tokens": 0, "output_tokens": 0, "cache_read_input_tokens": 0,
             "cache_creation_input_tokens": 0, **reply.get("usage", {})}
    if "tool" in reply:
        block = {"type": "tool_use", "id": f"toolu_offline_{number}", "name": reply["tool"], "input": {}}
        delta = {"type": "input_json_delta", "partial_json": json.dumps(reply.get("input", {}))}
        stop = "tool_use"
    else:
        block = {"type": "text", "text": ""}
        delta = {"type": "text_delta", "text": reply.get("text", "Done.")}
        stop = "end_turn"
    message = {"id": f"msg_offline_{number}", "type": "message", "role": "assistant",
               "model": reply.get("model", model), "content": [], "stop_reason": None, "stop_sequence": None,
               "usage": {**usage, "output_tokens": 0}}
    return [("message_start", {"message": message}),
            ("content_block_start", {"index": 0, "content_block": block}),
            ("content_block_delta", {"index": 0, "delta": delta}),
            ("content_block_stop", {"index": 0}),
            ("message_delta", {"delta": {"stop_reason": stop, "stop_sequence": None},
                               "usage": {"output_tokens": usage["output_tokens"]}}),
            ("message_stop", {})]


class Model:
    """Serves one attempt on a loopback port of its own. `over` is set when a stop limit or a
    request for another model ends the attempt; `why` says which."""

    def __init__(self, model, script=(), max_replies=24, max_tool_requests=40):
        self.model, self.script = model, list(script)
        self.max_replies, self.max_tool_requests = max_replies, max_tool_requests
        self.requests, self.replies, self.tool_calls = [], 0, {}
        self.over, self.why = threading.Event(), None
        self.accept = None  # asked about the first request, before any reply
        self._lock = threading.Lock()
        outer = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def do_HEAD(self):
                self.send_response(200)
                self.end_headers()

            def do_POST(self):
                outer._answer(self)

        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        self.port = self.server.server_address[1]

    def __enter__(self):
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        return self

    def __exit__(self, *_):
        self.server.shutdown()
        self.server.server_close()

    def stop(self, why):
        if not self.over.is_set():
            self.why = why
            self.over.set()

    def _send(self, handler, status, kind, body):
        handler.send_response(status)
        handler.send_header("content-type", kind)
        handler.send_header("content-length", str(len(body)))
        handler.end_headers()
        handler.wfile.write(body)

    def _refuse(self, handler, status, message):
        error = {"type": "error", "error": {"type": "invalid_request_error", "message": message}}
        self._send(handler, status, "application/json", json.dumps(error).encode())

    def _answer(self, handler):
        body = handler.rfile.read(int(handler.headers.get("content-length", 0)))
        path = handler.path.split("?")[0]
        if handler.headers.get("x-api-key") != API_KEY or path not in ("/v1/messages", "/v1/messages/count_tokens"):
            return self._refuse(handler, 404, "not served here")
        if path.endswith("count_tokens"):
            return self._send(handler, 200, "application/json", b'{"input_tokens": 0}')
        request = json.loads(body)
        with self._lock:
            self.requests.append({"body": request, "betas": handler.headers.get("anthropic-beta", "")})
            if request.get("model") != self.model:
                self.stop("drift:model")
            elif len(self.requests) == 1 and self.accept and not self.accept(self.requests[0]):
                self.stop("drift:manifest")
            elif self.replies >= self.max_replies:
                self.stop("limit:model-replies")
            if self.over.is_set():
                return self._refuse(handler, 400, "the attempt is over")
            reply = self.script[self.replies] if self.replies < len(self.script) else {}
            self.replies += 1
            if "tool" in reply:
                if sum(self.tool_calls.values()) >= self.max_tool_requests:
                    self.stop("limit:tool-requests")
                    return self._refuse(handler, 400, "the attempt is over")
                self.tool_calls[reply["tool"]] = self.tool_calls.get(reply["tool"], 0) + 1
            if reply.get("model", self.model) != self.model:
                self.stop("drift:model")
            number = self.replies
        if "error" in reply:  # a provider failure the command line may send the request again after
            error = {"type": "error", "error": {"type": "overloaded_error", "message": "scripted failure"}}
            return self._send(handler, reply["error"], "application/json", json.dumps(error).encode())
        events = "".join(f"event: {name}\ndata: {json.dumps({'type': name, **data})}\n\n"
                         for name, data in reply_events(self.model, number, reply))
        self._send(handler, 200, "text/event-stream", events.encode())
