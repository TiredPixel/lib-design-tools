"""What the tools' command lines share."""

import argparse
import datetime
import re

DATE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")


class UsageFormatter(argparse.HelpFormatter):
    """Argparse's help formatter, with the synopsis opening ``Usage: ``."""

    def add_usage(self, usage, actions, groups, prefix=None):
        super().add_usage(
            usage, actions, groups, "Usage: " if prefix is None else prefix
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
