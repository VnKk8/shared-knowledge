# What was decided while building

What the [design](DESIGN.md) does not say, what was decided, and what it costs if it was wrong.

## Search

| Decision | Cost if it is wrong |
|---|---|
| First place in one of the two lists counts much more than a middling place in both. Otherwise 40 similar entries hide the one with the exact error code | An entry that only one list likes, wrongly, comes up higher |
| Of a stack trace only the first two frames of each block are used for the search | An entry that is only about one deep frame is not found by it |
| After the embedding model did not answer, searches go on by words only for 20 seconds | Up to 20 seconds of weaker searches after a short failure |
| A text that the model refuses is not sent again | It is found only by its words until somebody rewords it |
| English filler words are left out, Bulgarian ones only count little | Long Bulgarian questions are a bit slower |
| Entries limited to other teams still take some of the 100 places in the search by meaning | A team could miss an entry if hundreds of limited ones are nearer |
| A model that sends its answer byte by byte can hold a search for longer than 3 seconds | Slow searches until it is repaired |

## Entries, doubts and rights

| Decision | Cost if it is wrong |
|---|---|
| Only the key of a person may say that another entry takes the place of this one. Answering a question is open to every team | A wrong answer hides a question until a person brings it back |
| Rewording with a new proof ends the doubt, also when a bot of the owner does it. The change log keeps both sentences | A silly rewording hides an objection until somebody objects again |
| Objections from another test environment count too, until the night runs are set up | A wrong doubt until then |
| An entry that is brought back does not get its old objections back | It looks undisputed until somebody objects again |
| When an entry is removed, what it had replaced stays closed. A person can bring it back | It is not found until somebody does |
| Who may see an entry cannot be changed later | Remove it and save it again |
| Limiting an entry to some teams stays possible, because closed documents need it | About 40 lines that nobody needs if all teams may read everything |
| How sure an entry is also counts proofs that this team may not read. It does not show what they say | Somebody can guess that another team has a proof |
| "For whom it applies" takes only names with short texts | A later need means a change of the API |

## Running it

| Decision | Cost if it is wrong |
|---|---|
| The service has to be stopped before `reindex` | An old process could write numbers of the old model |
| There is no command to merge two teams | Work by hand, once |
| Functions in a later `002.sql` need their own `REVOKE` | A forgotten one could be called by the service |
| The tests start a PostgreSQL of their own | GitHub has to have it, which it does |

## Left for later

- What somebody asked stays in the table `searches`, also after `forget`.
- Importing a bug that was changed since then adds a second entry.
- The setting `EMBEDDING_SIZE` is not needed as long as there is one model.
