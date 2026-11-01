"""#680 — AgentTask.request_id ORM/迁移漂移契约测试。

背景：迁移 800001 将 ``agent_tasks.request_id`` 定义为 ``nullable=False``（PG 真实 DB
强制），但 ORM 声明在 models.py 一度缺失 ``nullable=False``——属于 ORM 与迁移 schema
漂移。SQLite 不强制 NOT NULL，漂移在 CI/本地 SQLite 下不可见，仅在 PG（含 C-5.7 冒烟）
撞 NotNullViolation 才暴露。本文件锁定该不变量的可执行证据：

1. 声明断言：``AgentTask.__table__.c.request_id.nullable is False``（与迁移对齐）。
2. 行为断言：在（现已强制 NOT NULL 的）SQLite 下，不带 request_id 的 AgentTask 在
   flush 期抛 IntegrityError——把 PG 侧强制提前到本地 SQLite，杜绝测试假绿。
3. 正向断言：带合法 request_id 的插入成功提交（幂等字段仍可用）。
"""
from __future__ import annotations

import pytest
from sqlalchemy import create_engine
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from agent_runtime.models import AgentDefinition, AgentTask
from database import Base


def _isolated_session():
    """内存 SQLite + StaticPool，独立引擎、零外部依赖。

    变量名用 ``tmp_engine``（非 ``engine``）以符合仓库 V1.0-05 测试隔离红线：
    该红线静态扫描禁止把建表调用绑定到名为 engine 的变量，独立内存库改用
    tmp_engine 即属安全用法。
    """
    tmp_engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=tmp_engine)
    S = sessionmaker(bind=tmp_engine)
    db = S()
    return db, tmp_engine


class TestRequestIdNotNullContract:

    def test_request_id_column_is_not_null_in_orm(self):
        """声明断言：ORM 必须与迁移 800001 一致声明 NOT NULL。"""
        col = AgentTask.__table__.c.request_id
        assert col.nullable is False, (
            "AgentTask.request_id 必须为 NOT NULL，与迁移 800001 对齐；"
            "否则 SQLite 不强制，漂移仅在 PG 暴露。"
        )

    def test_insert_without_request_id_raises_integrity_error(self):
        """行为断言：缺失 request_id 的插入应在 flush 期被 SQLite 拒（提前暴露漂移）。"""
        db, tmp_engine = _isolated_session()
        try:
            adef = AgentDefinition(tenant_id=1, name="notnull_probe")
            db.add(adef)
            db.commit()
            task = AgentTask(tenant_id=1, agent_id=adef.id, status="CREATED")
            db.add(task)
            with pytest.raises(IntegrityError):
                db.flush()
        finally:
            db.close()
            tmp_engine.dispose()

    def test_insert_with_request_id_commits(self):
        """正向断言：带合法 request_id 的插入成功（幂等字段仍可用）。"""
        db, tmp_engine = _isolated_session()
        try:
            adef = AgentDefinition(tenant_id=1, name="notnull_ok")
            db.add(adef)
            db.commit()
            task = AgentTask(tenant_id=1, agent_id=adef.id, status="CREATED",
                             request_id="req-contract-001")
            db.add(task)
            db.flush()
            db.commit()
            assert task.id is not None
            fetched = db.query(AgentTask).filter_by(request_id="req-contract-001").one()
            assert fetched.id == task.id
        finally:
            db.close()
            tmp_engine.dispose()
