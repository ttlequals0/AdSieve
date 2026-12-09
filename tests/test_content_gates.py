"""
Gates on what the text says: variants must belong to the text, words must not mix scripts,
and personal data is found in linear time on normalised text.
"""

import time
from typing import Any

import pytest
from httpx import AsyncClient

from app.services import common_words, gates, pii, variants
from app.services.gates import mixes_scripts
from app.utils import shared_rules as rules
from tests.test_submit_route import TEXT, body, codes, post
from tests.write_helpers import INSTANCE_C, IP_C

JA = (
    "この番組は Acme の提供でお送りします。Acme ならオフィス用品の注文が簡単です。"
    "オンラインで注文して送料無料、初回は二割引。acme.example をご覧ください。"
    "お届けは最短で二日、法人のお客様にも対応しています。"
)


def ja(**changes: Any) -> dict[str, Any]:
    base = {"intro_variants": [], "outro_variants": [], **changes}
    return body(
        text_template=JA,
        source_language="ja",
        tier="show",
        show_guid="00000000-0000-4000-8000-0000000000aa",
        category="self_promo",
        **base,
    )


async def refused(client: AsyncClient, data: dict[str, Any]) -> list[dict[str, Any]]:
    response = await post(client, data, INSTANCE_C, IP_C)
    assert response.status_code == 422, response.text
    reasons: list[dict[str, Any]] = response.json()["reasons"]
    return reasons


async def dropped(client: AsyncClient, data: dict[str, Any]) -> list[tuple[str, int, str]]:
    """Post a pattern that must be accepted (created or duplicate), and return what it dropped."""
    response = await post(client, data, INSTANCE_C, IP_C)
    assert response.status_code in (200, 201), response.text
    return [(d["side"], d["index"], d["reason"]) for d in response.json()["dropped_variants"]]


async def test_the_reviewers_attack_variant_is_dropped(migrated_client: AsyncClient) -> None:
    got = await dropped(
        migrated_client,
        body(
            intro_variants=["thanks so much for listening to the show", ""],
        ),
    )
    assert got == [("intro", 0, "no_overlap"), ("intro", 1, "too_short")]


@pytest.mark.parametrize(
    ("field", "variant", "reason"),
    [
        ("intro_variants", "", "too_short"),
        ("intro_variants", " " * 30, "too_short"),
        ("outro_variants", "thanks so much for listening to the show", "no_overlap"),
        ("intro_variants", "!!!!!!!!!!!!!!!!!!!!!!", "no_words"),
    ],
)
async def test_variants_that_do_not_belong_are_dropped(
    migrated_client: AsyncClient, field: str, variant: str, reason: str
) -> None:
    side = field.split("_")[0]
    assert await dropped(migrated_client, body(**{field: [variant]})) == [(side, 0, reason)]


async def test_real_variants_are_accepted(migrated_client: AsyncClient) -> None:
    data = body(
        intro_variants=[
            TEXT[:60],  # equal to the opening
            "This episode is brought to you by Acme, makers of office supplies.",  # reworded
        ],
        outro_variants=[TEXT[-60:], "use code SHOW at checkout on acme.example slash show"],
    )
    response = await post(migrated_client, data, INSTANCE_C, IP_C)
    assert response.status_code == 201, response.text


async def test_cjk_variants_follow_the_same_rule(migrated_client: AsyncClient) -> None:
    good = ja(intro_variants=[JA[:28], "この番組は Acme の提供で、お送りいたします。"])
    assert await dropped(migrated_client, good) == []
    bad = ja(intro_variants=["ご視聴いただきありがとうございます、また来週お会いしましょう"])
    assert await dropped(migrated_client, bad) == [("intro", 0, "no_overlap")]


def test_the_rule_in_numbers() -> None:
    assert variants.MIN_VARIANT_CHARS == 20
    assert (variants.MIN_DISTINCT_WORDS, variants.MIN_DISTINCT_CHUNKS) == (3, 6)
    assert variants.MIN_OVERLAP_PERCENT == 30
    template = "alpha bravo charlie delta echo foxtrot golf hotel india juliet kilo lima mike"
    tokens = variants.similarity.tokens(template, "en")

    def check(variant: str) -> str | None:
        return variants.problem(variant, rules.canonicalize_for_dedupe(variant, "en"), tokens, "en")

    # Length: 19 characters refused, 20 accepted.
    assert check("alpha bravo charlie")  # 19
    assert check("alpha bravo charlie ") is not None  # trims to 19
    assert check("alpha bravo charlie d") is None  # 21
    # Overlap anywhere in the text, counted over distinct words: 3 of 8 passes, 2 of 8 does not.
    assert check("lima mike kilo victor whiskey yankee xray zulu") is None
    assert check("lima mike uniform victor whiskey yankee xray zulu") is not None
    # Repeats do not inflate it: one real word and padding.
    assert check("alpha alpha alpha alpha victor whiskey yankee") is not None
    # Position does not matter: the end offered as an opening is as related as the start.
    assert check("kilo lima mike victor whiskey") is None


@pytest.mark.parametrize(
    "text",
    [
        TEXT.replace("save", "sаve"),  # Cyrillic a
        TEXT.replace("online", "оnline"),  # Cyrillic o
        TEXT.replace("order", "οrder"),  # Greek omicron
    ],
)
async def test_a_word_mixing_latin_with_cyrillic_or_greek_is_refused(
    migrated_client: AsyncClient, text: str
) -> None:
    response = await post(migrated_client, body(text_template=text), INSTANCE_C, IP_C)
    assert response.status_code == 422 and "characters" in codes(response)


def test_legitimate_mixed_script_text_passes() -> None:
    assert not mixes_scripts(
        "Этот выпуск поддерживает Acme. Зайдите на acme.example и введите SHOW."
    )
    assert not mixes_scripts("Take 5µg of it and a 10 kΩ resistor, then Αθήνα.")
    assert mixes_scripts("sаve now")
    assert mixes_scripts("Αlpha beta")  # Greek capital alpha beside Latin letters


async def test_a_fullwidth_at_sign_is_caught(migrated_client: AsyncClient) -> None:
    text = TEXT + " Write to someone＠gmail.com today."
    assert codes(await post(migrated_client, body(text_template=text), INSTANCE_C, IP_C)) == ["pii"]


def test_pii_time_grows_linearly_with_the_input() -> None:
    def cost(n: int) -> float:
        text = "a." * n + "@x " * 3
        best = 1e9
        for _ in range(3):
            start = time.perf_counter()
            pii.has_pii(text)
            best = min(best, time.perf_counter() - start)
        return best

    base, double, quad = cost(1800), cost(3600), cost(7200)
    assert double < base * 4 and quad < base * 8, (base, double, quad)
    assert pii.has_pii("write to me@gmail.com") and not pii.has_pii("write to me@corp.example")
    assert pii.has_pii("x" * 5000 + " some.one@yahoo.com")


@pytest.mark.parametrize(
    ("number", "is_pii"),
    [
        ("0800 123 4567", False),
        ("0808 123 4567", False),
        ("1800 123 456", False),
        ("+800 123 456 7890", False),
        ("0207 123 4567", True),
        ("+44 207 123 4567", True),
        ("1300 123 456", True),
    ],
)
def test_toll_free_numbers_outside_north_america_are_allowed(number: str, is_pii: bool) -> None:
    assert pii.has_pii(f"Call {number} today.") is is_pii


GENERIC = "Welcome back to the show everyone, let's get into today's episode."
SHOW_INTRO = (
    "Welcome back to the weekly roundup where we talk about the news of the week with friends."
)


async def test_a_stopword_padded_variant_with_one_canonical_word_is_dropped(
    migrated_client: AsyncClient,
) -> None:
    padded = "and the of to it is in this Acme and Acme"
    got = await dropped(migrated_client, body(text_template=TEXT + " a", intro_variants=[padded]))
    assert got == [("intro", 0, "too_few_words")]


async def test_repeated_words_do_not_inflate_the_overlap(migrated_client: AsyncClient) -> None:
    got = await dropped(
        migrated_client,
        body(
            text_template=TEXT + " b",
            intro_variants=["welcome welcome welcome welcome welcome totally unrelated words"],
        ),
    )
    assert got == [("intro", 0, "no_overlap")]


async def test_a_show_tier_variant_needs_no_sponsor_and_is_dropped_by_the_same_checks(
    migrated_client: AsyncClient,
) -> None:
    show = {
        "tier": "show",
        "show_guid": "00000000-0000-4000-8000-0000000000bb",
        "category": "intro",
        "sponsor": None,
        "sponsor_aliases": [],
        "text_template": SHOW_INTRO,
        "outro_variants": [],
    }
    good = await post(
        migrated_client, body(**show, intro_variants=[SHOW_INTRO[:60]]), INSTANCE_C, IP_C
    )
    assert good.status_code == 201, good.text
    padded = body(
        **{**show, "text_template": SHOW_INTRO + " x"}, intro_variants=["and the of to week"]
    )
    assert await dropped(migrated_client, padded) == [("intro", 0, "too_short")]
    padded = body(
        **{**show, "text_template": SHOW_INTRO + " y"},
        intro_variants=["and the of to it is in this week"],
    )
    assert await dropped(migrated_client, padded) == [("intro", 0, "too_few_words")]


def test_the_distinct_token_minimums() -> None:
    assert (variants.MIN_DISTINCT_WORDS, variants.MIN_DISTINCT_CHUNKS) == (3, 6)


async def test_a_repeated_cjk_variant_has_too_few_distinct_chunks(
    migrated_client: AsyncClient,
) -> None:
    got = await dropped(migrated_client, ja(intro_variants=["Acme Acme Acme Acme Acme Acme Acme"]))
    assert got == [("intro", 0, "too_few_words")]


async def sponsor_reasons(client: AsyncClient, **change: Any) -> list[tuple[str, str]]:
    data = body(text_template=TEXT + " Names.", **change)
    return [(r["code"], r["field"]) for r in await refused(client, data)]


@pytest.mark.parametrize("name", ["Today", "Show", "The Show", "episode"])
async def test_a_common_word_cannot_be_the_sponsor(migrated_client: AsyncClient, name: str) -> None:
    text = TEXT.replace("Acme", name)
    data = body(text_template=text, sponsor=name, sponsor_aliases=[])
    assert [(r["code"], r["field"]) for r in await refused(migrated_client, data)] == [
        ("sponsor_name", "sponsor")
    ]


@pytest.mark.parametrize("alias", ["show", "the", "Episode", "the show", "today"])
async def test_a_common_word_cannot_be_an_alias(migrated_client: AsyncClient, alias: str) -> None:
    assert await sponsor_reasons(migrated_client, sponsor_aliases=[alias, "acme.example"]) == [
        ("sponsor_name", "sponsor_aliases")
    ]


async def test_product_names_and_domains_are_fine_aliases(migrated_client: AsyncClient) -> None:
    for alias in ("Acme Supplies", "ACME", "acme.example", "AcmeCo", "Foo Brand"):
        data = body(text_template=TEXT + f" {alias}.", sponsor_aliases=[alias])
        assert (await post(migrated_client, data, INSTANCE_C, IP_C)).status_code == 201, alias


async def test_a_known_alias_of_a_listed_sponsor_is_accepted(migrated_client: AsyncClient) -> None:
    text = "This episode is brought to you by One Password, the password manager. " + TEXT
    data = body(text_template=text, sponsor="1Password", sponsor_aliases=["One Password"])
    assert (await post(migrated_client, data, INSTANCE_C, IP_C)).status_code == 201


async def test_what_the_server_cannot_tell_apart_is_accepted(migrated_client: AsyncClient) -> None:
    """Generic speech that is part of the template is indistinguishable from the ad read."""
    sentence = "Thanks to Acme, welcome back to the show everyone, let's get into the episode."
    data = body(text_template=sentence + " " + TEXT, intro_variants=[sentence])
    assert (await post(migrated_client, data, INSTANCE_C, IP_C)).status_code == 201
    show = {
        "tier": "show",
        "show_guid": "00000000-0000-4000-8000-0000000000cc",
        "category": "intro",
        "sponsor": None,
        "sponsor_aliases": [],
        "text_template": GENERIC + " Grab a coffee and settle in.",
        "intro_variants": [GENERIC],
        "outro_variants": [],
    }
    assert (await post(migrated_client, body(**show), INSTANCE_C, IP_C)).status_code == 201


async def test_naming_the_sponsor_does_not_stand_in_for_overlap(
    migrated_client: AsyncClient,
) -> None:
    unrelated = "Thanks to Acme for listening every single week, folks."
    got = await dropped(migrated_client, body(intro_variants=[unrelated]))
    assert got == [("intro", 0, "no_overlap")]


@pytest.mark.parametrize(
    "alias",
    [
        "show.com",
        "the.io",
        "Podcast.fm",
        "today.co",
        "show.app",
        "show.de",
        "podcast.co.uk",
        "today.com.au",
        "the.show.dev",
        "SHOW.APP",
        "show.com",
    ],
)
async def test_a_common_word_behind_a_domain_suffix_is_refused(
    migrated_client: AsyncClient, alias: str
) -> None:
    assert await sponsor_reasons(migrated_client, sponsor_aliases=[alias]) == [
        ("sponsor_name", "sponsor_aliases")
    ]


@pytest.mark.parametrize("alias", ["acme.app", "Acme.app", "acme.co.uk", "acme.de", "the.acmecorp"])
def test_a_real_name_behind_a_domain_suffix_is_kept(alias: str) -> None:
    assert gates.alias_problem(alias, "Acme", "en") is None


def test_forms_strip_one_or_two_part_suffixes_but_not_a_non_ascii_one() -> None:
    assert common_words.forms("show.app") == ["show.app", "show"]
    assert common_words.forms("show.co.uk") == ["show.co.uk", "show"]
    assert common_words.forms("show.\u00e9\u00e9") == ["show.\u00e9\u00e9"]
    assert common_words.forms("show") == ["show"]
    assert common_words.forms("the.acmecorp") == ["the.acmecorp"]


@pytest.mark.parametrize("language", ["es", "de", "fr", "pt", "ja", "xx"])
@pytest.mark.parametrize("alias", ["the", "and", "show", "episode"])
async def test_a_declared_language_does_not_let_a_common_word_through(
    migrated_client: AsyncClient, language: str, alias: str
) -> None:
    reasons = await sponsor_reasons(
        migrated_client, source_language=language, sponsor_aliases=[alias]
    )
    assert ("sponsor_name", "sponsor_aliases") in reasons


@pytest.mark.parametrize(
    ("language", "alias"), [("es", "de la"), ("de", "und der"), ("fr", "le la")]
)
async def test_the_stopwords_of_the_declared_language_are_common_too(
    migrated_client: AsyncClient, language: str, alias: str
) -> None:
    reasons = await sponsor_reasons(
        migrated_client, source_language=language, sponsor_aliases=[alias]
    )
    assert ("sponsor_name", "sponsor_aliases") in reasons


async def test_an_alias_needs_a_minimum_length_and_a_real_word(
    migrated_client: AsyncClient,
) -> None:
    assert ("sponsor_name", "sponsor_aliases") in await sponsor_reasons(
        migrated_client, sponsor_aliases=["Ac"]
    )


async def test_a_phone_number_cannot_hide_in_the_sponsor(migrated_client: AsyncClient) -> None:
    got = await sponsor_reasons(migrated_client, sponsor="Call 555-123-4567", sponsor_aliases=[])
    assert ("pii", "sponsor") in got


async def test_a_phone_number_cannot_hide_in_an_alias(migrated_client: AsyncClient) -> None:
    got = await sponsor_reasons(migrated_client, sponsor_aliases=["Call 555-123-4567"])
    assert ("pii", "sponsor_aliases") in got


@pytest.mark.parametrize("name", ["Acme＠gmail.com", "ceo@gmail.com"])
async def test_an_email_cannot_hide_in_a_sponsor_or_alias(
    migrated_client: AsyncClient, name: str
) -> None:
    assert await sponsor_reasons(migrated_client, sponsor_aliases=[name])
    assert await sponsor_reasons(migrated_client, sponsor=name, sponsor_aliases=[])


@pytest.mark.parametrize(
    "name", ["Acme 360", "Studio 54", "7-Eleven", "Route 66 Diner", "Acme 24/7"]
)
async def test_sponsor_names_with_digits_still_pass(
    migrated_client: AsyncClient, name: str
) -> None:
    data = body(text_template=TEXT + f" {name}.", sponsor=name, sponsor_aliases=[])
    response = await post(migrated_client, data, INSTANCE_C, IP_C)
    assert response.status_code in (200, 201), response.text
