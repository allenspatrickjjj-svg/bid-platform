# Phase 10.4 — Identity / Agent linkage read-only discovery

> Status: **DISCOVERY COMPLETE — ARCHITECTURE BLOCKER**
>
> Date: 2026-09-11
>
> Repository: `D:\bid-platform\bid-platform`
>
> Branch: `master`
>
> Baseline HEAD: `8966977987c64c66ec41e415052146937159f377`

This report continues the existing Phase 10.4 worksite. The investigation was read-only except for
this document and the ignored local active-writer lock. No application code, database schema,
migration, API, frontend, authentication, Tenant, Membership, RBAC, Agent, MCP, or Workflow
behavior was changed. The development SQLite database was opened with URI `mode=ro` and
`PRAGMA query_only=ON`.

## Executive decision

**Identity Bridge Needed: ARCHITECTURE DECISION REQUIRED (option C).**

Phase 10.4 cannot safely connect a logged-in Workflow request to Agent tools today:

- the only live HTTP login/session principal is `users.id` (`User`);
- Agent tool authorization and MCP permission checks interpret `user_id` as
  `tenant_users.id` (`TenantUser`);
- no persisted or issuer-signed `User -> TenantUser` mapping exists;
- the real database has 3 `User` rows but 0 `TenantUser`, 0 `Organization`, and 0 RBAC
  `Membership` rows, so there is neither an identity target nor an organization/role grant to
  infer;
- numeric IDs, usernames, names, e-mail addresses, client-supplied IDs, and implicit row creation
  are not acceptable proof of identity or authorization.

The recommended long-term canonical identity is **`User`**, because it is the actual authentication
and session principal and already supports tenant membership through `LegacyUserMembership`.
`TenantUser` is a later parallel identity model with another password hash, but no production login
route and no real rows. This recommendation is not implementation authorization: choosing `User`
requires an explicit decision about migrating RBAC subject foreign keys and about the organization
and role assignments that cannot be derived from current data.

## Identity matrix

| Identity Type | Table / Model | Primary Key | Tenant Scoped? | Authentication Source? | RBAC Source? | Referenced By | Legacy / Current | Can Merge? | Migration Risk | Notes |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Login user / current HTTP principal | `users` / `User` | `id` | No; tenant access is separate | **Yes** | Legacy `role` only, not tenant RBAC | `session_tokens`, `legacy_user_memberships`, protected HTTP dependencies | Legacy but live/current | Recommended canonical | High | Only identity returned by `/api/auth/me`; owns password lifecycle |
| Session identity | `session_tokens` / `SessionToken` | `token` | No | Bearer token resolves to `User.id` | No | `auth.get_current_user` | Current | Keep as credential | Medium | Has no tenant or `TenantUser` binding |
| Legacy tenant relation | `legacy_user_memberships` / `LegacyUserMembership` | `id`; unique `(user_id, tenant_id)` | Yes | No | No; role is constrained to `member` | legacy tenant dependency and ORM guard | Compatibility but live/current | Reuse preferred | Medium | Maps `User -> Tenant`; deliberately not `User -> TenantUser` |
| Parallel tenant user | `tenant_users` / `TenantUser` | `id` | Yes, exactly one tenant | Helper exists, but no production login route calls it | **Yes** | Membership, ProjectMember, ownership, AITrace, AuditLog | New-domain; dormant as login | Candidate to retire/merge | High | Another password hash; username is globally unique |
| Organization/RBAC membership | `memberships` / `Membership` | `id` | Yes | No | **Yes** through `role_code` | `rbac.permissions_of_user` | Current domain; real table empty | Cannot blindly merge | High | Requires both Organization and TenantUser; no DB unique tuple constraint |
| Organization | `organizations` / `Organization` | `id` | Yes | No | Membership container | Membership, BizProject | Current domain; real table empty | No; not an identity | High | No organization exists from which to infer legacy RBAC membership |
| Enterprise | `enterprises` / `Enterprise` | `id` | Yes | No | No | BizProject | Current domain | No; business entity | Low | Does not establish person identity or organization membership |
| Project member | `project_members` / `ProjectMember` | `id` | Yes | No | Project-local role metadata | BizProject | Current domain; real table empty | Keep relation | Medium | `user_id` references TenantUser, not logged-in User |
| Legacy application role | `User.role` | String on users | No | Comes with HTTP principal | Legacy route gate | require_role, require_admin, frontend admin menu | Legacy but live/current | Keep separate during migration | High | `admin` is not system `platform_admin` |
| Tenant role | `roles` / `Role(is_system=False)` | `id`, resolved by tenant + code | Yes | No | **Yes** | Membership -> Role -> RolePermission | Current RBAC | Keep | High | Same code as a system role never grants system permissions |
| System role | `roles` / `Role(is_system=True)` | `id` | No; tenant is null | No | Definition only | RolePermission; platform-admin placeholder | Current definition | Keep isolated | Critical | No principal-to-system-role assignment model exists |
| Platform administrator | No principal binding table | None | System scope | No independent source | `is_platform_admin()` always false | RBAC query response only | Unimplemented binding | Decision required | Critical | One system role exists, but zero bound principals |
| Workflow execution principal | `WorkflowExecutionContext.user_id` | Integer | Context carries tenant | Derived from HTTP User.id | Not evaluated yet | Workflow router/runtime | Current deterministic-only | Resolve before tools | Critical | Agent RBAC would reinterpret it as TenantUser.id |
| Agent tool principal | `AgentToolExecutionContext.user_id` | Integer | Tenant required | Must be server supplied | **Yes** | Tool authorizer and bid tools | Current Agent contract | Bind to canonical principal | Critical | Missing tenant/user is denied; authorizer calls TenantUser RBAC |
| MCP authentication principal | `MCPAuthContext.user_id` | Optional integer | Tenant from MCP auth | Shared token or trusted launcher | When present, TenantUser RBAC | MCPTools | Current external path | Must share canonical identity | Critical | Missing user currently skips the RBAC check |

## Authentication and session flow

### Actual HTTP/frontend path

```text
username + password
  -> POST /api/auth/login
  -> users.username / User.password_hash
  -> SessionToken(user_id = User.id)
  -> frontend stores only bearer token
  -> auth.get_current_user
  -> SessionToken.user_id
  -> User
```

`TenantUser.password_hash` and `tenant.authenticate_tenant_user()` are not connected to this login.
Outside tests, that helper has no caller. The frontend calls `/api/auth/me`, receives a `User`, uses
`User.role == "admin"` for its admin UI, and does not store a TenantUser identity.

Sessions carry only `User.id`. A session can select an authorized legacy tenant through
`LegacyUserMembership`, but it cannot prove a TenantUser, Organization membership, tenant RBAC role,
or system role. A client-supplied `tenant_user_id` would change the security meaning of the session
and is forbidden.

## Tenant flow

The actual legacy request chain is:

```text
Bearer token
  -> User
  -> LegacyUserMembership(user_id, tenant_id)
  -> active Tenant
  -> require_legacy_tenant / bind_tenant
  -> tenant-filtered legacy ORM operation
```

If a user has exactly one active tenant membership, it is selected. Otherwise `X-Tenant-ID` is
required and accepted only if it is already in that user's allowed set. This proves `User -> Tenant`;
it does not prove User -> Organization, User -> TenantUser, or a tenant role.

Newer domain APIs are globally protected by `require_password_current`, but most take tenant IDs
from paths, query strings, or bodies. Their route layer does not resolve the caller's User into a
tenant RBAC subject. The frontend also defaults many new-domain requests to tenant `1`. This is an
existing authorization integration gap; it is not proof of identity and Phase 10.4 must not rely on
it.

## RBAC flow

The actual tenant RBAC calculation is:

```text
(tenant_id, user_id supplied to RBAC)
  -> TenantUser.id == user_id
  -> require TenantUser.tenant_id == tenant_id
  -> Membership(tenant_id, TenantUser.id)
  -> Role(is_system = false, tenant_id, code = Membership.role_code)
  -> RolePermission
  -> Permission
```

The system `platform_admin` role is intentionally excluded from this tenant chain. That isolation is
correct, but no separate system-principal binding exists: `is_platform_admin()` always returns
`False`. The database contains one legacy `User(role="admin")`, one system role definition named
`platform_admin`, and **zero verified platform-admin principals**. These admin concepts must not be
equated automatically.

The RBAC router's comments say role management requires `rbac.manage`, but the actual route
functions have no caller-specific RBAC dependency; only the global legacy login gate in `main.py`
applies. This existing security debt must be closed before the route can be a trusted binding or role
administration channel.

## Workflow and Agent flow

Current Workflow execution is deterministic and does not run declared Agent tools:

```text
HTTP User.id + validated legacy tenant
  -> WorkflowExecutionContext(
       tenant_id = validated tenant,
       user_id = User.id,
       task_id = "workflow:<workflow_id>"
     )
  -> deterministic registered stage actions only
```

Agent tool execution requires a server-trusted tenant/user/task context and calls
`has_permission(tenant_id, user_id, permission)`, where `user_id` means TenantUser.id. Passing the
Workflow value unchanged would create a numeric-ID confusion vulnerability. It must remain blocked
even if the same integer later happens to exist in both tables.

Workflow currently creates a synthetic `workflow:<id>` task ID. Agent bid tools load an authorized
`AITaskPackage` by task ID and verify its tenant, project, allowed context, and Agent. A synthetic
Workflow ID is not evidence that a real task package exists and cannot be promoted into Agent Task
Scope.

WRITE/EXTERNAL Agent tools also require a trusted confirmation verifier. No production Workflow
confirmation issuer is assembled; the correct behavior remains fail closed.

## MCP flow

```text
MCP credential or launcher environment
  -> auth provider returns (tenant_id, optional user_id, optional task_id)
  -> MCPAuthContext
  -> MCPTools authentication check
  -> if user_id is present: TenantUser RBAC permission check
  -> task package / Task Scope check when task_id is present
  -> business service
```

API, session, and MCP do **not** use one identity ID. HTTP uses User.id; MCP uses a separate integer
expected to be TenantUser.id. Token mode authenticates one shared secret and then accepts
tenant/user/task values from the accompanying credential object; launcher mode sources them from
server environment. In both modes user ID is optional, and `MCPTools._require_permission()` skips
RBAC when it is absent. Phase 10.4 must not treat an omitted user as authorized or let a shared-token
holder self-select a principal. Real integration needs an issuer-signed or server-resolved canonical
principal plus mandatory Authorization and Task Scope.

## Runtime reference classification

| Classification | Runtime references | Finding |
| --- | --- | --- |
| A — current production path | `routers/auth.py`, `auth.py`, `main.py`, `frontend/src/api.js`, `frontend/src/App.jsx` | Login, session, `/me`, password lifecycle, admin/write gates all use User |
| A — current production path | `legacy_tenant_http.py`, `legacy_tenant_access.py` | LegacyUserMembership determines allowed tenant(s) for legacy business data |
| A — current Workflow path | `routers/workflow.py`, `workflow.py`, `workflow_runtime.py` | Workflow receives authenticated User.id; tools remain declarations only |
| A — reachable domain services | `tenant.py`, `enterprise.py`, `rbac.py`, corresponding routers | TenantUser, Membership, ProjectMember, and RBAC exist but are not bound to the caller |
| A — Agent/MCP security path | `ai/agent/tools.py`, `ai/agent/bid_tools.py`, `mcp_tools.py`, `mcp_transport.py` | Agent/MCP user ID is expected to authorize as TenantUser.id; no session bridge exists |
| B — legacy compatibility | `legacy_tenant_migration.py`, Alembic `72a001_legacy_expand.py` | Phase 7.2 created User -> Tenant relations and deliberately did not duplicate User |
| B — descriptive legacy fields | `projects.owner`, `bid_tasks.assignee` | Text labels, not user foreign keys; unsafe for mapping |
| C — tests primarily | Tenant/RBAC/Agent/MCP fixtures | Tests construct explicit TenantUsers, memberships, roles, and contexts; they do not establish production linkage |
| D — apparently unused in production | `tenant.authenticate_tenant_user()` | No non-test caller; not a second live login path |

Historical objects `User`, `SessionToken`, `LegacyUserMembership`, the legacy tenant dependency, and
ORM tenant guards are all live runtime dependencies. They are not dead migration residue.

## Relationship graph (actual, not theoretical)

```text
HTTP / UI
  Bearer Token
    -> SessionToken.user_id
    -> User.id
       |-> User.role -> legacy admin/manager/member gates
       `-> LegacyUserMembership -> Tenant -> legacy tenant scope

Workflow today
  User.id + legacy Tenant.id
    -> WorkflowExecutionContext.user_id (still User.id)
    -> deterministic actions
    -X-> Agent tools (intentionally not connected)

Tenant RBAC / Agent expectation
  TenantUser.id + Tenant.id
    -> Membership -> tenant Role -> RolePermission -> Permission

System RBAC
  system Role(platform_admin) -> Permission
    -X-> no principal binding exists

MCP
  shared token credential OR launcher environment
    -> MCPAuthContext(tenant_id, optional user_id, optional task_id)
    -> optional TenantUser RBAC + Task Scope
    -X-> no link to HTTP SessionToken/User
```

There is no real edge between User and TenantUser. Drawing one would invent architecture.

## Database statistics

Statistics were taken from `backend/bid_platform.db` with `mode=ro` and query-only enforcement.

| Metric | Result |
| --- | ---: |
| Users | 3 |
| Legacy admin users (`User.role=admin`) | 1 |
| Tenants | 3 |
| Legacy user memberships | 3 |
| Users without legacy membership | 0 |
| Users in more than one legacy tenant | 0 |
| Duplicate legacy membership groups `(user_id, tenant_id)` | 0 |
| TenantUsers | 0 |
| Organizations | 0 |
| Enterprises | 1 |
| RBAC Memberships | 0 |
| Duplicate RBAC membership groups `(tenant, org, user, role)` | 0 |
| ProjectMembers | 0 |
| SessionTokens | 0 |
| System `platform_admin` role definitions | 1 |
| Tenant roles named `platform_admin` | 0 |
| Verified principals bound to system `platform_admin` | 0 |
| Foreign-key orphan components across all tables | 0 |
| Cross-tenant mismatches in Membership/ProjectMember/AITrace/AuditLog/ownership | 0 |
| Explicit User <-> TenantUser mapping rows | 0; no mapping schema exists |
| Username or numeric-ID overlaps between identity tables | 0 |

All 3 legacy user memberships point to tenant ID 3. No user currently spans multiple tenants, but
the unique `(user_id, tenant_id)` relation explicitly supports that future case.

### Legacy business rows referencing identity

- There are **0 legacy business rows with a user-ID foreign key**.
- `projects.owner` has 6 non-null text values and `bid_tasks.assignee` has 12. These are descriptive
  labels, not verified identities, and cannot be used as mapping evidence.
- AITrace has 7 rows and AuditLog has 4; their nullable `user_id` foreign keys target TenantUser, but
  all 11 values are null.
- All other TenantUser-referencing tables have zero non-null identity references.

## Conflicts, orphans, and duplicate relationships

- **Orphans:** none detected by the database-wide foreign-key scan.
- **Duplicate relationships:** none in legacy or RBAC membership tables.
- **Cross-tenant row conflicts:** none in current stored relationships.
- **Identity mapping conflicts:** none can be measured because no mapping exists. This absence does
  not permit IDs to be equated.
- **Semantic conflict:** User and TenantUser both model username/password, but only User authenticates.
- **Scope conflict:** LegacyUserMembership is tenant-level; Membership is organization-level. With
  zero Organizations there is no deterministic conversion.
- **Admin conflict:** legacy User.role=admin is not system platform_admin.
- **Task conflict:** Workflow's synthetic task ID is not an authorized AITaskPackage task ID.

## Recommended canonical identity

Recommend **global `User` as the canonical human principal** and model tenant, organization, project,
tenant-role, and system-role assignments as relations to it:

1. User is the only real authentication source and session owner.
2. All 3 real accounts exist only as User; TenantUser is empty.
3. LegacyUserMembership already models one global user participating in one or more tenants.
4. A tenant-scoped TenantUser with a globally unique username cannot cleanly represent the same
   login in multiple tenants without synthetic duplicate accounts.
5. Copying password hashes creates dual credential lifecycle and revocation risk.

This does **not** authorize changing any foreign key. Architecture must choose between:

- **Preferred consolidation:** migrate RBAC/audit subject references to canonical User, keep explicit
  tenant/org/role relations, then retire TenantUser after compatibility; or
- **Compatibility-first bridge:** retain TenantUser as RBAC principal and add an explicit,
  server-maintained, per-tenant User-to-TenantUser binding.

The second is smaller locally but perpetuates duplicate credential-bearing identities. The first is
cleaner but has a wider migration surface and must account for other deployments where TenantUser
may already contain data. There is no unique safe choice without an architecture decision.

## Minimum bridge design if compatibility-first is selected

Design only; no schema or code was changed.

| Concern | Required design |
| --- | --- |
| Canonical identity | User remains login/session principal; TenantUser is a transitional tenant-RBAC persona |
| Legacy identity | Despite its name, User is live; TenantUser is the parallel identity being reconciled |
| Bridge key | Server-owned unique `(User.id, Tenant.id) -> TenantUser.id`; reusing LegacyUserMembership with an optional verified tenant-user reference is preferable to adding another identity table |
| Direction | Resolve authenticated User + validated tenant to one TenantUser; never reverse-resolve by ID/name guessing |
| Lifecycle | Unbound -> explicitly verified -> active -> revoked; audit every transition; revocation invalidates authorization context |
| Uniqueness | At most one active TenantUser per `(User, tenant)` and one canonical User per TenantUser; tenant values must match |
| Tenant boundary | Tenant comes from server-validated LegacyUserMembership; client fields cannot create or widen a binding |
| RBAC boundary | A mapping proves identity only; it grants no role. Explicit Organization Membership and tenant Role remain required |
| System boundary | platform_admin requires a separate system-principal binding; the bridge never grants it |
| Issuer | Privileged server-side administration with re-authentication/audit, or a signed migration manifest; never request JSON or shared-token self-assertion |
| Session compatibility | Session stays bound to User; tenant principal is resolved and revalidated server-side per request |
| API compatibility | Existing User responses remain stable; new principal metadata is additive during expand/dual-read |
| MCP compatibility | MCP receives an issuer-resolved principal; identity is mandatory for protected tools; tenant/user/task claims cannot be caller-selected |

The bridge alone is insufficient: architecture/product must define which Organization and tenant
roles each legacy user receives. Current data provides no safe answer.

## Proposed migration strategy

After decisions are frozen, use **Expand -> Inventory/Bind -> Verify -> Dual-read -> Enforce ->
Cleanup**:

1. Inventory every deployment, not only local SQLite, for TenantUser and dependent rows.
2. Expand with nullable compatibility relations and audit metadata; do not repoint/drop old foreign
   keys yet.
3. Backfill only mappings from an approved manifest or explicit administrator action. Names, email,
   usernames, and numeric equality are diagnostics, never proof.
4. Leave unresolved identities unbound and fail closed. Do not auto-create Organization, Membership,
   role, system-role assignment, or password-bearing duplicate user.
5. Resolve HTTP session + validated tenant to a canonical authorization principal on the server.
6. Dual-read old/new RBAC outcomes and audit mismatches without widening access.
7. Bind Workflow to a real authorized AITaskPackage before Agent execution; require trusted Human
   Accept for WRITE/EXTERNAL actions.
8. Make MCP identity mandatory and issuer-backed before RBAC.
9. Enforce uniqueness/tenant consistency only after zero unresolved conflicts.
10. Cleanup duplicate credentials and legacy fields only in a separately approved migration.

## Rollback strategy

- Take a verified database backup and export a signed identity/role manifest.
- Keep old tables, keys, session behavior, and read paths during expand and dual-read.
- Gate canonical principal resolution server-side; rollback disables it and returns Workflow to
  deterministic-only execution.
- Never rollback by deleting users, TenantUsers, memberships, audit rows, or sessions. Revoke new
  bindings and invalidate affected sessions if provenance becomes uncertain.
- Do not cleanup until the observation window has zero identity/RBAC mismatches and a separate
  rollback rehearsal passes.

## Frozen semantics

- Tenant Isolation and cross-tenant deny/404 behavior.
- Tenant RBAC privilege isolation; a mapping is not a permission grant.
- platform_admin is system-level only; tenant roles and legacy admin cannot impersonate it.
- MCP `Authentication -> Authorization -> Task Scope -> Business Service -> Database`.
- AI chain `Business -> Agent -> AI Gateway -> Model Router -> Provider Registry -> Model Registry
  -> Adapter -> External Model`; `Provider != Model`.
- External AI/WorkBuddy never connects directly to the database or arbitrary SQL.
- `Recommendation != Final`; only Human Accept creates Final.
- Knowledge Gate: `AI Result -> Review -> Simulation -> Human Confirmation -> Knowledge Deposit`.
- Server-verified RAG citations; un-recalled chunks never become verified citations.
- WRITE/EXTERNAL tool confirmation remains fail closed without a trusted verifier.

## Implementation scope after architecture approval

Likely work, not authorized by this discovery:

1. Freeze canonical-principal and system-role assignment ADR.
2. Add audited identity consolidation/binding migration with dry-run and rollback tooling.
3. Add a server-side resolver for HTTP session + validated tenant.
4. Make Workflow create/use a real authorized Task Package before Agent execution.
5. Pass only resolved principal/context into Agent tools and MCP.
6. Add trusted Human Accept issuance/verification for WRITE/EXTERNAL tools.
7. Close caller-authorization gaps on tenant/RBAC management APIs.
8. Add migration, collision, cross-tenant, revocation, session, MCP, and real HTTP/UI tests.

## Files likely to change after approval

- `backend/models.py` and a new Alembic revision.
- `backend/auth.py` and/or a dedicated principal resolver.
- `backend/legacy_tenant_http.py`, `backend/rbac.py`.
- `backend/routers/workflow.py`.
- `backend/ai/agent/tools.py`, `bid_tools.py`, and `runtime.py`.
- `backend/mcp_transport.py`, `backend/mcp_tools.py`.
- `backend/routers/tenant.py`, `backend/routers/rbac.py`.
- Related tests and, only if the approved contract exposes selection, frontend API/UI.
- Roadmap/context/status/handoff documents after implementation acceptance.

## Files and boundaries frozen during discovery

- All application and test source files.
- `backend/bid_platform.db` and all schema/migration state.
- Authentication, User, TenantUser, Membership, RBAC, MCP, Agent, Workflow, API, frontend behavior.
- AI Gateway/Router/Provider/Model/SecretResolver contracts.
- Business scoring/cost/completion recalculation logic.
- Recommendation/Final, Human Accept, Knowledge Gate, and RAG citation behavior.

## Risks

1. **ID confusion/privilege escalation:** User.id interpreted as TenantUser.id.
2. **Role invention:** current data cannot determine Organization or tenant Role.
3. **System privilege conflation:** legacy admin is not platform_admin.
4. **Multi-tenant duplication:** cloned accounts create password, revocation, and username conflicts.
5. **MCP self-assertion:** shared-token identity fields do not prove a person; omitted user skips RBAC.
6. **Session semantic change:** unverified tenant binding can leave stale/elevated sessions.
7. **Audit ambiguity:** AITrace/AuditLog expect TenantUser IDs while HTTP identifies User IDs.
8. **External deployments:** local TenantUser data is empty, but other databases may not be.
9. **Task-scope forgery:** Workflow IDs cannot substitute for authorized task package IDs.
10. **Confirmation bypass:** permissive/mock confirmation cannot represent Human Accept.

## Architecture decisions required

1. Approve User as canonical, or accept permanent dual identities with a per-tenant bridge.
2. Define Organization placement and initial tenant Role assignment; no automatic privilege upgrade.
3. Define a system-principal binding for platform_admin, separate from tenant Membership/User.role.
4. Define binding issuer, proof, audit, revocation, and session invalidation.
5. Define signed/server-resolved MCP tenant/user/task claims and mandatory protected-tool identity.
6. Define Workflow-to-AITaskPackage issuance and Human Accept provenance.
7. Define migration/rollback for non-empty external TenantUser deployments.

Until these decisions are frozen, Phase 10.4 implementation, Phase 9.3, and Phase 9.4 remain blocked.
Independent roadmap work may continue under the autonomy contract.

## PHASE 10.4 READ-ONLY DISCOVERY REPORT

- **Repository:** `D:\bid-platform\bid-platform`
- **Branch:** `master`
- **HEAD:** `8966977987c64c66ec41e415052146937159f377`
- **Working Tree at discovery start:** only untracked `docs/phase-10.4-read-only-discovery.md`
- **Identity Models:** two credential-bearing user concepts; only User is authenticated
- **Authentication Flow:** bearer session -> SessionToken -> User
- **RBAC Flow:** TenantUser -> Organization Membership -> tenant Role -> Permission
- **Tenant Flow:** User -> LegacyUserMembership -> Tenant for legacy routes
- **Legacy Identity Flow:** live, not dead compatibility code
- **Conflicts:** principal, admin, organization/role, task-scope, and MCP issuer semantics
- **Orphans:** 0
- **Duplicate Relationships:** 0
- **Identity Bridge Needed:** **ARCHITECTURE DECISION REQUIRED**
- **Recommended Canonical Identity:** User
- **Proposed Migration:** expand -> explicit bind/consolidate -> verify -> dual-read -> enforce -> cleanup
- **Rollback:** backup + signed manifest + feature flag + retain old paths until verified
- **Frozen Semantics:** Tenant/RBAC/platform-admin/MCP/AI/Final/Knowledge/RAG boundaries preserved
- **Architecture Blocker:** **YES**
