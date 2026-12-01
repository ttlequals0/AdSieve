"""
Every regular expression that runs on submitted text, with the reason it is linear, and a
scaling check (1x, 2x, 4x) on the worst input for each. The factor is generous: this catches a
quadratic pattern (4x the input, 16x the time), not machine speed.

| Pattern | Where | Why it is safe |
|---|---|---|
| EMAIL scan (str.find + DOMAIN_RE.match) | services/pii.py | starts only at an at sign; the runs it reads lie between at signs, so they never overlap |
| PHONE_RE | services/pii.py | every quantifier is bounded (at most 4 digits, one separator) |
| re.sub non-digits | services/pii.py is_tollfree | a character class, one pass, on a match of at most 20 characters |
| _name_re | utils/shared_rules.py | an alternation of at most 11 escaped literals of at most 60 characters: linear in the text times a constant; ASCII input uses str.find instead |
| _WORD_RE, _LATIN_RE, _LOOKALIKE_RE | services/gates.py | a character-class scan, no nested quantifier |
| _UNSPACED_RE | utils/shared_rules.py | a one-character class |
| _MARKDOWN | services/notifications.py | a one-character class |
| _PARAM | services/strikes.py | runs on fixed SQL constants only |
| _INSTANCE_ID_RE | core/security.py | a fixed-length class, fullmatch |
| shared_rules _PLAIN*, _SUSPECT, _JOINER | utils/shared_rules.py | character classes, no nesting |
| shared_rules _TAG_RE | utils/shared_rules.py | `<[^<>]*>` stops at the next angle bracket, so runs between brackets never overlap |
| shared_rules _DATE_RE, _YEAR_RE | utils/shared_rules.py | bounded digit counts |
| shared_rules _WHITESPACE_RUN_RE | utils/shared_rules.py | one pass |
"""

import time
from collections.abc import Callable

from app.services import pii
from app.services.gates import mixes_scripts
from app.utils import shared_rules as rules
from app.utils.shared_rules import names_in_text


def best(fn: Callable[[], object]) -> float:
    times = []
    for _ in range(3):
        start = time.perf_counter()
        fn()
        times.append(time.perf_counter() - start)
    return min(times)


def assert_linear(make: Callable[[int], str], fn: Callable[[str], object], n: int = 1500) -> None:
    one, two, four = (best(lambda size=size: fn(make(size))) for size in (n, 2 * n, 4 * n))  # type: ignore[misc]
    assert two < one * 5 + 0.002 and four < one * 10 + 0.004, (one, two, four)


def test_email_scan_is_linear_on_dots_and_on_many_at_signs() -> None:
    assert_linear(lambda n: "a." * n + "@x", pii.has_pii)
    assert_linear(lambda n: "a@" * n, pii.has_pii)
    assert_linear(lambda n: "@" + "a." * n, pii.has_pii)
    assert_linear(lambda n: "a@" + "b-" * n + "@", pii.has_pii)


def test_phone_scan_is_linear() -> None:
    assert_linear(lambda n: "1-" * n, pii.has_pii)
    assert_linear(lambda n: "(123) " * n, pii.has_pii)


def test_sponsor_name_search_is_linear() -> None:
    names = ["a" * 59 + "b", "Acme", "a" * 30 + "c"]
    assert_linear(lambda n: "a" * n, lambda text: names_in_text(names, text))


def test_script_mix_check_is_linear() -> None:
    assert_linear(lambda n: "aа" * n, mixes_scripts)
    assert_linear(lambda n: "a " * n + "а", mixes_scripts)


def test_shared_rules_regexes_are_linear() -> None:
    assert_linear(lambda n: "<" * n, rules.clean)
    assert_linear(lambda n: "<a" * n, rules.clean)
    assert_linear(lambda n: "1/" * n, rules.canonicalize_for_dedupe)
    assert_linear(lambda n: " " * n + "x", rules.canonicalize_for_dedupe)
