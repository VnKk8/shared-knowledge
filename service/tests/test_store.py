import threading
from datetime import datetime, timedelta, timezone

import pytest

from knowledge.store import Caller, Proof, Refused, one_spelling

A, B, C, QA, PLUG = Caller("bot-a", "a"), Caller("bot-b", "b"), Caller("bot-c", "c"), Caller("qa-a", "a"), Caller("plug-a", "a")
TEXT = "At most 20 pieces of one product fit in the cart."
PAGE = Proof("page", "/cart", "At most 20 pieces")
SOON = datetime.now(timezone.utc) + timedelta(days=30)


def save(store, who=A, text=TEXT, kind="behaviour", about="screen:/cart", proof=PAGE, **more):
    return store.save(who, kind=kind, text=text, about=about, proof=proof, **more)


def refused(status, reason=""):
    return pytest.raises(Refused, check=lambda e: e.status == status and reason in e.reason)


def test_save_and_read(store):
    saved = save(store, applies_to={"brand": "north"}, proof=Proof("page", "/cart", "At most 20", version="1.4", environment="test"))
    assert (saved["known"], saved["state"], saved["trust"]) == (False, "valid", "stated")
    entry = store.read(B, saved["id"])
    assert (entry["text"], entry["team"], entry["applies_to"], entry["wording"]) == (TEXT, "a", {"brand": "north"}, saved["wording"])
    [proof] = entry["proofs"]
    assert (proof["proof"], proof["link"], proof["quote"], proof["version"], proof["environment"], proof["result"]) == ("page", "/cart", "At most 20", "1.4", "test", "confirmed")
    assert entry["changes"] == []


def test_an_entry_that_is_not_there(store):
    for do in (lambda: store.read(A, 77), lambda: store.prove(A, 77, "x", PAGE), lambda: store.remove(QA, 77, "wrong"), lambda: store.restore(QA, 77), lambda: store.replace(QA, 77, 78), lambda: store.settle(QA, 77, "x", SOON)):
        with refused(404):
            do()


def test_same_sentence_again_is_one_entry_with_two_proofs(store):
    first, second = save(store), save(store, text=TEXT.upper(), proof=Proof("ticket", "SHOP-7"))
    assert second["known"] and second["id"] == first["id"]
    assert len(store.read(A, first["id"])["proofs"]) == 2


def test_same_sentence_at_the_same_moment(store):
    got, start = [], threading.Barrier(8)

    def run(n):
        start.wait(5)
        try:
            got.append(save(store, proof=Proof("page", f"/cart?{n}")))
        except Exception as e:
            got.append(e)
    threads = [threading.Thread(target=run, args=(n,)) for n in range(8)]
    [t.start() for t in threads]
    [t.join(10) for t in threads]
    assert [type(g) for g in got] == [dict] * 8, got
    assert len({g["id"] for g in got}) == 1 and sum(not g["known"] for g in got) == 1
    assert len(store.read(A, got[0]["id"])["proofs"]) == 8


def test_same_sentence_with_other_limits(store):
    save(store)
    with refused(409, "other teams"):
        save(store, visible_to=["b"])
    limited = save(store, text="Only for team B and us.", visible_to=["b"])
    assert save(store, text="Only for team B and us.", visible_to=["b"])["id"] == limited["id"]
    with refused(404):
        store.read(C, limited["id"])
    with refused(422, "no team x"):
        save(store, text="Only for somebody unknown.", visible_to=["x"])


@pytest.mark.parametrize("written, one", [
    ("call:POST /api/orders/:id/cancel", "call:POST /api/orders/{id}/cancel"),
    ("call:post /api/orders/{orderId}/cancel/", "call:POST /api/orders/{id}/cancel"),
    ("call:GET /api/orders/4711?page=2", "call:GET /api/orders/{id}"),
    ("call:GET /api/orders/6f1d9a52-8a44-4f0e-9d3e-0a1b2c3d4e5f", "call:GET /api/orders/{id}"),
    ("screen: /orders/<order>", "screen:/orders/{id}"),
    ("screen:/", "screen:/"),
    ("screen:/#/cart", "screen:/#/cart"),
    ("call:GET /api/v2/users", "call:GET /api/v2/users"),
    ("error:ORDERS_633", "error:ORDERS_633"),
    ("ticket:PAY-12", "ticket:PAY-12"),
    ("Error: ORDERS_633", "error:ORDERS_633"),
    ("screen:/checkout#step2", "screen:/checkout"),
    ("screen:admin /users/17", "screen:admin /users/{id}"),
])
def test_one_spelling(written, one):
    assert one_spelling(written) == one


def test_an_address_is_not_a_name(store):
    for about in ("screen:https://test1.shop.example/cart", "call:GET https://test1.shop.example/api/orders"):
        with refused(422, "differs between test environments"):
            save(store, about=about)


def test_about_names_one_thing(store):
    for about in ("screen:/cart, call:GET /api/cart", "error:ORDERS_633; ticket:PAY-12"):  # seen in a trial with a real agent
        with refused(422, "one thing"):
            save(store, about=about)
    assert save(store, about="error:cart, price or name is missing")["known"] is False


def test_a_full_stop_or_a_space_more_is_the_same_sentence(store):
    first = save(store)
    for text in (TEXT.rstrip("."), TEXT + "  ", TEXT.replace(" fit", "   fit"), TEXT.rstrip(".") + "!"):
        assert save(store, text=text)["id"] == first["id"]
    assert save(store, text=TEXT.replace("20", "2.0"))["id"] != first["id"]
    assert save(store, text="Orders > 500 need a check.")["id"] != save(store, text="Orders < 500 need a check.")["id"]


def test_what_a_person_removed_does_not_come_back_with_the_next_night(store):
    first = save(store)
    store.remove(QA, first["id"], "only on the test environment")
    with refused(409, "only on the test environment"):
        save(store)
    assert save(store, B)["id"] != first["id"], "another team may say so"
    assert save(store, QA)["known"] is False, "a person may"


def test_what_was_replaced_does_not_come_back_either(store):
    old, new = save(store), save(store, text="At most 30 pieces of one product fit in the cart.")
    store.replace(QA, old["id"], new["id"])
    with refused(409, f"entry {new['id']}"):
        save(store)


def test_one_key_cannot_take_back_the_objection_of_another(store):
    saved, hive = save(store), Caller("hive", "b")
    store.prove(B, saved["id"], saved["wording"], PAGE, "contradicted")
    assert store.prove(hive, saved["id"], saved["wording"], PAGE)["state"] == "doubtful"
    assert store.prove(B, saved["id"], saved["wording"], PAGE)["state"] == "valid", "it may take back its own"
    assert [(p["team"], p["client"]) for p in store.read(A, saved["id"])["proofs"]] == [("a", "bot-a"), ("b", "bot-b"), ("b", "hive")]


def test_an_objection_has_to_be_readable_for_everybody_who_sees_the_entry(store):
    saved = save(store)
    with refused(409, "limited"):
        store.prove(B, saved["id"], saved["wording"], Proof("document", "WIKI/1", "30", visible_to=[]), "contradicted")
    assert store.prove(B, saved["id"], saved["wording"], Proof("document", "WIKI/1", "20", visible_to=[]))["state"] == "valid"


def test_an_entry_is_no_proof_for_an_entry(store):
    saved = save(store)
    with refused(422, "only to object"):
        store.prove(A, saved["id"], saved["wording"], Proof("entry", f"entry:{saved['id']}"))
    with refused(422, "another"):
        store.prove(A, saved["id"], saved["wording"], Proof("entry", f"entry:{saved['id']}"), "contradicted")


def test_a_date_can_be_moved(store):
    saved = save(store, kind="change", text="Since Monday 30 pieces fit in the cart.", check_after=SOON)
    later = SOON + timedelta(days=60)
    new = store.change(A, saved["id"], saved["wording"], PAGE, check_after=later)
    assert new["wording"] == saved["wording"] and store.read(A, saved["id"])["check_after"] == later


def test_same_path_in_two_spellings_is_one_entry(store):
    first = save(store, about="call:POST /api/orders/:id/cancel")
    assert save(store, about="call:POST /api/orders/{orderId}/cancel")["id"] == first["id"]
    assert [e["id"] for e in store.about(B, "call:POST /api/orders/<x>/cancel")] == [first["id"]]


def test_about_shows_only_living_and_visible_entries(store):
    first, limited, gone = save(store), save(store, text="Only we may read this one.", visible_to=[]), save(store, text="This one will be removed.")
    store.remove(QA, gone["id"], "wrong")
    assert [e["id"] for e in store.about(A, "screen:/cart")] == [first["id"], limited["id"]]
    assert [(e["id"], e["text"], e["state"], e["wording"]) for e in store.about(B, "screen:/cart")] == [(first["id"], TEXT, "valid", first["wording"])]


def test_a_change_puts_only_the_named_entry_in_doubt(store):
    named, other = save(store), save(store, text="The cart shows the total with delivery.")
    change = save(store, B, kind="change", text="Since Monday 30 pieces fit in the cart.", check_after=SOON, overrides=[named["id"]])
    assert store.read(A, named["id"])["state"] == "doubtful" and store.read(A, other["id"])["state"] == "valid"
    assert store.read(A, named["id"])["proofs"][-1]["link"] == f"entry:{change['id']}"
    with refused(422, "check_after"):
        save(store, kind="change", text="Since Tuesday 40 pieces fit in the cart.")


def test_a_change_that_overrides_nothing_known_is_not_saved(store):
    with refused(404):
        save(store, kind="change", text="Since Monday 30 pieces fit in the cart.", check_after=SOON, overrides=[77])
    assert store.about(A, "screen:/cart") == []


def test_overrides_in_opposite_order_at_the_same_moment(store):
    ids = [save(store, text=f"Rule number {n} of the cart.")["id"] for n in range(6)]
    errors, start = [], threading.Barrier(4)

    def run(n):
        start.wait(5)
        try:
            save(store, kind="change", text=f"Change number {n} of the cart.", check_after=SOON, overrides=ids if n % 2 else ids[::-1])
        except Exception as e:
            errors.append(e)
    threads = [threading.Thread(target=run, args=(n,)) for n in range(4)]
    [t.start() for t in threads]
    [t.join(10) for t in threads]
    assert errors == []
    assert all(len(store.read(A, i)["proofs"]) == 5 for i in ids)


def test_two_known_changes_that_override_each_other_do_not_block(store):
    texts = ["Since Monday 30 pieces fit in the cart.", "Since Tuesday 40 pieces fit in the cart."]
    ids = [save(store, kind="change", text=t, check_after=SOON)["id"] for t in texts]
    errors, start = [], threading.Barrier(2)

    def run(n):
        for _ in range(15):
            start.wait(5)
            try:
                save(store, kind="change", text=texts[n], check_after=SOON, overrides=[ids[1 - n]])
            except Exception as e:
                errors.append(e)
    threads = [threading.Thread(target=run, args=(n,)) for n in range(2)]
    [t.start() for t in threads]
    [t.join(30) for t in threads]
    assert errors == []


def test_prove(store):
    saved = save(store)
    assert store.prove(B, saved["id"], saved["wording"], Proof("page", "/cart", "30"), "contradicted") == {"state": "doubtful", "trust": "stated"}
    assert store.prove(B, saved["id"], saved["wording"], Proof("page", "/cart", "20")) == {"state": "valid", "trust": "stated"}
    assert store.prove(PLUG, saved["id"], saved["wording"], Proof("page", "/cart", "20", checked=True)) == {"state": "valid", "trust": "seen"}
    with refused(403, "compared"):
        store.prove(B, saved["id"], saved["wording"], Proof("page", "/cart", "20", checked=True))
    with refused(422, "result"):
        store.prove(B, saved["id"], saved["wording"], PAGE, "dismissed")
    with refused(422, "proof has to be one of"):
        store.prove(B, saved["id"], saved["wording"], Proof("rumour", "/cart"))


def test_a_claim_does_not_weaken_a_checked_proof(store):
    saved = save(store, PLUG, proof=Proof("page", "/cart", "At most 20", checked=True))
    assert saved["trust"] == "seen"
    assert save(store, A, proof=Proof("page", "/cart", "something else"))["trust"] == "seen"
    assert save(store, PLUG, proof=Proof("page", "/cart", "something else"))["trust"] == "seen"
    checked = [p for p in store.read(A, saved["id"])["proofs"] if p["checked"]]
    assert [p["quote"] for p in checked] == ["At most 20"]


def test_an_unchecked_objection_does_not_erase_the_checked_proof(store):
    seen, claimed = Proof("page", "/cart", "At most 20", checked=True), Proof("page", "/cart", "30")
    saved = save(store, PLUG, proof=seen)
    assert store.prove(PLUG, saved["id"], saved["wording"], claimed, "contradicted") == {"state": "doubtful", "trust": "seen"}
    assert store.prove(PLUG, saved["id"], saved["wording"], seen) == {"state": "valid", "trust": "seen"}, "it looked again, and compared this time"
    assert store.prove(PLUG, saved["id"], saved["wording"], claimed, "contradicted")["state"] == "doubtful"


def test_seen_again_gets_a_new_date(db, store):
    saved = save(store)
    db.admin.execute("UPDATE sightings SET first_at = '2026-01-01', seen_at = '2026-01-01'")
    assert store.read(A, saved["id"])["confirmed_at"].year == 2026 and store.read(A, saved["id"])["confirmed_at"].month == 1
    save(store)
    entry = store.read(A, saved["id"])
    assert entry["proofs"][0]["first_at"].month == 1 and entry["proofs"][0]["seen_at"] == entry["confirmed_at"] and (datetime.now(timezone.utc) - entry["confirmed_at"]).total_seconds() < 60


def test_change_keeps_the_old_text(store):
    saved = save(store)
    new = store.change(A, saved["id"], saved["wording"], Proof("page", "/cart", "At most 30"), text="At most 30 pieces of one product.")
    assert new["wording"] != saved["wording"] and new["state"] == "valid"
    entry = store.read(B, saved["id"])
    assert entry["text"] == "At most 30 pieces of one product."
    [change] = entry["changes"]
    assert (change["client"], change["before"], change["after"]) == ("bot-a", {"text": TEXT}, {"text": "At most 30 pieces of one product."})
    assert [p["quote"] for p in entry["proofs"]] == ["At most 30"], "a proof of the old sentence is not shown as one of the new sentence"


def test_change_after_somebody_else(store):
    saved = save(store)
    store.change(A, saved["id"], saved["wording"], PAGE, text="At most 30 pieces of one product.")
    with refused(409, "read it again"):
        store.change(PLUG, saved["id"], saved["wording"], PAGE, text="At most 40 pieces of one product.")
    with refused(409, "read it again"):
        store.prove(B, saved["id"], saved["wording"], PAGE)


def test_change_is_refused(store):
    saved, other = save(store), save(store, text="The cart shows the total with delivery.")
    with refused(403, "your team"):
        store.change(B, saved["id"], saved["wording"], PAGE, text="At most 30 pieces of one product.")
    with refused(409, "already"):
        store.change(A, saved["id"], saved["wording"], PAGE, text="The cart shows the total with delivery.")
    with refused(422, "nothing to change"):
        store.change(A, saved["id"], saved["wording"], PAGE)
    store.remove(QA, saved["id"], "wrong")
    with refused(409, "removed"):
        store.change(A, saved["id"], saved["wording"], PAGE, text="At most 30 pieces of one product.")


def test_remove_and_restore(store):
    saved = save(store)
    with refused(403, "may not"):
        store.remove(A, saved["id"], "wrong")
    with refused(422, "why"):
        store.remove(QA, saved["id"], " ")
    store.remove(QA, saved["id"], "It is only so on the test environment.")
    entry = store.read(B, saved["id"])
    assert (entry["state"], entry["removed_why"]) == ("removed", "It is only so on the test environment.")
    with refused(409, "removed"):
        store.remove(QA, saved["id"], "again")
    store.restore(QA, saved["id"])
    assert store.read(B, saved["id"])["state"] == "valid"
    store.remove(QA, saved["id"], "wrong")
    save(store, QA)
    with refused(409, "lives"):
        store.restore(QA, saved["id"])


def test_replace(store):
    question = save(store, kind="question", text="How many pieces fit in the cart?")
    answer = save(store, B)
    store.replace(C, question["id"], answer["id"])
    entry = store.read(A, question["id"])
    assert (entry["state"], entry["replaced_by"]) == ("replaced", answer["id"])
    with refused(403):
        store.replace(QA, answer["id"], save(store, text="Another rule of the cart.")["id"])


def test_settled_objections_stay_settled(store):
    saved = save(store)
    objection = Proof("page", "/cart", "30")
    store.prove(B, saved["id"], saved["wording"], objection, "contradicted")
    read = store.read(QA, saved["id"])
    with refused(403):
        store.settle(A, saved["id"], read["wording"], read["read_at"])
    store.settle(QA, saved["id"], read["wording"], read["read_at"])
    assert store.prove(B, saved["id"], saved["wording"], objection, "contradicted")["state"] == "valid", "the same bot says the same every night"
    assert store.prove(B, saved["id"], saved["wording"], Proof("page", "/cart", "35"), "contradicted")["state"] == "doubtful", "this is something new"


def test_only_objections_that_the_person_has_read_are_settled(store):
    saved = save(store)
    store.prove(B, saved["id"], saved["wording"], PAGE, "contradicted")
    read = store.read(QA, saved["id"])
    store.prove(C, saved["id"], saved["wording"], Proof("ticket", "SHOP-9"), "contradicted")
    store.settle(QA, saved["id"], read["wording"], read["read_at"])
    entry = store.read(QA, saved["id"])
    assert entry["state"] == "doubtful" and [p["result"] for p in entry["proofs"]] == ["confirmed", "dismissed", "contradicted"]
    with refused(409, "read it again"):
        store.settle(QA, saved["id"], "another wording", entry["read_at"])


@pytest.mark.parametrize("gone", ["removed", "forgotten"])
def test_an_entry_that_is_gone_objects_to_nothing(db, store, gone):
    rule = save(store)
    change = save(store, kind="change", text="Since Monday 30 pieces fit in the cart.", check_after=SOON, overrides=[rule["id"]])
    assert store.read(A, rule["id"])["state"] == "doubtful"
    if gone == "removed":
        store.remove(QA, change["id"], "that was only on the test environment")
    else:
        assert db.one("SELECT forget(%s)", change["id"])
    assert store.read(A, rule["id"])["state"] == "valid"


@pytest.mark.parametrize("gone", ["removed", "forgotten"])
def test_a_question_is_open_again_when_its_answer_is_gone(db, store, gone):
    question, answer = save(store, kind="question", text="How many pieces fit in the cart?"), save(store)
    store.replace(B, question["id"], answer["id"])
    if gone == "removed":
        store.remove(QA, answer["id"], "nobody ever checked it")
    else:
        assert db.one("SELECT forget(%s)", answer["id"])
    assert store.read(A, question["id"])["state"] == "valid"


def test_a_question_that_was_asked_again_meanwhile_stays_closed(store):
    question, answer = save(store, kind="question", text="How many pieces fit in the cart?"), save(store)
    store.replace(B, question["id"], answer["id"])
    again = save(store, QA, kind="question", text="How many pieces fit in the cart?")
    store.remove(QA, answer["id"], "nobody ever checked it")
    assert store.read(A, question["id"])["state"] == "replaced" and store.read(A, again["id"])["state"] == "valid"


def test_a_known_change_is_seen_again_after_the_old_rule_is_gone(store):
    rule, change = save(store), dict(kind="change", text="Since Monday 30 pieces fit in the cart.", check_after=SOON)
    saved = save(store, overrides=[rule["id"]], **change)
    store.replace(QA, rule["id"], saved["id"])
    assert save(store, overrides=[rule["id"]], **change)["known"], "the night bot says it every night"
    with refused(409):
        save(store, kind="change", text="Since Friday 50 pieces fit in the cart.", check_after=SOON, overrides=[rule["id"]])


def test_many_known_changes_that_override_each_other(store):
    texts = [f"Since day {n} of the month {n} pieces fit in the cart." for n in range(6)]
    ids = [save(store, kind="change", text=t, check_after=SOON)["id"] for t in texts]
    errors, start = [], threading.Barrier(6)

    def run(n):
        for _ in range(12):
            start.wait(10)
            try:
                save(store, kind="change", text=texts[n], check_after=SOON, overrides=[i for i in ids if i != ids[n]])
            except Exception as e:
                errors.append(e)
    threads = [threading.Thread(target=run, args=(n,)) for n in range(6)]
    [t.start() for t in threads]
    [t.join(40) for t in threads]
    assert errors == []


def test_the_changes_of_a_limited_entry_are_limited_too(store):
    saved = save(store, visible_to=["b"])
    store.change(A, saved["id"], saved["wording"], PAGE, text="At most 30 pieces of one product fit in the cart.")
    assert len(store.read(B, saved["id"])["changes"]) == 1
    with store.acting(C) as c:
        assert c.execute("SELECT count(*) FROM changes").fetchone()[0] == 0 and c.execute("SELECT count(*) FROM sightings").fetchone()[0] == 0


@pytest.mark.parametrize("applies_to, reason", [
    ({"login": "password=Winter2026!"}, "password"), ({"password": "Winter2026!"}, "password"), ({"tester": "kim@example.com"}, "password"),
    ({"brand": "x" * 1100}, "1000"), ({f"brand{n}": "north" for n in range(80)}, "1000"), ({"brand": "nor\x00th"}, "character")])
def test_applies_to_is_only_for_short_names(store, applies_to, reason):
    with refused(422, reason):
        save(store, applies_to=applies_to)


def test_half_characters_do_not_break_anything(store):
    saved = save(store, text="The page shows a smiley \ud83d in the cart.", about="screen:/ca\udc00rt", proof=Proof("page", "/cart\ud83d", "\ud83d"))
    assert "smiley" in store.read(A, saved["id"])["text"] and store.about(A, "screen:/ca\udc00rt")[0]["id"] == saved["id"]


def test_secrets_are_removed_from_the_proof_too(store):
    saved = save(store, proof=Proof("page", "/cart", "20", version="token=abc123def456", environment="https://kim:pa55word@test.example"))
    assert "abc123" not in str(store.read(A, saved["id"])) and "pa55" not in str(store.read(A, saved["id"]))


def test_secrets_are_removed(store):
    saved = save(store, text="The test user logs in with password=Winter2026! and pays.", proof=Proof("page", "https://kim:pa55word@shop.example/", "password=Winter2026!"))
    entry = store.read(A, saved["id"])
    assert "Winter" not in str(entry) and "pa55" not in str(entry)
    store.change(A, saved["id"], saved["wording"], PAGE, text="The test user logs in with password=Summer2026! and pays.")
    store.remove(QA, saved["id"], "password=Autumn2026! was in it")
    assert "2026!" not in str(store.read(A, saved["id"]))


@pytest.mark.parametrize("wrong, reason", [
    ({"text": "x" * 901}, "900"), ({"text": "short"}, "10"), ({"about": "x"}, "3"), ({"about": "x" * 201}, "200"), ({"kind": "idea"}, "kind"),
    ({"proof": Proof("page", "/cart", "x" * 301)}, "300"), ({"proof": Proof("page", " ")}, "link"), ({"applies_to": ["x"]}, "applies_to"),
    ({"text": "A zero \x00 character."}, "character"),
])
def test_what_does_not_fit_is_422(store, wrong, reason):
    with refused(422, reason):
        save(store, **wrong)
