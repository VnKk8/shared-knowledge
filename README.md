# Shared knowledge

One database for what the teams know. Every AI framework can ask it and add to it, so an agent in one team can use what an agent in another team has already found out.

**State:** step 1 is built: the service with its tables, the search by meaning and by words, the import, and a measurement. It was tested with made-up data. Whether it finds the right entry in real content is what comes next, see [MEASURING.md](docs/MEASURING.md). [Hive](https://github.com/VnKk8/Hive-Mind) can use it from version 0.2.0 on, see [INSTALL](INSTALL.md#hive). Agents and bots are not connected yet.

**[Install it](INSTALL.md)**, step by step from nothing.

![The whole architecture](docs/architecture.png)

**How to read it:** bots at night and agents by day look at the product, the code, the tickets and the documents. What they find out goes through one service. It checks who is asking and whether the proof is real, and keeps the entries true. Mem0 is a part of it and finds what means the same, our own tables keep everything else.

| Where | What it is |
|---|---|
| [`INSTALL.md`](INSTALL.md) | Start the server, give a team its key, connect programs, backup, help with problems |
| [`docs/MEASURING.md`](docs/MEASURING.md) | Load real content and measure whether the right entry is found |
| [`docs/DESIGN.md`](docs/DESIGN.md) | What we store, when, who may see it, how frameworks connect, and what comes next |
| [`docs/DECISIONS.md`](docs/DECISIONS.md) | What was decided while building, and what it costs if it was wrong |
| [`service`](service) | The program. The [tables](service/knowledge/tables/001.sql) are inside |
| [`infrastructure`](infrastructure) | The containers |
| [`CHANGELOG.md`](CHANGELOG.md) | What is new in each version |

## Taking part

See [CONTRIBUTING.md](CONTRIBUTING.md). It also says how a new version is released.

**A security problem?** Please not in a public issue. Use *Report a vulnerability* on the [Security page](https://github.com/VnKk8/shared-knowledge/security).

[MIT licence](LICENSE). A small part comes from earlier work, see [NOTICE.md](NOTICE.md).

## Pictures

- [The whole architecture, with Mem0](docs/architecture.png)
- [The tables](docs/tables.png)
- [A night and a day](docs/picture.png)
