"""ai_infra — 基础设施 API（Phase 9 / 覆盖点 6 + Phase 8 接线）。

零真实网络、零业务 DB 写入：经 main.app 打 /api/ai/health 与
/api/ai/models（TestClient 不触发 lifespan，不初始化数据库）。
"""
import main as app_main
from fastapi.testclient import TestClient


def _client() -> TestClient:
    return TestClient(app_main.app)


def test_health_endpoint_ok():
    resp = _client().get("/api/ai/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert body["registered_providers"] == 1
    assert body["registered_models"] == 3
    assert body["providers"][0]["provider_id"] == "mock"
    assert body["supported_task_types"] == [
        "bid_analysis", "document_summary", "solution_generation"]


def test_models_endpoint_lists_all():
    resp = _client().get("/api/ai/models")
    assert resp.status_code == 200
    models = resp.json()["models"]
    assert [m["model_id"] for m in models] == [
        "mock-analysis", "mock-embedding", "mock-generation"]
    for m in models:
        assert m["provider_id"] == "mock"
        assert m["enabled"] is True


def test_models_endpoint_capability_filter():
    c = _client()
    resp = c.get("/api/ai/models", params={"capability": "analysis"})
    assert resp.status_code == 200
    assert [m["model_id"] for m in resp.json()["models"]] == ["mock-analysis"]


def test_models_endpoint_rejects_unknown_capability():
    resp = _client().get("/api/ai/models", params={"capability": "bogus"})
    assert resp.status_code == 400
    assert resp.json()["detail"]["error_code"] == "invalid_capability"


def test_infra_endpoints_do_not_expose_business_ai():
    """基础设施端点只读；业务 AI 执行端点不存在（WAVE2-A 不开放）。

    注意：main.py 尾部【按 frontend/dist 是否存在条件注册】SPA catch-all
    （GET /{full_path:path}）。因此对不存在路径发 POST 有两种合法形态：
      - dist 在（本地/单端口部署）→ 405（路径被 GET catch-all 匹配、方法不匹配）
      - dist 不在（CI test job 不构建前端）→ 404（无路由匹配）
    两种都不是 200 业务执行——本断言的核心语义。
    """
    c = _client()
    assert c.post("/api/ai/execute").status_code in (404, 405)
    assert c.post("/api/ai/generate").status_code in (404, 405)
    # GET 不存在的业务子路径：两种环境均 404
    # （catch-all 在 → SPA fallback 对 api/ 前缀显式 404；不在 → 无路由 404）
    assert c.get("/api/ai/execute").status_code == 404
