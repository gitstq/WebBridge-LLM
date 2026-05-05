# 🌉 WebBridge-LLM

> **轻量级LLM Web端API桥接引擎** — 将Web端LLM对话能力转换为OpenAI兼容API格式，零外部依赖，纯Python实现

[English](#english) | [简体中文](#简体中文) | [繁體中文](#繁體中文)

---

## 简体中文

### 🎉 项目介绍

**WebBridge-LLM** 是一款轻量级的LLM Web端API桥接引擎，灵感来源于近期GitHub上爆火的DS2API项目。它的核心使命是：**将Web端LLM（如DeepSeek）的免费对话能力，转换为标准OpenAI兼容API格式**，让开发者无需修改客户端代码，即可在Claude Code、Codex CLI、Cursor、LangChain等工具中直接使用Web端LLM。

**🚀 自研差异化亮点：**
- **零外部依赖**：纯Python标准库实现，无需安装任何第三方包，`pip install` 都不需要
- **多账号池管理**：内置智能负载均衡（轮询/随机/最少连接/加权），支持多账号轮询与自动故障转移
- **完整OpenAI兼容**：100%兼容 `/v1/chat/completions`、`/v1/models` 等标准端点，支持流式响应
- **内置限流与认证**：令牌桶限流器 + Bearer Token认证，开箱即用的安全防护
- **运行时账号管理**：通过API动态添加/移除账号，无需重启服务
- **健康检查机制**：自动检测账号健康状态，故障账号自动摘除与恢复

### ✨ 核心特性

| 特性 | 描述 |
|------|------|
| 🔌 **OpenAI兼容API** | 完整实现 `/v1/chat/completions` 和 `/v1/models` 端点 |
| 🔄 **流式响应** | 原生SSE流式输出，实时返回生成内容 |
| 🏊 **多账号池** | 支持多Session账号轮询，自动负载均衡 |
| ⚖️ **智能调度** | 轮询/随机/最少连接/加权四种负载均衡策略 |
| 🛡️ **健康检查** | 自动检测账号状态，故障自动摘除与恢复 |
| 🚦 **限流保护** | 令牌桶算法限流，支持全局和客户端级别 |
| 🔑 **API认证** | Bearer Token认证，保护API安全 |
| 📊 **实时监控** | 内置 `/v1/stats` 和 `/v1/health` 端点 |
| ⚙️ **YAML/JSON配置** | 灵活的配置文件支持，环境变量覆盖 |
| 📦 **零依赖** | 纯Python标准库，无需安装任何第三方包 |

### 🚀 快速开始

#### 环境要求

- **Python 3.8+**（无需安装任何第三方依赖）

#### 安装

```bash
# 克隆仓库
git clone https://github.com/gitstq/WebBridge-LLM.git
cd WebBridge-LLM
```

#### 初始化配置

```bash
# 生成默认配置文件
python -m webbridge_llm config init
```

编辑 `webbridge.json`，添加你的DeepSeek Session ID：

```json
{
  "providers": {
    "deepseek": {
      "accounts": [
        {"session_id": "你的DeepSeek Session ID"}
      ]
    }
  }
}
```

#### 启动服务

```bash
# 启动API服务器（默认端口9090）
python -m webbridge_llm serve

# 指定端口启动
python -m webbridge_llm serve --port 8080

# 启用API认证
python -m webbridge_llm serve --api-key your-secret-key
```

#### 使用API

```bash
# 列出可用模型
curl http://localhost:9090/v1/models

# 发送聊天请求
curl http://localhost:9090/v1/chat/completions \
  -H "Content-Type: application/json" \
  -d '{
    "model": "deepseek-chat",
    "messages": [{"role": "user", "content": "你好"}],
    "stream": false
  }'

# 流式请求
curl http://localhost:9090/v1/chat/completions \
  -H "Content-Type: application/json" \
  -d '{
    "model": "deepseek-chat",
    "messages": [{"role": "user", "content": "你好"}],
    "stream": true
  }'
```

#### 配合其他工具使用

```bash
# 配合Claude Code使用
export OPENAI_API_BASE=http://localhost:9090/v1
export OPENAI_API_KEY=any

# 配合Cursor使用
# Settings → Models → OpenAI API Key → 填入任意值
# Settings → Models → OpenAI Base URL → http://localhost:9090/v1
```

### 📖 详细使用指南

#### CLI命令

```bash
# 查看版本
python -m webbridge_llm version

# 查看服务状态
python -m webbridge_llm status

# 列出可用模型
python -m webbridge_llm models

# 测试连通性
python -m webbridge_llm test

# 账号管理
python -m webbridge_llm account add <session_id>
python -m webbridge_llm account list
python -m webbridge_llm account remove <session_prefix>

# 配置管理
python -m webbridge_llm config init
python -m webbridge_llm config validate
python -m webbridge_llm config show
```

#### 运行时账号管理

```bash
# 通过API添加账号
curl -X POST http://localhost:9090/v1/accounts/add \
  -H "Content-Type: application/json" \
  -d '{"session_id": "new-session-token"}'

# 列出所有账号
curl http://localhost:9090/v1/accounts

# 移除账号
curl -X DELETE "http://localhost:9090/v1/accounts/prefix?provider=deepseek"
```

#### 配置文件说明

```yaml
server:
  host: "0.0.0.0"          # 监听地址
  port: 9090                # 监听端口
  api_key: ""               # API认证密钥（空=不启用）
  cors_origins: ["*"]       # CORS允许的源

providers:
  deepseek:
    enabled: true
    concurrency: 3          # 并发数
    timeout: 120            # 请求超时（秒）
    accounts:               # 账号列表
      - session_id: "your-session-id"
    retry:
      max_attempts: 3       # 最大重试次数
      backoff_factor: 1.5   # 退避因子

load_balancer:
  strategy: "round-robin"  # 负载均衡策略

rate_limit:
  enabled: true
  requests_per_minute: 60  # 每分钟请求数
```

#### 环境变量

| 变量名 | 说明 | 默认值 |
|--------|------|--------|
| `WEBBRIDGE_HOST` | 监听地址 | `0.0.0.0` |
| `WEBBRIDGE_PORT` | 监听端口 | `9090` |
| `WEBBRIDGE_API_KEY` | API认证密钥 | 空 |
| `WEBBRIDGE_LOG_LEVEL` | 日志级别 | `INFO` |
| `WEBBRIDGE_DEEPSEEK_ACCOUNTS` | DeepSeek账号（分号分隔） | 空 |

### 💡 设计思路与迭代规划

**设计理念：**
- **极简主义**：零外部依赖，一个Python文件即可运行
- **协议桥接**：专注于Web端LLM到标准API的协议转换
- **生产就绪**：内置限流、认证、健康检查、负载均衡

**后续迭代计划：**
- [ ] 支持更多LLM Provider（ChatGPT Web、Gemini Web等）
- [ ] Web管理控制台
- [ ] Docker一键部署
- [ ] 请求日志与审计
- [ ] Prometheus指标导出

### 📦 打包与部署

```bash
# 直接运行（推荐）
python -m webbridge_llm serve

# 使用nohup后台运行
nohup python -m webbridge_llm serve > webbridge.log 2>&1 &

# 使用systemd（Linux）
# 创建 /etc/systemd/system/webbridge.service
```

### 🤝 贡献指南

欢迎提交Issue和Pull Request！请遵循以下规范：

1. Fork本仓库
2. 创建特性分支 (`git checkout -b feature/amazing-feature`)
3. 提交更改 (`git commit -m 'feat: 添加某个特性'`)
4. 推送到分支 (`git push origin feature/amazing-feature`)
5. 创建Pull Request

### 📄 开源协议

本项目基于 [MIT License](LICENSE) 开源。

---

## 繁體中文

### 🎉 專案介紹

**WebBridge-LLM** 是一款輕量級的LLM Web端API橋接引擎，靈感來自近期GitHub上爆火的DS2API專案。它的核心使命是：**將Web端LLM（如DeepSeek）的免費對話能力，轉換為標準OpenAI相容API格式**，讓開發者無需修改客戶端程式碼，即可在Claude Code、Codex CLI、Cursor、LangChain等工具中直接使用Web端LLM。

**🚀 自研差異化亮點：**
- **零外部依賴**：純Python標準函式庫實現，無需安裝任何第三方套件
- **多帳號池管理**：內建智慧負載均衡（輪詢/隨機/最少連線/加權），支援多帳號輪詢與自動故障轉移
- **完整OpenAI相容**：100%相容 `/v1/chat/completions`、`/v1/models` 等標準端點，支援串流回應
- **內建限流與認證**：令牌桶限流器 + Bearer Token認證，開箱即用的安全防護
- **執行時帳號管理**：透過API動態新增/移除帳號，無需重啟服務
- **健康檢查機制**：自動偵測帳號健康狀態，故障帳號自動摘除與恢復

### ✨ 核心特性

| 特性 | 描述 |
|------|------|
| 🔌 **OpenAI相容API** | 完整實作 `/v1/chat/completions` 和 `/v1/models` 端點 |
| 🔄 **串流回應** | 原生SSE串流輸出，即時回傳生成內容 |
| 🏊 **多帳號池** | 支援多Session帳號輪詢，自動負載均衡 |
| ⚖️ **智慧排程** | 輪詢/隨機/最少連線/加權四種負載均衡策略 |
| 🛡️ **健康檢查** | 自動偵測帳號狀態，故障自動摘除與恢復 |
| 🚦 **限流保護** | 令牌桶演算法限流，支援全域和客戶端級別 |
| 🔑 **API認證** | Bearer Token認證，保護API安全 |
| 📊 **即時監控** | 內建 `/v1/stats` 和 `/v1/health` 端點 |
| ⚙️ **YAML/JSON設定** | 靈活的設定檔支援，環境變數覆蓋 |
| 📦 **零依賴** | 純Python標準函式庫，無需安裝任何第三方套件 |

### 🚀 快速開始

#### 環境需求

- **Python 3.8+**（無需安裝任何第三方依賴）

#### 安裝

```bash
# 克隆倉庫
git clone https://github.com/gitstq/WebBridge-LLM.git
cd WebBridge-LLM
```

#### 初始化設定

```bash
# 產生預設設定檔
python -m webbridge_llm config init
```

編輯 `webbridge.json`，新增你的DeepSeek Session ID：

```json
{
  "providers": {
    "deepseek": {
      "accounts": [
        {"session_id": "你的DeepSeek Session ID"}
      ]
    }
  }
}
```

#### 啟動服務

```bash
# 啟動API伺服器（預設連接埠9090）
python -m webbridge_llm serve

# 指定連接埠啟動
python -m webbridge_llm serve --port 8080

# 啟用API認證
python -m webbridge_llm serve --api-key your-secret-key
```

#### 使用API

```bash
# 列出可用模型
curl http://localhost:9090/v1/models

# 發送聊天請求
curl http://localhost:9090/v1/chat/completions \
  -H "Content-Type: application/json" \
  -d '{
    "model": "deepseek-chat",
    "messages": [{"role": "user", "content": "你好"}],
    "stream": false
  }'
```

### 📖 詳細使用指南

#### CLI命令

```bash
# 查看版本
python -m webbridge_llm version

# 查看服務狀態
python -m webbridge_llm status

# 列出可用模型
python -m webbridge_llm models

# 帳號管理
python -m webbridge_llm account add <session_id>
python -m webbridge_llm account list
python -m webbridge_llm account remove <session_prefix>

# 設定管理
python -m webbridge_llm config init
python -m webbridge_llm config validate
```

### 💡 設計思路與迭代規劃

**設計理念：**
- **極簡主義**：零外部依賴，一個Python檔案即可執行
- **協議橋接**：專注於Web端LLM到標準API的協議轉換
- **生產就緒**：內建限流、認證、健康檢查、負載均衡

**後續迭代計畫：**
- [ ] 支援更多LLM Provider（ChatGPT Web、Gemini Web等）
- [ ] Web管理控制台
- [ ] Docker一鍵部署
- [ ] 請求日誌與稽核
- [ ] Prometheus指標匯出

### 🤝 貢獻指南

歡迎提交Issue和Pull Request！

### 📄 開源協議

本專案基於 [MIT License](LICENSE) 開源。

---

## English

### 🎉 Introduction

**WebBridge-LLM** is a lightweight LLM Web-to-API bridge engine. Inspired by the viral DS2API project on GitHub, its core mission is to **convert free web-based LLM chat capabilities (like DeepSeek) into standard OpenAI-compatible API format**, enabling developers to use web-based LLMs directly in Claude Code, Codex CLI, Cursor, LangChain, and other tools without modifying client code.

**🚀 Key Differentiators:**
- **Zero External Dependencies**: Built entirely with Python standard library — no pip install needed
- **Multi-Account Pool**: Smart load balancing (round-robin/random/least-connections/weighted) with automatic failover
- **Full OpenAI Compatibility**: 100% compatible with `/v1/chat/completions`, `/v1/models` and other standard endpoints
- **Built-in Rate Limiting & Auth**: Token bucket rate limiter + Bearer Token authentication out of the box
- **Runtime Account Management**: Dynamically add/remove accounts via API without restarting
- **Health Checking**: Automatic account health detection with auto-removal and recovery

### ✨ Core Features

| Feature | Description |
|---------|-------------|
| 🔌 **OpenAI-Compatible API** | Full implementation of `/v1/chat/completions` and `/v1/models` endpoints |
| 🔄 **Streaming Response** | Native SSE streaming output for real-time content delivery |
| 🏊 **Multi-Account Pool** | Multiple session account rotation with automatic load balancing |
| ⚖️ **Smart Scheduling** | Four load balancing strategies: round-robin, random, least-connections, weighted |
| 🛡️ **Health Checking** | Automatic account status detection with auto-removal and recovery |
| 🚦 **Rate Limiting** | Token bucket algorithm with global and per-client level control |
| 🔑 **API Authentication** | Bearer Token authentication for API security |
| 📊 **Real-time Monitoring** | Built-in `/v1/stats` and `/v1/health` endpoints |
| ⚙️ **YAML/JSON Config** | Flexible configuration file support with environment variable overrides |
| 📦 **Zero Dependencies** | Pure Python standard library, no third-party packages required |

### 🚀 Quick Start

#### Requirements

- **Python 3.8+** (no third-party dependencies needed)

#### Installation

```bash
# Clone the repository
git clone https://github.com/gitstq/WebBridge-LLM.git
cd WebBridge-LLM
```

#### Initialize Configuration

```bash
# Generate default configuration file
python -m webbridge_llm config init
```

Edit `webbridge.json` and add your DeepSeek Session ID:

```json
{
  "providers": {
    "deepseek": {
      "accounts": [
        {"session_id": "your-deepseek-session-id"}
      ]
    }
  }
}
```

#### Start the Server

```bash
# Start API server (default port 9090)
python -m webbridge_llm serve

# Start with custom port
python -m webbridge_llm serve --port 8080

# Enable API authentication
python -m webbridge_llm serve --api-key your-secret-key
```

#### Use the API

```bash
# List available models
curl http://localhost:9090/v1/models

# Send a chat request
curl http://localhost:9090/v1/chat/completions \
  -H "Content-Type: application/json" \
  -d '{
    "model": "deepseek-chat",
    "messages": [{"role": "user", "content": "Hello"}],
    "stream": false
  }'

# Streaming request
curl http://localhost:9090/v1/chat/completions \
  -H "Content-Type: application/json" \
  -d '{
    "model": "deepseek-chat",
    "messages": [{"role": "user", "content": "Hello"}],
    "stream": true
  }'
```

#### Use with Other Tools

```bash
# With Claude Code
export OPENAI_API_BASE=http://localhost:9090/v1
export OPENAI_API_KEY=any

# With Cursor
# Settings → Models → OpenAI API Key → Enter any value
# Settings → Models → OpenAI Base URL → http://localhost:9090/v1
```

### 📖 Detailed Usage Guide

#### CLI Commands

```bash
# Check version
python -m webbridge_llm version

# Check service status
python -m webbridge_llm status

# List available models
python -m webbridge_llm models

# Test connectivity
python -m webbridge_llm test

# Account management
python -m webbridge_llm account add <session_id>
python -m webbridge_llm account list
python -m webbridge_llm account remove <session_prefix>

# Configuration management
python -m webbridge_llm config init
python -m webbridge_llm config validate
python -m webbridge_llm config show
```

#### Runtime Account Management

```bash
# Add account via API
curl -X POST http://localhost:9090/v1/accounts/add \
  -H "Content-Type: application/json" \
  -d '{"session_id": "new-session-token"}'

# List all accounts
curl http://localhost:9090/v1/accounts

# Remove account
curl -X DELETE "http://localhost:9090/v1/accounts/prefix?provider=deepseek"
```

#### Configuration Reference

```yaml
server:
  host: "0.0.0.0"          # Listen address
  port: 9090                # Listen port
  api_key: ""               # API auth key (empty = disabled)
  cors_origins: ["*"]       # CORS allowed origins

providers:
  deepseek:
    enabled: true
    concurrency: 3          # Concurrent requests
    timeout: 120            # Request timeout (seconds)
    accounts:               # Account list
      - session_id: "your-session-id"
    retry:
      max_attempts: 3       # Max retry attempts
      backoff_factor: 1.5   # Backoff factor

load_balancer:
  strategy: "round-robin"  # Load balancing strategy

rate_limit:
  enabled: true
  requests_per_minute: 60  # Requests per minute
```

#### Environment Variables

| Variable | Description | Default |
|----------|-------------|---------|
| `WEBBRIDGE_HOST` | Listen address | `0.0.0.0` |
| `WEBBRIDGE_PORT` | Listen port | `9090` |
| `WEBBRIDGE_API_KEY` | API auth key | empty |
| `WEBBRIDGE_LOG_LEVEL` | Log level | `INFO` |
| `WEBBRIDGE_DEEPSEEK_ACCOUNTS` | DeepSeek accounts (semicolon separated) | empty |

### 💡 Design Philosophy & Roadmap

**Design Principles:**
- **Minimalism**: Zero external dependencies, runs with just Python
- **Protocol Bridging**: Focused on web-to-standard API protocol conversion
- **Production Ready**: Built-in rate limiting, auth, health checks, load balancing

**Roadmap:**
- [ ] Support more LLM providers (ChatGPT Web, Gemini Web, etc.)
- [ ] Web management console
- [ ] Docker one-click deployment
- [ ] Request logging & audit trail
- [ ] Prometheus metrics export

### 📦 Deployment

```bash
# Run directly (recommended)
python -m webbridge_llm serve

# Run in background with nohup
nohup python -m webbridge_llm serve > webbridge.log 2>&1 &

# Use systemd (Linux)
# Create /etc/systemd/system/webbridge.service
```

### 🤝 Contributing

Issues and Pull Requests are welcome! Please follow these guidelines:

1. Fork the repository
2. Create a feature branch (`git checkout -b feature/amazing-feature`)
3. Commit your changes (`git commit -m 'feat: add some feature'`)
4. Push to the branch (`git push origin feature/amazing-feature`)
5. Create a Pull Request

### 📄 License

This project is licensed under the [MIT License](LICENSE).

---

<p align="center">
  Built with ❤️ by <a href="https://github.com/gitstq">gitstq</a>
</p>
