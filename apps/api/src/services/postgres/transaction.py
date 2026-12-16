from __future__ import annotations

from collections.abc import AsyncGenerator, Collection, Sequence
from contextlib import asynccontextmanager

from sqlalchemy.exc import DataError, DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from services import ConflictError, Tx, UnstorableValueError

BATCH_SIZE: int = 10_000
UNSTORABLE: str = "failed to store"
DEADLOCK_DETECTED: str = "40P01"
SERIALIZATION_FAILURE: str = "40001"
FOREIGN_KEY_VIOLATION: str = "23503"
RETRIED_SQLSTATES: tuple[str, ...] = (DEADLOCK_DETECTED, SERIALIZATION_FAILURE)
SQL_STATE: dict[
    str, str
] = {  # https://www.postgresql.org/docs/current/errcodes-appendix.html
    DEADLOCK_DETECTED: "deadlock_detected",
    SERIALIZATION_FAILURE: "serialization_failure",
    FOREIGN_KEY_VIOLATION: "foreign_key_violation",
}
ERROR_BROKEN_CHARACTER: str = f"{UNSTORABLE}: text with a broken character"
ERROR_UNSTORABLE_VALUE: str = f"{UNSTORABLE}: {{detail}}"
ERROR_CONFLICT: str = "conflict ({condition}): {detail}"


def get_batches(ids: Sequence[str]) -> list[Sequence[str]]:
    return [ids[i : i + BATCH_SIZE] for i in range(0, len(ids), BATCH_SIZE)]


def create_conflict_error(exc: DBAPIError, condition: str) -> ConflictError:
    return ConflictError(
        ERROR_CONFLICT.format(condition=condition, detail=_get_first_line(exc.orig))
    )


def get_retried_condition(exc: BaseException) -> str | None:
    """Name of the deadlock or serialization failure ``exc``, or the database error it was raised from, reports, else ``None``."""
    return get_condition(exc, RETRIED_SQLSTATES)


def get_condition(exc: BaseException, sqlstates: Collection[str]) -> str | None:
    """Name of the condition among ``sqlstates`` that ``exc``, or the database error it was raised from, reports, else ``None``."""
    error: DBAPIError | None = _get_database_error(exc)
    if error is None:
        return None
    code: str | None = _get_sqlstate(error)
    return SQL_STATE[code] if code is not None and code in sqlstates else None


def _get_database_error(exc: BaseException) -> DBAPIError | None:
    error: BaseException | None = (
        exc.__cause__ if isinstance(exc, ConflictError) else exc
    )
    return error if isinstance(error, DBAPIError) else None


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
            raise create_conflict_error(exc, SQL_STATE[code]) from exc
        raise
