"""The rules that the database keeps by itself, tested as the user of the service. Whoever writes past our code meets them too."""
import threading

import psycopg
import pytest

TEXT = "At most 20 pieces of one product fit in the cart."


def add(c, team="a", text=TEXT, kind="behaviour", about="screen:/cart", client=None, visible_to=None, prove=True, **proof):
    id = c.execute(
        "INSERT INTO entries (kind, text, about, team_id, visible_to, created_by, check_after) VALUES (%s, %s, %s, %s, %s, %s, "
        "CASE WHEN %s = 'change' THEN now() END) RETURNING id",
        [kind, text, about, team, visible_to, client or f"bot-{team}", kind]).fetchone()[0]
    if prove:
        sight(c, id, team, **proof)
    return id


def sight(c, entry, team="a", result="confirmed", proof="page", link="/cart", quote="20", checked=False, wording="", visible_to=None):
    c.execute(
        "INSERT INTO sightings (entry_id, team_id, wording, result, proof, link, quote, checked, visible_to) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s) "
        "ON CONFLICT (entry_id, team_id, client_id, proof, link, wording, checked) DO UPDATE SET result = excluded.result, quote = excluded.quote, seen_at = now()",
        [entry, team, wording, result, proof, link, quote, checked, visible_to])


def look(db, entry, what="state"):
    return db.one(f"SELECT {what} FROM entries WHERE id = %s", entry)


def refused(code, reason=""):
    class Check:
        def __enter__(self):
            return self

        def __exit__(self, kind, error, _):
            assert kind is not None, "nothing was refused"
            assert isinstance(error, psycopg.Error), error
            assert error.sqlstate == code and reason in str(error), f"{error.sqlstate}: {error}"
            return True
    return Check()


# --- Rights

def test_without_enter_nothing_is_shown(db):
    with db.acting("bot-a", "a") as c:
        add(c)
    with refused("P0001", "enter()"), db.service() as c:
        c.execute("SELECT * FROM entries").fetchall()


def test_after_the_commit_the_team_is_gone(db):
    c = db.service()
    c.execute("SELECT enter('bot-a', 'a')")
    add(c)
    c.commit()
    with refused("P0001", "enter()"):
        c.execute("SELECT * FROM entries").fetchall()


def test_a_key_speaks_only_for_its_teams(db):
    with refused("KN403"), db.acting("bot-a", "b"):
        pass
    for team in "ab":
        with db.acting("hive", team) as c:
            add(c, team, client="hive")


def test_entries_of_another_team_cannot_be_written(db):
    with refused("42501"), db.acting("bot-b", "b") as c:
        add(c, "a")
    with db.acting("bot-a", "a") as c:
        id = add(c)
    with db.acting("bot-b", "b") as c:
        assert c.execute("UPDATE entries SET text = 'Something else entirely.' WHERE id = %s", [id]).rowcount == 0
    for what in ("UPDATE entries SET team_id = 'b'", "DELETE FROM entries", "UPDATE entries SET trust = 'proven'",
                 "UPDATE entries SET visible_to = '{b}'", "UPDATE entries SET replaced_by = 1", "SELECT forget(1)"):
        with refused("42501"), db.acting("bot-b", "b") as c:
            c.execute(what)


def test_a_limited_entry_is_seen_only_by_its_teams(db):
    with db.acting("bot-a", "a") as c:
        id = add(c, visible_to=["b"])
    for team, sees in (("a", 1), ("b", 1), ("c", 0)):
        with db.acting(f"bot-{team}", team) as c:
            for table in ("entries WHERE id", "sightings WHERE entry_id"):
                assert len(c.execute(f"SELECT 1 FROM {table} = %s", [id]).fetchall()) == sees


def test_a_hidden_entry_answers_like_one_that_does_not_exist(db):
    with db.acting("bot-a", "a") as c:
        id = add(c, visible_to=[])
    said = []
    for entry in (id, 9999):
        for what in ("INSERT INTO sightings (entry_id, team_id, wording, result, proof, link) VALUES (%s, 'c', 'x', 'confirmed', 'page', '/')",
                     "SELECT replace_entry(%s, 1)", "SELECT restore_entry(%s)", "SELECT settle(%s, '', now())"):
            with pytest.raises(psycopg.Error) as e, db.acting("bot-c", "c") as c:
                c.execute(what, [entry])
            said.append((e.value.sqlstate, e.value.diag.message_primary))
    assert set(said) == {("KN404", "there is no such entry")}


# --- Proofs

def test_no_entry_without_a_proof(db):
    with refused("KN422", "proof"), db.acting("bot-a", "a") as c:
        add(c, prove=False)


def test_a_new_text_needs_a_new_proof(db):
    with db.acting("bot-a", "a") as c:
        id = add(c)
    with refused("KN422", "proof"), db.acting("bot-a", "a") as c:
        c.execute("UPDATE entries SET text = 'At most 30 pieces of one product.' WHERE id = %s", [id])


def test_how_sure_comes_from_the_proofs(db):
    with db.acting("plug-a", "a") as c:
        id = add(c, client="plug-a", proof="ticket")
        assert c.execute("SELECT trust FROM entries").fetchone()[0] == "stated"
        for proof, checked, trust in (("page", False, "stated"), ("code", True, "read"), ("page", True, "seen"), ("test", True, "proven")):
            sight(c, id, proof=proof, checked=checked)
            assert c.execute("SELECT trust FROM entries").fetchone()[0] == trust


def test_only_some_keys_may_say_that_they_compared(db):
    with refused("KN403", "compared"), db.acting("bot-a", "a") as c:
        add(c, checked=True)


def test_solved_is_proven_only_after_two_tests(db):
    with db.acting("plug-a", "a") as c:
        id = add(c, kind="solved", client="plug-a", proof="test", link="run 1", checked=True)
        assert c.execute("SELECT trust FROM entries").fetchone()[0] == "stated"
        sight(c, id, proof="test", link="run 2", checked=True)
        assert c.execute("SELECT trust FROM entries").fetchone()[0] == "proven"


def test_a_proof_for_another_wording_is_refused(db):
    with db.acting("bot-a", "a") as c:
        id = add(c)
    old = look(db, id, "wording")
    with db.acting("bot-a", "a") as c:
        c.execute("UPDATE entries SET text = 'At most 30 pieces of one product.' WHERE id = %s", [id])
        sight(c, id, quote="30")
    with refused("KN409", "read it again"), db.acting("bot-b", "b") as c:
        sight(c, id, "b", wording=old)


def test_thirty_nights_are_one_proof(db):
    with db.acting("bot-a", "a") as c:
        id = add(c)
        for _ in range(29):
            sight(c, id)
    assert db.one("SELECT count(*) FROM sightings") == 1


# --- Objections

def test_another_team_objects_and_the_owner_corrects(db):
    with db.acting("bot-a", "a") as c:
        id = add(c)
    with db.acting("bot-b", "b") as c:
        sight(c, id, "b", "contradicted", quote="30")
    assert look(db, id) == "doubtful"
    with db.acting("bot-a", "a") as c:
        c.execute("UPDATE entries SET text = 'At most 30 pieces of one product.' WHERE id = %s", [id])
        sight(c, id, quote="30")
    assert look(db, id) == "valid"


def test_a_person_of_the_owning_team_dismisses_an_objection(db):
    with db.acting("bot-a", "a") as c:
        id = add(c)
    with db.acting("bot-b", "b") as c:
        sight(c, id, "b", "contradicted")
    for client, team in (("bot-a", "a"), ("qa-b", "b")):
        with refused("KN403"), db.acting(client, team) as c:
            c.execute("SELECT settle(%s, (SELECT wording FROM entries WHERE id = %s), now())", [id, id])
    with db.acting("qa-a", "a") as c:
        c.execute("SELECT settle(%s, (SELECT wording FROM entries WHERE id = %s), now())", [id, id])
    assert look(db, id) == "valid"
    assert db.one("SELECT client_id FROM changes WHERE entry_id = %s", id) == "qa-a"
    with refused("KN409"), db.acting("qa-a", "a") as c:
        c.execute("SELECT settle(%s, (SELECT wording FROM entries WHERE id = %s), now())", [id, id])


def test_the_key_behind_a_proof_cannot_be_made_up(db):
    with db.acting("bot-a", "a") as c:
        id = add(c)
    with refused("42501"), db.acting("bot-a", "a") as c:
        c.execute("INSERT INTO sightings (entry_id, team_id, client_id, result, proof, link) VALUES (%s, 'a', 'qa-a', 'confirmed', 'page', '/x')", [id])
    assert db.one("SELECT client_id FROM sightings") == "bot-a"
    with db.acting("qa-a", "a") as c:
        assert c.execute("UPDATE sightings SET result = 'contradicted'").rowcount == 0, "it belongs to another key of the same team"


def test_the_service_cannot_read_what_others_asked(db):
    with db.acting("bot-a", "a") as c:
        c.execute("INSERT INTO searches (question, found, by_meaning) VALUES ('x', '{}', false)")
    with refused("42501"), db.acting("bot-a", "a") as c:
        c.execute("SELECT * FROM searches")


def test_only_what_everybody_sees_may_override_what_everybody_sees(db):
    with db.acting("bot-b", "b") as c:
        public, limited = add(c, "b"), add(c, "b", TEXT + " Really.", visible_to=["a", "c"])
    with db.acting("bot-a", "a") as c:
        hidden, open_ = add(c, kind="change", text="Since Monday 30 pieces fit.", visible_to=["b"]), add(c, kind="change", text="Since Tuesday 30 pieces fit.")
    with refused("KN409", "limited"), db.acting("bot-a", "a") as c:
        sight(c, public, "a", "contradicted", "entry", f"entry:{hidden}")
    with refused("KN409", "limited"), db.acting("bot-a", "a") as c:
        sight(c, limited, "a", "contradicted", "entry", f"entry:{hidden}")
    for bad in ("entry:99999", f"entry:{public}", "something"):  # not there, not of this team, not an entry
        with refused("KN422", "entry"), db.acting("bot-a", "a") as c:
            sight(c, public, "a", "contradicted", "entry", bad)
    with db.acting("bot-a", "a") as c:
        for entry in (public, limited):
            sight(c, entry, "a", "contradicted", "entry", f"entry:{open_}")
    assert look(db, public) == look(db, limited) == "doubtful"


# --- Life

def test_the_same_sentence_lives_only_once(db):
    with refused("23505"), db.acting("bot-a", "a") as c:
        add(c)
        add(c)
    with db.acting("bot-a", "a") as c:
        add(c)
    with db.acting("bot-b", "b") as c:
        add(c, "b")


def test_a_change_needs_a_date(db):
    with refused("23514"), db.acting("bot-a", "a") as c:
        c.execute("INSERT INTO entries (kind, text, about, team_id, created_by) VALUES ('change', %s, 'screen:/', 'a', 'bot-a')", [TEXT])


def remove(c, id, why="wrong"):
    c.execute("UPDATE entries SET removed_at = now(), removed_why = %s WHERE id = %s", [why, id])


def test_only_a_person_removes_and_brings_back(db):
    with db.acting("bot-a", "a") as c:
        id = add(c)
    with refused("KN403", "may not"), db.acting("bot-a", "a") as c:
        remove(c, id)
    with refused("23514"), db.acting("qa-a", "a") as c:
        remove(c, id, None)
    with db.acting("qa-a", "a") as c:
        remove(c, id)
    assert look(db, id) == "removed"
    for what in ("SELECT restore_entry(%s)", "UPDATE entries SET removed_at = NULL, removed_why = NULL WHERE id = %s"):
        with refused("KN403"), db.acting("bot-a", "a") as c:
            c.execute(what, [id])
    with refused("KN403"), db.acting("qa-b", "b") as c:
        c.execute("SELECT restore_entry(%s)", [id])
    with db.acting("qa-a", "a") as c:
        c.execute("SELECT restore_entry(%s)", [id])
    assert look(db, id) == "valid"


def test_what_was_removed_can_be_saved_again(db):
    with db.acting("qa-a", "a") as c:
        id = add(c, client="qa-a")
        remove(c, id)
        add(c, client="qa-a")
    with refused("KN409", "lives"), db.acting("qa-a", "a") as c:
        c.execute("SELECT restore_entry(%s)", [id])


def test_a_dead_entry_gets_no_proofs(db):
    with db.acting("qa-a", "a") as c:
        id = add(c, client="qa-a")
        remove(c, id)
    with refused("KN409", "removed"), db.acting("bot-b", "b") as c:
        sight(c, id, "b")


def test_only_a_person_replaces(db):
    with db.acting("bot-a", "a") as c:
        old, new, third = add(c), add(c, text="At most 30 pieces of one product."), add(c, text="At most 40 pieces of one product.")
    with refused("KN403"), db.acting("bot-a", "a") as c:
        c.execute("SELECT replace_entry(%s, %s)", [old, new])
    with refused("KN403"), db.acting("qa-b", "b") as c:
        c.execute("SELECT replace_entry(%s, %s)", [old, new])
    with db.acting("qa-a", "a") as c:
        c.execute("SELECT replace_entry(%s, %s)", [old, new])
    assert look(db, old) == "replaced"
    for a, b, code in ((new, old, "KN422"), (new, new, "KN422"), (old, third, "KN409")):  # by a dead one, by itself, a dead one
        with refused(code), db.acting("qa-a", "a") as c:
            c.execute("SELECT replace_entry(%s, %s)", [a, b])
    with db.acting("qa-a", "a") as c:
        c.execute("SELECT restore_entry(%s)", [old])
    assert look(db, old) == "valid"


def test_any_team_answers_an_open_question(db):
    with db.acting("bot-a", "a") as c:
        question = add(c, kind="question", text="Who may cancel a paid order?")
        limited = add(c, kind="question", text="Who may cancel a shipped order?", visible_to=["b"])
    with db.acting("bot-b", "b") as c:
        hidden, answer = add(c, "b", "Support may cancel it.", visible_to=["a"]), add(c, "b", "Only support may cancel it.")
    with refused("KN409", "limited"), db.acting("bot-b", "b") as c:
        c.execute("SELECT replace_entry(%s, %s)", [question, hidden])
    with db.acting("bot-b", "b") as c:
        c.execute("SELECT replace_entry(%s, %s)", [question, answer])
        c.execute("SELECT replace_entry(%s, %s)", [limited, hidden])
    assert look(db, question) == look(db, limited) == "replaced"
    with db.acting("bot-a", "a") as c:  # that was no answer
        c.execute("SELECT restore_entry(%s)", [question])
    assert look(db, question) == "valid"


def test_every_change_is_written_down(db):
    with db.acting("bot-a", "a") as c:
        id = add(c)
        c.execute("UPDATE entries SET text = 'At most 30 pieces of one product.' WHERE id = %s", [id])
        sight(c, id)
    client, before, after = db.admin.execute("SELECT client_id, before, after FROM changes").fetchone()
    assert (client, before, after) == ("bot-a", {"text": TEXT}, {"text": "At most 30 pieces of one product."})


# --- Two sessions at the same moment

def at_once(db, *work):
    """All of them have begun before the first one ends."""
    errors, ready = [None] * len(work), threading.Barrier(len(work))

    def run(i, client, team, do):
        try:
            with db.acting(client, team) as c:
                c.execute("SELECT count(*) FROM entries").fetchone()
                ready.wait(5)
                do(c)
                threading.Event().wait(0.3)
        except psycopg.Error as e:
            errors[i] = e.sqlstate
    threads = [threading.Thread(target=run, args=(i, *w)) for i, w in enumerate(work)]
    [t.start() for t in threads]
    [t.join(10) for t in threads]
    return errors


def test_an_objection_is_not_lost(db):
    with db.acting("bot-a", "a") as c:
        id = add(c)
    assert at_once(db, ("bot-b", "b", lambda c: sight(c, id, "b", "contradicted")), ("bot-c", "c", lambda c: sight(c, id, "c"))) == [None, None]
    assert look(db, id) == "doubtful"


def test_two_repairs_count_as_two(db):
    with db.acting("bot-a", "a") as c:
        id = add(c, kind="solved")
    at_once(db, *[("plug-a", "a", lambda c, n=n: sight(c, id, proof="test", link=f"run {n}", checked=True)) for n in (1, 2)])
    assert look(db, id, "trust") == "proven"


def test_a_proof_does_not_land_on_a_sentence_changed_meanwhile(db):
    with db.acting("bot-a", "a") as c:
        id = add(c)
    old = look(db, id, "wording")

    def reword(c):
        c.execute("UPDATE entries SET text = 'At most 30 pieces of one product.' WHERE id = %s", [id])
        sight(c, id, proof="ticket", link="T-1")

    def slow(c):
        threading.Event().wait(0.1)
        sight(c, id, checked=True, wording=old)
    assert at_once(db, ("bot-a", "a", reword), ("plug-a", "a", slow)) == [None, "KN409"]
    assert look(db, id, "trust") == "stated"


def test_forget_waits_until_nothing_is_on_its_way_to_mem0(db):
    with db.acting("bot-a", "a") as c:
        id = add(c)
    done = threading.Event()
    with psycopg.connect(db.server.url(db.name)) as worker:
        worker.execute("SELECT pg_advisory_lock(7201)")
        thread = threading.Thread(target=lambda: (db.one("SELECT forget(%s)", id), done.set()))
        thread.start()
        assert not done.wait(0.4)
        worker.execute("SELECT pg_advisory_unlock(7201)")
        assert done.wait(5)
    thread.join()


def test_nobody_can_block_the_database_for_long(db):
    limits = dict(row for c in (db.service(),) for row in c.execute("SELECT name, setting::int FROM pg_settings WHERE name IN ('statement_timeout', 'lock_timeout', 'idle_in_transaction_session_timeout')"))
    assert all(0 < limit <= 30_000 for limit in limits.values()) and len(limits) == 3, limits
