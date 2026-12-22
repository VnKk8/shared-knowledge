"""The database goes away and comes back while the service runs."""
import time

import conftest
from conftest import Api, Database, Postgres, fill


def test_the_database_restarts(tmp_path, embeddings, monkeypatch):
    own = Postgres()
    try:
        monkeypatch.setattr(conftest, "KEYS", fill(own, "alone"))  # the other tests go on with theirs
        db = Database(own, "alone")
        api = Api(db, embeddings, tmp_path)
        try:
            api.save("A voucher works once.")
            own.stop()
            for method, path, body, key in (("GET", "/health", None, None), ("POST", "/v1/search", {"question": "voucher"}, "bot-a")):
                start = time.monotonic()
                status, answer = api.call(method, path, body, key)
                assert status == 503 and time.monotonic() - start < 5.5, answer
            time.sleep(9)  # long enough: a pool that waits twice as long after every failure would now need 13 seconds more
            own.start()
            start = time.monotonic()
            while api.call("GET", "/health", key=None)[0] != 200:
                assert time.monotonic() - start < 60
                time.sleep(0.1)
            assert time.monotonic() - start < 6, "however long it was gone, nobody waits for minutes afterwards"
            assert api.save("A voucher works twice.")[0] == 201
            assert len(api.call("POST", "/v1/search", {"question": "voucher"})[1]["entries"]) == 2
            assert "Traceback" not in api.log()
        finally:
            api.stop()
    finally:
        own.remove()
