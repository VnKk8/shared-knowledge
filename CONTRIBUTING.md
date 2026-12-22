# Contributing

Ideas and bug reports are welcome as an issue, from everybody. **Only contributors of this repository can open pull requests.** Would you like to become one? Say so in an issue.

Nobody pushes to `main`. Every change is a pull request, and it can be merged when all tests are green and the owner has approved it.

**No real data in this repository or in an issue:** no passwords, no keys, no exported records, nothing about how your company works inside. The examples are about a made-up online shop.

## Set up

You need Docker. This runs all tests in about three minutes, the first time takes longer:

```sh
bash scripts/test.sh
```

Only some of them, while you work:

```sh
bash scripts/test.sh tests/test_store.py
```

To start the server from your own changes instead of the finished image, in the folder `infrastructure`:

```sh
docker compose -f docker-compose.yml -f docker-compose.build.yml build knowledge
docker compose up -d
```

What to put into `.env` before that: [INSTALL.md](INSTALL.md#3-start-it).

## Good to know

- Read [the design](docs/DESIGN.md) first, and [what was decided while building](docs/DECISIONS.md).
- `service/knowledge/tables` holds the rules: who may see and change what, and how sure an entry is. PostgreSQL enforces them, so a mistake in the program does not open everything. A change there needs a test in `service/tests/test_tables.py`.
- **Never change a table file that has been released.** Add the next number, for example `002.sql`. It runs by itself at the next start. A new function in it needs its own `REVOKE`.
- `service/knowledge/meaning.py` is the only file that knows Mem0.
- `service/knowledge/redact.json` takes out passwords and keys. A password gets through, or a harmless text is changed? Add the example there, with a made-up password.
- GitHub follows [INSTALL.md](INSTALL.md) word for word. If you change a command there, the test `start` tells you whether it works.

## Releases

A pull request with one of these labels makes a release when it is merged into `main`:

| Label | Version | For |
|---|---|---|
| `release:patch` | 0.1.0 → 0.1.1 | Fixes |
| `release:minor` | 0.1.1 → 0.2.0 | New features |
| `release:major` | 0.2.0 → 1.0.0 | Changes that need work from the people who run the server |

**Write what is new under Unreleased in the [changelog](CHANGELOG.md),** in words for the people who run the server or connect something to it. It becomes the text of the release. Without an entry there, nothing is released.

Without a label nothing is released either. Do not change version numbers by hand.

Every release has the server image `ghcr.io/vnkk8/shared-knowledge`. The image is as private as you set it on GitHub, no matter whether this repository is public.
