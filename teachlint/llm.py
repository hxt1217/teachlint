"""teachlint.llm — OpenAI 兼容接口客户端（零依赖，只用 requests）

支持国内主流 provider：DeepSeek / 通义千问 / Kimi / 豆包 / MiniMax / 智谱 / OpenAI。
配置优先级：显式参数 > 环境变量 > 项目根 .env
"""
from __future__ import annotations

import json
import os
import time
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlparse

import requests

# provider 预设：(base_url, 默认模型, env 名)
PROVIDERS: dict[str, tuple[str, str, str]] = {
    "deepseek": ("https://api.deepseek.com/v1", "deepseek-chat", "DEEPSEEK_API_KEY"),
    "qwen": ("https://dashscope.aliyuncs.com/compatible-mode/v1", "qwen-plus", "DASHSCOPE_API_KEY"),
    "kimi": ("https://api.moonshot.cn/v1", "moonshot-v1-8k", "MOONSHOT_API_KEY"),
    "doubao": ("https://ark.cn-beijing.volces.com/api/v3", "doubao-pro-32k", "ARK_API_KEY"),
    "minimax": ("https://api.minimax.chat/v1", "abab6.5s-chat", "MINIMAX_API_KEY"),
    "zhipu": ("https://open.bigmodel.cn/api/paas/v4", "glm-4-flash", "ZHIPU_API_KEY"),
    "openai": ("https://api.openai.com/v1", "gpt-4o-mini", "OPENAI_API_KEY"),
    "custom": ("", "", "LLM_API_KEY"),
}


def _load_dotenv(path: str = ".env") -> dict[str, str]:
    """极简 .env 读取（不覆盖已存在的环境变量）。"""
    vals: dict[str, str] = {}
    if not os.path.exists(path):
        return vals
    with open(path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            vals[k.strip()] = v.strip().strip('"').strip("'")
    return vals


@dataclass
class LLMConfig:
    provider: str = "deepseek"
    model: str | None = None
    base_url: str | None = None
    api_key: str | None = None
    proxy: str | None = None
    temperature: float = 0.2
    max_tokens: int = 4096
    timeout: int = 120
    retries: int = 2

    def resolved(self) -> tuple[str, str, str]:
        dotenv = _load_dotenv()
        base, model, envname = PROVIDERS.get(self.provider, PROVIDERS["custom"])
        key = self.api_key or os.environ.get(envname) or dotenv.get(envname) or ""
        base = self.base_url or os.environ.get("LLM_BASE_URL") or dotenv.get("LLM_BASE_URL") or base
        model = self.model or os.environ.get("LLM_MODEL") or dotenv.get("LLM_MODEL") or model
        return base, model, key

    def resolved_proxy(self) -> str:
        """出网代理：LLM_PROXY > HTTPS_PROXY > HTTP_PROXY。

        留空则直连。国内服务商直连常常超时，显式指定代理更稳。
        """
        dotenv = _load_dotenv()
        return (self.proxy or os.environ.get("LLM_PROXY")
                or os.environ.get("HTTPS_PROXY") or os.environ.get("HTTP_PROXY")
                or dotenv.get("LLM_PROXY") or "")


class LLMError(RuntimeError):
    pass


_LOCAL_HOSTS = {"localhost", "127.0.0.1", "0.0.0.0", "::1", "[::1]"}


def _is_local(base: str) -> bool:
    """判断 base_url 是否指向本机（本地 mock / 本地推理服务）。"""
    try:
        host = urlparse(base).hostname or ""
    except ValueError:
        return False
    return host.lower() in _LOCAL_HOSTS


class LLM:
    def __init__(self, config: LLMConfig | None = None):
        self.cfg = config or LLMConfig()

    def chat(self, system: str, user: str, json_mode: bool = False) -> str:
        base, model, key = self.cfg.resolved()
        if not key:
            raise LLMError(
                "未找到 API Key。请在项目根目录建 .env 写入：\n"
                f"  LLM_PROVIDER=deepseek\n  LLM_API_KEY=sk-xxxx\n"
                f"  LLM_MODEL=deepseek-chat\n"
                f"  （可选）LLM_BASE_URL={base or 'https://api.deepseek.com/v1'}\n"
                "或在环境变量中设置 DEEPSEEK_API_KEY 等。"
            )
        if not base:
            raise LLMError("未指定 base_url，请在 .env 中设置 LLM_BASE_URL")

        payload: dict[str, Any] = {
            "model": model,
            "messages": [{"role": "system", "content": system},
                         {"role": "user", "content": user}],
            "temperature": self.cfg.temperature,
            "max_tokens": self.cfg.max_tokens,
        }
        if json_mode:
            payload["response_format"] = {"type": "json_object"}

        url = f"{base.rstrip('/')}/chat/completions"
        headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}
        proxy = self.cfg.resolved_proxy()
        net_kw: dict[str, Any] = {}
        # 本地端点（自建 mock、本地推理）不过代理
        if proxy and not _is_local(base):
            net_kw["proxies"] = {"http": proxy, "https": proxy}
        last: Exception | None = None
        for attempt in range(self.cfg.retries + 1):
            try:
                r = requests.post(url, headers=headers, json=payload,
                                  timeout=self.cfg.timeout, **net_kw)
                if r.status_code != 200:
                    last = LLMError(f"HTTP {r.status_code}: {r.text[:300]}")
                    if r.status_code in (400, 401, 403):
                        break                      # 参数/鉴权问题重试无意义
                    time.sleep(2 * (attempt + 1))
                    continue
                data = r.json()
                return data["choices"][0]["message"]["content"] or ""
            except Exception as e:      # noqa: BLE001
                last = e
                time.sleep(2 * (attempt + 1))
        raise LLMError(f"调用 {model} 失败：{last}")

    def chat_json(self, system: str, user: str) -> Any:
        raw = self.chat(system, user, json_mode=True)
        return _loads_lenient(raw)


def _loads_lenient(raw: str) -> Any:
    """从可能带 markdown 围栏或前后缀的文本里抠出 JSON。"""
    s = (raw or "").strip()
    if s.startswith("```"):
        s = s.split("```", 2)[1]
        if s.lstrip().lower().startswith("json"):
            s = s.lstrip()[4:]
    start = min([i for i in (s.find("{"), s.find("[")) if i >= 0], default=-1)
    if start < 0:
        raise LLMError(f"模型未返回 JSON：{raw[:200]}")
    depth = 0
    for i in range(start, len(s)):
        if s[i] == "{":
            depth += 1
        elif s[i] == "}":
            depth -= 1
            if depth == 0:
                return json.loads(s[start:i + 1])
    raise LLMError(f"JSON 不完整：{raw[:200]}")
