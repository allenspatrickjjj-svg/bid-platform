# 验证 V1.0-18 配置目录解析修复：
# 1) 模拟容器布局（backend -> <sim>/app，packages -> <sim>/app/packages），
#    证明旧写法 parents[2] 指向错误路径，而修复后能正确加载。
# 2) 证明仓库原布局（backend/ai/...）行为不变。
import os, shutil, subprocess, sys, tempfile
from pathlib import Path

# 仓库根按脚本位置推导（scripts/verify/ -> 上两级），可覆盖。
PY = os.environ.get("BID_PYTHON", sys.executable)
REPO = Path(os.environ.get("BID_REPO_ROOT", Path(__file__).resolve().parents[2]))

sim_root = Path(tempfile.mkdtemp(prefix="dockersim_"))
app = sim_root / "app"
shutil.copytree(REPO / "backend", app, ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "tests"))
shutil.copytree(REPO / "packages", app / "packages")

print("模拟容器布局:")
print("  app           =", app)
print("  config_loader =", app / "ai" / "config_loader.py")
print("  packages      =", app / "packages" / "config")

# 旧写法解析结果
old_resolved = (app / "ai" / "config_loader.py").resolve().parents[2] / "packages" / "config"
print("\n[旧写法] parents[2]/packages/config =", old_resolved)
print("         存在?", old_resolved.is_dir(), "  <-- False 即容器内配置缺失（真实缺陷）")

# 修复后：在模拟布局下真实 import 并 load_all
code = r'''
import sys
sys.path.insert(0, r"%s")
from ai.config_loader import load_all, _default_config_dir
d = _default_config_dir()
print("解析到的配置目录 =", d)
print("存在 =", d.is_dir())
prov_reg, model_reg, routing = load_all()
print("Provider 数量 =", len(prov_reg.list_providers() if hasattr(prov_reg,'list_providers') else []))
print("routing keys  =", list(routing.keys())[:5])
print("LOAD_OK")
''' % str(app)

env = dict(os.environ)
r = subprocess.run([PY, "-c", code], capture_output=True, text=True, env=env, cwd=str(app))
print("\n[修复后 · 模拟容器布局] 真实加载:")
print(r.stdout.strip() or r.stderr.strip()[-1500:])

# 环境变量覆盖验证
env2 = dict(os.environ)
env2["BID_CONFIG_DIR"] = str(REPO / "packages" / "config")
r2 = subprocess.run([PY, "-c", code], capture_output=True, text=True, env=env2, cwd=str(app))
print("\n[环境变量 BID_CONFIG_DIR 覆盖] ")
print("  行数:", len(r2.stdout.strip().splitlines()))
print("  ", r2.stdout.strip().splitlines()[1] if len(r2.stdout.strip().splitlines()) > 1 else r2.stderr[-500:])

# 仓库原布局不变
code3 = r'''
import sys
sys.path.insert(0, r"%s")
from ai.config_loader import _default_config_dir
d=_default_config_dir()
print("仓库布局解析 =", d)
print("是仓库真实配置目录 =", str(d).replace("\\","/").endswith("bid-platform/packages/config"))
''' % str(REPO / "backend")
r3 = subprocess.run([PY, "-c", code3], capture_output=True, text=True, cwd=str(REPO / "backend"))
print("\n[回归 · 仓库原布局]")
print(r3.stdout.strip() or r3.stderr[-800:])

shutil.rmtree(sim_root, ignore_errors=True)
