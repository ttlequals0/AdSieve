"""scripts/redaction.py hides account, database and host identifiers before a log line is printed."""

from tests.script_loader import load_script

red = load_script("redaction")

ACCOUNT = "0123456789abcdef0123456789abcdef"
DATABASE = "aaaaaaaa-1111-4222-8333-bbbbbbbbbbbb"
VERSION = "11111111-aaaa-bbbb-cccc-222222222222"
ENV = {"CLOUDFLARE_ACCOUNT_ID": "acct-not-hex-1234", "CLOUDFLARE_API_TOKEN": "tok_secret_value"}


def test_hex_ids_uuids_and_workers_dev_hosts_are_masked() -> None:
    text = f"account {ACCOUNT} db {DATABASE} at adsieve.someone.workers.dev"
    out = red.scrub(text, env={})
    assert out == f"account {red.MASK} db {red.MASK} at {red.MASK}"


def test_the_kept_version_id_survives_and_other_uuids_do_not() -> None:
    out = red.scrub(f"{VERSION} then {DATABASE}", keep=(VERSION,), env={})
    assert out == f"{VERSION} then {red.MASK}"
    assert red.scrub(VERSION.upper(), keep=(VERSION,), env={}) == VERSION.upper()


def test_cloudflare_environment_values_are_masked_wherever_they_appear() -> None:
    env = {**ENV, "PATH": "/usr/bin", "CLOUDFLARE_EMPTY": ""}
    out = red.scrub("acct-not-hex-1234/x and tok_secret_value, /usr/bin", env=env)
    assert out == f"{red.MASK}/x and {red.MASK}, /usr/bin"


def test_the_database_id_variable_is_masked_and_short_values_are_left_alone() -> None:
    env = {"D1_DATABASE_ID": "not-a-uuid-db", "CLOUDFLARE_X": "ab"}
    assert red.scrub("not-a-uuid-db ab", env=env) == f"{red.MASK} ab"


def test_ordinary_text_and_the_public_health_url_are_untouched() -> None:
    text = "status is 'degraded' at https://adsieve.example.com/health, code 10000"
    assert red.scrub(text, env={}) == text


def test_the_process_environment_is_used_by_default(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setenv("CLOUDFLARE_ACCOUNT_ID", "acct-from-process-env")
    assert red.scrub("id acct-from-process-env") == f"id {red.MASK}"


def test_a_hex_id_glued_to_a_word_character_is_masked_but_longer_hex_runs_are_not() -> None:
    sha1 = "0123456789abcdef0123456789abcdef01234567"
    sha256 = "0123456789abcdef" * 4
    assert red.scrub(f"id_{ACCOUNT}_end x{ACCOUNT}y", env={}) == f"id_{red.MASK}_end x{red.MASK}y"
    assert red.scrub(f"sha {sha1} hash {sha256}", env={}) == f"sha {sha1} hash {sha256}"


def test_a_short_environment_value_cannot_blank_ordinary_words() -> None:
    env = {"CLOUDFLARE_FLAG": "true", "CLOUDFLARE_SEVEN": "abcdefg", "CLOUDFLARE_EIGHT": "abcdefgh"}
    assert red.scrub("true story abcdefg abcdefgh", env=env) == f"true story abcdefg {red.MASK}"


def test_the_host_of_the_public_health_url_is_masked_in_error_text() -> None:
    env = {"ADSIEVE_URL": "https://pattern-host.example.com/"}
    text = (
        "URLError: <urlopen error pattern-host.example.com refused> for https://other.example.org"
    )
    assert red.scrub(text, env=env) == (
        f"URLError: <urlopen error {red.MASK} refused> for https://other.example.org"
    )
    assert red.scrub("nothing here", env={"ADSIEVE_URL": "not a url"}) == "nothing here"


def test_literals_are_masked_whatever_their_length() -> None:
    assert (
        red.scrub("keep ab and abc", env={}, literals=("ab", ""))
        == f"keep {red.MASK} and {red.MASK}c"
    )
