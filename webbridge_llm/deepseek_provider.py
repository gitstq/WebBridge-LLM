"""
DeepSeek Provider - DeepSeek Web端API适配器
将DeepSeek Web对话能力转换为OpenAI兼容API格式
"""

import time
import json
import asyncio
import hashlib
import threading
from typing import Any, Dict, Generator, List, Optional
from urllib.request import Request, urlopen
from urllib.error import URLError, HTTPError
from urllib.parse import urlencode
import ssl

from .provider import ProviderBase, Account


class DeepSeekProvider(ProviderBase):
    """DeepSeek Web端API适配器"""

    # DeepSeek Web端API端点
    BASE_URL = "https://chat.deepseek.com"
    CHAT_API_URL = "https://chat.deepseek.com/api/v0/chat/completion"

    def __init__(self, config: dict):
        super().__init__("deepseek", config)
        self.base_url = config.get("base_url", self.BASE_URL)
        self.api_url = config.get("api_url", self.CHAT_API_URL)
        self.concurrency = config.get("concurrency", 3)
        self.timeout = config.get("timeout", 120)
        self.retry_config = config.get("retry", {})
        self._semaphore = asyncio.Semaphore(self.concurrency) if asyncio else None
        self._lock = threading.Lock()

    async def chat_completion(self, model: str, messages: list,
                              stream: bool = False, **kwargs) -> Any:
        """发送聊天请求到DeepSeek Web端"""
        account = self.get_account()
        if not account:
            return {
                "error": {
                    "message": "No available account in the pool",
                    "type": "provider_error",
                    "code": 503
                }
            }

        model_config = self.get_model_config(model)
        if not model_config:
            return {
                "error": {
                    "message": f"Model '{model}' not found in provider '{self.name}'",
                    "type": "invalid_model",
                    "code": 404
                }
            }

        # 构建请求体
        payload = self._build_payload(model, messages, stream, model_config, **kwargs)

        # 构建请求头
        headers = self._build_headers(account)

        # 发送请求
        max_attempts = self.retry_config.get("max_attempts", 3)
        backoff = self.retry_config.get("backoff_factor", 1.5)

        for attempt in range(max_attempts):
            try:
                if stream:
                    return self._stream_request(account, payload, headers, model)
                else:
                    return await self._normal_request(account, payload, headers, model)
            except Exception as e:
                error_msg = str(e)
                account.mark_failure(error_msg)

                if attempt < max_attempts - 1:
                    wait_time = backoff ** attempt
                    print(f"[RETRY] Provider '{self.name}' attempt {attempt + 1}/{max_attempts}, "
                          f"waiting {wait_time:.1f}s: {error_msg}")
                    await asyncio.sleep(wait_time)
                else:
                    print(f"[ERROR] Provider '{self.name}' all {max_attempts} attempts failed: {error_msg}")
                    return {
                        "error": {
                            "message": f"All retry attempts failed: {error_msg}",
                            "type": "provider_error",
                            "code": 502
                        }
                    }

    def _build_payload(self, model: str, messages: list, stream: bool,
                       model_config: dict, **kwargs) -> dict:
        """构建API请求体"""
        payload = {
            "chat_session_id": None,
            "prompt": messages,
            "model": model,
            "stream": stream,
        }

        # 添加可选参数
        if "temperature" in kwargs:
            payload["temperature"] = kwargs["temperature"]
        if "max_tokens" in kwargs:
            payload["max_tokens"] = kwargs["max_tokens"]
        if "top_p" in kwargs:
            payload["top_p"] = kwargs["top_p"]
        if "stop" in kwargs:
            payload["stop"] = kwargs["stop"]

        return payload

    def _build_headers(self, account: Account) -> dict:
        """构建请求头"""
        headers = {
            "Content-Type": "application/json",
            "User-Agent": account.user_agent,
            "Accept": stream and "text/event-stream" or "application/json",
            "Origin": self.base_url,
            "Referer": f"{self.base_url}/",
            "Cookie": f"sessionid={account.session_id}",
        }

        # 添加自定义头
        headers.update(account.extra_headers)
        return headers

    async def _normal_request(self, account: Account, payload: dict,
                               headers: dict, model: str) -> dict:
        """普通请求（非流式）"""
        loop = asyncio.get_event_loop()
        result = await loop.run_in_executor(
            None, self._sync_request, account, payload, headers, model
        )
        return result

    def _sync_request(self, account: Account, payload: dict,
                       headers: dict, model: str) -> dict:
        """同步HTTP请求"""
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        req = Request(self.api_url, data=data, headers=headers, method="POST")

        # 创建SSL上下文
        ctx = ssl.create_default_context()

        with urlopen(req, timeout=self.timeout, context=ctx) as resp:
            body = resp.read().decode("utf-8")

            # 解析DeepSeek响应并转换为OpenAI格式
            raw = json.loads(body)
            account.mark_success()
            return self._convert_response(raw, model)

    def _stream_request(self, account: Account, payload: dict,
                         headers: dict, model: str) -> Generator:
        """流式请求"""
        headers["Accept"] = "text/event-stream"

        def stream_generator():
            try:
                data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
                req = Request(self.api_url, data=data, headers=headers, method="POST")
                ctx = ssl.create_default_context()

                with urlopen(req, timeout=self.timeout, context=ctx) as resp:
                    buffer = ""
                    for chunk in iter(lambda: resp.read(1), b""):
                        buffer += chunk.decode("utf-8", errors="replace")

                        while "\n" in buffer:
                            line, buffer = buffer.split("\n", 1)
                            line = line.strip()

                            if not line:
                                continue
                            if line.startswith("data:"):
                                data_str = line[5:].strip()
                                if data_str == "[DONE]":
                                    yield "data: [DONE]\n\n"
                                    account.mark_success()
                                    return

                                try:
                                    raw = json.loads(data_str)
                                    converted = self._convert_stream_chunk(raw, model)
                                    yield f"data: {json.dumps(converted, ensure_ascii=False)}\n\n"
                                except json.JSONDecodeError:
                                    continue

                    # 处理剩余buffer
                    if buffer.strip():
                        if buffer.strip().startswith("data:"):
                            data_str = buffer.strip()[5:].strip()
                            if data_str != "[DONE]":
                                try:
                                    raw = json.loads(data_str)
                                    converted = self._convert_stream_chunk(raw, model)
                                    yield f"data: {json.dumps(converted, ensure_ascii=False)}\n\n"
                                except json.JSONDecodeError:
                                    pass
                    yield "data: [DONE]\n\n"
                    account.mark_success()

            except Exception as e:
                account.mark_failure(str(e))
                error_chunk = {
                    "error": {
                        "message": str(e),
                        "type": "stream_error"
                    }
                }
                yield f"data: {json.dumps(error_chunk, ensure_ascii=False)}\n\n"

        return stream_generator()

    def _convert_response(self, raw: dict, model: str) -> dict:
        """将DeepSeek响应转换为OpenAI格式"""
        choices = raw.get("choices", [])
        converted_choices = []

        for choice in choices:
            message = choice.get("message", {})
            converted_choices.append({
                "index": choice.get("index", 0),
                "message": {
                    "role": message.get("role", "assistant"),
                    "content": message.get("content", ""),
                    "reasoning_content": message.get("reasoning_content", ""),
                },
                "finish_reason": choice.get("finish_reason", "stop"),
                "logprobs": None
            })

        return {
            "id": f"chatcmpl-{hashlib.md5(json.dumps(raw, sort_keys=True).encode()).hexdigest()[:12]}",
            "object": "chat.completion",
            "created": int(time.time()),
            "model": model,
            "choices": converted_choices,
            "usage": {
                "prompt_tokens": raw.get("usage", {}).get("prompt_tokens", 0),
                "completion_tokens": raw.get("usage", {}).get("completion_tokens", 0),
                "total_tokens": raw.get("usage", {}).get("total_tokens", 0),
            }
        }

    def _convert_stream_chunk(self, raw: dict, model: str) -> dict:
        """将DeepSeek流式响应块转换为OpenAI格式"""
        choices = raw.get("choices", [])
        converted_choices = []

        for choice in choices:
            delta = choice.get("delta", {})
            converted_delta = {"role": delta.get("role", "assistant")}
            if "content" in delta:
                converted_delta["content"] = delta["content"]
            if "reasoning_content" in delta:
                converted_delta["reasoning_content"] = delta["reasoning_content"]

            converted_choices.append({
                "index": choice.get("index", 0),
                "delta": converted_delta,
                "finish_reason": choice.get("finish_reason"),
            })

        return {
            "id": f"chatcmpl-{hashlib.md5(json.dumps(raw, sort_keys=True).encode()).hexdigest()[:12]}",
            "object": "chat.completion.chunk",
            "created": int(time.time()),
            "model": model,
            "choices": converted_choices,
        }

    def get_stats(self) -> dict:
        """获取Provider统计信息"""
        stats = super().get_stats()
        stats.update({
            "base_url": self.base_url,
            "concurrency": self.concurrency,
            "timeout": self.timeout,
            "available_models": self.get_available_models(),
        })
        return stats
