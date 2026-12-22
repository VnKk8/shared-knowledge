"""The check has to run at work before anything is installed, so it is tested as a command, against a small server."""
import json
import socket
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

SCRIPT = Path(__file__).parent.parent / "check_embeddings.py"
KEY = "made-up-key-123"


@pytest.fixture
def model():
    """An embedding model that puts sentence n and its partner in the same place."""
    seen = []

    class Handler(BaseHTTPRequestHandler):
        size, status, twist = 1024, 200, 0

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            seen.append((self.path, self.headers.get("Authorization"), body))
            data = []
            for i, _ in enumerate(body["input"]):
                n = i % 10
                if len(body["input"]) == 20 and i >= 10 and n < self.twist:
                    n += 100  # this partner is far away from its sentence
                data.append({"index": i, "embedding": [1.0 if k == n else 0.0 for k in range(self.size)]})
            data.reverse()  # the order in the answer is not promised, only the index
            out = json.dumps({"data": data}).encode()
            self.send_response(self.status)
            self.send_header("Content-Length", str(len(out)))
            self.end_headers()
            self.wfile.write(out)

        def log_message(self, *_):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    Handler.url, Handler.seen = f"http://127.0.0.1:{server.server_port}/v1", seen
    yield Handler
    server.shutdown()


def run(url, key=KEY):
    env = {"EMBEDDING_URL": url, "EMBEDDING_API_KEY": key, "PYTHONIOENCODING": "utf-8", "SYSTEMROOT": "C:\\Windows"}
    done = subprocess.run([sys.executable, str(SCRIPT)], env=env, capture_output=True, encoding="utf-8", timeout=30)
    return done.returncode, done.stdout + done.stderr


def test_prints_size_and_speed(model):
    code, out = run(model.url)
    assert code == 0, out
    assert "size 1024 ok" in out
    assert "1 text" in out and "32 texts" in out and "2000 characters" in out
    assert model.seen[0][0] == "/v1/embeddings" and model.seen[0][1] == f"Bearer {KEY}"
    assert model.seen[0][2] | {"input": []} == {"model": "embedding", "input": [], "encoding_format": "float"}, "exactly what Mem0 sends"


def test_address_with_embeddings_at_the_end(model):
    assert run(model.url + "/embeddings")[0] == 0
    assert model.seen[0][0] == "/v1/embeddings"


def test_wrong_size(model):
    model.size = 768
    code, out = run(model.url)
    assert code == 1 and "expected 1024, got 768" in out


def test_wrong_key(model):
    model.status = 401
    code, out = run(model.url)
    assert code == 1 and "EMBEDDING_API_KEY" in out and KEY not in out


def test_nobody_answers():
    with socket.create_server(("127.0.0.1", 0)) as server:
        def hang_up():
            server.accept()[0].close()
        threading.Thread(target=hang_up, daemon=True).start()
        code, out = run(f"http://127.0.0.1:{server.getsockname()[1]}/v1")
    assert code == 1 and "EMBEDDING_URL" in out and "Traceback" not in out


@pytest.mark.parametrize("twist, code", [(0, 0), (2, 0), (3, 1)])
def test_same_meaning(model, twist, code):
    model.twist = twist
    got, out = run(model.url)
    assert got == code and f"same meaning found: {10 - twist} of 10" in out
