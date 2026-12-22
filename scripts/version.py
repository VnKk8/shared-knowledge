"""Sets the version everywhere it is written. Usage: python3 scripts/version.py <patch|minor|major|1.2.3>"""
import datetime
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
PLACES = [  # file, what stands around the version, how often
    ("service/pyproject.toml", r'(?m)^(version = ")@(")$', 1),
    ("infrastructure/.env.example", r"(?m)^(KNOWLEDGE_VERSION=)@()$", 1),
    ("INSTALL.md", r"(KNOWLEDGE_VERSION=)@()(?![\d.])", 1),
]

wanted = sys.argv[1] if len(sys.argv) == 2 else ""
old = re.search(r'(?m)^version = "(\d+\.\d+\.\d+)"$', (ROOT / PLACES[0][0]).read_text("utf-8")).group(1)
major, minor, patch = map(int, old.split("."))
new = {"major": f"{major + 1}.0.0", "minor": f"{major}.{minor + 1}.0", "patch": f"{major}.{minor}.{patch + 1}"}.get(wanted, wanted.removeprefix("v"))
if not re.fullmatch(r"\d+\.\d+\.\d+", new):
    sys.exit(f'Not a version: "{wanted}". Use patch, minor, major or a version such as 1.2.3.')

changed = {}
for name, pattern, times in PLACES:
    text, found = re.subn(pattern.replace("@", re.escape(old)), rf"\g<1>{new}\g<2>", (ROOT / name).read_text("utf-8"))
    if found != times:  # so that no file is forgotten when it is written differently one day
        sys.exit(f"{name}: expected {times} places for the version, found {found}")
    changed[name] = text
log = (ROOT / "CHANGELOG.md").read_text("utf-8")
today = datetime.datetime.now(datetime.timezone.utc).date()
if not re.search(r"(?m)^## Unreleased\n\s*(?!## )\S", log):
    sys.exit("CHANGELOG.md: nothing stands under Unreleased. Write down what is new for the people who use it.")
changed["CHANGELOG.md"] = log.replace("## Unreleased\n", f"## Unreleased\n\n## {new} ({today})\n", 1)
for name, text in changed.items():
    (ROOT / name).write_text(text, "utf-8", newline="\n")
print(new)
