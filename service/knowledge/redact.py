"""Takes out passwords, keys, tokens, card numbers and email addresses before anything is stored, sent or logged."""
import json
import re
import unicodedata
from importlib import resources

_shared = json.loads(resources.files("knowledge").joinpath("redact.json").read_text(encoding="utf-8"))
_rules = [(re.compile(r["pattern"], re.IGNORECASE if "i" in r["flags"] else 0), r["replace"].replace("$1", r"\1")) for r in _shared["rules"]]
_cards = re.compile(_shared["cards"]["pattern"])


def _is_card(number: str) -> bool:
    digits = [int(d) for d in reversed(number) if d.isdigit()]
    return sum(d if i % 2 == 0 else d * 2 - 9 if d > 4 else d * 2 for i, d in enumerate(digits)) % 10 == 0


def tidy(text: str) -> str:
    """One way to write letters like й, which have two. And no half characters: PostgreSQL refuses them."""
    return unicodedata.normalize("NFC", text.encode("utf-16-le", "surrogatepass").decode("utf-16-le", "replace"))


def redact(text: str) -> str:
    text = tidy(text)
    for pattern, replace in _rules:
        text = pattern.sub(replace, text)
    return _cards.sub(lambda m: _shared["cards"]["replace"] if _is_card(m[0]) else m[0], text)
