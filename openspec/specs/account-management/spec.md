# account-management Specification

## Purpose

账户是持仓与交易的归属单位 —— `lots.account_id` 指向它，`record_trade` 按名称查它。
本 capability 负责账户的创建与列出：`tax_type` 在创建时固定、同名在同一 `user_id`
下唯一、`position_count` 只数 active lot，并经 REST 与 MCP 两条路径对等暴露。

它的存在首先是为了让一个全新的空库能被引导起来：在此之前 `record_trade` 会拒绝
任何不存在的账户，而账户没有任何创建入口，于是第一笔交易永远记不进去。

刻意不返回任何金额（市值 / 成本 / 盈亏）—— 见 `price-snapshot-store`。
## Requirements
### Requirement: 创建账户

系统 SHALL 提供 `POST /api/accounts`（`operation_id="create_account"`），接受
`{name, tax_type}`，在当前 `user_id` 下创建账户并返回 201 与完整账户对象
（`id` / `name` / `tax_type` / `created_at`）。该端点 SHALL 依赖
`app.auth.get_current_user_id` 解析 `user_id`；`Authorization` 头缺失或 JWT
无效时 SHALL 返回 401，且 SHALL NOT 写入任何数据。

#### Scenario: 成功创建

- **WHEN** 携带有效 token 的请求 POST `{"name": "Roth IRA", "tax_type": "tax_free"}`
- **THEN** 响应状态为 201，body 含 `id`（UUID 字符串）、`name` 为 `"Roth IRA"`、
  `tax_type` 为 `"tax_free"`、`created_at` 为时间戳
- **AND** 该账户以当前 token 的 `sub` claim 作为 `user_id` 落库

#### Scenario: 缺失 token

- **WHEN** 不带 `Authorization` 头 POST `/api/accounts`
- **THEN** 响应状态为 401
- **AND** 数据库中不新增任何 `accounts` 行

#### Scenario: 无效 token

- **WHEN** 带一个签名错误或 `aud` 不为 `authenticated` 的 token POST `/api/accounts`
- **THEN** 响应状态为 401
- **AND** 数据库中不新增任何 `accounts` 行

### Requirement: 同一用户下账户名唯一

系统 SHALL 在同一 `user_id` 下拒绝重复的账户 `name`，返回 400，`detail` 为一句
可直接展示给人看的话且包含冲突的名称。系统 SHALL NOT 返回 500，SHALL NOT 把
`IntegrityError` 或任何数据库约束文本透传给调用方。重名失败后系统 SHALL 回滚该
session，使同一 session 上的后续写入仍然可以成功。

#### Scenario: 重名被拒

- **WHEN** 当前 `user_id` 下已存在名为 `"Chase"` 的账户，再次 POST
  `{"name": "Chase", "tax_type": "taxable"}`
- **THEN** 响应状态为 400
- **AND** `detail` 中包含 `"Chase"`，且不含 `"IntegrityError"` / `"UNIQUE constraint"`

#### Scenario: 重名失败后 session 仍可用

- **WHEN** 一次重名创建返回 400 之后，在同一 session 上 POST
  `{"name": "Fidelity", "tax_type": "taxable"}`
- **THEN** 响应状态为 201，`"Fidelity"` 账户创建成功

#### Scenario: 不同 user_id 下同名可共存

- **WHEN** `user_id` 为 `u1` 时已存在 `"Chase"`，以 `user_id` 为 `u2` 的 token
  POST `{"name": "Chase", "tax_type": "taxable"}`
- **THEN** 响应状态为 201

### Requirement: tax_type 在创建时固定且取值受限

系统 SHALL 只接受 `tax_free` / `tax_deferred` / `taxable` 三个 `tax_type` 取值。
不合法取值 SHALL 返回 400（不是 422，不是 500），`detail` 中 SHALL 列出这三个
合法值。系统 SHALL NOT 提供任何修改已有账户 `tax_type` 的接口。

#### Scenario: 非法 tax_type

- **WHEN** POST `{"name": "X", "tax_type": "roth"}`
- **THEN** 响应状态为 400
- **AND** `detail` 中同时出现 `tax_free`、`tax_deferred`、`taxable`

#### Scenario: 三个合法值都被接受

- **WHEN** 分别以 `tax_free`、`tax_deferred`、`taxable` 创建三个不同名账户
- **THEN** 三次响应状态均为 201，且返回的 `tax_type` 与传入值一致

### Requirement: 列出账户

系统 SHALL 提供 `GET /api/accounts`（`operation_id="get_accounts"`），返回当前
`user_id` 的账户列表，按 `name` 升序排序，每项含
`id` / `name` / `tax_type` / `created_at` / `position_count`。列表为空时 SHALL
返回 `[]` 与 200，SHALL NOT 返回 404。该端点 SHALL 依赖
`app.auth.get_current_user_id`；`Authorization` 头缺失或 JWT 无效时 SHALL 返回 401。

#### Scenario: 按 name 排序返回

- **WHEN** 当前 `user_id` 下存在 `"Schwab"`、`"Chase"`、`"Fidelity"` 三个账户，
  GET `/api/accounts`
- **THEN** 响应状态为 200，返回三项，`name` 顺序为 `Chase`、`Fidelity`、`Schwab`

#### Scenario: 空库

- **WHEN** 当前 `user_id` 下没有任何账户，GET `/api/accounts`
- **THEN** 响应状态为 200，body 为 `[]`

#### Scenario: 缺失或无效 token

- **WHEN** 不带 `Authorization` 头，或带无效 token，GET `/api/accounts`
- **THEN** 响应状态为 401

#### Scenario: 不返回其他 user_id 的账户

- **WHEN** `u1` 与 `u2` 各有账户，以 `u1` 的 token GET `/api/accounts`
- **THEN** 返回结果中只有 `u1` 的账户，不含 `u2` 的任何账户

### Requirement: position_count 只统计 active lot

`GET /api/accounts` 返回的 `position_count` SHALL 只统计该账户下
`lots.status = 'active'` 的 lot 数量。`status = 'closed'` 的 lot SHALL NOT 计入。
没有任何 lot 的账户 `position_count` SHALL 为 `0`。

#### Scenario: 混合 active 与 closed

- **WHEN** 某账户下有 2 个 `active` lot 与 3 个 `closed` lot，GET `/api/accounts`
- **THEN** 该账户的 `position_count` 为 `2`

#### Scenario: 无持仓账户

- **WHEN** 某账户下没有任何 lot，GET `/api/accounts`
- **THEN** 该账户出现在列表中，`position_count` 为 `0`

### Requirement: 账户端点不触发外部定价调用

`POST /api/accounts` 与 `GET /api/accounts` SHALL NOT 调用 `app.pricing.get_price`
或任何外部行情接口，SHALL NOT 在响应中返回市值、成本或盈亏。理由：
`get_price` 逐 ticker 调用、无缓存、无批量，yfinance 1.5.2 无法设置单次超时、
最坏可阻塞约 30 秒；按账户聚合金额会给每个 lot 拉一次价，把该代价引入一个
本应恒定开销的端点。

#### Scenario: 列表端点不打价格

- **WHEN** 某账户下存在若干 active lot，在 `app.pricing.get_price` 被 patch 成
  「一旦被调用即 fail 测试」的前提下 GET `/api/accounts`
- **THEN** 响应状态为 200，且 `get_price` 调用次数为 0
- **AND** 返回项中不含任何金额字段（市值 / 成本 / 盈亏）

### Requirement: 账户能力经 MCP 对等暴露

系统 SHALL 把 `create_account` 与 `get_accounts` 加入 `app/mcp_server.py` 的
`TARGET_OPERATIONS` 白名单，使 MCP `tools/list` 返回恰好 6 个工具：
`get_positions` / `get_position` / `record_trade` / `get_portfolio_summary` /
`create_account` / `get_accounts`。`/health` SHALL NOT 出现在工具列表中。
MCP 工具名 SHALL 来自路由上显式的 `operation_id`，不引入第二套命名机制。
经 MCP 调用时认证 SHALL 沿用同一条 `get_current_user_id` 路径 —— fastapi-mcp
转发的 `Authorization` 头缺失时，底层 401 SHALL 以 MCP 层的工具错误
（200 响应 + `isError: true`）呈现，而不是 `/mcp` 端点自身的 HTTP 401。

#### Scenario: tools/list 返回 6 个工具

- **WHEN** 完成 MCP `initialize` 握手后请求 `tools/list`
- **THEN** 工具名集合恰好为上述 6 个
- **AND** 集合中不含 `health`

#### Scenario: 经 MCP 完成建账户到看持仓的完整链路

- **WHEN** 在一个全新空库上，依次经 MCP 调用 `create_account`（建 `"Chase"`）、
  `record_trade`（在 `"Chase"` 买入 NVDA）、`get_positions`
- **THEN** 三次调用均无 `isError`，且 `get_positions` 结果中出现 NVDA 与 `Chase`
- **AND** 全程不执行任何 SQL

#### Scenario: 无 token 的 MCP 调用

- **WHEN** 不带 `Authorization` 头经 MCP 调用 `get_accounts`
- **THEN** `/mcp` 返回 HTTP 200，JSON-RPC result 的 `isError` 为 `true`
- **AND** 错误文本中含 `401`

### Requirement: 总览的账户分布以环形图与图例呈现，且每一行可直达该账户

总览 SHALL 提供一个账户分布环形图，每个账户一段弧。
图例 SHALL 逐行列出账户名、市值与占比。

图例的每一行与环上对应的一段 SHALL 都是链接，指向 `/accounts` 并选中该账户 ——
复用账户页已有的详情面板，不在总览上另造一套详情 UI。

占比的分母 SHALL 是**全部账户的已定价市值**，且该分母 SHALL 写在页面上。
缺报价的持仓 SHALL NOT 进入分子，也 SHALL NOT 进入分母 ——
进了分母会让各段加起来不足 100%，而那看起来像算错而不是像缺数据。

#### Scenario: 图例写出金额与占比

- **WHEN** 某账户已定价市值 47,876.80，全部账户已定价市值 129,014.55
- **THEN** 该行写出 `47,876.80` 与 `37.1%`

#### Scenario: 点图例到达该账户

- **WHEN** 点击图例中某账户那一行
- **THEN** 到达账户页，且该账户已被选中

#### Scenario: 分母写在页面上

- **WHEN** 渲染账户分布
- **THEN** 页面上写明占比的分母是全部账户的已定价市值

#### Scenario: 缺报价的持仓两边都不进

- **WHEN** 某账户持有两个持仓，其中一个没有报价
- **THEN** 该账户的市值只含有报价那个
- **AND** 各段占比之和仍为 100%

### Requirement: 账户分布的图例与逐账户横条是同一个列表

总览的账户分布 SHALL 只有一个账户列表，每个账户 SHALL 只出现一次。

设计稿把同一批账户列了两遍 —— 一次作图例（圆点、名称、金额、占比），
一次作横条（名称、金额、盈亏、进度条、持仓数）。两处列的是同一批东西，
而两处的占比必须永远一致，否则就是同一张卡里两个数。

合并后的每一行 SHALL 同时带：与环上对应弧同色的圆点、账户名、已定价市值、
占比、进度条、未实现盈亏百分比、持仓数。

未实现盈亏百分比与占比 SHALL 是两个不同的字段，SHALL NOT 混用同一个名字 ——
前者是盈亏对成本，后者是该账户对全部账户的份额。

#### Scenario: 每个账户只出现一次

- **WHEN** 组合里有 4 个账户
- **THEN** 分布卡里恰好有 4 行账户

#### Scenario: 一行带全七项

- **WHEN** 渲染某个已定价账户那一行
- **THEN** 该行同时写出账户名、市值、占比、未实现盈亏百分比与持仓数
- **AND** 该行的圆点颜色与环上该账户那段相同

### Requirement: 全部持仓都缺报价的账户仍有一行，但没有占比

一个账户的持仓若全部没有报价，它在环上 SHALL NOT 有弧（环只算已定价的），
但它在列表里 SHALL 仍有一行。

删掉那一行等于让一个真实账户从页面上消失。该行 SHALL NOT 显示圆点
（没有对应的弧可指），占比 SHALL 写作缺值符号而 SHALL NOT 写作 `0%` ——
它不是零，只是不知道。该行 SHALL 排在最后。

#### Scenario: 无报价账户的那一行

- **WHEN** 某账户的持仓全部没有报价
- **THEN** 列表里仍有该账户一行
- **AND** 该行的占比是缺值符号，不是 `0%`
- **AND** 环上没有该账户的弧

### Requirement: 列表的行序与环上各段的顺序一致

列表 SHALL 按已定价市值降序排列，无报价的排在最后 —— 与环上各段的顺序相同。

两处顺序不同会让「环上第三段」与「列表第三行」不是同一个东西，
而读者读图时正是靠这个对应关系。

#### Scenario: 顺序对应

- **WHEN** 渲染账户分布
- **THEN** 列表第 N 行与环上第 N 段是同一个账户

### Requirement: 账户页在表格下方呈现按市值的环，且不重复表格已有的列

账户页 SHALL 在账户表下方呈现一个环形图，每个已定价账户一段弧。

该环 SHALL NOT 带图例。图例会逐行重复它正上方表格已有的名称、市值与占比三列；
表格就是图例，而**表格每一行行首的圆点** SHALL 与该行在环上那一段同色。

环的分母 SHALL 与该页表格「占比」那一列相同（全部账户的已定价市值），
且 SHALL 写在页面上。这一页因此三处口径一致：表格那一列、这个环、
以及总览上的账户环。

#### Scenario: 环与表格用同一个分母

- **WHEN** 某账户在表格里占比 37.1%
- **THEN** 它在环上那一段也是 37.1%

#### Scenario: 圆点指向的是它自己那一段

- **WHEN** 渲染账户表
- **THEN** 每一行行首的圆点颜色与该账户在环上那一段相同

### Requirement: 没有弧的行不画圆点

一个分组若在环上没有弧，它在表格里那一行 SHALL NOT 显示圆点。

圆点的含义是「环上那一段」。给一个没有弧的行画圆点，是指向一个不存在的东西，
而读者无从知道自己在找一段并不存在的弧。

全部持仓都缺报价的账户就是这种行：它有一行、有持仓数，但没有已定价市值，
因此不进环的分子也不进分母。

#### Scenario: 全部缺报价的账户

- **WHEN** 某账户的持仓全部没有报价
- **THEN** 它在表格里仍有一行，但该行没有圆点
- **AND** 环上没有它的弧

### Requirement: 选中账户后，详情面板呈现它内部按持仓的环

选中某个账户后，详情面板 SHALL 呈现一个环形图，按 ticker 拆分该账户的已定价市值。

该环的分母 SHALL 是**这个账户自己的已定价市值**，与表格那一列的分母不同，
因此 SHALL 写明。同一个屏幕上出现两个分母而不说明哪个是哪个，
是这个仓库代价最大的一类错误。

该环同样 SHALL NOT 带图例：详情面板已有的持仓列表就是图例，
列表每一行行首的圆点 SHALL 与该持仓在环上那一段同色。
被合并进「其他」那一段的持仓，其行首圆点 SHALL 用那一段的中性色 ——
它们在环上有弧，只是与别人共用一段。

#### Scenario: 详情环写明自己的分母

- **WHEN** 选中某个账户
- **THEN** 页面上写明该环的占比是对这个账户自己的市值计算的

#### Scenario: 被合并的持仓仍逐行列出

- **WHEN** 某账户持有 9 个持仓，环上取前 6 大加一段「其他 3 个」
- **THEN** 列表仍逐行列出全部 9 个持仓
- **AND** 后 3 行行首的圆点是「其他」那一段的中性色

### Requirement: 账户表呈现今年盈亏与报税用已实现两列

账户表 SHALL 为每个账户呈现今年盈亏（对年初市价）与报税用已实现（对取得成本，仅应税账户）两列，且合计行 SHALL 给出两者的总额。

这两个数**不来自账户端点**。既有要求「账户端点不触发外部定价调用」写着
该端点 SHALL NOT 在响应中返回市值、成本或盈亏，所以金额取自年度聚合，
由页面按账户名接起来。

合计行的今年盈亏 SHALL 等于年度聚合的总额 —— 见 `annual-performance` 的
「分组之和等于总额」。合计行是这条守卫在界面上的落点。

#### Scenario: 两列与合计都在

- **WHEN** 渲染账户表
- **THEN** 每一行 SHALL 有今年与报税用已实现两列
- **AND** 合计行的今年 SHALL 等于年度聚合的总额

#### Scenario: 账户端点仍不返回金额

- **WHEN** 请求账户列表
- **THEN** 响应中 SHALL NOT 含市值、成本或盈亏
- **AND** SHALL NOT 触发任何外部定价调用

### Requirement: 列序把今年放在前面，税务类型移到它所解释的那一列旁边

账户表的列序 SHALL 把今年盈亏排在市值附近而非最右，且税务类型 SHALL 与报税用已实现相邻。

表格外层已有横向滚动，所以加列不换布局 —— 代价是**最右的列在窄屏上默认看不见**，
而那正是本轮新加的东西。原列序实测：可视宽 373px 时今年起于 **709px**、
报税用已实现起于 **808px**，十列里五列在屏外。

税务类型与报税列相邻是有理由的：它**就是**那一列为什么显示无值的解释。

**确切位置由实测决定，不由 mock 决定。** mock 里今年落在 294–393px、
仍被切掉约 20px，但 mock 整表 `white-space:nowrap` 而真实表格的账户名带
`truncate`，那一列会窄得多。

#### Scenario: 今年不排在最右

- **WHEN** 渲染账户表
- **THEN** 今年盈亏 SHALL NOT 是最后一列
- **AND** 税务类型 SHALL 与报税用已实现相邻

#### Scenario: 窄屏下今年列完整可见

- **WHEN** 视口宽 375px
- **THEN** 今年那一列的右边界 SHALL 在表格可视区之内

这一条只有真实浏览器量得到 —— jsdom 不跑布局，
而「370 与 373」这种差别恰恰是猜不出来的那一类。

