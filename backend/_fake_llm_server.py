"""临时用的假 OpenAI 兼容服务，仅用于验证 llm.py 的真实调用分支。"""
import json
from http.server import BaseHTTPRequestHandler, HTTPServer

PARSED = {
    "project_info": {
        "project_name": "【LLM】某市应急指挥平台项目",
        "project_code": "ZB-LLM-001",
        "tenderer": "某市应急管理局",
        "agency": "某招标代理",
        "budget": "860 万元",
        "deadline": "2026-10-15 09:30",
        "open_time": "2026-10-15 10:00",
    },
    "score_items": [
        {"category": "技术", "name": "技术方案", "max": 20, "requirement": "架构合理、符合等保三级"},
        {"category": "商务", "name": "售后服务", "max": 10, "requirement": "7×24 响应"},
        {"category": "价格", "name": "投标报价", "max": 20, "requirement": "最低价为基准价"},
    ],
    "abolishments": ["逾期递交", "超限价"],
    "risks": [{"type": "歧义", "desc": "质保期表述前后不一致"}],
    "tasks": [{"name": "技术方案编制", "assignee": "技术负责人", "deadline": "10-08", "status": "未开始"}],
}


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_POST(self):
        n = int(self.headers.get("Content-Length", 0))
        body = json.loads(self.rfile.read(n) or b"{}")
        prompt = body["messages"][-1]["content"]

        if "招标文件原文开始" in prompt:
            payload = PARSED
        elif "待编制模块" in prompt:
            payload = {
                "title": "技术方案（技术）",
                "outline": ["一、总体架构", "二、实现路径"],
                "content": "【LLM 生成】本方案采用分层解耦架构……",
                "key_points": ["可用性 ≥ 99.99%"],
                "materials_needed": ["检测报告"],
            }
        elif "评分点：" in prompt:
            payload = {
                "strategy": "【LLM 生成】优先补齐量化证明材料。",
                "actions": ["动作A", "动作B"],
                "evidence": ["业绩合同"],
                "risk": "存在失分风险",
            }
        else:
            payload = {"ok": True}

        resp = {
            "choices": [{"message": {"content": "```json\n" + json.dumps(payload, ensure_ascii=False) + "\n```"}}]
        }
        data = json.dumps(resp).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


HTTPServer(("127.0.0.1", 18099), H).serve_forever()
