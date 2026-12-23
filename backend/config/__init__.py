"""TASK-027 — Production / SaaS 环境管理配置（Phase G）。
V1.0-37（roadmap 4.3）— 升级为 pydantic-settings BaseSettings：
- 自动加载 `backend/.env`（基于配置模块绝对路径），并自动从 OS 环境变量读入；
- OS 环境变量优先级高于 .env（pydantic-settings 默认行为，便于容器/部署覆盖）；
- 启动校验：APP_ENV=prod 时 SECRET_KEY 必填，否则抛 ValidationError；
- 字段名/默认值与 dataclass 版本完全一致，V1.0-33/35/36 不破。

设计原则：
- 【保留可运行】默认 DATABASE_URL 指向 SQLite（本地零安装即可运行，
  现有 610+ 项测试/业务不依赖任何生产基础设施）。
- 【配置化目标】通过环境变量 DATABASE_URL 可切换 PostgreSQL；
  通过 APP_ENV 区分 dev / prod；通过 REDIS_URL / WORKER_ENABLED 等预留
  Redis / Worker / Object Storage 接入方向。
- 不强制切换基础设施：PostgreSQL / Redis / Worker / 云部署是"配置化
  目标 + 骨架"，真实生产化由运维按此配置接入，不破坏现有架构。

本模块是可独立测试的纯配置读取层，不依赖数据库。
"""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


# 默认 SQLite 路径：<backend/>bid_platform.db（与历史一致，便于本地零安装启动）
_BACKEND_DIR = Path(__file__).resolve().parent.parent
_DEFAULT_SQLITE_PATH = str(_BACKEND_DIR / "bid_platform.db")
_DEFAULT_SQLITE_URL = "sqlite:///" + _DEFAULT_SQLITE_PATH.replace("\\", "/")


class Settings(BaseSettings):
    """平台运行配置（pydantic-settings BaseSettings）。"""

    model_config = SettingsConfigDict(
        # 自动加载 backend/.env；优先级 OS env > .env
        env_file=str(_BACKEND_DIR / ".env"),
        env_file_encoding="utf-8",
        # 字段名大小写不敏感，便于运维习惯
        case_sensitive=False,
        # 允许额外未声明 env 通过；不抛 ValidationError
        extra="ignore",
        populate_by_name=True,
        hide_input_in_errors=True,
    )

    # === 运行环境 ===
    # 保留 APP_ENV 环境变量名；构造时支持字段名 env
    env: str = Field(default="dev", alias="APP_ENV", description="dev / staging / prod")
    host: str = Field(default="0.0.0.0", alias="HOST")
    port: int = Field(default=8000, alias="PORT")
    log_level: str = Field(default="INFO", alias="LOG_LEVEL")

    # === 数据库 ===
    database_url: str = Field(default=_DEFAULT_SQLITE_URL, alias="DATABASE_URL")

    # === 安全 ===
    # 生产强制非空（model_validator 校验）；dev 默认空字符串不抛
    secret_key: str = Field(default="", repr=False, alias="SECRET_KEY")
    bid_system_bootstrap_token: str = Field(default="", repr=False, alias="BID_SYSTEM_BOOTSTRAP_TOKEN")
    # 会话 TTL（小时），≤0 表示不限制；V1.0-36 引入
    session_ttl_hours: float = Field(default=12.0, alias="SESSION_TTL_HOURS")

    # === CORS / 前端 ===
    # 显式 origin 列表（逗号分隔），留空走默认（CORS 环境化见 main.py）
    cors_origins: str = Field(default="", alias="CORS_ORIGINS")

    # === 数据库迁移 / 种子 ===
    # 0 / false / no 跳过自动 Alembic upgrade
    bid_auto_migrate: str = Field(default="1", alias="BID_AUTO_MIGRATE")
    # 发布模式（容器发布环境显式开启）：开启后禁止任何 create_all 建表，
    # 数据库结构只能由 Alembic 迁移决定。与 APP_ENV=prod 取「或」关系。
    bid_release_mode: str = Field(default="", alias="BID_RELEASE_MODE")
    # 显式覆盖 create_all 开关（"0" 关闭；留空 = 按模式推断）
    bid_schema_create_all: str = Field(default="", alias="BID_SCHEMA_CREATE_ALL")
    # 质量整改功能开关（144026 模块）。默认关闭：本次发布未纳入该模块，
    # 关闭时相关 API 一律 503，且不依赖数据库里是否残留 remediation_tasks。
    bid_feature_quality_remediation: str = Field(
        default="", alias="BID_FEATURE_QUALITY_REMEDIATION")
    # 1 / true / True 跳过 demo 数据导入（测试/CI 用）
    bid_skip_demo: str = Field(default="", alias="BID_SKIP_DEMO")
    # admin 种子口令（仅当 prod 首次启动且 admin 不存在时使用）
    admin_password: str = Field(default="", repr=False, alias="ADMIN_PASSWORD")

    # === AI / 配置目录 ===
    # 显式指定 packages/config 目录（容器部署时覆盖）
    bid_config_dir: str = Field(default="", alias="BID_CONFIG_DIR")
    # 已知平台字段；Provider env: 引用仍由独立 SecretResolver 读取 OS env
    starsea_api_key: str = Field(default="", repr=False, alias="STARSEA_API_KEY")

    ai_providers_file: str = Field(default="providers.example.json", alias="AI_PROVIDERS_FILE")
    ai_models_file: str = Field(default="models.example.json", alias="AI_MODELS_FILE")
    ai_routing_file: str = Field(default="routing.example.json", alias="AI_ROUTING_FILE")

    # === RAG vector storage ===
    # Phase 8.2 selected exact JSON vectors for the current small SQLite-first
    # corpus. Unknown/unavailable backends fail closed in vector_store.py.
    rag_vector_backend: str = Field(default="json_exact", alias="RAG_VECTOR_BACKEND")

    # === LLM 直接调用（V1.0-03 起的轻量入口）===
    llm_base_url: str = Field(default="", alias="LLM_BASE_URL")
    llm_api_key: str = Field(default="", repr=False, alias="LLM_API_KEY")
    llm_model: str = Field(default="", alias="LLM_MODEL")
    llm_enabled: str = Field(default="", alias="LLM_ENABLED")
    # AI 引擎配置（llm_config.json）落盘路径。留空时 llm.py 解析：
    # 容器内（/data 持久卷存在且可写）→ /data/llm_config.json，否则 backend 目录。
    # 显式设置优先级最高（部署层可用它把配置钉在任意持久位置）。
    llm_config_path: str = Field(default="", alias="LLM_CONFIG_PATH")

    # === MCP transport（stdio）===
    mcp_auth_token: str = Field(default="", repr=False, alias="MCP_AUTH_TOKEN")
    mcp_auth_mode: str = Field(default="token", alias="MCP_AUTH_MODE")
    mcp_launcher_tenant_id: str = Field(default="", alias="MCP_LAUNCHER_TENANT_ID")
    mcp_launcher_user_id: str = Field(default="", alias="MCP_LAUNCHER_USER_ID")
    mcp_launcher_task_id: str = Field(default="", alias="MCP_LAUNCHER_TASK_ID")

    # === 认证防爆破（V1.0-Phase16.2）===
    # 登录失败限流：同一主体（IP+用户名）在窗口内连续失败上限；进程内存实现（见 docs 多进程说明）。
    login_fail_max: int = Field(default=5, alias="LOGIN_FAIL_MAX")
    login_window_seconds: int = Field(default=300, alias="LOGIN_WINDOW_SECONDS")

    # === 预留生产基础设施接入方向（不强制）===
    redis_url: str = Field(default="", alias="REDIS_URL")
    worker_enabled: str = Field(default="false", alias="WORKER_ENABLED")
    object_storage_bucket: str = Field(default="", alias="OBJECT_STORAGE_BUCKET")
    bid_artifact_root: str = Field(
        default=str(_BACKEND_DIR / "data" / "bid-artifacts"),
        alias="BID_ARTIFACT_ROOT")
    # 业务文件根（模板原件 / 招标资料导入原件）。
    # 【为什么必须与 BID_ARTIFACT_ROOT 分开】两者语义不同：
    #   * BID_ARTIFACT_ROOT 是「制品目录」——artifact_store 会再拼 tenant-<id>/；
    #   * BID_DATA_ROOT 是「数据根」——template_library / import_intel_service
    #     会在其下拼 templates/<tenant>/、imports/<tenant>/。
    # 历史上二者共用 BID_ARTIFACT_ROOT：制品树要求 /data/bid-artifacts，
    # 模板树要求 /data。2026-11-30 的发布覆盖把该值改成 /data，模板恢复正常，
    # 但制品读取路径变成 /data/tenant-N/…（实际文件在 /data/bid-artifacts/tenant-N/…），
    # 导致所有制品下载 409。拆成两个变量后两边各自稳定，且既有落盘文件零迁移。
    bid_data_root: str = Field(default="/data", alias="BID_DATA_ROOT")
    observability_enabled: str = Field(default="true", alias="OBSERVABILITY_ENABLED")

    @model_validator(mode="after")
    def _validate_production(self) -> "Settings":
        """APP_ENV=prod 时 SECRET_KEY 必须非空。"""
        if self.env.lower() in ("prod", "production"):
            if not self.secret_key.strip():
                raise ValueError(
                    "APP_ENV=prod 必须设置 SECRET_KEY（非空）。请通过环境变量或 .env 注入。"
                )
            # 一次性系统引导令牌：生产环境必须由部署层显式注入（≥32 位强随机）。
            # 不得有可用默认值；缺省/过短均视为未配置，引导通道保持 fail closed。
            tok = (self.bid_system_bootstrap_token or "").strip()
            if len(tok) < 32:
                raise ValueError(
                    "APP_ENV=prod 必须设置 BID_SYSTEM_BOOTSTRAP_TOKEN（≥32 位强随机，"
                    "由部署层注入，不得提交/记录/写库）。"
                )
        return self

    @model_validator(mode="after")
    def _validate_storage_roots(self) -> "Settings":
        """制品目录与业务数据根必须分离（C3-ARTIFACT-ROOT-01）。

        两类路径的层级约定不同：
        * ``artifact_store`` 会在 ``BID_ARTIFACT_ROOT`` 下再拼 ``tenant-<id>/``；
        * ``template_library`` / ``import_intel_service`` 会在 ``BID_DATA_ROOT``
          下再拼 ``templates/<tenant>/``、``imports/<tenant>/``。

        两者取值相同即意味着制品被写到 ``<root>/tenant-<id>/…``，而历史落盘在
        ``<root>/bid-artifacts/tenant-<id>/…``，下载端点必然以
        409「制品完整性验证失败」fail closed。2026-11-30 的发布覆盖正是把
        ``BID_ARTIFACT_ROOT`` 写成 ``"/data"`` 才导致全量下载 409。

        在配置层直接拒绝该形态：宁可启动失败，也不要静默错位后在运行期
        表现为「文件明明存在却找不到」。
        """
        artifact = Path(self.bid_artifact_root).expanduser().resolve()
        data = Path(self.bid_data_root).expanduser().resolve()
        if artifact == data:
            raise ValueError(
                "BID_ARTIFACT_ROOT 与 BID_DATA_ROOT 不能相同：artifact_store 会在 "
                f"BID_ARTIFACT_ROOT 下拼 tenant-<id>/，当前两者都是 {artifact}，"
                "制品将落到 <root>/tenant-<id>/ 而历史文件在 "
                "<root>/bid-artifacts/tenant-<id>/，下载会返回 409。"
                "请设置 BID_ARTIFACT_ROOT=/data/bid-artifacts、BID_DATA_ROOT=/data。"
            )
        return self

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

    @property
    def auto_migrate_disabled(self) -> bool:
        """Alembic 自动迁移开关（V1.0-31+）。"""
        return self.bid_auto_migrate.lower() in ("0", "false", "no")

    @property
    def is_release_mode(self) -> bool:
        """发布模式：生产环境或显式 BID_RELEASE_MODE=1。"""
        return self.is_production or self.bid_release_mode.lower() in _TRUE_VALUES

    @property
    def schema_create_all_enabled(self) -> bool:
        """是否允许用 ``Base.metadata.create_all`` 建表。

        发布模式下一律禁止——否则 ``BID_AUTO_MIGRATE=0`` 会让启动过程
        隐式建出迁移链已排除的表（例如 remediation_tasks），使"排除某模块"
        在运行时失效。非发布模式保留原有 dev/测试能力，可用
        ``BID_SCHEMA_CREATE_ALL=0`` 再显式关闭。
        """
        if self.is_release_mode:
            return False
        return self.bid_schema_create_all.lower() not in ("0", "false", "no")

    @property
    def quality_remediation_enabled(self) -> bool:
        """质量整改（144026）功能开关。默认关闭，必须显式开启。"""
        return self.bid_feature_quality_remediation.lower() in _TRUE_VALUES


# 进程级单例（lru_cache(maxsize=1)）。tests/conftest.py 提供 autouse fixture
# 环境变化需显式 reload_settings()；已创建的数据库引擎需重启进程。
_TRUE_VALUES = frozenset({"1", "true", "yes", "on"})


def env_flag(value: str | None, *, default: bool = False) -> bool:
    """把环境变量字符串解析为布尔（fail closed）。

    部署侧对同一开关可能写 ``"1"``（docker-compose）或 ``"true"``（默认与文档），
    此前只按 ``== "true"`` 判定，导致 compose 里的 ``OBSERVABILITY_ENABLED: "1"``
    恒为关闭 —— 可观测性从未真正生效。这里统一兼容 1/true/yes/on（大小写不敏感），
    空值回落 default。
    """
    if value is None:
        return default
    return str(value).strip().lower() in _TRUE_VALUES


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """获取平台配置（首次调用时构造并缓存）。"""
    return Settings()


def reload_settings() -> Settings:
    """强制重新加载（单测 / 进程内切环境）。"""
    get_settings.cache_clear()
    return get_settings()
