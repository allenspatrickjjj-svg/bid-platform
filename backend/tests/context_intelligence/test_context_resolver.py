"""Test Context Resolver (Phase C-3).

Covers:
- Project context aggregation
- Tenant isolation enforcement
- Capability filtering
- Safe data filtering
"""
import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker
from database import Base
from context_intelligence.resolver import ContextResolver


# In-memory test database
@pytest.fixture(scope="module")
def test_db():
    import models  # noqa: F401 — 注册全部业务表到共享 Base.metadata（create_all 依赖导入副作用）
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    
    # Create test data
    connection = engine.connect()
    
    # Insert test tenant（真实 Tenant 契约：code 必填；无 domain 列）
    connection.execute(text(
        "INSERT INTO tenants (id, code, name) VALUES (1, 'test-tenant', 'Test Tenant')"
    ))
    
    # Insert canonical BizProject（canonical 事实源；tenders 经 biz_project_id 归属）
    connection.execute(text(
        "INSERT INTO biz_projects (id, tenant_id, name, status) "
        "VALUES (1, 1, 'Test Biz Project', 'active')"
    ))
    
    # Insert test project（legacy；tenant_id 必填）
    connection.execute(text(
        "INSERT INTO projects (id, tenant_id, name, status, budget) "
        "VALUES (1, 1, 'Test Project', 'active', 1000000.00)"
    ))
    
    # 建显式桥：legacy project(1) → canonical biz_project(1)
    # （Phase 32 红线：只查桥表，NO ID-equality inference；link_source 走白名单 proven）
    connection.execute(text(
        "INSERT INTO canonical_entity_links "
        "(tenant_id, legacy_type, legacy_id, canonical_type, canonical_id, "
        "link_source, created_by, created_at) "
        "VALUES (1, 'project', 1, 'biz_project', 1, 'proven', 'test', "
        "'2026-01-01 00:00')"
    ))
    
    # Insert test tender（canonical Tender：无 name/project_id 列，标题为 title）
    connection.execute(text(
        "INSERT INTO tenders (id, tenant_id, biz_project_id, title, status, bid_deadline) "
        "VALUES (1, 1, 1, 'Test Tender', 'active', '2026-12-31')"
    ))
    
    connection.commit()
    
    TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    db = TestingSessionLocal()
    
    yield db
    
    db.close()
    connection.close()


@pytest.fixture
def tenant1_resolver(test_db):
    """Context resolver for tenant 1."""
    return ContextResolver(test_db, tenant_id=1)


@pytest.fixture
def tenant2_resolver(test_db):
    """Context resolver for tenant 2 (isolation test)."""
    return ContextResolver(test_db, tenant_id=2)


def test_resolve_project_context(tenant1_resolver):
    """Test resolving full project context (canonical BizProject authority).

    D-15：project_id 现在语义为 canonical ``biz_projects.id``，project 切片
    来自 BizProject（非 legacy Project）。
    """
    context = tenant1_resolver.resolve_project_context(project_id=1)
    
    assert context is not None
    assert "project" in context
    assert context["project"]["id"] == 1
    assert context["project"]["name"] == "Test Biz Project"  # canonical 名称
    # canonical BizProject 无 budget 列 → 项目切片不声称有 budget
    assert "budget" not in context["project"]


def test_tenant_isolation(tenant1_resolver, tenant2_resolver):
    """Test tenant isolation: tenant 1 cannot access tenant 2's project."""
    # Tenant 2 should not see project 1 (tenant 1's)
    with pytest.raises(Exception, match="not found or access denied"):
        tenant2_resolver.resolve_project_context(project_id=1)


def test_capability_filtering(tenant1_resolver):
    """Test context filtering by Agent capabilities."""
    # Only analysis capability (should include project/tender)
    context = tenant1_resolver.resolve_project_context(project_id=1, capabilities=["analysis"])
    
    assert "project" in context
    assert "tender" in context
    
    # Only products capability (should NOT include tender)
    context = tenant1_resolver.resolve_project_context(project_id=1, capabilities=["products"])
    
    assert "products" in context
    assert "tender" not in context


def test_safe_data_filtering(tenant1_resolver):
    """Test sensitive fields handling (canonical project slice has no budget).

    D-15：canonical BizProject 无 budget 列（预算属独立财务域且 canonical 租户
    无 legacy Project 可取），故 project 切片不含 budget 键——诚实，不伪造。
    cost 能力下解析仍正常返回，不抛错。
    """
    context = tenant1_resolver.resolve_project_context(project_id=1, capabilities=["cost"])
    assert "project" in context
    assert "budget" not in context["project"]

    # 无 cost 能力同样不含 budget
    context_no_cost = tenant1_resolver.resolve_project_context(project_id=1, capabilities=["analysis"])
    assert "budget" not in context_no_cost["project"]


def test_get_tender(tenant1_resolver):
    """Test tender retrieval."""
    context = tenant1_resolver.resolve_project_context(project_id=1)
    
    assert "tender" in context
    assert context["tender"]["id"] == 1
    assert context["tender"]["name"] == "Test Tender"
