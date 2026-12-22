import json
import time
from importlib import resources

import pytest

from knowledge.redact import redact

CASES = json.loads(resources.files("knowledge").joinpath("redact.json").read_text(encoding="utf-8"))["cases"]


@pytest.mark.parametrize("text, clean", CASES)
def test_cases(text, clean):
    assert redact(text) == clean


def test_our_own_key():
    assert redact("the key know_" + "aB3-_" * 8 + "xyz is refused") == "the key (token removed) is refused"


@pytest.mark.parametrize("piece", ["word ", "a", "password=", "1", "{\"a\": \"b\\", "x@y.", "cookie:x-", "<password>", "--password ", "-u a:", "Authorization: ", "pass=a", "Basic ", "at com.shop.Cart.add(Cart.java:12)\n"])
def test_a_long_text_is_fast(piece):
    start = time.perf_counter()
    redact((piece * 100_000)[:100_000])
    assert time.perf_counter() - start < 1
