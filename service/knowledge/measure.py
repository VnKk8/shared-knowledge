"""Does the search find the right entry? Asks questions whose answer is known. Explained in docs/MEASURING.md."""
import argparse
import json
import math
import statistics
import sys
import time
import urllib.parse
from pathlib import Path

from .client import Client, Stopped

HOWS = ("both", "words", "meaning")


def read(text: str, with_answers: bool) -> list[dict]:
    questions = []
    for number, line in enumerate(text.splitlines(), 1):
        if not line.strip():
            continue
        try:
            q = json.loads(line)
            if not isinstance(q["question"], str) or (with_answers and not (isinstance(q["expected"], list) and all(isinstance(a, str) for a in q["expected"]))):
                raise ValueError
        except (ValueError, KeyError, TypeError):
            raise ValueError(f'line {number} has to look like {{"question": "...", "expected": ["ticket:PAY-12"]}}') from None
        questions.append({"line": number, "question": q["question"], "expected": q.get("expected", [])})
    if not questions:
        raise ValueError("there are no questions in this file")
    return questions


def _ids(client: Client, question: dict) -> set[int]:
    ids = set()
    for about in question["expected"]:
        _, answer = client.call("GET", "/v1/entries?about=" + urllib.parse.quote(about))
        if not answer.get("entries"):
            raise ValueError(f"line {question['line']}: there is no entry about {about}")
        ids |= {e["id"] for e in answer["entries"]}
    return ids


def _search(client: Client, q: dict, how: str, limit: int) -> tuple[list[dict], float]:
    began = time.perf_counter()
    status, answer = client.call("POST", "/v1/search", {"question": q["question"], "how": how, "limit": limit})
    if status != 200:
        raise Stopped(f"line {q['line']}: {answer.get('error')}")
    if how != "words" and not answer["by_meaning"]:
        raise Stopped(f"line {q['line']}: the embedding model did not answer, the numbers would be wrong. If it is always this line, the model does not accept the question: make it shorter or take it out")
    return answer["entries"], (time.perf_counter() - began) * 1000


def _found(q: dict, how: str, first: int) -> bool:
    return any(e["id"] in q["expected"] for e in q["found"][how][:first])


def summary(questions: list[dict]) -> dict:
    known = [q for q in questions if q["expected"]]
    result = {how: {"first": sum(_found(q, how, 1) for q in known), "first 5": sum(_found(q, how, 5) for q in known), "first 20": sum(_found(q, how, 20) for q in known),
                    "ms": round(statistics.median(q["ms"][how] for q in known)) if known else 0} for how in HOWS}
    return result | {"of": len(known), "only both": sum(_found(q, "both", 5) and not _found(q, "words", 5) for q in known),
                     "only words": sum(_found(q, "words", 5) and not _found(q, "both", 5) for q in known)}


def missed(questions: list[dict]) -> list[dict]:
    return [q for q in questions if q["expected"] and not _found(q, "both", 20)]


def chance(a: int, b: int) -> float:
    """How likely is a difference at least like a to b, if both are equally good? Exact sign test, two-sided."""
    n = a + b
    return min(1.0, 2 * sum(math.comb(n, k) for k in range(max(a, b), n + 1)) / 2**n) if n else 1.0


def _best(q: dict) -> tuple[list[tuple[float, float]], tuple[float, float]]:
    """For the limits: how well the right entries among the first 5 fit, and how well the best of all fits."""
    fit = lambda e: (e["similarity"] or 0, e["words"] or 0)
    every = [fit(e) for how in HOWS for e in q["found"][how]] or [(0, 0)]
    return [fit(e) for e in q["found"]["both"][:5] if e["id"] in q["expected"]], (max(s for s, _ in every), max(w for _, w in every))


def _lost(right: list[dict], similarity: float, words: float) -> int:
    fits = [f for f, _ in map(_best, right) if f]
    return sum(all(s < similarity and w < words for s, w in f) for f in fits)


def _silent(nothing: list[dict], similarity: float, words: float) -> int:
    return sum(s < similarity and w < words for _, (s, w) in map(_best, nothing))


def limits(right: list[dict], nothing: list[dict]) -> tuple[float, float, int, int]:
    """The two limits that keep the search silent most often when nothing is known, and lose at most 1 of 20 right answers."""
    fits, tops = [f for f, _ in map(_best, right) if f], [top for _, top in map(_best, nothing)]
    may_lose, best = len(fits) // 20, (0.0, 0.0, 0, 0)
    for similarity in (n / 100 for n in range(1, 101)):
        weak = sorted(max(w for _, w in f) for f in fits if all(s < similarity for s, _ in f))  # only their words can save them
        words = weak[may_lose] if len(weak) > may_lose else 1.0
        silent = [(s, w) for s, w in tops if s < similarity and w < words]
        if len(silent) > best[2]:
            words = round((max(w for _, w in silent) + words) / 2, 3)  # not at the very edge
            best = (similarity, words, len(silent), _lost(right, similarity, words))
    return best


def report(questions: list[dict]) -> str:
    result, nothing = summary(questions), [q for q in questions if not q["expected"]]
    known = [q for q in questions if q["expected"]]
    lines = [f"{result['of']} questions with an answer, {len(nothing)} without", "", f"{'':10}{'first':>8}{'first 5':>9}{'first 20':>10}{'ms':>6}"]
    lines += [f"{how:10}{r['first']:>8}{r['first 5']:>9}{r['first 20']:>10}{r['ms']:>6}" for how, r in ((how, result[how]) for how in HOWS)]
    lines += ["", f"Among the first 5 only with the meaning: {result['only both']}, only by the words: {result['only words']}. By chance: {chance(result['only both'], result['only words']):.1%}"]
    if known and nothing:
        similarity, words, silent, lost = limits(known, nothing)
        lines += ["", "When nothing is known", f"  KNOWLEDGE_MIN_SIMILARITY={similarity} KNOWLEDGE_MIN_WORDS={words}: silent {silent} of {len(nothing)}, right answers lost {lost}"]
        halves = [(known[::2], nothing[::2], known[1::2], nothing[1::2]), (known[1::2], nothing[1::2], known[::2], nothing[::2])]
        tried = [(limits(a, b)[:2], c, d) for a, b, c, d in halves]  # limits always look good on the questions they were made from
        lines += [f"  Made with one half and tried on the other: silent {sum(_silent(d, *l) for l, _, d in tried)} of {len(nothing)}, lost {sum(_lost(c, *l) for l, c, _ in tried)}"]
    if missed(questions):
        lines += ["", "Not found among 20:"] + [f"  line {q['line']}: {' '.join(q['question'].split())[:110]}" for q in missed(questions)]
    return "\n".join(lines)


def candidates(client: Client, questions: list[dict]) -> str:
    """For the people who decide which entries would help. In the order of their ids, so no search has an advantage."""
    parts = ["# Which entries would help?\n\nCopy the names of the ones that would help into `expected`. None would: leave it empty, and say whether the answer is written down somewhere at all.\n"]
    for q in questions:
        found = {e["id"]: e for how in HOWS for e in _search(client, q, how, 10)[0]}
        parts.append(f"## Line {q['line']}\n\n> {' '.join(q['question'].split())}\n\n" + "\n".join(f"- [ ] `{e['about']}` {e['text']}" for _, e in sorted(found.items())) + "\n")
    return "\n".join(parts)


def main() -> int:
    parser = argparse.ArgumentParser(prog="python -m knowledge.measure", description=__doc__)
    parser.add_argument("file", help='one question for each line: {"question": "...", "expected": ["ticket:PAY-12"]}. An empty list: nobody has written that down')
    parser.add_argument("--candidates", metavar="FILE", help="do not measure, write down which entries people should look at")
    args = parser.parse_args()
    try:
        questions, client = read(Path(args.file).read_text("utf-8-sig"), not args.candidates), Client.from_environment()
        if many := client.call("GET", "/health")[1].get("waiting"):
            raise Stopped(f"{many} entries are not ready for the search by meaning yet, the numbers would be wrong. Try it again in a few minutes. If the number stays the same, look at the log of the service")
        if args.candidates:
            Path(args.candidates).write_text(candidates(client, questions), "utf-8")
            print(f"{len(questions)} questions in {args.candidates}")
            return 0
        for q in questions:
            q["expected"] = _ids(client, q)
        for q in questions:
            got = {how: _search(client, q, how, 20 if q["expected"] else 50) for how in HOWS}
            q["found"], q["ms"] = {how: entries for how, (entries, _) in got.items()}, {how: ms for how, (_, ms) in got.items()}
        print(report(questions))
        return 0
    except (Stopped, ValueError, OSError) as e:
        print(f"Stopped: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
