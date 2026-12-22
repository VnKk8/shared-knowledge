"""The HTTP interface: checks the key, the team and the fields, and passes on to the store and the search."""
import hashlib
import json
import logging
import os
import sys
import time
from collections.abc import Callable
from contextlib import asynccontextmanager
from typing import Annotated, Literal

import psycopg
import uvicorn
from psycopg_pool import ConnectionPool, PoolTimeout
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, ValidationError
from starlette.applications import Starlette
from starlette.concurrency import run_in_threadpool
from starlette.exceptions import HTTPException
from starlette.requests import Request
from starlette.responses import Response
from starlette.routing import Route

from .meaning import Meaning, Worker, waiting
from .search import find
from .settings import load
from .store import Caller, Proof, Refused, Store

log = logging.getLogger("knowledge")
LARGEST = 64 * 1024

Id = Annotated[int, Field(ge=1, lt=2**63)]


class Body(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class ProofBody(Body):
    proof: str
    link: str
    quote: str | None = None
    checked: bool = False
    version: str | None = None
    environment: str | None = None
    visible_to: list[str] | None = None


class NewEntry(Body):
    kind: str
    text: str
    about: str
    proof: ProofBody
    applies_to: dict[str, str | list[str]] = {}
    visible_to: list[str] | None = None
    check_after: AwareDatetime | None = None
    overrides: Annotated[list[Id], Field(max_length=50)] = []


class NewProof(Body):
    wording: str
    proof: ProofBody
    result: str = "confirmed"


class Change(Body):
    wording: str
    proof: ProofBody
    text: str | None = None
    applies_to: dict[str, str | list[str]] | None = None
    check_after: AwareDatetime | None = None


class Remove(Body):
    why: str


class Replace(Body):
    by: Id


class Settle(Body):
    wording: str
    read_at: AwareDatetime


class Search(Body):
    question: str
    limit: Annotated[int, Field(ge=1, le=50)] = 5
    how: Literal["both", "words", "meaning"] = "both"


def _answer(status: int, content: dict | None) -> Response:
    if content is None:
        return Response(status_code=status)
    return Response(json.dumps(content, ensure_ascii=False, default=lambda moment: moment.isoformat()), status, media_type="application/json")


def _proof(p: ProofBody) -> Proof:
    return Proof(**p.model_dump())


async def _read(request: Request, shape: type[Body]) -> Body:
    body = b""
    async for piece in request.stream():
        body += piece
        if len(body) > LARGEST:
            raise Refused(413, "this is too large, at most 64 KB")
    try:
        return shape.model_validate_json(body)
    except ValidationError as e:
        first = e.errors(include_url=False, include_input=False, include_context=False)[0]
        if first["type"] == "json_invalid":
            raise Refused(400, "this is not JSON") from None
        where = ".".join(str(part) for part in first["loc"] if not str(part).startswith(("list[", "str"))) or "the body"
        says = "there is no such field" if first["type"] == "extra_forbidden" else first["msg"]
        raise Refused(422, f"{where}: {says}") from None


def _id(request: Request):
    """The number of the entry in the address, or what stands behind the question mark."""
    if "id" not in request.path_params:
        return request.query_params
    if request.path_params["id"] >= 2**63:
        raise Refused(404, "there is no such entry")
    return request.path_params["id"]


class Api:
    def __init__(self, store: Store, meaning: Meaning):
        self.store, self.meaning = store, meaning

    def caller(self, request: Request) -> Caller:
        kind, _, key = request.headers.get("authorization", "").partition(" ")
        if kind.lower() != "bearer" or not key.strip():
            raise Refused(401, "the key is missing: Authorization: Bearer <key>")
        with self.store.pool.connection() as c:
            found = c.execute("SELECT c.id, array_agg(t.team_id) FROM clients c JOIN client_teams t ON t.client_id = c.id WHERE key_hash = %s GROUP BY c.id",
                              [hashlib.sha256(key.strip().encode("latin-1", "replace")).hexdigest()]).fetchone()
        if found is None:
            raise Refused(401, "this key is unknown")
        client, teams = found
        request.state.client = client
        team = request.headers.get("x-team") or (teams[0] if len(teams) == 1 else None)
        if team is None:
            raise Refused(400, "this key speaks for several teams, say for which one with X-Team")
        if team not in teams:
            raise Refused(403, "this key does not speak for this team")
        return Caller(client, team)

    def route(self, path: str, method: str, do: Callable, shape: type[Body] | None = None, status: int = 200) -> Route:
        """do(caller, id from the path, body) gives back the answer, or (status, answer)."""
        async def handle(request: Request) -> Response:
            began = time.monotonic()
            try:
                body = await _read(request, shape) if shape else None
                answer = await run_in_threadpool(lambda: do(self.caller(request), _id(request), body))
                code, content = answer if isinstance(answer, tuple) else (status, answer)
            except Refused as e:
                code, content = e.status, {"error": e.reason}
            except psycopg.DataError:
                code, content = 422, {"error": "there is a character or a number in it that cannot be stored"}
            except (psycopg.OperationalError, PoolTimeout) as e:
                log.warning("the database does not work: %s", type(e).__name__)
                code, content = 503, {"error": "the database does not answer, try it again in a moment"}
            except Exception as e:  # never the message: it can hold what somebody saved
                last = e.__traceback__
                while last.tb_next:
                    last = last.tb_next
                log.error("a fault in the service: %s in %s line %s", type(e).__name__, last.tb_frame.f_code.co_filename, last.tb_lineno)
                code, content = 500, {"error": "a fault in the service, its log says where"}
            log.info("%s %s %s %s %d ms", method, path, code, getattr(request.state, "client", "-"), (time.monotonic() - began) * 1000)
            return _answer(code, content)
        return Route(path, handle, methods=[method])

    def save(self, who, _, b: NewEntry):
        saved = self.store.save(who, kind=b.kind, text=b.text, about=b.about, proof=_proof(b.proof), applies_to=b.applies_to,
                                visible_to=b.visible_to, check_after=b.check_after, overrides=b.overrides)
        return (200 if saved["known"] else 201), saved

    def about(self, who, query, _):
        if not query.get("about"):
            raise Refused(422, "about is missing, for example ?about=screen:/cart")
        return {"entries": self.store.about(who, query["about"])}

    async def health(self, request: Request) -> Response:
        def look():
            try:
                with self.store.pool.connection():
                    pass
                return 200, {"database": True, "embeddings": self.meaning.alive(), "waiting": waiting(self.store)}
            except (psycopg.OperationalError, PoolTimeout):
                return 503, {"database": False, "embeddings": None, "waiting": None}
        return _answer(*await run_in_threadpool(look))

    def routes(self) -> list[Route]:
        s, one = self.store, "/v1/entries/{id:int}"
        return [
            Route("/health", self.health),
            self.route("/v1/search", "POST", lambda who, _, b: find(s, self.meaning, who, b.question, limit=b.limit, how=b.how), Search),
            self.route("/v1/entries", "POST", self.save, NewEntry),
            self.route("/v1/entries", "GET", self.about),
            self.route(one, "GET", lambda who, id, _: s.read(who, id)),
            self.route(one, "PATCH", lambda who, id, b: s.change(who, id, b.wording, _proof(b.proof), text=b.text, applies_to=b.applies_to, check_after=b.check_after), Change),
            self.route(one + "/proofs", "POST", lambda who, id, b: s.prove(who, id, b.wording, _proof(b.proof), b.result), NewProof),
            self.route(one + "/remove", "POST", lambda who, id, b: s.remove(who, id, b.why), Remove, 204),
            self.route(one + "/restore", "POST", lambda who, id, _: s.restore(who, id), None, 204),
            self.route(one + "/replace", "POST", lambda who, id, b: s.replace(who, id, b.by), Replace, 204),
            self.route(one + "/settle", "POST", lambda who, id, b: s.settle(who, id, b.wording, b.read_at), Settle, 204),
        ]


def application(store: Store, meaning: Meaning) -> Starlette:
    @asynccontextmanager
    async def running(_):
        worker = Worker(store, meaning)
        worker.start()
        yield
        await run_in_threadpool(worker.stop)

    async def wrong_address(_, e: HTTPException) -> Response:
        return _answer(e.status_code, {"error": e.detail})
    return Starlette(routes=Api(store, meaning).routes(), lifespan=running, exception_handlers={HTTPException: wrong_address})


def main() -> None:
    logging.basicConfig(level=logging.WARNING, format="%(asctime)s %(levelname)s %(message)s")
    log.setLevel(logging.INFO)
    try:
        settings = load(os.environ)
        port = int(os.environ.get("KNOWLEDGE_PORT") or 8100)
        meaning = Meaning(settings)
    except psycopg.errors.UndefinedTable:
        sys.exit(_stop("the database has no tables yet. Run: python -m knowledge.admin init"))
    except psycopg.Error as e:
        sys.exit(_stop(f"the database does not let us in: {str(e).strip()}"))
    except ValueError as e:
        sys.exit(_stop(str(e)))
    with ConnectionPool(kwargs={"host": settings.db_host, "port": settings.db_port, "dbname": settings.db_name, "user": "service",
                                "password": settings.service_password, "connect_timeout": 4},
                        # Without reconnect_timeout it waits longer after every failure, up to minutes, also when the database is back.
                        min_size=2, max_size=10, timeout=4, reconnect_timeout=4, check=ConnectionPool.check_connection) as pool:
        try:
            uvicorn.run(application(Store(pool), meaning), host=os.environ.get("KNOWLEDGE_HOST") or "127.0.0.1", port=port,
                        access_log=False, log_level="warning", timeout_graceful_shutdown=10)
        finally:
            meaning.close()


def _stop(why: str) -> int:
    print(f"The service cannot start: {why}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    main()
