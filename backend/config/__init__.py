"""TASK-027 — Production / SaaS 环境管理配置（Phase G）。

提供生产化环境变量管理。设计原则：
- 【保留可运行】默认 DATABASE_URL 指向 SQLite（本地零安装即可运行，
  现有 454 项测试/业务不依赖任何生产基础设施）。
- 【配置化目标】通过环境变量 DATABASE_URL 可切换 PostgreSQL；
  通过 ENV 区分 dev / prod；通过 REDIS_URL / WORKER_ENABLED 等预留
  Redis / Worker / Object Storage 接入方向。
- 不强制切换基础设施：PostgreSQL / Redis / Worker / 云部署是"配置化
  目标 + 骨架"，真实生产化由运维按此配置接入，不破坏现有架构。

本模块是可独立测试的纯配置读取层，不依赖数据库。
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field


@dataclass
class Settings:
    """平台运行配置（从环境变量读取，提供安全默认值）。"""

    env: str = field(default_factory=lambda: os.getenv("APP_ENV", "dev"))
    # 数据库：默认 SQLite（可运行）；配置 DATABASE_URL 可切换 PostgreSQL
    database_url: str = field(default_factory=lambda: os.getenv(
        "DATABASE_URL",
        "sqlite:///" + os.path.join(
            os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
            "bid_platform.db")))
    # 预留生产基础设施接入方向（不强制）
    redis_url: str = field(default_factory=lambda: os.getenv("REDIS_URL", ""))
    worker_enabled: str = field(default_factory=lambda: os.getenv("WORKER_ENABLED", "false"))
    object_storage_bucket: str = field(
        default_factory=lambda: os.getenv("OBJECT_STORAGE_BUCKET", ""))
    # 服务配置
    host: str = field(default_factory=lambda: os.getenv("HOST", "0.0.0.0"))
    port: int = field(default_factory=lambda: int(os.getenv("PORT", "8000")))
    # 安全：密钥必须由环境注入（生产不允许默认密钥）
    secret_key: str = field(default_factory=lambda: os.getenv("SECRET_KEY", ""))
    # 可观测性：是否记录 AI Trace / Audit
    observability_enabled: str = field(
        default_factory=lambda: os.getenv("OBSERVABILITY_ENABLED", "true"))

    @property
    def is_production(self) -> bool:
        return self.env.lower() in ("prod", "production")

    @property
    def is_sqlite(self) -> bool:
        return self.database_url.startswith("sqlite")

    @property
    def worker_ready(self) -> bool:
        """Worker 就绪标志：Redis 已配置且启用。"""
        return bool(self.redis_url) and self.worker_enabled.lower() == "true"


def get_settings() -> Settings:
    """获取平台配置（每次调用读取当前环境）。"""
    return Settings()
