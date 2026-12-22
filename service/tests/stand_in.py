"""A stand-in for the embedding model: words that are the same, or mean the same, give similar numbers.

Alone it runs with: python stand_in.py 9000
"""
import hashlib
import json
import math
import re
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

# Words that mean the same to the stand-in.
SAME = {"coupon": "voucher", "discount": "voucher", "code": "voucher", "refused": "rejected", "denied": "rejected",
        "purchase": "order", "bought": "order", "basket": "cart", "twice": "again", "second": "again"}


def numbers_of(text: str, size: int) -> list[float]:
    out = [0.0] * size
    for word in re.findall(r"\w+", text.lower()):
        word = SAME.get(word, word)
        for i in range(4):
            h = int.from_bytes(hashlib.md5(f"{word}{i}".encode()).digest()[:8], "big")
            out[h % size] += 1 if h & (1 << 40) else -1
    length = math.hypot(*out) or 1
    return [x / length for x in out]


class Embeddings:
    """Answers like an OpenAI-compatible server. When it is down it takes the connection and never answers."""

    def __init__(self, host="127.0.0.1", port=0):
        self.seen, self.size, self.other, self.awake = [], 1024, False, threading.Event()
        self.refuses, self.code, self.garbage = None, 400, None  # a word or "" for every text, with which status, and an answer that is no answer
        self.awake.set()
        me = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                if not me.awake.is_set():
                    me.awake.wait(60)
                    self.close_connection = True
                    return
                me.seen.append(body)
                texts = [body["input"]] if isinstance(body["input"], str) else body["input"]
                refused = me.refuses is not None and any(me.refuses in t for t in texts)
                out = json.dumps({"object": "list", "model": body["model"], "usage": {"prompt_tokens": 1, "total_tokens": 1},
                                  "data": [{"object": "embedding", "index": i, "embedding": numbers_of(t[::-1] if me.other else t, me.size)}
                                           for i, t in enumerate(texts)]}).encode()
                out = out if me.garbage is None else me.garbage
                self.send_response(me.code if refused else 200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(out)))
                self.end_headers()
                self.wfile.write(out)

            def log_message(self, *_):
                pass

        self.http = ThreadingHTTPServer((host, port), Handler)
        self.http.daemon_threads = True
        self.url = f"http://127.0.0.1:{self.http.server_port}/v1"
        threading.Thread(target=self.http.serve_forever, args=(0.02,), daemon=True).start()

    def down(self):
        self.awake.clear()

    def up(self):
        self.awake.set()

    def stop(self):
        self.up()
        self.http.shutdown()


if __name__ == "__main__":
    Embeddings("0.0.0.0", int(sys.argv[1]))
    threading.Event().wait()
