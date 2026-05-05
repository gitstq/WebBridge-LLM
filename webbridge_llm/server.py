"""
HTTP服务器模块 - 纯Python实现，零外部依赖
支持OpenAI兼容API、流式响应、CORS
"""

import json
import time
import hashlib
import threading
import traceback
from http.server import HTTPServer, BaseHTTPRequestHandler
from socketserver import ThreadingMixIn
from typing import Any, Dict, List, Optional, Callable
from urllib.parse import urlparse, parse_qs
import io


class RateLimiter:
    """轻量级令牌桶限流器"""

    def __init__(self, rpm: int = 60, burst: int = 10):
        self._rpm = rpm
        self._burst = burst
        self._tokens = float(burst)
        self._last_refill = time.time()
        self._lock = threading.Lock()
        self._client_tokens: Dict[str, dict] = {}

    def check(self, client_id: str = "default") -> bool:
        """检查是否允许请求"""
        with self._lock:
            now = time.time()
            elapsed = now - self._last_refill
            self._last_refill = now

            # 全局限流
            self._tokens = min(self._burst, self._tokens + elapsed * (self._rpm / 60.0))
            if self._tokens < 1:
                return False
            self._tokens -= 1

            # 客户端级别限流
            if client_id not in self._client_tokens:
                self._client_tokens[client_id] = {"tokens": float(self._burst), "last": now}
            client = self._client_tokens[client_id]
            client_elapsed = now - client["last"]
            client["last"] = now
            client["tokens"] = min(self._burst, client["tokens"] + client_elapsed * (self._rpm / 60.0))
            if client["tokens"] < 1:
                return False
            client["tokens"] -= 1

            return True

    def get_retry_after(self) -> float:
        """获取重试等待时间"""
        return 60.0 / max(1, self._rpm)


class Router:
    """轻量级路由器"""

    def __init__(self):
        self._routes: List[tuple] = []

    def add(self, method: str, path: str, handler: Callable, content_type: str = "application/json"):
        self._routes.append((method.upper(), path, handler, content_type))

    def get(self, path: str, handler: Callable, **kwargs):
        self.add("GET", path, handler, **kwargs)

    def post(self, path: str, handler: Callable, **kwargs):
        self.add("POST", path, handler, **kwargs)

    def put(self, path: str, handler: Callable, **kwargs):
        self.add("PUT", path, handler, **kwargs)

    def delete(self, path: str, handler: Callable, **kwargs):
        self.add("DELETE", path, handler, **kwargs)

    def match(self, method: str, path: str) -> Optional[tuple]:
        """匹配路由，返回 (handler, path_params, content_type)"""
        for route_method, route_path, handler, content_type in self._routes:
            if route_method != method.upper():
                continue
            params = self._match_path(route_path, path)
            if params is not None:
                return handler, params, content_type
        return None

    def _match_path(self, pattern: str, path: str) -> Optional[Dict[str, str]]:
        """路径匹配，支持 {param} 占位符"""
        pattern_parts = pattern.strip("/").split("/")
        path_parts = path.strip("/").split("/")

        if len(pattern_parts) != len(path_parts):
            return None

        params = {}
        for pp, up in zip(pattern_parts, path_parts):
            if pp.startswith("{") and pp.endswith("}"):
                params[pp[1:-1]] = up
            elif pp != up:
                return None

        return params


class RequestContext:
    """请求上下文"""

    def __init__(self, method: str, path: str, headers: dict,
                 body: bytes, query: dict, path_params: dict):
        self.method = method
        self.path = path
        self.headers = headers
        self.body = body
        self.query = query
        self.path_params = path_params
        self._json = None

    @property
    def json(self) -> Any:
        if self._json is None and self.body:
            try:
                self._json = json.loads(self.body.decode("utf-8"))
            except (json.JSONDecodeError, UnicodeDecodeError):
                self._json = None
        return self._json

    @property
    def client_ip(self) -> str:
        return self.headers.get("X-Forwarded-For", "").split(",")[0].strip() or \
               self.headers.get("X-Real-IP", "unknown")

    @property
    def authorization(self) -> str:
        return self.headers.get("Authorization", "")

    @property
    def content_type(self) -> str:
        return self.headers.get("Content-Type", "")


class Response:
    """响应对象"""

    def __init__(self, body: Any = None, status: int = 200,
                 content_type: str = "application/json", headers: Optional[dict] = None):
        self.status = status
        self.content_type = content_type
        self.headers = headers or {}
        self._body = body

    @property
    def body(self) -> bytes:
        if self._body is None:
            return b""
        if isinstance(self._body, bytes):
            return self._body
        if isinstance(self._body, str):
            return self._body.encode("utf-8")
        return json.dumps(self._body, ensure_ascii=False, default=str).encode("utf-8")

    @staticmethod
    def json(data: Any, status: int = 200) -> "Response":
        return Response(data, status=status, content_type="application/json")

    @staticmethod
    def text(data: str, status: int = 200) -> "Response":
        return Response(data, status=status, content_type="text/plain; charset=utf-8")

    @staticmethod
    def html(data: str, status: int = 200) -> "Response":
        return Response(data, status=status, content_type="text/html; charset=utf-8")

    @staticmethod
    def error(message: str, status: int = 400, error_type: str = "error") -> "Response":
        return Response.json({
            "error": {
                "message": message,
                "type": error_type,
                "code": status
            }
        }, status=status)

    @staticmethod
    def stream(generator: Callable, content_type: str = "text/event-stream") -> "Response":
        """流式响应"""
        resp = Response(status=200, content_type=content_type)
        resp._stream_generator = generator
        resp._body = None
        return resp


class ThreadingHTTPServer(ThreadingMixIn, HTTPServer):
    """多线程HTTP服务器"""
    daemon_threads = True
    allow_reuse_address = True


class RequestHandler(BaseHTTPRequestHandler):
    """请求处理器"""

    router: Router = None
    rate_limiter: Optional[RateLimiter] = None
    api_key: str = ""
    cors_origins: List[str] = ["*"]
    access_log: bool = True
    api_prefix: str = "/v1"

    def log_message(self, format, *args):
        if self.access_log:
            print(f"[ACCESS] {self.client_address[0]} - {format % args}")

    def _send_cors(self):
        """发送CORS头"""
        origins = self.cors_origins
        origin = self.headers.get("Origin", "")
        if "*" in origins:
            self.send_header("Access-Control-Allow-Origin", "*")
        elif origin in origins:
            self.send_header("Access-Control-Allow-Origin", origin)
        self.send_header("Access-Control-Allow-Methods", "GET, POST, PUT, DELETE, OPTIONS")
        self.send_header("Access-Control-Allow-Headers",
                         "Content-Type, Authorization, X-Requested-With")
        self.send_header("Access-Control-Max-Age", "86400")

    def _send_response(self, response: Response):
        """发送响应"""
        self.send_response(response.status)
        self.send_header("Content-Type", response.content_type)
        self._send_cors()

        for key, value in response.headers.items():
            self.send_header(key, str(value))

        if hasattr(response, "_stream_generator"):
            self.send_header("Cache-Control", "no-cache")
            self.send_header("Connection", "keep-alive")
            self.end_headers()

            try:
                for chunk in response._stream_generator():
                    if isinstance(chunk, str):
                        chunk = chunk.encode("utf-8")
                    self.wfile.write(chunk)
                    self.wfile.flush()
            except (BrokenPipeError, ConnectionResetError):
                pass
        else:
            body = response.body
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    def _parse_request(self) -> RequestContext:
        """解析请求"""
        parsed = urlparse(self.path)
        query = {k: v[0] if len(v) == 1 else v for k, v in parse_qs(parsed.query).items()}
        headers = {k: v for k, v in self.headers.items()}

        content_length = int(self.headers.get("Content-Length", 0))
        body = self.rfile.read(content_length) if content_length > 0 else b""

        return RequestContext(
            method=self.command,
            path=parsed.path,
            headers=headers,
            body=body,
            query=query,
            path_params={}
        )

    def _check_auth(self) -> bool:
        """验证API Key"""
        if not self.api_key:
            return True
        auth = self.headers.get("Authorization", "")
        if auth.startswith("Bearer "):
            return auth[7:] == self.api_key
        return False

    def handle_request(self):
        """处理请求"""
        # CORS预检
        if self.command == "OPTIONS":
            self.send_response(204)
            self._send_cors()
            self.end_headers()
            return

        # 限流检查
        if self.rate_limiter:
            client_id = self.headers.get("X-Forwarded-For", self.client_address[0])
            if not self.rate_limiter.check(client_id):
                resp = Response.json({
                    "error": {"message": "Rate limit exceeded", "type": "rate_limit_error", "code": 429}
                }, status=429)
                self._send_response(resp)
                return

        # 认证检查
        if not self._check_auth():
            resp = Response.json({
                "error": {"message": "Invalid API key", "type": "authentication_error", "code": 401}
            }, status=401)
            self._send_response(resp)
            return

        # 路由匹配
        ctx = self._parse_request()
        match = self.router.match(self.command, ctx.path)

        if match:
            handler, path_params, content_type = match
            ctx.path_params = path_params
            try:
                response = handler(ctx)
                if not isinstance(response, Response):
                    response = Response.json(response, content_type=content_type)
                self._send_response(response)
            except Exception as e:
                traceback.print_exc()
                resp = Response.json({
                    "error": {
                        "message": f"Internal server error: {str(e)}",
                        "type": "internal_error",
                        "code": 500
                    }
                }, status=500)
                self._send_response(resp)
        else:
            resp = Response.json({
                "error": {"message": f"Not found: {ctx.path}", "type": "not_found", "code": 404}
            }, status=404)
            self._send_response(resp)

    # HTTP方法处理
    def do_GET(self):
        self.handle_request()

    def do_POST(self):
        self.handle_request()

    def do_PUT(self):
        self.handle_request()

    def do_DELETE(self):
        self.handle_request()

    def do_OPTIONS(self):
        self.handle_request()


class Server:
    """HTTP服务器封装"""

    def __init__(self, config_manager):
        self.config = config_manager
        self.router = Router()
        self._server: Optional[ThreadingHTTPServer] = None

    def add_route(self, method: str, path: str, handler: Callable, **kwargs):
        """添加路由"""
        prefix = self.config.get("server.api_prefix", "/v1")
        full_path = prefix + path
        self.router.add(method, full_path, handler, **kwargs)
        # 同时注册无前缀版本的管理路由
        self.router.add(method, path, handler, **kwargs)

    def start(self):
        """启动服务器"""
        host = self.config.get("server.host", "0.0.0.0")
        port = self.config.get("server.port", 9090)

        # 配置请求处理器
        RequestHandler.router = self.router
        RequestHandler.api_key = self.config.get("server.api_key", "")
        RequestHandler.cors_origins = self.config.get("server.cors_origins", ["*"])
        RequestHandler.access_log = self.config.get("server.access_log", True)

        # 配置限流
        if self.config.get("rate_limit.enabled", True):
            RequestHandler.rate_limiter = RateLimiter(
                rpm=self.config.get("rate_limit.requests_per_minute", 60),
                burst=self.config.get("rate_limit.burst", 10)
            )

        self._server = ThreadingHTTPServer((host, port), RequestHandler)
        print(f"\n{'='*60}")
        print(f"  🌉 WebBridge-LLM Server Started")
        print(f"  📍 Address: http://{host}:{port}")
        print(f"  📡 API Prefix: {self.config.get('server.api_prefix', '/v1')}")
        print(f"  🔑 Auth: {'Enabled' if self.config.get('server.api_key') else 'Disabled'}")
        print(f"  🚦 Rate Limit: {self.config.get('rate_limit.requests_per_minute', 60)} req/min")
        print(f"{'='*60}\n")

        try:
            self._server.serve_forever()
        except KeyboardInterrupt:
            print("\n[INFO] 服务器正在关闭...")
            self._server.shutdown()
            print("[INFO] 服务器已关闭")

    def stop(self):
        """停止服务器"""
        if self._server:
            self._server.shutdown()
