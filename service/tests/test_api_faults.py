"""What the service does when something it needs is missing."""
import subprocess
import sys

import pytest

from conftest import Api


def test_without_the_embedding_model(db, embeddings, tmp_path):
    embeddings.down()
    api = Api(db, embeddings, tmp_path)
    try:
        status, answer = api.call("GET", "/health", key=None)
        assert (status, answer["database"], answer["embeddings"]) == (200, True, False)
        id = api.save("A voucher works once.")[1]["id"]
        status, found = api.call("POST", "/v1/search", {"question": "voucher"})
        assert status == 200 and found["by_meaning"] is False and found["entries"][0]["id"] == id
        assert api.call("GET", "/health", key=None)[1]["waiting"] == 1
    finally:
        embeddings.up()
        api.stop()


@pytest.mark.parametrize("env, says", [
    ({"EMBEDDING_URL": ""}, "EMBEDDING_URL is not set"), ({"KNOWLEDGE_MIN_WORDS": "0.3"}, "both"), ({"KNOWLEDGE_DB_PORT": "9"}, "database"), ({"EMBEDDING_MODEL": "other"}, "reindex"),
    ({"KNOWLEDGE_DB_NAME": "postgres"}, "knowledge.admin init"),
])
def test_it_says_why_it_does_not_start(db, embeddings, env, says):
    done = subprocess.run([sys.executable, "-m", "knowledge.api"], env=Api.environment(db, embeddings) | env, capture_output=True, text=True, timeout=20)
    assert done.returncode == 2 and says in done.stderr and "Traceback" not in done.stderr and "made-up" not in done.stderr, done.stderr
