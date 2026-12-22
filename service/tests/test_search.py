import time
from datetime import datetime, timedelta, timezone

import pytest

from knowledge.meaning import Meaning, catch_up
from knowledge.search import find
from knowledge.store import Caller, Proof

A, B, C, QA = Caller("bot-a", "a"), Caller("bot-b", "b"), Caller("bot-c", "c"), Caller("qa-a", "a")
PAGE = Proof("page", "/cart", "the words there")
HOWS = ("both", "words", "meaning")


@pytest.fixture
def meaning(db, embeddings):
    m = Meaning(db.settings(EMBEDDING_URL=embeddings.url), timeout=1)
    yield m
    m.close()


def save(store, text, who=A, about="screen:/cart", kind="behaviour", **more):
    return store.save(who, kind=kind, text=text, about=about, proof=PAGE, **more)["id"]


def ids(found):
    return [e["id"] for e in found["entries"]]


def test_what_comes_back(store, meaning):
    id = save(store, "At most 20 pieces fit in the cart.", applies_to={"brand": "north"})
    store.prove(B, id, store.read(A, id)["wording"], Proof("ticket", "SHOP-7"))
    catch_up(store, meaning)
    found = find(store, meaning, C, "How many pieces fit in the cart?")
    assert found["by_meaning"] is True
    [entry] = found["entries"]
    assert set(entry) == {"id", "kind", "text", "about", "team", "trust", "state", "wording", "check_again", "applies_to", "visible_to", "confirmed_at", "similarity", "words", "proofs", "proof", "objection"}
    assert (entry["id"], entry["team"], entry["trust"], entry["state"], entry["check_again"], entry["applies_to"], entry["proofs"]) == (id, "a", "stated", "valid", False, {"brand": "north"}, 2)
    assert entry["wording"] == store.read(A, id)["wording"]
    assert (entry["proof"]["proof"], entry["proof"]["link"], entry["proof"]["quote"]) == ("ticket", "SHOP-7", None)
    assert 0 < entry["similarity"] <= 1 and 0 < entry["words"] <= 1 and entry["objection"] is None


def test_an_error_code_is_found_by_its_words(store, meaning):
    for n in range(30):
        save(store, f"Checkout fails with an error in case {n}, the page shows a message.")
    right = save(store, "ORDERS_633 means that the test data has no currency.", about="error:ORDERS_633")
    assert ids(find(store, meaning, A, "Checkout fails, the page shows a message with the error ORDERS_633", how="words"))[0] == right


def test_an_exact_code_stays_on_top_of_many_that_look_like_the_question(store, meaning):
    right = save(store, "ORDERS_633 means that the budget of the campaign is empty.")
    for n in range(40):
        save(store, f"The checkout fails after the voucher on page {n}.")
    catch_up(store, meaning)
    found = ids(find(store, meaning, A, "The checkout fails after the voucher with ORDERS_633"))
    assert right in found[:3], found


def test_both_uses_the_words_and_the_meaning(store, meaning):
    by_words, by_meaning = save(store, "The answer was TIMEOUT_77."), save(store, "A voucher is rejected when it is used again.")
    for n in range(8):
        save(store, f"Page {n} of the shop shows a picture.")
    catch_up(store, meaning)
    found = {e["id"]: (e["words"], e["similarity"]) for e in find(store, meaning, A, "coupon denied twice TIMEOUT_77")["entries"]}
    assert found[by_words][0] and found[by_meaning][0] is None and found[by_meaning][1] > 0.3


def test_many_limited_entries_do_not_hide_a_public_one(store, meaning):
    for n in range(120):
        save(store, f"The voucher is rejected at the checkout, case {n}.", B, visible_to=["c"])
    public = save(store, "A coupon is denied in the basket of the shop.")
    while catch_up(store, meaning):
        pass
    assert ids(find(store, meaning, A, "The voucher is rejected at the checkout", how="meaning")) == [public]
    assert len(ids(find(store, meaning, C, "The voucher is rejected at the checkout", how="meaning", limit=50))) == 50


def test_letters_that_can_be_written_in_two_ways(store, meaning, embeddings):
    one, two = "Поръчай билета от екрана с \u0439.", "Поръчай билета от екрана с \u0438\u0306."
    assert one != two
    id = save(store, two)
    assert store.read(A, id)["text"] == one and save(store, one) == id
    assert ids(find(store, meaning, A, "поръча\u0438\u0306", how="words")) == [id]
    assert ids(find(store, meaning, A, "half of a smiley \ud83d билета", how="words")) == [id]


def test_an_answer_without_numbers_leaves_the_words(store, meaning, embeddings):
    id = save(store, "A voucher works once.")
    embeddings.garbage = b"<html>Please sign in</html>"
    found = find(store, meaning, A, "voucher")
    assert ids(found) == [id] and not found["by_meaning"]


def test_rare_words_count_more(store, meaning):
    for n in range(20):
        save(store, f"The page shows the total and the price of the product number {n}.")
    common = save(store, "The page shows the price of the product and the total on the page.")
    rare = save(store, "A voucher works once.")
    assert ids(find(store, meaning, A, "Why does the page not show the price of the product with the voucher?", how="words"))[0] == rare
    assert common != rare


def test_part_of_a_dotted_name(store, meaning):
    id = save(store, "The import stops with java.lang.NullPointerException when the file is empty.")
    save(store, "Something else about the import of a file.")
    assert ids(find(store, meaning, A, "NullPointerException", how="words")) == [id]


def test_other_words_are_found_by_meaning(store, meaning):
    id = save(store, "A voucher is rejected when it is used again.")
    save(store, "Orders are sent within two days.")
    catch_up(store, meaning)
    assert ids(find(store, meaning, A, "coupon denied twice", how="words")) == []
    for how in ("both", "meaning"):
        assert ids(find(store, meaning, A, "coupon denied twice", how=how))[0] == id


def test_a_limited_entry_never_reaches_another_team(store, meaning):
    id = save(store, "The hidden voucher works again and again.", visible_to=["b"])
    catch_up(store, meaning)
    for how in HOWS:
        assert ids(find(store, meaning, A, "voucher again", how=how)) == ids(find(store, meaning, B, "voucher again", how=how)) == [id]
        assert find(store, meaning, C, "voucher again", how=how)["entries"] == []


def test_it_says_who_may_read_an_entry(store, meaning):
    """So a program that passes it on knows whom it may tell."""
    save(store, "The hidden voucher works again and again.", visible_to=["b"])
    save(store, "Everybody may use the voucher once.")
    save(store, "This voucher is a secret of our team.", visible_to=[])
    found = {e["text"].split()[0]: e["visible_to"] for e in find(store, meaning, A, "voucher", how="words")["entries"]}
    assert found == {"The": ["b"], "Everybody": None, "This": []}


def test_the_numbers_show_nothing_of_limited_entries(store, meaning):
    save(store, "A voucher works once.")
    save(store, "The cart shows the total.")
    before = find(store, meaning, C, "voucher total", how="words")
    for n in range(5):
        save(store, f"Voucher number {n} is only for us.", visible_to=[])
    assert find(store, meaning, C, "voucher total", how="words") == before
    assert find(store, meaning, A, "voucher total", how="words") != before


def test_replaced_and_removed_are_not_found(store, meaning):
    old, new, gone = save(store, "A voucher works once."), save(store, "A voucher works two times."), save(store, "A voucher works for ever.")
    catch_up(store, meaning)
    store.replace(QA, old, new)
    store.remove(QA, gone, "wrong")
    for how in HOWS:  # Mem0 still has all three
        assert ids(find(store, meaning, B, "voucher works", how=how)) == [new]


def test_a_doubtful_one_is_found_and_marked(store, meaning):
    id = save(store, "A voucher works once.")
    store.prove(B, id, store.read(A, id)["wording"], Proof("page", "/pay", "twice"), "contradicted")
    [entry] = find(store, meaning, C, "voucher", how="words")["entries"]
    assert entry["state"] == "doubtful" and entry["proofs"] == 1 and entry["proof"]["link"] == "/cart"
    assert (entry["objection"]["team"], entry["objection"]["link"], entry["objection"]["quote"], entry["objection"]["checked"]) == ("b", "/pay", "twice", False)


def test_every_question_is_recorded(db, store, meaning, embeddings):
    id = save(store, "A voucher works once.")
    find(store, meaning, C, "voucher with password=Winter2026!", how="words")
    find(store, meaning, Caller("hive", "b"), "nothing like that", how="words")
    rows = db.admin.execute("SELECT client_id, team_id, question, found, by_meaning FROM searches ORDER BY id").fetchall()
    assert [(r[0], r[1], r[3], r[4]) for r in rows] == [("bot-c", "c", [id], False), ("hive", "b", [], False)]
    assert rows[0][2].startswith("voucher with password=") and "Winter" not in rows[0][2]


def test_a_change_after_its_date_is_marked_until_somebody_looked(db, store, meaning):
    now = datetime.now(timezone.utc)
    late = save(store, "Since Monday a voucher works twice.", kind="change", check_after=now - timedelta(days=1))
    db.admin.execute("UPDATE sightings SET seen_at = now() - interval '9 days'")
    early = save(store, "Since Tuesday a voucher works for ever.", kind="change", check_after=now + timedelta(days=1))
    assert {e["id"]: e["check_again"] for e in find(store, meaning, A, "voucher", how="words")["entries"]} == {late: True, early: False}
    store.prove(B, late, store.read(A, late)["wording"], PAGE)
    assert {e["id"]: e["check_again"] for e in find(store, meaning, A, "voucher", how="words")["entries"]} == {late: False, early: False}


def test_a_proof_that_is_limited_is_not_shown(store, meaning):
    id = save(store, "A voucher works once.")
    store.prove(B, id, store.read(A, id)["wording"], Proof("document", "WIKI/secret-page", "once", visible_to=[]))
    [entry] = find(store, meaning, C, "voucher", how="words")["entries"]
    assert entry["proofs"] == 1 and entry["proof"]["link"] == "/cart"


def test_limit(store, meaning):
    for n in range(8):
        save(store, f"A voucher works once, says rule {n}.")
    catch_up(store, meaning)
    assert len(ids(find(store, meaning, A, "voucher"))) == 5 and len(ids(find(store, meaning, A, "voucher", limit=8))) == 8


def test_the_embedding_model_is_down(store, meaning, embeddings):
    id = save(store, "A voucher works once.")
    embeddings.down()
    start = time.monotonic()
    found = find(store, meaning, A, "voucher")
    assert ids(found) == [id] and found["by_meaning"] is False
    assert find(store, meaning, A, "voucher", how="meaning") == {"by_meaning": False, "entries": []}
    assert time.monotonic() - start < 3


def test_a_question_without_words(store, meaning, embeddings):
    save(store, "A voucher works once.")
    catch_up(store, meaning)
    embeddings.seen.clear()
    for question in ("???", "  ", "\x00"):
        assert find(store, meaning, A, question)["entries"] == []
    assert embeddings.seen == []


def test_quotes_and_signs_in_a_question(store, meaning):
    id = save(store, "The name O'Brien\\Smith breaks the form.")
    assert ids(find(store, meaning, A, "O'Brien\\Smith & | ! ( ) :* <-> '; DROP TABLE entries", how="words")) == [id]


def test_a_long_stack_trace(store, meaning, embeddings):
    first, last = save(store, "ORDERS_633 means that the test data has no currency."), save(store, "CURRENCY_MISSING is repaired by running the seed script.")
    for n in range(20):
        save(store, f"Something else about the shop, number {n}.")
    trace = "Checkout failed with ORDERS_633\n" + "\n".join(f"    at com.shop.Cart.step{n}(Cart.java:{n})" for n in range(250)) + "\nCaused by: CURRENCY_MISSING"
    assert len(trace) > 10_000
    catch_up(store, meaning)
    embeddings.seen.clear()
    find(store, meaning, A, trace)
    [sent] = embeddings.seen[0]["input"]
    assert "CURRENCY_MISSING" in sent and "step1(" in sent and "step2(" not in sent
    best = find(store, meaning, A, trace, how="words")["entries"][:2]
    assert {e["id"] for e in best} == {first, last}
    assert all(e["words"] > 0.1 for e in best), "250 lines of the trace must not make the right ones look like a weak match"


def test_a_long_question_without_frames(store, meaning, embeddings):
    find(store, meaning, A, "begin " + "word " * 5000 + "end")
    [sent] = embeddings.seen[-1]["input"]
    assert len(sent) <= 2010 and sent.startswith("begin") and sent.endswith("end")


def test_no_secret_goes_to_the_embedding_model(store, meaning, embeddings):
    find(store, meaning, A, "login with password=Winter2026! fails")
    assert "Winter" not in str(embeddings.seen)


def test_bulgarian(store, meaning):
    id = save(store, "Ваучерът не може да се използва два пъти.")
    save(store, "Поръчката може да се откаже до 30 минути.")
    assert ids(find(store, meaning, A, "ВАУЧЕРЪТ", how="words")) == [id]


def test_nothing_known_is_empty(db, store, embeddings):
    strict = Meaning(db.settings(EMBEDDING_URL=embeddings.url, KNOWLEDGE_MIN_SIMILARITY="0.5", KNOWLEDGE_MIN_WORDS="0.4"))
    try:
        id = save(store, "A voucher works once.")
        for n in range(10):
            save(store, f"The delivery takes {n} days in the winter.")
        catch_up(store, strict)
        assert ids(find(store, strict, A, "voucher works")) == [id]
        assert find(store, strict, A, "How long does the training of a new colleague take in the winter?") == {"by_meaning": True, "entries": []}
    finally:
        strict.close()


def test_the_right_entry_among_2000_others(db, store, meaning):
    right = save(store, "ORDERS_633 means that the test data has no currency.")
    db.admin.execute("ALTER TABLE entries DISABLE TRIGGER needs_proof")
    db.admin.execute("INSERT INTO entries (kind, text, about, team_id, created_by) SELECT 'bug', 'Closed bug: the page ' || n || ' of the shop shows an error after ' || (n * 7919) % 1000 || ' orders', 'ticket:SHOP-' || n, 'b', 'bot-b' FROM generate_series(1, 2000) n")
    db.admin.execute("ALTER TABLE entries ENABLE TRIGGER needs_proof")
    start = time.perf_counter()
    assert ids(find(store, meaning, A, "The shop shows an error page after orders: ORDERS_633 without currency", how="words"))[0] == right
    assert time.perf_counter() - start < 0.5
