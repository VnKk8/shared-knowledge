import csv
import json
import socket
import subprocess
import sys
import threading
from pathlib import Path

import pytest

from conftest import KEYS, Api
from knowledge.importer import duplicates, read_bugs, read_catalog

DATA = Path(__file__).parent / "data"
CATALOG = (DATA / "failure-catalog.md").read_text("utf-8")


def bugs():
    with open(DATA / "bugs.csv", encoding="utf-8-sig", newline="") as f:
        return read_bugs(csv.DictReader(f))


def test_catalog_entry():
    entries, _ = read_catalog(CATALOG, "shop-tests")
    assert entries[0] == {
        "kind": "solved", "about": "failure:shop-tests/FC-1",
        "text": 'Checkout stops with an unknown currency. Symptom: The page shows `ORDERS_633` after the button "Pay". The log has a line "currency is null". '
                "Cause: The seed script creates accounts without a currency since release 1.4. Repair: The seed script sets EUR. The test creates its account by itself.",
        "proof": {"proof": "document", "link": "shop-tests/FC-1"}}


def test_entry_without_cause_is_skipped_and_named():
    entries, skipped = read_catalog(CATALOG, "shop-tests")
    assert [e["about"] for e in entries] == ["failure:shop-tests/FC-1", "failure:shop-tests/FC-3"] and skipped == ["FC-2"]


def test_a_long_symptom_is_cut_at_a_word():
    entries, _ = read_catalog(f"### FC-9 | X — Long\n**Symptom:** {'longword ' * 100}\n**Actual root cause:** It is long.\n**Fix applied:** None.\n", "s")
    symptom = entries[0]["text"].split("Symptom: ")[1].split(" Cause:")[0]
    assert len(symptom) <= 302 and symptom.endswith("longword ….")


def test_windows_line_ends():
    assert read_catalog(CATALOG.replace("\n", "\r\n"), "shop-tests") == read_catalog(CATALOG, "shop-tests")


def test_bug_row():
    entries, skipped = bugs()
    assert entries[0] == {"kind": "bug", "about": "ticket:SHOP-1", "proof": {"proof": "ticket", "link": "SHOP-1"},
                          "text": "Closed bug (Fixed): Voucher works twice. Steps: 1. Use a voucher 2. Use it again It works twice; it should be refused."}
    assert entries[1]["text"] == "Closed bug (Won't Fix): The total is wrong."
    assert entries[2]["text"].startswith("Closed bug: Дългата бележка се реже. дума") and len(entries[2]["text"]) <= 700
    assert skipped == ["SHOP-3"]


def test_known_duplicates_become_questions():
    row = lambda key, summary, resolution="Fixed", out="", inward="": {
        "Issue key": key, "Summary": summary, "Description": "It fails.", "Resolution": resolution, "Outward issue link (Duplicate)": out, "Inward issue link (Duplicate)": inward}
    rows = [row("S-1", "Voucher works twice"), row("S-2", "Coupon can be used again", "Duplicate", out="S-1"), row("S-3", "Second use of a coupon", "Duplicate", inward="S-1"),
            row("S-4", "Link to a bug that is not in the file", "Duplicate", out="S-99"), row("S-5", "Same as S-2", "Duplicate", out="S-2"), row("S-6", "Not a duplicate", out="S-1")]
    questions, rest = duplicates(rows)
    assert questions == [{"question": "Coupon can be used again. It fails.", "expected": ["ticket:S-1"]}, {"question": "Second use of a coupon. It fails.", "expected": ["ticket:S-1"]}]
    assert [r["Issue key"] for r in rest] == ["S-1", "S-4", "S-5", "S-6"]


def test_the_reporter_is_not_read():
    assert "Kim" not in str(bugs()) and "Alex" not in str(bugs())


def test_a_missing_column_is_named():
    with pytest.raises(ValueError, match="Resolution"):
        read_bugs([{"Issue key": "SHOP-1", "Summary": "x", "Description": "y"}])


@pytest.fixture(scope="module")
def run(server, tmp_path_factory):
    """The real command against the real service."""
    import psycopg
    from conftest import Database, Embeddings
    with psycopg.connect(server.url(), autocommit=True) as conn:
        conn.execute("CREATE DATABASE for_import TEMPLATE pattern")
    db, embeddings = Database(server, "for_import"), Embeddings()
    api = Api(db, embeddings, tmp_path_factory.mktemp("import"))

    def run(*args, key=KEYS["bot-a"], url=f"http://127.0.0.1:{api.port}"):
        done = subprocess.run([sys.executable, "-m", "knowledge.importer", *args], capture_output=True, text=True, timeout=30,
                              env=Api.environment(db, embeddings) | {"KNOWLEDGE_URL": url, "KNOWLEDGE_KEY": key, "http_proxy": "http://127.0.0.1:9"})
        return done.returncode, done.stdout, done.stderr
    run.db = db
    yield run
    api.stop()
    embeddings.stop()
    db.close()


def test_import_twice(run):
    catalog, table = ("catalog", str(DATA / "failure-catalog.md"), "--source", "shop-tests"), ("bugs", str(DATA / "bugs.csv"))
    code, out, _ = run(*catalog, "--dry-run")
    assert code == 0 and "would save 2, skipped 1" in out and run.db.one("SELECT count(*) FROM entries") == 0
    code, out, _ = run(*catalog)
    assert code == 0 and out.strip().endswith("saved 2, known 0, skipped 1, refused 0") and "FC-2" in out
    code, out, _ = run(*table)
    assert code == 0 and out.strip().endswith("saved 3, known 0, skipped 1, refused 0")
    assert run(*catalog)[1].strip().endswith("saved 0, known 2, skipped 1, refused 0")
    assert run(*table)[1].strip().endswith("saved 0, known 3, skipped 1, refused 0")
    assert "Winter2026" not in run.db.dump() and "Kim" not in run.db.dump()
    assert run.db.one("SELECT bool_or(checked) FROM sightings") is False


def test_questions_from_duplicates(run, tmp_path):
    link = "Outward issue link (Duplicate)"  # Jira repeats the column for every further link
    (tmp_path / "bugs.csv").write_text(f"Issue key,Summary,Description,Resolution,{link},{link}\nD-1,The first one,x,Fixed,,\nD-2,The first in other words,x,Duplicate,D-1,D-77\n", "utf-8")
    code, out, _ = run("bugs", str(tmp_path / "bugs.csv"), "--questions", str(tmp_path / "questions.jsonl"))
    assert code == 0 and "1 question" in out and "saved 1," in out
    assert json.loads((tmp_path / "questions.jsonl").read_text("utf-8")) == {"question": "The first in other words. x", "expected": ["ticket:D-1"]}


def test_semicolons(run, tmp_path):
    (tmp_path / "bugs.csv").write_text("Issue key;Summary;Description;Resolution\nSHOP-9;Something, with commas;More, commas;Fixed\n", "utf-8")
    assert run("bugs", str(tmp_path / "bugs.csv"))[1].strip().endswith("saved 1, known 0, skipped 0, refused 0")


def test_refused_ones_are_named_and_do_not_stop_it(run, tmp_path):
    (tmp_path / "bugs.csv").write_text(f"Issue key,Summary,Description,Resolution\n{'S' * 300},Too long a key,x,Fixed\nSHOP-10,A good one,x,Fixed\n", "utf-8")
    code, out, _ = run("bugs", str(tmp_path / "bugs.csv"))
    assert code == 1 and "saved 1, known 0, skipped 0, refused 1" in out and "200" in out


def test_it_stops_when_nothing_can_work(run):
    with socket.create_server(("127.0.0.1", 0)) as s:  # takes the call and hangs up
        threading.Thread(target=lambda: s.accept()[0].close(), daemon=True).start()
        gone = f"http://127.0.0.1:{s.getsockname()[1]}"
        stops(run, "does not answer", url=gone)
    stops(run, "unknown", key="know_wrong")


def stops(run, says, **more):
    code, out, err = run("bugs", str(DATA / "bugs.csv"), **more)
    assert code == 1 and says in err and "Traceback" not in err and "saved" not in out
