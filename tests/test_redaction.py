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
