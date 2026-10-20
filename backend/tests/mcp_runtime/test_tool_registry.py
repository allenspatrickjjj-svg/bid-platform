"""Test MCP Tool Registry (Phase C-1).

Covers:
- Tool registration
- Query tools (all / single)
- Enable/disable tools
- Tenant isolation (tool belongs to tenant)
"""
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from database import Base
from mcp_runtime.registry import ToolRegistry
from mcp_runtime.models import MCPTool


# In-memory test database for isolation
@pytest.fixture(scope="module")
def test_db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    db = TestingSessionLocal()
    
    # Create test tenant (id=1)
    yield db
    
    db.close()


@pytest.fixture
def tenant1_registry(test_db):
    """Tool registry for tenant 1."""
    return ToolRegistry(test_db, tenant_id=1)


@pytest.fixture
def tenant2_registry(test_db):
    """Tool registry for tenant 2 (separate isolation)."""
    return ToolRegistry(test_db, tenant_id=2)


def test_register_tool(tenant1_registry):
    """Test registering a new tool."""
    tool = tenant1_registry.register_tool(
        tool_name="test_tool",
        display_name="Test Tool",
        description="A test tool for unit tests",
        parameters={"type": "object", "properties": {}},
        permission_required="test.read",
    )
    assert tool.tool_name == "test_tool"
    assert tool.tenant_id == 1
    assert tool.enabled == True


def test_register_duplicate_tool(tenant1_registry):
    """Test registering the same tool for same tenant fails."""
    # First registration should work
    tenant1_registry.register_tool(
        tool_name="duplicate_tool",
        display_name="Duplicate Tool",
        description="Test duplicate",
        parameters={},
        permission_required="test.read",
    )
    
    # Second registration should fail
    with pytest.raises(ValueError, match="already registered"):
        tenant1_registry.register_tool(
            tool_name="duplicate_tool",
            display_name="Duplicate Tool 2",
            description="Should fail",
            parameters={},
            permission_required="test.read",
        )


def test_get_tool(tenant1_registry):
    """Test querying a registered tool."""
    # Register first
    tenant1_registry.register_tool(
        tool_name="get_tool_test",
        display_name="Get Tool Test",
        description="Test get tool",
        parameters={"type": "object", "properties": {"id": {"type": "string"}}},
        permission_required="tool.read",
    )
    
    # Get should work
    tool = tenant1_registry.get_tool("get_tool_test")
    assert tool is not None
    assert tool.tool_name == "get_tool_test"
    assert tool.enabled == True


def test_get_disabled_tool(tenant1_registry):
    """Test disabled tool is not returned by get_tool."""
    # Register and disable
    tenant1_registry.register_tool(
        tool_name="disabled_tool",
        display_name="Disabled Tool",
        description="Test disabled",
        parameters={},
        permission_required="test.read",
    )
    tenant1_registry.disable_tool("disabled_tool")
    
    # get_tool should return None (only enabled tools)
    tool = tenant1_registry.get_tool("disabled_tool")
    assert tool is None


def test_list_tools(tenant1_registry):
    """Test listing tools for tenant."""
    # Register multiple tools
    tenant1_registry.register_tool(
        tool_name="list_tool_1",
        display_name="List Tool 1",
        description="Test list 1",
        parameters={},
        permission_required="test.read",
    )
    tenant1_registry.register_tool(
        tool_name="list_tool_2",
        display_name="List Tool 2",
        description="Test list 2",
        parameters={},
        permission_required="test.read",
    )
    
    # List enabled tools
    tools = tenant1_registry.list_tools()
    assert len(tools) >= 2
    
    # Include disabled
    tenant1_registry.disable_tool("list_tool_1")
    all_tools = tenant1_registry.list_tools(include_disabled=True)
    assert len(all_tools) >= 2


def test_tenant_isolation(tenant1_registry, tenant2_registry):
    """Test tools from tenant 1 are not visible to tenant 2."""
    # Register tool in tenant 1
    tenant1_registry.register_tool(
        tool_name="cross_tenant",
        display_name="Cross Tenant Tool",
        description="Isolation test",
        parameters={},
        permission_required="test.read",
    )
    
    # Tenant 2 should not see it
    tool_tenant2 = tenant2_registry.get_tool("cross_tenant")
    assert tool_tenant2 is None
    
    # Tenant 1 should see it
    tool_tenant1 = tenant1_registry.get_tool("cross_tenant")
    assert tool_tenant1 is not None
