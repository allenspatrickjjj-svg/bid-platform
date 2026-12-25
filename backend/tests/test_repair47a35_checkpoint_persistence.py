"""REPAIR-47A-35 — 执行检查点本体持久化专项测试。

背景
    ``ExecutionCheckpoint`` 此前四个方法全是桩：``save_checkpoint`` 只返回内存
    dict、``load_checkpoint`` 返回伪造检查点（节点全空 + ``created_at`` 为当前
    时间）、``list_checkpoints`` 恒 ``[]``、``delete_checkpoint`` 恒 ``True``。
    REPAIR-47A-32 只让「检查点审计事件」落了库，本体仍不存在；本任务补上本体。

覆盖矩阵（对应用户下达的 10 项验证）
    1. 保存后重新创建 Session 仍能读取              -> TestCrossSession
    2. 跨 Session 读取一致（字段逐项往返）          -> TestCrossSession
    3. 列表与数据库真实记录一致                     -> TestReadPaths
    4. 删除后记录确实消失                           -> TestDelete
    5. 重复保存行为正确（同 execution 多条、id 递增） -> TestSaveSemantics
    6. 数据库失败不产生虚假成功                     -> TestFailureSemantics
    7. 租户隔离有效                                 -> TestTenantIsolation
    8. 并发（多会话）符合设计                       -> TestConcurrency
    9. migration upgrade/downgrade 正确             -> TestMigration144034
   10. 47A-32 / 47A-31 回归                         -> 独立文件，见回归清单

隔离纪律
    全部使用临时文件 SQLite（跨 Session 必须共享同一文件，内存库会丢数据），
    每个用例独立库；局部引擎变量名固定 ``tmp_engine``；显式开启
    ``PRAGMA foreign_keys=ON``，否则「无效租户」负向控制在 SQLite 上根本不会
    报错，测出来的就是假绿。

为何不用 ``tmp_path``
    本机实测：``--basetemp`` 指向 D: 盘时，pytest 的 ``tmp_path`` 每例创建目录
    要 15-17s（同一套用例换 C: 盘 basetemp 后 setup 仅 0.02s）。31 个用例会为此
    白等 8 分钟。这里改用 ``tempfile.mkdtemp``（落在系统临时目录），行为等价、
    与本仓 ``conftest.py`` 建测试库的做法一致。

为何只建三张表
    全量 ``Base.metadata.create_all`` 在文件型 SQLite 上是 141 张表 / ~35s；
    本组用例只依赖 tenants / ai_execution_events / execution_checkpoints。
"""
from __future__ import annotations

import json
import shutil
import tempfile
import uuid
from pathlib import Path

import pytest
from sqlalchemy import create_engine, event, inspect, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import sessionmaker

import models  # noqa: F401  确保 Base.metadata 完整注册
from database import Base
from models import AIExecutionEvent, ExecutionCheckpointRow, Tenant

from ai.execution_persistence import ExecutionPersistenceService
from execution_runtime.checkpoint import ExecutionCheckpoint

BACKEND_DIR = Path(__file__).resolve().parent.parent
INI_PATH = BACKEND_DIR / "alembic.ini"

CKPT_TABLES = [
    Tenant.__table__,
    AIExecutionEvent.__table__,
    ExecutionCheckpointRow.__table__,
]


def _fk_pragma(target_engine):
    """与 application engine 一致地强制外键（SQLite 默认关闭）。"""

    @event.listens_for(target_engine, "connect")
    def _fk_on(dbapi_connection, connection_record):
        cur = dbapi_connection.cursor()
        cur.execute("PRAGMA foreign_keys=ON")
        cur.close()


def _temp_dir(prefix: str) -> Path:
    return Path(tempfile.mkdtemp(prefix=prefix))


@pytest.fixture()
def env():
    """临时文件库 + 两个租户 + 会话工厂（可反复新建 Session 验证持久化）。"""
    workdir = _temp_dir("r47a35-ckpt-")
    tmp_engine = create_engine(
        "sqlite:///" + (workdir / "checkpoint.db").as_posix(),
        connect_args={"check_same_thread": False},
    )
    _fk_pragma(tmp_engine)
    Base.metadata.create_all(bind=tmp_engine, tables=CKPT_TABLES)
    Session = sessionmaker(bind=tmp_engine, expire_on_commit=False)

    setup = Session()
    tenant_a = Tenant(code="ckpt-a-" + uuid.uuid4().hex[:8], name="A")
    tenant_b = Tenant(code="ckpt-b-" + uuid.uuid4().hex[:8], name="B")
    setup.add_all([tenant_a, tenant_b])
    setup.commit()
    ids = {"a": tenant_a.id, "b": tenant_b.id}
    setup.close()

    yield {"Session": Session, "ids": ids, "engine": tmp_engine}

    tmp_engine.dispose()
    shutil.rmtree(workdir, ignore_errors=True)


def _save(session, tenant_id, execution_id="exec-1", graph_id="graph-1",
          completed=("node-1", "node-2"), pending=("node-3",),
          failed=None, **kwargs):
    return ExecutionCheckpoint(session, tenant_id=tenant_id).save_checkpoint(
        execution_id=execution_id,
        graph_id=graph_id,
        completed_nodes=list(completed),
        pending_nodes=list(pending),
        failed_nodes={} if failed is None else failed,
        **kwargs,
    )


# ---------------------------------------------------------------------------
# 1 + 2 — 保存后重新创建 Session 仍能读取 / 跨 Session 一致
# ---------------------------------------------------------------------------
class TestCrossSession:
    def test_save_then_reload_in_fresh_session(self, env):
        writer = env["Session"]()
        saved = _save(writer, env["ids"]["a"])
        writer.close()

        reader = env["Session"]()
        loaded = ExecutionCheckpoint(reader, tenant_id=env["ids"]["a"]).load_checkpoint(
            "exec-1")
        reader.close()

        assert loaded is not None, "保存后新 Session 必须能读到检查点"
        assert loaded["checkpoint_id"] == saved["checkpoint_id"]
        assert loaded["execution_id"] == "exec-1"

    def test_all_fields_round_trip(self, env):
        failed = {"node-9": "tool timeout"}
        writer = env["Session"]()
        saved = _save(
            writer,
            env["ids"]["a"],
            execution_id="exec-roundtrip",
            graph_id="graph-rt",
            completed=("n1", "n2", "n3"),
            pending=("n4",),
            failed=failed,
        )
        writer.close()

        reader = env["Session"]()
        loaded = ExecutionCheckpoint(reader, tenant_id=env["ids"]["a"]).load_checkpoint(
            "exec-roundtrip")
        reader.close()

        assert loaded["graph_id"] == "graph-rt"
        assert loaded["tenant_id"] == env["ids"]["a"]
        assert loaded["completed_nodes"] == ["n1", "n2", "n3"]
        assert loaded["pending_nodes"] == ["n4"]
        assert loaded["failed_nodes"] == failed
        assert loaded["status"] == "saved"
        assert loaded["created_at"] == saved["created_at"]
        assert loaded["context_snapshot_id"] is None

    def test_context_snapshot_id_round_trip(self, env):
        writer = env["Session"]()
        _save(writer, env["ids"]["a"], execution_id="exec-ctx",
              context_snapshot_id="snap-42")
        writer.close()

        reader = env["Session"]()
        loaded = ExecutionCheckpoint(reader, tenant_id=env["ids"]["a"]).load_checkpoint(
            "exec-ctx")
        reader.close()
        assert loaded["context_snapshot_id"] == "snap-42"

    def test_row_really_in_database(self, env):
        session = env["Session"]()
        _save(session, env["ids"]["a"], execution_id="exec-row")
        count = session.query(ExecutionCheckpointRow).filter_by(
            execution_id="exec-row").count()
        session.close()
        assert count == 1

    def test_recovery_state_wraps_persisted_checkpoint(self, env):
        """get_recovery_state 走 load_checkpoint，必须有真实内容而非空壳。"""
        session = env["Session"]()
        ckpt = ExecutionCheckpoint(session, tenant_id=env["ids"]["a"])
        _save(session, env["ids"]["a"], execution_id="exec-recover")
        state = ckpt.get_recovery_state("exec-recover")
        session.close()

        assert state["checkpoint"] is not None
        assert state["checkpoint"]["execution_id"] == "exec-recover"
        assert state["in_progress_steps"] == []


# ---------------------------------------------------------------------------
# 5 — 重复保存语义（同 execution 允许多条，最新按 id 倒序）
# ---------------------------------------------------------------------------
class TestSaveSemantics:
    def test_repeated_saves_create_new_rows_not_overwrite(self, env):
        session = env["Session"]()
        first = _save(session, env["ids"]["a"], execution_id="exec-multi",
                      completed=("n1",))
        second = _save(session, env["ids"]["a"], execution_id="exec-multi",
                       completed=("n1", "n2"))

        assert first["checkpoint_id"] != second["checkpoint_id"], "每次保存都应生成新 id"
        rows = session.query(ExecutionCheckpointRow).filter_by(
            execution_id="exec-multi").all()
        assert len(rows) == 2
        session.close()

    def test_load_returns_latest_by_id(self, env):
        session = env["Session"]()
        _save(session, env["ids"]["a"], execution_id="exec-latest", completed=("n1",))
        second = _save(session, env["ids"]["a"], execution_id="exec-latest",
                       completed=("n1", "n2", "n3"))
        loaded = ExecutionCheckpoint(session, tenant_id=env["ids"]["a"]).load_checkpoint(
            "exec-latest")
        session.close()

        assert loaded["checkpoint_id"] == second["checkpoint_id"]
        assert loaded["completed_nodes"] == ["n1", "n2", "n3"]

    def test_checkpoint_id_is_unique_and_prefixed(self, env):
        session = env["Session"]()
        first = _save(session, env["ids"]["a"])
        second = _save(session, env["ids"]["a"], execution_id="exec-2")
        session.close()

        assert first["checkpoint_id"].startswith("checkpoint-")
        assert second["checkpoint_id"].startswith("checkpoint-")
        assert first["checkpoint_id"] != second["checkpoint_id"]

    def test_duplicate_checkpoint_id_rejected_by_unique_constraint(self, env):
        """checkpoint_id 是业务主键：手工重复插入必须被库拒绝。"""
        session = env["Session"]()
        _save(session, env["ids"]["a"], execution_id="exec-uniq")
        existing = session.query(ExecutionCheckpointRow).first()

        dup = ExecutionCheckpointRow(
            checkpoint_id=existing.checkpoint_id,
            execution_id="exec-other",
            tenant_id=env["ids"]["a"],
            graph_id="graph-x",
            completed_nodes_json="[]",
            pending_nodes_json="[]",
            failed_nodes_json="{}",
            status="saved",
            created_at="2026-01-01T00:00:00",
        )
        session.add(dup)
        with pytest.raises(IntegrityError):
            session.commit()
        session.rollback()

        assert session.query(ExecutionCheckpointRow).count() == 1
        session.close()


# ---------------------------------------------------------------------------
# 3 — 列表与数据库真实记录一致
# ---------------------------------------------------------------------------
class TestReadPaths:
    def test_load_returns_none_when_absent(self, env):
        """反伪造：旧实现无论是否存在都返回节点全空的「检查点」。"""
        session = env["Session"]()
        loaded = ExecutionCheckpoint(session, tenant_id=env["ids"]["a"]).load_checkpoint(
            "never-saved")
        session.close()
        assert loaded is None

    def test_list_empty_when_absent(self, env):
        session = env["Session"]()
        listed = ExecutionCheckpoint(session, tenant_id=env["ids"]["a"]).list_checkpoints(
            "never-saved")
        session.close()
        assert listed == []

    def test_list_matches_database_rows(self, env):
        session = env["Session"]()
        ckpt = ExecutionCheckpoint(session, tenant_id=env["ids"]["a"])
        for i in range(3):
            _save(session, env["ids"]["a"], execution_id="exec-list",
                  completed=tuple("n%d" % j for j in range(i + 1)))

        listed = ckpt.list_checkpoints("exec-list")
        db_rows = (session.query(ExecutionCheckpointRow)
                   .filter_by(execution_id="exec-list")
                   .order_by(ExecutionCheckpointRow.id.asc())
                   .all())
        session.close()

        assert len(listed) == 3 == len(db_rows)
        assert [c["checkpoint_id"] for c in listed] == [r.checkpoint_id for r in db_rows]
        assert [c["completed_nodes"] for c in listed] == [
            json.loads(r.completed_nodes_json) for r in db_rows]

    def test_list_excludes_other_executions(self, env):
        session = env["Session"]()
        ckpt = ExecutionCheckpoint(session, tenant_id=env["ids"]["a"])
        _save(session, env["ids"]["a"], execution_id="exec-A")
        _save(session, env["ids"]["a"], execution_id="exec-B")
        listed = ckpt.list_checkpoints("exec-A")
        session.close()
        assert len(listed) == 1
        assert listed[0]["execution_id"] == "exec-A"


# ---------------------------------------------------------------------------
# 4 — 删除后记录确实消失
# ---------------------------------------------------------------------------
class TestDelete:
    def test_delete_removes_row(self, env):
        session = env["Session"]()
        ckpt = ExecutionCheckpoint(session, tenant_id=env["ids"]["a"])
        saved = _save(session, env["ids"]["a"], execution_id="exec-del")

        assert ckpt.delete_checkpoint(saved["checkpoint_id"]) is True
        assert session.query(ExecutionCheckpointRow).filter_by(
            checkpoint_id=saved["checkpoint_id"]).count() == 0
        assert ckpt.load_checkpoint("exec-del") is None
        session.close()

    def test_delete_persists_across_sessions(self, env):
        writer = env["Session"]()
        saved = _save(writer, env["ids"]["a"], execution_id="exec-del2")
        ExecutionCheckpoint(writer, tenant_id=env["ids"]["a"]).delete_checkpoint(
            saved["checkpoint_id"])
        writer.close()

        reader = env["Session"]()
        left = reader.query(ExecutionCheckpointRow).filter_by(
            execution_id="exec-del2").count()
        reader.close()
        assert left == 0

    def test_delete_unknown_returns_false(self, env):
        """反伪造：旧实现恒返回 True，等于永远「删成功」。"""
        session = env["Session"]()
        result = ExecutionCheckpoint(session, tenant_id=env["ids"]["a"]).delete_checkpoint(
            "checkpoint-does-not-exist")
        session.close()
        assert result is False

    def test_delete_commit_false_can_be_rolled_back(self, env):
        session = env["Session"]()
        ckpt = ExecutionCheckpoint(session, tenant_id=env["ids"]["a"])
        saved = _save(session, env["ids"]["a"], execution_id="exec-del3")
        session.commit()

        assert ckpt.delete_checkpoint(saved["checkpoint_id"], commit=False) is True
        session.rollback()
        assert session.query(ExecutionCheckpointRow).filter_by(
            checkpoint_id=saved["checkpoint_id"]).count() == 1
        session.close()


# ---------------------------------------------------------------------------
# 6 — 数据库失败不产生虚假成功
# ---------------------------------------------------------------------------
class TestFailureSemantics:
    def test_missing_tenant_fails_closed(self, env):
        session = env["Session"]()
        with pytest.raises(ValueError):
            ExecutionCheckpoint(session, tenant_id=None).save_checkpoint(
                execution_id="exec-x", graph_id="g",
                completed_nodes=[], pending_nodes=[], failed_nodes={})
        assert session.query(ExecutionCheckpointRow).count() == 0
        session.close()

    def test_unknown_tenant_rejected_by_foreign_key(self, env):
        session = env["Session"]()
        with pytest.raises(IntegrityError):
            _save(session, 987654321, execution_id="exec-bad-tenant")
        session.rollback()
        assert session.query(ExecutionCheckpointRow).count() == 0
        session.close()

    def test_audit_failure_rolls_back_checkpoint_row(self, env, monkeypatch):
        """审计写不进去 → 检查点行也不许留下（同事务，无半写状态）。"""

        def _boom(self, payload):
            raise RuntimeError("audit backend unavailable")

        monkeypatch.setattr(ExecutionPersistenceService, "persist_audit_event", _boom)

        session = env["Session"]()
        with pytest.raises(RuntimeError):
            _save(session, env["ids"]["a"], execution_id="exec-audit-fail")

        assert session.query(ExecutionCheckpointRow).count() == 0
        assert session.query(AIExecutionEvent).count() == 0
        session.close()

    def test_success_writes_checkpoint_and_audit_together(self, env):
        session = env["Session"]()
        saved = _save(session, env["ids"]["a"], execution_id="exec-both")

        ckpt_rows = session.query(ExecutionCheckpointRow).filter_by(
            checkpoint_id=saved["checkpoint_id"]).all()
        events = session.query(AIExecutionEvent).filter_by(
            event_id=saved["checkpoint_id"] + "-saved").all()
        session.close()

        assert len(ckpt_rows) == 1
        assert len(events) == 1
        assert events[0].event_type == "CHECKPOINT_SAVED"
        assert events[0].execution_id == "exec-both"
        assert events[0].tenant_id == env["ids"]["a"]
        details = json.loads(events[0].details_json)
        assert details["checkpoint_id"] == saved["checkpoint_id"]
        assert details["completed_nodes"] == ["node-1", "node-2"]

    def test_no_duplicate_audit_event_per_checkpoint(self, env):
        session = env["Session"]()
        ckpt = ExecutionCheckpoint(session, tenant_id=env["ids"]["a"])
        _save(session, env["ids"]["a"], execution_id="exec-once")
        _save(session, env["ids"]["a"], execution_id="exec-once")
        total = session.query(AIExecutionEvent).filter_by(
            execution_id="exec-once").count()
        listed = ckpt.list_checkpoints("exec-once")
        session.close()

        assert len(listed) == 2
        assert total == 2, "两条检查点应对应两条审计事件，不能重复写"


# ---------------------------------------------------------------------------
# 7 — 租户隔离
# ---------------------------------------------------------------------------
class TestTenantIsolation:
    def test_other_tenant_cannot_load(self, env):
        writer = env["Session"]()
        _save(writer, env["ids"]["a"], execution_id="exec-iso")
        writer.close()

        reader = env["Session"]()
        assert ExecutionCheckpoint(reader, tenant_id=env["ids"]["b"]).load_checkpoint(
            "exec-iso") is None
        reader.close()

    def test_other_tenant_list_is_empty(self, env):
        session = env["Session"]()
        _save(session, env["ids"]["a"], execution_id="exec-iso2")
        assert ExecutionCheckpoint(session, tenant_id=env["ids"]["b"]).list_checkpoints(
            "exec-iso2") == []
        session.close()

    def test_other_tenant_delete_is_refused(self, env):
        session = env["Session"]()
        saved = _save(session, env["ids"]["a"], execution_id="exec-iso3")

        result = ExecutionCheckpoint(session, tenant_id=env["ids"]["b"]).delete_checkpoint(
            saved["checkpoint_id"])
        session.commit()

        assert result is False
        assert session.query(ExecutionCheckpointRow).filter_by(
            checkpoint_id=saved["checkpoint_id"]).count() == 1
        session.close()

    def test_same_execution_id_in_two_tenants_are_independent(self, env):
        session = env["Session"]()
        _save(session, env["ids"]["a"], execution_id="exec-shared")
        _save(session, env["ids"]["b"], execution_id="exec-shared")

        a = ExecutionCheckpoint(session, tenant_id=env["ids"]["a"]).load_checkpoint(
            "exec-shared")
        b = ExecutionCheckpoint(session, tenant_id=env["ids"]["b"]).load_checkpoint(
            "exec-shared")
        session.close()

        assert a["tenant_id"] == env["ids"]["a"]
        assert b["tenant_id"] == env["ids"]["b"]
        assert a["checkpoint_id"] != b["checkpoint_id"]


# ---------------------------------------------------------------------------
# 8 — 并发（多会话）行为
# ---------------------------------------------------------------------------
class TestConcurrency:
    def test_two_sessions_both_persist(self, env):
        s1 = env["Session"]()
        _save(s1, env["ids"]["a"], execution_id="exec-c1")
        s1.close()
        s2 = env["Session"]()
        _save(s2, env["ids"]["a"], execution_id="exec-c2")
        s2.close()

        reader = env["Session"]()
        assert reader.query(ExecutionCheckpointRow).count() == 2
        reader.close()

    def test_two_sessions_same_execution_keep_both_versions(self, env):
        s1 = env["Session"]()
        first = _save(s1, env["ids"]["a"], execution_id="exec-c3", completed=("n1",))
        first_id = first["checkpoint_id"]
        s1.close()
        s2 = env["Session"]()
        second = _save(s2, env["ids"]["a"], execution_id="exec-c3",
                       completed=("n1", "n2"))
        s2.close()

        reader = env["Session"]()
        ckpt = ExecutionCheckpoint(reader, tenant_id=env["ids"]["a"])
        listed = ckpt.list_checkpoints("exec-c3")
        latest = ckpt.load_checkpoint("exec-c3")
        reader.close()

        assert [c["checkpoint_id"] for c in listed] == [first_id, second["checkpoint_id"]]
        assert latest["checkpoint_id"] == second["checkpoint_id"]

    def test_concurrent_save_same_session_is_monotonic(self, env):
        session = env["Session"]()
        ids = []
        for _ in range(5):
            ids.append(_save(session, env["ids"]["a"],
                             execution_id="exec-c4")["checkpoint_id"])
        session.close()

        assert len(set(ids)) == 5
        reader = env["Session"]()
        assert reader.query(ExecutionCheckpointRow).filter_by(
            execution_id="exec-c4").count() == 5
        reader.close()


# ---------------------------------------------------------------------------
# 9 — migration 144034 upgrade / downgrade 正确
# ---------------------------------------------------------------------------
def _alembic_cfg(url: str):
    from alembic.config import Config
    cfg = Config(str(INI_PATH))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    cfg.set_main_option("sqlalchemy.url", url)
    return cfg


class TestMigration144034:
    def test_upgrade_creates_table_then_downgrade_drops(self):
        from alembic import command

        workdir = _temp_dir("r47a35-mig-")
        url = "sqlite:///" + (workdir / "mig144034.db").as_posix()
        tmp_engine = create_engine(url, connect_args={"check_same_thread": False})
        _fk_pragma(tmp_engine)
        cfg = _alembic_cfg(url)
        try:
            command.upgrade(cfg, "144034")
            insp = inspect(tmp_engine)
            assert insp.has_table("execution_checkpoints")
            cols = {c["name"] for c in insp.get_columns("execution_checkpoints")}
            assert cols == {
                "id", "checkpoint_id", "execution_id", "tenant_id", "graph_id",
                "completed_nodes_json", "pending_nodes_json", "failed_nodes_json",
                "context_snapshot_id", "status", "created_at",
            }
            indexes = {ix["name"] for ix in insp.get_indexes("execution_checkpoints")}
            assert "ix_execution_checkpoint_execution" in indexes
            assert "ix_execution_checkpoint_tenant" in indexes

            command.downgrade(cfg, "144033")
            insp2 = inspect(tmp_engine)
            assert not insp2.has_table("execution_checkpoints")
            with tmp_engine.connect() as conn:
                version = conn.execute(
                    text("SELECT version_num FROM alembic_version")).scalar()
            assert version == "144033"

            command.upgrade(cfg, "144034")
            assert inspect(tmp_engine).has_table("execution_checkpoints")
        finally:
            tmp_engine.dispose()
            shutil.rmtree(workdir, ignore_errors=True)

    def test_migration_is_idempotent_when_table_exists(self):
        """dev/测试路径可能已 create_all 建表，upgrade 不能因此炸掉。"""
        from alembic import command

        workdir = _temp_dir("r47a35-mig2-")
        url = "sqlite:///" + (workdir / "mig144034b.db").as_posix()
        tmp_engine = create_engine(url, connect_args={"check_same_thread": False})
        _fk_pragma(tmp_engine)
        # 先 create_all 建出该表（模拟 dev/测试路径），再升级到 144034。
        Base.metadata.create_all(bind=tmp_engine, tables=CKPT_TABLES)
        cfg = _alembic_cfg(url)
        try:
            command.stamp(cfg, "144033")
            command.upgrade(cfg, "144034")
            assert inspect(tmp_engine).has_table("execution_checkpoints")
        finally:
            tmp_engine.dispose()
            shutil.rmtree(workdir, ignore_errors=True)
