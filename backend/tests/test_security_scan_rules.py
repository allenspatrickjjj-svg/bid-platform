"""BP-SEC-POLICY-17 — 静态安全规则自测（正向 / 合法 / 边界 / 历史回归 / 误报）。"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
import security_scan as scan  # noqa: E402


def rules_of(src: str, filename: str = "routers/demo.py") -> list[str]:
    findings, _ = scan.scan_source(src, filename)
    return [f.rule for f in findings]


# ---------------------------------------------------------------- SEC-CI-001
VIOLATION_001 = '''
@router.post("/things")
def create_thing(payload: dict = Body(...), db: Session = Depends(get_db),
                 user=Depends(require_password_current)):
    return svc.create(db, payload.get("tenant_id"), payload.get("name"))
'''

LEGAL_001 = '''
@router.post("/things")
def create_thing(payload: dict = Body(...), db: Session = Depends(get_db),
                 user=Depends(require_password_current)):
    tenant_id = resolve_tenant_for_user(db, user.id, payload.get("tenant_id"))
    _require_project_permission(db, user, tenant_id, "project.write")
    return svc.create(db, tenant_id, payload.get("name"))
'''


class TestRule001:
    def test_violation_detected(self):
        assert "SEC-CI-001" in rules_of(VIOLATION_001)

    def test_legal_code_clean(self):
        assert "SEC-CI-001" not in rules_of(LEGAL_001)

    def test_bound_tenant_clean(self):
        src = '''
@router.post("/things")
def create_thing(tenant_id: int = Depends(require_legacy_tenant), db: Session = Depends(get_db)):
    return svc.create(db, tenant_id)
'''
        assert "SEC-CI-001" not in rules_of(src)

    def test_local_wrapper_counts_as_resolution(self):
        """历史误报：v11 用 _tenant() 包装 resolve，不应报。"""
        src = '''
def _tenant(db, user, requested):
    return resolve_tenant_for_user(db, user.id, requested)

@router.post("/x")
def h(payload: dict = Body(...), db: Session = Depends(get_db), user=Depends(require_password_current)):
    tid = _tenant(db, user, payload.get("tenant_id"))
    return svc(db, tid)
'''
        assert "SEC-CI-001" not in rules_of(src)


# ---------------------------------------------------------------- SEC-CI-002
VIOLATION_002 = '''
from fastapi import Query
@router.get("/solutions/{sid}/chapters")
def list_chapters(sid: int, tenant_id: int = Query(...), db: Session = Depends(get_db)):
    s = get_solution(db, sid)
    if s.tenant_id != tenant_id:
        raise CrossTenantError()
    return db.query(SolutionChapter).filter_by(solution_id=sid, tenant_id=tenant_id).all()
'''

LEGAL_002 = '''
from fastapi import Query
@router.get("/solutions/{sid}/chapters")
def list_chapters(sid: int, tenant_id: int = Query(...), db: Session = Depends(get_db),
                  user=Depends(require_password_current)):
    tenant_id = resolve_tenant_for_user(db, user.id, tenant_id)
    return db.query(SolutionChapter).filter_by(solution_id=sid, tenant_id=tenant_id).all()
'''


class TestRule002:
    def test_historical_root_cause_detected(self):
        """POLICY-11/12 的原始根因必须被识别。"""
        assert "SEC-CI-002" in rules_of(VIOLATION_002)

    def test_fixed_pattern_clean(self):
        assert "SEC-CI-002" not in rules_of(LEGAL_002)

    def test_path_param_not_flagged(self):
        """历史误报：tenant_id 是路径参数时不应触发。"""
        src = '''
@router.get("/tenants/{tenant_id}/ai/metrics")
def metrics(tenant_id: int, window: int = Query(1440), db: Session = Depends(get_db)):
    return db.query(X).filter_by(tenant_id=tenant_id).all()
'''
        assert "SEC-CI-002" not in rules_of(src)


# ---------------------------------------------------------------- SEC-CI-003
class TestRule003:
    def test_numeric_default_detected(self):
        src = '''
@router.post("/d")
def h(payload: dict = Body(...), db: Session = Depends(get_db)):
    tenant_id = payload.get("tenant_id", 1)
    return svc(db, tenant_id)
'''
        assert "SEC-CI-003" in rules_of(src)

    def test_none_default_clean(self):
        src = '''
@router.post("/d")
def h(payload: dict = Body(...), db: Session = Depends(get_db), user=Depends(require_password_current)):
    tenant_id = resolve_tenant_for_user(db, user.id, payload.get("tenant_id"))
    return svc(db, tenant_id)
'''
        assert "SEC-CI-003" not in rules_of(src)

    def test_zero_default_detected(self):
        src = '''
@router.post("/d")
def h(payload: dict = Body(...), db: Session = Depends(get_db)):
    return svc(db, payload.get("tenant_id", 0))
'''
        assert "SEC-CI-003" in rules_of(src)


# ---------------------------------------------------------------- SEC-CI-004/005
class TestRule004and005:
    def test_optional_auth_write_detected(self):
        src = '''
@router.post("/w")
def h(payload: dict = Body(...), db: Session = Depends(get_db),
      user=Depends(get_optional_current_user)):
    db.add(X()); db.commit()
    return {}
'''
        assert "SEC-CI-004" in rules_of(src)

    def test_write_without_permission_detected(self):
        src = '''
@router.post("/w")
def h(payload: dict = Body(...), db: Session = Depends(get_db),
      tenant_id: int = Depends(require_legacy_tenant)):
    db.add(X()); db.commit()
    return {}
'''
        assert "SEC-CI-005" in rules_of(src)

    def test_read_without_permission_clean(self):
        src = '''
@router.get("/r")
def h(db: Session = Depends(get_db), tenant_id: int = Depends(require_legacy_tenant)):
    return db.query(X).all()
'''
        assert "SEC-CI-005" not in rules_of(src)

    def test_disabled_endpoint_exception(self):
        src = '''
@router.post("/gone")
def h(payload: dict = Body(...), db: Session = Depends(get_db)):
    raise HTTPException(403, "已停用")
'''
        assert "SEC-CI-005" not in rules_of(src)


# ---------------------------------------------------------------- 例外登记
class TestExceptions:
    def test_auth_login_is_excused(self):
        src = '''
@router.post("/login")
def login(payload: dict = Body(...), db: Session = Depends(get_db)):
    db.add(SessionToken()); db.commit()
    return {}
'''
        assert rules_of(src, "routers/auth.py") == []

    def test_exception_registry_non_empty(self):
        assert scan.EXCEPTIONS, "例外表不能为空"
