"""
Qwen/DashScope-compatible multimodal LLM client.

The client is optional. Set DASHSCOPE_API_KEY or QWEN_API_KEY to enable it.
No API key is hardcoded in this repository.
"""

from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.request
from typing import Any


class LLMClient:
    def __init__(
        self,
        api_key: str | None = None,
        base_url: str | None = None,
        model: str | None = None,
    ):
        self.api_key = api_key or os.getenv("DASHSCOPE_API_KEY") or os.getenv("QWEN_API_KEY")
        if not self.api_key:
            raise ValueError("未设置 DASHSCOPE_API_KEY 或 QWEN_API_KEY")
        self.base_url = (
            base_url
            or os.getenv("DASHSCOPE_BASE_URL")
            or "https://dashscope-intl.aliyuncs.com/compatible-mode/v1"
        ).rstrip("/")
        self.endpoint = f"{self.base_url}/chat/completions"
        self.model = model or os.getenv("QWEN_MODEL", "qwen3-vl-plus")

    def _post_chat_completion(self, payload: dict[str, Any], timeout: int = 90) -> dict[str, Any]:
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        request = urllib.request.Request(
            self.endpoint,
            data=data,
            headers={
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                return json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            body = exc.read().decode("utf-8", errors="replace")
            raise RuntimeError(f"HTTP {exc.code}: {body[:500]}") from exc

    def _safe_parse_json(self, raw: str) -> dict[str, Any]:
        try:
            parsed = json.loads(raw)
            return parsed if isinstance(parsed, dict) else {"markdown_report": str(parsed)}
        except json.JSONDecodeError:
            pass

        start = raw.find("{")
        end = raw.rfind("}")
        if start != -1 and end != -1 and end > start:
            candidate = raw[start : end + 1]
            try:
                parsed = json.loads(candidate)
                return parsed if isinstance(parsed, dict) else {"markdown_report": str(parsed)}
            except json.JSONDecodeError:
                pass

            match = re.search(r'"markdown_report"\s*:\s*"([\s\S]*)"\s*}', candidate)
            if match:
                content = match.group(1)
                content = content.replace('\\"', '"')
                return {"markdown_report": content}

        return {
            "markdown_report": (
                "# 千问深度分析\n\n"
                "模型返回格式不是标准 JSON，已保留可读内容：\n\n"
                f"{raw}"
            )
        }

    def analyze_notes(
        self,
        prompt: str,
        image_urls: list[str] | None = None,
        temperature: float = 0.3,
    ) -> dict[str, Any] | None:
        content: list[dict[str, Any]] = [{"type": "text", "text": prompt}]
        for url in (image_urls or [])[:9]:
            if url:
                content.append({"type": "image_url", "image_url": {"url": url}})

        try:
            max_tokens = int(os.getenv("QWEN_MAX_TOKENS", "24000"))
            response = self._post_chat_completion({
                "model": self.model,
                "messages": [{"role": "user", "content": content}],
                "temperature": temperature,
                "max_tokens": max_tokens,
                "response_format": {"type": "json_object"},
            })
        except Exception as exc:
            print(f"[LLM] 千问调用失败: {exc}")
            return None

        raw = (
            response.get("choices", [{}])[0]
            .get("message", {})
            .get("content", "")
            .strip()
        )
        if not raw:
            return None
        return self._safe_parse_json(raw)
