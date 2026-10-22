"""可插拔 LLM 适配器（OpenAI 兼容协议）。

支持的服务商：DeepSeek / 通义千问(兼容模式) / 智谱 GLM / 月之暗面 Kimi / OpenAI / 本地 vLLM-Ollama 等，
只要暴露 OpenAI 风格的 /chat/completions 接口即可。

配置优先级：环境变量 > llm_config.json > 内置默认值。
未配置或调用失败时，调用方应回退到规则化模拟逻辑（见 routers/biddoc.py）。
"""
import json
import os

import httpx

from config import get_settings

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.path.join(BASE_DIR, "llm_config.json")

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


def load_config():
    cfg = dict(DEFAULTS)
    if os.path.isfile(CONFIG_PATH):
        try:
            with open(CONFIG_PATH, "r", encoding="utf-8") as f:
                cfg.update(json.load(f) or {})
        except Exception:
            pass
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
    with open(CONFIG_PATH, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)
    return cfg


def public_config():
    """返回可安全下发给前端的配置（API Key 掩码）。"""
    cfg = load_config()
    key = cfg.get("api_key") or ""
    masked = (key[:6] + "••••••" + key[-4:]) if len(key) > 12 else ("••••••" if key else "")
    return {
        "provider": cfg.get("provider", "custom"),
        "base_url": cfg.get("base_url", ""),
        "model": cfg.get("model", ""),
        "timeout": cfg.get("timeout", 120),
        "enabled": bool(cfg.get("enabled")),
        "api_key_masked": masked,
        "configured": bool(key.strip()),
        "presets": PRESETS,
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


def chat_json(system_prompt: str, user_prompt: str, max_tokens: int = 6000, temperature: float = 0.2):
    """调用 LLM 并强制返回 JSON 对象；失败抛 LLMError。"""
    cfg = load_config()
    if not is_enabled():
        raise LLMError("LLM 未启用或未配置 API Key")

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
        "max_tokens": max_tokens,
        "response_format": {"type": "json_object"},
    }

    try:
        with httpx.Client(timeout=float(cfg.get("timeout") or 120)) as client:
            r = client.post(url, headers=headers, json=payload)
    except Exception as e:
        raise LLMError(f"无法连接大模型服务：{e}")

    if r.status_code != 200:
        raise LLMError(f"大模型返回 {r.status_code}：{r.text[:200]}")

    try:
        content = r.json()["choices"][0]["message"]["content"]
    except Exception:
        raise LLMError(f"大模型返回结构异常：{r.text[:200]}")

    try:
        return json.loads(_strip_fences(content))
    except Exception as e:
        raise LLMError(f"大模型未返回合法 JSON：{e}")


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
