"""Talks to the service, for the commands that run beside it (import, measurement)."""
import json
import os
import urllib.error
import urllib.request


class Stopped(Exception):
    """It makes no sense to go on: the service is away, or it does not know us."""


class Client:
    def __init__(self, url: str, key: str):
        self.url, self.key = url.rstrip("/"), key
        self._open = urllib.request.build_opener(urllib.request.ProxyHandler({})).open  # an internal address, never through a proxy

    @classmethod
    def from_environment(cls) -> "Client":
        if not os.environ.get("KNOWLEDGE_KEY"):
            raise Stopped("KNOWLEDGE_KEY is not set")
        return cls(os.environ.get("KNOWLEDGE_URL") or "http://127.0.0.1:8100", os.environ["KNOWLEDGE_KEY"])

    def call(self, method: str, path: str, body: dict | None = None) -> tuple[int, dict]:
        request = urllib.request.Request(self.url + path, None if body is None else json.dumps(body).encode(), {"Authorization": f"Bearer {self.key}"}, method=method)
        try:
            with self._open(request, timeout=60) as answer:
                status, text = answer.status, answer.read()
        except urllib.error.HTTPError as e:
            status, text = e.code, e.read()
        except OSError as e:
            raise Stopped(f"{self.url} does not answer ({getattr(e, 'reason', e)})") from None
        try:
            content = json.loads(text) if text else {}
        except ValueError:
            raise Stopped(f"{self.url} is not the knowledge service, it answers {status} and no JSON") from None
        if status in (400, 401) or status >= 500:
            raise Stopped(f"{self.url} answers {status}: {content.get('error')}")
        return status, content
