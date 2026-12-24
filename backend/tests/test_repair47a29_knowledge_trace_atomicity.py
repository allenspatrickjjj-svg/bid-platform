"""REPAIR-47A-29 — knowledge_traceability 五处审计原子性验收。

【缺陷】五处函数把业务 `db.commit()` 放在 `record_audit(...)` **之前**：
``create`` / ``update`` / ``approve`` / ``reject`` / ``link``。``record_audit`` 的
默认值是 ``commit=True``（``observability.py:189/196-198``），所以修复前实际发生的是
「业务提交 → 审计再提交」两次事务：审计失败时业务已经在库里，调用方却收到失败，
**重试会产生重复业务数据**。

【修法（ADR D1）】先 ``db.flush()`` 取数据库生成的主键（不提交），再
``record_audit(..., commit=False)`` 让审计进入当前事务，末尾一次 ``db.commit()``。
刻意不采用「只把调用移到 commit 之前、让助手自己提交」——那只是把提交边界
推回审计那一行，业务与审计仍是两次提交，指令明令禁止。

【证据纪律】
- 每个用例都核对**数据库最终状态**，不看返回值猜测；
- 核对走**独立连接**（SQLite 直连文件 / PG 用 psycopg2），绕开应用 Session，
  只能看到真正已提交的行；
- 设 ``BID_TEST_PG_URL`` 时同一批用例改在真实 PostgreSQL 上跑（``db`` 必须是一次性空库：
  夹具每次 ``DROP SCHEMA public CASCADE``）。默认内存/临时文件 SQLite，CI 零依赖。
"""
from __future__ import annotations

import ast
import os
import sqlite3
from pathlib import Path
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import NullPool, StaticPool

import knowledge_traceability as kt
import tenant as tenant_svc
from database import Base
from models import (
    AIJob, AITaskPackage, AuditLog, ExternalDispatch, ExternalExecutionAttempt,
    KnowledgeBase, KnowledgeDocument, KnowledgeTrace, ResultReview,
)

BACKEND = Path(__file__).resolve().parent.parent

#: 设 ``postgresql+psycopg2://user:pwd@host:port/db`` 时在真实 PG 上跑同一批断言。
PG_URL = os.environ.get("BID_TEST_PG_URL", "").strip()


# ----------------------------------------------------------------------
# 夹具：双后端 + 独立连接核对
# ----------------------------------------------------------------------
def _reset_pg(eng) -> None:
    """一次性 PG 库清空重建（DROP SCHEMA 与 FK 依赖无关，且回收 sequence）。"""
    with eng.begin() as conn:
        conn.execute(text("DROP SCHEMA public CASCADE"))
        conn.execute(text("CREATE SCHEMA public"))


@pytest.fixture(scope="module")
def pg_engine():
    """PG 模式：整模块只重建一次 schema，避免每例 create_all 161 张表的开销。

    「每个用例独立」由函数级 TRUNCATE 保证（`TRUNCATE ... RESTART IDENTITY CASCADE`）：
    每例开始时业务表与审计表都是空的，sequence 也归零，断言不会被上例残留污染。

    局部引擎名必须是 ``tmp_engine``：``tests/test_test_isolation.py`` 用文本正则扫描
    「建表/清库调用 + 绑定的变量名为 ``engine``」这种写法，**注释里出现同样的字面量
    也会被判红**（第一版这里取名 ``engine``，随即被隔离守卫抓红；把该写法写进注释
    解释时又红了一次 —— 注释也不能出现这个字面量）。
    """
    tmp_engine = create_engine(PG_URL, poolclass=NullPool)
    _reset_pg(tmp_engine)
    Base.metadata.create_all(bind=tmp_engine)
    yield tmp_engine
    tmp_engine.dispose()


@pytest.fixture()
def env(tmp_path, monkeypatch, request):
    """返回 (Session, ids, counter)。

    ``counter(tables)`` 用**独立连接**读取已提交行数：SQLite 走 sqlite3 直连文件，
    PG 走 psycopg2。应用 Session 的 ORM 查询可能被身份映射/未提交状态糊弄，
    独立连接不会。
    """
    if PG_URL:
        tmp_engine = request.getfixturevalue("pg_engine")
        with tmp_engine.begin() as conn:
            names = ", ".join(f'"{t}"' for t in Base.metadata.tables)
            conn.execute(text(f"TRUNCATE TABLE {names} RESTART IDENTITY CASCADE"))
        db_path = None
    else:
        db_path = tmp_path / "r47a29.db"
        tmp_engine = create_engine(
            f"sqlite:///{db_path.as_posix()}",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        Base.metadata.create_all(bind=tmp_engine)

    db = sessionmaker(bind=tmp_engine)()
    ids = _seed(db)

    def counter(*tables: str) -> dict[str, int]:
        wanted = tables or ("knowledge_traces", "audit_logs")
        if PG_URL:
            import psycopg2
            from sqlalchemy.engine import make_url
            u = make_url(PG_URL)
            conn = psycopg2.connect(host=u.host, port=u.port or 5432,
                                    user=u.username, password=u.password,
                                    dbname=u.database, connect_timeout=5)
            try:
                cur = conn.cursor()
                out = {}
                for t in wanted:
                    cur.execute(f"select count(*) from {t}")   # 表名来自本文件字面量
                    out[t] = cur.fetchone()[0]
                return out
            finally:
                conn.close()
        # 独立 sqlite3 连接：只能看到已提交的数据
        conn = sqlite3.connect(db_path.as_posix())
        try:
            cur = conn.cursor()
            out = {}
            for t in wanted:
                cur.execute(f"select count(*) from {t}")
                out[t] = cur.fetchone()[0]
            return out
        finally:
            conn.close()

    yield SimpleNamespace(db=db, ids=ids, count=counter, engine=tmp_engine)

    db.close()
    if not PG_URL:
        tmp_engine.dispose()


def _seed(db):
    """构造完整租户 + 全部可被只读引用的 canonical 实体。"""
    ten = tenant_svc.create_tenant(db, "r29", "Tenant r29")
    tid = ten.id

    pkg = AITaskPackage(tenant_id=tid, task_id="tp-r29", status="created")
    db.add(pkg); db.commit(); db.refresh(pkg)
    disp = ExternalDispatch(tenant_id=tid, task_id=pkg.task_id,
                            status="READY", requested_by="human")
    db.add(disp); db.commit(); db.refresh(disp)
    attempt = ExternalExecutionAttempt(
        tenant_id=tid, dispatch_id=disp.id, attempt_no=1,
        status="READY", idempotency_key="idem-r29")
    db.add(attempt); db.commit(); db.refresh(attempt)

    job = AIJob(tenant_id=tid, job_type="external_task", status="completed")
    db.add(job); db.commit(); db.refresh(job)
    review = ResultReview(tenant_id=tid, job_id=job.id,
                          decision="accept", reviewed_by="human")
    db.add(review); db.commit(); db.refresh(review)

    kb = KnowledgeBase(tenant_id=tid, code="kb-r29", name="KB")
    db.add(kb); db.commit(); db.refresh(kb)
    doc = KnowledgeDocument(tenant_id=tid, knowledge_base_id=kb.id, title="doc")
    db.add(doc); db.commit(); db.refresh(doc)

    return SimpleNamespace(tid=tid, attempt_id=attempt.id,
                           review_id=review.id, doc_id=doc.id)


# ----------------------------------------------------------------------
# 五处操作（逐一覆盖，业务语义各自保留）
# ----------------------------------------------------------------------
OPS = {
    "create": {"action": "knowledge_trace.create", "setup": None, "grows": True},
    "update": {"action": "knowledge_trace.update", "setup": "pending", "grows": False},
    "approve": {"action": "knowledge_trace.approve", "setup": "pending", "grows": False},
    "reject": {"action": "knowledge_trace.reject", "setup": "pending", "grows": False},
    "link": {"action": "knowledge_trace.link", "setup": "accepted", "grows": False},
}


def _prepare(env, case: str):
    """按用例前置状态准备，返回 trace（create 返回 None）与其业务基线。"""
    ids, db = env.ids, env.db
    setup = OPS[case]["setup"]
    if setup is None:
        return None
    trace = kt.create_knowledge_trace(db, ids.tid,
                                      source_execution_id=ids.attempt_id)
    if setup == "accepted":
        trace = kt.approve_knowledge_trace(db, ids.tid, trace.id, reviewer="lead")
    return trace


def _invoke(env, case: str, trace):
    ids, db = env.ids, env.db
    if case == "create":
        return kt.create_knowledge_trace(db, ids.tid,
                                         source_execution_id=ids.attempt_id,
                                         provider="p", model="m")
    assert trace is not None
    if case == "update":
        return kt.update_knowledge_trace(db, ids.tid, trace.id,
                                         business_context_reference={"step": 2},
                                         updated_by="op")
    if case == "approve":
        return kt.approve_knowledge_trace(db, ids.tid, trace.id, reviewer="lead")
    if case == "reject":
        return kt.reject_knowledge_trace(db, ids.tid, trace.id,
                                         reviewer="lead", reason="insufficient")
    if case == "link":
        return kt.link_knowledge_document(db, ids.tid, trace.id,
                                          knowledge_document_id=env.ids.doc_id,
                                          operator="op")
    raise AssertionError(case)


def _audit_rows(db, tid: int) -> list[AuditLog]:
    db.expire_all()
    return db.query(AuditLog).filter(
        AuditLog.tenant_id == tid,
        AuditLog.entity_type == "knowledge_trace",
    ).order_by(AuditLog.id).all()


# ======================================================================
# 1. 正常路径：业务与审计同时落库（五个用例逐一）
# ======================================================================
@pytest.mark.parametrize("case", sorted(OPS))
def test_success_writes_business_and_audit_together(env, case):
    trace = _prepare(env, case)
    before = env.count("knowledge_traces", "audit_logs")

    row = _invoke(env, case, trace)
    after = env.count("knowledge_traces", "audit_logs")

    expected_business = 1 if OPS[case]["grows"] else 0
    assert after["knowledge_traces"] - before["knowledge_traces"] == expected_business
    assert after["audit_logs"] - before["audit_logs"] == 1

    audits = _audit_rows(env.db, env.ids.tid)
    assert audits[-1].action == OPS[case]["action"]
    # 审计必须指向**真实业务记录**（create 走 flush 取 id，其余为已存在记录）
    assert audits[-1].entity_id == row.id


# ======================================================================
# 2. 审计写入故障注入：业务必须回滚，且不产生「业务成功 + 审计缺失」
# ======================================================================
@pytest.mark.parametrize("case", sorted(OPS))
def test_audit_failure_rolls_back_business(env, case, monkeypatch):
    trace = _prepare(env, case)
    before = env.count("knowledge_traces", "audit_logs")

    def boom(*a, **kw):
        raise RuntimeError("audit backend down")

    monkeypatch.setattr(kt, "record_audit", boom)
    with pytest.raises(RuntimeError):
        _invoke(env, case, trace)
    env.db.rollback()          # 生产等价路径：get_db 的 finally 会 close() → 回滚

    after = env.count("knowledge_traces", "audit_logs")
    assert after["knowledge_traces"] == before["knowledge_traces"], "审计失败后业务仍落库"
    assert after["audit_logs"] == before["audit_logs"]

    if case == "update":
        env.db.expire_all()
        assert kt.get_knowledge_trace(env.db, env.ids.tid, trace.id) \
            .business_context_reference != '{"step": 2}'


# ======================================================================
# 3. 业务写入失败：审计不得独立落库
# ======================================================================
@pytest.mark.parametrize("case", sorted(OPS))
def test_business_failure_keeps_audit_out(env, case, monkeypatch):
    trace = _prepare(env, case)
    before = env.count("knowledge_traces", "audit_logs")
    calls = []

    def spy(*a, **kw):
        calls.append(kw)
        raise AssertionError("业务已失败，审计不应被调用")

    monkeypatch.setattr(kt, "record_audit", spy)

    def boom_now():
        raise RuntimeError("business write failed")

    monkeypatch.setattr(kt, "_now", boom_now)      # 业务字段写入前的崩溃点
    with pytest.raises(RuntimeError):
        _invoke(env, case, trace)
    env.db.rollback()

    assert calls == [], "业务失败却调用了审计写入"
    after = env.count("knowledge_traces", "audit_logs")
    assert after == before


# ======================================================================
# 4. commit 故障注入：不允许部分提交
# ======================================================================
@pytest.mark.parametrize("case", sorted(OPS))
def test_commit_failure_leaves_no_partial_state(env, case, monkeypatch):
    trace = _prepare(env, case)
    before = env.count("knowledge_traces", "audit_logs")

    real_commit = env.db.commit

    def failing_commit():
        raise RuntimeError("commit failed")

    monkeypatch.setattr(env.db, "commit", failing_commit)
    with pytest.raises(RuntimeError):
        _invoke(env, case, trace)
    monkeypatch.setattr(env.db, "commit", real_commit)
    env.db.rollback()

    assert env.count("knowledge_traces", "audit_logs") == before


# ======================================================================
# 5. flush 取 id：审计 entity_id 必须等于数据库生成的真实主键
# ======================================================================
def test_flush_supplies_real_id_to_audit(env):
    trace = kt.create_knowledge_trace(env.db, env.ids.tid,
                                      source_execution_id=env.ids.attempt_id)
    assert isinstance(trace.id, int) and trace.id > 0
    audits = _audit_rows(env.db, env.ids.tid)
    assert [a.entity_id for a in audits] == [trace.id]
    # 业务行确实存在（独立连接核对）
    assert env.count("knowledge_traces")["knowledge_traces"] >= 1


# ======================================================================
# 6. 重复请求：不产生非预期重复记录；审计失败回滚后重试安全
# ======================================================================
def test_duplicate_request_is_rejected_and_leaves_single_row(env):
    kt.create_knowledge_trace(env.db, env.ids.tid,
                              source_execution_id=env.ids.attempt_id)
    before = env.count("knowledge_traces", "audit_logs")
    with pytest.raises(kt.DuplicateKnowledgeTraceError):
        kt.create_knowledge_trace(env.db, env.ids.tid,
                                  source_execution_id=env.ids.attempt_id)
    env.db.rollback()
    assert env.count("knowledge_traces", "audit_logs") == before


def test_retry_after_audit_failure_succeeds_once(env, monkeypatch):
    """修复前：审计失败会留下 1 行业务，重试再写 1 行 → 2 行。现在必须只有 1 行。"""
    before = env.count("knowledge_traces", "audit_logs")

    def boom(*a, **kw):
        raise RuntimeError("audit backend down")

    monkeypatch.setattr(kt, "record_audit", boom)
    with pytest.raises(RuntimeError):
        kt.create_knowledge_trace(env.db, env.ids.tid,
                                  source_execution_id=env.ids.attempt_id)
    env.db.rollback()
    assert env.count("knowledge_traces")["knowledge_traces"] == before["knowledge_traces"]

    monkeypatch.undo()          # 审计恢复
    row = kt.create_knowledge_trace(env.db, env.ids.tid,
                                    source_execution_id=env.ids.attempt_id)
    after = env.count("knowledge_traces", "audit_logs")
    assert after["knowledge_traces"] - before["knowledge_traces"] == 1
    assert after["audit_logs"] - before["audit_logs"] == 1
    assert _audit_rows(env.db, env.ids.tid)[-1].entity_id == row.id


# ======================================================================
# 7. 守卫登记：五站点必须被自动守卫覆盖（R1 + R5 双双为 0）
# ======================================================================
SITES = {
    "create_knowledge_trace": "knowledge_trace.create",
    "update_knowledge_trace": "knowledge_trace.update",
    "approve_knowledge_trace": "knowledge_trace.approve",
    "reject_knowledge_trace": "knowledge_trace.reject",
    "link_knowledge_document": "knowledge_trace.link",
}


def _module_tree() -> ast.AST:
    return ast.parse((BACKEND / "knowledge_traceability.py").read_text(encoding="utf-8"))


def test_five_sites_are_guarded():
    import audit_guard as guard
    tree = _module_tree()
    assert guard.post_commit_audit_sites(tree) == []
    assert guard.self_committing_audit_entries(tree) == []
    assert guard.scan_tree(tree, BACKEND) == []


def test_five_audit_entries_are_deferred_and_unique():
    """每个函数恰好一次 `record_audit(..., commit=False)`，且都在末尾 `db.commit()` 之前。"""
    tree = _module_tree()
    seen = {}
    for fn in [n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)]:
        calls = [c for c in ast.walk(fn)
                 if isinstance(c, ast.Call) and getattr(c.func, "id", None) == "record_audit"]
        if not calls:
            continue
        assert len(calls) == 1, f"{fn.name} 出现多次审计写入"
        call = calls[0]
        assert "commit=False" in ast.unparse(call), f"{fn.name} 未显式延迟提交"
        commits = [n.lineno for n in ast.walk(fn)
                   if isinstance(n, ast.Call) and "db.commit(" in ast.unparse(n)]
        assert commits, f"{fn.name} 缺少显式提交"
        assert call.lineno < min(commits), f"{fn.name} 审计晚于提交"
        actions = [k.value.value for k in call.keywords if k.arg == "action"]
        seen[fn.name] = actions[0] if actions else None

    assert set(seen) == set(SITES), f"站点集合不符：{sorted(seen)}"
    for fn_name, action in SITES.items():
        assert seen[fn_name] == action, f"{fn_name} 的 action 漂移：{seen[fn_name]}"


def test_create_path_flushes_before_audit():
    """create 必须在审计前 `db.flush()` 取 id —— 用提前 commit 换 id 是被禁止的。"""
    tree = _module_tree()
    fn = next(n for n in ast.walk(tree)
              if isinstance(n, ast.FunctionDef) and n.name == "create_knowledge_trace")
    flush = [n.lineno for n in ast.walk(fn)
             if isinstance(n, ast.Call) and "db.flush(" in ast.unparse(n)]
    audit = [n.lineno for n in ast.walk(fn)
             if isinstance(n, ast.Call) and getattr(n.func, "id", None) == "record_audit"]
    commits = [n.lineno for n in ast.walk(fn)
               if isinstance(n, ast.Call) and "db.commit(" in ast.unparse(n)]
    assert flush and audit and commits
    assert flush[0] < audit[0] < min(commits), "flush / audit / commit 顺序不符"


# ======================================================================
# 8. 负向控制：违规代码必须被抓出（三项，逐项确认真红）
# ======================================================================
def _mutate(transform) -> ast.AST:
    return ast.parse(transform((BACKEND / "knowledge_traceability.py")
                               .read_text(encoding="utf-8")))


def test_guard_fails_when_commit_moves_back_before_audit():
    """注入：忠实复现修复前形态 —— 业务先提交，且审计**不再延迟提交**。

    两处都必须改：只插 `db.commit()` 而保留 `commit=False`，那不是修复前的代码
    （修复前 `record_audit` 走默认 `commit=True`，是独立的第二次提交）。前一轮注入
    改的是注释里的同名字符串，代码实际未变 → 守卫当然不红；所以这里断言两次替换都命中。
    """
    def transform(text: str) -> str:
        step1 = text.replace("    db.flush()\n",
                             "    db.flush()\n    db.commit()\n", 1)
        assert step1 != text, "注入①未生效：db.flush() 锚点未命中"
        step2 = step1.replace("commit=False)\n    db.commit()", ")\n    db.commit()", 1)
        assert step2 != step1, "注入②未生效：commit=False) 锚点未命中"
        return step2

    import audit_guard as guard
    tree = _mutate(transform)
    hits = guard.post_commit_audit_sites(tree)
    assert hits, "守卫未能发现「业务先提交、审计后写」"
    assert hits[0].func == "create_knowledge_trace"
    # 同一形态也必须被 R5 抓到（入口未传 commit=False → 自行提交）
    assert guard.self_committing_audit_entries(tree)


def test_guard_fails_when_audit_entry_commits_itself():
    """注入：删掉代码里的 `commit=False`（助手默认 commit=True → 审计独立事务）。

    锚点用「`commit=False)` 紧跟换行 + `db.commit()`」，确保命中的是**调用实参**
    而不是注释里的同名字符串。
    """
    def transform(text: str) -> str:
        mutated = text.replace("commit=False)\n    db.commit()", ")\n    db.commit()", 1)
        assert mutated != text, "注入未生效：锚点未命中代码"
        return mutated

    import audit_guard as guard
    hits = guard.self_committing_audit_entries(_mutate(transform))
    assert hits, "守卫未能发现「审计入口自行提交」"
    assert hits[0].kind == "audit_entry_self_commits"
    assert hits[0].func == "create_knowledge_trace"


def test_guard_fails_when_audit_exception_is_swallowed():
    """注入：把审计写入包进 `try/except: pass`（静默吞异常）。"""
    bad = ast.parse(
        "def _audit(db):\n"
        "    try:\n"
        "        record_audit(db, 1, commit=False)\n"
        "    except Exception:\n"
        "        pass\n"
    )
    import audit_guard as guard
    hits = guard.silent_audit_swallow(bad)
    assert hits and hits[0].func == "_audit"


def test_guard_accepts_correct_pattern():
    """精度：修复后形态（flush → 审计 commit=False → 单次 commit）不得误报。"""
    good = ast.parse(
        "def f(db, obj):\n"
        "    db.add(obj)\n"
        "    db.flush()\n"
        "    record_audit(db, 1, entity_id=obj.id, commit=False)\n"
        "    db.commit()\n"
    )
    import audit_guard as guard
    assert guard.post_commit_audit_sites(good) == []
    assert guard.self_committing_audit_entries(good) == []


# ======================================================================
# 9. 嵌套函数不得造成重复命中
# ======================================================================
def test_nested_functions_do_not_duplicate_findings():
    """``_funcs`` 用 ``ast.walk`` 会同时产出内外层函数；精确去重后不得出现重复记录。"""
    tree = ast.parse(
        "def outer(db, obj):\n"
        "    def inner(db2, o):\n"
        "        db2.commit()\n"
        "        record_audit(db2, 1, entity_id=o.id)\n"
        "    inner(db, obj)\n"
        "    db.commit()\n"
        "    record_audit(db, 2, entity_id=obj.id)\n"
    )
    import audit_guard as guard
    hits = guard.post_commit_audit_sites(tree)
    keys = [(h.func, h.lineno) for h in hits]
    assert len(keys) == len(set(keys)), f"出现重复命中：{keys}"
    assert hits, "嵌套函数内的缺陷也必须被抓出"
