import json
import threading
import time
from types import SimpleNamespace

import psycopg
import pytest

from conftest import KEYS, PAGE, Api, Database, Embeddings


@pytest.fixture(scope="module")
def shared(server, tmp_path_factory):
    with psycopg.connect(server.url(), autocommit=True) as conn:
        conn.execute("CREATE DATABASE for_api TEMPLATE pattern")
    db, embeddings = Database(server, "for_api"), Embeddings()
    api = Api(db, embeddings, tmp_path_factory.mktemp("api"))
    yield SimpleNamespace(api=api, db=db, embeddings=embeddings)
    api.stop()
    embeddings.stop()
    db.close()


@pytest.fixture
def api(shared):
    return shared.api


def test_the_whole_way(api):
    status, saved = api.save("A voucher is rejected when it is used again.", "screen:/way", applies_to={"brand": "north"})
    assert status == 201 and set(saved) == {"id", "known", "wording", "state", "trust"} and not saved["known"]
    assert api.save("A voucher is rejected when it is used again.", "screen:/way", applies_to={"brand": "north"})[0] == 200
    path = f"/v1/entries/{saved['id']}"
    assert api.call("POST", path + "/proofs", {"wording": saved["wording"], "proof": PAGE, "result": "contradicted"}, "bot-b") == (200, {"state": "doubtful", "trust": "stated"})
    read = api.call("GET", path, key="qa-a")[1]
    assert api.call("POST", path + "/settle", {"wording": read["wording"], "read_at": read["read_at"]}, "qa-a") == (204, None)
    for _ in range(100):  # the worker brings it to Mem0 by itself
        status, found = api.call("POST", "/v1/search", {"question": "coupon denied twice", "how": "meaning"}, "bot-c")
        if found["entries"]:
            break
        time.sleep(0.1)
    assert status == 200 and found["by_meaning"] and found["entries"][0]["id"] == saved["id"]
    status, new = api.call("PATCH", path, {"wording": saved["wording"], "proof": PAGE, "text": "A voucher is rejected when it is used a third time."})
    assert status == 200 and set(new) == {"wording", "state", "trust"} and new["wording"] != saved["wording"]
    status, entry = api.call("GET", path, key="bot-c")
    assert status == 200 and entry["text"].endswith("third time.") and [c["client"] for c in entry["changes"]] == ["qa-a", "bot-a"] and entry["created_at"][10] == "T"
    status, about = api.call("GET", "/v1/entries?about=screen:/way", key="bot-b")
    assert status == 200 and [e["id"] for e in about["entries"]] == [saved["id"]]
    other = api.save("A voucher works as often as somebody likes.", "screen:/way")[1]["id"]
    assert api.call("POST", path + "/remove", {"why": "not true"}, "qa-a") == (204, None)
    assert api.call("POST", path + "/restore", key="qa-a") == (204, None)
    assert api.call("POST", path + "/replace", {"by": other}, "qa-a") == (204, None)
    assert api.call("GET", path)[1]["state"] == "replaced"


def test_what_the_store_refuses(api):
    saved = api.save("Only a person may remove this one.")[1]
    status, answer = api.call("POST", f"/v1/entries/{saved['id']}/remove", {"why": "not true"})
    assert status == 403 and set(answer) == {"error"} and "may not" in answer["error"]
    assert api.call("GET", "/v1/entries/999999")[0] == 404
    assert api.call("GET", "/v1/entries/99999999999999999999999")[0] in (404, 422)


@pytest.mark.parametrize("key", [None, "know_wrong", "", "no key fits"])
def test_unknown_key(api, key):
    status, answer = api.call("GET", "/v1/entries/1", key=key)
    assert status == 401 and "key" in answer["error"]


def test_the_team(api):
    assert api.save("Hive says this for nobody.", key="hive")[0] == 400
    assert "X-Team" in api.save("Hive says this for nobody.", key="hive")[1]["error"]
    status, saved = api.save("Hive says this for team B.", key="hive", team="b")
    assert status == 201 and api.call("GET", f"/v1/entries/{saved['id']}")[1]["team"] == "b"
    assert api.save("A bot says this for another team.", key="bot-a", team="b")[0] == 403
    assert api.save("A bot says this for its own team.", key="bot-a", team="a")[0] == 201


@pytest.mark.parametrize("body, says", [
    ({"colour": "red"}, "colour"), ({"proof": PAGE | {"colour": "red"}}, "colour"), ({"text": 7}, "text"), ({"text": None}, "text"), ({"kind": "idea"}, "kind"),
    ({"proof": {"proof": "page"}}, "link"), ({"visible_to": "b"}, "visible_to"), ({"check_after": "soon"}, "check_after"), ({"overrides": ["x"]}, "overrides"),
    ({"applies_to": {"brand": {"deep": 1}}}, "applies_to"), ({"proof": PAGE | {"checked": "yes"}}, "checked"),
])
def test_a_wrong_field_is_named(api, body, says):
    status, answer = api.save("This one never gets in.", **body)
    assert status == 422 and says in answer["error"] and "\n" not in answer["error"]
    assert "pydantic" not in answer["error"]


def test_wrong_requests(api):
    key = {"Authorization": f"Bearer {KEYS['bot-a']}"}
    for body in (b"{", b"", b"\xff\xfe", b'{"question": "\\ud800"}'):
        assert api.raw("POST", "/v1/search", body, key)[0] == 400, body
    assert api.raw("POST", "/v1/search", b"[]", key)[0] == 422
    assert api.call("POST", "/v1/search", {"question": "x", "limit": 51})[0] == 422
    assert api.call("POST", "/v1/search", {"question": "x", "how": "magic"})[0] == 422
    assert api.call("POST", "/v1/search", {"question": "x", "kinds": ["bug"]})[0] == 422
    assert api.call("GET", "/v1/entries")[0] == 422
    for method, path, status in (("GET", "/nothing", 404), ("DELETE", "/v1/entries/1", 405), ("GET", "/v1/entries/x", 404)):
        got, answer = api.call(method, path)
        assert got == status and set(answer) == {"error"}


def test_too_large(api):
    key = {"Authorization": f"Bearer {KEYS['bot-a']}"}
    status, answer = api.raw("POST", "/v1/search", json.dumps({"question": "x" * 70_000}).encode(), key)
    assert status == 413 and "64" in answer
    pieces = iter([b'{"question": "'] + [b"x" * 10_000] * 8 + [b'"}'])  # without saying how long it is
    assert api.raw("POST", "/v1/search", pieces, key)[0] == 413


def test_health(api):
    status, answer = api.call("GET", "/health", key=None)
    assert status == 200 and answer["database"] is True and answer["embeddings"] is True and isinstance(answer["waiting"], int)


def test_40_people_at_once(api):
    for n in range(30):
        api.save(f"Rule {n} of the busy screen.", "screen:/busy")
    got, start = [], threading.Barrier(40)

    def run(n):
        start.wait(10)
        got.append(api.call("POST", "/v1/search", {"question": f"rule {n % 30} of the busy screen"}, ("bot-a", "bot-b", "bot-c")[n % 3])[0])
        got.append(api.save(f"Rule {n % 30} of the busy screen.", "screen:/busy", key=("bot-a", "bot-b", "bot-c")[n % 3])[0])
    threads = [threading.Thread(target=run, args=(n,)) for n in range(40)]
    began = time.monotonic()
    [t.start() for t in threads]
    [t.join(30) for t in threads]
    assert len(got) == 80 and set(got) <= {200, 201}, got
    assert time.monotonic() - began < 8


def test_the_log_shows_no_key_and_no_content(api):
    api.call("POST", "/v1/search", {"question": "secretquestion about vouchers"})
    api.save("secrettext that nobody else should read", "screen:/secretabout")
    api.call("GET", "/v1/entries?about=screen:/secretabout")
    api.call("GET", "/v1/entries/1", key="know_secretkey")
    log = api.log()
    assert "POST /v1/search 200" in log and "bot-a" in log
    assert "secret" not in log and not any(key in log for key in KEYS.values())
