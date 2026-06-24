# 策略工作台

策略工作台用于创建、编辑、回测、恢复、克隆和归档策略。

## Python 策略

当前重点是 Python source 策略。后端会将源码交给 `quantagent_strategy.runner`，在本地或容器中执行校验、回测和信号生成。

策略版本字段包括：

- `source_language`
- `source_code`
- `artifact_path`
- `artifact_hash`
- `sdk_version`
- `parent_version_id`
- `change_origin`
- `change_note`
- `validation_status`
- `backtest_status`

## 版本管理

支持：

- 新建策略。
- 新建版本。
- 从历史版本恢复。
- 克隆策略。
- 归档策略。
- 对单个回测查看 chart data。

已经有回测或审计历史的策略应归档，不应硬删除。

## 回测矩阵

策略列表会返回 `backtest_matrix`，用于展示不同数据集上的最近回测。回测可以指定数据源、symbol、timeframe、limit、时间窗口和 walk-forward 参数。
