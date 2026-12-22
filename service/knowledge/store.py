"""Save, prove, change, remove, bring back. The only file with SQL that writes entries.

The rules themselves are in tables/001.sql. This file turns their refusals into sentences.
"""
import json
import re
from collections.abc import Callable, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime

import psycopg
from psycopg.types.json import Jsonb
from psycopg_pool import ConnectionPool

from .redact import redact, tidy

KINDS = ("part", "behaviour", "change", "solved", "bug", "question")
PROOFS = ("page", "journey", "code", "test", "ticket", "document", "person", "entry")
ALIVE = "removed_at IS NULL AND replaced_by IS NULL"


@dataclass(frozen=True)
class Caller:
    client: str
    team: str


@dataclass(frozen=True)
class Proof:
    proof: str
    link: str
    quote: str | None = None
    checked: bool = False
    version: str | None = None
    environment: str | None = None
    visible_to: list[str] | None = None


class Refused(Exception):
    """403, 404, 409 or 422, with a sentence that a person understands."""

    def __init__(self, status: int, reason: str):
        super().__init__(reason)
        self.status, self.reason = status, reason


class _Again(Exception):
    """Somebody else was faster, the next try will see it."""


_PLACEHOLDER = re.compile(r":\w+|<[^>]*>|\{[^}]*\}|\d+|[0-9a-fA-F]{8}(-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}")


def one_spelling(about: str) -> str:
    """The same screen or call has the same name for everybody: /orders/:id, /orders/{orderId} and /orders/4711 are one."""
    about = " ".join(tidy(about).split())
    if re.search(r"[,;] ?(screen|call|error|ticket|failure):", about, re.IGNORECASE):
        raise Refused(422, "about names one thing, the one that the sentence says most about. For example screen:/cart")
    kind, colon, path = about.partition(":")
    kind, path = kind.lower(), path.strip()
    if kind not in ("call", "screen"):
        return f"{kind}:{path}" if colon else about
    if "://" in path:
        raise Refused(422, "about: leave out the address of the server, it differs between test environments. For example screen:/cart")
    method, space, rest = path.partition(" ")
    if kind == "call" and space:
        method, path = method.upper() + " ", rest
    else:
        method = ""
    path = "/".join("{id}" if _PLACEHOLDER.fullmatch(part) else part for part in re.split(r"\?|#(?!!?/)", path)[0].split("/"))  # /#/cart is a page of its own, /cart#total is not
    return f"{kind}:{method}{path.rstrip('/') or '/'}"


def _clean(name: str, text: object, least: int, most: int) -> str:
    if not isinstance(text, str):
        raise Refused(422, f"{name} has to be a text")
    if "\x00" in text:
        raise Refused(422, f"{name} has a character that cannot be stored")
    text = redact(text).strip()
    if not least <= len(text) <= most:
        raise Refused(422, f"{name} has {len(text)} characters, it needs {least} to {most}")
    return text


def _one_of(name: str, value: object, allowed: Sequence[str]) -> None:
    if value not in allowed:
        raise Refused(422, f"{name} has to be one of: {', '.join(allowed)}")


def _applies(value: object) -> Jsonb:
    if not isinstance(value, dict):
        raise Refused(422, 'applies_to has to look like {"brand": "north"}')
    text = tidy(json.dumps(value, ensure_ascii=False))
    if "\\u0000" in text:
        raise Refused(422, "applies_to has a character that cannot be stored")
    if len(text) > 1000:
        raise Refused(422, f"applies_to has {len(text)} characters, at most 1000. It is for short names like a brand, a country or a role")
    if redact(text) != text:
        raise Refused(422, "applies_to has a password, a key or an email address in it. It is for short names like a brand, a country or a role")
    return Jsonb(json.loads(text))


class Store:
    def __init__(self, pool: ConnectionPool):
        self.pool = pool

    @contextmanager
    def acting(self, who: Caller):
        """One transaction in the name of a client and a team."""
        try:
            with self.pool.connection() as conn:
                conn.execute("SELECT enter(%s, %s)", [who.client, who.team])
                yield conn
        except psycopg.Error as e:
            refusal = _refusal(e)
            if refusal is None:
                raise
            raise refusal from e

    def _write(self, who: Caller, work: Callable[[psycopg.Connection], dict | None]) -> dict | None:
        for attempt in range(3):
            try:
                with self.acting(who) as conn:
                    return work(conn)
            except (_Again, psycopg.errors.DeadlockDetected):
                if attempt == 2:
                    raise Refused(409, "others are changing the same entries right now, try it again") from None

    def save(self, who: Caller, *, kind: str, text: str, about: str, proof: Proof, applies_to: dict | None = None,
             visible_to: list[str] | None = None, check_after: datetime | None = None, overrides: Sequence[int] = ()) -> dict:
        _one_of("kind", kind, KINDS)
        text, about = _clean("text", text, 10, 900), _clean("about", one_spelling(_clean("about", about, 3, 1000)), 3, 200)
        applies = _applies({} if applies_to is None else applies_to)
        if kind == "change" and check_after is None:
            raise Refused(422, "a change needs check_after, the day on which somebody looks at it again")

        def work(c):
            self._teams_exist(c, visible_to)
            same = "FROM entries WHERE team_id = %s AND kind = %s AND about = %s AND wording = wording_of(%s, %s)"
            gone = c.execute(f"SELECT id, replaced_by, removed_why {same} AND NOT ({ALIVE}) AND NOT may('remove') AND NOT EXISTS (SELECT 1 {same} AND {ALIVE}) ORDER BY id DESC LIMIT 1",
                             [who.team, kind, about, text, applies] * 2).fetchone()
            if gone:  # otherwise the next night would bring back what a person cleaned up
                if gone[1] and not self._alive(c, gone[1]):
                    raise Refused(409, f"this was replaced by entry {gone[1]}, and that one is gone too. A person can bring entry {gone[0]} back")
                raise Refused(409, f"this was replaced by entry {gone[1]}. Object to that one if it is wrong" if gone[1] else f"a person removed this sentence, entry {gone[0]}: {gone[2]}")
            new = c.execute(
                f"INSERT INTO entries (kind, text, about, team_id, applies_to, visible_to, check_after, created_by) VALUES (%s, %s, %s, %s, %s, %s, %s, %s) "
                f"ON CONFLICT (team_id, kind, about, wording) WHERE {ALIVE} DO NOTHING RETURNING id",
                [kind, text, about, who.team, applies, visible_to, check_after, who.client]).fetchone()
            if new:
                id = new[0]
            else:
                living = c.execute(f"SELECT id, visible_to {same} AND {ALIVE}",
                                   [who.team, kind, about, text, applies]).fetchone()
                if living is None:
                    raise _Again
                id, seen_by = living
                if (seen_by is None) != (visible_to is None) or set(seen_by or ()) != set(visible_to or ()):
                    raise Refused(409, f"this sentence is saved already as entry {id}, but other teams can see that one")
            for one in sorted({id, *overrides}):  # always in the same order, so two sessions cannot block each other
                if one == id:
                    self._sight(c, who, id, "", proof, "confirmed")
                elif new or self._alive(c, one):  # seen again: what it overrode may be gone by now
                    self._sight(c, who, one, "", Proof("entry", f"entry:{id}"), "contradicted")
            return {"id": id, "known": new is None, **self._standing(c, id)}
        return self._write(who, work)

    def prove(self, who: Caller, entry: int, wording: str, proof: Proof, result: str = "confirmed") -> dict:
        _one_of("result", result, ("confirmed", "contradicted"))
        if not wording or not isinstance(wording, str):
            raise Refused(422, "wording is missing: which version of the entry have you read?")

        def work(c):
            self._sight(c, who, entry, wording, proof, result)
            standing = self._standing(c, entry)
            return {"state": standing["state"], "trust": standing["trust"]}
        return self._write(who, work)

    def change(self, who: Caller, entry: int, wording: str, proof: Proof, *, text: str | None = None, applies_to: dict | None = None,
               check_after: datetime | None = None) -> dict:
        if text is None and applies_to is None and check_after is None:
            raise Refused(422, "nothing to change: text, applies_to or check_after is missing")
        text = None if text is None else _clean("text", text, 10, 900)
        applies = None if applies_to is None else _applies(applies_to)

        def work(c):
            self._own_living(c, who, entry)
            new = c.execute("UPDATE entries SET text = coalesce(%s, text), applies_to = coalesce(%s, applies_to), check_after = coalesce(%s, check_after) WHERE id = %s AND wording = %s RETURNING wording",
                            [text, applies, check_after, entry, wording]).fetchone()
            if new is None:
                raise Refused(409, "somebody changed this entry meanwhile, read it again")
            self._sight(c, who, entry, new[0], proof, "confirmed")
            return self._standing(c, entry)
        return self._write(who, work)

    def remove(self, who: Caller, entry: int, why: str) -> None:
        why = _clean("why", why, 3, 300)

        def work(c):
            self._own_living(c, who, entry)
            c.execute("UPDATE entries SET removed_at = now(), removed_why = %s WHERE id = %s", [why, entry])
        self._write(who, work)

    def restore(self, who: Caller, entry: int) -> None:
        self._write(who, lambda c: c.execute("SELECT restore_entry(%s)", [entry]) and None)

    def replace(self, who: Caller, entry: int, by: int) -> None:
        self._write(who, lambda c: c.execute("SELECT replace_entry(%s, %s)", [entry, by]) and None)

    def settle(self, who: Caller, entry: int, wording: str, read_at: datetime) -> None:
        """The person does not accept the objections. Only those that were there when the person read the entry."""
        self._write(who, lambda c: c.execute("SELECT settle(%s, %s, %s)", [entry, wording, read_at]) and None)

    def read(self, who: Caller, entry: int) -> dict:
        """The entry with the proofs of its present wording, as far as this team may see them, and with its changes."""
        with self.acting(who) as c:
            found = _rows(c, "SELECT id, kind, text, about, team_id AS team, applies_to, visible_to, check_after, replaced_by, removed_at, removed_why, "
                             "created_by, created_at, trust, state, wording, confirmed_at, now() AS read_at FROM entries WHERE id = %s", entry)
            if not found:
                raise Refused(404, "there is no such entry")
            return found[0] | {
                "proofs": _rows(c, "SELECT team_id AS team, client_id AS client, result, proof, link, quote, checked, version, environment, first_at, seen_at FROM sightings "
                                   "WHERE entry_id = %s AND wording = %s ORDER BY id", entry, found[0]["wording"]),
                "changes": _rows(c, "SELECT client_id AS client, at, before, after FROM changes WHERE entry_id = %s ORDER BY id", entry)}

    def about(self, who: Caller, about: str) -> list[dict]:
        """Everything alive about exactly this screen, call, error or ticket."""
        with self.acting(who) as c:
            return _rows(c, f"SELECT id, kind, text, about, team_id AS team, applies_to, trust, state, wording, confirmed_at FROM entries WHERE about = %s AND {ALIVE} ORDER BY id", one_spelling(about))

    # --- used by the ones above, inside their transaction

    @staticmethod
    def _sight(c, who: Caller, entry: int, wording: str, p: Proof, result: str) -> None:
        _one_of("proof", p.proof, PROOFS)
        link = _clean("link", p.link, 1, 1000)
        quote = None if p.quote is None else _clean("quote", p.quote, 0, 300)
        version, environment = (None if v is None else _clean(n, v, 0, 200) for n, v in (("version", p.version), ("environment", p.environment)))
        Store._teams_exist(c, p.visible_to)
        # An objection that was dismissed stays so until it says something new.
        c.execute(
            "INSERT INTO sightings AS s (entry_id, team_id, wording, result, proof, link, quote, checked, visible_to, version, environment) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s) ON CONFLICT (entry_id, team_id, client_id, proof, link, wording, checked) DO UPDATE SET "
            "result = CASE WHEN s.result = 'dismissed' AND excluded.result = 'contradicted' AND s.quote IS NOT DISTINCT FROM excluded.quote THEN 'dismissed' ELSE excluded.result END, "
            "quote = excluded.quote, visible_to = excluded.visible_to, version = excluded.version, environment = excluded.environment, seen_at = now()",
            [entry, who.team, wording, result, p.proof, link, quote, bool(p.checked), p.visible_to, version, environment])
        if p.checked and result == "confirmed":  # it looked again and compared this time, so its own claim against it is over
            c.execute("UPDATE sightings s SET result = 'confirmed', seen_at = now() FROM entries e WHERE e.id = s.entry_id AND s.wording = e.wording AND s.entry_id = %s AND s.team_id = %s "
                      "AND s.client_id = %s AND s.proof = %s AND s.link = %s AND s.result = 'contradicted' AND NOT s.checked", [entry, who.team, who.client, p.proof, link])

    @staticmethod
    def _alive(c, entry: int) -> bool:
        """Also for one that does not exist, or that this team may not see: then the refusal comes from the database."""
        return c.execute(f"SELECT 1 FROM entries WHERE id = %s AND NOT ({ALIVE})", [entry]).fetchone() is None

    @staticmethod
    def _standing(c, entry: int) -> dict:
        return _rows(c, "SELECT wording, state, trust FROM entries WHERE id = %s", entry)[0]

    @staticmethod
    def _own_living(c, who: Caller, entry: int) -> None:
        found = c.execute("SELECT team_id, state FROM entries WHERE id = %s", [entry]).fetchone()
        if found is None:
            raise Refused(404, "there is no such entry")
        if found[0] != who.team:
            raise Refused(403, "this entry is not of your team. You can confirm it or object to it")
        if found[1] not in ("valid", "doubtful"):
            raise Refused(409, f"this entry was {found[1]}")

    @staticmethod
    def _teams_exist(c, teams: list[str] | None) -> None:
        for team in teams or ():
            if c.execute("SELECT 1 FROM teams WHERE id = %s", [team]).fetchone() is None:
                raise Refused(422, f"there is no team {team}")


def _rows(c, query: str, *args) -> list[dict]:
    with c.cursor(row_factory=psycopg.rows.dict_row) as cursor:
        return cursor.execute(query, args).fetchall()


def _refusal(e: psycopg.Error) -> Refused | None:
    """What the database refused, as a sentence. None: it is not a refusal but a failure."""
    state, said = e.sqlstate or "", e.diag.message_primary or ""
    if state.startswith("KN"):
        return Refused(int(state[2:]), said)
    if state == "23505":
        return Refused(409, "the same sentence lives already in another entry")
    if state == "23503":
        return Refused(422, "something it points to does not exist")
    if state == "23514" or state.startswith("22"):
        return Refused(422, f"this does not fit: {said}")
    return None
