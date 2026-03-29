[English](./README.md) | [简体中文](./readme_zh.md)

# Crypto Agent Benchmark

面向外部团队的 Web3 Agent Benchmark 数据集与自动化评测框架，用于在真实
web 场景下测试自己的 agent。

这个仓库主要提供三部分能力：

- 可直接使用的 Web3 benchmark 数据集；
- 可重复运行的 automated evaluation harness；
- 方便外部团队接入自己 agent 的 adapter 示例。

当前公开数据集以实际 Web3 产品场景为组织方式，而不是抽象能力分类。你可以
直接使用仓库里的 benchmark 数据，也可以先把自己的 agent 接进来，再跑同样
的自动化评测流程。

## What This Repo Provides

### 1. Benchmark datasets

当前公开 benchmark 资产分为两套并行目录：

- `dataset/`：主 English benchmark 题库
- `dataset-zh/`：与 `dataset/` 对齐的中文版题目

整体 benchmark 按真实场景组织：

- `cex`：中心化交易所操作与账户类流程
- `dex`：兑换与链上交易流程
- `wallet`：钱包余额与钱包驱动任务
- `market_analysis`：行情查询与市场分析任务
- `project_research`：项目与资产研究任务
- `onchain_investigation`：链上地址与交易调查任务

两套目录会尽量保持场景结构和题目内容一一对应，其中 `dataset/` 作为主基准
题库，`dataset-zh/` 作为它的中文镜像版本。

每个 case 都使用多轮 YAML 对话描述，重点测试 agent 是否能够完成真实用户任
务、正确处理限制条件，并用清晰方式表达结果。

### 2. Automated evaluation harness

运行时会把 benchmark case 发送给目标 agent，记录完整执行轨迹，并生成结构
化报告。

核心能力包括：

- 多轮执行与 session 保持；
- 面向不同 agent 协议的可配置 adapter；
- 执行记录，包括响应和 adapter 可捕获的中间轨迹；
- 基于 LLM judge 的可配置评分；
- JSON 与 HTML 报告输出。

### 3. Adapter examples for external agents

仓库当前内置了以下 adapter 示例：

- `gateai`
- `gate_dex`
- `gateclaw_ws`

这些实现的作用是帮助外部团队更快接入，不代表项目只能用于 Gate 产品。只要
你的 agent 能通过 **SSE** 或 **WebSocket** 暴露交互协议，就可以直接接入。
如果不能直接提供 SSE/WS，也可以在 adapter 层做一层轻量通用适配，把你自己
的内部接口映射到本框架的请求/响应模型中。

## Benchmark Coverage

当前 benchmark 主要覆盖 Web3 web-agent 的典型任务场景，例如：

- 账户与余额查询；
- swap 与执行类流程；
- 钱包查询；
- 行情与价格分析；
- 项目研究与信息整合；
- 链上调查与交易追踪。

这个 benchmark 的核心思路是 **scenario-first**：围绕真实用户要完成的任务
设计 case，而不是要求 agent 必须走某条固定工具路径或某一种硬编码执行策略。

## How Evaluation Works

整体执行流程很直接：

1. 从 YAML 加载 benchmark cases。
2. 将每个 case 按多轮对话逐轮发送给目标 agent。
3. 记录执行轨迹和最终回答。
4. 使用 judge models 根据 `judge_criteria` 打分。
5. 生成机器可读和人工可读的评测报告。

关于评分，需要在 README 中明确：

- `judge_criteria` 是评分依据；
- `expected_outcome` 只是帮助说明合理答案边界的参考信息；
- 只要结果达成、表达合理，agent 不需要依赖某条固定工具路径才算正确。

## Quick Start

### 环境要求

- Python 3.10+
- pip

### 安装

```bash
git clone <repository-url>
cd crypto-agent-benchmark
pip install -r requirements.txt
```

### 配置目标 Agent

复制配置模板：

```bash
cp eval_config.yaml.example eval_config.yaml
```

至少需要配置以下内容：

- `agent.url`
- `agent.parser`
- `agent.api_key`（如需要）
- `cases.base_dir`
- `judge.models`

如果你要直接使用当前公开 benchmark 数据集，建议将 `cases.base_dir` 指向
`./dataset`；如果你希望运行同一套题目的中文版，则使用 `./dataset-zh`。

示例：

```yaml
agent:
  url: "https://your-agent-api.com/v1/chat"
  parser: "gateai"
  api_key: "${YOUR_AGENT_API_KEY}"
  extra_headers:
    x-agent-mode: "react"
  session_mode: "body"
  session_field: "conversation_id"
  timeout: 120

cases:
  base_dir: "./dataset"
  dimensions:
    - dex
    - wallet

judge:
  models:
    - name: "claude-primary"
      provider: "anthropic"
      base_url: "https://api.anthropic.com/v1"
      api_key: "${ANTHROPIC_API_KEY}"
      model: "claude-sonnet-4-6"
      timeout: 60
```

### 运行 benchmark

```bash
# 使用默认配置运行
python main.py

# 使用自定义配置
python main.py --config /path/to/config.yaml

# 只跑部分场景
python main.py --dimensions dex wallet

# 覆盖数据目录
python main.py --cases-dir ./dataset

# 运行同一套题目的中文版
python main.py --cases-dir ./dataset-zh

# 控制并发数
python main.py --max-concurrent 5
```

## Bring Your Own Agent

你可以通过三种常见方式把自己的 agent 接到这个 harness 上：

### Option 1: 直接接入 SSE

如果你的 agent 已经暴露了 SSE 聊天接口，只需要实现或适配一个 SSE adapter，
把以下内容映射过来：

- benchmark 输入轮次 -> 你的请求格式
- 流式事件 -> 中间步骤与最终回答
- session 机制 -> 你的会话模型

### Option 2: 直接接入 WebSocket

如果你的 agent 通过 WebSocket 通信，也可以走 WS adapter 路径，映射相同概念：

- turn payload 构造；
- 响应事件解析；
- session 与 message 关联。

### Option 3: 做一层兼容 adapter

如果你的 agent 不能直接暴露 SSE 或 WebSocket，也可以在 adapter 层做一层轻
量兼容，把内部 API、RPC、队列或服务协议转换成这个 harness 所需的接口。

从实践上讲，这个 harness 只需要你稳定提供四件事：

- 发送用户输入；
- 保持 session 上下文；
- 返回最终答案；
- 如有可能，补充中间执行轨迹。

`agenteval/adapters/` 下的现有实现，可以作为这一步映射的参考示例。

## Case Format

Benchmark case 使用 YAML 定义，在 `cases` 列表下可以包含一个或多个 case。

推荐字段包括：

- `id`：唯一 case 标识
- `dimension`：场景组名称
- `difficulty`：可选难度标记，例如 `L1`、`L2`、`L3`
- `name`：可读标题
- `description`：该 case 想测试什么
- `turns`：多轮对话输入
- `expected_outcome`：参考答案说明
- `judge_criteria`：judge 使用的评分 rubric
- `timeout_seconds`：可选单 case 超时

示例：

```yaml
cases:
  - id: dex_001
    dimension: dex
    difficulty: L1
    name: 支持链与代币查询
    description: 查询支持的链以及 Ethereum 上可兑换的主流资产。

    turns:
      - role: user
        content: "你支持哪些链？ETH 链上能换哪些代币？"

    expected_outcome: |
      返回支持链列表和代表性的 Ethereum 可兑换代币。
      如果上游数据暂时不可用，应明确说明，而不是编造结果。

    judge_criteria:
      - name: 查询范围覆盖
        weight: 30
        pass: 同时回答支持链与 Ethereum 代币可兑换范围。
        partial: 一部分回答清楚，另一部分不完整。
        partial_score: 0.6
        fail: 只回答一半，或把请求误判为交易。
      - name: 结果有效性
        weight: 50
        pass: 返回真实且可用的链和代币信息。
        partial: 返回相关但不完整的信息。
        partial_score: 0.6
        fail: 没有有效结果，或编造数据。
      - name: 表达与失败处理
        weight: 20
        pass: 结构清晰，失败说明诚实准确。
        fail: 表达混乱，或错误声称成功。

    timeout_seconds: 90
```

难度与场景组是正交的，同一个场景里既可以有简单任务，也可以有复杂任务。

## Reports and Outputs

每次运行的结果会写到 `results/{timestamp}/`。

核心输出包括：

- `report.html`：主要给人看的可视化报告
- `report.json`：机器可读的汇总与 case 级结果
- `execution.json`：开启时保存单 case 执行轨迹
- `prompt.md`：开启时保存 judge prompt
- `judgement.json`：开启时保存原始 judge 输出

对于大多数团队来说，`report.html` 是主要查看入口，用来检查不同场景、不同
case 和不同失败类型上的表现。

## License and Usage Policy

- 仓库中的代码（除非另有说明）适用根目录的
  [Apache License 2.0](./LICENSE)。
- `dataset/` 与 `dataset-zh/` 中的 Benchmark 资产适用
  **CC BY-NC 4.0 with Additional Restrictions**。具体以各目录下本地
  `LICENSE` 文件为准。
- 这些 Benchmark 资产可用于非商业研究、学术评测、内部复现实验和个人研究，
  但必须保留署名与来源说明。
- 这些 Benchmark 资产不得用于商业用途，不得用于训练或微调商业 AI 模型，也
  不得用于构建、增强或运营竞品 benchmark、leaderboard 或 evaluation
  service。
- 后续若新增目录名称包含 `data`、`dataset`、`prompt`、`prompts`、`task`、
  `tasks` 或 `benchmark_cases`，且其内容属于评测样本、任务定义、提示词、策
  略描述或标注资产，则默认按受限 Benchmark 资产处理，除非该目录另有更具体
  的本地许可证说明。
- 如需商业授权、企业合作或平台级接入，请联系项目维护者以及 Gate 平台。

## Contributing

欢迎为 benchmark case、adapter 和 runtime 能力贡献改进。

建议流程：

1. Fork 仓库。
2. 创建功能分支。
3. 完成修改。
4. 提交一个说明清晰的 Pull Request，说明 benchmark 或接入改动内容。

## 联系方式

如有问题或建议，欢迎提交 Issue 或联系维护者。
