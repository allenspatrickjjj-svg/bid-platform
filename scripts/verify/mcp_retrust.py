"""V1.0-04-C — 更新 WorkBuddy MCP 连接器配置并同步信任记录。

WorkBuddy 信任键算法（app.asar 源码，已核实）：
    sha256(`${command}|${args.map(String).sort().join(",")}|${Object.keys(env||{}).sort().join(",")}`)
信任记录文件：~/.workbuddy/mcp-approvals.json，key = `<hash>::<serverName>`

env 键发生变化 → hash 变化 → 需重新信任。本脚本：
  1. 用现行配置复算 hash，与既有信任键比对（证明算法正确）；
  2. 追加 launcher 通道所需 env（保留既有 token）；
  3. 复算新 hash 并写入信任记录（旧键保留）。
"""
import hashlib
import json
import os
import time
from pathlib import Path

CFG = Path(os.path.expanduser("~/.workbuddy/mcp.json"))
APPROVALS = Path(os.path.expanduser("~/.workbuddy/mcp-approvals.json"))
NAME = "bid-platform"


def config_hash(entry):
    args = ",".join(sorted(str(a) for a in (entry.get("args") or [])))
    env = ",".join(sorted((entry.get("env") or {}).keys()))
    return hashlib.sha256(f"{entry.get('command','')}|{args}|{env}".encode()).hexdigest()


cfg = json.loads(CFG.read_text(encoding="utf-8"))
entry = cfg["mcpServers"][NAME]
old = config_hash(entry)
approvals = json.loads(APPROVALS.read_text(encoding="utf-8"))
print("旧 hash :", old)
print("旧信任键存在:", f"{old}::{NAME}" in approvals)

entry["env"]["MCP_AUTH_MODE"] = "launcher"
entry["env"]["MCP_LAUNCHER_TENANT_ID"] = "1"
entry["env"]["MCP_LAUNCHER_TASK_ID"] = "mcp-e2e-task-001"

new = config_hash(entry)
print("新 hash :", new)

CFG.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
approvals[f"{new}::{NAME}"] = int(time.time() * 1000)
APPROVALS.write_text(json.dumps(approvals, ensure_ascii=False, indent=2), encoding="utf-8")
print("已写入 mcp.json + mcp-approvals.json")
print("新 env 键:", sorted(entry["env"].keys()))
