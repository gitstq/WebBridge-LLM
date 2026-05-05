"""
Provider管理模块 - 账号池管理、负载均衡、健康检查
"""

import time
import random
import threading
from typing import Any, Dict, List, Optional
from abc import ABC, abstractmethod


class Account:
    """单个账号"""

    def __init__(self, session_id: str, user_agent: str = "",
                 extra_headers: Optional[Dict[str, str]] = None):
        self.session_id = session_id
        self.user_agent = user_agent or (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36"
        )
        self.extra_headers = extra_headers or {}
        self.is_healthy = True
        self.consecutive_failures = 0
        self.total_requests = 0
        self.total_failures = 0
        self.last_used = 0.0
        self.last_error = ""
        self.created_at = time.time()
        self._lock = threading.Lock()

    def mark_success(self):
        with self._lock:
            self.consecutive_failures = 0
            self.is_healthy = True
            self.total_requests += 1
            self.last_used = time.time()
            self.last_error = ""

    def mark_failure(self, error: str = ""):
        with self._lock:
            self.consecutive_failures += 1
            self.total_requests += 1
            self.total_failures += 1
            self.last_used = time.time()
            self.last_error = error

    @property
    def success_rate(self) -> float:
        if self.total_requests == 0:
            return 1.0
        return (self.total_requests - self.total_failures) / self.total_requests

    def to_dict(self) -> dict:
        return {
            "session_id": self.session_id[:8] + "...",
            "healthy": self.is_healthy,
            "success_rate": round(self.success_rate, 3),
            "total_requests": self.total_requests,
            "consecutive_failures": self.consecutive_failures,
            "last_used": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(self.last_used)) if self.last_used else "never",
            "last_error": self.last_error
        }


class LoadBalancer:
    """负载均衡器"""

    def __init__(self, strategy: str = "round-robin"):
        self._strategy = strategy
        self._index = 0
        self._lock = threading.Lock()

    def select(self, accounts: List[Account]) -> Optional[Account]:
        """选择一个账号"""
        healthy = [a for a in accounts if a.is_healthy]
        if not healthy:
            # 所有账号都不健康，尝试选择失败次数最少的
            healthy = sorted(accounts, key=lambda a: a.consecutive_failures)
            if healthy and healthy[0].consecutive_failures > 10:
                return None
            return healthy[0] if healthy else None

        with self._lock:
            if self._strategy == "round-robin":
                account = healthy[self._index % len(healthy)]
                self._index += 1
                return account
            elif self._strategy == "random":
                return random.choice(healthy)
            elif self._strategy == "least-connections":
                return min(healthy, key=lambda a: a.consecutive_failures)
            elif self._strategy == "weighted":
                # 基于成功率的加权选择
                weights = [max(0.1, a.success_rate) for a in healthy]
                total = sum(weights)
                r = random.uniform(0, total)
                cumulative = 0
                for account, weight in zip(healthy, weights):
                    cumulative += weight
                    if r <= cumulative:
                        return account
                return healthy[-1]

        return healthy[0] if healthy else None


class HealthChecker:
    """健康检查器"""

    def __init__(self, accounts: List[Account],
                 unhealthy_threshold: int = 3,
                 healthy_threshold: int = 1):
        self._accounts = accounts
        self._unhealthy_threshold = unhealthy_threshold
        self._healthy_threshold = healthy_threshold
        self._running = False
        self._thread: Optional[threading.Thread] = None

    def update_health(self):
        """更新账号健康状态"""
        for account in self._accounts:
            if account.consecutive_failures >= self._unhealthy_threshold:
                account.is_healthy = False
            elif account.consecutive_failures == 0:
                account.is_healthy = True

    def get_stats(self) -> dict:
        """获取健康统计"""
        total = len(self._accounts)
        healthy = sum(1 for a in self._accounts if a.is_healthy)
        return {
            "total": total,
            "healthy": healthy,
            "unhealthy": total - healthy,
            "health_rate": round(healthy / max(1, total), 3)
        }


class ProviderBase(ABC):
    """Provider基类"""

    def __init__(self, name: str, config: dict):
        self.name = name
        self.config = config
        self.accounts: List[Account] = []
        self.load_balancer = LoadBalancer(
            config.get("load_balancer", {}).get("strategy", "round-robin")
        )
        self.health_checker: Optional[HealthChecker] = None
        self._init_accounts(config.get("accounts", []))

    def _init_accounts(self, account_list: List[dict]):
        """初始化账号池"""
        for acc in account_list:
            if isinstance(acc, str):
                self.accounts.append(Account(session_id=acc))
            elif isinstance(acc, dict):
                self.accounts.append(Account(
                    session_id=acc.get("session_id", acc.get("token", "")),
                    user_agent=acc.get("user_agent", ""),
                    extra_headers=acc.get("extra_headers", {})
                ))

        if self.accounts:
            self.health_checker = HealthChecker(
                self.accounts,
                unhealthy_threshold=self.config.get("retry", {}).get("max_attempts", 3),
                healthy_threshold=1
            )

    def get_account(self) -> Optional[Account]:
        """获取一个可用账号"""
        if not self.accounts:
            return None
        return self.load_balancer.select(self.accounts)

    def get_model_config(self, model_id: str) -> Optional[dict]:
        """获取模型配置"""
        models = self.config.get("models", {})
        return models.get(model_id)

    def get_available_models(self) -> List[str]:
        """获取可用模型列表"""
        return list(self.config.get("models", {}).keys())

    @abstractmethod
    async def chat_completion(self, model: str, messages: list,
                              stream: bool = False, **kwargs) -> Any:
        """发送聊天请求"""
        pass

    def get_stats(self) -> dict:
        """获取Provider统计信息"""
        stats = {
            "name": self.name,
            "enabled": self.config.get("enabled", True),
            "accounts": [a.to_dict() for a in self.accounts],
            "total_accounts": len(self.accounts),
        }
        if self.health_checker:
            stats.update(self.health_checker.get_stats())
        return stats
