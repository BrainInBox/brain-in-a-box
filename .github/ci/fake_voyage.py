"""A stand-in for the Voyage API, for CI only: no key, no network, no cost.

Embeddings are hashed bags of words (1024 dims, unit length), so two texts that
share words land close together and a vector query ranks the page that talks
about it first. That is enough to prove the vector path end to end: pgvector
loads, vectors are written, and a query is answered from them.

    python fake_voyage.py 8899 [MOOD]      # serves http://127.0.0.1:8899/v1

MOOD is a file read at each request, so that the service changes its mind while it runs: 401 (a key
refused) or 429 (no credit left) is answered as Voyage does, mute never answers, anything else is well.
A key after it ("401 <key>") says whose requests: the others are answered well.
"""
import hashlib
import json
import math
import re
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from socketserver import TCPServer

DIMS = 1024
REFUSALS = {"401": "Provided API key is invalid.",
            "429": "You have exceeded your quota: please check your plan and billing details."}


def embed(text, dims=DIMS):
    v = [0.0] * dims
    for word in re.findall(r"\w+", text.lower()):
        h = int.from_bytes(hashlib.sha256(word.encode()).digest()[:8], "big")
        v[h % dims] += 1.0 if (h >> 32) & 1 else -1.0
    n = math.sqrt(sum(x * x for x in v)) or 1.0
    return [x / n for x in v]


class Handler(BaseHTTPRequestHandler):
    def _send(self, code, body):
        data = json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
        path = self.path.rstrip("/")
        mood, _, key = self.server.mood().partition(" ")
        if key and self.headers.get("Authorization") != "Bearer " + key:
            mood = ""
        if mood == "mute":
            print("[fake-voyage] mute", flush=True)
            time.sleep(600)
        if mood in REFUSALS:
            print(f"[fake-voyage] {mood} {path}", flush=True)
            return self._send(int(mood), {"detail": REFUSALS[mood]})
        if path.endswith("/embeddings"):
            inputs = body.get("input") or []
            if isinstance(inputs, str):
                inputs = [inputs]
            # Like Voyage: a request without a model or a bearer key is refused, so a broken
            # key check in install.ps1 cannot pass against this stand-in.
            if not inputs or not body.get("model") or not (self.headers.get("Authorization") or "").startswith("Bearer "):
                print(f"[fake-voyage] 400 embeddings {body.get('model')}", flush=True)
                return self._send(400, {"detail": "bad request"})
            dims = int(body.get("output_dimension") or body.get("dimensions") or DIMS)
            data = [{"object": "embedding", "index": i, "embedding": embed(t, dims)} for i, t in enumerate(inputs)]
            tokens = sum(len(t.split()) for t in inputs)
            print(f"[fake-voyage] embeddings n={len(inputs)} dims={dims} model={body.get('model')}", flush=True)
            return self._send(200, {"object": "list", "data": data, "model": body.get("model"),
                                    "usage": {"total_tokens": tokens}})
        if path.endswith("/rerank"):
            q = embed(body.get("query") or "")
            docs = body.get("documents") or []
            scores = [sum(a * b for a, b in zip(q, embed(d if isinstance(d, str) else json.dumps(d)))) for d in docs]
            order = sorted(range(len(docs)), key=lambda i: -scores[i])[: int(body.get("top_k") or len(docs))]
            print(f"[fake-voyage] rerank n={len(docs)}", flush=True)
            return self._send(200, {"object": "list", "model": body.get("model"),
                                    "data": [{"index": i, "relevance_score": max(scores[i], 0.0)} for i in order],
                                    "usage": {"total_tokens": 1}})
        print(f"[fake-voyage] 404 {self.path}", flush=True)
        self._send(404, {"detail": "not found"})

    def log_message(self, *_):
        pass


class Server(ThreadingHTTPServer):
    # gbrain embeds in parallel: the default backlog of 5 refuses connections (ECONNREFUSED).
    request_queue_size = 128
    daemon_threads = True
    mood_file = None

    def server_bind(self):
        # HTTPServer's own also asks the network who 127.0.0.1 is: half a minute at times on GitHub's Macs, and
        # macOS leaves a caller waiting at a port that does not listen yet.
        TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address

    def mood(self):
        try:
            with open(self.mood_file or "", encoding="utf-8-sig") as f:
                return f.read().strip()
        except OSError:
            return ""


if __name__ == "__main__":
    server = Server(("127.0.0.1", int(sys.argv[1]) if len(sys.argv) > 1 else 8899), Handler)
    server.mood_file = sys.argv[2] if len(sys.argv) > 2 else None
    server.serve_forever()
