"""Context Permission Filter (Phase C-3) — enforce tenant/project/RBAC permission isolation.



Responsible for:

- Validating tenant isolation (current tenant = context tenant)

- Verifying project access (current user/tenant has access to project)

- Checking RBAC permissions for context access

- Filtering sensitive fields based on permission level



Security Constraints:

- **Fail Closed**: Permission denied → return 403, never fallback

- **Tenant Isolation**: All operations validate tenant_id matches

- **RBAC Enforcement**: Must have explicit permission for context access

- **Field Filtering**: Sensitive fields only visible to authorized users

"""

from __future__ import annotations



from typing import Dict, List, Optional, Any

from sqlalchemy.orm import Session



from rbac import has_permission





class ContextPermissionFilter:

    """Context Permission Filter — enforce all security boundaries for context access.

    

    Enforces:

    1. Tenant Isolation (current tenant = context tenant)

    2. Project Access (user/tenant has access to project)

    3. RBAC Permission (explicit permission required)

    4. Field Filtering (sensitive fields hidden from unauthorized)

    """

    

    # Required permissions for different context access

    PERMISSION_MAPPING = {

        "project": "project.read",

        "tender": "tender.read",

        "score_rules": "scoring.read",

        "products": "product.read",

        "cost": "cost.read",

        "risk": "risk.read",

    }

    

    def __init__(self, db: Session, tenant_id: int, user_id: Optional[int] = None):

        self._db = db

        self._tenant_id = tenant_id

        self._user_id = user_id

    

    def validate_tenant_isolation(self, context_tenant_id: int) -> bool:

        """Validate context belongs to current tenant (fail closed if mismatch).

        

        Args:

            context_tenant_id: Tenant ID from context to validate

        

        Returns:

            True if tenant matches

        

        Raises:

            PermissionError: If tenant mismatch

        """

        if context_tenant_id != self._tenant_id:

            raise PermissionError(

                f"Tenant isolation violation: current tenant {self._tenant_id} != context tenant {context_tenant_id}"

            )

        return True

    

    def validate_project_access(self, project_id: int) -> bool:

        """Validate current tenant has access to project.

        

        Args:

            project_id: Project to verify

        

        Returns:

            True if project is accessible

        

        Raises:

            PermissionError: If project not found or not accessible

        """

        from models import BizProject

        

        project = self._db.query(BizProject).filter(

            BizProject.id == project_id,

            BizProject.tenant_id == self._tenant_id,

        ).first()

        

        if not project:

            raise PermissionError(f"Project {project_id} not found or access denied")

        

        return True

    

    def validate_context_permission(

        self,

        context_type: str,

        user_id: Optional[int] = None,

    ) -> bool:

        """Validate user has permission to access context type.

        

        Args:

            context_type: Type of context (project/tender/score_rules etc.)

            user_id: User making the request (uses self._user_id if not provided)

        

        Returns:

            True if permission is granted

        

        Raises:

            PermissionError: If permission denied

        """

        user = user_id or self._user_id

        if user is None:

            # System execution: skip user permission check (only tenant isolation)

            return True

        

        permission = self.PERMISSION_MAPPING.get(context_type)

        if not permission:

            raise ValueError(f"Unknown context type: {context_type}")

        

        # Check RBAC permission

        if not has_permission(self._db, self._tenant_id, user, permission):

            raise PermissionError(

                f"Permission denied: need '{permission}' to access {context_type}"

            )

        

        return True

    

    def filter_sensitive_fields(

        self,

        context: Dict[str, Any],

        context_type: str,

    ) -> Dict[str, Any]:

        """Filter sensitive fields based on user permission level.

        

        Args:

            context: Full context data

            context_type: Type of context

        

        Returns:

            Context with sensitive fields removed/hidden

        """

        # Super user/owner: full access

        # Regular user: sensitive fields hidden

        if not self._user_id:

            return context

        

        # For regular users, filter sensitive fields

        sensitive_fields = {

            "project": ["budget"],

            "tender": ["bid_deadline"],

            "cost": ["total_amount", "unit_prices"],

            "risk": ["mitigation_details"],

        }

        

        filtered = dict(context)

        fields_to_hide = sensitive_fields.get(context_type, [])

        

        for field in fields_to_hide:

            if field in filtered:

                # Replace with redacted message

                filtered[field] = f"[REDACTED: {field} for {context_type}]"

        

        return filtered

    

    def validate_full_context_access(

        self,

        context_tenant_id: int,

        project_id: int,

        context_types: Optional[List[str]] = None,

    ) -> bool:

        """Perform full context access validation (all security checks).

        

        Args:

            context_tenant_id: Tenant ID from context

            project_id: Project ID to access

            context_types: Optional list of context types to validate

        

        Returns:

            True if all checks pass

        

        Raises:

            PermissionError: If any validation fails

        """

        # 1. Tenant isolation validation (fail closed)

        self.validate_tenant_isolation(context_tenant_id)

        

        # 2. Project access validation

        self.validate_project_access(project_id)

        

        # 3. Context type permissions (if specified)

        if context_types:

            for ctx_type in context_types:

                self.validate_context_permission(ctx_type)

        

        return True
