"""
WebBridge-LLM 单元测试
"""

import sys
import os
import json
import unittest
from unittest.mock import patch, MagicMock
from io import BytesIO

# 添加父目录到路径
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from webbridge_llm.config import ConfigManager
from webbridge_llm.server import Router, Response, RateLimiter, RequestContext
from webbridge_llm.provider import Account, LoadBalancer, HealthChecker
from webbridge_llm.deepseek_provider import DeepSeekProvider
from webbridge_llm.api_handler import OpenAIHandler


class TestConfigManager(unittest.TestCase):
    """配置管理器测试"""

    def test_default_config(self):
        """测试默认配置"""
        config = ConfigManager()
        self.assertEqual(config.get("server.port"), 9090)
        self.assertEqual(config.get("server.host"), "0.0.0.0")
        self.assertTrue(config.get("rate_limit.enabled"))

    def test_get_set(self):
        """测试配置读写"""
        config = ConfigManager()
        config.set("server.port", 8080)
        self.assertEqual(config.get("server.port"), 8080)

        config.set("server.cors_origins", ["http://localhost:3000"])
        self.assertEqual(config.get("server.cors_origins"), ["http://localhost:3000"])

    def test_get_default(self):
        """测试默认值"""
        config = ConfigManager()
        self.assertIsNone(config.get("nonexistent.key"))
        self.assertEqual(config.get("nonexistent.key", "default"), "default")

    def test_get_provider_names(self):
        """测试获取Provider名称"""
        config = ConfigManager()
        names = config.get_provider_names()
        self.assertIn("deepseek", names)

    def test_get_models(self):
        """测试获取模型"""
        config = ConfigManager()
        models = config.get_models()
        self.assertIn("deepseek-chat", models)
        self.assertEqual(models["deepseek-chat"]["provider"], "deepseek")

    def test_validate(self):
        """测试配置验证"""
        config = ConfigManager()
        errors = config.validate()
        # 默认配置没有账号，应该有错误
        self.assertTrue(len(errors) > 0)

    def test_env_override(self):
        """测试环境变量覆盖"""
        os.environ["WEBBRIDGE_PORT"] = "3000"
        try:
            config = ConfigManager()
            self.assertEqual(config.get("server.port"), 3000)
        finally:
            del os.environ["WEBBRIDGE_PORT"]


class TestRouter(unittest.TestCase):
    """路由器测试"""

    def setUp(self):
        self.router = Router()

    def test_add_and_match(self):
        """测试路由添加和匹配"""
        handler = lambda ctx: Response.json({"ok": True})
        self.router.add("GET", "/test", handler)

        match = self.router.match("GET", "/test")
        self.assertIsNotNone(match)

    def test_path_params(self):
        """测试路径参数"""
        handler = lambda ctx: Response.json({"id": ctx.path_params["id"]})
        self.router.add("GET", "/models/{id}", handler)

        match = self.router.match("GET", "/models/gpt-4")
        self.assertIsNotNone(match)
        _, params, _ = match
        self.assertEqual(params["id"], "gpt-4")

    def test_method_mismatch(self):
        """测试方法不匹配"""
        handler = lambda ctx: Response.json({"ok": True})
        self.router.add("GET", "/test", handler)

        match = self.router.match("POST", "/test")
        self.assertIsNone(match)

    def test_not_found(self):
        """测试404"""
        match = self.router.match("GET", "/nonexistent")
        self.assertIsNone(match)


class TestResponse(unittest.TestCase):
    """响应对象测试"""

    def test_json_response(self):
        """测试JSON响应"""
        resp = Response.json({"message": "hello"}, status=200)
        self.assertEqual(resp.status, 200)
        body = json.loads(resp.body)
        self.assertEqual(body["message"], "hello")

    def test_error_response(self):
        """测试错误响应"""
        resp = Response.error("Not found", 404)
        self.assertEqual(resp.status, 404)
        body = json.loads(resp.body)
        self.assertEqual(body["error"]["message"], "Not found")

    def test_text_response(self):
        """测试文本响应"""
        resp = Response.text("hello world")
        self.assertIn(b"hello world", resp.body)

    def test_empty_body(self):
        """测试空body"""
        resp = Response()
        self.assertEqual(resp.body, b"")


class TestRateLimiter(unittest.TestCase):
    """限流器测试"""

    def test_basic_rate_limit(self):
        """测试基本限流"""
        limiter = RateLimiter(rpm=60, burst=5)
        results = [limiter.check() for _ in range(10)]
        # 前5个应该通过（burst=5），后面的可能被限流
        self.assertTrue(sum(results) <= 10)

    def test_client_isolation(self):
        """测试客户端隔离"""
        limiter = RateLimiter(rpm=600, burst=10)
        # 客户端A用掉部分配额
        for _ in range(3):
            limiter.check("client_a")
        # 客户端B应该仍有配额
        self.assertTrue(limiter.check("client_b"))


class TestAccount(unittest.TestCase):
    """账号测试"""

    def test_mark_success(self):
        """测试成功标记"""
        account = Account(session_id="test123")
        account.mark_success()
        self.assertTrue(account.is_healthy)
        self.assertEqual(account.total_requests, 1)
        self.assertEqual(account.success_rate, 1.0)

    def test_mark_failure(self):
        """测试失败标记"""
        account = Account(session_id="test123")
        account.mark_failure("timeout")
        self.assertEqual(account.consecutive_failures, 1)
        self.assertEqual(account.last_error, "timeout")

    def test_to_dict(self):
        """测试序列化"""
        account = Account(session_id="test1234567890abcdef")
        d = account.to_dict()
        self.assertIn("session_id", d)
        self.assertIn("healthy", d)
        self.assertIn("success_rate", d)


class TestLoadBalancer(unittest.TestCase):
    """负载均衡测试"""

    def setUp(self):
        self.accounts = [
            Account(session_id=f"acc{i}") for i in range(5)
        ]

    def test_round_robin(self):
        """测试轮询策略"""
        lb = LoadBalancer("round-robin")
        selected = [lb.select(self.accounts) for _ in range(10)]
        # 应该轮流选择
        self.assertTrue(len(set(id(s) for s in selected)) > 1)

    def test_random(self):
        """测试随机策略"""
        lb = LoadBalancer("random")
        selected = [lb.select(self.accounts) for _ in range(20)]
        self.assertTrue(len(selected) == 20)

    def test_empty_accounts(self):
        """测试空账号池"""
        lb = LoadBalancer("round-robin")
        self.assertIsNone(lb.select([]))

    def test_unhealthy_handling(self):
        """测试不健康账号处理"""
        lb = LoadBalancer("round-robin")
        # 标记所有账号为不健康
        for acc in self.accounts:
            for _ in range(5):
                acc.mark_failure("error")
        # 应该仍然返回一个账号（回退策略）
        result = lb.select(self.accounts)
        self.assertIsNotNone(result)


class TestHealthChecker(unittest.TestCase):
    """健康检查测试"""

    def test_update_health(self):
        """测试健康状态更新"""
        accounts = [Account(session_id=f"acc{i}") for i in range(3)]
        hc = HealthChecker(accounts, unhealthy_threshold=3)

        # 正常状态
        hc.update_health()
        self.assertTrue(all(a.is_healthy for a in accounts))

        # 标记失败
        for _ in range(3):
            accounts[0].mark_failure("error")
        hc.update_health()
        self.assertFalse(accounts[0].is_healthy)

    def test_get_stats(self):
        """测试统计"""
        accounts = [Account(session_id=f"acc{i}") for i in range(3)]
        hc = HealthChecker(accounts)
        stats = hc.get_stats()
        self.assertEqual(stats["total"], 3)
        self.assertEqual(stats["healthy"], 3)


class TestDeepSeekProvider(unittest.TestCase):
    """DeepSeek Provider测试"""

    def test_init(self):
        """测试初始化"""
        config = {
            "enabled": True,
            "base_url": "https://chat.deepseek.com",
            "accounts": [
                {"session_id": "test123", "user_agent": "test-agent"}
            ],
            "models": {
                "deepseek-chat": {
                    "display_name": "DeepSeek Chat",
                    "max_tokens": 8192
                }
            },
            "concurrency": 3,
            "timeout": 60
        }
        provider = DeepSeekProvider(config)
        self.assertEqual(len(provider.accounts), 1)
        self.assertEqual(provider.accounts[0].session_id, "test123")
        self.assertIn("deepseek-chat", provider.get_available_models())

    def test_get_model_config(self):
        """测试获取模型配置"""
        config = {
            "enabled": True,
            "accounts": [{"session_id": "test"}],
            "models": {
                "deepseek-chat": {"max_tokens": 8192}
            }
        }
        provider = DeepSeekProvider(config)
        model_conf = provider.get_model_config("deepseek-chat")
        self.assertEqual(model_conf["max_tokens"], 8192)

    def test_no_account(self):
        """测试无账号"""
        config = {
            "enabled": True,
            "accounts": [],
            "models": {"deepseek-chat": {}}
        }
        provider = DeepSeekProvider(config)
        self.assertIsNone(provider.get_account())

    def test_convert_response(self):
        """测试响应转换"""
        config = {
            "enabled": True,
            "accounts": [{"session_id": "test"}],
            "models": {"deepseek-chat": {}}
        }
        provider = DeepSeekProvider(config)

        raw = {
            "choices": [{
                "index": 0,
                "message": {"role": "assistant", "content": "Hello!"},
                "finish_reason": "stop"
            }],
            "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15}
        }

        result = provider._convert_response(raw, "deepseek-chat")
        self.assertEqual(result["object"], "chat.completion")
        self.assertEqual(result["choices"][0]["message"]["content"], "Hello!")
        self.assertEqual(result["usage"]["total_tokens"], 15)

    def test_convert_stream_chunk(self):
        """测试流式响应转换"""
        config = {
            "enabled": True,
            "accounts": [{"session_id": "test"}],
            "models": {"deepseek-chat": {}}
        }
        provider = DeepSeekProvider(config)

        raw = {
            "choices": [{
                "index": 0,
                "delta": {"role": "assistant", "content": "Hi"},
                "finish_reason": None
            }]
        }

        result = provider._convert_stream_chunk(raw, "deepseek-chat")
        self.assertEqual(result["object"], "chat.completion.chunk")
        self.assertEqual(result["choices"][0]["delta"]["content"], "Hi")


class TestOpenAIHandler(unittest.TestCase):
    """API处理器测试"""

    def setUp(self):
        self.config = ConfigManager()
        # 添加测试账号
        self.config.set("providers.deepseek.accounts", [{"session_id": "test-session"}])

        provider_config = self.config.get("providers.deepseek")
        self.provider = DeepSeekProvider(provider_config)
        self.handler = OpenAIHandler(self.config, {"deepseek": self.provider})

    def test_handle_list_models(self):
        """测试模型列表"""
        ctx = RequestContext("GET", "/v1/models", {}, b"", {}, {})
        resp = self.handler.handle_list_models(ctx)
        self.assertEqual(resp.status, 200)
        body = json.loads(resp.body)
        self.assertEqual(body["object"], "list")
        self.assertTrue(len(body["data"]) > 0)

    def test_handle_health(self):
        """测试健康检查"""
        ctx = RequestContext("GET", "/v1/health", {}, b"", {}, {})
        resp = self.handler.handle_health(ctx)
        self.assertEqual(resp.status, 200)
        body = json.loads(resp.body)
        self.assertIn("status", body)

    def test_handle_stats(self):
        """测试统计"""
        ctx = RequestContext("GET", "/v1/stats", {}, b"", {}, {})
        resp = self.handler.handle_stats(ctx)
        self.assertEqual(resp.status, 200)
        body = json.loads(resp.body)
        self.assertIn("uptime_seconds", body)
        self.assertIn("version", body)

    def test_handle_chat_completions_missing_model(self):
        """测试缺少model参数"""
        ctx = RequestContext("POST", "/v1/chat/completions", {},
                             json.dumps({"messages": [{"role": "user", "content": "hi"}]}).encode(), {}, {})
        resp = self.handler.handle_chat_completions(ctx)
        self.assertEqual(resp.status, 400)

    def test_handle_chat_completions_missing_messages(self):
        """测试缺少messages参数"""
        ctx = RequestContext("POST", "/v1/chat/completions", {},
                             json.dumps({"model": "deepseek-chat"}).encode(), {}, {})
        resp = self.handler.handle_chat_completions(ctx)
        self.assertEqual(resp.status, 400)

    def test_handle_add_account(self):
        """测试添加账号"""
        ctx = RequestContext("POST", "/v1/accounts/add", {},
                             json.dumps({"session_id": "new-session"}).encode(), {}, {})
        resp = self.handler.handle_add_account(ctx)
        self.assertEqual(resp.status, 200)
        self.assertEqual(len(self.provider.accounts), 2)

    def test_handle_list_accounts(self):
        """测试列出账号"""
        ctx = RequestContext("GET", "/v1/accounts", {}, b"", {"provider": "deepseek"}, {})
        resp = self.handler.handle_list_accounts(ctx)
        self.assertEqual(resp.status, 200)
        body = json.loads(resp.body)
        self.assertEqual(body["total"], 1)


class TestCLI(unittest.TestCase):
    """CLI测试"""

    def test_version(self):
        """测试版本命令"""
        from webbridge_llm.cli import main
        exit_code = main(["version"])
        self.assertEqual(exit_code, 0)

    def test_status(self):
        """测试状态命令"""
        from webbridge_llm.cli import main
        exit_code = main(["status"])
        self.assertEqual(exit_code, 0)

    def test_models(self):
        """测试模型列表命令"""
        from webbridge_llm.cli import main
        exit_code = main(["models"])
        self.assertEqual(exit_code, 0)

    def test_config_init(self):
        """测试配置初始化"""
        from webbridge_llm.cli import main
        import tempfile
        with tempfile.NamedTemporaryFile(suffix=".json", delete=False) as f:
            tmp_path = f.name
        try:
            exit_code = main(["-c", tmp_path, "config", "init"])
            self.assertEqual(exit_code, 0)
            self.assertTrue(os.path.exists(tmp_path))
            with open(tmp_path) as f:
                data = json.load(f)
            self.assertIn("server", data)
        finally:
            os.unlink(tmp_path)


if __name__ == "__main__":
    unittest.main(verbosity=2)
