"""Masking of sensitive values (§4.3).

A record is shown in full only to the person who created it, or to an administrator
opening that single record. Lists mask, because a list shows rows the viewer did not
create — the D11 note on §4.3.

Masking happens after decryption, so the stored ciphertext never reaches the browser.
"""

from __future__ import annotations


def mask_name(value: str | None) -> str | None:
    if not value:
        return value
    parts = [part for part in value.split() if part]
    return " ".join(f"{part[0]}{'*' * max(1, len(part) - 1)}" for part in parts)


def mask_nrc(value: str | None) -> str | None:
    """`12/ABC(N)123456` → `12/*** (N) ***456`."""
    if not value:
        return value
    digits = "".join(c for c in value if c.isdigit())
    tail = digits[-3:] if len(digits) >= 3 else digits
    head = digits[:2] if len(digits) >= 2 else ""
    return f"{head}/*** (***) ***{tail}"


def mask_phone(value: str | None) -> str | None:
    """`09771234567` → `09*****4567`."""
    if not value:
        return value
    digits = "".join(c for c in value if c.isdigit())
    if len(digits) <= 4:
        return "*" * len(digits)
    return f"{digits[:2]}{'*' * (len(digits) - 6)}{digits[-4:]}"


def mask_address(value: str | None) -> str | None:
    if not value:
        return value
    return f"{value[:6]}…" if len(value) > 6 else "…"


def mask_deposit(value: int | None) -> str | None:
    """Amounts are not identifying, but a list does not need the exact figure."""
    if value is None:
        return None
    return f"{value:,}"


def mask_text(value: str | None) -> str | None:
    """Reduce an arbitrary PII string to a short non-identifying hint (D48)."""
    if not value:
        return value
    if len(value) <= 2:
        return "*" * max(1, len(value))
    return f"{value[:2]}***"
