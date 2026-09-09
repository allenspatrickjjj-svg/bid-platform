"""Phase 7.2 deterministic ownership migration. No ORM/application startup imports."""
from __future__ import annotations
import sqlalchemy as sa

LEGACY_CODE = "legacy-default-v1"
PARENTS = {
    "projects": None,
    "score_items": ("project_id", "projects"),
    "products": ("project_id", "projects"),
    "product_specs": ("product_id", "products"),
    "bid_tasks": ("project_id", "projects"),
    "inquiries": ("project_id", "projects"),
    "scheme_modules": ("project_id", "projects"),
    "cost_quotes": ("project_id", "projects"),
    "bid_results": ("project_id", "projects"),
    "bid_documents": ("project_id", "projects"),
}

class MigrationConflict(RuntimeError):
    pass


def tables(conn):
    meta = sa.MetaData()
    meta.reflect(conn)
    return meta.tables


def legacy_tenant(conn, ts):
    t = ts["tenants"]
    row = conn.execute(sa.select(t.c.id).where(t.c.code == LEGACY_CODE)).scalar_one_or_none()
    if row is None:
        conn.execute(t.insert().values(code=LEGACY_CODE, name="Legacy Default Tenant", status="active",
                                      description="Deterministic legacy ownership; no system privileges"))
        row = conn.execute(sa.select(t.c.id).where(t.c.code == LEGACY_CODE)).scalar_one()
    return row


def inventory(conn):
    ts = tables(conn)
    tenants = set(conn.execute(sa.select(ts["tenants"].c.id)).scalars())
    data = {name: {r["id"]: dict(r) for r in conn.execute(sa.select(ts[name])).mappings()}
            for name in PARENTS}
    explicit = {}
    conflicts, orphans = [], []
    # ResourceOwnership is an explicit relation; never match identities by names or IDs.
    if "resource_ownership" in ts:
        for ro in conn.execute(sa.select(ts["resource_ownership"])).mappings():
            name = {"project": "projects", "document": "bid_documents"}.get(ro["resource_type"])
            if name is None:
                continue
            key = (name, ro["resource_id"])
            if ro["resource_id"] not in data[name] or ro["tenant_id"] not in tenants:
                orphans.append({"table": name, "id": ro["resource_id"], "source": "resource_ownership"})
            if key in explicit and explicit[key] != ro["tenant_id"]:
                conflicts.append({"table": name, "id": key[1], "source": "duplicate explicit ownership"})
            explicit[key] = ro["tenant_id"]
    resolved = {}
    for name, parent in PARENTS.items():
        for rid, row in data[name].items():
            key = name, rid
            own = row.get("tenant_id")
            attached = explicit.get(key)
            if own is not None and attached is not None and own != attached:
                conflicts.append({"table": name, "id": rid, "source": "tenant_id vs resource_ownership"})
            own = own if own is not None else attached
            if own is not None and own not in tenants:
                orphans.append({"table": name, "id": rid, "source": "invalid tenant FK"})
            derived = None
            if parent and row.get(parent[0]) is not None:
                pk = parent[1], row[parent[0]]
                if pk not in resolved:
                    orphans.append({"table": name, "id": rid, "source": parent[0]})
                else:
                    derived = resolved[pk]
                    if own is not None and derived is not None and own != derived:
                        conflicts.append({"table": name, "id": rid, "source": "explicit ownership vs parent FK"})
            # None is the deterministic Legacy Default Tenant placeholder.
            resolved[key] = own if own is not None else derived
    return ts, data, resolved, conflicts, orphans


def verify(conn):
    ts, data, resolved, conflicts, orphans = inventory(conn)
    unresolved = sum(row.get("tenant_id") is None for rows in data.values() for row in rows.values())
    # Compare actual child assignment including parents assigned to default.
    for name, parent in PARENTS.items():
        if not parent:
            continue
        for rid, row in data[name].items():
            pid = row.get(parent[0])
            if pid in data[parent[1]] and row.get("tenant_id") != data[parent[1]][pid].get("tenant_id"):
                conflicts.append({"table": name, "id": rid, "source": "cross-tenant FK"})
    members = ts.get("legacy_user_memberships")
    invalid_members = 0
    if members is not None:
        users = set(conn.execute(sa.select(ts["users"].c.id)).scalars())
        tenants = set(conn.execute(sa.select(ts["tenants"].c.id)).scalars())
        for m in conn.execute(sa.select(members)).mappings():
            invalid_members += int(m["user_id"] not in users or m["tenant_id"] not in tenants)
            # Migration creates member only, never any admin/system grants.
            invalid_members += int(m["role_code"] != "member")
        mapped = set(conn.execute(sa.select(members.c.user_id)).scalars())
        unresolved += len(users - mapped)
    if conflicts or orphans or unresolved or invalid_members:
        raise MigrationConflict(f"MIGRATION CONFLICT: unresolved={unresolved}, conflicts={conflicts}, orphans={orphans}, invalid_memberships={invalid_members}")
    return {"unresolved": 0, "conflicts": [], "orphans": [], "invalid_fk_ownership": 0,
            "accidental_privilege_escalation": 0}


def backfill(conn):
    ts, data, resolved, conflicts, orphans = inventory(conn)
    if conflicts or orphans:
        raise MigrationConflict(f"MIGRATION CONFLICT: conflicts={conflicts}, orphans={orphans}")
    default = legacy_tenant(conn, ts)
    # Validate every assignment before the first UPDATE.
    for name, parent in PARENTS.items():
        if parent:
            for rid, row in data[name].items():
                pid = row.get(parent[0])
                if pid is not None and (resolved[(name, rid)] or default) != (resolved[(parent[1], pid)] or default):
                    raise MigrationConflict(f"MIGRATION CONFLICT: {name}:{rid} and parent ownership disagree")
    before = {name: len(rows) for name, rows in data.items()}
    migrated = {name: 0 for name in data}
    for (name, rid), tenant in resolved.items():
        if data[name][rid].get("tenant_id") is None:
            conn.execute(ts[name].update().where(ts[name].c.id == rid).values(tenant_id=tenant or default))
            migrated[name] += 1
    users, members = ts["users"], ts["legacy_user_memberships"]
    created = 0
    for user in conn.execute(sa.select(users)).mappings():
        existing = conn.execute(sa.select(members.c.id).where(members.c.user_id == user["id"])).first()
        if existing:
            continue
        tenant = user.get("tenant_id") or default
        conn.execute(members.insert().values(user_id=user["id"], tenant_id=tenant, role_code="member"))
        created += 1
    result = verify(conn)
    result.update(legacy_tenant={"id": default, "code": LEGACY_CODE}, users_mapped=conn.execute(sa.select(sa.func.count(sa.distinct(members.c.user_id)))).scalar_one(),
                  memberships_created=created, rows_migrated=migrated, before_counts=before,
                  after_counts={name: conn.execute(sa.select(sa.func.count()).select_from(ts[name])).scalar_one() for name in data})
    return result
