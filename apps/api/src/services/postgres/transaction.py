from __future__ import annotations

from collections.abc import AsyncGenerator, Sequence
from contextlib import asynccontextmanager

from sqlalchemy import func, select
from sqlalchemy.exc import DataError, DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from services import ConflictError, Tx, UnstorableValueError

BATCH_SIZE: int = 10_000
UNSTORABLE: str = "failed to store"
DEADLOCK_DETECTED: str = "40P01"
SQL_STATE: dict[
    str, str
] = {  # https://www.postgresql.org/docs/current/errcodes-appendix.html
    DEADLOCK_DETECTED: "deadlock_detected",
    "40001": "serialization_failure",
    "23503": "foreign_key_violation",
}
ERROR_BROKEN_CHARACTER: str = f"{UNSTORABLE}: text with a broken character"
ERROR_UNSTORABLE_VALUE: str = f"{UNSTORABLE}: {{detail}}"
ERROR_CONFLICT: str = "conflict ({condition}): {detail}"
# Advisory lock: pruning the index takes it exclusively, indexing writes take it shared.
INDEX_LOCK_KEY: int = 0x6F67_7261_675F_7663  # "ograg_vc"


def get_batches(ids: Sequence[str]) -> list[Sequence[str]]:
    return [ids[i : i + BATCH_SIZE] for i in range(0, len(ids), BATCH_SIZE)]


async def lock_index_exclusively(session: Tx) -> None:
    """Takes the index lock exclusively until the transaction of ``session`` ends. Waits for indexing writes."""
    await session.execute(select(func.pg_advisory_xact_lock(INDEX_LOCK_KEY)))


async def lock_index_shared(session: Tx) -> None:
    """Takes the index lock shared until the transaction of ``session`` ends. Waits for a running prune."""
    await session.execute(select(func.pg_advisory_xact_lock_shared(INDEX_LOCK_KEY)))


def is_deadlock(exc: BaseException) -> bool:
    """Whether ``exc``, or the database error it was raised from, is a detected deadlock."""
    error: BaseException | None = (
        exc.__cause__ if isinstance(exc, ConflictError) else exc
    )
    return isinstance(error, DBAPIError) and _get_sqlstate(error) == DEADLOCK_DETECTED


def _get_sqlstate(exc: DBAPIError) -> str | None:
    for error in [exc.orig, getattr(exc.orig, "__cause__", None)]:
        code: str | None = getattr(error, "sqlstate", None)
        if code:
            return code
    return None


def _get_first_line(exc: BaseException | None) -> str:
    """Returns error message without DETAIL or CONTEXT lines from Postgres. DETAIL can reveal internals."""
    text = str(exc).strip()
    return text.splitlines()[0] if text else type(exc).__name__


@asynccontextmanager
async def get_transaction(
    sessions: async_sessionmaker[AsyncSession], tx: Tx | None
) -> AsyncGenerator[Tx]:
    """Returns passed transaction, or opens a new session.

    Raises:
        UnstorableValueError: SQLSTATE class 22xxx data exception, or text the driver cannot encode.
        ConflictError: deadlock, serialization failure or a foreign key violation by concurrent write.
    """
    try:
        if tx is not None:
            yield tx
        else:
            async with sessions() as session, session.begin():
                yield session

    except UnicodeEncodeError as exc:
        raise UnstorableValueError(ERROR_BROKEN_CHARACTER) from exc

    except DataError as exc:
        raise UnstorableValueError(
            ERROR_UNSTORABLE_VALUE.format(detail=_get_first_line(exc.orig))
        ) from exc

    except (
        DBAPIError
    ) as exc:  # keep this under DataError, as DataError is subclass of DBAPIError
        code: str | None = _get_sqlstate(exc)
        if code in SQL_STATE:
            raise ConflictError(
                ERROR_CONFLICT.format(
                    condition=SQL_STATE[code], detail=_get_first_line(exc.orig)
                )
            ) from exc
        raise
