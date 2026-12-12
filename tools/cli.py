"""What the tools' command lines share."""

import argparse
import datetime
import re

import yaml

DATE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")


class Sidecar(yaml.SafeLoader):
    """A loader reading each scalar but null as the text written, so 1.10 stays 1.10."""


for tag in ("bool", "int", "float", "binary", "timestamp"):
    Sidecar.add_constructor(f"tag:yaml.org,2002:{tag}", Sidecar.construct_scalar)
# Every tag with no constructor of its own, such as a plain = or !note.
Sidecar.add_constructor(None, Sidecar.construct_scalar)


class UsageFormatter(argparse.HelpFormatter):
    """Argparse's help formatter, with the synopsis opening ``Usage: ``."""

    def add_usage(self, usage, actions, groups, prefix=None):
        super().add_usage(
            usage, actions, groups, "Usage: " if prefix is None else prefix
        )


def escaped(text):
    """`text` with each character str.isprintable() refuses as its Python escape.

    A message may carry a name read from a file, such as a zip member's, holding the
    control sequences a terminal acts on or the marks that reorder the text around them.
    """
    return "".join(
        c if c.isprintable() else c.encode("unicode_escape").decode() for c in text
    )


def date(iso):
    """`2026-09-24` as that day, and "" as None.

    Any other form raises ValueError, even one datetime.date.fromisoformat takes.
    """
    if not iso:
        return None
    if not DATE.fullmatch(iso):
        raise ValueError(iso)
    return datetime.date.fromisoformat(iso)


def date_argument(value):
    """`value`, an argparse type taking "" or a YYYY-MM-DD date."""
    try:
        date(value)
    except ValueError:
        raise argparse.ArgumentTypeError(
            f"{value!r} is not a YYYY-MM-DD date"
        ) from None
    return value
