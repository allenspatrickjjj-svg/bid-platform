"""登录端点防爆破限流（login_rate_limit + POST /api/auth/login）测试。

- 单元级：滑动窗口计数、超限 429 语义、成功清零、窗口滑动后解禁、参数边界。
- HTTP 级：经真实 FastAPI 路由验证 429 + Retry-After、失败 401、成功 200 后计数清零。
- 全部走临时内存库（与全仓测试隔离红线一致），不触真实库。
"""
from __future__ import annotations

import time

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import login_rate_limit as lrl
from config import reload_settings


@pytest.fixture(autouse=True)
def _reset_limiter():
    lrl._reset_for_tests()
    yield
    lrl._reset_for_tests()


def _set_login(monkeypatch, max_fails: int, window: int):
    monkeypatch.setenv("LOGIN_FAIL_MAX", str(max_fails))
    monkeypatch.setenv("LOGIN_WINDOW_SECONDS", str(window))
    reload_settings()


# ---------------------------------------------------------------- 单元级

def test_window_allows_until_max(monkeypatch):
    _set_login(monkeypatch, 5, 300)
    ip, u = "1.2.3.4", "alice"
    for _ in range(5):
        allowed, _ = lrl.check_login_allowed(ip, u)
        assert allowed
        lrl.record_login_failure(ip, u)
    allowed, retry_after = lrl.check_login_allowed(ip, u)
    assert not allowed
    assert retry_after > 0


def test_independent_subjects(monkeypatch):
    _set_login(monkeypatch, 2, 300)
    for _ in range(2):
        lrl.record_login_failure("1.2.3.4", "alice")
    # alice 已锁；同 IP 的 bob 不受影响，同用户名的其它 IP 也不受影响
    assert not lrl.check_login_allowed("1.2.3.4", "alice")[0]
    assert lrl.check_login_allowed("1.2.3.4", "bob")[0]
    assert lrl.check_login_allowed("9.9.9.9", "alice")[0]


def test_success_clears_window(monkeypatch):
    _set_login(monkeypatch, 2, 300)
    ip, u = "1.2.3.4", "alice"
    for _ in range(2):
        lrl.record_login_failure(ip, u)
    assert not lrl.check_login_allowed(ip, u)[0]
    lrl.clear_login_failures(ip, u)
    assert lrl.check_login_allowed(ip, u)[0]


def test_window_expiry_allows_again(monkeypatch):
    _set_login(monkeypatch, 2, 1)  # 1 秒窗口
    ip, u = "1.2.3.4", "alice"
    for _ in range(2):
        lrl.record_login_failure(ip, u)
    assert not lrl.check_login_allowed(ip, u)[0]
    time.sleep(1.1)
    assert lrl.check_login_allowed(ip, u)[0]


def test_max_floor_of_one(monkeypatch):
    # LOGIN_FAIL_MAX=0/负数 也应至少按 1 次计（防止配置把限流关掉到不可用）。
    _set_login(monkeypatch, 0, 300)
    ip, u = "1.2.3.4", "alice"
    lrl.record_login_failure(ip, u)
    assert not lrl.check_login_allowed(ip, u)[0]


# ---------------------------------------------------------------- HTTP 级（真实路由）

@pytest.fixture
def _build_client(monkeypatch, request, max_fails=3, window=300):
    """构造带真实数据库与会话的 TestClient（内存库 + StaticPool + 覆写 get_db）。

    沿用全仓 HTTP 测试标准模式：Base.metadata.create_all（不跑 Alembic），
    仅覆写 get_db 依赖，不触碰真实 bid_platform.db。
    每个测试用唯一用户名（取自测试名），彻底隔离共享进程内限流状态。
    """
    from fastapi.testclient import TestClient

    _set_login(monkeypatch, max_fails, window)
    username = "rl_" + request.node.name.split("[")[0][-12:]

    tmp_engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    from database import Base, get_db
    Base.metadata.create_all(bind=tmp_engine)
    TmpSession = sessionmaker(bind=tmp_engine)
    db = TmpSession()

    from auth import hash_password
    from models import User
    db.add(User(username=username, name="限流用户", role="member",
                title="", password_hash=hash_password("123456"),
                must_change_password=False))
    db.commit()

    import main as app_main
    app_main.app.dependency_overrides[get_db] = lambda: db
    client = TestClient(app_main.app)
    yield client, username
    app_main.app.dependency_overrides.pop(get_db, None)
    db.close()
    tmp_engine.dispose()


def test_login_429_after_max_failures(_build_client):
    c, username = _build_client
    # 前 3 次失败返回 401
    for _ in range(3):
        r = c.post("/api/auth/login", json={"username": username, "password": "wrong"})
        assert r.status_code == 401, r.text
    # 第 4 次（窗口内）→ 429 + Retry-After
    r = c.post("/api/auth/login", json={"username": username, "password": "wrong"})
    assert r.status_code == 429, r.text
    assert "retry-after" in {k.lower() for k in r.headers.keys()}


def test_login_success_resets_counter(_build_client):
    c, username = _build_client
    # 2 次失败（未达上限 3）
    for _ in range(2):
        assert c.post("/api/auth/login",
                      json={"username": username, "password": "wrong"}).status_code == 401
    # 正确口令登录成功 → 计数清零
    ok = c.post("/api/auth/login", json={"username": username, "password": "123456"})
    assert ok.status_code == 200, ok.text
    assert "token" in ok.json()
    # 清零后窗口重新累计（check 先于记录失败）：再失败 3 次仍 401
    # （第 3 次 check 时计数 2 < 3，允许→记录→401），第 4 次 check 时计数 3 → 429，
    # 证明成功登录确实重置了计数（否则累计 5 次早已 429）。
    for _ in range(3):
        assert c.post("/api/auth/login",
                      json={"username": username, "password": "wrong"}).status_code == 401
    r = c.post("/api/auth/login", json={"username": username, "password": "wrong"})
    assert r.status_code == 429, r.text
