# Install

This guide starts from nothing. You need no knowledge of databases. Do the steps in order: each one says what you should see, so you notice at once if something went wrong.

**What you get:** one server that keeps what the teams know. Programs ask it over the network, each with a key of its own.

| Who | What they do | How often |
|---|---|---|
| One person | Steps 1 to 6, on the server | Once |
| The same person | Step 4 again, for each team or program | When a new one joins |
| Everybody else | Nothing to install. They get a key | |

## What you need

- **A computer that stays on,** with an Intel or AMD processor, [Docker](https://docs.docker.com/get-docker/) and Git. To try it, your own PC is enough. For a server with Linux look at [On Linux](#on-linux) first.
- **Python 3.10 or newer** for step 2.
- **The address, the key and the name of the embedding model.** That is the model that turns a sentence into numbers. The people who run your language model know all three.
- **A Bash terminal.** On Linux and macOS it is the normal one. On Windows open **Git Bash** (it comes with Git) and type this line first, every time you open it. Without it, Windows changes some of the paths below:

  ```text
  export MSYS_NO_PATHCONV=1
  ```

Check that Docker is ready:

```text
docker info
```

**You should see** a long list without an error at the end. If you see "cannot connect", start Docker Desktop and wait until it says that it is running. If you see "permission denied" on Linux, write `sudo` before every line that starts with `docker`.

### On Linux

The guide is the same, in the normal terminal. These things are different:

- **Install Docker** as [Docker describes it for your system](https://docs.docker.com/engine/install/). The packages that come with some systems do not have `docker compose`. This has to show a version:

  ```text
  docker compose version
  ```

- **Let Docker start by itself** when the computer starts. The database then starts too:

  ```text
  sudo systemctl enable --now docker
  ```

- **If you need `sudo`,** it goes inside the brackets where a line has some, as in step 4: `export KNOWLEDGE_KEY=$(sudo docker compose run ...`.
- **If other people have an account on this computer,** only you should be able to read the passwords. Type this in step 3, after you have saved `.env`:

  ```text
  chmod 600 .env
  ```

Steps 3 to 5, the backup and the restore are tested on Ubuntu 24.04 with every change. Other systems should work too, but we have not tried them.

## 1. Get the files

```text
git clone https://github.com/VnKk8/shared-knowledge.git
cd shared-knowledge
```

**You should see** the folders `docs`, `infrastructure` and `service` when you type `ls`.

The server itself comes as a finished image. Docker fetches it by itself in step 3, without an account.

## 2. Try the embedding model

Do this first. It takes a minute, needs only Python, and sends nothing but a few made-up sentences. **Write your own address, key and name** into the first three lines. On Linux and macOS write `python3` instead of `python`:

```text
export EMBEDDING_URL=https://models.example/v1
export EMBEDDING_API_KEY=your-key
export EMBEDDING_MODEL=embedding
python service/check_embeddings.py
```

**You should see** `OK: this model can be used.` in the last line.

**If you see `NOT OK`,** the sentence behind it says what is wrong. Do not go on: the search by meaning would not work. For `CERTIFICATE_VERIFY_FAILED` look at [When something is wrong](#when-something-is-wrong).

## 3. Start it

Go to the folder with the settings, make your own copy of them, and let the computer invent the three passwords:

```bash
cd infrastructure
cp .env.example .env
for name in POSTGRES_PASSWORD KNOWLEDGE_SERVICE_PASSWORD KNOWLEDGE_MEM0_PASSWORD; do sed -i.old "s/^$name=\$/$name=$(openssl rand -hex 24)/" .env; done; rm .env.old
```

Now open the file: type `notepad .env` on Windows, or `nano .env` on Linux and macOS. Fill in the same address, key and name as in step 2:

```text
EMBEDDING_URL=https://models.example/v1
EMBEDDING_API_KEY=your-key
EMBEDDING_MODEL=embedding
```

Save the file (in `nano` with Ctrl+O, Enter and Ctrl+X) and start:

```bash
docker compose up -d --wait knowledge
```

The first time takes a minute or two. **You should see** `Healthy` at the end. Then ask the server how it is:

```bash
curl -sS http://127.0.0.1:8100/health
```

**You should see** `{"database": true, "embeddings": true, "waiting": 0}`. If `embeddings` is `false`, look at [When something is wrong](#when-something-is-wrong).

**Keep `.env` safe.** The passwords are in it. Git ignores the file, so it is not uploaded.

## 4. Give a team its key

A key says who is asking and for which team. First the team, then its key. If you come back later in a new terminal, go to the folder `shared-knowledge/infrastructure` first:

```bash
docker compose run --rm admin add-team payments "Payments"
docker compose run --rm admin add-team orders "Orders"
export KNOWLEDGE_KEY=$(docker compose run --rm -T admin add-client payments-bot "Night bot of Payments" --teams payments)
echo "$KNOWLEDGE_KEY"
```

**You should see** a long text that starts with `know_`. **It is shown only this once.** Put it into your password safe.

`payments` is the short name that programs use, "Payments" is the name for people. Use your own.

**Make one key for each program,** never one for all. Then you can see who saved what:

| The key is for | Add this at the end |
|---|---|
| A bot or an AI framework of one team | `--teams payments` |
| A server that speaks for several teams, like Hive | `--teams payments,orders` |
| **People** who clean up. Never give this to an agent | `--teams payments --may-remove` |

## 5. Save something and find it

This saves one sentence, and then asks for it in other words. In a new terminal, type `export KNOWLEDGE_KEY=know_...` with your key first:

```bash
curl -sS --fail-with-body http://127.0.0.1:8100/v1/entries -H "Authorization: Bearer $KNOWLEDGE_KEY" -d '{
  "kind": "behaviour", "about": "screen:/cart", "text": "At most 20 pieces of one product fit in the cart.",
  "proof": {"proof": "page", "link": "/cart", "quote": "At most 20 pieces"}}'
curl -sS --fail-with-body http://127.0.0.1:8100/v1/search -H "Authorization: Bearer $KNOWLEDGE_KEY" -d '{"question": "How many pieces fit in the cart?"}'
```

**You should see** your sentence in the second answer, and `"by_meaning": true`. It works.

## 6. Let the others reach it

Until now only this computer can reach the server. That is enough to try it.

For the others, put a web server with **HTTPS** in front of it that passes everything on to `127.0.0.1:8100`. Your company surely has one (nginx, Caddy or a gateway). Ask those people for a name such as `https://knowledge.example.com` with a certificate.

If that web server runs on **another computer**, it cannot reach `127.0.0.1` on yours. Then write `KNOWLEDGE_LISTEN=0.0.0.0:8100` into `.env`, start again, and ask them to let only their web server reach port 8100. **On Linux, `ufw` is not enough for that:** Docker opens its ports past it. Use the firewall of your network.

Do not open port 8100 to everybody: without HTTPS, everybody on the way can read the keys.

**You should see** the same answer as in step 3 when a colleague opens `https://knowledge.example.com/health`.

## 7. Connect your programs

The database works on its own. Hive and your AI agents also work without it. Connecting them makes both better, and nothing breaks if you do it later.

| Program | State today |
|---|---|
| Everything that can send a web request: a script, a CI job, a bot | **Works,** see below |
| AI agents, for example in OpenCode | **Not automatic yet.** They do not search or save by themselves |
| [Hive](https://github.com/VnKk8/Hive-Mind) 0.2.0 or newer | **Works,** see below. Hive asks the database when a check fails and saves there what was settled |

The automatic connection for AI agents is the next step. It is built when the search has shown that it finds the right entries in real content: [how we measure that](docs/MEASURING.md).

### Hive

You do this once for the whole Hive server. The engineers do nothing.

**First update the database.** It has to be newer than 0.1.0, see [When there is a new version](#when-there-is-a-new-version). With 0.1.0 the test in Hive is green too, but many answers then stay inside one team.

1. Every team in Hive needs a team here too, see step 4.
2. Make one key for all of them, in the folder `infrastructure`:

   ```sh
   docker compose run --rm admin add-client hive "Hive" --teams payments,orders
   ```

   **You should see** the key, once. Copy it.
3. In the monitor of Hive, open **Knowledge base** as an admin. Write the key and the address of the database. It is the address as the **Hive server** sees it:

   | Where Hive runs | Address |
   |---|---|
   | On another server | `https://knowledge.example.com`, see step 6 |
   | On the same server, without Docker | `http://127.0.0.1:8100` |
   | On the same server, in Docker | `http://knowledge:8100`, after the step below |

   Only for the last one: `127.0.0.1` would be the container of Hive itself, so both need one network. In the folder of **Hive**, next to its `docker-compose.yml`, make the file `docker-compose.override.yml`:

   ```yaml
   services:
     hive:
       networks: [default, knowledge]
   networks:
     knowledge:
       name: shared-knowledge_default
       external: true
   ```

   Then type `docker compose up -d` there.
4. Look at the names of your teams on that page. Hive writes "Team A" as `team-a`. If a team has another name here, write it into the field.
5. Press **Test**, then **Save**.

   **You should see** "The knowledge base answers for all ... teams." If a team is missing, Hive names it.

When a new team comes to Hive, add it here too: `docker compose run --rm admin add-team search "Search"`, then `docker compose run --rm admin add-to-team hive search`. Until then this team works in Hive as before, only without the database.

If the database is away, Hive goes on and saves its answers later.

**Remove a wrong answer.** Hive names the number of an entry, for example "entry 17". Only a person can remove it, with a key of their own. Make it once: `docker compose run --rm admin add-client ann "Ann" --teams payments --may-remove`. Then:

```sh
curl https://knowledge.example.com/v1/entries/17/remove -H "Authorization: Bearer <key of the person>" -d '{"why": "The limit is 60, not 50."}'
```

Hive looks before it shows an entry again, so it does not tell anybody a removed one.

### What you can prepare now

**The AI agents,** once for each team:

1. Make a key as in step 4, in the folder `infrastructure`: `docker compose run --rm admin add-client payments-agents "Agents of Payments" --teams payments`.
2. Store it as the secret `KNOWLEDGE_KEY`: in your CI system where it keeps its secrets, on a PC as an environment variable.
3. The connection will be a few lines in the settings file of the agents, for example `opencode.json`. If a team has that file in its repository, it is done once for everybody. **Never write the key itself into a file.**

**Content:** load the solved failures of a team and its closed bugs, see [MEASURING.md](docs/MEASURING.md#1-the-content).

### Every other program

Send the key with every request as `Authorization: Bearer <key>`. A key for several teams also says for which one it speaks: `X-Team: payments`.

| What you want | Request | What to send |
|---|---|---|
| Ask | `POST /v1/search` | `{"question": "..."}` |
| Save | `POST /v1/entries` | `kind`, `about`, `text` and `proof`, as in step 5 |
| Everything about one page | `GET /v1/entries?about=screen:/cart` | |
| One entry with its proofs and its history | `GET /v1/entries/17` | |
| Correct it | `PATCH /v1/entries/17` | `wording` (from the entry you have read), a new `proof`, and the new `text` |
| Confirm it, or object to it | `POST /v1/entries/17/proofs` | `wording`, `proof`, and `"result": "confirmed"` or `"contradicted"` |
| Remove it, only people | `POST /v1/entries/17/remove` | `{"why": "..."}` |
| Bring it back, only people | `POST /v1/entries/17/restore` | |
| Say that another entry takes its place, only people | `POST /v1/entries/17/replace` | `{"by": 23}` |
| Not accept the objections, only people | `POST /v1/entries/17/settle` | `wording` and `read_at` (both from the entry you have read) |

`kind` is one of `behaviour`, `part`, `change`, `solved`, `bug`, `question`. What each one means is in [DESIGN.md](docs/DESIGN.md#what-we-store). If something does not fit, the answer says what.

## Backup

Do this every night in the folder `infrastructure`, for example with a scheduled job. It is one file with everything in it, so keep it as safe as the server.

```bash
docker compose exec -T postgres pg_dump -U postgres -d knowledge -f /tmp/knowledge.sql
docker compose cp postgres:/tmp/knowledge.sql knowledge.sql
```

**You should see** the file `knowledge.sql` in the folder `infrastructure`. Copy it to another computer.

**On Linux** `cron` can do it every night at 2. Type `sudo crontab -e` and add this as one line, with the place of your folder:

```text
0 2 * * * cd /home/you/shared-knowledge/infrastructure && docker compose exec -T postgres pg_dump -U postgres -d knowledge -f /tmp/knowledge.sql && docker compose cp postgres:/tmp/knowledge.sql knowledge.sql && chmod 600 knowledge.sql
```

Look the next morning whether `knowledge.sql` is from this night. The next night replaces it, so copy it to another computer every day.

## Restore on a new server

On the new server do step 1, and step 3 only until `.env` is filled in. **Do not type `docker compose up` yet.** Put `knowledge.sql` into the folder `infrastructure`. Then:

```bash
docker compose up -d --wait postgres
docker compose run --rm admin users
docker compose cp knowledge.sql postgres:/tmp/knowledge.sql
docker compose exec -T postgres psql -q -v ON_ERROR_STOP=1 -U postgres -d knowledge -f /tmp/knowledge.sql
docker compose exec -T postgres rm /tmp/knowledge.sql
docker compose up -d --wait knowledge
```

The old keys work again.

## When there is a new version

The numbers of all versions are on the page of the [releases](https://github.com/VnKk8/shared-knowledge/releases). Make a backup first. Then, in the folder `infrastructure`:

1. Read in the [changelog](CHANGELOG.md) what is new, and whether there is something else to do.
2. Write the new number into the file `.env`, for example `KNOWLEDGE_VERSION=0.2.0`.
3. Start again:

   ```text
   docker compose up -d --wait knowledge
   ```

It brings the tables up to date by itself. **Nobody else has to do anything.** The programs that ask the server keep their address and their key.

**To go back,** do the same with the older number. If the server then says that the tables are newer than the program, bring back the backup that you made before, see [Restore](#restore-on-a-new-server).

## When something is wrong

Look at the log first, in the folder `infrastructure`. It says what happened, but never what somebody saved:

```text
docker compose logs --tail 50 knowledge
```

**Start again** always means: `docker compose up -d --wait knowledge`

| What you see | What to do |
|---|---|
| `no configuration file provided` | You are in the wrong folder. Go to `shared-knowledge/infrastructure` |
| `Set POSTGRES_PASSWORD in .env` | The file `.env` is missing or a password in it is empty. If it is missing, do step 3 again. **Never do that while there is one:** the new passwords would not fit the database that you have |
| `denied` or `unauthorized` when Docker fetches the image | An old sign-in of Docker is in the way. Type `docker logout ghcr.io` and try it again |
| `port is already allocated` | Another program uses port 8100. Write another one into `.env`: `KNOWLEDGE_LISTEN=127.0.0.1:8200`. Start again, and write 8200 instead of 8100 in every line of this guide |
| `"embeddings": false`, or `"by_meaning": false` in an answer | The embedding model does not answer. The search still works, but only by words. Do step 2 again. If that works, a proxy may be in between: ask for the internal address of the model to be left out of the proxy in the settings of Docker |
| `CERTIFICATE_VERIFY_FAILED` in step 2 | The model has a certificate of your company. Ask for its `.pem` file and copy it into the folder `infrastructure/certificates`. For step 2, type `export SSL_CERT_FILE=infrastructure/certificates/company.pem` and try again. For the server, write `SSL_CERT_FILE=/certificates/company.pem` into `.env` and start again |
| `this key is unknown` | A part of the key is missing, or it is the key of another server. If it is lost, make a new one, see the next line |
| A key was lost, or somebody saw it who should not | `docker compose run --rm admin new-key payments-bot` shows a new one. **The old one stops at once.** To switch a program off, do the same and give the new key to nobody |
| A program needs one more team, for example Hive | `docker compose run --rm admin add-to-team hive search`. The key stays the same |
| `this key speaks for several teams` | Say for which one: add the header `X-Team` |
| `the database was filled with the embedding model ...`, or `another embedding model behind the same name` | The numbers of two models do not fit together. `docker compose stop knowledge`, then `docker compose run --rm admin reindex`, then start again. Until everything is filled again, searches find less |
| A password got into an entry | `docker compose run --rm admin forget 17`, with the number of the entry. It is really gone, except from your backups. If somebody also **asked** with the same words, they are still in the table `searches`. **Change the password in any case** |
| `password authentication failed` after you changed `.env` | The two `KNOWLEDGE_` passwords: start again, that sets them. `POSTGRES_PASSWORD` counts only at the very first start, so write the old one back |
