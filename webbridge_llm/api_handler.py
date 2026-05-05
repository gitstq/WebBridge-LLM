"""
OpenAI兼容API处理器
实现 /v1/chat/completions, /v1/models 等标准端点
"""

import time
import json
import asyncio
import hashlib
from typing import Any, Dict, List, Optional

from .server import Server, Response, RequestContext
from .config import ConfigManager


class OpenAIHandler:
    """OpenAI兼容API处理器"""

    def __init__(self, config: ConfigManager, providers: Dict[str, Any]):
        self.config = config
        self.providers = providers
        self._request_count = 0
        self._start_time = time.time()

    def register_routes(self, server: Server):
        """注册API路由"""
        # OpenAI兼容端点
        server.add_route("POST", "/chat/completions", self.handle_chat_completions)
        server.add_route("GET", "/models", self.handle_list_models)
        server.add_route("GET", "/models/{model_id}", self.handle_get_model)

        # 管理端点
        server.add_route("GET", "/health", self.handle_health)
        server.add_route("GET", "/stats", self.handle_stats)
        server.add_route("GET", "/providers", self.handle_providers)
        server.add_route("POST", "/accounts/add", self.handle_add_account)
        server.add_route("DELETE", "/accounts/{session_prefix}", self.handle_remove_account)
        server.add_route("GET", "/accounts", self.handle_list_accounts)

    def handle_chat_completions(self, ctx: RequestContext) -> Response:
        """处理 /v1/chat/completions 请求"""
        body = ctx.json
        if not body:
            return Response.error("Invalid request body", 400)

        model = body.get("model", "")
        messages = body.get("messages", [])
        stream = body.get("stream", False)

        if not model:
            return Response.error("Missing required parameter: 'model'", 400)
        if not messages:
            return Response.error("Missing required parameter: 'messages'", 400)

        # 查找对应的provider
        provider = self._find_provider(model)
        if not provider:
            available = self._get_all_models()
            return Response.error(
                f"Model '{model}' not found. Available: {', '.join(available)}",
                404, "invalid_model_error"
            )

        self._request_count += 1

        # 提取额外参数
        kwargs = {}
        for key in ["temperature", "max_tokens", "top_p", "stop",
                     "presence_penalty", "frequency_penalty", "user"]:
            if key in body:
                kwargs[key] = body[key]

        if stream:
            # 流式响应
            loop = asyncio.new_event_loop()

            async def get_stream():
                result = await provider.chat_completion(model, messages, stream=True, **kwargs)
                if isinstance(result, dict) and "error" in result:
                    error_data = json.dumps(result, ensure_ascii=False)
                    yield f"data: {error_data}\n\n"
                    yield "data: [DONE]\n\n"
                elif callable(result):
                    for chunk in result():
                        yield chunk
                else:
                    yield "data: [DONE]\n\n"

            try:
                gen = get_stream()
                # 在同步环境中运行异步生成器
                stream_gen = self._async_to_sync(gen, loop)
                return Response.stream(stream_gen, "text/event-stream")
            except Exception as e:
                return Response.error(f"Stream error: {e}", 500)
        else:
            # 普通请求
            loop = asyncio.new_event_loop()
            try:
                result = loop.run_until_complete(
                    provider.chat_completion(model, messages, stream=False, **kwargs)
                )
            finally:
                loop.close()

            if isinstance(result, dict) and "error" in result:
                return Response.json(result, status=result["error"].get("code", 500))

            return Response.json(result)

    def _async_to_sync(self, async_gen, loop):
        """将异步生成器转换为同步生成器"""
        try:
            while True:
                chunk = loop.run_until_complete(async_gen.__anext__())
                yield chunk
        except StopAsyncIteration:
            pass
        finally:
            loop.close()

    def handle_list_models(self, ctx: RequestContext) -> Response:
        """处理 GET /v1/models"""
        models = self._get_all_model_details()
        return Response.json({
            "object": "list",
            "data": models
        })

    def handle_get_model(self, ctx: RequestContext) -> Response:
        """处理 GET /v1/models/{model_id}"""
        model_id = ctx.path_params.get("model_id", "")
        provider = self._find_provider(model_id)
        if not provider:
            return Response.error(f"Model '{model_id}' not found", 404)

        model_config = provider.get_model_config(model_id)
        return Response.json({
            "id": model_id,
            "object": "model",
            "created": int(self._start_time),
            "owned_by": provider.name,
            "permission": [],
            "root": model_id,
            "parent": None,
            **(model_config or {})
        })

    def handle_health(self, ctx: RequestContext) -> Response:
        """健康检查端点"""
        all_healthy = True
        provider_status = {}

        for name, provider in self.providers.items():
            stats = provider.get_stats()
            is_healthy = stats.get("health_rate", 0) > 0.5
            provider_status[name] = {
                "healthy": is_healthy,
                "accounts": stats.get("total_accounts", 0),
                "healthy_accounts": stats.get("healthy", 0),
            }
            if not is_healthy:
                all_healthy = False

        status_code = 200 if all_healthy else 503
        return Response.json({
            "status": "healthy" if all_healthy else "degraded",
            "uptime": int(time.time() - self._start_time),
            "total_requests": self._request_count,
            "providers": provider_status,
            "timestamp": int(time.time())
        }, status=status_code)

    def handle_stats(self, ctx: RequestContext) -> Response:
        """统计信息端点"""
        uptime = time.time() - self._start_time
        return Response.json({
            "uptime_seconds": int(uptime),
            "uptime_human": self._format_uptime(uptime),
            "total_requests": self._request_count,
            "requests_per_minute": round(self._request_count / max(1, uptime / 60), 2),
            "providers": {name: p.get_stats() for name, p in self.providers.items()},
            "version": "1.0.0"
        })

    def handle_providers(self, ctx: RequestContext) -> Response:
        """Provider列表端点"""
        providers = {}
        for name, provider in self.providers.items():
            stats = provider.get_stats()
            providers[name] = {
                "name": name,
                "enabled": stats.get("enabled", True),
                "models": provider.get_available_models(),
                "accounts_count": stats.get("total_accounts", 0),
                "healthy_accounts": stats.get("healthy", 0),
                "health_rate": stats.get("health_rate", 0),
            }
        return Response.json(providers)

    def handle_add_account(self, ctx: RequestContext) -> Response:
        """添加账号"""
        body = ctx.json
        if not body:
            return Response.error("Invalid request body", 400)

        provider_name = body.get("provider", "deepseek")
        session_id = body.get("session_id", "")
        user_agent = body.get("user_agent", "")

        if not session_id:
            return Response.error("Missing 'session_id'", 400)

        provider = self.providers.get(provider_name)
        if not provider:
            return Response.error(f"Provider '{provider_name}' not found", 404)

        from .provider import Account
        account = Account(session_id=session_id, user_agent=user_agent)
        provider.accounts.append(account)

        if provider.health_checker:
            provider.health_checker._accounts = provider.accounts

        return Response.json({
            "message": f"Account added to provider '{provider_name}'",
            "account": account.to_dict()
        })

    def handle_remove_account(self, ctx: RequestContext) -> Response:
        """移除账号"""
        session_prefix = ctx.path_params.get("session_prefix", "")
        provider_name = ctx.query.get("provider", "deepseek")

        provider = self.providers.get(provider_name)
        if not provider:
            return Response.error(f"Provider '{provider_name}' not found", 404)

        removed = 0
        remaining = []
        for acc in provider.accounts:
            if acc.session_id.startswith(session_prefix):
                removed += 1
            else:
                remaining.append(acc)

        provider.accounts = remaining
        if provider.health_checker:
            provider.health_checker._accounts = provider.accounts

        return Response.json({
            "message": f"Removed {removed} account(s) from provider '{provider_name}'",
            "remaining": len(remaining)
        })

    def handle_list_accounts(self, ctx: RequestContext) -> Response:
        """列出所有账号"""
        provider_name = ctx.query.get("provider", "deepseek")
        provider = self.providers.get(provider_name)

        if not provider:
            return Response.error(f"Provider '{provider_name}' not found", 404)

        return Response.json({
            "provider": provider_name,
            "accounts": [a.to_dict() for a in provider.accounts],
            "total": len(provider.accounts)
        })

    def _find_provider(self, model: str):
        """根据模型名查找provider"""
        for name, provider in self.providers.items():
            if model in provider.get_available_models():
                return provider
        return None

    def _get_all_models(self) -> List[str]:
        """获取所有可用模型名"""
        models = []
        for provider in self.providers.values():
            models.extend(provider.get_available_models())
        return models

    def _get_all_model_details(self) -> List[dict]:
        """获取所有模型详情"""
        models = []
        for provider in self.providers.values():
            for model_id in provider.get_available_models():
                config = provider.get_model_config(model_id) or {}
                models.append({
                    "id": model_id,
                    "object": "model",
                    "created": int(self._start_time),
                    "owned_by": provider.name,
                    "permission": [],
                    "root": model_id,
                    "parent": None,
                    "display_name": config.get("display_name", model_id),
                    "max_tokens": config.get("max_tokens", 4096),
                })
        return models

    def _format_uptime(self, seconds: float) -> str:
        """格式化运行时间"""
        days = int(seconds // 86400)
        hours = int((seconds % 86400) // 3600)
        minutes = int((seconds % 3600) // 60)
        secs = int(seconds % 60)

        parts = []
        if days > 0:
            parts.append(f"{days}d")
        if hours > 0:
            parts.append(f"{hours}h")
        if minutes > 0:
            parts.append(f"{minutes}m")
        parts.append(f"{secs}s")
        return " ".join(parts)
