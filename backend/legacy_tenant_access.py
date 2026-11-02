"""Legacy HTTP/service session tenant boundary. AI/MCP contracts are untouched."""
from __future__ import annotations
import sqlalchemy as sa
from sqlalchemy.orm import Session, with_loader_criteria
from legacy_tenant_migration import LEGACY_CODE, PARENTS

class LegacyTenantDenied(Exception):
    pass


def default_tenant_id(conn):
    from models import Tenant
    table = Tenant.__table__
    value = conn.execute(sa.select(table.c.id).where(table.c.code == LEGACY_CODE)).scalar_one_or_none()
    if value is None:
        # Unique code + savepoint makes concurrent provisioning idempotent.
        try:
            with conn.begin_nested():
                conn.execute(table.insert().values(code=LEGACY_CODE, name="Legacy Default Tenant", status="active"))
        except sa.exc.IntegrityError:
            pass
        value = conn.execute(sa.select(table.c.id).where(table.c.code == LEGACY_CODE)).scalar_one()
    return value


def bind_tenant(db, tenant_id):
    """Bind an already-authorized tenant to a dedicated request/service session."""
    from models import LegacyTenantOwned
    if not isinstance(tenant_id, int) or tenant_id <= 0:
        raise LegacyTenantDenied("Tenant context is required")
    if db.new or db.dirty or db.deleted:
        raise LegacyTenantDenied("Cannot switch tenant with pending changes")
    for obj in list(db.identity_map.values()):
        if isinstance(obj, LegacyTenantOwned):
            db.expunge(obj)
    db.info["legacy_tenant_id"] = tenant_id




def install_guards():
    if getattr(Session, "_legacy_tenant_guards", False):
        return
    Session._legacy_tenant_guards = True
    from models import LegacyTenantOwned, LegacyUserMembership, User

    @sa.event.listens_for(Session, "do_orm_execute")
    def scope_reads(state):
        tenant = state.session.info.get("legacy_tenant_id")
        if tenant is None:
            return  # Explicit internal jobs / existing MCP remain on their own boundary.
        if not state.is_select:
            # Human Gate 的并发状态转换只能使用带租户条件的单表 UPDATE。
            # 仅限 AgentTask.status / output_summary；其余 Core 写仍 fail closed。
            from agent_runtime.models import AgentTask
            statement = state.statement
            criteria = {
                getattr(getattr(criterion, "left", None), "name", None):
                getattr(getattr(criterion, "right", None), "value", None)
                for criterion in statement._where_criteria
            }
            if (
                state.is_update
                and state.is_orm_statement
                and statement.table.name == AgentTask.__tablename__
                and {
                    getattr(column, "name", None) for column in statement._values
                } == {"status", "output_summary"}
                and set(criteria) == {"id", "tenant_id", "status"}
                and criteria["tenant_id"] == tenant
                and criteria["status"] == "WAITING_HUMAN"
            ):
                return
            raise LegacyTenantDenied("Scoped writes must use validated ORM objects")
        # Session SQL text/Core bypasses ORM loader criteria; reject at this boundary.
        if not state.is_orm_statement:
            raise LegacyTenantDenied("Unscoped SQL is not allowed in a tenant session")
        state.statement = state.statement.options(with_loader_criteria(
            LegacyTenantOwned, lambda cls: cls.tenant_id == tenant, include_aliases=True))

    @sa.event.listens_for(Session, "before_flush")
    def validate_writes(db, flush_context, instances):
        scope = db.info.get("legacy_tenant_id")
        conn = db.connection()
        # New legacy identities retain their identity record and receive member only.
        for obj in list(db.new):
            if isinstance(obj, User) and not any(isinstance(m, LegacyUserMembership) and m.user is obj for m in db.new):
                tenant = scope or default_tenant_id(conn)
                db.add(LegacyUserMembership(user=obj, tenant_id=tenant, role_code="member"))
        owned = [obj for obj in list(db.new) + list(db.dirty) + list(db.deleted)
                 if isinstance(obj, LegacyTenantOwned)]
        visiting = set()
        def assign(obj):
            if id(obj) in visiting:
                return obj.tenant_id
            visiting.add(id(obj))
            state = sa.inspect(obj)
            tenant = obj.tenant_id
            if state.persistent and state.attrs.tenant_id.history.has_changes():
                raise LegacyTenantDenied("Ownership is immutable")
            if scope is not None and tenant is not None and tenant != scope:
                raise LegacyTenantDenied("Cross-tenant access denied")
            parent = PARENTS[obj.__tablename__]
            parent_tenant = None
            if parent:
                fk, table_name = parent
                relationship_name = "product" if table_name == "products" else "project"
                related = getattr(obj, relationship_name, None)
                if related is not None:
                    parent_tenant = assign(related)
                pid = getattr(obj, fk)
                if pid is not None:
                    table = obj.metadata.tables[table_name]
                    stored = conn.execute(sa.select(table.c.tenant_id).where(table.c.id == pid)).scalar_one_or_none()
                    # New parent may be pending in the same flush.
                    if stored is None:
                        pending = next((x for x in db.new if isinstance(x, LegacyTenantOwned)
                            and x.__tablename__ == table_name and x.id == pid), None)
                        if pending is not None:
                            stored = assign(pending)
                    if stored is None:
                        raise LegacyTenantDenied("Parent resource does not exist")
                    if parent_tenant is not None and parent_tenant != stored:
                        raise LegacyTenantDenied("Conflicting parent relationships")
                    parent_tenant = stored
            tenant = tenant if tenant is not None else (parent_tenant or scope or default_tenant_id(conn))
            if parent_tenant is not None and parent_tenant != tenant:
                raise LegacyTenantDenied("Cross-tenant parent denied")
            if scope is not None and tenant != scope:
                raise LegacyTenantDenied("Cross-tenant write denied")
            tenants = obj.metadata.tables["tenants"]
            if conn.execute(sa.select(tenants.c.id).where(tenants.c.id == tenant)).scalar_one_or_none() is None:
                pending = any(getattr(x, "__tablename__", None) == "tenants" and x.id == tenant for x in db.new)
                if not pending:
                    raise LegacyTenantDenied("Tenant does not exist")
            obj.tenant_id = tenant
            return tenant
        for obj in owned:
            assign(obj)
