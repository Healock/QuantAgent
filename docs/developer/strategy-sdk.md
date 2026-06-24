# 策略 SDK

`quantagent_strategy` 是 Python 策略执行包，用于校验、回测和实时信号生成。

## 组成

- `context.py`：策略上下文和数据结构。
- `indicators.py`：指标函数。
- `runner.py`：CLI runner，读取 input JSON，写 output JSON。

## 执行方式

`quantagent/services/python_strategy_runtime.py` 支持：

- 本地执行：`QUANTAGENT_STRATEGY_ALLOW_LOCAL=true`。
- 容器执行：默认使用 `QUANTAGENT_STRATEGY_IMAGE`，缺省为 `quantagent-sandbox:latest`。

容器执行限制：

- network disabled。
- read only。
- tmpfs `/tmp`。
- 512m 内存。
- CPU quota。
- job 目录单独挂载。

## 模式

runner payload 支持：

- `validate`
- `backtest`
- `signal`
- `signal_window`

策略 artifact 必须是 `.py`，并且路径必须位于 Bot state directory 内，避免越权读取。
