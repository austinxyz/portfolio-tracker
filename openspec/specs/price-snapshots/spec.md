# price-snapshots Specification

## Purpose

价格是「定时写入、读时查库」的，不是读时现拉的。本 capability 负责价格快照的
两条写入路径（接收外部抓好的价格 / 自行批量抓取）、按天的幂等存储、抓取的挂钟
超时与部分失败处理，以及读路径的查库语义与陈旧度暴露。

它的存在是为了让读路径的延时成为硬保证：此前 `get_price` 逐 lot 调 yfinance，
无缓存无批量，而 yfinance 1.5.2 的 `fast_info` 传不了单次超时、`curl_cffi`
后端让注入 session 的常规绕法失效，单个慢 ticker 最坏阻塞约 30 秒。改为查库后，
`GET /api/positions` 的开销与网络无关，同一天的同一个组合也给出同一个市值。

两条不变量贯穿全篇：**读路径永不发起网络请求**（缺价即无报价，不回退）；
**所有业务日期用 `America/New_York`**，绝不使用 `date.today()`。
## Requirements
### Requirement: 价格按天幂等存储

系统 SHALL 以「每 ticker 每天一行」的粒度存储价格，主键为 `(ticker, as_of_date)`。
同一 `(ticker, as_of_date)` 的重复写入 SHALL 覆盖原行，SHALL NOT 产生第二行。
价格表 SHALL NOT 包含 `user_id` 列 —— 收盘价对所有用户相同，按用户分片会让同一
个价格存 N 份且无任何收益。

#### Scenario: 重复写入同一天覆盖而非新增

- **WHEN** 对 `("NVDA", 2026-08-10)` 先写入 `100.0`，再写入 `120.0`
- **THEN** 该 `(ticker, as_of_date)` 只有一行，价格为 `120.0`
- **AND** 表总行数不变

#### Scenario: 不同日期各自成行

- **WHEN** 对 `NVDA` 分别写入 `2026-08-10` 与 `2026-08-11` 的价格
- **THEN** 表中存在两行，各自保留自己的价格

### Requirement: 读路径查库且不发起网络请求

`app.pricing.get_price` SHALL 从价格表读取，返回该 ticker **最新一行**的价格。
读路径 SHALL NOT import yfinance，SHALL NOT 发起任何网络请求，SHALL NOT 在
库中缺价时回退到外部行情源。

#### Scenario: 有价时从库中读出

- **WHEN** 库中存在 `NVDA` 于 `2026-08-10` 的价格 `150.0`，查询 `NVDA`
- **THEN** 返回 `150.0`

#### Scenario: 多行时取最新一行

- **WHEN** 库中 `NVDA` 同时存在 `2026-08-08` 的 `100.0` 与 `2026-08-10` 的 `150.0`
- **THEN** 返回 `150.0` 与 `as_of_date = 2026-08-10`

#### Scenario: 读路径不触碰 yfinance

- **WHEN** 在 `yfinance` 被 patch 成「一旦被调用即 fail 测试」的前提下调用
  `GET /api/positions`
- **THEN** 响应状态为 200，且 yfinance 的调用次数为 0
- **AND** `app/pricing.py` 与 `app/services/positions.py` 的 import 图中不含
  `yfinance` 与 `app.market_data`

### Requirement: 缺价即无报价

某 ticker 在价格表中**一行都没有**时，系统 SHALL 将其视为无报价：
`PositionOut.market_value` / `unrealized_pnl` / `unrealized_pnl_pct` SHALL 为
`None`，且该持仓 SHALL 计入 `PortfolioSummaryOut.positions_missing_price`。
系统 SHALL NOT 以 `0` 代替缺失的价格。

#### Scenario: 完全没有该 ticker 的价格

- **WHEN** 持有 `AVGO` 但价格表中没有任何 `AVGO` 的行，查询持仓
- **THEN** 该持仓的 `market_value` 为 `None`，`price_as_of` 与 `price_age_days`
  均为 `None`
- **AND** `positions_missing_price` 计数加一

### Requirement: 陈旧价格照常使用并暴露时间戳

系统 SHALL 使用价格表中最新一行的价格参与计算，**无论它有多旧**。
系统 SHALL NOT 设置服务端新鲜度阈值，SHALL NOT 因为价格陈旧而将持仓判为无报价。
`PositionOut` SHALL 包含 `price_as_of`（日期）与 `price_age_days`（整数，
日历天，以 `America/New_York` 当天为基准）；有价时两者非空，无价时两者均为 `None`。

理由：按天数设阈值必然在周末与长假误伤 —— 周一读到周五的价是正常状态，
长周末可达 4 天 —— 要正确处理就得引入交易日历，成本远超收益。判断权交给调用方。

#### Scenario: 30 天前的价格仍然参与计算

- **WHEN** 某 ticker 在库中最新一行是 30 天前的价格，查询持仓
- **THEN** `market_value` 正常算出，该持仓 **不** 计入 `positions_missing_price`
- **AND** `price_age_days` 为 `30`，`price_as_of` 为那一行的日期

#### Scenario: 当天的价格年龄为零

- **WHEN** 某 ticker 有 `America/New_York` 当天的价格
- **THEN** `price_age_days` 为 `0`

### Requirement: 业务日期使用美东时区

系统 SHALL 以 `America/New_York` 时区的当天日期作为 `as_of_date` 的默认值与
「当天」的判定基准。系统 SHALL NOT 使用 `date.today()` 或任何依赖服务器本地
时区的日期函数。

理由：价格是美股收盘价，天然属于某个美东交易日；后端运行在 UTC 环境（Render），
美东周五 16:00 收盘、20:00 抓价时 UTC 已是周六，按服务器日期记录会把价格落在
一个市场没有开盘的日期上，此后「今天有没有价」将永远判断错误。

#### Scenario: 美东周五晚间抓价记为周五

- **WHEN** 进程时区为 UTC，在美东时间周五 20:00（UTC 周六 00:00）触发自抓
- **THEN** 写入的 `as_of_date` 为**周五**，不是周六

### Requirement: 接收外部价格

系统 SHALL 提供 `POST /api/prices`（`operation_id="record_prices"`），
接受 `{"prices": [{ticker, price, as_of_date}, ...]}` 并逐条落库，返回写入条数。
请求体 SHALL 为一个**对象**而非顶层数组 —— MCP 的 tool arguments 按协议必须是
object，fastapi-mcp 又把该 object 原样作为请求体转发，因此期待顶层数组的端点
在 MCP 上**根本无法被调用**（返回 422 `Input should be a valid list`），却仍会
出现在 `tools/list` 里。包一层是这个工具可达的前提。

`as_of_date` SHALL 为必填 —— 外部抓取方可能在收盘后跨时区运行，服务端无法推断
它抓的是哪个交易日。`as_of_date` SHALL 以字符串接收并在 service 层解析，
SHALL NOT 声明为 Pydantic 的 `date` 类型 —— 后者会在进入函数体前拒绝并返回 422。

该端点 SHALL 依赖 `app.auth.get_current_user_id` 解析调用者身份；
`Authorization` 头缺失或 JWT 无效时 SHALL 返回 401，且 SHALL NOT 写入任何数据。
非正数价格、非有限数值（`NaN` / `±Infinity`）、或无法解析的 `as_of_date`
SHALL 返回 400。校验 SHALL 在任何写入之前对整批完成，使一条坏数据整批拒绝
而不留下半截写入。

#### Scenario: 批量写入成功

- **WHEN** 携带有效 token POST `{"prices": [两条 {ticker, price, as_of_date}]}`
- **THEN** 响应状态为 200，返回写入条数 `2`，两行均可被读路径查到

#### Scenario: 经 MCP 调用 record_prices 可达

- **WHEN** 经 MCP `tools/call` 以 `{"prices": [...]}` 作为 arguments 调用 `record_prices`
- **THEN** 返回结果的 `isError` 非真，写入条数正确
- **AND** 该用例存在本身即是回归守卫：若请求体改回顶层数组，这条会因 422 而红，
  而 `tools/list` 断言不会察觉

#### Scenario: 缺失或无效 token

- **WHEN** 不带 `Authorization` 头，或带签名错误的 token，POST `/api/prices`
- **THEN** 响应状态为 401
- **AND** 价格表中不新增任何行

#### Scenario: 非法价格被拒

- **WHEN** POST 一条 `price` 为 `0` 或负数的记录
- **THEN** 响应状态为 400，`detail` 说明价格必须为正
- **AND** 价格表中不新增任何行

#### Scenario: 非有限数值被拒

- **WHEN** POST 一条 `price` 为 `NaN` / `Infinity` / `-Infinity` 的记录
- **THEN** 响应状态为 400，价格表中不新增任何行
- **AND** 理由：`NaN <= 0` 恒为 `False`，朴素的正数检查放它通过；一旦落库，
  `NaN` 会顺着算术传播，最终得到一个 `NaN` 总市值却找不到是哪一行导致的

#### Scenario: 非法 as_of_date 返回 400 而非 422

- **WHEN** POST 一条 `as_of_date` 为 `"not-a-date"` / `"2026-13-45"` / `""` 的记录
- **THEN** 响应状态为 400（显式不是 422），`detail` 中提及 `as_of_date`
- **AND** 价格表中不新增任何行

#### Scenario: 一条坏数据整批拒绝

- **WHEN** POST 两条记录，其中第二条价格为负
- **THEN** 响应状态为 400，且**第一条也未写入** —— 校验先于任何写入完成

### Requirement: 自抓价格

系统 SHALL 提供 `POST /api/prices/refresh`（`operation_id="refresh_prices"`），按**日期区间**取回每个交易日的收盘价并落库。

取出价格表所需的全部 ticker —— 即库中所有 `status = active` 的 lot 的 ticker
去重，**不按调用者的 `user_id` 过滤**（价格是公共数据）—— 对这批 ticker 取
`[start, end]` 区间内的每日收盘并落库，返回成功与失败的 ticker 明细，
以及**实际写入的交易日集合**。该端点 SHALL 依赖 `app.auth.get_current_user_id`；
`Authorization` 头缺失或 JWT 无效时 SHALL 返回 401，且 SHALL NOT 发起任何抓取。

每一行的 `as_of_date` SHALL 取自**行情数据自带的交易日**，SHALL NOT 使用运行日。
`start` 默认为今天往前 30 天，`end` 默认为今天，两者 SHALL 允许调用方显式覆盖 ——
**首次深回填与日常增量走同一条代码路径**，不得为「回填」另写一条。

#### Scenario: 一次调用写入区间内的多个交易日

- **WHEN** 库中有 `NVDA` 一个 active lot，区间覆盖 `2026-08-11`（周二）至
  `2026-08-14`（周五），行情被 mock 为四个交易日各有一个收盘价
- **THEN** 响应状态为 200，该 ticker 写入 4 行，`as_of_date` 分别是这四天
- **AND** 返回体含写入的交易日数与 ticker 数

#### Scenario: 日期来自行情而不是运行日

- **WHEN** 区间为 `2026-08-11` 至 `2026-08-12`，而调用发生在 `2026-08-14`
- **THEN** 落库的 `as_of_date` 是 `2026-08-11` 与 `2026-08-12`
- **AND** 表中不存在 `as_of_date = 2026-08-14` 的行

#### Scenario: 只抓 active lot 的 ticker

- **WHEN** 库中 `NVDA` 为 active、`INTC` 仅存在于 closed lot
- **THEN** 抓取的 ticker 集合为 `{NVDA}`，不含 `INTC`

#### Scenario: 缺失或无效 token

- **WHEN** 不带 `Authorization` 头调用 `/api/prices/refresh`
- **THEN** 响应状态为 401
- **AND** 抓取函数的调用次数为 0

### Requirement: 抓取的超时行为

自抓 SHALL 受一层**不依赖 yfinance 自身配合**的挂钟超时约束 —— 无论 yfinance
内部如何表现，抓取都 SHALL 在约定时间内交还控制权。超时发生时，已成功抓到的
行 SHALL 照常落库，未完成的 ticker SHALL 记入失败明细，请求 SHALL NOT 挂起到
调用方自己超时。

理由：yfinance 传不了可靠的单次 `timeout=`，且其 `curl_cffi` 后端让注入
`requests.Session` 来钳制超时的常规做法失效。因此超时必须由本系统在外层保证。
区间取价把 N 次调用换成一次批量调用，**这条约束不因此放松** —— 一次调用同样
可能永久阻塞，而那时一行都写不进去，失败面比逐 ticker 时更大。

#### Scenario: 批量调用卡住时仍按时返回

- **WHEN** 区间取价被 mock 成永久阻塞
- **THEN** 请求在超时上限内返回，成功列表为空，失败明细包含全部 ticker
- **AND** 响应状态为 200（这是一次完成了的抓取尝试，不是服务端错误）

#### Scenario: 部分 ticker 无数据不拖垮整批

- **WHEN** 三个 ticker 中有一个在区间内没有任何行情数据，其余两个正常
- **THEN** 请求正常返回，两个正常 ticker 的各交易日价格已落库
- **AND** 无数据的 ticker 出现在失败明细中

### Requirement: 抓取的异常路径

单个 ticker 抓取失败时，系统 SHALL 记录该 ticker 为失败并继续处理其余
ticker，SHALL NOT 让整批失败，SHALL NOT 回滚已成功写入的行。
抓取过程中的任何异常 SHALL NOT 以 500 的形式暴露给调用方。
测试中 SHALL mock 全部外部行情调用，SHALL NOT 发出真实网络请求。

#### Scenario: 一个 ticker 抛异常，其余照常落库

- **WHEN** 三个 ticker 中的一个在抓取时抛出异常
- **THEN** 响应状态为 200，另外两个 ticker 的各交易日价格已落库
- **AND** 抛异常的 ticker 出现在失败明细中，且失败明细不包含堆栈或库内部错误文本

#### Scenario: 行情源返回无法解析的结果

- **WHEN** 某 ticker 在区间内返回空序列或缺少 `Close` 列
- **THEN** 该 ticker 计为失败，不写入任何行
- **AND** 其余 ticker 不受影响

#### Scenario: 非正数价格不落库

- **WHEN** 某 ticker 某一天的 `Close` 为 `0`、负数或 `NaN`
- **THEN** 该行 SHALL NOT 落库（`prices.price` 有 `> 0` 约束）
- **AND** 同 ticker 的其余交易日照常落库

### Requirement: 快照仅在价格齐全且为当天时写入

`get_portfolio_summary` SHALL 仅在该用户**所有持仓的价格 `as_of_date` 都等于
`America/New_York` 当天**时，才写入 `daily_snapshots`。存在任一缺价或任一
陈旧价时 SHALL NOT 写入。

理由：陈旧价格照常参与计算（见上），因此原先「所有持仓都有价」的条件在新语义下
恒为真。若不收紧，抓取任务停摆期间每天都会用同一批旧价写出一行新快照，
在历史序列里留下一段无法与真实平静行情区分的假数据。历史宁可留缺口。

#### Scenario: 全部当天价，写入快照

- **WHEN** 所有持仓都有 `America/New_York` 当天的价格，调用组合汇总
- **THEN** `daily_snapshots` 中新增（或更新）当天那一行

#### Scenario: 存在陈旧价，不写快照

- **WHEN** 某个持仓的最新价是 3 天前的，其余都是当天的
- **THEN** `daily_snapshots` 中不新增任何行
- **AND** 汇总结果照常返回（陈旧价仍参与计算，`positions_missing_price` 为 `0`）

#### Scenario: 存在缺价，不写快照

- **WHEN** 某个持仓在价格表中一行都没有
- **THEN** `daily_snapshots` 中不新增任何行
- **AND** `positions_missing_price` 大于 `0`

### Requirement: 价格能力经 MCP 对等暴露

系统 SHALL 把 `record_prices` 与 `refresh_prices` 加入 `app/mcp_server.py` 的
`TARGET_OPERATIONS` 白名单，使 MCP `tools/list` 返回恰好 8 个工具：
`get_positions` / `get_position` / `record_trade` / `get_portfolio_summary` /
`create_account` / `get_accounts` / `record_prices` / `refresh_prices`。
`/health` SHALL NOT 出现在工具列表中。MCP 工具名 SHALL 来自路由上显式的
`operation_id`，不引入第二套命名机制。经 MCP 调用时认证 SHALL 沿用同一条
`get_current_user_id` 路径 —— `Authorization` 头缺失时，底层 401 SHALL 以
MCP 层的工具错误（200 响应 + `isError: true`）呈现。

#### Scenario: tools/list 返回 8 个工具

- **WHEN** 完成 MCP `initialize` 握手后请求 `tools/list`
- **THEN** 工具名集合恰好为上述 8 个
- **AND** 集合中不含 `health`

#### Scenario: 经 MCP 完成空库到看见市值的完整链路

- **WHEN** 在一个全新空库上，依次经 MCP 调用 `create_account`、`record_trade`、
  `refresh_prices`（抓取被 mock）、`get_positions`
- **THEN** 四次调用均无 `isError`，且 `get_positions` 结果中出现该持仓的市值
- **AND** 全程不执行任何 SQL

#### Scenario: 无 token 的 MCP 调用

- **WHEN** 不带 `Authorization` 头经 MCP 调用 `refresh_prices`
- **THEN** `/mcp` 返回 HTTP 200，JSON-RPC result 的 `isError` 为 `true`
- **AND** 错误文本中含 `401`

### Requirement: 非交易日不产生行

系统 SHALL NOT 为周末、假日或任何没有行情数据的日期写入价格行。

判据是**行情数据里有没有那一天**，而不是本系统的日历判断：区间取价对非交易日
本就不返回 K 线。因此本系统 SHALL NOT 维护交易日历，SHALL NOT 判断「今天是否开市」。

#### Scenario: 区间横跨周末

- **WHEN** 区间为 `2026-08-07`（周五）至 `2026-08-10`（周一），
  行情只返回这两天的数据
- **THEN** 落库的 `as_of_date` 只有 `2026-08-07` 与 `2026-08-10`
- **AND** 表中不存在 `2026-08-08` 或 `2026-08-09` 的行

### Requirement: 窗口内的空洞在下次调用时自愈

系统 SHALL 在每次调用时重取整个窗口，使窗口内此前缺失的交易日被补上。

漏跑不产生永久空洞：只要下一次调用的窗口覆盖到那些日子，它们就会出现。
真正缺失的只有「比窗口更早、且那段时间一次都没调用过」的交易日。

#### Scenario: 补上此前缺失的一天

- **WHEN** 库中已有 `2026-08-13` 的价，`2026-08-12` 缺失，
  以覆盖 `2026-08-12` 至 `2026-08-13` 的窗口再调用一次
- **THEN** `2026-08-12` 出现在表中
- **AND** `2026-08-13` 仍在表中且值未被改坏

### Requirement: 当天那一行是暂定的，且开盘前可以不存在

系统 SHALL 允许「今天」在价格表中没有任何行，并 SHALL NOT 因此报错或补一个替代值。

区间取价在**开盘前当天还没有 K 线**，因此那一次调用不会写入今天。
此时最新一行是上一个交易日的收盘，读路径照常使用它
（见「陈旧价格照常使用并暴露时间戳」，该条不变）。
盘中调用取到的是当天那根**未收盘**的日线，其 `Close` 是此刻价格；
收盘后再调用一次即被覆盖为真正的收盘价。

这是相对旧实现的**行为变化**：旧的实时价取值在盘前盘后任何时刻都给得出一个数，
因此今天永远有行。这条要求把新行为写下来，而不是当作什么都没发生。

#### Scenario: 开盘前调用，今天没有行

- **WHEN** 区间覆盖今天，但行情对今天尚未返回任何 K 线
- **THEN** 表中不存在今天的行，请求正常返回
- **AND** 该 ticker 的最新一行仍是上一个交易日的收盘

#### Scenario: 盘中写入的今天会被收盘后的调用覆盖

- **WHEN** 先以盘中价写入今天，再以收盘价对同一天调用一次
- **THEN** 今天仍只有一行，值为后写入的收盘价

### Requirement: 价格的来源与价格一起存

系统 SHALL 在每一行价格上记录该值的来源（`price_source`），与价格一起写入。

来源 SHALL 至少区分「区间取价得到的收盘」与「调用方经 `record_prices` 直接送入的值」。
`price_source` SHALL 允许表示「来源不明」—— 库中已存在的行、以及**已清仓 ticker
的旧行**（这些 ticker 不再属于 active lot，永远不会被重取）无从判断口径，
而这一列若不允许「不明」就没有诚实的值可填。

#### Scenario: 区间取价写入的行带来源

- **WHEN** 经 `/api/prices/refresh` 写入某交易日的价格
- **THEN** 该行的 `price_source` 标记为区间取价

#### Scenario: 两条写入通道的来源不同

- **WHEN** 同一 ticker 的一行经 `/api/prices/refresh` 写入、另一行经
  `record_prices` 写入
- **THEN** 两行的 `price_source` **取值不同**

#### Scenario: 未知来源可表示

- **WHEN** 一行价格的来源无从判断
- **THEN** 该行可以存在且 `price_source` 表示「不明」，SHALL NOT 因此拒绝写入

### Requirement: 不做复权

系统 SHALL 取未复权的收盘价（`auto_adjust=False`）。

复权会让分红与拆股**追溯重写整段历史**，且重写是静默的 —— 昨天核对过的数字
今天会变，而没有任何东西说它变过。这一条是约束而非实现细节，
SHALL NOT 在实现中被改成 `True`。

#### Scenario: 取价参数固定为未复权

- **WHEN** 检查区间取价的调用参数
- **THEN** `auto_adjust` 为 `False`

