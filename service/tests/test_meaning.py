import threading
import time

import psycopg
import pytest

from knowledge import admin
from knowledge.meaning import Meaning, Unavailable, Worker, catch_up, waiting
from knowledge.store import Caller, Proof

A, QA = Caller("bot-a", "a"), Caller("qa-a", "a")
PAGE = Proof("page", "/cart")


@pytest.fixture
def meaning(db, embeddings):
    m = Meaning(db.settings(EMBEDDING_URL=embeddings.url), timeout=1, rest=0.5)
    yield m
    m.close()


def save(store, text, who=A, **more):
    return store.save(who, kind="behaviour", text=text, about="screen:/cart", proof=PAGE, **more)


def ids(found):
    return [id for id, _ in found]


def memories(db):
    return [text for text, in db.admin.execute("SELECT payload ->> 'data' FROM mem0.memories WHERE payload ->> 'user_id' = 'shared' ORDER BY 1")]


def test_a_model_that_hangs_leaves_time_for_the_search_by_words(db, embeddings):
    """Programs such as Hive wait 5 seconds for the whole answer."""
    m = Meaning(db.settings(EMBEDDING_URL=embeddings.url))
    embeddings.down()
    start = time.monotonic()
    with pytest.raises(Unavailable):
        m.near("how many pieces")
    took = time.monotonic() - start
    embeddings.up()
    m.close()
    assert took < 4, took


def test_a_new_entry_is_found_by_meaning(store, meaning):
    cart, voucher = save(store, "At most 20 pieces fit in the cart."), save(store, "A voucher is rejected when it is used again.", Caller("bot-b", "b"))
    assert waiting(store) == 2 and catch_up(store, meaning) == 2 and waiting(store) == 0
    found = meaning.near("coupon denied twice")
    assert ids(found) == [voucher["id"], cart["id"]]
    assert 0 <= found[1][1] < found[0][1] <= 1
    assert catch_up(store, meaning) == 0


def test_a_new_wording_replaces_the_old_one(db, store, meaning):
    saved = save(store, "At most 20 pieces fit in the cart.")
    catch_up(store, meaning)
    store.change(A, saved["id"], saved["wording"], PAGE, text="At most 30 pieces fit in the cart.")
    assert catch_up(store, meaning) == 1
    assert memories(db) == ["At most 30 pieces fit in the cart."]


def test_removed_and_brought_back(db, store, meaning):
    saved = save(store, "At most 20 pieces fit in the cart.")
    catch_up(store, meaning)
    store.remove(QA, saved["id"], "wrong")
    assert waiting(store) == 1 and catch_up(store, meaning) == 1 and memories(db) == []
    store.restore(QA, saved["id"])
    assert catch_up(store, meaning) == 1 and ids(meaning.near("cart")) == [saved["id"]]


def test_a_crash_between_mem0_and_our_table_leaves_one_memory(db, store, meaning):
    saved = save(store, "At most 20 pieces fit in the cart.")
    meaning.put(saved["id"], "At most 20 pieces fit in the cart.", None)  # and then the power went off
    assert catch_up(store, meaning) == 1
    assert len(memories(db)) == 1


def test_a_memory_that_is_gone_is_written_again(db, store, meaning):
    saved = save(store, "At most 20 pieces fit in the cart.")
    catch_up(store, meaning)
    db.admin.execute("DELETE FROM mem0.memories")
    store.change(A, saved["id"], saved["wording"], PAGE, text="At most 30 pieces fit in the cart.")
    assert catch_up(store, meaning) == 1 and memories(db) == ["At most 30 pieces fit in the cart."]
    db.admin.execute("DELETE FROM mem0.memories")
    store.remove(QA, saved["id"], "wrong")
    assert catch_up(store, meaning) == 1 and waiting(store) == 0


def test_the_embedding_model_is_down(store, meaning, embeddings):
    save(store, "At most 20 pieces fit in the cart.")
    embeddings.down()
    start = time.monotonic()
    with pytest.raises(Unavailable):
        meaning.put(1, "At most 20 pieces fit in the cart.", None)
    with pytest.raises(Unavailable):
        catch_up(store, meaning)
    assert time.monotonic() - start < 4 and waiting(store) == 1
    with pytest.raises(Unavailable):
        meaning.near("cart")
    start = time.monotonic()
    with pytest.raises(Unavailable):
        meaning.near("cart")
    assert time.monotonic() - start < 0.2, "for a while nobody waits for it again"
    embeddings.up()
    assert catch_up(store, meaning) == 1
    assert len(meaning.near("cart")) == 1, "it answered again, so the pause is over"


def test_a_text_the_model_refuses_does_not_stop_the_others(store, meaning, embeddings, caplog):
    embeddings.refuses = "poison"
    save(store, "This text is poison for the model.")
    good = save(store, "At most 20 pieces fit in the cart.")
    catch_up(store, meaning)
    assert waiting(store) == 0 and ids(meaning.near("cart")) == [good["id"]]
    assert "entry 1" in caplog.text and "poison" not in caplog.text
    store.change(A, good["id"], good["wording"], PAGE, text="At most 20 pieces fit in the cart, says the poison.")
    catch_up(store, meaning)
    assert waiting(store) == 0 and meaning.near("cart") == []


def test_a_text_that_breaks_the_model_does_not_stop_the_others(store, meaning, embeddings):
    embeddings.refuses, embeddings.code = "poison", 500
    bad, good = save(store, "This text is poison for the model."), save(store, "At most 20 pieces fit in the cart.")
    assert catch_up(store, meaning) == 1 and waiting(store) == 1 and ids(meaning.near("cart")) == [good["id"]]
    asked = len(embeddings.seen)
    assert catch_up(store, meaning) == 0 and len(embeddings.seen) == asked, "not again every two seconds"
    embeddings.refuses = None
    meaning.later.clear()  # as if ten minutes were over
    assert catch_up(store, meaning) == 1 and waiting(store) == 0 and bad["id"] in ids(meaning.near("poison"))


@pytest.mark.parametrize("code", [400, 401, 404, 413, 422, 429, 500, 503])
def test_a_model_that_refuses_everything_is_down(store, meaning, embeddings, code):
    embeddings.refuses, embeddings.code = "", code
    save(store, "At most 20 pieces fit in the cart.")
    with pytest.raises(Unavailable):
        catch_up(store, meaning)
    assert waiting(store) == 1 and meaning.alive() is False


@pytest.mark.parametrize("answer", [b"<html>Please sign in</html>", b"{}", b"[]", b'{"data": []}', b'{"data": [{"embedding": null}]}', b'{"data": [{"embedding": [1, 2]}]}',
                                    b'{"error": "overloaded"}', b'{"data": [{"embedding": [' + b"NaN, " * 1023 + b"NaN]}]}"])
def test_an_answer_without_numbers_is_no_answer(store, meaning, embeddings, answer):
    embeddings.garbage = answer
    save(store, "At most 20 pieces fit in the cart.")
    with pytest.raises(Unavailable):
        catch_up(store, meaning)
    assert waiting(store) == 1
    with pytest.raises(Unavailable):
        meaning.near("cart")


def test_only_what_every_server_understands_is_sent(store, meaning, embeddings):
    save(store, "At most 20 pieces fit in the cart.")
    catch_up(store, meaning)
    meaning.near("cart")
    assert {key for body in embeddings.seen for key in body} == {"model", "input", "encoding_format"}
    assert {body["model"] for body in embeddings.seen} == {"embedding"}


def test_the_index_gives_100(db, meaning):
    for n in range(420):  # the first 270 are the best ones, and only team b may see them
        meaning.put(n + 1, f"The rule of the cart, {n}." if n < 270 else f"Rule {n} of the cart is another thing.", None, ["b"] if n < 270 else None)
    db.admin.execute(f"ALTER ROLE mem0 IN DATABASE {db.name} SET enable_seqscan = off")
    try:
        meaning._pool.drain()  # new connections, so that the setting counts
        assert len(meaning.near("The rule of the cart.", "b")) == 100
        others = ids(meaning.near("The rule of the cart.", "a"))
        assert len(others) == 100 and min(others) > 270
        with psycopg.connect(db.server.url(db.name, "mem0")) as c:
            plan = str(c.execute("EXPLAIN SELECT id FROM memories ORDER BY vector <=> (SELECT vector FROM memories LIMIT 1) LIMIT 400").fetchall())
            assert "memories_hnsw_idx" in plan, "otherwise this test shows nothing"
    finally:
        db.admin.execute(f"ALTER ROLE mem0 IN DATABASE {db.name} RESET enable_seqscan")


def test_an_entry_reworded_while_it_was_being_sent(db, store, meaning):
    saved = save(store, "At most 20 pieces fit in the cart.")
    put = meaning.put

    def slow(entry, text, memory_id, seen_by):
        done = put(entry, text, memory_id, seen_by)
        store.change(A, entry, saved["wording"], PAGE, text="At most 30 pieces fit in the cart.")
        return done
    meaning.put = slow
    catch_up(store, meaning)
    meaning.put = put
    assert waiting(store) == 1 and catch_up(store, meaning) == 1
    assert memories(db) == ["At most 30 pieces fit in the cart."]


def test_only_one_worker_at_a_time(store, meaning):
    save(store, "At most 20 pieces fit in the cart.")
    with store.pool.connection() as other:
        other.execute("SELECT pg_advisory_lock(%s)", [admin.WORKER_LOCK])
        assert catch_up(store, meaning) == 0
        other.execute("SELECT pg_advisory_unlock(%s)", [admin.WORKER_LOCK])
    assert catch_up(store, meaning) == 1


def test_another_model_is_refused_until_it_was_filled_again(db, store, meaning, embeddings):
    saved = save(store, "At most 20 pieces fit in the cart.")
    catch_up(store, meaning)
    embeddings.size = 512
    other = db.settings(EMBEDDING_URL=embeddings.url, EMBEDDING_MODEL="other", EMBEDDING_SIZE="512")
    with pytest.raises(ValueError, match="reindex"):
        Meaning(other)
    meaning.close()
    admin.reindex(db.admin, "other", 512)
    new = Meaning(other)
    assert waiting(store) == 1 and catch_up(store, new) == 1 and ids(new.near("cart")) == [saved["id"]]
    new.close()


def test_another_model_behind_the_same_name_is_noticed(db, store, meaning, embeddings, caplog):
    saved = save(store, "At most 20 pieces fit in the cart.")
    catch_up(store, meaning)
    embeddings.other = True
    new = Meaning(db.settings(EMBEDDING_URL=embeddings.url), timeout=1)
    try:
        assert new.alive() is False and "reindex" in caplog.text
        with pytest.raises(Unavailable):
            new.near("cart")
        with pytest.raises(Unavailable):
            catch_up(store, new)
        new.close()
        admin.reindex(db.admin, "embedding", 1024)
        new = Meaning(db.settings(EMBEDDING_URL=embeddings.url), timeout=1)
        assert new.alive() is True and catch_up(store, new) == 1 and ids(new.near("At most 20 pieces")) == [saved["id"]]
    finally:
        new.close()


def test_the_worker_does_it_by_itself(store, meaning, embeddings):
    embeddings.down()
    worker = Worker(store, meaning, pause=0.05, rest=0.2)
    worker.start()
    save(store, "At most 20 pieces fit in the cart.")
    threading.Event().wait(1.3)
    assert waiting(store) == 1 and worker.is_alive()
    embeddings.up()
    for _ in range(100):
        if waiting(store) == 0:
            break
        threading.Event().wait(0.05)
    assert waiting(store) == 0
    worker.stop()
    assert not worker.is_alive()
