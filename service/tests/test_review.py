"""What the last review found. Each of these failed before its fix."""
import json
import os
import subprocess
import sys
import time
from types import SimpleNamespace

import pytest

import knowledge.meaning
import stand_in
from conftest import KEYS, Api
from knowledge import admin
from knowledge.importer import duplicates, read_bugs
from knowledge.meaning import Meaning
from knowledge.redact import redact
from knowledge.store import Caller, Proof, Refused

A, QA, B = Caller("bot-a", "a"), Caller("qa-a", "a"), Caller("bot-b", "b")


@pytest.fixture
def api(db, embeddings, tmp_path):
    a = Api(db, embeddings, tmp_path)
    yield a
    a.stop()


def save(store, text, who=A, kind="behaviour"):
    return store.save(who, kind=kind, text=text, about="screen:/cart", proof=Proof("page", "/cart"))["id"]


def measure(api, db, embeddings, file, questions):
    file.write_text("\n".join(map(json.dumps, questions)))
    return subprocess.run([sys.executable, "-m", "knowledge.measure", str(file)], capture_output=True, text=True,
                          env=Api.environment(db, embeddings) | {"KNOWLEDGE_URL": f"http://127.0.0.1:{api.port}", "KNOWLEDGE_KEY": KEYS["bot-a"]})


def test_nothing_is_measured_while_entries_are_still_on_their_way(api, db, embeddings, tmp_path, monkeypatch):
    real = stand_in.numbers_of
    monkeypatch.setattr(stand_in, "numbers_of", lambda text, size: (time.sleep(.05), real(text, size))[1])
    for n in range(60):
        api.save(f"A voucher number{n} is rejected.", f"ticket:T-{n}")
    done = measure(api, db, embeddings, tmp_path / "q.jsonl", [{"question": "coupon number3 denied", "expected": ["ticket:T-3"]}])
    assert done.returncode == 1 and "not ready" in done.stderr, done.stdout + done.stderr


@pytest.mark.parametrize("how", ["remove", "forget"])
def test_an_answer_of_two_same_questions_can_go(db, store, how):
    first, answer = save(store, "How long is a session?", kind="question"), save(store, "A session is 30 minutes.")
    store.replace(B, first, answer)
    again = save(store, "How long is a session?", QA, "question")
    store.replace(B, again, answer)
    store.remove(QA, answer, "wrong") if how == "remove" else admin.forget(db.admin, answer)
    assert (store.read(A, first)["state"], store.read(A, again)["state"]) == ("replaced", "valid") if how == "remove" else store.read(A, again)["state"] == "valid"


def test_a_lost_key_is_replaced_and_a_key_gets_another_team(db):
    env = os.environ | {"KNOWLEDGE_ADMIN_URL": db.server.url(db.name)}
    run = lambda *args: subprocess.run([sys.executable, "-m", "knowledge.admin", *args], capture_output=True, text=True, env=env)
    old = run("add-client", "lost", "Lost", "--teams", "a").stdout.strip()
    done = run("new-key", "lost")
    assert done.returncode == 0 and done.stdout.startswith("know_"), done.stderr
    keys = [key for key, in db.admin.execute("SELECT key_hash FROM clients WHERE id = 'lost'")]
    assert keys == [admin.fingerprint(done.stdout.strip())] and keys != [admin.fingerprint(old)]
    assert run("add-to-team", "lost", "b").returncode == 0
    assert db.admin.execute("SELECT array_agg(team_id ORDER BY team_id) FROM client_teams WHERE client_id = 'lost'").fetchone()[0] == ["a", "b"]
    for wrong in (["new-key", "nobody"], ["add-to-team", "lost", "nowhere"], ["new-key", "sync"]):
        assert run(*wrong).returncode == 1, wrong


def test_a_cookie_does_not_eat_the_rest_of_the_bug():
    row = {"Issue key": "P-1", "Summary": "Checkout answers 500", "Resolution": "Fixed", "Description": "Cookie: sid=abc\n\nActual: ORDERS_633, no currency."}
    text = redact(read_bugs([row])[0][0]["text"])
    assert "ORDERS_633" in text and "abc" not in text


def test_a_question_does_not_name_its_answer():
    rows = [{"Issue key": "PAY-9", "Summary": "x", "Description": "", "Resolution": "Fixed", "Inward issue link (Duplicate)": ""},
            {"Issue key": "PAY-90", "Summary": "Total is wrong, same as PAY-9", "Description": "See PAY-9 and PAY-91.", "Resolution": "Duplicate", "Inward issue link (Duplicate)": "PAY-9"}]
    (question,), _ = duplicates(rows)
    assert "PAY-9 " not in question["question"] + " " and "PAY-91" in question["question"] and question["expected"] == ["ticket:PAY-9"]


def test_another_model_is_noticed_while_people_search(db, embeddings, monkeypatch):
    late, real = [0.0], time.monotonic
    monkeypatch.setattr(knowledge.meaning, "time", SimpleNamespace(monotonic=lambda: real() + late[0]))
    meaning = Meaning(db.settings(EMBEDDING_URL=embeddings.url), timeout=1, rest=0.5)
    try:
        assert meaning.alive()
        embeddings.other, said = True, []
        for _ in range(12):
            late[0] += 3
            meaning.near("voucher")
            said.append(meaning.alive())
            if not said[-1]:
                break  # from here on it refuses to search by meaning
        assert said[0] and not said[-1], said
    finally:
        meaning.close()


def test_the_measurement_names_the_question_that_the_model_refuses(api, db, embeddings, tmp_path):
    api.save("A voucher works once.", "ticket:T-1")
    while api.call("GET", "/health", key=None)[1]["waiting"]:
        time.sleep(.1)
    embeddings.refuses = "poison"
    done = measure(api, db, embeddings, tmp_path / "q.jsonl", [{"question": "voucher twice", "expected": ["ticket:T-1"]}, {"question": "poison voucher", "expected": ["ticket:T-1"]}])
    assert done.returncode == 1 and "line 2" in done.stderr, done.stderr


def test_an_objection_does_not_outlive_its_entry(db, store):
    old, new = save(store, "A session is 30 minutes."), save(store, "A session is 60 minutes.")
    with db.acting("qa-a", "a") as c:
        c.execute("UPDATE entries SET removed_at = now(), removed_why = 'wrong' WHERE id = %s", [new])
        with pytest.raises(Exception, match="lock timeout"), db.acting("bot-a", "a") as d:
            d.execute("SET LOCAL lock_timeout = '300ms'")
            d.execute("INSERT INTO sightings (entry_id, team_id, result, proof, link) VALUES (%s, 'a', 'contradicted', 'entry', %s)", [old, f"entry:{new}"])
    assert store.read(A, old)["state"] == "valid"


def test_a_bot_is_not_sent_to_an_entry_that_is_gone_too(store):
    first, second = save(store, "A session is 30 minutes."), save(store, "A session is 60 minutes.")
    store.replace(QA, first, second)
    with pytest.raises(Refused, match=f"replaced by entry {second}. Object to that one"):
        save(store, "A session is 30 minutes.")
    store.remove(QA, second, "wrong")
    with pytest.raises(Refused, match=f"bring entry {first} back"):
        save(store, "A session is 30 minutes.")


def test_strange_requests_are_no_fault(api):
    assert [api.call(method, path, *body)[0] for method, path, *body in (
        ("GET", "/v1/entries/0"), ("GET", f"/v1/entries/{2**70}"), ("POST", f"/v1/entries/{2**70}/restore"), ("GET", "/v1/entries?about=%00abc"))] == [404, 404, 404, 422]
