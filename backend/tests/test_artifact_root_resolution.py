"""C3-ARTIFACT-ROOT-01 — 制品根与业务数据根的解析契约。

为什么单独建这个文件：既有的 4 个制品测试（`test_artifact_download_tenant_access.py`、
`test_phase36_bid_assembly.py`、`test_phase36_docx.py`、`test_phase36_source_authority.py`）
全部把 `artifact_store.get_settings` monkeypatch 到 `tmp_path` 的正确根，
**没有任何一处校验部署 overlay 的真实取值** —— 这正是「测试全绿、生产 409」的成因。
本文件专门补这个盲区，并且至少一处直接加载仓库里的真实部署配置。

判定口径（与 docs/RELEASE_ENVIRONMENT_STATUS.md §13/§15 一致）：
* `BID_ARTIFACT_ROOT` = 制品目录，`artifact_store` 在其下拼 `tenant-<id>/`；
* `BID_DATA_ROOT`     = 业务文件根，模板/导入在其下拼 `templates|imports/<tenant>/`；
* 两者相同 → 制品落到 `<root>/tenant-<id>/`，与历史落盘
  `<root>/bid-artifacts/tenant-<id>/` 不一致 → 下载 409。

本文件不依赖 Docker / PostgreSQL / 网络，只读仓库内配置与本地文件系统。
"""
from __future__ import annotations

import hashlib
from pathlib import Path

import pytest
import yaml

import config
from artifact_store import ArtifactStoreError, LocalArtifactStore
from config import Settings, get_settings

REPO_ROOT = Path(__file__).resolve().parents[2]
BACKEND_DIR = Path(__file__).resolve().parents[1]
COMPOSE_RELEASE = REPO_ROOT / "deploy" / "local-prod" / "compose.release.yml"
COMPOSE_LOCAL = REPO_ROOT / "deploy" / "local-prod" / "docker-compose.yml"

# HEAD f41e77cb2856d503e32ea0f320970187e8433b72 的 `deploy/local-prod/compose.release.yml`
# 原文只有 BID_ARTIFACT_ROOT="/data"，没有 BID_DATA_ROOT。此处固化该形态作为负向控制，
# 用于证明「原始错误配置会被拒绝 / 会读不到历史文件」，而不依赖 git 历史是否可用。
HEAD_BUGGY_OVERLAY = {"BID_ARTIFACT_ROOT": "/data"}


def _api_env(compose_path: Path) -> dict:
    """取 compose 里 api 服务的 environment（真实文件，不做任何加工）。"""
    assert compose_path.is_file(), f"部署配置缺失: {compose_path}"
    doc = yaml.safe_load(compose_path.read_text(encoding="utf-8"))
    env = doc["services"]["api"]["environment"]
    assert isinstance(env, dict)
    return env


def _bid_keys(env: dict) -> dict:
    """只保留 BID_* 字面量键：compose 里其它键是 `${...}` 占位符，不是配置真值。"""
    return {k: v for k, v in env.items() if k.startswith("BID_") and isinstance(v, str)}


def _settings_from(env: dict) -> Settings:
    """用给定 env 构造 Settings（init 参数优先级最高，不受外部环境影响）。"""
    return Settings(**env)


def _digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


# 绝对路径形态的部署根（`/data`、`/data/bid-artifacts`）在 Windows 上会被解析成
# `<当前 cwd 盘符>:\data\…`。任何把这些值喂给 `LocalArtifactStore(root)` 的测试都可能
# 在仓库与 `tmp_path` 之外建目录（C3-ARTIFACT-ROOT-06 之前 `__init__` 会 mkdir；
# 现在构造器已改为零副作用，但测试仍不得把部署真值传给构造器，以防构造器行为回退），
# 进而在盘符根留下 `\data\bid-artifacts`，并改变同环境下
# `llm.is_containerized()` 的判定（它只看 `<盘符>:\data` 是否存在）。
# 因此凡是「只用配置真值做路径组合验证」的地方，一律用本函数装配实例，不落盘。
FORBIDDEN_STORE_ARGS = ("/data", "bid_artifact_root", "get_settings", "settings")


def _store_no_create(root: str | Path) -> LocalArtifactStore:
    """装配**不触碰文件系统**的 `LocalArtifactStore`，仅用于纯路径组合验证。

    不经过构造器（防构造器未来恢复 mkdir 等副作用）；`root` 仍按构造器的语义
    `resolve()`，`_path()` 的组合与逃逸检查完全不变。
    """
    store = object.__new__(LocalArtifactStore)
    store.root = Path(root).resolve()
    return store


# ---------------------------------------------------------------------------
# 1. 实际部署配置加载（真实文件，不是手写常量）
# ---------------------------------------------------------------------------


def test_deploy_overlay_release_declares_split_roots():
    env = _api_env(COMPOSE_RELEASE)
    artifact = env.get("BID_ARTIFACT_ROOT")
    data = env.get("BID_DATA_ROOT")
    assert artifact, "compose.release.yml 必须显式声明 BID_ARTIFACT_ROOT"
    assert data, "compose.release.yml 必须显式声明 BID_DATA_ROOT（C3 修复的一部分）"
    # 制品目录必须以 /bid-artifacts 结尾：artifact_store 会在其下拼 tenant-<id>/
    assert artifact.rstrip("/").endswith("/bid-artifacts"), artifact
    assert artifact.rstrip("/") != data.rstrip("/"), "两值相同即 C3 缺陷形态"


def test_deploy_overlay_local_prod_declares_split_roots():
    env = _api_env(COMPOSE_LOCAL)
    artifact = env.get("BID_ARTIFACT_ROOT")
    data = env.get("BID_DATA_ROOT")
    assert artifact and data
    assert str(artifact).rstrip("/").endswith("/bid-artifacts"), artifact
    assert str(artifact).rstrip("/") != str(data).rstrip("/")


def test_real_deploy_overlay_is_accepted_by_settings(monkeypatch):
    """真实 overlay 能被 Settings 接受，且解析出的制品根指向历史落盘目录。"""
    monkeypatch.delenv("BID_ARTIFACT_ROOT", raising=False)
    monkeypatch.delenv("BID_DATA_ROOT", raising=False)
    env = _bid_keys(_api_env(COMPOSE_RELEASE))
    s = _settings_from(env)
    assert s.bid_artifact_root.rstrip("/").endswith("/bid-artifacts")
    assert s.bid_data_root.rstrip("/") == "/data"
    # 历史制品真实落盘形状：<BID_ARTIFACT_ROOT>/tenant-<id>/<key>
    # 这里取的是真实 overlay 的绝对根，因此**只装配、不构造目录**（见 _store_no_create）。
    store = _store_no_create(s.bid_artifact_root)
    expected = Path(s.bid_artifact_root).resolve() / "tenant-3" / "assembly-1" / "v1" / "x.docx"
    assert store._path(3, "assembly-1/v1/x.docx") == expected.resolve()


# ---------------------------------------------------------------------------
# 2/3/4/5. 默认值、OS env 覆盖、overlay 覆盖、缓存刷新
# ---------------------------------------------------------------------------


def test_defaults_are_distinct_and_match_dev_layout(monkeypatch):
    for key in ("BID_ARTIFACT_ROOT", "BID_DATA_ROOT", "APP_ENV"):
        monkeypatch.delenv(key, raising=False)
    s = config.reload_settings()
    assert Path(s.bid_artifact_root).name == "bid-artifacts"
    assert Path(s.bid_artifact_root).resolve().is_relative_to(BACKEND_DIR.resolve())
    assert s.bid_data_root == "/data"
    assert Path(s.bid_artifact_root).resolve() != Path(s.bid_data_root).resolve()


def test_os_env_overrides_defaults(monkeypatch, tmp_path):
    art = tmp_path / "bid-artifacts"
    data = tmp_path / "data"
    monkeypatch.setenv("BID_ARTIFACT_ROOT", str(art))
    monkeypatch.setenv("BID_DATA_ROOT", str(data))
    s = config.reload_settings()
    assert Path(s.bid_artifact_root).resolve() == art.resolve()
    assert Path(s.bid_data_root).resolve() == data.resolve()


def test_overlay_overrides_defaults():
    """部署 overlay 的取值优先于字段默认值（overlay 即容器注入的 env）。"""
    overlay = {"BID_ARTIFACT_ROOT": "/data/bid-artifacts", "BID_DATA_ROOT": "/data"}
    s = _settings_from(overlay)
    assert s.bid_artifact_root == "/data/bid-artifacts"
    assert s.bid_data_root == "/data"


def test_settings_cache_refresh_behavior(monkeypatch, tmp_path):
    """缓存刷新语义：未 reload 时沿用旧值（进程内单例），reload 后生效。"""
    monkeypatch.setenv("BID_DATA_ROOT", str(tmp_path / "d1"))
    first = config.reload_settings()
    assert first.bid_data_root == str(tmp_path / "d1")

    monkeypatch.setenv("BID_DATA_ROOT", str(tmp_path / "d2"))
    # 未刷新 → 仍是缓存实例（同一对象）
    assert get_settings() is first
    assert get_settings().bid_data_root == str(tmp_path / "d1")

    refreshed = config.reload_settings()
    assert refreshed is not first
    assert refreshed.bid_data_root == str(tmp_path / "d2")


# ---------------------------------------------------------------------------
# 6/7/8. 双租户上传读取 + 跨租户拒绝
# ---------------------------------------------------------------------------


def test_tenant1_upload_and_read(tmp_path):
    store = LocalArtifactStore(tmp_path / "bid-artifacts")
    payload = b"tenant-one-bytes"
    digest, size = store.put_once(1, "assembly-1/v1/a.docx", payload)
    assert size == len(payload) and digest == _digest(payload)
    assert store.read_verified(1, "assembly-1/v1/a.docx", digest) == payload


def test_tenant2_upload_and_read(tmp_path):
    store = LocalArtifactStore(tmp_path / "bid-artifacts")
    payload = b"tenant-two-bytes"
    digest, _ = store.put_once(2, "assembly-1/v1/a.docx", payload)
    assert store.read_verified(2, "assembly-1/v1/a.docx", digest) == payload


def test_same_key_is_physically_isolated_between_tenants(tmp_path):
    store = LocalArtifactStore(tmp_path / "bid-artifacts")
    d1, _ = store.put_once(1, "assembly-1/v1/a.docx", b"one")
    d2, _ = store.put_once(2, "assembly-1/v1/a.docx", b"two")
    assert d1 != d2
    assert store._path(1, "assembly-1/v1/a.docx") != store._path(2, "assembly-1/v1/a.docx")
    assert store.read_verified(1, "assembly-1/v1/a.docx", d1) == b"one"
    assert store.read_verified(2, "assembly-1/v1/a.docx", d2) == b"two"


def test_cross_tenant_read_is_denied(tmp_path):
    store = LocalArtifactStore(tmp_path / "bid-artifacts")
    digest, _ = store.put_once(1, "assembly-1/v1/a.docx", b"only-tenant-1")
    with pytest.raises(ArtifactStoreError) as exc:
        store.read_verified(2, "assembly-1/v1/a.docx", digest)
    assert "missing" in str(exc.value)


def test_path_escape_is_denied(tmp_path):
    store = LocalArtifactStore(tmp_path / "bid-artifacts")
    for bad in ("../escape.docx", "/abs.docx"):
        with pytest.raises(ArtifactStoreError):
            store._path(1, bad)


# ---------------------------------------------------------------------------
# 9/10/11/12. 历史制品、文件不存在、重复上传、删除后不可读
# ---------------------------------------------------------------------------


def test_historical_layout_is_readable(tmp_path):
    """历史落盘形状（tenant-N/assembly-M/vK/<uuid>.docx）在修复后仍可读。

    这里刻意「手工」按历史形状造文件再读，证明读取侧没有引入任何额外层级；
    真实 dev 制品见下一个用例。
    """
    root = tmp_path / "bid-artifacts"
    legacy = root / "tenant-1" / "assembly-1" / "v1" / "abcdef.docx"
    legacy.parent.mkdir(parents=True)
    payload = b"legacy-artifact-bytes"
    legacy.write_bytes(payload)

    store = LocalArtifactStore(root)
    assert store.read_verified(1, "assembly-1/v1/abcdef.docx", _digest(payload)) == payload


def test_real_dev_artifacts_are_readable_when_present():
    """直接读取开发机上真实存在的历史制品（只读，不写入、不迁移）。

    在没有历史制品的干净检出（CI）上，本用例只校验默认根形状，不产生写入；
    不使用 skip，也不放宽断言。
    """
    root = Path(get_settings().bid_artifact_root)
    assert root.resolve() == (BACKEND_DIR / "data" / "bid-artifacts").resolve()
    files = [p for p in root.rglob("*") if p.is_file()] if root.is_dir() else []
    if files:
        target = sorted(files)[0]
        rel = target.relative_to(root.resolve()).as_posix()
        tenant_dir, _, key = rel.partition("/")
        assert tenant_dir.startswith("tenant-"), rel
        tenant_id = int(tenant_dir.split("-", 1)[1])
        expected = _digest(target.read_bytes())
        assert LocalArtifactStore(root).read_verified(tenant_id, key, expected) == target.read_bytes()


def test_missing_file_raises_store_error(tmp_path):
    store = LocalArtifactStore(tmp_path / "bid-artifacts")
    with pytest.raises(ArtifactStoreError) as exc:
        store.read_verified(1, "assembly-1/v1/nope.docx", _digest(b"x"))
    assert "missing" in str(exc.value)


def test_duplicate_upload_is_rejected(tmp_path):
    store = LocalArtifactStore(tmp_path / "bid-artifacts")
    store.put_once(1, "assembly-1/v1/a.docx", b"first")
    with pytest.raises(ArtifactStoreError) as exc:
        store.put_once(1, "assembly-1/v1/a.docx", b"second")
    assert "already exists" in str(exc.value)


def test_after_delete_read_fails(tmp_path):
    store = LocalArtifactStore(tmp_path / "bid-artifacts")
    digest, _ = store.put_once(1, "assembly-1/v1/a.docx", b"gone")
    store.delete_if_exists(1, "assembly-1/v1/a.docx")
    with pytest.raises(ArtifactStoreError):
        store.read_verified(1, "assembly-1/v1/a.docx", digest)


# ---------------------------------------------------------------------------
# 13/14. 负向控制（原始错误配置）与正向控制（修复后配置）
# ---------------------------------------------------------------------------


def test_negative_control_head_buggy_overlay_is_rejected(monkeypatch):
    """HEAD 的 `BID_ARTIFACT_ROOT=/data`（无 BID_DATA_ROOT）必须被配置层拒绝。

    该形态下 artifact_store 会读 `<root>/tenant-<id>/…`，而历史文件在
    `<root>/bid-artifacts/tenant-<id>/…` —— 2026-11-30 的全量 409 即由此产生。
    """
    monkeypatch.delenv("BID_DATA_ROOT", raising=False)
    with pytest.raises(Exception) as exc:
        _settings_from(HEAD_BUGGY_OVERLAY)
    assert "BID_DATA_ROOT" in str(exc.value)


def test_negative_control_wrong_root_cannot_read(tmp_path):
    """错误根（少一层 bid-artifacts）读不到历史文件 → 复现 409 的前置条件。"""
    real_root = tmp_path / "data" / "bid-artifacts"
    wrong_root = tmp_path / "data"  # 等价于 HEAD 的 BID_ARTIFACT_ROOT="/data"
    payload = b"historical"
    legacy = real_root / "tenant-1" / "assembly-1" / "v1" / "a.docx"
    legacy.parent.mkdir(parents=True)
    legacy.write_bytes(payload)

    wrong = LocalArtifactStore(wrong_root)
    assert wrong._path(1, "assembly-1/v1/a.docx") != legacy.resolve()
    with pytest.raises(ArtifactStoreError) as exc:
        wrong.read_verified(1, "assembly-1/v1/a.docx", _digest(payload))
    assert "missing" in str(exc.value)


def test_positive_control_correct_root_reads_history(tmp_path):
    """修复后的根（<root>/bid-artifacts）读同一历史文件成功。"""
    real_root = tmp_path / "data" / "bid-artifacts"
    payload = b"historical"
    legacy = real_root / "tenant-1" / "assembly-1" / "v1" / "a.docx"
    legacy.parent.mkdir(parents=True)
    legacy.write_bytes(payload)

    store = LocalArtifactStore(real_root)
    assert store.read_verified(1, "assembly-1/v1/a.docx", _digest(payload)) == payload


# ---------------------------------------------------------------------------
# 附加：写/读/删共用同一解析规则
# ---------------------------------------------------------------------------


def test_all_operations_resolve_to_identical_path(tmp_path):
    store = LocalArtifactStore(tmp_path / "bid-artifacts")
    key = "assembly-9/v2/b.docx"
    path = store._path(9, key)
    digest, _ = store.put_once(9, key, b"same-path")
    assert path.is_file(), "写入必须落在 _path() 解析出的位置"
    assert store.read_verified(9, key, digest) == b"same-path"
    store.delete_if_exists(9, key)
    assert not path.exists(), "删除必须命中同一解析位置"


def test_equal_roots_are_rejected_by_settings():
    with pytest.raises(Exception) as exc:
        _settings_from({"BID_ARTIFACT_ROOT": "/data", "BID_DATA_ROOT": "/data"})
    assert "不能相同" in str(exc.value)


# ---------------------------------------------------------------------------
# 附加：环境变量 → Settings → 默认构造器 的端到端链路
# ---------------------------------------------------------------------------


def test_env_config_drives_default_store_constructor(monkeypatch, tmp_path):
    """不显式传 root 时，`LocalArtifactStore()` 必须落在配置解析出的制品根。

    这条链路此前没有任何断言覆盖（既有测试都显式传 tmp root 或 patch get_settings），
    正是部署配置出错却无人发现的直接原因。
    """
    root = tmp_path / "data" / "bid-artifacts"
    data = tmp_path / "data"
    monkeypatch.setenv("BID_ARTIFACT_ROOT", str(root))
    monkeypatch.setenv("BID_DATA_ROOT", str(data))
    config.reload_settings()

    store = LocalArtifactStore()
    assert store.root == root.resolve()
    digest, _ = store.put_once(7, "assembly-1/v1/e2e.docx", b"e2e")
    assert store.read_verified(7, "assembly-1/v1/e2e.docx", digest) == b"e2e"
    assert (root / "tenant-7" / "assembly-1" / "v1" / "e2e.docx").is_file()


def test_business_roots_follow_settings_single_authority(monkeypatch, tmp_path):
    """制品/模板/导入三条路径必须来自同一条权威解析链（config.get_settings）。

    `template_library._root()` 与 `import_intel_service.artifact_root()` 曾各自
    裸读环境变量，`.env` 只对一半模块生效；改成走 Settings 后此处锁定该契约。
    """
    art = tmp_path / "bid-artifacts"
    biz = tmp_path / "business-data"
    monkeypatch.setenv("BID_ARTIFACT_ROOT", str(art))
    monkeypatch.setenv("BID_DATA_ROOT", str(biz))
    s = config.reload_settings()

    import import_intel_service
    import template_library

    assert Path(s.bid_artifact_root).resolve() == art.resolve()
    assert Path(template_library._root()).resolve() == biz.resolve()
    assert Path(import_intel_service.artifact_root()).resolve() == biz.resolve()
    assert LocalArtifactStore().root == art.resolve()
    # 业务根与制品根必须互不相同（否则模板树会挤进制品树）
    assert Path(template_library._root()).resolve() != LocalArtifactStore().root


# ---------------------------------------------------------------------------
# 附加：测试自身的路径隔离（防回归 —— 不得把真实部署根交给 store 构造/写入路径）
# ---------------------------------------------------------------------------


def test_store_construction_stays_inside_tmp_path(tmp_path):
    """真实构造器/写入只允许落在 `tmp_path` 内，写入路径必须在其中。"""
    root = tmp_path / "bid-artifacts"
    store = LocalArtifactStore(root)

    assert store.root == root.resolve()
    assert tmp_path.resolve() in store.root.parents

    digest, _ = store.put_once(1, "assembly-1/v1/isolated.docx", b"isolated")
    written = store._path(1, "assembly-1/v1/isolated.docx")
    assert written.is_file()
    assert tmp_path.resolve() in written.parents
    assert store.read_verified(1, "assembly-1/v1/isolated.docx", digest) == b"isolated"


def test_constructor_is_side_effect_free(tmp_path):
    """构造器只解析路径，不创建目录；读/删缺失路径也不得建目录。"""
    root = tmp_path / "bid-artifacts"
    store = LocalArtifactStore(root)
    assert store.root == root.resolve()
    assert not root.exists()
    with pytest.raises(ArtifactStoreError) as exc:
        store.read_verified(1, "assembly-1/v1/nope.docx", _digest(b"x"))
    assert "missing" in str(exc.value)
    store.delete_if_exists(1, "assembly-1/v1/nope.docx")
    assert not root.exists()


def test_write_is_the_only_operation_that_creates_directories(tmp_path):
    """目录只在写入时创建（put_once → path.parent.mkdir），读/删不落盘。"""
    root = tmp_path / "bid-artifacts"
    store = LocalArtifactStore(root)
    assert not root.exists()
    digest, _ = store.put_once(1, "assembly-1/v1/a.docx", b"write")
    assert root.is_dir()
    assert (root / "tenant-1" / "assembly-1" / "v1" / "a.docx").is_file()
    assert store.read_verified(1, "assembly-1/v1/a.docx", digest) == b"write"


def test_explicit_roots_on_separate_drives_are_accepted_and_scoped(tmp_path):
    """显式双根分处不同盘符（POSIX 为不同目录树）时：合法、互不等、制品路径不串根。"""
    import os

    art = tmp_path / "bid-artifacts"
    if os.name == "nt":
        other_drive = "D:" if tmp_path.drive.upper() != "D:" else "E:"
        data = Path(other_drive + "/data")
    else:
        data = Path("/var/tmp/bid-data-root-test")
    s = Settings(_env_file=None, BID_ARTIFACT_ROOT=str(art), BID_DATA_ROOT=str(data))
    assert Path(s.bid_artifact_root).resolve() == art.resolve()
    assert Path(s.bid_data_root).resolve() == data.resolve()
    assert art.resolve() != data.resolve()
    store = _store_no_create(s.bid_artifact_root)
    resolved = store._path(1, "assembly-1/v1/x.docx")
    assert art.resolve() in resolved.parents
    assert data.resolve() not in resolved.parents
    if os.name == "nt":
        assert resolved.drive == art.resolve().drive
    assert not art.exists()


def test_legacy_artifact_root_only_env_still_accepted(monkeypatch, tmp_path):
    """旧式配置（只设 BID_ARTIFACT_ROOT、未设 BID_DATA_ROOT）仍合法：业务根默认 /data。"""
    monkeypatch.delenv("BID_DATA_ROOT", raising=False)
    art = tmp_path / "bid-artifacts"
    s = Settings(_env_file=None, BID_ARTIFACT_ROOT=str(art))
    assert Path(s.bid_artifact_root).resolve() == art.resolve()
    assert s.bid_data_root == "/data"
    assert Path(s.bid_data_root).resolve() != art.resolve()


def test_equal_roots_with_equivalent_spelling_are_rejected(tmp_path):
    """同一根的不同写法（`/x` vs `/x/.`）必须在 resolve 后判等并拒绝。"""
    root = tmp_path / "data"
    with pytest.raises(Exception) as exc:
        Settings(_env_file=None, BID_ARTIFACT_ROOT=str(root), BID_DATA_ROOT=str(root / "."))
    assert "不能相同" in str(exc.value)


def test_no_store_call_uses_real_deploy_root():
    """静态契约：本文件任何 `LocalArtifactStore(...)` 调用都不得传入部署真值。

    `/data`、`/data/bid-artifacts` 在 Windows 上是「当前盘符根下的绝对路径」，
    即便构造器当前不创建目录（C3-ARTIFACT-ROOT-06），也不得把部署真值传入——
    避免构造器行为回退或读操作触发创建时在仓库与 tmp_path 之外落盘，并让同环境的
    `llm.is_containerized()` 判定翻转。此断言把该形态钉死为失败。
    """
    import ast

    source = Path(__file__).read_text(encoding="utf-8")
    tree = ast.parse(source)
    offenders = []
    for node in ast.walk(tree):
        if (isinstance(node, ast.Call)
                and isinstance(node.func, ast.Name)
                and node.func.id == "LocalArtifactStore"):
            segment = ast.get_source_segment(source, node) or ""
            hit = [tok for tok in FORBIDDEN_STORE_ARGS if tok in segment]
            if hit:
                offenders.append((segment, hit))

    assert not offenders, f"测试不得把真实部署根传给 store 构造/写入路径: {offenders}"


def test_platform_info_reports_settings_roots(monkeypatch, tmp_path):
    """诊断端点必须回报 Settings 解析出的双根（不再裸读 OS env）。"""
    from routers import platform_info

    class _Result:
        def scalar(self):
            return "rev"

    class _Conn:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def execute(self, *args, **kwargs):
            return _Result()

    class _Inspector:
        def get_table_names(self):
            return set(platform_info.FEATURE_TABLES.values()) | {"alembic_version"}

    class _Bind:
        def connect(self):
            return _Conn()

    class _DB:
        def get_bind(self):
            return _Bind()

    monkeypatch.setattr(platform_info, "inspect", lambda bind: _Inspector())

    art = tmp_path / "bid-artifacts"
    biz = tmp_path / "business-data"
    monkeypatch.setenv("BID_ARTIFACT_ROOT", str(art))
    monkeypatch.setenv("BID_DATA_ROOT", str(biz))
    config.reload_settings()
    payload = platform_info.info_api(tenant_id=1, db=_DB(), user=object())
    assert payload["artifact_root"] == str(art)
    assert payload["data_root"] == str(biz)

    for key in ("BID_ARTIFACT_ROOT", "BID_DATA_ROOT"):
        monkeypatch.delenv(key, raising=False)
    config.reload_settings()
    default_payload = platform_info.info_api(tenant_id=1, db=_DB(), user=object())
    assert Path(default_payload["artifact_root"]).name == "bid-artifacts"
    assert Path(default_payload["artifact_root"]).resolve().is_relative_to(BACKEND_DIR.resolve())
    assert default_payload["data_root"] == "/data"


def _load_layout_checker():
    import importlib.util

    path = Path(__file__).resolve().parents[2] / "scripts" / "ops" / "check_c3_business_data_layout.py"
    assert path.is_file(), f"兼容核对脚本缺失: {path}"
    spec = importlib.util.spec_from_file_location("c3_layout_checker", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_layout_checker_detects_legacy_data_read_only(tmp_path):
    checker = _load_layout_checker()
    art = tmp_path / "bid-artifacts"
    data = tmp_path / "data"
    legacy = art / "templates" / "tenant-3" / "old.docx"
    legacy.parent.mkdir(parents=True)
    legacy.write_bytes(b"legacy-bytes")
    snapshot = lambda: sorted(
        (str(p.relative_to(tmp_path)), p.stat().st_mtime_ns, p.stat().st_size)
        for p in tmp_path.rglob("*"))
    before = snapshot()
    report = checker.evaluate_layout(art, data)
    assert report["verdict"] == "LEGACY_DATA_PRESENT"
    assert report["exit_code"] == 2
    assert report["summary"] == {"legacy_file_count": 1, "current_file_count": 0}
    assert checker.main(["--artifact-root", str(art), "--data-root", str(data), "--json"]) == 2
    assert snapshot() == before


def test_layout_checker_clean_and_equal_roots(tmp_path):
    checker = _load_layout_checker()
    art = tmp_path / "bid-artifacts"
    data = tmp_path / "data"
    (data / "templates" / "tenant-1").mkdir(parents=True)
    (data / "templates" / "tenant-1" / "new.docx").write_bytes(b"new")
    report = checker.evaluate_layout(art, data)
    assert report["verdict"] == "OK_NO_MIGRATION"
    assert report["exit_code"] == 0
    same = checker.evaluate_layout(data, data)
    assert same["verdict"] == "ROOTS_IDENTICAL"
    assert same["exit_code"] == 2
