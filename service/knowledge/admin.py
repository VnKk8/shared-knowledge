"""For the administrator: create the database, add teams and keys, change the embedding model, really delete."""
import argparse
import hashlib
import os
import secrets
import sys
from importlib import resources

import psycopg
from psycopg import sql

WORKER_LOCK = 7201  # whoever holds it may write into Mem0


def fingerprint(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()


def users(conn: psycopg.Connection, service_password: str, mem0_password: str) -> None:
    """They belong to the whole server, not to one database. A backup can only be restored when they are there."""
    limits = {
        "service": {"statement_timeout": "5s", "lock_timeout": "4s", "idle_in_transaction_session_timeout": "30s",
                    "deadlock_timeout": "100ms"},
        # Mem0 asks for four times as many as we want. Without this its index stops after 40.
        "mem0": {"search_path": "mem0", "statement_timeout": "10s", "hnsw.ef_search": "400",
                 "hnsw.iterative_scan": "strict_order"},  # goes on when most of what it found is for other teams
    }
    with conn.transaction():
        for name, password in (("service", service_password), ("mem0", mem0_password)):
            if not conn.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", [name]).fetchone():
                conn.execute(sql.SQL("CREATE ROLE {} LOGIN").format(sql.Identifier(name)))
            conn.execute(sql.SQL("ALTER ROLE {} PASSWORD {}").format(sql.Identifier(name), sql.Literal(password)))
            for setting, value in limits[name].items():
                conn.execute(sql.SQL("ALTER ROLE {} SET {} = {}").format(
                    sql.Identifier(name), sql.Identifier(*setting.split(".")), sql.Literal(value)))


def init(conn: psycopg.Connection, service_password: str, mem0_password: str, model: str, size: int) -> list[str]:
    """Bring the database up to date. Gives back the table files that were missing."""
    if conn.execute("SELECT lower('Ж')").fetchone()[0] != "ж":
        raise ValueError("this database does not know that Ж and ж are the same letter. "
                         "Create it with the locale C.UTF-8 or en_US.utf8, not with C.")
    conn.execute("CREATE TABLE IF NOT EXISTS versions (file text PRIMARY KEY, at timestamptz NOT NULL DEFAULT now())")
    done = {name for name, in conn.execute("SELECT file FROM versions")}
    files = {f.name: f for f in resources.files("knowledge").joinpath("tables").iterdir() if f.name.endswith(".sql")}
    if done - files.keys():
        raise ValueError("the tables are newer than this program. Use the newer version again, or bring back the backup "
                         "that was made before the update.")
    users(conn, service_password, mem0_password)
    missing = [files[name] for name in sorted(files.keys() - done)]
    for file in missing:
        with conn.transaction():
            conn.execute(file.read_text(encoding="utf-8"))
            conn.execute("INSERT INTO versions (file) VALUES (%s)", [file.name])
    conn.execute("INSERT INTO settings VALUES ('embedding_model', %s) ON CONFLICT DO NOTHING", [f"{model}, {size}"])
    return [f.name for f in missing]


def add_team(conn: psycopg.Connection, id: str, name: str) -> None:
    with conn.transaction():
        conn.execute("INSERT INTO teams VALUES (%s, %s)", [id, name])
        conn.execute("INSERT INTO client_teams VALUES ('sync', %s)", [id])


def add_client(conn: psycopg.Connection, id: str, name: str, teams: list[str],
               may_remove: bool = False, may_check: bool = False) -> str:
    """The key is shown once. Only its fingerprint is kept."""
    key = "know_" + secrets.token_urlsafe(32)
    with conn.transaction():
        conn.execute("INSERT INTO clients (id, name, key_hash, may_remove, may_check) VALUES (%s, %s, %s, %s, %s)",
                     [id, name, fingerprint(key), may_remove, may_check])
        for team in teams:
            conn.execute("INSERT INTO client_teams VALUES (%s, %s)", [id, team])
    return key


def new_key(conn: psycopg.Connection, id: str) -> str:
    """For a key that was lost, or that somebody else has seen. The old one stops at once."""
    key = "know_" + secrets.token_urlsafe(32)
    if not conn.execute("UPDATE clients SET key_hash = %s WHERE id = %s AND id <> 'sync'", [fingerprint(key), id]).rowcount:
        raise ValueError(f"there is no client {id}")
    return key


def add_to_team(conn: psycopg.Connection, id: str, team: str) -> None:
    conn.execute("INSERT INTO client_teams VALUES (%s, %s)", [id, team])


def reindex(conn: psycopg.Connection, model: str, size: int) -> None:
    """Empty Mem0. The service fills it again with the new model. Stop the service first."""
    with conn.transaction():
        conn.execute("SELECT pg_advisory_xact_lock(%s)", [WORKER_LOCK])
        for table, in conn.execute("SELECT tablename FROM pg_tables WHERE schemaname = 'mem0'").fetchall():
            conn.execute(sql.SQL("DROP TABLE mem0.{} CASCADE").format(sql.Identifier(table)))
        conn.execute("UPDATE entries SET memory_id = NULL, memory_wording = NULL")
        conn.execute("UPDATE settings SET value = %s WHERE name = 'embedding_model'", [f"{model}, {size}"])


def forget(conn: psycopg.Connection, entry: int) -> bool:
    """Really delete, also in Mem0. Backups keep it until they expire."""
    return conn.execute("SELECT forget(%s)", [entry]).fetchone()[0]


def main(argv: list[str]) -> None:
    parser = argparse.ArgumentParser(prog="python -m knowledge.admin", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("users", help="create the two database users, before a backup is restored")
    commands.add_parser("init", help="create the tables, or bring them up to date")
    team = commands.add_parser("add-team")
    team.add_argument("id")
    team.add_argument("name")
    client = commands.add_parser("add-client", help="a bot, a framework, a Hive server or a person. Prints its key once")
    client.add_argument("id")
    client.add_argument("name")
    client.add_argument("--teams", required=True, help="for which teams it speaks, for example a,b")
    client.add_argument("--may-remove", action="store_true", help="only for a key that people use, never for an agent: remove, bring back, replace, dismiss objections")
    client.add_argument("--may-check", action="store_true", help="for plugins that compare the quoted words themselves")
    commands.add_parser("new-key", help="for a key that was lost or that somebody else has seen. The old one stops at once").add_argument("id")
    more = commands.add_parser("add-to-team", help="the key of a client speaks for one more team")
    more.add_argument("id")
    more.add_argument("team")
    commands.add_parser("reindex", help="after a change of the embedding model. Stop the service first")
    commands.add_parser("forget", help="really delete an entry").add_argument("entry", type=int)
    args = parser.parse_args(argv)

    env = os.environ
    model, size = env.get("EMBEDDING_MODEL") or "embedding", int(env.get("EMBEDDING_SIZE") or 1024)
    try:
        with psycopg.connect(env["KNOWLEDGE_ADMIN_URL"], autocommit=True) as conn:
            match args.command:
                case "users":
                    users(conn, env["KNOWLEDGE_SERVICE_PASSWORD"], env["KNOWLEDGE_MEM0_PASSWORD"])
                    print("The users service and mem0 are ready.")
                case "init":
                    new = init(conn, env["KNOWLEDGE_SERVICE_PASSWORD"], env["KNOWLEDGE_MEM0_PASSWORD"], model, size)
                    print(f"Applied: {', '.join(new)}" if new else "Everything is up to date.")
                case "add-team":
                    add_team(conn, args.id, args.name)
                    print(f"Team {args.id} is added.")
                case "add-client":
                    print(add_client(conn, args.id, args.name, args.teams.split(","), args.may_remove, args.may_check))
                case "new-key":
                    print(new_key(conn, args.id))
                case "add-to-team":
                    add_to_team(conn, args.id, args.team)
                    print(f"{args.id} speaks for {args.team} too.")
                case "reindex":
                    reindex(conn, model, size)
                    print("Mem0 is empty. Start the service, and it fills it again.")
                case "forget":
                    print("Deleted." if forget(conn, args.entry) else "There is no such entry.")
    except KeyError as e:
        sys.exit(f"{e.args[0]} is not set")
    except psycopg.IntegrityError as e:
        sys.exit(e.diag.message_detail or str(e))
    except (ValueError, psycopg.Error) as e:
        sys.exit(str(e).splitlines()[0])


if __name__ == "__main__":
    main(sys.argv[1:])
