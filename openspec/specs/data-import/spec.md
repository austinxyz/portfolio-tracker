# data-import Specification

## Purpose

把外部 markdown 记录搬进本库的工具，及其安全契约。数据搬迁本身是一次性的
（`rwh-overlay` 的 `positions.md` / `transactions.md` → 生产库，已于 2026-08-11
完成），但这些约束是持久的行为规定：dry-run 必须走完整条写入路径再回滚而不是
跳过写入、非空库闸门按 lot 而非账户判定、对账输出必须在写库之前呈现账户与
`tax_type`、以及哪些源数据表被导入哪些被排除。

最后一条尤其需要成文 —— 排除 `positions.md` 的 Closed Positions 表**看起来像
遗漏**，实际上它是已实现事件日志而非已平仓列表，与 `transactions.md` 逐条重复，
且含两个并不存在的账户名。不写下来会被人「补回去」。

支配全部决策的前提：本仓库**没有任何删除端点**，导错一次只能连 SQL Editor 手删。

此后这条能力又长出两类**券商文件**的读取契约，它们与上面的一次性搬迁共享同一条
安全底线（先看清楚再写、宁可整份拒绝也不静默取错列），但描述的是持续发生的事：
**处置报表**（`broker_readers/`，供给 `trades.cost_basis_per_share`）与**持仓报表**
（`read_etrade_holdings.py`，供给对账表里的成本与股数）。两者覆盖同一个持仓
**不相交的两半** —— 处置文件只描述已卖出的股，持仓文件只描述还在账上的股，
任一单独使用都不足以判断一个持仓的成本基准。
## Requirements
### Requirement: 导入脚本可从命令行执行

`scripts/migrate_from_markdown.py` SHALL 提供命令行入口，接受 positions 与 transactions 两个文件路径以及目标 `user_id`。

调用形式 SHALL 为 `cd backend && uv run python ../scripts/migrate_from_markdown.py ...`。
`scripts/` 没有 `__init__.py`、不是包，因此 SHALL NOT 依赖 `python -m`。
这与 `uv run pytest ../scripts/tests` 是同一套调用约定。

#### Scenario: 带参数调用可完成一次导入

- **WHEN** 以两个 md 路径与一个 `user_id` 调用脚本
- **THEN** 脚本解析并写入，最后打印对账摘要

#### Scenario: 缺少必需参数时报错退出

- **WHEN** 不带参数调用脚本
- **THEN** 以非零状态退出并说明缺什么

### Requirement: dry-run 走完整条写入路径再回滚

`--dry-run` SHALL 完整执行解析、账户创建判定、lot 与 trade 的构造与 `session.add`/`flush`，最后 `rollback()` 而非 `commit()`。

SHALL NOT 以「跳过写入」的方式实现 dry-run。跳过写入会让唯一约束冲突、
外键错误之类的问题在 dry-run 中隐身，等真跑时才第一次暴露 —— 而那时已经
没有 dry-run 可用了。

dry-run 结束后，目标库中的行数 SHALL 与执行前完全相同。

#### Scenario: dry-run 不改变库内容

- **WHEN** 对一个空库执行 `--dry-run`
- **THEN** 打印完整对账输出，且 accounts / lots / trades 三张表的行数仍为 0

#### Scenario: dry-run 暴露写入期才会出现的冲突

- **WHEN** 源数据会触发数据库约束冲突
- **THEN** dry-run 即报错，而不是等到真正导入时

### Requirement: 非空库拒绝执行

脚本 SHALL 在目标库已存在该 `user_id` 的任何 lot 时拒绝执行并以可读原因退出，除非显式传入 `--force`。

脚本**不幂等**：`_get_or_create_account` 只对账户去重，lot 与 trade 每次调用
都新建，跑两次即双份。而本仓库没有任何删除端点，重复导入只能连 SQL Editor
清理。

判据 SHALL 取 **lot 而非账户**。先用 MCP `create_account` 建好账户是 README
推荐的引导方式，拿账户当判据会把这条正常流程挡住；有 lot 才说明导入已经跑过。

`--dry-run` SHALL NOT 受该闸门限制 —— dry-run 不写库，挡它没有意义。

#### Scenario: 已导入过则拒绝

- **WHEN** 目标库已有该 `user_id` 的 lot，不带 `--force` 执行
- **THEN** 以非零状态退出并说明库中已有数据

#### Scenario: 只有账户没有 lot 时放行

- **WHEN** 目标库只有该 `user_id` 的账户、没有任何 lot
- **THEN** 正常执行导入

#### Scenario: --force 可越过闸门

- **WHEN** 目标库已有 lot，带 `--force` 执行
- **THEN** 正常执行导入

### Requirement: 对账输出必须足以在写库前判断对错

dry-run 与真实执行 SHALL 打印一份对账输出，内容至少包含下列各项。

- 将要创建的账户，及每个账户的 `tax_type`
- 每个 lot 一行，含 ticker、账户名、shares、avg_cost、status
- 创建的 trade 总数
- 被 `Jan1开盘余额` 标记吸收为 `opening_*` 而未建 trade 的行数
- 因 shares 为 0 而跳过的 positions 行数
- 总成本基准（各 lot `current_shares × avg_cost` 之和）

`tax_type` 建后不可修改（见 `account-management`），加上没有删除端点 ——
判错只能动 SQL。因此账户与其 `tax_type` SHALL 在写库之前就出现在输出里。

`positions.md` 中没有可直接比对的合计，因此核对方式是**逐行比对 Active 表**，
输出 SHALL 为此按每个 lot 一行的形式组织。

#### Scenario: 输出列出账户与税务类型

- **WHEN** 执行 `--dry-run`
- **THEN** 输出中出现每个将创建的账户名及其 `tax_type`

#### Scenario: 输出逐 lot 列出

- **WHEN** 执行 `--dry-run`
- **THEN** 每个 lot 各占一行，含 ticker、账户、shares、avg_cost

### Requirement: 只导入 Active 与 ETF 两张表，排除 Closed 表

导入 SHALL 取 `positions.md` 中带 `Status` 列的表（Active Positions 与 ETF 赛道仓位），并 SHALL NOT 导入 Closed Positions 表。

Closed 表**是已实现事件日志而不是已平仓列表**：它混合 `减仓`（部分卖出，
仓位仍然开着 —— WOLF 那行自己写着「剩 20 股」）与 `全平`，按已平仓导入会把
一个还开着的仓位标记成 closed。

它与 `transactions.md` 逐条重复，12 行已实现事件在流水里都有对应的 sell。
两处都导会双记。

它的 `账户` 列还含两个**不存在的账户**：`Both Roth`（其 Reason 自己写着
「Spouse Roth IRA 70股 + Roth IRA 100股」，而 `transactions.md` 已按账户
正确拆分）与 `Sp Roth`（`Spouse Roth IRA` 的简写）。两者**只出现在 Closed
表**，排除该表同时排除了这两个假账户名。

已平仓的历史 SHALL 经 `transactions.md` 进入：只在流水中出现、不在 Active 表
中的 `(ticker, 账户)` 会得到一个零余额的 closed lot 用于挂载其买卖记录。

#### Scenario: 已平仓的票以零余额 lot 加完整流水的形式存在

- **WHEN** 某 `(ticker, 账户)` 只出现在 `transactions.md` 中
- **THEN** 建一个 `current_shares = 0`、`status = closed` 的 lot，其买卖记录
  全部挂在该 lot 下

#### Scenario: 假账户名不进库

- **WHEN** 完成导入
- **THEN** 账户表中不存在名为 `Both Roth` 或 `Sp Roth` 的账户

### Requirement: `Jan1开盘余额` 行写入 opening_ 字段而非建 trade

备注中含 `Jan1开盘余额` 标记的 transactions 行 SHALL 写入所属 lot 的 `opening_shares` / `opening_date` / `opening_cost_per_share`，并 SHALL NOT 创建 `Trade` 记录。

这些行的 `action` 是 `buy`、日期是 `2026-01-01`，但备注自己写明「非真实交易」——
它们是 day0 基线，不是成交。

`Active` 表的 `Entry Date` 列 SHALL NOT 用作 `opening_date`。两者语义不同：
`opening_*` 是「day0 时的基线」，`Entry Date` 是「首次建仓日」。
这条写明是因为它看起来像遗漏，以免日后被当作 bug「修正」。

#### Scenario: 开盘余额行不产生交易

- **WHEN** 导入含 `Jan1开盘余额` 标记的行
- **THEN** 对应 lot 的 `opening_shares` / `opening_date` /
  `opening_cost_per_share` 被填入，且不为该行新增 trade

#### Scenario: 其余 lot 的 opening_ 字段保持为空

- **WHEN** 某 lot 没有对应的 `Jan1开盘余额` 行
- **THEN** 其 `opening_date` 仍为空，不从 `Entry Date` 推断

### Requirement: 每种券商格式一个读取器，共用一个契约

导入器 SHALL 把「读哪种文件」与「拿这些行做什么」分开：每家券商一个读取器，
各自产出同一个 `GainLossRow` 序列；下游的匹配、加权、写入只认这个类型，
不得出现按券商分支的代码。

三家的形状实测差异极大 —— E*TRADE 47 列的 xlsx、Chase 36 列的 csv、
Fidelity 9 列的 csv —— 共同的只有六样：ticker、股数、取得日、卖出日、成本、所得。
把差异留在读取器里，是加第四家券商时唯一不需要重读前三家的做法。

#### Scenario: 三种格式产出同一类型
- **WHEN** 分别用三个读取器读各自格式的样例文件
- **THEN** 三者都返回 `list[GainLossRow]`，且下游的 `weighted_by_sale_date`
  对三者的调用方式完全相同

#### Scenario: 一种格式的怪癖不泄漏到另一种
- **WHEN** Fidelity 的样例含它特有的 `Symbol(CUSIP)` 合并列与全灌长期的 term 列
- **THEN** Chase 与 E*TRADE 的读取器代码路径中不出现对这些列的任何处理

#### Scenario: 缺列即拒绝，不产出部分结果
- **WHEN** 某个样例缺少该格式的必需列之一
- **THEN** 抛出 `BrokerGLUnusable`，且不返回任何行 —— 少几行的成功
  与完整的成功在输出上分辨不出来

### Requirement: 长短期分类只有一份实现，且规则是日历的

分类函数 SHALL 只有一份实现、被三个读取器共用，且 SHALL 按日历判定：
卖出日**晚于**取得日的一周年才算长期。

**不得**用「天数 > 365」。那条规则在闰年上给出相反答案：取得 2024-01-01、
卖出 2025-01-01 跨 366 天，天数规则判长期，而它未超过一周年，是短期。
手上三份真文件都分辨不出这两条规则（Chase 最近的边界离一年线还有 70 天），
所以这条只能靠构造用例约束。

#### Scenario: 闰年边界判为短期
- **WHEN** 取得日 2024-01-01、卖出日 2025-01-01（跨 366 天）
- **THEN** 判为短期

#### Scenario: 一周年次日判为长期
- **WHEN** 取得日 2024-01-01、卖出日 2025-01-02
- **THEN** 判为长期

#### Scenario: 恰好一周年判为短期
- **WHEN** 取得日 2025-03-01、卖出日 2026-03-01
- **THEN** 判为短期

### Requirement: 券商自带的期限列只作对账断言，永不作取值来源

读取器 SHALL 从取得日与卖出日推出期限；券商文件里的长短期列
SHALL 只用于与推算结果比对，比对不符时报告，**不得**据以覆盖推算值。

Fidelity 的 65 个批次全部落在长期列，其中 59 个按日期是短期，
包括持有 6 天的仓位 —— 这不是导出缺陷，Roth 不报税，券商压根不做这个分类。
照抄任何一家的列，这 59 笔会全部报错。

#### Scenario: 券商列全错时以日期为准
- **WHEN** 样例的期限列把一个持有 6 天的批次标为长期
- **THEN** 该批次被判为短期，且报告中出现一条不符提示

#### Scenario: 券商列可信时比对通过
- **WHEN** 样例的期限列与按日期推算的结果逐条一致
- **THEN** 不产生任何不符提示，且分类结果与推算值相同

### Requirement: 显式的零成本不得被静默当作有效成本

读取器 SHALL 把字面量 `0`（含 `$0.00`）与空白同等对待：
拒绝，或显式计数并排除，**不得**当作有效的取得成本参与计算。

现有守卫只拦空白单元格。Fidelity 那份里 9 个批次的成本是明写的 `$0.00`，
直接放行，然后把整笔所得报成收益 —— 而产出是一个完全正常的正数。

#### Scenario: 显式零成本被拦下
- **WHEN** 样例中某行的成本列是 `$0.00`
- **THEN** 该行不作为有效成本进入结果，且这一情况在输出中被计数或抛出

#### Scenario: 零成本与空白走同一条路径
- **WHEN** 同一样例中一行成本为空白、另一行为 `$0.00`
- **THEN** 两行得到相同的处置

### Requirement: 总额断言与行数断言并列，且各自约束不同的失败

脚本 SHALL 接受一个期望总盈亏参数，与实际解析结果不符时中止且不写入。

行数对不上说明**格式变了**；金额对不上才说明**列取错了**。
E*TRADE 那次的全部风险正是后者：取错列的两种方式都朝高估收益错，
且都产出一个看起来完全合理的正数，行数一个不少。

#### Scenario: 取错列被总额断言抓到
- **WHEN** 期望总额正确，而解析取了另一列导致合计不同
- **THEN** 中止、返回非零退出码、不写入任何行

#### Scenario: 行数断言抓不到取错列
- **WHEN** 同上，但只提供期望行数
- **THEN** 行数校验通过 —— 这条场景存在的意义是钉住两个断言不可互相替代

#### Scenario: 两个断言都满足时继续
- **WHEN** 期望行数与期望总额都与解析结果一致
- **THEN** 照常进入计划与报告阶段

### Requirement: 券商持仓文件是「还持有部分」的成本来源，与处置文件互补

系统 SHALL 把券商的**持仓报告**作为 `lots.avg_cost` 对账值的来源，
与既有的**处置报告**（`broker_readers`，供给 `trades.cost_basis_per_share`）
并列而不合并。

两者覆盖同一个持仓**不相交的两半**：处置文件只描述已卖出的股，
因此 `correct_cost_basis_from_broker` 明确不改 `lots.avg_cost`；
持仓文件只描述还在账上的股。任一单独使用都不足以判断一个持仓的成本基准。

读取器 SHALL NOT 放进 `scripts/broker_readers/`：那个包的契约是处置行
（含卖出日、所得、成本），而持仓文件一条处置都没有。

#### Scenario: 持仓文件解出还持有部分的成本

- **WHEN** 给定一份 E*TRADE 持仓导出（`ByBenefitType_expanded.xlsx`）
- **THEN** 系统解出该持仓的加权平均成本与可售股数
- **AND** 结果 SHALL NOT 写入数据库

#### Scenario: 两类文件不互相替代

- **WHEN** 只有处置文件可用
- **THEN** 还持有的股仍无成本来源，系统 SHALL NOT 用处置文件的数字代替

### Requirement: 持仓股数只取「当前可售」，不取历史数量列

系统 SHALL 以 `Sellable Qty.` 作为持仓股数，SHALL NOT 使用
`Purchased Qty.`、`Net Shares` 或 RSU 的累计 `Vested Qty.`。

后三者是**历史数量**：已卖出的股在其中原样保留。生产文件里
`31-OCT-2024` 那笔 ESPP 的 `Purchased` 与 `Net Shares` 都是 154，
而其中 100 股已经卖出，只有 `Sellable`（54）反映事实 ——
且 `Blocked Qty.` 与 `Pending Sale Qty.` **都没有解释那 100 股的去向**。

`Sellable Qty.` 为 0 的批次 SHALL 整批排除，既不进加权分子也不进分母。

#### Scenario: 已部分卖出的批次只计可售部分

- **WHEN** 某批次 `Purchased Qty.` 为 154、`Sellable Qty.` 为 54
- **THEN** 该批次以 54 股参与加权
- **AND** 系统 SHALL NOT 使用 154

#### Scenario: RSU 累计归属不等于当前持有

- **WHEN** 四个 grant 累计 `Vested Qty.` 为 3300，各 `Sellable Qty.` 合计 611
- **THEN** 持仓股数为 611

#### Scenario: 可售为零的批次不影响均价

- **WHEN** 某批次 `Sellable Qty.` 为 0
- **THEN** 该批次不参与加权，均价与不存在该批次时相同

### Requirement: 成本基准只由不随时间变动的列算出

ESPP 每笔的单位成本基准 SHALL 为 `min(Grant Date FMV, Purchase Date FMV)`。
RSU 每个归属批次的单位成本基准 SHALL 为该批次的归属日 FMV。

**ESPP** 的单位成本基准 SHALL NOT 取自券商的 `Est. Cost Basis (per share):` 列。
该列对 ESPP 是一个**随税务状态重算的估算**：生产文件里五笔 ESPP 用 grant date FMV，
而 `31-OCT-2025` 那笔用 purchase date FMV（81.31 而非 38.71），因为它仍在
持有期内属取消资格处置。`2026-10-31` 该批次转为合格处置后，那一列会**自行改变**，
加权均价位移约 $7,242，而**没有任何一笔交易**。

`min()` SHALL 只作用于 ESPP —— RSU 没有 lookback，归属日 FMV 是唯一基准。

**RSU 的归属日 FMV SHALL 取自同名的 `Est. Cost Basis (per share):` 列**，
因为该文件里没有别的列承载它（`Vest Date` 只有日期，`Released Amount` 实测为 0，
`Sellable Est. Market Value` 是当前市值）。上一段的禁令只针对 ESPP，
两者的差别不是列名而是**该列对哪一类会变**：持有期与合格处置只存在于 ESPP，
RSU 归属即计税、基准当场定死，此后不因时间推移而重算。

> 这是一个**写下来的假设**而非已观察的事实 —— ESPP 那一半已实测会变，
> RSU 这一半只有一份文件、无从比对。验证方式见 requirements 的 Decision 6：
> 下次重跑时逐批比对，RSU 部分应逐批相等。

> 注：生产文件的六笔 ESPP 全部满足 `Purchase FMV > Grant FMV`，因此
> `min(grant, purchase)` 与「一律取 grant」在**当前数据上答案完全相同**。
> 这条要求写死为前者，是因为后者只在「认购期内股价未下跌」时成立，
> 而那个前提没有任何东西在维护。

#### Scenario: 认购期内股价上涨时取 grant FMV

- **WHEN** 某笔 ESPP 的 Grant Date FMV 为 38.71、Purchase Date FMV 为 81.31
- **THEN** 该笔的单位成本基准为 38.71

#### Scenario: 认购期内股价下跌时取 purchase FMV

- **WHEN** 某笔 ESPP 的 Grant Date FMV 为 38.71、Purchase Date FMV 为 30.00
- **THEN** 该笔的单位成本基准为 30.00
- **AND** 系统 SHALL NOT 取 38.71

#### Scenario: ESPP 的结果不随税务状态变动

- **WHEN** 某 ESPP 批次由取消资格处置转为合格处置，券商的估算列随之改变
- **THEN** 本系统为该批次算出的单位成本基准不变

#### Scenario: RSU 的基准取自该列

- **WHEN** 某 RSU 归属批次的 `Est. Cost Basis (per share):` 为 `90.36`
- **THEN** 该批次的单位成本基准为 `90.36`
- **AND** 系统 SHALL NOT 对 RSU 施加 `min()`

### Requirement: 结果写回对账表时覆盖并显示新旧值

系统 SHALL 支持把解析结果就地写进对账 CSV 中 `(ticker, account)` 对应的那一行。
目标行已有值时 SHALL 覆盖，并 SHALL 在输出中同时打印旧值与新值。

覆盖是刻意的，且与生成空白模板时的**拒绝覆盖**方向相反：模板保护的是
所有者逐行读券商屏幕填出来的人工成果，而这一格是机器算出、随时可重算的。
拒绝覆盖会让每次重跑都必须先手工清空一格。打印旧值是为了让「它变了」
出现在输出里而非静默发生。

账户名 SHALL 由调用方显式给出，系统 SHALL NOT 从文件推断，也 SHALL NOT
对未知账户名做模糊匹配 —— 持仓文件本身不含账户名，而本仓库曾因
`E*TRADE` 与 `ETRADE` 的差异付出过排查成本。

#### Scenario: 写进空行

- **WHEN** 对账表中该行的成本列为空
- **THEN** 该行被填入解析结果，其余行不变

#### Scenario: 覆盖已有值并显示两者

- **WHEN** 对账表中该行已有一个值
- **THEN** 该行被新值覆盖
- **AND** 输出中同时出现旧值与新值

#### Scenario: 未知账户名被拒绝

- **WHEN** 给出的账户名不在对账表中
- **THEN** 系统报错中止，SHALL NOT 新增一行，也 SHALL NOT 匹配相近的名字

### Requirement: 一份文件描述一个持仓，出现第二个 symbol 即中止

系统 SHALL 在文件含多于一个 symbol 时报错中止，SHALL NOT 跨 symbol 求加权平均。

加权平均是对一个 `(ticker, account)` 说的。把两只股票混起来会产出一个
**完全正常的数字**，而没有任何下游能发现它是错的。

#### Scenario: 单一 symbol 正常解析

- **WHEN** 文件中所有持仓行的 symbol 相同
- **THEN** 解析正常完成

#### Scenario: 多个 symbol 中止

- **WHEN** 文件中出现两个不同的 symbol
- **THEN** 系统报错中止并列出所见的 symbol

### Requirement: 对账表可携带券商股数，并与库中股数交叉验证

对账表 SHALL 支持一个**可选**列 `broker_shares`。该列有值时，对账 SHALL
将其与该持仓的 `current_shares` 比较并报出差异；该列缺失或为空时，
对账行为 SHALL 与不存在该列时完全一致。

这是股数第一次有**独立**的第二来源：库中的股数源自 `positions.md`，
而 `positions.md` 的股数同样是照券商屏幕抄的，两者相等不构成验证。

#### Scenario: 股数一致

- **WHEN** 对账表给出的 `broker_shares` 与 `current_shares` 相等
- **THEN** 对账不报股数差异

#### Scenario: 股数不一致

- **WHEN** 两者不等
- **THEN** 对账报出该持仓的股数差异

#### Scenario: 未提供券商股数

- **WHEN** 对账表不含 `broker_shares` 列
- **THEN** 对账输出与该列存在之前完全一致
- **AND** 系统 SHALL NOT 把缺失当作「股数一致」

### Requirement: 对账表写回数据库有一条可重复的路径，dry-run 默认

系统 SHALL 提供一条命令，把对账 CSV 里的 `broker_avg_cost` 写进对应 lot 的
`lots.avg_cost`，并同时写下来源与核对日期。该命令 SHALL 默认 dry-run，
真写 SHALL 需要显式的 `--write`。

dry-run SHALL **走完整条写入路径再 rollback**，SHALL NOT 提前 return ——
后者会让唯一约束冲突在 dry-run 里隐身，等真跑才第一次暴露，而那时已经没有
dry-run 了。

2026-08-17 那次修复是手工生成 SQL 再手工执行的，**那个文件不在仓库里**；
券商数字每年会变几次，这条要求存在是为了下一次不必重来一遍。

#### Scenario: 默认不写

- **WHEN** 不带 `--write` 执行
- **THEN** 三张表的内容一字不变
- **AND** 会话在 rollback 时确有待写对象（只数行数的话，一个「提前 return
  什么都不 add」的假 dry-run 同样通过）

#### Scenario: 写入同时落下来源与日期

- **WHEN** 带 `--write` 写入某一行
- **THEN** 该 lot 的 `avg_cost`、`avg_cost_source`、`avg_cost_as_of` 一起被写入

#### Scenario: 值相同的行仍然补来源

- **WHEN** 某行的 `broker_avg_cost` 与库里的 `avg_cost` 已经相等
- **THEN** 该行的值不变，而来源与核对日期照常写入

### Requirement: 写入命令的两个断言各自约束不同的失败

命令 SHALL 接受 `--expected-rows`（预期触及的行数）与 `--expected-cost-delta`
（预期的组合总成本基准变化额），两者不符即中止且不写入。

两者 SHALL NOT 互相替代：行数抓「表少了几行」或「账户名对不上导致某些行静默
掉出测量」，而**掉出与没填在读起来上完全一样**；总额变化抓「本该幂等的行被
动了」，那种失败行数完全正常。

`--expected-cost-delta` 的期望值 SHALL 来自调用者的独立计算，而非脚本自己
算出来的任何中间量 —— 否则它是一个恒真的检验。

#### Scenario: 行数不符即中止

- **WHEN** 对账表比 `--expected-rows` 少一行
- **THEN** 命令中止，且什么都没有写入

#### Scenario: 总额变化不符即中止

- **WHEN** 实际的成本基准变化额与 `--expected-cost-delta` 不符
- **THEN** 命令中止，且什么都没有写入

#### Scenario: 断言比的不是另一个口径

- **WHEN** 把一个**行数**当作 `--expected-cost-delta` 传入
- **THEN** 命令中止 —— 只喂正确口径的数，任何口径的实现都会通过

### Requirement: 对账表可携带每行的成本来历

对账 CSV SHALL 支持一个**可选**列 `basis_source`。该列有值时，写入命令
SHALL 用它作为该行的 `avg_cost_source`；缺失或为空时 SHALL 视为
`broker_sheet`，且对账行为 SHALL 与不存在该列时完全一致。

`read_etrade_holdings --merge-into` 写入某一格时 SHALL 同时把该行的
`basis_source` 写为 `computed_holdings` —— **写值的人同时写下它的来历**。

区分是必要的：其余各行是照券商 App 抄的，而由持仓文件算出的那一行**故意与
券商屏幕上的数不同**（券商那一列随税务状态重算），重新核对它的动作也不同。
把两者混为一谈，未来会有人拿券商 App 去验一个本就不该相等的数。

#### Scenario: 缺失该列时行为不变

- **WHEN** 对账表只有四列
- **THEN** 写入命令照常工作，所有行的来源为 `broker_sheet`

#### Scenario: 该列有值时被采纳

- **WHEN** 某行的 `basis_source` 为 `computed_holdings`
- **THEN** 该 lot 的 `avg_cost_source` 写为 `computed_holdings`

#### Scenario: 合并持仓文件结果时顺手写下来历

- **WHEN** `read_etrade_holdings --merge-into` 写入某一行的成本
- **THEN** 该行的 `basis_source` 同时被写为 `computed_holdings`

#### Scenario: 非法取值被拒绝

- **WHEN** 某行的 `basis_source` 不在允许的取值内
- **THEN** 写入命令中止，且什么都没有写入

### Requirement: 判定写进了哪个库不得采信脚本自己的输出

验证 SHALL 由两条**互相独立**的证据构成：写入命令重跑一次 dry-run
（「待改写」应翻转为「已改写」），**加上**从另一条数据库连接查询同一批行。

脚本连的是哪个库正是待证的事，因此它自己的输出不构成证据。
本仓库的 dry-run 曾经跑在本地 docker 上而看起来与生产完全一样。

#### Scenario: 重跑的 dry-run 显示无待改写

- **WHEN** 真跑之后再次执行 dry-run
- **THEN** 报告显示没有待改写的行

#### Scenario: 独立连接确认来源分布

- **WHEN** 从脚本之外的连接查询全部 lot
- **THEN** `avg_cost_source` 的分布与写入报告一致

