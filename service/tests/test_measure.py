import json
import subprocess
import sys

import psycopg
import pytest

from conftest import KEYS, Api, Database, Embeddings
from knowledge.measure import chance, limits, missed, summary


def asked(expected, both=(), words=(), meaning=(), similar=None):
    """One question as the measurement keeps it: which entries would help, and what each search found."""
    entry = lambda id: {"id": id, "similarity": (similar or {}).get(id, (0.5, 0.5))[0], "words": (similar or {}).get(id, (0.5, 0.5))[1]}
    return {"question": "?", "expected": set(expected), "ms": {"both": 10, "words": 5, "meaning": 8},
            "found": {"both": [entry(i) for i in both], "words": [entry(i) for i in words], "meaning": [entry(i) for i in meaning]}}


def test_counts():
    questions = [asked([1], both=[1, 2], words=[2, 1], meaning=[3]), asked([4], both=[9, 9, 9, 9, 9, 4], words=[], meaning=[4]), asked([5], both=[], words=[5], meaning=[]),
                 asked([], both=[7])]  # nobody knows that, it does not count here
    result = summary(questions)
    assert result["both"] == {"first": 1, "first 5": 1, "first 20": 2, "ms": 10}
    assert result["words"] == {"first": 1, "first 5": 2, "first 20": 2, "ms": 5}
    assert result["meaning"] == {"first": 1, "first 5": 1, "first 20": 1, "ms": 8}
    assert result["of"] == 3 and result["only both"] == 0 and result["only words"] == 1


def test_any_expected_entry_counts():
    assert summary([asked([1, 2], both=[2])])["both"]["first"] == 1


def test_what_was_not_found_is_listed():
    found, late, never = asked([1], both=[1]), asked([1], both=[2] * 20 + [1]), asked([1], words=[1])
    assert missed([found, late, never, asked([], both=[2])]) == [late, never]


def test_chance():
    assert round(chance(10, 0), 3) == 0.002 and round(chance(6, 4), 2) == 0.75 and chance(0, 0) == 1 and chance(4, 6) == chance(6, 4)


def test_limits_for_silence():
    right = [asked([1], both=[1], similar={1: (0.8, 0.1)}) for _ in range(10)] + [asked([1], both=[1], similar={1: (0.3, 0.6)}) for _ in range(10)]
    nothing = [asked([], both=[2], similar={2: (0.5, 0.2)}) for _ in range(5)] + [asked([], both=[2], similar={2: (0.9, 0.2)})]
    similarity, words, silent, lost = limits(right, nothing)
    assert 0.5 < similarity <= 0.8 and 0.2 < words <= 0.6 and silent == 5 and lost == 0


def test_limits_never_lose_more_than_1_of_20():
    right = [asked([1], both=[1], similar={1: (0.1, 0.1)}) for _ in range(2)] + [asked([1], both=[1], similar={1: (0.9, 0.9)}) for _ in range(18)]
    _, _, silent, lost = limits(right, [asked([], both=[2], similar={2: (0.2, 0.2)})])
    assert (silent, lost) == (0, 0)


@pytest.fixture(scope="module")
def run(server, tmp_path_factory):
    with psycopg.connect(server.url(), autocommit=True) as conn:
        conn.execute("CREATE DATABASE for_measure TEMPLATE pattern")
    db, embeddings, folder = Database(server, "for_measure"), Embeddings(), tmp_path_factory.mktemp("measure")
    api = Api(db, embeddings, folder)
    for n, text in enumerate(("A voucher is rejected when it is used again.", "ORDERS_633 means that the test data has no currency.", "The report is sent every morning.")):
        assert api.save(text, f"ticket:SHOP-{n}")[0] == 201
    while api.call("GET", "/health", key=None)[1]["waiting"]:
        pass

    def run(lines, *args):
        (folder / "questions.jsonl").write_text("\n".join(json.dumps(line) if isinstance(line, dict) else line for line in lines), "utf-8")
        done = subprocess.run([sys.executable, "-m", "knowledge.measure", str(folder / "questions.jsonl"), *args], capture_output=True, text=True, timeout=60,
                              env=Api.environment(db, embeddings) | {"KNOWLEDGE_URL": f"http://127.0.0.1:{api.port}", "KNOWLEDGE_KEY": KEYS["bot-a"]})
        return done.returncode, done.stdout, done.stderr
    run.embeddings, run.folder, run.db = embeddings, folder, db
    yield run
    api.stop()
    embeddings.stop()
    db.close()


GOOD = [{"question": "coupon denied twice", "expected": ["ticket:SHOP-0"]}, {"question": "Checkout stops with ORDERS_633", "expected": ["Ticket: SHOP-1"]}, {"question": "Who won the match?", "expected": []}]


def test_the_whole_measurement(run):
    code, out, err = run(GOOD)
    assert code == 0, err
    assert "2 questions with an answer, 1 without" in out
    both, words = (next(line for line in out.splitlines() if line.startswith(name)) for name in ("both", "words"))
    assert both.split()[1:4] == ["2", "2", "2"] and words.split()[1:4] == ["1", "1", "1"]
    assert "coupon" not in out, "it was found"


@pytest.mark.parametrize("line, says", [
    ({"question": "x", "expected": ["ticket:SHOP-99"]}, "SHOP-99"), ("{", "line 1"), ({"question": "x"}, "line 1"), ({"question": "x", "expected": "ticket:SHOP-1"}, "line 1"),
])
def test_wrong_lines_are_named(run, line, says):
    code, out, err = run([line] + GOOD)
    assert code == 1 and says in err and "line 1" in err and "both" not in out and "Traceback" not in err


def test_candidates_do_not_say_who_found_them(run, tmp_path):
    code, _, err = run([{"question": "voucher report ORDERS_633"}], "--candidates", str(tmp_path / "out.md"))
    assert code == 0, err
    text = (tmp_path / "out.md").read_text("utf-8")
    places = [text.index(f"ticket:SHOP-{n}") for n in range(3)]
    assert places == sorted(places) and "similarity" not in text and "meaning" not in text and "voucher report ORDERS_633" in text


def test_it_stops_when_the_search_by_meaning_is_off(run):  # the last one: the service lets the model rest for 20 seconds after this
    run.embeddings.down()
    try:
        code, out, err = run(GOOD)
        assert code == 1 and "embedding model" in err and "both " not in out
    finally:
        run.embeddings.up()
