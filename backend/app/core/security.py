"""
Identity and admin authentication. See docs/design.md, "Decision: identity".

The private instance ID is 32 random bytes, hex encoded. The server keeps only
its SHA-256 as the public submitter ID. An IP address is reduced (IPv6 to its
/48) and hashed with HMAC-SHA256 under a server secret. None of these
functions logs, and no exception message carries a raw ID or address.
"""

import hashlib
import hmac
import ipaddress
import re

from pydantic import SecretStr

_INSTANCE_ID_RE = re.compile(r"[0-9a-f]{64}")
MIN_SECRET_CHARS = 32
IPV6_NETWORK_BITS = 48  # one network: the /48 an ISP typically hands a site


class SecurityError(Exception):
    """Raised without the offending value in the message."""


def _secret(value: SecretStr | None, name: str) -> bytes:
    raw = value.get_secret_value() if value is not None else ""
    if len(raw) < MIN_SECRET_CHARS:
        raise SecurityError(f"{name} is not configured")
    return raw.encode("utf-8")


def is_instance_id(value: str) -> bool:
    return _INSTANCE_ID_RE.fullmatch(value) is not None


def public_id(instance_id: str) -> str:
    """SHA-256 hex of the private instance ID string, the stored submitter ID."""
    if not is_instance_id(instance_id):
        raise SecurityError("instance ID is malformed")
    # open: hashes the 64-character hex string, as MinusPod's hash_prefix hashes its input,
    # not the 32 raw bytes.
    return hashlib.sha256(instance_id.encode("ascii")).hexdigest()


def reduce_ip(ip: str) -> str:
    """The address to hash: IPv4 as is, IPv4-mapped IPv6 as IPv4, other IPv6 as its /48 network."""
    try:
        address = ipaddress.ip_address(ip.strip())
    except ValueError:
        raise SecurityError("client address is not an IP address") from None
    if isinstance(address, ipaddress.IPv6Address):
        if address.ipv4_mapped is not None:
            return str(address.ipv4_mapped)
        return str(
            ipaddress.IPv6Network((address, IPV6_NETWORK_BITS), strict=False).network_address
        )
    return str(address)


def ip_hash(ip: str, secret: SecretStr | None) -> str:
    """HMAC-SHA256 hex of the reduced address under the server secret."""
    key = _secret(secret, "IP hash secret")
    return hmac.new(key, reduce_ip(ip).encode("ascii"), hashlib.sha256).hexdigest()


def admin_token_ok(authorization: str | None, expected: SecretStr | None) -> bool:
    """True for `Authorization: Bearer <token>` matching the configured token, in constant time."""
    if not authorization or expected is None:
        return False
    configured = expected.get_secret_value()
    if len(configured) < MIN_SECRET_CHARS:
        return False
    scheme, _, token = authorization.partition(" ")
    if scheme.lower() != "bearer" or not token:
        return False
    # Hash both sides so the comparison length does not depend on the input.
    return hmac.compare_digest(
        hashlib.sha256(token.strip().encode("utf-8")).digest(),
        hashlib.sha256(configured.encode("utf-8")).digest(),
    )


def client_ip(headers: dict[str, str]) -> str | None:
    """The address Cloudflare saw, from CF-Connecting-IP (header names compared in lowercase)."""
    for name, value in headers.items():
        if name.lower() == "cf-connecting-ip":
            return value
    return None
