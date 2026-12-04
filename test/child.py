"""The bound on a test's child process."""

# Generous, so a hung child fails its test rather than stalling a worker; not a
# measure of how long anything should take.
WAIT_S = 300
