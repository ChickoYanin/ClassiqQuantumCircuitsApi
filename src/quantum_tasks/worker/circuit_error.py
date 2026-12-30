"""The error for circuits that can never run, however often they are tried."""


class CircuitError(Exception):
    """`summary` is safe to log. `detail` may quote the circuit, so only the client sees it."""

    def __init__(self, summary: str, detail: str | None = None) -> None:
        super().__init__(summary, detail)
        self.summary = summary
        self.detail = detail

    @property
    def client_message(self) -> str:
        return f"{self.summary}: {self.detail}" if self.detail else f"{self.summary}."
