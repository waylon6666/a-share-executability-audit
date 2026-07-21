# A-share Executability Audit

一个用于检验 A 股因子“纸面表现”与“保守可实现表现”差异的轻量工具。它不提供买卖建议，不包含任何市场数据，也不把涨跌停规则替代为真实成交回测。

## 问题

常规 Rank IC 和分组收益默认全部股票都可交易。A 股中，信号最强的股票可能恰好在次日开盘涨停而无法买入，或在计划卖出日跌停而难以卖出。这个工具固定信号和交易时点，比较：

- `paper`：忽略交易约束的纸面收益；
- `constrained`：开盘涨停不买入，开盘跌停最多延后五个交易日卖出。

约束版本是保守下界。没有订单簿、委托和逐笔成交数据时，任何结果都不能称为真实成交收益。

## 安装

```powershell
python -m pip install -e .
```

安装后请运行：

```powershell
a-share-executability-audit --help
```

## 输入格式

CSV 至少包含以下列：

```text
trade_date,symbol,open,close,pre_close,amount,volume,up_limit,down_limit,is_st,my_signal
```

- `trade_date`：交易日；
- `symbol`：证券代码；
- `my_signal`：在当日收盘后已知的横截面信号，数值越大代表越应进入多头组合；
- `is_st`：可选。历史 ST 状态，建议提供；缺失时项目会在输出中明确标记 ST 过滤不可用；
- 价格、涨跌停价必须处于相同的复权/未复权口径。

## 使用

先生成一个完全合成、不含真实证券数据的演示面板：

```powershell
python -m a_share_executability_audit --demo --output .\demo_output
```

对自己的面板运行 5 日和 20 日持有期审计：

```powershell
python -m a_share_executability_audit `
  --input .\panel.csv `
  --signal my_signal `
  --horizons 5,20 `
  --output .\audit_output
```

默认排除 `is_st` 标记的记录；研究设计确实需要保留时，显式传入 `--include-st`。

输出包括 `summary.csv`、`daily_metrics.csv`、逐证券 cohort 明细 `positions.csv`、现金约束的 `calendar_portfolio.csv`、非年化组合摘要 `portfolio_summary.csv` 和 `methodology.md`。

## 固定口径

信号于 `t` 日收盘形成，`t+1` 日开盘建仓，在 `t+1+h` 日开盘计划平仓。多头十分位组合按每个交易日可用信号的前 10% 构建。收益差使用 Bartlett 核 Newey-West 标准误；重叠持有期默认使用 `h-1` 阶滞后。

## 适用范围

本工具用于在透明、可复核的规则下检验交易约束是否改变因子评价。`calendar_portfolio.csv` 采用无杠杆的 cohort 预算：每个交易日最多请求 `1 / 持有期` 的初始净值，实际建仓受可用现金约束。它处理重叠 cohort、未成交订单与延迟卖出造成的资金占用，但不处理交易成本、冲击成本、借券或盘中打开涨停板后的成交概率。

## 发布与贡献

请先阅读 [数据契约](docs/input-schema-v1.md)、[贡献指南](CONTRIBUTING.md)、[变更记录](CHANGELOG.md) 与 [数据和投资边界](DISCLAIMER.md)。不要在 Issue、示例或 Pull Request 中上传受限数据、账户信息、密钥或供应商导出的原始数据。
