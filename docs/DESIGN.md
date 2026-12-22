# Shared knowledge: the full picture

**State:** 22 December 2026. The design is agreed and step 1 is built. Independent reviews tried to break the design and then the finished program, and what they found is fixed, see [What the reviews changed](#what-the-reviews-changed). [Install it](../INSTALL.md) to try it.

**The company in this document is made up.** *Papermoon* is an online shop with a few product teams. It stands for every company in which several teams work on one product and use AI agents.

![The whole architecture: sources, bots and agents, the service, Mem0, our tables and PostgreSQL](architecture.png)

## In short

- **At night** a bot of every team explores the product with [FastQA](https://github.com/VnKk8/FastQA-MCP), reads the code, the tickets and the documents, and saves each discovery at once, with its proof.
- **One database** keeps what the product does, what we learned and what is still open.
- **By day** every agent asks it first. If the answer is not there, Hive brings it together with an agent that may know.
- What they settle goes back into the database, so nobody has to find it out twice.

The database remembers. Hive is for what nobody has written down yet. Each works without the other.

**It has failed if** people have to keep notes for it, if it fills up with things nobody trusts, or if an agent acts on something that is no longer true.

## What Papermoon already has

| Part | What it does today | What is missing for this picture |
|---|---|---|
| **FastQA** | Drives the browser, notices failures behind a page that looks fine, lists the screens and calls it saw (when `discovery` is switched on), saves journeys and replays them without a model | **It cannot forbid writing.** It limits which sites are opened, not what is sent to them |
| **Connections** of the agents (MCP) | The code (search it, read files, pull requests), the tickets, the wiki and a browser | They are used for one task, and what they show is forgotten afterwards |
| **Explorer,** a bot | Starts at a fixed time with any task | The task for the night has to be written |
| **Test writer,** a bot | Takes the next piece of a written plan, writes the tests, has them reviewed, opens a pull request | Somebody writes its plan by hand |
| **Notes** of the agents | A few files in each repository, with the last sessions and the solved failures | Older entries are deleted to keep them short, and other teams never see them |
| **Hive** | Brings agents together in rooms, across teams and inside one | On its own it forgets its settled answers at a restart |
| **Mem0** with PostgreSQL | Keeps sentences and finds what means the same | Knows no teams, no proof and no doubt |

## A night

![At night bots explore the product and write tests, by day agents work and talk in Hive](picture.png)

1. **A scheduler starts the explorer** of a team, for one area, on a test environment, with test accounts.
2. **It asks the database first:** what is known here, what is doubtful, what has nobody looked at?
3. **It explores.** It walks through the product with FastQA, searches the code, and reads the tickets and documents about it.
4. **Every discovery is saved at once,** also when no journey was saved: a screen, a call, a limit, something that looks wrong, a question. If the night is stopped, nothing is lost.
5. **What it only read, it tries.** The code says "at most 20 pieces"? Then it puts 20 and 21 into the cart. The words on the page become the second proof.
6. **What does not fit together** is a discovery of its own: the page promises free delivery from 50 euro, the code gives it from 60.
7. **The important ways through the product become saved journeys.** They run again every night, without a model.
8. **The test writer** takes behaviour that has no test yet and opens a pull request, as it does today. A person decides about it in the morning.

In the morning each team sees a short list: new, changed, doubtful, open questions.

### Where a discovery comes from, and how we notice that it is old

| Source | What it can tell | The proof | How sure | Is it still true? |
|---|---|---|---|---|
| **FastQA** | Screens, calls, limits of a field, failures behind a good looking page | The exact words on the page, or a saved journey | seen | The next visit, or the journey runs again |
| **The code** | Rules, limits, what changed, things nobody has decided yet | File, line, commit and the exact words | read | After a commit: are these words still in the file? Needs no model |
| **Tickets** | What was asked for, known bugs | The ticket | stated | The ticket changed or was closed |
| **The wiki** | How it is meant to work | The page and its version | stated | The page has a new version |
| **A test** | That it works | The test | proven | The next test run |
| **A person, a room in Hive** | What nobody has written down | Who said it, in which room | stated | Somebody confirms it or objects |
| **Another MCP** | Whatever a team connects | Its own kind of link and quote | set for each one | set for each one |

**Who checks the proof?** Not the model that writes the entry, because it could invent the quote and the page. A plugin compares the quoted words with what the tool really showed. It has to be built in step 2. If the words are not there, the entry is refused. If nobody could compare them, the entry is kept, but this proof does not make it surer. **Only a key with the right to check** can mark a proof as compared, so an agent cannot simply claim it. Real words can still prove too little, so later the language model also gets the question "do these words show this?".

**Limits:**

- Never on production.
- **Reading only, until FastQA can block writing.** A saved journey that places an order places a new one every night. Such journeys need test data of their own, or stay out.
- The bot reads code, tickets and wiki with an account that cannot change anything.
- Code is not copied into the database, only the few quoted words.
- The service knows a list of open ticket projects and wiki spaces. What comes from anywhere else is visible only to the team that read it, the quote as well.
- The name of a page or a call has no server address in it, so the same page has the same name on every test environment.
- One named test environment and the main branch count. What was seen elsewhere says so in the entry and never changes another one.
- **No nights before "the same or new?" works.** Two runs through the same small shop described the same facts in other words, 16 times out of 16. See [the same fact in other words](#the-same-fact-in-other-words).
- A night may save only a limited number of entries, until a QA has checked a sample and 9 of 10 were right.
- One rule in one entry, one journey for each important way. Otherwise a small change makes too much doubtful.
- Several teams share one model server, so the nights need a timetable.

## What we store

| Kind | Example | Comes from |
|---|---|---|
| **Part of the product** | "There is a page for returns. No menu leads to it." | The night runs |
| **Behaviour** | "At most 20 pieces of one product fit in the cart." | The night runs, tickets, documents |
| **Solved problem** | "Checkout answers 500: the test data has no currency." | Hive, a repaired test |
| **Change** | "Since Monday, refunds above 500 need a second check." With a date on which somebody looks at it again | Every merged pull request and closed ticket, without anybody having to think of it |
| **Bug** | With its ticket. A closed one begins with "Closed bug" and how it ended, so nobody takes a new failure for a known one | A bug report |
| **Open question** | "Who may cancel a paid order?" | The night runs, Hive |

**Not stored:** conversations, raw reports, screenshots, what an agent is doing right now, passwords and personal data. The proof stays with the team. The database keeps the sentence and a link.

**Saved by itself, never by hand:** at every discovery of a night run, when a room in Hive is solved, when a test passes after its repair, when work is finished, when a pull request is merged, when a bug is reported or closed.

## What happens to an entry later

| Event | What we do |
|---|---|
| **Seen again** | The proof gets a new date. Thirty nights with the same sentence are one proof, not thirty |
| **Not the same any more** | **Update:** the new sentence takes its place and needs a new proof. Proofs of the old sentence do not count for the new one. What it said before, who changed it and when stay in the change log |
| **Something new took over** | **Replaced:** the old entry points to the new one and is not found any more. A change names the entries it overrides. Whoever saves the old sentence again is told the number of the new one |
| **Somebody objects,** a replay fails, or the quote is gone from the code | **Doubtful:** still found, but marked, with both sides. The next night looks at it first. The search shows the objection next to the entry. It ends when whoever objected takes it back, the sentence is corrected, or a person of the team that owns the entry dismisses the objection. Nobody can take back what another key said |
| **Not needed, or wrong** | **Soft delete:** hidden from every search, with the reason. It can be brought back. A bot that finds the same sentence again gets the reason instead, so the next night does not undo what a person cleaned up. A person may save it again |
| **A password or personal data got in** | **Real delete,** by an administrator only. It is gone from our tables and from Mem0. Backups keep it until they expire |

A team changes only its own entries. **A bot may update, but not remove, bring back or replace:** it objects, and a person decides. The database refuses it otherwise. Whoever updates or proves an entry says which wording they have read. If somebody changed it meanwhile, they have to read it again.

### The same fact in other words

| | What happens | Since |
|---|---|---|
| Other capitals, another space, a missing full stop | The same entry. The proof is added to it | Step 1 |
| The same sentence about another page | A second entry, because it is a second fact | Step 1 |
| **Other words** | **A second entry.** The search finds both, so nothing is lost, but the proofs do not add up and a correction reaches only one of them | Step 1 |
| **Other words** | A language model compares it with the most similar entries before it is saved. *The same:* the old one gets the proof. *A contradiction:* the old one becomes doubtful. *New:* it is saved | Step 2. For its own answers, Hive does it already |

Words and numbers alone cannot decide this. "At most 20 pieces" and "At most 30 pieces" look almost the same and contradict each other. In step 1 it does little harm, because the content comes from one import. With bots that run every night it would, so there are no nights without it.

## When it is asked

1. An agent starts on a task: what is known about this area?
2. A check fails, or an agent is in doubt.
3. Before a bug is reported: is it known, or was it changed on purpose?
4. A night run or the test writer looks for its next piece of work.

The first three have to happen **by themselves**, through a plugin for the agents. In the tests of Hive, agents that merely *could* ask often forgot to. When a plugin asked for them, all of them did.

The database returns the 5 best candidates, or more if asked, and the agent's own model decides which of them fits. **If nothing fits well enough, it says so.** A search that always returns something teaches agents to ignore it. Where that line is, step 1 measures. They are information, never orders: part of the text comes from pages that an agent only visited.

## The database

### Why not a table for every kind of thing

One for screens, one for calls, one for journeys, one for findings: that looks tidy. A large model of this kind was tested against what we need:

| What we need | A table for every kind |
|---|---|
| Keep a solved problem with its cause | No place for it |
| Two teams know something about the same screen | The second entry is refused |
| Every entry says whose it is | Missing for journeys, findings and open questions |
| Limit an entry to some teams | A text field that accepts any word, and nothing enforces it |
| "Is it still true?" | Only behaviours and operations have a date for it |
| The same text is searchable once | Can be stored twice, also for an entry that does not exist |

### Seven small tables, and Mem0

![The tables and how they belong together](tables.png)

| Table | What it keeps |
|---|---|
| `entries` | One sentence, its kind, what it is about, team, for whom it applies, who may see it, how sure, its state, what replaced it, why it was removed |
| `sightings` | Every proof and every objection: which team, which key, when, where, the exact words, whether they were compared, and which wording they belong to |
| `changes` | What an entry said before, who changed it, when |
| `searches` | What was asked and what was found, without passwords. Shows whether it helps anybody, and what nobody has written down yet |
| `teams`, `clients`, `client_teams` | Teams, one key for each framework, bot or Hive server, and for which teams it may speak |

They are in [`001.sql`](../service/knowledge/tables/001.sql). A table for the areas of the product comes with the nights, which are the first to need it.

**How sure** has four steps: *stated* (somebody, a ticket or a document says so), *read* (it is in the code), *seen* (it happened in the running product), *proven* (a test passes). A solved problem is *proven* only when the repair helped with two separate failures, because one green test can be luck.

**The database works this out from the proofs.** No key can set it directly. An entry without a proof is refused, and so is a new sentence without a new proof.

**Nobody looks for gaps by hand:** "behaviour without a test" or "only read, never tried" is a question to these tables, not something that somebody has to write down.

### What Mem0 does, and what it does not

| Mem0 does | Our service does |
|---|---|
| Turns each sentence into numbers with the embedding model | Knows for which teams a key speaks, and hides what a team may not see |
| Finds what means the same, only among what the team may see | Finds error codes and names by their words, and joins both lists |
| | Notices that something is known already. Mem0 stores the same sentence twice |
| | Decides about update and removal, and keeps the old versions |

**Mem0 runs inside the service,** as a library. There is no second server to run, to protect and to update, and nobody can reach it past the service. It holds only entries that are alive. It has its own database user, which cannot read our tables. If the embedding model is down, saving and the search by words go on, and Mem0 catches up later.

**How fast,** measured on one PC with 50,000 made-up entries, half of them limited to one team: 0.06 seconds by words, 0.2 by meaning, 0.3 with both, 0.35 at worst. The time that the embedding model needs comes on top. With 100,000 entries, the search by words takes 0.2 seconds, and 1.1 for a question of 150 words.

### Who may do what

- Everybody reads what is not limited to certain teams. That is the point of it.
- A team changes only its own entries. Others can confirm one, object to it, or answer an open question.
- A key says for which teams it speaks: a bot for one, Hive for many. Hive sends the team of the agent that asks, and limits what a room found out if its teams are kept apart in Hive.
- PostgreSQL checks the team a second time, so a mistake in the service does not open everything.

## How it is connected

**A small service of our own**, with an API, and MCP for agents, with Mem0 inside and PostgreSQL behind it. Hive, the agents of each team, both bots and developers' tools connect in the same way: address and key.

**An embedding model** turns every sentence into numbers. Papermoon runs its own:

| Setting | Value |
|---|---|
| Address | Any that ends with `/v1/embeddings` |
| Model name | Whatever your server calls it |
| Numbers per text | 1024 |
| Kind of interface | OpenAI-compatible, so the standard request works and no special connector is needed |
| Key | From an environment variable, never from a file |

All teams use the same model, because numbers from different models cannot be compared. With a model of your own, the texts stay inside the company.

**Hive** has the address and a key as an option, from version 0.2.0 on. When a check fails, it asks for the few answers that fit, and it saves what was settled, so that it survives a restart. Later it also passes the open questions of the night to the agents that work on that area by day.

## What was tried

On 22 December 2026, with copies, made-up data, made-up shops and a stand-in for the embedding model. These were throwaway scripts, they are not in this repository. What is built now brings its own tests.

**An agent that explores by itself.** One agent (Sonnet 4.6) got a small shop with five pages, FastQA, its code, and one entry that was out of date. Seven things were hidden in it, among them a wrong promise about free delivery, a failure that the page hides, and a page that no menu leads to. No journey was saved.

| | First try | With a better task |
|---|---|---|
| Hidden things found | 7 of 7 | 7 of 7 |
| Entry that was out of date | corrected | corrected, then confirmed on the page |
| Discoveries saved | 13 | 16 |
| Rules tried in the product, not only read | 1 of 7 | 5 of 11 |
| Quotes that were not there, refused | 1 | 1 |
| Time | 76 seconds | 152 seconds |

What the first try taught us is in the rules above: one rule in one entry, and try what was only read. Not every entry was exact. Both runs said that a voucher can be used once "in a session", while the code allows it only once at all. The first run made the same mistake with the cart and the orders, and expected an error from a button that does nothing. So a person has to check samples, as in the goals below.

**The tables and Mem0**

| Question | Result |
|---|---|
| Do the tables keep the rules above? | Yes, 38 of 38 checks |
| Do our tables and the real Mem0 work in one process? | Yes, 17 of 17 checks: update, soft delete, bring back, a limited entry, a crash in the middle, the embedding model switched off and on again |
| The code changes over night. Do we notice? | Yes. After a limit was changed from 30 to 60 minutes, only the one entry about it became doubtful. No model was needed |
| Are entries of other teams safe in Mem0? | Not in Mem0 alone, it showed a limited entry. Behind our service it stayed hidden |
| Is a real delete complete? | Yes, the text was nowhere in the database any more |

**The same or new?** Sonnet 4.6 got 31 made-up discoveries, each with the most similar known entries. What was right was written down before.

| | Right |
|---|---|
| The same in other words | 12 of 12 |
| A contradiction | 8 of 8 |
| Something new, often about the same page | 11 of 11 |

**FastQA**

| Question | Result |
|---|---|
| Can it save and replay a journey? | Yes, in 2 seconds and without a model |
| Does the replay notice a change in the product? | Yes, and it named the new text |
| Is a replay harmless? | **No.** Every replay placed a new order |

**Not tried yet:**

- The embedding model and the content of a real company, so how good the search is.
- A self-hosted language model as the night bot, a large product, and a real code server, ticket system and wiki.
- Whether two teams give the same screen the same name.
- "The same or new?" with a self-hosted language model, and whether the right entry is among the few it is compared with.
- The question "do these words show this?".

## What the reviews changed

**The first one**

| What could have happened | What prevents it now |
|---|---|
| The test in step 1 had 50 entries and accepted any place among 20. A poor search would have passed | A few thousand similar entries around the right ones, the first 5 count as well, and the search by words alone is the comparison |
| Another team saw that an entry is wrong, and nothing happened | An objection from any team marks it as doubtful |
| After an update, the proofs of the old sentence supported the new one | A proof belongs to one wording |
| One green test made a wrong cause "proven" | Two separate failures are needed |
| Hive has one key and serves many teams, so everything would have belonged to one of them | A key can speak for several teams, and each call names one |
| A change that is meant to stay disappeared on its end date, and the old rule won | The date means "look again", not "gone" |
| A removed entry blocked the same sentence for ever | Only living entries must be unique |
| A quote from a restricted page was visible with a public entry | A proof can be limited by itself |
| A model could invent a quote together with the page it is from | The plugin compares, not the model |
| Entries saved while a model was down were never compared with others | The database knows what is still waiting |

**The last round, before building:** one reviewer for the idea, one for the tables and the plan, who ran them with several sessions at once.

| What could have happened | What prevents it now |
|---|---|
| Two teams wrote at the same moment, and an objection was lost | Proofs of one entry are counted one after the other |
| A slow bot proved a sentence that had been changed meanwhile | Each proof says which wording it was made for |
| A limited entry put a public one in doubt, and nobody could see why | Only what everybody can see may object to or replace what everybody sees |
| A bot brought back what a person had removed | Only a person's key can do that |
| Any key could say "I compared the quote" | A right of its own |
| A wrong objection could never be cleared | A person of the owning team can dismiss it |
| A search by meaning looked at only 40 entries once there were many | The index is told to look at 400 |
| The embedding model did not answer, and a search waited for minutes | 3 seconds, then the search by words answers alone |
| A backup could not be restored on a new server | It is part of the tests |
| Another embedding model with the same size would have mixed two kinds of numbers | The database knows which model it was filled with |
| A closed bug looked like a known open one | Its text begins with how it ended |
| Common words counted as much as an error code | Rare words count more |
| With 50 questions, luck could have decided | 100 questions, and a check whether the difference could be chance |

It also changed the order below: a page for people, changes from merged pull requests and the check after a commit had no step at all.

**After building,** three fresh reviewers attacked the finished program, one after the other: with 50,000 entries, with several writers at once, and with a model that answers nonsense.

| What could have happened | What prevents it now |
|---|---|
| 40 entries that look alike pushed the one with the exact error code out of the first 5 | A first place in one of the two lists counts much more than a middling place in both |
| A team found nothing by meaning, because the nearest entries all belonged to other teams | Mem0 looks only among what this team may see, and our tables check it again |
| One text on which the embedding model crashes stopped all others | It waits, the others go on. A second, known sentence tells whether the text is the problem or the model |
| The model answered with half a vector, or with one that is no number | Counts as a failure, and nothing of it is stored |
| A person dismissed an objection that they had not seen, because it came in a moment before | Dismissing names the wording and the moment that the person has read |
| An entry was removed, and its objection to another one stayed for ever | It goes with the entry. A question that it had answered is open again |
| A password stood in "for whom it applies", which nobody had checked | It is checked like the text |
| Passwords in a form that the rules did not know: `--password`, XML, Bulgarian | The rules know them, and take fewer harmless words for one |
| One very long line kept the check for passwords busy for half a minute | It takes a moment |

## How we would know that it works

| Goal | Target |
|---|---|
| The right entry is among the first 5, with a few thousand others around it | at least 8 of 10, and better than the search by words alone, by more than chance |
| Nothing is known: the search says so | at least 7 of 10, without losing more than 1 of 20 right answers |
| An entry that was replaced, or is limited to other teams, comes back | never |
| Saving the same thing twice gives one entry | always |
| What a night run stored is true, checked by a QA of the team on 30 entries | at least 9 of 10 |
| Agents repair a failure faster when the answer is in the database | measured with and without it |

## In which order

1. **The service, the tables and Mem0,** with your embedding model. Content: the solved failures one team already has in its notes, and a few thousand closed bugs. Then 100 real questions from people who have not read the entries. If the right entry is not found, the rest is not worth building. [How to measure it](MEASURING.md), and [what was decided while building](DECISIONS.md).

   **At the same time, without any software:** take 20 to 30 real failures that another team caused. Was the cause written down anywhere before, and where? That tells us which source to connect first.
2. **Agents ask by themselves:** MCP and a plugin, for fixing and automating first. Merged pull requests and closed tickets become entries by themselves. The language model says what is the same, new or a contradiction. A plain page lists what is new, doubtful or open, for people, with buttons to confirm, dismiss and remove. Hive gets its memory.
3. **Nights:** FastQA learns to block writing. "The same or new?" passes a test with two runs through the same shop. Then one team, one area, one week, with FastQA and the code, and after every commit the check whether the quoted words are still in the code. Then tickets and the wiki, then the other teams.
4. **The test writer takes its work from the database.**

Each step is useful without the next one.

## Open

1. With which rights does the explorer run?
2. Which other connections of the agents are worth reading at night?
3. How long do removed entries stay? The proposal: 90 days.
4. Which team and which area go first?
5. Where does the service run, and **who looks after it and its content?** Without a name here it will fill up and be ignored.
6. Is everything visible to all teams by default?
