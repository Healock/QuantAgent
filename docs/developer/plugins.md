# 插件

插件目录：

- `plugins/builtin`
- `plugins/third_party`

插件管理器会扫描模块并加载导出的 `plugin` 实例。

## 原则

- 插件可以扩展配置、启动 hook、消息 hook 和清理 hook。
- 插件不能绕过 QuantAgent 的交易执行权。
- 插件输出如果影响交易，必须进入可审计事件或策略上下文。

## 当前内置插件

- `basic.py`
- `news.py`

插件仍是早期能力，涉及交易路径时应优先使用核心 service 和风控流程。
