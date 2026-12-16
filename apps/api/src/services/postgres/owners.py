"""Rows owned by a worker's database connection, without explicit locks.

A row names the backend of the owning connection by its pid and start time: a pid is reused, the pair is not.
The owner counts as alive while that backend runs, so ownership lapses when the connection ends, also when its worker crashes.
Concurrent claims are serializable transactions: of two that take the same row, one is retried.
"""

from datetime import datetime

from sqlalchemy import (
    ColumnElement,
    DateTime,
    Integer,
    ScalarSelect,
    Select,
    TableClause,
    column,
    func,
    select,
    table,
    tuple_,
    update,
)
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import InstrumentedAttribute
from sqlalchemy.sql.dml import ReturningInsert, ReturningUpdate

from db.models import WorkerLeadModel
from db.names import ActivityColumn, WorkerColumn, WorkerTask

ACTIVITY: TableClause = table(
    "pg_stat_activity",
    column(ActivityColumn.PID, Integer),
    column(ActivityColumn.BACKEND_START, DateTime(timezone=True)),
)


def get_own_start() -> ScalarSelect[datetime]:
    """The start time of the backend of the current connection."""
    return (
        select(ACTIVITY.c[ActivityColumn.BACKEND_START])
        .where(ACTIVITY.c[ActivityColumn.PID] == func.pg_backend_pid())
        .scalar_subquery()
    )


def is_own(
    pid: InstrumentedAttribute[int | None],
    started_at: InstrumentedAttribute[datetime | None],
) -> ColumnElement[bool]:
    """Whether the row is owned by the current connection."""
    return (pid == func.pg_backend_pid()) & (started_at == get_own_start())


def is_alive(
    pid: InstrumentedAttribute[int] | InstrumentedAttribute[int | None],
    started_at: InstrumentedAttribute[datetime]
    | InstrumentedAttribute[datetime | None],
) -> ColumnElement[bool]:
    """Whether the backend that owns the row still runs."""
    # a plain subquery: SQLAlchemy does not correlate a subquery with the conflicting row inside ON CONFLICT
    return tuple_(pid, started_at).in_(
        select(
            ACTIVITY.c[ActivityColumn.PID], ACTIVITY.c[ActivityColumn.BACKEND_START]
        ).where(ACTIVITY.c[ActivityColumn.BACKEND_START].is_not(None))
    )


def get_lead_takeover(task: WorkerTask) -> ReturningInsert[int, datetime]:
    """Makes the current connection lead ``task`` unless a running backend leads it. Returns the new leader's row.

    One statement, so two connections that try at once cannot both lead.
    """
    own_backend = {
        WorkerColumn.WORKER_PID: func.pg_backend_pid(),
        WorkerColumn.WORKER_STARTED_AT: get_own_start(),
    }
    return (
        insert(WorkerLeadModel)
        .values(task=task, **own_backend)
        .on_conflict_do_update(
            index_elements=[WorkerLeadModel.task],
            set_=own_backend,
            where=~is_alive(
                WorkerLeadModel.worker_pid, WorkerLeadModel.worker_started_at
            ),
        )
        .returning(WorkerLeadModel.worker_pid, WorkerLeadModel.worker_started_at)
    )


def get_lead_touch(
    task: WorkerTask, pid: int, started_at: datetime
) -> ReturningUpdate[str]:
    """Touches the lead row if the backend ``pid`` started at ``started_at`` still leads ``task`` and runs.

    The row stays locked until the transaction ends, so a takeover waits for it and then finds the old leader gone.
    """
    return (
        update(WorkerLeadModel)
        .where(
            WorkerLeadModel.task == task,
            WorkerLeadModel.worker_pid == pid,
            WorkerLeadModel.worker_started_at == started_at,
            is_alive(WorkerLeadModel.worker_pid, WorkerLeadModel.worker_started_at),
        )
        .values(task=task)
        .returning(WorkerLeadModel.task)
    )


def get_leader_pid(task: WorkerTask) -> Select[int]:
    """The pid of the running backend that leads ``task``, no row without one."""
    return select(WorkerLeadModel.worker_pid).where(
        WorkerLeadModel.task == task,
        is_alive(WorkerLeadModel.worker_pid, WorkerLeadModel.worker_started_at),
    )
