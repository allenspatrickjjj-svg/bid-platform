"""Test Agent Definition Manager (Phase C-2).

Covers:
- Agent creation
- Querying definitions
- Enable/disable
- Tenant isolation
"""
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from database import Base
from agent_runtime.models import AgentDefinition
from agent_runtime.definitions import AgentDefinitionManager


# In-memory test database
@pytest.fixture(scope="module")
def test_db():
    import models  # noqa: F401 — 注册全部业务表到共享 Base.metadata（create_all 依赖导入副作用）
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    # Create test tenant (id=1)
    from models import Tenant
    connection = engine.connect()
    # Insert test tenant（真实 Tenant 契约：code 必填且唯一；无 domain 列）
    connection.execute(
        Tenant.__table__.insert().values(id=1, code="test-tenant", name="Test Tenant")
    )
    connection.commit()
    
    TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    db = TestingSessionLocal()
    
    yield db
    
    db.close()
    connection.close()


@pytest.fixture
def tenant1_manager(test_db):
    """Agent manager for tenant 1."""
    return AgentDefinitionManager(test_db, tenant_id=1)


@pytest.fixture
def tenant2_manager(test_db):
    """Agent manager for tenant 2 (isolation test)."""
    return AgentDefinitionManager(test_db, tenant_id=2)


def test_create_agent_definition(tenant1_manager):
    """Test creating a new Agent definition."""
    agent = tenant1_manager.create_definition(
        name="test_agent",
        display_name="Test Agent",
        description="A test agent for unit tests",
        capabilities=["analysis", "scoring"],
        config={"tool_selection": "auto", "max_steps": 10},
    )
    assert agent.name == "test_agent"
    assert agent.tenant_id == 1
    assert agent.enabled == True
    assert agent.status == "active"
    assert "analysis" in agent.capabilities


def test_create_duplicate_agent(tenant1_manager):
    """Test creating same Agent for same tenant fails."""
    # First creation works
    tenant1_manager.create_definition(
        name="duplicate_agent",
        display_name="Duplicate Agent",
        description="Test duplicate",
        capabilities=["analysis"],
    )
    
    # Second creation fails
    with pytest.raises(ValueError, match="already exists"):
        tenant1_manager.create_definition(
            name="duplicate_agent",
            display_name="Duplicate Agent 2",
            description="Should fail",
            capabilities=["analysis"],
        )


def test_get_agent_definition(tenant1_manager):
    """Test querying Agent definition."""
    # Create first
    agent = tenant1_manager.create_definition(
        name="get_test",
        display_name="Get Test",
        description="Test get",
        capabilities=["analysis"],
    )
    
    # Get by ID
    found = tenant1_manager.get_definition(agent.id)
    assert found is not None
    assert found.name == "get_test"
    
    # Get by name
    found_by_name = tenant1_manager.get_definition_by_name("get_test")
    assert found_by_name is not None
    assert found_by_name.id == agent.id


def test_disable_agent(tenant1_manager):
    """Test disabling Agent."""
    agent = tenant1_manager.create_definition(
        name="disable_test",
        display_name="Disable Test",
        description="Test disable",
        capabilities=["analysis"],
    )
    
    # Disable（真实 API：update_definition(enabled=False)；Manager 无 disable_tool 方法）
    disabled = tenant1_manager.update_definition(agent.id, enabled=False)
    assert disabled is not None
    assert disabled.enabled == False
    assert disabled.status == "inactive"
    
    # get should return None (only enabled)
    found = tenant1_manager.get_definition_by_name("disable_test")
    assert found is None


def test_list_agents(tenant1_manager):
    """Test listing Agents for tenant."""
    # Create multiple
    tenant1_manager.create_definition(
        name="list_1",
        display_name="List 1",
        description="Test list 1",
        capabilities=["analysis"],
    )
    tenant1_manager.create_definition(
        name="list_2",
        display_name="List 2",
        description="Test list 2",
        capabilities=["scoring"],
    )
    
    # List enabled only
    agents = tenant1_manager.list_definitions()
    assert len(agents) >= 2
    
    # Include disabled
    agent_disabled = tenant1_manager.create_definition(
        name="list_disabled",
        display_name="Disabled Agent",
        description="Test disabled",
        capabilities=["analysis"],
    )
    tenant1_manager.update_definition(agent_disabled.id, enabled=False)
    
    all_agents = tenant1_manager.list_definitions(include_disabled=True)
    assert len(all_agents) >= 3


def test_tenant_isolation(tenant1_manager, tenant2_manager):
    """Test Agents from tenant 1 not visible to tenant 2."""
    # Create in tenant 1
    tenant1_manager.create_definition(
        name="cross_tenant_test",
        display_name="Cross Tenant",
        description="Isolation test",
        capabilities=["analysis"],
    )
    
    # Tenant 2 should NOT see it
    cross_tenant = tenant2_manager.get_definition_by_name("cross_tenant_test")
    assert cross_tenant is None
    
    # Tenant 1 should see it
    tenant1_agent = tenant1_manager.get_definition_by_name("cross_tenant_test")
    assert tenant1_agent is not None
