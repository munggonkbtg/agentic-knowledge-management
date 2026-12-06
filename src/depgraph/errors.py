"""Errors that stop a command. Library code raises them; only `cli.main` turns them into a message and an exit code.

They are ordinary exceptions (not SystemExit), so code that calls a stage from Python can catch them, and the CLI
handles every one of them in one place. `str(error)` is the message shown to the user; `exit_code` is the process
exit code (README, "Exit codes").
"""

from __future__ import annotations


class DepgraphError(Exception):
    """A command cannot go on because an input is missing or wrong (e.g. an earlier stage has not run).

    Exit code 2, like a setup problem (decision 60; it was 1 before), unless a subclass says otherwise."""

    exit_code: int = 2


class SetupError(DepgraphError):
    """Setup problem: dataset folder or holdout, stale corpus, config, missing `.env` keys, unreachable Neo4j."""

    exit_code = 2


class StopRuleError(DepgraphError):
    """A plan stop rule fired: 3 = parse failures / missing evidence in the first calls, 4 = post-G4 checkpoint."""

    def __init__(self, message: str, exit_code: int = 3):
        super().__init__(message)
        self.exit_code = exit_code


class LLMError(RuntimeError):
    """An LLM call that failed for good (after retries, on HTTP 4xx, or with an unusable response).

    Not a DepgraphError: the CLI prints it as "LLM error: ..." and exits with 2."""


class CheckFailed(DepgraphError):
    """A check after the work failed: G1's graph checks, G5's read-back checks against Neo4j."""

    exit_code = 3
