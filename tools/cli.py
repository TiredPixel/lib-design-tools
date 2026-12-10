"""What the tools' command lines share."""

import argparse


class UsageFormatter(argparse.HelpFormatter):
    """Argparse's help formatter, with the synopsis opening ``Usage: ``."""

    def add_usage(self, usage, actions, groups, prefix=None):
        super().add_usage(
            usage, actions, groups, "Usage: " if prefix is None else prefix
        )
