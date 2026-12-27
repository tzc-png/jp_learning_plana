"""LLM 客户端（DeepSeek，支持测试 key 与 Ollama 降级预留）。"""
from __future__ import annotations

import json
import re

import httpx

from .config import load_config


class LLMError(RuntimeError):
    pass


def _extract_json(text: str):
    text = text.strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass
    m = re.search(r"```(?:json)?\s*(.*?)```", text, re.S)
    if m:
        return json.loads(m.group(1))
    start = min((i for i in (text.find("{"), text.find("[")) if i >= 0), default=-1)
    if start >= 0:
        end = max(text.rfind("}"), text.rfind("]"))
        return json.loads(text[start:end + 1])
    raise LLMError(f"无法解析 JSON：{text[:200]}")


class LLMClient:
    def __init__(self, cfg=None, use_test_key: bool | None = None):
        self.cfg = cfg or load_config()
        self.use_test_key = self.cfg.llm.use_test_key if use_test_key is None else use_test_key

    def _api_key(self) -> str:
        name = self.cfg.llm.test_key_env if self.use_test_key else self.cfg.llm.api_key_env
        key = self.cfg.get_env(name) or self.cfg.get_env(self.cfg.llm.api_key_env)
        if not key:
            raise LLMError(f"缺少 API key: {name}")
        return key

    def chat(self, messages: list[dict], temperature: float | None = None,
             max_tokens: int | None = None, timeout: float | None = None) -> str:
        payload = {
            "model": self.cfg.llm.model,
            "messages": messages,
            "temperature": self.cfg.llm.temperature if temperature is None else temperature,
            "stream": False,
        }
        if max_tokens:
            payload["max_tokens"] = max_tokens
        headers = {"Authorization": f"Bearer {self._api_key()}", "Content-Type": "application/json"}
        url = self.cfg.llm.base_url.rstrip("/") + "/chat/completions"
        last_err: Exception | None = None
        for attempt in range(3):
            try:
                r = httpx.post(url, headers=headers, json=payload,
                               timeout=timeout or self.cfg.llm.timeout)
                r.raise_for_status()
                return r.json()["choices"][0]["message"]["content"]
            except httpx.HTTPStatusError as e:
                # 4xx 是请求本身的问题（如上下文超长/参数错误），重试无意义
                if 400 <= e.response.status_code < 500:
                    detail = ""
                    try:
                        detail = e.response.text
                    except Exception:
                        detail = str(e)
                    raise LLMError(detail or str(e))
                last_err = e
            except Exception as e:  # 网络/限流重试
                last_err = e
        raise LLMError(str(last_err))

    def chat_json(self, messages: list[dict], **kw):
        text = self.chat(messages, **kw)
        try:
            return _extract_json(text)
        except Exception:
            text = self.chat(messages + [{"role": "user", "content": "请只输出合法 JSON，不要任何其他文字。"}], **kw)
            return _extract_json(text)
