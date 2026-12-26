"""【DEPRECATED — Phase 40 起冻结，仅作既有调用点的兼容回退通道】

本模块是 V0.1 时代的直连适配器（OpenAI 兼容协议），**新增代码禁止直接 import**。
新能力一律走能力路由 + 统一服务：
    from ai.service import get_service
    get_service().generate_with_fallback(
        "<capability>", system_prompt=..., user_prompt=..., legacy_chat_json=chat_json)
（``legacy_chat_json`` 仅允许在平台实际执行前不可用时选择；已进入平台执行链后的失败不得回退并产生第二次 Provider 请求。）

当前获准直接引用本模块的模块（静态守卫测试 test_phase40_governance.py 锁定）：
  - routers/ai.py      ：AI 引擎设置页的配置读写/连通性测试（产品功能，非生成路径）
  - routers/biddoc.py  ：招标文件解析的既有回退通道（待后续 phase 迁移）
  - ai/service.py      ：仅以 ``legacy_chat_json`` 参数形式接收，不直接 import

可插拔 LLM 适配器（OpenAI 兼容协议）。

支持的服务商：DeepSeek / 通义千问(兼容模式) / 智谱 GLM / 月之暗面 Kimi / OpenAI / 本地 vLLM-Ollama 等，
只要暴露 OpenAI 风格的 /chat/completions 接口即可。

配置优先级：环境变量 > llm_config.json > 内置默认值。
未配置或调用失败时，调用方应回退到规则化模拟逻辑（见 routers/biddoc.py）。

配置文件落盘位置（V1.0-38 修复 Docker 生产下"调不通"）：
1. 环境变量 LLM_CONFIG_PATH（显式指定，优先级最高）；
2. 容器部署：/data 为持久卷（见 deploy/local-prod/docker-compose.yml）时
   → /data/llm_config.json（容器重建不丢配置；此前落在 /app 内会被重置）；
3. 回退：backend 目录 llm_config.json（本地开发，与历史一致）。
"""
import json
import os

import httpx

from ai.budget_policy import BudgetPolicyError, resolve_request_budget
from ai.entities import Model
from config import get_settings

#: Phase 40 弃用标记（静态守卫据此断言「已显式收口」）。
DEPRECATED = True
DEPRECATION_NOTE = (
    "llm.py 自 Phase 40 起冻结：新代码请使用 "
    "ai.service.get_service().generate_with_fallback(capability, ...)；"
    "本模块仅保留既有调用点的兼容回退。")

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
_LEGACY_CONFIG_PATH = os.path.join(BASE_DIR, "llm_config.json")
# 容器持久卷挂载点（与 deploy/local-prod/docker-compose.yml 的 local_prod_appdata:/data 对应）
_DATA_DIR = "/data"
# 卷上配置文件路径。用正斜杠常量而非 os.path.join：部署目标为 Linux 容器，
# 且避免 Windows 开发机上 join 产生 "\data\..." 混合分隔符导致判定漂移。
_DATA_CONFIG_PATH = _DATA_DIR + "/llm_config.json"

DEFAULTS = {
    "provider": "deepseek",
    "base_url": "https://api.deepseek.com/v1",
    "api_key": "",
    "model": "deepseek-chat",
    "enabled": False,
    "timeout": 120,
}

# 常见服务商预设，方便在设置界面一键选择
PRESETS = {
    "deepseek": {"label": "DeepSeek", "base_url": "https://api.deepseek.com/v1", "model": "deepseek-chat"},
    "qwen": {"label": "通义千问", "base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1", "model": "qwen-plus"},
    "zhipu": {"label": "智谱 GLM", "base_url": "https://open.bigmodel.cn/api/paas/v4", "model": "glm-4-plus"},
    "kimi": {"label": "月之暗面 Kimi", "base_url": "https://api.moonshot.cn/v1", "model": "moonshot-v1-32k"},
    "openai": {"label": "OpenAI", "base_url": "https://api.openai.com/v1", "model": "gpt-4o-mini"},
    "custom": {"label": "自定义 / 本地部署", "base_url": "", "model": ""},
}


class LLMError(Exception):
    """LLM 调用失败（配置缺失、网络错误、返回非 JSON 等）。"""

    def __init__(self, message: str, *, failure_stage: str | None = None):
        super().__init__(message)
        self.failure_stage = failure_stage


def resolve_config_path() -> str:
    """解析 llm_config.json 的落盘路径（见模块 docstring 的三级优先级）。"""
    # 1) 显式环境变量（部署层钉死持久位置）
    env_path = (os.environ.get("LLM_CONFIG_PATH") or "").strip()
    if env_path:
        return env_path
    # 2) 容器持久卷：/data 存在且可写时，配置写到卷上，容器重建不丢
    try:
        if os.path.isdir(_DATA_DIR) and os.access(_DATA_DIR, os.W_OK):
            return _DATA_CONFIG_PATH
    except OSError:
        pass
    # 3) 本地开发：backend 目录（与历史一致）
    return _LEGACY_CONFIG_PATH


def is_containerized() -> bool:
    """是否运行在容器化部署（配置写到 /data 持久卷）下。

    前端据此提示：容器内 127.0.0.1/localhost 指向容器自身，
    访问宿主机服务（如 WorkBuddyManager）必须用 host.docker.internal。
    """
    return resolve_config_path().startswith(_DATA_DIR + "/")


def _is_loopback(base_url: str) -> bool:
    u = (base_url or "").strip().lower()
    return u.startswith(("http://127.", "https://127.", "http://localhost", "https://localhost"))


def _loopback_hint(base_url: str) -> str:
    """容器内填了回环地址时给出可操作的修复提示；否则返回空串。"""
    if is_containerized() and _is_loopback(base_url):
        return ("（后端运行在 Docker 容器内，127.0.0.1/localhost 指向容器自身；"
                "访问宿主机上的服务请改用 http://host.docker.internal:<端口>）")
    return ""


def _read_config_file() -> dict:
    """读取配置文件：优先解析路径；解析路径不存在时回退 backend 目录旧路径
    （兼容此前容器内保存到 /app/llm_config.json 的历史配置）。

    合并顺序：先旧路径后解析路径 —— 解析路径（新 canonical 位置）的值覆盖旧文件，
    避免容器里两份文件并存时旧值反向生效。
    """
    seen, merged = set(), {}
    for path in (_LEGACY_CONFIG_PATH, resolve_config_path()):
        if path in seen:
            continue
        seen.add(path)
        if os.path.isfile(path):
            try:
                with open(path, "r", encoding="utf-8") as f:
                    merged.update(json.load(f) or {})
            except Exception:
                pass
    return merged


def load_config():
    cfg = dict(DEFAULTS)
    cfg.update(_read_config_file())
    # V1.0-37 — 集中配置：LLM_* 由 Settings 提供（OS env 优先）
    _s = get_settings()
    env_map = {
        "base_url": _s.llm_base_url,
        "api_key": _s.llm_api_key,
        "model": _s.llm_model,
        "enabled": _s.llm_enabled,
    }
    for k, v in env_map.items():
        if v:
            cfg[k] = v.lower() in ("1", "true", "yes") if k == "enabled" else v
    return cfg


def save_config(patch: dict):
    cfg = load_config()
    for k in ("provider", "base_url", "api_key", "model", "enabled", "timeout"):
        if k in patch:
            cfg[k] = patch[k]
    if isinstance(cfg.get("enabled"), str):
        cfg["enabled"] = cfg["enabled"].lower() in ("1", "true", "yes")
    # 不把环境变量值写回文件，避免覆盖优先级
    path = resolve_config_path()
    parent = os.path.dirname(path)
    if parent:
        os.makedirs(parent, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)
    return cfg


def public_config():
    """返回可安全下发给前端的配置（API Key 掩码）。"""
    cfg = load_config()
    key = cfg.get("api_key") or ""
    # BP-SEC-POLICY-08（D3）：禁止外泄任何密钥片段（含前后缀），只表达"是否已配置"。
    masked = "••••••" if key.strip() else ""
    return {
        "provider": cfg.get("provider", "custom"),
        "base_url": cfg.get("base_url", ""),
        "model": cfg.get("model", ""),
        "timeout": cfg.get("timeout", 120),
        "enabled": bool(cfg.get("enabled")),
        "api_key_masked": masked,
        "configured": bool(key.strip()),
        "presets": PRESETS,
        # V1.0-38 — 容器化部署标志与回环地址修复提示（Docker 生产"调不通"根因）
        "containerized": is_containerized(),
        "local_address_hint": _loopback_hint(cfg.get("base_url", "")),
    }


def is_enabled():
    cfg = load_config()
    return bool(cfg.get("enabled")) and bool((cfg.get("api_key") or "").strip()) and bool(cfg.get("base_url"))


def _strip_fences(text: str) -> str:
    t = (text or "").strip()
    if t.startswith("```"):
        # 去掉 ```json ... ``` 包裹
        first_nl = t.find("\n")
        if first_nl != -1:
            t = t[first_nl + 1:]
        if t.endswith("```"):
            t = t[:-3]
    return t.strip()


def _chat_url(base_url: str) -> str:
    """规范化为完整的 chat/completions 地址。

    用户常犯的错：把完整端点 http://host/v1/chat/completions 填进 Base URL，
    平台再追加一次 /chat/completions 就 404。这里做幂等处理：
    先去掉已有的 /chat/completions 尾巴，再统一追加一次。
    """
    u = (base_url or '').strip().rstrip('/')
    for tail in ('/chat/completions', '/completions'):
        if u.endswith(tail):
            u = u[: -len(tail)]
            break
    return u + '/chat/completions'


def _legacy_model_limits(model_name: str) -> Model:
    """Legacy 未登记可信模型能力；保留 UNKNOWN，不按模型名猜测上限。"""
    return Model(
        model_id=str(model_name or "legacy-unknown"), provider_id="legacy",
        display_name=str(model_name or "legacy-unknown"),
    )


def chat_json(
    system_prompt: str, user_prompt: str, max_tokens: int = 3000,
    temperature: float = 0.2, capability: str = "module_rewrite",
    execution_metadata: dict | None = None,
):
    """调用 LLM 并强制返回 JSON 对象；失败抛 LLMError。"""
    cfg = load_config()
    if not is_enabled():
        raise LLMError("LLM 未启用或未配置 API Key")
    try:
        budget = resolve_request_budget(
            capability, system_prompt=system_prompt, user_prompt=user_prompt,
            max_tokens=max_tokens, model=_legacy_model_limits(cfg["model"]),
        )
    except BudgetPolicyError as exc:
        raise LLMError(str(exc), failure_stage=exc.failure_stage) from exc

    url = _chat_url(cfg.get("base_url") or "")
    headers = {
        "Authorization": f"Bearer {cfg['api_key']}",
        "Content-Type": "application/json",
    }
    payload = {
        "model": cfg["model"],
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
        "temperature": temperature,
        "max_tokens": budget.max_output_tokens,
        "response_format": {"type": "json_object"},
    }

    try:
        with httpx.Client(timeout=float(cfg.get("timeout") or 120)) as client:
            r = client.post(url, headers=headers, json=payload)
    except Exception as e:
        raise LLMError(f"无法连接大模型服务：{e}{_loopback_hint(cfg.get('base_url') or '')}")

    if r.status_code != 200:
        raise LLMError(
            f"大模型返回 {r.status_code}：{r.text[:200]}",
            failure_stage="PROVIDER_EXECUTION",
        )

    try:
        body = r.json()
        choice = body["choices"][0]
        content = choice["message"]["content"]
        finish_reason = choice.get("finish_reason")
        usage = body.get("usage") or {}
    except Exception:
        raise LLMError(f"大模型返回结构异常：{r.text[:200]}")
    if execution_metadata is not None:
        execution_metadata.update({
            "provider_id": str(cfg.get("provider") or "legacy"),
            "model": str(cfg.get("model") or "legacy"),
            "finish_reason": finish_reason,
            "input_tokens": usage.get("prompt_tokens"),
            "output_tokens": usage.get("completion_tokens"),
            "total_tokens": usage.get("total_tokens"),
        })
    if finish_reason == "content_filter":
        raise LLMError(
            "PROVIDER_REFUSAL: model refused to generate content",
            failure_stage="PROVIDER_REFUSAL",
        )
    if finish_reason == "length":
        raise LLMError(
            "RESPONSE_TRUNCATED: model response reached the output limit",
            failure_stage="RESPONSE_TRUNCATED",
        )

    try:
        return json.loads(_strip_fences(content))
    except Exception as e:
        raise LLMError(
            f"大模型未返回合法 JSON：{e}", failure_stage="RESPONSE_JSON_PARSE",
        )


def test_connection():
    """用一次极小的调用验证配置是否可用。"""
    try:
        chat_json("你是一个 JSON 输出助手。", "请返回 {\"ok\": true}", max_tokens=16)
        return {"ok": True, "message": "连接成功，模型可正常返回结构化 JSON"}
    except LLMError as e:
        return {"ok": False, "message": str(e)}
    except Exception as e:  # noqa: BLE001  网络/代理/格式等任意错误都要给出可读原因
        kind = type(e).__name__
        detail = str(e) or kind
        msg = str(e).lower()
        if 'connect' in msg or 'timed out' in msg or 'timeout' in msg:
            hint = '（无法建立连接：请确认服务地址与端口可达、服务已启动）'
        elif '404' in msg or 'not found' in msg:
            hint = '（路径不存在：Base URL 通常应填到 /v1 为止，不要包含 /chat/completions）'
        elif '401' in msg or 'unauthorized' in msg:
            hint = '（鉴权失败：请检查 API Key）'
        elif 'model' in msg:
            hint = '（模型名不被服务端接受：请尝试该服务实际提供的模型名）'
        else:
            hint = ''
        return {"ok": False, "message": f"连接失败[{kind}]: {detail}{hint}"}
