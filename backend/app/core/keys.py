"""API-key parsing and hashing (no settings import, so config.py can validate keys)."""
from __future__ import annotations

import hashlib

MIN_KEY_LENGTH = 24
# Text from the example files (.env.example). A key containing it was copied, not generated, and is public.
PLACEHOLDER_MARKERS = ("replace-with", "change-me", "changeme", "your-key")
GENERATE_HINT = 'python -c "import secrets; print(secrets.token_urlsafe(32))"'


def digest(key: str) -> bytes:
    return hashlib.sha256(key.encode("utf-8")).digest()


def parse_keys(raw: str | None) -> dict[str, bytes]:
    """label -> sha256(key). Raises ValueError for short keys or duplicate labels."""
    out: dict[str, bytes] = {}
    if not raw or not raw.strip():
        return out
    for i, item in enumerate((x.strip() for x in raw.split(",") if x.strip()), 1):
        label, sep, key = item.partition("=")
        if not sep:
            label, key = f"key-{i}", item
        label, key = label.strip(), key.strip()
        if any(m in key.lower() for m in PLACEHOLDER_MARKERS):
            raise ValueError(f"API key '{label}' is still the example placeholder; generate one with: {GENERATE_HINT}")
        if len(key) < MIN_KEY_LENGTH:
            raise ValueError(f"API key '{label}' is shorter than {MIN_KEY_LENGTH} characters")
        if label in out:
            raise ValueError(f"duplicate API key label '{label}'")
        out[label] = digest(key)
    return out
