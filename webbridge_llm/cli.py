"""
CLI命令行模块 - 服务器管理、配置管理、账号管理
"""

import sys
import os
import json
import time
import signal
import argparse
from pathlib import Path
from typing import Optional

from . import __version__
from .config import ConfigManager
from .server import Server
from .deepseek_provider import DeepSeekProvider
from .api_handler import OpenAIHandler


def create_parser() -> argparse.ArgumentParser:
    """创建CLI参数解析器"""
    parser = argparse.ArgumentParser(
        prog="webbridge-llm",
        description="🌉 WebBridge-LLM - 轻量级LLM Web端API桥接引擎",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
使用示例:
  %(prog)s serve                    启动API服务器
  %(prog)s serve --port 8080        在8080端口启动
  %(prog)s config init              生成默认配置文件
  %(prog)s config validate          验证配置文件
  %(prog)s account add <session_id> 添加DeepSeek账号
  %(prog)s account list             列出所有账号
  %(prog)s account remove <prefix>  移除账号
  %(prog)s status                   查看服务状态
  %(prog)s version                  查看版本信息
        """
    )

    parser.add_argument("-v", "--version", action="version",
                        version=f"%(prog)s {__version__}")
    parser.add_argument("-c", "--config", type=str, default=None,
                        help="配置文件路径 (默认: 自动查找 webbridge.yaml/json)")
    parser.add_argument("--debug", action="store_true",
                        help="启用调试模式")

    subparsers = parser.add_subparsers(dest="command", help="可用命令")

    # serve命令
    serve_parser = subparsers.add_parser("serve", help="启动API服务器")
    serve_parser.add_argument("--host", type=str, default=None,
                              help="监听地址 (默认: 0.0.0.0)")
    serve_parser.add_argument("--port", type=int, default=None,
                              help="监听端口 (默认: 9090)")
    serve_parser.add_argument("--api-key", type=str, default=None,
                              help="API认证密钥")
    serve_parser.add_argument("--workers", type=int, default=None,
                              help="工作线程数")
    serve_parser.add_argument("--no-rate-limit", action="store_true",
                              help="禁用限流")

    # config命令
    config_parser = subparsers.add_parser("config", help="配置管理")
    config_sub = config_parser.add_subparsers(dest="config_command")

    config_sub.add_parser("init", help="生成默认配置文件")
    config_sub.add_parser("validate", help="验证配置文件")
    config_sub.add_parser("show", help="显示当前配置")
    config_sub.add_parser("path", help="显示配置文件路径")

    # account命令
    account_parser = subparsers.add_parser("account", help="账号管理")
    account_sub = account_parser.add_subparsers(dest="account_command")

    add_parser = account_sub.add_parser("add", help="添加账号")
    add_parser.add_argument("session_id", type=str, help="Session ID或Token")
    add_parser.add_argument("--provider", type=str, default="deepseek",
                            help="Provider名称")
    add_parser.add_argument("--user-agent", type=str, default="",
                            help="自定义User-Agent")

    account_sub.add_parser("list", help="列出所有账号")
    account_sub.add_parser("stats", help="账号统计")

    remove_parser = account_sub.add_parser("remove", help="移除账号")
    remove_parser.add_argument("session_prefix", type=str, help="Session ID前缀")

    # status命令
    subparsers.add_parser("status", help="查看服务状态")
    subparsers.add_parser("version", help="查看版本信息")
    subparsers.add_parser("models", help="列出可用模型")
    subparsers.add_parser("test", help="测试API连通性")

    return parser


def cmd_serve(args, config: ConfigManager) -> int:
    """启动服务器"""
    # 命令行参数覆盖
    if args.host:
        config.set("server.host", args.host)
    if args.port:
        config.set("server.port", args.port)
    if args.api_key:
        config.set("server.api_key", args.api_key)
    if args.workers:
        config.set("server.workers", args.workers)
    if args.no_rate_limit:
        config.set("rate_limit.enabled", False)

    # 验证配置
    errors = config.validate()
    if errors:
        print("❌ 配置验证失败:")
        for err in errors:
            print(f"  - {err}")
        return 1

    # 初始化providers
    providers = {}
    for name, provider_conf in config.config.get("providers", {}).items():
        if not provider_conf.get("enabled", True):
            continue
        if name == "deepseek":
            providers[name] = DeepSeekProvider(provider_conf)
            print(f"✅ Provider '{name}' 已加载 ({len(providers[name].accounts)} 个账号)")
        else:
            print(f"⚠️  Provider '{name}' 暂不支持")

    if not providers:
        print("❌ 没有可用的Provider，请检查配置")
        return 1

    # 初始化服务器
    server = Server(config)

    # 注册API路由
    handler = OpenAIHandler(config, providers)
    handler.register_routes(server)

    # 注册根路径
    def root_handler(ctx):
        return {
            "name": "WebBridge-LLM",
            "version": __version__,
            "status": "running",
            "endpoints": {
                "chat_completions": "/v1/chat/completions",
                "models": "/v1/models",
                "health": "/v1/health",
                "stats": "/v1/stats",
            }
        }

    server.router.add("GET", "/", root_handler)

    # 优雅退出
    def signal_handler(sig, frame):
        print("\n[INFO] 接收到退出信号，正在关闭服务器...")
        server.stop()
        sys.exit(0)

    signal.signal(signal.SIGINT, signal_handler)
    signal.signal(signal.SIGTERM, signal_handler)

    # 启动服务器
    server.start()
    return 0


def cmd_config(args, config: ConfigManager) -> int:
    """配置管理"""
    if args.config_command == "init":
        config_path = args.config or "webbridge.json"
        config.save_config(config_path)
        print(f"✅ 默认配置文件已生成: {config_path}")
        print(f"   请编辑配置文件，添加你的LLM账号信息后启动服务")
        return 0

    elif args.config_command == "validate":
        errors = config.validate()
        if errors:
            print("❌ 配置验证失败:")
            for err in errors:
                print(f"  - {err}")
            return 1
        else:
            print("✅ 配置验证通过")
            print(f"   Providers: {', '.join(config.get_provider_names())}")
            print(f"   Models: {', '.join(config.get_models().keys())}")
            return 0

    elif args.config_command == "show":
        print(json.dumps(config.config, indent=2, ensure_ascii=False, default=str))
        return 0

    elif args.config_command == "path":
        path = args.config or "webbridge.json"
        if Path(path).exists():
            print(f"📄 配置文件: {Path(path).resolve()}")
        else:
            print(f"⚠️  配置文件不存在: {path}")
            print(f"   运行 'webbridge-llm config init' 生成默认配置")
        return 0

    else:
        print("❌ 未知配置命令，可选: init, validate, show, path")
        return 1


def cmd_account(args, config: ConfigManager) -> int:
    """账号管理"""
    if args.account_command == "add":
        session_id = args.session_id
        provider = args.provider

        provider_conf = config.get(f"providers.{provider}")
        if not provider_conf:
            print(f"❌ Provider '{provider}' 不存在")
            return 1

        accounts = provider_conf.get("accounts", [])
        new_account = {
            "session_id": session_id,
            "user_agent": args.user_agent or ""
        }
        accounts.append(new_account)
        config.set(f"providers.{provider}.accounts", accounts)

        if args.config:
            config.save_config(args.config)

        print(f"✅ 账号已添加到 Provider '{provider}'")
        print(f"   Session ID: {session_id[:8]}...{session_id[-4:]}")
        print(f"   当前账号总数: {len(accounts)}")
        return 0

    elif args.account_command == "list":
        for name in config.get_provider_names():
            accounts = config.get(f"providers.{name}.accounts", [])
            print(f"\n📋 Provider: {name}")
            print(f"   账号总数: {len(accounts)}")
            for i, acc in enumerate(accounts, 1):
                sid = acc.get("session_id", acc) if isinstance(acc, dict) else acc
                if isinstance(sid, str):
                    display = f"{sid[:8]}...{sid[-4:]}" if len(sid) > 12 else sid
                else:
                    display = str(sid)
                print(f"   [{i}] {display}")

        return 0

    elif args.account_command == "stats":
        for name in config.get_provider_names():
            accounts = config.get(f"providers.{name}.accounts", [])
            print(f"\n📊 Provider: {name}")
            print(f"   账号总数: {len(accounts)}")
        return 0

    elif args.account_command == "remove":
        prefix = args.session_prefix
        provider = "deepseek"

        accounts = config.get(f"providers.{provider}.accounts", [])
        original_count = len(accounts)
        accounts = [a for a in accounts
                    if not (a.get("session_id", "") if isinstance(a, dict) else str(a)).startswith(prefix)]
        removed = original_count - len(accounts)
        config.set(f"providers.{provider}.accounts", accounts)

        if args.config:
            config.save_config(args.config)

        print(f"✅ 已从 Provider '{provider}' 移除 {removed} 个账号")
        print(f"   剩余账号: {len(accounts)}")
        return 0

    else:
        print("❌ 未知账号命令，可选: add, list, stats, remove")
        return 1


def cmd_status(args, config: ConfigManager) -> int:
    """查看状态"""
    print(f"\n🌉 WebBridge-LLM v{__version__}")
    print(f"{'='*50}")
    print(f"📦 版本: {__version__}")
    print(f"📄 配置文件: {args.config or '默认'}")
    print(f"📡 API地址: http://{config.get('server.host', '0.0.0.0')}:{config.get('server.port', 9090)}")
    print(f"🔑 认证: {'已启用' if config.get('server.api_key') else '未启用'}")
    print(f"🚦 限流: {'已启用' if config.get('rate_limit.enabled') else '已禁用'}")
    print(f"⚖️  负载均衡: {config.get('load_balancer.strategy', 'round-robin')}")

    print(f"\n📋 Providers:")
    for name in config.get_provider_names():
        accounts = config.get(f"providers.{name}.accounts", [])
        models = config.get(f"providers.{name}.models", {})
        print(f"  ✅ {name}: {len(accounts)} 账号, {len(models)} 模型")

    print(f"\n🤖 可用模型:")
    for model_id, model_conf in config.get_models().items():
        print(f"  • {model_id} ({model_conf.get('display_name', '')})")

    return 0


def cmd_models(args, config: ConfigManager) -> int:
    """列出可用模型"""
    models = config.get_models()
    print(f"\n🤖 可用模型 ({len(models)}):")
    print(f"{'='*60}")
    for model_id, model_conf in models.items():
        provider = model_conf.get("provider", "unknown")
        display = model_conf.get("display_name", model_id)
        max_tokens = model_conf.get("max_tokens", 4096)
        streaming = "✅" if model_conf.get("supports_streaming") else "❌"
        tools = "✅" if model_conf.get("supports_tools") else "❌"
        print(f"  {model_id}")
        print(f"    名称: {display}")
        print(f"    Provider: {provider}")
        print(f"    最大Token: {max_tokens}")
        print(f"    流式: {streaming}  工具调用: {tools}")
        print()
    return 0


def cmd_version(args, config: ConfigManager) -> int:
    """版本信息"""
    print(f"WebBridge-LLM v{__version__}")
    print(f"Python {sys.version.split()[0]}")
    return 0


def cmd_test(args, config: ConfigManager) -> int:
    """测试连通性"""
    import urllib.request
    import ssl

    print("🧪 正在测试API连通性...\n")

    # 测试DeepSeek连接
    base_url = config.get("providers.deepseek.base_url", "https://chat.deepseek.com")
    print(f"📡 测试 DeepSeek ({base_url})...")
    try:
        ctx = ssl.create_default_context()
        req = urllib.request.Request(base_url, method="GET")
        with urllib.request.urlopen(req, timeout=10, context=ctx) as resp:
            print(f"   ✅ 连接成功 (HTTP {resp.status})")
    except Exception as e:
        print(f"   ❌ 连接失败: {e}")

    # 测试配置
    print(f"\n📋 配置测试:")
    errors = config.validate()
    if errors:
        print(f"   ❌ 配置有误:")
        for err in errors:
            print(f"      - {err}")
    else:
        print(f"   ✅ 配置有效")

    accounts = config.get("providers.deepseek.accounts", [])
    print(f"   账号数量: {len(accounts)}")

    return 0


def main(argv: Optional[list] = None) -> int:
    """CLI入口"""
    parser = create_parser()
    args = parser.parse_args(argv)

    if not args.command:
        parser.print_help()
        return 0

    # 加载配置
    config = ConfigManager(args.config)

    # 调试模式
    if args.debug:
        config.set("logging.level", "DEBUG")
        config.set("server.access_log", True)

    # 路由到对应命令
    commands = {
        "serve": cmd_serve,
        "config": cmd_config,
        "account": cmd_account,
        "status": cmd_status,
        "models": cmd_models,
        "version": cmd_version,
        "test": cmd_test,
    }

    handler = commands.get(args.command)
    if handler:
        return handler(args, config)
    else:
        parser.print_help()
        return 1


if __name__ == "__main__":
    sys.exit(main())
