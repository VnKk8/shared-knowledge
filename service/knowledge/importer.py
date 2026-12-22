"""Brings in what is written down already: solved failures and closed bugs. Can be run again: what is there already stays, what was changed meanwhile comes in as a second entry."""
import argparse
import csv
import json
import re
import sys
from collections.abc import Iterable
from pathlib import Path

from .client import Client, Stopped
from .redact import redact

COLUMNS = ("Issue key", "Summary", "Description", "Resolution")  # nothing else is read, so no names of people


def _short(text: str | None, most: int) -> str:
    """One line, cut at the end of a word. Without passwords already here: a cookie goes to the end of its line, and afterwards there is only one."""
    text = " ".join(redact(text or "").split())
    return text if len(text) <= most else text[:most - 1].rsplit(" ", 1)[0] + " …"


def _sentence(text: str) -> str:
    return text if text.endswith((".", "!", "?")) else text + "."


def read_catalog(text: str, source: str) -> tuple[list[dict], list[str]]:
    """The entries, and the ids of those that have no cause or no symptom."""
    entries, skipped = [], []
    for block in re.split(r"^(?=### )", text.replace("\r\n", "\n"), flags=re.MULTILINE):
        head = re.match(r"### (FC-\w+)\s*\|\s*(?:[^—–\n]*?\s[—–-]\s)?(.+)", block)
        if not head:
            continue
        parts = {name: value.strip() for name, value in re.findall(r"\*\*([^*\n]+?):\*\*(.*?)(?=^\*\*[^*\n]+?:\*\*|\Z)", block, flags=re.MULTILINE | re.DOTALL)}
        symptom, cause, repair = (parts.get(name) for name in ("Symptom", "Actual root cause", "Fix applied"))
        if not symptom or not cause:
            skipped.append(head[1])
            continue
        said = [_short(head[2], 140), "Symptom: " + _short(symptom, 300), "Cause: " + _short(cause, 250)] + (["Repair: " + _short(repair, 180)] if repair else [])
        entries.append({"kind": "solved", "about": f"failure:{source}/{head[1]}", "text": " ".join(_sentence(s) for s in said),
                        "proof": {"proof": "document", "link": f"{source}/{head[1]}"}})
    return entries, skipped


def read_bugs(rows: Iterable[dict]) -> tuple[list[dict], list[str]]:
    """The entries, and the keys of those without a summary."""
    entries, skipped = [], []
    for row in rows:
        missing = [name for name in COLUMNS if name not in row]
        if missing:
            raise ValueError(f"the file has no column {', '.join(missing)}")
        key, summary, description, resolution = ((row[name] or "").strip() for name in COLUMNS)
        if not key or not summary:
            skipped.append(key or "a row without a key")
            continue
        text = f"Closed bug{f' ({_short(resolution, 40)})' if resolution else ''}: {_sentence(_short(summary, 220))} {_short(description, 600)}".strip()
        entries.append({"kind": "bug", "about": f"ticket:{key}", "text": text, "proof": {"proof": "ticket", "link": key}})
    return entries, skipped


def duplicates(rows: Iterable[dict]) -> tuple[list[dict], list[dict]]:
    """Bugs that somebody closed as a duplicate are questions with a known answer. Gives back the questions, and the rows that are none."""
    rows = list(rows)
    is_copy = lambda row: "duplicate" in (row.get("Resolution") or "").lower()
    originals = {row["Issue key"] for row in rows if not is_copy(row)}
    questions, rest = [], []
    for row in rows:
        links = {value for name, value in row.items() if name and "(Duplicate)" in name and value in originals}
        if is_copy(row) and links and row["Summary"]:
            question = f"{_sentence(_short(row['Summary'], 220))} {_short(row['Description'], 600)}".strip()
            question = re.sub(rf"\b(?:{'|'.join(map(re.escape, links))})\b", "", question)  # "same as PAY-9" would be no question any more
            questions.append({"question": " ".join(question.split()), "expected": [f"ticket:{key}" for key in sorted(links)]})
        else:
            rest.append(row)
    return questions, rest


def _table(text: str) -> list[dict]:
    csv.field_size_limit(2**31 - 1)
    first = text.split("\n", 1)[0]
    lines = csv.reader(text.splitlines(keepends=True), delimiter=";" if first.count(";") > first.count(",") else ",")
    names: list[str] = []
    for name in next(lines, []):  # Jira repeats a column that has more than one value
        names.append(name if name not in names else f"{name} {len(names)}")
    return [dict(zip(names, line)) for line in lines if line]


def _read(args) -> tuple[list[dict], list[str]]:
    text = Path(args.file).read_text("utf-8-sig")
    if args.what == "catalog":
        return read_catalog(text, args.source)
    rows = _table(text)
    if args.questions:
        questions, rows = duplicates(rows)
        Path(args.questions).write_text("".join(json.dumps(q, ensure_ascii=False) + "\n" for q in questions), "utf-8")
        print(f"{len(questions)} question{'' if len(questions) == 1 else 's'} from duplicates in {args.questions}, these bugs are not imported")
    return read_bugs(rows)


def main() -> int:
    parser = argparse.ArgumentParser(prog="python -m knowledge.importer", description=__doc__)
    what = parser.add_subparsers(dest="what", required=True)
    catalog, bugs = what.add_parser("catalog", help="a failure-catalog.md"), what.add_parser("bugs", help="a CSV export of closed bugs from Jira")
    catalog.add_argument("--source", required=True, help="the name of the repository it is from")
    bugs.add_argument("--questions", metavar="FILE", help="write bugs that are closed as a duplicate into this file, as questions for the measurement, instead of importing them")
    for one in (catalog, bugs):
        one.add_argument("file")
        one.add_argument("--dry-run", action="store_true", help="only count")
    args = parser.parse_args()
    try:
        entries, skipped = _read(args)
        for name in skipped:
            print(f"skipped {name}: something is missing")
        if args.dry_run:
            print(f"would save {len(entries)}, skipped {len(skipped)}")
            return 0
        client, saved, known, refused = Client.from_environment(), 0, 0, 0
        for entry in entries:
            status, answer = client.call("POST", "/v1/entries", entry)
            saved, known, refused = saved + (status == 201), known + (status == 200), refused + (status >= 400)
            if status >= 400:
                print(f"refused {entry['about'][:80]}: {answer.get('error')}")
    except (Stopped, ValueError, OSError) as e:
        print(f"Stopped: {e}. What was saved stays, run it again when this is repaired", file=sys.stderr)
        return 1
    print(f"saved {saved}, known {known}, skipped {len(skipped)}, refused {refused}")
    return 1 if refused else 0


if __name__ == "__main__":
    sys.exit(main())
