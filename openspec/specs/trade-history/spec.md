# trade-history Specification

## Purpose

交易流水的读取。`trades` 表自 `0001_init.sql` 就在，写入路径一直在跑，
但记进去之后没有任何办法读回来 —— 唯一碰它的是 `record_trade`，而它只写不读。
本能力补上读取侧：按用户隔离（`trades` 无 `user_id`，只能经 `lot_id → lots.user_id`
JOIN 追溯）、确定性排序及其局限的成文、四个维度的过滤，以及服务端算好的
金额口径，让手续费的符号约定只存在一处。
## Requirements
### Requirement: 交易流水按用户隔离

`GET /api/trades` SHALL 只返回属于当前 `user_id` 的交易，且 SHALL 通过 JOIN `lots` 表按 `lots.user_id` 过滤来实现这一点。

`trades` 表没有 `user_id` 列，唯一能追溯到所有者的路径是
`trades.lot_id → lots.id → lots.user_id`。任何不经过这个 JOIN 的查询都会
返回全部用户的交易。

这条必须有一条**双用户**测试：现有测试全部只有一个 `u1`，漏掉 JOIN 在
单用户下没有任何症状，测试也照样全绿。

#### Scenario: 两个用户的流水互不可见

- **WHEN** 用户 A 与用户 B 各自有账户与交易，以 A 的身份调用 `GET /api/trades`
- **THEN** 返回结果中不含 B 的任何一条交易

#### Scenario: 过滤参数不能绕过用户隔离

- **WHEN** 以 A 的身份调用 `GET /api/trades?ticker=<只有 B 持有的 ticker>`
- **THEN** 返回 `[]`，而不是 B 的交易

### Requirement: 流水排序是确定性全序

`GET /api/trades` SHALL 按 `trade_date` 降序返回，并 SHALL 在 `trade_date` 相同时以 `created_at` 降序作为 tiebreaker。

同一请求重复调用 SHALL 返回完全一致的顺序。

降序（最新在前）是因为高频读取方要的是最新：MCP 上模型读到的第一条应当是
最相关的那条。需要正序的调用方（如未来的 `realized-pnl`）自行反转。

#### Scenario: 跨日期按时间倒序

- **WHEN** 存在 2025-03-01、2025-08-01、2026-01-01 三笔交易
- **THEN** 返回顺序为 2026-01-01、2025-08-01、2025-03-01

#### Scenario: 同日多笔顺序稳定

- **WHEN** 同一 `trade_date` 有多笔交易，连续调用两次
- **THEN** 两次返回的顺序完全相同

### Requirement: 排序不等于成交顺序，该局限须可检验

`GET /api/trades` SHALL 在响应中包含每条交易的 `created_at`，并 SHALL 在端点描述中写明 `created_at` 是插入时间而非成交时间。

`record_trade` 对 `trade_date` 没有任何约束，可以在今天补录一笔历史交易。
补录之后，`created_at` 的顺序与真实成交顺序脱钩，因此同日多笔的相对顺序
可能与实际不符。

暴露 `created_at` 是为了让这条局限可被调用方检验，而不只是文档里的一句话。

#### Scenario: 响应含 created_at

- **WHEN** 调用 `GET /api/trades`
- **THEN** 每条交易都含 `created_at` 字段

#### Scenario: 端点描述写明局限

- **WHEN** 读取 OpenAPI schema 中该端点的 description
- **THEN** 其中说明 `created_at` 是插入顺序而非成交顺序

### Requirement: 流水支持按 ticker 与 account 过滤

`GET /api/trades` SHALL 接受可选的 `ticker` 与 `account` 查询参数，两者可单独使用也可组合使用。

`ticker` 命中多个账户时 SHALL 返回全部匹配的交易，SHALL NOT 返回 400。
这与 `PATCH /api/positions/{ticker}` 的行为**故意相反**：那里必须落到唯一
一个 lot 才能写入，歧义是错误；这里是列表筛选，多账户命中是正常结果。

`account` 指向不存在的账户时 SHALL 返回 `[]`，SHALL NOT 返回 400 或 404。

#### Scenario: 按 ticker 过滤命中多个账户

- **WHEN** KWEB 在 Chase 与 Fidelity 都有交易，调用 `?ticker=KWEB`
- **THEN** 返回两个账户的全部 KWEB 交易，状态码 200

#### Scenario: 按 account 过滤

- **WHEN** 调用 `?account=Chase`
- **THEN** 只返回 Chase 账户下的交易

#### Scenario: ticker 与 account 组合

- **WHEN** 调用 `?ticker=KWEB&account=Fidelity`
- **THEN** 只返回 Fidelity 账户下的 KWEB 交易

#### Scenario: 不存在的账户返回空列表

- **WHEN** 调用 `?account=NoSuchAccount`
- **THEN** 返回 `[]`，状态码 200

### Requirement: 流水支持按日期区间过滤，两端都闭

`GET /api/trades` SHALL 接受可选的 `from` 与 `to` 查询参数，按 `trade_date` 过滤，且两端都为闭区间。

`from` 与 `to` SHALL 声明为 `str` 类型并在 service 层解析。声明为 Pydantic
的 `date` 会在进入函数体之前拒绝非法值并返回 **422**，而本 API 的约定是
非法取值答 **400**。

非法日期字符串 SHALL 返回 **400**，且 SHALL NOT 返回 422。

`from` 晚于 `to` 时 SHALL 返回 **400**，SHALL NOT 返回空列表 —— 倒置区间
几乎必然是调用方把两个参数写反了，返回 `[]` 会让它得出「这段时间没有交易」
的错误结论。

#### Scenario: 区间包含边界当天

- **WHEN** 存在 2026-03-31 的交易，调用 `?from=2026-01-01&to=2026-03-31`
- **THEN** 该笔交易包含在结果中

#### Scenario: 只给 from

- **WHEN** 调用 `?from=2026-01-01`
- **THEN** 返回该日期及之后的全部交易

#### Scenario: 非法日期返回 400 而非 422

- **WHEN** 调用 `?from=not-a-date`
- **THEN** 返回 400，且状态码不是 422

#### Scenario: 倒置区间返回 400

- **WHEN** 调用 `?from=2026-06-01&to=2026-01-01`
- **THEN** 返回 400，而不是空列表

### Requirement: 每条流水带服务端算好的金额

`GET /api/trades` SHALL 为每条交易返回 `gross_amount` 与 `net_amount` 两个服务端计算的金额字段。

`gross_amount` SHALL 等于 `shares × price`，不含手续费。

`net_amount` 在 `action` 为 `buy` 时 SHALL 等于 `shares × price + fees`，
在 `action` 为 `sell` 时 SHALL 等于 `shares × price - fees`。

两者 SHALL 均为无符号量值，买卖都为正，方向由 `action` 承载 —— 它们不是
现金流方向，把一列 `net_amount` 相加不构成净现金流。

手续费的符号约定只在服务端实现一次，避免控制台、MCP 调用方与
`realized-pnl` 各写一遍且其中某处写反。

#### Scenario: 买入的金额口径

- **WHEN** 一笔 buy 100 股 @ 50，fees 5
- **THEN** `gross_amount` 为 5000，`net_amount` 为 5005

#### Scenario: 卖出的金额口径

- **WHEN** 一笔 sell 100 股 @ 60，fees 5
- **THEN** `gross_amount` 为 6000，`net_amount` 为 5995

#### Scenario: 零手续费时两者相等

- **WHEN** 一笔 fees 为 0 的交易
- **THEN** `gross_amount` 与 `net_amount` 相等

### Requirement: 流水返回全部交易，不按 lot 状态过滤

`GET /api/trades` SHALL 返回已平仓 lot 下的交易，SHALL NOT 提供按 lot 状态过滤的参数。

这与 `GET /api/positions` 的默认行为**故意相反**：那里默认只返回 `active`，
因为平仓的 lot 对当前市值没有贡献。流水是历史 —— 平掉的仓位恰恰是报税与
复盘时最需要看的部分。

`GET /api/trades` SHALL NOT 设置返回条数上限，返回全部匹配的交易。

#### Scenario: 已平仓 lot 的交易照常返回

- **WHEN** 某 lot 已 `closed`，调用 `GET /api/trades`
- **THEN** 该 lot 下的买入与卖出记录都在结果中

### Requirement: 流水响应形状与空结果

`GET /api/trades` SHALL 为每条交易返回 `id`、`ticker`、`account`、`action`、`shares`、`price`、`fees`、`trade_date`、`note`、`created_at`、`gross_amount`、`net_amount`。

`ticker` 与 `account` SHALL 由 JOIN 得出，取自 `lots.ticker` 与
`accounts.name`。

响应 SHALL NOT 包含 `lot_id`。整个 API 从不把 lot 的 UUID 交出去，
`(ticker, account)` 已唯一确定一个 lot。

无匹配交易时 SHALL 返回 `[]` 并附状态码 200，SHALL NOT 返回 404。

#### Scenario: 空库返回空列表

- **WHEN** 该用户没有任何交易，调用 `GET /api/trades`
- **THEN** 返回 `[]`，状态码 200

#### Scenario: 响应不含 lot_id

- **WHEN** 调用 `GET /api/trades`
- **THEN** 每条交易都不含 `lot_id` 字段

### Requirement: 流水端点需要认证且不触发外部调用

`GET /api/trades` SHALL 依赖 `app.auth.get_current_user_id`，在 `Authorization` 头缺失或 JWT 无效时返回 401。

该端点 SHALL NOT 发起任何外部网络调用 —— 流水完全来自数据库，与定价无关。

#### Scenario: 无 token 返回 401

- **WHEN** 不带 `Authorization` 头调用 `GET /api/trades`
- **THEN** 返回 401

#### Scenario: 无效 token 返回 401

- **WHEN** 带一枚用错误密钥签发的 token 调用
- **THEN** 返回 401

#### Scenario: 不触发 yfinance

- **WHEN** 在 `yfinance` 被 patch 成一旦调用即失败的前提下调用 `GET /api/trades`
- **THEN** 正常返回结果

### Requirement: 流水读取经 MCP 暴露

`GET /api/trades` SHALL 以 `operation_id="get_trades"` 出现在 `TARGET_OPERATIONS` 中，成为白名单里第 10 个工具。

`/health` SHALL 仍不在白名单中。

本项目 SHALL 为该工具提供一条真正 `tools/call` 的测试用例 —— 只断言
`tools/list` 不够：`record_prices` 曾经列得出来但每次调用必然 422。

#### Scenario: tools/list 含 get_trades

- **WHEN** 通过 MCP 调 `tools/list`
- **THEN** 工具清单含 `get_trades`，共 10 个，且不含 `/health`

#### Scenario: 经 MCP 真实调用成功

- **WHEN** 通过 MCP `tools/call` 调用 `get_trades`
- **THEN** 返回该用户的交易流水，不是 422

### Requirement: 流水支持按买卖方向过滤

`GET /api/trades` SHALL 接受可选的 `action` 查询参数，取值为 `buy` 或 `sell`，并 SHALL 与既有的 `ticker` / `account` / `from` / `to` 以 AND 组合。

省略该参数时行为 SHALL 与本需求引入之前完全一致 —— 返回全部方向。
「省略」与「传入某个值」是两件事，不得让缺省被当作某个默认方向。

取值不是 `buy` 或 `sell` 时 SHALL 返回 **400**，SHALL NOT 返回 422。
因此该参数 SHALL 声明为 `str` 而非枚举或 `Literal`：声明成强类型会让 Pydantic
在**进入处理函数之前**就拒绝并返回 422 与它自己的错误结构，而这个 API 对不认识
的取值一律答 400，处理函数里的 `except ValueError` 根本没机会跑。校验 SHALL 在
service 层进行并抛 `ValueError`。

取值 SHALL 大小写敏感地匹配小写 `buy` / `sell`，与 `TradeAction` 枚举的成员值
一致。`BUY`、`Buy` 等 SHALL 被拒绝 —— 放宽会让 API 与它自己的枚举之间出现两套
规则，而写入侧（`record_trade`）并不接受这些形式。

#### Scenario: 只看买入

- **WHEN** 调用 `?action=buy`
- **THEN** 返回的每一条 `action` 均为 `buy`，状态码 200

#### Scenario: 只看卖出

- **WHEN** 调用 `?action=sell`
- **THEN** 返回的每一条 `action` 均为 `sell`，状态码 200

#### Scenario: 省略时返回全部方向

- **WHEN** 不传 `action`
- **THEN** 买入与卖出都在结果中，与引入该参数之前一致

#### Scenario: 与其他过滤条件组合

- **WHEN** 调用 `?account=Chase&action=sell`
- **THEN** 只返回 Chase 账户下的卖出交易

#### Scenario: 取值非法返回 400 而不是 422

- **WHEN** 调用 `?action=nonsense`
- **THEN** 状态码为 **400**，且**不是 422**

#### Scenario: 大写形式被拒绝

- **WHEN** 调用 `?action=BUY`
- **THEN** 状态码为 400

#### Scenario: 该维度不改变排序

- **WHEN** 以 `?action=buy` 调用
- **THEN** 结果仍按 `trade_date` 倒序、同日按 `created_at` 倒序，
  与不带该参数时的相对顺序一致

### Requirement: 方向过滤经 MCP 暴露

`get_trades` 的 MCP 工具描述 SHALL 说明 `action` 参数及其取值，使调用方无需读取 OpenAPI 即可知道该维度存在。

`TARGET_OPERATIONS` SHALL NOT 因此变化 —— 这是既有工具新增一个参数，不是新工具。

#### Scenario: 描述中提及该参数

- **WHEN** 通过 MCP 请求 `tools/list`
- **THEN** `get_trades` 的描述中出现 `action` 及取值 `buy` / `sell`

#### Scenario: 经 MCP 真正调用一次

- **WHEN** 通过 MCP `tools/call` 以 `{"action": "buy"}` 调用 `get_trades`
- **THEN** 返回成功，且结果只含买入

### Requirement: 卖出时记录当时的每股成本基准

`record_trade` 记录一笔卖出时 SHALL 把该 lot 当时的 `avg_cost` 写入该交易行的 `cost_basis_per_share`。

买入行的 `cost_basis_per_share` SHALL 恒为 `NULL` —— 给一笔买入记「成本基准」在语义上是重复的（它就是 `price`），而一个恒等于另一列的列迟早会分叉。

卖出 SHALL NOT 改变 `lot.avg_cost`（均价法下卖出不影响单位成本），因此对同一 lot 的连续两笔卖出 SHALL 记下相同的成本基准。

本次改动之前写入的交易行 SHALL 保持 `NULL`，不做任何回填。

#### Scenario: 买入后卖出

- **WHEN** 以 60.00 买入 20 股，随后卖出 5 股
- **THEN** 该卖出行的 `cost_basis_per_share` 为 `60.00`

#### Scenario: 多次买入后卖出取加权平均

- **WHEN** 以 10.00 买入 10 股、以 20.00 买入 10 股，随后卖出 5 股
- **THEN** 该卖出行的 `cost_basis_per_share` 为 `15.00`，而不是最后一次买入价 `20.00`

#### Scenario: 连续两笔卖出的成本基准相同

- **WHEN** 买入后先卖 5 股、再卖 5 股
- **THEN** 两行的 `cost_basis_per_share` 相同

#### Scenario: 买入行不带成本基准

- **WHEN** 记录一笔买入
- **THEN** 该行的 `cost_basis_per_share` 为 `null`，且**不是** `0`

### Requirement: 成本基准不可信时拒绝记录卖出

`record_trade` SHALL 在 `lot.avg_cost` 不是正数（`None`、`0`、负数或非有限值）时拒绝记录卖出，抛出 `ValueError`，由 router 转为 **400**。

SHALL NOT 返回 422 —— 这是取值/状态问题不是结构问题；因此该校验 SHALL 在 service 层进行，而不是交给 Pydantic 的类型系统。

错误信息 SHALL 逐字包含参数名 `cost_basis_per_share`，并说明它的含义是**每股**取得成本。调用方是 MCP 上的语言模型，这段文字 SHALL 让它一次就能改对，而不是猜。

这条存在的理由：`scripts/migrate_from_markdown.py` 直接写 `lots` 与 `trades`、不经 `record_trade`，从那条路进来的 lot 不受这个不变式保护 —— 库里现有 12 个 `avg_cost = 0` 的 lot。若不拒绝，成本基准会记成 0，已实现盈亏等于全部卖出所得，界面上是一笔巨额假盈利：数字合理、配色是绿的、没有任何东西变红。

#### Scenario: 无成本基准的 lot 上卖出被拒

- **WHEN** 对一个 `avg_cost = 0` 的 lot 记录卖出，且未提供 `cost_basis_per_share`
- **THEN** 返回 **400**，且状态码**不是** 422

#### Scenario: 错误信息足以让调用方改对

- **WHEN** 上述请求被拒
- **THEN** 错误信息中出现字符串 `cost_basis_per_share`

#### Scenario: 被拒时不留下任何写入

- **WHEN** 上述请求被拒
- **THEN** `trades` 表没有新增行，且该 lot 的 `current_shares` 未改变

### Requirement: 补救参数只在缺口存在时被接受

`record_trade` SHALL 接受可选的 `cost_basis_per_share`，用于补上缺失的成本基准。

被接受时它 SHALL 同时做两件事：写入该笔卖出的 `cost_basis_per_share`，**并写回 `lot.avg_cost`**。

它 SHALL 仅在 `lot.avg_cost` 不是正数时被接受。lot 已有有效成本基准时提供该参数 SHALL 返回 **400**，且 `lot.avg_cost` SHALL NOT 被修改 —— 这个参数是补缺口用的，不是覆盖已有成本基准的通道。

`action` 为 `buy` 时提供该参数 SHALL 返回 **400**。买入没有成本基准这个概念；静默忽略正是本仓库记过的 `extra="ignore"` 失败形态。

取值 SHALL 为有限的正数。非正数或 `NaN` / `inf` SHALL 返回 **400**，校验 SHALL 使用 `math.isfinite()` —— `float('nan') <= 0` 恒为 `False`，朴素的正数检查拦不住 `NaN`。

#### Scenario: 补上缺口后卖出成功

- **WHEN** 对 `avg_cost = 0` 的 lot 带 `cost_basis_per_share=28.11` 记录卖出
- **THEN** 返回 201，该行的 `cost_basis_per_share` 为 `28.11`，且该 lot 的 `avg_cost` 被写成 `28.11`

#### Scenario: lot 已有成本时提供该参数被拒且不改动

- **WHEN** 对一个 `avg_cost = 60.00` 的 lot 带 `cost_basis_per_share=1.00` 记录卖出
- **THEN** 返回 **400**，且该 lot 的 `avg_cost` 仍为 `60.00`（断言读自数据库，不只看状态码）

#### Scenario: 买入时提供该参数被拒

- **WHEN** 以 `action="buy"` 记录交易并提供 `cost_basis_per_share`
- **THEN** 返回 **400**

#### Scenario: NaN 被拦下

- **WHEN** 提供 `cost_basis_per_share` 为 `NaN` 或 `inf` 或负数
- **THEN** 返回 **400**，且没有任何行被写入

### Requirement: 交易请求模型拒绝未知字段

`POST /api/trades` 的请求模型 SHALL 配置 `extra="forbid"`，未知字段 SHALL 返回 **422**。

它现在没有这项配置。往一个 `extra="ignore"` 的模型上新增可选字段，拼错的参数名（如 `cost_basis_pershare`）会在**进入处理函数之前**被丢弃：在 lot 成本完好时返回 **201 而值从未写入**。这是 MCP 上最坏的失败形态 —— 模型看到成功，永远不会重试。

未知键属**结构错误**答 422，取值非法仍答 400，两者 SHALL NOT 混同。

#### Scenario: 拼错的字段名被拒

- **WHEN** 请求体含 `cost_basis_pershare`（少一个下划线）
- **THEN** 返回 **422**，且状态码**不是** 201

#### Scenario: 已有字段不受影响

- **WHEN** 用本次改动之前的合法请求体记录一笔交易
- **THEN** 行为与改动前完全一致

### Requirement: 流水返回成本基准与已实现盈亏

`GET /api/trades` SHALL 为每条交易返回 `cost_basis_per_share` 与派生的 `realized_pnl`。

`realized_pnl` SHALL 在服务端按下式算出，而不是落库：

```
realized_pnl = (price × shares − fees) − (cost_basis_per_share × shares)
```

成本基准 SHALL NOT 含买入手续费 —— 与 `avg_cost` / `PositionOut.cost_basis` 的既有口径一致，未实现盈亏就是这么算的。买入手续费不进成本不是因为它不该进，而是它已经无法按股摊回，硬摊会造一个数据里没有的数。

`cost_basis_per_share` 为 `NULL` 时，`realized_pnl` SHALL 为 `null`，SHALL NOT 为 `0` —— 「这笔没有成本记录」与「这笔不赚不赔」是两回事。

#### Scenario: 有成本基准的卖出

- **WHEN** 某卖出行 `shares=20`、`price=150.00`、`fees=0`、`cost_basis_per_share=60.00`
- **THEN** `realized_pnl` 为 `1800.00`

#### Scenario: 手续费冲减所得

- **WHEN** 同上但 `fees=10.00`
- **THEN** `realized_pnl` 为 `1790.00`

#### Scenario: 无成本记录的行

- **WHEN** 某行的 `cost_basis_per_share` 为 `null`
- **THEN** `realized_pnl` 为 `null`，且**不是** `0`

#### Scenario: 买入行

- **WHEN** 某行是买入
- **THEN** `cost_basis_per_share` 与 `realized_pnl` 均为 `null`

### Requirement: 补救参数经 MCP 暴露

`record_trade` 的 MCP 工具描述 SHALL 说明 `cost_basis_per_share` 的用途与适用条件，使调用方在收到 400 之前就知道这条出路存在。

`TARGET_OPERATIONS` SHALL NOT 因此变化 —— 这是既有工具新增一个参数，不是新工具。

#### Scenario: 描述中提及该参数

- **WHEN** 通过 MCP 请求 `tools/list`
- **THEN** `record_trade` 的描述中出现 `cost_basis_per_share`

#### Scenario: 经 MCP 真正调用一次

- **WHEN** 通过 MCP `tools/call` 对一个无成本基准的 lot 带 `cost_basis_per_share` 调用 `record_trade`
- **THEN** 返回成功，而不是 422

#### Scenario: 工具数量不变

- **WHEN** 检查 `TARGET_OPERATIONS`
- **THEN** 仍为 10 项

### Requirement: 每个成本基准都带来源标注

`trades` SHALL 增加 `cost_basis_source` 列，取值 SHALL 限于 `recorded`、`replayed`、`unwound`、`imported` 四者之一。

`cost_basis_per_share` 与 `cost_basis_source` SHALL 同生同灭 —— 两者要么都为 `NULL`，要么都非 `NULL`。该不变式 SHALL 由数据库 CHECK 约束表达，理由与 `0004` 那条一致：`scripts/` 下的直接写入绕过 service，约束是覆盖那条路径的唯一手段。

四个取值的含义 SHALL 是：

| 值 | 含义 |
|---|---|
| `recorded` | 卖出发生时由 `record_trade` 当场记下 —— 最可信的一类 |
| `replayed` | 从库内流水前向回放算出，可从数据库复算 |
| `unwound` | 从今天的 `avg_cost` 倒推 —— **估算值** |
| `imported` | 取自 `positions.md`，**是券商的 FIFO 口径，不是本应用的均价法口径** |

这一列存在的理由不是记账，是**让「这个数有多硬」可被查询**：回填之后同一列里
会同时躺着精确值、估算值和外部口径的值，不标来源的话它们长得一模一样。

#### Scenario: 取值受限

- **WHEN** 试图写入 `cost_basis_source = 'guessed'`
- **THEN** 数据库拒绝该写入

#### Scenario: 有基准必有来源

- **WHEN** 试图写入 `cost_basis_per_share = 60.0` 而 `cost_basis_source` 为 `NULL`
- **THEN** 数据库拒绝该写入

#### Scenario: 有来源必有基准

- **WHEN** 试图写入 `cost_basis_source = 'replayed'` 而 `cost_basis_per_share` 为 `NULL`
- **THEN** 数据库拒绝该写入

#### Scenario: 两者皆空是合法的

- **WHEN** 记录一笔买入，或写入一笔本次改动之前的历史卖出
- **THEN** 两列均为 `NULL`，写入成功

### Requirement: 当场记下的成本基准标为 recorded

`record_trade` 记录一笔卖出时 SHALL 在写入 `cost_basis_per_share` 的同时写入 `cost_basis_source = 'recorded'`。

买入行的两列 SHALL 均为 `NULL`。

#### Scenario: 卖出带上来源

- **WHEN** 经 `record_trade` 记录一笔卖出
- **THEN** 该行的 `cost_basis_source` 为 `recorded`

#### Scenario: 买入两列皆空

- **WHEN** 经 `record_trade` 记录一笔买入
- **THEN** 该行的 `cost_basis_per_share` 与 `cost_basis_source` 均为 `NULL`

### Requirement: 回放算出历史卖出当时的均价成本

系统 SHALL 提供一个纯函数：给定一个 lot 的起始股数、起始每股成本与按时间排序的流水，返回每笔卖出**在其发生时刻**的均价成本。

算法 SHALL 是均价法：买入按加权平均更新单位成本，**卖出不改变单位成本**。

该函数 SHALL NOT 读取数据库 —— 它只接受传入的序列，这样它的用例可以把序列写成字面量，不因生产数据变化而变红。

#### Scenario: 卖出之后再无买入时等于今天的 avg_cost

- **WHEN** 某 lot 在该笔卖出之后没有任何买入
- **THEN** 回放给出的值等于 `lot.avg_cost`

#### Scenario: 卖出之后有买入时与今天的 avg_cost 不同

- **WHEN** 以 `TQQQ` 的真实序列回放（4 笔买入、07-13 卖出 85 股、07-15 再买 50 股）
- **THEN** 07-13 那笔的成本基准为 `45.6698`，而该 lot 今天的 `avg_cost` 是另一个值

#### Scenario: 卖出不改变单位成本

- **WHEN** 同一 lot 上连续两笔卖出、其间没有买入
- **THEN** 两笔的成本基准相同

### Requirement: 倒推年初成本，并自证自洽

对于卖出发生在该 lot 当年首次买入之前的情形，系统 SHALL 提供一个倒推函数：设年初每股成本为未知数，按均价法走完全部流水，令末态单位成本等于库中记录的 `avg_cost`，解出该未知数。

解出的值 SHALL 通过**自洽性检验**：按该 lot 的流水前向回放，末态股数 SHALL 复现库中的 `current_shares`。检验不通过时 SHALL 拒绝给出值而非返回一个未经检验的数。

**末态单位成本不在检验之列，因为那一项恒真。** 单位成本对未知数是仿射的，解出再代回必然复现任何给定的目标值；唯一破坏仿射性的情形（持仓在流水中途归零，此后未知数不再影响任何东西）由「未知数无影响」那条更早拦下。一个不可能失败的检验会暗示一层并不存在的保护，且没有任何测试能约束它 —— 因此它 SHALL NOT 被实现。可检验的那一半是股数，见上。

用该函数得到的成本基准 SHALL 标为 `unwound`。

**它是估算值，spec 必须说明为什么**：库中的 `avg_cost` 来自券商，而券商按 FIFO 记账；用均价法的算术去倒推一个 FIFO 产生的数字，得到的值不对应任何真实事物 —— 它只是「在均价法世界里，什么样的年初成本会算出券商那个数字」。所有者在知情后选择使用它。将来对账对不上时，第一个该查的就是标为 `unwound` 的行。

#### Scenario: 倒推 EBAY 的年初成本

- **WHEN** 以 `EBAY` 的真实序列（03-02 卖 213 股、03-17 买入 190 股、其后四笔卖出）与末态 `avg_cost = 65.00` 倒推
- **THEN** 解出的年初成本为 `63.1492`（4 位小数），且末态股数复现为 `2622`

#### Scenario: 自洽性检验不通过时不写入

- **WHEN** 用解出的值前向回放，末态 `avg_cost` 与库中不符
- **THEN** 该笔不被写入，并出现在对账输出的数据缺陷一节

### Requirement: 外部来源缺失或不完整时停住

从 `positions.md` 取成本基准的路径 SHALL 在文件不存在、解析行数不符预期、或按 `(ticker, 卖出日期)` 匹配到的笔数少于预期时 **报错退出且一行都不写**。

SHALL NOT 退化为「只做能做的部分」—— 静默降级之后，「补了 16 笔」与「补了 10 笔」在输出里长得一样，而没有人会去数。

匹配 SHALL 按 `(ticker, 卖出日期)` 进行，SHALL NOT 要求账户名相等，也 SHALL NOT 要求股数相等：`EOSE` 那笔在 `positions.md` 里记于并不存在的账户 `Both Roth`、股数 170 是两个账户的合计，而库中这一行是 `Roth IRA` 的 100 股，成本 `$7.95` 为两者共用。

#### Scenario: 文件缺失

- **WHEN** 指定的 `positions.md` 路径不存在
- **THEN** 脚本报错退出，`trades` 表没有任何行被修改

#### Scenario: 匹配数不足

- **WHEN** 按 `(ticker, 卖出日期)` 只匹配到 5 笔而非预期的 6 笔
- **THEN** 脚本报错退出并列出未匹配的行，而不是继续写入那 5 笔

#### Scenario: 账户名与股数不参与匹配

- **WHEN** 处理 `EOSE 2026-06-23`，`positions.md` 记账户 `Both Roth` / 170 股，库中为 `Roth IRA` / 100 股
- **THEN** 匹配成功，成本基准取 `7.95`，标为 `imported`

### Requirement: 回填只补空缺，绝不覆盖

回填 SHALL 只写入 `cost_basis_per_share IS NULL` 的行。

SHALL NOT 覆盖任何已有值 —— 尤其 SHALL NOT 覆盖 `recorded`，那是唯一在事发当时记下的、最可信的一类。

由此回填 SHALL 是幂等的：连续执行两次，第二次写入 0 行。

#### Scenario: 重复执行不产生变化

- **WHEN** 连续执行两次回填
- **THEN** 第二次写入 0 行

#### Scenario: 不覆盖当场记下的行

- **WHEN** 某笔卖出已带 `cost_basis_source = 'recorded'`
- **THEN** 回填之后该行的两列与执行前逐一相同

### Requirement: 对账输出在写入之前，且按原因分类

回填 SHALL 默认以 dry-run 运行：走完整条写入路径，然后 `rollback()`。真正写入 SHALL 需要显式开关。

对账输出 SHALL 在 `commit()` **之前**打印。`production-data-import` 的教训是「打印在写入之后 = 收据，不是检查」—— 那次判错时行已经进库了。

输出 SHALL 把以下三类**分开**列出，SHALL NOT 混为一类「异常」：

1. **将写入的**：逐笔给出 ticker、账户、日期、股数、成本基准、来源、算出的已实现盈亏
2. **保持 NULL 的**：逐笔，并注明两边都没有取得记录
3. **数据缺陷**，内部再分两类：
   - **流水不完整**：回放末态股数与 `lots.current_shares` 不符
   - **markdown 记了库里没有的平仓**：`OKLO` × 3（该 ticker 一个 lot 都没有）、`EOSE 2026-06-08`（`trades` 里没有对应卖出）

第三类的第二种尤其 SHALL NOT 被静默跳过：一个 markdown 行没对上任何卖出时，最自然的实现就是跳过它，而那恰好把「这个仓位整个没被导入」这件事藏起来。

#### Scenario: dry-run 不留下任何写入

- **WHEN** 以默认参数执行
- **THEN** 执行后所有历史卖出的 `cost_basis_per_share` 仍为 `NULL`

#### Scenario: dry-run 走完整条写入路径

- **WHEN** 以默认参数执行
- **THEN** `rollback()` 被调用时会话中确实存在待写对象 —— 一个「提前 return 什么都不做」的实现同样满足上一条，但不满足这一条

#### Scenario: 对账输出先于写入

- **WHEN** 以写入模式执行
- **THEN** 对账输出的产生早于 `commit()`

#### Scenario: 流水不完整被单列

- **WHEN** 处理 `MCHI | Roth IRA`
- **THEN** 它出现在数据缺陷一节，而不是「将写入」或「保持 NULL」

#### Scenario: 未匹配的 markdown 行被单列

- **WHEN** `OKLO` 的三行在库中找不到任何对应卖出
- **THEN** 它们出现在数据缺陷一节，而不是被静默忽略

### Requirement: 回填可整体撤销且不误伤

系统 SHALL 使回填结果可通过单条语句整体撤销，且 SHALL NOT 影响 `recorded` 的行：

```sql
update trades set cost_basis_per_share = null, cost_basis_source = null
where cost_basis_source in ('replayed','unwound','imported');
```

该语句 SHALL 同时出现在本 spec 与脚本的 docstring 中。系统 SHALL NOT 提供 `--undo` 开关 —— 那是一条平时不走、出事才走的代码路径，而本仓库已记录「结构上应该能工作和执行过一次是两回事」。

#### Scenario: 撤销后回到回填前

- **WHEN** 执行上述语句
- **THEN** 所有 `replayed` / `unwound` / `imported` 的行两列均回到 `NULL`

#### Scenario: 撤销不影响当场记下的行

- **WHEN** 执行上述语句
- **THEN** `cost_basis_source = 'recorded'` 的行未被改动

### Requirement: 成本基准的出处与来源是两个正交的维度

每条带成本基准的交易 SHALL 同时记录**来源**（哪种文件：`cost_basis_source`）
与**出处**（哪家券商：`cost_basis_broker`），两者分列存储。
`cost_basis_source` 的取值集合 SHALL 保持不变，三家券商共用 `broker_gl`。

把券商揉进来源枚举里，每加一家就要改一次 CHECK 约束，且会把已有行的语义改掉。
分列之后，加第四家券商只是多一个出处取值。而出处必须存在：三家的可信度实测
就不一样 —— Chase 的期限列可信、Fidelity 的全错、E*TRADE 没有 ——
对不上账时，第一件想知道的事就是这行来自哪家。

#### Scenario: 券商导入同时写两列
- **WHEN** 从某家券商的已实现报表修正一笔卖出的成本基准
- **THEN** 该行 `cost_basis_source` 为 `broker_gl`，`cost_basis_broker`
  为该券商的标识

#### Scenario: 出处与来源配对存在
- **WHEN** 任意一行的 `cost_basis_source` 为 `broker_gl`
- **THEN** 该行的 `cost_basis_broker` 不为 NULL

#### Scenario: 非券商来源不带出处
- **WHEN** 某行的 `cost_basis_source` 是 `recorded` / `replayed` /
  `unwound` / `imported` 之一
- **THEN** 该行的 `cost_basis_broker` 为 NULL

#### Scenario: 既有的券商行被回填出处
- **WHEN** 迁移执行完毕
- **THEN** 迁移前就存在的 `broker_gl` 行全部带上其来源券商的标识，
  库中不存在 `cost_basis_source = 'broker_gl'` 而 `cost_basis_broker`
  为 NULL 的行

### Requirement: 券商口径的长短期已实现分列存储，且不与本库口径相加

交易 SHALL 可记录券商报表上的短期与长期已实现金额两列，
且这两列 SHALL 被标注为**券商口径**——它们**不**等于本库算出的已实现，
两者**不得**在任何聚合或界面上相加。

券商的拆分是对**它自己的**所得与成本算的：Chase 四笔的「短期 + 长期」
恰好等于它自己的「所得 − 成本」，分毫不差。而本库的已实现用本库的价、
股数与费用，两边股数就对不齐 —— `DIS` 在 Chase 是 40.9551 股，
本库流水回放到 40.6873 股。两个数摆在一起会看起来该加出第三个数，而加不出来。

#### Scenario: 券商拆分写入且与本库已实现分开
- **WHEN** 从券商报表导入一笔同时含短期与长期批次的卖出
- **THEN** 两列各自写入券商报表上的金额，
  且该交易由本库价格与成本算出的已实现不因此改变

#### Scenario: 券商无期限拆分时两列留空
- **WHEN** 券商报表不提供可信的期限拆分（如 E*TRADE 无该列、
  或 Fidelity 的列被判定为不可信）
- **THEN** 两列为 NULL —— 缺失不得写成 0，0 是一个会参与求和的值

#### Scenario: 两列可空且不改变既有行为
- **WHEN** 一笔卖出没有任何券商拆分数据
- **THEN** 该交易的成本基准、已实现盈亏与来源标注与新增这两列之前完全一致

### Requirement: 分类缺失不得阻止一笔成交被记录

`record_trade` SHALL NOT 因为 ticker 尚未定桶而拒绝记录交易。

成交是**事实**，分类是**注解**。把后者摆在前者之上，会让一个真实发生的买入
因为一个尚未填写的分类而进不了库，而成交是不可推迟的。

`record_trade` 也 SHALL NOT 顺手为该 ticker 创建一行桶记录（哪怕桶留空）——
那是本仓库反复出现的形状：字段建好了、写入路径不管、然后没有人发现它永远是空的
（`lots.opening_*` 与 `lots.stock_type` 各一次）。未分类的可见性由界面承担。

#### Scenario: 买一个未定桶的新 ticker

- **WHEN** 对一个不在桶表中的 ticker 记一笔买入
- **THEN** 交易与 lot 照常写入，不报错

#### Scenario: 不顺手建桶记录

- **WHEN** 同上
- **THEN** 桶表中不会出现该 ticker 的新行

### Requirement: 交易页分页，且切片发生在全部过滤之后

交易页 SHALL 分页呈现流水，每页行数从 `50` / `100` / `200` 中取，默认 `50`。

切片 SHALL 是流水处理的**最后一步** —— 顺序是后端过滤（`action` / `account` /
`from` / `to` / `ticker`）、再前端桶过滤、最后切片。任何在过滤之前的切片
都会让每页行数随桶条件变动、页码与总数一起失真。

分页状态 SHALL 落在 URL 上（`page` 从 1 起、`per`），页面 SHALL 保持
Server Component，SHALL NOT 为分页引入客户端组件。

界面 SHALL 写出当前区间与总数（形如「第 1–50 笔，共 128 笔」），
SHALL NOT 只显示页码 —— 只有页码时读者无从判断自己看到了多少。

SHALL NOT 提供「全部」这一档。那正是分页要取代的路径，
把它摆成一个选项等于把慢路径做成默认之外的一次点击。

#### Scenario: 默认只渲染第一页

- **WHEN** 流水有 128 笔，访问 `/trades` 且 URL 未带 `page` 与 `per`
- **THEN** 页面渲染 50 行
- **AND** 写出「第 1–50 笔，共 128 笔」

#### Scenario: 桶过滤改变的是总数与页数，不是每页行数

- **WHEN** 128 笔中有 60 笔属于某个桶，访问 `?bucket=broad&per=50`
- **THEN** 第一页渲染 50 行，总数写作 60，共 2 页
- **AND** 第二页渲染 10 行

#### Scenario: 每页档位可改

- **WHEN** 访问 `?per=100`
- **THEN** 页面渲染 100 行，共 2 页

### Requirement: 改变任何过滤条件都把页码复位到第一页

任何过滤控件产生的链接 SHALL NOT 携带原有的 `page`。

不复位会让「筛选后落在一个不存在的页」成为常态：在第 7 页上点一个把结果
收窄到 20 行的条件，得到的是一张空表，而它读起来像「这个条件没有匹配」。

#### Scenario: 在第三页上换桶

- **WHEN** 当前 URL 是 `?page=3&per=50`，点击某个桶芯片
- **THEN** 目标链接不含 `page`
- **AND** 页面显示该桶的第一页

#### Scenario: 在第三页上换账户

- **WHEN** 当前 URL 是 `?page=3&per=50`，点击某个账户
- **THEN** 目标链接不含 `page`，但其余条件原样保留

### Requirement: 非法的分页参数被丢弃并说明，页面照常出数据

`page` 与 `per` 取值非法时，页面 SHALL 丢弃该条件、照常渲染数据，
并在过滤栏写出哪个条件被忽略。

`per` SHALL 只接受档位白名单里的值。`per=9999` 是一个**被丢弃的条件**，
不是「一页显示 9999 行」—— 否则手敲一个 URL 就能绕过分页本身。

`page` 超出实际页数时 SHALL 回到第一页并说明，SHALL NOT 渲染空表。
空表与「这个条件没有匹配」在屏幕上完全一样。

页面 SHALL NOT 因为这些取值抛错。它是 Server Component，抛错会变成
`error.tsx`，而一个手敲的 URL 不该有这个代价。

#### Scenario: 页码越界

- **WHEN** 流水共 3 页，访问 `?page=99`
- **THEN** 渲染第一页，并写出该条件被忽略
- **AND** 页面不是错误页

#### Scenario: 每页行数不在白名单

- **WHEN** 访问 `?per=9999`
- **THEN** 按默认的 50 渲染，并写出该条件被忽略
- **AND** 页面上不出现 9999 行

#### Scenario: 非数字

- **WHEN** 访问 `?page=abc`
- **THEN** 渲染第一页，并写出该条件被忽略

### Requirement: 交易页支持按桶过滤，且桶来自全部 lot 而非活跃持仓

交易页 SHALL 提供按桶过滤，URL 键为 `bucket`。

ticker→bucket 的映射 SHALL 覆盖流水里出现的**每一个** ticker，
因此 SHALL 取自 `status=all` 的 lot，SHALL NOT 取自默认的活跃持仓。
一个已经卖光的 ticker 没有活跃持仓，但它的交易仍在流水里 ——
按活跃持仓建映射会把这些行报成「未分类」，而它们其实是有桶的。

桶过滤 SHALL 在前端进行。桶按 ticker 存（`ticker_buckets`），
而交易行只带 `lot_id`，后端今天筛不了它；把它放到后端分页之后
会让每页行数不定（见「切片发生在全部过滤之后」）。

#### Scenario: 卖光的 ticker 仍归入它的桶

- **WHEN** 某 ticker 已全部卖出（无活跃 lot）且它被分在 `broad`
- **AND** 访问 `?bucket=broad`
- **THEN** 该 ticker 的历史交易出现在结果中
- **AND** 它不出现在「未分类」下

#### Scenario: 桶筛出的行数与桶页一致

- **WHEN** 按某个桶过滤
- **THEN** 结果里每一行的 ticker 都属于该桶

### Requirement: 未分类作为桶过滤的一项存在，但没有未分类时整项消失

桶过滤 SHALL 提供「未分类」一项，用以筛出没有桶的 ticker 的交易。

流水里不存在未分类的 ticker 时，该项 SHALL NOT 出现 —— 恒显示的
`0 个未分类` 读起来像一条要去做的事，而不是一个已经为空的筛选条件。

#### Scenario: 存在未分类时列出

- **WHEN** 流水里有 2 个 ticker 没有桶
- **THEN** 桶过滤里出现「未分类」一项

#### Scenario: 全部已分类时不出现

- **WHEN** 流水里每个 ticker 都有桶
- **THEN** 桶过滤里不出现「未分类」，也不出现计数为 0 的该项

### Requirement: 年份过滤是日期区间的预设，不引入第二个键

交易页 SHALL 提供按年份过滤，且该过滤 SHALL 写入既有的 `from` / `to`，
SHALL NOT 引入 `year` 之类的第二个键。

两个键表达同一件事时，必须回答「`year=2025&from=2026-03-01` 谁赢」，
而任何答案都会在某个入口上是错的。年份选中态 SHALL 由 `from` / `to` 反推。

列出哪些年份 SHALL 由手上的流水派生（出现过交易的年份，倒序），
SHALL NOT 写死 —— 写死的列表会在下一个元旦悄悄少一项，而没有任何东西会报警。

#### Scenario: 点年份写入区间

- **WHEN** 点击 2025
- **THEN** 目标链接是 `from=2025-01-01` 与 `to=2025-12-31`
- **AND** 链接里不出现 `year`

#### Scenario: 手填的跨年区间不高亮任何年份

- **WHEN** URL 是 `?from=2025-06-01&to=2026-03-01`
- **THEN** 没有年份芯片处于选中态

#### Scenario: 年份列表来自数据

- **WHEN** 流水里最早的交易在 2024 年
- **THEN** 年份芯片列出 2024 及其后每一年，倒序

### Requirement: 交易页提供按代码搜索，且不引入客户端组件

交易页 SHALL 提供 ticker 搜索控件，写入既有的 `ticker` 查询参数。

该控件 SHALL 是一个 GET form，与既有的两个日期框同形态。
这一页的每个控件今天都是链接或 GET form，页面因此保持 Server Component；
搜索框没有理由成为第一个客户端组件。

#### Scenario: 提交搜索

- **WHEN** 在搜索框输入 `KWEB` 并提交
- **THEN** URL 带上 `ticker=KWEB`
- **AND** 其余过滤条件原样保留

### Requirement: trades 表带上支撑排序与关联的索引

`supabase/migrations/` SHALL 新增一个 migration，为 `trades` 建立
覆盖默认排序（`trade_date` 降序，`created_at` 降序作为稳定次序）
与 `lot_id` 关联的索引。

这不是顺带的优化，而是分页的前置条件：没有索引时，
`ORDER BY trade_date DESC` 不分页只排一次，而分页会**每翻一页排一次**。

migration SHALL 附一个可反复执行的验证脚本，
且 SHALL 在合并前对真实库跑过一次再回滚。

#### Scenario: 索引存在

- **WHEN** 对已执行 migration 的库查询 `pg_indexes`
- **THEN** `trades` 上存在覆盖 `(trade_date desc, created_at desc)` 的索引
- **AND** 存在覆盖 `lot_id` 的索引

#### Scenario: 验证脚本可重复执行

- **WHEN** 连续两次运行验证脚本
- **THEN** 两次都报告索引存在，且不修改任何数据

### Requirement: 后端分页的改判条件写在规格里，而不是留待发现

本轮的分页在前端切片，`GET /api/trades` 的请求与返回形状 SHALL 保持不变。

规格 SHALL 写明改判的触发条件：流水超过 2000 行或该端点响应超过 500KB
（先到先算）时，过滤与分页 SHALL **整套一起**下沉到后端。
分层混用（后端分页 + 前端桶过滤）SHALL NOT 作为中间状态存在。

下沉时的做法 SHALL 是叠加式的：可选的 `bucket` / `limit` / `offset` 查询参数，
总数走 `X-Total-Count` 响应头，`response_model` 不变 —— 把总数塞进响应体
换成信封会破坏 MCP 侧已有的调用。

无界查询的代价不会自己报警，所以触发条件必须是一个写下来的数，
而不是「以后觉得慢了再说」。

#### Scenario: 本轮不改端点

- **WHEN** 本轮改动合并后调用 `GET /api/trades`
- **THEN** 请求参数与响应形状与改动前完全一致
- **AND** MCP 的 `get_trades` 行为不变

### Requirement: 交易记录区分归属与现金买入

`trades` SHALL 带一个可空的 `kind` 列，取值仅 `rsu_vest`，NULL SHALL 表示现金交易，且流水响应 SHALL 带出该值。

今天 `trades.action` 只有 buy 与 sell，于是一笔 RSU 归属与一笔现金买入
**是同一种行**。任何把买入求和当作「我投入了多少钱」的读法都会高估 ——
实测高估的正是归属那几行的整笔市值，在当年买入合计里占相当一块。
改正之后当年净投入移动了，而**符号不变** ——
所以屏幕上没有任何东西会暴露它。

**为什么是一个列而不是继续读 `note`**：那 4 行的 `note` 里确实已经写着
`RSU vest 1/4` … `4/4`，但 note 是自由文本，`ilike '%rsu%'` 是一个
**会漂移的谓词**，而这个事实要被界面消费。

**枚举只放一个值。** 不预置 `espp` / `sell_to_cover` —— 真出现再加，
一个今天没有实例的取值只会让读者以为它被处理过。

#### Scenario: 两种取值都能存

- **WHEN** 记录一笔 `kind` 为 NULL 的买入与一笔 `kind` 为 `rsu_vest` 的买入
- **THEN** 两笔 SHALL 都被接受
- **AND** 流水响应 SHALL 分别带出 NULL 与 `rsu_vest`

#### Scenario: 未知取值被拒

- **WHEN** 记录一笔 `kind` 为 `espp` 的买入
- **THEN** 系统 SHALL 拒绝
- **AND** 既有列的取值 SHALL 不受影响

### Requirement: 归属回填在写入之前打印对账，且默认不写

回填脚本 SHALL 默认为 dry-run，SHALL 在提交之前打印将要修改的每一行，且 SHALL 只补空缺、SHALL NOT 覆盖已有取值。

**打印在写入之后是收据，不是检查。** 本仓库已为此付过一次代价：
账户与 `tax_type` 原本在 `commit()` 之后才打印，而 `tax_type` 建后不可改，
首次真跑时看到判错、行已经进库了。

**dry-run SHALL 走完整条写入路径再回滚。** 一个「提前 return、什么都不 add」
的假 dry-run 也能让「跑完行数仍为 0」通过 —— 本仓库探针证实过。
真正钉住它的是「回滚时会话里确实有待写对象」。

脚本 SHALL 在打印任何数字之前先打印 `trades` 的总行数 ——
本地与生产在这里不同，而这是判断连的是哪个库最便宜的证据。
**脚本自己的输出不能用来判定它写进了哪个库**，那正是待证的事。

#### Scenario: dry-run 之后库中没有变化，但会话里有待写对象

- **WHEN** 不带写入开关运行回填
- **THEN** 提交后的 `kind` 取值 SHALL 全部不变
- **AND** 回滚发生时会话中 SHALL 确实存在待写对象

#### Scenario: 已有取值不被覆盖

- **WHEN** 某行的 `kind` 已经是 `rsu_vest` 时再次运行回填
- **THEN** 该行 SHALL 被报为已标注
- **AND** SHALL NOT 计入待写行数

