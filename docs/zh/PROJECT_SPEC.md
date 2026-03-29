# Web3 Agent Benchmark 项目规格说明

本文档描述当前仓库作为 Web3 benchmark 数据集与自动化评测运行时的公开形态，
面向 benchmark 使用者、adapter 接入方和维护者。

## 1. 项目概述

这个仓库同时提供三类能力：

- 面向 Web3 agent 评测的公开 benchmark 资产；
- 执行 case、采集轨迹并调用 judge models 打分的自动化运行时；
- 用于外部 agent 接入的 adapter 示例。

benchmark 资产按真实 Web3 场景组织，而不是按固定五维分类公开呈现。主
English benchmark 题库位于 `dataset/`，`dataset-zh/` 是与它对齐的中文版镜
像题库。

## 2. 仓库提供的能力

### Benchmark 资产

- 位于 `dataset/` 与 `dataset-zh/` 下、按场景分组的 YAML benchmark cases
- 可覆盖规划、工具使用和回答质量的多轮对话任务
- 通过 `judge_criteria` 定义结构化评分 rubric

### 自动化评测运行时

- 用例加载与校验
- 基于 worker 的并发执行
- 面向目标 agent 的 session-aware 通信
- Judge 打分与最终报告生成

### Adapter 示例

- 面向真实 agent 产品与协议的内置参考实现
- 同时覆盖 SSE 与 WebSocket 两类传输方式
- 支持外部团队为自己的 agent 增加一层轻量兼容 adapter

## 3. Benchmark 资产与覆盖场景

当前公开 benchmark 资产通过两套对齐的目录提供：

- `dataset/`：主 English benchmark 题库
- `dataset-zh/`：与 `dataset/` 对齐的中文镜像题库

每个场景目录下都包含 YAML 文件，文件内通过 `cases` 列表定义一个或多个用
例。`dimension` 字段在公开 contract 中表示场景或业务标签，而不是固定五维
分类。

当前公开场景包括：

- `cex`
- `dex`
- `wallet`
- `market_analysis`
- `project_research`
- `onchain_investigation`

随着 benchmark 集合持续扩展，`dataset/` 与 `dataset-zh/` 应尽量保持 case
级别的一一对应。

## 4. 评测工作流

当前运行时采用 rubric-first，而不是 tool-path-first 的评测方式。

1. 从 `dataset/` 或 `dataset-zh/` 加载 benchmark cases。
2. 校验 case 结构、难度和 `judge_criteria`。
3. 通过配置好的 adapter 把每一轮用户输入发送给目标 agent。
4. 记录最终回答以及 adapter 可见的中间轨迹。
5. 根据执行记录和 case 元数据构建 judge prompt。
6. 调用一个或多个 judge models，基于 `judge_criteria` 打分。
7. 聚合结果并输出 HTML / JSON 报告。

公开评分 contract 的两条核心规则：

- `judge_criteria` 是评分依据。
- `expected_outcome` 只作为参考上下文，用于帮助界定合理答案边界，而不是打
  分依据本身。

## 5. 运行时架构

运行时把 benchmark 资产、传输协议和评分流程拆开设计，这样外部 agent 可
以在不修改 case 格式的前提下接入。

### 核心执行链路

`CaseLoader` 从文件系统流式加载 YAML，用 `Runner` 分发给 worker 池，由
`SessionManager` 按 turn 执行，再进入 judge 流程，最后由报告层产出结果。

### 主要运行时组件

- `CaseLoader`：解析 YAML、校验 schema，并以流式方式加载用例
- `Runner`：协调 producer-consumer 执行流程并聚合 run 级结果
- `SessionManager`：负责单个 case 的 session 生命周期、turn 执行以及
  `execution.json`
- `AgentClient`：为 SSE 与 WebSocket adapter 提供统一通信入口
- `PromptBuilder`：生成 judge prompt，并在启用时写出 `prompt.md`
- `Judge`：调用一个或多个 judge models，并写出 `judgement.json`
- 报告生成器：输出 `report.json` 与 `report.html`

### 传输协议层

当前运行时支持流式协议和 adapter 兼容层两类接入方式：

- 通过 SSE client 栈接入 SSE adapter
- 通过 WS client 栈接入 WebSocket adapter
- 通过薄兼容 adapter 把其他内部协议映射到统一运行时 contract

## 6. Agent 接入路径

外部团队通常可以通过三种方式接入自己的 agent。

### 6.1 直接接入 SSE

如果目标 agent 已经暴露 HTTP 流式接口，就实现一个 SSE adapter 来负责请求
构造、事件解析和最终响应归一化。

### 6.2 直接接入 WebSocket

如果目标 agent 使用 WebSocket 通信，就实现 WS adapter，负责构建连接请求、
组织客户端消息，并把接收到的事件转换成统一响应模型。

### 6.3 薄兼容 adapter

如果目标 agent 本身不直接暴露 SSE 或 WebSocket，也可以增加一层薄 adapter，
把内部的 queue、RPC、HTTP 或其他服务协议映射到 benchmark harness 的统一
接口。

无论走哪条接入路径，运行时最终需要的都是同一组核心能力：

- 发送用户 turn；
- 在多轮对话中保持 session；
- 捕获最终回答；
- 在可能时捕获中间步骤和工具调用轨迹。

当前参考实现包括：

- `gateai`
- `gate_dex`
- `gateclaw_ws`

`parser` 字段既可以使用内置 adapter 别名，也可以使用运行时可导入的自定义
类路径。

## 7. 配置与运行入口

### 配置入口

主配置模板为 `eval_config.yaml.example`，有效配置分为四部分：

- `agent`：目标 agent URL、parser、API key、session 设置、timeout，以及
  `extra_headers`、`extra_body` 这类 adapter 相关请求参数
- `cases`：benchmark 根目录和可选的场景过滤
- `judge`：judge model 列表与 provider 配置
- `execution`：并发度和中间产物保存开关

adapter 接入方通常最关心的字段包括：

- `parser`
- `url`
- `session_mode`
- `session_field`
- `extra_headers`
- `extra_body`
- `timeout`

### 运行入口

CLI 入口为 `main.py`。

常见运行命令：

```bash
python main.py
python main.py --config eval_config.yaml
python main.py --dimensions dex wallet
python main.py --cases-dir ./dataset
python main.py --cases-dir ./dataset-zh
python main.py --max-concurrent 5
```

对公开 benchmark 进行运行时：

- `./dataset` 用于主 English benchmark 题库；
- `./dataset-zh` 用于对应的中文镜像题库。

## 8. 报告输出

每次运行都会在 `results/{timestamp}/` 下创建一个结果目录。

run 级产物：

- `report.html`：主要的人类可读报告
- `report.json`：机器可读的汇总与 case 结果

如果启用了中间产物保存，还会在
`results/{timestamp}/{dimension}/{case_id}/` 下写出：

- `execution.json`
- `prompt.md`
- `judgement.json`

维度聚合统计按场景或业务维度进行，而不是按旧的固定五维公开分类进行。

## 9. 当前约束

- 当前公开 benchmark contract 采用场景型组织。即便代码内部还存在一些历史概
  念，也不应把它们当成对外公开 taxonomy。
- 轨迹丰富度依赖 adapter 的可观测性。只返回最终答案的 agent 仍可评测，但
  中间产物会更少。
- Judge 结果质量依赖 case rubric 质量以及 judge model 配置。
- `dataset/` 作为主 English benchmark 题库，`dataset-zh/` 需要长期与之保
  持对齐。
