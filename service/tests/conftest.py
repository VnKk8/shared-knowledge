"""A PostgreSQL of our own for the tests, and the service as a real program."""
import glob
import http.client
import itertools
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager

import psycopg
import pytest
from psycopg_pool import ConnectionPool

from knowledge import admin, settings
from knowledge.store import Store
from stand_in import Embeddings

BIN = sorted(glob.glob("/usr/lib/postgresql/*/bin"))[-1]
AS_POSTGRES = ["runuser", "-u", "postgres", "--"] if os.geteuid() == 0 else []  # PostgreSQL refuses to run as root


def free_port() -> int:
    with socket.create_server(("127.0.0.1", 0)) as s:
        return s.getsockname()[1]


class Postgres:
    """A server in a temporary folder."""

    def __init__(self, locale="C.UTF-8"):
        self.folder, self.port = tempfile.mkdtemp(prefix="knowledge-"), free_port()
        if AS_POSTGRES:
            shutil.chown(self.folder, "postgres")
        self.run("initdb", "-D", f"{self.folder}/data", "-U", "postgres", "-A", "trust", "-N",
                 f"--locale={locale}", "--encoding=UTF8")
        self.start()

    def run(self, program, *args) -> str:
        done = subprocess.run([*AS_POSTGRES, f"{BIN}/{program}", *args], capture_output=True, text=True, cwd="/tmp", timeout=60)
        assert done.returncode == 0, f"{program}: {done.stderr[-2000:]}"
        return done.stdout

    def start(self):
        options = f"-p {self.port} -k {self.folder} -h 127.0.0.1 -c fsync=off -c full_page_writes=off -c max_connections=60"
        self.run("pg_ctl", "-D", f"{self.folder}/data", "-l", f"{self.folder}/log", "-w", "-o", options, "start")

    def stop(self):
        self.run("pg_ctl", "-D", f"{self.folder}/data", "-m", "immediate", "-w", "stop")

    def url(self, name="postgres", user="postgres") -> str:
        return f"postgresql://{user}:made-up@127.0.0.1:{self.port}/{name}"

    def remove(self):
        self.stop()
        shutil.rmtree(self.folder)


class Database:
    """One database on it, with teams and keys."""

    def __init__(self, server: Postgres, name: str):
        self.server, self.name = server, name
        self.admin = psycopg.connect(server.url(name), autocommit=True)
        self.open = []

    def service(self) -> psycopg.Connection:
        self.open.append(psycopg.connect(self.server.url(self.name, "service")))
        return self.open[-1]

    @contextmanager
    def acting(self, client: str, team: str):
        with psycopg.connect(self.server.url(self.name, "service")) as conn:
            conn.execute("SELECT enter(%s, %s)", [client, team])
            yield conn

    def settings(self, **more) -> settings.Settings:
        return settings.load({
            "KNOWLEDGE_DB_HOST": "127.0.0.1", "KNOWLEDGE_DB_PORT": str(self.server.port), "KNOWLEDGE_DB_NAME": self.name,
            "KNOWLEDGE_SERVICE_PASSWORD": "made-up", "KNOWLEDGE_MEM0_PASSWORD": "made-up",
            "EMBEDDING_URL": "http://127.0.0.1:9/v1", **more})

    def one(self, query, *args):
        return self.admin.execute(query, args).fetchone()[0]

    def dump(self) -> str:
        return self.server.run("pg_dump", "-p", str(self.server.port), "-h", "127.0.0.1", "-U", "postgres", self.name)

    def close(self):
        for conn in self.open:
            conn.close()
        self.admin.close()


KEYS: dict[str, str] = {}
CLIENTS = [("bot-a", ["a"], {}), ("bot-b", ["b"], {}), ("bot-c", ["c"], {}), ("qa-a", ["a"], {"may_remove": True}),
           ("qa-b", ["b"], {"may_remove": True}), ("plug-a", ["a"], {"may_check": True}), ("hive", ["a", "b", "c"], {})]
numbers = itertools.count()


def fill(server: Postgres, name: str) -> dict[str, str]:
    keys = {}
    with psycopg.connect(server.url(), autocommit=True) as conn:
        conn.execute(f"CREATE DATABASE {name}")
    with psycopg.connect(server.url(name), autocommit=True) as conn:
        admin.init(conn, "made-up", "made-up", "embedding", 1024)
        for team in "abc":
            admin.add_team(conn, team, f"Team {team.upper()}")
        for client, teams, may in CLIENTS:
            keys[client] = admin.add_client(conn, client, client, teams, **may)
    return keys


@pytest.fixture(scope="session")
def server():
    server = Postgres()
    try:
        KEYS.update(fill(server, "pattern"))
        yield server
    finally:
        server.remove()


@pytest.fixture
def db(server):
    name = f"test_{next(numbers)}"
    with psycopg.connect(server.url(), autocommit=True) as conn:
        conn.execute(f"CREATE DATABASE {name} TEMPLATE pattern")
    db = Database(server, name)
    yield db
    db.close()


PAGE = {"proof": "page", "link": "/cart", "quote": "At most 20 pieces"}


class Api:
    """The real program, started like at work."""

    @staticmethod
    def environment(db, embeddings) -> dict[str, str]:
        s = db.settings()
        return os.environ | {
            "KNOWLEDGE_DB_HOST": s.db_host, "KNOWLEDGE_DB_PORT": str(s.db_port), "KNOWLEDGE_DB_NAME": s.db_name, "KNOWLEDGE_SERVICE_PASSWORD": "made-up",
            "KNOWLEDGE_MEM0_PASSWORD": "made-up", "EMBEDDING_URL": embeddings.url, "KNOWLEDGE_PORT": str(free_port())}

    def __init__(self, db, embeddings, folder, **env):
        env = self.environment(db, embeddings) | env
        self.port, self.path = int(env["KNOWLEDGE_PORT"]), folder / f"api-{db.name}.log"
        with open(self.path, "w") as log:
            self.process = subprocess.Popen([sys.executable, "-m", "knowledge.api"], env=env, stdout=log, stderr=log)
        for _ in range(200):
            try:
                self.call("GET", "/health", key=None)
                return
            except OSError:
                assert self.process.poll() is None, self.log()
                time.sleep(0.05)
        raise AssertionError(self.log())

    def raw(self, method, path, body=b"", headers=None):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=15)
        try:
            c.request(method, path, body, headers or {})
            answer = c.getresponse()
            return answer.status, answer.read().decode()
        finally:
            c.close()

    def call(self, method, path, body=None, key="bot-a", team=None):
        headers = ({"Authorization": f"Bearer {KEYS.get(key, key)}"} if key else {}) | ({"X-Team": team} if team else {})
        status, text = self.raw(method, path, b"" if body is None else json.dumps(body).encode(), headers)
        return status, json.loads(text) if text else None

    def save(self, text, about="screen:/cart", /, **more):
        rest = {k: more.pop(k) for k in ("key", "team") if k in more}
        return self.call("POST", "/v1/entries", {"kind": "behaviour", "text": text, "about": about, "proof": PAGE} | more, **rest)

    def log(self):
        return self.path.read_text()

    def stop(self):
        self.process.terminate()
        self.process.wait(15)


@pytest.fixture
def store(db):
    with ConnectionPool(db.server.url(db.name, "service"), min_size=1, max_size=10, timeout=5) as pool:
        yield Store(pool)


@pytest.fixture
def embeddings():
    e = Embeddings()
    yield e
    e.stop()
