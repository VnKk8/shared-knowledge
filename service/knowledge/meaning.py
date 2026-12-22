"""The only file that knows Mem0. It keeps a copy of every living entry and finds what means the same.

Our tables are the truth. If Mem0 is empty or behind, the worker fills it again from them.
"""
import logging
import math
import os
import tempfile
import threading
import time

os.environ["MEM0_TELEMETRY"] = "False"  # both are read when Mem0 is imported
os.environ.setdefault("MEM0_DIR", os.path.join(tempfile.gettempdir(), "mem0"))

import openai
import psycopg
from mem0 import Memory
from psycopg_pool import ConnectionPool

from .admin import WORKER_LOCK
from .settings import Settings
from .store import ALIVE, Caller, Store

log = logging.getLogger(__name__)
EVERYBODY = "for everybody"  # a mark on an entry in Mem0. A limited one has "for a", "for b" ...
SHARED = "shared"  # Mem0 wants an owner for every memory. Who may see what is decided by our tables
CANARY = "The canary sings when it is well."  # kept in Mem0 to notice another model behind the same name
BEHIND = f"(({ALIVE} AND memory_wording IS DISTINCT FROM wording) OR (NOT ({ALIVE}) AND memory_id IS NOT NULL))"


class Unavailable(Exception):
    """The embedding model does not answer."""


class RefusedText(Exception):
    """The embedding model works, but not for this text. for_good: it said so, and did not just break."""

    def __init__(self, for_good: bool):
        super().__init__()
        self.for_good = for_good


class Meaning:
    def __init__(self, settings: Settings, timeout: float = 5, rest: float = 20):
        """rest: how many seconds searches go on without the model after it did not answer."""
        self.settings = settings
        self.rest, self._resting_until, self._asked_at, self._compared_at, self._alive, self._same = rest, 0.0, 0.0, -math.inf, False, False
        self.later: dict[int, float] = {}  # entries whose text broke the model, and when to try them again
        self._check_model(settings)
        self._pool = ConnectionPool(
            kwargs={"host": settings.db_host, "port": settings.db_port, "dbname": settings.db_name, "user": "mem0",
                    "password": settings.mem0_password, "connect_timeout": 4},
            min_size=1, max_size=10, timeout=4, reconnect_timeout=4, check=ConnectionPool.check_connection, open=True)
        try:
            self.memory = Memory.from_config({
                "vector_store": {"provider": "pgvector", "config": {
                    "connection_pool": self._pool, "collection_name": "memories", "embedding_model_dims": settings.embedding_size}},
                # No embedding_dims here: Mem0 would send "dimensions" along, and some servers refuse that.
                "embedder": {"provider": "openai", "config": {
                    "model": settings.embedding_model, "api_key": settings.embedding_key, "openai_base_url": settings.embedding_url}},
                # Never asked, because every entry is added with infer=False.
                "llm": {"provider": "openai", "config": {"model": "none", "api_key": "none", "openai_base_url": "http://127.0.0.1:9"}},
                "history_db_path": ":memory:"})
            # Mem0 has no setting for these two. Without them a search would wait for minutes.
            self.memory.embedding_model.client = self.memory.embedding_model.client.with_options(timeout=timeout, max_retries=0)
            self._model, self.memory.embedding_model.embed = self.memory.embedding_model.embed, self._embed
            self.memory.db.add_history = lambda *_, **__: None  # our change log is enough
            self.memory.get_all(filters={"user_id": SHARED}, top_k=1)  # creates its table
            with self._pool.connection() as c:
                c.execute("CREATE INDEX IF NOT EXISTS memories_entry ON memories ((payload ->> 'entry'))")
        except BaseException:
            self._pool.close()
            raise

    def _check_model(self, settings: Settings) -> None:
        with psycopg.connect(host=settings.db_host, port=settings.db_port, dbname=settings.db_name, user="service",
                             password=settings.service_password, connect_timeout=4) as c:
            filled_with = c.execute("SELECT value FROM settings WHERE name = 'embedding_model'").fetchone()[0]
        if filled_with != f"{settings.embedding_model}, {settings.embedding_size}":
            raise ValueError(f"the database was filled with the embedding model {filled_with}, not with {settings.embedding_model}, {settings.embedding_size}. "
                             "Numbers of two models cannot be compared. Run: python -m knowledge.admin reindex")

    def close(self) -> None:
        self._pool.close()

    def _embed(self, text: str, action: str | None = None) -> list[float]:
        """The only way to the embedding model. Whatever is not a list of numbers of the right size is a failure."""
        try:
            numbers = self._model(text, action)
            if len(numbers) != self.settings.embedding_size or not all(map(math.isfinite, numbers)):
                raise ValueError
        except Exception as e:  # it can be anything: a sign-in page, an empty list, an error that says 200
            code = getattr(e, "status_code", None)
            busy = code in (429, 503) or isinstance(e, openai.APIConnectionError)
            if text != CANARY and not busy and self._answers():
                raise RefusedText(for_good=code in (400, 413, 422)) from e
            self._failed(f"answered {code}" if code else type(e).__name__ if busy else f"its answer is not {self.settings.embedding_size} numbers")
            raise Unavailable from e
        self._resting_until, self._alive, self._asked_at = 0.0, True, time.monotonic()
        return numbers

    def _answers(self) -> bool:
        """Is it the text, or the model? A sentence that it knows shows it."""
        try:
            self._embed(CANARY)
        except Unavailable:
            return False
        return True

    def _failed(self, why: str) -> None:
        if self._alive or not self._asked_at:
            log.warning("the embedding model does not work (%s), searching by words only", why)
        self._resting_until, self._alive, self._asked_at = time.monotonic() + self.rest, False, time.monotonic()

    def alive(self) -> bool:
        """Does the embedding model answer, and is it still the same one? Asked at most every 30 seconds."""
        if time.monotonic() - self._compared_at > 30:  # a clock of its own: searches show that it answers, not that it is the same
            try:
                self.same_model()
            except Unavailable:
                pass
        return self._alive and self._same

    def same_model(self) -> None:
        """Somebody may put a new model behind the same name. Its numbers do not fit to the old ones, and nothing else would show it."""
        self._compared_at = time.monotonic()
        found = self.memory.search(CANARY, filters={"user_id": "canary"}, top_k=1, threshold=0, explain=True)["results"]
        if not found:
            self.memory.add(CANARY, user_id="canary", infer=False)
        elif found[0]["score_details"]["semantic_score"] < 0.98:
            self._same = False
            log.error("there is another embedding model behind the same name, searching by words only. Stop the service, run python -m knowledge.admin reindex, and start it again")
            raise Unavailable
        self._same = True

    def put(self, entry: int, text: str, memory_id: str | None, seen_by: list[str] | None = None) -> str:
        """Add an entry, or bring its text up to date. Gives back its id in Mem0. Who may see an entry never changes. None: everybody."""
        if memory_id is None:  # a crash may have left one that our table does not know
            left = [m["id"] for m in self.memory.get_all(filters={"user_id": SHARED, "entry": entry}, top_k=10)["results"]]
            for more in left[1:]:
                self.memory.delete(more)
            memory_id = left[0] if left else None
        if memory_id is not None:
            try:
                self.memory.update(memory_id, text)
                return memory_id
            except ValueError:
                pass  # it is gone from Mem0
        marks = {EVERYBODY: "yes"} if seen_by is None else {f"for {team}": "yes" for team in seen_by}
        return self.memory.add(text, user_id=SHARED, metadata={"entry": entry} | marks, infer=False)["results"][0]["id"]

    def drop(self, memory_id: str) -> None:
        try:
            self.memory.delete(memory_id)
        except ValueError:
            pass  # it is gone already

    def near(self, question: str, team: str = "", limit: int = 100) -> list[tuple[int, float]]:
        """The entries that mean nearly the same, the best first, and how similar they are (0 to 1). Only what the team
        may see: otherwise many limited ones could push the others out of the list. Our tables look at the rights again."""
        if time.monotonic() < self._resting_until:
            raise Unavailable
        if not self._same:
            self.same_model()
        found = self.memory.search(question, filters={"user_id": SHARED, "OR": [{EVERYBODY: "yes"}, {f"for {team}": "yes"}]}, top_k=limit, threshold=0, explain=True)
        return [(int(m["metadata"]["entry"]), m["score_details"]["semantic_score"]) for m in found["results"]]


def _teams(store: Store) -> list[str]:
    with store.pool.connection() as c:
        return [team for team, in c.execute("SELECT id FROM teams ORDER BY id")]


def waiting(store: Store) -> int:
    """How many entries are not up to date in Mem0."""
    many = 0
    for team in _teams(store):
        with store.acting(Caller("sync", team)) as c:
            many += c.execute(f"SELECT count(*) FROM entries WHERE team_id = %s AND {BEHIND}", [team]).fetchone()[0]
    return many


def catch_up(store: Store, meaning: Meaning, most: int = 100) -> int:
    """Bring Mem0 up to date, at most this many entries for each team. Gives back how many it were."""
    done = 0
    with store.pool.connection() as lock:
        lock.set_autocommit(True)  # an open transaction would be ended by the server after a while
        try:
            if not lock.execute("SELECT pg_try_advisory_lock(%s)", [WORKER_LOCK]).fetchone()[0]:
                return 0
            try:
                if not meaning._same:
                    meaning.same_model()
                for team in _teams(store):
                    sync = Caller("sync", team)
                    with store.acting(sync) as c:
                        behind = c.execute(f"SELECT id, text, wording, memory_id::text, CASE WHEN visible_to IS NOT NULL THEN visible_to || team_id END, {ALIVE} FROM entries WHERE team_id = %s AND {BEHIND} AND id <> ALL (%s) ORDER BY id LIMIT %s",
                                           [team, [id for id, at in meaning.later.items() if at > time.monotonic()], most]).fetchall()
                    for id, text, wording, memory_id, seen_by, alive in behind:
                        if alive:
                            try:
                                memory_id = meaning.put(id, text, memory_id, seen_by)
                            except RefusedText as e:
                                if not e.for_good:
                                    log.warning("the text of entry %s breaks the embedding model, trying it again in 10 minutes", id)
                                    meaning.later[id] = time.monotonic() + 600
                                    continue
                                log.warning("the embedding model refuses the text of entry %s, it is found only by its words", id)
                                if memory_id:  # the old text must not be found any more
                                    meaning.drop(memory_id)
                                memory_id = None
                        else:
                            meaning.drop(memory_id)
                            memory_id = wording = None
                        with store.acting(sync) as c:  # the wording that was sent, not the one that is there now
                            c.execute("UPDATE entries SET memory_id = %s, memory_wording = %s WHERE id = %s", [memory_id, wording, id])
                        done += 1
            finally:
                lock.execute("SELECT pg_advisory_unlock(%s)", [WORKER_LOCK])
        finally:
            if not lock.closed:
                lock.set_autocommit(False)
    return done


class Worker(threading.Thread):
    """Keeps Mem0 up to date in the background, so saving never waits for the embedding model."""

    def __init__(self, store: Store, meaning: Meaning, pause: float = 2, rest: float = 30):
        super().__init__(name="mem0", daemon=True)
        self.store, self.meaning, self.pause, self.rest, self._end = store, meaning, pause, rest, threading.Event()

    def run(self) -> None:
        wait = 0.0
        while not self._end.wait(wait):
            try:
                wait = 0.0 if catch_up(self.store, self.meaning) else self.pause
            except Unavailable:
                wait = self.rest
            except Exception as e:  # the database restarts, for example. It must never end the worker
                log.warning("Mem0 could not be brought up to date: %s", type(e).__name__)
                wait = self.rest

    def stop(self) -> None:
        self._end.set()
        self.join(10)
