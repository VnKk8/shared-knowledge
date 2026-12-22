# Does it find the right entry?

This decides whether anything else is built. It needs about two hours of five QAs, and one hour of somebody else.

## Before you start

The commands run on your own computer and need Python 3.12 or newer. Open a terminal in the folder `shared-knowledge/service`, and say where the service is and who you are. The key is one of the team that owns the content, see [step 4 of INSTALL](../INSTALL.md#4-give-a-team-its-key):

```bash
cd service
export KNOWLEDGE_URL=http://127.0.0.1:8100
export KNOWLEDGE_KEY=know_...
```

On Linux and macOS write `python3` instead of `python`.

## 1. The content

**Solved failures** of one team, from the notes in its repository. One block for each failure, see [the example](#what-a-solved-failure-looks-like):

```bash
python -m knowledge.importer catalog failure-catalog.md --source payments-tests
```

**Closed bugs,** 2,000 or more. They are the haystack. In Jira: search for them, then *Export*, *CSV (all fields)*.

```bash
python -m knowledge.importer bugs bugs.csv --questions duplicates.jsonl
```

`--dry-run` shows first what would be saved. Names of people, comments and passwords are not imported.

You can start an import again: what is there already stays as it is. A bug or a failure that somebody has **changed** since then comes in as a second entry, and the old one stays. Remove the old one by hand.

**Then wait** until the service has worked through all of it. With 2,000 bugs this takes some minutes. `curl http://127.0.0.1:8100/health` has to show `"waiting": 0`. Before that, the measurement refuses to start, because the numbers would be wrong.

**Bugs that somebody closed as a duplicate** are not imported. They become questions in `duplicates.jsonl`: the same failure in the words of somebody else, and the answer is known. Nobody has to write them.

## 2. The questions

| How many | What | Who |
|---|---|---|
| All | From duplicates, see above | Nobody, they are made by the import |
| 100 | Half are error messages as the test run shows them, half are in their own words | About five QAs who have **not** read the entries, 20 each |
| 20 | About things that nobody has written down | The same people |

One line for each question, in a file that ends with `.jsonl`:

```json
{"question": "Checkout answers 500 since this morning, ORDERS_633", "expected": ["ticket:PAY-12"]}
{"question": "How long is a session?", "expected": []}
```

`expected` is the name of every entry that would help. An empty list means: nobody has written that down.

**Who decides what would help?** Somebody who did not write the questions, before anybody has seen a number:

```bash
python -m knowledge.measure questions.jsonl --candidates look-at-these.md
```

This writes down the best entries of all three searches, without saying which search found them. If nothing on the list helps, look for the answer elsewhere before you leave `expected` empty. **If the answer is in the database and the list does not show it, that is a miss** and has to count as one: write its name into `expected`. Otherwise the search looks better than it is.

## 3. The numbers

```bash
python -m knowledge.measure duplicates.jsonl
python -m knowledge.measure questions.jsonl
```

Each question is asked three times: `words` compares only words, `meaning` is Mem0 (it looks at the meaning, and a little at the words), `both` is what the agents get. Measure the two files apart. They ask different things, and one good number must not hide a bad one.

## 4. The decision

It counts what `both` has among the first 5, for the 100 questions of the QAs.

| Result | What we do |
|---|---|
| 80 or more, and better than `words` with a chance below 5 percent | Go on with step 2, and set the two limits |
| 80 or more, but the difference to `words` could be chance | The meaning brings nothing yet. We talk about the embedding model and Mem0 before more is built |
| Fewer than 80 | Read the ones that were missed. Usually it is the text of the entries. Then measure once more, with **new** questions |
| Fewer than 80 again | **Stop.** The rest is not worth building like this |

**Why 100 questions?** With fewer, luck decides more. A search that is really right in only 70 of 100 cases still reaches the 80 percent in 8 of 100 tries when you ask 50 questions, but only in 2 of 100 tries when you ask 100.

**Do not take "Stop" for more than it is.** A search that is really right in 78 of 100 cases ends there in 4 of 10 tries. If both numbers are close to 80, let us look at the misses together first.

**The two limits** keep the search silent when nothing is known. Limits always look good on the questions they were made from, so the second line counts: made with one half of the questions, tried on the other half. The target is silence for 14 of 20, without losing more than 1 of 20 right answers. Put both into `.env`.

## 5. The other question

A good search does not help if nobody ever wrote the answer down. So, without any software: take 20 to 30 real failures that **another team** caused. Was the cause written down anywhere **before** the failure, and where? A ticket, a pull request, a document?

If it was for fewer than a third of them, importing more text will not help much. Then the rooms in Hive and the pull requests come first, because they write down what is new.

## What a solved failure looks like

The import reads every block of this form and leaves out the rest of the file. A block without a symptom or a cause is skipped and named.

```markdown
### FC-012 | Checkout — orders without a currency

**Symptom:** The test for the checkout fails with error 500.
**Actual root cause:** The test data has no currency.
**Fix applied:** The test data sets the currency to EUR.
```
