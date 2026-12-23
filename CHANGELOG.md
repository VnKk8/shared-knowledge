# Changelog

What is new in each version, for the people who run the server or connect something to it.

Every pull request that changes something for them adds a line under **Unreleased**. The release turns it into the new version.

## Unreleased

- **The guide has notes for Linux:** [what is different there](INSTALL.md#on-linux), how to save the database every night, and why `ufw` does not protect the port.
- **Fixed in the guide: after a restore on Linux, the next backup failed** with `Permission denied`. If you have restored a server, type this once in the folder `infrastructure`: `docker compose exec -T postgres rm -f /tmp/knowledge.sql`.

## 0.2.0 (2026-12-23)

- **Hive can use the database,** from Hive 0.2.0 on: it asks when a check fails and saves what was settled. How to connect it: [INSTALL](INSTALL.md#hive).
- **The search says who may read an entry** (`visible_to`), so that a program that passes answers on, such as Hive, knows whom it may tell.
- **If the embedding model hangs,** a search waits for it 3 seconds instead of 5, and then answers with the search by words.
- **New in the guide:** [how to remove a wrong answer](INSTALL.md#hive) that Hive has saved.

## 0.1.0 (2026-12-22)

The first version. How well the search finds the right entries in your own content, you can measure with your own questions, see [MEASURING.md](docs/MEASURING.md).

- **One database for all teams.** Everybody with a key can ask it. Each entry belongs to a team and has a proof.
- **Search by meaning and by words,** with your own embedding model. If the model does not answer, the search by words goes on.
- **Entries stay true.** They can be confirmed, doubted, corrected and removed. Nothing gets lost: every change is kept, and removed entries can come back. Programs cannot remove anything, only people.
- **Passwords, keys and email addresses** are taken out before anything is stored.
- **Import** of solved failures and closed bugs, and a measurement of the search with your own questions.
- **Ready-made server image** and [INSTALL](INSTALL.md), step by step from nothing.
- **Not connected yet:** agents and Hive do not ask or save by themselves.
