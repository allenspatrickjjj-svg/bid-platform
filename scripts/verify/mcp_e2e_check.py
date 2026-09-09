"""V1.0-04-C — MCP 端到端真实验证（一次性脚本，不入库）。

1) 真实数据库初始化（Base.metadata.create_all）
2) 真实多租户数据准备（tenant / project / tender / solution / task package / job）
3) 真实 stdio JSON-RPC 会话：spawn 与 WorkBuddy 完全相同的入口
   `python backend/mcp_transport.py`（launcher 通道），
   握手 → tools/list → get_task_package → update_job_status → submit_result
4) 负向：未配置 token 的进程 → tools/call 必须 -32001
"""
import json
import os
import subprocess
import sys
import winreg
from pathlib import Path

# 仓库根按脚本位置推导（scripts/verify/ -> 上两级），均可用环境变量覆盖。
REPO_ROOT = Path(os.environ.get("BID_REPO_ROOT", Path(__file__).resolve().parents[2]))
BACKEND = str(Path(os.environ.get("BID_BACKEND", REPO_ROOT / "backend")))
# 子进程默认复用当前解释器；可用 BID_PYTHON 显式指定托管 venv 的 python.exe。
PY = os.environ.get("BID_PYTHON", sys.executable)
SERVER = os.path.join(BACKEND, "mcp_transport.py")
sys.path.insert(0, BACKEND)
os.chdir(BACKEND)


def user_env(name):
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as k:
        i = 0
        while True:
            try:
                n, v, _ = winreg.EnumValue(k, i)
                i += 1
            except OSError:
                return None
            if n.upper() == name.upper():
                return v


TOKEN = user_env("MCP_AUTH_TOKEN")
print("[env] MCP_AUTH_TOKEN:", "configured" if TOKEN else "MISSING")

# ---------------------------------------------------------------- 1) 建表
import main  # noqa: F401  （导入即执行 create_all + 默认账号 + 系统 RBAC）
from database import SessionLocal, engine
from sqlalchemy import inspect

tables = inspect(engine).get_table_names()
print("[db] tables:", len(tables))
assert len(tables) > 40, "真实库未初始化"

# ---------------------------------------------------------------- 2) 真实数据
import tenant as tenant_service
import enterprise as ent_service
import tender as tender_service
import solution as solution_service
import task_package as tp_service
import job as job_service
from models import Tenant, BizProject, AITaskPackage, AIJob

db = SessionLocal()
CODE = "mcp-demo"
t = db.query(Tenant).filter_by(code=CODE).first()
if t is None:
    t = tenant_service.create_tenant(db, CODE, "MCP 演示租户")
print("[data] tenant:", t.id, t.code)

p = db.query(BizProject).filter_by(tenant_id=t.id).first()
if p is None:
    p = ent_service.create_biz_project(db, t.id, "MCP 演示项目")
tenders = tender_service.list_tenders(db, t.id)
tdr = tenders[0] if tenders else tender_service.create_tender(db, t.id, "MCP 演示招标")
sols = solution_service.list_solutions(db, t.id)
sol = sols[0] if sols else solution_service.create_solution(db, t.id, tdr.id, "MCP 演示方案")

TASK_ID = "mcp-e2e-task-001"
pkg = db.query(AITaskPackage).filter_by(task_id=TASK_ID).first()
if pkg is None:
    ctx = tp_service.build_allowed_context(db, t.id, tender_id=tdr.id,
                                           solution_id=sol.id,
                                           allowed_document_ids=[1, 2])
    pkg = tp_service.create_task_package(db, t.id, project_id=p.id,
                                         objective="MCP 端到端验证",
                                         allowed_context=ctx, task_id=TASK_ID)
print("[data] task_package:", pkg.task_id)

job = db.query(AIJob).filter_by(tenant_id=t.id, job_type="external_task").first()
if job is None:
    job = job_service.create_job(db, t.id, "external_task",
                                 input_data={"solution_id": sol.id})
# 幂等推进状态机到 completed（让后续 update_job_status / submit_result 合法）
for target in ("running", "completed"):
    try:
        job_service.transition_job(db, job.id, target)
    except Exception as e:
        # 已处于更后状态时允许跳过
        print(f"  [transition {target}] skip:", e)
print("[data] job:", job.id, job.status)
TENANT_ID, JOB_ID = int(t.id), int(job.id)
db.close()

# ---------------------------------------------------------------- 3) 真实 stdio
def spawn(extra_env):
    env = dict(os.environ)
    env.update(extra_env)
    return subprocess.Popen([PY, SERVER], cwd=BACKEND, env=env,
                            stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, text=True, encoding="utf-8",
                            bufsize=1)


def rpc(p, msg, expect_response=True):
    p.stdin.write(json.dumps(msg) + "\n")
    p.stdin.flush()
    if not expect_response:
        return None
    line = p.stdout.readline()
    return json.loads(line)


base_env = {
    "MCP_AUTH_MODE": "launcher",
    "MCP_AUTH_TOKEN": TOKEN or "",
    "MCP_LAUNCHER_TENANT_ID": str(TENANT_ID),
    "MCP_LAUNCHER_TASK_ID": TASK_ID,
}

print("\n=== A) launcher 通道真实会话 ===")
proc = spawn(base_env)
init = rpc(proc, {"jsonrpc": "2.0", "id": 1, "method": "initialize",
                  "params": {"protocolVersion": "2025-06-18"}})
print("initialize  ->", init["result"]["serverInfo"], init["result"]["protocolVersion"])
rpc(proc, {"jsonrpc": "2.0", "method": "notifications/initialized", "params": {}},
    expect_response=False)
lst = rpc(proc, {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}})
print("tools/list  ->", len(lst["result"]["tools"]), "tools")

r1 = rpc(proc, {"jsonrpc": "2.0", "id": 3, "method": "tools/call",
                "params": {"name": "get_task_package", "arguments": {}}})
print("get_task_package ->", "OK" if "result" in r1 else r1.get("error"))
if "result" in r1:
    data = json.loads(r1["result"]["content"][0]["text"])
    print("   task_id =", data.get("task_id"), "| tenant_id =", data.get("tenant_id"))
    print("   objective =", data.get("objective"))

r2 = rpc(proc, {"jsonrpc": "2.0", "id": 4, "method": "tools/call",
                "params": {"name": "update_job_status",
                           "arguments": {"job_id": JOB_ID, "status": "awaiting_review"}}})
print("update_job_status ->", r2.get("result") or r2.get("error"))

r3 = rpc(proc, {"jsonrpc": "2.0", "id": 5, "method": "tools/call",
                "params": {"name": "submit_result",
                           "arguments": {"job_id": JOB_ID,
                                         "result": {"summary": "MCP 真实回写验证"}}}})
print("submit_result ->", r3.get("result") or r3.get("error"))

r4 = rpc(proc, {"jsonrpc": "2.0", "id": 6, "method": "tools/call",
                "params": {"name": "get_knowledge_context",
                           "arguments": {"task_id": TASK_ID}}})
print("get_knowledge_context ->", r4.get("result") or r4.get("error"))

proc.stdin.close()
proc.terminate()
err = proc.stderr.read()
print("stderr:", repr(err[:200]) if err else "(clean)")

print("\n=== B) 负向：未配置 token 的进程 ===")
neg = spawn({"MCP_AUTH_MODE": "launcher", "MCP_AUTH_TOKEN": "",
             "MCP_LAUNCHER_TENANT_ID": str(TENANT_ID)})
rpc(neg, {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})
n1 = rpc(neg, {"jsonrpc": "2.0", "id": 2, "method": "tools/call",
               "params": {"name": "get_task_package", "arguments": {}}})
print("no-token tools/call ->", n1.get("error"))
neg.stdin.close()
neg.terminate()

print("\n=== C) 负向：token 通道（标准客户端无带外凭证）===")
neg2 = spawn({"MCP_AUTH_MODE": "token", "MCP_AUTH_TOKEN": TOKEN or "",
              "MCP_LAUNCHER_TENANT_ID": str(TENANT_ID)})
rpc(neg2, {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})
n2 = rpc(neg2, {"jsonrpc": "2.0", "id": 2, "method": "tools/call",
                "params": {"name": "get_task_package", "arguments": {}}})
print("token-channel tools/call ->", n2.get("error"))
neg2.stdin.close()
neg2.terminate()

print("\nDONE")
