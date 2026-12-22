"""Finds what is known: by the words and by the meaning, both lists joined, and only what this team may see."""
import re
from typing import Literal

import psycopg

from .meaning import Meaning, RefusedText, Unavailable
from .redact import redact
from .store import ALIVE, Caller, Store, _rows

EARLY = 2
FIRST, LAST = 1400, 600  # of a long question. In many stack traces the cause stands at the end
# Lines like "    at com.shop.Cart.add(Cart.java:12)" after the first two in a row. They look like every other
# trace and would make every right entry look like a weak match. The messages and each "Caused by" stay.
_FRAMES = re.compile(r"((?:^[ \t]*at [^\n]*\n?){2})(?:^[ \t]*at [^\n]*\n?)+", re.MULTILINE)


def _shorten(question: str) -> str:
    question = _FRAMES.sub(r"\1", redact(question.replace("\x00", " "))).strip()
    return question if len(question) <= FIRST + LAST else f"{question[:FIRST]}\n...\n{question[-LAST:]}"


def find(store: Store, meaning: Meaning, who: Caller, question: str, *, limit: int = 5,
         how: Literal["both", "words", "meaning"] = "both") -> dict:
    question, by_meaning = _shorten(question), how != "words"
    if not re.search(r"\w", question):
        return {"by_meaning": by_meaning, "entries": []}

    words: dict[int, float] = {}
    if how != "meaning":
        with store.acting(who) as c:  # first, because it notices at once when the database is gone
            words = dict(c.execute("SELECT id, share FROM by_words(%s, 50)", [question]).fetchall())
    near: dict[int, float] = {}
    if by_meaning:
        try:
            near = dict(meaning.near(question, who.team))
        except (Unavailable, RefusedText, psycopg.Error):
            by_meaning = False

    # An entry gets 1 / (2 + place) from each list it is in. So the best one of a list always stays near the top: an exact
    # error code is not buried under many entries that only look like the question. (The usual 60 is made for long lists.)
    points: dict[int, float] = {}
    for found in (words, near):
        for place, id in enumerate(found):
            points[id] = points.get(id, 0) + 1 / (EARLY + place)
    least = meaning.settings
    known = [id for id in points if near.get(id, -1) >= least.min_similarity or words.get(id, -1) >= least.min_words]

    with store.acting(who) as c:  # Mem0 knows nothing about teams, and it may be behind
        allowed = [id for id, in c.execute(f"SELECT id FROM entries WHERE id = ANY (%s) AND {ALIVE}", [known])]
        best = sorted(allowed, key=lambda id: (-points[id], -id))[:limit]
        said = "FROM sightings s WHERE s.entry_id = e.id AND s.wording = e.wording AND s.result ="
        last = "SELECT jsonb_build_object('team', s.team_id, 'proof', s.proof, 'link', s.link, 'quote', s.quote, 'checked', s.checked, 'seen_at', s.seen_at)"
        entries = {e["id"]: e for e in _rows(
            c, "SELECT id, kind, text, about, team_id AS team, trust, state, wording, coalesce(check_after < now() AND check_after > coalesce(confirmed_at, '-infinity'), false) AS check_again, applies_to, visible_to, confirmed_at, "
               f"(SELECT count(*) {said} 'confirmed') AS proofs, ({last} {said} 'confirmed' ORDER BY s.seen_at DESC, s.id DESC LIMIT 1) AS proof, "
               f"({last} {said} 'contradicted' ORDER BY s.seen_at DESC, s.id DESC LIMIT 1) AS objection "
               "FROM entries e WHERE id = ANY (%s)", best)}
        c.execute("INSERT INTO searches (question, found, by_meaning) VALUES (%s, %s, %s)", [question, [id for id in best if id in entries], by_meaning])
    return {"by_meaning": by_meaning, "entries": [
        entries[id] | {"similarity": round(near[id], 3) if id in near else None, "words": round(words[id], 3) if id in words else None}
        for id in best if id in entries]}
