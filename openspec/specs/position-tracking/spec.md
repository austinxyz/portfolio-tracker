# position-tracking Specification

## Purpose

持仓的读取与止损止盈计划的维护。读取侧在总市值之外给出裸的单价与其新鲜度
（`price` / `price_as_of` / `price_age_days`），因为设止损时要知道的是「现在一股多少钱」，
不是总额；写入侧让 `Lot` 上早已存在却零引用的 `stop` / `target1` / `target2`
第一次有入口可设。写操作经 MCP 在 Claude 会话里完成，控制台只读 ——
与 `account-management`、`price-snapshots` 同一模式。

2026-08-18 起，这条能力还管着 **`avg_cost` 的来历**。那一列曾经只是一个数字：
从 `positions.md` 抄来的孤值、对着券商屏幕核过的值、以及流水算出来的加权平均，
在库里长得一模一样。三条 CHECK 让「来历不明」不再是可表示状态，
`avg_cost_source` / `avg_cost_as_of` 与值同生同死 ——
于是「谁可以写这一列」由数据库回答，而不是靠人记得。

2026-10-25 起，它还管着**每条水位是真挂在券商那里，还是只是计划**。
三个数字列装不下这个区别，而两者在价格碰到时的含义是**相反的**：挂着的，
你已经自动出场了，页面那句「跌破 stop」是事后通知；计划的，要你自己动手，
同一句话是待办。状态是**三态**（`live` / `planned` / `unknown`）而不是布尔 ——
`migrate_from_markdown` 写入的水位没有任何挂单信息，把它记成「计划」
是在断言一件没人说过的事。状态**按水位各自携带**，因为一张 OCO 单
挂的是止损与 target2，而 target1 只是计划。

## Requirements

### Requirement: 列出持仓默认只含 active〔既有〕

`GET /api/positions`（`operation_id="get_positions"`）SHALL 在未指定 `status` 时只返回 `status = active` 的持仓。
`status=all` SHALL 返回全部；其他显式值 SHALL 按该值精确过滤。
`account` 参数 SHALL 按账户名过滤。
该端点 SHALL 依赖 `app.auth.get_current_user_id`；`Authorization` 头缺失或 JWT
无效时 SHALL 返回 401。

#### Scenario: 默认排除已平仓

- **WHEN** 某用户有一个 active lot 与一个 closed lot，不带 `status` 调用
- **THEN** 只返回 active 的那个

#### Scenario: status=all 返回全部

- **WHEN** 同上数据，带 `?status=all`
- **THEN** 两个都返回

#### Scenario: 缺失或无效 token

- **WHEN** 不带 `Authorization` 头，或带签名错误的 token
- **THEN** 响应状态为 401

### Requirement: 单个持仓的多账户歧义〔既有〕

`GET /api/positions/{ticker}`（`operation_id="get_position"`）SHALL 在跨账户歧义时返回 400。
即：未指定 `account` 且该 ticker 在多个账户各有匹配 lot 时返回 400，
`detail` 中 SHALL 列出涉及的账户名。指定 `account` 后 SHALL 精确返回那一个。
找不到匹配的 lot 时 SHALL 返回 404。
该端点 SHALL 依赖 `app.auth.get_current_user_id`；
`Authorization` 头缺失或 JWT 无效时 SHALL 返回 401。

#### Scenario: 跨账户持有同一 ticker 且未指定账户

- **WHEN** `KWEB` 在 Chase 与 Fidelity 各有一个 active lot，不带 `account` 查询
- **THEN** 响应状态为 400，`detail` 中同时出现 `Chase` 与 `Fidelity`

#### Scenario: 指定账户后消除歧义

- **WHEN** 同上数据，带 `?account=Fidelity`
- **THEN** 返回 Fidelity 的那个持仓

#### Scenario: 不存在的 ticker

- **WHEN** 查询一个用户没有持有的 ticker
- **THEN** 响应状态为 404

### Requirement: 持仓暴露止损止盈与当前单价〔新增〕

`PositionOut` SHALL 包含 `stop` / `target1` / `target2`（均可为 `null`）、
各自的挂单状态、`order_as_of`，与 `price`（当前单价，可为 `null`）。
这些字段 SHALL 同时出现在 `GET /api/positions` 与
`GET /api/positions/{ticker}` 的响应中。

`price` SHALL 取自 `app.pricing.get_price` 返回行的 `price` 字段。
SHALL NOT 用 `market_value / current_shares` 计算 —— closed lot 的
`current_shares` 为 `0`，那样会除零。

#### Scenario: 有价时返回单价

- **WHEN** 某持仓 10 股，库中该 ticker 最新价为 `150.0`，查询持仓
- **THEN** `price` 为 `150.0`，`market_value` 为 `1500.0`

#### Scenario: 无价时单价为 null

- **WHEN** 某 ticker 在价格表中一行都没有
- **THEN** `price` 为 `null`（与 `market_value` 一致）

#### Scenario: 零股持仓不因计算单价而出错

- **WHEN** 某 closed lot 的 `current_shares` 为 `0` 且该 ticker 有价，
  以 `?status=all` 查询
- **THEN** 正常返回，`price` 为该 ticker 的价格，不抛 `ZeroDivisionError`

#### Scenario: 未设置的目标位为 null

- **WHEN** 某持仓从未设置过 `stop` / `target1` / `target2`
- **THEN** 三者均为 `null`

#### Scenario: 挂单状态与日期一并返回

- **WHEN** 某持仓的 `stop` 标着 `live`、`target1` 标着 `planned`，
  `order_as_of` 为某一天
- **THEN** 响应中这三条状态与那个日期都在，且与各自的水位对得上

### Requirement: 设置止损止盈目标〔新增〕

系统 SHALL 提供 `PATCH /api/positions/{ticker}`
（`operation_id="set_position_targets"`），接受
`{stop?, target1?, target2?, 各自的挂单状态?, order_as_of?, account?}`，
更新对应 lot 并返回更新后的完整 `PositionOut`（与 `GET /api/positions/{ticker}`
同一形状）。

该端点 SHALL 依赖 `app.auth.get_current_user_id`；`Authorization` 头缺失或 JWT
无效时 SHALL 返回 401，且 SHALL NOT 修改任何数据。

lot 定位 SHALL 沿用 `get_position` 的规则：`account` 可选；同一 ticker 在多个
账户各有 active lot 且未指定 `account` 时 SHALL 返回 400 并列出账户名。
SHALL 只作用于 `status = active` 的 lot；没有 active lot 时 SHALL 返回 404。

#### Scenario: 设置止损

- **WHEN** 携带有效 token PATCH `{"stop": 95.0}`
- **THEN** 响应状态为 200，返回的 `PositionOut` 中 `stop` 为 `95.0`
- **AND** 再次 `GET` 该持仓，`stop` 仍为 `95.0`

#### Scenario: 缺失或无效 token

- **WHEN** 不带 `Authorization` 头，或带签名错误的 token，PATCH `{"stop": 95.0}`
- **THEN** 响应状态为 401
- **AND** 该 lot 的 `stop` 保持原值

#### Scenario: 跨账户歧义

- **WHEN** `KWEB` 在两个账户各有 active lot，不带 `account` 执行 PATCH
- **THEN** 响应状态为 400，`detail` 中列出两个账户名
- **AND** 两个 lot 的目标位都未被修改

#### Scenario: 只有 closed lot

- **WHEN** 某 ticker 只存在于 closed lot，对它执行 PATCH
- **THEN** 响应状态为 404，不修改任何数据

#### Scenario: 水位与它的状态可以一次设定

- **WHEN** PATCH `{"stop": 23.0, "stop 的状态": "live", "order_as_of": "2026-10-17"}`
- **THEN** 响应状态为 200，三者都按传入落库

#### Scenario: 只给水位不给状态时，状态为「不知道」

- **WHEN** PATCH `{"stop": 95.0}`，不带任何挂单状态
- **THEN** 响应状态为 200，`stop` 为 `95.0`，该水位的状态为 `unknown`
- **AND** SHALL NOT 为 `planned` —— 调用方说了水位、对委托只字未提，
  记成「计划」是替它没说的事做主张

#### Scenario: 改动一条已标「挂着」的水位而不给状态，状态退回「不知道」

- **WHEN** 某持仓 `stop` 为 `90.0` 且状态为 `live`，PATCH `{"stop": 95.0}`
- **THEN** 该水位的状态变为 `unknown`
- **AND** SHALL NOT 保持 `live`

**券商那里挂着的是 90。** 账本里把数字改成 95 不会让券商那张单子跟着动，
所以「95 是挂着的」是一句假话 —— 而页面会把它当真，正是本变更要防的那类。
「省略即不改」管的是调用方**没提到**的字段；这里它提到了这条水位，
而状态是这条水位的属性，不是一个独立字段。

#### Scenario: 水位取值未变时状态保持

- **WHEN** 某持仓 `stop` 为 `90.0` 且状态为 `live`，PATCH `{"stop": 90.0}`
- **THEN** 状态仍为 `live` —— 重述同一个数并未使那张单子失效

#### Scenario: 清空水位时它的状态一并清空

- **WHEN** 某持仓的 `stop` 有值且状态为 `live`，PATCH `{"stop": null}`
- **THEN** `stop` 与它的状态都变为 `null`，配对关系仍然成立

### Requirement: 部分更新——省略即不改，显式 null 即清空〔新增〕

请求体中**未出现**的字段 SHALL 保持原值。请求体中**出现且值为 `null`** 的字段
SHALL 被清空为 `NULL`。系统 SHALL 依据「字段是否出现在请求体中」而非「字段值
是否为 `null`」来判断是否修改。

理由：`0` 与「未设置」在本项目中是有意义地不同的
（`scripts/migrate_from_markdown.py:45-56` 已确立此立场 —— 0.0 的止损会被读成
「在 $0 止损」这个真实设定），因此 `null` 已被占用为「未设置」的合法目标值，
不能再兼任「不修改」的信号。

#### Scenario: 只改一个字段，其余保持

- **WHEN** 某持仓已有 `stop=90`、`target1=120`、`target2=150`，
  PATCH `{"stop": 95}`
- **THEN** `stop` 变为 `95`，`target1` 仍为 `120`，`target2` 仍为 `150`

#### Scenario: 显式 null 清空该字段

- **WHEN** 同上数据，PATCH `{"stop": null}`
- **THEN** `stop` 变为 `null`，`target1` 仍为 `120`，`target2` 仍为 `150`

#### Scenario: 0 是合法值，与未设置可区分

- **WHEN** PATCH `{"stop": 0}`
- **THEN** `stop` 落库为 `0`，**不是** `null`
- **AND** 再次 `GET` 时 `stop` 为 `0`

#### Scenario: 空请求体不改变任何字段

- **WHEN** 某持仓已有三个目标位，PATCH `{}`
- **THEN** 响应状态为 200，三个字段均保持原值

### Requirement: 未知字段必须被拒绝而非忽略〔新增〕

请求体中出现**未知字段名**时，系统 SHALL 拒绝整个请求并 SHALL NOT 修改任何数据。
系统 SHALL NOT 静默忽略未知字段。

理由：Pydantic 默认 `extra="ignore"`，而处理函数只读取它认识的三个字段 ——
两者叠加使得拼错的字段名（`stpo`）产生 **200 OK 且什么都没改**。这在 MCP 上是
最坏的失败形态：调用方模型读到「成功」，不会重试，用户以为止损已设好。
未知字段属于**请求结构错误**而非取值错误，因此返回 **422** 是恰当的 ——
「非法取值返回 400 而非 422」那条约束针对的是取值校验。

#### Scenario: 拼错的字段名被拒

- **WHEN** PATCH `{"stpo": 95.0}`（`stop` 的拼写错误）
- **THEN** 响应状态**不是 200**，且该 lot 的所有目标位保持原值

#### Scenario: 合法字段不能挽救畸形请求

- **WHEN** PATCH `{"stop": 95.0, "stpo": 90.0}`
- **THEN** 响应状态不是 200，且 `stop` **也未被写入**

#### Scenario: 经 MCP 的拼写错误呈现为工具错误

- **WHEN** 经 MCP `tools/call` 传 `{"ticker": "NVDA", "stpo": 42.0}`
- **THEN** 返回结果的 `isError` 为 `true`
- **AND** 该持仓的 `stop` 保持原值

### Requirement: 目标位取值校验〔新增〕

`stop` / `target1` / `target2` 若非 `null`，SHALL 为**正数且有限**；
各自的挂单状态若非 `null`，SHALL 为三个已定义取值之一。
负数、`0` 以外的非正数、`NaN`、`±Infinity`、以及不认识的状态取值
SHALL 返回 **400**（不是 422），且 SHALL NOT 修改任何字段。
`0` SHALL 为合法的水位取值。

校验 SHALL 在任何写入之前对整个请求完成，使一个非法字段导致整体拒绝而不留下
部分写入。

系统 SHALL NOT 校验 `stop` / `target1` / `target2` 之间的相对关系，
SHALL NOT 校验它们相对当前价的位置 —— 这些是用户的主观计划，且当前价随时变化，
`refresh_prices` 未运行时甚至没有当前价可比。

#### Scenario: 负数被拒

- **WHEN** PATCH `{"stop": -1.0}`
- **THEN** 响应状态为 400（显式不是 422），该 lot 的 `stop` 未被修改

#### Scenario: 非有限数值被拒

- **WHEN** PATCH `{"stop": NaN}` 或 `{"target1": Infinity}`
- **THEN** 响应状态为 400，字段未被修改
- **AND** 理由：`float('nan') > 0` 恒为 `False`，朴素的正数检查会放它通过，
  落库后污染每一次比较

#### Scenario: 一个字段非法则整体拒绝

- **WHEN** PATCH `{"stop": 95.0, "target1": -1.0}`
- **THEN** 响应状态为 400，且 `stop` **也未被修改**

#### Scenario: 不校验相对关系

- **WHEN** PATCH `{"stop": 200.0, "target1": 100.0}`（止损高于目标）
- **THEN** 响应状态为 200，两个值都按传入落库

#### Scenario: 不认识的状态取值被拒，且答 400

- **WHEN** PATCH 一个不在三个取值之内的挂单状态
- **THEN** 响应状态为 400（不是 422），该 lot 任何字段都未被修改

### Requirement: 目标位设置经 MCP 暴露〔新增〕

系统 SHALL 把 `set_position_targets` 加入 `app/mcp_server.py` 的
`TARGET_OPERATIONS` 白名单，使 MCP `tools/list` 返回恰好 9 个工具：
`get_positions` / `get_position` / `record_trade` / `get_portfolio_summary` /
`create_account` / `get_accounts` / `record_prices` / `refresh_prices` /
`set_position_targets`。`/health` SHALL NOT 出现在工具列表中。

该工具 SHALL 有一条真正经 `tools/call` 调用的测试用例 —— 仅断言 `tools/list`
不足以证明它可用（`record_prices` 曾经列在其中却因请求体形状必然 422）。

该工具的 description SHALL 写明部分更新语义：只传要修改的字段，传 `null` 表示
清除。理由：服务端能区分「省略」与「null」已经验证（fastapi-mcp 的
`_execute_api_tool` 里是 `body = arguments if arguments else None`，原样转发不补
`null`），但调用方模型可能自作主张填满所有字段，协议层无法阻止，description 是
唯一的防线。

经 MCP 调用时认证 SHALL 沿用同一条 `get_current_user_id` 路径 ——
`Authorization` 头缺失时，底层 401 SHALL 以 MCP 层的工具错误（200 响应 +
`isError: true`）呈现。

#### Scenario: tools/list 返回 9 个工具

- **WHEN** 完成 MCP `initialize` 握手后请求 `tools/list`
- **THEN** 工具名集合恰好为上述 9 个
- **AND** 集合中不含 `health`

#### Scenario: 经 MCP 设置止损

- **WHEN** 经 MCP `tools/call` 以 `{"ticker": "NVDA", "stop": 95.0}` 调用
  `set_position_targets`
- **THEN** 返回结果的 `isError` 非真，`stop` 为 `95.0`
- **AND** 随后经 MCP 调 `get_positions`，该持仓的 `stop` 为 `95.0`

#### Scenario: 经 MCP 的部分更新不误伤其他字段

- **WHEN** 某持仓已有 `target1=120`，经 MCP 只传 `{"ticker": "NVDA", "stop": 95.0}`
- **THEN** `target1` 仍为 `120`

#### Scenario: 无 token 的 MCP 调用

- **WHEN** 不带 `Authorization` 头经 MCP 调用 `set_position_targets`
- **THEN** `/mcp` 返回 HTTP 200，JSON-RPC result 的 `isError` 为 `true`
- **AND** 错误文本中含 `401`

### Requirement: 持仓暴露开仓基线日期

`PositionOut` SHALL 包含 `opening_date`（可为 `null`），取自所属 lot 的 `lots.opening_date` 列，且 SHALL 同时出现在 `GET /api/positions` 与 `GET /api/positions/{ticker}` 的响应中。

该字段 SHALL 原样透传，SHALL NOT 由任何其他数据推导 —— 尤其 SHALL NOT 取该 lot
最早一笔 trade 的 `trade_date` 作为兜底。理由见 `data-import`：带
`Jan1开盘余额` 标记的行按设计**不建 trade**，所以那些 lot 的最早 trade 是基线
**之后**的第一笔成交，拿它当开仓日会系统性偏晚，且错得很安静。

`null` SHALL 表示「该 lot 没有基线信息」，而不是「日期未知」或「等于某个默认
值」。写入路径（`record_trade`）目前不写 `opening_date`，因此新建的 lot 此字段
恒为 `null`；这是既有状态，本需求 SHALL NOT 改变它。

命名上它是 **day0 基线**而非首次建仓日 —— `data-import` 的 spec 已写明
`positions.md` 的 `Entry Date` 与 `opening_date` 语义不同，前者未被导入。

#### Scenario: 有基线的 lot 返回该日期

- **WHEN** 某 lot 的 `opening_date` 为 `2026-01-01`，查询持仓
- **THEN** 响应中 `opening_date` 为 `"2026-01-01"`

#### Scenario: 无基线的 lot 返回 null

- **WHEN** 某 lot 的 `opening_date` 为 `NULL`，查询持仓
- **THEN** 响应中 `opening_date` 为 `null`

#### Scenario: 有交易但无基线时不从交易推导

- **WHEN** 某 lot 的 `opening_date` 为 `NULL`，但该 lot 下存在 `trade_date`
  为 `2024-03-12` 的买入记录，查询持仓
- **THEN** `opening_date` 仍为 `null`，SHALL NOT 返回 `"2024-03-12"`

#### Scenario: 单个持仓端点同样返回该字段

- **WHEN** 以 `GET /api/positions/{ticker}` 查询一个有基线的持仓
- **THEN** 响应中含 `opening_date`，值与列表端点一致

### Requirement: 缺失的成本基准可经记交易路径修复，且该修复会改变未实现盈亏

一个 `avg_cost` 不是正数的 lot SHALL 可以通过 `record_trade` 的 `cost_basis_per_share` 参数被修复，修复后 `GET /api/positions` 为该持仓返回的 `avg_cost` / `cost_basis` / `unrealized_pnl` / `unrealized_pnl_pct` SHALL 随之改变。

**这条写下来是因为它看起来像 bug。** 一次记交易的调用会让持仓页上一个不相干的数字发生变化 —— 而那正是改进：`avg_cost = 0` 的 lot 现在的「未实现盈亏」等于它的**全部市值**，一个没人注意的假数（成本记作零，于是整个市值都被当成盈利）。补上成本基准之后那个数才是对的。

修复 SHALL 只写 `avg_cost`。`current_shares` / `opening_shares` / `opening_date` / `opening_cost_per_share` / `stop` / `target1` / `target2` / `status` SHALL NOT 被这条路径改动。

本能力的计算规则本身 SHALL NOT 改变 —— `cost_basis = current_shares × avg_cost`、`unrealized_pnl = market_value − cost_basis` 与本次改动前完全一致。变的只是那个输入终于有了正确的值。

#### Scenario: 修复前，未实现盈亏等于全部市值

- **WHEN** 某 lot 的 `avg_cost = 0`、持有 100 股、现价 25.00
- **THEN** `GET /api/positions` 中该持仓的 `cost_basis` 为 `0`，`unrealized_pnl` 为 `2500.00`

#### Scenario: 修复后，未实现盈亏变为真实值

- **WHEN** 经 `record_trade` 带 `cost_basis_per_share=20.00` 卖出 10 股后，重新调用 `GET /api/positions`
- **THEN** 该持仓的 `avg_cost` 为 `20.00`，`cost_basis` 为 `1800.00`（剩余 90 股），`unrealized_pnl` 为 `450.00`

#### Scenario: 修复不触碰其他字段

- **WHEN** 上述修复发生
- **THEN** 该 lot 的 `opening_shares` / `opening_date` / `opening_cost_per_share` / `stop` / `target1` / `target2` 与修复前逐一相同

#### Scenario: 成本基准完好的持仓不受影响

- **WHEN** 对一个 `avg_cost` 已是正数的持仓记录一笔普通卖出
- **THEN** 该持仓的 `avg_cost` 与修复路径无关，保持不变

### Requirement: 当日变动比较的两个交易日只有一处定义

系统 SHALL 用**唯一一处**实现决定「当日」比较的两个日期，逐仓、逐账户与组合级三个层级 SHALL 全部使用它。

那两个日期 SHALL 是价格表里**最新的交易日 `D`** 与**它之前那个交易日 `D_prev`**。
两者 SHALL NOT 由日历推算 —— 「上一个交易日」就是表里的上一行，
因此系统 SHALL NOT 维护交易日历，也 SHALL NOT 判断今天是否开市。

`D` 与 `D_prev` **都可能比今天旧**，这 SHALL 被视为正常状态而非故障：
系统 SHALL NOT 因为 `D` 陈旧而拒绝计算、清空数值或报错。
（既有要求「陈旧价格照常使用并暴露时间戳」已拒绝服务端新鲜度阈值，
当日变动 SHALL NOT 在此处引入一个新的。）

#### Scenario: 取最新的两个交易日

- **WHEN** 价格表含 `2026-08-12`、`2026-08-13`、`2026-08-14` 三个交易日
- **THEN** `D` 为 `2026-08-14`，`D_prev` 为 `2026-08-13`

#### Scenario: 跨周末取的是上一个交易日而不是日历前一天

- **WHEN** 价格表含 `2026-08-07`（周五）与 `2026-08-10`（周一），无周末的行
- **THEN** `D` 为 `2026-08-10`，`D_prev` 为 `2026-08-07`
- **AND** `D_prev` SHALL NOT 是 `2026-08-09`

#### Scenario: 两个日期都比今天旧时照常计算

- **WHEN** 今天是 `2026-08-17`，而价格表最新的两个交易日是 `08-14` 与 `08-13`
- **THEN** 当日变动照常算出，`D` 为 `08-14`、`D_prev` 为 `08-13`
- **AND** 响应 SHALL NOT 为空、SHALL NOT 报错

#### Scenario: 表里只有一个交易日

- **WHEN** 价格表只有一个交易日
- **THEN** 没有可比的 `D_prev`，当日变动整体为空
- **AND** 系统 SHALL NOT 用成本价或当日价充当 `D_prev`

### Requirement: 持仓暴露当日变动，且无可比日时为空而非零

`PositionOut` SHALL 包含该持仓在 `D_prev` 的单价、当日变动金额与当日变动百分比。

某持仓在 `D_prev` 没有价格行时（例如该日之后才建仓），三者 SHALL 全部为 `null`，
且该持仓 SHALL NOT 计入任何当日合计，也 SHALL NOT 计入涨跌笔数。

`null` 与 `0` SHALL NOT 互换：`0` 表示「有可比日且当日恰好没动」，
`null` 表示「没有可比日」。把后者写成 `0` 会让它静默进入合计并被计为「平」。

当日变动百分比 SHALL 以**该持仓在 `D_prev` 的市值**为分母，SHALL NOT 以成本为分母。

#### Scenario: 有可比日的持仓

- **WHEN** 某持仓 40 股，`D_prev` 单价 `100.00`、`D` 单价 `101.81`
- **THEN** `prev_price` 为 `100.00`，`day_change` 为 `72.40`
- **AND** `day_change_pct` 以 `40 × 100.00` 为分母

#### Scenario: D_prev 之后才建的仓

- **WHEN** 某持仓在 `D` 有价，在 `D_prev` 没有任何行
- **THEN** `prev_price`、`day_change`、`day_change_pct` 均为 `null`
- **AND** 该持仓不出现在涨跌笔数的任何一边

#### Scenario: 当日恰好没动

- **WHEN** 某持仓在 `D` 与 `D_prev` 的单价相同
- **THEN** `day_change` 为 `0`（**不是** `null`）
- **AND** 该持仓计入「有当日数据」的笔数，但不计入涨或跌任何一边

### Requirement: 组合级当日合计与逐仓数据同源

`PortfolioSummaryOut` SHALL 包含组合级当日变动金额、当日变动百分比、上涨笔数、
下跌笔数、有当日数据的持仓数，以及**本次计算实际使用的 `D` 与 `D_prev`**。

组合级金额 SHALL 等于所有**当日变动非 `null`** 的持仓之和。
组合级百分比 SHALL 以那些持仓在 `D_prev` 的市值合计为分母。

响应中带回 `D` 与 `D_prev` 是必需的：持仓与总览是两次独立的 HTTP 请求，
中间可能落进新的交易日，带回日期使不一致**可见**而不是静默。

#### Scenario: 合计等于逐仓之和

- **WHEN** 三个持仓的当日变动分别为 `+72.40`、`−31.50`、`null`
- **THEN** 组合级当日变动为 `+40.90`
- **AND** 有当日数据的持仓数为 `2`，上涨 `1`，下跌 `1`

#### Scenario: 响应带回使用的日期

- **WHEN** 请求组合汇总
- **THEN** 响应包含 `day_as_of` 与 `day_prev_as_of`
- **AND** 两者与 `/api/positions` 在同一时刻返回的日期一致

### Requirement: 界面显示当日数据实际比较的两个日期

总览 SHALL 在当日盈亏旁显示一个戳记，写出**本次实际使用的两个日期**。

`D` 距今超过既有的陈旧阈值时，戳记 SHALL 变色并写出天数。
该阈值 SHALL 复用前端既有的 `STALE_AFTER_DAYS`，SHALL NOT 新定义一个 ——
它已有写下来的理由（周五收盘价在正常周一已 3 天、假期后的周二 4 天）。

没有可比 `D_prev` 时，当日盈亏 SHALL 显示 `—` 而非 `$0.00`，戳记 SHALL 说明原因。

戳记是必需的而非装饰：正常态与陈旧态下**数字本身长得完全一样**，
戳记是唯一能把两者分开的东西。

#### Scenario: 正常态

- **WHEN** `D` 为 `2026-08-14`、`D_prev` 为 `2026-08-13`，今天是 `2026-08-14`
- **THEN** 戳记显示这两个日期，且不带陈旧标记

#### Scenario: 陈旧态

- **WHEN** `D` 距今超过 `STALE_AFTER_DAYS`
- **THEN** 戳记变色并写出距今天数
- **AND** 当日盈亏的数值**照常显示**，SHALL NOT 被清空

#### Scenario: 无可比日

- **WHEN** 不存在 `D_prev`
- **THEN** 当日盈亏显示 `—`
- **AND** 戳记说明没有可比的前一个交易日

### Requirement: 需要注意区先按 guard 严重度分组，组内才按当日变动排

「需要注意」区 SHALL 先按 guard 严重度分组，跌破 stop 的一组 SHALL 排在接近
stop / target 的一组之前；**组内** SHALL 按当日变动绝对值降序。

排序 SHALL NOT 平铺进行：该区域存在的理由是 guard 触发，不是波动大小，
纯按当日变动排会把「跌破 stop 但当日几乎没动」的持仓沉到下面，
而那恰是最需要看见的一行。

无报价的持仓 SHALL 继续不出现在该区（既有行为不变）。

#### Scenario: 分组优先于排序

- **WHEN** `AAAA` 跌破 stop 且当日变动 `−31.50`，`BBBB` 接近 target 且当日变动 `+914.00`
- **THEN** `AAAA` 排在 `BBBB` 之前

#### Scenario: 组内按当日变动绝对值降序

- **WHEN** 同为「接近」组的两个持仓当日变动分别为 `+914.00` 与 `−120.75`
- **THEN** 变动绝对值大的排在前

#### Scenario: 当日变动为空的持仓仍然出现

- **WHEN** 某持仓触发了 guard 但没有可比的 `D_prev`
- **THEN** 它仍出现在该区，当日变动一栏显示 `—`
- **AND** 它 SHALL NOT 因为无当日数据而被排除

### Requirement: 每个 `avg_cost` 必须携带它的来历，且「来历不明」不是可表示状态

`lots` SHALL 为 `avg_cost` 存储来源与最后核对日期两列。
`avg_cost_source` 的取值 SHALL 限于 `markdown` / `broker_sheet` /
`computed_holdings` / `recorded` 四者之一。
数据库 SHALL 强制 `avg_cost` 与 `avg_cost_source` **同生同死** ——
一个有值而另一个为空的行 SHALL 被拒绝。

这与 `trades.cost_basis_per_share` 旁边那条约束是同一条规则作用在另一张表上。
`models.py` 为那条写下的理由逐字适用于这里：不然「一个来历不明的成本基准」
就是可表示状态，而**之后每一次对账都得决定拿它怎么办**。

2026-08-17 的手工修复把一批行改成了券商口径，而库里那些值与当初从
`positions.md` 抄来的孤值**长得一模一样** —— 这条要求存在的全部理由。

#### Scenario: 有值必有来源

- **WHEN** 试图写入一个 `avg_cost` 非空而 `avg_cost_source` 为空的 lot
- **THEN** 数据库拒绝该写入

#### Scenario: 有来源必有值

- **WHEN** 试图写入一个 `avg_cost_source` 非空而 `avg_cost` 为空的 lot
- **THEN** 数据库拒绝该写入

#### Scenario: 两者皆空是合法的

- **WHEN** 某 lot 从未有过成本记录，两列都为空
- **THEN** 该行合法 —— 「没有成本」与「成本来历不明」是不同的状态

#### Scenario: 取值受限

- **WHEN** 试图写入四个取值之外的 `avg_cost_source`
- **THEN** 数据库拒绝该写入

### Requirement: 核对日期只属于对过外部来源的行

`avg_cost_as_of` SHALL 记录**写库那一天**，其语义是「这一行最后一次被核对」，
SHALL NOT 表示券商观测该数字的日期。

数据库 SHALL 强制：`avg_cost_as_of` 非空**当且仅当** `avg_cost_source` 为
`broker_sheet` 或 `computed_holdings`。

该约束的写法 SHALL 用 `coalesce(avg_cost_source, '')` 而非裸比较：
`avg_cost_source` 为 NULL 时裸比较得到 NULL，而 **CHECK 只拒绝 false、
NULL 一律放行**，那样写等于只挡住了一半。

#### Scenario: 对过券商的行带日期

- **WHEN** 某 lot 的来源是 `broker_sheet` 或 `computed_holdings`
- **THEN** 该行必须有 `avg_cost_as_of`，缺失即被拒绝

#### Scenario: 流水算出来的行不带日期

- **WHEN** 某 lot 的来源是 `recorded` 或 `markdown` 而带着 `avg_cost_as_of`
- **THEN** 数据库拒绝该写入 —— 一个没有被核对过的值不得显示核对日期

#### Scenario: NULL 来源不得挟带日期

- **WHEN** 某 lot 的 `avg_cost_source` 为 NULL 而 `avg_cost_as_of` 非空
- **THEN** 数据库拒绝该写入（三值逻辑不得让这一支静默通过）

### Requirement: 记一笔交易重算均价后，来源随之变为 `recorded`

`record_trade` 重新计算 `avg_cost` 时 SHALL 把 `avg_cost_source` 置为
`recorded` 并 SHALL 清空 `avg_cost_as_of`。

不这样做的后果是这两列**开始撒谎**：一个流水算出来的混合值挂着「已对过券商」
的标签，而那比没有这两列更坏 —— 没有列时读者知道自己不知道。

隐式建 lot 的路径（首次买入时 `avg_cost` 从 0 起算）SHALL 同样标 `recorded`。

#### Scenario: 买入之后来源改变

- **WHEN** 某 lot 来源为 `broker_sheet` 且带核对日期，随后记入一笔买入
- **THEN** 该 lot 的来源变为 `recorded`，`avg_cost_as_of` 变为空

#### Scenario: 卖出不改来源

- **WHEN** 记入一笔卖出（`record_trade` 不改动 `avg_cost`）
- **THEN** 该 lot 的来源与核对日期都不变

#### Scenario: 隐式建仓标 `recorded`

- **WHEN** 对一个此前不存在的 `(ticker, account)` 记入首笔买入
- **THEN** 新建的 lot 其来源为 `recorded`

### Requirement: 持仓暴露它所属的桶，未分类为空而非某个兜底值

`PositionOut` SHALL 含一个 `bucket` 字段，取自该持仓 ticker 的桶。
该 ticker 未定桶时，该字段 SHALL 为 `null`。

`null` SHALL NOT 被替换为任何字符串兜底值（`"other"` / `"未分类"` / `""`）——
下游据此把该持仓排除在桶合计之外，而一个字符串会让它看起来像一个正常的桶。
这与本能力既有的「缺失的成本不得当作零」是同一条规则作用在另一个字段上。

桶视图的合计 SHALL 由持仓列表派生，与逐行数据**同源** ——
与「组合级当日合计与逐仓数据同源」同一个理由：两个来源会各自正确而互相矛盾。

#### Scenario: 已定桶的持仓带回桶名

- **WHEN** 某持仓的 ticker 已定桶
- **THEN** 该持仓的 `bucket` 为对应的桶

#### Scenario: 未定桶的持仓带回 null

- **WHEN** 某持仓的 ticker 未定桶
- **THEN** 该持仓的 `bucket` 为 `null`，而不是任何字符串

#### Scenario: 桶不随账户改变

- **WHEN** 同一个 ticker 在两个账户各有一个持仓
- **THEN** 两条记录的 `bucket` 相同

### Requirement: 持仓可按桶筛选，且该参数不与选中持仓共用键

持仓视图 SHALL 支持一个按桶筛选的查询参数 `bucket`，可与既有的账户 / 搜索 /
guard 筛选叠加。

该参数 SHALL NOT 与标识选中持仓的参数共用键 —— 本仓库曾因 `account` 被筛选栏与
详情面板两处消费，导致**点开一个持仓会顺带把表格筛成那个账户**，
而两侧各自的单测都是绿的。

#### Scenario: 按桶筛选

- **WHEN** 以某个桶为参数打开持仓页
- **THEN** 表格只剩该桶的持仓，且计数反映筛选结果

#### Scenario: 与既有筛选叠加

- **WHEN** 同时给出账户与桶
- **THEN** 两个条件同时生效

#### Scenario: 选中持仓不改变桶筛选

- **WHEN** 在未设桶筛选的持仓页上点开一个持仓
- **THEN** 表格的行数不变 —— 选中不产生筛选

### Requirement: 桶筛选在筛选栏有一个选择器，且不被任何导航丢弃

持仓页 SHALL 在筛选栏提供一个桶选择器，与既有的账户筛选**同形**：
一项「全部」加每个桶一项，选中项高亮，点「全部」即清除。

该选择器 SHALL 只列出**当前有持仓的**桶，与桶视图只列有持仓的桶同一条规则 ——
列出一个点进去是空表的桶，是在邀请用户去发现「什么都没有」。
存在未分类持仓时 SHALL 额外提供一项「未分类」（对应 `bucket=none`）；
没有未分类时该项 SHALL 消失。

页面上**任何**改变筛选或选中的导航 SHALL 保留 `bucket`，含 guard 芯片、账户链接、
搜索框提交、选中一个持仓与关闭详情面板。「清除筛选」SHALL 同时清掉 `bucket`。

上一版只写了「支持查询参数 `bucket`」，于是实现只做了参数解析与过滤，
两侧单测各自都绿 —— 而落到页面上，从桶页跳过来后**只要再点一下**筛选就无声消失。
丢弃点有四个、分布在两个文件，修一处不等于修好。
再上一版补的是一个只在筛选生效时出现的芯片，那让状态**可见**却仍然**不可挑** ——
桶是唯一一个没法在持仓页上主动选的维度。选择器同时解决两件事，
所以芯片撤掉：同一个状态显示两遍是噪声，而账户筛选从来只有 segment。

#### Scenario: 只列有持仓的桶

- **WHEN** 七个桶中只有四个当前有持仓
- **THEN** 选择器列出「全部」加那四个，另外三个不出现

#### Scenario: 未分类项随未分类持仓存在与否出现和消失

- **WHEN** 存在未分类的持仓
- **THEN** 选择器多出一项「未分类」，指向 `bucket=none`
- **AND** 每个持仓都已定桶时，该项不出现

#### Scenario: 选中的桶高亮

- **WHEN** 以某个桶为参数打开持仓页
- **THEN** 选择器中该项为选中态，其余为未选中态

#### Scenario: 选中一个持仓不丢弃桶筛选

- **WHEN** 在已按桶筛选的持仓页上点开一个持仓
- **THEN** 该链接仍带 `bucket`，表格仍只剩该桶的持仓

#### Scenario: 改动其他筛选不丢弃桶筛选

- **WHEN** 在已按桶筛选的持仓页上切换账户、点 guard 芯片或提交搜索
- **THEN** 产出的 href 与表单 hidden input 仍带 `bucket`

#### Scenario: 清除筛选连桶一起清

- **WHEN** 只设了桶筛选并点「清除筛选」
- **THEN** 落到不带任何筛选参数的持仓页

### Requirement: 分组视图显示当日变动，且无可比日的持仓不进合计

按账户与按桶分组的两个视图 SHALL 各有一列当日变动。
每一行的当日金额 SHALL 等于该组内**当日变动非 `null`** 的持仓之和 ——
与组合级合计同一条规则，`null` 是「没有可比日」而不是零。

该组**没有任何**可比持仓时，该行 SHALL 显示占位符而 SHALL NOT 显示 `0`。

表内存在无可比日的持仓时，**表头那条戳记** SHALL 写出其条数。
这条标注是必需的而不是装饰：一个无可比日的持仓对和的贡献本来就是零，
所以「跳过它」与「把它当零加进去」产出**完全相同的金额**，
两种实现在金额上不可分辨。标注是这个差别唯一现形的地方。

它写在表头而不是逐行：代价是看不出**哪一组**里有，
换来的是当日单元格最多两行、每一行都保持 46px（实测见下）。

#### Scenario: 组内全部可比

- **WHEN** 某组两个持仓的当日变动为 `+72.40` 与 `−31.50`
- **THEN** 该行显示 `+40.90`，且表头戳记不提无对比日

#### Scenario: 组内部分无可比日

- **WHEN** 某组三个持仓中一个的当日变动为 `null`
- **THEN** 该行金额只含另外两个，且该行**不**多出第三行
- **AND** 表头戳记写出 `1 无对比日`

#### Scenario: 组内全部无可比日

- **WHEN** 某组每个持仓的当日变动都是 `null`
- **THEN** 该行显示占位符，而不是 `0.00`

### Requirement: `PositionOut` 带回前一交易日的日期，与前一日单价同进同退

`PositionOut` SHALL 包含 `prev_price_as_of` —— 本次比较所用的前一个交易日。

该字段 SHALL 与 `prev_price` **同进同退**：两者同为 `null`，或同为非 `null`。
一个有值而另一个为空，意味着页面上会出现一个「与某日比较」的说明，
而那次比较并不存在（或反过来：有比较却说不出跟哪天比）。

日期跟着逐仓数据一起回来，而不是让分组视图另取一次总览：
总览与持仓是两次独立的 HTTP 请求，中间可能落进新的交易日 ——
组合级合计带回 `D` / `D_prev` 正是为了让那种不一致**可见**，
而让分组视图去发第二个请求等于主动制造它。逐行与它的日期同源则不可能不一致。

#### Scenario: 有可比日

- **WHEN** 某持仓的 `prev_price` 非空
- **THEN** `prev_price_as_of` 为本次比较所用的前一交易日

#### Scenario: 无可比日

- **WHEN** 某持仓没有可比的前一交易日
- **THEN** `prev_price` 与 `prev_price_as_of` **都**为 `null`

### Requirement: 分组视图在表头写出两列各自的日期

按账户与按桶分组的两个视图 SHALL 在**表头层**（每张表一处，SHALL NOT 逐行）
写出两件事：市值取自哪一天，以及当日变动在比哪两天。

市值那一戳 SHALL NOT 在报价日期不一致时只写一个日期 ——
全表同一天时写该日期；存在更旧报价时 SHALL 同时写出更旧的条数。
一个孤零零的日期只在「全部同一天」这一半取值域上成立，
而它在成立的那半读起来与另一半完全一样。

没有任何可比日时，当日那一戳 SHALL 说明没有可比日，SHALL NOT 显示一个日期。

戳记逐行放会把行高撑破：账户表加第三行时行高从 46px 变成 53px，
且只有被标注的那些行变高 —— jsdom 不跑布局，这类回归测试形态上够不着。

#### Scenario: 报价全部同一天

- **WHEN** 表内每个持仓的 `price_as_of` 相同
- **THEN** 表头写出该日期，且不提更旧的条数

#### Scenario: 报价不止一天

- **WHEN** 表内有 3 个持仓的报价早于最新那天
- **THEN** 表头写出最新日期**并**写出 `3` 这个条数

#### Scenario: 当日戳写出被比较的两天

- **WHEN** 存在可比日
- **THEN** 表头写出 `D` 与 `D_prev` 两个日期

#### Scenario: 没有可比日

- **WHEN** 表内没有任何持仓有可比日
- **THEN** 当日那一戳说明没有可比日，而不是写一个日期

### Requirement: 分组视图的当日列同时给出百分比，分母与组合级同一条规则

按账户与按桶分组的两个视图的当日列 SHALL 在金额之外给出百分比。

分母 SHALL 是**该组内当日变动非 `null` 的那些持仓**在 `D_prev` 的市值合计，
SHALL NOT 是成本，也 SHALL NOT 含无可比日的持仓 ——
与组合级「以那些持仓在 `D_prev` 的市值合计为分母」是同一条规则，照抄而不是新造。

分子与分母 SHALL 取自同一个持仓集合。分母含了无可比日的那些持仓时，
产出的百分比在每一行上仍然是个说得通的数，只是偏小 ——
这类错误不会让任何东西看起来不对。

分母为 0 时该百分比 SHALL 为 `null` 并显示占位符，SHALL NOT 显示 `0%`
（`0/0` 不是 `0%`）。

百分比 SHALL 叠在金额之下，与未实现列和持仓页的当日列同一形态 ——
同一个量的两种写法上下排，是这个控制台已有的做法，不为省一行而改它。

当日单元格 SHALL 最多两行。实测行高：一行 46px、两行 46px、
三行 **52px** 且只有具备三者的那些行变高，表格因此参差 ——
所以「N 无对比日」不进单元格，改由表头戳记承担（见上一条要求）。

把标注并进百分比那一行以保住 46px 的做法**已试过并否决**：该行文字实测 111px，
而当日列内宽只有 63px，必然换行；加宽到放得下要占掉表格约五分之一。

这条要求 SHALL 附带一次**真实布局引擎里的行高测量**，而不是只跑一遍 jsdom ——
jsdom 不跑布局，这类回归在测试形态上够不着。

#### Scenario: 分母是前一日市值而不是成本

- **WHEN** 某组一个持仓 40 股、成本 50、`D_prev` 单价 100、当日涨 40
- **THEN** 百分比以 `40 × 100 = 4000` 为分母，而不是以成本 `2000`

#### Scenario: 无可比日的持仓不进分母

- **WHEN** 某组两个持仓，一个可比、一个无可比日
- **THEN** 分母只含可比那个在 `D_prev` 的市值

#### Scenario: 分母为零

- **WHEN** 该组可比持仓在 `D_prev` 的市值合计为 0
- **THEN** 百分比为 `null`，显示占位符而不是 `0%`

### Requirement: 持仓页写出两个日期、每股昨收，并显示桶

持仓页 SHALL 在页面副标题写出本次实际使用的两个日期
（现价取自哪天、当日盈亏在比哪一天），与分组视图表头那条戳记同一个来源。
侧边栏的报价戳只说得出现价那一天，说不出在比哪两天。

现价单元格 SHALL 在现价之下写出该持仓的**每股昨收**。
无可比日时该行 SHALL 消失，SHALL NOT 显示占位符或 `0` ——
没有可比日与昨收为零是两件事。

持仓表 SHALL 有一列显示该持仓的桶，未定桶时显示占位符。
详情面板打开时的窄表 SHALL 一并省去该列，与成本价、现价同样处理 ——
窄表的取舍是「少看几列」，不是「换一组问题」。

桶筛选器 SHALL 带一个「桶」标签，首项 SHALL 是「全部桶」。

#### Scenario: 副标题写出两个日期

- **WHEN** 现价取自 `2026-08-11`、当日盈亏比的是 `2026-08-10`
- **THEN** 副标题同时出现这两个日期

#### Scenario: 没有可比日时副标题不编一个出来

- **WHEN** 没有任何持仓有可比日
- **THEN** 副标题说明没有可比日，而不是写一个日期

#### Scenario: 现价之下是每股昨收

- **WHEN** 某持仓 `prev_price` 为 `98.50`
- **THEN** 现价单元格在现价之下写出 `98.50`

#### Scenario: 无可比日的持仓不显示昨收

- **WHEN** 某持仓 `prev_price` 为 `null`
- **THEN** 现价单元格只有现价一行

#### Scenario: 桶列

- **WHEN** 某持仓的 ticker 已定桶
- **THEN** 该行的桶列显示该桶的中文名
- **AND** 未定桶时显示占位符

#### Scenario: 详情面板打开时省去桶列

- **WHEN** 选中一个持仓使表格变窄
- **THEN** 桶列不出现，与成本价、现价一致

### Requirement: 按账户与按桶的两张表同形

两张表 SHALL 使用同一套列与同一个顺序：
分组名 / 持仓 / 市值 / 占比 / 成本 / 当日 / 未实现。
税务类型 SHALL 只出现在账户页（紧跟账户名），跳转持仓页的链接 SHALL 只出现在桶页（末列）。
两张表 SHALL 各有一个合计行。

一组的**成本** SHALL 只累加该组内**有报价的**持仓 ——
拿部分市值去配完整成本，会报出一个没有人真的承受的浮亏。
两张表 SHALL 由**同一处实现**算出这个数：同一个量的两份实现迟早给出不同答案，
而金额上看不出是哪一份在跑。

两张表的**占比分母不同**，且 SHALL 各自写明：
桶页的分母是**七桶的已定价市值**（未分类不进分母），
账户页的分母是**全部账户的已定价市值**。
缺报价的持仓 SHALL NOT 进入任何一个分母 —— 否则占比之和不是 100%。

#### Scenario: 两张表的列一致

- **WHEN** 打开账户页与桶页
- **THEN** 两张表的公共列名与顺序逐字相同

#### Scenario: 成本只含有报价的持仓

- **WHEN** 某组两个持仓，其中一个没有报价
- **THEN** 该组的成本只含有报价那个的成本

#### Scenario: 两张表都有合计行

- **WHEN** 打开任一张表
- **THEN** 末尾有一行合计

#### Scenario: 占比之和不被缺报价拉偏

- **WHEN** 某个持仓没有报价
- **THEN** 它既不进分子也不进分母

### Requirement: 总览顶部写出比较的两个交易日与当日变动最大的持仓

总览 SHALL 在卡片之上写出一行，含**本次实际比较的两个交易日**，
以及当日变动**绝对值最大**的那个持仓及其金额。

「最大」SHALL 按绝对值取 —— 问的是「今天谁动得最厉害」，
不是谁跌得最多，也不是谁涨得最多。无可比日的持仓 SHALL NOT 参与评选。

没有任何持仓有可比日时，该行 SHALL 说明没有可比交易日，
SHALL NOT 写出任何日期，也 SHALL NOT 报最大变动。
写出一个日期会让「没得比」看起来像「比过了且没动」。

#### Scenario: 正常态

- **WHEN** `D` 为 `2026-08-11`、`D_prev` 为 `2026-08-10`，
  且当日变动绝对值最大的是 `KWEB` 的 `−177.00`
- **THEN** 该行同时出现这两个日期与 `KWEB`

#### Scenario: 最大者是涨的

- **WHEN** 某持仓当日 `+300.00`，另一持仓当日 `−200.00`
- **THEN** 该行报的是 `+300.00` 那个 —— 判据是绝对值，不是方向

#### Scenario: 无可比日的持仓不参与评选

- **WHEN** 某持仓当日变动为 `null`，其余持仓的绝对值都更小
- **THEN** 该行报的是那些有可比日的持仓中最大的一个

#### Scenario: 一个可比日都没有

- **WHEN** 每个持仓的当日变动都是 `null`
- **THEN** 该行说明没有可比交易日
- **AND** 不出现任何日期，也不出现最大变动

### Requirement: 分布环形图在服务端渲染，且不引入客户端边界

总览的分布环形图 SHALL 在服务端渲染为 SVG。
SHALL NOT 引入图表库，SHALL NOT 引入客户端组件。

环的每一段是一段弧，占比是算出来的常数 —— 这件事不需要浏览器参与。
所有者的扩展方向是趋势图与 K 线，而那个方向的对口库画不了饼；
为一个静态图形付出「第一个运行时依赖 + 第一个客户端边界」的代价，
换来的只是 hover tooltip，而真到做 K 线那轮还要再引一个库。

因此 SHALL NOT 提供 hover tooltip。图例 SHALL 直接写出金额与占比，
让那些数不依赖悬停也能读到。

#### Scenario: 前端依赖不增加

- **WHEN** 本轮完成
- **THEN** `package.json` 的 `dependencies` 仍只有 `next` / `react` / `react-dom`

#### Scenario: 不新增客户端组件

- **WHEN** 本轮完成
- **THEN** 全仓 `"use client"` 的数量不增加

### Requirement: 分类色是独立于语义色的一组 token

分布图使用的分类色 SHALL 作为一组独立 token 定义，
SHALL NOT 复用 `brand` / `gain` / `loss` / `warn` 中的任何一个。

绿在这个控制台里意味着「涨」、红意味着「跌」、琥珀意味着「陈旧」。
把其中任何一个拿去表示「Roth IRA」或「宽基」，
会让一个纯粹的分类标识看起来像一个判断。

这组 token SHALL 与既有 token 一样在 `tokens.ts` 与 `globals.css` 的 `@theme`
两处定义，并 SHALL 被既有那条逐键相等的测试覆盖 ——
否则 token 就有了第二个事实来源。

未分类那一块 SHALL 用 `warn` 那套语义色，而不是分类色中的一个 ——
它不是七桶之一，颜色上也不该看起来像。

#### Scenario: 分类色不与语义色重合

- **WHEN** 读取分类色 token
- **THEN** 其中没有任何一个的取值等于 `brand` / `gain` / `loss` / `warn` 的取值

#### Scenario: 两处定义一致

- **WHEN** 比较 `tokens.ts` 与 `globals.css` 的 `@theme`
- **THEN** 分类色在两处逐键相等

### Requirement: 总览主体分两栏，且右栏无内容时左栏占满

总览的卡片之下 SHALL 分两栏：左栏是分布卡（tab、环、列表、分母），
右栏是「需要注意」。

右栏在没有任何告警时整块不渲染 —— 这是既有的有意设计，一个空的提醒面板
读起来像坏了而不像好消息。因此右栏无内容时，左栏 SHALL 占满整宽，
SHALL NOT 留下一列空栏位。生产上绝大多数日子没有告警，恒两栏会让那块空白
成为常态。

左栏由两栏变通栏时 SHALL **只有宽度变化**：环的尺寸不变，列表随宽度伸展。
环跟着放大会让同一个页面在有告警与无告警时看起来是两套设计。

#### Scenario: 有告警时两栏

- **WHEN** 至少有一个持仓触发了 guard
- **THEN** 页面上同时存在分布卡与提醒面板，两者并排

#### Scenario: 无告警时左栏占满

- **WHEN** 没有任何持仓触发 guard
- **THEN** 页面上没有提醒面板
- **AND** 分布卡占满整宽

#### Scenario: 通栏不改变环的尺寸

- **WHEN** 同一个视口宽度下，分别渲染有告警与无告警两种情形
- **THEN** 两种情形下环的尺寸相同

### Requirement: 窄屏下两栏堆叠为一栏，且顺序与宽屏一致

视口窄于既有断点时，两栏 SHALL 堆叠为一栏，且分布卡在提醒之前 ——
与宽屏下从左到右的阅读顺序一致。

同一批内容在两个宽度下换位，会让人以为看到的是两个不同的页面。

#### Scenario: 390px 下的顺序

- **WHEN** 视口宽度为 390px 且存在告警
- **THEN** 分布卡出现在提醒面板之前

### Requirement: 分类色按分组的标识绑定，不按行的位置

一段弧与它对应的行 SHALL 取同一个颜色，而该颜色 SHALL 由分组的标识
（账户名、桶 slug、ticker）决定，SHALL NOT 由它在某个列表里的位置决定。

同一批分组在这个控制台里以两种顺序出现：环按已定价市值降序，
账户表按名字（后端 `order_by(Account.name)`，前端不重排）。
按位置取色，同一个账户在环上与表格里就是两个颜色 —— 而这些图**不画图例**，
颜色就是环与行之间唯一的对应关系，错位等于对应关系无声失效。

一个分组在**同一个数据集的不同呈现处** SHALL 得到同一个颜色。

#### Scenario: 表格顺序与环的顺序不同

- **WHEN** 某账户在环上按市值排第一、在表格里按名字排第四
- **THEN** 它在两处的颜色相同

#### Scenario: 同一个账户在两页上

- **WHEN** 同一份持仓分别渲染总览的账户环与账户页的账户环
- **THEN** 每个账户在两处的颜色相同

### Requirement: 一个环里两段弧不得同色

任何一个环 SHALL NOT 出现两段颜色相同的弧。

分类色是有限的（七个）。按索引取模会让第八段与第一段同色，
而这些环不画图例、靠颜色与行对应 —— 两段同色时读者无法判断哪一行对应哪一段，
且没有任何东西会提示他这件事已经发生。

分组数超过可用颜色数时，SHALL 保留最大的若干个，
其余合并为一段中性色的「其他」。该段 SHALL NOT 使用分类色 —— 它不是一个分类。

#### Scenario: 分组数超过调色板

- **WHEN** 某个环需要呈现 9 个分组，而分类色有 7 个
- **THEN** 环上最多 7 段，且没有两段同色
- **AND** 最后一段是中性色的「其他」，写出它合并了几个

#### Scenario: 分组数不超过调色板

- **WHEN** 某个环需要呈现 5 个分组
- **THEN** 五段各自一个分类色，没有「其他」那一段

### Requirement: 持仓详情面板给出单票走势的入口，并带回当前筛选
详情面板 SHALL 提供一个通往 `/ticker/<TICKER>` 的链接，该链接 SHALL 带上持仓页当前的筛选串，且构造它的地方 SHALL 只有一处。

面板里 SHALL NOT 画走势图。面板作图宽约 340px，而生产价格约 155 个交易日、
一个成交标记要 8px —— 定投的票会连成一堵栅栏，看不出任何一笔买在哪。
「面板放小图 + 放大链到独立页」也被否决：`account-bucket-pies` 第 3 组的 HIGH
就是两个界面从不同的响应推导同一套编码，两边各自都绿而结果相反。

链接收敛到一处的判据取自交易页那次教训：加分页时数漏了第三个造 URL 的出口
（一个 GET form），于是改日期会静默清空桶筛选。

#### Scenario: 面板上有入口且带回筛选
- **WHEN** 持仓页带着筛选串选中某个持仓
- **THEN** 面板上的走势链接指向该 ticker，且 URL 里带着同样的筛选串

#### Scenario: 面板里没有第二张图
- **WHEN** 渲染持仓详情面板
- **THEN** 面板内不含任何价格走势图

### Requirement: 每条水位各自携带挂单状态，且该状态是三态

每条水位（`stop` / `target1` / `target2`）SHALL 各自携带一个挂单状态，
取值为 `live`（券商那里真挂着）、`planned`（想好了但没挂）、
`unknown`（没人说过）三者之一。

**逐条，不是整行。** 同一行里两种性质是常态：真实数据里那些 OCO 的上沿是
`target2` 而 `target1` 只是计划。整行一个状态答不了界面要回答的问题 ——
「**这一条**会不会自动执行」。

**三态，不是布尔。** `scripts/migrate_from_markdown.py` 写水位时完全没有挂单
信息；把它记成 `planned` 是**替它不知道的事做主张**，而那个主张到了界面上
会被读者当真。`NULL` 与 `0` 是两种不同的断言，不能互换 ——
「不知道」与「不是挂单」正是同一个区别。

#### Scenario: 同一行里两条腿状态不同

- **WHEN** 某持仓的 `stop` 与 `target2` 挂着，而 `target1` 只是计划
- **THEN** 三条水位各自报出自己的状态，`stop` 与 `target2` 为 `live`、
  `target1` 为 `planned`

#### Scenario: 从 markdown 导入的水位状态是「不知道」

- **WHEN** `migrate_from_markdown.py` 写入一条带水位的 lot
- **THEN** 三条水位的状态都是 `unknown`，SHALL NOT 是 `planned`

### Requirement: 挂单信息带一个日期，且状态与水位成对

每个 lot SHALL 携带 `order_as_of`：这个 lot 的挂单信息**最后一次来自哪一天**。
它不是某一条腿各自的下单日。

日期不是装饰：一张三个月前挂的单可能早就成交或失效，而来源不会知道。
这沿用本仓库对「这条信息有多旧」的既有做法 —— `price_as_of` 与
`price_age_days` 并排放在 `PositionOut` 里，读者已经认得。

一条水位为 `null` 时它的状态 SHALL 也为 `null`，反之亦然；这对关系
SHALL 由数据库的 CHECK 保证，而不是靠调用方记得。

**写 CHECK 时 SHALL 当心三值逻辑**：`(a) = (b)` 在任一侧为 `NULL` 时
整个表达式是 `NULL`，而 CHECK 只拒绝 `false`、`NULL` 一律放行 —— 等于没写。

#### Scenario: 水位为空而状态非空被数据库拒绝

- **WHEN** 试图写入一条 `stop` 为 `null`、而 `stop` 的状态非空的 lot
- **THEN** 数据库拒绝该写入

#### Scenario: 水位非空而状态为空被数据库拒绝

- **WHEN** 试图写入一条 `stop` 有值、而 `stop` 的状态为 `null` 的 lot
- **THEN** 数据库拒绝该写入

#### Scenario: 两者都为空是合法的

- **WHEN** 写入一条从未设过水位的 lot
- **THEN** 写入成功，水位与状态都是 `null`

### Requirement: 界面逐条区分三态，且区别由三个通道承载

持仓页 SHALL 对每条水位分别呈现它的挂单状态，且该区别
SHALL NOT 只依赖颜色一个通道。

实测（本仓库 `globals.css` 的真实 token，对白底对比度）：
`live` 20.01、`planned` 4.76、`unknown` **2.56**；
`live ↔ planned` 为 4.20 并另有字重差，而 **`planned ↔ unknown` 只有 1.86**。
原本用来区分后两者的符号只有 **9px**，单独撑不起这个区别 ——
两个弱通道叠起来仍然是弱通道。

因此 `unknown` SHALL 另有一个**与字号无关、不依赖颜色**的记号。
`unknown` SHALL NOT 被呈现得与 `planned` 相同。

#### Scenario: 三态在同一张表里可分辨

- **WHEN** 一行的水位标着 `live`、另一行标着 `planned`、第三行标着 `unknown`
- **THEN** 三行的呈现互不相同

#### Scenario: 同一个数值在两种状态下呈现不同

- **WHEN** 两个持仓的 `stop` 同为 `23.0`，一个标 `live`、一个标 `planned`
- **THEN** 两者的呈现可分辨

**这条判据是对照组。** 只断言「显示了 stop」对一个把两种状态渲染成
同一句话的实现同样通过。

### Requirement: `target2` 进入持仓页显示

持仓页 SHALL 显示 `target2`，与 `stop`、`target1` 并列。

今天只渲染 `stop / target1`。而真实数据里每张 OCO 真正挂着的上沿**就是
`target2`** —— 不显示它，「哪条挂着」最关键的那一条在界面上没有落点。

#### Scenario: 三条水位都出现

- **WHEN** 某持仓三条水位都有值
- **THEN** 页面上三个数都出现

#### Scenario: 缺的那条不假装成别的

- **WHEN** 某持仓只设了 `stop`
- **THEN** `target1` 与 `target2` 的位置显示空值记号，SHALL NOT 显示 `0`

### Requirement: guard 的六个状态不因本变更而改变

`guardOf` 的状态集合与 `isAlerting` 的触发条件 SHALL NOT 因本变更而改变。

它被总览告警与持仓表**共用**，两者据此不会对「接近」的含义产生分歧。
把挂单状态塞进这个枚举会让状态空间翻倍，而本仓库已为
「六态里四个肯定态零覆盖」付过一次代价。挂单信息
SHALL 走**另一个观测点**，不进 guard。

#### Scenario: 既有的 guard 判定一字不变

- **WHEN** 同一组价格与水位，分别在引入挂单状态前后求 guard
- **THEN** 结果相同

#### Scenario: 挂单状态不改变是否告警

- **WHEN** 两个持仓价格与水位相同，一个 `stop` 标 `live`、一个标 `planned`
- **THEN** 两者的 guard 与是否告警都相同

### Requirement: 挂着的止损被跌破时单独披露，且写出报价日期

界面 SHALL 在「某条 `stop` 标着 `live`、现价 ≤ 该 `stop`、而该仓位仍在持有」
时给出一条**单独的**披露，且该披露 SHALL 写出这个现价**来自哪一天**。

真挂着的话所有者应该已经被卖出了，所以这个组合只可能是三件事之一：
单子被撤了、成交了但没记录、或报价是旧的。

**报价日期必须在同一句话里。** 不写的话，一个「报价是上周的」会被报成
「单子出问题了」—— 一句在取值域的一半为假、而在另一半读起来完全正常的话。

这**不是** guard 的一个档位：guard 回答「价格在哪个区间」，这条回答
「两个来源打架了」，是两类问题。

#### Scenario: 挂着的止损被跌破时说出来，并带日期

- **WHEN** 某持仓 `stop` 标 `live` 为 `49.5`，现价 `48.2` 且仓位仍在持有
- **THEN** 页面出现该披露
- **AND** 披露中含该现价的日期

#### Scenario: 计划的止损被跌破不触发这条披露

- **WHEN** 同样跌破，但该 `stop` 标的是 `planned`
- **THEN** 该披露不出现

#### Scenario: 未跌破时不出现

- **WHEN** 某持仓 `stop` 标 `live`，而现价高于它
- **THEN** 该披露不出现
