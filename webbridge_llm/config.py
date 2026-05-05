"""
配置管理模块 - YAML驱动配置，环境变量覆盖
"""

import os
import json
import copy
from pathlib import Path
from typing import Any, Dict, List, Optional


# 默认配置
DEFAULT_CONFIG = {
    "server": {
        "host": "0.0.0.0",
        "port": 9090,
        "workers": 1,
        "access_log": True,
        "cors_origins": ["*"],
        "api_key": "",
        "api_prefix": "/v1"
    },
    "providers": {
        "deepseek": {
            "enabled": True,
            "base_url": "https://chat.deepseek.com",
            "api_url": "https://chat.deepseek.com/api/v0/chat/completion",
            "models": {
                "deepseek-chat": {
                    "display_name": "DeepSeek Chat",
                    "max_tokens": 8192,
                    "supports_streaming": True,
                    "supports_tools": False
                },
                "deepseek-reasoner": {
                    "display_name": "DeepSeek Reasoner",
                    "max_tokens": 16384,
                    "supports_streaming": True,
                    "supports_tools": False
                }
            },
            "accounts": [],
            "concurrency": 3,
            "timeout": 120,
            "retry": {
                "max_attempts": 3,
                "backoff_factor": 1.5,
                "status_codes": [429, 500, 502, 503]
            }
        }
    },
    "load_balancer": {
        "strategy": "round-robin",
        "health_check": {
            "enabled": True,
            "interval": 300,
            "timeout": 10,
            "unhealthy_threshold": 3,
            "healthy_threshold": 1
        }
    },
    "rate_limit": {
        "enabled": True,
        "requests_per_minute": 60,
        "requests_per_hour": 1000,
        "burst": 10
    },
    "logging": {
        "level": "INFO",
        "format": "%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        "file": "",
        "max_size_mb": 50,
        "backup_count": 5
    }
}


class ConfigManager:
    """配置管理器 - 支持YAML/JSON配置文件 + 环境变量覆盖"""

    def __init__(self, config_path: Optional[str] = None):
        self._config = copy.deepcopy(DEFAULT_CONFIG)
        self._config_path = config_path
        self._load_config(config_path)
        self._apply_env_overrides()

    @property
    def config(self) -> Dict[str, Any]:
        return self._config

    def get(self, key_path: str, default: Any = None) -> Any:
        """通过点分隔路径获取配置值"""
        keys = key_path.split(".")
        value = self._config
        for key in keys:
            if isinstance(value, dict) and key in value:
                value = value[key]
            else:
                return default
        return value

    def set(self, key_path: str, value: Any) -> None:
        """通过点分隔路径设置配置值"""
        keys = key_path.split(".")
        config = self._config
        for key in keys[:-1]:
            if key not in config or not isinstance(config[key], dict):
                config[key] = {}
            config = config[key]
        config[keys[-1]] = value

    def _load_config(self, config_path: Optional[str]) -> None:
        """从文件加载配置"""
        if not config_path:
            # 自动查找配置文件
            for name in ["webbridge.yaml", "webbridge.yml", "webbridge.json", "config.yaml", "config.json"]:
                path = Path(name)
                if path.exists():
                    config_path = str(path)
                    break

        if not config_path or not Path(config_path).exists():
            return

        path = Path(config_path)
        try:
            if path.suffix in (".yaml", ".yml"):
                content = self._parse_yaml(path)
            elif path.suffix == ".json":
                content = json.loads(path.read_text(encoding="utf-8"))
            else:
                return

            if isinstance(content, dict):
                self._deep_merge(self._config, content)
        except Exception as e:
            print(f"[WARN] 加载配置文件失败 {config_path}: {e}")

    def _parse_yaml(self, path: Path) -> Dict[str, Any]:
        """简易YAML解析器（零依赖）"""
        text = path.read_text(encoding="utf-8")
        return self._parse_yaml_text(text)

    def _parse_yaml_text(self, text: str) -> Dict[str, Any]:
        """简易YAML文本解析"""
        import re

        result = {}
        current_section = result
        current_path = []
        stack = [(result, [])]

        for line in text.split("\n"):
            stripped = line.rstrip()

            # 跳过空行和注释
            if not stripped or stripped.lstrip().startswith("#"):
                continue

            # 计算缩进级别
            indent = len(line) - len(line.lstrip())
            content = stripped.strip()

            # 弹出栈到正确层级
            while stack and stack[-1][1] and indent <= stack[-1][1][-1]:
                stack.pop()

            if stack:
                current_section, current_path = stack[-1]
            else:
                current_section, current_path = result, []

            # 解析键值对
            if ":" in content:
                colon_idx = content.index(":")
                key = content[:colon_idx].strip()
                value_str = content[colon_idx + 1:].strip()

                # 处理引号
                if value_str.startswith('"') and value_str.endswith('"'):
                    value = value_str[1:-1]
                elif value_str.startswith("'") and value_str.endswith("'"):
                    value = value_str[1:-1]
                elif value_str.lower() in ("true", "yes", "on"):
                    value = True
                elif value_str.lower() in ("false", "no", "off"):
                    value = False
                elif value_str.lower() in ("null", "~", ""):
                    value = None
                else:
                    try:
                        value = int(value_str)
                    except ValueError:
                        try:
                            value = float(value_str)
                        except ValueError:
                            value = value_str

                if value is None and not value_str:
                    # 这是一个新的section
                    new_section = {}
                    current_section[key] = new_section
                    stack.append((new_section, current_path + [indent]))
                else:
                    # 处理列表
                    if isinstance(value, str) and value.startswith("[") and value.endswith("]"):
                        items = value[1:-1].split(",")
                        value = [item.strip().strip("\"'") for item in items if item.strip()]
                    current_section[key] = value

            elif content.startswith("- "):
                # 列表项
                item = content[2:].strip().strip("\"'")
                if not isinstance(current_section, list):
                    # 转换当前section为列表
                    parent = stack[-2][0] if len(stack) > 1 else result
                    parent_key = None
                    for k, v in parent.items():
                        if v is current_section:
                            parent_key = k
                            break
                    if parent_key:
                        new_list = []
                        parent[parent_key] = new_list
                        current_section = new_list
                if isinstance(current_section, list):
                    current_section.append(item)

        return result

    def _apply_env_overrides(self) -> None:
        """应用环境变量覆盖"""
        env_mapping = {
            "WEBBRIDGE_HOST": "server.host",
            "WEBBRIDGE_PORT": "server.port",
            "WEBBRIDGE_API_KEY": "server.api_key",
            "WEBBRIDGE_WORKERS": "server.workers",
            "WEBBRIDGE_LOG_LEVEL": "logging.level",
            "WEBBRIDGE_DEEPSEEK_BASE_URL": "providers.deepseek.base_url",
            "WEBBRIDGE_DEEPSEEK_CONCURRENCY": "providers.deepseek.concurrency",
            "WEBBRIDGE_RATE_LIMIT_RPM": "rate_limit.requests_per_minute",
        }

        for env_key, config_path in env_mapping.items():
            env_value = os.environ.get(env_key)
            if env_value is not None:
                current = self.get(config_path)
                if isinstance(current, int):
                    try:
                        env_value = int(env_value)
                    except ValueError:
                        continue
                elif isinstance(current, bool):
                    env_value = env_value.lower() in ("true", "1", "yes")
                elif isinstance(current, list):
                    env_value = [s.strip() for s in env_value.split(",")]
                self.set(config_path, env_value)

        # 从环境变量加载账号
        ds_accounts = os.environ.get("WEBBRIDGE_DEEPSEEK_ACCOUNTS", "")
        if ds_accounts:
            accounts = []
            for acc in ds_accounts.split(";"):
                acc = acc.strip()
                if "|" in acc:
                    parts = acc.split("|")
                    accounts.append({
                        "session_id": parts[0].strip(),
                        "user_agent": parts[1].strip() if len(parts) > 1 else ""
                    })
                elif acc:
                    accounts.append({"session_id": acc, "user_agent": ""})
            if accounts:
                self.set("providers.deepseek.accounts", accounts)

    def _deep_merge(self, base: Dict, override: Dict) -> Dict:
        """深度合并字典"""
        for key, value in override.items():
            if key in base and isinstance(base[key], dict) and isinstance(value, dict):
                self._deep_merge(base[key], value)
            else:
                base[key] = value
        return base

    def save_config(self, path: Optional[str] = None) -> None:
        """保存配置到文件"""
        save_path = path or self._config_path or "webbridge.json"
        Path(save_path).write_text(
            json.dumps(self._config, indent=2, ensure_ascii=False, default=str),
            encoding="utf-8"
        )
        print(f"[INFO] 配置已保存到 {save_path}")

    def get_provider_names(self) -> List[str]:
        """获取所有启用的provider名称"""
        return [
            name for name, conf in self._config.get("providers", {}).items()
            if conf.get("enabled", True)
        ]

    def get_models(self) -> Dict[str, Dict]:
        """获取所有可用模型"""
        models = {}
        for provider_name, provider_conf in self._config.get("providers", {}).items():
            if not provider_conf.get("enabled", True):
                continue
            for model_id, model_conf in provider_conf.get("models", {}).items():
                models[model_id] = {
                    "id": model_id,
                    "provider": provider_name,
                    "display_name": model_conf.get("display_name", model_id),
                    "max_tokens": model_conf.get("max_tokens", 4096),
                    "supports_streaming": model_conf.get("supports_streaming", True),
                    "supports_tools": model_conf.get("supports_tools", False),
                }
        return models

    def validate(self) -> List[str]:
        """验证配置有效性"""
        errors = []

        # 验证端口
        port = self.get("server.port", 0)
        if not (1 <= port <= 65535):
            errors.append(f"无效的服务器端口: {port}")

        # 验证provider账号
        for name, conf in self._config.get("providers", {}).items():
            if conf.get("enabled", True):
                accounts = conf.get("accounts", [])
                if not accounts:
                    errors.append(f"Provider '{name}' 未配置任何账号")

        # 验证负载均衡策略
        strategy = self.get("load_balancer.strategy", "")
        valid_strategies = ["round-robin", "random", "least-connections", "weighted"]
        if strategy not in valid_strategies:
            errors.append(f"无效的负载均衡策略: {strategy}，可选: {valid_strategies}")

        return errors
