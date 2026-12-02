"""kcov's trace, passed on to a bash script a test runs, where it can be."""

from __future__ import annotations

# Set by kcov under bin/coverage. A bash given these traces into the descriptor
# BASH_XTRACEFD names, which subprocess closes in a child unless passed on: in pytest's
# own process it is open and passed on, so the script is measured, while pytest-xdist
# starts its workers without it, so there they are dropped, or the trace and bash's
# complaint about the descriptor would land in the stderr tested.
KCOV_TRACING = ("BASH_ENV", "BASH_XTRACEFD")


def traced(environment: dict[str, str]) -> tuple[dict[str, str], tuple[int, ...]]:
    """`environment` and the descriptors to pass on, kcov's trace kept where open."""
    if "BASH_XTRACEFD" in environment and "PYTEST_XDIST_WORKER" not in environment:
        return environment, (int(environment["BASH_XTRACEFD"]),)
    return {k: v for k, v in environment.items() if k not in KCOV_TRACING}, ()
