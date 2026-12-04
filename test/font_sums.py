"""A fonts directory's SHA256SUMS, as sha256sum writes it."""

from __future__ import annotations

import hashlib


def sums(files: dict[str, bytes]) -> str:
    """The SHA256SUMS text of FILES, a name to its content each, sorted by name."""
    return "".join(
        f"{hashlib.sha256(files[name]).hexdigest()}  {name}\n" for name in sorted(files)
    )
