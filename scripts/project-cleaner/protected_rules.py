"""PROJECT_CLEANER_01 - 保护 / 隔离 / 缓存规则库。

设计约束（与任务书第六节一致）：

* 纯标准库实现，不引入第三方依赖。
* 不含任何绝对路径、盘符、IP、主机名；所有规则以「相对根的 posix 片段」表达，
  因此同一套规则可在 Windows、Linux、NAS Docker 中复用。
* 规则只做**分类判定**，不做任何删除动作。默认落点永远是保守侧：
  匹配不到明确缓存特征的条目一律 HOLD，绝不默认判成垃圾。

四级语义：

``SAFE_CANDIDATE``
    可确定由工具链重新生成的缓存（字节码、pytest/mypy/ruff 缓存、vite 缓存、
    node_modules/.cache）。本轮只标记。
``REVIEW``
    需要人工确认引用关系（dist/build、测试报告、日志、备份副本、重复文件）。
``HOLD``
    归属不明 / 可能被其它会话或进程占用，禁止自动处理。
``PROTECTED``
    绝对保护：源码、Git 历史、密钥、数据库、业务文档、依赖锁、部署配置等。
"""

from __future__ import annotations

import fnmatch
import posixpath

LEVEL_SAFE = "SAFE_CANDIDATE"
LEVEL_REVIEW = "REVIEW"
LEVEL_HOLD = "HOLD"
LEVEL_PROTECTED = "PROTECTED"

#: 按「从严到宽」排列，用于聚合与报告排序。
LEVELS = (LEVEL_PROTECTED, LEVEL_HOLD, LEVEL_REVIEW, LEVEL_SAFE)

#: 视为「可能被永久删除」的级别（仅用于统计口径，不代表本轮会删除）。
DELETION_LEVELS = (LEVEL_SAFE, LEVEL_REVIEW)

# --------------------------------------------------------------------------
# PROTECTED：绝对保护
# --------------------------------------------------------------------------

#: 目录片段命中即整体保护（业务目录 / 迁移 / 部署 / 文档 / 上传 / 测试证据）。
#: 值用于报告里的保护原因说明。
PROTECTED_DIR_LABELS = {
    ".git": "Git 元数据",
    "alembic": "数据库迁移",
    "migrations": "数据库迁移",
    "deploy": "部署编排",
    "docs": "业务文档",
    "uploads": "业务上传",
    "upload": "业务上传",
    "fixtures": "测试样本",
    "templates": "业务模板",
    "security": "安全基线",
    "backups": "备份",
    "gate-evidence": "测试证据",
    ".workbuddy": "工作区记忆",
}

PROTECTED_DIR_TOKENS = frozenset(PROTECTED_DIR_LABELS)

#: 凭据类文件：任何上下文都必须保护。
SECRET_GLOBS = (
    ".env",
    ".env.*",
    "*.pem",
    "*.key",
    "*.p12",
    "*.pfx",
    "*.crt",
    "*.jks",
)

#: 数据库 / 备份 / 归档：默认保护；但位于测试临时上下文时降级（见 in_test_artifact_context），
#: 因为那些是测试过程生成的 scratch 库，与生产数据无关。
DATA_BACKUP_GLOBS = (
    "*.db",
    "*.sqlite",
    "*.sqlite3",
    "*.dump",
    "*.sql",
    "*.sql.gz",
    "*.tar",
    "*.tar.gz",
    "*.tgz",
    "*.zip.enc",
)

#: 兼容旧名（外部脚本可能引用）。
PROTECTED_FILE_GLOBS = SECRET_GLOBS + DATA_BACKUP_GLOBS

#: 依赖清单 / 锁文件：删除会改变可重现构建，必须保护。
DEPENDENCY_GLOBS = (
    "requirements*.txt",
    "requirements*.in",
    "pyproject.toml",
    "poetry.lock",
    "Pipfile",
    "Pipfile.lock",
    "setup.py",
    "setup.cfg",
    "package.json",
    "package-lock.json",
    "pnpm-lock.yaml",
    "yarn.lock",
    "npm-shrinkwrap.json",
    "go.mod",
    "go.sum",
)

#: 部署 / 编排配置：保护。
DEPLOY_GLOBS = (
    "Dockerfile",
    "Dockerfile.*",
    "*.dockerfile",
    "docker-compose*.yml",
    "docker-compose*.yaml",
    "compose*.yml",
    "compose*.yaml",
    "*.service",
    "*.nginx.conf",
    "nginx*.conf",
    "alembic.ini",
    "VERSION",
)

#: 真实业务文档扩展名：默认按「业务资料」保护。
BUSINESS_DOC_EXTS = frozenset({".docx", ".doc", ".xlsx", ".xls", ".pptx", ".ppt", ".pdf"})

#: 出现在这些上下文里的文档属于「测试生成产物」，降级为 REVIEW。
TEST_ARTIFACT_TOKENS = frozenset(
    {
        "test-results",
        "test_results",
        "playwright-report",
        "playwright_report",
        "blob-report",
        "htmlcov",
        ".tmp",
        "tmp",
        "temp",
        "e2e-out",
    }
)

# --------------------------------------------------------------------------
# SAFE_CANDIDATE：可重新生成的缓存
# --------------------------------------------------------------------------

#: 目录名命中即判为可重建缓存（Python / 测试 / 工具链）。
SAFE_CACHE_DIR_NAMES = frozenset(
    {
        "__pycache__",
        ".pytest_cache",
        ".mypy_cache",
        ".ruff_cache",
        ".hypothesis",
        ".pytype",
        ".cache",
        ".vite",
        ".parcel-cache",
        ".turbo",
        ".nyc_output",
    }
)

#: 后缀命中即判为字节码缓存。
SAFE_FILE_GLOBS = (
    "*.pyc",
    "*.pyo",
    "*.pyd",
    ".coverage",
    ".coverage.*",
    "coverage.xml",
    "*.coverage",
)

#: node_modules 内部这些子目录才可安全重建；其余 node_modules 内容走 REVIEW。
NODE_SAFE_SUBTOKENS = frozenset({".cache", ".vite", ".tmp"})

# --------------------------------------------------------------------------
# REVIEW：需人工确认
# --------------------------------------------------------------------------

#: 构建产物目录片段。
BUILD_DIR_TOKENS = frozenset({"dist", "build", "out", "storybook-static", ".next", ".nuxt", ".output"})

#: 测试残留 / 报告目录片段。
TEST_RESIDUE_TOKENS = frozenset(
    {
        "test-results",
        "test_results",
        "test-report",
        "test-reports",
        "playwright-report",
        "blob-report",
        "coverage",
        "htmlcov",
        "screenshots",
        "traces",
        "test-artifacts",
    }
)

#: 临时 / 备份文件：需要确认是否仍被引用。
REVIEW_FILE_GLOBS = (
    "*.tmp",
    "*.temp",
    "*.bak",
    "*.bak.*",
    "*.old",
    "*.orig",
    "*.rej",
    "*.swp",
    "*.swo",
    "*~",
    "*.log",
    "*.log.*",
    "*.out",
    "*.err",
    "*.pyc.bak",
)

# --------------------------------------------------------------------------
# HOLD：归属不明 / 禁止自动处理
# --------------------------------------------------------------------------

#: 明确属于「历史会话遗留」的路径片段（前缀或目录名匹配）。
HOLD_PATH_PREFIXES = (
    ".tmp_c57",
    ".tmp_c5",
    ".pytest_tmp",
    ".e2e-out",
    "_pending_recycle",
    "_cleanup_trash",
)

#: 明确属于交接 / 归属不明的文件名。
HOLD_FILE_NAMES = frozenset(
    {
        "WORK_HANDOFF.md",
        "FINAL-COMMIT-DIFF.txt",
        "rc-status-report.md",
    }
)

#: 其它会话的 WIP 工作目录命名特征（手工建立的时间戳目录）。
HOLD_DIR_TOKENS = frozenset({"wip", "inprogress", "in-progress", "scratch", "draft"})

#: pytest basetemp / 临时目录命名特征：属于「测试残留」，不是归属不明。
#: 这类目录会被大量复制（每个会话一份），是项目里最常见的体积黑洞之一。
PYTEST_TMP_PREFIXES = (".basetemp", "basetemp", ".bt-", ".bt_", "pytest-of-", "pytest-tmp", "pytest_temp")


def is_pytest_scratch_dir(name: str) -> bool:
    lower = name.lower()
    return any(lower.startswith(prefix.lower()) for prefix in PYTEST_TMP_PREFIXES)


# --------------------------------------------------------------------------
# 匹配工具
# --------------------------------------------------------------------------


def normalize_rel(rel: str) -> str:
    """统一成 posix 形式的小写无关比较用路径（保留原始大小写另存）。"""

    return rel.replace("\\", "/").strip("/")


def _any_glob(name: str, globs) -> bool:
    lower = name.lower()
    return any(fnmatch.fnmatch(lower, g.lower()) for g in globs)


def match_protected(rel: str, is_dir: bool) -> str | None:
    """返回保护原因；未命中返回 ``None``。"""

    rel = normalize_rel(rel)
    if not rel:
        return None
    parts = rel.split("/")
    name = parts[-1]
    lower_parts = [p.lower() for p in parts]

    if ".git" in lower_parts:
        return "Git 元数据 / 提交历史"

    if not is_dir:
        if _any_glob(name, SECRET_GLOBS):
            return "密钥 / 凭据文件"
        if _any_glob(name, DATA_BACKUP_GLOBS) and not in_test_artifact_context(rel):
            return "数据库 / 备份 / 归档文件"
        if _any_glob(name, DEPENDENCY_GLOBS):
            return "依赖清单或锁文件"
        if _any_glob(name, DEPLOY_GLOBS):
            return "部署 / 编排配置"

    for token, label in PROTECTED_DIR_LABELS.items():
        if token in lower_parts:
            return f"{label}目录（{token}）"

    return None


def match_business_doc(rel: str) -> bool:
    rel = normalize_rel(rel)
    ext = posixpath.splitext(rel)[1].lower()
    return ext in BUSINESS_DOC_EXTS


def in_test_artifact_context(rel: str) -> bool:
    """判断路径是否落在「测试临时产物」上下文里。

    按**路径片段**判断而不是整串子串匹配，避免 ``attempt`` / ``template`` 这类
    词被误判（早期版本用子串匹配踩过这个坑）。
    """

    for segment in normalize_rel(rel).lower().split("/"):
        if not segment:
            continue
        if segment in TEST_ARTIFACT_TOKENS:
            return True
        if segment.startswith((".tmp", "tmp_", "pt-", ".pytest_tmp")):
            return True
        if is_pytest_scratch_dir(segment):
            return True
    return False


def match_hold(rel: str, is_dir: bool) -> str | None:
    """HOLD 优先于其它非保护规则：归属不明的东西一律不许自动处理。"""

    rel = normalize_rel(rel)
    if not rel:
        return None
    parts = rel.split("/")
    name = parts[-1]
    lower_parts = [p.lower() for p in parts]
    lower_rel = rel.lower()

    if name in HOLD_FILE_NAMES:
        return "历史交接 / 归属不明文件"
    if any(tok in lower_parts for tok in HOLD_DIR_TOKENS):
        return "其它会话 WIP 目录"
    for prefix in HOLD_PATH_PREFIXES:
        if lower_rel.startswith(prefix) or f"/{prefix}" in lower_rel:
            return "历史会话遗留临时目录（归属不明）"
    if name.startswith(".tmp") or name.startswith("tmp_") or name == "tmp":
        return "临时目录 / 文件（归属不明）"
    return None


def match_safe_cache(rel: str, is_dir: bool) -> str | None:
    rel = normalize_rel(rel)
    if not rel:
        return None
    parts = rel.split("/")
    name = parts[-1]

    if is_dir and name.lower() in SAFE_CACHE_DIR_NAMES:
        return f"可重建缓存目录（{name}）"
    if not is_dir and _any_glob(name, SAFE_FILE_GLOBS):
        return "Python 字节码 / 覆盖率缓存"

    lower_parts = [p.lower() for p in parts]
    if "node_modules" in lower_parts:
        idx = lower_parts.index("node_modules")
        rest = lower_parts[idx + 1 :]
        if rest and rest[0] in NODE_SAFE_SUBTOKENS:
            return f"Node 构建缓存（node_modules/{rest[0]}）"
    return None


def match_review(rel: str, is_dir: bool) -> str | None:
    rel = normalize_rel(rel)
    if not rel:
        return None
    parts = rel.split("/")
    name = parts[-1]
    lower_parts = [p.lower() for p in parts]

    if is_dir:
        if name.lower() in BUILD_DIR_TOKENS:
            return f"构建产物目录（{name}），需确认是否仍被引用"
        if name.lower() in TEST_RESIDUE_TOKENS:
            return f"测试残留目录（{name}）"
        if PYTEST_TMP_PREFIXES and is_pytest_scratch_dir(name):
            return f"历史 pytest 临时目录（{name}）"
        if name.lower() == "node_modules":
            return "Node 依赖目录，需确认是否保留离线安装能力"
        if name.lower().endswith(".egg-info"):
            return "Python 打包元数据"
    else:
        if _any_glob(name, REVIEW_FILE_GLOBS):
            return "临时 / 日志 / 备份文件"
    return None
