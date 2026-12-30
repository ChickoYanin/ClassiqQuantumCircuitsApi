"""The database tables."""

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    Column,
    DateTime,
    ForeignKey,
    Identity,
    Index,
    Integer,
    MetaData,
    Table,
    Text,
    Uuid,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB

from quantum_tasks.database.task_status import TaskStatus

metadata = MetaData(
    naming_convention={
        "pk": "pk_%(table_name)s",
        "fk": "fk_%(table_name)s_%(column_0_name)s",
        "ck": "ck_%(table_name)s_%(constraint_name)s",
    }
)

# The checks keep each status consistent with its data, so a bug or a manual
# edit cannot leave, for example, a completed task without a result.
tasks = Table(
    "tasks",
    metadata,
    Column("id", Uuid, primary_key=True, server_default=func.gen_random_uuid()),
    Column("qc", Text, nullable=False),
    Column("status", Text, nullable=False, server_default=TaskStatus.PENDING.value),
    Column("result", JSONB(none_as_null=True)),
    Column("error", Text),
    Column("attempts", Integer, nullable=False, server_default=text("0")),
    # When the task was last put in the outbox.
    Column("queued_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
    Column("lease_token", Uuid),
    Column("lease_expires_at", DateTime(timezone=True)),
    Column("created_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
    Column("started_at", DateTime(timezone=True)),
    Column("finished_at", DateTime(timezone=True)),
    CheckConstraint("status IN ('pending', 'running', 'completed', 'failed')", name="status"),
    CheckConstraint("attempts >= 0", name="attempts"),
    CheckConstraint("(status = 'completed') = (result IS NOT NULL)", name="result"),
    CheckConstraint("(status = 'failed') = (error IS NOT NULL)", name="error"),
    CheckConstraint(
        "(status = 'running') = (lease_token IS NOT NULL)"
        " AND (status = 'running') = (lease_expires_at IS NOT NULL)",
        name="lease",
    ),
    CheckConstraint(
        "(status IN ('completed', 'failed')) = (finished_at IS NOT NULL)", name="finished_at"
    ),
)

# For the relay's sweep. Finished tasks are in neither index, so it stays fast
# as history grows.
Index("ix_tasks_pending", tasks.c.queued_at, postgresql_where=text("status = 'pending'"))
Index("ix_tasks_running", tasks.c.lease_expires_at, postgresql_where=text("status = 'running'"))

# Messages waiting to be sent to RabbitMQ. A row is written in the same
# transaction that makes its task pending, and deleted once RabbitMQ has
# confirmed the message.
outbox = Table(
    "outbox",
    metadata,
    Column("id", BigInteger, Identity(always=True), primary_key=True),
    Column("task_id", Uuid, ForeignKey(tasks.c.id, ondelete="CASCADE"), nullable=False),
    # Later than now for a delayed retry.
    Column("available_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
)

Index("ix_outbox_available_at", outbox.c.available_at)
Index("ix_outbox_task_id", outbox.c.task_id)
