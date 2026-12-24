# 0AMV 研究脚本

## `amv_market.py`（当前使用）

用公开东财数据重建全 A 股 0AMV，并拟合市场级因子模型。

```bash
python -X utf8 backend/valuemeasure/research/amv_market.py --mode all --workers 8
```

- 股票列表：`push2.eastmoney.com/api/qt/clist/get`
- 日线：`push2his.eastmoney.com/api/qt/stock/kline/get`（不复权）
- 历史股本：`datacenter.eastmoney.com` 的 `RPT_F10_EH_EQUITY`
- 输出：`amv_market_daily.csv`、`amv_market_fit.json`
- 线上数据：`backend/valuemeasure/data/amv_model_daily.csv`、`amv_model_fit.json`

2026-11-17 全量运行结果：5,564 只股票、4,095 个交易日（2010-01-04 ~ 2026-11-16）；与截图 211 日中位比值 1.0086，缩放后 MAE 约 1.0%。

注意：股票池是当前可抓取的股票，2010–2023 存在幸存者偏差；结果不是指南针官方数据。

## `amv_factor.py`（已废弃的个股路线）

按“个股收盘 → 合成 0AMV”做的 pilot：东财当前总市值前 38 只、2010–2023 训练。结果 R² 0.30、MAE 102%，说明这组因子不适合个股收盘水平模型；保留仅作研究记录，不进入线上。
