"""Explicit transaction ownership for composed external-execution services."""
from sqlalchemy.orm import Session


def commit_or_flush(db: Session, *, commit: bool) -> None:
    """Flush inside an outer transaction; commit only at its owner boundary."""
    if commit:
        db.commit()
    else:
        db.flush()


def operation_commit(deferred: bool) -> bool:
    return not deferred
