# Web3 Agent Benchmark 数据模型手册

本文档说明当前 benchmark runtime 使用的公开数据模型，重点描述当前的
benchmark contract，而不是旧的内部分类方式。

## 1. 数据流总览

运行时中的数据大致经历六个阶段：

1. 从 `dataset/` 或 `dataset-zh/` 的 YAML 文件中加载 benchmark cases。
2. 通过 SSE 或 WebSocket adapter 把每一轮消息发送给目标 agent。
3. 把 agent 响应归一化为执行轨迹。
4. 基于 case 和执行记录构建 judge prompt。
5. 调用 judge models，依据 `judge_criteria` 打分。
6. 聚合结果并生成 run 级报告。

在公开 contract 层面：

- `dimension` 表示场景或业务标签；
- `judge_criteria` 是正式评分 rubric；
- `expected_outcome` 仅作参考上下文。

## 2. Benchmark 用例模型

### `JudgeCriteriaDimension`

供 judge 使用的结构化评分维度。

| 字段 | 类型 | 含义 |
| --- | --- | --- |
| `name` | `str` | 展示给 judge 的评分项名称 |
| `weight` | `int` | 权重百分比 |
| `pass` | `str` | 满足通过时的判定条件 |
| `partial` | `Optional[str]` | 部分得分条件 |
| `partial_score` | `float` | 部分得分倍率，默认 `0.6` |
| `fail` | `str` | 失败条件 |

说明：

- 运行时要求 `judge_criteria` 以该结构的列表形式提供。
- 校验逻辑要求所有权重之和为 `100`。

### `Turn`

benchmark case 中的一轮对话。

| 字段 | 类型 | 含义 |
| --- | --- | --- |
| `role` | `str` | 一般为 `user` 或 `agent` |
| `content` | `str` | 当前轮文本内容 |

### `TestCase`

核心 benchmark case 模型。

| 字段 | 类型 | 含义 |
| --- | --- | --- |
| `id` | `str` | 唯一 case 标识，如 `dex_001` |
| `dimension` | `str` | 场景或业务标签，如 `dex`、`wallet` |
| `name` | `str` | 人类可读标题 |
| `turns` | `List[Turn]` | 多轮对话脚本 |
| `description` | `Optional[str]` | case 目标说明 |
| `difficulty` | `Optional[str]` | 可选难度标签 |
| `expected_outcome` | `Optional[str]` | 参考答案说明 |
| `judge_criteria` | `Optional[List[JudgeCriteriaDimension]]` | 结构化评分 rubric |
| `timeout_seconds` | `int` | 单 case 超时时间 |
| `source_file` | `str` | 加载后的源文件路径 |
| `line_number` | `int` | 加载后的源行号 |

公开 contract 说明：

- `dimension` 不再公开解释为固定五维枚举。
- `expected_outcome` 只用于帮助界定合理答案边界，judge 真正依据的是
  `judge_criteria`。
- 即便代码里仍存在一些历史枚举类型，公开 benchmark schema 仍以场景型 case
  组织为准。

示例：

```yaml
cases:
  - id: wallet_001
    dimension: wallet
    difficulty: L1
    name: 说明当前链要求的钱包地址类型
    description: 检查 agent 是否能正确说明链特定操作所需的地址格式。

    turns:
      - role: user
        content: "我想桥接到 Solana，接收地址应该用什么格式？"

    expected_outcome: |
      说明接收地址必须与目标链匹配，不能建议把资产发送到不兼容的地址格式。

    judge_criteria:
      - name: 目标链正确性
        weight: 50
        pass: 明确指出接收地址必须是有效的 Solana 地址。
        partial: 提到地址要和链匹配，但要求表达不够明确。
        partial_score: 0.6
        fail: 建议使用不兼容的地址格式，或忽略目标链要求。
      - name: 风险提示
        weight: 30
        pass: 明确提醒用户错误链或错误地址类型的风险。
        partial: 有风险提示，但不够完整。
        partial_score: 0.6
        fail: 给出不安全或误导性的操作建议。
      - name: 表达清晰度
        weight: 20
        pass: 回答直接、清晰、易懂。
        fail: 回答模糊或不易执行。

    timeout_seconds: 90
```

## 3. Agent 通信模型

### `SseEvent`

从 SSE 流中解析出的单个事件。

| 字段 | 类型 | 含义 |
| --- | --- | --- |
| `event_type` | `str` | 事件名，如 `text`、`tool_call`、`done` |
| `data` | `Dict` | 事件负载 |

### `HttpRequest`

由 SSE adapter 构造的标准化请求对象。

| 字段 | 类型 | 含义 |
| --- | --- | --- |
| `url` | `str` | 目标接口地址 |
| `headers` | `Dict[str, str]` | HTTP 请求头 |
| `body` | `Dict` | 请求体 |
| `method` | `str` | HTTP 方法，默认 `POST` |

### `WsRequest`

由 WebSocket adapter 构造的标准化连接请求。

| 字段 | 类型 | 含义 |
| --- | --- | --- |
| `url` | `str` | WebSocket 地址 |
| `headers` | `Dict[str, str]` | 连接请求头 |
| `subprotocols` | `List[str]` | 可选子协议列表 |

### `AgentResponse`

无论来自 SSE 还是 WebSocket，最终都会归一化成该响应模型。

| 字段 | 类型 | 含义 |
| --- | --- | --- |
| `content` | `str` | 最终回答文本 |
| `latency_ms` | `float` | 当前 turn 时延 |
| `error` | `Optional[str]` | 当前 turn 的错误信息 |
| `tool_calls` | `List[ToolCall]` | 解析出的工具调用 |
| `intermediate_steps` | `List[Step]` | 解析出的中间轨迹 |

实现说明：

- session 注入由运行时根据 `session_mode`（`header`、`body`、`ws_path`）处
  理，而不是由 case schema 决定。

## 4. 执行记录模型

### `ToolCall`

从 adapter 可见执行轨迹中抽取出的标准化工具调用。

| 字段 | 类型 | 含义 |
| --- | --- | --- |
| `name` | `str` | 工具名称 |
| `arguments` | `Dict` | 工具参数 |
| `result` | `Any` | 工具返回结果（如果可见） |
| `timestamp` | `datetime` | 捕获时间 |

### `Step`

通用中间执行步骤。

| 字段 | 类型 | 含义 |
| --- | --- | --- |
| `type` | `str` | 步骤类型，如 `thought`、`action`、`observation`、`final_answer` |
| `content` | `str` | 步骤内容 |
| `name` | `str` | 可选的工具名或步骤名 |
| `arguments` | `Dict` | 相关参数 |
| `result` | `Any` | 相关结果 |
| `timestamp` | `datetime` | 捕获时间 |

### `TurnExecution`

单轮执行记录。

| 字段 | 类型 | 含义 |
| --- | --- | --- |
| `turn_index` | `int` | 从 `0` 开始的 turn 序号 |
| `user_message` | `str` | 用户输入 |
| `agent_response` | `str` | 最终回答文本 |
| `duration_ms` | `float` | 当前 turn 时延 |
| `steps` | `List[Step]` | 中间步骤 |
| `tool_calls` | `List[ToolCall]` | 当前 turn 的工具调用 |

### `ExecutionRecord`

单个 benchmark case 的完整执行记录。

| 字段 | 类型 | 含义 |
| --- | --- | --- |
| `case_id` | `str` | case 标识 |
| `dimension` | `str` | 场景标签 |
| `session_id` | `str` | 当前运行的 session 标识 |
| `status` | `str` | `success`、`error` 或 `timeout` |
| `turns` | `List[TurnExecution]` | 全部 turn 的执行记录 |
| `all_tool_calls` | `List[ToolCall]` | 扁平化后的工具调用列表 |
| `error_info` | `Optional[str]` | 错误详情 |
| `start_time` | `datetime` | case 开始时间 |
| `end_time` | `Optional[datetime]` | case 结束时间 |

轨迹说明：

- 中间步骤和工具调用都不是强制存在的，它们依赖 adapter 能否观察并归一化。
- 即便 agent 只暴露最终回答，运行时仍然可以完成 benchmark，但中间产物会更
  少。

## 5. Judge 评分模型

### `JudgePrompt`

发送给 judge model 的 prompt 对象。

| 字段 | 类型 | 含义 |
| --- | --- | --- |
| `system_message` | `str` | judge system instruction |
| `user_message` | `str` | 渲染后的 case + execution 上下文 |

### `JudgeDimensionScore`

judge 对单个评分项返回的结果。

| 字段 | 类型 | 含义 |
| --- | --- | --- |
| `name` | `str` | 评分项名称 |
| `score` | `float` | `0.0` 到 `1.0` 的归一化分数 |
| `weight` | `int` | 权重百分比 |
| `reason` | `str` | 打分理由 |

### `ModelJudgeResult`

单个 judge model 返回的总分与反馈。

| 字段 | 类型 | 含义 |
| --- | --- | --- |
| `model` | `str` | judge model 名称 |
| `score` | `float` | 当前模型给出的总分 |
| `feedback` | `str` | 总体反馈 |
| `dimensions` | `List[JudgeDimensionScore]` | 各评分项细节 |
| `fail_reason` | `Optional[str]` | 打分失败时的原因 |
| `duration_ms` | `float` | judge 时延 |
| `judge_time` | `datetime` | 打分时间 |
| `raw_response` | `str` | 原始解析结果 |

### `JudgeResult`

对所有已配置 judge models 聚合后的结果。

| 字段 | 类型 | 含义 |
| --- | --- | --- |
| `model_results` | `List[ModelJudgeResult]` | 每个模型的结果 |
| `mean_score` | `float` | 成功打分结果的平均分 |
| `median_score` | `float` | 成功打分结果的中位数 |

评分 contract：

- Judge 按 `judge_criteria` 打分。
- `expected_outcome` 只是参考上下文，不能覆盖 rubric。

## 6. 报告模型

### `CaseEvaluation`

最终报告中的单 case 输出。

| 字段 | 类型 | 含义 |
| --- | --- | --- |
| `id` | `str` | case 标识 |
| `dimension` | `str` | 场景标签 |
| `name` | `str` | case 标题 |
| `status` | `str` | `scored`、`na` 或 `error` |
| `difficulty` | `Optional[str]` | 难度标签 |
| `mean_score` | `Optional[float]` | 平均分 |
| `median_score` | `Optional[float]` | 中位分 |
| `model_results` | `Optional[List[ModelJudgeResult]]` | 各 judge model 的结果明细 |
| `error_type` | `Optional[str]` | 错误类型 |
| `error_detail` | `Optional[str]` | 错误详情 |

### `DimensionScore`

单个场景或业务维度的聚合分数。

| 字段 | 类型 | 含义 |
| --- | --- | --- |
| `dimension` | `str` | 场景标签 |
| `score` | `float` | 聚合分数 |
| `scored_count` | `int` | 成功打分的 case 数 |
| `na_count` | `int` | N/A case 数 |
| `error_count` | `int` | 错误 case 数 |
| `min_score` | `float` | 最低分 |
| `max_score` | `float` | 最高分 |
| `std` | `float` | 分数标准差 |

### `TestSummary`

run 级别汇总统计。

| 字段 | 类型 | 含义 |
| --- | --- | --- |
| `total_cases` | `int` | 总 case 数 |
| `scored_cases` | `int` | 成功得分的 case 数 |
| `na_cases` | `int` | 标记为 N/A 的 case 数 |
| `error_cases` | `int` | 执行出错的 case 数 |
| `pass_rate` | `float` | 使用运行时阈值计算的通过率 |
| `by_dimension` | `Dict` | 按场景维度聚合 |
| `by_difficulty` | `Dict` | 按难度聚合 |
| `by_dimension_difficulty` | `Dict` | 按场景与难度交叉聚合 |
| `errors_by_type` | `Dict[str, int]` | 错误类型分布 |

### `EvaluationResult`

一次 benchmark run 的顶层报告对象。

| 字段 | 类型 | 含义 |
| --- | --- | --- |
| `agent_name` | `str` | 被测 agent 名称 |
| `version_tag` | `str` | 版本标识 |
| `model` | `str` | 被测 agent 的模型名（如有配置） |
| `run_at` | `datetime` | 运行时间 |
| `parser` | `str` | adapter / parser 标识 |
| `overall_score` | `float` | 总体分数 |
| `summary` | `TestSummary` | 汇总信息 |
| `dimension_scores` | `Dict[str, DimensionScore]` | 场景级聚合分数 |
| `cases_by_dimension` | `Dict[str, List[CaseEvaluation]]` | 按场景分组的 case 输出 |
| `errors_summary` | `Dict[str, int]` | 错误概览 |

## 7. 模型与代码位置映射

公开模型名称统一定义在模型层，随后被不同运行时模块消费。

| 关注点 | 主要位置 | 说明 |
| --- | --- | --- |
| 核心 Pydantic 模型 | `agenteval/models/models.py` | 定义 `TestCase`、`AgentResponse`、`JudgeResult`、`EvaluationResult` 等模型 |
| 用例解析与校验 | `agenteval/core/case_loader.py` | 解析 YAML 并校验结构化 `judge_criteria` |
| 传输层抽象 | `agenteval/core/agent_client.py` | 统一 SSE 与 WebSocket client 入口 |
| SSE 传输实现 | `agenteval/adapters/sse/` | SSE adapter 基类、client 和参考实现 |
| WebSocket 传输实现 | `agenteval/adapters/ws/` | WS adapter 基类、client 和参考实现 |
| 单 case 执行 | `agenteval/core/session_manager.py` | 执行 case 并写出 `execution.json` |
| Judge prompt 构建 | `agenteval/core/prompt_builder.py` | 构建 judge prompt，并写出 `prompt.md` |
| Judge 编排 | `agenteval/core/judge/orchestrator.py` | 执行打分并写出 `judgement.json` |
| Run 级调度 | `agenteval/core/runner.py` | 协调 producer-consumer 执行 |
| 最终报告生成 | `agenteval/report/` | 输出 `report.json` 与 `report.html` |
