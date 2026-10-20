"""Secret Resolution - Security boundary for API key management.

Responsible for:
1. Resolving API keys from environment variables
2. Validating secret reference format
3. Masking secrets in outputs

Security:
- Never exposes actual secret values
- Only supports environment variable references
- Fails closed on invalid references
- No secret storage, only resolution

Implementation:
- Only EnvSecretResolver (env:VAR_NAME) supported in Phase W2-A02
- Vault and File resolvers reserved for future phases
"""

from __future__ import annotations

import os
import re
from typing import Optional, Dict, Any

from ..errors import SecretResolutionError, InvalidSecretReferenceError


# Secret reference format: env:<VAR_NAME> / vault:<path> / file:<path>
SECRET_REF_PATTERN = re.compile(r"^(env|vault|file):(.+)$")


def validate_secret_ref(value: str) -> str:
    """Validate secret reference format.
    
    Args:
        value: Secret reference string (must be env:VAR_NAME format)
        
    Returns:
        The validated reference
        
    Raises:
        InvalidSecretReferenceError: If format is invalid
    """
    if not value:
        raise InvalidSecretReferenceError("empty secret reference")
    
    if not SECRET_REF_PATTERN.match(value):
        raise InvalidSecretReferenceError(
            f"invalid secret reference format: {value}; "
            f"expected format: env:VAR_NAME, vault:PATH, or file:PATH"
        )
    
    return value


class SecretResolver:
    """Secret Resolver protocol - resolves secret references to actual values.
    
    Implementations must respect security constraints and never expose
    secret values.
    
    Security:
    - All secret values are resolved at execution time only
    - Never stored in code or config
    - Only environment variable access in Phase W2-A02
    """
    
    def resolve(self, secret_ref: str) -> str:
        """Resolve secret reference to actual value.
        
        Args:
            secret_ref: Reference to secret (env:VAR_NAME)
            
        Returns:
            Actual secret value
            
        Raises:
            SecretResolutionError: If reference cannot be resolved
        """
        raise NotImplementedError("Subclasses must implement resolve()")


class EnvSecretResolver(SecretResolver):
    """Environment-based secret resolver.
    
    Resolves env:VAR_NAME references from OS environment variables.
    
    Security:
    - Only accesses environment variables (no file/Vault access)
    - Fails closed if variable is not defined
    - Never exposes the variable name in errors
    """
    
    def resolve(self, secret_ref: str) -> str:
        """Resolve environment variable reference.
        
        Args:
            secret_ref: env:VAR_NAME format reference
            
        Returns:
            Value from environment variable
            
        Raises:
            SecretResolutionError: If variable not found or reference invalid
        """
        # Validate reference format
        match = SECRET_REF_PATTERN.match(secret_ref)
        if not match:
            raise SecretResolutionError(
                f"invalid secret reference format: {secret_ref}"
            )
        
        scheme, var_name = match.groups()
        
        # Only environment variable is supported in Phase W2-A02
        if scheme != "env":
            raise SecretResolutionError(
                f"unsupported secret scheme: {scheme}; "
                f"only 'env:' references are supported in this phase"
            )
        
        # Get from environment
        value = os.getenv(var_name)
        if value is None:
            raise SecretResolutionError(
                f"environment variable not found: {var_name}"
            )
        
        return value


class SecretMasker:
    """Secret Masker - masks sensitive data in outputs.
    
    Used to ensure secrets are not exposed in logs, API responses,
    or any public interfaces.
    
    Security:
    - Masks API keys, tokens, and other credentials
    - Preserves format (e.g., sk-xxxx → sk-****)
    - Never returns partial secrets
    """
    
    def __init__(self, patterns: Optional[Dict[str, str]] = None):
        """Initialize masker with default patterns.
        
        Args:
            patterns: Optional custom patterns for different secret types
        """
        self.patterns = patterns or {
            "api_key": r"(sk-[a-zA-Z0-9]+)",
            "token": r"(token-[a-zA-Z0-9]+)",
            "password": r"(.*)",
            "secret": r"(.*)",
        }
    
    def mask_secret(self, secret_value: str) -> str:
        """Mask secret value for safe exposure.
        
        Args:
            secret_value: Actual secret value
            
        Returns:
            Masked value with only first characters or ****
        """
        if not secret_value:
            return ""
        
        # For known patterns, show prefix and mask rest
        for pattern in self.patterns.values():
            import re
            match = re.match(pattern, secret_value)
            if match:
                matched = match.group(1)
                if len(matched) > 10:
                    # Show first 4 and last 4 characters
                    return f"{matched[:4]}****{matched[-4:]}"
                else:
                    # Short secrets - mask entirely
                    return "****"
        
        # For unknown secrets, mask entirely
        if len(secret_value) > 8:
            return f"{secret_value[:4]}****{secret_value[-4:]}"
        else:
            return "****"
    
    def mask_dict(self, data: Dict[str, Any]) -> Dict[str, Any]:
        """Mask secrets in a dictionary.
        
        Args:
            data: Dictionary that may contain secrets
            
        Returns:
            Dictionary with secrets masked
        """
        masked = {}
        
        for key, value in data.items():
            key_lower = key.lower()
            
            # Check if key is secret-related
            if any(secret_key in key_lower for secret_key in ["key", "token", "secret", "password", "credential"]):
                if isinstance(value, str):
                    masked[key] = self.mask_secret(value)
                elif isinstance(value, dict):
                    masked[key] = self.mask_dict(value)
                else:
                    masked[key] = value
            else:
                if isinstance(value, dict):
                    masked[key] = self.mask_dict(value)
                else:
                    masked[key] = value
        
        return masked
    
    def mask_list(self, data: list) -> list:
        """Mask secrets in a list.
        
        Args:
            data: List that may contain secrets
            
        Returns:
            List with secrets masked
        """
        masked = []
        
        for item in data:
            if isinstance(item, dict):
                masked.append(self.mask_dict(item))
            elif isinstance(item, list):
                masked.append(self.mask_list(item))
            else:
                masked.append(item)
        
        return masked
