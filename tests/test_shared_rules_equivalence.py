"""
Differential tests: the fast shared_rules must match the frozen per-character reference.
"""

import json
import random
import unicodedata
from collections.abc import Callable
from pathlib import Path
from typing import Any

from app.utils import shared_rules as fast
from tests import reference_shared_rules as ref

VECTORS = Path(__file__).parent / "vectors"
CONTEXTS = ("{}", "x{}y", "م{}م", "क{}ष", "一{}一")

CHECKS: list[tuple[str, Callable[[Any], Any], Callable[[Any], Any]]] = [
    ("validate_text", fast.validate_text, ref.validate_text),
    ("validate_name_chars", fast.validate_name_chars, ref.validate_name_chars),
    ("validate_sponsor_name", fast.validate_sponsor_name, ref.validate_sponsor_name),
    ("clean", fast.clean, ref.clean),
    ("canonical_hash", fast.canonical_hash, ref.canonical_hash),
]


def compare(text: Any, names: tuple[str, ...] | None = None) -> int:
    count = 0
    for name, new, old in CHECKS:
        if names is not None and name not in names:
            continue
        if name in ("clean", "canonical_hash") and not isinstance(text, str):
            continue
        assert new(text) == old(text), (name, text)
        count += 1
    return count


def test_module_matches_reference_version() -> None:
    assert fast.SHARED_RULES_VERSION == ref.SHARED_RULES_VERSION


def test_every_vector_input() -> None:
    total = 0
    for path in VECTORS.glob("*.json"):
        for case in json.loads(path.read_text(encoding="ascii"))["cases"]:
            if "input" in case:
                total += compare(case["input"])
    assert total > 500


def test_every_code_point_alone_and_in_context() -> None:
    total = 0
    for cp in range(0x110000):
        ch = chr(cp)
        # Unassigned and private-use points share one verdict, so they are sampled.
        if unicodedata.category(ch) in ("Cn", "Co") and cp % 61:
            continue
        total += compare(ch, ("validate_text", "validate_name_chars", "clean"))
        for context in CONTEXTS:
            total += compare(context.format(ch), ("validate_text", "clean"))
    assert total > 150_000


POOLS = {
    "ascii": "abcdefghijklmnopqrstuvwxyz ABCDEFGH0123456789 .,!?'-+&/()%",
    "latin": "éèçüöåłšžß ",
    "cyrillic": "примерКо ",
    "arabic": "میخواهلع ٣",
    "cjk": "本期节目赞助。　カタカナ的",
    "thai": "รายการนี้่้",
    "indic": "क्षराजनीति ",
    "marks": "ً่̣́̀̂̃̄̇",
    "joiners": "‌‍",
    "space": " \t\n\r 　",
    "bad_controls": "\x00\x07\x1b\x7f\x85\x9f\x0b\x0c",
    "bad_invisible": "​‎‏‮⁠⁦﻿­͏⠀ㅤ️\U000e0041",
    "bad_other": "<>  ͸￾\ud800\U0001f600©—@#",
}
BENIGN = ("ascii", "latin", "cyrillic", "arabic", "cjk", "thai", "indic", "marks", "space")
HOSTILE = ("joiners", "bad_controls", "bad_invisible", "bad_other")
FUZZ_STRINGS = 20_000


def fuzz_string(rnd: random.Random) -> str:
    roll = rnd.random()
    pools = rnd.sample(BENIGN, rnd.randint(1, 3))
    if roll < 0.35:
        pools += ["joiners"]
    elif roll < 0.6:
        pools += rnd.sample(HOSTILE, rnd.randint(1, 2))
    alphabet = "".join(POOLS[p] for p in pools)
    length = int(400 * rnd.random() ** 2)
    if rnd.random() < 0.05:
        return "".join(chr(rnd.randrange(0x110000)) for _ in range(length // 4))
    return "".join(rnd.choice(alphabet) for _ in range(length))


def test_seeded_fuzz() -> None:
    rnd = random.Random(20260101)
    total = passing = 0
    for n in range(FUZZ_STRINGS):
        text = fuzz_string(rnd)
        names = None if n % 4 == 0 else ("validate_text", "validate_name_chars")
        total += compare(text, names)
        passing += fast.validate_text(text) is None
    assert total > 50_000
    # The generator must exercise both the passing and the refusing path.
    assert 2_000 < passing < FUZZ_STRINGS - 2_000
