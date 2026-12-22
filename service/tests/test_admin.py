import re

import psycopg
import pytest

from conftest import Postgres
from knowledge import admin, settings
from test_tables import TEXT, add, look, sight

SECRET = "The password of the test shop is swordfish-12345."


def test_a_missing_setting_is_named():
    env = {"KNOWLEDGE_DB_HOST": "db", "KNOWLEDGE_SERVICE_PASSWORD": "x", "KNOWLEDGE_MEM0_PASSWORD": "y"}
    with pytest.raises(ValueError, match="EMBEDDING_URL is not set"):
        settings.load(env)
    with pytest.raises(ValueError, match="KNOWLEDGE_DB_PORT has to be a number"):
        settings.load({**env, "KNOWLEDGE_DB_PORT": "x", "EMBEDDING_URL": "http://m/v1"})


def test_settings():
    s = settings.load({"KNOWLEDGE_DB_HOST": "db", "KNOWLEDGE_SERVICE_PASSWORD": "hidden-1", "KNOWLEDGE_MEM0_PASSWORD": "hidden-2",
                       "EMBEDDING_URL": "http://model/v1/embeddings/", "EMBEDDING_API_KEY": "hidden-3"})
    assert (s.embedding_url, s.embedding_model, s.embedding_size, s.db_port, s.db_name) == ("http://model/v1", "embedding", 1024, 5432, "knowledge")
    assert "hidden" not in repr(s)


def test_init_twice_changes_nothing(db):
    assert admin.init(db.admin, "made-up", "made-up", "embedding", 1024) == []


def test_an_older_program_refuses_newer_tables(db):
    db.admin.execute("INSERT INTO versions (file) VALUES ('002.sql')")
    try:
        with pytest.raises(ValueError, match="newer than this program"):
            admin.init(db.admin, "other", "other", "embedding", 1024)
    finally:
        db.admin.execute("DELETE FROM versions WHERE file = '002.sql'")


def test_init_refuses_a_database_that_does_not_know_cyrillic_capitals():
    server = Postgres(locale="C")
    try:
        with psycopg.connect(server.url(), autocommit=True) as conn, pytest.raises(ValueError, match="C.UTF-8"):
            admin.init(conn, "x", "y", "embedding", 1024)
    finally:
        server.remove()


def test_only_the_fingerprint_of_a_key_is_kept(db):
    key = admin.add_client(db.admin, "new", "New", ["a", "b"])
    assert re.fullmatch(r"know_[\w-]{43}", key)
    assert key not in db.dump() and admin.fingerprint(key) in db.dump()
    with db.acting("new", "b"):
        pass


def test_the_user_of_mem0_cannot_read_our_tables(db):
    with db.acting("bot-a", "a") as c:
        add(c)
    with psycopg.connect(db.server.url(db.name, "mem0")) as conn:
        assert conn.execute("SHOW hnsw.ef_search").fetchone()[0] == "400"
        for table in ("entries", "sightings", "clients"):
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                conn.execute(f"SELECT * FROM public.{table}")
            conn.rollback()


def test_forget_leaves_nothing(db):
    with db.acting("bot-a", "a") as c:
        old, bad = add(c), add(c, text=SECRET, quote="swordfish-12345")
        c.execute("UPDATE entries SET text = 'The password of the test shop is not written here.' WHERE id = %s", [bad])
        sight(c, bad)
    with db.acting("qa-a", "a") as c:
        c.execute("SELECT replace_entry(%s, %s)", [old, bad])
    with psycopg.connect(db.server.url(db.name, "mem0")) as conn:  # a crash left a copy that our table does not know
        conn.execute("CREATE TABLE memories (id uuid, payload jsonb)")
        conn.execute("INSERT INTO memories VALUES (gen_random_uuid(), jsonb_build_object('entry', %s::bigint, 'data', %s::text)), "
                     "(gen_random_uuid(), '{\"entry\": 9999, \"data\": \"another one\"}')", [bad, SECRET])
    assert "swordfish" in db.dump()
    assert admin.forget(db.admin, bad) is True
    assert "swordfish" not in db.dump()
    assert db.one("SELECT count(*) FROM mem0.memories") == 1
    assert look(db, old) == "removed"
    assert db.one("SELECT client_id FROM changes ORDER BY id DESC LIMIT 1") == "the administrator"
    assert admin.forget(db.admin, bad) is False


def test_a_backup_works_on_an_empty_server(db):
    with db.acting("bot-a", "a") as c:
        id = add(c)
        add(c, visible_to=[], text="Only team A may read this sentence.")
    dump = f"{db.server.folder}/backup"
    db.server.run("pg_dump", "-Fc", "-p", str(db.server.port), "-h", "127.0.0.1", "-U", "postgres", "-f", dump, db.name)
    new = Postgres()
    try:
        with psycopg.connect(new.url(), autocommit=True) as conn:
            admin.users(conn, "made-up", "made-up")
            conn.execute("CREATE DATABASE knowledge")
        # the folder of the first server belongs to the same user, so the second one can read it
        db.server.run("pg_restore", "--exit-on-error", "-p", str(new.port), "-h", "127.0.0.1", "-U", "postgres", "-d", "knowledge", dump)
        with psycopg.connect(new.url("knowledge"), autocommit=True) as conn:
            assert admin.init(conn, "made-up", "made-up", "embedding", 1024) == []
            assert conn.execute("SELECT tableowner FROM pg_tables WHERE tablename = 'entries'").fetchone()[0] == "postgres"
            assert conn.execute("SELECT nspowner::regrole::text FROM pg_namespace WHERE nspname = 'mem0'").fetchone()[0] == "mem0"
        with psycopg.connect(new.url("knowledge", "service")) as c:
            c.execute("SELECT enter('bot-b', 'b')")
            assert c.execute("SELECT text FROM entries").fetchall() == [(TEXT,)]
            assert c.execute("SELECT id FROM by_words('PIECES of what?', 5)").fetchall() == [(id,)]
            sight(c, id, "b")
    finally:
        new.remove()


def test_the_commands(db, monkeypatch, capsys):
    for name, value in {"KNOWLEDGE_ADMIN_URL": db.server.url(db.name), "KNOWLEDGE_SERVICE_PASSWORD": "made-up", "KNOWLEDGE_MEM0_PASSWORD": "made-up"}.items():
        monkeypatch.setenv(name, value)
    for command, says in ((["users"], "ready"), (["init"], "up to date"), (["add-team", "d", "Team D"], "d is added"),
                          (["add-client", "plug-d", "Plugin", "--teams", "a,d", "--may-check"], "know_"), (["reindex"], "Mem0 is empty"), (["forget", "77"], "no such entry")):
        admin.main(command)
        assert says in capsys.readouterr().out
    assert db.admin.execute("SELECT may_remove, may_check FROM clients WHERE id = 'plug-d'").fetchone() == (False, True)
    with pytest.raises(SystemExit, match="already exists"):
        admin.main(["add-team", "d", "Team D"])
    monkeypatch.delenv("KNOWLEDGE_ADMIN_URL")
    with pytest.raises(SystemExit, match="KNOWLEDGE_ADMIN_URL is not set"):
        admin.main(["init"])
