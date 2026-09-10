"""V1.0-05 — 测试隔离红线：测试不得触碰（更不得清空）真实数据库。

【真实缺陷】``test_tenant.py`` / ``test_rbac.py`` 曾对 ``database.engine``
（真实 ``bid_platform.db``）执行 ``Base.metadata.drop_all(bind=engine)``：
跑一次完整回归就会把真实库清空。这也解释了历史现象「真实 db 一直是 0 表」。

修复后本文件提供两道防线：
1. 静态扫描：任何测试模块都不得把真实 engine 绑到 create_all/drop_all。
2. 运行期断言：本模块（按字母序在 test_tenant/test_rbac 之后执行）启动时，
   真实库必须仍有表 —— 若被清库立即失败。
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest
from sqlalchemy import inspect

import database


TESTS_DIR = Path(__file__).resolve().parent

# 把真实 engine 绑定到 create_all / drop_all 的写法（历史事故写法）
FORBIDDEN = re.compile(r"(create_all|drop_all)\s*\(\s*bind\s*=\s*engine\s*\)")


class TestNoRealEngineMutation:

    def test_no_test_binds_real_engine(self):
        """静态扫描：测试模块不得对真实 engine 建表/清库。"""
        offenders = []
        for f in sorted(TESTS_DIR.glob("test_*.py")):
            if f.name == Path(__file__).name:
                continue
            text = f.read_text(encoding="utf-8")
            for lineno, line in enumerate(text.splitlines(), 1):
                if FORBIDDEN.search(line):
                    offenders.append(f"{f.name}:{lineno}: {line.strip()}")
        assert not offenders, "测试触碰真实数据库引擎：\n" + "\n".join(offenders)

    def test_tests_do_not_import_real_engine(self):
        """测试模块不得从 database 导入真实 engine（只允许 Base / get_db 等）。"""
        offenders = []
        for f in sorted(TESTS_DIR.glob("test_*.py")):
            if f.name == Path(__file__).name:
                continue
            for lineno, line in enumerate(f.read_text(encoding="utf-8").splitlines(), 1):
                if re.match(r"\s*from\s+database\s+import\s+", line) and "engine" in line:
                    offenders.append(f"{f.name}:{lineno}: {line.strip()}")
        assert not offenders, "测试导入真实 engine：\n" + "\n".join(offenders)


class TestRealDatabaseSurvives:

    def test_real_db_still_has_tables(self):
        """运行期：经历前面所有测试后，真实库的表必须还在。

        真实库的初始化由 conftest 的会话级 fixture 在会话开始时完成
        （等价于应用启动，V1.0-38 起建表只发生在 ASGI lifespan）。
        因此若此处为空，说明有测试清了真实库。
        """
        import main  # noqa: F401  —— 断言 main 仍可导入且无顶层迁移副作用
        tables = inspect(database.engine).get_table_names()
        assert tables, (
            "真实数据库 bid_platform.db 被清空 —— 测试不得对真实 engine 执行 drop_all"
        )

    def test_real_db_path_is_project_db(self):
        assert database.DB_PATH.endswith("bid_platform.db")
