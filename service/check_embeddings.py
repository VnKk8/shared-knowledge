"""Does the embedding model do what the shared knowledge needs? Python is enough, nothing has to be installed.

    EMBEDDING_URL      the address, ending in /v1 or /v1/embeddings
    EMBEDDING_MODEL    its name, "embedding" if not set
    EMBEDDING_API_KEY  the key, if it needs one

All sentences are made up. It ends with 0 if everything is fine, otherwise with 1.
"""
import json
import math
import os
import sys
import time
import urllib.error
import urllib.request

SIZE = 1024
LONG = "Плащането с карта беше отказано с код 51, а поръчката остана отворена. "  # needs more tokens for each character than English
ENOUGH = 8
# The same said in other words. Some are close to each other on purpose: vouchers, orders and refunds come twice.
PAIRS = [
    ("A voucher can be used only once.", "The second try with the same discount code is rejected."),
    ("Expired vouchers are refused at the checkout.", "When paying, a coupon that is out of date gives an error."),
    ("An order can be cancelled within 30 minutes.", "Customers have half an hour to call off what they bought."),
    ("Orders without an address answer with error 422.", "Buying fails when nobody says where to deliver it."),
    ("Refunds above 500 euro need a second check.", "A colleague has to approve it when somebody gets a lot of money back."),
    ("A refund is refused while the account is not verified.", "Without proof of identity nobody is paid back."),
    ("The login is locked after five wrong passwords.", "Too many failed sign-in attempts block the user."),
    ("The list of bookings loads only after a refresh.", "New reservations appear when the page is opened again."),
    ("Ваучерът не може да се използва два пъти.", "Кодът за отстъпка важи само веднъж."),
    ("Плащането се отказва, когато картата е изтекла.", "С невалидна карта не може да се купи нищо."),
]


def stop(sentence):
    print("NOT OK:", sentence)
    sys.exit(1)


def ask(url, model, key, texts):
    """The numbers of each text, and how many milliseconds it took."""
    body = json.dumps({"model": model, "input": texts, "encoding_format": "float"}).encode()  # exactly what Mem0 sends
    request = urllib.request.Request(url, body, {"Content-Type": "application/json", "Authorization": f"Bearer {key or 'none'}"})
    start = time.perf_counter()
    try:
        with urllib.request.urlopen(request, timeout=60) as answer:
            data = json.load(answer)["data"]
    except urllib.error.HTTPError as e:
        if e.code in (401, 403):
            stop(f"the model refused the key ({e.code}). Look at EMBEDDING_API_KEY.")
        said = e.read(300).decode(errors="replace")
        stop(f"the model answered {e.code}: {said.replace(key, '***') if key else said}")
    except (OSError, ValueError, KeyError) as e:
        stop(f"no usable answer from the address in EMBEDDING_URL ({type(e).__name__}: {e})")
    return [d["embedding"] for d in sorted(data, key=lambda d: d["index"])], (time.perf_counter() - start) * 1000


def similar(a, b):
    return sum(x * y for x, y in zip(a, b)) / (math.hypot(*a) * math.hypot(*b) or 1)


def main():
    url = os.environ.get("EMBEDDING_URL", "").rstrip("/")
    if not url:
        stop("EMBEDDING_URL is not set.")
    if not url.endswith("/embeddings"):
        url += "/embeddings"
    model, key = os.environ.get("EMBEDDING_MODEL") or "embedding", os.environ.get("EMBEDDING_API_KEY", "")

    first, ms = ask(url, model, key, [PAIRS[0][0]])
    if len(first[0]) != SIZE:
        stop(f"expected {SIZE}, got {len(first[0])} numbers for a text.")
    print(f"size {SIZE} ok")
    print(f"1 text: {ms:.0f} ms")
    print(f"32 texts: {ask(url, model, key, [f'{PAIRS[i % 10][0]} Number {i}.' for i in range(32)])[1]:.0f} ms")
    print(f"2000 characters: {ask(url, model, key, [(LONG * 50)[:2000]])[1]:.0f} ms")

    numbers, _ = ask(url, model, key, [a for a, _ in PAIRS] + [b for _, b in PAIRS])
    ones, others = numbers[:10], numbers[10:]
    found, missed = 0, []
    for i, one in enumerate(ones):
        near = max(range(10), key=lambda n: (similar(one, others[n]), n != i))  # as near as another one is not enough
        if near == i:
            found += 1
        else:
            missed.append(f'  "{PAIRS[i][0]}" was nearer to "{PAIRS[near][1]}"')
    print(f"same meaning found: {found} of 10")
    print(*missed, sep="\n", end="\n" if missed else "")
    if found < ENOUGH:
        stop(f"at least {ENOUGH} of 10 are needed. With this model the search by meaning would miss too much.")
    print("OK: this model can be used.")


if __name__ == "__main__":
    main()
