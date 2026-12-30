"""V1.0-31 — Alembic 迁移落地与 init_db 状态机测试。

覆盖：
- baseline 迁移 upgrade head 建出全部业务表（含 Phase 32 canonical 域 6 张）
  + alembic_version；
- downgrade base 清空、再 upgrade 重建（回滚路径真实成立）；
- 迁移产物与 ORM metadata 零漂移（表集合 / 每表列集合一致）；
- init_db() 状态机四分支：全新库 created / 旧库 stamped（不删数据）/
  受管库 upgraded / BID_AUTO_MIGRATE=0 退回 skipped；
- alembic.ini 不硬编码连接串（密钥红线）。

隔离纪律：全部使用临时文件 SQLite（迁移经 NullPool 自建连接，内存库会丢表），
绝不 ``from database import engine``、绝不触碰真实 bid_platform.db
（遵循 tests/test_test_isolation.py 红线）。
"""
from __future__ import annotations

import os
from pathlib import Path

import pytest
from sqlalchemy import create_engine, inspect
from sqlalchemy.pool import StaticPool

from alembic import command
from alembic.config import Config

import database
from database import Base

# W2-B03 P0：显式导入 models/main，使 Base.metadata 完整注册
# （原依赖「同会话更早收集的测试模块恰好导入过」的隐式顺序，
# 单跑本文件时 metadata 为空 → 零漂移断言失去意义）。
import models  # noqa: E402,F401
import main  # noqa: E402,F401

# head 全量业务表数（Phase 37 commercial + W2 期 AI 三表 / MCP / Agent
# Runtime / Context Intelligence 迁移落地后，由 102 增至 111；W2-C01
# knowledge_traces 溯源追踪层再 +1 → 112；TASK-AI-BID-005 外部 Agent
# 协作域 +3（bid_context_packages/external_agent_tasks/external_agent_results），
# TASK-AI-BID-003 知识资产补遗 +4（bid_cases/failure_cases/solution_templates/
# product_knowledges）→ 119）；
# 多执行端回传暂存区 +1（proposal_section_drafts）→ 123；
# 开标结果登记 +1（bid_opening_records）→ 124；
# 章节编写思路与大纲 +1（proposal_outlines）→ 125；
# Phase 38 项目时间控制 +2（project_milestones / reminders）→ 127。
# Phase 39.1 递交物流 +1（submission_logistics）→ 128。
# Phase 39.2 问询函 +1（inquiry_letters）→ 129。
# Phase C-5.1（D-09）MCP 工具版本化 +1（mcp_tool_versions）→ 130；
# Phase C-5.2（D-10）MCP 工具依赖图 +1（mcp_tool_dependencies）→ 131；
# Phase C-5.4（D-12）租户 Token 预算 +1（ai_tenant_budgets）→ 132。
# Phase C-5.6（D-14）Context Intelligence 补完 +1（context_cache）→ 133。
# TP-03 144010：新增 schema_column_provenance → 136。
# REPAIR-24 144029：新增 retrospectives / retrospective_findings → 161
#   （该迁移与 144030/144031 同批加入后，本常量未同步，导致迁移用例长期红；
#     实测 144031 处业务表已为 161，故此为期望值漂移，非新增表数变化。
#     REPAIR-47A-08 的 144032 只改唯一索引、不增减表。）
# REPAIR-47A-35 144034：新增 execution_checkpoints（执行检查点本体持久化）→ 162。
EXPECTED_HEAD_TABLES = 162

BACKEND_DIR = Path(__file__).resolve().parent.parent
INI_PATH = BACKEND_DIR / "alembic.ini"


def _alembic_cfg_for(url: str) -> Config:
    """构造指向指定连接串的 Alembic 配置（复用 database 的脚本定位逻辑）。"""
    cfg = Config(str(INI_PATH))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    cfg.set_main_option("sqlalchemy.url", url)
    return cfg


def _script_heads(cfg):
    """返回 (当前 head 全集, 所有 head 的完整祖先谱系)。

    用 get_heads() 而非 get_current_head()：本仓库的历史 fixture 中存在
    多分支场景，get_current_head() 会抛 MultipleHeads。
    """
    from alembic.script import ScriptDirectory
    script = ScriptDirectory.from_config(cfg)
    heads = set(script.get_heads())
    ancestry = set(heads)
    for head in heads:
        for rev in script.iterate_revisions(head, "base"):
            ancestry.add(rev.revision)
    return heads, ancestry


def _biz_table_names(eng) -> set[str]:
    insp = inspect(eng)
    return {t for t in insp.get_table_names()
            if t != "alembic_version" and not t.startswith("sqlite_")}


@pytest.fixture()
def tmp_url(tmp_path):
    """临时文件 SQLite 的连接串（每个测试独立空库文件）。"""
    db_file = tmp_path / "mig_test.db"
    return f"sqlite:///{db_file.as_posix()}"


@pytest.fixture()
def tmp_engine(tmp_url):
    eng = create_engine(
        tmp_url,
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    yield eng
    eng.dispose()


class TestBaselineMigration:
    """baseline 迁移在空库上 upgrade/downgrade 的真实行为。"""

    def test_upgrade_head_creates_all_tables(self, tmp_url, tmp_engine):
        cfg = _alembic_cfg_for(tmp_url)
        command.upgrade(cfg, "head")

        assert inspect(tmp_engine).has_table("alembic_version")
        biz = _biz_table_names(tmp_engine)
        assert len(biz) == EXPECTED_HEAD_TABLES, f"head 应有 EXPECTED_HEAD_TABLES 张业务表，实际 {len(biz)}"

    def test_downgrade_base_clears_then_reupgrade(self, tmp_url, tmp_engine):
        cfg = _alembic_cfg_for(tmp_url)
        command.upgrade(cfg, "head")
        assert len(_biz_table_names(tmp_engine)) == EXPECTED_HEAD_TABLES

        # 回滚到 base：所有业务表都应消失。alembic_version 表由 Alembic 自管，
        # base 时保留但清空（标准行为），不作为业务表判定。
        command.downgrade(cfg, "base")
        assert _biz_table_names(tmp_engine) == set(), "downgrade base 后业务表应清空"
        # 版本表即使保留，也必须没有任何版本行
        if inspect(tmp_engine).has_table("alembic_version"):
            with tmp_engine.connect() as conn:
                from sqlalchemy import text
                rows = conn.execute(text("SELECT COUNT(*) FROM alembic_version")).scalar()
            assert rows == 0, f"base 时 alembic_version 应为空，实际 {rows} 行"

        # 再升级：回滚路径可逆
        command.upgrade(cfg, "head")
        assert len(_biz_table_names(tmp_engine)) == EXPECTED_HEAD_TABLES
        assert inspect(tmp_engine).has_table("alembic_version")

    def test_migration_matches_metadata_zero_drift(self, tmp_url, tmp_engine):
        """迁移建成的 schema 必须与 ORM metadata 零漂移（表 + 每表列集合）。"""
        cfg = _alembic_cfg_for(tmp_url)
        command.upgrade(cfg, "head")

        insp = inspect(tmp_engine)
        migrated_tables = _biz_table_names(tmp_engine)
        metadata_tables = set(Base.metadata.tables.keys())

        assert migrated_tables == metadata_tables, (
            "表集合漂移：\n"
            f"  仅迁移有：{sorted(migrated_tables - metadata_tables)}\n"
            f"  仅 ORM 有：{sorted(metadata_tables - migrated_tables)}"
        )

        drift = []
        for tbl in sorted(metadata_tables):
            meta_cols = {c.name for c in Base.metadata.tables[tbl].columns}
            db_cols = {c["name"] for c in insp.get_columns(tbl)}
            missing = meta_cols - db_cols
            extra = db_cols - meta_cols
            if missing or extra:
                drift.append(f"{tbl}: 缺列={sorted(missing)} 多列={sorted(extra)}")
        assert not drift, "列漂移：\n" + "\n".join(drift)

    def test_phase_35_upgrade_downgrade_reupgrade(self, tmp_url, tmp_engine):
        """Phase 35：135002 → 136001 → 135002 → 136001 可逆且对象完整。"""
        cfg = _alembic_cfg_for(tmp_url)
        phase35_tables = {
            "product_selections", "product_selection_versions",
            "selection_requirements", "selection_candidates",
            "product_requirement_matches", "selection_decisions",
            "selected_product_snapshots",
        }

        command.upgrade(cfg, "135002")
        assert not (phase35_tables & _biz_table_names(tmp_engine))
        assert "selected_product_snapshot_id" not in {
            c["name"] for c in inspect(tmp_engine).get_columns("quote_items")
        }

        command.upgrade(cfg, "136001")
        assert phase35_tables <= _biz_table_names(tmp_engine)
        assert "selected_product_snapshot_id" in {
            c["name"] for c in inspect(tmp_engine).get_columns("quote_items")
        }

        command.downgrade(cfg, "135002")
        assert not (phase35_tables & _biz_table_names(tmp_engine))

        command.upgrade(cfg, "136001")
        assert phase35_tables <= _biz_table_names(tmp_engine)

    def test_phase_36_upgrade_downgrade_reupgrade(self, tmp_url, tmp_engine):
        cfg = _alembic_cfg_for(tmp_url)
        tables = {
            "bid_assemblies", "bid_assembly_versions", "bid_manifest_items",
            "bid_section_source_bindings", "bid_artifacts", "bid_package_snapshots",
            "bid_package_artifacts", "bid_validation_runs", "bid_validation_findings",
            "bid_assembly_reviews",
        }
        command.upgrade(cfg, "136001")
        assert not (tables & _biz_table_names(tmp_engine))
        command.upgrade(cfg, "137001")
        assert tables <= _biz_table_names(tmp_engine)
        command.downgrade(cfg, "136001")
        assert not (tables & _biz_table_names(tmp_engine))
        command.upgrade(cfg, "137001")
        assert tables <= _biz_table_names(tmp_engine)

    def test_phase_122_provenance_upgrade_and_downgrade(self, tmp_url, tmp_engine):
        """Phase 12.2：五表 provenance 三列 — 升级建列 / 存量行回填 human / 对称降级。"""
        from sqlalchemy import text

        cfg = _alembic_cfg_for(tmp_url)
        command.upgrade(cfg, "94a001")
        before = {c["name"] for c in inspect(tmp_engine).get_columns("tender_strategies")}
        assert not {"source_type", "source_ref", "created_by"} & before

        # 存量行：迁移加列后 source_type 必须被 server_default 回填为 human。
        with tmp_engine.begin() as conn:
            conn.execute(text(
                "INSERT INTO tenants (id, code, name) VALUES (902, 'prov-t', 'Prov T')"))
            conn.execute(text(
                "INSERT INTO tenders (id, tenant_id, title) VALUES (902, 902, 'Prov Tender')"))
            conn.execute(text(
                "INSERT INTO tender_strategies (id, tenant_id, tender_id, name) "
                "VALUES (902, 902, 902, '存量策略')"))

        command.upgrade(cfg, "head")
        for tbl in ("tender_strategies", "opportunities", "risks",
                    "strengths", "weaknesses"):
            cols = {c["name"] for c in inspect(tmp_engine).get_columns(tbl)}
            assert {"source_type", "source_ref", "created_by"} <= cols, tbl
        with tmp_engine.connect() as conn:
            st = conn.execute(text(
                "SELECT source_type, source_ref, created_by "
                "FROM tender_strategies WHERE id=902")).one()
        assert st[0] == "human" and st[1] is None and st[2] is None

        command.downgrade(cfg, "94a001")
        for tbl in ("tender_strategies", "opportunities", "risks",
                    "strengths", "weaknesses"):
            cols = {c["name"] for c in inspect(tmp_engine).get_columns(tbl)}
            assert not {"source_type", "source_ref", "created_by"} & cols, tbl

    def test_phase_104_g2_workflow_confirmation_binding(self, tmp_url, tmp_engine):
        """Phase 10.4-G2：agent_confirmations 加三 workflow 绑定列 + 索引，表数不增，对称降级。"""
        from sqlalchemy import text

        cfg = _alembic_cfg_for(tmp_url)
        command.upgrade(cfg, "126001")
        before = {c["name"] for c in inspect(tmp_engine).get_columns("agent_confirmations")}
        assert not {"workflow_definition_hash", "workflow_run_id",
                    "workflow_node_id"} & before

        command.upgrade(cfg, "head")
        cols = {c["name"] for c in inspect(tmp_engine).get_columns("agent_confirmations")}
        assert {"workflow_definition_hash", "workflow_run_id",
                "workflow_node_id"} <= cols
        # 索引存在且列序正确
        indexes = inspect(tmp_engine).get_indexes("agent_confirmations")
        assert any(ix["name"] == "ix_agent_confirmation_workflow"
                   and ix["column_names"] == ["tenant_id", "workflow_run_id",
                                              "workflow_node_id"]
                   for ix in indexes), indexes
        # 表数仍为 102（head 全量；本次仅新增 1 张 commercial_terms）
        assert len(_biz_table_names(tmp_engine)) == EXPECTED_HEAD_TABLES
        # 可空：新列允许 NULL（普通确认不受影响）
        nullable = {c["name"]: c["nullable"]
                    for c in inspect(tmp_engine).get_columns("agent_confirmations")}
        assert nullable["workflow_definition_hash"] is True
        assert nullable["workflow_run_id"] is True
        assert nullable["workflow_node_id"] is True

        # 对称降级：索引与三列移除，回到 126001 的 58 张表
        command.downgrade(cfg, "126001")
        after = {c["name"] for c in inspect(tmp_engine).get_columns("agent_confirmations")}
        assert not {"workflow_definition_hash", "workflow_run_id",
                    "workflow_node_id"} & after
        assert not any(ix["name"] == "ix_agent_confirmation_workflow"
                       for ix in inspect(tmp_engine).get_indexes("agent_confirmations"))
        assert len(_biz_table_names(tmp_engine)) == 58

    def test_phase_81_source_identity_upgrade_and_downgrade(self, tmp_url, tmp_engine):
        cfg = _alembic_cfg_for(tmp_url)
        command.upgrade(cfg, "72a003")
        from sqlalchemy import text
        with tmp_engine.begin() as conn:
            conn.execute(text(
                "INSERT INTO tenants (id, code, name) VALUES (901, 'embedding-test', 'Embedding Test')"
            ))
            conn.execute(text(
                "INSERT INTO knowledge_bases (id, tenant_id, code, name) "
                "VALUES (901, 901, 'embedding-test', 'Embedding Test')"
            ))
            conn.execute(text(
                "INSERT INTO knowledge_documents (id, knowledge_base_id, tenant_id, title) "
                "VALUES (901, 901, 901, 'Embedding Test')"
            ))
            conn.execute(text(
                "INSERT INTO knowledge_chunks "
                "(id, document_id, tenant_id, chunk_index, content, embedding, metadata_json) "
                "VALUES (901, 901, 901, 0, 'stable abc', '[0.0]', '{\"keep\":\"yes\"}')"
            ))
        before = {c["name"] for c in inspect(tmp_engine).get_columns("knowledge_documents")}
        assert not {"source_type", "source_id", "content_hash"} & before

        command.upgrade(cfg, "head")
        after = {c["name"] for c in inspect(tmp_engine).get_columns("knowledge_documents")}
        assert {"source_type", "source_id", "content_hash"} <= after
        uniques = inspect(tmp_engine).get_unique_constraints("knowledge_documents")
        assert any(set(item["column_names"]) == {"tenant_id", "source_type", "source_id"}
                   for item in uniques)
        with tmp_engine.connect() as conn:
            embedding, metadata = conn.execute(text(
                "SELECT embedding, metadata_json FROM knowledge_chunks WHERE id=901"
            )).one()
        assert len(__import__("json").loads(embedding)) == 128
        metadata = __import__("json").loads(metadata)
        assert metadata["keep"] == "yes"
        assert metadata["embedding_version"] == "hash-sha256-v1"

        command.downgrade(cfg, "72a003")
        restored = {c["name"] for c in inspect(tmp_engine).get_columns("knowledge_documents")}
        assert not {"source_type", "source_id", "content_hash"} & restored


    def test_c51_mcp_tool_versions_upgrade_downgrade(self, tmp_url, tmp_engine):
        """C-5.1（D-09）：mcp_tool_versions 建表 + mcp_executions 三加列
        + 存量工具回填 1.0.0 基线；对称降级移除表与列。"""
        from sqlalchemy import text

        cfg = _alembic_cfg_for(tmp_url)
        command.upgrade(cfg, "142001")
        assert not inspect(tmp_engine).has_table("mcp_tool_versions")
        exec_cols_before = {c["name"] for c in
                            inspect(tmp_engine).get_columns("mcp_executions")}
        assert not {"tool_version", "token_count", "success"} & exec_cols_before

        # 存量工具行：升级后必须被回填 1.0.0 基线版本（NOT EXISTS 守卫）
        with tmp_engine.begin() as conn:
            conn.execute(text(
                "INSERT INTO tenants (id, code, name) "
                "VALUES (903, 'c51-t', 'C51 T')"))
            conn.execute(text(
                "INSERT INTO mcp_tools (id, tenant_id, tool_name, "
                "permission_required, enabled) "
                "VALUES (903, 903, 'c51_tool', 'mcp.read', 1)"))

        command.upgrade(cfg, "head")
        assert inspect(tmp_engine).has_table("mcp_tool_versions")
        exec_cols = {c["name"] for c in
                     inspect(tmp_engine).get_columns("mcp_executions")}
        assert {"tool_version", "token_count", "success"} <= exec_cols
        with tmp_engine.connect() as conn:
            rows = conn.execute(text(
                "SELECT version, changelog, deprecated FROM mcp_tool_versions "
                "WHERE tenant_id=903 AND mcp_tool_id=903")).all()
        assert len(rows) == 1, f"存量工具应回填且仅回填一条基线版本，实际 {rows}"
        assert rows[0][0] == "1.0.0"
        assert rows[0][2] in (0, False)
        # 表数 130（本次 +1）
        assert len(_biz_table_names(tmp_engine)) == EXPECTED_HEAD_TABLES

        command.downgrade(cfg, "142001")
        assert not inspect(tmp_engine).has_table("mcp_tool_versions")
        exec_cols_after = {c["name"] for c in
                           inspect(tmp_engine).get_columns("mcp_executions")}
        assert not {"tool_version", "token_count", "success"} & exec_cols_after

    def test_c52_mcp_tool_dependencies_upgrade_downgrade(self, tmp_url, tmp_engine):
        """C-5.2（D-10）：mcp_tool_dependencies 建表（双 FK + UNIQUE 防重复
        + 三索引）；对称降级移除表与索引；存量零依赖无需回填。"""
        from sqlalchemy import text

        cfg = _alembic_cfg_for(tmp_url)
        command.upgrade(cfg, "143001")
        assert not inspect(tmp_engine).has_table("mcp_tool_dependencies")

        command.upgrade(cfg, "head")
        assert inspect(tmp_engine).has_table("mcp_tool_dependencies")
        cols = {c["name"] for c in
                inspect(tmp_engine).get_columns("mcp_tool_dependencies")}
        assert {"id", "tenant_id", "mcp_tool_id", "depends_on_tool_id",
                "created_at"} <= cols
        dep_indexes = {ix["name"] for ix in
                       inspect(tmp_engine).get_indexes("mcp_tool_dependencies")}
        assert {"ix_mcp_tool_dep_tenant", "ix_mcp_tool_dep_tool",
                "ix_mcp_tool_dep_depends_on"} <= dep_indexes
        dep_constraints = {c["name"] for c in
                           inspect(tmp_engine).get_unique_constraints(
                               "mcp_tool_dependencies")}
        assert "uq_mcp_tool_dep_tenant_pair" in dep_constraints
        # 表数 131（本次 +1）
        assert len(_biz_table_names(tmp_engine)) == EXPECTED_HEAD_TABLES

        # 存量零依赖：升级后依赖表必须为空（无回填语义）
        with tmp_engine.connect() as conn:
            count = conn.execute(text(
                "SELECT COUNT(*) FROM mcp_tool_dependencies")).scalar()
        assert count == 0

        command.downgrade(cfg, "143001")
        assert not inspect(tmp_engine).has_table("mcp_tool_dependencies")
        # 降级后表数回到 130（C-5.1 head）
        assert len(_biz_table_names(tmp_engine)) == 130

    def test_c54_ai_tenant_budgets_upgrade_downgrade(self, tmp_url, tmp_engine):
        """C-5.4（D-12）：ai_tenant_budgets 建表（UNIQUE tenant + 索引 + FK）
        + ai_executions 补列 total_tokens 并回填既有行；对称降级移除。"""
        from sqlalchemy import text

        cfg = _alembic_cfg_for(tmp_url)
        command.upgrade(cfg, "143002")
        assert not inspect(tmp_engine).has_table("ai_tenant_budgets")
        exec_cols_before = {c["name"] for c in
                            inspect(tmp_engine).get_columns("ai_executions")}
        assert "total_tokens" not in exec_cols_before

        # 存量执行行：升级后 total_tokens 必须回填为 input + output
        with tmp_engine.begin() as conn:
            conn.execute(text(
                "INSERT INTO tenants (id, code, name) "
                "VALUES (904, 'c54-t', 'C54 T')"))
            conn.execute(text(
                "INSERT INTO ai_executions (id, tenant_id, request_id, "
                "model_id, provider_id, task_type, status, started_at, "
                "created_at, total_input_tokens, total_output_tokens) "
                "VALUES (904, 904, 'c54-req-1', 'm', 'p', 'analysis', "
                "'success', '2026-10-01T00:00:00', '2026-10-01T00:00:00', "
                "40, 80)"))

        command.upgrade(cfg, "head")
        assert inspect(tmp_engine).has_table("ai_tenant_budgets")
        budget_cols = {c["name"] for c in
                       inspect(tmp_engine).get_columns("ai_tenant_budgets")}
        assert {"id", "tenant_id", "monthly_token_limit", "enabled",
                "created_at", "updated_at"} <= budget_cols
        budget_indexes = {ix["name"] for ix in
                          inspect(tmp_engine).get_indexes("ai_tenant_budgets")}
        assert "ix_ai_tenant_budget_tenant" in budget_indexes
        budget_constraints = {c["name"] for c in
                              inspect(tmp_engine).get_unique_constraints(
                                  "ai_tenant_budgets")}
        assert "uq_ai_tenant_budget_tenant" in budget_constraints
        # 表数 132（本次 +1）
        assert len(_biz_table_names(tmp_engine)) == EXPECTED_HEAD_TABLES

        exec_cols = {c["name"] for c in
                     inspect(tmp_engine).get_columns("ai_executions")}
        assert "total_tokens" in exec_cols
        with tmp_engine.connect() as conn:
            total = conn.execute(text(
                "SELECT total_tokens FROM ai_executions WHERE id=904")).scalar()
        assert total == 120, f"存量行应回填 input+output=120，实际 {total}"
        # 预算表天然从空开始（无回填语义）
        with tmp_engine.connect() as conn:
            count = conn.execute(text(
                "SELECT COUNT(*) FROM ai_tenant_budgets")).scalar()
        assert count == 0

        command.downgrade(cfg, "143002")
        assert not inspect(tmp_engine).has_table("ai_tenant_budgets")
        exec_cols_after = {c["name"] for c in
                           inspect(tmp_engine).get_columns("ai_executions")}
        assert "total_tokens" not in exec_cols_after
        # 降级后表数回到 131（C-5.2 head）
        assert len(_biz_table_names(tmp_engine)) == 131

    def test_c55_ai_executions_failover_trail_upgrade_downgrade(self, tmp_url, tmp_engine):
        """C-5.5（D-13 scope ④）：ai_executions 加列 failover_trail
        （Text nullable = 无回退）；**加列非加表**——表数 132 不变；
        既有行天然 NULL（无回填）；对称降级删列。"""
        from sqlalchemy import text

        cfg = _alembic_cfg_for(tmp_url)
        command.upgrade(cfg, "144001")
        exec_cols_before = {c["name"] for c in
                            inspect(tmp_engine).get_columns("ai_executions")}
        assert "failover_trail" not in exec_cols_before

        # 存量执行行：无 failover 语义 → 升级后列保持 NULL
        with tmp_engine.begin() as conn:
            conn.execute(text(
                "INSERT INTO tenants (id, code, name) "
                "VALUES (905, 'c55-t', 'C55 T')"))
            conn.execute(text(
                "INSERT INTO ai_executions (id, tenant_id, request_id, "
                "model_id, provider_id, task_type, status, started_at, "
                "created_at, total_input_tokens, total_output_tokens) "
                "VALUES (905, 905, 'c55-req-1', 'm', 'p', 'analysis', "
                "'success', '2026-10-01T00:00:00', '2026-10-01T00:00:00', "
                "10, 20)"))

        command.upgrade(cfg, "144002")
        exec_cols = {c["name"] for c in
                     inspect(tmp_engine).get_columns("ai_executions")}
        assert "failover_trail" in exec_cols
        # 加列非加表：144002 head 表数仍 132（C-5.6 的 144003 不在本用例链上）
        assert len(_biz_table_names(tmp_engine)) == 132
        # 既有行天然 NULL（nullable = 无回退）
        with tmp_engine.connect() as conn:
            trail = conn.execute(text(
                "SELECT failover_trail FROM ai_executions WHERE id=905")).scalar()
        assert trail is None, f"存量行应保持 NULL（无回退），实际 {trail!r}"
        # 新写入 trail 可读回（JSON 文本，services.complete_execution 落库形态）
        with tmp_engine.begin() as conn:
            conn.execute(text(
                "UPDATE ai_executions SET failover_trail = :t WHERE id=905"),
                {"t": '[{"error_code": "provider_error", "model_id": "m1", '
                      '"outcome": "retryable_error", "provider_id": "p1"}]'})
        with tmp_engine.connect() as conn:
            trail = conn.execute(text(
                "SELECT failover_trail FROM ai_executions WHERE id=905")).scalar()
        assert "retryable_error" in trail

        command.downgrade(cfg, "144001")
        exec_cols_after = {c["name"] for c in
                           inspect(tmp_engine).get_columns("ai_executions")}
        assert "failover_trail" not in exec_cols_after
        # 降级后表数仍 132（144001 head 即 132 张业务表）
        assert len(_biz_table_names(tmp_engine)) == 132

    def test_c56_context_cache_and_snapshot_versioning_upgrade_downgrade(self, tmp_url, tmp_engine):
        """C-5.6（D-14 scope ②④）：context_cache 新表（UNIQUE 三元组 + 三索引
        + 双 FK）+ agent_context_snapshots 加列 version/previous_hash
        （存量行 NULL）；**加表：head 表数 132 → 133**；对称降级先删列
        再删表，表数回到 132（144002 head）。"""
        from sqlalchemy import text

        cfg = _alembic_cfg_for(tmp_url)
        command.upgrade(cfg, "144002")
        assert not inspect(tmp_engine).has_table("context_cache")
        snap_cols_before = {c["name"] for c in
                            inspect(tmp_engine).get_columns("agent_context_snapshots")}
        assert {"version", "previous_hash"} - snap_cols_before == {"version", "previous_hash"}

        # 存量快照行：无版本链语义 → 升级后两列保持 NULL。
        # 注：D-15 后两表 project_id FK 指向 canonical biz_projects，故存量行
        # 必须对应一条 biz_projects 行（否则会被 144005 视作孤儿裁剪）；这里
        # 同时建 legacy projects 与 biz_projects，模拟已 canonical 收敛的项目。
        with tmp_engine.begin() as conn:
            conn.execute(text(
                "INSERT INTO tenants (id, code, name) "
                "VALUES (906, 'c56-t', 'C56 T')"))
            conn.execute(text(
                "INSERT INTO projects (id, tenant_id, name) "
                "VALUES (906, 906, 'C56 P')"))
            conn.execute(text(
                "INSERT INTO biz_projects (id, tenant_id, name) "
                "VALUES (906, 906, 'C56 Canon P')"))
            conn.execute(text(
                "INSERT INTO agent_context_snapshots (id, tenant_id, project_id, "
                "snapshot_id, execution_id, source_versions, context_hash, "
                "is_complete, is_archived, created_at, updated_at) "
                "VALUES (906, 906, 906, 'c56-snap-1', 'c56-exec-1', "
                "'{\"project\": \"1.0.0\"}', 'a' * 40, 1, 0, "
                "'2026-10-01T00:00:00', '2026-10-01T00:00:00')"))

        command.upgrade(cfg, "head")
        # ---- context_cache 新表 ----
        assert inspect(tmp_engine).has_table("context_cache")
        cache_cols = {c["name"] for c in
                      inspect(tmp_engine).get_columns("context_cache")}
        assert {"id", "tenant_id", "project_id", "context_hash",
                "cached_data", "created_at", "expires_at"} <= cache_cols
        cache_indexes = {ix["name"] for ix in
                         inspect(tmp_engine).get_indexes("context_cache")}
        assert {"ix_context_cache_tenant", "ix_context_cache_project",
                "ix_context_cache_expires"} <= cache_indexes
        cache_constraints = {c["name"] for c in
                             inspect(tmp_engine).get_unique_constraints(
                                 "context_cache")}
        assert "uq_context_cache_tenant_project_hash" in cache_constraints
        # ---- 版本链两列（加列非加表）----
        snap_cols = {c["name"] for c in
                     inspect(tmp_engine).get_columns("agent_context_snapshots")}
        assert {"version", "previous_hash"} <= snap_cols
        with tmp_engine.connect() as conn:
            row = conn.execute(text(
                "SELECT version, previous_hash FROM agent_context_snapshots "
                "WHERE id=906")).one()
        assert row == (None, None), f"存量快照行两列应保持 NULL，实际 {row!r}"
        # ---- 加表：head 表数 133 ----
        assert len(_biz_table_names(tmp_engine)) == EXPECTED_HEAD_TABLES
        # 新表天然从空开始（无回填语义）
        with tmp_engine.connect() as conn:
            count = conn.execute(text(
                "SELECT COUNT(*) FROM context_cache")).scalar()
        assert count == 0

        command.downgrade(cfg, "144002")
        assert not inspect(tmp_engine).has_table("context_cache")
        snap_cols_after = {c["name"] for c in
                           inspect(tmp_engine).get_columns("agent_context_snapshots")}
        assert "version" not in snap_cols_after
        assert "previous_hash" not in snap_cols_after
        # 降级后表数回到 132（144002 head）
        assert len(_biz_table_names(tmp_engine)) == 132

    def test_c58_mcp_tool_version_permission_upgrade_downgrade(self, tmp_url, tmp_engine):
        """C-5.8（D-17 scope ①）：mcp_tool_versions 加列 permission_required
        （String(100) nullable）——**加列非加表，head 表数 133 不变**；
        存量版本行保持 NULL（= 继承工具级权限，无回填）；对称降级删列。"""
        from sqlalchemy import text

        cfg = _alembic_cfg_for(tmp_url)
        command.upgrade(cfg, "144003")
        _tables_at_144003 = len(_biz_table_names(tmp_engine))
        ver_cols_before = {c["name"] for c in
                           inspect(tmp_engine).get_columns("mcp_tool_versions")}
        assert "permission_required" not in ver_cols_before

        with tmp_engine.begin() as conn:
            conn.execute(text(
                "INSERT INTO tenants (id, code, name) "
                "VALUES (907, 'c58-t', 'C58 T')"))
            conn.execute(text(
                "INSERT INTO mcp_tools (id, tenant_id, tool_name, "
                "permission_required) VALUES (907, 907, 'c58_tool', 'mcp.read')"))
            conn.execute(text(
                "INSERT INTO mcp_tool_versions (id, tenant_id, mcp_tool_id, "
                "version) VALUES (907, 907, 907, '1.0.0')"))

        command.upgrade(cfg, "head")
        ver_cols = {c["name"] for c in
                    inspect(tmp_engine).get_columns("mcp_tool_versions")}
        assert "permission_required" in ver_cols
        # 加列非加表：head 表数仍 133
        assert len(_biz_table_names(tmp_engine)) == EXPECTED_HEAD_TABLES
        with tmp_engine.connect() as conn:
            perm = conn.execute(text(
                "SELECT permission_required FROM mcp_tool_versions "
                "WHERE id=907")).scalar()
        assert perm is None, f"存量版本行应保持 NULL（继承工具级），实际 {perm!r}"
        # 新写入版本级权限可读回
        with tmp_engine.begin() as conn:
            conn.execute(text(
                "UPDATE mcp_tool_versions SET permission_required='mcp.manage' "
                "WHERE id=907"))
        with tmp_engine.connect() as conn:
            perm = conn.execute(text(
                "SELECT permission_required FROM mcp_tool_versions "
                "WHERE id=907")).scalar()
        assert perm == "mcp.manage"

        command.downgrade(cfg, "144003")
        ver_cols_after = {c["name"] for c in
                          inspect(tmp_engine).get_columns("mcp_tool_versions")}
        assert "permission_required" not in ver_cols_after
        # 对称降级：表数必须回到 144003 时的数量（不绑定具体数字）
        assert len(_biz_table_names(tmp_engine)) == _tables_at_144003


    def test_d15_context_fk_repoint_handles_populated_orphans(self, tmp_url, tmp_engine):
        """D-15（真实盲点回归）：144005 在**已存在历史数据的库**上必须成功——
        而非让应用启动期因 ForeignKeyViolation 失败。

        构造：legacy ``projects`` 有 {1,5}，``biz_projects`` 仅 {1}（canonical
        收敛后部分 legacy 项目未进入 canonical 域，id 不对齐）；两派生表各塞
        一行孤儿（project_id=5，不在 biz_projects）与一行合法（project_id=1，
        新旧交集）。断言：迁移成功、孤儿被裁剪、合法行保留、FK 靶改为
        biz_projects、且不再残留指向缺失父行的孤儿行。
        """
        from sqlalchemy import text

        cfg = _alembic_cfg_for(tmp_url)
        # 停在 144004：两表 project_id FK 仍指向 legacy projects。
        command.upgrade(cfg, "144004")

        with tmp_engine.begin() as conn:
            conn.execute(text(
                "INSERT INTO tenants (id, code, name) "
                "VALUES (1500, 'd15-t', 'D15 T')"))
            # legacy projects：id 1 与 5 都存在（旧 FK 合法）
            conn.execute(text(
                "INSERT INTO projects (id, tenant_id, name) "
                "VALUES (1, 1500, 'legacy p1'), (5, 1500, 'legacy p5')"))
            # canonical biz_projects：仅 id 1（id 5 未进入 canonical 域）
            conn.execute(text(
                "INSERT INTO biz_projects (id, tenant_id, name) "
                "VALUES (1, 1500, 'canon p1')"))
            # agent_context_snapshots：孤儿(id=5) + 合法(id=1)
            conn.execute(text(
                "INSERT INTO agent_context_snapshots "
                "(id, tenant_id, project_id, snapshot_id, execution_id) "
                "VALUES (1, 1500, 5, 's-orphan', 'e-orphan'), "
                "(2, 1500, 1, 's-keep', 'e-keep')"))
            # context_cache：孤儿(id=5) + 合法(id=1)
            conn.execute(text(
                "INSERT INTO context_cache "
                "(id, tenant_id, project_id, context_hash, cached_data) "
                "VALUES (1, 1500, 5, 'h-orphan', '{}'), "
                "(2, 1500, 1, 'h-keep', '{}')"))

        # 升级到 head：144005 必须成功（不得 ForeignKeyViolation）。
        command.upgrade(cfg, "head")

        insp = inspect(tmp_engine)
        # 1) 版本落地（head 现为 144006；144005 的 FK 重指效果由下方断言证明）
        with tmp_engine.connect() as conn:
            applied = {r[0] for r in conn.execute(
                text("SELECT version_num FROM alembic_version")).all()}
        _heads, _anc = _script_heads(cfg)
        assert "144006" in _anc, f"144006 应已应用于当前 head {sorted(_heads)}"
        assert applied == _heads, f"应停在与脚本一致的 head 集，实际 {applied}"

        # 2) FK 靶改为 biz_projects，且不再指向 projects
        for tbl in ("context_cache", "agent_context_snapshots"):
            fks = insp.get_foreign_keys(tbl)
            proj_fks = [fk for fk in fks
                        if fk.get("constrained_columns") == ["project_id"]]
            assert len(proj_fks) == 1, f"{tbl} project_id FK 应恰 1 条，实际 {proj_fks}"
            assert proj_fks[0]["referred_table"] == "biz_projects", \
                f"{tbl} FK 应指向 biz_projects，实际 {proj_fks[0]['referred_table']}"

        # 3) 孤儿被裁剪、合法行保留
        with tmp_engine.connect() as conn:
            snap_ids = {r[0] for r in conn.execute(
                text("SELECT id FROM agent_context_snapshots")).all()}
            cache_ids = {r[0] for r in conn.execute(
                text("SELECT id FROM context_cache")).all()}
            residual = conn.execute(text(
                "SELECT COUNT(*) FROM agent_context_snapshots "
                "WHERE project_id NOT IN (SELECT id FROM biz_projects)"
            )).scalar()
            residual += conn.execute(text(
                "SELECT COUNT(*) FROM context_cache "
                "WHERE project_id NOT IN (SELECT id FROM biz_projects)"
            )).scalar()
        assert snap_ids == {2}, f"snapshot 孤儿(1)应被裁剪、合法(2)保留，实际 {snap_ids}"
        assert cache_ids == {2}, f"cache 孤儿(1)应被裁剪、合法(2)保留，实际 {cache_ids}"
        assert residual == 0, f"不应残留指向缺失父行的孤儿行，实际 {residual}"

        # 4) 表数仍 133（加列非加表）
        assert len(_biz_table_names(tmp_engine)) == EXPECTED_HEAD_TABLES


    def test_agent_task_project_fk_repoint_144006(self, tmp_url, tmp_engine):
        """agent-execution canonicalization：144006 在**已存在历史数据的库**上必须成功——
        而非让应用启动期因 ForeignKeyViolation 失败，且不删除核心审计记录。

        构造：legacy ``projects`` 有 {1,5}，``biz_projects`` 仅 {1}（canonical
        收敛后部分 legacy 项目未进入 canonical 域，id 不对齐）；``agent_tasks`` 塞
        一行孤儿（project_id=5，不在 biz_projects）与一行合法（project_id=1，
        新旧交集）。断言：迁移成功、孤儿被置 NULL（记录保留）、合法行保留、
        FK 靶改为 biz_projects、且不再残留指向缺失父行的孤儿行、表数仍 133。
        """
        from sqlalchemy import text

        cfg = _alembic_cfg_for(tmp_url)
        # 停在 144005：agent_tasks.project_id FK 仍指向 legacy projects。
        command.upgrade(cfg, "144005")

        with tmp_engine.begin() as conn:
            conn.execute(text(
                "INSERT INTO tenants (id, code, name) "
                "VALUES (1600, 'aec-t', 'AEC T')"))
            # legacy projects：id 1 与 5 都存在（旧 FK 合法）
            conn.execute(text(
                "INSERT INTO projects (id, tenant_id, name) "
                "VALUES (1, 1600, 'legacy p1'), (5, 1600, 'legacy p5')"))
            # canonical biz_projects：仅 id 1（id 5 未进入 canonical 域）
            conn.execute(text(
                "INSERT INTO biz_projects (id, tenant_id, name) "
                "VALUES (1, 1600, 'canon p1')"))
            # agent_tasks：孤儿(project_id=5) + 合法(project_id=1)。
            # 列齐全（tenant_id / agent_id / request_id 为 NOT NULL）。
            conn.execute(text(
                "INSERT INTO agent_definitions (id, tenant_id, name, enabled) "
                "VALUES (1, 1600, 'aec-agent', 1)"))
            conn.execute(text(
                "INSERT INTO agent_tasks "
                "(id, tenant_id, agent_id, project_id, request_id, status) "
                "VALUES (1, 1600, 1, 5, 'orphan-req', 'CREATED'), "
                "(2, 1600, 1, 1, 'keep-req', 'CREATED')"))

        # 升级到 head：144006 必须成功（不得 ForeignKeyViolation）。
        command.upgrade(cfg, "head")

        insp = inspect(tmp_engine)
        # 1) 版本落地
        with tmp_engine.connect() as conn:
            applied = {r[0] for r in conn.execute(
                text("SELECT version_num FROM alembic_version")).all()}
        _heads2, _anc2 = _script_heads(cfg)
        assert "144006" in _anc2, f"144006 应已应用于当前 head {sorted(_heads2)}"
        assert applied == _heads2, f"应停在与脚本一致的 head 集，实际 {applied}"

        # 2) FK 靶改为 biz_projects，且不再指向 projects
        proj_fks = [fk for fk in insp.get_foreign_keys("agent_tasks")
                    if fk.get("constrained_columns") == ["project_id"]]
        assert len(proj_fks) == 1, f"agent_tasks project_id FK 应恰 1 条，实际 {proj_fks}"
        assert proj_fks[0]["referred_table"] == "biz_projects", \
            f"FK 应指向 biz_projects，实际 {proj_fks[0]['referred_table']}"

        # 3) 孤儿被置 NULL（审计记录保留）、合法行保留、其它约束不受影响
        with tmp_engine.connect() as conn:
            orphan_pid = conn.execute(text(
                "SELECT project_id FROM agent_tasks WHERE id=1")).scalar()
            keep_pid = conn.execute(text(
                "SELECT project_id FROM agent_tasks WHERE id=2")).scalar()
            residual = conn.execute(text(
                "SELECT COUNT(*) FROM agent_tasks "
                "WHERE project_id IS NOT NULL "
                "AND project_id NOT IN (SELECT id FROM biz_projects)"
            )).scalar()
        assert orphan_pid is None, f"孤儿行 project_id 应置 NULL（记录保留），实际 {orphan_pid}"
        assert keep_pid == 1, f"合法行 project_id 应保留为 1，实际 {keep_pid}"
        assert residual == 0, f"不应残留指向缺失父行的孤儿行，实际 {residual}"

        # 4) agent_tasks 的其它约束（唯一 + 其余 FK）未被 batch 破坏
        uniques = {c["name"] for c in insp.get_unique_constraints("agent_tasks")}
        assert "uq_agent_task_tenant_request" in uniques, \
            f"唯一约束应保留，实际 {uniques}"
        fk_tables = {fk["referred_table"] for fk in insp.get_foreign_keys("agent_tasks")}
        assert {"tenants", "agent_definitions", "tenders"} <= fk_tables, \
            f"其余 FK 应保留，实际 {fk_tables}"

        # 5) 表数仍 133（加列非加表，且无表增减）
        assert len(_biz_table_names(tmp_engine)) == EXPECTED_HEAD_TABLES

        # 对称降级：回到 144005（FK 靶还原 projects，孤儿再次置 NULL）
        command.downgrade(cfg, "144005")
        # 降级后重建 inspector：Inspector 对 get_foreign_keys 有缓存，复用会读到
        # 降级前的 stale 状态（仍显示 biz_projects），必须重新反射。
        insp = inspect(tmp_engine)
        proj_fks_down = [fk for fk in insp.get_foreign_keys("agent_tasks")
                         if fk.get("constrained_columns") == ["project_id"]]
        assert proj_fks_down and proj_fks_down[0]["referred_table"] == "projects", \
            f"降级后 FK 应还原 projects，实际 {proj_fks_down}"


class TestInitDbStateMachine:
    """init_db() 四种库状态的分支选择（幂等、不删数据）。"""

    def test_fresh_db_created(self, tmp_url, tmp_engine):
        action = database.init_db(target_engine=tmp_engine)
        assert action == "created"
        assert inspect(tmp_engine).has_table("alembic_version")
        assert len(_biz_table_names(tmp_engine)) == EXPECTED_HEAD_TABLES

    def test_managed_db_upgraded(self, tmp_url, tmp_engine):
        assert database.init_db(target_engine=tmp_engine) == "created"
        # 已受 Alembic 管理：再次初始化走 upgrade（幂等升到 head）
        assert database.init_db(target_engine=tmp_engine) == "upgraded"
        assert len(_biz_table_names(tmp_engine)) == EXPECTED_HEAD_TABLES

    def test_legacy_db_stamped_without_data_loss(self, tmp_url, tmp_engine):
        # 模拟 Alembic 接管前的旧库：create_all 建表但无 alembic_version
        Base.metadata.create_all(bind=tmp_engine)
        assert not inspect(tmp_engine).has_table("alembic_version")

        action = database.init_db(target_engine=tmp_engine)
        assert action == "stamped"
        # 旧库先 stamp 到兼容基线，再执行增量迁移；不重建/不删业务数据。
        assert inspect(tmp_engine).has_table("alembic_version")
        assert len(_biz_table_names(tmp_engine)) == EXPECTED_HEAD_TABLES
        project_uniques = inspect(tmp_engine).get_unique_constraints("projects")
        assert any(set(item["column_names"]) == {"id", "tenant_id"}
                   for item in project_uniques)
        score_fks = inspect(tmp_engine).get_foreign_keys("score_items")
        assert any(fk["constrained_columns"] == ["project_id", "tenant_id"]
                   and fk["referred_table"] == "projects" for fk in score_fks)

    def test_automigrate_off_falls_back_to_create_all(self, tmp_url, tmp_engine,
                                                      monkeypatch):
        monkeypatch.setenv("BID_AUTO_MIGRATE", "0")
        action = database.init_db(target_engine=tmp_engine)
        assert action == "skipped"
        # 回退行为是裸 create_all：有业务表但不受 Alembic 管理
        assert len(_biz_table_names(tmp_engine)) == EXPECTED_HEAD_TABLES
        assert not inspect(tmp_engine).has_table("alembic_version")


class TestNoHardcodedSecrets:
    """连接串单一事实来源 = database 模块；alembic.ini 不得写死凭据。"""

    def test_ini_does_not_hardcode_connection_url(self):
        text = INI_PATH.read_text(encoding="utf-8")
        assert "postgresql://" not in text, "alembic.ini 不得硬编码 PG 连接串"
        assert "postgresql+psycopg2://" not in text
        assert "password" not in text.lower()
        # sqlalchemy.url 若存在必须留空（实际 URL 由 env.py 注入）
        for line in text.splitlines():
            stripped = line.strip()
            if stripped.startswith("sqlalchemy.url"):
                key, _, val = stripped.partition("=")
                assert val.strip() == "", f"sqlalchemy.url 必须留空，实际：{val!r}"

    def test_env_py_sources_url_from_database_module(self):
        env_py = (BACKEND_DIR / "alembic" / "env.py").read_text(encoding="utf-8")
        assert "database.SQLALCHEMY_DATABASE_URL" in env_py, (
            "env.py 必须从 database 模块取连接串（单一事实来源）"
        )
