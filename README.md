# StellarConvoyage · 利率预期 × 估值水位映射跟踪系统

> 把“25bp 的利率变化”翻译成“企业估值的水位与冲击幅度”。
> 一个可本地运行的宏观估值研究终端：每日同步美联储利率与 0AMV 活跃市值，用 DCF / 永续增长模型计算利率敏感度，叠加四大水位、MWI、戴维斯双击/双杀与个股跟踪。

![估值大盘](docs/shots/dashboard.png)

## 目录

- [功能](#功能)
- [快速开始](#快速开始)
- [系统架构](#系统架构)
- [数据与同步](#数据与同步)
- [API](#api)
- [测试](#测试)
- [目录结构](#目录结构)
- [已知边界](#已知边界)

## 功能

### 1. 估值大盘

- 每日同步 10Y / 30Y / 2Y 美债收益率与 EFFR，计算 10Y−2Y 期限利差。
- 以 10Y 为锚定位四大水位：极度宽松 / 偏低宽松 / 中性均衡 / 高位紧缩。
- 计算 25bp 利率冲击对参考 DCF 模型的影响，给出有效久期、估值曲线、冲击阶梯。
- 综合宏观水位指数 MWI（0~100）：利率压力、盈利支撑、风险溢价三因子。
- 戴维斯双击 / 双杀九宫格：利率方向 × 盈利修正方向。
- 0AMV 活跃市值面板：截图历史 + 每日全 A 重建 + 实际快照校正。

### 2. 估值观测场

- 两种现金流输入：增长假设（CF₀ + 近端增速 + 高增长年数 + 永续增长）或逐年自定义现金流。
- 利率路径：起始利率 → 目标利率，线性 / 一次性重定价 / 利率锁定。
- 输出内在价值、估值倍数、有效久期、25bp 冲击、终值占比。
- 估值曲线、现金流/现值柱状图、利率 × 永续增长热力图、逐年 DCF 明细。
- 预设公司画像：高久期成长 / 均衡蓝筹 / 周期价值 / 高股息公用。

![估值观测场](docs/shots/playground.png)

### 3. A 股公司估值模拟

- 输入 A 股代码或名称，加载最新年报财务与行情。
- 三种口径：归母净利润 / 经营现金流 / 自由现金流，各自计算历史 CAGR。
- 自定义净利润 / CF₀：在年报值基础直接修改，DCF 与市值对照立即重算；可恢复年报值。
- 输出模型价值 vs 当前市值、模型空间、市场隐含无风险利率、实际 PE / P/OCF / P/FCF。
- 分享链接：`/playground?code=600519`。

![A股公司估值](docs/shots/playground-company.png)

### 4. 活跃市值（0AMV）

- 独立菜单页 `/amv`，0AMV 日 K（开 / 高 / 低 / 收）。
- 截图期的上下影线按「单侧影线 ≤ 实体 15% + 价格 0.1%」重算（`amv.clean_ohlc`），去掉像素反推时吃到相邻 K 线/均线产生的假影线，收盘与实体保持不变。
- 当日涨跌幅、日内涨跌幅（收/开）、日内振幅、20 日涨跌、60 日位置。
- 最近 30 个交易日明细，支持 3M / 1Y / 3Y / MAX。
- 数据持久化在 SQLite `candles` 表，提供查询 API 与 CSV 导出。
- 每日 16:00 后自动同步，也可手动触发；东财失败自动降级腾讯批量行情。

![活跃市值](docs/shots/amv-page.png)

### 5. 长期跟踪

- 预置沪硅产业、中国电影、中广核矿业等示例，可加入任意 A 股 / 港股 / 美股（美股直接输入代码，如 `ANT`、`AAPL`、`BABA.N`）。
- 美股自动加载 **24 小时永续暗盘**（Hyperliquid HIP-3 自建合约市场，如 `xyz:ANT`）：UTC 自然日连续交易，周末也有 K 线；面板给出暗盘与美股收盘的偏离、24h 成交额、未平仓量与资金费率。
- **暗盘日K 接入同一套指标系统**：个股详情页可在「美股现货 / 暗盘 24/7」之间切换，BBI、短期底部、长期趋势、KDJ、S1/S2 信号与买卖建议全部按所选序列重算；清单行同时显示暗盘口径的信号。
- 暗盘日 K **全量同步落库**：Hyperliquid 每次返回合约的全部历史，站点整段覆盖写，每天 16:00 后的自动同步会带上暗盘；页面可展开查看全部历史日 K，并可导出 CSV。
- 美股自动加载 FINRA Reg SHO 日频场外（暗盘）数据：场外成交量、占当日成交量、场外短售占比与近 5 日均值，按日 K 成交量计算场外占比。
- 复刻通达信主图指标 V2：短期底部、BBI、长期趋势、KDJ、S1/S2 信号。
- 每只标的可配置买入区间、加仓价、目标价、止损、仓位与成本。
- 指标信号 + 计划位置合成建议：建仓 / 加仓 / 减仓 / 清仓 / 止损 / 等待。
- 执行记录逐笔落库，信号、计划、成交同页对照。

![长期跟踪](docs/shots/track.png)

### 6. 交易前必看

- 盘前经验总结页，当前收录沪硅产业“同长趋势下的两个 B1”案例。
- 案例数据在 `docs/TradeConclude/`，新增案例只需追加目录 + 清单。
- 侧边栏悬浮即轮播盘前经验，点击进入详情。

![交易前必看](docs/shots/lessons.png)

### 7. 利率数据中心

- 序列覆盖度、来源、观测数、最新日期。
- 手动 / 自动同步，失败降级链可追溯。
- CSV 导出。

![利率数据中心](docs/shots/data.png)

### 8. 方法论

- 估值公式、25bp 解析敏感度、有效久期、MWI 权重与刻度。
- 四大水位与策略对照表、戴维斯联动矩阵。

![方法论](docs/shots/theory.png)

## 快速开始

### EXE 启动（推荐）

仓库根目录的 `StellarConvoyage.exe` 是轻量 Windows 启动器：

- 双击启动本地服务，默认不自动打开浏览器；
- 任务管理器「详细信息」中进程名为 `StellarConvoyage.exe`；
- 结束该进程 / 关闭控制台窗口会一并结束 `pythonw` 子进程（Job Object）；
- 用 exe 启动时，进程名就是 exe 文件名；想改成「估值终端.exe」，重命名 exe 后直接运行即可。
- 已有服务运行时再次双击，只做健康检查，不重复启动；默认也不打开浏览器。

```powershell
.\StellarConvoyage.exe                        # 默认 6880，不自动打开浏览器
.\StellarConvoyage.exe --port 9000
.\StellarConvoyage.exe --browser
.\StellarConvoyage.exe --no-sync
.\StellarConvoyage.exe --help
```

日志：`logs\launcher.log`。环境变量 `VMS_PYTHON` 可指定 `pythonw.exe` / `python.exe`。

监听地址默认 **0.0.0.0**：本机用 <http://127.0.0.1:6880>，局域网用 http://本机IP:6880。只想本机访问时设置 VMS_HOST=127.0.0.1；Windows 防火墙需允许 6880/TCP 才能从其他设备访问。

停止：

```powershell
# 双击 stop.cmd，或：
powershell -ExecutionPolicy Bypass -File scripts\stop.ps1
```

启动器不打包 Python，仍需本机 Python 3.10+；这样 exe 只有约 15KB，升级后端不用重打包。需要免 Python 单文件 exe 时，可后续用 PyInstaller。

重新构建启动器：

```powershell
powershell -ExecutionPolicy Bypass -File scripts\build-exe.ps1
```

`start.cmd` 已改为通过 PowerShell + Python 命令启动，不执行 `StellarConvoyage.exe`；因此任务管理器里显示的是 `python` / `python3.11`，不是 exe 进程名。`StellarConvoyage.exe` 仍可单独双击使用。

### start.cmd / PowerShell

```powershell
# 双击 start.cmd，或：
powershell -ExecutionPolicy Bypass -File scripts\start.ps1
```

脚本会检查 `frontend/dist`：不存在时自动安装依赖并构建，然后启动服务；默认不打开浏览器。

```powershell
.\scripts\start.ps1 -Port 9000
.\scripts\start.ps1 -NoSync
.\scripts\start.ps1 -NoBuild
.\scripts\start.ps1 -Browser
```

### 手动启动

```powershell
# 前端构建（仅首次或前端改动后）
cd frontend
npm install
npm run build

# 后端
cd ..
python backend/run.py --open
```

访问 <http://127.0.0.1:6880>。

### 开发模式

```powershell
# 终端 A
python backend/run.py --no-sync

# 终端 B
cd frontend
npm run dev
```

开发地址 <http://127.0.0.1:5173>，Vite 代理 `/api` 到 6880。

### 环境要求

| 组件 | 版本 | 说明 |
| --- | --- | --- |
| Python | 3.10+ | 后端运行时，零第三方依赖（仅标准库） |
| Node.js | 20.19+ / 22.12+ | 仅构建前端时需要 |
| 浏览器 | Chrome / Edge | 本地 Web 界面 |

## 系统架构

```text
浏览器 (Vue 3 + ECharts)
        │  REST / JSON
        ▼
Python ThreadingHTTPServer
        │
        ├── services/         大盘快照、跟踪、经验案例
        ├── engine/           DCF、水位、MWI、联动矩阵、指标
        ├── data/             FRED / 财政部 / 纽约联储 / A股 / 0AMV
        └── SQLite (WAL)      observations / candles / sync_runs / track
```

- 后端只依赖 Python 标准库；`ThreadingHTTPServer` + 自定义路由。
- 前端 Vue 3.5 + Vue Router 4.6 + ECharts 5.6 + Vite 7，构建产物由后端托管。
- SQLite 启用 WAL；连接按请求独立，写操作进程内加锁。

## 数据与同步

### 序列来源

| 序列 | 含义 | 来源 |
| --- | --- | --- |
| `DGS10` / `DGS30` / `DGS2` | 美债收益率 | FRED → 美国财政部 |
| `EFFR` | 联邦基金有效利率 | FRED `DFF` → 纽约联储 |
| `T10Y2Y` | 期限利差 | 本地派生 |
| `HYOAS` | 高收益债 OAS | FRED `BAMLH0A0HYM2` |
| `AMV` | 指南针 0AMV | 截图 211 日 + 东财/腾讯全 A 每日同步 + 实际快照校正 |
| `AMV_MODEL` | 0AMV 全 A 重建 | 东财全 A 日线 + 历史股本（2010–2026） |

数据模式：

- `live`：核心利率与 HY OAS 为真实数据；
- `mixed`：部分真实、部分演示；
- `demo`：全部离线演示。

### 0AMV 活跃市值

- 历史段：2025-12-30 ~ 2026-11-16，211 个交易日，指南针日 K 截图数字化 OHLC；与 64 日官方读数对比收盘 MAE 约 0.38%。
- 实际快照：2026-11-17，`O 138410.4 / H 141570.8 / L 135911.4 / C 137104.5`，来源 `manual_snapshot`；前收校正为 139,755.3。
- 每日新增：东财全 A 快照（失败自动降级腾讯批量行情），逐股维护 `amv_stock_state` 与逐日状态历史 `amv_stock_state_history`，按活跃筹码池公式计算，再乘水平尺度。
- 盘中同步不落库；收盘后（15:05 后）按上一交易日逐股状态重算当日，避免盘中快照锁死全天数据。
- 2026-12-15 ~ 2026-12-18 已按指南针日涨跌幅对齐：-1.35% / -0.98% / -1.07% / -2.07%，最新收盘 140,589.26。
- 自动同步：每天 16:00 后一次；进程常驻每 30 分钟检查；同日收盘结果重复同步会跳过。
- 静态截图只补齐缺失日期，不覆盖已同步/已校正数据。

活跃筹码池：

```text
q = 成交量 × 100 / 流通股本
f_t = q + 0.9235 × (1 - q) × f_t-1
raw_AMV = Σ close × float_shares × f_t / 1e8
AMV = raw_AMV × scale
```

### A 股 / 港股 / 美股

- A 股行情：腾讯行情；财务：东方财富 F10。
- 财务接口不可达时，内置演示公司数据兜底，并标注来源。
- 跟踪页日线：东方财富 K 线，失败自动降级腾讯行情（前复权）；美股只输入代码时按 105 纳斯达克 / 106 纽交所 / 107 美交所依次尝试；不可达时示例标的回退演示数据。
- 美股暗盘：FINRA Reg SHO Daily 的场外（TRF/ADF）日频数据，通常于美东 18:00 后发布；按日 K 成交量计算场外占比。
- 美股 24/7 暗盘：Hyperliquid Info API 的 HIP-3 合约（默认 `xyz` dex，如 `xyz:ANT`）；日 K 以 UTC 自然日为界，与美股自然日不对齐。

## API

统一响应信封：

```json
{ "ok": true, "data": { }, "generatedAt": "2026-12-10T00:00:00" }
```

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/api/health` | 健康检查 |
| GET | `/api/system/info` | 运行信息、数据模式、同步历史 |
| POST | `/api/system/sync?wait=1` | 触发同步；body 可指定 `{"series":["AMV"]}` |
| GET | `/api/rates/series` | 序列元数据与覆盖度 |
| GET | `/api/rates/history?series=DGS10,DGS30&days=730` | 对齐历史序列 |
| GET | `/api/rates/export?series=…&days=…` | CSV 导出 |
| GET | `/api/market/snapshot` | 估值大盘完整快照 |
| GET | `/api/amv/sources` | 0AMV 数据源与覆盖 |
| GET | `/api/amv/kline?source=compass&limit=30` | 0AMV 日 K：开高低收、涨跌、涨跌幅、振幅 |
| GET | `/api/amv/latest?source=compass` | 最新一根 0AMV 日 K |
| GET | `/api/amv/export.csv?source=compass` | 0AMV CSV 导出 |
| GET | `/api/stocks/search?q=茅台` | A 股搜索 |
| GET | `/api/stocks/financials?code=600519` | 公司行情与财务 |
| POST | `/api/valuation/evaluate` | 执行完整 DCF |
| GET | `/api/track/list` | 跟踪清单 |
| GET | `/api/track/detail?code=688126` | 跟踪详情（`&source=perp` 改用暗盘日K 跑指标） |
| GET | `/api/track/darkpool?code=ANT` | 美股暗盘（FINRA 场外）日数据 |
| POST | `/api/track/darkpool/refresh` | 强制刷新美股暗盘日数据 |
| GET | `/api/track/perp?code=ANT` | 美股 24 小时永续暗盘日 K（Hyperliquid HIP-3） |
| POST | `/api/track/perp/refresh` | 强制刷新 24 小时暗盘日 K |
| GET | `/api/track/perp/export.csv?code=ANT` | 24 小时暗盘日 K CSV 导出 |
| GET | `/api/track/darkpool/export.csv?code=ANT` | 场外成交（FINRA）CSV 导出 |
| POST | `/api/track/save` | 保存计划 |
| POST | `/api/track/event` | 记录执行 |
| GET | `/api/lessons` | 经验案例清单 |

0AMV K 线 `items`：

```json
{
  "date": "2026-11-18",
  "open": 137120.14,
  "high": 139947.35,
  "low": 132911.31,
  "close": 136289.24,
  "change": -815.26,
  "changePct": -0.59,
  "intradayPct": -0.61,
  "amplitudePct": 5.13
}
```

- `changePct`：收盘相对前收。
- `intradayPct`：收盘相对开盘。
- `amplitudePct`：`(high-low)/前收`。
- OHLC 持久化在 SQLite `candles` 表。

手动同步 0AMV：

```http
POST /api/system/sync?wait=1
Content-Type: application/json

{"series":["AMV"],"trigger":"manual"}
```

## 测试

```powershell
python backend/tests/run_tests.py
```

覆盖 96 个用例：DCF、水位、MWI、联动矩阵、API 契约、A 股回退、0AMV 截图/全A重建/每日同步、K 线 API、美股暗盘与 24/7 永续等。

## 目录结构

```text
StellarConvoyage/
├── backend/
│   ├── run.py
│   ├── valuemeasure/
│   │   ├── __main__.py / server.py / web.py
│   │   ├── config.py / db.py
│   │   ├── api/routes.py
│   │   ├── engine/          # valuation / watermark / regime / indicator
│   │   ├── services/        # market / track / lessons
│   │   └── data/            # fred / treasury / nyfed / stocks / klines / perp / darkpool / amv / amv_sync
│   └── tests/
├── frontend/
│   ├── src/                 # 7 个页面 + 组件 + 图表
│   └── dist/                # 构建产物
├── launcher/StellarConvoyage.cs
├── scripts/start.ps1 / build-exe.ps1 / stop.ps1
├── StellarConvoyage.exe      # Windows 启动器
├── start.cmd / stop.cmd
├── docs/shots/              # 界面截图
├── docs/TradeConclude/      # 交易经验案例
└── README.md
```

## 已知边界

- 0AMV 历史段为截图反推，新增日为全 A 快照重建，不是指南针官方接口；不得作为实盘交易依据。
- 0AMV 全 A 重建使用当前可抓取股票池，2010–2023 存在幸存者偏差；因子拟合 MAE 约 7%。
- 每日同步依赖东财/腾讯公开行情；接口失败会记录在同步历史。
- 美股“暗盘”为 FINRA Reg SHO 的场外（TRF/ADF）口径，包含 ATS 暗池与批发商等其他场外成交，并非单一 ATS 暗池；场外短售占比含做市商对冲，不等于净空头。
- 站点“暗盘”默认指 Hyperliquid HIP-3 上的 24/7 永续合约（加密货币式连续交易），日 K 以 UTC 自然日为界；FINRA 场外数据单独以「场外成交占比」呈现。
- A 股财务为年报口径，不做 TTM；自由现金流为经营现金流 − 资本开支的简化。
- 数据仅供研究，不构成投资建议。
