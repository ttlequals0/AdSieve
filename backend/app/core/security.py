"""
Identity and admin authentication.

Hash a private instance ID to its public submitter ID, hash an IP address
with the server secret (IPv6 reduced to its /64 first), and check the admin
bearer token. See docs/design.md, "Decision: identity".

Not implemented yet.
"""
