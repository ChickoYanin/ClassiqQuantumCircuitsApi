"""The error for executions that broke down, and may work the next time."""


class ExecutionCrash(Exception):
    """`trace` shows where it happened, without the error's text, which may quote the circuit."""

    def __init__(self, reason: str, trace: str | None = None) -> None:
        super().__init__(reason, trace)
        self.reason = reason
        self.trace = trace
