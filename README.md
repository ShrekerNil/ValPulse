# ValPulse - 每日指数估值自动化系统

每日自动抓取主要指数估值数据，计算近 10 年 PE/PB 分位，生成可交互的估值看板并推送邮件。全程无人值守：数据抓取、入库、分位计算、看板渲染、部署、消息推送全部自动完成。

## 当前状态（2026-12-13）

- **双远程共存**：GitHub `git@github.com:ShrekerNil/ValPulse.git`（`origin`）+ Gitee `git@gitee.com:QLProjects/ValPulse.git`（`gitee`），两边 `main` 保持一致，改代码后两个都要推。
- **架构已切换为「Gitee 取数 + GitHub 渲染」**（2026-12-13）：Gitee Go（国内构建机）负责抓取、入库、邮件、数据库回推；GitHub 只保留 `render-deploy` 流水线，从 Gitee 拉取 `data/valuation.db` 后用 `python -m src.pipeline --render-only` 渲染并部署 Pages（渲染只读 db + 代码，不抓数据，海外网络无影响）。旧 GitHub 抓取链路（daily.yml）触发已停用，cron-job.org 触发任务可删除。
- **估值数据库已清空重建**（2026-12-13）：旧库大量空数据，弃用；自本日起由 Gitee Go 重新积累，各指数分位历史起点 = 新库首次运行日。
- **GitHub 原生 cron 的教训**：`schedule` 的 UTC cron 实测会排队延迟数小时，已弃用；Gitee Go 定时启用后同样需先实测准点率再依赖。
- **Gitee Go 冒烟实测 6/6 通过**：Python 3.11.9，中证 PE 8.1s、乐咕 PE/PB 各 <1s、蛋卷 PB 0.3s、factsheet PDF 0.4s、腾讯行情 0.2s；整次任务约 2.5 分钟（其中 2 分钟是装依赖）。免费额度 1000 核分/月，估算月耗 70~220 核分，余量充足。流水线配置在仓库 `.workflow/` 目录。
- **中证 PE 接口已加固**：加 `Referer` + JSON 请求头、超时 60s、失败重试 3 次（Gitee 构建机上不加 Referer 会读超时）。
- **正式/测试标记**：`source` 仍为 `prod`/`test`；Gitee Go 通过 `VALPULSE_SOURCE=prod` 显式标记，GitHub 渲染流水线在 Actions 环境自动标 `prod`。

## 待办事项

| 优先级 | 事项 | 状态 |
| --- | --- | --- |
| 高 | Gitee 正式日报试跑：网页「流水线级变量」配置 `MAIL_USER`/`MAIL_PASS`/`MAIL_TO`（勾选加密），手动触发验证邮件发送与 `data/valuation.db` 回推 | 进行中 |
| 高 | 验证 render-deploy：Gitee 日报跑完后手动触发 GitHub 渲染流水线，确认 Pages 看板更新 | 进行中 |
| 高 | Gitee Go 配工作日 23:30 定时触发（cron 用 UTC，且其星期编号周日=1，需实测）；稳定后启用 render-deploy 的 schedule | 待办 |
| 高 | 合并 EtfFund（`D:\Repos\QLProjects\EtfFund`，Gitee `591ae73`）：迁移 ETF 观察池配置、指标计算、排名提醒、HTML 报告与 17 项测试，详见 `HANDOFF-etffund.md` | 待办 |
| 高 | ETF 数据独立建表（`etf_meta`/`etf_daily` 或独立 `data/etf.db`），**不写入指数估值 `series` 表** | 待办 |
| 中 | 看板增加「ETF 监控」区块、邮件增加持仓 ETF 摘要与触发提醒；ETF 持仓与指数代码打通（512660→399967 等） | 待办 |
| 低 | 国内网络下评估降低乐咕 8 秒请求间隔，进一步缩短单次时长 | 待办 |

## 功能

- **覆盖范围**：A 股宽基/行业/策略指数 29 个（含中证A500、证券公司、科创创业50 等）+ 恒生科技 + 黄金
- **数据存储**：SQLite 单库双源（`source` 区分 `prod` 正式 / `test` 测试），全历史留存，每日由 Gitee Go 自动回推，支持日环比与长期回溯
- **分位计算**：近 10 年窗口历史分位，剔除亏损期（PE 为负）样本
- **四级分级**：<20% 低估 / 20-70% 合理 / 70-90% 偏高 / >90% 高估
- **我的持仓**：按定投视角展示持仓基金对应指数的估值卡片（指标双列排版、迷你走势图、鼠标与触摸通用的悬浮提示）、组合冷热温度，附定投信号建议（低估加大/合理正常/偏高减少/高估止盈）
- **大盘**：PE/PB 分位散点地图，按「左下=低估、中间=合理、右上=高估」几何分区，直观粗筛全市场位置
- **大盘温度**：宽基综合分位（PE/PB 等权）合成 0-100 温度，用于邮件摘要
- **交互看板**：单页 HTML，ECharts 绘制；悬停显示竖线与跟随提示框（不画十字线，无缩放控件），无静态图、无归档页堆积
- **推送**：QQ 邮箱 SMTP 发送 HTML 邮件（综合分位估值表 + 三组关注名单〔综合低估 / 综合偏高·高估 / PE·PB 双低〕 + 持仓信号 + 完整看板链接）
- **失败告警**：流水线整体崩溃时自动发送告警邮件（附 Actions 日志链接），不会静默失败
- **配色**：涨红跌绿（A 股惯例）；估值分位用绿→黄→红连续热力（低估→高估）

## 数据源（全部免费）

| 数据 | 来源 | 频率 |
| --- | --- | --- |
| A 股指数 PE/PB 历史（约2005年至今） | 乐咕乐股 | **月频历史 + 最新一个交易日值**（10 年窗口约 121 个样本） |
| 乐咕未收录指数的 PE（A500、证券、军工、半导体、科创创业50 等） | 中证指数官网 `index-perf` | 日频（A500 自 2024-09） |
| 证券公司、中证军工、环保、恒生科技、煤炭、传媒、电子 PB 历史 | 蛋卷基金（雪球） | 周频 |
| 无免费 PB 历史的指数（A500、半导体、有色金属、汽车等 11 个） | 中证指数官方 factsheet PDF | 仅最新一期 |
| 指数行情/涨跌 | 腾讯行情（主）/ 中证官网收盘价（CSI 指数）/ 东方财富（兜底） | 实时或上一交易日 |
| 恒生科技 PE 历史 | 乐咕乐股（恒生指数公司数据） | 月频 |
| 黄金历史价格 | 东方财富（主）/ 新浪财经（兜底） | 日频 |

口径说明：
- A 股 PE/PB 优先使用与中证官方整体法一致的加权口径（已交叉验证，差异 <5%）。
- 蛋卷 PB 与中证官方 factsheet 口径存在约 13% 差异（如证券公司 1.1617 vs 1.02），同一指数的 PB 序列不混用两个来源。
- 代码保留 multpl（标普500 月频 PE / 季频 PB）通道，当前配置未启用任何标的。
- 黄金等商品无 PE/PB 概念，看板中仅展示价格历史分位并明确标注。

## 数据处理流程

`python -m src.pipeline` 每日执行一次，流程为：抓取 → SQLite 入库 → 分位计算 → 快照导出 → 看板渲染 → 邮件推送。

另有 `python -m src.pipeline --render-only`：不抓取、不推送，直接用库内现有数据导出前端 JSON 并渲染看板——GitHub 的 render-deploy 流水线（拉取 Gitee 回推的数据库后渲染部署 Pages）即使用此模式。

### 1. 抓取与来源分发

每个标的由 `config.yaml` 的 `code` / `source` / `pb_source` 决定抓取路径：

| 标的类型 | PE 来源 | PB 来源 |
| --- | --- | --- |
| 普通 A 股指数 | 乐咕 `index-basic-pe`；失败时中证官网兜底 | 乐咕 `index-basic-pb` |
| `source: csi`（A500、证券、军工、半导体、科创创业50 等） | 中证官网 `index-perf`（`peg` 字段即 PE） | 由 `pb_source` 指定 |
| 恒生科技 | 乐咕恒生专题页（月频） | 蛋卷周频 PB |
| 黄金 | 无 | 无（仅价格） |

`pb_source` 可选值：
- `danjuan`：蛋卷基金 `pb_history`，周频历史，可算 10 年分位（证券公司、军工、环保、恒生科技、煤炭、传媒、电子）。
- `factsheet`：中证官方 factsheet PDF 中的最新市净率，只有单个快照，无历史（A500、半导体等 11 个指数）。
- `multpl`：multpl.com 季度 PB 表（标普500），代码保留但当前无标的启用。

抓取层统一做了：乐咕 8 秒请求间隔 + CSRF 刷新 + 指数退避重试；腾讯行情批量请求；腾讯缺失的标的优先用中证官网 `index-perf` 自带的收盘价（`source: csi` 的指数），其余（如跨境指数）用东方财富 `2.H30184` 这类 secid 兜底，请求带 Referer 并重试一次；黄金以东方财富 K 线为主（三域名轮询重试）、新浪分段数据为备，全部失败时沿用库内历史价。单个标的异常只记入 `failed` 并在邮件中告警，不阻断整条流水线。

### 2. 入库

- `series` 表：按 `(code, date, metric)` 保存 `pe` / `pb` / `price` 全历史序列，重复运行只更新同一天的值。
- `snapshots` 表：保存每期算好的当前值、分位、分级、样本数、综合分位与日涨跌，供看板按日期回看。
- 单库双源：两张表都带 `source` 字段，Gitee Go 写 `prod`（正式）、本地运行写 `test`（测试），互不覆盖；看板顶部可切换。
- 日期统一归一化为 `YYYY-MM-DD`，避免 ECharts 时间轴解析失败。

### 3. 分位计算

- 窗口：近 10 年（`percentile.window_years`）。
- 样本清洗：剔除 `None`、非数值和非正数（亏损期 PE、异常 PB 不参与分位）。
- 分位定义：窗口内小于等于当前值的样本占比（0-100）。
- 分级阈值：`<20%` 低估、`20-70%` 合理、`70-90%` 偏高、`>90%` 高估。
- 样本不足：窗口内样本数小于 `min_samples`（默认 30）时，**PE 与 PB 使用完全相同的处理**——分位置为 `None`，看板与邮件显示「—」，分级为「数据不足」，且不参与综合分位，避免单点或低样本产生误导性的 100% 分位与动作建议。
- 频率差异：日频（A 股）、周频（蛋卷 PB）、月频（标普 PE、恒生科技 PE）、季频（标普 PB）共用同一套窗口逻辑，样本数量级不同，解读时需注意。
- 黄金：只计算价格分位，不参与 PE/PB 与温度合成。

### 4. 输出

分位结果写入 `snapshots` 表后导出 `reports/data/series.json` 与 `snapshots.json`，再由 `report.py` 渲染单页看板；邮件摘要由 `push.py` 基于同一份 records 生成。看板与邮件因此始终同源，不会出现口径不一致。

### 5. 已知限制

- 中证A500（2024-09 发布）、恒生科技（2020-07 发布）历史不足 10 年，所谓「10 年分位」实际使用全部可得历史。
- A500、半导体等 11 个指数只有中证 factsheet 的单点 PB 现值，PB 分位显示「—」，分级为「数据不足」，不参与综合分位——**因此这些指数的「综合」实际等于 PE 分位**，与其他 PE+PB 等权的指数口径不同，横向排序时需注意。
- 中证对新能源（000941）、房地产（000948）不披露市净率（factsheet 为 `--` 或数值残缺），蛋卷也无对应数据，这两个指数只有 PE 分位。
- 蛋卷 PB 周频且口径与中证官方略有差异，适合看历史位置，不适合与官方 PB 绝对值直接对比。
- 腾讯无行情的 CSI 指数，收盘价与日涨跌改用中证官网 `index-perf` 返回的收盘价计算，已与东财行情交叉核对一致。
- 东方财富接口会按 IP 拦截（GitHub Actions 出口常见），代码已带 Referer 与重试；黄金三个源（东财两域名 + 新浪）全部失败时，自动沿用库内已有历史价，不再整条失败。
- **分位基准不完全统一**：各指数历史起点不同（A500 约 2.3 年、科创创业50 约 5.6 年、通信设备约 7.8 年、恒生科技约 5.4 年，乐咕系约 10 年），频率也不同（乐咕月频、中证日频、蛋卷周频）。分位是「该指数在自身数据源历史中的位置」，不是跨指数统一尺子，横向比较仅供参考。
- 每次分位只用**当次抓取的同一源序列**计算，不把不同源的数值拼接；但库里可能残留早期 factsheet 的 PB 点（如煤炭 2026-10-30 的 1.78 夹在蛋卷周频 1.85 附近），会让看板走势图出现小台阶，不影响分位数值。

## 部署（Gitee Go 取数 + GitHub Pages 展示）

### 远程仓库

```bash
origin  git@github.com:ShrekerNil/ValPulse.git   # 看板 Pages 托管、历史主仓库
gitee   git@gitee.com:QLProjects/ValPulse.git    # 国内 CI（Gitee Go），新启用
```

两个远程的 `main` 需保持一致。标准操作顺序（避免 rebase 后另一边被拒）：

```bash
git pull --rebase origin main     # 先对齐 GitHub（每天有 bot 数据库提交）
git push origin main
git push gitee main               # 最后推 Gitee
```

### 创建仓库并推送代码（首次）

```bash
cd D:\Repos\QLProjects\ValPulse
git remote add origin https://github.com/<你的用户名>/<仓库名>.git
git push -u origin main
```

> 仓库公开可享无限 Actions 分钟；私有仓库每月 2000 分钟也远够用（本系统每日约 20 分钟，每月约 600 分钟）。

### 配置 QQ 邮箱推送

> 取数链路已迁至 Gitee Go：邮件变量改在 **Gitee 流水线的「流水线级变量」**里添加并勾选加密；GitHub 侧的 render-deploy 流水线不发邮件，无需配置 secrets。以下 GitHub Secrets 步骤仅在恢复 daily.yml 兜底链路时需要。

1. QQ 邮箱 → 设置 → 账户 → 开启 `POP3/SMTP` 服务 → 按提示短信验证后获得 **16 位授权码**（不是登录密码）
2. 仓库页面 → Settings → Secrets and variables → Actions → New repository secret，新建两个 secret：

| Name | Value |
| --- | --- |
| `MAIL_USER` | 发件 QQ 邮箱地址，如 `12345@qq.com` |
| `MAIL_PASS` | 上一步获得的 16 位授权码 |

> `MAIL_TO`（收件地址）可不配，默认发给自己。未配置 `MAIL_USER`/`MAIL_PASS` 时流水线照常运行，仅跳过邮件推送。

### 开启 GitHub Pages

仓库页面 → Settings → Pages → Source 选择 `gh-pages` 分支 → Save

几分钟后访问 `https://<你的用户名>.github.io/<仓库名>/` 即可看到估值看板。国内访问慢的话本地开代理即可；邮件推送本身不受网络影响。

### 定时任务（当前链路）

- **取数与邮件**：Gitee Go 流水线（`.workflow/`），当前手动触发，定时配置待办（见下文 Gitee Go 小节）。
- **渲染部署**：GitHub `render-deploy` 流水线，Gitee 日报跑完后手动触发（Actions 页面 → render-deploy → Run workflow）；schedule 待 Gitee 定时稳定后启用。
- **旧链路已停用**（2026-12-13）：`daily.yml` 触发已置空（`on: {}`），cron-job.org 的触发任务可删除；如需 GitHub 兜底抓取，把 `on: {}` 改回 `workflow_dispatch:` 即可。

### Gitee Go（国内 CI，取数主链路）

流水线配置在仓库 `.workflow/` 目录（Gitee 网页保存流水线时会自动提交该文件）。

- 模板选「Python构建、部署到自有主机」后**删除部署阶段**即可，构建在 Gitee 官方云端构建机（国内网络）执行，不需要自己的服务器。
- Python 版本选 **3.11**（代码用了 3.10+ 语法，3.9 跑不了）。
- 触发方式：Gitee 网页 → 流水线 → 运行（当前手动）；定时触发待配置。
- 构建命令：

```bash
python --version
pip install -r requirements.txt -i https://mirrors.aliyun.com/pypi/simple/
export VALPULSE_SOURCE=prod
python -m src.pipeline
git config user.name "valpulse-bot"
git config user.email "bot@valpulse.local"
git add data/valuation.db
git commit -m "chore: 估值数据库 $(date +%F)" || echo "数据库无变化"
git push origin HEAD:main
```

- 邮件变量在「流水线级变量」里添加并勾选加密：`MAIL_USER`、`MAIL_PASS`、`MAIL_TO`。
- 只验证数据源连通性时，把 `python -m src.pipeline` 换成 `python tools/ci_smoke.py --timeout 120`（该脚本只拉取统计，不写库、不发邮件）。

## 本地运行

```bash
pip install -r requirements.txt
python -m src.pipeline
```

看板生成在 `reports/index.html`，浏览器直接打开即可交互查看。
本地推送需设置环境变量 `MAIL_USER` 和 `MAIL_PASS`（授权码）。

> 本地运行写入 `source=test`，不会覆盖远端正式数据；看板顶部数据源下拉默认显示 `prod`，切到 `test` 才能看到本地测试结果。

## 目录结构

```
config.yaml               # 指数清单、持仓配置、分位阈值、抓取参数
src/
  fetchers.py             # 数据抓取（乐咕/中证/腾讯/蛋卷/multpl/factsheet/东财/新浪，限速与重试）
  db.py                   # SQLite 存储（全历史序列 + 每期快照）
  percentile.py           # 近10年分位计算与分级
  signal.py               # 定投信号、组合温度、大盘温度
  report.py               # 单页交互看板（ECharts）
  push.py                 # QQ 邮箱 SMTP 推送
  pipeline.py             # 主流程
tools/
  ci_smoke.py             # 数据源连通性冒烟（CI 环境验证用，不写库不发邮件）
data/
  valuation.db            # 估值数据库（随代码入库，Gitee Go 每日回推）
reports/                  # 生成的看板（Pages 托管，render-deploy 自动部署）
.github/workflows/        # render-deploy（拉 Gitee 库渲染部署 Pages）；daily.yml 已停用
.workflow/                # Gitee Go 流水线配置（取数+邮件+数据库回推）
```

## 配置持仓

编辑 `config.yaml` 的 `holdings`，按「场外 / 场内」分组，每只基金对应一个指数代码：

```yaml
holdings:
  场外:
    - fund: "易方达中证A500ETF联接A"
      fund_code: "022459"
      code: "000510.CSI"
    - fund: "易方达黄金ETF联接A"
      fund_code: "000307"
      code: "GOLD.AU9999"
  场内:
    - fund: "国泰中证军工ETF"
      fund_code: "512660"
      code: "399967.SZ"
      etf: "512660"        # 场内标的，卡片显示实时净值
      watch:               # 可选：卡片上的盯盘提示
        metric: "净值"
        rule: "≤0.88买5000 · ≤0.82买7000"
```

`code` 需与 `indexes` 中的指数代码一致；`fund_code`、`etf`、`watch` 均可省略。持仓模块按对应指数的综合分位合成组合温度，并给出定投信号建议——仅为数据分析，不构成投资建议。

## 运维

### 平时：零操作

定时触发配置完成后，系统按当前版本每天 23:30（北京时间）自动运行，你什么都不用做。当前（定时未配期间）需每天在 Gitee 网页手动运行流水线。

远端 main 分支每天会多出两条 bot 提交：Gitee 侧 `valpulse-bot` 的「chore: 估值数据库」（Gitee Go 回推，供次日算环比）和 GitHub 侧 render-deploy 的「chore: 同步 Gitee 估值数据库」（把 Gitee 的库同步回 GitHub main 供本地开发）。这是正常回推，不是误操作或他人改动。你的本地仓库会因此逐渐落后于远端，只要不改代码就无影响。

### 更新代码后的操作

改代码和改配置（`config.yaml` 的指数清单、持仓、分位阈值等）流程相同：

```bash
# 1. 先拉取远端（远端每天有 bot 数据库提交，不拉就推会被拒绝）
git pull --rebase origin main

# 2. 修改代码，提交推送（两个远程都要推）
git add .
git commit -m "描述你的改动"
git push origin main
git push gitee main
```

3. **推送不会自动触发流水线**，验证新版本效果：
   - Gitee 网页 → 流水线 → **运行**（取数、邮件、回推 db）
   - Gitee 跑完后，GitHub 仓库 → Actions → 左侧「render-deploy」→ **Run workflow**（渲染部署看板）
   - 待 Gitee 定时与 render-deploy 的 schedule 启用后，推送次日自动生效

4. 运行成功的标志：收到当天邮件，且 Pages 看板内容已更新。

### 本地 gh CLI 触发流水线

GitHub 侧现只剩 render-deploy（渲染部署），命令行触发用 GitHub 官方 CLI（`gh`）；Gitee 流水线只能在 Gitee 网页触发：

```bash
# 1. 安装 gh（免安装版，下载解压即可）
#    release 地址：https://github.com/cli/cli/releases/latest
#    下载 gh_<版本>_windows_amd64.zip，解压后把 bin/gh.exe 放到 C:\Users\Shreker\bin\

# 2. 首次登录（浏览器 device flow，按提示在 github.com/login/device 输入一次性代码授权）
HTTPS_PROXY=http://127.0.0.1:10809 gh auth login --hostname github.com --git-protocol ssh --web

# 3. 触发渲染部署（在项目目录内执行；取数流水线在 Gitee 网页触发）
cd D:\Repos\QLProjects\ValPulse
HTTPS_PROXY=http://127.0.0.1:10809 gh workflow run render-deploy

# 4. 查看运行状态
HTTPS_PROXY=http://127.0.0.1:10809 gh run list --workflow=render-deploy --limit 3
```

> 关键点：
> - `gh` 本地直连 GitHub 会被墙，必须走代理（`HTTPS_PROXY=http://127.0.0.1:10809`，端口换成你自己的代理端口）。
> - `gh auth login` 只需做一次，凭据保存在 `~/.config/gh`，以后直接 `gh workflow run` 即可，不用再登录。
> - 触发后约 3~5 分钟跑完（装依赖 + 拉库渲染 + 部署），完成标志是 Pages 看板更新；邮件由 Gitee 侧发送。

### 出问题怎么办

- **怎么看状态**：Gitee 网页 → 流水线 → 运行记录（取数与邮件）；GitHub Actions 页面 → render-deploy → 运行记录（看板部署），绿勾为成功，红叉为失败（点进去有完整日志）
- **崩溃告警**：流水线整体失败时会收到一封「ValPulse 运行失败」邮件，附日志直链，点开即可定位报错；只有日报邮件没到但没有告警邮件，说明定时任务未触发，去 Actions 页面确认
- **回滚**：`git revert <出问题的提交>` 后 push（两个远程都要推），再手动触发 Gitee 流水线立即生效
- **数据源失效**：若某次运行中多个指数显示「数据不足」（如乐咕改版、IP 被限流），看板照常生成推送，但需要人工介入排查——这是本系统唯一需要你出手的场景

## 调整指数清单

编辑 `config.yaml` 的 `indexes` 列表即可增删指数（code 为乐咕代码格式，如 `000300.SH`）。
乐咕未收录的指数加 `source: "csi"` 走中证官网 PE；需要补充 PB 时再按上文指定 `pb_source`（`danjuan` / `multpl` / `factsheet`）。
添加后首次运行会自动验证数据可用性，抓取失败的指数会在推送中告警。历史不足 10 年的指数（如中证A500，2024 年发布）分位实际使用全部可得历史，仅供参考。

乐咕已收录的常用代码示例：
`000300.SH` 沪深300、`000905.SH` 中证500、`000852.SH` 中证1000、`000016.SH` 上证50、
`399006.SZ` 创业板指、`000688.SH` 科创50、`000932.SH` 中证主要消费、`000933.SH` 中证医药卫生，
`399986.SZ` 中证银行、`000992.SH` 全指金融、`000922.CSI` 中证红利、`000015.SH` 上证红利。

乐咕未收录、需加 `source: "csi"` 的示例：
`000510.CSI` 中证A500、`931643.CSI` 科创创业50、`399975.SZ` 证券公司、`399967.SZ` 中证军工、
`930651.CSI` 计算机、`H30184.CSI` 中证全指半导体（腾讯无行情，价格走东财兜底）。

## 常见问题

- **乐咕限流**：该站对频率敏感，已内置 8 秒请求间隔 + 指数退避重试。请勿调小 `interval_seconds`。
- **收不到邮件**：先确认授权码正确（16 位，非 QQ 密码）；QQ 邮箱的 SMTP 服务必须处于开启状态；邮件可能进了垃圾箱，加白名单即可。
- **日报链接**：邮件内"查看完整看板"链接指向 Pages 地址，国内访问慢的话本地开代理即可。
- **某周什么都没收到**：见「运维 - 出问题怎么办」：两封邮件都没有说明定时任务未触发，只有告警邮件说明流水线崩溃。
