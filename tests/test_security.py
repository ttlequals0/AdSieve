"""
Identity hashing and admin token checks, with fixed inputs.
"""

import hashlib
import hmac
import logging
import traceback

import pytest
from pydantic import SecretStr

from app.core import security

RAW = "3f9c1e7ab25d40c6988e1f0b7d6a2c4455aa19e3b0d7c8f2614e9a3d5b70c8e1"
SECRET = SecretStr("example-ip-secret-of-at-least-32-characters")
TOKEN = SecretStr("example-admin-token-of-at-least-32-characters")


def test_public_id_is_sha256_of_the_id_string() -> None:
    assert security.public_id(RAW) == hashlib.sha256(RAW.encode()).hexdigest()


@pytest.mark.parametrize("bad", ["", "abc", RAW.upper(), RAW[:-1], RAW + "0", "g" * 64])
def test_malformed_instance_id_is_refused_without_echo(bad: str) -> None:
    with pytest.raises(security.SecurityError) as err:
        security.public_id(bad)
    assert not bad or bad not in str(err.value)


@pytest.mark.parametrize(
    ("ip", "reduced"),
    [
        ("203.0.113.9", "203.0.113.9"),
        ("::ffff:203.0.113.9", "203.0.113.9"),
        ("2001:db8:1:2:aaaa:bbbb:cccc:dddd", "2001:db8:1::"),
        ("2001:db8:1:2::1", "2001:db8:1::"),
        (" 2001:DB8:1:ffff::7 ", "2001:db8:1::"),
    ],
)
def test_reduce_ip(ip: str, reduced: str) -> None:
    assert security.reduce_ip(ip) == reduced


def test_ip_hash_is_hmac_of_the_reduced_address() -> None:
    expected = hmac.new(SECRET.get_secret_value().encode(), b"2001:db8:1::", hashlib.sha256)
    assert security.ip_hash("2001:db8:1:2::ffff", SECRET) == expected.hexdigest()
    # One network is a /48: every /64 inside it hashes alike, the next /48 differs.
    assert security.ip_hash("2001:db8:1:2::1", SECRET) == security.ip_hash(
        "2001:db8:1:9::2", SECRET
    )
    assert security.ip_hash("2001:db8:2:2::1", SECRET) != security.ip_hash(
        "2001:db8:1:2::1", SECRET
    )
    other = SecretStr("another-ip-secret-of-at-least-32-characters")
    assert security.ip_hash("203.0.113.9", other) != security.ip_hash("203.0.113.9", SECRET)


@pytest.mark.parametrize("secret", [None, SecretStr(""), SecretStr("change-me")])
def test_missing_or_short_secret_fails_closed(secret: SecretStr | None) -> None:
    with pytest.raises(security.SecurityError):
        security.ip_hash("203.0.113.9", secret)
    assert not security.admin_token_ok("Bearer change-me", secret)


def test_admin_token() -> None:
    good = f"Bearer {TOKEN.get_secret_value()}"
    assert security.admin_token_ok(good, TOKEN)
    assert security.admin_token_ok(good.replace("Bearer", "bearer"), TOKEN)
    for bad in (
        None,
        "",
        "Bearer",
        "Bearer wrong",
        good + "x",
        TOKEN.get_secret_value(),
        "Basic abc",
    ):
        assert not security.admin_token_ok(bad, TOKEN)


def test_client_ip_reads_the_cloudflare_header() -> None:
    assert security.client_ip({"cf-connecting-ip": "203.0.113.9"}) == "203.0.113.9"
    assert security.client_ip({"CF-Connecting-IP": "203.0.113.9"}) == "203.0.113.9"
    assert security.client_ip({"x-forwarded-for": "203.0.113.9"}) is None


def test_raw_values_never_reach_logs_or_exceptions(caplog: pytest.LogCaptureFixture) -> None:
    ip = "198.51.100.77"
    seen: list[str] = []
    with caplog.at_level(logging.DEBUG):
        for call in (
            lambda: security.public_id(RAW[:-1]),
            lambda: security.reduce_ip("not-" + ip),
            lambda: security.ip_hash(ip, None),
            lambda: security.ip_hash("2001:db8::bad::1", SECRET),
        ):
            try:
                call()
            except security.SecurityError as exc:
                seen.append("".join(traceback.format_exception(exc)) + repr(exc))
        security.ip_hash(ip, SECRET)
        security.public_id(RAW)
        security.admin_token_ok(f"Bearer {TOKEN.get_secret_value()}", TOKEN)
    text = "\n".join(seen) + caplog.text + repr(SECRET) + repr(TOKEN)
    for secret in (RAW[:-1], RAW, ip, SECRET.get_secret_value(), TOKEN.get_secret_value()):
        assert secret not in text
    assert len(seen) == 4
