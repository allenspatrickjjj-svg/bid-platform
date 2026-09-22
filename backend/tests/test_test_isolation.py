"""V1.0-05 — 测试隔离红线：测试不得触碰（更不得清空）真实数据库。

【真实缺陷】``test_tenant.py`` / ``test_rbac.py`` 曾对 ``database.engine``
（真实 ``bid_platform.db``）执行 ``Base.metadata.drop_all(bind=engine)``：
跑一次完整回归就会把真实库清空。这也解释了历史现象「真实 db 一直是 0 表」。

【升级：默认 pytest 运行在独立临时库】
仅靠「跑完再检查真实库还在」是事后检测。更严格的做法是让测试会话**根本不
使用开发库**：conftest 在导入任何应用模块之前把 ``DATABASE_URL`` 指向会话级
临时库，``init_db()`` 因此只初始化临时库。

本文件提供三道防线：
1. 静态扫描：任何测试模块都不得把真实 engine 绑到 create_all/drop_all。
2. 运行期断言：默认 pytest 使用的必须是已初始化的**独立**测试库，且绝不是开发库。
3. 开发库零变更守卫：会话全程比对开发库 mtime / sha256 / schema / 行数。
"""
from __future__ import annotations

import re
from pathlib import Path

from sqlalchemy import inspect

import database


TESTS_DIR = Path(__file__).resolve().parent

# 把真实 engine 绑定到 create_all / drop_all 的写法（历史事故写法）
FORBIDDEN = re.compile(r"(create_all|drop_all)\s*\(\s*bind\s*=\s*engine\s*\)")


class TestNoRealEngineMutation:

    def test_no_test_binds_real_engine(self):
        """静态扫描：测试模块不得对 engine 建表/清库。"""
        offenders = []
        for f in sorted(TESTS_DIR.glob("test_*.py")):
            if f.name == Path(__file__).name:
                continue
            text = f.read_text(encoding="utf-8")
            for lineno, line in enumerate(text.splitlines(), 1):
                if FORBIDDEN.search(line):
                    offenders.append(f"{f.name}:{lineno}: {line.strip()}")
        assert not offenders, "测试触碰数据库引擎：\n" + "\n".join(offenders)

    def test_tests_do_not_import_engine(self):
        """测试模块不得从 database 导入 engine（只允许 Base / get_db 等）。"""
        offenders = []
        for f in sorted(TESTS_DIR.glob("test_*.py")):
            if f.name == Path(__file__).name:
                continue
            for lineno, line in enumerate(f.read_text(encoding="utf-8").splitlines(), 1):
                if re.match(r"\s*from\s+database\s+import\s+", line) and "engine" in line:
                    offenders.append(f"{f.name}:{lineno}: {line.strip()}")
        assert not offenders, "测试导入 engine：\n" + "\n".join(offenders)


class TestRealDatabaseSurvives:
    """独立测试库守卫：默认 pytest 必须跑在**不是开发库**的库上。

    原语义「经历所有测试后真实库的表必须还在」升级为：独立临时测试库已正确
    初始化，且 engine 绝不指向开发库 ``backend/bid_platform.db``。
    """

    def test_test_db_is_initialized(self, isolated_test_database):
        tables = inspect(database.engine).get_table_names()
        assert tables, "独立临时测试库未初始化 —— 测试会话缺少可用 schema"

    def test_test_db_is_not_dev_db(self, isolated_test_database, dev_db_path, test_db_path):
        assert str(dev_db_path) != str(test_db_path)
        assert str(dev_db_path) not in isolated_test_database["engine_url"]
        assert database.engine.url.database != str(dev_db_path)

    def test_dev_db_path_is_project_db(self):
        # DB_PATH 常量恒指向项目开发库；隔离由 engine URL 决定，不是常量。
        assert database.DB_PATH.endswith("bid_platform.db")


class TestDevDatabaseIsolation:
    """回归守卫：默认 pytest 无法变更开发库。"""

    def test_dev_db_path_is_not_test_db_path(self, dev_db_path, test_db_path,
                                             isolated_test_database):
        assert str(dev_db_path) != str(test_db_path)
        assert "bid_platform.db" not in isolated_test_database["test_db_path"]
        assert "test.db" not in str(dev_db_path)

    def test_default_pytest_cannot_mutate_dev_db(self, dev_db_path, dev_db_snapshot,
                                                 fingerprint_db):
        current = fingerprint_db(dev_db_path)
        assert current == dev_db_snapshot, (
            "开发库在测试会话中被改动 —— 默认 pytest 不得触碰开发库")

    def test_dev_db_mtime_and_hash_unchanged(self, dev_db_path, dev_db_snapshot,
                                             fingerprint_db):
        current = fingerprint_db(dev_db_path)
        if not dev_db_snapshot["exists"]:
            # CI 全新 checkout：开发库本就不存在。更强的断言是「测试绝不能顺带建库」。
            assert not current["exists"], "默认 pytest 不得初始化/创建开发库"
            return
        assert current["exists"], "开发库被删除"
        assert current["mtime_ns"] == dev_db_snapshot["mtime_ns"], "开发库 mtime 被改动"
        assert current["sha256"] == dev_db_snapshot["sha256"], "开发库字节内容被改动"

    def test_dev_db_schema_and_data_unchanged(self, dev_db_path, dev_db_snapshot,
                                              fingerprint_db):
        current = fingerprint_db(dev_db_path)
        if not dev_db_snapshot["exists"]:
            assert not current["exists"], "默认 pytest 不得初始化/创建开发库"
            return
        assert current["schema"] == dev_db_snapshot["schema"], "开发库 schema 被改动"
        assert current["counts"] == dev_db_snapshot["counts"], "开发库数据行数被改动"
