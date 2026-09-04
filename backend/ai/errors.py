"""统一错误体系 — AI Platform Registry 层。

所有 Registry / Config Loader 错误都继承 RegistryError，
禁止裸 raise Exception。
"""
from __future__ import annotations


class RegistryError(Exception):
    """AI Platform Registry 层基础错误。"""


# ---------- Provider 相关 ----------

class ProviderNotFoundError(RegistryError):
    """指定的 Provider 不存在。"""

    def __init__(self, provider_id: str):
        self.provider_id = provider_id
        super().__init__(f"Provider not found: {provider_id!r}")


class ProviderAlreadyExistsError(RegistryError):
    """Provider ID 重复注册（禁止静默覆盖）。"""

    def __init__(self, provider_id: str):
        self.provider_id = provider_id
        super().__init__(f"Provider already exists: {provider_id!r}")


class ProviderHasModelsError(RegistryError):
    """Provider 仍被 Model 引用，禁止删除（防止孤儿 Model）。"""

    def __init__(self, provider_id: str, model_ids: list[str]):
        self.provider_id = provider_id
        self.model_ids = model_ids
        super().__init__(
            f"Provider {provider_id!r} still referenced by models: "
            f"{', '.join(model_ids)}; remove models first"
        )


# ---------- Model 相关 ----------

class ModelNotFoundError(RegistryError):
    """指定的 Model 不存在。"""

    def __init__(self, model_id: str):
        self.model_id = model_id
        super().__init__(f"Model not found: {model_id!r}")


class ModelAlreadyExistsError(RegistryError):
    """Model ID 重复注册（禁止静默覆盖）。"""

    def __init__(self, model_id: str):
        self.model_id = model_id
        super().__init__(f"Model already exists: {model_id!r}")


# ---------- 配置 / 引用 / 安全 ----------

class InvalidProviderReferenceError(RegistryError):
    """Model.provider_id 引用了不存在的 Provider（禁止孤儿 Model）。"""

    def __init__(self, provider_id: str, model_id: str):
        self.provider_id = provider_id
        self.model_id = model_id
        super().__init__(
            f"Model {model_id!r} references unknown provider: {provider_id!r}"
        )


class InvalidConfigurationError(RegistryError):
    """配置结构或字段值非法。"""

    def __init__(self, reason: str):
        self.reason = reason
        super().__init__(f"Invalid configuration: {reason}")


class InvalidSecretReferenceError(InvalidConfigurationError):
    """api_key_ref 不是合法的 Secret Reference（env:/vault:/file:）。

    注意：本错误只做引用格式校验，不做 Secret Resolution
    （读取真实密钥属于未来安全基础设施）。
    """

    def __init__(self, value: str):
        self.value = value
        super().__init__(
            f"Invalid secret reference: {value!r}; "
            "expected 'env:<VAR>' / 'vault:<path>' / 'file:<path>' "
            "(plaintext keys are forbidden)"
        )
