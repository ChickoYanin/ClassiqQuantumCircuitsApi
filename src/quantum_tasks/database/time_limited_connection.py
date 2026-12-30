"""A PostgreSQL connection that does not wait forever."""

from psycopg import Connection, OperationalError

QUERY_LIMIT_SECONDS = 10


class TimeLimitedConnection(Connection):
    """Gives up on a query after a while, even if the server has stopped answering.

    PostgreSQL's own `statement_timeout` would not help then, as the server enforces it.
    """

    def wait(self, gen, *args, **kwargs):
        kwargs["timeout"] = QUERY_LIMIT_SECONDS
        try:
            return super().wait(gen, *args, **kwargs)
        except OperationalError as error:
            # psycopg has no public name for this error.
            if type(error).__name__ != "_WaitTimeout":
                raise
            # An answer may still arrive, so the connection cannot be used again.
            self.close()
            raise OperationalError(
                f"PostgreSQL did not answer within {QUERY_LIMIT_SECONDS} seconds"
            ) from None
