# EtfFund 项目基本情况与并入说明

本文件由 EtfFund 项目的会话生成，用于在 ValPulse 中继续工作。目标是让接手的人只读这一份文件，就能知道前一个项目做了什么、口径是什么、哪些能搬、哪些不要搬。

写作时间：2026-12-12

## 项目定位

EtfFund 是一个 A 股场内 ETF 的每日行情监控工具，回答「我关注的 ETF 今天怎么样、谁在变强变弱、有没有异常」，不负责指数估值。

与 ValPulse 的分工：

| | EtfFund | ValPulse |
| --- | --- | --- |
| 核心对象 | ETF 价格与持仓 | 指数 PE/PB 分位 |
| 关键输出 | 动量排名、趋势与异常提醒 | 分位分级、估值看板、邮件 |
| 持仓视角 | 有，区分持仓与仅关注 | 有「我的持仓」估值卡片 |
| 估值能力 | 仅调研，未落地 | 已完整实现并上线 |

结论：估值一律以 ValPulse 为准，EtfFund 只贡献行情监控和动量视角。

## 代码位置与状态

- 本地路径：`D:\Repos\QLProjects\EtfFund`
- 最新提交：`591ae73`
- 远程：只有 Gitee，`git@gitee.com:QLProjects/EtfFund.git`，没有 GitHub 远程
- 可运行状态：`python etf_monitor.py`（在线）与 `--from-cache`（离线）均已验证

## 技术栈与目录

- Python 3.11 虚拟环境，依赖：`akshare==1.20.75`、`baostock==0.9.4`、`pandas==3.1.2`、`PyYAML==6.0.4`
- 无 Web 框架，HTML 报表由字符串模板生成，图表使用本地 ECharts

```text
EtfFund/
├── etf_config.yml            # 观察池配置
├── etf_monitor.py            # 取数、SQLite、指标、Markdown/CSV 输出
├── html_report.py            # 自包含 HTML 日报
├── web/                      # 本地 echarts.min.js 与 charts.js
├── tools/ci_smoke.py         # 数据源连通性冒烟
├── test_etf_monitor.py       # 配置、数据库、指标测试
├── test_html_report.py       # HTML 输出测试
├── .workflow/                # Gitee Go 配置
├── .github/workflows/        # GitHub Actions 配置
└── data/etf_monitor.db       # SQLite
```

## 观察池配置

`etf_config.yml` 每个标的五个字段：

```yaml
- code: "512660"
  name: 军工ETF
  category: 军工
  holding: true      # true 持仓，false 仅关注
  tags: [AI]         # 可选标签，如 AI、跨境
```

当前 17 只，5 只持仓：512660 军工、512000 券商、159934 黄金、159781 双创50、159361 A500。同一代码重复配置会被拒绝。

## SQLite 数据模型

`data/etf_monitor.db`，两张表。

`history_meta`：每个 ETF 一行当前元数据，主键 `code`，记录 `source_key`、`source`、`source_function`、`adjustment`、`price_adjustment`、`amount_unit`、`volume_unit`、`fetched_at`、`requested_start_date`、`requested_end_date`、`rows`、`first_date`、`last_date`、`quality_warnings_json`。

`history_daily`：日线，主键 `(code, trade_date)`，外键指向 `history_meta` 并级联删除，字段为 `open`、`close`、`high`、`low`、`volume`、`amount`、`amplitude_pct`、`source_change_pct`、`source_change`、`turnover_pct`。

写入策略：单事务内先替换元数据、删除该代码旧日线、再插入新日线，任一步失败整体回滚。因此同一 ETF 不会残留换源前的旧记录，但从结构上只保留**一套当前口径**，不做多源并存。这一点与 ValPulse 的单库双源（`source` 区分 prod/test）不同。

## 指标口径

全部为确定性计算，与 ValPulse 一样不做 AI 推断。统一前复权（`ADJUSTMENT = "qfq"`），年化交易日取 252。

- 当日涨跌：`close[t] / close[t-1] - 1`
- N 日收益：`close[t] / close[t-N] - 1`，数据不足返回空值
- 20/60 日均线：最近 N 个收盘价简单平均
- 相对均线：`close / maN - 1`，正数表示在线之上
- 20 日年化波动率：最近 20 个日收益率的样本标准差（`ddof=1`）乘 `sqrt(252)`
- 60 日回撤：`close / max(最近60日收盘) - 1`，注意基准是收盘价高点，不是最高价
- 成交额比：当日成交额除最近 20 日成交额均值
- 动量排名：池内按 60 日收益降序，`method="min"`
- 排名变化：上一共同交易日排名减当前排名，正数表示上升

## 提醒规则

三个固定类别，阈值写死在代码里：

- 趋势变化：相对 20 日或 60 日均线的正负方向发生翻转
- 排名变化：排名变化的绝对值达到 2 位及以上
- 风险或成交异常：单日涨跌绝对值达到 5%，或 60 日回撤达到 10%，或成交额达到 20 日均值的 2 倍

提醒只表示需要人工查看，不是买卖信号。

## 数据源与已知问题

- AkShare 主源：东方财富接口会被限流，曾出现整批失败
- BaoStock 备用：实际跑通，全池可用，是当时的日报实际来源
- 单次报告只用一个源，避免混用；离线读取会校验全池来源与复权口径一致
- 4 只 ETF 曾触发「单日变动超过 20%」的历史质量警告，未逐条核实
- SQLite 中的前复权历史可被数据源追溯修改，不具备 Point-in-time 能力，不能据此宣称无偏回测

## 输出产物

- `reports/etf_daily_YYYY-MM-DD.md`：可读日报
- `reports/etf_daily_YYYY-MM-DD.csv`：指标明细
- `reports/etf_daily_YYYY-MM-DD.html`：离线看板，五组联动图表
  - 单只 ETF 最近 120 日收盘价、20/60 日均线、成交额，可切换标的与缩放
  - 当日/5/20/60 日收益热力图
  - 20 日波动率对 60 日收益的散点图
  - 60 日收益排名，提示含排名变化、回撤、波动率
  - 成交活跃度，标出 2 倍阈值线
- 完整指标表默认折叠，支持按列排序
- 筛选（全部/持仓/关注/AI/跨境）与搜索会联动全部图表

## 测试覆盖

`python -m unittest` 共 17 项，覆盖配置校验、字段标准化、重复日期与缺失值、指标计算、历史不足、排名与排名变化、日期落后标的剔除、SQLite 往返、换源覆盖、写入失败回滚、HTML 非有限值与脚本安全、本地资源完整性。

## 与 ValPulse 的映射

修正一个此前的未知项：159361 是 A500ETF，对应中证A500（000510）。

| ETF | 标的指数 | ValPulse 是否已覆盖 |
| --- | --- | --- |
| 512660 军工ETF | 399967 中证军工 | 是 |
| 512000 券商ETF | 399975 证券公司 | 是 |
| 159781 双创50ETF | 931643 科创创业50 | 是 |
| 159361 A500ETF | 000510 中证A500 | 是 |
| 159934 黄金ETF | 商品，无 PE/PB | 是，按价格分位处理 |

**5 只持仓的指数在 ValPulse 中已全部覆盖，不需要新增数据源。**

仅关注标的中，ValPulse 已覆盖或接近覆盖的有：512400 有色金属（000819）、588200 科创芯片（000685，ValPulse 用 H30184 中证全指半导体，属不同指数需确认）、513180 恒生科技。

尚未覆盖、需先核实标的指数的：159611、159865、515880、159363、159516、159732、159852、562500、513100。其中 159611 是电力ETF、159865 是养殖ETF、515880 是通信ETF，但**具体跟踪哪只指数必须按招募说明书核实**，不要凭名称推断。

## 并入 ValPulse 的建议

值得搬的：

- 指标函数与动量排名逻辑：`calculate_metrics`、`add_ranks`、`build_alerts`，纯计算、无副作用，可直接改造为 ValPulse 的模块
- 观察池配置思路：`holding` 与 `tags` 对「我的持仓」区分有用，可与 ValPulse 现有持仓配置合并
- HTML 图表里 ETF 层面的四类视图：多周期热力图、风险收益散点、动量排名、成交活跃度

不要搬的：

- 估值抓取与分位逻辑，ValPulse 已经更强
- SQLite 双表结构与写入策略，与 ValPulse 的 `series`/`snapshots` 加单库双源不一致，强行合并会破坏现有看板
- Markdown 日报体系，ValPulse 的邮件加法看板路径更完整

合并时要先解决的一个真问题：ValPulse 的 `series` 表按 `(code, date, metric)` 存**指数**序列，EtfFund 存的是 **ETF 价格**。两者代码体系和口径不同，建议在 ValPulse 中新增独立的 ETF 行情表，而不是塞进 `series`，否则会和指数序列混在一起，破坏分位计算和看板。

## 自动化方面的教训

EtfFund 在 CI 上走过弯路，记录下来避免重复：

- 仓库托管在 Gitee，却按 GitHub Actions 思路准备配置，方向一开始就错了
- 本机能取到数据不代表 CI 能取到。中证、乐咕、东方财富、BaoStock 都是国内源，海外 runner 的典型表现是返回空数据或连接被重置，而不是明确报错
- 为此写了 `tools/ci_smoke.py`，只做连通性验证，可输出每项的成功失败与耗时

ValPulse 已经踩过同类问题并有结论：`530c395` 停用了 GitHub 原生 cron，改由外部定时器触发 `workflow_dispatch`；README 也记录了东方财富按 IP 拦截 Actions 出口并做 Referer 加退避重试。**新工作不要再依赖 GitHub 原生定时。**

## 边界

两个项目都不接券商、不自动下单、不生成买卖建议。程序只做数据计算，AI 只做解释。所有实际交易由人工独立决策。
