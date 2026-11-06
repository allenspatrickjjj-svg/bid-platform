"""Claim row-lock compilation and sequential rollback contract.

PostgreSQL multiprocess exclusion is verified by the isolated PG16 acceptance
matrix. SQLite cannot implement or prove FOR UPDATE concurrency semantics.
"""
from fastapi import HTTPException
import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.dialects import postgresql
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from models import ExternalExecutionAttempt
from routers.external_dispatch import claim


def test_claim_attempt_query_requires_postgresql_row_lock():
    tmp_engine = create_engine(
        "sqlite:///:memory:", connect_args={"check_same_thread": False},
        poolclass=StaticPool)
    statements = []

    @event.listens_for(tmp_engine, "before_cursor_execute")
    def capture(conn, cursor, statement, parameters, context, executemany):
        statements.append((statement, context))

    db = sessionmaker(bind=tmp_engine)()
    ExternalExecutionAttempt.__table__.create(tmp_engine)
    try:
        with pytest.raises(HTTPException) as failure:
            claim(404, {"tenant_id": 1, "executor": "WorkBuddy"}, db,
                  defer_commit=True)
        assert failure.value.status_code == 400
        statement, context = next(
            (statement, context) for statement, context in statements
            if "FROM external_execution_attempts" in statement
            and "external_execution_attempts.dispatch_id" in statement)
        postgresql_sql = str(context.compiled.statement.compile(
            dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}))
        assert "FOR UPDATE" in postgresql_sql
        assert "ORDER BY external_execution_attempts.attempt_no DESC" in postgresql_sql
        assert "external_execution_attempts.tenant_id = 1" in postgresql_sql
        assert "external_execution_attempts.dispatch_id = 404" in postgresql_sql
    finally:
        db.close()
        tmp_engine.dispose()
